"""Exercise the GUI routing without Qt, network access, sudo or pacman."""
import ast
import pathlib
import subprocess
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
MAIN = ROOT / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center/main.py"
SHELL = ROOT / "reyos-packages/reyos-control-center/files/usr/share/reyos/bin/reyos-system-menu.sh"

class AppUpdateRoute(unittest.TestCase):
    def route(self, *, rc=0, help_output="reyos-channel apps [--yes]", locked=False, missing=False):
        tree = ast.parse(MAIN.read_text())
        node = next(x for x in ast.walk(tree) if isinstance(x, ast.FunctionDef) and x.name == "_update_reyos_apps")
        emit = mock.Mock()
        run = mock.Mock(return_value=(rc, ["output"]))
        wait = mock.Mock(return_value=not locked)
        probe = mock.Mock(return_value=subprocess.CompletedProcess([], 0, help_output, ""))
        if missing:
            probe.side_effect = FileNotFoundError()
        ns = {"subprocess": mock.Mock(run=probe, SubprocessError=subprocess.SubprocessError),
              "REYOS_CHANNEL": "/usr/bin/reyos-channel", "_wait_for_pacman_lock": wait,
              "_run_kept": run, "update_errors": mock.Mock(explain=lambda *_: "update failed")}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(MAIN), "exec"), ns)
        result = ns["_update_reyos_apps"](None, emit)
        return result, run, wait

    def test_exact_no_password_app_only_route(self):
        result, run, wait = self.route()
        self.assertTrue(result[0])
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0], ["sudo", "-n", "/usr/bin/reyos-channel", "apps", "--yes"])
        wait.assert_called_once()

    def test_dependency_conflict_does_not_fall_back(self):
        result, run, _ = self.route(rc=3)
        self.assertFalse(result[0])
        self.assertIn("system update", result[1])
        run.assert_called_once()

    def test_old_channel_or_missing_or_locked_does_not_update(self):
        for kwargs in ({"help_output": ""}, {"missing": True}, {"locked": True}):
            result, run, _ = self.route(**kwargs)
            self.assertFalse(result[0])
            run.assert_not_called()

    def test_terminal_uses_exact_commands(self):
        source = SHELL.read_text()
        self.assertIn("sudo -n /usr/bin/reyos-channel apps --yes", source)
        self.assertIn("sudo -n /usr/bin/reyos-channel upgrade --yes", source)

if __name__ == "__main__":
    unittest.main()
