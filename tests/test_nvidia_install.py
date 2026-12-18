#!/usr/bin/env python3
"""reyos-admin install-apps for NVIDIA's 580 legacy driver: removes only the
conflicting packages that are really installed under their own names.
lib32-nvidia-580xx-utils provides lib32-nvidia-utils, so `pacman -Q
lib32-nvidia-utils` succeeds, but `pacman -Rdd lib32-nvidia-utils` fails with
"target not found" (owner's laptop, 2026-12-18)."""
import importlib.machinery
import importlib.util
import subprocess
import unittest
from pathlib import Path
from unittest import mock

GUI = Path(__file__).resolve().parent.parent / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos"
_loader = importlib.machinery.SourceFileLoader("reyos_admin", str(GUI / "bin/reyos-admin"))
_spec = importlib.util.spec_from_loader("reyos_admin", _loader)
admin = importlib.util.module_from_spec(_spec)
_loader.exec_module(admin)

LEGACY = ["nvidia-580xx-dkms", "nvidia-580xx-utils", "lib32-nvidia-580xx-utils", "nvidia-prime"]


def fake_pacman(installed, provides):
    """installed: real package names; provides: provided name -> real name."""
    def run(cmd, **kw):
        assert cmd[:2] == ["pacman", "-Qq"], cmd
        name = cmd[-1]
        real = name if name in installed else provides.get(name)
        return subprocess.CompletedProcess(cmd, 0 if real else 1, stdout=(real + "\n") if real else "", stderr="")
    return run


class LegacyDriverInstall(unittest.TestCase):
    def install(self, installed, provides):
        calls = []
        with mock.patch.object(admin.subprocess, "run", fake_pacman(installed, provides)), \
             mock.patch.object(admin, "run", lambda *c, **k: calls.append(c) or 0), \
             mock.patch.object(admin, "install_with_updates", lambda p: calls.append(("install", *p)) or 0):
            rc = admin.install_apps(LEGACY)
        return rc, calls

    def test_provided_lib32_name_is_not_removed(self):
        rc, calls = self.install({"lib32-nvidia-580xx-utils"}, {"lib32-nvidia-utils": "lib32-nvidia-580xx-utils"})
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [("install", *LEGACY)])

    def test_real_current_driver_is_removed_first(self):
        rc, calls = self.install({"nvidia-utils", "lib32-nvidia-utils"}, {})
        self.assertEqual(rc, 0)
        self.assertEqual(calls[0], ("pacman", "-Rdd", "--noconfirm", "--", "nvidia-utils", "lib32-nvidia-utils"))
        self.assertEqual(calls[1], ("install", *LEGACY))

    def test_nothing_installed(self):
        rc, calls = self.install(set(), {})
        self.assertEqual((rc, calls), (0, [("install", *LEGACY)]))


if __name__ == "__main__":
    unittest.main()
