"""Drives the real RustDesk provider against a fake `flatpak` on PATH."""
import importlib.util
import os
import tempfile
import time
import unittest
from pathlib import Path

try:
    from PySide6.QtCore import QCoreApplication
except ImportError:
    raise unittest.SkipTest("needs PySide6")

SOURCE = Path(__file__).resolve().parents[1] / "reyos-packages/reyos-connect/files/usr/share/reyos/connect/providers/rustdesk_provider.py"
spec = importlib.util.spec_from_file_location("rustdesk_provider", SOURCE)
rustdesk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rustdesk)
app = QCoreApplication.instance() or QCoreApplication([])


class RustdeskTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        path = os.environ["PATH"]
        self.addCleanup(os.environ.__setitem__, "PATH", path)
        os.environ["PATH"] = f"{self.dir}:{path}"
        self.rd = rustdesk.RustDesk()
        self.addCleanup(self.rd.shutdown)

    def flatpak(self, cases):
        script = self.dir / "flatpak"
        script.write_text(f'#!/bin/sh\necho "$@" >> {self.dir}/log\ncase "$*" in\n{cases}\nesac\n')
        script.chmod(0o755)

    def log(self):
        log = self.dir / "log"
        return log.read_text().splitlines() if log.exists() else []

    def wait(self, condition):
        end = time.monotonic() + 5
        while not condition() and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.005)
        self.assertTrue(condition())

    def idle(self):
        self.wait(lambda: not self.rd._processes and not self.rd.state["action"])

    def test_status(self):
        for code, expected in ((0, True), (1, False)):
            self.flatpak(f"info*) exit {code};;")
            self.rd.refresh()
            self.idle()
            self.assertEqual((self.rd.state["known"], self.rd.state["installed"]), (True, expected))

    def test_many_refreshes_leave_nothing_behind(self):
        self.flatpak("")
        for _ in range(60):
            self.rd.refresh()
        self.idle()
        self.wait(lambda: not self.rd.findChildren(rustdesk.QProcess))

    def test_hung_status_times_out(self):
        self.flatpak("info*) exec sleep 30;;")
        self.rd._run(["info"], lambda code, _out: self.rd._set(known=code == -1), timeout=1)
        self.idle()
        self.assertTrue(self.rd.state["known"])

    def test_older_status_check_is_ignored(self):
        callbacks = []
        self.rd._run = lambda _args, done, timeout=0: callbacks.append(done)
        self.rd.refresh()
        self.rd.refresh()
        callbacks[1](0, "")
        callbacks[0](-1, "")
        self.assertTrue(self.rd.state["installed"])

    def test_stuck_install_times_out(self):
        self.flatpak("install*) exec sleep 30;;")
        rustdesk.INSTALL_TIMEOUT, old = 1, rustdesk.INSTALL_TIMEOUT
        self.addCleanup(setattr, rustdesk, "INSTALL_TIMEOUT", old)
        self.rd.install()
        self.idle()
        self.assertFalse(self.rd.state["ok"])

    def test_install_once_per_user(self):
        self.flatpak("install*) sleep 0.2;;")
        self.rd.install()
        self.rd.install()
        self.assertEqual(self.rd.state["action"], "install")
        self.idle()
        self.assertTrue(self.rd.state["ok"] and self.rd.state["installed"])
        self.assertEqual([line for line in self.log() if line.startswith("install")],
                         [f"install -y --user --noninteractive flathub {rustdesk.APP_ID}"])

    def test_install_failure(self):
        for cases in ("install*) exit 1;;", "remote-add*) exit 1;;"):
            self.flatpak(cases)
            self.rd.install()
            self.idle()
            self.assertFalse(self.rd.state["ok"])
            self.assertIn("Couldn't install", self.rd.state["message"])

    def test_open(self):
        self.flatpak("")
        self.rd.open()
        self.idle()
        self.assertEqual((self.rd.state["ok"], self.rd.state["message"]), (True, ""))
        self.wait(lambda: f"run {rustdesk.APP_ID}" in self.log())

    def test_open_broken_portal(self):
        self.flatpak("run*) echo \"bwrap: Can't find source path /run/user/1000/doc/by-app/x: No such file\" >&2; exit 1;;")
        self.rd.open()
        self.idle()
        self.assertFalse(self.rd.state["ok"])
        self.assertIn("Restart the computer", self.rd.state["message"])
        self.assertNotIn(f"run {rustdesk.APP_ID}", self.log())

    def test_no_flatpak(self):
        os.environ["PATH"] = str(self.dir)
        for action in (self.rd.install, self.rd.open):
            action()
            self.idle()
            self.assertEqual((self.rd.state["ok"], self.rd.state["message"]), (False, rustdesk.NO_FLATPAK))

    def test_shutdown_stops_install(self):
        self.flatpak("install*) exec sleep 30;;")
        self.rd.install()
        self.wait(lambda: any(line.startswith("install") for line in self.log()))
        process = self.rd._processes[0]
        started = time.monotonic()
        self.rd.shutdown()
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(process.state(), rustdesk.QProcess.ProcessState.NotRunning)


if __name__ == "__main__":
    unittest.main()
