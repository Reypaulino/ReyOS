"""Native adapter and repo metadata regression tests without package writes."""
import gzip
import http.client
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("REYOS_PKG_TEST_APP",
    ROOT / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center"))
sys.path.insert(0, str(APP))
import package_engine as engine
import app_updates
import flatpak_updates


class Native(unittest.TestCase):
    def setUp(self):
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(engine, "ENGINE", Path(__file__)).start()
        mock.patch.dict(os.environ, {"REYOS_PACKAGE_MANAGER_LEGACY": "0"}).start()

    @staticmethod
    def response(data):
        return json.dumps(data).encode()

    def test_search_one_call_and_empty_success(self):
        with mock.patch("package_engine.run_bounded", return_value=self.response(
            {"schema": 1, "packages": [{"name": "reyos-reader", "version": "1:1.0-2"}]})) as run:
            self.assertEqual(engine.search("reader"), [{"name": "reyos-reader", "version": "1:1.0-2"}])
            self.assertEqual(run.call_args.args[0], [str(engine.ENGINE), "search", "reader"])
        with mock.patch("package_engine.run_bounded", return_value=self.response({"schema": 1, "packages": []})):
            self.assertEqual(engine.search("unknown"), [])

    def test_invalid_or_unavailable_falls_back(self):
        for payload in ({"schema": True, "names": []}, {"schema": 1, "names": ["--force"]},
                        {"schema": 1, "names": "bad"}, {"schema": 1, "names": [] , "extra": 1}):
            with mock.patch("package_engine.run_bounded", return_value=self.response(payload)):
                self.assertIsNone(engine.orphan_names())
        with mock.patch("package_engine.run_bounded", side_effect=subprocess.TimeoutExpired("orphans", 8)):
            self.assertIsNone(engine.orphan_names())
        with mock.patch.dict(os.environ, {"REYOS_PACKAGE_MANAGER_LEGACY": "1"}), \
             mock.patch("package_engine.run_bounded") as run:
            self.assertIsNone(engine.orphan_names())
            run.assert_not_called()

    def test_cache_and_flatpak_contracts(self):
        with mock.patch("package_engine.run_bounded", return_value=self.response({"schema": 1, "bytes": 0})):
            self.assertEqual(engine.cache_bytes(), 0)
        with mock.patch("package_engine.run_bounded", return_value=self.response({"schema": 1, "bytes": -2})):
            self.assertIsNone(engine.cache_bytes())
        rows = [{"appId": "com.reyapps.Reyva", "name": "Reyva", "version": "0.1.20", "scope": "user"}]
        with mock.patch("package_engine.run_bounded", return_value=self.response({"schema": 1, "apps": rows})):
            self.assertEqual(flatpak_updates.installed_apps(),
                             {"com.reyapps.Reyva": {"name": "Reyva", "version": "0.1.20", "scope": "user"}})

    def test_update_plan_contract_and_legacy_fallback(self):
        remote = {"reyos-reader": "2", "reyos-base": "1:1.2-1"}
        update = {"package": "reyos-reader", "installed": "1", "version": "2"}
        with mock.patch("package_engine.run_bounded", return_value=self.response({"schema": 1, "updates": [update]})) as run:
            self.assertEqual(app_updates.reyos_updates(remote), [dict(update, name="ReyOS Reader")])
            self.assertIn(b"reyos-reader\t2\n", run.call_args.args[1])
        with mock.patch("package_engine.run_bounded", return_value=self.response(
            {"schema": 1, "updates": [dict(update, version="999")]})):
            self.assertIsNone(engine.plan_updates(remote))
        with mock.patch.object(engine, "plan_updates", return_value=None), \
             mock.patch("package_engine.run_bounded", return_value=b"reyos-reader 1\nother 3\n") as run, \
             mock.patch.object(app_updates, "_newer", return_value=True):
            self.assertEqual(app_updates.reyos_updates({"reyos-reader": "2", "--bad": "3"}),
                             [dict(update, name="ReyOS Reader")])
            # One query of everything installed, never one argument per repo name.
            self.assertEqual(run.call_args.args[0], ["pacman", "-Q"])
        many = {f"reyos-p{i}": "1" for i in range(50_000)}
        with mock.patch.object(engine, "plan_updates", return_value=None), \
             mock.patch("package_engine.run_bounded", return_value=b"reyos-p7 0\n") as run, \
             mock.patch.object(app_updates, "_newer", return_value=True):
            self.assertEqual([u["package"] for u in app_updates.reyos_updates(many)], ["reyos-p7"])
            self.assertEqual(run.call_args.args[0], ["pacman", "-Q"])

    def test_failed_version_comparison_is_an_error(self):
        for fail in (FileNotFoundError("vercmp"), subprocess.TimeoutExpired("vercmp", 3),
                     subprocess.CalledProcessError(1, "vercmp")):
            with mock.patch("app_updates.subprocess.run", side_effect=fail):
                with self.assertRaises(app_updates.VersionCheckError):
                    app_updates._newer("2", "1")
        with mock.patch.object(engine, "plan_updates", return_value=None), \
             mock.patch("package_engine.run_bounded", return_value=b"reyos-reader 1\n"), \
             mock.patch("app_updates.subprocess.run", side_effect=FileNotFoundError("vercmp")):
            with self.assertRaises(app_updates.VersionCheckError):
                app_updates.reyos_updates({"reyos-reader": "2"})
            with mock.patch.object(app_updates.flatpak_updates, "available_updates", return_value=[]), \
                 mock.patch.object(app_updates, "system_update_count", return_value=0), \
                 mock.patch.object(app_updates, "repo_versions", return_value={"reyos-reader": "2"}):
                result = app_updates.check()
            self.assertEqual(result["reyos"], [])
            self.assertTrue(result["reyosError"])

    def test_unreadable_repo_is_an_error(self):
        with mock.patch.object(app_updates, "repo_versions", return_value={}):
            with self.assertRaises(app_updates.VersionCheckError):
                app_updates.reyos_updates()
            with mock.patch.object(app_updates.flatpak_updates, "available_updates", return_value=[]), \
                 mock.patch.object(app_updates, "system_update_count", return_value=0):
                result = app_updates.check()
        self.assertEqual(result["reyos"], [])
        self.assertTrue(result["reyosError"])

    def test_repo_stream_validates_names_and_bounds(self):
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w:gz") as archive:
            for idx, name in enumerate(("reyos-reader", "--bad")):
                data = f"%NAME%\n{name}\n\n%VERSION%\n2.0-1\n".encode()
                meta = tarfile.TarInfo(f"package-{idx}/desc")
                meta.size = len(data)
                archive.addfile(meta, io.BytesIO(data))
        good = io.BytesIO()
        with tarfile.open(fileobj=good, mode="w:gz") as archive:
            data = b"%NAME%\nreyos-reader\n\n%VERSION%\n2.0-1\n"
            meta = tarfile.TarInfo("package-0/desc")
            meta.size = len(data)
            archive.addfile(meta, io.BytesIO(data))
        with mock.patch("app_updates.urllib.request.urlopen", return_value=io.BytesIO(good.getvalue())), \
             mock.patch.object(app_updates, "_repo_db_url", return_value="https://test.invalid/db"):
            self.assertEqual(app_updates.repo_versions(), {"reyos-reader": "2.0-1"})
        # An invalid name in any record rejects the whole database.
        with mock.patch("app_updates.urllib.request.urlopen", return_value=io.BytesIO(raw.getvalue())), \
             mock.patch.object(app_updates, "_repo_db_url", return_value="https://test.invalid/db"):
            self.assertEqual(app_updates.repo_versions(), {})
        with mock.patch("app_updates.urllib.request.urlopen", return_value=io.BytesIO(b"x" * 25)), \
             mock.patch.object(app_updates, "_repo_db_url", return_value="https://test.invalid/db"), \
             mock.patch.object(app_updates, "MAX_REPO_BYTES", 20):
            self.assertEqual(app_updates.repo_versions(), {})

    def test_pax_header_bomb_rejected(self):
        # A huge PAX header decompresses before tarfile counts members; the
        # stream is now capped before tarfile sees it.
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w:gz", format=tarfile.PAX_FORMAT) as archive:
            data = b"%NAME%\nreyos-reader\n\n%VERSION%\n2.0-1\n"
            meta = tarfile.TarInfo("p/desc")
            meta.size = len(data)
            meta.pax_headers = {"comment": "x" * 50_000}
            archive.addfile(meta, io.BytesIO(data))
        with mock.patch("app_updates.urllib.request.urlopen", return_value=io.BytesIO(raw.getvalue())), \
             mock.patch.object(app_updates, "_repo_db_url", return_value="https://test.invalid/db"), \
             mock.patch.object(app_updates, "MAX_TAR_BYTES", 1024):
            self.assertEqual(app_updates.repo_versions(), {})
        # PAX headers never appear in a repo-add database: rejected outright
        # (a global PAX path header could bloat every member's name).
        with mock.patch("app_updates.urllib.request.urlopen", return_value=io.BytesIO(raw.getvalue())), \
             mock.patch.object(app_updates, "_repo_db_url", return_value="https://test.invalid/db"):
            self.assertEqual(app_updates.repo_versions(), {})

    def test_corrupt_deflate_rejected(self):
        # Valid gzip header, garbage DEFLATE body: zlib.error, not a crash.
        bad = b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\x03" + b"\xff" * 64
        with mock.patch("app_updates.urllib.request.urlopen", return_value=io.BytesIO(bad)), \
             mock.patch.object(app_updates, "_repo_db_url", return_value="https://test.invalid/db"):
            self.assertEqual(app_updates.repo_versions(), {})

    def test_partial_or_interrupted_repo_rejected(self):
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w") as archive:
            for idx, name in enumerate(("reyos-reader", "reyos-term")):
                data = f"%NAME%\n{name}\n\n%VERSION%\n2.0-1\n".encode()
                meta = tarfile.TarInfo(f"package-{idx}/desc")
                meta.size = len(data)
                archive.addfile(meta, io.BytesIO(data))
        plain = bytearray(raw.getvalue())
        good = gzip.compress(bytes(plain))
        plain[1024:1036] = b"\xff" * 12   # corrupt the second header
        bad = gzip.compress(bytes(plain))
        url = mock.patch.object(app_updates, "_repo_db_url", return_value="https://test.invalid/db")
        with url, mock.patch("app_updates.urllib.request.urlopen", return_value=io.BytesIO(good)):
            self.assertEqual(len(app_updates.repo_versions()), 2)
        with url, mock.patch("app_updates.urllib.request.urlopen", return_value=io.BytesIO(bad)):
            self.assertEqual(app_updates.repo_versions(), {})
        cut = gzip.compress(raw.getvalue()[:1024])   # ends right after member 1
        with url, mock.patch("app_updates.urllib.request.urlopen", return_value=io.BytesIO(cut)):
            self.assertEqual(app_updates.repo_versions(), {})
        # Chained GNU long-name headers recurse inside tarfile.
        chain = b""
        for _ in range(1100):
            info = tarfile.TarInfo("././@LongLink")
            info.type = tarfile.GNUTYPE_LONGNAME
            info.size = 1
            chain += info.tobuf(format=tarfile.GNU_FORMAT)[:512] + b"a".ljust(512, b"\0")
        deep = gzip.compress(chain + b"\0" * 1024)
        with url, mock.patch("app_updates.urllib.request.urlopen", return_value=io.BytesIO(deep)):
            self.assertEqual(app_updates.repo_versions(), {})
        with url, mock.patch("app_updates.urllib.request.urlopen",
                             side_effect=http.client.IncompleteRead(b"x", 10)):
            self.assertEqual(app_updates.repo_versions(), {})

    def test_incomplete_record_rejects_database(self):
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w:gz", format=tarfile.USTAR_FORMAT) as archive:
            for idx, data in enumerate((b"%NAME%\nreyos-reader\n\n%VERSION%\n2.0-1\n",
                                        b"%NAME%\nreyos-term\n")):
                meta = tarfile.TarInfo(f"p{idx}/desc")
                meta.size = len(data)
                archive.addfile(meta, io.BytesIO(data))
        with mock.patch("app_updates.urllib.request.urlopen", return_value=io.BytesIO(raw.getvalue())), \
             mock.patch.object(app_updates, "_repo_db_url", return_value="https://test.invalid/db"):
            self.assertEqual(app_updates.repo_versions(), {})

    def test_negative_size_rejected(self):
        info = tarfile.TarInfo("p/desc")
        header = bytearray(info.tobuf(format=tarfile.USTAR_FORMAT))
        header[124:136] = b"-0000000001\0"
        header[148:156] = b"        "
        header[148:156] = b"%06o\0 " % sum(header)
        plain = bytes(header) + b"\0" * 1024
        with self.assertRaises(ValueError):
            list(app_updates._ustar_descs(plain))

    def test_malformed_utf8_record_rejected(self):
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w:gz", format=tarfile.USTAR_FORMAT) as archive:
            data = b"%NAME%\nreyos-\xffreader\n\n%VERSION%\n2.0-1\n"
            meta = tarfile.TarInfo("p/desc")
            meta.size = len(data)
            archive.addfile(meta, io.BytesIO(data))
        with mock.patch("app_updates.urllib.request.urlopen", return_value=io.BytesIO(raw.getvalue())), \
             mock.patch.object(app_updates, "_repo_db_url", return_value="https://test.invalid/db"):
            self.assertEqual(app_updates.repo_versions(), {})

    def test_deep_json_from_engine_falls_back(self):
        with mock.patch("package_engine.run_bounded", return_value=b"[" * 200_000):
            self.assertIsNone(engine._call("installed-names", validate=lambda p: True))

    def test_run_bounded_caps_output_and_time(self):
        with self.assertRaises(ValueError):
            engine.run_bounded(["yes"], b"", 4096, 5)
        with self.assertRaises(subprocess.TimeoutExpired):
            engine.run_bounded(["sleep", "30"], b"", 4096, 0.5)
        with self.assertRaises(subprocess.CalledProcessError):
            engine.run_bounded(["sh", "-c", "echo partial; exit 1"], b"", 4096, 5)
        self.assertEqual(engine.run_bounded(["cat"], b"in", 4096, 5), b"in")

    @unittest.skipUnless(os.environ.get("REYOS_TEST_PACKAGE_ENGINE"), "compiled executable needed")
    def test_real_cli_rejects_non_utf8_arguments(self):
        exe = os.environ["REYOS_TEST_PACKAGE_ENGINE"]
        result = subprocess.run([exe.encode(), b"search", b"\xff"], capture_output=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(b"panicked", result.stderr)

    @unittest.skipUnless(os.environ.get("REYOS_TEST_PACKAGE_ENGINE"), "compiled executable needed")
    def test_real_cli_does_not_accept_transaction_verbs(self):
        exe = os.environ["REYOS_TEST_PACKAGE_ENGINE"]
        version = subprocess.check_output([exe, "--version"], text=True, timeout=5)
        self.assertIn("reyos-package-manager 0.1.0", version)
        for verb in ("install", "upgrade", "remove", "sync"):
            result = subprocess.run([exe, verb], capture_output=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
