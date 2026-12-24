"""RustDesk (Flathub) on the Remote Desktop page: is it installed, install it,
open it. Only this one fixed app ID is ever used; nothing typed or received
reaches a command."""
from PySide6.QtCore import QObject, QProcess, QTimer, Signal

APP_ID = "com.rustdesk.RustDesk"
FLATHUB_URL = "https://flathub.org/repo/flathub.flatpakrepo"
INSTALL_TIMEOUT = 45 * 60  # a stuck download must not leave the card busy for good
NO_FLATPAK = "Flatpak isn't available on this computer."


def explain_failure(output):
    if "/doc/by-app/" in output:
        # The document portal's folder (/run/user/<uid>/doc) isn't mounted:
        # no Flatpak app can start until the portal or the session restarts.
        return ("RustDesk can't start because the system's file sharing for apps stopped working. "
                "Restart the computer and try again.")
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return "RustDesk couldn't start" + (f": {lines[-1][:200]}" if lines else ".")


class RustDesk(QObject):
    """Keeps the state itself, so it survives leaving the page and coming back."""
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._processes = []
        self._refresh_id = 0
        self.state = {"known": False, "installed": False, "action": "", "ok": True, "message": ""}

    def _set(self, **values):
        self.state = {**self.state, **values}
        self.changed.emit()

    def _run(self, args, done, timeout=0):
        """`flatpak <args>`, then done(exit code or None if it never ran, output)."""
        process = QProcess(self)
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.setStandardInputFile(QProcess.nullDevice())
        timer = QTimer(process)
        timer.setSingleShot(True)
        self._processes.append(process)

        def finish(code):
            if process not in self._processes:
                return
            self._processes.remove(process)
            output = bytes(process.readAll()).decode(errors="replace")
            # The callbacks hold the process: left connected, PySide frees it a
            # second time while Qt deletes it (crash).
            timer.stop()
            timer.timeout.disconnect()
            process.finished.disconnect()
            process.errorOccurred.disconnect()
            process.deleteLater()
            done(code, output)

        process.finished.connect(
            lambda code, status: finish(code if status == QProcess.ExitStatus.NormalExit else -1))
        process.errorOccurred.connect(
            lambda error: finish(None) if error == QProcess.ProcessError.FailedToStart else None)
        timer.timeout.connect(process.kill)
        if timeout:
            timer.start(timeout * 1000)
        process.start("flatpak", args)

    def refresh(self):
        # Finds a per-user (ReyOS Welcome, Control Center) or system install.
        self._refresh_id += 1
        refresh_id = self._refresh_id

        def checked(code, _out):
            if refresh_id == self._refresh_id:  # else a newer check decides
                self._set(known=True, installed=code == 0)

        self._run(["info", APP_ID], checked, timeout=15)

    def _finish(self, ok, message):
        self._set(action="", ok=ok, message=message)
        self.refresh()

    def install(self):
        """Per user, like ReyOS Welcome: no password."""
        if self.state["action"]:
            return
        self._set(action="install", message="")

        def added(code, _out):
            if code is None:
                self._finish(False, NO_FLATPAK)
            elif code != 0:
                installed(code, "")
            else:
                self._run(["install", "-y", "--user", "--noninteractive", "flathub", APP_ID], installed,
                          timeout=INSTALL_TIMEOUT)

        def installed(code, _out):
            self._finish(code == 0, "RustDesk is installed." if code == 0 else
                         "Couldn't install RustDesk. Check your network connection and try again.")

        self._run(["remote-add", "--user", "--if-not-exists", "flathub", FLATHUB_URL], added, timeout=60)

    def open(self):
        """Starts RustDesk, or brings up the running one."""
        if self.state["action"]:
            return
        self._set(action="open", message="")

        def checked(code, output):
            if code is None:
                self._finish(False, NO_FLATPAK)
            elif code != 0:
                self._finish(False, explain_failure(output))
            else:
                # Detached: RustDesk stays open after Connect closes.
                app = QProcess()
                app.setProgram("flatpak")
                app.setArguments(["run", APP_ID])
                for redirect in (app.setStandardInputFile, app.setStandardOutputFile, app.setStandardErrorFile):
                    redirect(QProcess.nullDevice())
                started = app.startDetached()
                ok = bool(started[0] if isinstance(started, tuple) else started)
                self._finish(ok, "" if ok else explain_failure(""))

        # Sets up RustDesk's sandbox but runs `true` in it, so a sandbox that
        # can't start is reported instead of the button doing nothing.
        self._run(["run", "--command=true", APP_ID], checked, timeout=60)

    def shutdown(self):
        """Connect is closing: stop our own flatpak commands (an unfinished
        download is resumed by the next install). Not RustDesk itself."""
        processes, self._processes = self._processes, []
        for process in processes:
            process.blockSignals(True)
            process.terminate()
            if not process.waitForFinished(2000):
                process.kill()
                process.waitForFinished(1000)
