#!/usr/bin/env bash
# Builds one self-contained app directory. No service or distro package install.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
[[ $(uname -sm) == "Linux x86_64" ]] || { echo "Requires Linux x86_64" >&2; exit 1; }
version=0.2.5
engine=1.5.5
sha=351ad84e10042e061170287ef5332c9fd8d2c8a41596441ea1fefbc452f4f26f
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
name="ReyRemote-$version-linux-x86_64"
dest="$work/$name"
mkdir -p "$dest"/{assets,source,licenses} dist
deb="${REYREMOTE_DEB:-$work/engine.deb}"
if [[ -z "${REYREMOTE_DEB:-}" ]]; then
    curl --proto '=https' --proto-redir '=https' -fLsS --retry 2 "https://github.com/rustdesk/rustdesk/releases/download/$engine/rustdesk-$engine-x86_64.deb" -o "$deb"
fi
printf '%s  %s\n' "$sha" "$deb" | sha256sum --check -
dpkg-deb -x "$deb" "$work/extracted"
cp -a "$work/extracted/usr/share/rustdesk" "$dest/engine"
# Keep the normal user-mode runtime, without any systemd units or maintainer scripts.
cp -a "$work/extracted/usr/lib/rustdesk/." "$dest/engine/lib/"
cargo build --release --locked --features portable --message-format=json > "$work/artifacts"
binary=$(python3 - "$work/artifacts" <<'PY'
import json,sys
for line in open(sys.argv[1]):
    artifact = json.loads(line)
    if artifact.get("executable") and artifact["target"]["name"]=="reyremote":
        print(artifact["executable"])
PY
)
install -m755 "$binary" "$dest/reyremote"
cp -r assets/. "$dest/assets/"
cp packaging/LICENSE-* packaging/SOURCES.txt "$dest/licenses/"
cp README.md "$dest/START_HERE.md"
cp -r Cargo.toml Cargo.lock src tests assets README.md install-local.sh "$dest/source/"
# Files only: makepkg has its work folders and the package in there.
mkdir "$dest/source/packaging"
find packaging -maxdepth 1 -type f ! -name '*.pkg.tar*' -exec cp -t "$dest/source/packaging" -- {} +
cp packaging/install.sh "$dest/install.sh"
chmod 755 "$dest/install.sh"
python3 packaging/notices.py "$dest/licenses"
"$dest/reyremote" --check-bundle
(cd "$dest"; find . -type f ! -name MANIFEST.sha256 -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > MANIFEST.sha256)
tar -czf "dist/$name.tar.gz" -C "$work" "$name"
(cd dist; sha256sum "$name.tar.gz" > "$name.tar.gz.sha256")
printf 'Created dist/%s.tar.gz\n' "$name"
