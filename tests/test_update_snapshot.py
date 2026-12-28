"""The snapshot before an update is left out when only ReyOS apps change."""
import pathlib
import re
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "reyos-packages"
SCRIPT = ROOT / "reyos-base/files/usr/share/reyos/bin/reyos-pre-update-snapshot.sh"
HOOK = ROOT / "reyos-base/files/usr/share/libalpm/hooks/05-reyos-pre-update-snapshot.hook"
# Can stop the computer from starting or the desktop from working.
SYSTEM = {"reyos-base", "reyos-boot", "reyos-branding", "reyos-grub", "reyos-kde-customization",
          "reyos-plymouth", "reyos-preload", "reyos-sddm", "reyos-system-services"}


class UpdateSnapshot(unittest.TestCase):
    def taken(self, targets, new=(), **env):
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t)
            (t / "snapshots").write_text(f"#!/bin/bash\necho $1 > {t}/taken\n")
            (t / "snapshots").chmod(0o755)
            # pacman -Qq NAME...: prints the installed ones
            (t / "pacman").write_text(f'#!/bin/bash\nshift; for n; do [[ " {" ".join(new)} -- " == *" $n "* ]] || echo "$n"; done\n')
            (t / "pacman").chmod(0o755)
            text = SCRIPT.read_text()
            self.assertIn("/usr/share/reyos/bin/reyos-snapshots pre-update", text)
            (t / "hook.sh").write_text(text.replace("/usr/share/reyos/bin/reyos-snapshots", f"{t}/snapshots"))
            subprocess.run(["bash", t / "hook.sh"], input="".join(n + "\n" for n in targets), text=True,
                           check=True, capture_output=True, env={"PATH": f"{t}:/usr/bin:/bin", **env}, timeout=20)
            return (t / "taken").exists()

    def test_only_apps_no_snapshot(self):
        self.assertFalse(self.taken(["reyos-file-explorer"]))
        self.assertFalse(self.taken(["reyos-connect", "reyos-control-center-gui", "reyos-update-channel"]))

    def test_anything_else_gets_one(self):
        for targets in (["linux"], ["reyos-connect", "mesa"], ["mesa", "reyos-connect"], ["reyos-base"],
                        ["reyos-something-new"], [""], [], ["reyos-connect reyos-reader"], ["reyos-*"]):
            self.assertTrue(self.taken(targets), targets)
        self.assertTrue(self.taken([f"package{n}" for n in range(5000)]))

    def test_new_packages(self):
        self.assertFalse(self.taken(["gimp", "babl"], new=["gimp", "babl"]))  # an app is installed
        self.assertTrue(self.taken(["linux-zen", "reyos-reader"], new=["linux-zen"]))
        self.assertFalse(self.taken(["reyos-connect", "reyos-reader"], new=["reyos-reader"]))

    def test_repair_takes_none(self):
        self.assertFalse(self.taken(["linux"], REYOS_SKIP_SNAPSHOT="1"))

    def test_hook_passes_the_names(self):
        text = HOOK.read_text()
        for line in ("NeedsTargets", "Operation = Upgrade", "Operation = Install"):
            self.assertIn(f"\n{line}\n", text)

    def test_every_reyos_package_is_sorted(self):
        apps = set(re.search(r'APPS="([^"]*)"', SCRIPT.read_text()).group(1).split())
        self.assertFalse(apps & SYSTEM)
        for folder in ROOT.glob("reyos-*"):
            if (folder / "PKGBUILD").is_file():
                self.assertIn(folder.name, apps | SYSTEM)


if __name__ == "__main__":
    unittest.main()
