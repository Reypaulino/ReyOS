#!/bin/bash
# Auto-snapshot before any system upgrade -- closes the rolling-release
# trust gap vs. atomic distros without a full immutable-image rewrite.
# Runs PreTransaction (before, not after) on purpose -- a rollback target
# needs the pre-update state, not the just-broken one.
#
# The work is in reyos-snapshots: on btrfs installs (the default since
# 2026-10-17) it keeps the last two automatic snapshots, frees space first
# when the disk is short, and adds a boot entry per snapshot; with Timeshift
# set up by hand in rsync mode it takes one snapshot as before; with
# Timeshift not set up at all it does nothing.
#
# Only ReyOS apps in the update: no snapshot. They can't stop the computer from
# starting, and there are only two automatic snapshots: small app updates would
# push out the one from before the last system update. The names are listed one
# by one, so a package that isn't here (Arch's, or ReyOS's own boot, login and
# desktop setup) always gets its snapshot. pacman gives the names on stdin.
#
# Must never block a real update over snapshot failure: a pacman
# PreTransaction hook that exits non-zero aborts the whole transaction.
# A repair (reyos-fix.sh) installs packages again: another snapshot would
# push out the last one from before the trouble.
APPS=" reyos-browser reyos-calamares reyos-calamares-core reyos-connect
 reyos-control-center reyos-control-center-engine reyos-control-center-gui
 reyos-device-preview reyos-distrobox-gui reyos-file-explorer reyos-icons
 reyos-installer-engine reyos-looks reyos-package-manager reyos-reader
 reyos-remote reyos-screenshot reyos-shortcuts-cheatsheet reyos-term reyos-terminal
 reyos-themes reyos-update-channel reyos-update-notifier reyos-wallpapers
 reyos-welcome "
APPS=${APPS//$'\n'/}

names=()
[ -t 0 ] || mapfile -t names

# Nothing of it is installed yet: an app being installed, not an update.
only_new() {
  [[ ${#names[@]} -gt 0 && " ${names[*]} " != *"  "* ]] && pacman -Qq pacman > /dev/null 2>&1 &&
    [ -z "$(pacman -Qq -- "${names[@]}" 2>/dev/null)" ]
}

only_apps() {
  local name
  [ "${#names[@]}" -gt 0 ] || return 1
  for name in "${names[@]}"; do
    [[ $name == reyos-* && $APPS == *" $name "* ]] || return 1
  done
}

[ -z "${REYOS_SKIP_SNAPSHOT:-}" ] || exit 0
if only_new; then
  :
elif only_apps; then
  echo "Only ReyOS apps are updated: no snapshot needed."
else
  /usr/share/reyos/bin/reyos-snapshots pre-update
fi
exit 0
