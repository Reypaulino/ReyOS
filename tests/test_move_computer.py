"""reyos-move.sh with fake system commands: SSH is closed again exactly as it
was opened, and only apps (never drivers or system packages) are installed.
The copy itself was tested between two containers (docs/fixes.md)."""
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

BIN = (pathlib.Path(__file__).resolve().parents[1]
       / "reyos-packages/reyos-control-center/files/usr/share/reyos/bin")
FAKES = {
    "sudo": 'exec "$@"',
    "systemctl": 'echo "systemctl $*" >> "$T/calls"; [ "$1" != is-active ] || [ -e "$T/sshd-on" ]',
    "ufw": 'echo "ufw $*" >> "$T/calls"; [ "$1" != status ] || cat "$T/ufw"',
    "ip": 'echo "2: eth0    inet 192.168.1.20/24 brd x scope global eth0"',
    "pacman": 'case $1 in -Qq) printf "bash\\nhtop\\n" ;; -Slq) printf "bash\\nhtop\\ngimp\\nvlc\\nlinux-zen\\nnvidia-utils\\n" ;; esac',
    "flatpak": 'case $1 in list) echo org.have.App ;; *) echo "flatpak $*" >> "$T/calls" ;; esac',
    "reyos-channel": 'echo "reyos-channel $*" >> "$T/calls"',
}


class Move(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = pathlib.Path(tmp.name)
        (self.t / "bin").mkdir()
        for name, body in FAKES.items():
            (self.t / "bin" / name).write_text(f"#!/bin/bash\n{body}\n")
            (self.t / "bin" / name).chmod(0o755)
        (self.t / "ufw").write_text("Status: active\n")

    def run_tool(self, command, answers=""):
        env = {**os.environ, "PATH": f"{self.t}/bin:{os.environ['PATH']}", "T": str(self.t),
               "HOME": str(self.t), "XDG_STATE_HOME": f"{self.t}/state"}
        result = subprocess.run(["bash", str(BIN / "reyos-move.sh"), command], input=answers,
                                env=env, capture_output=True, text=True, timeout=30)
        return result.returncode, result.stdout

    def calls(self):
        path = self.t / "calls"
        text = path.read_text() if path.exists() else ""
        path.write_text("")
        return text

    def test_receive_and_stop_are_symmetric(self):
        self.assertIn("192.168.1.20", self.run_tool("receive", "y\n")[1])
        calls = self.calls()
        self.assertIn("systemctl start sshd", calls)
        self.assertNotIn("enable", calls)
        self.assertIn("ufw allow 22/tcp", calls)
        self.run_tool("stop")
        calls = self.calls()
        self.assertIn("systemctl stop sshd", calls)
        self.assertIn("ufw delete allow 22/tcp", calls)
        self.assertIn("Nothing to turn off", self.run_tool("stop")[1])
        self.assertEqual(self.calls(), "")

    def test_ssh_that_was_already_on_stays_on(self):
        (self.t / "sshd-on").touch()
        (self.t / "ufw").write_text("Status: active\n22/tcp                     ALLOW       Anywhere\n")
        self.run_tool("receive", "y\n")
        self.run_tool("stop")
        calls = self.calls()
        for word in ("start", "stop", "allow", "delete"):
            self.assertNotIn(word, calls)

    def test_no_changes_nothing(self):
        self.assertEqual(self.run_tool("receive", "n\n")[0], 1)
        self.assertEqual(self.calls(), "")

    def test_only_missing_apps_are_installed(self):
        apps = self.t / ".config/reyos/moved-apps"
        apps.mkdir(parents=True)
        (apps / "packages").write_text("htop\ngimp\nvlc\nlinux-zen\nnvidia-utils\ngone-package\n--root=/x\n$(touch x)\n")
        (apps / "flatpaks").write_text("org.have.App\norg.new.App\n--bad\n")
        self.assertEqual(self.run_tool("apps", "n\n")[0], 0)
        self.assertEqual(self.calls(), "")
        self.assertEqual(self.run_tool("apps", "y\n")[0], 0)
        calls = self.calls()
        self.assertIn("reyos-channel install --yes gimp vlc\n", calls)
        self.assertIn("flathub org.new.App\n", calls)
        self.assertIn("left out: gone-package", self.run_tool("apps", "n\n")[1])

    def test_a_failed_stop_is_remembered(self):
        self.run_tool("receive", "y\n")
        (self.t / "bin/ufw").write_text("#!/bin/bash\nexit 1\n")
        self.calls()
        rc, out = self.run_tool("stop")
        self.assertEqual(rc, 1)
        self.assertIn("couldn't be removed", out)
        self.assertIn("systemctl stop sshd", self.calls())
        self.assertIn("firewall", (self.t / "state/reyos/move-opened").read_text())

    def test_bad_addresses_never_reach_ssh(self):
        (self.t / "bin/ssh").write_text('#!/bin/bash\necho ssh >> "$T/calls"\n')
        (self.t / "bin/ssh").chmod(0o755)
        for answers in ("\n", "1\n\n", "1\n-oProxyCommand=x\nhost\n2\n", "2\nrey\n-oProxyCommand=x\n2\n", "4\nrey\na b\n2\n"):
            self.run_tool("send", answers)
        self.assertEqual(self.calls(), "")

    def test_other_systems_are_told_what_to_type(self):
        for choice, words in (("2", "apt install"), ("3", "pacman -Syu"), ("4", "dnf install")):
            self.assertIn(words, self.run_tool("send", f"{choice}\n\n")[1])

    def other_system(self, packages, tools, name):
        """reyos-move-apps.sh with only TOOLS as the system's own programs."""
        (self.t / "os").write_text(f"ID={name}\n")
        home = self.t / "apps"
        home.mkdir()
        (home / "packages").write_text(packages)
        (home / "flatpaks").write_text("org.have.App\norg.new.App\n--bad\n")
        (home / "reyos-move-apps.sh").write_bytes((BIN / "reyos-move-apps.sh").read_bytes())
        only = self.t / "only"
        only.mkdir()
        for tool in ("bash", "dirname", "readlink", "id", "sed", "grep", "fold", "cat", "echo"):
            (only / tool).symlink_to(shutil.which(tool))
        for name, body in {**tools, "sudo": FAKES["sudo"], "flatpak": FAKES["flatpak"]}.items():
            (only / name).write_text(f"#!{shutil.which('bash')}\n{body}\n")
            (only / name).chmod(0o755)
        run = lambda answer: subprocess.run([shutil.which("bash"), str(home / "reyos-move-apps.sh")], input=answer, text=True,
                                            capture_output=True, env={"PATH": str(only), "OS_RELEASE": str(self.t / "os"), "T": str(self.t), "HOME": str(self.t)}).stdout
        self.assertNotIn("install -", (run("n\n"), self.calls())[1])
        return run("y\n"), self.calls()

    PACKAGES = "htop\nfd\ngithub-cli\nfirefox\nlibyaml\npython-requests\nodd-one\n--root=/x\n$(touch x)\n"

    def test_apps_on_ubuntu_or_debian(self):
        out, calls = self.other_system(self.PACKAGES, {
            "apt-get": 'echo "apt-get $*" >> "$T/calls"', "dpkg-query": 'printf "ii  htop\\nrc  fd-find\\n"',
            "apt-cache": 'printf "Package: %s\\n" htop fd-find gh firefox-esr libyaml',
            "pacman": 'echo "pacman $*" >> "$T/calls"'}, "ubuntu")
        self.assertNotIn("pacman", calls)
        self.assertIn("apt-get install -y --no-remove -o DPkg::Lock::Timeout=900 -- fd-find gh firefox-esr\n", calls)
        self.assertIn("flathub org.new.App\n", calls)
        self.assertIn("odd-one", out)
        self.assertNotIn("--root", calls + out)

    def test_apps_on_fedora(self):
        out, calls = self.other_system(self.PACKAGES, {
            "dnf": 'case $* in *repoquery*) printf "%s\\n" htop fd-find gh firefox ;; *) echo "dnf $*" >> "$T/calls" ;; esac', "rpm": "echo htop"}, "fedora")
        self.assertIn("dnf install -y -- fd-find gh firefox\n", calls)

    def test_apps_on_arch(self):
        out, calls = self.other_system("htop\nlibyaml\ngone\n", {
            "pacman": 'case $1 in -Qq) echo htop ;; -Slq) printf "htop\\nlibyaml\\n" ;; *) echo "pacman $*" >> "$T/calls" ;; esac'}, "arch")
        self.assertIn("pacman -Syu --needed --noconfirm -- libyaml\n", calls)


class MenuExtras(unittest.TestCase):
    def test_hook_points_exist(self):
        text = (BIN / "reyos-system-menu.sh").read_text()
        self.assertIn('extra_choice "$choice"', text)
        self.assertLess(text.index('. "$REYOS_TOOLS_EXTRA"'), text.rindex("draw_menu\n"))

    def test_nothing_personal_is_shipped(self):
        for path in BIN.iterdir():
            text = path.read_text().lower()
            for word in ("raspi", "192.168.68", "sshpass"):
                self.assertNotIn(word, text, path.name)


if __name__ == "__main__":
    unittest.main()
