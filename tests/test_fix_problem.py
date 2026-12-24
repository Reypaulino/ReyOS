"""reyos-fix.sh with fake system commands: finds stuck updates, never takes
the lock from a running one, and repairs in the right order."""
import os
import pathlib
import subprocess
import tempfile
import unittest

SCRIPT = (pathlib.Path(__file__).resolve().parents[1]
          / "reyos-packages/reyos-control-center/files/usr/share/reyos/bin/reyos-fix.sh")
KEY = "9A17D49EE3929AC6402337FA66E4085621026272"
LOG = '''echo "${0##*/} $*" >> "$T/calls"'''
FAKES = {
    "sudo": '[ ! -e "$T/no-sudo" ] || exit 1; exec "$@"',
    "id": "echo 1000",
    "pgrep": '[ -e "$T/pacman-runs" ]',
    "systemctl": LOG + '''
case $1 in list-units) [ ! -e "$T/unit-runs" ] || echo "reyos-update-123.service loaded active running ReyOS update" ;;
--failed) [ ! -e "$T/failed" ] || echo "foo.service loaded failed failed Foo" ;; esac''',
    "df": 'echo head; echo "/dev/x 100000 1 $(cat "$T/free" 2>/dev/null || echo 90000) 1% /"',
    "findmnt": "echo rw,noatime",
    "curl": '[ ! -e "$T/offline" ]',
    "date": 'case $1 in +%Y%m%d) cat "$T/today" ;; *) exec /usr/bin/date "$@" ;; esac',
    "timedatectl": LOG + '; [ -e "$T/clock-stays" ] || echo 20261224 > "$T/today"',
    "pacman-key": LOG + '''
case $1 in --list-keys) [ -e "$T/root/etc/pacman.d/gnupg/good" ] ;;
--init) mkdir -p "$T/root/etc/pacman.d/gnupg" ;;
--add) [ -e "$T/root/etc/pacman.d/gnupg/damaged" ] || touch "$T/root/etc/pacman.d/gnupg/good" ;; esac''',
    "pacman": LOG + '''
case $1 in -Dkq) [ ! -e "$T/deps" ] || { echo "error: missing dependency"; exit 1; } ;;
-Slq) [ ! -e "$T/no-list" ] || exit 1; printf "%s\\n" linux glibc mesa ;; esac''',
    "reyos-channel": LOG + '; [ ! -e "$T/update-fails" ]',
    "systemd-run": LOG + '; mkdir -p "$T/root/boot"; echo kernel > "$T/root/boot/vmlinuz-linux"; echo usr/lib/modules/7.3.9/x > "$T/root/boot/initramfs-linux.img"',
    "lsinitcpio": 'cat "$1"; ! grep -q cut-short "$1"',
    "sleep": ":",
}


class FixProblem(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = pathlib.Path(tmp.name)
        self.root = self.t / "root"
        (self.t / "bin").mkdir()
        for name, body in FAKES.items():
            (self.t / "bin" / name).write_text(f"#!/bin/bash\n{body}\n")
            (self.t / "bin" / name).chmod(0o755)
        (self.t / "today").write_text("20261224\n")
        for path, text in {"proc/cmdline": "root=UUID=1 rootflags=subvol=/@\n",
                           "usr/share/reyos/stable-snapshot": "2026/12/20\n",
                           "usr/share/reyos/reyos-signing-key.asc": "key\n",
                           "etc/pacman.d/gnupg/good": "",
                           "usr/lib/modules/7.3.9/pkgbase": "linux\n",
                           "boot/vmlinuz-linux": "kernel+signature", "usr/lib/modules/7.3.9/vmlinuz": "kernel",
                           "boot/initramfs-linux.img": "usr/lib/modules/7.3.9/x\n",
                           "var/lib/pacman/sync/core.db": "x",
                           "var/lib/pacman/local/linux-7.3.9-1/desc": "x",
                           "var/lib/pacman/local/linux-7.3.9-1/files": "x",
                           "var/lib/pacman/local/glibc-2.4-1/desc": "x",
                           "var/lib/pacman/local/glibc-2.4-1/files": "x",
                           "var/log/pacman.log": self.log("started", "upgraded glibc", "completed")}.items():
            self.put(path, text)

    @staticmethod
    def log(*lines):
        return "".join(f"[2026-12-24T10:00:00-0600] [ALPM] {'transaction ' if ' ' not in l else ''}{l}"
                       f"{' (1 -> 2)' if ' ' in l else ''}\n" for l in lines)

    def put(self, path, text=""):
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text)

    def flag(self, name, text=""):
        (self.t / name).write_text(text)

    def run_tool(self, command, answers=""):
        env = {**os.environ, "PATH": f"{self.t}/bin:{os.environ['PATH']}", "T": str(self.t),
               "XDG_RUNTIME_DIR": str(self.t), "REYOS_ROOT": str(self.root), "REYOS_BIN": str(self.t / "helpers")}
        r = subprocess.run(["bash", str(SCRIPT), command], input=answers, env=env,
                           capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout

    def calls(self):
        path = self.t / "calls"
        return path.read_text() if path.exists() else ""

    def lock(self):
        return self.root / "var/lib/pacman/db.lck"

    def test_a_healthy_system_has_no_problems_and_nothing_changes(self):
        code, out = self.run_tool("check")
        self.assertEqual(code, 0, out)
        self.assertIn("No problems found", out)
        for word in ("--init", "--add", "reyos-channel", "systemd-run", "timedatectl"):
            self.assertNotIn(word, self.calls())

    def test_without_the_password_nothing_is_reported_as_broken(self):
        self.flag("no-sudo")
        code, out = self.run_tool("check")
        self.assertEqual(code, 1)
        self.assertNotIn("[!!]", out)

    def test_check_names_each_problem(self):
        self.put("var/lib/pacman/db.lck")
        (self.root / "boot/initramfs-linux.img").unlink()
        (self.root / "var/lib/pacman/local/glibc-2.4-1/desc").write_text("")
        (self.root / "etc/pacman.d/gnupg/good").unlink()
        self.flag("free", "1000")
        self.flag("today", "20200101")
        self.flag("offline")
        self.flag("failed")
        code, out = self.run_tool("check")
        self.assertEqual(code, 1)
        for text in ("almost full", "locked", "damaged for: glibc.", "keys", "missing or damaged for: linux.",
                     "clock is wrong", "Can't reach", "foo.service", "8 problems"):
            self.assertIn(text, out)
        self.assertTrue(self.lock().exists())

    def test_the_lock_of_a_running_update_is_never_removed(self):
        self.put("var/lib/pacman/db.lck")
        for flag in ("pacman-runs", "unit-runs"):
            self.flag(flag)
            code, out = self.run_tool("updates", "y\ny\n")
            self.assertEqual(code, 1)
            self.assertIn("running right now", out)
            self.assertTrue(self.lock().exists())
            (self.t / flag).unlink()

    def test_a_lock_some_other_program_holds_open_is_kept(self):
        self.put("var/lib/pacman/db.lck")
        with open(self.lock()):
            code, out = self.run_tool("updates", "y\ny\n")
        self.assertIn("running right now", out)
        self.assertTrue(self.lock().exists())

    def test_saying_no_changes_nothing(self):
        self.put("var/lib/pacman/db.lck")
        for answers in ("n\n", "y\nn\n"):
            self.assertEqual(self.run_tool("updates", answers)[0], 1)
            self.assertTrue(self.lock().exists())
        self.assertNotIn("reyos-channel", self.calls())

    def test_a_killed_update_is_finished_and_its_packages_installed_again(self):
        self.put("var/lib/pacman/db.lck")
        self.put("var/log/pacman.log", self.log("started", "upgraded mesa", "completed",
                                                "started", "upgraded linux", "upgraded gone"))
        (self.root / "boot/vmlinuz-linux").unlink()
        code, out = self.run_tool("updates", "y\ny\n")
        self.assertEqual(code, 0, out)
        self.assertFalse(self.lock().exists())
        calls = self.calls()
        self.assertLess(calls.index("archlinux-keyring"), calls.index("reyos-channel upgrade --yes"))
        self.assertLess(calls.index("reyos-channel upgrade --yes"), calls.index("systemd-run"))
        self.assertRegex(calls, r"pacman -S --noconfirm linux\n")

    def test_a_finished_update_reinstalls_nothing(self):
        code, out = self.run_tool("updates", "y\n")
        self.assertEqual(code, 0, out)
        self.assertNotIn("systemd-run", self.calls())

    def test_half_written_boot_files_are_found_and_repaired(self):
        for name, text in (("vmlinuz-linux", "ker"), ("initramfs-linux.img", "usr/lib/modules/7.3.9/x\ncut-short\n"),
                           ("initramfs-linux.img", "usr/lib/modules/7.3.8/x\n"), ("initramfs-linux.img", "")):
            old = (self.root / "boot" / name).read_text()
            self.put(f"boot/{name}", text)
            self.assertIn("missing or damaged for: linux.", self.run_tool("check")[1], text)
            self.put(f"boot/{name}", old)
        self.put("boot/initramfs-linux.img", "cut-short\n")
        code, out = self.run_tool("updates", "y\n")
        self.assertEqual(code, 0, out)
        self.assertRegex(self.calls(), r"pacman -S --noconfirm linux\n")

    def test_a_removed_package_is_not_installed_again(self):
        self.put("var/log/pacman.log", self.log("started", "upgraded mesa"))
        self.put("var/lib/pacman/local/mesa-utils-1-1/desc", "x")
        self.put("var/lib/pacman/local/mesa-utils-1-1/files", "x")
        self.assertEqual(self.run_tool("updates", "y\n")[0], 0)
        self.assertNotIn("systemd-run", self.calls())

    def test_a_damaged_entry_is_only_overwritten_after_asking(self):
        (self.root / "var/lib/pacman/local/glibc-2.4-1/desc").write_text("")
        self.assertEqual(self.run_tool("updates", "y\nn\n")[0], 1)
        self.assertNotIn("systemd-run", self.calls())
        code, out = self.run_tool("updates", "y\ny\n")
        self.assertIn("--overwrite * glibc\n", self.calls())
        self.assertEqual(code, 1)          # the fake doesn't repair it
        self.assertIn("still damaged", out)

    def test_an_empty_file_list_is_only_damage_when_the_package_has_files(self):
        self.put("var/lib/pacman/local/glibc-2.4-1/files")
        self.assertEqual(self.run_tool("check")[0], 0)
        self.put("var/lib/pacman/local/glibc-2.4-1/desc", "%SIZE%\n5\n")
        self.assertIn("damaged for: glibc.", self.run_tool("check")[1])

    def test_an_unreadable_package_list_is_not_a_success(self):
        self.put("var/log/pacman.log", self.log("started", "upgraded linux"))
        self.flag("no-list")
        code, out = self.run_tool("updates", "y\n")
        self.assertEqual(code, 1)
        self.assertIn("couldn't be read", out)

    def test_a_damaged_key_store_is_kept_and_replaced(self):
        store = self.root / "etc/pacman.d/gnupg"
        (store / "good").unlink()
        (store / "damaged").write_text("")
        code, out = self.run_tool("updates", "y\ny\n")
        self.assertEqual(code, 0, out)
        self.assertTrue((store / "good").exists())
        self.assertEqual(len(list(store.parent.glob("gnupg.off-*/damaged"))), 1)

    def test_it_stops_before_updating_when_it_cannot_work(self):
        for flag, text, message in (("free", "900", "too little"), ("offline", "", "Can't reach"),
                                    ("clock-stays", "", "Couldn't set it")):
            if flag == "clock-stays":
                self.flag("today", "20200101")
            self.flag(flag, text)
            code, out = self.run_tool("updates", "y\n")
            self.assertEqual(code, 1)
            self.assertIn(message, out)
            (self.t / flag).unlink()
        self.assertNotIn("reyos-channel", self.calls())

    def test_a_failed_update_points_to_the_snapshots(self):
        self.flag("update-fails")
        code, out = self.run_tool("updates", "y\n")
        self.assertEqual(code, 1)
        self.assertIn("snapshot [3]", out)

    def test_no_updates_while_running_from_a_snapshot(self):
        self.put("proc/cmdline", "root=UUID=1 rootflags=subvol=/timeshift-btrfs/snapshots/2026-12-01_10-00-00/@\n")
        code, out = self.run_tool("updates", "y\n")
        self.assertEqual(code, 1)
        self.assertNotIn("reyos-channel", self.calls())

    def snapshots_tool(self, lines):
        self.flag("list", lines)
        tool = self.t / "helpers/reyos-snapshots"
        tool.parent.mkdir()
        tool.write_text('#!/bin/bash\ncase $1 in list) cat "$T/list" ;; restore) echo "restore $2" >> "$T/calls" ;; esac\n')
        tool.chmod(0o755)

    def test_going_back_uses_the_chosen_snapshot(self):
        self.snapshots_tool("2026-12-24_10-00-00\tThu\tBefore\t\n2026-12-17_10-00-00\tThu\tBefore\t\n"
                            "2026-12-10_10-00-00\tThu\tBefore\tits kernel wasn't kept\n")
        for answers in ("\n", "9\n", "0\n", "x\n", "3\ny\n", "2\nn\n"):
            self.assertEqual(self.run_tool("snapshot", answers)[0], 1, answers)
        self.assertNotIn("restore", self.calls())
        code, out = self.run_tool("snapshot", "2\ny\nn\n")
        self.assertEqual(code, 0, out)
        self.assertIn("restore 2026-12-17_10-00-00\n", self.calls())
        self.assertNotIn("reboot", self.calls())

    def test_nothing_else_runs_while_a_restart_is_needed(self):
        self.put("run/reyos-snapshots/restart-needed", "x")
        for command in ("check", "updates", "snapshot"):
            code, out = self.run_tool(command, "y\ny\n")
            self.assertEqual(code, 1)
            self.assertIn("Restart first", out)
        self.assertEqual(self.calls(), "")

    def test_a_broken_backup_kernel_is_not_called_urgent(self):
        self.put("usr/lib/modules/6.18.1-lts/pkgbase", "linux-lts\n")
        out = self.run_tool("check")[1]
        self.assertIn("the normal one can", out)
        self.assertNotIn("Don't restart", out)

    def test_an_old_reyos_base_or_no_snapshots(self):
        self.assertIn("newer reyos-base", self.run_tool("snapshot")[1])
        self.snapshots_tool("")
        self.assertIn("no snapshots", self.run_tool("snapshot")[1])
        (self.t / "list").unlink()
        self.assertIn("couldn't be read", self.run_tool("snapshot")[1])


if __name__ == "__main__":
    unittest.main()
