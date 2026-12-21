#!/usr/bin/env python3
"""reyos-admin install-apps NVIDIA guard (runs as root; nothing is removed).

- A kernel-module family can't be installed next to another family.
- NVIDIA userspace/32-bit libraries alone (Steam's request) need a kernel
  module of the same family already installed: nvidia-utils on its own
  switches nouveau off with nothing to replace it.
- Families are never mixed in one request.

Rewritten 2026-12-21: the old version tested `pacman -Rdd` removal, which
install-apps no longer does (880e4dc and later refuse instead)."""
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

OPEN = ["nvidia-open-dkms", "nvidia-utils", "lib32-nvidia-utils"]
LEGACY = ["nvidia-580xx-dkms", "nvidia-580xx-utils", "lib32-nvidia-580xx-utils", "nvidia-prime"]


def fake_inventory(installed):
    def run(cmd, **kw):
        assert cmd == ["/usr/bin/pacman", "-Qq"], cmd
        return subprocess.CompletedProcess(cmd, 0, stdout="".join(p + "\n" for p in sorted(installed)), stderr="")
    return run


class NvidiaGuard(unittest.TestCase):
    def install(self, request, installed):
        calls = []
        with mock.patch.object(admin.subprocess, "run", fake_inventory(installed)), \
             mock.patch.object(admin, "install_with_updates", lambda p: calls.append(tuple(p)) or 0):
            try:
                return admin.install_apps(request), calls
            except admin.Refused as e:
                return str(e), calls

    def test_driver_families_on_a_clean_system(self):
        self.assertEqual(self.install(OPEN, set()), (0, [tuple(OPEN)]))
        self.assertEqual(self.install(LEGACY, set()), (0, [tuple(LEGACY)]))

    def test_other_family_installed_is_refused_not_removed(self):
        msg, calls = self.install(LEGACY, {"nvidia-utils", "nvidia-open-dkms"})
        self.assertIn("different NVIDIA driver packages", msg)
        self.assertEqual(calls, [])

    def test_mixed_request_refused(self):
        msg, calls = self.install(["nvidia-open-dkms", "lib32-nvidia-580xx-utils"], set())
        self.assertIn("mixed NVIDIA driver families", msg)
        self.assertEqual(calls, [])

    def test_steam_lib32_next_to_matching_driver(self):
        for module in ("nvidia-open-dkms", "nvidia-open", "nvidia", "nvidia-lts"):
            rc, calls = self.install(["lib32-nvidia-utils", "steam"], {"nvidia-utils", module})
            self.assertEqual(rc, 0, module)
        rc, _ = self.install(["lib32-nvidia-580xx-utils", "steam"], {"nvidia-580xx-utils", "nvidia-580xx-dkms"})
        self.assertEqual(rc, 0)

    def test_steam_lib32_without_driver_refused(self):
        for installed in (set(), {"nvidia-utils"}):
            msg, calls = self.install(["lib32-nvidia-utils", "steam"], installed)
            self.assertIn("need the matching NVIDIA driver", msg)
            self.assertEqual(calls, [])

    def test_steam_lib32_wrong_family_refused(self):
        msg, calls = self.install(["lib32-nvidia-utils", "steam"], {"nvidia-580xx-utils", "nvidia-580xx-dkms"})
        self.assertNotEqual(msg, 0)
        self.assertEqual(calls, [])

    def test_non_nvidia_request_skips_inventory(self):
        with mock.patch.object(admin.subprocess, "run", side_effect=AssertionError("no inventory needed")), \
             mock.patch.object(admin, "install_with_updates", lambda p: 0):
            self.assertEqual(admin.install_apps(["lib32-vulkan-nouveau", "steam"]), 0)
            self.assertEqual(admin.install_apps(["lib32-vulkan-swrast", "steam"]), 0)


class SteamProviderGuard(unittest.TestCase):
    def install(self, request, installed, rc=0):
        calls = []
        def run(cmd, **kw):
            assert cmd == ["/usr/bin/pacman", "-Qq"], cmd
            return subprocess.CompletedProcess(cmd, rc, stdout="".join(p + "\n" for p in installed), stderr="")
        with mock.patch.object(admin.subprocess, "run", run), \
             mock.patch.object(admin, "install_with_updates", lambda p: calls.append(tuple(p)) or 0):
            try:
                return admin.install_apps(request), calls
            except admin.Refused as e:
                return str(e), calls

    def test_bare_steam_refused_on_clean_system(self):
        msg, calls = self.install(["steam", "gamemode"], set())
        self.assertIn("32-bit Vulkan driver", msg)
        self.assertEqual(calls, [])

    def test_bare_steam_refused_when_inventory_fails(self):
        msg, calls = self.install(["steam"], {"lib32-vulkan-intel"}, rc=1)
        self.assertIn("32-bit Vulkan driver", msg)

    def test_bare_steam_ok_with_installed_provider(self):
        self.assertEqual(self.install(["steam"], {"lib32-vulkan-radeon"})[0], 0)

    def test_named_provider_ok(self):
        for vk in ("lib32-vulkan-swrast", "lib32-vulkan-nouveau", "lib32-vulkan-intel"):
            self.assertEqual(self.install([vk, "steam"], set())[0], 0, vk)


if __name__ == "__main__":
    unittest.main()
