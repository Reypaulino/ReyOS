"""ReyOS Games with a controller: the reader (through pipes standing in for
/dev/input) and the real window, offscreen, in a throwaway home.

Needs PySide6 and Kirigami (any ReyOS install); skipped elsewhere.
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

CC = Path(__file__).resolve().parents[1] / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center"
KIRIGAMI = Path("/usr/lib/qt6/qml/org/kde/kirigami")
KEY, ABS = 1, 3


def fake_pads(emulation, infos):
    """emulation._open_pad for made-up pads; returns path -> write end."""
    ends = {}

    def open_pad(path):
        if path not in infos:
            raise OSError("no such pad")
        read, write = os.pipe2(os.O_NONBLOCK)
        if path in ends:
            os.close(ends[path])
        ends[path] = write
        return read, dict(infos[path])
    emulation._open_pad = open_pad
    emulation._absinfo = lambda _fd, _code: (0, -100, 100)
    return ends


def pad(path, name="Xbox Wireless Controller", brand="xbox", vendor=0x45E, product=1):
    return {"path": path, "name": name, "brand": brand, "detected": brand, "vendor": vendor, "product": product,
            "bus": 3, "version": 1, "configured": True}


STANDARD = {"vendor": 0x45E, "product": 1, "name": "Xbox Wireless Controller", "keys": {0x130, 0x131, 0x133, 0x136, 0x137, 0x13B, 0x220, 0x221, 0x222, 0x223},
            "axes": {0, 1, 0x10, 0x11}}


def child_reader():
    sys.path.insert(0, str(CC))
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtTest import QTest
    import emulation
    import pad_navigation
    app = QCoreApplication([])  # noqa: F841
    nintendo = dict(STANDARD, name="Pro Controller", vendor=0x57E)
    steam = dict(STANDARD, name="Microsoft X-Box 360 pad 0", vendor=0x28DE, product=0x11FF)
    keyboard = dict(STANDARD, name="Keyboard", keys={30, 31, 103}, axes=set())
    old = {"vendor": 1, "product": 1, "name": "Old Joystick", "keys": {0x120, 0x121, 0x122}, "axes": {0, 1}}
    ends = fake_pads(emulation, {"/a": STANDARD, "/n": nintendo, "/o": old, "/v": steam, "/k": keyboard})
    nav = pad_navigation.PadNavigator()
    got, out = [], {}
    nav.action.connect(got.append)

    def send(path, *events):
        os.write(ends[path], b"".join(emulation._EVENT.pack(0, 0, *e) for e in events))
        QTest.qWait(40)

    def taken():
        seen = list(got)
        got.clear()
        return seen

    nav.set_controllers([pad("/a")])
    out["closed_while_away"] = not ends
    nav.set_active(True)
    send("/a", (KEY, 0x130, 1), (KEY, 0x130, 0))
    out["press_that_brought_it_back"] = taken()
    QTest.qWait(320)
    send("/a", (KEY, 0x130, 1), (KEY, 0x130, 0), (KEY, 0x131, 1), (KEY, 0x131, 0), (KEY, 0x136, 1), (KEY, 0x137, 1), (KEY, 0x13B, 1))
    out["buttons"] = taken()
    send("/a", (ABS, 0x10, 1), (ABS, 0x10, 0), (ABS, 0x11, -1), (ABS, 0x11, 0))
    out["dpad"] = taken()
    send("/a", (ABS, 1, 30), (ABS, 1, 90), (ABS, 1, 95), (ABS, 0, 80), (ABS, 1, 50), (ABS, 1, 0), (ABS, 0, 0))
    out["stick"] = taken()
    send("/a", (KEY, 0x221, 1))
    QTest.qWait(800)
    out["repeats"] = 3 <= len(got) <= 6 and set(taken()) == {"down"}
    send("/a", (KEY, 0x221, 0))
    taken()
    QTest.qWait(600)
    out["after_release"] = taken()
    nav.set_setup(True)
    out["closed_during_setup"] = not nav._pads
    nav.set_setup(False)
    send("/a", (KEY, 0x130, 1), (ABS, 0x11, 1))
    QTest.qWait(1000)
    # Nothing at once, and a direction held all along doesn't start moving.
    out["after_setup"] = taken()
    send("/a", (ABS, 0x11, 0))
    # Held when the window goes away: no repeat behind the game.
    send("/a", (KEY, 0x221, 1))
    taken()
    nav.set_active(False)
    QTest.qWait(600)
    out["while_playing"] = taken()
    out["closed_again"] = not nav._pads
    nav.set_controllers([pad("/a"), pad("/n", "Pro Controller", "nintendo", 0x57E), pad("/o", "Old Joystick", "generic", 1),
                         pad("/k"), pad("/v", "Microsoft X-Box 360 pad 0", "generic", 0x28DE, 0x11FF)])
    profile = emulation.profile_path("Old Joystick")
    profile.parent.mkdir(parents=True, exist_ok=True)
    profile.write_text('input_b_btn = "2"\ninput_a_btn = "0"\n')
    nav.set_active(True)
    QTest.qWait(320)
    out["steam_copy_skipped"] = sorted(nav._pads)
    send("/n", (KEY, 0x131, 1))
    out["nintendo"] = taken()
    send("/o", (KEY, 0x122, 1), (KEY, 0x120, 1))
    out["from_profile"] = taken()
    os.close(ends["/a"])
    QTest.qWait(60)
    out["unplugged"] = "/a" not in nav._pads
    del ends["/a"]
    nav.set_controllers([pad("/a")])
    send("/a", (KEY, 0x130, 1))
    out["plugged_in_again"] = taken()
    # A stick still pushed when the library comes back counts once let go.
    nav.set_active(False)
    emulation._absinfo = lambda _fd, code: (90 if code == 1 else 0, -100, 100)
    nav.set_active(True)
    QTest.qWait(320)
    send("/a", (ABS, 1, 92))
    out["stick_held"] = taken()
    send("/a", (ABS, 1, 0), (ABS, 1, 90), (ABS, 1, 0))
    out["stick_again"] = taken()
    nav.close()
    return out


def child_window():
    sys.path.insert(0, str(CC))
    import emulation
    import games
    from PySide6.QtCore import QUrl, Slot, qInstallMessageHandler
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickItem  # noqa: F401 (gives the window its item API)
    from PySide6.QtTest import QTest
    start = time.time()

    class Results(dict):
        def __setitem__(self, key, value):
            super().__setitem__(key, value)
            print(f"{time.time() - start:5.1f}s {key} = {value}", file=sys.stderr, flush=True)
    out = Results(warnings=[])
    qInstallMessageHandler(lambda _t, _c, text: "Icon theme" in text or out["warnings"].append(text))
    for i in range(60):
        folder = emulation.GAMES_DIR / "ROMs" / ("nes" if i % 2 else "gba")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"Test Game {i:03d}.zip").touch()
    emulation.save_settings({"boxart": False})
    games.pc_games.list_games = lambda: [{"id": 7, "name": "Windows Game", "slug": "windows-game"}]
    games.pc_games.ready = lambda: True
    games.pc_games.game_exe = lambda _id: None
    games.pc_games.gamepad_list = lambda _exe: None
    asked = []
    games.GamesBackend.uninstallInfo = Slot(str)(lambda _self, path: asked.append(path))
    emulation.nvidia_offload_ready = lambda: False
    launched = []
    emulation.system_installed = lambda _s: True
    emulation.launch_game = lambda _s, path: (launched.append(Path(path).stem) or True, "Starting test")
    ends = fake_pads(emulation, {"/a": STANDARD})
    emulation.list_controllers = lambda: [pad("/a")]
    app = QGuiApplication(["games"])
    backend = games.GamesBackend()
    app.focusWindowChanged.connect(backend.window_changed)
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("backend", backend)
    remote = games.RemotePlayBackend()
    engine.rootContext().setContextProperty("remotePlay", remote)
    engine.load(QUrl.fromLocalFile(str(CC / "qml/GamesMain.qml")))
    window = engine.rootObjects()[0]
    window.resize(1366, 768)
    window.requestActivate()
    QTest.qWait(700)

    def look(expression):
        value = probe.call([engine.newQObject(window), engine.toScriptValue(expression)]).toVariant()
        return value
    probe = engine.evaluate("""(function (window, what) {
        var page = window.pageStack.currentItem, f = window.activeFocusItem
        if (what === "focus") {
            if (!f) return ""
            // The grid hands its focus to the current card.
            for (var g = f; g; g = g.parent)
                if (g === page.gamesGrid) return "grid " + g.currentIndex
            return String(f.text !== undefined ? f.text : f).replace("&", "")
        }
        if (what === "uninstall") {
            var ready = false
            function search(item) {
                if (!item.visible) return
                if (item.text === "Uninstall" && item.enabled) ready = true
                for (var i = 0; i < item.children.length; i++) search(item.children[i])
            }
            var top = f
            while (top.parent) top = top.parent
            search(top)
            return ready
        }
        if (what === "choice") return f.currentIndex
        if (what === "pc") page.chooseConsole("pc")
        if (what === "view") return page.viewMode
        if (what === "menu") {
            var menu = page.gamesGrid.currentItem ? page.gamesGrid.currentItem.gameMenu : null
            if (!menu || !menu.opened) return ""
            return menu.itemAt(menu.currentIndex) ? menu.itemAt(menu.currentIndex).text : "open"
        }
        if (what === "page") return page.pageIndex
        if (what === "inview") {
            var y = f.mapToItem(null, 0, 0).y
            return y >= 0 && y + f.height <= window.height
        }
    })""")

    def press(*actions, wait=60):
        for action in actions:
            backend.padAction.emit(action)
            QTest.qWait(wait)

    press("down")
    out["first_press"] = look("focus")
    press("right", "right")
    out["in_grid"] = look("focus")
    press("up")
    out["above_grid"] = look("focus")
    press("down")
    out["back_to_grid"] = look("focus")
    # A real press, from the device to the game; the second is ignored.
    event = emulation._EVENT
    os.write(ends["/a"], event.pack(0, 0, KEY, 0x130, 1) + event.pack(0, 0, KEY, 0x130, 0) + event.pack(0, 0, KEY, 0x130, 1))
    QTest.qWait(300)
    out["launched"] = len(launched)
    press("next")
    out["library"] = [look("view"), look("focus")]
    press(*["down"] * 30)
    out["bottom"] = look("focus")
    press("right", "left", "right")
    out["pager"] = look("focus")
    press("accept", wait=300)
    out["next_page"] = look("page")
    press(*["up"] * 12)
    out["top"] = look("focus")
    press("back", wait=150)
    out["back_home"] = [look("view"), look("focus")]

    # A game's menu: open, move, close; then choose "always in a window".
    press("menu", wait=400)
    out["menu_open"] = look("menu") != ""
    press("back", wait=400)
    out["menu_closed"] = [look("menu"), look("view"), look("focus")]
    press("menu", wait=400)
    press("down", wait=100)
    out["menu_first"] = look("menu")
    launched.clear()
    press("accept", wait=400)
    out["menu_play"] = [len(launched), look("menu")]
    # The launched game moved to the top of Home, so nothing is chosen now:
    # the first press only shows where you are.
    press("down", wait=200)
    press("menu", wait=400)
    items = []
    for _ in range(3):
        press("down", wait=40)
        items.append(look("menu"))
    out["menu_items"] = items
    press("accept", wait=400)
    out["menu_last"] = [len(emulation.load_settings()["windowed_games"]), look("menu")]

    # A dialog: the focus stays inside it, and Back closes only it.
    press("menu", wait=400)
    press("down", "down", "accept", wait=400)
    seen = []
    for step in ["down"] * 6 + ["right", "left", "up"]:
        press(step, wait=40)
        seen.append(look("focus"))
    out["dialog_left"] = [t for t in seen if t.startswith("grid") or t in ("Home", "Library", "Play", "")]
    for _ in range(9):
        press("up", wait=40)
        seen.append(look("focus"))
    out["dialog_reached"] = sorted({t.split("_QML")[0] for t in seen})
    # A drop-down list: open, pick the next one; then open and back out.
    while not look("focus").startswith("ComboBox"):
        press("down", wait=40)
    before = look("choice")
    press("accept", wait=300)
    press("down", "accept", wait=300)
    press("up", "down")  # goes on from the same list
    picked = look("choice")
    press("accept", wait=300)
    press("down", "back", wait=300)
    out["list"] = [picked - before, look("choice") - picked, look("focus").split("_QML")[0]]
    press("back", wait=500)
    press("down", wait=100)
    out["dialog_closed"] = [look("view"), look("focus")]

    # A Windows game's menu has its own entries.
    look("pc")
    press("down", wait=200)
    press("menu", wait=400)
    items = []
    for _ in range(5):
        press("down", wait=40)
        items.append(look("menu"))
    out["pc_menu"] = items
    # Uninstall: an answer about another game is ignored.
    press("accept", wait=500)
    out["uninstall_asked"] = asked
    for path in ("lutris:9", "lutris:7"):
        backend.uninstallInfoReady.emit({"ok": True, "id": 9, "running": False, "path": path})
        QTest.qWait(50)
        out["uninstall_ready_" + path[-1]] = look("uninstall")
    press("back", wait=500)
    press("back", wait=200)

    # Every control in Settings can be reached, and is on screen when it is.
    window.resize(700, 504)
    press("previous", wait=200)
    out["settings"] = look("view")
    seen, hidden = [], []
    for _ in range(12):
        for step in ["right"] * 4 + ["left"] * 4 + ["down"]:
            text = look("focus")
            if text not in seen:
                seen.append(text)
            if not look("inview") and text not in hidden:
                hidden.append(text)
            press(step, wait=15)
    out["settings_reached"] = seen
    out["settings_hidden"] = hidden
    backend.stop()
    return out


def run_child(which):
    with tempfile.TemporaryDirectory() as home:
        run = Path(home) / "run"
        run.mkdir(mode=0o700)
        env = {"PATH": "/usr/bin", "HOME": home, "XDG_RUNTIME_DIR": str(run), "LANG": "C.UTF-8",
               "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent", "QT_QPA_PLATFORM": "offscreen",
               "QT_QUICK_BACKEND": "software", "QT_QUICK_CONTROLS_STYLE": "org.kde.desktop",
               "PYTHONDONTWRITEBYTECODE": "1"}
        p = subprocess.run([sys.executable, __file__, "--child", which], env=env, capture_output=True, text=True, timeout=60)
    lines = [line for line in p.stdout.splitlines() if line.startswith("RESULT ")]
    if not lines:
        raise AssertionError(p.stdout + p.stderr)
    return json.loads(lines[0][7:])


class Checks:
    def check(self, **expected):
        for key, value in expected.items():
            with self.subTest(key):
                self.assertEqual(self.out[key], value)


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "needs PySide6")
class ReaderTests(Checks, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = run_child("reader")

    def test_buttons_dpad_and_stick(self):
        self.check(buttons=["accept", "back", "previous", "next", "menu"], dpad=["right", "up"], stick=["down"],
                   repeats=True, after_release=[])

    def test_only_while_in_front(self):
        self.check(closed_while_away=True, press_that_brought_it_back=[], while_playing=[], closed_again=True,
                   stick_held=[], stick_again=["down"])

    def test_quiet_during_setup(self):
        self.check(closed_during_setup=True, after_setup=[])

    def test_kinds_of_pads(self):
        self.check(steam_copy_skipped=["/a", "/n", "/o"], nintendo=["accept"], from_profile=["accept", "back"])

    def test_unplug_and_plug_in(self):
        self.check(unplugged=True, plugged_in_again=["accept"])


@unittest.skipUnless(importlib.util.find_spec("PySide6") and KIRIGAMI.is_dir(), "needs PySide6 and Kirigami")
class WindowTests(Checks, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = run_child("window")

    def test_home(self):
        self.check(first_press="grid 0", in_grid="grid 2", back_to_grid="grid 2")
        self.assertNotIn("grid", self.out["above_grid"])

    def test_launch_once(self):
        self.check(launched=1)

    def test_library(self):
        self.check(library=["library", "grid 0"], pager="Next", next_page=1, back_home=["home", "grid 0"])
        self.assertNotIn("grid", self.out["bottom"])
        self.assertNotIn("grid", self.out["top"])

    def test_game_menu(self):
        self.check(menu_open=True, menu_closed=["", "home", "grid 0"], menu_first="Play", menu_play=[1, ""],
                   menu_last=[1, ""],
                   menu_items=["Play", "Controller buttons…", "Always play this game in a window"])

    def test_windows_game_menu(self):
        self.check(pc_menu=["Play", "Scan for viruses", "Open in Lutris (more settings)", "Controller buttons…", "Uninstall…"])

    def test_uninstall_ignores_another_games_answer(self):
        self.check(uninstall_asked=["lutris:7"], uninstall_ready_9=False, uninstall_ready_7=True)

    def test_dialog(self):
        self.check(dialog_left=[], dialog_closed=["home", "grid 0"])
        self.check(dialog_reached=["Close", "ComboBox", "Set up again"], list=[1, 0, "ComboBox"])

    def test_settings(self):
        self.check(settings="settings", settings_hidden=[])
        for text in ("Add PC game…", "Open games folder", "Download game covers", "Gaming setup", "Lutris settings",
                     "Controller layouts and Bluetooth"):
            self.assertIn(text, self.out["settings_reached"])

    def test_no_qml_warnings(self):
        self.check(warnings=[])


if __name__ == "__main__":
    if "--child" in sys.argv:
        import faulthandler
        faulthandler.enable()
        print("RESULT " + json.dumps({"reader": child_reader, "window": child_window}[sys.argv[-1]]()))
        sys.stdout.flush()
        os._exit(0)
    unittest.main()
