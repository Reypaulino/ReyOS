"""Headless tests for the real pure-Python diagnostic aggregator."""
from pathlib import Path
import sys
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "reyos-packages/reyos-connect/files/usr/share/reyos/connect"))
from providers import connection_diagnostics as diag


def fail(*args, **kwargs):
    raise RuntimeError("simulated provider failure")


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.bt = SimpleNamespace(
            adapter_status=lambda **kw: {"available": True, "hasAdapter": True, "powered": True},
            list_paired_devices=lambda **kw: [],
            probe_contacts=fail, probe_messages=fail, probe_calls=fail,
        )
        self.vpn = SimpleNamespace(
            detect_backends=lambda: {"tailscale": True, "wireguard": True},
            tailscale_status=lambda: {"connected": False},
            wireguard_status=lambda: {"active": "wg0"},
            test_remote_connection=fail,
        )

    def rows(self, kde=lambda: True, ssh=lambda: {"active": False}, firewall=lambda: None):
        return {r["check"]: r for r in diag.collect(kde, self.bt, self.vpn, ssh, firewall)}

    def test_powered_adapter_and_no_devices_are_distinct(self):
        rows = self.rows()
        self.assertEqual(rows["BlueZ"]["result"], "PASS")
        self.assertEqual(rows["Bluetooth adapter"]["result"], "PASS")
        self.assertEqual(rows["Bluetooth pairing"]["result"], "NOT_TESTED")

    def test_adapter_powered_off(self):
        self.bt.adapter_status = lambda **kw: {"available": True, "hasAdapter": True, "powered": False}
        self.assertEqual(self.rows()["Bluetooth adapter"]["result"], "FAIL")

    def test_no_adapter(self):
        self.bt.adapter_status = lambda **kw: {"available": True, "hasAdapter": False, "powered": False}
        self.bt.list_paired_devices = fail
        rows = self.rows()
        self.assertEqual(rows["Bluetooth adapter"]["result"], "FAIL")
        self.assertEqual(rows["Bluetooth pairing"]["result"], "NOT_TESTED")

    def test_missing_bluez(self):
        self.bt.adapter_status = lambda **kw: {"available": False, "hasAdapter": False, "powered": False}
        rows = self.rows()
        self.assertEqual(rows["BlueZ"]["result"], "FAIL")
        self.assertEqual(rows["Bluetooth adapter"]["result"], "NOT_TESTED")

    def test_independent_vpn_providers(self):
        rows = self.rows()
        self.assertEqual(rows["Tailscale"]["result"], "NOT_CONNECTED")
        self.assertEqual(rows["WireGuard"]["result"], "PASS")
        self.assertEqual(rows["Remote route"]["result"], "NOT_TESTED")

    def test_tailscale_without_an_answer_is_an_error_not_off(self):
        self.vpn.tailscale_status = lambda: {"connected": False, "serviceActive": True, "backendState": ""}
        self.assertEqual(self.rows()["Tailscale"]["result"], "ERROR")
        self.vpn.tailscale_status = lambda: {"connected": False, "serviceActive": True, "backendState": "Stopped"}
        self.assertEqual(self.rows()["Tailscale"]["result"], "NOT_CONNECTED")

    def test_failed_providers_preserve_other_rows(self):
        self.bt.adapter_status = fail
        self.vpn.tailscale_status = fail
        rows = self.rows(kde=fail, ssh=fail, firewall=fail)
        for check in ("KDE Connect", "Bluetooth adapter / BlueZ", "Tailscale", "SSH", "Firewall"):
            self.assertEqual(rows[check]["result"], "ERROR")
        self.assertEqual(rows["WireGuard"]["result"], "PASS")

    def test_pairing_read_error_not_empty_inventory(self):
        self.bt.list_paired_devices = fail
        rows = self.rows()
        self.assertEqual(rows["Bluetooth pairing"]["result"], "ERROR")
        self.assertEqual(rows["WireGuard"]["result"], "PASS")

    def test_phone_needs_explicit_capability_tests(self):
        self.bt.list_paired_devices = lambda **kw: [{"name": "Test iPhone"}]
        rows = self.rows()
        self.assertEqual(rows["iPhone pairing"]["result"], "PASS")
        for label in ("Contacts", "Messages", "Calls"):
            self.assertEqual(rows[label]["result"], "NOT_TESTED")

    def test_firewall_failure_is_not_false_denial(self):
        rows = self.rows()
        self.assertEqual(rows["Firewall"]["result"], "NOT_TESTED")
        self.assertEqual(self.rows(firewall=lambda: False)["Firewall"]["result"], "FAIL")

    def test_firewall_rules(self):
        allowed = diag.kde_connect_allowed
        self.assertTrue(allowed("Status: active\nKDEConnect                 ALLOW       Anywhere\n"))
        self.assertTrue(allowed("1714:1764/tcp ALLOW IN Anywhere\n1714:1764/udp ALLOW IN Anywhere\n"))
        self.assertFalse(allowed("1714:1764/tcp              ALLOW       Anywhere\n"))
        self.assertFalse(allowed("KDEConnect                 DENY        Anywhere\n"))
        self.assertFalse(allowed("KDEConnect                 ALLOW OUT   Anywhere\n"))
        self.assertFalse(allowed("1714:1764/tcp ALLOW Anywhere\n1714:1764/udp (v6) ALLOW Anywhere (v6)\n"))
        self.assertFalse(allowed("Status: active\n"))

    def test_firewall_timeout_and_permission_error(self):
        with patch.object(diag.subprocess, "run", return_value=SimpleNamespace(returncode=1, stdout="")):
            self.assertIsNone(diag.firewall_status())
        with patch.object(diag.subprocess, "run", side_effect=subprocess.TimeoutExpired("status", 10)):
            rows = self.rows(firewall=diag.firewall_status)
            self.assertEqual(rows["Firewall"]["result"], "ERROR")
            self.assertEqual(rows["WireGuard"]["result"], "PASS")


if __name__ == "__main__":
    unittest.main()
