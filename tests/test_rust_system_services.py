"""Native parity, rollback dispatch, and live read-only diagnostics; no real updates."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "reyos-packages/reyos-base"
LEGACY = BASE / "files/usr/share/reyos/bin/reyos-gpu-detect"
NOTIFY = ROOT / "reyos-packages/reyos-control-center/files/usr/share/reyos/bin/reyos-update-notify.sh"
DISPATCH = BASE / "gpu-detect-dispatch"
NATIVE = os.environ.get("REYOS_TEST_SYSTEM_SERVICES")


def invoke(binary, args, env):
    return subprocess.check_output([*binary, *args], env=env, text=True, timeout=5).strip()


class SystemServices(unittest.TestCase):
    def test_dispatch_rollback_and_native_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = root / "legacy"
            legacy.write_text("#!/bin/sh\nprintf 'legacy:%s\\n' \"$*\"\n")
            native = root / "native"
            native.write_text("#!/bin/sh\nprintf 'native:%s\\n' \"$*\"\n")
            for p in (legacy, native):
                p.chmod(0o755)
            wrapper = root / "wrapper"
            wrapper.write_text(DISPATCH.read_text().replace("/usr/bin/reyos-system-services", str(native))
                               .replace("/usr/share/reyos/bin/reyos-gpu-detect-python", str(legacy)))
            cmd = ["sh", str(wrapper)]
            env = dict(os.environ, REYOS_SYSTEM_SERVICES_LEGACY="0")
            self.assertEqual(invoke(cmd, ["--packages"], env), "native:gpu --packages")
            self.assertEqual(invoke(cmd, ["--json"], dict(env, REYOS_SYSTEM_SERVICES_LEGACY="1")), "legacy:--json")
            native.write_text("#!/bin/sh\nexit 1\n")
            self.assertEqual(invoke(cmd, ["--json"], env), "legacy:--json")
            native.unlink()
            self.assertEqual(invoke(cmd, ["--json"], env), "legacy:--json")

    def test_notifier_does_not_terminate_control_center(self):
        self.assertNotIn("pkill", NOTIFY.read_text())
        self.assertIn("REYOS_CC_INITIAL_PAGE", NOTIFY.read_text())

    @unittest.skipUnless(NATIVE, "requires native build")
    def test_native_gpu_parity(self):
        cases = [
            [], [(0x8086, 0x1916)], [(0x1002, 0x1234)],
            [(0x10de, 0x134d)], [(0x8086, 0x1916), (0x10de, 0x134d)],
            [(0x10de, 0x1e00)], [(0x10de, 0x1e00), (0x10de, 0x134d)],
            [(0x10de, 0x133f)], [(0x10de, 0x1dff)], [(0x1234, 1)],
            [(0x1002, 0x1234), (0x8086, 0x1916), (0x10de, 0x1e00)],
        ]
        for cards in cases:
            with self.subTest(cards=cards), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                for i, (vendor, device) in enumerate(cards):
                    slot = root / f"0000:0{i}:00.0"
                    slot.mkdir()
                    for name, value in (("vendor", vendor), ("device", device), ("class", 0x030200)):
                        (slot / name).write_text(f"0x{value:x}\n")
                broken = root / "0000:20:00.0"
                broken.mkdir()
                (broken / "class").write_text("0x030000")
                (broken / "vendor").write_text("not hex")
                ignored = root / "0000:21:00.0"
                ignored.mkdir()
                for name, value in (("vendor", 0x10de), ("device", 0x1e00), ("class", 0x020000)):
                    (ignored / name).write_text(hex(value))
                env = dict(os.environ, REYOS_GPU_SYSFS=str(root))
                for mode in ("--json", "--packages", "--lib32-vulkan"):
                    a = invoke([sys.executable, str(LEGACY)], [mode], env)
                    b = invoke([NATIVE, "gpu"], [mode], env)
                    if mode == "--json":
                        self.assertEqual(json.loads(a), json.loads(b))
                    else:
                        self.assertEqual(a, b)

    @unittest.skipUnless(NATIVE, "requires native build")
    def test_native_recent_update_stamp_skips_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".last_pkg_update").touch()
            self.assertEqual(invoke([NATIVE], ["update-message"], dict(os.environ, HOME=tmp)), "")

    @unittest.skipUnless(NATIVE, "requires native build")
    def test_memory_live_and_bound(self):
        result = json.loads(invoke([NATIVE], ["memory"], os.environ))
        self.assertEqual(result["schema"], 1)
        self.assertGreater(result["memTotalKiB"], 0)
        self.assertEqual(result["memUsedKiB"], max(0, result["memTotalKiB"] - result["memAvailableKiB"]))
        self.assertLessEqual(len(result["processes"]), 10)
        self.assertEqual([p["rssKiB"] for p in result["processes"]],
                         sorted([p["rssKiB"] for p in result["processes"]], reverse=True))
        self.assertTrue(all(p["pssKiB"] is None for p in result["processes"]))
        self.assertEqual(json.loads(invoke([NATIVE], ["memory-watch", "1", "10"], os.environ))["schema"], 1)
        invalid = subprocess.run([NATIVE, "memory-watch", "1000", "1"], capture_output=True, timeout=5)
        self.assertNotEqual(invalid.returncode, 0)


if __name__ == "__main__":
    unittest.main()
