"""ReyOS Remote on the Remote Desktop page: is it installed, open it. Only its
fixed desktop entry is started; no ID, password or address is handed over."""
import shlex
import shutil
from pathlib import Path

from PySide6.QtCore import QProcess, QStandardPaths

APP_ID = "com.reyos.Remote"


def installed():
    """With its program: kstart reports no error for an entry that leads nowhere."""
    entry = QStandardPaths.locate(QStandardPaths.StandardLocation.ApplicationsLocation, f"{APP_ID}.desktop")
    try:
        for line in Path(entry).read_text().splitlines() if entry else ():
            if line.startswith("Exec="):
                return shutil.which(shlex.split(line[5:])[0]) is not None
    except (OSError, ValueError, IndexError):
        pass
    return False


def open_app():
    """kstart gives it a systemd unit of its own, as the app menu does: it stays
    open after Connect closes, and KDE knows it by its own name when it asks (or
    remembers) whether it may share the screen."""
    if not installed():
        return False
    process = QProcess()
    process.setProgram("kstart")
    process.setArguments(["--application", APP_ID])
    for redirect in (process.setStandardInputFile, process.setStandardOutputFile, process.setStandardErrorFile):
        redirect(QProcess.nullDevice())
    started = process.startDetached()
    return bool(started[0] if isinstance(started, tuple) else started)
