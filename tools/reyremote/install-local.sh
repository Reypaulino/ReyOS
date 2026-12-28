#!/usr/bin/env bash
# Installs only a user-local launcher. No sudo, service or OS package changes.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
bin="${HOME:?HOME is required}/.local/bin"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
# Builds in release mode and installs exactly what it built, wherever Cargo is
# configured to put build files.
cargo install --path . --locked --force --no-track --root "$HOME/.local"
install -Dm644 assets/reyremote.desktop "$data/applications/reyremote.desktop"
install -Dm644 assets/reyremote.svg "$data/icons/hicolor/scalable/apps/reyremote.svg"
# The desktop entry uses an absolute executable path so KDE launches it even
# when ~/.local/bin has not been added to the session PATH.
python3 - "$bin/reyremote" "$data/applications/reyremote.desktop" <<'PY'
import pathlib, sys
exe, desktop = sys.argv[1:]
# Desktop Entry Exec quoting; escape percent (field codes) and special chars.
exe = exe.replace("\\", "\\\\").replace('"', '\\"').replace('$', '\\$').replace('`', '\\`').replace('%', '%%')
path = pathlib.Path(desktop)
path.write_text(path.read_text().replace("Exec=reyremote", 'Exec="' + exe + '"'))
PY
printf 'Installed ReyRemote to %s. RustDesk must be installed separately.\n' "$bin/reyremote"
