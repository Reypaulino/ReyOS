"""Which color file ReyOS Connect uses, with made-up config folders."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "reyos-packages/reyos-connect/files/usr/share/reyos/connect"))
import look_colors


class LookColorsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("user", "etc", "data/color-schemes"):
            (self.root / name).mkdir(parents=True)
        self.scheme = self.root / "data/color-schemes/ReyOS.colors"
        self.scheme.write_text("")
        env = patch.dict(os.environ, {"XDG_CONFIG_HOME": f"{self.root}/user", "XDG_CONFIG_DIRS": f"{self.root}/etc",
                                      "XDG_DATA_HOME": f"{self.root}/none", "XDG_DATA_DIRS": f"{self.root}/data"})
        env.start()
        self.addCleanup(env.stop)

    def write(self, where, text):
        (self.root / where / "kdeglobals").write_text(text)

    def test_default_look_uses_the_scheme_file(self):
        self.write("etc", "[General]\nColorScheme=ReyOS\n\n[KDE]\n")
        self.assertEqual(look_colors.scheme_file(), str(self.scheme))

    def test_applied_look_uses_kdeglobals(self):
        self.write("etc", "[General]\nColorScheme=ReyOS\n")
        self.write("user", "[Colors:Window]\nBackgroundNormal=1,2,3\n\n[General]\nColorScheme=ReyOSForest\n")
        self.assertEqual(look_colors.scheme_file(), "")

    def test_unknown_or_odd_names_are_ignored(self):
        for text in ("", "[General]\nColorScheme=Missing\n", "[General]\nColorScheme=../ReyOS\n", "[Other]\nColorScheme=ReyOS\n"):
            with self.subTest(text):
                self.write("etc", text)
                self.assertEqual(look_colors.scheme_file(), "")


if __name__ == "__main__":
    unittest.main()
