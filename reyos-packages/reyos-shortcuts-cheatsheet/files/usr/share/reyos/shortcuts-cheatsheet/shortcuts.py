"""Reads and changes global keyboard shortcuts through KDE's own shortcut
service (org.kde.kglobalaccel), the one System Settings uses. It works on
Wayland and X11, applies at once and saves to kglobalshortcutsrc itself."""
import configparser
import fcntl
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from gi.repository import Gio, GLib
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence

SERVICE = "org.kde.kglobalaccel"
ROOT = "/kglobalaccel"
IFACE = "org.kde.KGlobalAccel"
DATA = Path.home() / ".local" / "share"
# Our commands go in kglobalaccel/, which the service reads directly; System
# Settings puts its own (also net.local.*) in applications/.
COMMAND_DIRS = [DATA / "kglobalaccel", DATA / "applications"]
OVERRIDE_DIRS = [DATA / "applications", Path("/usr/local/share/applications")]
OLD_LIST = Path.home() / ".config" / "reyos" / "custom-shortcuts.json"
XBINDKEYSRC = Path.home() / ".xbindkeysrc"

MODIFIERS = 0xFE000000
SHIFT = Qt.KeyboardModifier.ShiftModifier.value
KEYPAD = Qt.KeyboardModifier.KeypadModifier.value
# Keys needed for typing and moving around: never taken without a modifier.
EDITING_KEYS = {k.value for k in (
    Qt.Key.Key_Escape, Qt.Key.Key_Tab, Qt.Key.Key_Backtab, Qt.Key.Key_Backspace, Qt.Key.Key_Return,
    Qt.Key.Key_Enter, Qt.Key.Key_Insert, Qt.Key.Key_Delete, Qt.Key.Key_Home, Qt.Key.Key_End, Qt.Key.Key_Left,
    Qt.Key.Key_Up, Qt.Key.Key_Right, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown)}


class ShortcutError(Exception):
    """A message for the user."""


class Conflict(ShortcutError):
    """The keys already do something else. Retried with `owners` as `replace`,
    they are taken over, if they still belong to the same actions."""

    def __init__(self, message, owners):
        super().__init__(message)
        self.owners = owners


class Gone(ShortcutError):
    pass


def _call(method, signature=None, args=None, path=ROOT, iface=IFACE):
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        params = GLib.Variant(signature, args) if signature else None
        result = bus.call_sync(SERVICE, path, iface, method, params, None, Gio.DBusCallFlags.NONE, 2000, None)
    except GLib.Error as e:
        if Gio.DBusError.get_remote_error(e) in ("org.freedesktop.DBus.Error.UnknownObject",
                                                 "org.kde.kglobalaccel.NoSuchComponent"):
            raise Gone("That action isn't there anymore.") from e
        raise ShortcutError(f"KDE's shortcut service didn't answer: {e.message}") from e
    values = result.unpack()
    return values[0] if values else None


def key_text(key):
    return QKeySequence(key).toString(QKeySequence.SequenceFormat.NativeText)


def _read_desktop(path):
    parser = configparser.ConfigParser(strict=False, interpolation=None, delimiters=("=",))
    parser.optionxform = str
    try:
        parser.read(path, encoding="utf-8")
        return dict(parser["Desktop Entry"])
    except (OSError, configparser.Error, KeyError, UnicodeDecodeError):
        return {}


def _command_file(component):
    """The launcher behind a "run a command" shortcut, or None."""
    if not component.startswith("net.local.") or "/" in component:
        return None
    for folder in COMMAND_DIRS:
        path = folder / component
        if path.is_file() and _read_desktop(path).get("X-KDE-GlobalAccel-CommandShortcut") == "true":
            return path
    return None


def _unescape(value):
    return re.sub(r"\\(.)", lambda m: {"s": " ", "n": "\n", "t": "\t", "r": "\r"}.get(m[1], m[1]), value)


def _display_name(component, name):
    # ReyOS rebrands some apps (Spectacle -> "ReyOS Screenshot") with a
    # same-named launcher in /usr/local/share/applications.
    if component.endswith(".desktop"):
        for folder in OVERRIDE_DIRS:
            path = folder / component
            if path.is_file():
                return _read_desktop(path).get("Name", name)
    return name


def actions():
    """Every action the service knows, with or without keys."""
    found = []
    for path in _call("allComponents"):
        try:
            infos = _call("allShortcutInfos", path=path, iface="org.kde.kglobalaccel.Component")
        except Gone:
            continue  # the component went away meanwhile
        for action, label, component, component_label, _ctx, _ctx_label, keys, defaults in infos:
            names = [component_label, label]
            group = _display_name(component, component_label or component)
            command_file = _command_file(component)
            command = ""
            if command_file:
                entry = _read_desktop(command_file)
                command = _unescape(entry.get("X-ReyOS-Command", entry.get("Exec", "")))
                label, group = component_label or label, "Your commands"
            elif action == "_launch":
                label = f"Open {group}"
            found.append({
                "component": component, "id": action, "group": group, "action": label or action,
                "command": command, "custom": command_file is not None, "old": False,
                "keys": [k for k in keys if k], "defaults": [k for k in defaults if k],
                "names": names,  # as the service has them
            })
    return found


# Control Center's Keyboard page used to keep its shortcuts in OLD_LIST and
# run them with xbindkeys, which only sees keys pressed in X11 windows.
_OLD_MODIFIERS = {"control": "Ctrl", "ctrl": "Ctrl", "shift": "Shift", "alt": "Alt", "mod1": "Alt",
                  "mod4": "Meta", "super": "Meta", "win": "Meta", "meta": "Meta"}
_OLD_KEYS = {"return": "Return", "space": "Space", "print": "Print", "escape": "Esc", "tab": "Tab", "delete": "Del",
             "insert": "Ins", "backspace": "Backspace", "home": "Home", "end": "End", "prior": "PgUp", "next": "PgDown",
             "page_up": "PgUp", "page_down": "PgDown", "left": "Left", "right": "Right", "up": "Up", "down": "Down",
             "comma": ",", "period": ".", "slash": "/", "backslash": "\\", "minus": "-", "equal": "=", "plus": "+",
             "semicolon": ";", "apostrophe": "'", "grave": "`", "bracketleft": "[", "bracketright": "]"}


def convert_old_keys(text):
    """xbindkeys' "control+shift + Return" as "Ctrl+Shift+Return"; "" when it
    can't be converted (the user then records the keys again)."""
    parts = [p.strip() for p in text.split("+")]
    modifiers = [_OLD_MODIFIERS.get(p.lower()) for p in parts[:-1]]
    name = parts[-1]
    if re.fullmatch(r"[A-Za-z0-9]|[Ff]([1-9]|[12][0-9]|3[0-5])", name):
        name = name.upper()
    else:
        name = _OLD_KEYS.get(name.lower(), "")
    if not name or None in modifiers:
        return ""
    return "+".join([m for m in ("Meta", "Ctrl", "Alt", "Shift") if m in modifiers] + [name])


def _read_old():
    try:
        saved = json.loads(OLD_LIST.read_text())
    except (OSError, ValueError):
        return []
    return saved if isinstance(saved, list) else []


def old_shortcuts():
    return [{"component": "", "id": "", "group": "From Control Center: doesn't work everywhere until moved", "action": s["command"],
             "command": s["command"], "custom": False, "old": True, "keys": [], "keyText": s["keys"],
             "newKeys": convert_old_keys(s["keys"]), "defaults": []}
            for s in _read_old()
            if isinstance(s, dict) and all(isinstance(s.get(k), str) and s[k] for k in ("keys", "command"))]


def _xbindkeys_config(saved):
    """What the old page wrote to ~/.xbindkeysrc for this list."""
    lines = []
    for s in saved:
        lines += [f'"{s["command"]}"', f'    {s["keys"]}', ""]
    return "\n".join(lines)


def _replace_file(path, text):
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name)
    try:
        with os.fdopen(handle, "w") as f:
            f.write(text)
        os.replace(temporary, path)
    except OSError:
        os.unlink(temporary)
        raise


def forget_old(keys, command):
    """Takes one shortcut off the old list, and out of xbindkeys where that
    still runs; everything else in the list stays."""
    try:
        with open(OLD_LIST.with_suffix(".lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            saved = _read_old()
            index = next((i for i, s in enumerate(saved)
                          if isinstance(s, dict) and s.get("keys") == keys and s.get("command") == command), None)
            if index is None:
                return
            left = saved[:index] + saved[index + 1:]
            try:
                ours = XBINDKEYSRC.read_bytes() == _xbindkeys_config(saved).encode()
            except (FileNotFoundError, KeyError, TypeError):
                ours = False  # no config, or one someone wrote by hand
            if ours:
                _replace_file(XBINDKEYSRC, _xbindkeys_config(left))
                subprocess.run(["pkill", "-HUP", "-x", "-u", str(os.getuid()), "xbindkeys"], capture_output=True)
            _replace_file(OLD_LIST, json.dumps(left, indent=2))
    except OSError as e:
        raise ShortcutError(f"Couldn't update the old shortcuts list: {e}") from e


def _find(component, action):
    for entry in actions():
        if entry["component"] == component and entry["id"] == action:
            return entry
    raise ShortcutError("That action isn't there anymore.")


def check_key(key):
    base = key & ~MODIFIERS
    modifiers = key & MODIFIERS & ~KEYPAD
    if not base:
        raise ShortcutError("Press a key together with Meta, Ctrl or Alt.")
    typing = 0x20 <= base < 0x01000000 or base in EDITING_KEYS
    if typing and modifiers in (0, SHIFT):
        raise ShortcutError(f"{key_text(key)} is needed for typing. Add Meta, Ctrl or Alt.")


def _action_id(entry):
    return [entry["component"], entry["id"], *entry["names"]]


def _set_keys(entry, keys):
    action = _action_id(entry)
    _call("setForeignShortcutKeys", "(asa(ai))", (action, [([k, 0, 0, 0],) for k in keys]))
    now = {sequence[0][0] for sequence in _call("shortcutKeys", "(as)", (action,)) if sequence[0][0]}
    if now != set(keys):
        raise ShortcutError(f"KDE didn't accept the change for {entry['action']}.")


def _take_key(key, replace, keep=None):
    """Frees `key` from other actions. Returns what to call to undo that."""
    users = [e for e in actions() if key in e["keys"] and (e["component"], e["id"]) != keep]
    if users:
        names = ", ".join(f"“{e['action']}” ({e['group']})" for e in users)
        owners = json.dumps([key, sorted([e["component"], e["id"]] for e in users)])
        if replace != owners:
            raise Conflict(f"{key_text(key)} is already used by {names}.", owners)

    def undo():
        for entry in users:
            _set_keys(entry, entry["keys"])

    try:
        for entry in users:
            _set_keys(entry, [k for k in entry["keys"] if k != key])
    except ShortcutError:
        undo()
        raise
    return undo


def add_key(component, action, key, replace=""):
    check_key(key)
    entry = _find(component, action)
    if key in entry["keys"]:
        return
    undo = _take_key(key, replace, (component, action))
    try:
        _set_keys(entry, entry["keys"] + [key])
    except ShortcutError:
        try:  # it may have been taken anyway: free it for its old owner
            _set_keys(entry, entry["keys"])
        except ShortcutError:
            pass
        undo()
        raise


def remove_key(component, action, key):
    entry = _find(component, action)
    _set_keys(entry, [k for k in entry["keys"] if k != key])


def restore_default(component, action):
    entry = _find(component, action)
    for other in actions():
        shared = set(entry["defaults"]) & set(other["keys"])
        if shared and (other["component"], other["id"]) != (component, action):
            raise ShortcutError(f"{key_text(shared.pop())} is now used by “{other['action']}”. Remove it there first.")
    _set_keys(entry, entry["defaults"])


def apps():
    """Installed apps, by name: [{"id": "x.desktop", "name"}]."""
    found = {}
    for app in Gio.AppInfo.get_all():
        if app.should_show() and app.get_id():
            found[app.get_id()] = app.get_display_name()
    return [{"id": i, "name": n} for i, n in sorted(found.items(), key=lambda item: item[1].lower())]


def add_app(app_id, key, replace=""):
    check_key(key)
    name = next((a["name"] for a in apps() if a["id"] == app_id), None)
    if name is None:
        raise ShortcutError("That app isn't installed anymore.")
    _call("doRegister", "(as)", ([app_id, "_launch", name, name],))
    add_key(app_id, "_launch", key, replace)


def _desktop_value(text):
    return text.replace("\\", "\\\\")


def add_command(name, command, key, replace=""):
    name, command = name.strip(), command.strip()
    if not name or not command:
        raise ShortcutError("Enter a name and a command.")
    if any(not c.isprintable() for c in name + command):
        raise ShortcutError("The name and the command must each be one line of plain text.")
    check_key(key)
    try:
        words = shlex.split(command)
    except ValueError:
        raise ShortcutError("The command has a quote that isn't closed.") from None
    first = os.path.expanduser(words[0]) if words else ""
    if re.fullmatch(r"[\w./+-]+", first) and not shutil.which(first):
        raise ShortcutError(f"There's no program called {words[0]}.")

    component = f"net.local.reyos-{uuid.uuid4().hex[:12]}.desktop"
    path = COMMAND_DIRS[0] / component
    undo = _take_key(key, replace)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # sh -c, so ~, $HOME, pipes and quotes work as in a terminal.
        run = "sh -c " + shlex.quote(command)
        path.write_text(
            "[Desktop Entry]\nType=Application\n"
            f"Name={_desktop_value(name)}\n"
            f"Exec={_desktop_value(run.replace('%', '%%'))}\n"
            f"X-ReyOS-Command={_desktop_value(command)}\n"
            "NoDisplay=true\nStartupNotify=false\nX-KDE-GlobalAccel-CommandShortcut=true\n", encoding="utf-8")
        _call("doRegister", "(as)", ([component, "_launch", name, name],))
        _set_keys(_find(component, "_launch"), [key])
    except (ShortcutError, OSError) as e:
        try:
            _delete_command(component)
        except (ShortcutError, OSError):
            pass
        undo()
        raise e if isinstance(e, ShortcutError) else ShortcutError(f"Couldn't save the shortcut: {e}")


def _delete_command(component):
    path = _command_file(component)
    launcher = path.read_bytes() if path else b""
    if path:
        path.unlink()
    try:
        _call("unregister", "(ss)", (component, "_launch"))
    except ShortcutError:
        if path:
            path.write_bytes(launcher)
        raise


def remove_command(component):
    if _command_file(component) is None:
        raise ShortcutError("That shortcut isn't there anymore.")
    try:
        _delete_command(component)
    except OSError as e:
        raise ShortcutError(f"Couldn't delete the shortcut: {e}") from e
