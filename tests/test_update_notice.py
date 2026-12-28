"""System Tools' update notice and its restart into a new version, with a fake
checkupdates, and the login timer of the desktop notification."""
import os
import pathlib
import pty
import re
import select
import signal
import subprocess
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "reyos-packages"
MENU = ROOT / "reyos-control-center/files/usr/share/reyos/bin/reyos-system-menu.sh"
TIMER = ROOT / "reyos-update-notifier/files/usr/lib/systemd/user/reyos-update-check.timer"


class UpdateNotice(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = pathlib.Path(tmp.name)
        for name in ("bin", "db"):
            (self.t / name).mkdir()
        self.menu = self.t / "menu.sh"
        text = MENU.read_text()
        for old, new in (("UPDATES_PACMAN_DB=/var/lib/pacman/local", f"UPDATES_PACMAN_DB={self.t}/db"),
                         ("UPDATES_MIRRORS=/etc/pacman.d/reyos-mirrorlist", f"UPDATES_MIRRORS={self.t}/mirrors"),
                         ("UPDATES_FLATPAK=/var/lib/flatpak/.changed", f"UPDATES_FLATPAK={self.t}/flatpak-changed")):
            self.assertIn(old, text)
            text = text.replace(old, new)
        self.menu.write_text(text)
        frame = MENU.with_name("reyos-frame")
        (self.t / "reyos-frame").write_bytes(frame.read_bytes())
        (self.t / "reyos-frame").chmod(0o755)
        self.result = self.t / "cache/reyos/tools-updates"
        self.flatpaks("")
        self.updates("a 1 -> 2\\nb 1 -> 2\\n", 0)

    def updates(self, output, code):
        fake = self.t / "bin/checkupdates"
        fake.write_text(f'#!/bin/bash\necho x >> "{self.t}/calls"\n[ -e "$CHECKUPDATES_DB/db.lck" ] && exit 1\n'
                        f'printf "{output}"\nexit {code}\n')
        fake.chmod(0o755)

    def flatpaks(self, names, code=0):
        fake = self.t / "bin/flatpak"
        fake.write_text(f'#!/bin/bash\necho "$*" >> "{self.t}/flatpak"\n'
                        f'[ "$1 $2" = "remote-ls --user" ] && printf "{names}"\nexit {code}\n')
        fake.chmod(0o755)

    def test_flatpak_apps_count(self):
        self.updates("", 2)
        self.flatpaks("Opera\\n")
        self.check()
        self.assertIn("1 update available: press 8", self.title())
        self.assertIn("Opera (Flatpak app)", self.functions("pkg_check_updates"))
        # Updated since, here or elsewhere: look again.
        (self.t / "flatpak-changed").touch()
        self.assertNotIn("press", self.title())
        self.updates("a 1 -> 2\\n", 0)
        self.check_again()
        self.assertIn("2 updates available: press 8", self.title())
        # Flatpak's server can't be reached: the packages still count.
        self.flatpaks("", 1)
        self.result.unlink()
        self.check()
        self.assertIn("1 update available: press 8", self.title())

    def check_again(self):
        self.result.unlink()
        self.check()

    def test_install_updates_flatpaks_too(self):
        for name in ("sudo", "reyos-channel"):
            (self.t / "bin" / name).write_text("#!/bin/bash\nexit 1\n")
            (self.t / "bin" / name).chmod(0o755)
        out = self.functions("is_live_session() { return 1; }; draw_updates_menu() { :; }; "
                             "box_wait() { :; }; printf '2\\n0\\n' | system_updates")
        # Also when the packages failed, and that is still said.
        self.assertIn("update -y --noninteractive", (self.t / "flatpak").read_text())
        self.assertIn("Update failed", out)

    def test_flatpaks_that_cannot_be_checked_are_named(self):
        self.updates("", 2)
        show = ("is_live_session() { return 1; }; draw_updates_menu() { :; }; box_wait() { :; }; "
                "printf '1\\n0\\n' | system_updates")
        self.assertIn("Everything is up to date", self.functions(show))
        self.flatpaks("", 1)
        out = self.functions(show)
        self.assertIn("Flatpak apps couldn't be checked", out)
        self.assertNotIn("Everything", out)

    def test_only_reyos_apps(self):
        def run(help_text, code=0):
            for name, script in (("sudo", f'echo "$*" >> "{self.t}/sudo"; exit {code}'),
                                 ("reyos-channel", f'echo "{help_text}"')):
                (self.t / "bin" / name).write_text(f"#!/bin/bash\n{script}\n")
                (self.t / "bin" / name).chmod(0o755)
            return self.functions("is_live_session() { return 1; }; draw_updates_menu() { :; }; "
                                  "box_wait() { :; }; printf '3\\n0\\n' | system_updates")
        self.assertIn("newer update tool", run("reyos-channel upgrade [--yes]"))  # an old reyos-channel
        self.assertFalse((self.t / "sudo").exists())
        self.assertIn("ReyOS apps are up to date", run("reyos-channel apps [--yes]"))
        self.assertEqual((self.t / "sudo").read_text(), "reyos-channel apps --yes\n")
        self.assertIn("weren't updated", run("reyos-channel apps [--yes]", 3))
        self.assertFalse((self.t / "flatpak").exists() and "update -y" in (self.t / "flatpak").read_text())

    def calls(self):
        path = self.t / "calls"
        return len(path.read_text().split()) if path.exists() else 0

    def env(self):
        return {**os.environ, "PATH": f"{self.t}/bin:{os.environ['PATH']}", "TERM": "xterm-256color",
                "XDG_CACHE_HOME": f"{self.t}/cache", "HOME": str(self.t), "USER": "someone"}

    def functions(self, code):
        """Run CODE with the menu's functions, without its main loop."""
        script = self.menu.read_text().split("\nwhile true; do\n  reopen_if_updated")[0]
        (self.t / "functions.sh").write_text(script)
        return subprocess.run(["bash", "-c", f'. "{self.t}/functions.sh"; trap - EXIT; {code}'],
                              env=self.env(), capture_output=True, text=True, timeout=30).stdout

    def test_update_and_restart_do_not_ask_for_a_password_first(self):
        sudo = self.t / "bin/sudo"
        # Like ReyOS's rules: these two are free, anything else needs the password.
        sudo.write_text(f'#!/bin/bash\necho "$*" >> "{self.t}/sudo"\n'
                        '[ "$*" = "reyos-channel upgrade --yes" ] || [ "$*" = reboot ]\n')
        sudo.chmod(0o755)
        channel = self.t / "bin/reyos-channel"
        channel.write_text("#!/bin/bash\n")
        channel.chmod(0o755)
        self.functions("is_live_session() { return 1; }; draw_updates_menu() { :; }; "
                       "box_wait() { :; }; "
                       "printf '2\\n0\\n' | system_updates; printf 'y\\n' | restart_machine")
        self.assertEqual((self.t / "sudo").read_text().splitlines(), ["reyos-channel upgrade --yes", "reboot"])

    def check(self):
        # (Waiting on its lock instead could take the lock before it does.)
        self.functions('start_update_check; for _ in {1..200}; do [ -f "$UPDATES_FILE" ] && break; sleep .05; done')
        self.assertTrue(self.result.exists(), "the check never finished")

    def title(self, width=74, extra=""):
        out = self.functions(f"{extra} IW={width}; print_title")
        out = re.sub(r"\x1b\[[0-9;]*m", "", out)
        self.assertEqual(out.count("\n"), 1, out)
        self.assertEqual(len(out.rstrip("\n")), width + 4, out)
        return out

    def test_notice_counts_updates(self):
        self.assertNotIn("press", self.title())
        self.check()
        self.assertIn("2 updates available: press 8", self.title())
        self.updates("a 1 -> 2\\n", 0)
        self.result.unlink()
        self.check()
        self.assertIn("1 update available: press 8", self.title())

    def test_no_updates_no_notice(self):
        self.updates("", 2)
        self.check()
        self.assertNotIn("press", self.title())

    def test_result_is_reused_until_packages_change(self):
        self.check()
        self.functions("start_update_check; sleep .5")
        self.assertEqual(self.calls(), 1)
        (self.t / "db/new-package").mkdir()
        self.assertNotIn("press", self.title())
        self.updates("", 2)
        self.functions("start_update_check; sleep 1")
        self.assertEqual(self.calls(), 2)
        self.assertNotIn("press", self.title())

    def test_packages_changing_during_the_check_outdate_it(self):
        self.updates("a 1 -> 2\\n", 0)
        fake = self.t / "bin/checkupdates"
        fake.write_text(fake.read_text().replace("printf", f'sleep .1; mkdir "{self.t}/db/other"; printf'))
        self.check()
        self.assertNotIn("press", self.title())

    def test_no_connection_keeps_the_last_result(self):
        self.check()
        old = time.time() - 3600
        os.utime(self.t / "db", (old - 60, old - 60))
        os.utime(self.result, (old, old))
        self.updates("", 1)
        self.functions("start_update_check; sleep 1")
        self.assertEqual(self.calls(), 2)
        self.assertIn("2 updates available", self.title())

    def test_connection_that_comes_back(self):
        self.updates("", 1)
        self.functions("start_update_check; sleep 1")
        self.functions("start_update_check; sleep .5")
        self.assertEqual(self.calls(), 1)
        self.assertFalse(self.result.exists())
        failed = self.result.parent / "tools-updates.failed"
        old = time.time() - 90
        os.utime(failed, (old, old))
        self.updates("a 1 -> 2\\n", 0)
        self.check()
        self.assertIn("1 update available", self.title())
        self.assertFalse(failed.exists())

    def test_manual_check_updates_the_title(self):
        self.updates("", 2)
        self.check()
        self.updates("a 1 -> 2\\nb 1 -> 2\\nc 1 -> 2\\n", 0)
        self.assertEqual(self.functions("pkg_check_updates; echo rc $?").splitlines()[-1], "rc 0")
        self.assertIn("3 updates available", self.title())
        self.updates("", 2)
        self.assertEqual(self.functions("pkg_check_updates; echo rc $?"), "rc 2\n")
        self.assertNotIn("press", self.title())

    def test_other_channel_gets_its_own_package_lists(self):
        self.check()
        lists = self.result.parent / "tools-updates.db/sync"
        lists.mkdir(parents=True)
        (lists / "core.db").touch()
        self.functions("pkg_check_updates")
        self.assertGreater((lists / "core.db").stat().st_mtime, time.time() - 60)
        time.sleep(.05)
        (self.t / "mirrors").touch()
        self.assertNotIn("press", self.title())
        self.functions("pkg_check_updates")
        self.assertLess((lists / "core.db").stat().st_mtime, 1e9)

    def test_folder_with_a_space_is_left_alone(self):
        out = self.functions('UPDATES_FILE="$HOME/My Cache/tools-updates"; start_update_check; sleep .5')
        self.assertEqual(out, "")
        self.assertEqual(self.calls(), 0)

    def test_live_session_shows_no_updates(self):
        self.check()
        self.assertNotIn("press", self.title(extra="is_live_session() { true; };"))

    def test_lock_left_by_a_check_that_was_cut_off(self):
        (self.t / "cache/reyos/tools-updates.db").mkdir(parents=True)
        (self.t / "cache/reyos/tools-updates.db/db.lck").touch()
        self.check()
        self.assertIn("2 updates available", self.title())

    def test_title_stays_on_one_row(self):
        self.title(55, 'MENU_TITLE="A VERY LONG TITLE OF SOMEONE\'S OWN MENU, LONGER THAN THE WINDOW";')
        self.check()
        self.assertIn("someone", self.title())
        for width in (55, 60, 74):
            self.assertIn("press 8", self.title(width))
        self.assertIn("press 8", self.title(55, 'MENU_TITLE="A VERY LONG TITLE OF SOMEONE\'S OWN MENU";'))

    def test_menu_opens_its_new_version(self):
        pid, fd = pty.fork()
        if pid == 0:
            os.execvpe("bash", ["bash", str(self.menu)], self.env())
        self.addCleanup(os.waitpid, pid, 0)
        self.addCleanup(os.kill, pid, signal.SIGKILL)

        def wait_for(text):
            seen, end = b"", time.time() + 15
            while time.time() < end:
                if select.select([fd], [], [], .1)[0]:
                    seen += os.read(fd, 65536)
                    if text in seen:
                        return
            self.fail(f"{text} not shown")
        import fcntl
        import struct
        import termios
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 90, 0, 0))
        wait_for(b"2 updates available")
        # As pacman does it: a new file takes the old one's place.
        new = self.t / "new.sh"
        # A broken file is never opened.
        new.write_text("if\n# End of the menu.\n")
        new.replace(self.menu)
        wait_for(b"New version: press Enter")
        os.write(fd, b"\n")
        wait_for(b"2 updates available")
        new.write_text("echo THE-NEW-MENU $REYOS_FRAME; sleep 30\n# End of the menu.\n")
        new.replace(self.menu)
        os.write(fd, b"\n")
        wait_for(b"THE-NEW-MENU /dev/pts/")   # in the same frame, not one more

    def test_half_written_new_version_is_not_opened(self):
        whole = self.menu.read_text()
        self.assertTrue(whole.endswith("\n# End of the menu.\n"))
        out = self.functions(f'MENU_FILE="{self.menu}"; MENU_FILE_ID=$(menu_file_id); : > "$MENU_FILE"; '
                             'menu_was_updated || echo empty; reopen_if_updated; echo still here')
        self.assertEqual(out, "empty\nstill here\n")

    def test_menu_left_open_checks_again(self):
        self.menu.write_text(self.menu.read_text().replace("++frames % 60", "++frames % 2"))
        self.functions("STAT_ROW=2 PROMPT_ROW=5 TERM_ROWS=24 IW=74; start_stats_refresh >/dev/null; sleep 4; stop_stats_refresh")
        self.assertEqual(self.calls(), 1)
        self.assertTrue(self.result.exists())
        # Also in a window too short to redraw anything.
        self.result.unlink()
        out = self.functions("STAT_ROW=2 PROMPT_ROW=20 TERM_ROWS=10 IW=74; start_stats_refresh; sleep 4; stop_stats_refresh")
        self.assertEqual(out, "")
        self.assertTrue(self.result.exists())

    def test_choice_does_not_wait_for_the_stats(self):
        out = self.functions("PROMPT_ROW=20 TERM_ROWS=10; start_stats_refresh; sleep .2; a=$EPOCHREALTIME; "
                             "stop_stats_refresh; echo $(( (${EPOCHREALTIME/./} - ${a/./}) / 1000 ))")
        self.assertLess(int(out), 300)

    def test_timer_counts_from_login(self):
        text = TIMER.read_text()
        keys = [line.split("=")[0] for line in text.splitlines() if "=" in line]
        self.assertIn("OnActiveSec", keys)
        self.assertNotIn("OnBootSec", keys)
        self.assertNotIn("Persistent", keys)


if __name__ == "__main__":
    unittest.main()
