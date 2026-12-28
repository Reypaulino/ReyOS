"""Exercise inventory parsing without a real BlueZ bus or PySide installation."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

PROVIDER = (Path(__file__).resolve().parents[1] /
    "reyos-packages/reyos-connect/files/usr/share/reyos/connect/providers/bluetooth_provider.py")


class FakeObjectPath:
    def __init__(self, path):
        self._path = path

    def path(self):
        return self._path


def import_provider():
    core = ModuleType("PySide6.QtCore")
    core.QObject = object
    core.Signal = lambda *a: object()
    core.Slot = lambda *a: lambda fn: fn
    core.SLOT = lambda s: s
    dbus = ModuleType("PySide6.QtDBus")
    for key in ("QDBusConnection", "QDBusInterface", "QDBusMessage", "QDBusServiceWatcher"):
        setattr(dbus, key, object())
    dbus.QDBusObjectPath = FakeObjectPath
    spec = importlib.util.spec_from_file_location("bluetooth_inventory_under_test", PROVIDER)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"PySide6": ModuleType("PySide6"),
                                 "PySide6.QtCore": core, "PySide6.QtDBus": dbus}):
        spec.loader.exec_module(module)
    return module


def busctl(objects):
    """The JSON shape busctl prints: every property is {"type", "data"}."""
    data = {path: {iface: {k: {"type": "v", "data": v} for k, v in props.items()}
                   for iface, props in ifaces.items()} for path, ifaces in objects.items()}
    return SimpleNamespace(stdout=json.dumps({"type": "a{oa{sa{sv}}}", "data": [data]}))


class BluetoothInventoryTests(unittest.TestCase):
    def setUp(self):
        self.bt = import_provider()

    def test_paired_and_discovered_are_distinct(self):
        objects = {
            "/org/bluez/hci0": {self.bt.ADAPTER_IFACE: {"Powered": True}},
            "/org/bluez/hci0/dev_0": {self.bt.DEVICE_IFACE: {
                "Paired": True, "Name": "Test phone", "Address": "00:00:00:00:00:01", "Connected": False}},
            "/org/bluez/hci0/dev_1": {self.bt.DEVICE_IFACE: {
                "Paired": False, "Name": "Test accessory", "Address": "00:00:00:00:00:02"}},
        }
        with patch.object(self.bt, "bluez_available", return_value=True), patch.object(self.bt.subprocess, "run", return_value=busctl(objects)):
            self.assertTrue(self.bt.adapter_status(strict=True)["powered"])
            devices = self.bt.list_paired_devices(strict=True)
            self.assertEqual(len(devices), 1)
            self.assertEqual(devices[0]["name"], "Test phone")
            self.assertFalse(devices[0]["connected"])

    def test_failed_snapshot_is_not_empty_list_in_strict_mode(self):
        with patch.object(self.bt, "bluez_available", return_value=True), patch.object(self.bt.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "busctl")):
            with self.assertRaises(subprocess.CalledProcessError):
                self.bt.list_paired_devices(strict=True)
            with self.assertRaises(subprocess.CalledProcessError):
                self.bt.adapter_status(strict=True)
            self.assertEqual(self.bt.list_paired_devices(), [])

    def test_missing_service_is_distinct_from_empty_inventory(self):
        with patch.object(self.bt, "bluez_available", return_value=False):
            self.assertFalse(self.bt.adapter_status(strict=True)["available"])
            self.assertEqual(self.bt.list_paired_devices(strict=True), [])
        with patch.object(self.bt, "bluez_available", return_value=True), patch.object(self.bt.subprocess, "run", return_value=busctl({})):
            self.assertTrue(self.bt.adapter_status(strict=True)["available"])
            self.assertFalse(self.bt.adapter_status(strict=True)["hasAdapter"])

    def test_a_powered_adapter_wins_over_one_that_is_off(self):
        objects = {f"/org/bluez/hci{i}": {self.bt.ADAPTER_IFACE: {"Powered": bool(i)}} for i in (0, 1)}
        with patch.object(self.bt, "bluez_available", return_value=True), patch.object(self.bt.subprocess, "run", return_value=busctl(objects)):
            self.assertTrue(self.bt.adapter_status(strict=True)["powered"])

    def test_unreadable_reply_is_an_error_not_a_crash(self):
        for out in ("", "not json", "{}", '{"data": []}', '{"data": [[]]}', '{"data": [{"/": {"x": {"y": 1}}}]}'):
            with self.subTest(out), patch.object(self.bt, "bluez_available", return_value=True), \
                    patch.object(self.bt.subprocess, "run", return_value=SimpleNamespace(stdout=out)):
                self.assertEqual(self.bt.list_paired_devices(), [])
                with self.assertRaises(Exception):
                    self.bt.list_paired_devices(strict=True)

    def test_phone_session_uses_the_object_path(self):
        self.assertEqual(self.bt._object_path(FakeObjectPath("/session0")), "/session0")

    def test_no_live_call_probe_is_not_tested(self):
        self.assertEqual(self.bt.probe_calls()["result"], "NOT_TESTED")


if __name__ == "__main__":
    unittest.main()
