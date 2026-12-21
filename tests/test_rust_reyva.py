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


class FakeResponse:
    def __init__(self, body, declared=None):
        self._body, self._pos = body, 0
        self.headers = {} if declared is None else {"Content-Length": str(declared)}

    def read(self, n=-1):
        chunk = self._body[self._pos:self._pos + n] if n >= 0 else self._body[self._pos:]
        self._pos += len(chunk)
        return chunk


class ShieldsDownload(unittest.TestCase):
    def test_truncated_body_rejected(self):
        # Codex's reproduction: 20,000 bytes declared, 5,401 delivered.
        body = b"\n".join(b"0.0.0.0 d%d.example" % i for i in range(501))[:5401]
        self.assertIsNone(core.read_complete(FakeResponse(body, declared=20000), 10**6))

    def test_truncated_chunked_http_response(self):
        import http.client, io

        class Sock:
            def __init__(self, data):
                self.f = io.BytesIO(data)

            def makefile(self, *a, **k):
                return self.f

        raw = (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"
               b"11\r\n0.0.0.0 a.example\r\n" b"20\r\n0.0.0.0 b.ex")  # cut mid-chunk
        resp = http.client.HTTPResponse(Sock(raw))
        resp.begin()
        self.assertIsNone(core.read_complete(resp, 10**6))

    def test_exact_and_limits(self):
        self.assertEqual(core.read_complete(FakeResponse(b"abc", declared=3), 3), b"abc")
        self.assertIsNone(core.read_complete(FakeResponse(b"abcd", declared=4), 3))
        self.assertIsNone(core.read_complete(FakeResponse(b"abcd"), 3))
        self.assertEqual(core.read_complete(FakeResponse(b"abc"), 3), b"abc")
        self.assertIsNone(core.read_complete(FakeResponse(b"abc", declared="x"), 3))


class RustShields(unittest.TestCase):
    def setUp(self):
        self.addCleanup(mock.patch.stopall)
        mock.patch.dict(os.environ, {"REYVA_RUST_SHIELDS": "1"}).start()

    def test_python_legacy_compatibility(self):
        self.assertEqual(core._parse_domain_lines_python(
            "# comment\r\n0.0.0.0 Ads.Example. # note\n127.0.0.1\tads.example\n"
            "tracker.test.\rLOCALHOST\n127.0.0.1 local\n0.0.0.0 two.test three.test\n"
        ), {"ads.example", "tracker.test"})

    def _engine(self, body):
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d)
        f = Path(d) / "engine"
        f.write_text("#!/bin/sh\n" + body + "\n")
        f.chmod(0o755)
        return f

    def test_fallback_missing_corrupt_or_timeout(self):
        text = "0.0.0.0 Ads.Example"
        expected = {"ads.example"}
        with mock.patch.object(core, "_SHIELDS_ENGINE", Path("/not-installed")), \
             mock.patch("reyva_core._run_bounded") as run:
            self.assertEqual(core.parse_domain_lines(text, allow_native=True), expected)
            run.assert_not_called()
        for body in ("printf unsupported", "printf 'REYVA-SHIELDS-1\\nLOCALHOST\\n'",
                     "printf 'REYVA-SHIELDS-1\\na\\na\\n'", "exit 3",
                     # partial output then failure
                     "printf 'REYVA-SHIELDS-1\\nads.example\\n'; exit 1",
                     # far more output than the input allows: killed, not buffered
                     "yes REYVA-SHIELDS-1"):
            with mock.patch.object(core, "_SHIELDS_ENGINE", self._engine(body)):
                self.assertEqual(core.parse_domain_lines(text, allow_native=True), expected, body)

    def test_stalled_helper_times_out(self):
        with mock.patch.object(core, "_SHIELDS_ENGINE", self._engine("sleep 30")):
            with self.assertRaises(subprocess.TimeoutExpired):
                core._run_bounded([str(core._SHIELDS_ENGINE)], b"x", 100, 0.5)

    def test_native_only_when_allowed(self):
        # Startup / UI-thread callers never start the helper.
        with mock.patch.object(core, "_SHIELDS_ENGINE", Path(__file__)), \
             mock.patch("reyva_core._run_bounded") as run:
            self.assertEqual(core.parse_domain_lines("0.0.0.0 a.example"), {"a.example"})
            run.assert_not_called()

    def test_working_helper_is_used(self):
        engine = self._engine("cat >/dev/null; printf 'REYVA-SHIELDS-1\\nnative.example\\n'")
        with mock.patch.object(core, "_SHIELDS_ENGINE", engine):
            self.assertEqual(core.parse_domain_lines("0.0.0.0 a.example", allow_native=True), {"native.example"})

    def test_unicode_uses_legacy_without_native_call(self):
        with mock.patch.object(core, "_SHIELDS_ENGINE", Path(__file__)), \
             mock.patch("reyva_core._run_bounded") as run:
            self.assertEqual(core.parse_domain_lines("éxample.test", allow_native=True), {"éxample.test"})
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
            native = core.parse_domain_lines(source, allow_native=True)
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
