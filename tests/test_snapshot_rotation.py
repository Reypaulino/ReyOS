"""Mocked pre-transaction safety tests; never mount or delete a real disk."""
import contextlib
import importlib.machinery
import importlib.util
import io
import pathlib
import subprocess
import tempfile
import types
import unittest
from unittest import mock

PATH = pathlib.Path(__file__).resolve().parents[1] / "reyos-packages/reyos-base/files/usr/share/reyos/bin/reyos-snapshots"
loader = importlib.machinery.SourceFileLoader("rotation_snapshots", str(PATH))
s = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(s)

A, B, C, MANUAL = ("2026-12-20_10-00-00", "2026-12-21_10-00-00",
                   "2026-12-22_10-00-00", "2026-12-19_10-00-00")


class Rotation(unittest.TestCase):
    def scenario(self, *, success=True, verified=(A, B, C), space=True, timeout=False, create_manual=False):
        rows = {A: s.COMMENT, B: s.COMMENT, MANUAL: s.MANUAL}
        events = []
        class Top:
            mounted = True
            folder = "timeshift-btrfs"
            system = "@"
            def __init__(self, uuid): pass
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def snapshots(self): return sorted(rows.items())
        def run(cmd, **kwargs):
            self.assertEqual(cmd[:2], ["timeshift", "--create"])
            events.append("create")
            if timeout:
                raise subprocess.TimeoutExpired(cmd, 1)
            if success:
                rows[C] = s.MANUAL if create_manual else s.COMMENT
            return types.SimpleNamespace(returncode=0 if success else 1, stdout="", stderr="")
        def delete(name):
            events.append(("delete", name))
            del rows[name]
            return True
        def copy(name):
            events.append(("copy", name))
        with tempfile.TemporaryDirectory() as t, contextlib.ExitStack() as stack:
            overrides = {
                "config": lambda: {"backup_device_uuid":"fake", "btrfs_mode":"true"},
                "booted_from_snapshot": lambda: False, "TopLevel": Top, "TOP": pathlib.Path(t),
                "run": run, "delete_snapshot": delete, "copy_kernel": copy,
                "disk_ok": lambda: (space, 1024, 8192, .9),
                "has_own_kernel": lambda top, name: name in verified,
                "sync_boot_entries": lambda existing: events.append(("sync", set(existing))),
            }
            for name, value in overrides.items():
                stack.enter_context(mock.patch.object(s, name, value))
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(s.pre_update(), 0)
        self.assertIn(MANUAL, rows)
        return rows, events, output.getvalue()

    def test_success_rotates_after_kernel_copy(self):
        rows, events, _ = self.scenario()
        self.assertEqual(set(rows), {B, C, MANUAL})
        self.assertLess(events.index(("copy", C)), events.index(("delete", A)))
        self.assertEqual(events[-1], ("sync", set(rows)))

    def test_failure_and_timeout_keep_both(self):
        for kwargs in ({"success": False}, {"timeout": True}):
            rows, events, log = self.scenario(**kwargs)
            self.assertEqual(set(rows), {A, B, MANUAL})
            self.assertTrue("WARNING" in log)
            self.assertFalse(any(isinstance(x, tuple) and x[0] == "delete" for x in events))

    def test_missing_kernel_never_rotates(self):
        rows, events, log = self.scenario(verified=(A, B))
        self.assertEqual(set(rows), {A, B, C, MANUAL})
        self.assertIn("keeping prior recovery points", log)

    def test_keeps_verified_old_over_newer_incomplete(self):
        rows, _, _ = self.scenario(verified=(A, C))
        self.assertEqual(set(rows), {A, C, MANUAL})

    def test_low_space_keeps_latest(self):
        rows, events, log = self.scenario(space=False)
        self.assertEqual(set(rows), {B, MANUAL})
        self.assertNotIn("create", events)
        self.assertIn("without a new snapshot", log)

    def test_low_space_protects_older_bootable_too(self):
        rows, events, _ = self.scenario(space=False, verified=(A,))
        self.assertEqual(set(rows), {A, B, MANUAL})
        self.assertNotIn("create", events)

    def test_manual_snapshot_not_mistaken_for_automatic(self):
        rows, events, _ = self.scenario(create_manual=True)
        self.assertEqual(set(rows), {A, B, C, MANUAL})
        self.assertNotIn(("copy", C), events)


if __name__ == "__main__":
    unittest.main()
