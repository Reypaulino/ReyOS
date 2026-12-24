"""promote.sh holds a snapshot with a new Xorg/SDDM/Plasma/driver version until
someone approves it with --date. Runs the script's own block with a fake curl."""
import io
import pathlib
import subprocess
import tarfile
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "tools/stable-snapshot/promote.sh"
BASE = {"xorg-server": "21.1.26-1", "sddm": "0.21.0-7", "mesa": "1:26.3.1-3", "kwin": "6.8.4-1",
        "plasma-workspace": "6.8.4-1", "nvidia-utils": "620.85.02-1", "xorg-server-common": "1.0-1"}


def database(path, versions):
    with tarfile.open(path, "w:gz") as tar:
        for name, version in versions.items():
            data = f"%NAME%\n{name}\n\n%VERSION%\n{version}\n".encode()
            info = tarfile.TarInfo(f"{name}-{version}/desc")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


class PromoteHold(unittest.TestCase):
    def run_gate(self, new, approved=0, old=BASE):
        text = SCRIPT.read_text()
        block = text[text.index("\nWATCHED="):text.index("\nWORK=$STATE/work")]
        with tempfile.TemporaryDirectory() as tmp:
            database(f"{tmp}/old.db", old)
            if new is not None:
                database(f"{tmp}/new.db", new)
            fake = f'''set -euo pipefail
STATE={tmp}; current=2026/01/01; CANDIDATE=2026/01/08; APPROVED={approved}
notify() {{ echo "NOTIFY $1"; }}
fail() {{ echo "FAIL $1"; exit 1; }}
curl() {{ local out="" a; while [ $# -gt 0 ]; do a=$1; [ "$a" = -o ] && out=$2; shift; done
    case $a in */2026/01/01/*) cp {tmp}/old.db "$out" ;; *) cp {tmp}/new.db "$out" 2>/dev/null ;; esac; }}
'''
            result = subprocess.run(["bash", "-c", fake + block + "\necho PROMOTES"],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(list(pathlib.Path(tmp).glob("extra.*")), [])
            return result.returncode, result.stdout

    def test_small_updates_pass(self):
        rc, out = self.run_gate(BASE | {"mesa": "1:26.3.2-1", "kwin": "6.8.5-1", "xorg-server-common": "9.0-1"})
        self.assertEqual((rc, out), (0, "PROMOTES\n"))

    def test_new_xorg_is_held(self):
        rc, out = self.run_gate(BASE | {"xorg-server": "26.1.0-4"})
        self.assertEqual(rc, 0)
        self.assertIn("HELD: 2026/01/08 has a new xorg-server 21.1 -> 26.1.", out)
        self.assertIn("NOTIFY", out)
        self.assertNotIn("PROMOTES", out)

    def test_every_change_is_named(self):
        out = self.run_gate(BASE | {"kwin": "6.9.0-1", "plasma-workspace": "6.9.0-1"})[1]
        self.assertIn("kwin 6.8 -> 6.9, plasma-workspace 6.8 -> 6.9", out)

    def test_date_approves(self):
        self.assertEqual(self.run_gate(BASE | {"xorg-server": "26.1.0-4"}, approved=1), (0, "PROMOTES\n"))

    def test_versions_compare_as_text_not_numbers(self):
        old = BASE | {"kwin": "6.1.5-1"}
        self.assertIn("kwin 6.1 -> 6.10", self.run_gate(old | {"kwin": "6.10.0-1"}, old=old)[1])
        # An epoch alone isn't a new version.
        self.assertIn("PROMOTES", self.run_gate(BASE | {"kwin": "1:6.8.4-1"})[1])

    def pick(self, candidate):
        """newest_pass() with made-up check results."""
        text = SCRIPT.read_text()
        block = text[text.index("\nnewest_pass() {"):text.index("\npick=$(newest_pass)")]
        fake = f'''set -euo pipefail
CANDIDATE={candidate}; current=2026/01/01
to_epoch() {{ date -u -d "${{1//\\//-}}" +%s; }}
results() {{ printf '%s\\n' "2026/01/15 FAILED 3" "2026/01/08 passed 2" "2025/12/01 passed 1"; }}
'''
        result = subprocess.run(["bash", "-c", fake + block + '\npick=$(newest_pass); echo "[$pick]"'],
                                capture_output=True, text=True, timeout=30)
        return result.returncode, result.stdout.strip()

    def test_date_picks_only_that_passed_date(self):
        self.assertEqual(self.pick(""), (0, "[2026/01/08 2]"))
        self.assertEqual(self.pick("2025/12/01"), (0, "[2025/12/01 1]"))
        # Failed or unknown: empty, and the script goes on to say so.
        self.assertEqual(self.pick("2026/01/15"), (0, "[]"))
        self.assertEqual(self.pick("2026/01/09"), (0, "[]"))

    def test_only_date_approves(self):
        text = SCRIPT.read_text()
        self.assertEqual(text.count("APPROVED=1"), 1)
        self.assertRegex(text, r"--date\).*APPROVED=1")

    def test_missing_package_or_download_never_promotes(self):
        for new in ({k: v for k, v in BASE.items() if k != "sddm"}, None):
            rc, out = self.run_gate(new)
            self.assertEqual(rc, 1)
            self.assertIn("FAIL", out)
            self.assertNotIn("PROMOTES", out)


if __name__ == "__main__":
    unittest.main()
