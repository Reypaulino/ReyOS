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

    def _run(self, script, tmp, env_extra=None):
        env = dict(os.environ, PATH=f"{tmp}:{os.environ['PATH']}")
        return subprocess.run(["sh", "-c", script], capture_output=True, text=True, env=env)

    def _fake(self, tmp, name, body):
        f = Path(tmp) / name
        f.write_text("#!/bin/sh\n" + body + "\n")
        f.chmod(0o755)
        return f

    def test_driver_wrapper_never_runs_pacman_and_schedules_first_boot(self):
        script = source("files/usr/share/reyos/bin/reyos-hw-drivers")
        self.assertNotIn("python3 /usr/share/reyos/bin/reyos-gpu-detect", script)
        for rec, expected, enabled in (("nvidia-open-dkms nvidia-utils", "after the first boot", True),
                                       ("", "No extra GPU drivers needed", False)):
            with tempfile.TemporaryDirectory() as tmp:
                log = Path(tmp) / "log"
                gpu = self._fake(tmp, "gpu", f'echo "{rec}"')
                self._fake(tmp, "systemctl", f'echo "systemctl $@" >> {log}')
                self._fake(tmp, "pacman", f'echo "pacman $@" >> {log}; exit 1')
                result = self._run(script.replace("/usr/share/reyos/bin/reyos-gpu-detect", str(gpu)), tmp)
                self.assertEqual(result.returncode, 0)
                self.assertIn(expected, result.stdout)
                calls = log.read_text() if log.exists() else ""
                self.assertNotIn("pacman", calls)
                self.assertEqual("systemctl enable reyos-nvidia-firstboot.timer" in calls, enabled)

    def test_first_boot_installs_through_control_center_path(self):
        script = (ROOT / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/bin/reyos-nvidia-firstboot").read_text()
        cases = (
            # recommendation, admin exit, expected admin args, done
            ("nvidia-open-dkms nvidia-utils", 0, "install-apps nvidia-open-dkms nvidia-utils", True),
            ("nvidia-open-dkms nvidia-utils", 1, "install-apps nvidia-open-dkms nvidia-utils", False),
            ("", 0, None, True),
        )
        for rec, admin_rc, args, done in cases:
            with tempfile.TemporaryDirectory() as tmp:
                log = Path(tmp) / "log"
                marker = Path(tmp) / "state" / "nvidia-firstboot.done"
                gpu = self._fake(tmp, "gpu", f'echo "{rec}"')
                admin = self._fake(tmp, "admin", f'echo "$@" >> {log}; exit {admin_rc}')
                self._fake(tmp, "pacman", "exit 1")
                self._fake(tmp, "systemctl", f'echo "systemctl $@" >> {log}')
                s = (script.replace("/usr/share/reyos/bin/reyos-gpu-detect", str(gpu))
                     .replace("/usr/share/reyos/bin/reyos-admin", str(admin))
                     .replace("/var/lib/reyos", str(marker.parent))
                     .replace("/etc/pacman.conf", "/nonexistent"))
                result = self._run(s, tmp)
                calls = log.read_text() if log.exists() else ""
                if args:
                    self.assertIn(args, calls)
                else:
                    self.assertNotIn("install-apps", calls)
                self.assertEqual(marker.exists(), done, result.stdout)
                self.assertEqual(result.returncode == 0, done)
                self.assertEqual("disable reyos-nvidia-firstboot.timer" in calls, done)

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
