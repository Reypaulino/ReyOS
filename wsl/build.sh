#!/usr/bin/env bash
# ReyOS WSL — build.sh
#
# Builds ReyOS-WSL-<version>-x86_64.wsl from scratch via pacstrap.
#
# Run as root on any Arch system, or in a container:
#   docker run --rm --privileged -v "$PWD:/src:ro" -v /dev/shm/wsl:/work \
#     -e REYOS_WSL_WORK=/work/w -e REYOS_WSL_OUT=/work/out archlinux:latest \
#     sh -c 'pacman -Syu --noconfirm arch-install-scripts && /src/wsl/build.sh'
# Packages come from wsl/pacman.conf (ReyOS's signed repo + Arch), which is
# also what the image ships. See docs/wsl.md "Build process".
#
# Usage: sudo ./build.sh [version]
#   version defaults to today's date (YYYY.MM.DD), matching reyos-iso.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VERSION="${1:-$(date +%Y.%m.%d)}"

WORK="${REYOS_WSL_WORK:-$HOME/reyos-build/wsl-work}"
ROOTFS="$WORK/rootfs"
OUT="${REYOS_WSL_OUT:-$HOME/reyos-build/wsl-out}"
ARTIFACT="$OUT/ReyOS-WSL-${VERSION}-x86_64.wsl"

# --- guardrails ------------------------------------------------------------
if [ "$(id -u)" -ne 0 ]; then
    echo "Run as root (sudo ./build.sh)." >&2
    exit 1
fi

for tool in pacstrap arch-chroot tar sha256sum; do
    command -v "$tool" &>/dev/null || { echo "Missing required tool: $tool (install arch-install-scripts)" >&2; exit 1; }
done

CONF="$SCRIPT_DIR/pacman.conf"
KEY="$SCRIPT_DIR/../reyos-iso/airootfs/usr/share/reyos/reyos-signing-key.asc"
KEY_ID=9A17D49EE3929AC6402337FA66E4085621026272
MIRROR='Server = https://geo.mirror.pkgbuild.com/$repo/os/$arch'
[ -f "$CONF" ] && [ -f "$KEY" ] || { echo "Missing $CONF or $KEY" >&2; exit 1; }

echo "== ReyOS WSL build $VERSION =="
echo "work:     $WORK"
echo "rootfs:   $ROOTFS"
echo "artifact: $ARTIFACT"

# --- clean known WSL build paths only (never anything outside $WORK/$OUT) --
cleanup_mounts() {
    # Generic on purpose: catches pacstrap's own /dev,/proc,/sys binds AND
    # the reyos-local bind-mount below, in reverse-mount order, however far
    # the script got before failing.
    local m
    while read -r m; do
        [ -n "$m" ] && umount -R "$m" 2>/dev/null || true
    done < <(findmnt -R -o TARGET -n "$ROOTFS" 2>/dev/null | tac)
}
trap cleanup_mounts EXIT

cleanup_mounts
rm -rf "$ROOTFS"
mkdir -p "$ROOTFS" "$OUT"

# arch-chroot warns "$ROOTFS is not a mountpoint" and, without this, pacman's
# disk-space check inside the chroot can't resolve the cache dir's mount
# boundary at all — every download fails with "could not determine cachedir
# mount point" / "not enough free disk space" regardless of actual free
# space. Bind-mounting the rootfs onto itself gives it a real mount boundary
# pacman can look up. Confirmed via a real failing build + real fix on the
# ReyOS Dev VM 2026-09-02 — this is not a defensive guess.
mount --bind "$ROOTFS" "$ROOTFS"

# --- bootstrap base userspace -----------------------------------------------
# `base` (Arch's own meta-package) deliberately excludes the `linux` kernel
# package — WSL supplies its own kernel, so we never pull one in here.
# reyos-terminal is the one reyos-* package that makes sense without a desktop.
mapfile -t MINIMAL_PKGS < <(grep -vE '^\s*#|^\s*$' "$SCRIPT_DIR/package-lists/minimal.txt")
pacman-key --init
pacman-key --populate archlinux
pacman-key --add "$KEY"
pacman-key --lsign-key "$KEY_ID"
echo "$MIRROR" > "$WORK/mirrorlist"
sed "s|/etc/pacman.d/mirrorlist|$WORK/mirrorlist|" "$CONF" > "$WORK/pacman.conf"
# -G: don't copy this machine's keyring (see "identity" below)
pacstrap -C "$WORK/pacman.conf" -G -M -c "$ROOTFS" base "${MINIMAL_PKGS[@]}" reyos-terminal

install -Dm644 "$CONF" "$ROOTFS/etc/pacman.conf"
echo "$MIRROR" > "$ROOTFS/etc/pacman.d/mirrorlist"
install -Dm644 "$KEY" "$ROOTFS/usr/share/reyos/reyos-signing-key.asc"

# --- ReyOS branding + WSL configuration overlay -----------------------------
# os-release is a symlink into /usr/lib, which package updates overwrite
rm -f "$ROOTFS/etc/os-release"
cp -a --no-preserve=ownership "$SCRIPT_DIR/rootfs/." "$ROOTFS/"
chmod 755 "$ROOTFS/usr/local/bin/"*
install -Dm644 "$SCRIPT_DIR/wsl.conf" "$ROOTFS/etc/wsl.conf"
install -Dm755 "$SCRIPT_DIR/first-run/reyos-wsl-init.sh" "$ROOTFS/usr/local/bin/reyos-wsl-init"
install -d -m755 "$ROOTFS/usr/share/reyos-wsl/package-lists"
cp "$SCRIPT_DIR/package-lists/"*.txt "$ROOTFS/usr/share/reyos-wsl/package-lists/"
install -d -m755 "$ROOTFS/var/lib/reyos-wsl"

# --- locale -------------------------------------------------------------
echo "en_US.UTF-8 UTF-8" > "$ROOTFS/etc/locale.gen"
arch-chroot "$ROOTFS" locale-gen
echo "LANG=en_US.UTF-8" > "$ROOTFS/etc/locale.conf"
echo "reyos" > "$ROOTFS/etc/hostname"

# --- shrink + reset host-specific identity ----------------------------------
# (not `pacman -Scc` — it prompts for confirmation even with --noconfirm on
# this pacman version; a direct rm is simpler and always non-interactive)
rm -f "$ROOTFS/etc/machine-id"
# pacman's keyring holds a secret signing key: every install makes its own on
# first run (reyos-wsl-init), so it must not ship in a public image.
rm -rf "$ROOTFS/etc/pacman.d/gnupg"
rm -rf "$ROOTFS"/var/log/*.log "$ROOTFS"/var/cache/pacman/pkg/* "$ROOTFS"/var/lib/pacman/sync/*

cleanup_mounts
trap - EXIT

# --- package artifact --------------------------------------------------
tar --numeric-owner --xattrs -C "$ROOTFS" -czf "$ARTIFACT" .
(cd "$OUT" && sha256sum "${ARTIFACT##*/}" | tee "$ARTIFACT.sha256")

echo
echo "== done =="
echo "$ARTIFACT"
echo "Install per docs/wsl.md — this only builds the artifact, it does not install/register it."
