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
    """Branding resets the color scheme to Copper; the Look must follow it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.looks = Path(self.tmp.name)
        for i in ("copper", "crimson", "forest"):
            write_look(self.looks, i, i, "1,1,1")
        self.addCleanup(self.tmp.cleanup)

    def applied(self, chosen, current):
        backend = W.Backend()
        backend.chooseLook(chosen)
        with mock.patch.object(W, "LOOKS_DIR", self.looks), \
             mock.patch.object(W, "_current_look_id", return_value=current), \
             mock.patch.object(W.subprocess, "Popen") as popen, \
             mock.patch.object(W.Path, "home", return_value=Path(self.tmp.name)):
            backend.applyChosenLook()
        if not popen.called:
            return None
        argv = popen.call_args.args[0]
        self.assertEqual(argv[:3], ["/usr/bin/python3", str(W.CONTROL_CENTER / "main.py"), "--apply-look"])
        return argv[3]

    def test_picked_look_is_applied(self):
        self.assertEqual(self.applied("forest", "copper"), "forest")

    def test_copper_on_copper_does_nothing(self):
        self.assertIsNone(self.applied("copper", "copper"))
        self.assertIsNone(self.applied("", "copper"))

    def test_back_to_copper_from_another_look(self):
        self.assertEqual(self.applied("copper", "crimson"), "copper")

    def test_skip_keeps_existing_look(self):
        self.assertEqual(self.applied("", "crimson"), "crimson")

    def test_invalid_choice_is_ignored(self):
        self.assertIsNone(self.applied("../evil", "copper"))
        self.assertIsNone(self.applied("missing", "copper"))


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

    def firstboot(self, states, done=False, error=None):
        def run(argv, **kw):
            if error:
                raise error
            return types.SimpleNamespace(stdout=states.get((argv[1], argv[2].rsplit(".", 1)[1]), "") + "\n")
        with tempfile.TemporaryDirectory() as d:
            marker = Path(d) / "done"
            if done:
                marker.touch()
            with mock.patch.object(W, "NVIDIA_FIRSTBOOT_DONE", marker), \
                 mock.patch.object(W.subprocess, "run", side_effect=run):
                return W._firstboot_state()

    def test_firstboot_states(self):
        idle = {("is-active", "service"): "inactive", ("is-enabled", "timer"): "disabled", ("is-active", "timer"): "inactive"}
        self.assertEqual(self.firstboot(idle), "none")
        self.assertEqual(self.firstboot({**idle, ("is-enabled", "timer"): ""}), "none")        # unit not installed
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
                   pending=False, installed_lib32=None):
        worker = W.InstallWorker(groups, "", nvidia)
        calls, messages = [], []
        worker._run = lambda cmd: calls.append(cmd) or 0
        worker.progress.connect(messages.append)
        results = []
        worker.finished_ok.connect(lambda ok, msg: results.append((ok, msg)))
        planner = mock.patch.object(W, "nvidia_install_plan",
                                    side_effect=plan_error) if plan_error else \
            mock.patch.object(W, "nvidia_install_plan", return_value=list(plan or []))
        gpu = types.SimpleNamespace(stdout=vk + "\n")
        pending_mock = mock.patch.object(W, "_firstboot_driver_pending",
                                         side_effect=pending if callable(pending) else (lambda: pending))
        with planner, pending_mock, mock.patch.object(W.InstallWorker, "_ensure_multilib"), \
             mock.patch.object(W.InstallWorker, "_wait_for_firstboot", return_value=False), \
             mock.patch.object(W, "_installed_nvidia_lib32", return_value=installed_lib32), \
             mock.patch.object(W.subprocess, "run", return_value=gpu):
            worker.run()
        return calls, results, messages

    def test_driver_only(self):
        calls, results, _ = self.run_worker([], True, ["nvidia-open-dkms", "nvidia-utils"])
        self.assertEqual(calls, [["sudo", "-n", W.REYOS_ADMIN, "install-apps", "nvidia-open-dkms", "nvidia-utils"]])
        self.assertTrue(results[0][0])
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
        ok, msg = results[0]
        self.assertFalse(ok)
        self.assertIn("apps were installed", msg)
        self.assertIn("Different NVIDIA packages", msg)

    def test_driver_only_rejected_is_not_success(self):
        calls, results, _ = self.run_worker([], True, plan_error=ValueError("No supported missing NVIDIA driver"))
        self.assertEqual(calls, [])
        self.assertFalse(results[0][0])

    def test_firstboot_starting_late_drops_driver(self):
        # Not pending at the first check, pending at the final one.
        answers = iter([False, True, True])
        calls, results, _ = self.run_worker(["steam"], True, ["nvidia-open-dkms", "nvidia-utils", "lib32-nvidia-utils"],
                                            vk="lib32-nvidia-utils", pending=lambda: next(answers))
        pkgs = calls[0][4:]
        self.assertFalse(any(p.startswith(("nvidia", "lib32-nvidia")) for p in pkgs), pkgs)
        self.assertIn("lib32-vulkan-nouveau", pkgs)
        self.assertTrue(results[0][0])
        self.assertIn("background", results[0][1])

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
        backend.installFinished.connect(lambda ok, msg: done.append(msg))
        with mock.patch.object(W, "InstallWorker") as worker:
            backend.startInstall([], False)
        worker.assert_not_called()
        self.assertEqual(len(done), 1)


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
