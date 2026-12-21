"""ReyOS Welcome setup steps: Looks, Drivers, Backup and the install plan.

Runs with `python3 -m unittest tests.test_welcome_setup` (needs PySide6, as
the app does). Nothing here runs pacman, sudo or a real driver probe.
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
WELCOME = ROOT / "reyos-packages/reyos-welcome/files/usr/share/reyos/welcome/main.py"
CC_MAIN = ROOT / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center/main.py"


def load_welcome():
    spec = importlib.util.spec_from_file_location("welcome_main", WELCOME)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


W = load_welcome()

_so_spec = importlib.util.spec_from_file_location("steam_options", ROOT / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center/steam_options.py")
STEAM_OPTIONS = importlib.util.module_from_spec(_so_spec)
_so_spec.loader.exec_module(STEAM_OPTIONS)


def fake_steam_options(detected, installed_lib32):
    """Control Center's real vulkan_packages rule with faked detection."""
    return types.SimpleNamespace(detected_lib32_vulkan=lambda: detected,
                                 installed_nvidia_lib32=lambda: installed_lib32,
                                 vulkan_packages=STEAM_OPTIONS.vulkan_packages)


def write_look(root, look_id, name, accent, window="20,16,13"):
    d = root / look_id
    d.mkdir(parents=True)
    (d / "colors.colors").write_text(
        f"[General]\nName={name}\nColorScheme=X\n\n"
        f"[Colors:Button]\nDecorationFocus={accent}\n\n"
        f"[Colors:Window]\nBackgroundNormal={window}\n")


class LooksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.looks = Path(self.tmp.name)
        write_look(self.looks, "copper", "ReyOS Copper", "201,121,50")
        write_look(self.looks, "crimson", "ReyOS Crimson", "206,74,82")
        write_look(self.looks, "aqua", "ReyOS Aqua", "1,2,3")
        (self.looks / "Bad Name").mkdir()                      # not a valid Look id
        (self.looks / "Bad Name" / "colors.colors").write_text("[General]\nName=x\n")
        (self.looks / "shortcuts.conf").write_text("")         # a file, not a Look
        self.addCleanup(self.tmp.cleanup)

    def run_looks(self, current):
        with mock.patch.object(W, "LOOKS_DIR", self.looks), \
             mock.patch.object(W, "_current_look_id", return_value=current):
            return W.looks_info()

    def test_lists_valid_looks_copper_first(self):
        looks = self.run_looks("crimson")
        self.assertEqual([l["id"] for l in looks], ["copper", "aqua", "crimson"])
        crimson = looks[2]
        self.assertEqual(crimson["name"], "Crimson")
        self.assertEqual(crimson["accent"], "#ce4a52")
        self.assertEqual(crimson["background"], "#14100d")
        self.assertTrue(crimson["current"])
        self.assertFalse(looks[0]["current"])

    def test_current_look_rejects_unknown_or_unsafe_values(self):
        for value in ("../../etc", "nosuchlook", "", "Bad Name"):
            with mock.patch.object(W, "LOOKS_DIR", self.looks), \
                 mock.patch.object(W.subprocess, "run", return_value=types.SimpleNamespace(stdout=value + "\n")):
                self.assertEqual(W._current_look_id(), "copper", value)
        with mock.patch.object(W, "LOOKS_DIR", self.looks), \
             mock.patch.object(W.subprocess, "run", return_value=types.SimpleNamespace(stdout="crimson\n")):
            self.assertEqual(W._current_look_id(), "crimson")


class ApplyLookTest(unittest.TestCase):
    """Branding resets the color scheme to Copper; the Look must follow it,
    inside the same command sequence."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.looks = Path(self.tmp.name) / "looks"
        for i in ("copper", "crimson", "forest"):
            write_look(self.looks, i, i, "1,1,1")
        self.home = Path(self.tmp.name) / "home"
        (self.home / ".config").mkdir(parents=True)
        self.addCleanup(self.tmp.cleanup)

    def look(self, chosen, current):
        with mock.patch.object(W, "LOOKS_DIR", self.looks), \
             mock.patch.object(W, "_current_look_id", return_value=current):
            return W._look_to_apply(chosen)

    def test_picked_look_is_applied(self):
        self.assertEqual(self.look("forest", "copper"), "forest")

    def test_copper_on_copper_does_nothing(self):
        self.assertEqual(self.look("copper", "copper"), "")
        self.assertEqual(self.look("", "copper"), "")

    def test_back_to_copper_from_another_look(self):
        self.assertEqual(self.look("copper", "crimson"), "copper")

    def test_skip_keeps_existing_look(self):
        self.assertEqual(self.look("", "crimson"), "crimson")

    def test_invalid_choice_falls_back_to_current(self):
        self.assertEqual(self.look("../evil", "copper"), "")
        self.assertEqual(self.look("missing", "copper"), "")
        self.assertEqual(self.look("$(rm -rf ~)", "crimson"), "crimson")

    def command(self, look, custom=False):
        if custom:
            (self.home / ".config" / "reyos-kde-customization-requested").touch()
        with mock.patch.object(W.Path, "home", return_value=self.home):
            return W._branding_command(look)

    def test_branding_only(self):
        self.assertEqual(self.command(""), ["/usr/share/reyos/bin/reyos-apply-branding.sh"])

    def test_look_runs_after_branding_as_argument(self):
        cmd = self.command("forest")
        self.assertEqual(cmd[:2], ["/bin/bash", "-c"])
        self.assertEqual(cmd[3:], ["reyos-welcome-branding", "forest"])
        script = cmd[2]
        self.assertNotIn("forest", script)
        self.assertLess(script.index("reyos-apply-branding.sh"), script.index("--apply-look"))
        self.assertIn('--apply-look "$1"', script)

    def test_look_after_customization(self):
        script = self.command("crimson", custom=True)[2]
        self.assertLess(script.index("reyos-apply-customization.sh"), script.index("--apply-look"))

    def test_branding_and_look_run_for_real(self):
        # Run the generated script with stand-in tools: order and exit code.
        bin_dir = Path(self.tmp.name) / "bin"
        bin_dir.mkdir()
        log = Path(self.tmp.name) / "order"
        cmd = self.command("forest")
        script = cmd[2].replace("/usr/share/reyos/bin/reyos-apply-branding.sh", f"echo branding >> {log}; false") \
                       .replace(f"/usr/bin/python3 {W.CONTROL_CENTER / 'main.py'}", f"echo look >> {log}; echo")
        rc = subprocess.run(["/bin/bash", "-c", script, cmd[3], cmd[4]], capture_output=True, text=True)
        self.assertEqual(log.read_text().split(), ["branding", "look"])
        self.assertEqual(rc.returncode, 1)  # branding's warning still reported

    def test_look_failure_is_reported(self):
        log = Path(self.tmp.name) / "order2"
        cmd = self.command("forest")
        script = cmd[2].replace("/usr/share/reyos/bin/reyos-apply-branding.sh", f"echo branding >> {log}") \
                       .replace(f"/usr/bin/python3 {W.CONTROL_CENTER / 'main.py'} --apply-look \"$1\"", "false")
        rc = subprocess.run(["/bin/bash", "-c", script, cmd[3], cmd[4]], capture_output=True, text=True)
        self.assertEqual(rc.returncode, 1)


class DriverStatusTest(unittest.TestCase):
    def fake_gd(self, info, plan=("nvidia-open-dkms", "nvidia-utils", "lib32-nvidia-utils")):
        gd = types.SimpleNamespace(probe=lambda: dict(info), install_plan=lambda i: list(plan))
        return mock.patch.object(W, "_gpu_diagnostics", return_value=gd)

    NV = {"gpus": [{"vendor": "nvidia", "model": "GeForce RTX 3060"}], "needsNvidiaDriver": True,
          "hybrid": False, "nvidiaDriverState": "missing", "nvidiaDriverDetail": "Install it."}

    def test_offers_driver_when_drivers_page_would(self):
        with self.fake_gd(self.NV), mock.patch.object(W, "_firstboot_driver_pending", return_value=False):
            status = W.driver_status()
        self.assertTrue(status["offer"])
        self.assertEqual(status["gpus"], [{"vendor": "NVIDIA", "model": "GeForce RTX 3060"}])

    def test_no_second_install_while_firstboot_installs(self):
        with self.fake_gd(self.NV), mock.patch.object(W, "_firstboot_driver_pending", return_value=True):
            status = W.driver_status()
            self.assertFalse(status["offer"])
            self.assertEqual(status["state"], "auto")
            with self.assertRaises(ValueError):
                W.nvidia_install_plan()

    def test_no_offer_without_nvidia(self):
        info = {"gpus": [{"vendor": "amd", "model": "Radeon"}], "needsNvidiaDriver": False,
                "hybrid": True, "nvidiaDriverState": "none", "nvidiaDriverDetail": ""}
        with self.fake_gd(info):
            status = W.driver_status()
        self.assertFalse(status["offer"])
        self.assertEqual(status["gpus"][0]["vendor"], "AMD")

    def test_probe_failure_never_offers(self):
        with mock.patch.object(W, "_gpu_diagnostics", side_effect=ImportError("no cc")):
            status = W.driver_status()
        self.assertFalse(status["offer"])
        self.assertEqual(status["state"], "unknown")

    def test_plan_rechecked_at_install_time(self):
        info = dict(self.NV, needsNvidiaDriver=False, nvidiaDriverDetail="Already installed.")
        with self.fake_gd(info), mock.patch.object(W, "_firstboot_driver_pending", return_value=False):
            with self.assertRaisesRegex(ValueError, "Already installed"):
                W.nvidia_install_plan()

    def firstboot(self, states, done=False, error=None, installed=True):
        def run(argv, **kw):
            if error:
                raise error
            return types.SimpleNamespace(stdout=states.get((argv[1], argv[2].rsplit(".", 1)[1]), "") + "\n")
        with tempfile.TemporaryDirectory() as d:
            marker = Path(d) / "done"
            if done:
                marker.touch()
            units = Path(d) / "units"
            units.mkdir()
            if installed:
                (units / "reyos-nvidia-firstboot.timer").touch()
            with mock.patch.object(W, "NVIDIA_FIRSTBOOT_DONE", marker), \
                 mock.patch.object(W, "SYSTEMD_UNIT_DIRS", (units,)), \
                 mock.patch.object(W.subprocess, "run", side_effect=run):
                return W._firstboot_state()

    def test_firstboot_states(self):
        idle = {("is-active", "service"): "inactive", ("is-enabled", "timer"): "disabled", ("is-active", "timer"): "inactive"}
        self.assertEqual(self.firstboot(idle), "none")
        self.assertEqual(self.firstboot({**idle, ("is-enabled", "timer"): ""}), "pending")     # unit there, no answer
        self.assertEqual(self.firstboot({}, installed=False), "none")                          # not installed at all
        self.assertEqual(self.firstboot({**idle, ("is-enabled", "timer"): "enabled"}), "pending")
        self.assertEqual(self.firstboot({**idle, ("is-enabled", "timer"): "enabled-runtime"}), "pending")
        self.assertEqual(self.firstboot({**idle, ("is-active", "timer"): "active"}), "pending")  # disabled but armed
        self.assertEqual(self.firstboot({**idle, ("is-active", "service"): "activating"}), "running")
        self.assertEqual(self.firstboot({**idle, ("is-active", "service"): "weird"}), "pending")
        self.assertEqual(self.firstboot({**idle, ("is-enabled", "timer"): "enabled"}, done=True), "none")

    def test_firstboot_fails_closed(self):
        self.assertEqual(self.firstboot({}, error=subprocess.TimeoutExpired("systemctl", 5)), "pending")
        self.assertEqual(self.firstboot({}, error=OSError("no systemctl")), "pending")


class InstallPlanTest(unittest.TestCase):
    """Driver packages join the app transaction; no duplicate or second 32-bit driver."""

    def run_worker(self, groups, nvidia, plan=None, vk="lib32-vulkan-radeon", plan_error=None,
                   pending=False, installed_lib32=None, wait="none"):
        worker = W.InstallWorker(groups, "", nvidia)
        calls, messages = [], []
        worker._run = lambda cmd: calls.append(cmd) or 0
        worker.progress.connect(messages.append)
        results = []
        worker.finished_ok.connect(lambda ok, msg: results.append((ok, msg)))
        planner = mock.patch.object(W, "nvidia_install_plan",
                                    side_effect=plan_error) if plan_error else \
            mock.patch.object(W, "nvidia_install_plan", return_value=list(plan or []))
        gpu = types.SimpleNamespace(stdout=vk + "\n", returncode=0)
        pending_mock = mock.patch.object(W, "_firstboot_driver_pending",
                                         side_effect=pending if callable(pending) else (lambda: pending))
        with planner, pending_mock, mock.patch.object(W.InstallWorker, "_ensure_multilib"), \
             mock.patch.object(W.InstallWorker, "_wait_for_firstboot", return_value=wait), \
             mock.patch.object(W, "_steam_options", return_value=fake_steam_options(vk, installed_lib32)), \
             mock.patch.object(W.subprocess, "run", return_value=gpu):
            worker.run()
        return calls, results, messages

    def test_driver_only(self):
        calls, results, _ = self.run_worker([], True, ["nvidia-open-dkms", "nvidia-utils"])
        self.assertEqual(calls, [["sudo", "-n", W.REYOS_ADMIN, "install-apps", "nvidia-open-dkms", "nvidia-utils"]])
        self.assertEqual(results[0][0], "ok")
        self.assertIn("Restart", results[0][1])

    def test_driver_with_steam_single_transaction_no_dupes(self):
        plan = ["nvidia-open-dkms", "nvidia-utils", "lib32-nvidia-utils"]
        calls, results, _ = self.run_worker(["steam", "reyos-reader"], True, plan, vk="lib32-nvidia-utils")
        apps = calls[0]
        self.assertEqual(apps[:4], ["sudo", "-n", W.REYOS_ADMIN, "install-apps"])
        pkgs = apps[4:]
        self.assertEqual(len(pkgs), len(set(pkgs)))
        self.assertEqual(set(pkgs), {"steam", *plan})
        self.assertEqual(calls[1], ["sudo", "-n", W.REYOS_ADMIN, "install-reyos", "reyos-reader"])

    def test_driver_skips_steam_vulkan_guess(self):
        # Steam's own detection must not add a second NVIDIA 32-bit family.
        plan = ["nvidia-580xx-dkms", "nvidia-580xx-utils", "lib32-nvidia-580xx-utils"]
        calls, _, _ = self.run_worker(["steam"], True, plan, vk="lib32-nvidia-utils")
        self.assertNotIn("lib32-nvidia-utils", calls[0])

    def test_without_driver_steam_gets_vulkan(self):
        calls, _, _ = self.run_worker(["steam"], False)
        self.assertEqual(calls[0][4:], ["lib32-vulkan-radeon", "steam"])

    def test_plan_error_installs_apps_and_reports_driver_failure(self):
        calls, results, _ = self.run_worker(["btop"], True, plan_error=ValueError("Different NVIDIA packages"))
        self.assertEqual(calls[0][4:], ["btop"])
        status, msg = results[0]
        self.assertEqual(status, "partial")
        self.assertIn("apps were installed", msg)
        self.assertIn("Different NVIDIA packages", msg)

    def test_driver_only_rejected_is_not_success(self):
        calls, results, _ = self.run_worker([], True, plan_error=ValueError("No supported missing NVIDIA driver"))
        self.assertEqual(calls, [])
        self.assertEqual(results[0][0], "failed")

    def test_firstboot_starting_late_drops_driver(self):
        # Not pending at the first check, pending at the final one.
        answers = iter([False, True, True])
        calls, results, _ = self.run_worker(["steam"], True, ["nvidia-open-dkms", "nvidia-utils", "lib32-nvidia-utils"],
                                            vk="lib32-nvidia-utils", pending=lambda: next(answers))
        pkgs = calls[0][4:]
        self.assertFalse(any(p.startswith(("nvidia", "lib32-nvidia")) for p in pkgs), pkgs)
        self.assertIn("lib32-vulkan-nouveau", pkgs)
        self.assertEqual(results[0][0], "partial")
        self.assertIn("hasn't finished", results[0][1])

    def test_steam_on_nvidia_without_driver_uses_nouveau(self):
        calls, _, _ = self.run_worker(["steam"], False, vk="lib32-nvidia-utils")
        self.assertEqual(calls[0][4:], ["lib32-vulkan-nouveau", "steam"])

    def test_steam_matches_installed_legacy_family(self):
        calls, _, _ = self.run_worker(["steam"], False, vk="lib32-nvidia-utils",
                                      installed_lib32="lib32-nvidia-580xx-utils")
        self.assertEqual(calls[0][4:], ["lib32-nvidia-580xx-utils", "steam"])

    def test_start_install_with_only_driver_starts_worker(self):
        backend = W.Backend()
        with mock.patch.object(W, "InstallWorker") as worker:
            backend.startInstall([], True)
        worker.assert_called_once_with([], "", True)
        done = []
        backend.installFinished.connect(lambda status, msg: done.append((status, msg)))
        with mock.patch.object(W, "InstallWorker") as worker:
            backend.startInstall([], False)
        worker.assert_not_called()
        self.assertEqual(len(done), 1)


class InstallEdgeTest(InstallPlanTest):
    def test_unknown_gpu_names_software_vulkan(self):
        calls, _, _ = self.run_worker(["steam"], False, vk="")
        self.assertEqual(calls[0][4:], ["lib32-vulkan-swrast", "steam"])

    def test_waiting_timeout_installs_nothing(self):
        calls, results, _ = self.run_worker(["btop"], True, ["nvidia-open-dkms", "nvidia-utils"], wait="timeout")
        self.assertEqual(calls, [])
        self.assertEqual(results[0][0], "failed")

    def test_after_wait_driver_present_is_success(self):
        gd = types.SimpleNamespace(probe=lambda: {"expectedPackagesPresent": True, "nvidiaDriverState": "restart"})
        with mock.patch.object(W, "_gpu_diagnostics", return_value=gd):
            # Planned before the wait; after it, nothing is missing any more.
            calls, results, _ = self.run_worker([], True, plan_error=[["nvidia-open-dkms", "nvidia-utils"], ValueError("No supported missing NVIDIA driver")], wait="done")
        self.assertEqual(calls, [])
        self.assertEqual(results[0][0], "ok")
        self.assertIn("installed the NVIDIA driver automatically", results[0][1])

    def test_after_wait_packages_without_module_is_not_success(self):
        for state in ("review", "unknown"):
            gd = types.SimpleNamespace(probe=lambda: {"expectedPackagesPresent": True, "nvidiaDriverState": state})
            with mock.patch.object(W, "_gpu_diagnostics", return_value=gd):
                calls, results, _ = self.run_worker([], True, plan_error=[["nvidia-open-dkms", "nvidia-utils"], ValueError("No module for the running kernel")], wait="done")
            self.assertEqual(results[0][0], "failed", state)
            self.assertIn("No module", results[0][1])

    def test_after_wait_real_error_stays_error(self):
        gd = types.SimpleNamespace(probe=lambda: {"expectedPackagesPresent": False})
        with mock.patch.object(W, "_gpu_diagnostics", return_value=gd):
            calls, results, _ = self.run_worker([], True, plan_error=[["nvidia-open-dkms", "nvidia-utils"], ValueError("Different NVIDIA packages")], wait="done")
        self.assertEqual(results[0][0], "failed")
        self.assertIn("Different NVIDIA packages", results[0][1])


class BackupStatusTest(unittest.TestCase):
    def status(self, fstype, snapshots_json, timeshift_json):
        def run(argv, **kw):
            if argv[0] == "findmnt":
                return types.SimpleNamespace(stdout=fstype + "\n")
            return types.SimpleNamespace(stdout=snapshots_json)
        real_path = W.Path

        class FakePath(type(real_path())):
            def read_text(self, *a, **k):
                if str(self) == "/etc/timeshift/timeshift.json":
                    if timeshift_json is None:
                        raise FileNotFoundError(str(self))
                    return timeshift_json
                return real_path.read_text(self, *a, **k)
        with mock.patch.object(W.subprocess, "run", side_effect=run), mock.patch.object(W, "Path", FakePath):
            return W.backup_status()

    def test_btrfs_automatic(self):
        s = self.status("btrfs", 'noise\n{"on": true, "keep": 2}\n', '{"backup_device_uuid": "x", "btrfs_mode": "true"}')
        self.assertEqual((s["on"], s["keep"], s["btrfs"], s["timeshift"]), (True, 2, True, True))

    def test_ext4_with_hand_setup_timeshift(self):
        s = self.status("ext4", '{"on": false, "keep": 2}', '{"backup_device_uuid": "abc"}')
        self.assertEqual((s["on"], s["btrfs"], s["timeshift"], s["fstype"]), (False, False, True, "ext4"))

    def test_ext4_nothing_set_up(self):
        s = self.status("ext4", "garbage", None)
        self.assertEqual((s["on"], s["timeshift"]), (False, False))


class ControlCenterApplyLookTest(unittest.TestCase):
    """main.py --apply-look ID (used by Welcome) validates the id before any work."""

    def test_rejects_bad_ids_without_qt(self):
        src = CC_MAIN.read_text()
        self.assertIn("def apply_look_now(look_id):", src)
        self.assertIn('if len(sys.argv) == 3 and sys.argv[1] == "--apply-look":', src)
        # Extract the function's id guard and run it on its own.
        guard = 'if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", look_id or ""):'
        self.assertIn(guard, src)
        import re
        pattern = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
        for bad in ("../x", "", "-rf", "A", "x" * 40, "a/b"):
            self.assertIsNone(pattern.fullmatch(bad), bad)
        self.assertIsNotNone(pattern.fullmatch("crimson"))

    def test_looks_page_uses_shared_function(self):
        src = CC_MAIN.read_text()
        start = src.index("    def applyLook(self, look_id):")
        body = src[start:src.index("    @Slot()\n    def pickWallpaperImage", start)]
        self.assertIn("return apply_look_now(look_id)", body)
        self.assertNotIn("plasma-apply-colorscheme", body)


if __name__ == "__main__":
    unittest.main()
