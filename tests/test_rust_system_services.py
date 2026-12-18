"""Native parity, rollback dispatch, and live read-only diagnostics; no real updates."""
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import time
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
    def isolated_bin(self, root, mocks):
        """A PATH holding only the given mocks plus allowlisted read-only
        tools, so no real pacman/flatpak/notify-send can ever be reached.
        Fails closed if the mocks can't run (e.g. a noexec temp dir)."""
        bindir = root / "bin"
        bindir.mkdir()
        for name, body in mocks.items():
            tool = bindir / name
            tool.write_text(f"#!/bin/sh\n{body}\n")
            tool.chmod(0o755)
        for name in ("sh", "bash", "env", "cat", "date", "stat", "wc", "sleep", "setsid", "printf"):
            real = shutil.which(name)
            if real and name not in mocks:
                (bindir / name).symlink_to(real)
        (bindir / "python3").symlink_to(sys.executable)
        for name in mocks:
            probe = subprocess.run(["/bin/sh", "-c", f"command -v {name}"], capture_output=True, text=True,
                                   env={"PATH": str(bindir)})
            if probe.stdout.strip() != str(bindir / name) or not os.access(bindir / name, os.X_OK):
                self.fail(f"mock {name} is not executable here; refusing to run")
        return str(bindir)

    def wrapper(self, root, native, legacy):
        wrapper = root / "reyos-gpu-detect"
        wrapper.write_text(DISPATCH.read_text().replace("/usr/bin/reyos-system-services", str(native))
                           .replace("/usr/share/reyos/bin/reyos-gpu-detect-python", str(legacy)))
        wrapper.chmod(0o755)
        return wrapper

    def test_dispatch_rollback_and_native_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = root / "legacy"
            legacy.write_text("import sys\nprint('legacy:' + ' '.join(sys.argv[1:]))\n")
            native = root / "native"
            native.write_text("#!/bin/sh\nprintf 'native:%s\\n' \"$*\"\n")
            native.chmod(0o755)
            wrapper = self.wrapper(root, native, legacy)
            env = dict(os.environ, REYOS_SYSTEM_SERVICES_LEGACY="0")
            # Both ways callers run it: directly, and `python3 path` (older installers).
            for cmd in ([str(wrapper)], [sys.executable, str(wrapper)]):
                with self.subTest(cmd=cmd[0]):
                    native.write_text("#!/bin/sh\nprintf 'native:%s\\n' \"$*\"\n")
                    self.assertEqual(invoke(cmd, ["--packages"], env), "native:gpu --packages")
                    self.assertEqual(invoke(cmd, ["--json"], dict(env, REYOS_SYSTEM_SERVICES_LEGACY="1")),
                                     "legacy:--json")
                    # Partial output then failure: only the fallback's output appears.
                    native.write_text("#!/bin/sh\nprintf 'nvidia-open-dkms'\nexit 1\n")
                    self.assertEqual(invoke(cmd, ["--json"], env), "legacy:--json")
            native.unlink()
            self.assertEqual(invoke([str(wrapper)], ["--json"], env), "legacy:--json")

    def test_installer_consumer_gets_packages_from_every_backend(self):
        """The real Calamares step, run against the public detector path."""
        hw = (ROOT / "reyos-packages/reyos-calamares/files/usr/share/reyos/bin/reyos-hw-drivers").read_text()
        fixtures = {
            "nvidia-only": ([(0x10de, 0x1e00)], "nvidia-open-dkms nvidia-utils"),
            # Policy: hybrid laptops stay on mesa; Drivers page adds NVIDIA by choice.
            "hybrid": ([(0x8086, 0x1916), (0x10de, 0x1e00)], ""),
            "maxwell": ([(0x8086, 0x591b), (0x10de, 0x134d)], ""),
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log = root / "pacman.log"
            path = self.isolated_bin(root, {
                "pacman": f"echo \"$*\" >> {log}",
                "systemctl": f"echo \"systemctl $*\" >> {log}",
            })
            failing = root / "failing"
            failing.write_text("#!/bin/sh\nprintf 'garbage'\nexit 1\n")
            failing.chmod(0o755)
            backends = {"absent": root / "missing", "failed": failing}
            if NATIVE:
                backends["native"] = Path(NATIVE)
            for label, (cards, expected) in fixtures.items():
                sysfs = root / f"sys-{label}"
                sysfs.mkdir()
                for i, (vendor, device) in enumerate(cards):
                    slot = sysfs / f"0000:0{i}:00.0"
                    slot.mkdir()
                    for name, value in (("vendor", vendor), ("device", device), ("class", 0x030000)):
                        (slot / name).write_text(f"0x{value:x}\n")
                for backend, native in [*backends.items(), ("forced-legacy", Path(NATIVE or root / "missing"))]:
                    with self.subTest(fixture=label, backend=backend):
                        wrapper = self.wrapper(root, native, LEGACY)
                        script = root / "hw-drivers"
                        script.write_text(hw.replace("/usr/share/reyos/bin/reyos-gpu-detect", str(wrapper)))
                        log.write_text("")
                        env = dict(os.environ, PATH=path, REYOS_GPU_SYSFS=str(sysfs),
                                   REYOS_SYSTEM_SERVICES_LEGACY="1" if backend == "forced-legacy" else "0")
                        out = subprocess.run(["sh", str(script)], env=env, capture_output=True, text=True, timeout=20)
                        self.assertEqual(out.returncode, 0, out.stderr)
                        self.assertNotIn("garbage", out.stdout + log.read_text())
                        if expected:
                            self.assertNotIn("No extra GPU drivers needed", out.stdout)
                            self.assertTrue(expected in log.read_text() or "reyos-nvidia-firstboot" in log.read_text(),
                                            out.stdout + log.read_text())
                        else:
                            self.assertIn("No extra GPU drivers needed", out.stdout)
                            self.assertEqual(log.read_text(), "")

    def test_notifier_falls_back_and_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sent = root / "sent"
            path = self.isolated_bin(root, {
                "pacman": "printf 'a 1 -> 2\\nb 1 -> 2\\n'",
                "flatpak": "printf 'org.x.App\\n'",
                "notify-send": f"for a; do last=$a; done; printf '%s' \"$last\" > {sent}",
            })
            native = root / "native"
            script = root / "notify.sh"
            script.write_text(NOTIFY.read_text().replace("/usr/bin/reyos-system-services", str(native)))
            env = dict(os.environ, HOME=tmp, PATH=path, REYOS_SYSTEM_SERVICES_LEGACY="0")
            cases = (
                ("#!/bin/sh\necho 'Native says hi'\n", "Native says hi"),
                ("#!/bin/sh\necho partial; exit 1\n", "Updates available: 2 system package(s), 1 Flatpak app(s)."),
                (None, "Updates available: 2 system package(s), 1 Flatpak app(s)."),
            )
            for body, expected in cases:
                with self.subTest(native=body):
                    if body is None:
                        native.unlink()
                    else:
                        native.write_text(body)
                        native.chmod(0o755)
                    sent.unlink(missing_ok=True)
                    subprocess.run(["bash", str(script)], env=env, timeout=10, check=True)
                    for _ in range(50):
                        if sent.exists() and sent.read_text():
                            break
                        time.sleep(0.1)
                    self.assertEqual(sent.read_text(), expected)
            # Native reports nothing due (recent stamp): nothing is sent at all.
            native.write_text("#!/bin/sh\nexit 0\n")
            native.chmod(0o755)
            sent.unlink(missing_ok=True)
            subprocess.run(["bash", str(script)], env=env, timeout=10, check=True)
            time.sleep(0.5)
            self.assertFalse(sent.exists())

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
    def test_native_rejects_non_utf8_arguments(self):
        result = subprocess.run([NATIVE.encode(), b"gpu", b"\xff"], capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"valid UTF-8", result.stderr)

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
