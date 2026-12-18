"""No storage or firmware writes: wrapper tests and native read-only CLI."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CAL = ROOT / "reyos-packages/reyos-calamares"
NATIVE = os.environ.get("REYOS_TEST_INSTALLER_ENGINE")
LOCAL = os.environ.get("REYOS_TEST_INSTALLER_PREVIEW")

def source(path):
    return (Path(LOCAL) / Path(path).name if LOCAL else CAL / path).read_text()


class InstallerTests(unittest.TestCase):
    def test_efi_wrapper_uses_native_without_delete_fallback(self):
        script = source("files/usr/share/reyos/bin/reyos-efi-entry")
        self.assertNotIn("efibootmgr -q -B", script)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            fake = p / "native"
            fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\nexit 1\n')
            fake.chmod(0o755)
            wrapper = script.replace("/usr/bin/reyos-installer-engine", str(fake))
            result = subprocess.run(["sh", "-c", wrapper, "wrapper", "/tmp/target root"],
                                    capture_output=True, text=True, check=True)
            self.assertIn("efi-register\n/tmp/target root\n--apply", result.stdout)
            self.assertIn("not verified", result.stdout)

    def test_driver_wrapper_no_partial_upgrade_and_dispatch_compatible(self):
        script = source("files/usr/share/reyos/bin/reyos-hw-drivers")
        self.assertNotIn("python3 /usr/share/reyos/bin/reyos-gpu-detect", script)
        # Only a full update with the driver, never "-Sy" then "-S <pkgs>".
        self.assertNotIn("pacman -Sy ", script)
        self.assertNotIn("pacman -S --needed", script)
        self.assertIn("pacman -Syu --needed --noconfirm $PK", script)
        for pacman_rc, expected in ((0, "NVIDIA driver installed"), (1, "after first boot")):
            with tempfile.TemporaryDirectory() as tmp:
                fake = Path(tmp) / "gpu"
                fake.write_text('#!/bin/sh\necho "nvidia-open-dkms nvidia-utils"\n')
                fake.chmod(0o755)
                log = Path(tmp) / "pacman.log"
                pacman = Path(tmp) / "pacman"
                pacman.write_text(f'#!/bin/sh\necho "$@" > {log}\nexit {pacman_rc}\n')
                pacman.chmod(0o755)
                env = dict(os.environ, PATH=f"{tmp}:{os.environ['PATH']}")
                result = subprocess.run(["sh", "-c", script.replace("/usr/share/reyos/bin/reyos-gpu-detect", str(fake))],
                                        capture_output=True, text=True, check=True, env=env)
                self.assertIn(expected, result.stdout)
                self.assertEqual(log.read_text().split(), ["-Syu", "--needed", "--noconfirm", "nvidia-open-dkms", "nvidia-utils"])
        # No recommendation: pacman is never called.
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "gpu"
            fake.write_text("#!/bin/sh\necho\n")
            fake.chmod(0o755)
            pacman = Path(tmp) / "pacman"
            pacman.write_text("#!/bin/sh\nexit 99\n")
            pacman.chmod(0o755)
            env = dict(os.environ, PATH=f"{tmp}:{os.environ['PATH']}")
            result = subprocess.run(["sh", "-c", script.replace("/usr/share/reyos/bin/reyos-gpu-detect", str(fake))],
                                    capture_output=True, text=True, check=True, env=env)
            self.assertIn("No extra GPU drivers needed", result.stdout)

    def test_audit_before_partition(self):
        config = source("files/etc/calamares/settings.conf")
        self.assertIn("  - shellprocess@partition_audit\n  - partition", config)
        self.assertIn("partitions || true", source("files/etc/calamares/modules/shellprocess_partition_audit.conf"))

    @unittest.skipUnless(NATIVE, "native build required")
    def test_readonly_diagnostics_and_apply_guard(self):
        report = json.loads(subprocess.check_output([NATIVE, "eac-readiness"], text=True, timeout=5))
        self.assertEqual(report["schema"], 1)
        self.assertEqual(report["epicKeyTrust"], "not-verified")
        self.assertEqual(report["gameSupport"], "not-verified")
        denied = subprocess.run([NATIVE, "efi-register", "/"], capture_output=True, timeout=5)
        self.assertNotEqual(denied.returncode, 0)
        # Explicit apply on '/' is rejected before any firmware command.
        denied = subprocess.run([NATIVE, "efi-register", "/", "--apply"], capture_output=True, timeout=5)
        self.assertNotEqual(denied.returncode, 0)
        # A non-UTF-8 target root is refused cleanly, not with a panic.
        bad = subprocess.run([NATIVE.encode(), b"efi-plan", b"/mnt/\xff"], capture_output=True, timeout=5)
        self.assertNotEqual(bad.returncode, 0)
        self.assertNotIn(b"panicked", bad.stderr)
        result = subprocess.run([NATIVE, "partitions"], capture_output=True, text=True, timeout=5)
        has_sysfs = os.path.isdir("/sys/class/block") and bool(os.listdir("/sys/class/block"))
        if has_sysfs:
            # A real sysfs is present: the read-only report must succeed.
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["schema"], 1)
        else:
            # Only a container without sysfs may fail, and only with a clear error.
            self.assertIn("reyos-installer-engine:", result.stderr)


if __name__ == "__main__":
    unittest.main()
