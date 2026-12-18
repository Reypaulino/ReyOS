"""No Qt, wallet, network or installed browser needed."""
import importlib.util
import os
from pathlib import Path
import random
import subprocess
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "reyos-packages/reyos-browser/files/usr/share/reyos/browser"))
import reyva_core as core


class RustShields(unittest.TestCase):
    def setUp(self):
        self.addCleanup(mock.patch.stopall)
        mock.patch.dict(os.environ, {"REYVA_RUST_SHIELDS": "1"}).start()

    def test_python_legacy_compatibility(self):
        self.assertEqual(core._parse_domain_lines_python(
            "# comment\r\n0.0.0.0 Ads.Example. # note\n127.0.0.1\tads.example\n"
            "tracker.test.\rLOCALHOST\n127.0.0.1 local\n0.0.0.0 two.test three.test\n"
        ), {"ads.example", "tracker.test"})

    def test_fallback_missing_corrupt_or_timeout(self):
        text = "0.0.0.0 Ads.Example"
        expected = {"ads.example"}
        with mock.patch.object(core, "_SHIELDS_ENGINE", Path("/not-installed")), \
             mock.patch("reyva_core.subprocess.run") as run:
            self.assertEqual(core.parse_domain_lines(text), expected)
            run.assert_not_called()
        with mock.patch.object(core, "_SHIELDS_ENGINE", Path(__file__)):
            for response in (b"unsupported", b"REYVA-SHIELDS-1\nLOCALHOST\n",
                             b"REYVA-SHIELDS-1\na\na\n"):
                with mock.patch("reyva_core.subprocess.run", return_value=subprocess.CompletedProcess([], 0, response)):
                    self.assertEqual(core.parse_domain_lines(text), expected)
            with mock.patch("reyva_core.subprocess.run", side_effect=subprocess.TimeoutExpired("parse-v1", 10)):
                self.assertEqual(core.parse_domain_lines(text), expected)

    def test_unicode_uses_legacy_without_native_call(self):
        with mock.patch.object(core, "_SHIELDS_ENGINE", Path(__file__)), \
             mock.patch("reyva_core.subprocess.run") as run:
            self.assertEqual(core.parse_domain_lines("éxample.test"), {"éxample.test"})
            run.assert_not_called()

    @unittest.skipUnless(os.environ.get("REYVA_TEST_ENGINE"), "Rust executable required")
    def test_native_parity_and_large_list(self):
        binary = Path(os.environ["REYVA_TEST_ENGINE"])
        rng = random.Random(42)
        domains = [f"Ad{i}.Example." for i in range(150_000)]
        lines = [f"{rng.choice(['0.0.0.0 ', '127.0.0.1\\t', ''])}{d} # comment"
                 for d in domains]
        lines += ["LOCALHOST", "bad_host.example", "0.0.0.0 bad_host.example",
                  "0.0.0.0 two.example three.example", "127.0.0.1", "hello\rworld",
                  "127.0.0.1\tad1.example.", ""]
        source = "\n".join(lines)
        # Direct contract check ensures fallback cannot hide a native bug.
        result = subprocess.run([str(binary), "parse-v1"], input=source.encode("ascii"),
                                capture_output=True, check=True, timeout=10)
        output = result.stdout.decode("ascii").splitlines()
        self.assertEqual(output[0], "REYVA-SHIELDS-1")
        expected = core._parse_domain_lines_python(source)
        self.assertEqual(set(output[1:]), expected)
        with mock.patch.object(core, "_SHIELDS_ENGINE", binary), \
             mock.patch("reyva_core._parse_domain_lines_python", side_effect=AssertionError("unexpected fallback")):
            native = core.parse_domain_lines(source)
            self.assertEqual(native, expected)
            self.assertTrue(core.host_blocked("cdn.ad12.example", native))
            self.assertFalse(core.host_blocked("ad12.example.other", native))

    def test_preview_manifest_only_changes_local_build(self):
        spec = importlib.util.spec_from_file_location("preview", ROOT / "flatpak/prepare-rust-preview.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        original = (ROOT / "flatpak/com.reyapps.Reyva.yaml").read_text()
        generated = module.preview_manifest(original)
        self.assertIn("org.freedesktop.Sdk.Extension.rust-stable", generated)
        self.assertIn("cargo build --manifest-path tools/rust-reyva/Cargo.toml", generated)
        self.assertIn("type: dir", generated)
        self.assertNotIn("commit:", generated)
        self.assertIn("commit:", original)


if __name__ == "__main__":
    unittest.main()
