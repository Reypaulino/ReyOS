#!/usr/bin/env bash
# Test a clean install in a temporary user home. No live remote connections.
set -euo pipefail
archive=$(realpath "${1:?Pass the portable tar.gz archive}")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
export HOME="$work/clean home" XDG_DATA_HOME="$work/clean data" XDG_CONFIG_HOME="$work/config"
mkdir -p "$HOME" "$work/empty"
tar -xzf "$archive" -C "$work"
cd "$work/ReyRemote-0.2.5-linux-x86_64"
sha256sum --check --quiet MANIFEST.sha256
PATH="$work/empty" ./reyremote --check-bundle
bash install.sh
test -f "$XDG_DATA_HOME/applications/com.reyos.Remote.desktop"
test -f "$XDG_DATA_HOME/icons/hicolor/scalable/apps/com.reyos.Remote.svg"
grep -qx "Icon=com.reyos.Remote" "$XDG_DATA_HOME/applications/com.reyos.Remote.desktop"
cd "$HOME/.local/opt/reyremote-0.2.5"
PATH="$work/empty" ./reyremote --check-bundle
test ! -e "$HOME/.config/systemd/user"
test ! -e "$XDG_CONFIG_HOME/autostart"
mv engine/lib/libapp.so "$work/held.so"
if ./reyremote --check-bundle; then
    echo "Unexpected success for incomplete package" >&2
    exit 1
fi
echo "Portable runtime, menu installation, relocation and incomplete-bundle checks passed."
