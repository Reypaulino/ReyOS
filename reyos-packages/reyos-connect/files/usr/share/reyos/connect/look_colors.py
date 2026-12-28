"""Colors for people who never changed their ReyOS Look.

The Look's name then comes from ReyOS's defaults, but KDE copies the actual
colors into the user's kdeglobals only when a Look is applied. Until then
Kirigami falls back to Breeze's light colors on a dark desktop. Pointing the
app at the color scheme file fixes that without writing any user settings.
"""
import os
import re
from pathlib import Path


def _dirs(home, dirs, default_home, default_dirs):
    return [Path(os.environ.get(home) or Path.home() / default_home),
            *map(Path, (os.environ.get(dirs) or default_dirs).split(":"))]


def scheme_file():
    """The scheme file to use, or "" when kdeglobals holds the colors itself."""
    name = ""
    for folder in _dirs("XDG_CONFIG_HOME", "XDG_CONFIG_DIRS", ".config", "/etc/xdg"):
        try:
            text = (folder / "kdeglobals").read_text(errors="replace")
        except OSError:
            continue
        if re.search(r"^\[Colors:Window\]", text, re.M):
            return ""
        general = re.search(r"^\[General\]\n((?:(?!\[).*\n?)*)", text, re.M)
        found = general and re.search(r"^ColorScheme=([\w .-]+)$", general[1], re.M)
        name = name or (found[1] if found else "")
    if name:
        for folder in _dirs("XDG_DATA_HOME", "XDG_DATA_DIRS", ".local/share", "/usr/local/share:/usr/share"):
            path = folder / "color-schemes" / f"{name}.colors"
            if path.is_file():
                return str(path)
    return ""


def follow(app):
    """Use the default Look's file until a Look is applied. Call before loading QML."""
    from PySide6.QtCore import QFileSystemWatcher, QTimer
    from PySide6.QtDBus import QDBusConnection, QDBusMessage

    path = scheme_file()
    if not path:
        return
    app.setProperty("KDE_COLOR_SCHEME_PATH", path)

    # While that property is set, KDE ignores Look changes in this app. Drop it once
    # the user's own colors exist, then ask KDE's theme in this process to reload.
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    watcher = QFileSystemWatcher([str(config)], app)
    if (config / "kdeglobals").is_file():
        watcher.addPath(str(config / "kdeglobals"))
    timer = QTimer(app, singleShot=True, interval=300)

    def release():
        if scheme_file():
            return
        watcher.directoryChanged.disconnect()
        watcher.fileChanged.disconnect()
        app.setProperty("KDE_COLOR_SCHEME_PATH", None)
        bus = QDBusConnection.sessionBus()
        message = QDBusMessage.createTargetedSignal(
            bus.baseService(), "/KGlobalSettings", "org.kde.KGlobalSettings", "notifyChange")
        message.setArguments([0, 0])  # palette changed
        bus.send(message)

    timer.timeout.connect(release)
    watcher.directoryChanged.connect(lambda *_: timer.start())
    watcher.fileChanged.connect(lambda *_: timer.start())
