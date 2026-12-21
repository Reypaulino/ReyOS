"""Control Center > Gaming's Steam install: which 32-bit Vulkan driver it adds.

Run: python3 -m unittest tests.test_steam_vulkan (no Qt, nothing installed).
"""
import importlib.util
import subprocess
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CC = ROOT / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center"
spec = importlib.util.spec_from_file_location("steam_options", CC / "steam_options.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
ADMIN = (ROOT / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/bin/reyos-admin").read_text()


class VulkanPackagesTest(unittest.TestCase):
    def test_intel_and_amd_unchanged(self):
        self.assertEqual(S.vulkan_packages("lib32-vulkan-intel", None), ["lib32-vulkan-intel"])
        self.assertEqual(S.vulkan_packages("lib32-vulkan-radeon", None), ["lib32-vulkan-radeon"])

    def test_nvidia_without_driver_never_gets_nvidia_library(self):
        self.assertEqual(S.vulkan_packages("lib32-nvidia-utils", None), ["lib32-vulkan-nouveau"])

    def test_old_nvidia_card_stays_on_nouveau(self):
        self.assertEqual(S.vulkan_packages("lib32-vulkan-nouveau", None), ["lib32-vulkan-nouveau"])

    def test_installed_driver_family_wins(self):
        self.assertEqual(S.vulkan_packages("lib32-nvidia-utils", "lib32-nvidia-utils"), ["lib32-nvidia-utils"])
        # Detector says current family, the installed driver is 580xx: never mix.
        self.assertEqual(S.vulkan_packages("lib32-nvidia-utils", "lib32-nvidia-580xx-utils"), ["lib32-nvidia-580xx-utils"])

    def test_hybrid_with_driver_keeps_builtin_graphics_driver(self):
        self.assertEqual(S.vulkan_packages("lib32-vulkan-intel", "lib32-nvidia-utils"),
                         ["lib32-nvidia-utils", "lib32-vulkan-intel"])

    def test_unknown_gpu_names_software_vulkan(self):
        self.assertEqual(S.vulkan_packages("", None), ["lib32-vulkan-swrast"])

    def test_every_result_is_allowed_by_reyos_admin(self):
        for pkg in ("lib32-vulkan-intel", "lib32-vulkan-radeon", "lib32-vulkan-nouveau",
                    "lib32-vulkan-swrast", "lib32-nvidia-utils", "lib32-nvidia-580xx-utils"):
            self.assertIn(f'"{pkg}"', ADMIN, pkg)


class DetectionTest(unittest.TestCase):
    def test_detector_failure_or_crash_is_unknown(self):
        self.assertEqual(S.detected_lib32_vulkan(lambda *a, **k: types.SimpleNamespace(stdout="lib32-nvidia-utils\n", returncode=1)), "")
        def boom(*a, **k):
            raise subprocess.TimeoutExpired("x", 30)
        self.assertEqual(S.detected_lib32_vulkan(boom), "")
        self.assertEqual(S.detected_lib32_vulkan(lambda *a, **k: types.SimpleNamespace(stdout="lib32-vulkan-radeon\n", returncode=0)), "lib32-vulkan-radeon")

    def lookup(self, installed, rc=0):
        return S.installed_nvidia_lib32(lambda argv, **k: types.SimpleNamespace(stdout="\n".join(installed), returncode=rc))

    def test_installed_family_lookup(self):
        self.assertEqual(self.lookup(["nvidia-utils", "nvidia-open-dkms"]), "lib32-nvidia-utils")
        self.assertEqual(self.lookup(["nvidia-utils", "nvidia-lts"]), "lib32-nvidia-utils")
        self.assertEqual(self.lookup(["nvidia-580xx-utils", "nvidia-580xx-dkms"]), "lib32-nvidia-580xx-utils")

    def test_userspace_without_kernel_module_is_not_a_driver(self):
        self.assertIsNone(self.lookup(["nvidia-utils"]))
        self.assertIsNone(self.lookup(["nvidia-580xx-utils", "nvidia-open-dkms"]))  # families don't pair
        self.assertIsNone(self.lookup([]))

    def test_lookup_failure_is_no_driver(self):
        self.assertIsNone(self.lookup(["nvidia-utils", "nvidia-open-dkms"], rc=1))
        self.assertIsNone(S.installed_nvidia_lib32(lambda *a, **k: (_ for _ in ()).throw(OSError())))


class SteamInstallUsesRuleTest(unittest.TestCase):
    def test_install_gaming_calls_the_rule(self):
        src = (CC / "main.py").read_text()
        start = src.index("    def installGaming(self):")
        body = src[start:src.index("# ---- Emulation", start)]
        self.assertIn("steam_options.vulkan_packages(", body)
        self.assertNotIn("reyos-gpu-detect", body)


if __name__ == "__main__":
    unittest.main()
