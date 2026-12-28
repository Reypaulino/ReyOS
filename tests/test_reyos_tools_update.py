"""Regression tests for the System Tools update path (no real sudo/pacman)."""
import pathlib
import re
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
MENU = ROOT / "reyos-packages/reyos-control-center/files/usr/share/reyos/bin/reyos-system-menu.sh"
SOURCE = MENU.read_text()
PKG_FULL = re.search(r"^pkg_full\(\) \{\n.*?^\}\n", SOURCE, re.M | re.S).group()


class UpdateAuthorizationTests(unittest.TestCase):
    def run_update(self, *, channel=True, live=False, sudo_rc=0):
        # Source only the tested function, not the actual interactive menu.
        # These stubs ensure no real privileged operation can occur.
        shell = PKG_FULL + f"""
is_live_session() {{ return {0 if live else 1}; }}
pkg_has_update_channel() {{ return {0 if channel else 1}; }}
sudo() {{ printf 'SUDO:'; printf ' <%s>' "$@"; printf '\\n'; return {sudo_rc}; }}
ensure_sudo() {{ printf 'UNEXPECTED: ensure_sudo\\n'; return 99; }}
pkg_full
"""
        return subprocess.run(["bash", "--noprofile", "--norc", "-c", shell],
                              capture_output=True, text=True)

    def test_channel_uses_exact_noninteractive_command(self):
        result = self.run_update()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), "SUDO: <-n> </usr/bin/reyos-channel> <upgrade> <--yes>")

    def test_legacy_full_update_uses_existing_authorized_command(self):
        result = self.run_update(channel=False)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), "SUDO: <-n> </usr/bin/pacman> <-Syu> <--noconfirm>")

    def test_denied_authorization_does_not_retry_or_fallback(self):
        result = self.run_update(sudo_rc=1)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.count("SUDO:"), 1)
        self.assertIn("authorization was refused", result.stdout)
        self.assertNotIn("pacman", result.stdout)
        self.assertNotIn("UNEXPECTED", result.stdout)

    def test_update_failure_preserves_status(self):
        result = self.run_update(sudo_rc=42)
        self.assertEqual(result.returncode, 42)
        self.assertEqual(result.stdout.count("SUDO:"), 1)

    def test_live_session_never_invokes_sudo(self):
        result = self.run_update(live=True)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("SUDO:", result.stdout)

    def test_menu_bypasses_generic_admin_precheck_only_for_update(self):
        self.assertIn("framed pkg_full; update_rc=$?", SOURCE)
        self.assertNotIn("framed as_admin pkg_full", SOURCE)
        self.assertIn("as_admin() { ensure_sudo && \"$@\"; }", SOURCE)
        self.assertIn("then as_admin pkg_clean;", SOURCE)


if __name__ == "__main__":
    unittest.main()
