"""Qt-free tests for the Connect adapter, fallback, and safe package upgrade."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

PACKAGE = Path(__file__).resolve().parents[1] / "reyos-packages/reyos-connect"
sys.path.insert(0, str(PACKAGE / "files/usr/share/reyos/connect"))
from providers import linked_devices, rust_engine, sync_provider, vpn_provider


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"REYOS_RUST_CONNECT": "1", "REYOS_CONNECT_LEGACY": "0"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.helper = Path(self.temp.name) / "helper"
        self.engine = patch.object(rust_engine, "ENGINE", str(self.helper))
        self.engine.start()
        self.addCleanup(self.engine.stop)

    def script(self, source):
        self.helper.write_text("#!/usr/bin/env python3\n" + source)
        self.helper.chmod(0o700)

    def test_disabled_and_legacy(self):
        self.script("raise RuntimeError('should not run')")
        with patch.object(rust_engine, "_exchange") as exchange:
            with patch.dict(os.environ, {"REYOS_RUST_CONNECT": "0"}):
                self.assertIsNone(rust_engine.call("bluetooth"))
            with patch.dict(os.environ, {"REYOS_CONNECT_LEGACY": "1"}):
                self.assertIsNone(rust_engine.call("bluetooth"))
            self.assertIsNone(rust_engine.call("probe"))
            exchange.assert_not_called()

    def test_roundtrip_large_input(self):
        self.script("import sys,json; d=json.load(sys.stdin); print(json.dumps(len(d['text'])))")
        self.assertEqual(rust_engine.call("tailscale-summary", {"text": "x" * 200000}), 200000)

    def test_missing_nonzero_malformed_or_oversized(self):
        self.assertIsNone(rust_engine.call("bluetooth"))
        for source in ("raise SystemExit(1)", "print('not json')", "print('x'*5000000)"):
            self.script(source)
            self.assertIsNone(rust_engine.call("bluetooth"))

    def test_timeout_and_request_limit(self):
        self.script("import time; time.sleep(10)")
        with patch.object(rust_engine, "TIMEOUT", 0.1):
            self.assertIsNone(rust_engine.call("bluetooth"))
        with patch.object(rust_engine, "_exchange") as exchange:
            self.assertIsNone(rust_engine.call("tailscale-summary", {"text": "x"*5000000}))
            exchange.assert_not_called()


class VpnTests(unittest.TestCase):
    def test_tailscale_parity_and_no_secrets(self):
        data = {"BackendState": "Running", "HaveNodeKey": True,
                "AuthURL": "https://example.invalid/private", "PrivateKey": "secret",
                "TailscaleIPs": ["100.64.1.1"], "Peer": {
                    "b": {"DNSName": "phone.example.", "TailscaleIPs": ["100.64.1.2"], "Online": True, "OS": "iOS", "Key": "private"},
                    "a": {"HostName": "other", "Online": False}}}
        def run(argv):
            return subprocess.CompletedProcess(argv, 0, "active" if argv[0] == "systemctl" else json.dumps(data), "")
        with patch.object(vpn_provider, "tailscale_installed", return_value=True), \
             patch.object(vpn_provider, "_run", side_effect=run), \
             patch.object(vpn_provider, "tailscale_operator", return_value=""), \
             patch.object(rust_engine, "enabled", return_value=True), \
             patch.object(rust_engine, "call", return_value={"connected": False}) as call:
            status = vpn_provider.tailscale_status()
        self.assertTrue(status["connected"])  # malformed/mismatch retains Python
        self.assertEqual(status["authUrl"], data["AuthURL"])
        self.assertEqual([p["name"] for p in status["peers"]], ["phone", "other"])
        request = call.call_args.args[1]
        self.assertEqual(request["Peer"][0]["DNSName"], "phone.example.")
        self.assertNotIn("AuthURL", request)
        self.assertNotIn("PrivateKey", request)
        self.assertNotIn("Key", request["Peer"][0])

    def test_wireguard_escaped_name_and_denied_profiles(self):
        self.assertEqual(vpn_provider._nmcli_fields(r"VPN\:Home\\Office:wireguard:yes"),
                         ["VPN:Home\\Office", "wireguard", "yes"])
        with patch.object(vpn_provider.os, "scandir", side_effect=PermissionError):
            self.assertIsNone(vpn_provider._wg_quick_conf_profiles())
        with patch.object(vpn_provider, "_wg_quick_units", return_value={}), \
             patch.object(vpn_provider, "_wg_quick_conf_profiles", return_value=None), \
             patch.object(vpn_provider, "_nmcli_wireguard", return_value=[]), \
             patch.object(rust_engine, "call", return_value={"active": "fake"}):
            self.assertFalse(vpn_provider.wireguard_status()["profilesReadable"])


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "linked-devices.json"
        self.patcher = patch.object(linked_devices, "LINKS_PATH", self.path)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def test_preserve_links_and_permissions(self):
        self.path.write_text('{"old":"AA:BB:CC:DD:EE:FF"}')
        linked_devices.link("new", "00:11:22:33:44:55")
        self.assertEqual(linked_devices.get_linked_mac("old"), "AA:BB:CC:DD:EE:FF")
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        linked_devices.unlink("old")
        self.assertEqual(linked_devices.all_links(), {"new": "00:11:22:33:44:55"})

    def test_bad_data_or_busy_lock_not_overwritten(self):
        self.path.write_text("bad json")
        with self.assertRaises(ValueError):
            linked_devices.link("new", "00:11:22:33:44:55")
        self.assertEqual(self.path.read_text(), "bad json")
        with linked_devices._locked():
            with self.assertRaises(BlockingIOError):
                linked_devices.unlink("new")
        self.assertEqual(self.path.read_text(), "bad json")


class SyncTests(unittest.TestCase):
    def test_one_batch_missing_metrics_not_zero(self):
        folders = [{"id": "one"}, {"id": "two"}]
        def get(path):
            return {"folders": folders} if path == "/rest/config" else {"state": "idle"}
        with patch.object(sync_provider, "_get", side_effect=get), patch.object(rust_engine, "call", return_value=None) as call:
            self.assertEqual(len(sync_provider.list_folders()), 2)
        call.assert_called_once()
        self.assertEqual(call.call_args.args[0], "sync-summaries")
        self.assertIsNone(call.call_args.args[1][0]["needBytes"])

    def test_loopback_and_redirect_policy(self):
        self.assertEqual(sync_provider._base_url("127.0.0.1:8384", False), "http://127.0.0.1:8384")
        with self.assertRaises(sync_provider.SyncApiError):
            sync_provider._base_url("192.0.2.1:8384", False)
        self.assertIsNone(sync_provider._NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.invalid"))


@unittest.skipUnless(os.environ.get("REYOS_TEST_CONNECT_ENGINE"), "native Rust binary not available")
class NativeTests(unittest.TestCase):
    def command(self, command, payload):
        result = subprocess.run([os.environ["REYOS_TEST_CONNECT_ENGINE"], command],
                                input=json.dumps(payload), text=True, capture_output=True, check=True, timeout=5)
        return json.loads(result.stdout)

    def test_actual_tailscale_ip_names_and_order(self):
        data = {"BackendState": "Running", "HaveNodeKey": True, "TailscaleIPs": ["100.64.1.1"],
                "Peer": [{"DNSName": "first.example.", "TailscaleIPs": ["100.64.1.2"]}, {"HostName": "second"}]}
        result = self.command("tailscale-summary", data)
        self.assertEqual(result["selfIp"], "100.64.1.1")
        self.assertEqual(result["peers"][0]["ip"], "100.64.1.2")
        self.assertEqual([p["name"] for p in result["peers"]], ["first", "second"])

    def test_actual_batch_unknown_state(self):
        result = self.command("sync-summaries", [
            {"state": "idle", "paused": False},
            {"state": "idle", "paused": False, "errors": 0, "needBytes": 0, "globalBytes": 0}])
        self.assertEqual(result[0]["status"], "NOT_TESTED")
        self.assertIsNone(result[0]["completionPercent"])
        self.assertEqual(result[1]["status"], "UP_TO_DATE")


if __name__ == "__main__":
    unittest.main()
