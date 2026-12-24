"""reyos-repair-login.sh with fake system commands: finds the reason for a
black login screen, and only ever renames a hand-made Xorg settings file."""
import os
import pathlib
import subprocess
import tempfile
import unittest

SCRIPT = (pathlib.Path(__file__).resolve().parents[1]
          / "reyos-packages/reyos-control-center/files/usr/share/reyos/bin/reyos-repair-login.sh")
FAKES = {
    # The login screen "runs" once the file `up` exists.
    "pgrep": '''case $1 in -x) [ -e "$T/desktop" ] ;; *) [ -e "$T/up" ] || exit 1
[ -e "$T/crash-loop" ] && echo $$ || echo 500 ;; esac''',
    "loginctl": '''case $1 in list-sessions) [ ! -e "$T/session" ] || echo "7 1000 rey seat0" ;;
*) cat "$T/session" ;; esac''',
    "pacman": '[ -e "$T/owned" ] && cat "$T/owned" || { echo "error: No package owns $3" >&2; exit 1; }',
    "systemctl": '''echo "systemctl $*" >> "$T/calls"
case $1 in is-enabled) [ ! -e "$T/off" ] ;; get-default) echo graphical.target ;;
restart) [ -e "$T/still-broken" ] || touch "$T/up" ;; esac''',
    "sudo": 'exec "$@"',
    "fgconsole": "echo 3",
    "chvt": 'echo "chvt $*" >> "$T/calls"',
    "reyos-channel": 'echo "reyos-channel $*" >> "$T/calls"; touch "$T/gpu-fix"',
    "sleep": ":",
}


class RepairLogin(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = pathlib.Path(tmp.name)
        (self.t / "bin").mkdir()
        (self.t / "X11/xorg.conf.d").mkdir(parents=True)
        for name, body in FAKES.items():
            (self.t / "bin" / name).write_text(f"#!/bin/bash\n{body}\n")
            (self.t / "bin" / name).chmod(0o755)
        self.conf = self.t / "X11/xorg.conf.d/20-gpu.conf"

    def run_tool(self, command, answers="", **extra):
        env = {**os.environ, "PATH": f"{self.t}/bin:{os.environ['PATH']}", "T": str(self.t),
               "REYOS_XORG_LOG": f"{self.t}/log", "REYOS_XORG_CONF": f"{self.t}/X11",
               "REYOS_GPU_FIX": f"{self.t}/gpu-fix", "REYOS_BOOT_TIME": "1000", **extra}
        result = subprocess.run(["bash", str(SCRIPT), command], input=answers, env=env,
                                capture_output=True, text=True, timeout=30)
        return result.returncode, result.stdout

    def calls(self):
        path = self.t / "calls"
        return path.read_text() if path.exists() else ""

    def break_config(self, file=None):
        self.conf.write_text("conf\n")
        (self.t / "log").write_text(
            f"[2026-12-24 15:00:47] Parse error on line 1 of section InputClass in file {file or self.conf}\n"
            '\t"conf" is not a valid keyword in this section.\n'
            "[2026-12-24 15:00:47] (EE) Error parsing the config file\n")

    def test_an_open_desktop_is_never_closed(self):
        self.break_config()
        for name, text in (("desktop", ""), ("session", "Type=wayland\nClass=user\nState=active\n"),
                           ("session", "Type=x11\nClass=user\nState=online\n")):
            (self.t / name).write_text(text)
            self.assertEqual(self.run_tool("check")[0], 0)
            out = self.run_tool("repair", "y\ny\n")[1]
            self.assertIn("A desktop is open", out)
            self.assertIn(str(self.conf), out)
            self.assertNotIn("restart", self.calls())
            self.assertTrue(self.conf.exists())
            (self.t / name).unlink()

    def test_text_and_ended_sessions_are_no_desktop(self):
        self.break_config()
        for text in ("Type=tty\nClass=user\nState=active\n", "Type=wayland\nClass=user\nState=closing\n",
                     "Type=x11\nClass=greeter\nState=active\n"):
            (self.t / "session").write_text(text)
            self.assertIn("has a mistake", self.run_tool("check")[1])

    def test_black_but_running_can_be_restarted(self):
        (self.t / "up").touch()
        self.assertEqual(self.run_tool("repair", "n\n")[0], 0)
        self.assertNotIn("restart", self.calls())
        self.assertEqual(self.run_tool("repair", "y\n")[0], 0)
        self.assertIn("restart sddm", self.calls())

    def test_check_names_the_file_and_changes_nothing(self):
        self.break_config()
        rc, out = self.run_tool("check")
        self.assertEqual(rc, 1)
        self.assertIn(str(self.conf), out)
        self.assertEqual(self.conf.read_text(), "conf\n")
        self.assertNotIn("restart", self.calls())

    def test_repair_renames_the_file_and_restarts(self):
        self.break_config()
        rc, out = self.run_tool("repair", "y\ny\n")
        self.assertEqual(rc, 0, out)
        self.assertFalse(self.conf.exists())
        kept = list(self.conf.parent.glob("20-gpu.conf.off-*"))
        self.assertEqual([k.read_text() for k in kept], ["conf\n"])
        self.assertIn("running again", out)

    def test_no_means_no(self):
        self.break_config()
        self.assertEqual(self.run_tool("repair", "n\n")[0], 1)
        self.assertTrue(self.conf.exists())
        self.assertNotIn("restart", self.calls())

    def test_system_files_are_not_touched(self):
        system = self.t / "40-libinput.conf"
        system.write_text("x")
        for path in (system, f"{self.t}/X11/../40-libinput.conf"):
            self.break_config(path)
            rc, out = self.run_tool("repair", "y\ny\n")
            self.assertEqual(rc, 1)
            self.assertIn("Not touching", out)
            self.assertTrue(system.exists())

    def test_package_files_and_links_are_not_touched(self):
        self.break_config()
        for answer in ("some-package\n", "error: could not open database\n"):
            (self.t / "owned").write_text(answer)
            self.assertIn("Not touching", self.run_tool("repair", "y\ny\n")[1])
        (self.t / "owned").unlink()
        self.conf.rename(self.t / "real")
        self.conf.symlink_to(self.t / "real")
        self.assertIn("Not touching", self.run_tool("repair", "y\ny\n")[1])
        self.assertTrue(self.conf.is_symlink())

    def test_crash_installs_updates(self):
        (self.t / "log").write_text("(EE) Segmentation fault at address 0x0\n")
        rc, out = self.run_tool("repair", "y\ny\n")
        self.assertEqual(rc, 0, out)
        self.assertIn("reyos-channel upgrade --yes", self.calls())

    def test_switched_off(self):
        (self.t / "off").touch()
        self.assertEqual(self.run_tool("repair", "y\ny\n")[0], 0)
        self.assertIn("systemctl enable sddm", self.calls())

    def test_old_log_is_ignored(self):
        self.break_config()
        os.utime(self.t / "log", (500, 500))
        self.assertIn("doesn't say why", self.run_tool("check")[1])

    def test_a_corrected_file_is_not_blamed(self):
        self.break_config()
        os.utime(self.t / "log", (2000, 2000))
        os.utime(self.conf, (3000, 3000))
        self.assertIn("doesn't say why", self.run_tool("check")[1])
        self.assertEqual(self.run_tool("repair", "y\n")[0], 0)
        self.assertTrue(self.conf.exists())

    def test_still_broken_returns_to_the_text_screen(self):
        self.break_config()
        (self.t / "still-broken").touch()
        rc, out = self.run_tool("repair", "y\ny\n")
        self.assertEqual(rc, 1)
        self.assertIn("still doesn't start", out)
        self.assertIn("chvt 3", self.calls())

    def test_a_greeter_that_keeps_crashing_is_not_success(self):
        self.break_config()
        (self.t / "crash-loop").touch()
        self.assertIn("still doesn't start", self.run_tool("repair", "y\ny\n")[1])

    def test_desktop_needs_a_text_login(self):
        self.assertIn("already in the desktop", self.run_tool("desktop", "y\n", WAYLAND_DISPLAY="wayland-0")[1])
        self.assertIn("on the computer itself", self.run_tool("desktop", "y\n", WAYLAND_DISPLAY="", DISPLAY="")[1])
        self.assertNotIn("stop", self.calls())


if __name__ == "__main__":
    unittest.main()
