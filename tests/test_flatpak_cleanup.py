import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

CC = Path(__file__).resolve().parents[1] / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center"
sys.path.insert(0, str(CC))
import flatpak_updates  # noqa: E402

# The laptop's failed VS Code update, 2026-12-04 10:56 ("No space left on device").
LEFTOVER = ".c57b3dc5c105afcb142a8dcb9144b1693fda0063a8a34cc82662af90e6360413-1sYEtZ"
ACTIVE = "c9a25b53d83f8afcb7997b091e64242f1ec7766b7df66622143363f93a8aafac"


class FailedDeploys(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.branch = self.root / "app/com.visualstudio.code/x86_64/stable"
        (self.branch / ACTIVE / "files").mkdir(parents=True)
        (self.branch / "active").symlink_to(ACTIVE)
        (self.branch / LEFTOVER / "files").mkdir(parents=True)
        self.old = time.time() - 7200
        os.utime(self.branch / LEFTOVER, (self.old, self.old))

    def tearDown(self):
        self.tmp.cleanup()

    def test_finds_old_leftover_only(self):
        self.assertEqual(flatpak_updates.failed_deploys(self.root), [self.branch / LEFTOVER])

    def test_recent_leftover_is_kept(self):
        # An update running right now has the same kind of folder.
        self.assertEqual(flatpak_updates.failed_deploys(self.root, now=self.old + 60), [])

    def test_runtime_leftover(self):
        d = self.root / "runtime/org.freedesktop.Sdk/x86_64/25.08" / LEFTOVER
        d.mkdir(parents=True)
        os.utime(d, (self.old, self.old))
        self.assertIn(d, flatpak_updates.failed_deploys(self.root))

    def test_other_names_and_symlinks_ignored(self):
        for name in (".removed", ".c57b-1sYEtZ", "." + "g" * 64 + "-1sYEtZ", ACTIVE):
            d = self.branch / name
            d.mkdir(exist_ok=True)
            os.utime(d, (self.old, self.old))
        link = self.branch / ("." + "a" * 64 + "-abcdef")
        link.symlink_to(self.root)
        self.assertEqual(flatpak_updates.failed_deploys(self.root), [self.branch / LEFTOVER])

    def test_missing_root(self):
        self.assertEqual(flatpak_updates.failed_deploys(self.root / "nothing"), [])

    def test_remove_unused_user(self):
        calls, log = [], []
        with mock.patch.dict(flatpak_updates.SCOPES, {"user": self.root}):
            ok = flatpak_updates.remove_unused_user(lambda cmd: calls.append(cmd) or 0, log.append)
        self.assertTrue(ok)
        self.assertFalse((self.branch / LEFTOVER).exists())
        self.assertTrue((self.branch / ACTIVE).exists())
        self.assertEqual(calls, [["flatpak", "uninstall", "--user", "--unused", "-y", "--noninteractive"]])
        self.assertIn(LEFTOVER, log[0])

    def test_remove_unused_user_failure(self):
        with mock.patch.dict(flatpak_updates.SCOPES, {"user": self.root}):
            self.assertFalse(flatpak_updates.remove_unused_user(lambda cmd: 1, lambda line: None))

    def test_no_user_install(self):
        calls = []
        with mock.patch.dict(flatpak_updates.SCOPES, {"user": self.root / "nothing"}):
            self.assertTrue(flatpak_updates.remove_unused_user(calls.append, lambda line: None))
        self.assertEqual(calls, [])


class UsedBytes(unittest.TestCase):
    def test_hard_links_counted_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            user, system = Path(tmp, "user"), Path(tmp, "system")
            (user / "repo").mkdir(parents=True)
            (user / "repo/obj").write_bytes(b"x" * 1048576)
            (user / "deploy").mkdir()
            os.link(user / "repo/obj", user / "deploy/obj")
            with mock.patch.dict(flatpak_updates.SCOPES, {"user": user, "system": system}):
                once = flatpak_updates.used_bytes()
                self.assertGreaterEqual(once, 1048576)
                self.assertLess(once, 2 * 1048576)
                (user / "repo/obj").unlink()
                (user / "deploy/obj").unlink()
                self.assertLess(flatpak_updates.used_bytes(), 65536)


class AdminRuleMatches(unittest.TestCase):
    def test_same_pattern_in_reyos_admin(self):
        admin = (CC.parent / "bin/reyos-admin").read_text()
        self.assertIn(flatpak_updates.FAILED_DEPLOY_RE.pattern, admin)
        self.assertIn('"clean-flatpak": clean_flatpak', admin)


if __name__ == "__main__":
    unittest.main()
