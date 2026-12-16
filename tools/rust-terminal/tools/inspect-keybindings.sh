#!/bin/bash
# Read-only inspection. Never change KGlobalAccel settings from this tool.
set -eu
cfg="${XDG_CONFIG_HOME:-$HOME/.config}/kglobalshortcutsrc"
for file in /usr/share/kglobalaccel/*konsole*.desktop /usr/share/applications/*konsole*.desktop /usr/local/share/applications/*konsole*.desktop; do
  [ -f "$file" ] || continue
  printf '\n%s\n' "$file"
  grep -E '^(Name|Exec|X-KDE-Shortcuts|Actions)=' "$file" || true
done
if [ -r "$cfg" ]; then
  awk '/^\[/{show=(tolower($0) ~ /konsole|terminal/)} show {print}' "$cfg"
fi
printf '\nReview the ReyOS Shortcuts (Meta+/) list and KDE default terminal setting before migration.\n'
