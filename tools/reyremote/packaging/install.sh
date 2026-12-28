#!/usr/bin/env bash
# Optional local menu installation from an extracted archive.
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")"
sha256sum --check --quiet MANIFEST.sha256
./reyremote --check-bundle
base="${HOME:?}/.local/opt"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
mkdir -p "$base" "$data/applications" "$data/icons/hicolor/scalable/apps"
dest="$base/reyremote-0.2.4"
if [[ -e "$dest" || -L "$dest" ]]; then
  echo "Already present at $dest. Move the previous one aside to reinstall." >&2
  exit 1
fi
tmp=$(mktemp -d "$base/.reyremote-stage.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
cp -a engine assets licenses source START_HERE.md reyremote MANIFEST.sha256 install.sh "$tmp/"
(cd "$tmp"; sha256sum --check --quiet MANIFEST.sha256)
mv -T "$tmp" "$dest"
# A running panel keeps showing the old picture of a known icon name. Use a new
# number here whenever the logo changes.
install -m644 assets/reyremote.svg "$data/icons/hicolor/scalable/apps/com.reyos.Remote.svg"
python3 - "$dest/reyremote" "$data/applications/com.reyos.Remote.desktop" <<'PY'
from pathlib import Path
import sys
exe, desktop=sys.argv[1:]
if any(c in exe for c in '\r\n'):
    raise ValueError("Unsupported install location")
exe=exe.replace('\\','\\\\\\\\').replace('"','\\\\"').replace('$','\\\\$').replace(chr(96),'\\\\'+chr(96)).replace('%','%%')
text=Path("assets/reyremote.desktop").read_text().replace('Exec=reyremote','Exec="'+exe+'"').replace('Icon=reyremote','Icon=com.reyos.Remote')
Path(desktop).write_text(text)
PY
# The entries of earlier versions, which had other names; not anyone else's.
for old in reyremote-preview reyremote; do
  entry="$data/applications/$old.desktop"
  if grep -qE '^Exec="[^"]*/\.local/(opt/reyremote-0\.[0-9.]+|bin)/reyremote"$' "$entry" 2>/dev/null; then
    rm -f -- "$entry"
  fi
done
rm -f -- "$data"/icons/hicolor/scalable/apps/reyremote-preview{,-2}.svg
echo "Installed ReyOS Remote in your application menu and $dest"
