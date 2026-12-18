"""Pure configuration and status tests; never touch a host EFI partition."""
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center"
sys.path.insert(0,str(APP))
import boot_recovery

loader = importlib.machinery.SourceFileLoader("prepare_recovery", str(ROOT/"tools/rust-recovery/files/prepare-recovery"))
spec = importlib.util.spec_from_loader(loader.name,loader)
prepare = importlib.util.module_from_spec(spec)
loader.exec_module(prepare)

BASE = ("timeout: 5\ndefault_entry: 1\n/ReyOS\n\tprotocol: linux\n"
        "\tpath: boot():/vmlinuz-linux\n\tmodule_path: boot():/initramfs-linux.img\n"
        "\tcmdline: root=UUID=example\n/Ubuntu\n\tprotocol: efi\n\tpath: boot():/EFI/ubuntu/shimx64.efi\n")
A = "reyos-recovery-0123456789abcdef"
B = "reyos-recovery-fedcba9876543210"


class RecoveryConfiguration(unittest.TestCase):
    def test_appends_without_changing_default_or_other_entries(self):
        result = prepare.managed_entry(BASE,A,"path")
        self.assertTrue(result.startswith(BASE))
        self.assertIn("/ReyOS Recovery\n", result)
        self.assertIn("cmdline: reyos.recovery=1\n",result)
        self.assertNotIn("recovery_writes",result)

    def test_replaces_managed_generation_in_place(self):
        first = prepare.managed_entry(BASE,A,"kernel_path")
        second = prepare.managed_entry(first,B,"kernel_path")
        self.assertEqual(second.count("/ReyOS Recovery\n"),1)
        self.assertNotIn(A,second)
        self.assertTrue(second.startswith(BASE))
        self.assertIn(B,second)

    def test_refuse_duplicate_and_custom_entries(self):
        with self.assertRaises(ValueError):
            prepare.managed_entry(BASE+"/ReyOS Recovery\n\tprotocol: efi\n",A,"path")
        with self.assertRaises(ValueError):
            prepare.managed_entry(BASE+"/ReyOS Recovery\n/ReyOS Recovery\n",A,"path")
        with self.assertRaises(ValueError):
            prepare.managed_entry(BASE,"../evil","path")
        stale = prepare.managed_entry(BASE,A,"path").replace(
            "initramfs.img\n", f"initramfs.img\n\tmodule_path: boot():/{A}/extra.img\n")
        with self.assertRaises(ValueError):
            prepare.managed_entry(stale,B,"path")
        # Trailing blank lines after a managed entry are fine.
        self.assertIn(B, prepare.managed_entry(prepare.managed_entry(BASE,A,"path")+"\n\n/Other\n",B,"path"))

    def test_old_write_entry_replaced_by_plain_entry(self):
        old = BASE + f"/ReyOS Recovery\n\tprotocol: linux\n\tpath: boot():/{A}/vmlinuz\n" \
                     f"\tmodule_path: boot():/{A}/initramfs.img\n\tcmdline: reyos.recovery=1 reyos.recovery_writes=1\n"
        result = prepare.managed_entry(old,B,"path")
        self.assertNotIn("recovery_writes",result)
        self.assertEqual(result.count("/ReyOS Recovery\n"),1)

    def test_write_mode_cannot_be_requested(self):
        with patch.object(prepare.os,"geteuid",return_value=0), \
             patch.object(prepare.sys,"argv",["prepare","--vm-enable-writes"]), \
             patch.object(prepare,"prepare") as run:
            with self.assertRaises(RuntimeError):
                prepare.main()
            run.assert_not_called()

    def test_update_reserve_and_single_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            boot = Path(tmp)
            self.assertEqual(prepare.update_reserve(boot), 256 * prepare.MIB)
            with open(boot/"initramfs-linux-fallback.img","wb") as f:
                f.truncate(300 * prepare.MIB)   # sparse: size without disk use
            (boot/"vmlinuz-linux").write_bytes(b"k" * 1024)
            # vmlinuz-linux counts 1 + KEEP times: reyos-snapshots keeps a copy per snapshot.
            self.assertEqual(prepare.update_reserve(boot), 300 * prepare.MIB + 3 * 1024 + 64 * prepare.MIB)
            snapshots = (ROOT/"reyos-packages/reyos-base/files/usr/share/reyos/bin/reyos-snapshots").read_text()
            self.assertIn(f"KEEP = {prepare.SNAPSHOT_KEEP}\n", snapshots)
            # FAT is case-insensitive: a restored upper-case name still counts.
            (boot/"INITRAMFS-LINUX.IMG").write_bytes(b"i" * 2048)
            self.assertEqual(prepare.update_reserve(boot),
                             300 * prepare.MIB + 3 * 1024 + 3 * 2048 + 64 * prepare.MIB)
            (boot/"INITRAMFS-LINUX.IMG").unlink()
            self.assertIn("KERNEL = (" + ", ".join(f'"{k}"' for k in prepare.SNAPSHOT_KERNEL) + ")", snapshots)
            C = "reyos-recovery-1111111111111111"
            for g in (A, B, C):
                (boot/g).mkdir()
                (boot/g/"vmlinuz").write_bytes(b"k")
            (boot/"reyos-recovery-notmanaged").mkdir()
            (boot/"EFI").mkdir()
            for i, g in enumerate((A, B, C)):
                f = boot/f"limine.conf.{g}.bak"
                f.write_text(f"path: boot():/{g}/vmlinuz\n")
                os.utime(f,(i,i))
            (boot/"limine.conf.reyos-bak").write_text(f"path: boot():/{A}/vmlinuz\n")
            # Live menu: the new entry (B) plus a user's renamed copy of C (upper case on FAT).
            (boot/"limine.conf").write_text(f"/ReyOS Recovery\n\tpath: boot():/{B}/vmlinuz\n"
                                            f"/My old recovery\n\tpath: boot():/{C.upper().replace('REYOS-RECOVERY-','reyos-recovery-')}/vmlinuz\n")
            prepare.prune_old(boot, B)
            self.assertEqual(sorted(p.name for p in boot.iterdir() if p.is_dir()),
                             sorted(["EFI", B, C, "reyos-recovery-notmanaged"]))
            self.assertEqual([p.name for p in boot.glob("limine.conf.reyos-recovery-*.bak")],
                             [f"limine.conf.{C}.bak"])   # newest only

    def test_repeated_rebuilds_stay_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            boot = Path(tmp)
            gens = [f"reyos-recovery-{i:016x}" for i in range(1, 7)]
            for n, gen in enumerate(gens):
                (boot/gen).mkdir()
                if (boot/"limine.conf").exists():
                    bak = boot/f"limine.conf.{gen}.bak"
                    bak.write_text((boot/"limine.conf").read_text())
                    os.utime(bak, (n, n))
                    # A Limine refresh in between also keeps its own backup.
                    (boot/"limine.conf.reyos-bak").write_text((boot/"limine.conf").read_text())
                (boot/"limine.conf").write_text(f"/ReyOS Recovery\n\tpath: boot():/{gen}/vmlinuz\n")
                prepare.prune_old(boot, gen)
                self.assertEqual([p.name for p in boot.iterdir() if p.is_dir()], [gen])

    def test_undo_removes_entry_and_image_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            boot = Path(tmp)
            conf = boot/"limine.conf"
            conf.write_text(prepare.managed_entry(BASE,A,"path"))
            (boot/A).mkdir()
            (boot/A/"vmlinuz").write_bytes(b"k")
            prepare.remove_entry(conf, A)
            self.assertEqual(conf.read_text(), BASE)
            self.assertFalse((boot/A).exists())
            conf.write_text(prepare.managed_entry(BASE,B,"path"))
            with self.assertRaises(ValueError):
                prepare.remove_entry(conf, A)        # not the entry we added: untouched
            self.assertIn(B, conf.read_text())

    def test_generator_snapshot_entries_are_consistent(self):
        gl = importlib.machinery.SourceFileLoader("limine_entries", str(ROOT/"reyos-packages/reyos-boot/files/usr/share/reyos/bin/reyos-limine-entries"))
        gen = importlib.util.module_from_spec(importlib.util.spec_from_loader(gl.name, gl))
        gl.exec_module(gen)
        import json
        with tempfile.TemporaryDirectory() as tmp:
            esp = Path(tmp)
            def snap(dirname, name):
                d = esp/"reyos-snapshots"/dirname
                d.mkdir(parents=True)
                for f in ("vmlinuz-linux", "initramfs-linux.img"):
                    (d/f).write_bytes(b"x")
                (d/"info.json").write_text(json.dumps({"subvol": f"/timeshift-btrfs/snapshots/{name}/@"}))
            snap("2026-12-01_10-00-00", "2026-12-01_10-00-00")          # consistent
            snap("2026-12-02_10-00-00", "2026-11-01_10-00-00")          # metadata names another snapshot
            snap(".2026-12-03_10-00-00.part", "2026-12-03_10-00-00")    # unfinished copy
            self.assertEqual([s[3] for s in gen.snapshots(esp)],
                             ["/timeshift-btrfs/snapshots/2026-12-01_10-00-00/@"])
            info = esp/"reyos-snapshots"/"2026-12-01_10-00-00"/"info.json"
            info.write_text(json.dumps({"subvol": "/timeshift-btrfs/snapshots/2026-12-01_10-00-00/@",
                                        "title": "ReyOS snapshot (x)\n/Evil\n\tprotocol: efi"}))
            self.assertEqual(gen.snapshots(esp)[0][0], "ReyOS snapshot (2026-12-01_10-00-00)")
            info.write_text("null")
            self.assertEqual(gen.snapshots(esp), [])

    def test_interrupted_run_reconciled_before_space_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            boot = Path(tmp)
            for g in (A, B, "reyos-recovery-2222222222222222"):
                (boot/g).mkdir()
            # Power lost after publishing B, before pruning A (its backup still names A).
            (boot/"limine.conf").write_text(f"/ReyOS Recovery\n\tpath: boot():/{B}/vmlinuz\n")
            (boot/f"limine.conf.{B}.bak").write_text(f"path: boot():/{A}/vmlinuz\n")
            prepare.prune_old(boot, None)
            self.assertEqual([p.name for p in boot.iterdir() if p.is_dir()], [B])

    def test_missing_boot_images_refuse_preparation(self):
        with tempfile.TemporaryDirectory() as tmp:
            boot, presets = Path(tmp)/"boot", Path(tmp)/"presets"
            boot.mkdir(); presets.mkdir()
            mods = Path(tmp)/"modules"; mods.mkdir()
            damaged = set()
            ok = lambda path: Path(path).name not in damaged
            with self.assertRaisesRegex(RuntimeError, "No kernel presets"):
                prepare.missing_boot_images(boot, presets, mods, ok, ok)
            (presets/"linux.preset").write_text(
                'ALL_kver="/boot/vmlinuz-linux"\nPRESETS=(\'default\' \'fallback\')\n'
                'default_image="/boot/initramfs-linux.img"\nfallback_image="/boot/initramfs-linux-fallback.img"\n'
                'fallback_options="-S autodetect"\n')
            (presets/"linux-lts.preset").write_text(
                'ALL_kver="/boot/vmlinuz-linux-lts"\nPRESETS=(\'default\')\ndefault_image="/boot/initramfs-linux-lts.img"\n')
            for f in ("vmlinuz-linux", "INITRAMFS-LINUX.IMG", "vmlinuz-linux-lts"):
                (boot/f).write_bytes(b"x")
            self.assertEqual(prepare.missing_boot_images(boot, presets, mods, ok, ok),
                             ["initramfs-linux-lts.img", "initramfs-linux-fallback.img"])
            for f in ("initramfs-linux-lts.img", "initramfs-linux-fallback.img"):
                (boot/f).write_bytes(b"x")
            self.assertEqual(prepare.missing_boot_images(boot, presets, mods, ok, ok), [])
            (boot/"initramfs-linux-fallback.img").write_bytes(b"")      # interrupted write
            self.assertEqual(prepare.missing_boot_images(boot, presets, mods, ok, ok), ["initramfs-linux-fallback.img"])
            (boot/"initramfs-linux-fallback.img").write_bytes(b"x")
            (presets/"custom.preset").write_text('ALL_kver="/boot/vmlinuz-linux"\nPRESETS=(\'default\')\ndefault_image="/boot/custom.cpio"\n')
            with self.assertRaisesRegex(RuntimeError, "custom.preset"):
                prepare.missing_boot_images(boot, presets, mods, ok, ok)
            (presets/"custom.preset").unlink()
            lts = (presets/"linux-lts.preset").read_text()
            for extra in ("PRESETS+=('fallback')\n", "fallback_image=\"/boot/$x.img\"\n",
                          "source /etc/other\n", "PRESETS=('default')\n",
                          "  default_image=\"/boot/initramfs-other.img\"\n",
                          "default_uki=\"/boot/EFI/Linux/linux.efi\"\n",
                          "default_options=\"-U /boot/EFI/Linux/linux.efi\"\n"):
                (presets/"linux-lts.preset").write_text(lts + extra)
                with self.assertRaisesRegex(RuntimeError, "linux-lts.preset"):
                    prepare.missing_boot_images(boot, presets, mods, ok, ok)
            (presets/"linux-lts.preset").write_text("# comment\n\n" + lts + "default_options=''\n")
            self.assertEqual(prepare.missing_boot_images(boot, presets, mods, ok, ok), [])
            for k in ("linux", "linux-lts"):
                (mods/k).mkdir(); (mods/k/"pkgbase").write_text(k + "\n")
            self.assertEqual(prepare.missing_boot_images(boot, presets, mods, ok, ok), [])
            damaged.add("vmlinuz-linux-lts")                         # truncated kernel
            self.assertEqual(prepare.missing_boot_images(boot, presets, mods, ok, ok), ["vmlinuz-linux-lts"])
            damaged.clear()
            damaged.add("initramfs-linux-fallback.img")             # truncated, nonempty
            self.assertEqual(prepare.missing_boot_images(boot, presets, mods, ok, ok), ["initramfs-linux-fallback.img"])
            damaged.clear()
            # Coverage needs the kernel's own preset, not another naming its vmlinuz.
            (presets/"linux.preset").rename(presets/"custom.preset")
            with self.assertRaisesRegex(RuntimeError, "linux has no mkinitcpio preset"):
                prepare.missing_boot_images(boot, presets, mods, ok, ok)
            (presets/"custom.preset").rename(presets/"linux.preset")
            (presets/"linux.preset").rename(presets/"Linux.preset")    # /etc is case-sensitive
            with self.assertRaisesRegex(RuntimeError, "linux has no mkinitcpio preset"):
                prepare.missing_boot_images(boot, presets, mods, ok, ok)
            (presets/"Linux.preset").rename(presets/"linux.preset")
            (mods/"zen").mkdir(); (mods/"zen"/"pkgbase").write_text("linux-zen\n")
            with self.assertRaisesRegex(RuntimeError, "linux-zen has no mkinitcpio preset"):
                prepare.missing_boot_images(boot, presets, mods, ok, ok)
            (presets/"odd.preset").write_text('ALL_kver="$(uname -r)"\nPRESETS=(\'default\')\ndefault_image="/boot/x.img"\n')
            with self.assertRaisesRegex(RuntimeError, "odd.preset"):
                prepare.missing_boot_images(boot, presets, mods, ok, ok)
        src = (ROOT/"tools/rust-recovery/files/prepare-recovery").read_text()
        self.assertLess(src.index("missing = missing_boot_images()"), src.index("if free - needed < update_reserve()"))

    def test_reserve_errors_propagate(self):
        with tempfile.TemporaryDirectory() as tmp:
            boot = Path(tmp)
            (boot/"vmlinuz-linux").write_bytes(b"k")
            with patch.object(prepare.os, "stat", side_effect=OSError(5, "EIO")):
                with self.assertRaises(OSError):
                    prepare.update_reserve(boot)
            with patch.object(prepare.os, "scandir", side_effect=OSError(5, "EIO")):
                with self.assertRaises(OSError):
                    prepare.update_reserve(boot)
            self.assertEqual(prepare.update_reserve(boot), 256 * prepare.MIB)

    def test_cleanup_only_after_boot_rechecked(self):
        src = (ROOT/"tools/rust-recovery/files/prepare-recovery").read_text()
        body = src[src.index("def prepare():"):]
        self.assertLess(body.index("allowed, why = boot_recovery.repair_preflight()\n            if not allowed or conf.read_bytes()"),
                        body.index("prune_old(BOOT, None)"))

    def test_generator_accepts_only_the_held_lock(self):
        gl = importlib.machinery.SourceFileLoader("limine_entries2", str(ROOT/"reyos-packages/reyos-boot/files/usr/share/reyos/bin/reyos-limine-entries"))
        gen = importlib.util.module_from_spec(importlib.util.spec_from_loader(gl.name, gl))
        gl.exec_module(gen)
        import fcntl
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp)/"lock")
            other = str(Path(tmp)/"other")
            with patch.object(gen, "LOCK_PATH", path), patch.object(gen, "main", return_value=0) as run, \
                 open(path, "a") as held, open(other, "a") as wrong:
                fcntl.flock(held, fcntl.LOCK_EX)
                self.assertEqual(gen.locked_main(["--lock-fd", str(held.fileno()), "--root", tmp]), 0)
                run.assert_called_once_with(["--root", tmp])
                run.reset_mock()
                self.assertEqual(gen.locked_main(["--lock-fd", str(wrong.fileno())]), 1)   # not the lock file
                with open(path, "a") as second:                                            # same file, not the holder
                    self.assertEqual(gen.locked_main(["--lock-fd", str(second.fileno())]), 1)
                run.assert_not_called()
        repair = (ROOT/"reyos-packages/reyos-control-center-gui/files/usr/share/reyos/bin/reyos-boot-menu-repair").read_text()
        self.assertLess(repair.index("fcntl.flock(lock"), repair.index("repair_preflight()"))
        self.assertIn("pass_fds=(lock.fileno(),)", repair)

    def test_shares_lock_with_limine_generator(self):
        generator = (ROOT/"reyos-packages/reyos-boot/files/usr/share/reyos/bin/reyos-limine-entries").read_text()
        self.assertIn(f'LOCK_PATH = "{prepare.LIMINE_LOCK}"', generator)
        self.assertIn("sys.exit(locked_main(", generator)
        import fcntl
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp)/"lock")
            with patch.object(prepare,"LIMINE_LOCK",path), open(path,"a") as other:
                fcntl.flock(other, fcntl.LOCK_EX)
                with patch("time.sleep"), self.assertRaisesRegex(RuntimeError,"being updated"):
                    with prepare.limine_lock():
                        pass
                fcntl.flock(other, fcntl.LOCK_UN)
                with prepare.limine_lock():
                    pass
            os.chmod(path, 0o644)                         # left by an older version
            with patch.object(prepare,"LIMINE_LOCK",path), prepare.limine_lock():
                self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            fresh = str(Path(tmp)/"fresh")
            with patch.object(prepare,"LIMINE_LOCK",fresh), prepare.limine_lock():
                self.assertEqual(os.stat(fresh).st_mode & 0o777, 0o600)

    def test_preparation_lock_is_root_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, mode in (("old", 0o644), ("fresh", None)):
                path = str(Path(tmp)/name)
                if mode is not None:
                    Path(path).touch(); os.chmod(path, mode)   # left by an older version
                seen = []
                with patch.object(prepare,"PREPARE_LOCK",path), patch.object(prepare.os,"geteuid",return_value=0), \
                     patch.object(prepare.sys,"argv",["prepare"]), \
                     patch.object(prepare,"prepare",lambda: seen.append(os.stat(path).st_mode & 0o777)):
                    prepare.main()
                self.assertEqual(seen, [0o600])

    def test_runtime_hook_forgets_last_entry_before_menu(self):
        hook = (ROOT/"tools/rust-recovery/files/runtime-hook").read_text()
        self.assertLess(hook.index("forget_last_entry >"), hook.index("reyos-recovery-console <"))
        self.assertIn("chattr", (ROOT/"tools/rust-recovery/files/install-hook").read_text())

    def test_live_session_cannot_prepare_or_restart(self):
        with patch.object(boot_recovery.os,"access",return_value=True), \
             patch.object(boot_recovery,"_live",return_value=True), \
             patch.object(boot_recovery,"_read",return_value=prepare.managed_entry(BASE,A,"path")):
            info = boot_recovery.internal_recovery_status()
        self.assertFalse(info["available"])
        self.assertFalse(info["ready"])

    def test_preflight_refusal_before_any_boot_file_write(self):
        with patch.object(boot_recovery,"repair_preflight",return_value=(False,"wrong ESP")), \
             patch.object(prepare,"write_synced") as write:
            with self.assertRaisesRegex(RuntimeError,"wrong ESP"):
                prepare.prepare()
            write.assert_not_called()


if __name__ == "__main__":
    unittest.main()
