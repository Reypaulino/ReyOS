"""Adapter regression tests without root, Qt, package updates or real cleanup."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center"
sys.path.insert(0, str(APP))
import rust_engine
import flatpak_updates

STATS = {"schema": 1, "cpu": 17.5, "memUsed": 1024, "memTotal": 2048,
         "memPct": 50, "swapUsed": 0, "swapTotal": 0, "swapStatus": "OFF",
         "governor": "N/A", "swappiness": 60, "uptime": "12 minutes"}


class EngineTests(unittest.TestCase):
    def setUp(self):
        rust_engine._failed.clear()
        patch = mock.patch.object(rust_engine, "ENABLED", True)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(rust_engine._failed.clear)

    def result(self, payload):
        return subprocess.CompletedProcess([], 0, json.dumps(payload), "")

    def test_disabled_does_not_launch(self):
        with mock.patch.object(rust_engine, "ENABLED", False), mock.patch("rust_engine.subprocess.run") as run:
            self.assertIsNone(rust_engine.sample_stats())
            run.assert_not_called()

    def test_stats_contract(self):
        with mock.patch("rust_engine.subprocess.run", return_value=self.result(STATS)) as run:
            self.assertEqual(rust_engine.sample_stats(), {k: v for k, v in STATS.items() if k != "schema"})
            self.assertEqual(run.call_args.args[0], [rust_engine.ENGINE, "stats"])
            self.assertEqual(run.call_args.kwargs["timeout"], 0.6)
            self.assertNotIn("shell", run.call_args.kwargs)

    def test_invalid_response_falls_back_once(self):
        for bad in (dict(STATS, schema=True), dict(STATS, cpu=float("nan")),
                    dict(STATS, memUsed=9999), dict(STATS, swappiness="60"),
                    dict(STATS, extra=42)):
            rust_engine._failed.clear()
            with mock.patch("rust_engine.subprocess.run", return_value=self.result(bad)) as run:
                self.assertIsNone(rust_engine.sample_stats())
                self.assertIsNone(rust_engine.sample_stats())
                run.assert_called_once()

    def test_timeout_and_missing_engine(self):
        for error in (FileNotFoundError(), subprocess.TimeoutExpired("stats", .6),
                      subprocess.CalledProcessError(1, "stats")):
            rust_engine._failed.clear()
            with mock.patch("rust_engine.subprocess.run", side_effect=error):
                self.assertIsNone(rust_engine.sample_stats())

    def test_network_and_about_contracts(self):
        network = {"schema": 1, "addresses": [{"iface": "eth0", "address": "192.0.2.1/24"}],
                   "gateway": "", "ports": [{"proto": "tcp", "address": "127.0.0.1:123"}]}
        about = {"schema": 1, "osName": "ReyOS", "kernel": "6.12", "arch": "x86_64",
                 "hostname": "test", "cpuModel": "TEST", "gpuModel": "Unknown"}
        for payload, call in ((network, rust_engine.network_info), (about, rust_engine.about_info)):
            with mock.patch("rust_engine.subprocess.run", return_value=self.result(payload)):
                self.assertEqual(call(), {k: v for k, v in payload.items() if k != "schema"})
        with mock.patch("rust_engine.subprocess.run", return_value=self.result(dict(network, ports=[False]))):
            self.assertIsNone(rust_engine.network_info())
        with mock.patch("rust_engine.subprocess.run", return_value=self.result(dict(about, gpuModel=[]))):
            self.assertIsNone(rust_engine.about_info())

    def test_zero_disk_usage_is_a_valid_result(self):
        with mock.patch("rust_engine.subprocess.run", return_value=self.result({"schema": 1, "bytes": 0})):
            self.assertEqual(rust_engine.flatpak_bytes("/user", "/system"), 0)

    def test_disk_usage_python_fallback(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "user").mkdir()
            (root / "system").mkdir()
            source = root / "user" / "file"
            source.write_bytes(b"x" * 8192)
            os.link(source, root / "system" / "link")
            with mock.patch.object(flatpak_updates, "SCOPES", {"user": root / "user", "system": root / "system"}), \
                 mock.patch.object(rust_engine, "flatpak_bytes", return_value=None):
                self.assertEqual(flatpak_updates.used_bytes(), source.stat().st_blocks * 512)

    @unittest.skipUnless(os.environ.get("REYOS_TEST_ENGINE"), "requires compiled Rust helper")
    def test_real_binary_parity(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            user, system, outside = [root / name for name in ("user", "system", "outside")]
            for path in (user, system, outside):
                path.mkdir()
            source = user / "file"
            source.write_bytes(b"x" * 8192)
            os.link(source, system / "link")
            (outside / "large").write_bytes(b"x" * 32768)
            (user / "symlink").symlink_to(outside, target_is_directory=True)
            with mock.patch.object(flatpak_updates, "SCOPES", {"user": user, "system": system}), \
                 mock.patch.object(rust_engine, "ENGINE", os.environ["REYOS_TEST_ENGINE"]):
                self.assertIsNotNone(rust_engine.sample_stats())
                native = rust_engine.flatpak_bytes(user, system)
                with mock.patch.object(rust_engine, "ENABLED", False):
                    legacy = flatpak_updates.used_bytes()
                self.assertEqual(native, legacy)


if __name__ == "__main__":
    unittest.main()
