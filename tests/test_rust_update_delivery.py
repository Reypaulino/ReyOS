"""Static guard for candidate update-only package metadata; not a pacman test."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def depends(path):
    text = (ROOT / path / "PKGBUILD").read_text()
    match = re.search(r"^depends=\((.*?)\)", text, re.M | re.S)
    return re.findall(r"'([^']+)'", match.group(1))


class UpdateDelivery(unittest.TestCase):
    def test_required_helpers(self):
        self.assertIn("reyos-system-services>=0.1.0-1", depends("reyos-packages/reyos-base"))
        self.assertIn("reyos-system-services>=0.1.0-1", depends("reyos-packages/reyos-control-center"))
        gui = depends("reyos-packages/reyos-control-center-gui")
        self.assertIn("reyos-package-manager>=0.1.0-1", gui)
        self.assertIn("reyos-control-center-engine>=0.2.0-1", gui)
        self.assertFalse(any(p.startswith("reyos-recovery") for p in gui))

    def test_recovery_is_explicitly_optional(self):
        text = (ROOT / "reyos-packages/reyos-control-center-gui/PKGBUILD").read_text()
        self.assertIn("'reyos-recovery: experimental USB-free RAM recovery environment'", text)

    def test_package_names_and_releases(self):
        for package, rel in (("reyos-base", 13), ("reyos-control-center", 32), ("reyos-control-center-gui", 159)):
            text = (ROOT / "reyos-packages" / package / "PKGBUILD").read_text()
            self.assertRegex(text, rf"(?m)^pkgname={package}$")
            self.assertRegex(text, rf"(?m)^pkgrel={rel}$")


if __name__ == "__main__":
    unittest.main()
