"""Clean-up keeps system packages and names what it deletes; settings files
survive a full disk (laptop handoff 2026-12-11). Fake pacman, no root."""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent / "reyos-packages"
GUI = ROOT / "reyos-control-center-gui/files/usr/share/reyos"
MENU = ROOT / "reyos-control-center/files/usr/share/reyos/bin/reyos-system-menu.sh"
sys.path.insert(0, str(GUI / "control-center"))
import looks  # noqa: E402

_loader = importlib.machinery.SourceFileLoader("reyos_admin", str(GUI / "bin/reyos-admin"))
_spec = importlib.util.spec_from_loader("reyos_admin", _loader)
admin = importlib.util.module_from_spec(_spec)
_loader.exec_module(admin)

# libchild is only unused once parent is gone; kwin and reyos-connect are system packages.
PACMAN = """#!/bin/bash
echo "$*" >> "$T/calls"
case $1 in
  -Qtdq) while read -r p; do [ "$p" = libchild ] && grep -qx parent "$T/installed" && continue; echo "$p"; done < "$T/installed" ;;
  -Q) shift 2; for p; do echo "$p 1.0-1"; done ;;
  -R) shift; for p; do [[ $p == --* ]] || sed -i "/^$p\\$/d" "$T/installed"; done ;;
  -Sc) rm -f "$T"/cache/old-*.zst ;;
esac
"""


class Cleaning(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = Path(tmp.name)
        (self.t / "bin").mkdir()
        (self.t / "cache").mkdir()
        for name, text in (("pacman", PACMAN), ("sudo", '#!/bin/bash\nexec "$@"\n')):
            (self.t / "bin" / name).write_text(text)
            (self.t / "bin" / name).chmod(0o755)
        (self.t / "installed").write_text("parent\nlibchild\nkwin\nreyos-connect\n")
        for name in ("old-1.0-1-any.pkg.tar.zst", "new-2.0-1-any.pkg.tar.zst"):
            (self.t / "cache" / name).write_bytes(b"x" * 2_000_000)
        self.env = dict(os.environ, T=str(self.t), HOME=str(self.t), PATH=f"{self.t}/bin:{os.environ['PATH']}")
        self.env.pop("XDG_STATE_HOME", None)

    def check(self, out):
        self.assertEqual((self.t / "installed").read_text().split(), ["kwin", "reyos-connect"])
        for line in ("Deleted package: parent 1.0-1", "Deleted package: libchild 1.0-1",
                     "Deleted download: old-1.0-1-any.pkg.tar.zst (", "Kept, part of the system: kwin reyos-connect"):
            self.assertIn(line, out)
        self.assertNotIn("Deleted download: new", out)
        for call in (self.t / "calls").read_text().splitlines():
            self.assertNotRegex(call, r"^-R[a-z]")  # -s takes unnamed packages, -n edited /etc files

    def test_control_center_helper(self):
        # Child processes write to fd 1; only the helper's own lines matter here.
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env, clear=True), mock.patch.object(admin, "PKG_CACHE", self.t / "cache"), \
                contextlib.redirect_stdout(out):
            self.assertEqual(admin.remove_orphans([]), 0)
            self.assertEqual(admin.clean_cache([]), 0)
        self.check(out.getvalue())

    def test_terminal_menu(self):
        text = MENU.read_text()
        part = text[text.index("pkg_cache_mb()"):text.index("pkg_list_orphans()")]
        part = part.replace("PKG_CACHE=/var/cache/pacman/pkg", f"PKG_CACHE={self.t}/cache")
        out = subprocess.run(["bash", "-c", part + "\npkg_clean"], env=self.env, capture_output=True, text=True).stdout
        self.check(out)
        log = (self.t / ".local/state/reyos/cleanup.log").read_text()
        self.assertEqual(log.count("  Deleted "), 3)

    def test_both_lists_of_system_packages_match(self):
        body = re.search(r"is_system_package\(\) \{(.*?)\) return 0", MENU.read_text(), re.S).group(1)
        names = set(re.sub(r"case \$1 in|\\|\s", "", body).split("|")) - {"reyos-*"}
        self.assertEqual(names, admin.PROTECTED_PKGS)


class SafeWrites(unittest.TestCase):
    def test_full_disk_keeps_the_old_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "settings.conf"
            path.write_text("old")
            path.chmod(0o600)
            with mock.patch.object(looks.os, "fsync", side_effect=OSError(28, "No space left on device")):
                with self.assertRaises(OSError):
                    looks.write_text_safely(path, "new")
            self.assertEqual(path.read_text(), "old")
            looks.write_text_safely(path, "new")
            self.assertEqual((path.read_text(), path.stat().st_mode & 0o777), ("new", 0o600))
            self.assertEqual(os.listdir(d), ["settings.conf"])


if __name__ == "__main__":
    unittest.main()
