"""Collect license notices for locally resolved Rust crates and embedded fonts."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

root = Path(sys.argv[1]) / "rust-dependencies"
root.mkdir(exist_ok=True)
metadata = json.loads(subprocess.check_output([
    "cargo", "metadata", "--locked", "--offline", "--format-version", "1",
    "--filter-platform", "x86_64-unknown-linux-gnu", "--features", "portable"
]))
lines = []
for pkg in metadata["packages"]:
    if pkg["source"] is None:
        continue
    name = pkg["name"] + "-" + pkg["version"]
    lines.append(f"{name} | {pkg['license'] or pkg['license_file']} | https://crates.io/crates/{pkg['name']}/{pkg['version']}")
    base = Path(pkg["manifest_path"]).parent
    for path in base.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        license_file = path.name.lower().startswith(("license", "licence", "notice", "copyright", "copying", "ofl"))
        if license_file or (pkg["name"] == "epaint_default_fonts" and path.suffix == ".txt"):
            out = root / name / path.relative_to(base)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, out)
(root / "INDEX.txt").write_text("\n".join(sorted(lines)) + "\n")
