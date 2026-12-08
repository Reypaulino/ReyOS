#!/bin/sh
# Builds the Ubuntu/Debian .deb for reyos-reader from the tracked source.
# Version = the PKGBUILD's pkgver-pkgrel + ubuntuN.
#
# Usage: ./build.sh <deb-version, e.g. 1.0.0-40ubuntu1>
#
# Must run on a real Debian/Ubuntu machine with dpkg-deb available
# (not inside a Flatpak sandbox). Matches the project's existing
# pattern of verifying .deb installs in a clean ubuntu:24.04 container
# before publishing.
set -e

if [ -z "$1" ]; then
    echo "usage: $0 <version>  (e.g. 1.0.0-40ubuntu1)" >&2
    exit 1
fi

VERSION="$1"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PKG_ROOT="$SCRIPT_DIR/.."
SRC_APP="$PKG_ROOT/files/usr/share/reyos/reader"
SRC_ICON="$PKG_ROOT/files/usr/share/icons/hicolor/scalable/apps/reyos-reader.svg"
STAGE="$(mktemp -d)"

mkdir -p "$STAGE/DEBIAN"
mkdir -p "$STAGE/opt/reyos-reader"
mkdir -p "$STAGE/usr/bin"
mkdir -p "$STAGE/usr/share/applications"
mkdir -p "$STAGE/usr/share/icons/hicolor/scalable/apps"

sed "s/^Version: REPLACE_VERSION/Version: $VERSION/" "$SCRIPT_DIR/control" > "$STAGE/DEBIAN/control"
cp "$SCRIPT_DIR/postinst" "$STAGE/DEBIAN/postinst"
cp "$SCRIPT_DIR/postrm" "$STAGE/DEBIAN/postrm"
chmod 755 "$STAGE/DEBIAN/postinst" "$STAGE/DEBIAN/postrm"

cp -a "$SRC_APP"/. "$STAGE/opt/reyos-reader/"
find "$STAGE/opt/reyos-reader" -name __pycache__ -prune -exec rm -rf {} +
cp "$SCRIPT_DIR/requirements.txt" "$STAGE/opt/reyos-reader/requirements.txt"

cp "$SCRIPT_DIR/reyos-reader" "$STAGE/usr/bin/reyos-reader"
chmod 755 "$STAGE/usr/bin/reyos-reader"
chmod 755 "$STAGE/opt/reyos-reader/main.py"
find "$STAGE/opt/reyos-reader" -type f -exec chmod 644 {} \;
chmod 755 "$STAGE/usr/bin/reyos-reader"

# On X11 the window's class is the app name; docks match it to StartupWMClass.
sed "s/^StartupWMClass=.*/StartupWMClass=ReyOS Reader/" "$PKG_ROOT/files/usr/share/applications/reyos-reader.desktop" > "$STAGE/usr/share/applications/reyos-reader.desktop"
cp "$SRC_ICON" "$STAGE/usr/share/icons/hicolor/scalable/apps/reyos-reader.svg"

OUT="reyos-reader_${VERSION}_amd64.deb"
dpkg-deb --build --root-owner-group "$STAGE" "$OUT"
rm -rf "$STAGE"

echo "built $OUT"
echo "test in a clean container first, e.g.:"
echo "  docker run --rm -v \$PWD/$OUT:/pkg.deb ubuntu:24.04 sh -c 'apt update && apt install -y /pkg.deb'"
