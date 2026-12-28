"""ReyOS Remote on the Remote Desktop page: is it installed, open it. Only its
fixed desktop entry is started; no ID, password or address is handed over."""
from PySide6.QtCore import QProcess, QStandardPaths

APP_ID = "com.reyos.Remote"


def installed():
    return bool(QStandardPaths.locate(QStandardPaths.StandardLocation.ApplicationsLocation, f"{APP_ID}.desktop"))


def open_app():
    """kstart gives it a systemd unit of its own, as the app menu does: it stays
    open after Connect closes, and KDE knows it by its own name when it asks (or
    remembers) whether it may share the screen."""
    process = QProcess()
    process.setProgram("kstart")
    process.setArguments(["--application", APP_ID])
    for redirect in (process.setStandardInputFile, process.setStandardOutputFile, process.setStandardErrorFile):
        redirect(QProcess.nullDevice())
    started = process.startDetached()
    return bool(started[0] if isinstance(started, tuple) else started)
