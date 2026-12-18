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
            self.assertEqual(prepare.update_reserve(boot), 300 * prepare.MIB + 1024 + 64 * prepare.MIB)
            for g in (A, B, "reyos-recovery-1111111111111111"):
                (boot/g).mkdir()
                (boot/g/"vmlinuz").write_bytes(b"k")
            (boot/"reyos-recovery-notmanaged").mkdir()
            (boot/"EFI").mkdir()
            for i, g in enumerate((A, B, "reyos-recovery-1111111111111111")):
                f = boot/f"limine.conf.{g}.bak"
                f.write_text(f"path: boot():/{g}/vmlinuz\n")   # each backup references its generation
                os.utime(f,(i,i))
            # Live config: the new entry (B) plus a renamed user copy of A.
            (boot/"limine.conf").write_text(f"/ReyOS Recovery\n\tpath: boot():/{B}/vmlinuz\n"
                                            f"/My old recovery\n\tpath: boot():/{A}/vmlinuz\n")
            prepare.prune_old(boot, B, keep_backups=2)
            # 1111... is referenced only by a backup that is still kept.
            self.assertEqual(sorted(p.name for p in boot.iterdir() if p.is_dir()),
                             sorted(["EFI", A, B, "reyos-recovery-1111111111111111", "reyos-recovery-notmanaged"]))
            (boot/"limine.conf").write_text(f"/ReyOS Recovery\n\tpath: boot():/{B}/vmlinuz\n")
            for f in boot.glob("*.bak"):
                f.write_text("no references")
            (boot/"limine.conf.reyos-bak").write_text(f"/ReyOS Recovery\n\tpath: boot():/{A}/vmlinuz\n")
            prepare.prune_old(boot, B)
            # A survives: the Limine generator's own backup still references it.
            self.assertEqual(sorted(p.name for p in boot.iterdir() if p.is_dir()),
                             sorted(["EFI", A, B, "reyos-recovery-notmanaged"]))
            # FAT is case-insensitive: an upper-case reference still protects A.
            (boot/"limine.conf.reyos-bak").write_text(f"\tpath: boot():/{A.upper().replace('REYOS-RECOVERY-', 'reyos-recovery-')}/vmlinuz\n")
            prepare.prune_old(boot, B)
            self.assertIn(A, [p.name for p in boot.iterdir()])
            (boot/"limine.conf.reyos-bak").unlink()
            prepare.prune_old(boot, B)
            self.assertEqual(sorted(p.name for p in boot.iterdir() if p.is_dir()),
                             sorted(["EFI", B, "reyos-recovery-notmanaged"]))
            self.assertEqual(len(list(boot.glob("limine.conf.reyos-recovery-*.bak"))), 1)   # newest only

    def test_repeated_rebuilds_stay_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            boot = Path(tmp)
            live = None
            gens = [f"reyos-recovery-{i:016x}" for i in range(1, 7)]
            for n, gen in enumerate(gens):
                prepare.prune_old(boot, None, keep_backups=0)        # before building
                (boot/gen).mkdir()
                if live:
                    bak = boot/f"limine.conf.{gen}.bak"
                    bak.write_text((boot/"limine.conf").read_text())
                    os.utime(bak, (n, n))
                (boot/"limine.conf").write_text(f"/ReyOS Recovery\n\tpath: boot():/{gen}/vmlinuz\n")
                live = gen
                prepare.prune_old(boot, gen)                          # after publishing
                self.assertLessEqual(len([p for p in boot.iterdir() if p.is_dir()]), 2)
            self.assertIn(gens[-1], [p.name for p in boot.iterdir()])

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
