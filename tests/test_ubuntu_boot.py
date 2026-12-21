"""Synthetic EFI/GRUB/menu fixtures only; no real mounts, block writes or pkexec."""
import contextlib
import hashlib
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center"
sys.path.insert(0, str(APP))
import ubuntu_boot as ub

PART = "a1234567-1234-5678-abcd-123456789abc"
FSID = "b1234567-1234-5678-abcd-123456789abc"
CONF = b"timeout: 5\ndefault_entry: 1\n/ReyOS\n    protocol: linux\n    path: boot():/vmlinuz-linux\n    module_path: boot():/initramfs-linux.img\n    cmdline: root=UUID=abc rw\n/Windows\n    protocol: efi_chainload\n    image_path: boot():/EFI/Microsoft/Boot/bootmgfw.efi\n"


def efi_binary(machine=0x8664, subsystem=10):
    data = bytearray(1024)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3c, 128)
    data[128:132] = b"PE\x00\x00"
    struct.pack_into("<H", data, 132, machine)
    struct.pack_into("<H", data, 148, 240)
    struct.pack_into("<H", data, 152, 0x20B)
    struct.pack_into("<H", data, 220, subsystem)
    return data


def create_loader(root, uuid=FSID):
    directory = root / "EFI" / "ubuntu"
    directory.mkdir(parents=True)
    (directory / "shimx64.efi").write_bytes(efi_binary())
    (directory / "grubx64.efi").write_bytes(efi_binary())
    (directory / "grub.cfg").write_text(f"search.fs_uuid {uuid} root hd0,gpt4\nset prefix=($root)'/boot/grub'\nconfigfile $prefix/grub.cfg\n")


def rows():
    return [
        {"name": "/dev/sda", "type": "disk", "rm": False, "hotplug": False},
        {"name": "/dev/sda1", "type": "part", "pkname": "/dev/sda",
         "parttype": ub.boot.ESP_GUID, "partuuid": PART, "fstype": "vfat",
         "rm": False, "hotplug": False, "mountpoints": ["/boot"], "uuid": "ABCD-1234"},
        {"name": "/dev/root", "type": "part", "pkname": "/dev/sda", "rm": False, "hotplug": False,
         "fstype": "btrfs", "uuid": "c1234567-1234-5678-abcd-123456789abc", "partuuid": "d1234567-1234-5678-abcd-123456789abc"},
        {"name": "/dev/sda4", "type": "part", "pkname": "/dev/sda", "rm": False, "hotplug": False, "fstype": "ext4", "uuid": FSID}
    ]


class MenuTests(unittest.TestCase):
    def test_append_preserves_every_original_byte_and_default(self):
        output = ub.menu_plan(CONF, {"partuuid": PART})
        self.assertTrue(output.startswith(CONF))
        self.assertEqual(output.count(b"default_entry: 1"), 1)
        self.assertIn(f"guid({PART}):/EFI/ubuntu/shimx64.efi".encode(), output)
        self.assertEqual(output.count(b"/Ubuntu (existing EFI loader)"), 1)
        self.assertIsNone(ub.menu_plan(output, {"partuuid": PART}))

    def test_existing_manual_entry_never_replaced(self):
        manual = CONF + b"/Ubuntu 24.04\n    protocol: efi\n    path: boot():/EFI/ubuntu/grubx64.efi\n"
        self.assertIsNone(ub.menu_plan(manual, {"partuuid": PART}))

    def test_reject_invalid_defaults_custom_config_or_injected_guid(self):
        for original in (CONF.replace(b"default_entry: 1", b"default_entry: -1"),
                         CONF.replace(b"default_entry: 1", b"default_entry: 9"),
                         b"include: /other.conf\n" + CONF):
            with self.assertRaises(ub.Refused):
                ub.menu_plan(original, {"partuuid": PART})
        with self.assertRaises(ub.Refused):
            ub.menu_plan(CONF, {"partuuid": PART + "\n/ReyOS"})

    def test_existing_reyos_generator_preserves_appended_ubuntu_entry(self):
        path = ROOT / "reyos-packages/reyos-boot/files/usr/share/reyos/bin/reyos-limine-entries"
        loader = importlib.machinery.SourceFileLoader("ub_test_generator", str(path))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        gen = importlib.util.module_from_spec(spec)
        loader.exec_module(gen)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            esp = root / "boot"
            esp.mkdir()
            conf = esp / "limine.conf"
            conf.write_bytes(ub.menu_plan(CONF, {"partuuid": PART}))
            for name in ("vmlinuz-linux", "initramfs-linux.img", "vmlinuz-linux-lts", "initramfs-linux-lts.img"):
                (esp / name).write_bytes(b"fixture")
            self.assertEqual(gen.main(["--root", tmp]), 0)
            result = conf.read_text()
            self.assertIn("/Ubuntu (existing EFI loader)", result)
            self.assertIn(f"guid({PART}):/EFI/ubuntu/shimx64.efi", result)
            self.assertIn("/Windows", result)
            self.assertIn("default_entry: 1", result)

    def test_crlf_and_missing_final_newline(self):
        original = CONF.replace(b"\n", b"\r\n").rstrip(b"\r\n")
        output = ub.menu_plan(original, {"partuuid": PART})
        self.assertTrue(output.startswith(original + b"\r\n"))
        self.assertNotIn(b"\n", output.replace(b"\r\n", b""))


class ProbeTests(unittest.TestCase):
    def test_supported_grub_stub_forms(self):
        tail = "set prefix=($root)'/boot/grub'\nconfigfile $prefix/grub.cfg\n"
        self.assertEqual(ub.grub_target(f"search.fs_uuid {FSID} root hd0,gpt4\n{tail}".encode()), FSID)
        self.assertEqual(ub.grub_target(f"search.fs_uuid {FSID} root\n{tail}".encode()), FSID)
        self.assertEqual(ub.grub_target(f"search --no-floppy --fs-uuid --set=root {FSID}\n{tail}".encode()), FSID)
        self.assertEqual(ub.grub_target(f"search.fs_uuid {FSID} root\n{tail}".replace("\n", "\r\n").encode()), FSID)
        # Btrfs @ subvolume and separate /boot partition prefixes.
        for prefix in ("'/@/boot/grub'", "'/grub'"):
            self.assertEqual(ub.grub_target(f"search.fs_uuid {FSID} root\nset prefix=($root){prefix}\nconfigfile $prefix/grub.cfg\n".encode()), FSID)
        for stub in (b"configfile /boot/grub/grub.cfg",
                     f"search.fs_uuid {FSID} root\n".encode(),
                     f"search.fs_uuid {FSID} root\nsearch.fs_uuid {PART} root\n{tail}".encode(),
                     f"search.fs_uuid {FSID} root\n{tail}insmod part_gpt\n".encode(),
                     f"search.fs_uuid {FSID} root\nset root=(hd1,gpt2)\nconfigfile $prefix/grub.cfg\n".encode(),
                     f"search.fs_uuid {FSID} root\nset prefix=(hd1,gpt9)/boot/grub\nconfigfile $prefix/grub.cfg\n".encode(),
                     f"search.fs_uuid {FSID} root\nset prefix=($root)'/boot/grub'\nconfigfile /other.cfg\n".encode(),
                     f"search.fs_uuid {FSID} other\n{tail}".encode(),
                     # Single quotes keep $root/$prefix literal in GRUB.
                     f"search.fs_uuid {FSID} root\nset prefix='($root)/boot/grub'\nconfigfile $prefix/grub.cfg\n".encode(),
                     f"search.fs_uuid {FSID} root\n{tail.replace('$prefix/grub.cfg', chr(39) + '$prefix/grub.cfg' + chr(39))}".encode(),
                     f"search.fs_uuid {FSID} root\nset prefix=\\$root/boot/grub\nconfigfile $prefix/grub.cfg\n".encode(),
                     f"search.fs_uuid {FSID} root\nset prefix=($root)'/boot/grub'\nconfigfile \\$prefix/grub.cfg\n".encode(),
                     f"search.fs_uuid '{FSID}' root\n{tail}".encode(),
                     f"search.fs_uuid {FSID} root # x\n{tail}".encode(),
                     b"\xff\n",
                     # Unicode/ASCII control whitespace Python strips but GRUB does not.
                     f"search.fs_uuid\u00a0{FSID} root\n{tail}".encode(),
                     f"search.fs_uuid {FSID} root\x0b\n{tail}".encode(),
                     f"search.fs_uuid {FSID} root\u2028{tail}".encode(),
                     f"search.fs_uuid {FSID} root\x1c{tail}".encode(),
                     f"search.fs_uuid {FSID} root\r{tail}".encode()):
            with self.assertRaises(ub.Refused, msg=stub):
                ub.grub_target(stub)

    def test_x64_efi_validation_hash_and_no_sym_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "shimx64.efi"
            path.write_bytes(efi_binary())
            self.assertEqual(ub.pe_digest(path), hashlib.sha256(path.read_bytes()).hexdigest())
            for data in (b"MZ", efi_binary(machine=0xaa64), efi_binary(subsystem=3)):
                path.write_bytes(data)
                with self.assertRaises(ub.Refused):
                    ub.pe_digest(path)
            path.unlink()
            path.symlink_to("/dev/null")
            with self.assertRaises(OSError):
                ub.pe_digest(path)

    def test_valid_loader_missing_uuid_duplicate_and_reyos_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); create_loader(root)
            inventory = rows()
            target_ids = lambda _: 4
            record = ub.probe_loader(root, inventory[1], inventory, 2, block_id=target_ids)
            self.assertEqual(record["rootDevice"], "/dev/sda4")
            self.assertEqual(record["partuuid"], PART)
            for inv, root_id in ((inventory[:2], 2), (inventory + [dict(inventory[3], name="/dev/sdb4")], 2),
                                 (inventory, 4)):
                with self.assertRaises(ub.Refused):
                    ub.probe_loader(root, inventory[1], inv, root_id, block_id=target_ids)
            (root / "EFI/ubuntu/shimx64.efi").unlink()
            with self.assertRaises(OSError):
                ub.probe_loader(root, inventory[1], inventory, 2, block_id=target_ids)

    def test_candidate_inventory_excludes_usb_and_duplicate_partuuid(self):
        inventory = rows()
        self.assertEqual(ub.esp_rows(inventory), [inventory[1]])
        with self.assertRaises(ub.Refused):
            ub.esp_rows(inventory + [dict(inventory[1], name="/dev/sda2")])
        inventory[0]["hotplug"] = True
        with self.assertRaises(ub.Refused):
            ub.esp_rows(inventory)

    def _scan_env(self, root, conf, order=None, ident=None):
        ident = ident or {}
        mapping = {"/dev/root": 2, "/dev/sda4": 4, "/dev/sda1": 1}
        inventory = rows()
        inventory[1]["partuuid"] = ident.get("esp_part", PART)
        inventory[1]["uuid"] = ident.get("esp_uuid", "ABCD-1234")
        inventory[2]["uuid"] = ident.get("root_uuid", inventory[2]["uuid"])
        inventory[2]["partuuid"] = ident.get("root_part", inventory[2]["partuuid"])
        if "root_dev" in ident:
            mapping["/dev/root"] = ident["root_dev"]
        subvol = ident.get("subvol", "/@")
        order = order if order is not None else []

        def findmnt(_flag, point):
            return {"source": "/dev/root[" + subvol + "]"} if point == "/" else {"source": "/dev/sda1"}

        def preflight():
            order.append("preflight")
            return True, ""

        def destination(*_):
            order.append("destination")
            return {"bootDevice": 1, "bootInode": 2}
        return contextlib.ExitStack(), [
            patch.object(ub, "CONF", conf), patch.object(ub.boot, "repair_preflight", side_effect=preflight),
            patch.object(ub, "secure_boot_off", return_value=True), patch.object(ub.boot, "_findmnt", side_effect=findmnt),
            patch.object(ub.boot, "_block_id", side_effect=mapping.get), patch.object(ub, "lsblk_rows", return_value=inventory),
            patch.object(ub, "esp_view", side_effect=lambda _row: contextlib.nullcontext(root)),
            patch.object(ub, "destination_safe", side_effect=destination)]

    def _scan(self, root, conf, order=None, ident=None):
        stack, patches = self._scan_env(root, conf, order, ident)
        with stack:
            for item in patches:
                stack.enter_context(item)
            return ub.scan()

    def test_complete_scan_creates_token_without_writes_and_secure_boot_refuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); create_loader(root)
            conf = root / "limine.conf"; conf.write_bytes(CONF)
            order = []
            report, before, after = self._scan(root, conf, order)
            self.assertEqual(report["state"], "ready")
            self.assertTrue(ub.TOKEN.fullmatch(report["token"]))
            self.assertEqual(before, CONF)
            self.assertTrue(after.startswith(CONF))
            self.assertEqual(conf.read_bytes(), CONF)
            # Destination is verified before the preflight reads anything in /boot.
            self.assertEqual(order[:2], ["destination", "preflight"])
            stack, patches = self._scan_env(root, conf)
            with stack:
                for item in patches:
                    stack.enter_context(item)
                with patch.object(ub, "secure_boot_off", return_value=False):
                    with self.assertRaises(ub.Refused):
                        ub.scan()
            self.assertEqual(conf.read_bytes(), CONF)

    def test_unsafe_destination_refused_before_preflight(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); create_loader(root)
            conf = root / "limine.conf"; conf.write_bytes(CONF)
            with patch.object(ub, "destination_safe", side_effect=ub.Refused("unsafe")), \
                    patch.object(ub.boot, "repair_preflight") as preflight, patch.object(ub, "CONF", conf):
                with self.assertRaises(ub.Refused):
                    ub.scan()
            preflight.assert_not_called()

    def test_token_binds_destination_and_running_root_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); create_loader(root)
            conf = root / "limine.conf"; conf.write_bytes(CONF)
            base = self._scan(root, conf)[0]["token"]
            self.assertEqual(self._scan(root, conf)[0]["token"], base)
            for ident in ({"esp_part": "e1234567-1234-5678-abcd-123456789abc"}, {"esp_uuid": "FFFF-0000"},
                          {"root_uuid": "f1234567-1234-5678-abcd-123456789abc"}, {"subvol": "/@other"},
                          {"root_part": "e7654321-1234-5678-abcd-123456789abc"}, {"root_dev": 7}):
                self.assertNotEqual(self._scan(root, conf, ident=ident)[0]["token"], base, ident)

    def test_private_view_never_mounts_without_namespace(self):
        row = dict(rows()[1], mountpoints=[None])
        with patch.object(ub.boot, "_block_id", return_value=os.makedev(8, 1)), patch.object(ub, "_private_namespace", return_value=False), patch.object(ub.boot, "_run") as run:
            with self.assertRaises(ub.Refused):
                with ub.esp_view(row):
                    pass
            run.assert_not_called()

    def test_private_mount_is_read_only_and_unmounted_on_probe_error(self):
        row = dict(rows()[1], mountpoints=[None])
        device = os.makedev(8, 1)
        with tempfile.TemporaryDirectory() as tmp:
            mount = Path(tmp) / "private"
            mount.mkdir()
            with patch.object(ub, "_private_namespace", return_value=True), patch.object(ub.boot, "_block_id", return_value=device), patch.object(ub.Path, "is_dir", return_value=True), patch.object(ub.Path, "iterdir", return_value=iter(())), patch.object(ub.tempfile, "mkdtemp", return_value=str(mount)), patch.object(ub.boot, "_run", return_value=SimpleNamespace(returncode=0)) as run, patch.object(ub.boot, "_findmnt", return_value={"target": str(mount), "source": "/dev/sda1", "fstype": "vfat", "options": "ro,nodev,nosuid,noexec"}):
                with self.assertRaisesRegex(RuntimeError, "fixture"):
                    with ub.esp_view(row) as path:
                        self.assertEqual(path, mount)
                        raise RuntimeError("fixture")
                commands = [call.args[0] for call in run.call_args_list]
                self.assertEqual(len(commands), 2)
                options = commands[0][commands[0].index("-o") + 1].split(",")
                self.assertTrue({"ro", "nodev", "nosuid", "noexec"} <= set(options))
                self.assertEqual(commands[0][0], "/usr/bin/mount")
                self.assertEqual(commands[1][0], "/usr/bin/umount")

    def test_mounted_esp_read_through_private_read_only_bind(self):
        row = rows()[1]
        device = os.makedev(8, 1)
        with tempfile.TemporaryDirectory() as tmp:
            view = Path(tmp) / "view"; view.mkdir()
            def findmnt(_flag, target):
                if target == "/boot":
                    return {"target": "/boot", "source": "/dev/sda1", "fstype": "vfat", "options": "rw"}
                return {"target": str(view), "source": "/dev/sda1", "fstype": "vfat", "options": "ro,nodev,nosuid,noexec"}
            with patch.object(ub, "_private_namespace", return_value=True), patch.object(ub.boot, "_block_id", return_value=device), \
                    patch.object(ub.tempfile, "mkdtemp", return_value=str(view)), patch.object(ub, "_mounts_below", return_value=[]), \
                    patch.object(ub.boot, "_run", return_value=SimpleNamespace(returncode=0)) as run, patch.object(ub.boot, "_findmnt", side_effect=findmnt):
                with ub.esp_view(row) as path:
                    self.assertEqual(path, view, "never the writable /boot itself")
                mount = run.call_args_list[0].args[0]
                self.assertIn("--bind", mount)
                self.assertNotIn("--rbind", mount)
                self.assertEqual(mount[-2:], ["/boot", str(view)])
                self.assertEqual(run.call_args_list[1].args[0][0], "/usr/bin/umount")
            # Not verifiably read-only, or something mounted inside: refused, still unmounted.
            for options, below in (("rw,nodev,nosuid,noexec", []), ("ro,nodev,nosuid,noexec", [str(view) + "/EFI"])):
                def findmnt2(_flag, target, options=options):
                    if target == "/boot":
                        return {"target": "/boot", "source": "/dev/sda1", "fstype": "vfat"}
                    return {"target": str(view), "source": "/dev/sda1", "fstype": "vfat", "options": options}
                with patch.object(ub, "_private_namespace", return_value=True), patch.object(ub.boot, "_block_id", return_value=device), \
                        patch.object(ub.tempfile, "mkdtemp", return_value=str(view)), patch.object(ub, "_mounts_below", return_value=below), \
                        patch.object(ub.boot, "_run", return_value=SimpleNamespace(returncode=0)) as run, patch.object(ub.boot, "_findmnt", side_effect=findmnt2):
                    with self.assertRaises(ub.Refused):
                        with ub.esp_view(row):
                            self.fail("must not be readable")
                    self.assertEqual(run.call_args_list[-1].args[0][0], "/usr/bin/umount")

    def test_mount_points_unescape_and_below(self):
        info = "36 35 98:0 / /run/view rw - vfat /dev/sda1 rw\n37 36 98:0 / /run/view/EFI\\040x rw - ext4 /dev/sda2 rw\n"
        with patch.object(ub.Path, "read_text", return_value=info):
            self.assertEqual(ub._mounts_below(Path("/run/view")), ["/run/view/EFI x"])
            self.assertEqual(ub._mounts_below(Path("/run/other")), [])

    def test_mounted_view_checks_identity(self):
        row = rows()[1]
        with patch.object(ub.boot, "_block_id", side_effect=lambda name: 4 if name == "/dev/sda1" else 5), patch.object(ub.boot, "_findmnt", return_value={"target": "/boot", "source": "/dev/other", "fstype": "vfat"}):
            with self.assertRaises(ub.Refused):
                with ub.esp_view(row):
                    pass


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.conf = Path(self.tmp.name) / "limine.conf"
        self.conf.write_bytes(CONF)
        self.candidate = {"partuuid": PART, "shimDigest": "a", "rootUuid": FSID}
        self.after = ub.menu_plan(CONF, self.candidate)
        self.token = ub.plan_token(CONF, self.candidate)
        self.space = patch.object(ub.os, "statvfs", return_value=SimpleNamespace(f_bavail=100000, f_frsize=4096))
        self.space.start()
        self.addCleanup(self.space.stop)

    def test_verified_append_and_exact_unique_backup(self):
        name = ub.publish(self.conf, CONF, self.after, self.token, lambda: None)
        self.assertEqual(self.conf.read_bytes(), self.after)
        self.assertEqual(self.conf.with_name(name).read_bytes(), CONF)
        self.assertNotEqual(ub.plan_token(CONF, dict(self.candidate, shimDigest="b")), self.token)

    def test_changed_config_or_bad_backup_no_overwrite(self):
        self.conf.write_bytes(CONF + b"# user changed\n")
        with self.assertRaises(ub.Refused):
            ub.publish(self.conf, CONF, self.after, self.token, lambda: None)
        self.conf.write_bytes(CONF)
        path = self.conf.with_name("limine.conf.reyos-ubuntu-" + self.token[:16] + ".bak")
        path.write_bytes(b"wrong")
        with self.assertRaises(ub.Refused):
            ub.publish(self.conf, CONF, self.after, self.token, lambda: None)
        self.assertEqual(self.conf.read_bytes(), CONF)
        self.assertEqual(path.read_bytes(), b"wrong")

    def test_failed_revalidation_keeps_original(self):
        def refuse():
            raise ub.Refused("device changed")
        with self.assertRaises(ub.Refused):
            ub.publish(self.conf, CONF, self.after, self.token, refuse)
        self.assertEqual(self.conf.read_bytes(), CONF)
        self.assertFalse(list(self.conf.parent.glob(".reyos-ubuntu-menu-*")))

    def test_insufficient_space_and_non_append_refused(self):
        with patch.object(ub.os, "statvfs", return_value=SimpleNamespace(f_bavail=1, f_frsize=4096)):
            with self.assertRaises(ub.Refused):
                ub.publish(self.conf, CONF, self.after, self.token, lambda: None)
        with self.assertRaises(ub.Refused):
            ub.publish(self.conf, CONF, b"/bad", self.token, lambda: None)
        self.assertEqual(self.conf.read_bytes(), CONF)

    def test_destination_must_be_root_only(self):
        info = lambda mode, uid=0: SimpleNamespace(st_mode=mode, st_uid=uid, st_dev=1, st_ino=2)
        cases = ((info(0o40700), info(0o100600), True), (info(0o40755), info(0o100644), True),
                 (info(0o40777), info(0o100600), False), (info(0o40700), info(0o100666), False),
                 (info(0o40700, 1000), info(0o100600), False), (info(0o40700), info(0o100600, 1000), False))
        for directory, conf, ok in cases:
            with patch.object(ub.os, "lstat", side_effect=[directory, conf]), patch.object(ub, "_mounts_below", return_value=[]):
                if ok:
                    ub.destination_safe(self.conf)
                else:
                    with self.assertRaises(ub.Refused):
                        ub.destination_safe(self.conf)
        with patch.object(ub.os, "lstat", side_effect=[info(0o40700), info(0o100600)]), patch.object(ub, "_mounts_below", return_value=["/boot/efi"]):
            with self.assertRaises(ub.Refused):
                ub.destination_safe(self.conf)

    def test_interrupted_backup_leaves_no_partial_final_name_and_retry_works(self):
        real_fsync = os.fsync
        calls = []
        def failing_fsync(fd):
            calls.append(fd)
            if len(calls) == 1:
                raise OSError("simulated EIO")
            return real_fsync(fd)
        backup = self.conf.with_name("limine.conf.reyos-ubuntu-" + self.token[:16] + ".bak")
        with patch.object(ub.os, "fsync", side_effect=failing_fsync):
            with self.assertRaises(OSError):
                ub.publish(self.conf, CONF, self.after, self.token, lambda: None)
        self.assertFalse(backup.exists())
        self.assertEqual(self.conf.read_bytes(), CONF)
        self.assertEqual([p.name for p in self.conf.parent.iterdir() if p.name.startswith(".reyos")], [])
        ub.publish(self.conf, CONF, self.after, self.token, lambda: None)
        self.assertEqual(backup.read_bytes(), CONF)
        self.assertEqual(self.conf.read_bytes(), self.after)

    def test_backup_rename_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            dfd = os.open(tmp, os.O_RDONLY | os.O_DIRECTORY)
            try:
                Path(tmp, "a").write_bytes(b"new")
                Path(tmp, "b").write_bytes(b"old")
                with self.assertRaises(ub.Refused):
                    ub._rename_noreplace(dfd, "a", "b")
                self.assertEqual(Path(tmp, "b").read_bytes(), b"old")
                ub._rename_noreplace(dfd, "a", "c")
                self.assertEqual(Path(tmp, "c").read_bytes(), b"new")
            finally:
                os.close(dfd)

    def test_matching_existing_backup_reused(self):
        backup = self.conf.with_name("limine.conf.reyos-ubuntu-" + self.token[:16] + ".bak")
        backup.write_bytes(CONF)
        ub.publish(self.conf, CONF, self.after, self.token, lambda: None)
        self.assertEqual(self.conf.read_bytes(), self.after)

    def test_installer_entry_format_accepted(self):
        installer = CONF.replace(b"/ReyOS\n", b"/+ReyOS\n")
        self.assertTrue(ub.menu_plan(installer, {"partuuid": PART}).startswith(installer))
        with self.assertRaises(ub.Refused):
            ub.menu_plan(CONF.replace(b"/ReyOS\n", b"/Other\n"), {"partuuid": PART})

    def test_restore_rescans_before_publishing(self):
        report = {"state": "ready", "token": self.token, "device": "/dev/sda1", "rootDevice": "/dev/sda4"}
        changed = dict(report, token="f" * 64)
        real_fstat = os.fstat
        def root_fstat(fd):
            st = real_fstat(fd)  # the lock file must look root-owned; everything else real
            return SimpleNamespace(st_mode=st.st_mode, st_uid=0, st_dev=st.st_dev, st_ino=st.st_ino, st_size=st.st_size)
        lockpatch = (patch.object(ub, "LOCK", str(self.conf.parent / "lock")), patch.object(ub.os, "geteuid", return_value=0),
                     patch.object(ub.os, "fstat", side_effect=root_fstat))
        for second, ok in (((report, CONF, self.after), True), ((changed, CONF, self.after), False)):
            with lockpatch[0], lockpatch[1], lockpatch[2], patch.object(ub, "_private_namespace", return_value=True), patch.object(ub, "CONF", self.conf), \
                    patch.object(ub, "scan", side_effect=[(report, CONF, self.after), second]) as scan:
                self.conf.write_bytes(CONF)
                for leftover in self.conf.parent.glob("limine.conf.reyos-ubuntu-*"):
                    leftover.unlink()
                if ok:
                    self.assertEqual(ub.execute("restore", self.token)["state"], "restored")
                    self.assertEqual(self.conf.read_bytes(), self.after)
                else:
                    with self.assertRaises(ub.Refused):
                        ub.execute("restore", self.token)
                    self.assertEqual(self.conf.read_bytes(), CONF)
                self.assertEqual(scan.call_count, 2)

    def test_recheck_token_under_lock(self):
        report = {"state": "ready", "token": self.token, "device": "/dev/sda1", "rootDevice": "/dev/sda4"}
        with patch.object(ub, "LOCK", str(self.conf.parent / "lock")), patch.object(ub.os, "geteuid", return_value=0), patch.object(ub, "_private_namespace", return_value=True), patch.object(ub.os, "fstat", return_value=SimpleNamespace(st_mode=0o100600, st_uid=0)), patch.object(ub, "scan", return_value=(report, CONF, self.after)), patch.object(ub, "publish") as publish:
            self.assertEqual(ub.execute("scan"), report)
            with self.assertRaises(ub.Refused):
                ub.execute("restore", "0" * 64)
            publish.assert_not_called()


if __name__ == "__main__":
    unittest.main()
