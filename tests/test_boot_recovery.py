"""Recovery guards: no disk access beyond mocks, no elevated processes."""
from pathlib import Path
import sys
import os
import unittest
from unittest.mock import patch

APP = Path(__file__).resolve().parent.parent / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center"
sys.path.insert(0, str(APP))
import boot_recovery as recovery


class RecoveryTests(unittest.TestCase):
    def test_disk_tree_and_busy_partition(self):
        rows = list(recovery._disk_rows([
            {"name": "/dev/nvme0n1", "type": "disk", "children": [
                {"name": "/dev/nvme0n1p1", "type": "part", "fstype": "vfat",
                 "parttype": recovery.ESP_GUID.upper(), "mountpoints": ["/boot"]},
                {"name": "/dev/nvme0n1p2", "type": "part", "fstype": "ext4",
                 "mountpoints": [None]}]}]))
        self.assertEqual(len(rows), 3)
        self.assertTrue(rows[1]["esp"])
        self.assertIn("In use", rows[1]["state"])
        self.assertIn("Not mounted", rows[2]["state"])

    def test_boot_write_opt_in_is_required(self):
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(recovery, "repair_preflight") as preflight:
            self.assertFalse(recovery.repair_preview_allowed()[0])
            preflight.assert_not_called()

    def test_live_and_other_os_refuse_repair(self):
        with patch.object(recovery, "_is_reyos", return_value=True), \
             patch.object(recovery, "_live", return_value=True):
            self.assertFalse(recovery.repair_preflight()[0])
        with patch.object(recovery, "_is_reyos", return_value=False), \
             patch.object(recovery, "_live", return_value=False):
            self.assertFalse(recovery.repair_preflight()[0])

    def test_mounted_esp_must_match_fstab_device(self):
        root = {"source": "/dev/sda2", "fstype": "btrfs"}
        esp = {"source": "/dev/sda1", "target": "/boot", "fstype": "vfat", "options": "rw"}
        wrong = {"source": "/dev/sdb1"}
        with patch.object(recovery, "_is_reyos", return_value=True), \
             patch.object(recovery, "_live", return_value=False), \
             patch.object(recovery.Path, "is_dir", return_value=True), \
             patch.object(recovery.Path, "exists", return_value=False), \
             patch.object(recovery, "_read", return_value=""), \
             patch.object(recovery, "_findmnt", side_effect=[root, esp, wrong]), \
             patch.object(recovery, "_block_id", side_effect=[2, 1, 3]):
            ok, reason = recovery.repair_preflight()
        self.assertFalse(ok)
        self.assertIn("fstab", reason)

    def test_entry_must_point_at_running_root(self):
        conf = ("timeout: 5\n/Other\n\tcmdline: root=UUID=other\n/+ReyOS\n//linux\n\tprotocol: linux\n"
                "\tcmdline: root=UUID=abc rw rootflags=noatime,subvol=@ quiet\n/ReyOS snapshot (x)\n\tcmdline: root=UUID=abc rootflags=subvol=@snap\n")
        self.assertEqual(recovery._reyos_cmdline(conf), "root=UUID=abc rw rootflags=noatime,subvol=@ quiet")
        snapshot_first = "/ReyOS snapshot (x)\n\tcmdline: root=UUID=abc rootflags=subvol=@snap\n/ReyOS\n\tcmdline: root=UUID=abc rootflags=subvol=@\n"
        self.assertIsNone(recovery._reyos_cmdline(snapshot_first))
        ids = {"/dev/disk/by-uuid/abc": 7, "/dev/disk/by-uuid/other": 9, "/dev/sda2": 7}
        with patch.object(recovery, "_block_id", side_effect=lambda p: ids.get(p)):
            ok = recovery._root_matches
            self.assertTrue(ok("root=UUID=abc rootflags=subvol=@", "/dev/sda2[/@]", 7))
            self.assertTrue(ok("root=UUID=abc rootflags=subvol=/@", "/dev/sda2[/@]", 7))
            self.assertFalse(ok("root=UUID=abc rootflags=subvol=@home", "/dev/sda2[/@]", 7))
            self.assertFalse(ok("root=UUID=abc", "/dev/sda2[/@]", 7))
            self.assertFalse(ok("root=UUID=other", "/dev/sda2", 7))
            self.assertTrue(ok("root=/dev/sda2 rw", "/dev/sda2", 7))
            self.assertFalse(ok("root=UUID=abc root=UUID=other", "/dev/sda2", 7))
            self.assertFalse(ok("rw quiet", "/dev/sda2", 7))
            self.assertFalse(ok("root=UUID=abc", "/dev/sda2", None))
            self.assertFalse(ok("root=sda2", "/dev/sda2", 7))

    @staticmethod
    def entry(title, cmdline, kernel="vmlinuz-linux", module="initramfs-linux.img", key="kernel_path"):
        return (f"{title}\n\tprotocol: linux\n\t{key}: boot():/{kernel}\n"
                f"\tmodule_path: boot():/{module}\n\tcmdline: {cmdline}\n")

    def test_every_replaced_entry_must_be_ours(self):
        E = self.entry
        ids = {"/dev/disk/by-uuid/abc": 7, "/dev/disk/by-uuid/other": 9}
        head = "timeout: 5\n"
        cmd = "root=UUID=abc rw rootflags=subvol=@ quiet"
        ours = E("/ReyOS", cmd)
        lts = E("/ReyOS (LTS kernel, backup)", cmd, "vmlinuz-linux-lts", "initramfs-linux-lts.img")
        fallback = E("/ReyOS (fallback initramfs)", cmd, module="initramfs-linux-fallback.img", key="path")
        snap = E("/ReyOS snapshot (before update)", "root=UUID=abc rw rootflags=subvol=/timeshift-btrfs/snapshots/2026-12-01_10-00-00/@ quiet",
                 "reyos-snapshots/2026-12-01_10-00-00/vmlinuz-linux", "reyos-snapshots/2026-12-01_10-00-00/initramfs-linux.img")
        installer = E("/+ReyOS", cmd)
        after = "/Windows\n\tprotocol: efi\n\tpath: boot():/EFI/Microsoft/Boot/bootmgfw.efi\n"
        with patch.object(recovery, "_block_id", side_effect=lambda p: ids.get(p)):
            mine = lambda conf: recovery._section_is_ours(conf, "/dev/sda2[/@]", 7)
            self.assertTrue(mine(head + ours + lts + fallback + snap + after))
            self.assertTrue(mine(head + installer + after))
            # Another installation, snapshot first, missing options, nested children.
            self.assertFalse(mine(head + ours + E("/ReyOS (second installation)", "root=UUID=other rootflags=subvol=@")))
            self.assertFalse(mine(head + snap + ours))
            self.assertFalse(mine(head + "/ReyOS\n\tprotocol: linux\n" + lts))
            self.assertFalse(mine(head + after))
            self.assertFalse(mine(head + "/+ReyOS\n" + E("//linux", cmd)))
            self.assertFalse(mine(head + installer + "//Windows\n\tprotocol: efi\n"))
            # Custom entries the generator would discard.
            self.assertFalse(mine(head + ours + E("/ReyOS (custom kernel)", cmd, "vmlinuz-linux-zen", "initramfs-linux-zen.img")))
            self.assertFalse(mine(head + E("/ReyOS", cmd, "vmlinuz-linux-zen")))
            self.assertFalse(mine(head + ours.replace("\tcmdline", "\tmodule_path: boot():/amd-ucode.img\n\tcmdline")))
            self.assertFalse(mine(head + ours.replace("protocol: linux", "protocol: efi")))
            # Entry-specific command lines the generator would overwrite.
            self.assertFalse(mine(head + ours + E("/ReyOS (LTS kernel, backup)", cmd + " nomodeset",
                                                  "vmlinuz-linux-lts", "initramfs-linux-lts.img")))
            self.assertFalse(mine(head + ours + snap.replace(" quiet", " quiet nomodeset")))

    def test_generator_copied_cmdline_and_bounds(self):
        ids = {"/dev/disk/by-uuid/abc": 7}
        good = self.entry("/ReyOS", "root=UUID=abc rootflags=subvol=@")
        with patch.object(recovery, "_block_id", side_effect=lambda p: ids.get(p)):
            mine = lambda conf: recovery._section_is_ours(conf, "/dev/sda2[/@]", 7)
            # Unindented option line after the section: generator would leave it behind.
            self.assertFalse(mine(good + "cmdline: root=UUID=abc rootflags=subvol=@\n"))
            # Comments and blank lines before the next system are fine.
            self.assertTrue(mine(good + "\ncomment: next system\n/Windows\n\tprotocol: efi\n"))

    def test_only_generator_snapshots_may_differ(self):
        E = self.entry
        ids = {"/dev/disk/by-uuid/abc": 7}
        good = E("/ReyOS", "root=UUID=abc rw rootflags=subvol=@ quiet")
        files = ("reyos-snapshots/2026-12-01_10-00-00/vmlinuz-linux", "reyos-snapshots/2026-12-01_10-00-00/initramfs-linux.img")
        other = ("reyos-snapshots/2026-11-01_10-00-00/vmlinuz-linux", "reyos-snapshots/2026-11-01_10-00-00/initramfs-linux.img")
        with patch.object(recovery, "_block_id", side_effect=lambda p: ids.get(p)):
            mine = lambda conf: recovery._section_is_ours(conf, "/dev/sda2[/@]", 7)
            self.assertFalse(mine(good + E("/ReyOS (pre-snapshot test)", "root=UUID=abc rootflags=subvol=@other")))
            self.assertFalse(mine(good + E("/ReyOS snapshot (x)", "root=UUID=abc rootflags=subvol=@other", *files)))
            ok_cmd = "root=UUID=abc rw rootflags=subvol=/timeshift-btrfs/snapshots/2026-12-01_10-00-00/@ quiet"
            self.assertTrue(mine(good + E("/ReyOS snapshot (Dec 1 10:00)", ok_cmd, *files)))
            self.assertFalse(mine(good + E("/ReyOS snapshot (Dec 1 10:00)", ok_cmd)))   # not snapshot files
            self.assertFalse(mine(good + E("/ReyOS snapshot (Dec 1 10:00)", ok_cmd, *other)))  # A's kernel, B's subvolume

    def test_conflicting_subvolume_selectors_refuse(self):
        ids = {"/dev/disk/by-uuid/abc": 7}
        good = "/ReyOS\n\tcmdline: root=UUID=abc rootflags=subvol=@\n"
        snap = "/ReyOS snapshot (x)\n\tcmdline: root=UUID=abc rootflags=subvol=/timeshift-btrfs/snapshots/2026-12-01_10-00-00/@,subvol=@other\n"
        with patch.object(recovery, "_block_id", side_effect=lambda p: ids.get(p)):
            mine = lambda conf: recovery._section_is_ours(conf, "/dev/sda2[/@]", 7)
            self.assertFalse(mine(good + snap))
            self.assertFalse(mine("/ReyOS\n\tcmdline: root=UUID=abc rootflags=subvol=@ rootflags=subvol=@other\n"))
            self.assertFalse(mine("/ReyOS\n\tcmdline: root=UUID=abc rootflags=subvol=@,subvolid=5\n"))
            self.assertFalse(mine("/ReyOS\n\tcmdline: root=UUID=abc rootflags=subvol=@ rootflags=compress=zstd\n"))

    def test_readiness_uses_whole_entry(self):
        entry = ("/ReyOS Recovery\n\tprotocol: linux\n\tpath: boot():/reyos-recovery-0123456789abcdef/vmlinuz\n"
                 "\tmodule_path: boot():/reyos-recovery-0123456789abcdef/initramfs.img\n\tcmdline: reyos.recovery=1\n")
        self.assertEqual(recovery.recovery_entry(entry)[0], "reyos-recovery-0123456789abcdef")
        with self.assertRaises(ValueError):
            recovery.recovery_entry(entry + "//Other OS\n\tprotocol: efi\n")
        with self.assertRaises(ValueError):
            recovery.recovery_entry(entry + "\n//Other OS\n\tprotocol: efi\n")
        extra = entry + "\tmodule_path: boot():/missing.img\n"
        with self.assertRaises(ValueError):
            recovery.recovery_entry(extra)
        with patch.object(recovery.os, "access", return_value=True), \
             patch.object(recovery, "_live", return_value=False), \
             patch.object(recovery, "_is_reyos", return_value=True), \
             patch.object(recovery, "_boot_unreadable", return_value=False), \
             patch.object(recovery, "_read", return_value=extra), \
             patch.object(recovery.Path, "is_file", return_value=True):
            self.assertFalse(recovery.internal_recovery_status()["ready"])
        def status(read, esp_ok):
            with patch.object(recovery.os, "access", return_value=True), \
                 patch.object(recovery, "_live", return_value=False), \
                 patch.object(recovery, "_is_reyos", return_value=True), \
                 patch.object(recovery, "_boot_unreadable", return_value=False), \
                 patch.object(recovery, "_read", return_value=read), \
                 patch.object(recovery, "_boot_is_installed_esp", return_value=(esp_ok, "")), \
                 patch.object(recovery.Path, "is_file", return_value=True), \
                 patch.object(recovery.Path, "stat", return_value=type("S", (), {"st_size": 1})()):
                return recovery.internal_recovery_status()["ready"]
        self.assertTrue(status(entry, True))
        self.assertFalse(status(entry, False))   # not this install's mounted ESP

    def test_admin_only_boot_is_unverified_not_missing(self):
        with patch.object(recovery.os, "access", return_value=True), \
             patch.object(recovery, "_live", return_value=False), \
             patch.object(recovery, "_is_reyos", return_value=True), \
             patch.object(recovery, "_boot_unreadable", return_value=True):
            info = recovery.internal_recovery_status()
        self.assertTrue(info["available"])
        self.assertFalse(info["ready"])
        self.assertTrue(info["unverified"])
        self.assertIn("administrators", info["message"])

    def test_readiness_esp_must_be_installed_one(self):
        mounted = {"source": "/dev/sdb1", "target": "/boot", "fstype": "vfat", "options": "ro"}
        fstab = {"source": "/dev/sda1"}
        with patch.object(recovery, "_findmnt", side_effect=[mounted, fstab]), \
             patch.object(recovery, "_block_id", side_effect=lambda p: {"/dev/sdb1": 2, "/dev/sda1": 1}.get(p)):
            self.assertFalse(recovery._boot_is_installed_esp()[0])
        with patch.object(recovery, "_findmnt", side_effect=[mounted, {"source": "/dev/sdb1"}]), \
             patch.object(recovery, "_block_id", return_value=2), \
             patch.object(recovery, "_run", return_value=type("R", (), {"returncode": 0, "stdout": recovery.ESP_GUID})()):
            self.assertTrue(recovery._boot_is_installed_esp()[0])          # read-only is fine for status

    def test_partition_manager_uses_argv_not_shell(self):
        with patch.object(recovery.shutil, "which", return_value="/usr/bin/partitionmanager"), \
             patch.object(recovery.subprocess, "Popen") as launch:
            self.assertTrue(recovery.open_partition_manager()[0])
            launch.assert_called_once_with(["/usr/bin/partitionmanager"], start_new_session=True)

    def test_incomplete_diagnostics_never_claim_health(self):
        with patch.object(recovery, "_json", return_value={}), \
             patch.object(recovery, "_run", return_value=None), \
             patch.object(recovery, "_is_reyos", return_value=False), \
             patch.object(recovery, "_live", return_value=True):
            report = recovery.diagnostics()
        self.assertEqual(report["devices"], [])
        self.assertFalse(report["repairEligible"])
        self.assertIn("unavailable", " ".join(report["notes"]))

    def test_partition_manager_missing_does_not_install(self):
        with patch.object(recovery.shutil, "which", return_value=None), \
             patch.object(recovery.subprocess, "Popen") as launch:
            self.assertFalse(recovery.open_partition_manager()[0])
            launch.assert_not_called()



class ImageValidation(unittest.TestCase):
    def test_kernel_image_header_and_length(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            k = Path(tmp)/"vmlinuz"
            head = bytearray(0x210)
            head[0x1F1] = 3                                      # setup sectors
            head[0x1F4:0x1F8] = (1000).to_bytes(4, "little")      # 16-byte paragraphs
            head[0x202:0x206] = b"HdrS"
            full = (3 + 1) * 512 + 1000 * 16
            k.write_bytes(bytes(head) + b"\0" * (full - len(head)))
            self.assertTrue(recovery.kernel_image_ok(k))
            k.write_bytes(bytes(head) + b"\0" * (full - len(head) - 1))   # one byte short
            self.assertFalse(recovery.kernel_image_ok(k))
            k.write_bytes(b"")
            self.assertFalse(recovery.kernel_image_ok(k))
            self.assertFalse(recovery.kernel_image_ok(Path(tmp)/"absent"))

    def test_initramfs_check_fails_closed(self):
        from unittest import mock
        with mock.patch.object(recovery.subprocess, "run", side_effect=OSError(2, "no lsinitcpio")):
            self.assertFalse(recovery.initramfs_ok("/boot/initramfs-linux.img"))

if __name__ == "__main__":
    unittest.main()
