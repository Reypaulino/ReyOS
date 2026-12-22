import importlib.util
import os
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

CC = Path(__file__).resolve().parents[1] / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center"
sys.path.insert(0, str(CC))
spec = importlib.util.spec_from_file_location("pc_games", CC / "pc_games.py")
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)


class DriveTests(unittest.TestCase):
    def test_drive_of_missing(self):
        self.assertEqual(pc._drive_of_missing("/run/media/reyrubi/ReyGames/Games/pc/speed.exe"), "ReyGames")
        self.assertEqual(pc._drive_of_missing("/run/media/reyrubi/d70fa032-44b2/home/x.exe"), "d70fa032-44b2")
        self.assertEqual(pc._drive_of_missing("/home/reyrubi/Games/x.exe"), "")

    def test_temporary_drive(self):
        with patch.object(pc, "_mount_point", return_value=Path("/run/media/reyrubi/ReyGames")), \
             patch.object(pc, "_fstab_mounts", return_value=set()):
            self.assertEqual(pc.temporary_drive("/run/media/reyrubi/ReyGames/g.exe"), "ReyGames")
        with patch.object(pc, "_mount_point", return_value=Path("/mnt/ubuntu")), \
             patch.object(pc, "_fstab_mounts", return_value={"/mnt/ubuntu"}):
            self.assertEqual(pc.temporary_drive("/mnt/ubuntu/g.exe"), "")
        with patch.object(pc, "_mount_point", return_value=Path("/run/media/reyrubi/ReyGames")), \
             patch.object(pc, "_fstab_mounts", return_value={"/run/media/reyrubi/ReyGames"}):
            self.assertEqual(pc.temporary_drive("/run/media/reyrubi/ReyGames/g.exe"), "")
        with patch.object(pc, "_mount_point", return_value=Path("/")), \
             patch.object(pc, "_fstab_mounts", return_value={"/"}):
            self.assertEqual(pc.temporary_drive("/home/reyrubi/g.exe"), "")


class NameTests(unittest.TestCase):
    """Names against a small stand-in for Lutris's database."""
    DB = ["Assassin's Creed", "Assassin's Creed II", "Assassin's Creed Freedom Cry",
          "Prince of Persia", "Prince of Persia: The Two Thrones", "Far Cry 3",
          "DiRT Rally", "Persona 3", "Mega Man 10", "Final Fantasy XII", "東方紅魔郷 体験版"]

    def setUp(self):
        def search(query):
            words = [pc._norm(w) for w in query.split()]
            return [{"name": n, "coverart": "/cover_big/x"} for n in self.DB if all(w in pc._norm(n) for w in words)]
        p = patch.object(pc, "_lutris_search", side_effect=search)
        p.start()
        self.addCleanup(p.stop)

    def check(self, exe, name, sure, installer=False):
        self.assertEqual(pc.game_name(exe, installer), (name, sure), exe)

    def test_official_names(self):
        self.check("/g/Assassin's Creed 2/AssassinsCreedIIGame.exe", "Assassin's Creed II", True)
        self.check("/g/Assassins-Creed-Freedom-Cry-AnkerGames/ACFC.exe", "Assassin's Creed Freedom Cry", True)
        self.check("/g/Far Cry III/bin/farcry3.exe", "Far Cry 3", True)
        self.check("/g/Prince-of-Persia-The-Two-Thrones/Binaries/Win64/pop3.exe",
                   "Prince of Persia: The Two Thrones", True)

    def test_unsure_names_are_asked(self):
        self.check("/g/Far Cry 3 Deluxe Edition/fc3.exe", "Far Cry 3", False)
        for folder in ("DiRT Rally 2.0", "DiRT.Rally.2.0", "DiRT_Rally_2.0", "DiRT-Rally-2.0-v1.17.0", "DiRT.Rally.2.0.1"):
            self.check(f"/g/{folder}/dirtrally2.exe", "DiRT Rally", False)
        self.check("/g/DiRT.Rally.v1.17.0/drt.exe", "DiRT Rally", True)
        self.check("/g/DiRT_Rally_v1.23/drt.exe", "DiRT Rally", True)
        self.check("/g/東方紅魔郷/th06.exe", "東方紅魔郷 体験版", False)
        self.check("/g/Persona 3 Portable/P3P.exe", "Persona 3", False)
        self.check("/g/Mega Man X/MMX.exe", "Mega Man X", False)
        self.check("/g/Final Fantasy X-2/game.exe", "Final Fantasy X 2", False)
        # Another game in the series is never picked for an unknown sequel.
        self.check("/g/Assassin's Creed 9/ac.exe", "Assassin's Creed 9", False)

    def test_whole_title_first(self):
        self.DB = self.DB + ["DiRT Rally 2.0", "Persona 3 Portable"]
        self.check("/g/DiRT.Rally.2.0-FitGirl/dirtrally2.exe", "DiRT Rally 2.0", True)
        self.check("/g/Persona 3 Portable/P3P.exe", "Persona 3 Portable", True)

    def test_folders_that_are_not_names(self):
        self.check(str(Path.home() / "Downloads/farcry_3_setup.exe"), "Far Cry 3", True, installer=True)
        self.check(str(Path.home() / "Downloads/Far Cry 3.exe"), "Far Cry 3", True)
        self.check(str(Path.home() / "Downloads/setup.exe"), "setup", False, installer=True)

    def test_offline(self):
        with patch.object(pc, "_lutris_search", side_effect=OSError):
            self.check("/g/Far-Cry-3/fc3.exe", "Far Cry 3", False)


class LutrisGpuTests(unittest.TestCase):
    CARDS = {"card0": types.SimpleNamespace(driver="i915"), "card1": types.SimpleNamespace(driver="nvidia")}

    def card(self, **attrs):
        gpu = types.ModuleType("lutris.util.graphics.gpu")
        vars(gpu).update(attrs)
        graphics = types.ModuleType("lutris.util.graphics")
        graphics.gpu = gpu
        with patch.dict(sys.modules, {"lutris": types.ModuleType("lutris"), "lutris.util": types.ModuleType("lutris.util"),
                                      "lutris.util.graphics": graphics, "lutris.util.graphics.gpu": gpu}):
            return pc._nvidia_card()

    def test_every_lutris_version(self):
        self.assertEqual(self.card(get_gpus=lambda: self.CARDS), "card1")  # 0.5.23
        self.assertEqual(self.card(GPUS=self.CARDS), "card1")  # before it
        self.assertIsNone(self.card())  # neither: the game is still added


class ControllerTests(unittest.TestCase):
    DS4 = {"path": "/dev/input/event21", "name": "Wireless Controller", "vendor": 0x054c, "configured": False}
    XBOX = {"path": "/dev/input/event22", "name": "Xbox Pad", "vendor": 0x045e, "configured": True}

    def env(self, pads, raw=False, layout=None):
        with patch.object(pc.emulation, "list_controllers", return_value=pads), \
             patch.object(pc.emulation, "button_map", return_value=layout or {"a": "a"}), \
             patch.object(pc.emulation, "player1_pad", return_value=None), \
             patch.object(pc.emulation, "sdl_mapping", return_value="MAP"), \
             patch.object(pc, "_raw_access", return_value=raw):
            return pc.controller_env({})

    def test_when_sdl_is_needed(self):
        sdl = {"PROTON_PREFER_SDL": "1"}
        self.assertEqual(self.env([self.DS4]), sdl)
        self.assertEqual(self.env([self.XBOX, self.DS4]), sdl)
        # A PlayStation pad may be turned on after the game starts.
        self.assertEqual(self.env([]), sdl)
        self.assertEqual(self.env([self.XBOX]), sdl)
        self.assertEqual(self.env([self.DS4], raw=True), {})

    def test_changed_layout(self):
        both = {"PROTON_PREFER_SDL": "1", "SDL_GAMECONTROLLERCONFIG": "MAP"}
        self.assertEqual(self.env([self.XBOX], layout={"a": "b"}), both)
        self.assertEqual(self.env([self.DS4], layout={"a": "b"}), {"PROTON_PREFER_SDL": "1"})  # pad not set up

    def test_raw_access(self):
        self.assertFalse(pc._raw_access({"path": "/dev/input/event-none"}))


class SavesTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.saves = self.root / "Saves" / "PC"
        patch.object(pc, "SAVES", self.saves).start()
        self.addCleanup(patch.stopall)

    def tearDown(self):
        self.dir.cleanup()

    def kept(self, name, files, age=0):
        folder = self.saves / name
        for rel in files:
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            (folder / rel).write_text("save")
        t = time.time() - age
        os.utime(folder, (t, t))
        return folder

    def test_match_longer_and_shorter_names(self):
        old = self.kept("need-for-speed-most-wanted", ["Documents/NFS Most Wanted/Rey/Rey"])
        self.assertEqual(pc.kept_saves_for("Need for Speed Most Wanted Black Edition"), old)
        self.assertEqual(pc.kept_saves_for("Need for Speed: Most Wanted"), old)
        self.assertIsNone(pc.kept_saves_for("Need for Speed Underground"))
        self.assertIsNone(pc.kept_saves_for("Need"))

    def test_newest_copy_wins_and_empty_ignored(self):
        self.kept("prince-of-persia", ["Game folder/Save/a.sav"], age=1000)
        newer = self.kept("prince-of-persia-2", ["Game folder/Save/a.sav"])
        (self.saves / "prince-of-persia-3").mkdir()
        self.assertEqual(pc.kept_saves_for("Prince of Persia"), newer)

    def test_restore_never_overwrites(self):
        kept = self.kept("nfs", ["Documents/NFS/Rey/Rey", "Documents/NFS/Rey/other", "Game folder/Saves/s1"])
        prefix = self.root / "prefix"
        user = prefix / "drive_c" / "users" / "steamuser"
        (user / "Documents" / "NFS" / "Rey").mkdir(parents=True)
        (user / "Documents" / "NFS" / "Rey" / "Rey").write_text("newer")
        game = self.root / "games" / "Need For Speed"
        game.mkdir(parents=True)
        exe = game / "speed.exe"
        exe.write_text("")
        with patch.object(pc, "games_dir", return_value=self.root / "games-library"):
            copied = pc.restore_saves(kept, prefix, exe)
        self.assertEqual(copied, 2)
        self.assertEqual((user / "Documents/NFS/Rey/Rey").read_text(), "newer")
        self.assertTrue((user / "Documents/NFS/Rey/other").exists())
        self.assertTrue((game / "Saves" / "s1").exists())


if __name__ == "__main__":
    unittest.main()
