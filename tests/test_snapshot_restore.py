"""reyos-snapshots list/restore: a snapshot is only offered with a kernel that
fits it, and going back puts that kernel in place."""
import sys
sys.dont_write_bytecode = True
import importlib.machinery
import importlib.util
import json
import pathlib
import subprocess
import tempfile
import types
import unittest
from unittest import mock

SCRIPT = (pathlib.Path(__file__).resolve().parents[1]
          / "reyos-packages/reyos-base/files/usr/share/reyos/bin/reyos-snapshots")
loader = importlib.machinery.SourceFileLoader("reyos_snapshots", str(SCRIPT))
S = importlib.util.module_from_spec(importlib.util.spec_from_loader("reyos_snapshots", loader))
loader.exec_module(S)
OLD, NEW = "2026-12-17_10-00-00", "2026-12-24_10-00-00"
REPLACED = "2026-12-24_18-00-00"


def kernel(release):
    head = bytearray(0x400)
    head[0x202:0x206] = b"HdrS"
    head[0x20E:0x210] = (0x100).to_bytes(2, "little")
    return bytes(head[:0x300]) + release.encode() + b" (linux@arch) #1\0"


class SnapshotRestore(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = pathlib.Path(tmp.name)
        self.esp, self.top = self.t / "esp", self.t / "top"
        self.base = self.top / "timeshift-btrfs/snapshots"
        self.kernel(self.esp, "7.3.9-arch1-1", "initrd new")
        (self.esp / "initramfs-linux-fallback.img").write_text("x")
        self.kernel(self.esp / "reyos-snapshots" / OLD, "7.3.8-arch1-1", "initrd old")
        self.snapshot(OLD, "7.3.8-arch1-1")
        self.snapshot(NEW, "7.3.9-arch1-1")
        self.config = {"backup_device_uuid": "u", "btrfs_mode": "true"}
        self.commands, self.timeshift_works = [], True
        (self.t / "home/rey").mkdir(parents=True)

        def run(cmd, **kw):
            self.commands.append(cmd)
            if cmd[:2] == ["timeshift", "--restore"]:
                self.assertTrue((self.t / "db.lck").exists())
            if cmd[:2] == ["timeshift", "--restore"] and self.timeshift_works:
                self.snapshot(REPLACED, "7.3.9-arch1-1", S.PRE_RESTORE + " x")
            listing = "usr/lib/modules/7.3.8-arch1-1/x\nusr/lib/modules/7.3.9-arch1-1/x\n"
            return types.SimpleNamespace(returncode=0, stdout=listing, stderr="")

        class Top(S.TopLevel):
            def __enter__(self):
                self.mounted = True
                return self

            def __exit__(self, *exc):
                pass

        p = mock.patch.object(S.os.path, "ismount", lambda p: True)
        p.start()
        self.addCleanup(p.stop)
        for name, value in {"TOP": self.top, "TopLevel": Top, "run": run, "esp_path": lambda: self.esp,
                            "config": lambda: self.config, "ESP_MARGIN": 0, "PACMAN_LOCK": self.t / "db.lck", "HOME": self.t / "home",
                            "RESTART": self.t / "restart-needed"}.items():
            p = mock.patch.object(S, name, value)
            p.start()
            self.addCleanup(p.stop)

    def kernel(self, folder, release, initrd):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "vmlinuz-linux").write_bytes(kernel(release))
        (folder / "initramfs-linux.img").write_text(initrd)

    def snapshot(self, name, release, comment="Automatic snapshot before system update"):
        modules = self.base / name / "@/usr/lib/modules" / release
        modules.mkdir(parents=True)
        (modules / "vmlinuz").write_bytes(kernel(release))
        (self.base / name / "info.json").write_text(json.dumps({"comments": comment}))

    def initrd(self):
        return (self.esp / "initramfs-linux.img").read_text()

    def test_going_back_brings_the_old_kernel_and_keeps_the_new_one(self):
        self.assertEqual(S.restore(OLD), 0)
        self.assertEqual(S.kernel_release(self.esp / "vmlinuz-linux"), "7.3.8-arch1-1")
        self.assertEqual(self.initrd(), "initrd old")
        self.assertFalse((self.esp / "initramfs-linux-fallback.img").exists())
        kept = self.esp / "reyos-snapshots" / REPLACED
        self.assertEqual((kept / "initramfs-linux.img").read_text(), "initrd new")
        self.assertIn("before restoring", json.loads((kept / "info.json").read_text())["title"])
        self.assertFalse(list(self.esp.glob("*.reyos-new")))
        self.assertTrue((self.t / "restart-needed").exists())

    def test_the_backup_kernel_goes_back_too(self):
        # Also when only the backup kernel was updated.
        saved = self.esp / "reyos-snapshots" / NEW
        self.kernel(saved, "7.3.9-arch1-1", "initrd new")
        for folder, release in ((self.esp, "6.18.68-2-lts"), (saved, "6.18.66-1-lts")):
            (folder / S.BACKUP[0]).write_bytes(kernel(release))
            (folder / S.BACKUP[1]).write_text(release)
        self.assertEqual(S.restore(NEW), 0)
        self.assertEqual((self.esp / S.BACKUP[1]).read_text(), "6.18.66-1-lts")
        self.assertEqual((self.esp / "reyos-snapshots" / REPLACED / S.BACKUP[1]).read_text(), "6.18.68-2-lts")
        self.assertTrue((self.esp / "initramfs-linux-fallback.img").exists())

    def test_the_kernel_stays_when_it_fits_the_snapshot(self):
        self.assertEqual(S.restore(NEW), 0)
        self.assertEqual(self.initrd(), "initrd new")
        self.assertTrue((self.esp / "initramfs-linux-fallback.img").exists())

    def test_nothing_happens_without_a_fitting_kernel_or_name(self):
        self.snapshot("2026-12-01_10-00-00", "7.3.1-arch1-1")
        for name in ("2026-12-01_10-00-00", "2020-01-01_10-00-00", "../../etc", "--delete-all"):
            self.assertEqual(S.restore(name), 1, name)
        self.assertFalse([c for c in self.commands if c[0] == "timeshift"])
        with S.TopLevel("u") as top:
            found = {n: p for n, _, p in S.restorable(top)}
        self.assertEqual(found, {OLD: "", NEW: "", "2026-12-01_10-00-00": "its kernel wasn't kept"})

    def test_the_kernel_stays_when_timeshift_fails(self):
        self.timeshift_works = False
        self.assertEqual(S.restore(OLD), 1)
        self.assertEqual(self.initrd(), "initrd new")
        self.assertFalse(list(self.esp.glob("*.reyos-new")))
        self.assertFalse((self.t / "db.lck").exists())

    def test_nothing_happens_during_an_update(self):
        (self.t / "db.lck").write_text("")
        self.assertEqual(S.restore(OLD), 1)
        self.assertFalse([c for c in self.commands if c[0] == "timeshift"])
        self.assertTrue((self.t / "db.lck").exists())

    def test_a_half_written_initramfs_is_never_used(self):
        (self.esp / "initramfs-linux.img").write_text("")
        self.assertEqual(S.restore(NEW), 1)
        self.kernel(self.esp, "7.3.9-arch1-1", "initrd new")
        with open(self.esp / "vmlinuz-linux", "r+b") as f:
            f.truncate(0x310)
        self.assertEqual(S.restore(NEW), 1)
        self.kernel(self.esp / "reyos-snapshots" / NEW, "7.3.9-arch1-1", "initrd saved")
        self.assertEqual(S.restore(NEW), 0)
        self.assertEqual(self.initrd(), "initrd saved")

    def test_personal_files_are_never_put_back(self):
        home = self.t / "home"
        cfg = {"btrfs_mode": "false"}
        for rules, risky in (([], True), ([f"{home}/rey/**"], False), ([f"{home}/*/**"], False),
                             ([f"+ {home}/rey/**"], True), ([f"+ {home}/rey/.**", f"{home}/rey/**"], True),
                             ([f"{home}/reynaldo/**"], True), ([f"+ {home}/r*/**", f"{home}/rey/**"], True),
                             (["+ /opt/x/**", f"{home}/rey/**"], False)):
            self.assertEqual(bool(S.personal_files_at_risk({**cfg, "exclude": rules, "backup_device_uuid": "u"})), risky, rules)
        (home / "notes.txt").write_text("x")
        for rules, risky in (([f"{home}/*/**"], True), ([f"{home}/**"], False)):
            self.assertEqual(bool(S.personal_files_at_risk({**cfg, "exclude": rules, "backup_device_uuid": "u"})), risky, rules)
        with mock.patch.object(S.os.path, "ismount", lambda p: False):
            self.assertEqual(S.restore(OLD), 1)         # /home inside the system
        self.config["include_btrfs_home_for_restore"] = "true"
        self.assertEqual(S.restore(OLD), 1)
        self.assertFalse([c for c in self.commands if c[0] == "timeshift"])

    def test_a_failed_kernel_swap_is_not_a_success(self):
        with mock.patch.object(S, "use_staged", side_effect=OSError("disk")):
            self.assertEqual(S.restore(OLD), 1)
        self.assertTrue((self.esp / "reyos-snapshots" / OLD / "vmlinuz-linux").exists())

    def test_a_damaged_saved_kernel_is_never_used(self):
        with open(self.esp / "reyos-snapshots" / OLD / "vmlinuz-linux", "r+b") as f:
            f.truncate(0x310)
        self.assertEqual(S.restore(OLD), 1)
        self.assertEqual(self.initrd(), "initrd new")

    def test_a_kernel_that_cannot_be_copied_stops_it_before_the_swap(self):
        with mock.patch.object(S.shutil, "copyfileobj", side_effect=OSError("disk")):
            self.assertRaises(OSError, S.restore, OLD)
        self.assertFalse([c for c in self.commands if c[0] == "timeshift"])
        self.assertFalse(list(self.esp.glob("*.reyos-new")))

    def test_a_full_boot_partition_stops_it_before_any_change(self):
        full = types.SimpleNamespace(f_bavail=0, f_frsize=1)
        with mock.patch.object(S.os, "statvfs", lambda p: full):
            self.assertEqual(S.restore(OLD), 1)
        self.assertFalse([c for c in self.commands if c[0] == "timeshift"])

    def test_rsync_snapshots_need_their_own_boot_files(self):
        self.config = {"backup_device_uuid": "u", "btrfs_mode": "false", "exclude": [f"{self.t}/home/rey/**"]}
        for name, whole in ((OLD, False), (NEW, True)):
            system = self.top / "timeshift/snapshots" / name / "localhost"
            modules = system / "usr/lib/modules/7.3.9-arch1-1"
            modules.mkdir(parents=True)
            (modules / "vmlinuz").write_bytes(kernel("7.3.9-arch1-1"))
            (system / "boot").mkdir()
            if whole:
                self.kernel(system / "boot", "7.3.9-arch1-1", "initrd")
        with mock.patch.object(S, "esp_path", lambda: pathlib.Path("/boot")):
            with S.TopLevel("u", False) as top:
                self.assertEqual([(n, p) for n, _, p in S.restorable(top)],
                                 [(OLD, "its kernel wasn't kept"), (NEW, "")])
            called = []
            with mock.patch.object(S.subprocess, "run", lambda cmd: called.append(cmd)), \
                    mock.patch.object(S.time, "sleep", lambda s: None):
                self.assertEqual(S.restore(OLD), 1)
                self.assertEqual(called, [])
                lock = self.top / "timeshift/snapshots" / NEW / "localhost/var/lib/pacman/db.lck"
                lock.parent.mkdir(parents=True)
                lock.write_text("")
                self.assertEqual(S.restore(NEW), 1)     # still here: it didn't restart
                self.assertEqual(called[0][:4], ["timeshift", "--restore", "--snapshot", NEW])
                self.assertFalse(lock.exists())

    def create(self, timeshift=0, free=100 * 1024 ** 3):
        made = "2026-12-24_19-00-00"

        def run(cmd, **kw):
            self.commands.append(cmd)
            if cmd[:2] == ["timeshift", "--create"]:
                self.assertTrue((self.t / "db.lck").exists())
                if timeshift == 0:
                    self.snapshot(made, "7.3.9-arch1-1", S.MANUAL)
                    lock = self.base / made / "@/var/lib/pacman/db.lck"
                    lock.parent.mkdir(parents=True)
                    lock.write_text("")
            return types.SimpleNamespace(returncode=timeshift, stdout="usr/lib/modules/7.3.9-arch1-1/x\n", stderr="")
        space = types.SimpleNamespace(f_bavail=free, f_frsize=1, f_blocks=10 ** 12)
        with mock.patch.object(S, "run", run), mock.patch.object(S.os, "statvfs", lambda p: space), \
                mock.patch.object(S, "sync_boot_entries", lambda names: self.commands.append(["entries", made in names])):
            code = S.create()
        self.assertEqual((self.t / "db.lck").exists(), self.locked)
        return code, self.base / made

    locked = False

    def test_a_snapshot_made_by_hand_has_its_kernel_and_no_lock(self):
        code, made = self.create()
        self.assertEqual(code, 0)
        self.assertTrue((self.esp / "reyos-snapshots" / made.name / "vmlinuz-linux").exists())
        self.assertFalse((made / "@/var/lib/pacman/db.lck").exists())
        self.assertIn(["entries", True], self.commands)
        self.assertNotEqual(S.MANUAL, S.COMMENT)        # never cleaned up as an automatic one

    def test_no_snapshot_without_space_or_during_an_update(self):
        self.assertEqual(self.create(free=1024 ** 3)[0], 1)
        self.locked = True
        (self.t / "db.lck").write_text("")
        self.assertEqual(self.create()[0], 1)
        self.assertFalse([c for c in self.commands if c[0] == "timeshift"])

    def test_a_failed_snapshot_is_not_a_success(self):
        self.assertEqual(self.create(timeshift=1)[0], 1)

    def test_a_snapshot_whose_kernel_was_not_kept_is_not_a_success(self):
        with mock.patch.object(S, "copy_kernel", lambda *a: None):
            self.assertEqual(self.create()[0], 1)

    def test_no_snapshot_when_personal_files_would_go_back_too(self):
        self.config["include_btrfs_home_for_restore"] = "true"
        self.assertEqual(self.create()[0], 1)
        self.assertFalse([c for c in self.commands if c[0] == "timeshift"])

    def test_the_snapshot_is_taken_before_the_old_kernel_is_deleted(self):
        hooks = SCRIPT.parents[2] / "libalpm/hooks"
        self.assertLess(next(hooks.glob("*reyos-pre-update-snapshot.hook")).name, "10-linux-modules-pre.hook")

    def test_it_says_that_it_can(self):
        self.assertEqual(subprocess.run([sys.executable, str(SCRIPT), "can-restore"]).returncode, 0)
        self.assertEqual(subprocess.run([sys.executable, str(SCRIPT), "can-create"]).returncode, 0)


if __name__ == "__main__":
    unittest.main()
