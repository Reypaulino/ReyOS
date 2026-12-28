"""The desktop notification: what it counts and when it stays quiet."""
import importlib.machinery
import importlib.util
import pathlib
import tempfile
import unittest
from unittest import mock

FILE = (pathlib.Path(__file__).resolve().parents[1]
        / "reyos-packages/reyos-update-notifier/files/usr/share/reyos/bin/reyos-check-updates")
loader = importlib.machinery.SourceFileLoader("check_updates", str(FILE))
cu = importlib.util.module_from_spec(importlib.util.spec_from_loader("check_updates", loader))
loader.exec_module(cu)


class Notification(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = pathlib.Path(tmp.name)
        patch = mock.patch.object(cu.Path, "home", return_value=self.home)
        patch.start()
        self.addCleanup(patch.stop)

    def told(self, reyos=(), system=0, flatpaks=()):
        with mock.patch.object(cu, "fetch_repo_versions", return_value={n: "2" for n in (*reyos, "reyos-current")}), \
             mock.patch.object(cu, "installed_version", side_effect=lambda n: "2" if n == "reyos-current" else "1"), \
             mock.patch.object(cu, "is_newer", side_effect=lambda a, b: a > b), \
             mock.patch.object(cu, "system_updates", return_value=system), \
             mock.patch.object(cu, "flatpak_updates", return_value=list(flatpaks)), \
             mock.patch.object(cu.shutil, "which", return_value="/usr/bin/x"), \
             mock.patch.object(cu.subprocess, "Popen") as popen:
            cu.check_updates()
        return popen.call_args.args[0][-2:] if popen.called else None

    def test_counts_all_three(self):
        self.assertEqual(self.told(["reyos-file-explorer"], 2, ["Opera"]),
                         ["4 updates available", "ReyOS apps: File Explorer. System: 2 packages. Flatpak apps: Opera. "
                          "Open Control Center or System Tools to install them all."])

    def test_one(self):
        title, text = self.told(flatpaks=["Opera"])
        self.assertEqual(title, "1 update available")
        self.assertTrue(text.endswith("to install it."), text)

    def test_quiet_without_news(self):
        self.assertIsNone(self.told())
        self.assertIsNotNone(self.told(system=2))
        self.assertIsNone(self.told(system=3))
        self.assertIsNotNone(self.told(["reyos-reader"], 3))

    def system(self, output, code):
        fake = mock.Mock(returncode=code, stdout=output)
        with mock.patch.object(cu.subprocess, "run", return_value=fake) as run:
            return cu.system_updates({"reyos-reader"}), run

    def test_system_updates(self):
        found, run = self.system("reyos-reader 1 -> 2\nmesa 1 -> 2\nreyos-base 1 -> 2\n", 0)
        self.assertEqual(found, 2)
        self.assertEqual(run.call_args.kwargs["env"]["CHECKUPDATES_DB"], str(self.home / ".cache/reyos/notifier-db"))
        self.assertEqual(self.system("", 2)[0], 0)
        self.assertEqual(self.system("mesa 1 -> 2\n", 1)[0], 0)

    def test_left_lock_is_cleared(self):
        db = self.home / ".cache/reyos/notifier-db"
        db.mkdir(parents=True)
        (db / "db.lck").touch()
        self.system("", 2)
        self.assertFalse((db / "db.lck").exists())


if __name__ == "__main__":
    unittest.main()
