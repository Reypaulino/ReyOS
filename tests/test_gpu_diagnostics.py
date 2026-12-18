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
        self.assertEqual(gpu.classify(cards(),query((gpu.LEGACY[0],)))["nvidiaDriverState"],"review")
        self.assertEqual(gpu.classify(cards(),lambda args: None)["nvidiaDriverState"],"unknown")


if __name__ == "__main__":
    unittest.main()
