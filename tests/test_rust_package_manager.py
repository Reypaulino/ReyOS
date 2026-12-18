"""Native adapter and repo metadata regression tests without package writes."""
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
        return subprocess.CompletedProcess([], 0, json.dumps(data), "")

    def test_search_one_call_and_empty_success(self):
        with mock.patch("package_engine.subprocess.run", return_value=self.response(
            {"schema": 1, "packages": [{"name": "reyos-reader", "version": "1:1.0-2"}]})) as run:
            self.assertEqual(engine.search("reader"), [{"name": "reyos-reader", "version": "1:1.0-2"}])
            self.assertEqual(run.call_args.args[0], [str(engine.ENGINE), "search", "reader"])
            self.assertNotIn("shell", run.call_args.kwargs)
        with mock.patch("package_engine.subprocess.run", return_value=self.response({"schema": 1, "packages": []})):
            self.assertEqual(engine.search("unknown"), [])

    def test_invalid_or_unavailable_falls_back(self):
        for payload in ({"schema": True, "names": []}, {"schema": 1, "names": ["--force"]},
                        {"schema": 1, "names": "bad"}, {"schema": 1, "names": [] , "extra": 1}):
            with mock.patch("package_engine.subprocess.run", return_value=self.response(payload)):
                self.assertIsNone(engine.orphan_names())
        with mock.patch("package_engine.subprocess.run", side_effect=subprocess.TimeoutExpired("orphans", 8)):
            self.assertIsNone(engine.orphan_names())
        with mock.patch.dict(os.environ, {"REYOS_PACKAGE_MANAGER_LEGACY": "1"}), \
             mock.patch("package_engine.subprocess.run") as run:
            self.assertIsNone(engine.orphan_names())
            run.assert_not_called()

    def test_cache_and_flatpak_contracts(self):
        with mock.patch("package_engine.subprocess.run", return_value=self.response({"schema": 1, "bytes": 0})):
            self.assertEqual(engine.cache_bytes(), 0)
        with mock.patch("package_engine.subprocess.run", return_value=self.response({"schema": 1, "bytes": -2})):
            self.assertIsNone(engine.cache_bytes())
        rows = [{"appId": "com.reyapps.Reyva", "name": "Reyva", "version": "0.1.20", "scope": "user"}]
        with mock.patch("package_engine.subprocess.run", return_value=self.response({"schema": 1, "apps": rows})):
            self.assertEqual(flatpak_updates.installed_apps(),
                             {"com.reyapps.Reyva": {"name": "Reyva", "version": "0.1.20", "scope": "user"}})

    def test_update_plan_contract_and_legacy_fallback(self):
        remote = {"reyos-reader": "2", "reyos-base": "1:1.2-1"}
        update = {"package": "reyos-reader", "installed": "1", "version": "2"}
        with mock.patch("package_engine.subprocess.run", return_value=self.response({"schema": 1, "updates": [update]})) as run:
            self.assertEqual(app_updates.reyos_updates(remote), [dict(update, name="ReyOS Reader")])
            self.assertIn("reyos-reader\t2\n", run.call_args.kwargs["input"])
        with mock.patch("package_engine.subprocess.run", return_value=self.response(
            {"schema": 1, "updates": [dict(update, version="999")]})):
            self.assertIsNone(engine.plan_updates(remote))
        with mock.patch.object(engine, "plan_updates", return_value=None), \
             mock.patch("app_updates.subprocess.run", return_value=subprocess.CompletedProcess([], 0, "reyos-reader 1\n", "")) as run, \
             mock.patch.object(app_updates, "_newer", return_value=True):
            self.assertEqual(app_updates.reyos_updates({"reyos-reader": "2", "--bad": "3"}),
                             [dict(update, name="ReyOS Reader")])
            self.assertEqual(run.call_args.args[0], ["pacman", "-Q", "--", "reyos-reader"])

    def test_repo_stream_validates_names_and_bounds(self):
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w:gz") as archive:
            for idx, name in enumerate(("reyos-reader", "--bad")):
                data = f"%NAME%\n{name}\n\n%VERSION%\n2.0-1\n".encode()
                meta = tarfile.TarInfo(f"package-{idx}/desc")
                meta.size = len(data)
                archive.addfile(meta, io.BytesIO(data))
        with mock.patch("app_updates.urllib.request.urlopen", return_value=io.BytesIO(raw.getvalue())), \
             mock.patch.object(app_updates, "_repo_db_url", return_value="https://test.invalid/db"):
            self.assertEqual(app_updates.repo_versions(), {"reyos-reader": "2.0-1"})
        with mock.patch("app_updates.urllib.request.urlopen", return_value=io.BytesIO(b"x" * 25)), \
             mock.patch.object(app_updates, "_repo_db_url", return_value="https://test.invalid/db"), \
             mock.patch.object(app_updates, "MAX_REPO_BYTES", 20):
            self.assertEqual(app_updates.repo_versions(), {})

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
