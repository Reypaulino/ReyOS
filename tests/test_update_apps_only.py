"""`reyos-channel apps` against a real pacman with its own root and repositories."""
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "reyos-packages"
CHANNEL = ROOT / "reyos-update-channel/files/usr/bin/reyos-channel"
SNAPSHOT = ROOT / "reyos-base/files/usr/share/reyos/bin/reyos-pre-update-snapshot.sh"
SUDOERS = ROOT / "reyos-update-channel/files/etc/sudoers.d/reyos-update-channel"


def apps(path):
    return set(re.search(r'APPS="([^"]*)"', path.read_text()).group(1).split())


class Lists(unittest.TestCase):
    def test_same_apps_as_the_snapshot_rule(self):
        self.assertEqual(apps(CHANNEL), apps(SNAPSHOT) - {"reyos-update-channel"})

    def test_no_password(self):
        self.assertIn("/usr/bin/reyos-channel apps --yes", SUDOERS.read_text())


@unittest.skipUnless(shutil.which("pacman") and shutil.which("repo-add") and shutil.which("fakeroot"), "needs pacman")
class AppsOnly(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = pathlib.Path(tmp.name)
        self.clock = int(time.time()) - 1000
        for d in ("root", "db", "cache", "reyos", "core", "hooks"):
            (self.t / d).mkdir()
        self.conf = self.t / "pacman.conf"
        self.conf.write_text(
            f"[options]\nRootDir = {self.t}/root\nDBPath = {self.t}/db\nCacheDir = {self.t}/cache\n"
            f"LogFile = {self.t}/log\nHookDir = {self.t}/hooks\nArchitecture = x86_64\nSigLevel = Never\n"
            f"[reyos-local]\nServer = file://{self.t}/reyos\n[core]\nServer = file://{self.t}/core\n")
        text = CHANNEL.read_text()
        for old, new in (("PACMAN_CONF=/etc/pacman.conf", f"PACMAN_CONF={self.conf}"),
                         ("    pacman -S ", f"    pacman --config {self.conf} -S "),
                         ("$(LC_ALL=C pacman -S ", f"$(LC_ALL=C pacman --config {self.conf} -S ")):
            self.assertIn(old, text)
            text = text.replace(old, new)
        (self.t / "channel").write_text(text)
        self.publish("core", "lib", "1")
        for name in ("reyos-connect", "reyos-reader", "reyos-base", "reyos-update-channel"):
            self.publish("reyos", name, "1")
        self.run_("pacman", "--config", self.conf, "-Sy", "--noconfirm", "lib", "reyos-connect", "reyos-base",
                  "reyos-update-channel")

    def run_(self, *cmd, check=True):
        out = subprocess.run(["fakeroot", *map(str, cmd)], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        if check:
            self.assertEqual(out.returncode, 0, out.stdout)
        return out

    def publish(self, repo, name, version, depends=()):
        d = self.t / "build"
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir()
        (d / ".PKGINFO").write_text(f"pkgname = {name}\npkgver = {version}-1\npkgdesc = x\nbuilddate = 1\nsize = 1\narch = any\n"
                                    + "".join(f"depend = {x}\n" for x in depends))
        (d / "usr").mkdir()
        (d / "usr" / name).write_text(version)
        pkg = self.t / repo / f"{name}-{version}-1-any.pkg.tar.gz"
        subprocess.run(["tar", "-czf", pkg, "-C", d, ".PKGINFO", "usr"], check=True)
        db = "reyos-local" if repo == "reyos" else repo
        subprocess.run(["repo-add", "-q", self.t / repo / f"{db}.db.tar.gz", pkg], check=True, capture_output=True)
        # pacman takes a database from the same second for unchanged.
        self.clock += 10
        os.utime(self.t / repo / f"{db}.db.tar.gz", (self.clock, self.clock))

    def update(self):
        # REYOS_CHANNEL_UNIT: already "in the service", so no systemd here.
        return self.run_("env", "REYOS_CHANNEL_UNIT=1", "bash", self.t / "channel", "apps", "--yes", check=False)

    def versions(self):
        out = self.run_("pacman", "--config", self.conf, "-Q").stdout
        return dict(line.split() for line in out.splitlines())

    def test_only_installed_apps(self):
        self.publish("core", "lib", "2")
        for name in ("reyos-connect", "reyos-reader", "reyos-base", "reyos-update-channel"):
            self.publish("reyos", name, "2")
        core = (self.t / "db/sync/core.db").read_bytes()
        out = self.update()
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertEqual(self.versions(), {"lib": "1-1", "reyos-connect": "2-1", "reyos-base": "1-1", "reyos-update-channel": "1-1"})
        self.assertEqual((self.t / "db/sync/core.db").read_bytes(), core)
        out = self.update()
        self.assertEqual(out.returncode, 0)
        self.assertIn("up to date", out.stdout)

    def refused(self):
        before = self.versions()
        out = self.update()
        self.assertEqual(out.returncode, 3, out.stdout)
        self.assertIn("nothing was changed", out.stdout)
        self.assertEqual(self.versions(), before)

    def test_app_needing_a_newer_system(self):
        self.publish("reyos", "reyos-connect", "2", ["lib>=2"])
        self.refused()  # not even known to the old list
        self.publish("core", "lib", "2")
        self.run_("pacman", "--config", self.conf, "-Sy")
        self.refused()  # known: it would be pulled in alone

    def test_app_needing_the_update_channel(self):
        self.publish("reyos", "reyos-update-channel", "2")
        self.publish("reyos", "reyos-connect", "2", ["reyos-update-channel>=2"])
        self.refused()

    def test_app_needing_a_system_part_of_reyos(self):
        self.publish("reyos", "reyos-base", "2")
        self.publish("reyos", "reyos-connect", "2", ["reyos-base>=2"])
        self.refused()

    def test_new_reyos_dependency(self):
        self.publish("reyos", "reyos-connect", "2", ["reyos-reader"])
        self.assertEqual(self.update().returncode, 0)
        self.assertEqual(self.versions()["reyos-reader"], "1-1")

    def test_ignored_package(self):
        self.conf.write_text(self.conf.read_text().replace("SigLevel", "IgnorePkg = reyos-connect\nSigLevel"))
        self.publish("reyos", "reyos-connect", "2")
        self.assertEqual(self.update().returncode, 0)
        self.assertEqual(self.versions()["reyos-connect"], "1-1")

    def test_repository_missing_or_offline(self):
        self.publish("reyos", "reyos-connect", "2")
        (self.t / "reyos").rename(self.t / "gone")
        self.assertNotEqual(self.update().returncode, 0)
        self.assertEqual(self.versions()["reyos-connect"], "1-1")
        self.conf.write_text(self.conf.read_text().replace("[reyos-local]", "[other]"))
        self.assertNotEqual(self.update().returncode, 0)


if __name__ == "__main__":
    unittest.main()
