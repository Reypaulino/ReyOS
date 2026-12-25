#!/bin/bash
# ReyOS desktop setup — triggered by reyos-welcome on exit (not an
# independent autostart entry — that used to run concurrently with
# Welcome and race it for the same Plasma config file, the root cause
# of the panel/shortcuts clobbering bugs). Idempotent via a marker file
# since Welcome can trigger this on every exit, not just the first one.
MARKER="$HOME/.config/reyos-branding-applied"
# Existing marker files must not block a corrected ReyOS visual identity.
BRANDING_VERSION="midnight-copper-6"
PANEL_EDIT_MARKER="$HOME/.config/reyos-panel-editing-requested"
# --panels-only (System Tools > Fix a problem > Desktop): only the panels go
# back to ReyOS's layout; Look, wallpaper and shortcuts stay as they are.
[ "${1:-}" = --panels-only ] || { [ "$(cat "$MARKER" 2>/dev/null)" = "$BRANDING_VERSION" ] && exit 0; }

CONFIG_FILE="$HOME/.config/plasma-org.kde.plasma.desktop-appletsrc"
mkdir -p "$HOME/.config"

apply_visual_identity() {
  plasma-apply-colorscheme ReyOS >/dev/null 2>&1 || true
  # Default pointer for a fresh account -- Copper is ReyOS's own default
  # Look. Control Center's applyLook() (reyos-control-center-gui) swaps this
  # to the matching ReyOS-<Look> theme on every later Look switch; this is
  # only the first-login seed. Guarded (not `|| true` on the whole line) so
  # a Dev VM/older reyos-looks build that predates the cursor themes doesn't
  # spam a confusing error -- silently skipped if not present yet.
  [ -d /usr/share/icons/ReyOS-Copper ] && plasma-apply-cursortheme ReyOS-Copper >/dev/null 2>&1
  kwriteconfig6 --file kdeglobals --group KDE --key LookAndFeelPackage org.reyos.desktop
  # LookAndFeelPackage above is informational only -- it doesn't make Plasma
  # actually apply that package's bundled defaults, including its icon theme.
  # Confirmed live: without this, [Icons] Theme is never set at all, so Kickoff
  # and every other icon consumer falls back to whatever Plasma's compiled-in
  # default is instead of ReyOS branding.
  kwriteconfig6 --file kdeglobals --group Icons --key Theme ReyOS
  # Plasma theme (panel-background.svg etc), separate from the color scheme
  # and LookAndFeel package above. Ships only widgets/panel-background.svg +
  # solid/widgets/panel-background.svg (rounded, Midnight Copper, flat
  # translucent fill -- no blur); everything else silently falls back to
  # Breeze, confirmed live (buttons/dialogs/etc render normally).
  kwriteconfig6 --file kdeglobals --group Theme --key name ReyOS
  kbuildsycoca6 --noincremental >/dev/null 2>&1 || true
}

restart_plasmashell_for_icons() {
  # A running plasmashell process doesn't re-resolve icons just because the
  # config file changed underneath it -- confirmed the same way Control
  # Center's theme switch needed a restart (see reyos-control-center-gui's
  # applyLookAndFeel()). Do this last, after the panel layout below has
  # already been built and verified -- restarting plasmashell any earlier
  # was tried first and broke the panel-layout qdbus scripting further down
  # (icontasks' launchers list came back empty), presumably because the
  # freshly-restarted plasmashell's PlasmaShell DBus interface wasn't fully
  # ready yet even though the process itself was already running.
  kquitapp6 plasmashell >/dev/null 2>&1 || true
  kstart plasmashell >/dev/null 2>&1 &
  disown
  for _ in $(seq 1 30); do
    pgrep -x plasmashell >/dev/null 2>&1 && break
    sleep 1
  done
  sleep 2
}

apply_wallpaper() {
  qdbus6 org.kde.plasmashell /PlasmaShell org.kde.PlasmaShell.evaluateScript '
  var d = desktops();
  for (i = 0; i < d.length; i++) {
      d[i].wallpaperPlugin = "org.kde.slideshow";
      d[i].currentConfigGroup = ["Wallpaper", "org.kde.slideshow", "General"];
      d[i].writeConfig("SlidePaths", ["/usr/share/backgrounds/reyos/"]);
      d[i].writeConfig("SlideInterval", 1800);
  }
  ' >/dev/null 2>&1
  # Lock screen keeps the single branded (logo) image rather than the
  # slideshow — recognizable branding matters more there than variety.
  # Lock screen wallpaper is a separate config from the desktop wallpaper
  # above (kscreenlockerrc, not plasma-org.kde.plasma.desktop-appletsrc) and
  # was never set anywhere — confirmed via kreadconfig6 returning empty on a
  # live install, so the greeter fell back to KDE's stock default background
  # instead of ReyOS's. No running-session API for this one; it's a plain
  # config write.
  kwriteconfig6 --file kscreenlockerrc --group Greeter --group Wallpaper --group org.kde.image --group General --key Image "file:///usr/share/backgrounds/reyos-wallpaper.jpg"
}

apply_virtual_desktops() {
  kwriteconfig6 --file kwinrc --group Desktops --key Number 5
  kwriteconfig6 --file kwinrc --group Desktops --key Rows 1
  # `KWin reconfigure` does NOT re-read Desktops/Number for an already-running
  # session -- confirmed directly: count stayed at 1 even right after a manual
  # reconfigure call. VirtualDesktopManager.count is read-only over D-Bus;
  # Number is only consulted by KWin at its own startup. The only way to grow
  # a *live* session is to explicitly create each missing desktop.
  local current
  current=$(qdbus6 org.kde.KWin /VirtualDesktopManager org.freedesktop.DBus.Properties.Get org.kde.KWin.VirtualDesktopManager count 2>/dev/null)
  current=${current:-1}
  while [ "$current" -lt 5 ]; do
    qdbus6 org.kde.KWin /VirtualDesktopManager org.kde.KWin.VirtualDesktopManager.createDesktop "$current" "Desktop $((current + 1))" >/dev/null 2>&1
    current=$((current + 1))
  done
}

apply_shortcuts() {
  # Trim shortcuts that overlap with Overview (Meta+W) or are rarely used,
  # to declutter the default keybinding set. Keeps the default field intact
  # (second value) so "Reset to Default" in the Shortcuts KCM still works —
  # only the active binding (first value) is cleared.
  local F=kglobalshortcutsrc
  kwriteconfig6 --file "$F" --group kwin --key "Activate Window Demanding Attention" "none,Meta+Ctrl+A,Activate Window Demanding Attention"
  kwriteconfig6 --file "$F" --group kwin --key "Edit Tiles" "none,Meta+T,Toggle Tiles Editor"
  kwriteconfig6 --file "$F" --group kwin --key "Expose" "none,Ctrl+F9\tMeta+F9,Toggle Present Windows (Current desktop)"
  kwriteconfig6 --file "$F" --group kwin --key "ExposeAll" "none,Launch (C)\tCtrl+F10\tMeta+F10,Toggle Present Windows (All desktops)"
  kwriteconfig6 --file "$F" --group kwin --key "ExposeClass" "none,Ctrl+F7\tMeta+F7,Toggle Present Windows (Window class)"
  kwriteconfig6 --file "$F" --group kwin --key "Grid View" "none,Meta+G,Toggle Grid View"
  kwriteconfig6 --file "$F" --group kwin --key "Kill Window" "none,Meta+Ctrl+Esc,Kill Window"
  kwriteconfig6 --file "$F" --group kwin --key "MoveMouseToCenter" "none,Meta+F6,Move Mouse to Center"
  kwriteconfig6 --file "$F" --group kwin --key "MoveMouseToFocus" "none,Meta+F5,Move Mouse to Focus"
  kwriteconfig6 --file "$F" --group kwin --key "view_actual_size" "none,Meta+0,Zoom to Actual Size"
  kwriteconfig6 --file "$F" --group kwin --key "view_zoom_in" "none,Meta++\tMeta+=,Zoom In"
  kwriteconfig6 --file "$F" --group kwin --key "view_zoom_out" "none,Meta+-,Zoom Out"
}

SHORTCUT_KEYS=(
  "Activate Window Demanding Attention" "Edit Tiles" "Expose" "ExposeAll"
  "ExposeClass" "Grid View" "Kill Window" "MoveMouseToCenter"
  "MoveMouseToFocus" "view_actual_size" "view_zoom_in" "view_zoom_out"
)

shortcuts_still_bound() {
  # kglobalaccel loads its bindings into memory early in session bootstrap,
  # before this script runs — the same class of race as the panel layout.
  # `KWin reconfigure` can write kglobalaccel's still-bound in-memory state
  # back over our on-disk changes for some keys (confirmed: Expose stuck,
  # but Grid View/Kill Window/MoveMouseToCenter silently reverted). Verify
  # what's actually on disk after reconfigure rather than trusting the write.
  for k in "${SHORTCUT_KEYS[@]}"; do
    case "$(kreadconfig6 --file kglobalshortcutsrc --group kwin --key "$k")" in
      none,*) ;;
      *) return 0 ;;
    esac
  done
  return 1
}

apply_panel_layout() {
  # Use Plasma's stable scripting API; saved containment IDs vary per user and
  # caused fresh installs to restore the legacy panel template.
  qdbus6 org.kde.plasmashell /PlasmaShell org.kde.PlasmaShell.evaluateScript 'var e=panels(); for(var p=e.length-1;p>=0;--p){e[p].remove();} '"$(cat /usr/share/reyos/panels/top-panel.js)"' var b=new Panel; b.location="bottom"; b.height=40; b.floating=false; b.immutability=3; var l=b.addWidget("org.kde.plasma.kickoff"); l.currentConfigGroup=["General"]; l.writeConfig("icon","reyos-launcher"); var it=b.addWidget("org.kde.plasma.icontasks"); it.currentConfigGroup=["General"]; it.writeConfig("launchers","applications:systemsettings.desktop,applications:org.kde.discover.desktop,applications:reyos-control-center.desktop,applications:reyos-browser.desktop,applications:com.reyos.FileExplorer.desktop,applications:com.reyos.Terminal.desktop"); b.addWidget("org.reyos.workspacedots");' >/dev/null 2>&1
}

apply_panel_opacity() {
  # opacityMode isn't reliably settable through PlasmaShell's scripting API
  # (panel.opacityMode = ... accepts the write with no error, read-back even
  # confirms it in the same script session, but it never reaches this config
  # file and the live render never changes) -- confirmed by direct testing,
  # unlike height/location/widget configs which do persist through scripting.
  # Write the containment-level key directly instead, same as apply_shortcuts()
  # already does for kglobalshortcutsrc.
  #
  # Known limitation, not fixed here: the top panel (location=3/TopEdge)
  # never renders panel-background.svg's rounded corners regardless of
  # content -- confirmed by testing a bare single-widget top panel with no
  # systemtray. Only the bottom panel (location=4/BottomEdge) does. This is
  # a Plasma 6.7.5 platform bug (matches the class of upstream reports around
  # floating-panel corner/mask rendering, e.g. bugs.kde.org #454467), not
  # something wrong in ReyOS's own panel-background.svg -- the identical
  # file renders correctly the moment the same content is on the bottom
  # panel. Left as-is per explicit product decision: keep both panels,
  # accept the top one stays square.
  local id
  for id in $(awk '/^\[Containments\]\[[0-9]+\]$/{gsub(/[^0-9]/,"",$0); id=$0} /^location=[34]$/{print id}' "$CONFIG_FILE"); do
    kwriteconfig6 --file plasma-org.kde.plasma.desktop-appletsrc --group Containments --group "$id" --group General --key opacityMode Translucent
    # Flat bars, edge to edge: Plasma 6 ignores panel.floating=false from the
    # layout script (the dock still came up floating, smaller and inset --
    # seen in the VM 2026-12-21), so write it where Plasma keeps it, before
    # the plasmashell restart at the end.
    kwriteconfig6 --file plasmashellrc --group PlasmaViews --group "Panel $id" --key floating 0
  done
}

apply_window_decoration() {
  # ReyOS's own Aurorae theme (usr/share/aurorae/themes/ReyOS) -- rounded
  # corners, slim 2px side/bottom border, thin copper rim on the active
  # window, matching the panel's own flat Midnight Copper language. Unlike
  # kdeglobals' color scheme, KWin doesn't pick up a new decoration just
  # because kwinrc changed underneath it -- `KWin reconfigure` (used
  # elsewhere in this script for kglobalshortcutsrc) does reliably reload
  # the decoration too, confirmed live, no plasmashell restart needed for
  # this part.
  kwriteconfig6 --file kwinrc --group org.kde.kdecoration2 --key library org.kde.kwin.aurorae
  kwriteconfig6 --file kwinrc --group org.kde.kdecoration2 --key theme __aurorae__svg__ReyOS
  kwriteconfig6 --file kwinrc --group org.kde.kdecoration2 --key BorderSize BorderTiny
  # KSvg (Aurorae's FrameSvg backend) caches parsed element geometry at
  # ~/.cache/ksvg-elements and does not invalidate it just because
  # decoration.svg's content changed on disk -- confirmed live, a stale
  # cache here silently keeps rendering the previous decoration.svg's
  # colors/shape forever, reconfigure alone does not fix it. Only matters
  # on a re-branding pass (an already-used account); harmless no-op on a
  # brand new one with no cache yet.
  rm -rf "$HOME/.cache/ksvg-elements"
  qdbus6 org.kde.KWin /KWin org.kde.KWin.reconfigure >/dev/null 2>&1 || true
}

unlock_panel_layout() {
  qdbus6 org.kde.plasmashell /PlasmaShell org.kde.PlasmaShell.evaluateScript 'var e=panels(); for (var p=0; p<e.length; p++) { e[p].immutability=1; }' >/dev/null 2>&1
  # reyos-edit-mode-guard.service polls editMode and forces it back off every
  # 0.3s regardless of immutability, so unlocking immutability alone still
  # leaves Plasma's Edit Mode toggle non-functional -- only stop the guard
  # here, tied to this explicit opt-in, not unconditionally on every boot.
  systemctl --user disable --now reyos-edit-mode-guard.service >/dev/null 2>&1
}

# Wait for Plasma's own first-run bootstrap to write a default panel before
# we touch the file at all.
for _ in $(seq 1 60); do
  [ -f "$CONFIG_FILE" ] && grep -q 'plugin=org\.kde\.panel' "$CONFIG_FILE" 2>/dev/null && break
  sleep 1
done
touch "$CONFIG_FILE"

if [ "${1:-}" = --panels-only ]; then
  built=1
  for attempt in $(seq 1 5); do
    # Otherwise the old panels would pass the check below.
    apply_panel_layout || { sleep 3; continue; }
    sleep 6
    panel_count=$(awk 'BEGIN{RS="";FS="\n"} $1 ~ /^\[Containments\]\[[0-9]+\]$/ && /plugin=org\.kde\.panel/ {n++} END{print n+0}' "$CONFIG_FILE")
    if grep -q 'plugin=org.reyos.workspacedots' "$CONFIG_FILE" && [ "$panel_count" -eq 2 ]; then built=0; break; fi
  done
  apply_panel_opacity
  [ -f "$PANEL_EDIT_MARKER" ] && unlock_panel_layout
  cat /usr/share/reyos/panels/top-panel.version > "$HOME/.config/reyos-top-panel-version" 2>/dev/null
  # The caller restarts the panel.
  exit "$built"
fi

apply_wallpaper
apply_visual_identity
apply_virtual_desktops


# Confirmed on a fresh boot: retrying this exact sequence didn't help — only
# Expose stayed unbound, all the rest kept reverting on every single attempt,
# not just intermittently. That points to `KWin reconfigure` itself being
# what clobbers the write (KWin re-asserting kglobalaccel's own in-memory
# defaults back to disk), not a one-off timing race — retrying a
# deterministic clobber just reproduces it every time. Dropping the
# reconfigure call entirely: the on-disk file is what matters for every
# future login (this user's next session, and every other user), so we
# don't need this session to reflect it live. One retry kept as a cheap
# safety net in case the write itself intermittently loses a race with
# something else touching the file, without the deterministic clobber step.
for attempt in $(seq 1 2); do
  apply_shortcuts
  sleep 1
  shortcuts_still_bound || break
done

# Timing alone (fixed sleep, or even a file-stability check) isn't reliable
# here — Plasma writes this config in a burst of several passes during its
# own bootstrap, spaced unpredictably under load, and any later pass in
# that burst can silently clobber our appended containments no matter how
# long we wait first. Verify-and-retry instead of guessing timing: apply
# the layout, wait for it to settle, then check it's actually still there;
# if Plasma clobbered it, reapply. Bounded retries so a genuinely broken
# environment still exits instead of looping forever.
#
# Checking a marker widget's presence alone isn't enough either — confirmed
# a run where our content was present AND a stray orphan default panel also
# existed alongside it (3 panel containments instead of 2), left over from
# Plasma re-bootstrapping a default panel during one of the retry cycles'
# plasmashell restarts. Require the exact count too, not just presence.
# The ReyOS Workspace Dots widget is the marker for the modern default layout.
for attempt in $(seq 1 5); do
  apply_panel_layout
  sleep 6
  panel_count=$(awk 'BEGIN{RS="";FS="\n"} $1 ~ /^\[Containments\]\[[0-9]+\]$/ && /plugin=org\.kde\.panel/ {n++} END{print n+0}' "$CONFIG_FILE")
  if grep -q 'plugin=org.reyos.workspacedots' "$CONFIG_FILE" 2>/dev/null && [ "$panel_count" -eq 2 ]; then
    break
  fi
done

apply_panel_opacity
apply_window_decoration
[ -f "$PANEL_EDIT_MARKER" ] && unlock_panel_layout
restart_plasmashell_for_icons
# The top bar is now current; reyos-top-panel-autoupdate.sh only acts on later layout versions
cat /usr/share/reyos/panels/top-panel.version > "$HOME/.config/reyos-top-panel-version" 2>/dev/null
printf '%s\n' "$BRANDING_VERSION" > "$MARKER"
