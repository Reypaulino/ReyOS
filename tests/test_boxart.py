import importlib.util
import io
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest.mock import patch

# emulation.py builds its paths from the home folder at import time.
HOME = tempfile.TemporaryDirectory()
os.environ["HOME"] = HOME.name

CC = Path(__file__).resolve().parents[1] / "reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center"
sys.path.insert(0, str(CC))
spec = importlib.util.spec_from_file_location("emulation", CC / "emulation.py")
emu = importlib.util.module_from_spec(spec)
spec.loader.exec_module(emu)

PNG = b"\x89PNG\r\n\x1a\n"
PS2 = {"id": "ps2", "thumbs": ["Sony - PlayStation 2"]}
NAMES = ["God of War (Asia).png", "God of War (Japan).png", "God of War (USA).png", "God of War II (USA).png"]


class BoxartTests(unittest.TestCase):
    """thumbnails.libretro.com lists some pictures whose link is broken."""

    def setUp(self):
        self.asked = []
        cached = emu.BOXART_CACHE / "ps2" / "godofwar.png"
        cached.unlink(missing_ok=True)
        self.cached = cached

    def fetch(self, answers, system=PS2):
        def urlopen(url, timeout=None):
            name = urllib.parse.unquote(url.rsplit("/", 1)[1])
            self.asked.append(name)
            answer = answers.get(name, 404)
            if isinstance(answer, int):
                raise urllib.error.HTTPError(url, answer, "error", {}, None)
            return io.BytesIO(answer)
        with patch.object(emu, "_thumb_index", return_value=NAMES), \
                patch.object(emu.urllib.request, "urlopen", urlopen):
            return emu.fetch_cover(system, "/games/godofwar.chd")

    def test_best_release_first(self):
        self.assertEqual(self.fetch({"God of War (USA).png": PNG + b"usa"}), str(self.cached))
        self.assertEqual(self.asked, ["God of War (USA).png"])

    def test_broken_link_uses_another_release(self):
        self.assertEqual(self.fetch({"God of War (Japan).png": PNG + b"jp"}), str(self.cached))
        self.assertEqual(self.cached.read_bytes(), PNG + b"jp")
        self.assertNotIn("God of War II (USA).png", self.asked)

    def test_all_broken_is_remembered(self):
        self.assertEqual(self.fetch({}), "")
        self.assertEqual(len(self.asked), 3)
        self.assertEqual(self.fetch({}), "")
        self.assertEqual(len(self.asked), 3)

    def test_not_another_consoles_picture(self):
        two = {"id": "ps2", "thumbs": ["Sony - PlayStation 2", "Another console"]}
        self.assertEqual(self.fetch({}, two), "")
        self.assertEqual(len(self.asked), 3)

    def test_server_trouble_is_tried_again_later(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.fetch({"God of War (USA).png": 503})
        self.assertFalse(self.cached.exists())


if __name__ == "__main__":
    unittest.main()
