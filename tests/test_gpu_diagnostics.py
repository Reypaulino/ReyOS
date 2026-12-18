from pathlib import Path
import subprocess
import sys
import unittest

APP = Path(__file__).resolve().parents[1] / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center"
sys.path.insert(0, str(APP))
import gpu_diagnostics as gpu


def cards(driver="nouveau"):
    return [{"vendor":"intel","driver":"i915"},
            {"vendor":"nvidia","driver":driver,"nvidiaLegacySupported":True,"nvidiaOpenSupported":False}]


def query(installed=(), module=1):
    def run(argv):
        return subprocess.CompletedProcess(argv, 0, "\n".join(installed), "") if argv[0] == "pacman" else subprocess.CompletedProcess(argv,module)
    return run


class DriverTests(unittest.TestCase):
    def test_fresh_hybrid_legacy(self):
        info = gpu.classify(cards(),query())
        self.assertTrue(info["needsNvidiaDriver"])
        self.assertTrue(info["nvidiaLegacy"])
        self.assertIn("hybrid",info["nvidiaDriverDetail"])

    def test_wrong_family_not_marked_ready(self):
        info = gpu.classify(cards(),query(gpu.OPEN))
        self.assertEqual(info["nvidiaDriverState"],"review")
        self.assertFalse(info["needsNvidiaDriver"])
        self.assertFalse(info["nvidiaRestartNeeded"])

    def test_missing_kernel_module(self):
        info = gpu.classify(cards(),query(gpu.LEGACY),kernel="test")
        self.assertEqual(info["nvidiaDriverState"],"review")
        self.assertFalse(info["nvidiaRestartNeeded"])

    def test_active_and_not_bound(self):
        self.assertEqual(gpu.classify(cards("nvidia"),query(gpu.LEGACY))["nvidiaDriverState"],"active")
        self.assertTrue(gpu.classify(cards(),query(gpu.LEGACY,0),kernel="test")["nvidiaRestartNeeded"])

    def test_partial_or_unknown(self):
        # Same family, partly installed, nouveau running: offer to complete it.
        for partial in ((gpu.LEGACY[0],), (gpu.LEGACY[1],)):
            info = gpu.classify(cards(),query(partial))
            self.assertEqual(info["nvidiaDriverState"],"partial")
            self.assertTrue(info["needsNvidiaDriver"])
        # Partial set but NVIDIA bound: review, never a second install.
        info = gpu.classify(cards("nvidia"),query((gpu.LEGACY[1],)))
        self.assertEqual(info["nvidiaDriverState"],"review")
        self.assertFalse(info["needsNvidiaDriver"])
        # A prebuilt module package plus utils is not "partial": review it.
        modern = [{"vendor":"nvidia","driver":"nouveau","nvidiaLegacySupported":False,"nvidiaOpenSupported":True}]
        for prebuilt in ("nvidia-open", "nvidia-open-lts"):
            info = gpu.classify(modern,query((prebuilt, "nvidia-utils")))
            self.assertEqual(info["nvidiaDriverState"],"review")
            self.assertFalse(info["needsNvidiaDriver"])
        # Wrong family stays a conflict even if partial.
        self.assertFalse(gpu.classify(cards(),query((gpu.OPEN[1],)))["needsNvidiaDriver"])
        self.assertEqual(gpu.classify(cards(),lambda args: None)["nvidiaDriverState"],"unknown")


if __name__ == "__main__":
    unittest.main()
