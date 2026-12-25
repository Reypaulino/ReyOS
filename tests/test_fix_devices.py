"""reyos-fix-devices.sh and reyos-care.sh with fake system commands: they find
the problem, and change nothing unless the answer is yes."""
import json
import os
import pathlib
import subprocess
import tempfile
import unittest

BIN = (pathlib.Path(__file__).resolve().parents[1]
       / "reyos-packages/reyos-control-center/files/usr/share/reyos/bin")
LOG = 'echo "${0##*/} $*" >> "$T/calls"; '
FAKES = {
    "sudo": '[ ! -e "$T/no-sudo" ] || exit 1; exec "$@"',
    "id": 'echo "${FAKE_UID:-1000}"',
    "sleep": ":",
    "timeout": 'shift; exec "$@"',
    "cupsd": ":",
    "rfkill": LOG + '''case $1 in --noheadings) cat "$T/rfkill" 2>/dev/null; true ;; unblock) rm -f "$T/rfkill" ;; esac''',
    "systemctl": LOG + '''case "$*" in
*is-active*) for a; do :; done; [ ! -e "$T/off-${a%.*}" ] ;;
*restart*|*start*) for a; do rm -f "$T/off-${a%.*}"; [ ! -e "$T/fixed-by-${a%.*}" ] || rm -f $(cat "$T/fixed-by-${a%.*}"); done ;; esac''',
    "nmcli": LOG + '''case "$*" in
"-t -f TYPE,STATE device") if [ -e "$T/no-link" ]; then echo wifi:disconnected; exit; fi; [ -e "$T/no-address" ] && echo "wifi:connecting (getting IP configuration)" || echo ethernet:connected ;;
"-t -f DEVICE,TYPE,STATE device") [ -e "$T/no-link" ] || echo eth0:ethernet:connected ;;
"-t -f TYPE device") echo wifi ;;
"networking connectivity check") [ -e "$T/portal" ] && echo portal || echo full ;;
networking) echo enabled ;; "radio wifi") echo enabled ;; esac''',
    "ip": 'echo "default via 10.0.0.1 dev eth0 proto dhcp metric 100"',
    "ping": '[ ! -e "$T/no-net" ]',
    "getent": '[ ! -e "$T/no-dns" ] && [ ! -e "$T/no-net" ]',
    "curl": '[ ! -e "$T/no-web" ] && { [ ! -e "$T/no-reyos" ] || [[ ${!#} != *github* ]]; }',
    "resolvectl": LOG + 'rm -f "$T/no-dns"',
    "nmtui": LOG,
    "wpctl": LOG + '''case $1 in
status) [ ! -e "$T/off-pipewire" ] ;;
inspect) printf '  * node.description = "%s"\\n' "$(cat "$T/sink" 2>/dev/null || echo Speakers)" ;;
get-volume) cat "$T/volume" 2>/dev/null || echo "Volume: 0.60" ;; esac''',
    "pactl": LOG + r'''[ "$1" = list ] && printf 'Sink #1\n\tName: hdmi\n\tDescription: TV\nSink #2\n\tName: usb\n\tDescription: Headset\n' || true''',
    "pw-play": LOG,
    "bluetoothctl": LOG + '''case $1 in show) [ -e "$T/bt-off" ] && echo "	Powered: no" || echo "	Powered: yes" ;;
power) rm -f "$T/bt-off" ;; devices) echo "Device 00:11:22:33:44:55 My Mouse" ;; esac''',
    "lpstat": '''case $1 in -e) cat "$T/printers" 2>/dev/null ;;
-p) echo "printer Office disabled since Thu -" ; echo "printer Home is idle.  enabled since Thu" ;;
-o) cat "$T/jobs" 2>/dev/null ;; esac; true''',
    "cupsenable": LOG, "cupsaccept": LOG, "cancel": LOG,
    "pgrep": '[ "${!#}" != plasmashell ] && [ ! -e "$T/no-desktop" ]',
    "pkill": LOG,
    "kquitapp6": LOG,
    "busctl": '[ ! -e "$T/panel-dead" ]',
    "lsblk": r'''printf '/dev/nvme0n1 disk Samsung\\x20SSD\n/dev/zram0 disk \n/dev/sda disk Stick\n' ''',
    "smartctl": LOG + 'for a; do :; done; cat "$T/smart-${a#/dev/}" 2>/dev/null || echo "{}"',
    "journalctl": LOG + 'cat "$T/kernel" 2>/dev/null; true',
    "pacman": LOG + '[ "$1" != -Q ] || echo "mesa 2-1"',
    "flatpak": LOG,
    "df": 'echo h; echo "/dev/x 100000 1 5000 1% /"',
}


class Tool(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = pathlib.Path(tmp.name)
        self.root, self.home = self.t / "root", self.t / "home"
        (self.t / "bin").mkdir()
        self.home.mkdir()
        for name, body in FAKES.items():
            (self.t / "bin" / name).write_text(f"#!/bin/bash\n{body}\n")
            (self.t / "bin" / name).chmod(0o755)
        self.put(self.root / "proc/asound/cards", " 0 [PCH]: HDA-Intel\n")
        self.put(self.root / "usr/share/sounds/freedesktop/stereo/complete.oga", "x")
        (self.root / "sys/class/bluetooth/hci0").mkdir(parents=True)

    @staticmethod
    def put(path, text=""):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def flag(self, name, text=""):
        (self.t / name).write_text(text)

    def run_tool(self, command, answers="", **extra):
        script = "reyos-care.sh" if command in ("disk", "snapshot", "space") else "reyos-fix-devices.sh"
        env = {**os.environ, "PATH": f"{self.t}/bin:{os.environ['PATH']}", "T": str(self.t), "HOME": str(self.home),
               "REYOS_ROOT": str(self.root), "REYOS_BIN": str(self.t / "helpers"), **extra}
        for name in ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
            env.pop(name, None)
        r = subprocess.run(["bash", str(BIN / script), command], input=answers, env=env,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.stderr, "")
        return r.returncode, r.stdout

    def calls(self):
        path = self.t / "calls"
        return path.read_text() if path.exists() else ""


class Internet(Tool):
    def test_working_internet_changes_nothing(self):
        code, out = self.run_tool("internet")
        self.assertEqual(code, 0, out)
        self.assertNotIn("start", self.calls().replace("systemctl is-active", ""))

    def test_each_failure_is_named(self):
        for flag, text in (("no-link", "Not connected"), ("no-address", "gives this computer no address"), ("no-net", "router has no internet"), ("no-dns", "names aren't found"),
                           ("portal", "sign in first"), ("no-web", "Websites don't load")):
            self.flag(flag)
            code, out = self.run_tool("internet", "")
            self.assertEqual(code, 1, flag)
            self.assertIn(text, out)
            self.assertNotIn("restart", self.calls())
            (self.t / flag).unlink()

    def test_dns_is_repaired_in_steps(self):
        self.flag("no-dns")
        code, out = self.run_tool("internet", "y\nn\n")
        self.assertEqual(code, 1)
        self.assertIn("restart systemd-resolved", self.calls())
        self.assertNotIn("resolvectl", self.calls())
        code, out = self.run_tool("internet", "n\ny\n")
        self.assertEqual(code, 0, out)
        self.assertIn("resolvectl dns eth0 1.1.1.1 9.9.9.9", self.calls())

    def test_only_the_reyos_server_is_down(self):
        self.flag("no-reyos")
        code, out = self.run_tool("internet")
        self.assertEqual(code, 0)
        self.assertIn("update server doesn't answer", out)

    def test_airplane_mode_and_the_hardware_switch(self):
        self.flag("rfkill", "wlan blocked unblocked\n")
        self.assertIn("airplane mode", self.run_tool("internet", "y\n")[1])
        self.assertIn("rfkill unblock wlan", self.calls())
        self.flag("rfkill", "wlan blocked blocked\n")
        self.assertIn("by a switch or key", self.run_tool("internet")[1])

    def test_restarting_the_network_fixes_it(self):
        self.flag("no-net")
        self.flag("fixed-by-NetworkManager", str(self.t / "no-net"))
        code, out = self.run_tool("internet", "y\n")
        self.assertEqual(code, 0, out)
        self.assertIn("works again", out)


class Sound(Tool):
    def test_muted_and_quiet(self):
        self.flag("volume", "Volume: 0.03 [MUTED]")
        self.run_tool("sound", "n\nn\nn\nn\nn\nn\n")
        self.assertNotIn("set-", self.calls())
        code, out = self.run_tool("sound", "y\ny\ny\ny\ny\ny\n")
        self.assertEqual(code, 0, out)
        self.assertIn("set-mute @DEFAULT_AUDIO_SINK@ 0", self.calls())
        self.assertIn("set-volume @DEFAULT_AUDIO_SINK@ 50%", self.calls())
        self.assertIn("only 3%", out)

    def test_another_speaker_can_be_chosen(self):
        code, out = self.run_tool("sound", "y\nn\n2\ny\ny\n")
        self.assertEqual(code, 0, out)
        self.assertIn("pactl set-default-sink usb", self.calls())

    def test_saved_settings_are_kept(self):
        state = self.home / ".local/state/wireplumber"
        self.put(state / "default-nodes", "x")
        #            test, heard, choose, restart, test, heard, new ones
        self.run_tool("sound", "y\nn\n\ny\ny\nn\ny\ny\ny\n")
        self.assertFalse(state.exists())
        self.assertEqual(len(list(state.parent.glob("wireplumber.off-*/default-nodes"))), 1)

    def test_no_card_no_service_no_root(self):
        self.put(self.root / "proc/asound/cards", "--- no soundcards ---\n")
        self.flag("off-pipewire")
        self.flag("sink", "Dummy Output")
        out = self.run_tool("sound")[1]
        for text in ("doesn't see a sound card", "service isn't working", "No speaker"):
            self.assertIn(text, out)
        self.assertEqual(self.run_tool("sound", FAKE_UID="0")[0], 1)


class BluetoothPrinterDesktop(Tool):
    def test_bluetooth(self):
        self.flag("off-bluetooth")
        self.flag("bt-off")
        code, out = self.run_tool("bluetooth", "y\ny\nn\n")
        self.assertEqual(code, 0, out)
        self.assertIn("start bluetooth.service", self.calls())
        self.assertNotIn("restart", self.calls())
        self.assertIn("My Mouse", out)
        self.flag("bt-off")
        self.assertIn("stays off", self.run_tool("bluetooth", "n\ny\n")[1])
        self.assertEqual(self.calls().count("power on"), 1)
        (self.t / "calls").unlink()
        (self.root / "sys/class/bluetooth/hci0").rmdir()
        self.assertIn("has no Bluetooth", self.run_tool("bluetooth")[1])

    def test_printer(self):
        self.assertIn("No printer is set up", self.run_tool("printer")[1])
        self.flag("printers", "Office\nHome\n")
        self.flag("jobs", "Office-12 rey 1024 Thu\n")
        self.run_tool("printer", "n\nn\nn\n")
        self.assertNotIn("cancel", self.calls())
        out = self.run_tool("printer", "y\ny\ny\n")[1]
        self.assertIn("Office is paused", out)
        self.assertNotIn("Home is paused", out)
        for call in ("cupsenable Office", "cupsaccept Office", "cancel -a", "restart cups"):
            self.assertIn(call, self.calls())

    def branding(self, works=True):
        self.put(self.t / "helpers/reyos-apply-branding.sh",
                 f'#!/bin/bash\n# --panels-only\necho "branding $*" >> "$T/calls"\nexit {0 if works else 1}\n')
        (self.t / "helpers/reyos-apply-branding.sh").chmod(0o755)

    def test_the_panels_are_saved_before_they_are_put_back(self):
        config = self.home / ".config"
        self.put(config / "plasma-org.kde.plasma.desktop-appletsrc", "mine")
        self.branding()
        self.assertEqual(self.run_tool("desktop", "n\nn\n")[0], 1)
        self.assertFalse(list(config.glob("reyos-panel-backup-*")))
        self.assertNotIn("branding", self.calls())
        code, out = self.run_tool("desktop", "n\ny\n")
        self.assertEqual(code, 0, out)
        saved = list(config.glob("reyos-panel-backup-*/plasma-org.kde.plasma.desktop-appletsrc"))
        self.assertEqual([p.read_text() for p in saved], ["mine"])
        self.assertIn("branding --panels-only", self.calls())
        self.assertTrue((config / "plasma-org.kde.plasma.desktop-appletsrc").exists())

    def test_a_dead_panel_starts_from_nothing(self):
        config = self.home / ".config"
        self.put(config / "plasma-org.kde.plasma.desktop-appletsrc", "broken")
        self.flag("panel-dead")
        self.branding()
        code, out = self.run_tool("desktop", "y\ny\n")
        self.assertEqual(code, 1)       # the fake never comes back
        self.assertIn("wallpaper and widgets are reset too", out)
        self.assertEqual((config / "plasma-org.kde.plasma.desktop-appletsrc").read_text(), "broken")
        self.assertEqual(len(list(config.glob("reyos-panel-backup-*/plasma-org*"))), 1)
        self.assertNotIn("branding", self.calls())

    def test_a_failed_reset_gives_the_own_panels_back(self):
        mine = self.home / ".config/plasma-org.kde.plasma.desktop-appletsrc"
        self.put(mine, "mine")
        self.branding(works=False)
        helper = self.t / "helpers/reyos-apply-branding.sh"
        helper.write_text(helper.read_text().replace("exit 1", f"echo half > {mine}; exit 1"))
        self.assertEqual(self.run_tool("desktop", "n\ny\n")[0], 1)
        self.assertEqual(mine.read_text(), "mine")

    def test_nothing_is_offered_without_the_helper(self):
        self.assertIn("newer reyos-themes", self.run_tool("desktop", "n\ny\n")[1])
        self.assertFalse((self.home / ".config").exists())

    def test_no_desktop_open(self):
        self.flag("no-desktop")
        self.assertIn("use [4]", self.run_tool("desktop", "y\ny\n")[1])


class Care(Tool):
    NVME = {"smart_status": {"passed": True}, "temperature": {"current": 40}, "nvme_smart_health_information_log": {
        "critical_warning": 0, "percentage_used": 7, "available_spare": 100, "available_spare_threshold": 10, "media_errors": 0}}

    def test_healthy_and_unknown_disks(self):
        self.flag("smart-nvme0n1", json.dumps(self.NVME))
        code, out = self.run_tool("disk")
        self.assertEqual(code, 0, out)
        self.assertIn("Samsung SSD (nvme0n1) is healthy, 7% of its expected life used, 40 C", out)
        self.assertIn("[--]  Stick (sda) couldn't be asked about its health", out)
        self.assertIn("on what could be checked", out)
        (self.t / "smart-nvme0n1").unlink()
        self.assertIn("this isn't sure", self.run_tool("disk")[1])
        self.assertNotIn("zram", self.calls())

    def test_failing_disks(self):
        self.flag("smart-nvme0n1", json.dumps({**self.NVME, "smart_status": {"passed": False}, "nvme_smart_health_information_log": {
            "critical_warning": 1, "percentage_used": 99, "available_spare": 3, "available_spare_threshold": 10, "media_errors": 4}}))
        self.flag("smart-sda", json.dumps({"smart_status": {"passed": True}, "ata_smart_attributes": {"table": [
            {"id": 5, "raw": {"value": 3}}, {"id": 197, "raw": {"value": 8}}]}}))
        self.flag("kernel", "I/O error, dev sda, sector 1\nfine\n")
        code, out = self.run_tool("disk")
        self.assertEqual(code, 1)
        for text in ("says it is failing", "lost data 4 times", "99% of its expected life", "no spare space",
                     "8 places it can't read well", "replaced 3 worn places", "had 1 disk errors"):
            self.assertIn(text, out)
        self.assertNotIn("is healthy", out)

    def test_a_snapshot_needs_a_yes_and_a_new_reyos_base(self):
        self.assertIn("newer reyos-base", self.run_tool("snapshot", "y\n")[1])
        self.put(self.t / "helpers/reyos-snapshots", '#!/bin/bash\necho "snapshots $1" >> "$T/calls"\n')
        (self.t / "helpers/reyos-snapshots").chmod(0o755)
        self.assertEqual(self.run_tool("snapshot", "n\n")[0], 1)
        self.assertNotIn("snapshots create", self.calls())
        self.assertEqual(self.run_tool("snapshot", "y\n")[0], 0)
        self.assertIn("snapshots create", self.calls())

    def fill(self):
        big = "x" * 2 ** 21
        self.put(self.home / ".local/share/Trash/files/-old file", big)
        self.put(self.home / ".local/share/Trash/info/-old file.trashinfo", "x")
        self.put(self.home / ".cache/thumbnails/large/a.png", big)
        self.put(self.home / ".cache/other", "keep")
        self.put(self.root / "var/lib/systemd/coredump/core.app", big)
        self.put(self.root / "var/cache/pacman/pkg/mesa-1-1-x86_64.pkg.tar.zst", big)
        self.put(self.root / "var/cache/pacman/pkg/mesa-2-1-x86_64.pkg.tar.zst", big)

    def test_only_what_was_chosen_is_deleted(self):
        self.fill()
        trash, thumbs = self.home / ".local/share/Trash/files", self.home / ".cache/thumbnails"
        for answers in ("\n", "1\nn\n", "9\ny\n", "1 x\ny\n", "0\ny\n", "A\nn\n"):
            self.assertEqual(self.run_tool("space", answers)[0], 1, answers)
            self.assertTrue(list(trash.iterdir()) and list(thumbs.iterdir()))
        self.assertFalse((self.home / ".local/state/reyos/cleanup.log").exists())
        out = self.run_tool("space", "1\ny\n")[1]
        self.assertIn("2 MB  Old update downloads", out)
        self.assertFalse(list(trash.iterdir()))
        self.assertTrue(list(thumbs.iterdir()))
        self.assertIn("Trash", (self.home / ".local/state/reyos/cleanup.log").read_text())

    def test_a_linked_trash_is_left_alone(self):
        self.fill()
        trash, other = self.home / ".local/share/Trash", self.home / "other"
        trash.rename(other)
        trash.symlink_to(other)
        self.run_tool("space", "a\ny\n")
        self.assertTrue(list((other / "files").iterdir()))
        trash.unlink()
        trash.mkdir()
        self.put(trash / "info/x", "x" * 2 ** 21)
        (trash / "files").symlink_to(other / "files")
        self.assertIn("didn't work completely: Trash", self.run_tool("space", "1\ny\n")[1])
        self.assertTrue(list((other / "files").iterdir()))

    def test_everything(self):
        self.fill()
        code, out = self.run_tool("space", "a\ny\n")
        self.assertEqual(code, 0, out)
        self.assertFalse(list((self.root / "var/lib/systemd/coredump").iterdir()))
        self.assertTrue((self.home / ".cache/other").exists())
        self.assertIn("pacman -Sc --noconfirm", self.calls())
        self.assertIn("flatpak uninstall --unused", self.calls())


if __name__ == "__main__":
    unittest.main()
