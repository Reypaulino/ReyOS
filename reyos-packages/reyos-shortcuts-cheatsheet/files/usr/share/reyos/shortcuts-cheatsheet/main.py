#!/usr/bin/env python3
"""ReyOS Shortcuts -- a global-hotkey (Meta+/) window listing every keyboard
shortcut on the system, where they can also be added, changed and removed.
The work is in shortcuts.py; this is the window's backend."""
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QUrl, Slot
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QKeySequence
from PySide6.QtQml import QQmlApplicationEngine

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

import shortcuts


def _reyos_accent_color():
    # Same fallback pattern used by the other branded ReyOS apps -- see
    # reyos-control-center-gui's main.py for why this exists.
    try:
        out = subprocess.run(
            ["kreadconfig6", "--file", "kdeglobals", "--group", "Colors:Selection", "--key", "DecorationFocus"],
            capture_output=True, text=True, timeout=2,
        ).stdout.strip()
        r, g, b = (int(x) for x in out.split(","))
        return QColor(r, g, b)
    except Exception:
        return QColor("#C97932")


def _attempt(fn, *args):
    try:
        fn(*args)
    except shortcuts.Conflict as e:
        return {"ok": False, "conflict": e.owners, "message": str(e)}
    except shortcuts.ShortcutError as e:
        return {"ok": False, "conflict": "", "message": str(e)}
    return {"ok": True, "conflict": "", "message": ""}


def _key(sequence):
    sequence = QKeySequence(sequence)
    return sequence[0].toCombined() if sequence.count() else 0


class Backend(QObject):
    @Slot(result="QVariantMap")
    def shortcuts(self):
        try:
            entries, message = shortcuts.actions(), ""
        except shortcuts.ShortcutError as e:
            entries, message = [], str(e)
        for e in entries:
            # Keys as text: large key codes must not pass through QML numbers.
            e["changed"] = bool(e["defaults"]) and set(e["keys"]) != set(e["defaults"])
            e["keys"] = [{"code": str(k), "text": shortcuts.key_text(k)} for k in e["keys"]]
            del e["defaults"], e["names"]
        entries += [dict(e, keys=[{"code": "", "text": e["keyText"]}], changed=False) for e in shortcuts.old_shortcuts()]
        entries.sort(key=lambda e: (not e["old"], not e["custom"], e["group"].lower(), e["action"].lower()))
        return {"entries": entries, "message": message}

    @Slot(result="QVariantList")
    def apps(self):
        return shortcuts.apps()

    @Slot(str, str, QKeySequence, str, result="QVariantMap")
    def addKey(self, component, action, sequence, replace):
        return _attempt(shortcuts.add_key, component, action, _key(sequence), replace)

    @Slot(str, QKeySequence, str, result="QVariantMap")
    def addApp(self, app_id, sequence, replace):
        return _attempt(shortcuts.add_app, app_id, _key(sequence), replace)

    @Slot(str, str, QKeySequence, str, result="QVariantMap")
    def addCommand(self, name, command, sequence, replace):
        return _attempt(shortcuts.add_command, name, command, _key(sequence), replace)

    @Slot(str, str, str, result="QVariantMap")
    def removeKey(self, component, action, code):
        return _attempt(shortcuts.remove_key, component, action, int(code))

    @Slot(str, result="QVariantMap")
    def removeCommand(self, component):
        return _attempt(shortcuts.remove_command, component)

    @Slot(str, str, result="QVariantMap")
    def forgetOld(self, keys, command):
        return _attempt(shortcuts.forget_old, keys, command)

    @Slot(str, str, result="QVariantMap")
    def restoreDefault(self, component, action):
        return _attempt(shortcuts.restore_default, component, action)


def main():
    app = QGuiApplication(sys.argv)
    app.setApplicationName("ReyOS Shortcuts")
    app.setDesktopFileName("reyos-shortcuts-cheatsheet")
    app.setWindowIcon(QIcon.fromTheme("reyos-shortcuts-cheatsheet"))

    engine = QQmlApplicationEngine()
    backend = Backend()
    engine.rootContext().setContextProperty("backend", backend)
    engine.rootContext().setContextProperty("reyosAccentColor", _reyos_accent_color())
    engine.load(QUrl.fromLocalFile(str(APP_DIR / "qml" / "Main.qml")))

    if not engine.rootObjects():
        sys.exit(1)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
