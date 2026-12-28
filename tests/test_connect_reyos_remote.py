"""ReyOS Remote is found by its desktop entry and started through kstart."""
import importlib.util
import os
import tempfile
import time
import unittest
from pathlib import Path

try:
    import PySide6.QtCore  # noqa: F401
except ImportError:
    raise unittest.SkipTest("needs PySide6")

SOURCE = Path(__file__).resolve().parents[1] / "reyos-packages/reyos-connect/files/usr/share/reyos/connect/providers/reyos_remote_provider.py"
spec = importlib.util.spec_from_file_location("reyos_remote_provider", SOURCE)
remote = importlib.util.module_from_spec(spec)
spec.loader.exec_module(remote)


class ReyosRemoteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for name in ("PATH", "XDG_DATA_HOME", "XDG_DATA_DIRS"):
            self.addCleanup(lambda n=name, v=os.environ.get(name): os.environ.pop(n, None) if v is None else os.environ.__setitem__(n, v))
            os.environ[name] = str(self.dir)

    def entry(self, program):
        (self.dir / "applications").mkdir(exist_ok=True)
        (self.dir / "applications/com.reyos.Remote.desktop").write_text(
            f"[Desktop Entry]\nType=Application\nName=x\nExec={program}\n")

    def program(self, name, script="#!/bin/sh\n"):
        path = self.dir / name
        path.write_text(script)
        path.chmod(0o755)
        return path

    def test_installed(self):
        self.assertFalse(remote.installed())
        self.entry(self.dir / "gone")
        self.assertFalse(remote.installed())
        for bad in ("", '"open quote'):
            self.entry(bad)
            self.assertFalse(remote.installed())
        self.entry(f'"{self.program("my app")}" %U')
        self.assertTrue(remote.installed())

    def test_open(self):
        kstart = self.program("kstart", f'#!/bin/sh\necho "$*" > {self.dir}/log.new\n/usr/bin/mv {self.dir}/log.new {self.dir}/log\n')
        self.assertFalse(remote.open_app())  # not installed
        self.entry(self.program("reyremote"))
        kstart.rename(self.dir / "k")
        self.assertFalse(remote.open_app())  # no kstart
        (self.dir / "k").rename(kstart)
        self.assertTrue(remote.open_app())
        end = time.monotonic() + 5
        while not (self.dir / "log").exists() and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual((self.dir / "log").read_text().strip(), "--application com.reyos.Remote")


if __name__ == "__main__":
    unittest.main()
