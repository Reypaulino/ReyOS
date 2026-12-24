"""ReyOS Shortcuts' service module. The tests that change shortcuts only run
with REYOS_SHORTCUTS_SANDBOX=1, set inside a throwaway session (own HOME,
D-Bus and XDG_RUNTIME_DIR): they'd edit the real shortcuts otherwise."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    import gi  # noqa: F401
    import PySide6  # noqa: F401
except ImportError:
    raise unittest.SkipTest("needs PySide6 and python-gobject")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]
                       / "reyos-packages/reyos-shortcuts-cheatsheet/files/usr/share/reyos/shortcuts-cheatsheet"))
import shortcuts as sc
from PySide6.QtGui import QKeySequence


def key(text):
    return QKeySequence(text)[0].toCombined()


class KeyTests(unittest.TestCase):
    def test_typing_keys_need_a_modifier(self):
        for text in ("A", "Shift+A", "1", "Space", "Return", "Left", "Shift+Tab", "Del"):
            with self.assertRaises(sc.ShortcutError, msg=text):
                sc.check_key(key(text))
        with self.assertRaises(sc.ShortcutError):
            sc.check_key(0)

    def test_allowed(self):
        for text in ("Meta+A", "Ctrl+Alt+T", "F9", "Print", "Volume Up", "Alt+Left"):
            sc.check_key(key(text))


class OldListTests(unittest.TestCase):
    def test_convert(self):
        for old, new in (("Mod4 + t", "Meta+T"), ("control+shift + Return", "Ctrl+Shift+Return"), ("alt+Mod4+F12", "Meta+Alt+F12"),
                         ("Mod4+slash", "Meta+/"), ("Print", "Print"), ("Mod4 + plus", "Meta++"),
                         ("Mod4+XF86Foo", ""), ("m:0x40 + c:28", ""), ("Hyper+a", ""), ("", ""), ("Mod4+", "")):
            self.assertEqual(sc.convert_old_keys(old), new, old)
            if new:
                self.assertEqual(sc.key_text(key(new)), new)

    def test_forget_keeps_the_rest(self):
        other = [{"keys": "Mod4+a", "command": "a"}, "odd", {"keys": "Mod4+b", "command": "b", "extra": 1}, {"keys": "Mod4+a", "command": "a"}]
        with tempfile.TemporaryDirectory() as tmp, patch.object(sc, "OLD_LIST", Path(tmp) / "list.json"), \
                patch.object(sc, "XBINDKEYSRC", Path(tmp) / "rc"), patch.object(sc.subprocess, "run") as run:
            sc.OLD_LIST.write_text(sc.json.dumps(other))
            self.assertEqual([e["action"] for e in sc.old_shortcuts()], ["a", "b", "a"])
            sc.forget_old("Mod4+z", "z")
            sc.forget_old("Mod4+a", "a")
            self.assertEqual(sc.json.loads(sc.OLD_LIST.read_text()), other[1:])
            sc.OLD_LIST.write_text("broken")
            sc.forget_old("Mod4+a", "a")
            self.assertEqual(sc.OLD_LIST.read_text(), "broken")
            # xbindkeys' config: changed only while it's exactly the generated one.
            two = [{"keys": "Mod4+a", "command": "a"}, {"keys": "Mod4+b", "command": "b"}]
            for rc, after in ((sc._xbindkeys_config(two), '"b"\n    Mod4+b\n'), ("# mine", "# mine")):
                run.reset_mock()
                sc.OLD_LIST.write_text(sc.json.dumps(two))
                sc.XBINDKEYSRC.write_text(rc)
                sc.forget_old("Mod4+a", "a")
                self.assertEqual(sc.XBINDKEYSRC.read_text(), after)
                self.assertEqual(run.called, rc != after)
            sc.OLD_LIST.write_text(sc.json.dumps(two))
            sc.XBINDKEYSRC.unlink()
            sc.XBINDKEYSRC.mkdir()  # unreadable: say so, keep the entry
            with self.assertRaises(sc.ShortcutError):
                sc.forget_old("Mod4+a", "a")
            self.assertEqual(sc.json.loads(sc.OLD_LIST.read_text()), two)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["list.json", "list.lock", "rc"])


@unittest.skipUnless(os.environ.get("REYOS_SHORTCUTS_SANDBOX") == "1", "only in a throwaway session")
class ServiceTests(unittest.TestCase):
    def keys(self, component, action):
        return {sc.key_text(k) for k in sc._find(component, action)["keys"]}

    def command(self, name):
        return next((e for e in sc.actions() if e["custom"] and e["action"] == name), None)

    def run_action(self, entry):
        path = sc._call("getComponent", "(s)", (entry["component"],))
        sc._call("invokeShortcut", "(s)", (entry["id"],), path, "org.kde.kglobalaccel.Component")

    def test_system_action_add_remove_restore(self):
        close = ("kwin", "Window Close")
        before = self.keys(*close)
        self.assertTrue(before)
        sc.add_key(*close, key("Meta+Ctrl+F9"))
        self.assertEqual(self.keys(*close), before | {"Meta+Ctrl+F9"})
        for k in sc._find(*close)["keys"]:
            sc.remove_key(*close, k)
        self.assertEqual(self.keys(*close), set())
        sc.restore_default(*close)
        self.assertEqual(self.keys(*close), before)

    def test_conflict_needs_replace(self):
        with self.assertRaises(sc.Conflict) as caught:
            sc.add_key("kwin", "Window Maximize", key("Meta+E"))
        self.assertIn("Dolphin", str(caught.exception))
        with self.assertRaises(sc.Conflict):  # not the owner the user agreed to replace
            sc.add_key("kwin", "Window Maximize", key("Meta+E"), replace=sc.json.dumps([key("Meta+E"), [["net.local.x.desktop", "_launch"]]]))
        sc.add_key("kwin", "Window Maximize", key("Meta+E"), replace=caught.exception.owners)
        self.assertNotIn("Meta+E", self.keys("org.kde.dolphin.desktop", "_launch"))
        with self.assertRaises(sc.ShortcutError):
            sc.restore_default("org.kde.dolphin.desktop", "_launch")
        sc.restore_default("kwin", "Window Maximize")
        sc.restore_default("org.kde.dolphin.desktop", "_launch")
        self.assertIn("Meta+E", self.keys("org.kde.dolphin.desktop", "_launch"))

    def test_command_runs_exactly_and_is_deleted(self):
        out = Path.home() / "out put.txt"
        command = f"""printf '%s|%s|%s' "a  b" 'c\\d' "$HOME" > "{out}" """
        sc.add_command("Notes – 100%; $x \\n", command, key("Meta+Ctrl+Y"))
        entry = self.command("Notes – 100%; $x \\n")
        self.assertEqual(entry["command"], command.strip())
        self.assertEqual(self.keys(entry["component"], "_launch"), {"Meta+Ctrl+Y"})
        self.run_action(entry)
        for _ in range(60):
            if out.exists() and out.read_text():
                break
            time.sleep(0.05)
        self.assertEqual(out.read_text(), f"a  b|c\\d|{Path.home()}")
        sc.remove_command(entry["component"])
        self.assertIsNone(self.command("Notes – 100%; $x \\n"))
        self.assertEqual(list(sc.COMMAND_DIRS[0].glob("net.local.*")), [])

    def test_bad_commands_change_nothing(self):
        for name, command in (("", "ls"), ("x", ""), ("x", "no-such-program-here"), ("x", "echo 'a"), ("x\nExec=y", "ls")):
            with self.assertRaises(sc.ShortcutError):
                sc.add_command(name, command, key("Meta+Ctrl+U"))
        with self.assertRaises(sc.Conflict):
            sc.add_command("x", "ls", key("Meta+E"))
        self.assertIn("Meta+E", self.keys("org.kde.dolphin.desktop", "_launch"))
        self.assertFalse(any(e["custom"] for e in sc.actions()))

    def test_failed_check_gives_keys_back(self):
        real, failed = sc._call, []

        def flaky(method, signature=None, args=None, **kwargs):
            if method == "shortcutKeys" and args[0][:2] == ["kwin", "Window Maximize"] and not failed:
                failed.append(1)
                raise sc.ShortcutError("timeout")
            return real(method, signature, args, **kwargs)

        before = self.keys("kwin", "Window Maximize")
        with self.assertRaises(sc.Conflict) as caught:
            sc.add_key("kwin", "Window Maximize", key("Meta+E"))
        with patch.object(sc, "_call", flaky), self.assertRaises(sc.ShortcutError):
            sc.add_key("kwin", "Window Maximize", key("Meta+E"), replace=caught.exception.owners)
        self.assertTrue(failed)
        self.assertEqual(self.keys("kwin", "Window Maximize"), before)
        self.assertIn("Meta+E", self.keys("org.kde.dolphin.desktop", "_launch"))

    def test_failed_delete_keeps_shortcut(self):
        sc.add_command("Stay", "true", key("Meta+Ctrl+I"))
        component = self.command("Stay")["component"]
        with patch.object(Path, "unlink", side_effect=PermissionError("read-only")), self.assertRaises(sc.ShortcutError):
            sc.remove_command(component)
        self.assertEqual(self.keys(component, "_launch"), {"Meta+Ctrl+I"})
        sc.remove_command(component)
        self.assertIsNone(self.command("Stay"))

    def test_app(self):
        app = next(a["id"] for a in sc.apps() if a["id"] == "org.kde.kate.desktop" or "kwrite" in a["id"] or "htop" in a["id"] or "vim" in a["id"])
        sc.add_app(app, key("Meta+Ctrl+J"))
        self.assertEqual(self.keys(app, "_launch"), {"Meta+Ctrl+J"})
        sc.remove_key(app, "_launch", key("Meta+Ctrl+J"))
        self.assertEqual(self.keys(app, "_launch"), set())

    def test_only_commands_can_be_deleted(self):
        for component in ("org.kde.dolphin.desktop", "../x", "net.local.../../x"):
            with self.assertRaises(sc.ShortcutError):
                sc.remove_command(component)


if __name__ == "__main__":
    unittest.main()
