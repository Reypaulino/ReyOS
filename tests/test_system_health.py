"""System Health bridge, driver inventory, privacy and memory growth fixtures."""
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center"))
import gpu_diagnostics as gpu
import system_health as health


def good_memory(timestamp=10, rss=200, pss=100, start=123):
    return {"schema": 1, "timestamp": timestamp, "memTotalKiB": 1000,
            "memAvailableKiB": 700, "memUsedKiB": 300,
            "processes": [{"pid": 10, "name": "private-app", "startTicks": start,
                           "rssKiB": rss, "pssKiB": pss}]}


def good_result(memory=None):
    return SimpleNamespace(returncode=0, stdout=json.dumps({"schema": 1,
        "memory": memory, "checks": [{"id": key, "state": "ok", "detail": "checked"}
                                     for key in health.CHECKS]}))


class HealthTests(unittest.TestCase):
    def test_good_and_unavailable_reports(self):
        report = health.collect(run=lambda: good_result(good_memory()), gpu_probe=lambda: gpu.classify([]))
        self.assertEqual(len(report["checks"]), 6)
        self.assertEqual(report["memory"]["memAvailableKiB"], 700)
        self.assertEqual(report["checks"][-1]["state"], "unknown")
        report = health.collect(run=lambda: SimpleNamespace(returncode=1, stdout=""), gpu_probe=lambda: gpu.classify([]))
        self.assertIsNone(report["memory"])
        self.assertTrue(all(r["state"] == "unknown" for r in report["checks"]))

    def test_invalid_memory_and_duplicate_check(self):
        mem = good_memory()
        mem["memAvailableKiB"] = 2000
        self.assertIsNone(health.validate(good_result(mem))["memory"])
        data = json.loads(good_result().stdout)
        data["checks"][0] = data["checks"][1]
        with self.assertRaises(ValueError):
            health.validate(SimpleNamespace(returncode=0, stdout=json.dumps(data)))

    def test_same_pid_start_and_pss_preferred(self):
        previous = good_memory()
        current = good_memory(timestamp=30, rss=500, pss=180)
        self.assertEqual(health.compare_memory(previous, current)[0]["deltaKiB"], 80)
        self.assertEqual(health.compare_memory(previous, current)[0]["metric"], "PSS")
        current["processes"][0]["startTicks"] = 999
        self.assertEqual(health.compare_memory(previous, current), [])
        self.assertEqual(health.compare_memory(previous, previous), [])
        self.assertEqual(health.compare_memory(previous, good_memory(timestamp=9999)), [])

    def test_whole_scan_shares_one_deadline(self):
        now = [0.0]
        clock = lambda: now[0]
        calls = []
        def slow_run(argv, **kwargs):
            calls.append((argv[0], kwargs.get("timeout")))
            now[0] += kwargs["timeout"]  # every command uses all the time it was given
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        with patch.object(health.subprocess, "run", side_effect=slow_run), \
                patch.object(health.gpu_diagnostics, "NATIVE", SimpleNamespace(is_file=lambda: True)):
            report = health.collect(clock=clock)
        self.assertLessEqual(now[0], health.SCAN_BUDGET, calls)
        self.assertEqual(report["checks"][-1]["state"], "unknown")

    def test_share_text_is_allowlisted(self):
        mem = dict(good_memory(), futureSecret="x")
        text = health.share_text({"checks": [], "graphics": [], "memory": mem})
        self.assertNotIn("futureSecret", text)
        self.assertNotIn("processes", text)

    def test_rss_fallback_and_private_report(self):
        report = health.collect(good_memory(), run=lambda: good_result(good_memory(timestamp=30, rss=350, pss=None)),
                                gpu_probe=lambda: gpu.classify([]))
        self.assertEqual(report["growth"][0]["metric"], "RSS")
        exported = health.share_text(report)
        self.assertNotIn("private-app", exported)
        self.assertNotIn("startTicks", exported)
        self.assertNotIn("growth", exported)
        self.assertNotIn("processes", exported)

    def test_live_native_report_when_available(self):
        native = os.environ.get("REYOS_TEST_SYSTEM_SERVICES")
        if not native:
            self.skipTest("native binary not available")
        result = subprocess.run([native, "health"], capture_output=True, text=True, timeout=24)
        report = health.validate(result)
        self.assertEqual(len(report["checks"]), 5)
        self.assertTrue(all(r["state"] in health.STATES for r in report["checks"]))
        self.assertIsNotNone(report["memory"])


class DriverTests(unittest.TestCase):
    NVIDIA = {"slot": "0000:01:00.0", "vendor": "nvidia", "vendorId": "10de",
              "deviceId": "134d", "driver": "nouveau",
              "nvidiaLegacySupported": True, "nvidiaOpenSupported": False}
    INTEL = {"slot": "0000:00:02.0", "vendor": "intel", "vendorId": "8086",
             "deviceId": "591b", "driver": "i915",
             "nvidiaLegacySupported": False, "nvidiaOpenSupported": False}
    LISTING = ("0000:00:02.0 VGA compatible controller [0300]: Intel GPU [8086:591b]\n"
               "\tKernel driver in use: i915\n"
               "0000:01:00.0 Display controller [0380]: NVIDIA GeForce 940MX [10de:134d]\n"
               "\tKernel driver in use: nouveau\n")

    def fixture(self, rows, listing=None, packages=()):
        def query(args):
            if args[-1] == "gpu-inventory":
                return SimpleNamespace(returncode=0, stdout=json.dumps({"schema": 1, "gpus": rows}))
            if args[0].endswith("lspci"):
                return listing
            if args == ["pacman", "-Qq"]:
                return SimpleNamespace(returncode=0, stdout="\n".join(packages))
            return None
        return query

    def test_940mx_detected_when_lspci_missing(self):
        result = gpu.probe(self.fixture([self.INTEL, self.NVIDIA]), native_available=True)
        self.assertTrue(result["needsNvidiaDriver"])
        self.assertTrue(result["nvidiaLegacy"])
        self.assertTrue(result["hybrid"])
        self.assertEqual(result["nvidiaDriverState"], "missing")

    def test_display_controller_and_friendly_name(self):
        listing = SimpleNamespace(returncode=0, stdout=self.LISTING)
        result = gpu.probe(self.fixture([self.INTEL, self.NVIDIA], listing), native_available=True)
        self.assertIn("GeForce 940MX", result["gpus"][1]["model"])
        fallback = gpu.probe(self.fixture([], listing), native_available=False)
        self.assertTrue(fallback["needsNvidiaDriver"])

    def test_incomplete_or_inconsistent_never_offers_install(self):
        bad = dict(self.NVIDIA, nvidiaOpenSupported=True)
        for query in (self.fixture([bad]), self.fixture([self.NVIDIA, self.NVIDIA]), lambda _: None):
            info = gpu.probe(query, native_available=True)
            self.assertEqual(info["nvidiaDriverState"], "unknown")
            self.assertFalse(info["needsNvidiaDriver"])
        info = gpu.probe(lambda _: None, native_available=False)
        self.assertEqual(info["nvidiaDriverState"], "unknown")

    def test_expected_package_presence_not_just_transaction_success(self):
        info = gpu.probe(self.fixture([dict(self.NVIDIA, driver="nvidia")], packages=gpu.LEGACY), native_available=True)
        self.assertTrue(info["expectedPackagesPresent"])
        self.assertEqual(info["nvidiaDriverState"], "active")
        info = gpu.probe(self.fixture([self.NVIDIA], packages=(gpu.LEGACY[0],)), native_available=True)
        self.assertFalse(info["expectedPackagesPresent"])
        self.assertEqual(info["nvidiaDriverState"], "partial")


    def test_install_plan_effective_repos_and_headers(self):
        info = gpu.probe(self.fixture([self.INTEL, self.NVIDIA]), native_available=True)
        def query(args):
            return SimpleNamespace(returncode=0, stdout="core\nmultilib\n" if args[-1] == "--repo-list" else "linux\nlinux-lts\n")
        self.assertEqual(gpu.install_plan(info, query), [*gpu.LEGACY, "lib32-nvidia-580xx-utils", "nvidia-prime", "linux-headers", "linux-lts-headers"])
        with self.assertRaises(ValueError):
            gpu.install_plan(info, lambda _: None)

    def test_install_plan_refuses_unsupported_running_kernel(self):
        info = gpu.probe(self.fixture([self.INTEL, self.NVIDIA]), native_available=True)
        def query_for(owner):
            def query(args):
                if args[-1] == "--repo-list":
                    return SimpleNamespace(returncode=0, stdout="core\nmultilib\n")
                if args[1] == "-Qqo":
                    return owner
                return SimpleNamespace(returncode=0, stdout="linux-zen\nlinux-lts\n")
            return query
        zen = SimpleNamespace(returncode=0, stdout="linux-zen\n")
        with self.assertRaises(ValueError):
            gpu.install_plan(info, query_for(zen), release="7.3.8-zen1-1-zen")
        unknown = SimpleNamespace(returncode=1, stdout="")
        with self.assertRaises(ValueError):
            gpu.install_plan(info, query_for(unknown), release="7.3.8-custom")
        lts = SimpleNamespace(returncode=0, stdout="linux-lts\n")
        self.assertIn("linux-lts-headers", gpu.install_plan(info, query_for(lts), release="6.18.67-1-lts"))

    def test_running_kernel_after_update_awaiting_restart(self):
        gone = lambda args: SimpleNamespace(returncode=1, stdout="")
        with patch.object(gpu.Path, "exists", return_value=False):
            self.assertEqual(gpu.running_kernel_package(gone, "7.3.7-arch1-1"), "linux")
            self.assertEqual(gpu.running_kernel_package(gone, "6.18.66-1-lts"), "linux-lts")
            self.assertIsNone(gpu.running_kernel_package(gone, "7.3.7-zen1-1-zen"))
        with patch.object(gpu.Path, "exists", return_value=True):
            self.assertIsNone(gpu.running_kernel_package(gone, "7.3.7-arch1-1"), "module folder there but no owner: unknown")
        self.assertIsNone(gpu.running_kernel_package(gone, "../../etc"))
        self.assertIsNone(gpu.running_kernel_package(gone, ".."))
        self.assertIsNone(gpu.running_kernel_package(gone, "."))

    def test_wrong_lib32_family_not_offered(self):
        info = gpu.probe(self.fixture([self.NVIDIA], packages=("lib32-nvidia-utils",)), native_available=True)
        self.assertFalse(info["needsNvidiaDriver"])
        self.assertEqual(info["nvidiaDriverState"], "review")
        info = gpu.probe(self.fixture([self.NVIDIA], packages=(*gpu.LEGACY, "lib32-nvidia-580xx-utils")), native_available=True)
        self.assertTrue(info["expectedPackagesPresent"])


class AdminTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = ROOT / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/bin/reyos-admin"
        loader = importlib.machinery.SourceFileLoader("health_test_admin", str(path))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        cls.admin = importlib.util.module_from_spec(spec)
        loader.exec_module(cls.admin)

    def test_conflicting_driver_refused_without_remove_or_install(self):
        with patch.object(self.admin, "run") as run, patch.object(self.admin, "install_with_updates") as install, patch.object(self.admin.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout="nvidia-utils\n")) as query:
            with self.assertRaises(self.admin.Refused):
                self.admin.install_apps(list(gpu.LEGACY))
            query.assert_called_once()
            run.assert_not_called()
            install.assert_not_called()

    def test_steam_lib32_next_to_prebuilt_or_dkms_drivers(self):
        for installed, request in (("nvidia-open\nnvidia-utils\n", ["lib32-nvidia-utils", "steam"]),
                                   ("nvidia-open-dkms\nnvidia-utils\n", ["lib32-nvidia-utils", "steam"]),
                                   ("nvidia\nnvidia-utils\n", ["lib32-nvidia-utils", "steam"]),
                                   ("nvidia-580xx-dkms\nnvidia-580xx-utils\n", ["lib32-nvidia-580xx-utils", "steam"])):
            with patch.object(self.admin, "install_with_updates", return_value=0) as install, \
                    patch.object(self.admin.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout=installed)):
                self.assertEqual(self.admin.install_apps(request), 0, installed)
                install.assert_called_once_with(request)

    def test_userspace_of_other_family_refused(self):
        with patch.object(self.admin, "install_with_updates") as install, \
                patch.object(self.admin.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout="nvidia-580xx-utils\n")):
            with self.assertRaises(self.admin.Refused):
                self.admin.install_apps(["lib32-nvidia-utils", "steam"])
            install.assert_not_called()

    def test_userspace_next_to_older_or_beta_family_refused(self):
        for installed in ("nvidia-470xx-dkms\n", "nvidia-390xx-dkms\n", "nvidia-beta-dkms\n", "nvidia-open-beta-dkms\n"):
            for request in (["lib32-nvidia-utils", "steam"], ["lib32-nvidia-580xx-utils", "steam"]):
                with patch.object(self.admin, "install_with_updates") as install, \
                        patch.object(self.admin.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout=installed)):
                    with self.assertRaises(self.admin.Refused, msg=installed + str(request)):
                        self.admin.install_apps(request)
                    install.assert_not_called()
        with patch.object(self.admin, "install_with_updates") as install, \
                patch.object(self.admin.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout="nvidia-open\n")):
            with self.assertRaises(self.admin.Refused):
                self.admin.install_apps(["lib32-nvidia-580xx-utils", "steam"])

    def test_kernel_module_family_refused_next_to_prebuilt(self):
        with patch.object(self.admin, "install_with_updates") as install, \
                patch.object(self.admin.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout="nvidia-open\nnvidia-utils\n")):
            with self.assertRaises(self.admin.Refused):
                self.admin.install_apps(list(gpu.OPEN))
            install.assert_not_called()

    def test_same_family_one_full_transaction_and_scoped_headers(self):
        args = [*gpu.LEGACY, "linux-headers", "linux-lts-headers"]
        with patch.object(self.admin, "run") as run, patch.object(self.admin, "install_with_updates", return_value=0) as install, patch.object(self.admin.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout="")):
            self.assertEqual(self.admin.install_apps(args), 0)
            install.assert_called_once_with(args)
            run.assert_not_called()
            with self.assertRaises(self.admin.Refused):
                self.admin.install_apps(["linux-headers"])
            with self.assertRaises(self.admin.Refused):
                self.admin.install_apps([*gpu.LEGACY, *gpu.OPEN])



if __name__ == "__main__":
    unittest.main()
