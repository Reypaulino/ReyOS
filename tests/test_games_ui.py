"""ReyOS Games' real window and backend, offscreen, in a throwaway home.

Needs PySide6 and Kirigami (any ReyOS install); skipped elsewhere. Games,
cover downloads and controllers are fakes: nothing is started or downloaded.
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CC = Path(__file__).resolve().parents[1] / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center"
KIRIGAMI = Path("/usr/lib/qt6/qml/org/kde/kirigami")


def child():
    import faulthandler
    import threading
    import time
    faulthandler.enable()
    sys.path.insert(0, str(CC))
    import emulation
    import games
    from PySide6.QtCore import Q_ARG, QMetaObject, QObject, Qt, QUrl, qInstallMessageHandler
    from PySide6.QtGui import QGuiApplication, QImage
    from PySide6.QtQml import QJSValue, QQmlApplicationEngine
    from PySide6.QtQuick import QQuickItem  # noqa: F401 (gives the window its item API)
    from PySide6.QtTest import QTest

    class Results(dict):
        def __setitem__(self, key, value):
            super().__setitem__(key, value)
            print(f"{time.time() - start:5.1f}s {key} = {value}", file=sys.stderr, flush=True)
    start = time.time()
    out = Results(warnings=[])
    qInstallMessageHandler(lambda _t, _c, text: "Icon theme" in text or out["warnings"].append(text))
    ids = ["nes", "snes", "gba"]
    for i in range(120):
        system = next(s for s in games.EMU_SYSTEMS if s["id"] == ids[i % 3])
        folder = emulation.GAMES_DIR / "ROMs" / system["id"]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"Test Game {i:03d}{sorted(system['exts'])[0]}").touch()
    picture = Path.home() / "cover.png"
    image = QImage(6, 8, QImage.Format_RGB32)
    image.fill(0xff8800)
    image.save(str(picture))
    fetched, launched = [], []
    gate = threading.Event()
    gate.set()

    def fetch(_system, rom):
        fetched.append(str(rom))
        gate.wait(10)
        return str(picture)
    # Not the restart banner of a computer (or container) whose running
    # kernel was replaced: it takes the room the small window is measured by.
    games.kernel_status.status = lambda: {"needed": False, "modulesMissing": False, "running": "test"}
    emulation.system_installed = lambda _s: True
    emulation.cover_cached = lambda _s, rom: str(rom) in fetched
    emulation.fetch_cover = fetch
    emulation.launch_game = lambda _s, path: (launched.append(path) or True, "Starting test")
    pad = {"path": "/dev/input/event0", "vendor": 1, "product": 1, "bus": 3, "version": 1,
           "brand": "xbox", "detected": "xbox", "configured": False}
    emulation.list_controllers = lambda: [dict(pad, name="Xbox Wireless Controller"),
                                          dict(pad, name="DualSense Wireless Controller")]
    app = QGuiApplication(["games"])
    backend = games.GamesBackend()
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("backend", backend)
    remote = games.RemotePlayBackend()
    engine.rootContext().setContextProperty("remotePlay", remote)
    engine.load(QUrl.fromLocalFile(str(CC / "qml/GamesMain.qml")))
    window = engine.rootObjects()[0]
    window.resize(1366, 768)
    window.requestActivate()

    def walk(item):
        yield item
        # Not into the grid: its cards come and go, and wrapping one that is
        # being deleted aborts PySide.
        if "GridView" not in item.metaObject().className():
            for c in item.childItems():
                yield from walk(c)

    def find(name, root=None):
        return [i for i in walk(root or window.contentItem()) if name in i.metaObject().className()]

    def wait(ready, seconds=8):
        end = time.time() + seconds
        while not ready() and time.time() < end:
            QTest.qWait(20)
        return ready()

    page = find("GameLibraryPage")[0]
    get = page.property

    def call(name, *args):
        QMetaObject.invokeMethod(page, name, Qt.DirectConnection, *[Q_ARG("QVariant", a) for a in args])
        QTest.qWait(80)
    grid = find("GridView")[0]
    bars, search = find("TabBar"), find("SearchField")[0]
    tabs = [find("TabButton", bar) for bar in bars]
    model = grid.property("model")
    read = engine.evaluate("(function (m, i, k) { var g = m.get(i); return g ? g[k] : null })")

    def card(i, key):
        return read.call([engine.newQObject(model), QJSValue(i), QJSValue(key)]).toVariant()

    # Texts of the two Home cards that stick out of their card. In JS: PySide
    # can abort on wrapping items it hasn't seen.
    spilled = engine.evaluate("""(function (page) {
        var out = []
        function look(item, box) {
            if (!item.visible) return
            var type = String(item)
            if (type.indexOf("GridView") >= 0 || type.indexOf("TabBar") >= 0) return
            if (box && item.text) {
                var y = item.mapToItem(box, 0, 0).y
                if (y < -1 || y + item.height > box.height + 1) out.push(String(item.text))
            }
            if (type.indexOf("QQuickRectangle") === 0 && !box && item.radius > 0) box = item
            for (var i = 0; i < item.children.length; i++) look(item.children[i], box)
        }
        look(page, null)
        return out
    })""")

    def refresh():
        page.setProperty("gamesSignature", "")
        call("reload")

    # 1. Covers survive a page change.
    call("goTo", "library")
    wait(lambda: card(47, "cover"))
    out["cover_first"] = bool(card(20, "cover"))
    call("turnPage", 1)
    call("turnPage", 0)
    out["cover_back"] = bool(card(20, "cover"))
    call("updateGame", card(3, "path"), "windowed", True)
    call("turnPage", 1)
    call("turnPage", 0)
    out["windowed_kept"] = card(3, "windowed")

    # 2. Refresh keeps the selected game; no game is started in its place.
    grid.forceActiveFocus()
    grid.setProperty("currentIndex", 32)
    QTest.qWait(300)
    picked = card(32, "path")
    refresh()
    item = grid.property("currentItem")
    top = item.y() - grid.property("contentY") if item else -1
    out["selected_visible"] = item is not None and top > -1 and top + item.height() <= grid.height() + 1
    QTest.keyClick(window, Qt.Key_Return)
    QTest.keyClick(window, Qt.Key_Return)  # still starting: not twice
    backend.window_changed(None)
    QTest.keyClick(window, Qt.Key_Enter)
    out["launched_picked"] = launched == [picked, picked]
    Path(picked).unlink()
    launched.clear()
    refresh()
    QTest.keyClick(window, Qt.Key_Return)
    out["launched_after_removal"] = list(launched)
    # Scrolled with the mouse, nothing selected by keyboard: no jump.
    call("applyFilter", True)
    search.forceActiveFocus()
    grid.setProperty("contentY", 400)
    refresh()
    QTest.qWait(400)
    out["scroll"] = grid.property("contentY")

    # Right-click menu from the keyboard.
    grid.forceActiveFocus()
    grid.setProperty("currentIndex", 0)
    QTest.qWait(100)
    QTest.keyClick(window, Qt.Key_F10, Qt.ShiftModifier)
    item = grid.property("currentItem")
    out["menu"] = item is not None and wait(
        lambda: any(o.property("opened") for o in item.findChildren(QObject)), 2)
    QTest.keyClick(window, Qt.Key_Escape)
    QTest.qWait(300)

    # 3. Arrow keys on both tab rows change what is shown.
    call("goTo", "library")
    tabs[0][1].forceActiveFocus(Qt.TabFocusReason)
    QTest.keyClick(window, Qt.Key_Right)
    out["tab_right"] = [bars[0].property("currentIndex"), get("viewMode")]
    QTest.keyClick(window, Qt.Key_Left)
    out["tab_left"] = [bars[0].property("currentIndex"), get("viewMode")]
    tabs[1][0].forceActiveFocus(Qt.TabFocusReason)
    QTest.keyClick(window, Qt.Key_Right)
    out["filter_right"] = [bars[1].property("currentIndex"), get("gameFilter")]
    call("chooseConsole", "snes")
    out["console"] = [bars[1].property("currentIndex"), get("gameFilter"), get("filteredCount")]
    Path(emulation.GAMES_DIR / "ROMs/snes/Another.sfc").touch()
    refresh()
    out["console_new_game"] = [bars[1].property("currentIndex"), get("gameFilter"), get("filteredCount")]

    # The last game of the chosen console goes away: back to All, and Enter
    # doesn't start some other game.
    only = emulation.GAMES_DIR / "ROMs/n64/Only.z64"
    only.parent.mkdir(parents=True, exist_ok=True)
    only.touch()
    refresh()
    call("chooseConsole", "n64")
    grid.forceActiveFocus()
    launched.clear()
    QTest.keyClick(window, Qt.Key_Return)
    out["launched_only"] = launched == [str(only)]
    only.unlink()
    launched.clear()
    refresh()
    QTest.keyClick(window, Qt.Key_Return)
    out["launched_after_last"] = [list(launched), get("gameFilter"), bars[1].property("currentIndex")]

    # Leaving the library stops cover downloads, without a busy timer.
    call("chooseConsole", "")
    refresh()
    wait(lambda: not backend._cover_worker.isRunning())
    fetched.clear()
    emulation.cover_cached = lambda _s, _rom: False
    emulation.local_cover = lambda _s, _rom: ""
    gate.clear()
    call("turnPage", 1)
    wait(lambda: len(fetched) == 1, 3)
    worker = backend._cover_worker
    call("goTo", "settings")
    gate.set()
    wait(lambda: not worker.isRunning(), 5)
    QTest.qWait(200)
    out["fetched_after_leaving"] = len(fetched)
    # The newest page is fetched once the running download ends.
    fetched.clear()
    gate.clear()
    call("goTo", "library")
    out["download_running"] = wait(lambda: len(fetched) == 1, 3) and backend._cover_worker.isRunning()
    call("turnPage", 1)
    last = card(0, "path")
    out["newest_page_waits"] = last not in fetched
    gate.set()
    out["newest_page_fetched"] = wait(lambda: last in fetched)

    # Small window: the controller card's text stays inside it.
    call("goTo", "home")
    for name, size in (("small", (522, 504)), ("large", (1366, 768))):
        window.resize(*size)
        QTest.qWait(400)
        spill = spilled.call([engine.newQObject(page)]).toVariant()
        out["spill_" + name] = spill
        out["row_fits_" + name] = grid.property("cellHeight") <= grid.height() + 1

    # An uninstalled PC game leaves the launch history.
    backend._remember_game("lutris:7")
    backend._remember_game("lutris:8")
    backend._uninstalled(("lutris:7", False, "kept"))
    kept = "lutris:7" in backend.recentGames()
    backend._uninstalled(("lutris:7", True, "gone"))
    out["history"] = [kept, backend.recentGames()[:1], "lutris:7" in backend.recentGames()]
    QTest.qWait(200)
    backend.stop()
    print("RESULT " + json.dumps(out))
    sys.stdout.flush()
    os._exit(0)


@unittest.skipUnless(importlib.util.find_spec("PySide6") and KIRIGAMI.is_dir(), "needs PySide6 and Kirigami")
class GamesWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as home:
            run = Path(home) / "run"
            run.mkdir(mode=0o700)
            env = {"PATH": "/usr/bin", "HOME": home, "XDG_RUNTIME_DIR": str(run), "LANG": "C.UTF-8",
                   "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent", "QT_QPA_PLATFORM": "offscreen",
                   "QT_QUICK_BACKEND": "software", "QT_QUICK_CONTROLS_STYLE": "org.kde.desktop",
                   "PYTHONDONTWRITEBYTECODE": "1"}
            p = subprocess.run([sys.executable, __file__, "--child"], env=env, capture_output=True, text=True, timeout=100)
        lines = [line for line in p.stdout.splitlines() if line.startswith("RESULT ")]
        if not lines:
            raise AssertionError(p.stdout + p.stderr)
        cls.out = json.loads(lines[0][7:])

    def check(self, **expected):
        for key, value in expected.items():
            with self.subTest(key):
                self.assertEqual(self.out[key], value)

    def test_changes_survive_a_page_change(self):
        self.check(cover_first=True, cover_back=True, windowed_kept=True)

    def test_refresh_never_starts_another_game(self):
        self.check(launched_picked=True, selected_visible=True, launched_after_removal=[], scroll=400,
                   launched_only=True, launched_after_last=[[], "", 0])

    def test_keyboard(self):
        self.check(menu=True, tab_right=[2, "consoles"], tab_left=[1, "library"], filter_right=[1, "pc"])

    def test_console_choice_survives_a_new_game(self):
        self.check(console=[2, "snes", 40], console_new_game=[2, "snes", 41])

    def test_cover_downloads_follow_the_page(self):
        self.check(fetched_after_leaving=1, download_running=True, newest_page_waits=True, newest_page_fetched=True)

    def test_home_layout(self):
        self.check(spill_small=[], spill_large=[], row_fits_small=True, row_fits_large=True)

    def test_uninstalled_game_leaves_history(self):
        self.check(history=[True, ["lutris:8"], False])

    def test_no_qml_warnings(self):
        self.check(warnings=[])


if __name__ == "__main__":
    if "--child" in sys.argv:
        child()
    unittest.main()
