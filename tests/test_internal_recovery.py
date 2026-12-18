"""Pure configuration and status tests; never touch a host EFI partition."""
import importlib.machinery
import importlib.util
from pathlib import Path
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

    def test_vm_write_mode_requires_explicit_flag(self):
        result = prepare.managed_entry(BASE,A,"path",writes=True)
        self.assertIn("reyos.recovery_writes=1",result)
        self.assertNotIn("root=UUID=example reyos.recovery",result)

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
