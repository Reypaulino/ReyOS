"""reyos-report replaces what points to a person, and keeps what helps."""
import sys
sys.dont_write_bytecode = True
import importlib.machinery
import importlib.util
import json
import pathlib
import unittest
from unittest import mock

SCRIPT = (pathlib.Path(__file__).resolve().parents[1]
          / "reyos-packages/reyos-control-center/files/usr/share/reyos/bin/reyos-report")
loader = importlib.machinery.SourceFileLoader("reyos_report", str(SCRIPT))
R = importlib.util.module_from_spec(importlib.util.spec_from_loader("reyos_report", loader))
loader.exec_module(R)
WORDS = {"maria": "[user]", "Maria Lopez": "[name]", "Lopez": "[name]", "den-pc": "[computer]", "Casa 5G": "[network]"}


class Report(unittest.TestCase):
    def test_private_things_are_replaced(self):
        for text in ("open /home/maria/Taxes/2025 return.pdf: failed", "maria logged in", "user MARIA", "mail maria.l@example.org",
                     "ssid Casa 5G", "host den-pc.lan", "nas.local down", "laptop.tail1234.ts.net", "peer 192.168.0.5:22", "gw 10.0.0.1",
                     "fe80::1a2b:3c4d:5e6f:7a8b%wlan0", "2001:db8:0:1:1:1:1:1", "aa:BB:cc:dd:ee:ff", "SerialNumber: S35ENX1J9", "serial=ABC123",
                     "password=hunter2", 'wifi-psk: "my secret pass"', "TOKEN = abc", "Authorization: Bearer abc.def", "https://x.org/?u=maria",
                     "id 123456789", "550e8400-e29b-41d4-a716-446655440000", "/run/media/maria/USB/photo.jpg", "~/Documents/letter.odt",
                     "-----BEGIN OPENSSH PRIVATE KEY-----\nabcd\n-----END OPENSSH PRIVATE KEY-----"):
            out = R.clean(text, WORDS)
            self.assertIn("[", out, text)
            for secret in ("maria", "Lopez", "Taxes", "return", "example", "Casa", "den-pc", "nas", "tail1234", "192.168", "10.0.0", "1a2b", "db8", "BB:cc",
                           "S35", "ABC123", "hunter2", "my secret", "abc", "x.org", "123456789", "550e", "photo", "letter"):
                self.assertNotIn(secret.lower(), out.lower(), text)

    def test_useful_things_stay(self):
        for text in ("linux 7.3.9.arch1-1", "mesa 1:26.3.2-1", "[2026-12-24T11:33:34-0600] [ALPM] upgraded linux (7.3.8 -> 7.3.9)", "00:02.0 VGA compatible controller: Intel",
                     "kernel: nvme0n1: I/O error, sector 12345", "/usr/lib/qt6/plugins/x.so: undefined symbol", "/dev/nvme0n1p2 ext4 177G 62G"):
            self.assertEqual(R.clean(text, WORDS), text)

    def test_nothing_can_steer_the_terminal(self):
        self.assertEqual(R.clean("a\x1b[2Jb\u202ec\n", {}), "a[2Jbc\n")

    def test_quoted_text_from_the_desktop_is_left_out(self):
        entry = json.dumps({"SYSLOG_IDENTIFIER": "plasmashell", "MESSAGE": 'no image for "My Song - Me" in "Panel.qml"'})
        with mock.patch.object(R, "run", lambda *a, **k: entry):
            self.assertEqual(R.journal(), 'plasmashell: no image for [text] in "Panel.qml"')

    def test_only_logs_about_the_system_are_used(self):
        entries = [{"SYSLOG_IDENTIFIER": "sshd", "MESSAGE": "private"}, {"_COMM": "my-server", "MESSAGE": "private"},
                   {"SYSLOG_IDENTIFIER": "kernel", "MESSAGE": [1, 2]}, {"SYSLOG_IDENTIFIER": "systemd", "MESSAGE": "Failed"},
                   {"SYSLOG_IDENTIFIER": "kernel", "MESSAGE": "[UFW BLOCK] IN=x"}, {"SYSLOG_IDENTIFIER": "systemd", "MESSAGE": "Failed"}, {"SYSLOG_IDENTIFIER": "udisksd", "MESSAGE": ""}]
        with mock.patch.object(R, "run", lambda *a, **k: "\n".join(map(json.dumps, entries)) + "\nnot json"):
            self.assertEqual(R.journal(only=R.SYSTEM), "systemd: Failed   (x2)\nudisksd: ")


if __name__ == "__main__":
    unittest.main()
