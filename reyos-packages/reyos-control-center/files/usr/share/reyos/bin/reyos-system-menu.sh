#!/bin/bash
#
# ReyOS System Tools - terminal quick-launcher for system care, updates,
# network, and disk utilities. Adapted from a personal dev-machine tool;
# trimmed to remove anything tied to one person's own infrastructure
# (hardcoded passwords, a specific Raspberry Pi, a curated personal app
# list) so it's safe to ship to every real ReyOS install.

# Count UTF-8 frame and section characters as characters even on a bare tty.
export LC_ALL=C.utf8

# Accent tracks the active Look (Control Center > Looks), read fresh on every
# launch -- kdeglobals only carries a real Colors:Selection value after
# plasma-apply-colorscheme has run at least once, so this falls back to the
# copper default (201,121,50) for the pre-branding case, same fallback used
# by every GUI app's own _reyos_accent_color().
_accent_rgb=$(kreadconfig6 --file kdeglobals --group Colors:Selection --key DecorationFocus 2>/dev/null)
if [[ "$_accent_rgb" =~ ^[0-9]+,[0-9]+,[0-9]+$ ]]; then
  IFS=',' read -r _ar _ag _ab <<< "$_accent_rgb"
else
  _ar=201; _ag=121; _ab=50
fi
# YLW is a lightened variant of the accent (prompts/attention need more
# contrast against the dark background than a plain border does) -- offsets
# below match copper's own CYN->YLW delta (+39,+59,+56), clamped to 255.
_ylr=$(( _ar + 39 > 255 ? 255 : _ar + 39 ))
_ylg=$(( _ag + 59 > 255 ? 255 : _ag + 59 ))
_ylb=$(( _ab + 56 > 255 ? 255 : _ab + 56 ))
CYN=$'\033[1;38;2;'"${_ar};${_ag};${_ab}"$'m'    # active-Look accent: borders and system actions
YLW=$'\033[1;38;2;'"${_ylr};${_ylg};${_ylb}"$'m'  # lightened accent: prompts and attention
GRN=$'\033[0;38;2;154;216;174m'    # success
RED=$'\033[0;38;2;237;90;90m'     # warning/error
WHT=$'\033[1;38;2;255;243;230m'   # ivory heading
DIM=$'\033[2;38;2;215;193;170m'    # warm muted detail
RST=$'\033[0m'

# The Linux console uses a fixed palette and a limited glyph set.
if [[ $TERM == linux ]]; then
  CYN=$'\033[36m'; YLW=$'\033[1;36m'
  GRN=$'\033[32m'; RED=$'\033[1;31m'
  WHT=$'\033[1;37m'; DIM=$'\033[37m'
fi
FRAME_SGR=${CYN#$'\033['}; FRAME_SGR=${FRAME_SGR%m}

# This file as it was when the menu started, to notice when an update replaces it.
MENU_FILE=$(readlink -f -- "${BASH_SOURCE[0]}")
menu_file_id() { stat -c '%d:%i:%Y:%s' -- "$MENU_FILE" 2>/dev/null; }
MENU_FILE_ID=$(menu_file_id)

# In a terminal of its own, so that everything an option shows can be drawn
# inside the menu's border (see reyos-frame). Not on the plain text screen
# (Ctrl+Alt+F3): what repairs the login screen there needs the real one.
if [ "${REYOS_FRAME:-}" != "$(tty)" ]; then
  unset REYOS_FRAME
  _frame=${MENU_FILE%/*}/reyos-frame
  if [ -t 0 ] && [ -t 1 ] && [[ $TERM != linux ]] && [ -x "$_frame" ] && command -v python3 >/dev/null; then
    exec "$_frame" bash "$MENU_FILE"
  fi
fi

STAT_ROW=0     # zero-indexed row where stats start -- computed fresh in draw_menu()
STATS_PID=""   # background live-stats loop, running only while the menu waits for input
PROMPT_ROW=0   # zero-indexed row of the in-menu input field -- computed fresh in draw_menu()
PROMPT_COL=19  # column immediately after "  Select option: "

SUDO_READY=0
SUDO_KEEPALIVE_PID=""
ensure_sudo() {
  [ "$SUDO_READY" -eq 1 ] && return 0
  if ! sudo -n true 2>/dev/null; then
    printf "  ${YLW}Sudo password required for this action.${RST}\n"
    sudo -v || { printf "  ${RED}Authentication failed.${RST}\n"; return 1; }
  fi
  # keep the sudo credential cache alive for the rest of the session so
  # later actions (updates, system care, permissions, reboot...)
  # don't prompt again
  ( while kill -0 "$$" 2>/dev/null; do sudo -n true 2>/dev/null; sleep 60; done ) < /dev/null > /dev/null 2>&1 &
  disown
  SUDO_KEEPALIVE_PID=$!
  SUDO_READY=1
}

# `sysctl -w` only changes live kernel state -- persist the same value to a
# sysctl.d drop-in so it survives reboot instead of silently reverting.
persist_swappiness() {
  printf 'vm.swappiness=%s\n' "$1" | sudo tee /etc/sysctl.d/99-reyos-swappiness.conf > /dev/null
}

# "Updates available" in the menu's title row. The check runs in the background
# and leaves the number of updates, Flatpak apps too, in UPDATES_FILE, which
# counts until packages, Flatpaks or the update channel change, and is looked up
# again after 30 minutes.
UPDATES_FILE="${XDG_CACHE_HOME:-$HOME/.cache}/reyos/tools-updates"
UPDATES_PACMAN_DB=/var/lib/pacman/local
UPDATES_MIRRORS=/etc/pacman.d/reyos-mirrorlist
# Flatpak touches these at every change.
UPDATES_FLATPAK=/var/lib/flatpak/.changed
UPDATES_FLATPAK_USER="${XDG_DATA_HOME:-$HOME/.local/share}/flatpak/.changed"
updates_file_current() {
  [ -f "$UPDATES_FILE" ] && [ ! "$UPDATES_PACMAN_DB" -nt "$UPDATES_FILE" ] &&
    [ ! "$UPDATES_MIRRORS" -nt "$UPDATES_FILE" ] &&
    [ ! "$UPDATES_FLATPAK" -nt "$UPDATES_FILE" ] && [ ! "$UPDATES_FLATPAK_USER" -nt "$UPDATES_FILE" ]
}
# Flatpak apps with an update, the user's and the system's. Returns 1 when one
# of the two couldn't be checked.
flatpak_waiting() {
  local scope names rc=0
  command -v flatpak > /dev/null || return 0
  for scope in --user --system; do
    names=$(timeout 90 flatpak remote-ls "$scope" --updates --app --columns=name 2>/dev/null) || rc=1
    grep . <<< "$names" | sort -u | sed 's/$/ (Flatpak app)/'
  done
  return "$rc"
}
# checkupdates deletes "$CHECKUPDATES_DB/db.lck" without quotes, so its folder
# is only used with a plain path.
updates_path_ok() { [[ $UPDATES_FILE =~ ^/[A-Za-z0-9/._@+-]+$ ]] && mkdir -p "${UPDATES_FILE%/*}" 2>/dev/null; }
# Prints the updates and keeps their number for the title row; returns 0 with
# updates, 2 without, 1 when the check failed (as checkupdates does).
# Arguments: flock's, for when another check is running.
run_update_check() (
  exec 9> "$UPDATES_FILE.lock" && flock "$@" 9 || exit 1
  # An own database: another checkupdates would remove this one's lock. One
  # left by a check that was cut off is nobody's, since we hold the flock.
  export CHECKUPDATES_DB="$UPDATES_FILE.db"
  rm -f -- "$CHECKUPDATES_DB/db.lck"
  # Another channel can have older package lists, which pacman wouldn't take
  # over newer ones (as in reyos-channel): make the ones here look old.
  if [ "$UPDATES_MIRRORS" -nt "$UPDATES_FILE.start" ]; then
    for db in "$CHECKUPDATES_DB"/sync/*.db; do
      [ ! -e "$db" ] || touch -d 2000-01-01 "$db" || exit 1
    done
  fi
  # The result is dated from before the check: packages that change meanwhile
  # make it outdated.
  touch "$UPDATES_FILE.start" || exit 1
  list=$(timeout 120 checkupdates --nocolor 2>/dev/null); rc=$?
  case $rc in
    0|2) ;;
    *) touch "$UPDATES_FILE.failed"; exit 1 ;;
  esac
  rm -f -- "$UPDATES_FILE.noflatpak"
  list=$(printf '%s\n' "$list"; flatpak_waiting || touch "$UPDATES_FILE.noflatpak")
  list=$(grep . <<< "$list")   # no empty lines
  count=$(grep -c . <<< "$list")
  if [ "$count" -gt 0 ]; then rc=0; else rc=2; fi
  rm -f -- "$UPDATES_FILE.failed"
  echo "$count" > "$UPDATES_FILE.new" && touch -r "$UPDATES_FILE.start" "$UPDATES_FILE.new" &&
    mv -f -- "$UPDATES_FILE.new" "$UPDATES_FILE"
  [ -z "$list" ] || printf '%s\n' "$list"
  exit "$rc"
)
start_update_check() {
  is_live_session && return
  updates_path_ok || return
  updates_file_current && [ -n "$(find "$UPDATES_FILE" -mmin -30 2>/dev/null)" ] && return
  # No connection a moment ago: not again at every return to the menu.
  [ -n "$(find "$UPDATES_FILE.failed" -newermt '-60 seconds' 2>/dev/null)" ] && return
  run_update_check -n < /dev/null > /dev/null 2>&1 &
  disown
}
# The last line shows that the new file has been written completely.
menu_was_updated() {
  local now
  now=$(menu_file_id)
  [ -n "$now" ] && [ "$now" != "$MENU_FILE_ID" ] && [ "$(tail -n 1 -- "$MENU_FILE" 2>/dev/null)" = "# End of the menu." ]
}
# An update replaced this menu: start the new one in its place.
reopen_if_updated() {
  menu_was_updated || return
  if ! bash -n "$MENU_FILE" 2>/dev/null; then
    MENU_FILE_ID=$(menu_file_id)   # damaged: stay here, and stop offering it
    return
  fi
  [ -n "$SUDO_KEEPALIVE_PID" ] && kill "$SUDO_KEEPALIVE_PID" 2>/dev/null
  exec bash "$MENU_FILE"
}
pkg_check_updates() {
  if updates_path_ok; then run_update_check -w 320; else checkupdates 2>/dev/null; fi
}
# /run/archiso/airootfs no longer exists on current archiso builds; the boot
# command line is the reliable live-session marker (same check as Control Center).
is_live_session() { grep -qE 'archisobasedir=|archisolabel=' /proc/cmdline; }
pkg_full() {
  if is_live_session; then
    printf "  ${YLW}Updates are disabled in the live session. Install ReyOS first, then update the installed system.${RST}\n"
    return 2
  fi
  # Through the update channel: on Stable that also keeps Arch packages on the
  # tested snapshot, which a plain pacman -Syu doesn't. --yes (this menu item
  # is the confirmation) runs it as a system service, so closing the terminal
  # or a desktop restart mid-update can't stop it half-way.
  if [ -x /usr/bin/reyos-channel ]; then
    sudo -n /usr/bin/reyos-channel upgrade --yes
  else
    sudo -n /usr/bin/pacman -Syu --noconfirm
  fi
}
# Only ReyOS apps; the rest of the system stays as it is.
pkg_reyos_apps() {
  if is_live_session; then
    printf "  ${YLW}Updates are disabled in the live session. Install ReyOS first, then update the installed system.${RST}\n"
    return 2
  fi
  if ! reyos-channel help 2>/dev/null | grep -q 'reyos-channel apps '; then
    printf "  ${YLW}Install all updates once first: this needs a newer update tool.${RST}\n"
    return 2
  fi
  # Exact packaged sudoers rule; do not fall back to an interactive password
  # prompt (or a full system upgrade) if authorization is missing.
  sudo -n /usr/bin/reyos-channel apps --yes
}
pkg_cache_mb() { du -sm /var/cache/pacman/pkg 2>/dev/null | cut -f1; }
PKG_CACHE=/var/cache/pacman/pkg
CLEANUP_LOG="${XDG_STATE_HOME:-$HOME/.local/state}/reyos/cleanup.log"  # shared with Control Center
# Same list as PROTECTED_PKGS in reyos-admin: never removed as "unused".
is_system_package() {
  case $1 in
    reyos-*|base|linux|linux-lts|linux-zen|linux-hardened|linux-firmware|systemd|pacman|sudo|glibc|\
    filesystem|grub|efibootmgr|sddm|plasma-workspace|kwin|networkmanager|python|pyside6) return 0 ;;
  esac
  return 1
}
# "name<TAB>bytes" for every downloaded package
pkg_cache_list() {
  find "$PKG_CACHE" -maxdepth 1 -name '*.pkg.tar*' ! -name '*.sig' -printf '%f\t%s\n' 2>/dev/null | LC_ALL=C sort
}
pkg_clean() {
  local -a orphans todo names deleted=()
  local before after list_before list_after p name size kept=""
  before=$(pkg_cache_mb)
  list_before=$(pkg_cache_list)
  printf "\n  ${CYN}Looking for packages nothing needs anymore...${RST}\n"
  # Plain -R, one layer at a time: -s would also take dependencies that aren't
  # named here (maybe system ones), and -n would delete edited /etc files.
  for _ in {1..20}; do
    mapfile -t orphans < <(pacman -Qtdq 2>/dev/null)
    todo=(); kept=""
    for p in "${orphans[@]}"; do
      if is_system_package "$p"; then kept+=" $p"; else todo+=("$p"); fi
    done
    ((${#todo[@]})) || break
    mapfile -t names < <(pacman -Q -- "${todo[@]}" 2>/dev/null)
    printf "  Removing %d unused package(s): %s\n\n" "${#todo[@]}" "${todo[*]}"
    if ! sudo pacman -R --noconfirm -- "${todo[@]}"; then
      printf "\n  ${RED}Removing them failed -- see pacman's output above.${RST}\n"
      break
    fi
    for p in "${names[@]}"; do deleted+=("Deleted package: $p"); done
  done
  [ -n "$kept" ] && printf "  Kept, part of the system:%s\n" "$kept"
  ((${#deleted[@]} + ${#todo[@]})) || printf "  ${GRN}No unused packages to remove.${RST}\n"
  printf "\n  ${CYN}Deleting old package downloads (versions you no longer have installed)...${RST}\n\n"
  if sudo pacman -Sc --noconfirm; then
    after=$(pkg_cache_mb)
    printf "\n  ${GRN}Done.${RST} Old downloads: %s MB before, %s MB now (freed %s MB).\n" \
      "${before:-0}" "${after:-0}" "$(( ${before:-0} - ${after:-0} ))"
  else
    printf "\n  ${RED}Cleaning old downloads failed -- see pacman's output above.${RST}\n"
  fi
  list_after=$(pkg_cache_list)
  while IFS=$'\t' read -r name size; do
    [ -n "$name" ] && deleted+=("Deleted download: $name ($(( (size + 524288) / 1048576 )) MB)")
  done < <(LC_ALL=C comm -23 <(printf '%s\n' "$list_before") <(printf '%s\n' "$list_after"))
  if ((${#deleted[@]})); then
    printf "\n  ${CYN}Everything deleted (%d):${RST}\n" "${#deleted[@]}"
    printf '    %s\n' "${deleted[@]}"
    if mkdir -p "${CLEANUP_LOG%/*}" 2>/dev/null &&
       { printf '%s Terminal menu\n' "$(date '+%F %T')"; printf '  %s\n' "${deleted[@]}"; } 2>/dev/null >> "$CLEANUP_LOG"; then
      printf "  ${DIM}Saved in %s${RST}\n" "$CLEANUP_LOG"
    fi
  else
    printf "\n  ${GRN}Nothing was deleted.${RST}\n"
  fi
}
pkg_list_orphans() { pacman -Qtdq 2>/dev/null; }

UPDATE_STAMP="$HOME/.last_pkg_update"
UPDATE_INTERVAL_DAYS=3

# stty reads the tty driver's actual window size directly, more reliable
# than tput's terminfo/COLUMNS-based lookup, which can come back empty
# right when a terminal first spawns and $TERM/the pty geometry haven't
# been fully wired up yet (the same class of "script runs before the
# environment has settled" race hit elsewhere in this project). Retry
# briefly before falling back, rather than trusting a single blind read.
TERM_ROWS=0
TERM_COLS=0
read_term_size() {
  local out attempt
  for attempt in 1 2 3 4 5; do
    out=$(stty size 2>/dev/null)
    if [ -n "$out" ]; then
      TERM_ROWS=${out% *}
      TERM_COLS=${out#* }
      [ -n "$TERM_ROWS" ] && [ -n "$TERM_COLS" ] && return 0
    fi
    sleep 0.1
  done
  TERM_ROWS=$(tput lines 2>/dev/null)
  TERM_COLS=$(tput cols 2>/dev/null)
}

borders() {
  read_term_size
  TW=$TERM_COLS
  [ -z "$TW" ] && TW=80
  [ "$TW" -lt 60 ] && TW=60
  # One column of safety margin -- some terminal/font combinations render
  # box-drawing characters a hair wider than the reported cell width.
  TW=$((TW - 1))
  # Cap the box at a comfortable reading width instead of always
  # stretching to fill the terminal -- on a wide window this content
  # (menu labels, stats) is nowhere near wide enough to fill it, and an
  # uncapped box just leaves a huge empty gap before the right border on
  # every row, which reads as broken even though it's rendering exactly
  # as instructed.
  [ "$TW" -gt 78 ] && TW=78
  IW=$((TW - 4))
  LINE=$(printf '─%.0s' $(seq 1 $((TW - 2))))
  TOP="${CYN}┌${LINE}┐${RST}"
  MID="${CYN}├${LINE}┤${RST}"
  BOT="${CYN}└${LINE}┘${RST}"
}

row() { crow "$1"; }

crow() {
  local content="$1" visible
  visible=$(printf '%s' "$content" | sed 's/\x1b\[[0-9;]*m//g')
  # Wrap long paths and process names without losing their identifying text.
  if (( ${#visible} > IW )); then
    content=$visible
    while (( ${#content} > IW )); do
      printf '%s│%s %s %s│%s\n' "$CYN" "$RST" "${content:0:IW}" "$CYN" "$RST"
      content=${content:IW}
      ((LINE_COUNT+=1))
    done
    visible=$content
  fi
  printf '%s│%s %s%*s %s│%s\n' "$CYN" "$RST" "$content" "$((IW - ${#visible}))" "" "$CYN" "$RST"
  LINE_COUNT=$((LINE_COUNT + 1))
}

border_line() {
  printf '%s\n' "$1"
  LINE_COUNT=$((LINE_COUNT + 1))
}

gather_stats() {
  local u1 n1 sys1 i1 w1 x1 y1 u2 n2 sys2 i2 w2 x2 y2
  read -r _ u1 n1 sys1 i1 w1 x1 y1 _ < <(grep -m1 '^cpu ' /proc/stat)
  sleep 0.2
  read -r _ u2 n2 sys2 i2 w2 x2 y2 _ < <(grep -m1 '^cpu ' /proc/stat)
  local t1=$((u1+n1+sys1+i1+w1+x1+y1)) t2=$((u2+n2+sys2+i2+w2+x2+y2))
  CPU=$(awk "BEGIN{printf \"%.1f\", (1-($i2-$i1)/($t2-$t1))*100}")
  read -r _ MEM_TOTAL MEM_USED _   < <(free -m | grep '^Mem:')
  read -r _ SWAP_TOTAL SWAP_USED _ < <(free -m | grep '^Swap:')
  MEM_PCT=$(awk "BEGIN{printf \"%.0f\", ($MEM_USED/$MEM_TOTAL)*100}")
  if [ -f /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor ]; then
    GOVERNOR=$(< /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor)
  else
    GOVERNOR="N/A"
  fi
  SWAPPINESS=$(< /proc/sys/vm/swappiness)
  SWAP_ON=$(swapon --show 2>/dev/null | tail -n +2 | grep -c ".")
  [ "$SWAP_ON" -gt 0 ] && SWAP_STATUS="ON" || SWAP_STATUS="OFF"
  UPTIME=$(uptime -p 2>/dev/null | sed 's/up //' || echo "N/A")
}

# Keep both live rows bounded so a longer uptime cannot overwrite the menu.
print_stats() {
  local usage="$MEM_USED/$MEM_TOTAL MB" swap="$SWAP_USED/$SWAP_TOTAL MB"
  local details="Governor  $GOVERNOR   Swappiness  $SWAPPINESS   Up  "
  local up=$UPTIME
  if (( IW < 70 || ${#usage} + ${#swap} > 34 )); then
    usage=""
    swap=""
  fi
  if (( ${#details} + ${#up} > IW - 2 )); then
    up="${up:0:IW-5-${#details}}..."
  fi
  crow "  ${DIM}CPU${RST} $CPU%   ${DIM}RAM${RST} $MEM_PCT% $usage   ${DIM}Swap${RST} $SWAP_STATUS $swap"
  crow "  ${DIM}${details}${up}${RST}"
}

# The title row, with the update notice on its right when there is one.
print_title() {
  local title=${MENU_TITLE:-REYOS SYSTEM TOOLS} user="   $USER" note="" count gap
  if menu_was_updated; then
    note="New version: press Enter"
  elif ! is_live_session && updates_file_current && read -r count < "$UPDATES_FILE" && [[ $count =~ ^[1-9][0-9]*$ ]]; then
    if [ "$count" -eq 1 ]; then note="1 update available: press 8"; else note="$count updates available: press 8"; fi
  fi
  if [ -z "$note" ]; then
    (( 2 + ${#title} + ${#user} > IW )) && user=""
    title=${title:0:IW-2}
    crow "  ${WHT}${title}${RST}${DIM}${user}${RST}"
    return
  fi
  # One row only: the name, then the title, make room in a narrow window.
  (( 2 + ${#title} + ${#user} + 2 + ${#note} > IW )) && user=""
  (( 2 + ${#title} + 2 + ${#note} > IW )) && title=""
  printf -v gap '%*s' "$((IW - 2 - ${#title} - ${#user} - ${#note}))" ""
  crow "  ${WHT}${title}${RST}${DIM}${user}${RST}${gap}${YLW}${note}${RST}"
}

refresh_stats() {
  gather_stats
  tput cup $((STAT_ROW - 1)) 0
  print_title
  print_stats
}

# Redraw the stats rows once a second while the menu waits for a choice.
# Each frame is built first and written in one printf, between a cursor
# save/restore, so whatever the user is typing at the prompt stays put.
start_stats_refresh() {
  (
    trap 'exit 0' TERM
    frames=0
    # Waiting for sleep, unlike running it, ends at once when a choice is made.
    while sleep 0.8 & wait $!; do
      # A menu left open looks for updates too, about once a minute if due.
      (( ++frames % 60 )) || start_update_check
      # If the menu is taller than the window it has scrolled and the stats
      # rows are no longer where STAT_ROW says, so leave them alone.
      [ "$((PROMPT_ROW + 2))" -le "$TERM_ROWS" ] 2>/dev/null || continue
      frame=$(tput sc; refresh_stats; tput rc)
      printf '%s' "$frame"
    done
  ) &
  STATS_PID=$!
}

stop_stats_refresh() {
  [ -n "$STATS_PID" ] || return
  kill "$STATS_PID" 2>/dev/null
  wait "$STATS_PID" 2>/dev/null
  STATS_PID=""
}

show_cpu_hogs() {
  local key
  while true; do
    clear
    borders
    printf '%s\n' "$TOP"
    crow "  ${WHT}RESOURCE USAGE${RST}   ${DIM}$(date '+%H:%M:%S')${RST}    ${YLW}[R]${RST} refresh   ${YLW}[K]${RST} kill   ${YLW}[Q]${RST} quit"
    printf '%s\n' "$MID"
    crow "  ${WHT}$(printf '%-7s  %-12s  %-6s  %-6s  %-6s  %-9s  %s' 'PID' 'USER' 'CPU%' 'MEM%' 'STAT' 'TIME' 'COMMAND')${RST}"
    printf '%s\n' "$MID"
    while read -r user pid cpu mem stat time cmd; do
      if   awk "BEGIN{exit !($cpu+0 >= 50)}"; then col=$RED
      elif awk "BEGIN{exit !($cpu+0 >= 20)}"; then col=$YLW
      else col=$GRN; fi
      crow "  $(printf '%-7s  %-12s' "$pid" "$user")  ${col}$(printf '%-6s' "$cpu")${RST}  $(printf '%-6s  %-6s  %-9s  %s' "$mem" "$stat" "$time" "$cmd")"
    done < <(ps aux --sort=-%cpu | awk 'NR>1 {print $1,$2,$3,$4,$8,$10,$11}' | head -20)
    printf '%s\n' "$MID"
    box_prompt "Press R to refresh, K to kill a process, Q to quit:"
    read -rn1 key
    printf '\n\n'
    case "$key" in
      [Qq]) break ;;
      [Kk]) BOX_BELOW=1 box_run "END A PROCESS" kill_process ;;
    esac
  done
}

# Guard rails mirror the pattern already used elsewhere in this script (see
# the Users page's self-delete/system-account refusals in
# reyos-manage-users.sh): refuse PID 1 (killing init takes the whole system
# down) and refuse this script's own process tree (the menu itself, its sudo
# keepalive loop, and its parent shell) so a mistyped PID can't strand the
# session that's driving the menu.
kill_process() {
  local pid pname powner confirm sig target_pgid
  printf "  ${YLW}PID to kill (blank to cancel):${RST} "
  read -r pid
  [ -z "$pid" ] && return
  if ! [[ "$pid" =~ ^[0-9]+$ ]]; then
    printf "  ${RED}Not a valid PID.${RST}\n"; return
  fi
  if ! kill -0 "$pid" 2>/dev/null && ! sudo kill -0 "$pid" 2>/dev/null; then
    printf "  ${RED}No such process (PID %s).${RST}\n" "$pid"; return
  fi
  if [ "$pid" -eq 1 ]; then
    printf "  ${RED}Refusing to kill PID 1 (init) -- this would take down the whole system.${RST}\n"; return
  fi
  # Walk up from this menu's own PID through its parents (shell, sudo
  # keepalive) -- refuses killing any process this session's own control
  # flow depends on, not just an exact-PID match on $$.
  target_pgid=$$
  while [ -n "$target_pgid" ] && [ "$target_pgid" -ne 0 ]; do
    if [ "$pid" -eq "$target_pgid" ]; then
      printf "  ${RED}Refusing to kill PID %s -- it's part of this menu's own process tree.${RST}\n" "$pid"; return
    fi
    target_pgid=$(ps -o ppid= -p "$target_pgid" 2>/dev/null | tr -d ' ')
  done

  pname=$(ps -o comm= -p "$pid" 2>/dev/null)
  powner=$(ps -o user= -p "$pid" 2>/dev/null)
  printf "  ${GRN}PID %s${RST}  %s  ${DIM}(owner: %s)${RST}\n" "$pid" "${pname:-?}" "${powner:-?}"
  printf "  ${YLW}Send SIGTERM? (y/N):${RST} "
  read -r confirm
  [[ "$confirm" =~ ^[Yy]$ ]] || { printf "  ${DIM}Cancelled.${RST}\n"; return; }

  sig=TERM
  if [ "$powner" != "$(whoami)" ]; then
    ensure_sudo || return
    sudo kill "-$sig" "$pid" 2>/dev/null
  else
    kill "-$sig" "$pid" 2>/dev/null
  fi
  sleep 1
  if kill -0 "$pid" 2>/dev/null || sudo kill -0 "$pid" 2>/dev/null; then
    printf "  ${YLW}Still running after SIGTERM. Force with SIGKILL? (y/N):${RST} "
    read -r confirm
    if [[ "$confirm" =~ ^[Yy]$ ]]; then
      if [ "$powner" != "$(whoami)" ]; then
        sudo kill -KILL "$pid" 2>/dev/null
      else
        kill -KILL "$pid" 2>/dev/null
      fi
      printf "  ${GRN}Sent SIGKILL.${RST}\n"
    fi
  else
    printf "  ${GRN}Terminated.${RST}\n"
  fi
}

copy_network() {
  printf "  ${YLW}What to copy?  [1] File   [2] Folder   [0] Cancel:${RST} "
  read -r type_choice
  case $type_choice in
    1) src=$(zenity --file-selection \
         --title="Select file to copy" \
         --filename="$HOME/" 2>/dev/null) ;;
    2) src=$(zenity --file-selection --directory \
         --title="Select folder to copy" \
         --filename="$HOME/" 2>/dev/null) ;;
    0|"") printf "  ${DIM}Cancelled.${RST}\n"; return ;;
    *)    printf "  ${RED}Invalid.${RST}\n"; return ;;
  esac
  [ -z "$src" ] && printf "  ${DIM}Cancelled.${RST}\n" && return
  printf "  ${GRN}Selected:${RST} %s\n" "$src"
  echo ""
  printf "  ${YLW}Host (user@ip):${RST} "; read -r RHOST
  [ -z "$RHOST" ] && printf "  ${DIM}Cancelled.${RST}\n" && return
  printf "  ${YLW}Destination path [default: ~/]:${RST} "; read -r rdest
  [ -z "$rdest" ] && rdest="~/"

  echo ""
  printf "  ${CYN}Copying '%s'  ->  %s:%s ...${RST}\n\n" "$src" "$RHOST" "$rdest"
  rsync -avh --progress -e "ssh -o StrictHostKeyChecking=accept-new" "$src" "${RHOST}:${rdest}"
  local rc=$?
  [ $rc -eq 0 ] && printf "  ${GRN}Done.${RST}\n" || printf "  ${RED}rsync failed (exit %d).${RST}\n" "$rc"
}

show_network() {
  local key
  while true; do
    clear
    borders
    printf '%s\n' "$TOP"
    crow "  ${WHT}NETWORK INFO${RST}   ${DIM}$(date '+%H:%M:%S')${RST}    ${YLW}[R]${RST} refresh   ${YLW}[Q]${RST} quit"
    printf '%s\n' "$MID"

    crow "  ${YLW}IP ADDRESSES${RST}"
    printf '%s\n' "$MID"
    while IFS= read -r line; do crow "  $line"; done < <(
      ip -4 addr | awk '
        /^[0-9]+:/ { iface=$2; gsub(/:$/,"",iface) }
        /inet /    { printf "%-12s  %s\n", iface, $2 }
      '
    )
    printf '%s\n' "$MID"

    crow "  ${YLW}GATEWAY${RST}"
    printf '%s\n' "$MID"
    while IFS= read -r line; do crow "  $line"; done < <(ip route | grep default)
    printf '%s\n' "$MID"

    crow "  ${YLW}LISTENING PORTS${RST}"
    printf '%s\n' "$MID"
    crow "  $(printf '%-5s  %-30s' 'Proto' 'Address:Port')"
    printf '%s\n' "$MID"
    while IFS= read -r line; do crow "  $line"; done < <(
      ss -tuln 2>/dev/null | awk 'NR>1 && /LISTEN/ {
        printf "%-5s  %s\n", $1, $5
      }' | sort -t: -k2 -n
    )
    printf '%s\n' "$MID"
    box_prompt "Press R to refresh, Q to quit:"
    read -rn1 key
    printf '\n\n'
    [[ "$key" =~ ^[Qq]$ ]] && break
  done
}

# Same boxed look as the main menu, prompt inside the box.
# No newline after the bottom edge. The prompt is always one row above
# it, even when drawing the menu has scrolled a short terminal.
menu_prompt() {
  local gap
  printf -v gap '%*s' "$((IW / 2 - 14))" ""
  crow "  ${YLW}Select option:${RST}${gap}${1:-}"
  printf '%s\033[1A\r\033[%dC' "$BOT" "$PROMPT_COL"
}

# A question on the last row inside the box, the cursor after it; "read" next.
box_prompt() {
  crow "  ${YLW}$1${RST}"
  printf '%s\033[1A\r\033[%dC' "$BOT" "$((5 + ${#1}))"
}
box_wait() { box_prompt "Press Enter to return"; read -r; printf '\n'; }

# Opens a box with TITLE; what follows is drawn with crow or framed.
box_open() {
  # Below what is there now, when that is still needed.
  [ -n "${BOX_BELOW:-}" ] || clear
  borders
  border_line "$TOP"
  crow "  ${WHT}$1${RST}   ${DIM}${2:-}${RST}"
  border_line "$MID"
}

# Runs a command or function with everything it shows, asks and gets typed drawn
# inside the box; returns its result.
framed() {
  local rc
  if [ -z "${REYOS_FRAME:-}" ]; then "$@"; return; fi
  # Programs get the width inside the border.
  stty cols "$((IW - 2))" 2>/dev/null
  printf '\033]7777;on;%s;%s\007' "$IW" "$FRAME_SGR"
  "$@"; rc=$?
  # The mark last: after it the frame gives the window's real size back.
  stty cols "$TERM_COLS" 2>/dev/null
  printf '\033]7777;off\007'
  return "$rc"
}

# Asks for the password first, then runs the command.
as_admin() { ensure_sudo && "$@"; }

# A whole option: box with TITLE, the command inside it, Enter to go back.
box_run() {
  local rc
  box_open "$1"
  shift
  framed "$@"; rc=$?
  border_line "$MID"
  box_wait
  return "$rc"
}

draw_updates_menu() {
  local ch
  clear
  borders
  LINE_COUNT=0
  ch=$(reyos-channel status 2>/dev/null)
  border_line "$TOP"
  crow "  ${WHT}SYSTEM UPDATES${RST}   ${DIM}${ch:+channel: $ch}${RST}"
  border_line "$MID"
  crow "  ${CYN}[1]${RST}  Check for updates (no changes)"
  crow "  ${CYN}[2]${RST}  Install updates (system, ReyOS apps and Flatpak apps)"
  crow "  ${CYN}[3]${RST}  Update only ReyOS apps (no snapshot, no restart)"
  crow "  ${CYN}[4]${RST}  Remove old packages (frees disk space)"
  crow "  ${CYN}[5]${RST}  View recent package update history"
  border_line "$MID"
  crow "  ${CYN}[0]${RST}  Back"
  border_line "$MID"
  menu_prompt
}

move_menu() {
  local ch tool=/usr/share/reyos/bin/reyos-move.sh
  while true; do
    clear
    borders
    border_line "$TOP"
    crow "  ${WHT}MOVE TO A NEW COMPUTER${RST}   ${DIM}both on the same network${RST}"
    border_line "$MID"
    crow "  ${DIM}On the NEW computer${RST}"
    crow "  ${CYN}[1]${RST}  Get ready to receive (with Ubuntu, Arch or Fedora, start at 2)"
    crow "  ${DIM}On the OLD computer${RST}"
    crow "  ${CYN}[2]${RST}  Copy to a new computer (nothing is deleted here)"
    crow "  ${DIM}On the NEW computer, after the copy${RST}"
    crow "  ${CYN}[3]${RST}  Install the apps the old computer had"
    crow "  ${CYN}[4]${RST}  Stop receiving"
    border_line "$MID"
    crow "  ${CYN}[0]${RST}  Back"
    border_line "$MID"
    menu_prompt
    read -r ch
    printf '\n\n'
    case $ch in
      1) box_run "GET READY TO RECEIVE" as_admin "$tool" receive ;;
      2) box_run "COPY TO A NEW COMPUTER" "$tool" send ;;
      3) box_run "INSTALL THE APPS" as_admin "$tool" apps ;;
      4) box_run "STOP RECEIVING" as_admin "$tool" stop ;;
      0|"") return ;;
      *) printf "  Invalid selection.\n"; sleep 1 ;;
    esac
  done
}

fix_menu() {
  local ch bin=/usr/share/reyos/bin
  while true; do
    clear
    borders
    border_line "$TOP"
    crow "  ${WHT}FIX A PROBLEM${RST}   ${DIM}not sure? start with 1${RST}"
    border_line "$MID"
    mpair " 1" "Check everything"   "$GRN"  " 2" "Updates are stuck or fail" "$CYN"
    mpair " 3" "Go back to a snapshot" "$CYN" " 4" "Black login screen"     "$CYN"
    msec "Something doesn't work"
    mpair " 5" "Internet"           "$CYN"  " 6" "Sound"                  "$CYN"
    mpair " 7" "Panel or desktop"   "$CYN"  " 8" "Bluetooth"              "$CYN"
    mpair " 9" "Printer"            "$CYN"  "10" "Disk health"            "$CYN"
    msec "Good to do"
    mpair "11" "Free up space"      "$CYN"  "12" "Make a snapshot now"    "$CYN"
    crow  "  ${CYN}[13]${RST}  Write down what's wrong (a file for whoever helps you)"
    border_line "$MID"
    menu_prompt "${CYN}[ 0]${RST}  Back"
    read -r ch
    printf '\n\n'
    case $ch in
      1) box_run "CHECK EVERYTHING" as_admin "$bin/reyos-fix.sh" check ;;
      2) box_run "UPDATES ARE STUCK OR FAIL" as_admin "$bin/reyos-fix.sh" updates ;;
      3) box_run "GO BACK TO A SNAPSHOT" as_admin "$bin/reyos-fix.sh" snapshot ;;
      4) repair_login_menu ;;
      5) box_run "INTERNET" "$bin/reyos-fix-devices.sh" internet ;;
      6) box_run "SOUND" "$bin/reyos-fix-devices.sh" sound ;;
      7) box_run "PANEL OR DESKTOP" "$bin/reyos-fix-devices.sh" desktop ;;
      8) box_run "BLUETOOTH" "$bin/reyos-fix-devices.sh" bluetooth ;;
      9) box_run "PRINTER" "$bin/reyos-fix-devices.sh" printer ;;
      10) box_run "DISK HEALTH" as_admin "$bin/reyos-care.sh" disk ;;
      11) box_run "FREE UP SPACE" as_admin "$bin/reyos-care.sh" space ;;
      12) box_run "MAKE A SNAPSHOT NOW" as_admin "$bin/reyos-care.sh" snapshot ;;
      13) box_run "PROBLEM REPORT" as_admin "$bin/reyos-report" ;;
      0|"") return ;;
      *) printf "  Invalid selection.\n"; sleep 1 ;;
    esac
  done
}

repair_login_menu() {
  local ch tool=/usr/share/reyos/bin/reyos-repair-login.sh
  while true; do
    clear
    borders
    border_line "$TOP"
    crow "  ${WHT}LOGIN SCREEN REPAIR${RST}"
    border_line "$MID"
    crow "  ${CYN}[1]${RST}  Check what's wrong (no changes)"
    crow "  ${CYN}[2]${RST}  Repair and restart the login screen"
    crow "  ${CYN}[3]${RST}  Install updates (they may bring the fix)"
    crow "  ${CYN}[4]${RST}  Start the desktop once, without the login screen"
    border_line "$MID"
    crow "  ${DIM}Black screen? Press Ctrl+Alt+F3, log in, then press 1.${RST}"
    crow "  ${CYN}[0]${RST}  Back"
    border_line "$MID"
    menu_prompt
    read -r ch
    printf '\n\n'
    case $ch in
      1) box_run "WHAT'S WRONG WITH THE LOGIN SCREEN" "$tool" check ;;
      2) box_run "LOGIN SCREEN REPAIR" as_admin "$tool" repair ;;
      3) system_updates ;;
      # Starts a whole desktop, so not in a box.
      4) ensure_sudo && "$tool" desktop; read -rp "  Press Enter to return..." ;;
      0|"") return ;;
      *) printf "  Invalid selection.\n"; sleep 1 ;;
    esac
  done
}

remove_old_packages() {
  local confirm
  printf "  Removes packages nothing needs anymore and deletes downloaded\n  copies of old package versions (frees disk space).\n"
  printf "  ${YLW}Remove old packages now? (y/N):${RST} "; read -r confirm
  if [[ "$confirm" =~ ^[Yy]$ ]]; then as_admin pkg_clean; else printf "  ${DIM}Cancelled.${RST}\n"; fi
}

system_updates() {
  local updates update_rc flatpak_rc confirm log_before changed
  while true; do
    draw_updates_menu
    read -r upd_choice
    # Enter left the cursor on the box's bottom border; start below it.
    printf '\n'
    case $upd_choice in
      1) box_open "CHECK FOR UPDATES" "nothing is installed"
         crow "  Checking..."
         updates=$(pkg_check_updates); update_rc=$?
         if [ "$update_rc" -eq 0 ]; then
           crow "  ${GRN}$(grep -c . <<< "$updates") update(s) available:${RST}"
           framed printf '%s\n' "$updates"
         elif [ "$update_rc" -eq 2 ] && [ -e "$UPDATES_FILE.noflatpak" ]; then crow "  ${GRN}The system is up to date.${RST}"
         elif [ "$update_rc" -eq 2 ]; then crow "  ${GRN}Everything is up to date.${RST}"
         else crow "  ${RED}Could not check updates.${RST} Verify your network connection."; fi
         if { [ "$update_rc" -eq 0 ] || [ "$update_rc" -eq 2 ]; } && [ -e "$UPDATES_FILE.noflatpak" ]; then
           crow "  ${YLW}Flatpak apps couldn't be checked.${RST} Try again later."
         fi
         border_line "$MID"
         box_wait ;;
      2) log_before=$(wc -l < /var/log/pacman.log 2>/dev/null || echo 0)
         box_open "INSTALLING UPDATES" "please don't turn the computer off"
         # Not as_admin: ReyOS lets an administrator update without a password
         # (as in Control Center). Where it doesn't, sudo itself asks.
         framed pkg_full; update_rc=$?
         flatpak_rc=0
         if command -v flatpak > /dev/null && ! is_live_session; then
           border_line "$MID"
           crow "  ${WHT}Flatpak apps${RST}"
           framed flatpak_updates; flatpak_rc=$?
         fi
         border_line "$MID"
         [ "$flatpak_rc" -eq 0 ] || crow "  ${RED}Some Flatpak apps couldn't be updated${RST} -- see the messages above."
         changed=0
         if [ "$update_rc" -eq 0 ]; then
           touch "$UPDATE_STAMP"
           # Only what this run actually upgraded/installed counts (pacman
           # says "there is nothing to do" otherwise).
           changed=$(tail -n +"$((log_before + 1))" /var/log/pacman.log 2>/dev/null | grep -cE '\[ALPM\] (upgraded|installed|reinstalled|downgraded) ')
           if [ "${changed:-0}" -eq 0 ]; then
             crow "  ${GRN}The system is up to date.${RST}"
           else
             crow "  ${GRN}Updates installed:${RST} $changed package(s)."
             # Same restart prompt as Control Center's Updates page.
             crow "  ${YLW}Restart to finish updating${RST} -- the desktop and your apps keep"
             crow "  using the old versions until you restart. Save any open work first."
             box_prompt "Restart now? (y/N):"; read -r confirm; printf '\n'
             if [[ "$confirm" =~ ^[Yy]$ ]]; then
               qdbus6 org.kde.Shutdown /Shutdown org.kde.Shutdown.logoutAndReboot 2>/dev/null || systemctl reboot
               return
             fi
           fi
         else crow "  ${RED}Update failed${RST} -- see the messages above."; fi
         [ "${changed:-0}" -gt 0 ] && [ "$flatpak_rc" -eq 0 ] || box_wait
         # The main menu then opens its new version.
         menu_was_updated && return ;;
      3) box_open "UPDATING REYOS APPS" "the system stays as it is"
         framed pkg_reyos_apps; update_rc=$?
         border_line "$MID"
         if [ "$update_rc" -eq 0 ]; then
           crow "  ${GRN}ReyOS apps are up to date.${RST} Close and reopen the ones you have open."
         else crow "  ${RED}ReyOS apps weren't updated${RST} -- see the messages above."; fi
         box_wait
         menu_was_updated && return ;;
      4) box_run "REMOVE OLD PACKAGES" remove_old_packages ;;
      5) box_open "PACKAGE UPDATE HISTORY" "pacman records; no changes are made"
         if [ -x /usr/bin/reyos-system-services ]; then
           framed /usr/bin/reyos-system-services update-history --text
         else
           crow "  Update history requires the latest ReyOS System Services package."
         fi
         border_line "$MID"
         box_wait ;;
      0|"") return ;;
      *) printf "  Invalid selection.\n"; sleep 1 ;;
    esac
  done
}

show_disk() {
  local key
  while true; do
    clear
    borders
    printf '%s\n' "$TOP"
    crow "  ${WHT}DISK SPACE${RST}   ${DIM}$(date '+%a %d %b %Y  %H:%M:%S')${RST}    ${YLW}[R]${RST} refresh   ${YLW}[Q]${RST} quit"
    printf '%s\n' "$MID"

    crow "  $(printf '%-28s  %6s  %6s  %6s  %5s  %s' 'Filesystem' 'Size' 'Used' 'Avail' 'Use%' 'Mounted on')"
    printf '%s\n' "$MID"
    while read -r src sz used avail pct mnt; do
      local p=${pct//%/}
      if   [ "${p:-0}" -ge 90 ] 2>/dev/null; then col=$RED
      elif [ "${p:-0}" -ge 70 ] 2>/dev/null; then col=$YLW
      else col=$GRN; fi
      crow "  ${col}$(printf '%-28s  %6s  %6s  %6s  %5s  %s' "$src" "$sz" "$used" "$avail" "$pct" "$mnt")${RST}"
    done < <(df -h --output=source,size,used,avail,pcent,target 2>/dev/null \
             | grep -Ev '^(tmpfs|udev|Filesystem|none)')
    printf '%s\n' "$MID"

    crow "  ${YLW}LARGEST ITEMS IN ~/${RST}   ${DIM}(top 15 - node_modules/.git excluded)${RST}"
    printf '%s\n' "$MID"
    while IFS=$'\t' read -r sz path; do
      crow "  ${CYN}$(printf '%7s' "$sz")${RST}  $path"
    done < <(du -sh \
               --exclude='node_modules' \
               --exclude='.git' \
               --exclude='.cache' \
               "$HOME"/* 2>/dev/null \
             | sort -rh | head -15)
    printf '%s\n' "$MID"
    box_prompt "Press R to refresh, Q to quit:"
    read -rn1 key
    printf '\n\n'
    [[ "$key" =~ ^[Qq]$ ]] && break
  done
}

# Sets pkg (package_inspector's) to the installed package that was chosen.
package_search() {
  printf "  ${YLW}Package name or search term (blank to cancel): ${RST}"
  read -r term
  [ -z "$term" ] && { printf "  ${DIM}Cancelled.${RST}\n"; return; }

  mapfile -t matches < <(pacman -Qq 2>/dev/null | grep -i -- "$term")
  count=${#matches[@]}
  if [ "$count" -eq 0 ]; then
    printf "  ${RED}No installed package matches \"%s\".${RST}\n" "$term"
    return
  elif [ "$count" -eq 1 ]; then
    pkg="${matches[0]}"
  else
    echo ""
    printf "  ${YLW}%d matches:${RST}\n" "$count"
    for idx in "${!matches[@]}"; do
      printf "  ${CYN}[%2d]${RST}  %s\n" "$((idx + 1))" "${matches[$idx]}"
    done
    printf "  ${RED}[ 0]${RST}  Cancel\n\n  Select: "
    read -r choice
    [[ "$choice" =~ ^[0-9]+$ ]] && [ "$choice" -ge 1 ] && [ "$choice" -le "$count" ] || { printf "  ${DIM}Cancelled.${RST}\n"; return; }
    pkg="${matches[$((choice - 1))]}"
  fi
}

# Returns 0 when the package is gone.
package_remove() {
  local confirm required_by
  required_by=$(pacman -Qi -- "$pkg" 2>/dev/null | awk -F': ' '/^Required By/{print $2}')
  if [ -n "$required_by" ] && [ "$required_by" != "None" ]; then
    printf "  ${RED}Warning: other installed packages depend on this one:${RST}\n  %s\n" "$required_by"
  fi
  printf "  ${RED}Remove %s and its unused dependencies? Type the package name to confirm: ${RST}" "$pkg"
  read -r confirm
  if [ "$confirm" != "$pkg" ]; then
    printf "  ${DIM}Cancelled -- typed name didn't match.${RST}\n"
    return 1
  fi
  if as_admin sudo pacman -Rns --noconfirm -- "$pkg"; then
    printf "  ${GRN}Removed: %s${RST}\n" "$pkg"
  else
    printf "  ${RED}Removal failed -- see pacman's output above.${RST}\n"
    return 1
  fi
}

package_inspector() {
  local term matches count idx choice pkg="" action
  box_open "PACKAGE INSPECTOR"
  framed package_search
  if [ -z "$pkg" ]; then border_line "$MID"; box_wait; return; fi
  while true; do
    clear
    borders
    printf '%s\n' "$TOP"
    crow "  ${WHT}PACKAGE: ${pkg}${RST}"
    printf '%s\n' "$MID"
    # pacman -Qi is entirely local (reads the installed package's own
    # metadata) -- no sudo, no network, safe to run for any package name.
    while IFS= read -r info_line; do
      row "$info_line"
    done < <(pacman -Qi -- "$pkg" 2>/dev/null)
    printf '%s\n' "$MID"
    crow "  ${RED}[D]${RST}  Delete this package    ${YLW}[Q]${RST}  Back to menu"
    box_prompt "Select:"
    read -rn1 action
    printf '\n\n'
    case $action in
      [Dd])
        box_run "DELETE $pkg" package_remove && return
        ;;
      [Qq]) return ;;
      *) ;;
    esac
  done
}

show_service_list() {
  local state="$1" key title
  [ "$state" = "enabled" ] && title="ENABLED SERVICES" || title="DISABLED SERVICES"
  while true; do
    clear
    borders
    printf '%s\n' "$TOP"
    crow "  ${WHT}${title}${RST}   ${DIM}$(date '+%H:%M:%S')${RST}    ${YLW}[R]${RST} refresh   ${YLW}[Q]${RST} quit"
    printf '%s\n' "$MID"
    crow "  $(printf '%-45s  %s' 'UNIT' 'RUNNING NOW')"
    printf '%s\n' "$MID"
    while IFS= read -r unit; do
      [ -z "$unit" ] && continue
      local active_state col
      active_state=$(systemctl is-active "$unit" 2>/dev/null)
      [ "$active_state" = "active" ] && col=$GRN || col=$DIM
      crow "  $(printf '%-45s' "$unit")  ${col}${active_state:-inactive}${RST}"
    done < <(systemctl list-unit-files --type=service --type=socket --type=timer --state="$state" --no-legend --plain 2>/dev/null | awk '{print $1}' | sort)
    printf '%s\n' "$MID"
    box_prompt "Press R to refresh, Q to quit:"
    read -rn1 key
    printf '\n\n'
    [[ "$key" =~ ^[Qq]$ ]] && break
  done
}

toggle_service() {
  local action="$1" svc_input matches count idx choice unit confirm cur_state verb
  printf "  ${YLW}Service name (or part of it): ${RST}"
  read -r svc_input
  [ -z "$svc_input" ] && { printf "  ${DIM}Cancelled.${RST}\n"; return; }

  # service+socket+timer covers everything normally toggled by hand
  # (mount/path/device/slice units are managed by their owning service, not
  # directly by a person, so leaving those out keeps the match list from
  # filling with noise). Sockets matter here specifically -- e.g. libvirtd
  # is socket-activated, so the *service* can show enabled while the thing
  # that actually lets anything connect to it (libvirtd.socket) sits
  # masked, an unrelated state from the service's own.
  mapfile -t matches < <(systemctl list-unit-files --type=service --type=socket --type=timer --no-legend --plain 2>/dev/null | awk '{print $1}' | grep -i -- "$svc_input")
  count=${#matches[@]}
  if [ "$count" -eq 0 ]; then
    printf "  ${RED}No unit matches \"%s\".${RST}\n" "$svc_input"
    return
  elif [ "$count" -eq 1 ]; then
    unit="${matches[0]}"
  else
    echo ""
    printf "  ${YLW}%d matches:${RST}\n" "$count"
    for idx in "${!matches[@]}"; do
      printf "  ${CYN}[%2d]${RST}  %s\n" "$((idx + 1))" "${matches[$idx]}"
    done
    printf "  ${RED}[ 0]${RST}  Cancel\n\n  Select: "
    read -r choice
    [[ "$choice" =~ ^[0-9]+$ ]] && [ "$choice" -ge 1 ] && [ "$choice" -le "$count" ] || { printf "  ${DIM}Cancelled.${RST}\n"; return; }
    unit="${matches[$((choice - 1))]}"
  fi

  cur_state=$(systemctl is-enabled -- "$unit" 2>/dev/null)
  printf "  ${GRN}Selected:${RST} %s  ${DIM}(currently: %s)${RST}\n" "$unit" "${cur_state:-unknown}"

  if [ "$action" = "enable" ]; then verb="Enable and start"; else verb="Disable and stop"; fi
  # A masked unit refuses a plain "enable" outright -- unmask first, folded
  # into the same confirmation prompt rather than a separate one.
  if [ "$action" = "enable" ] && [ "$cur_state" = "masked" ]; then
    printf "  ${YLW}%s is masked. Unmask, enable, and start it now? (y/N):${RST} " "$unit"
  else
    printf "  ${YLW}%s %s now? (y/N):${RST} " "$verb" "$unit"
  fi
  read -r confirm
  [[ "$confirm" =~ ^[Yy]$ ]] || { printf "  ${DIM}Cancelled.${RST}\n"; return; }

  ensure_sudo || return
  if [ "$action" = "enable" ] && [ "$cur_state" = "masked" ]; then
    sudo systemctl unmask -- "$unit"
  fi
  if sudo systemctl "$action" --now -- "$unit"; then
    if [ "$action" = "enable" ]; then
      printf "  ${GRN}Enabled and started: %s${RST}\n" "$unit"
    else
      printf "  ${GRN}Disabled and stopped: %s${RST}\n" "$unit"
    fi
  else
    printf "  ${RED}Failed -- see systemctl's output above.${RST}\n"
  fi
}

services_menu() {
  local svc_choice
  while true; do
    clear
    borders
    border_line "$TOP"
    crow "  ${WHT}Services${RST}"
    border_line "$MID"
    crow "  ${CYN}[1]${RST}  List enabled"
    crow "  ${CYN}[2]${RST}  List disabled"
    crow "  ${CYN}[3]${RST}  Enable by name"
    crow "  ${CYN}[4]${RST}  Disable by name"
    crow "  ${CYN}[0]${RST}  Back"
    border_line "$MID"
    menu_prompt
    read -r svc_choice
    printf '\n'
    case $svc_choice in
      1) show_service_list enabled ;;
      2) show_service_list disabled ;;
      3) box_run "ENABLE A SERVICE" toggle_service enable ;;
      4) box_run "DISABLE A SERVICE" toggle_service disable ;;
      0|"") return ;;
      *) printf "  ${RED}Invalid selection.${RST}\n"; sleep 1 ;;
    esac
  done
}

firewall_change() {
  local rule_input
  case $1 in
    enable)
      ensure_sudo || return
      # Enabling with default-deny-incoming and no SSH rule cuts off the
      # very session used to enable it if sshd is running -- keep 22/tcp
      # open automatically, same safety the GUI's Firewall page applies.
      if sudo systemctl is-active --quiet sshd 2>/dev/null; then
        if ! sudo ufw allow 22/tcp > /dev/null 2>&1; then
          printf "  ${RED}Could not keep SSH open, so the firewall was not enabled.${RST}\n"
          return 1
        fi
        printf "  ${DIM}SSH access on 22/tcp kept open automatically.${RST}\n"
      fi
      sudo ufw --force enable && printf "  ${GRN}Firewall enabled.${RST}\n" || { printf "  ${RED}Failed to enable firewall.${RST}\n"; return 1; } ;;
    disable)
      ensure_sudo || return
      sudo ufw disable && printf "  ${GRN}Firewall disabled.${RST}\n" || { printf "  ${RED}Failed to disable firewall.${RST}\n"; return 1; } ;;
    allow|deny)
      printf "  ${YLW}Port/service to $1 (e.g. 22, 8080/tcp, ssh): ${RST}"; read -r rule_input
      [ -z "$rule_input" ] && { printf "  ${DIM}Cancelled.${RST}\n"; return; }
      ensure_sudo || return
      if sudo ufw "$1" "$rule_input"; then printf "  ${GRN}Done: $1 %s${RST}\n" "$rule_input"; else printf "  ${RED}Failed to add rule.${RST}\n"; return 1; fi ;;
    delete)
      ensure_sudo || return
      sudo ufw status numbered 2>/dev/null | grep '^\[' | while IFS= read -r l; do printf "  %s\n" "$l"; done
      printf "  ${YLW}Rule number to delete (blank to cancel): ${RST}"; read -r rule_input
      [ -z "$rule_input" ] && { printf "  ${DIM}Cancelled.${RST}\n"; return; }
      [[ "$rule_input" =~ ^[0-9]+$ ]] || { printf "  ${RED}Invalid -- enter the number shown in brackets.${RST}\n"; return 1; }
      sudo ufw --force delete "$rule_input" && printf "  ${GRN}Rule removed.${RST}\n" || { printf "  ${RED}Failed to remove rule.${RST}\n"; return 1; } ;;
  esac
}

firewall_menu() {
  local fw_choice status_line
  # The password first, in its own box, so the question can't split this one.
  if ! sudo -n true 2>/dev/null; then box_open "FIREWALL"; framed ensure_sudo; fi
  while true; do
    status_line=$(sudo -n ufw status verbose 2>/dev/null | head -1)
    clear
    borders
    border_line "$TOP"
    crow "  ${WHT}Firewall (ufw)${RST}"
    crow "  ${DIM}${status_line:-Status unknown (no password given, or ufw is missing)}${RST}"
    border_line "$MID"
    crow "  ${CYN}[1]${RST}  Enable firewall"
    crow "  ${CYN}[2]${RST}  Disable firewall"
    crow "  ${CYN}[3]${RST}  Allow port/service"
    crow "  ${CYN}[4]${RST}  Deny port/service"
    crow "  ${CYN}[5]${RST}  Remove a rule"
    crow "  ${CYN}[0]${RST}  Back"
    border_line "$MID"
    menu_prompt
    read -r fw_choice
    printf '\n'
    case $fw_choice in
      1) box_run "ENABLE FIREWALL" firewall_change enable ;;
      2) box_run "DISABLE FIREWALL" firewall_change disable ;;
      3) box_run "ALLOW A PORT OR SERVICE" firewall_change allow ;;
      4) box_run "DENY A PORT OR SERVICE" firewall_change deny ;;
      5) box_run "REMOVE A RULE" firewall_change delete ;;
      0|"") return ;;
      *) printf "  ${RED}Invalid selection.${RST}\n"; sleep 1 ;;
    esac
  done
}

fix_permissions() {
  local mode choice target canonical file_count pm_type pm_val confirm
  printf "  ${YLW}[1]${RST}  Fix a folder inside your home directory\n"
  printf "  ${YLW}[2]${RST}  Make a file executable inside your home directory\n"
  printf "  ${CYN}[0]${RST}  Cancel\n\n"
  printf "  Select: "; read -r mode
  case $mode in
    2)
      target=$(zenity --file-selection --title="Select file to make executable" --filename="$HOME/Downloads/" 2>/dev/null)
      [ -z "$target" ] && { printf "  ${DIM}Cancelled.${RST}\n"; return; }
      [ -f "$target" ] && [ ! -L "$target" ] || { printf "  ${RED}Select a regular file.${RST}\n"; return; }
      canonical=$(realpath -e -- "$target") || return
      if [[ "$canonical" != "$HOME/"* ]] || mountpoint -q "$canonical"; then
        printf "  ${RED}For safety, only files inside your home folder can be changed.${RST}\n"; return
      fi
      chmod +x -- "$canonical" && printf "  ${GRN}Executable permission added: $canonical${RST}\n" || printf "  ${RED}Could not change permissions.${RST}\n"
      ;;
    1)
      printf "  ${YLW}[1]${RST}  Pick a folder\n  ${YLW}[2]${RST}  Enter a path\n  ${CYN}[0]${RST}  Cancel\n\n  Select: "; read -r choice
      case $choice in
        1) target=$(zenity --file-selection --directory --title="Select folder to fix" --filename="$HOME/" 2>/dev/null) ;;
        2) printf "  ${YLW}Folder path: ${RST}"; read -r target; target="${target/#\~/$HOME}" ;;
        *) printf "  ${DIM}Cancelled.${RST}\n"; return ;;
      esac
      [ -n "$target" ] && [ -d "$target" ] && [ ! -L "$target" ] || { printf "  ${RED}Select a real folder, not a symlink.${RST}\n"; return; }
      canonical=$(realpath -e -- "$target") || return
      if [[ "$canonical" != "$HOME/"* ]] || mountpoint -q "$canonical"; then
        printf "  ${RED}For safety, only non-mounted folders inside your home directory can be changed.${RST}\n"; return
      fi
      file_count=$(find -P "$canonical" -xdev -printf . 2>/dev/null | wc -c)
      printf "  ${GRN}Folder:${RST} %s  ${DIM}(%s items; current filesystem only)${RST}\n" "$canonical" "$file_count"
      printf "  ${YLW}Continue? (y/N):${RST} "; read -r confirm
      [[ "$confirm" =~ ^[Yy]$ ]] || { printf "  ${DIM}Cancelled.${RST}\n"; return; }
      printf "  ${YLW}[1]${RST} Add owner write access\n  ${YLW}[2]${RST} Take ownership and add owner read/write\n  ${YLW}[3]${RST} Apply a numeric chmod mode\n  ${CYN}[0]${RST} Cancel\n\n  Select: "; read -r pm_type
      case $pm_type in
        1) ensure_sudo && sudo chown -R -- "$USER:$USER" "$canonical" && chmod -R u+w -- "$canonical" ;;
        2) ensure_sudo && sudo chown -R -- "$USER:$USER" "$canonical" && chmod -R u+rwX -- "$canonical" ;;
        3) printf "  ${YLW}Numeric chmod mode (e.g. 755): ${RST}"; read -r pm_val
           [[ "$pm_val" =~ ^[0-7]{3,4}$ ]] || { printf "  ${RED}Use a numeric mode from 000 to 7777.${RST}\n"; return; }
           ensure_sudo && sudo chown -R -- "$USER:$USER" "$canonical" && chmod -R "$pm_val" -- "$canonical" ;;
        *) printf "  ${DIM}Cancelled.${RST}\n"; return ;;
      esac
      if [ $? -eq 0 ]; then printf "  ${GRN}Permissions updated.${RST}\n"; else printf "  ${RED}Permission update failed.${RST}\n"; fi
      ;;
    *) printf "  ${DIM}Cancelled.${RST}\n" ;;
  esac
}

# Two-column menu pair: num1 label1 color1  num2 label2 color2
mpair() {
  local n1="$1" l1="$2" c1="$3" n2="${4:-}" l2="${5:-}" c2="${6:-}"
  local left_vis="[${n1}]  ${l1}"
  local col_width=$(( IW / 2 ))
  local pad=$(( col_width - ${#left_vis} ))
  [ "$pad" -lt 2 ] && pad=2
  local content="${c1}[${n1}]${RST}  ${l1}$(printf '%*s' "$pad" '')"
  [[ -n "$n2" ]] && content+="${c2}[${n2}]${RST}  ${l2}"
  crow "  ${content}"
}

msec() { crow "  ${YLW}── $1${RST}"; }

draw_menu() {
  clear
  borders
  gather_stats
  LINE_COUNT=0

  border_line "$TOP"
  print_title
  STAT_ROW=$LINE_COUNT
  print_stats

  msec "Performance"
  mpair " 1" "Manage processes" "$CYN"  " 2" "Balanced defaults" "$CYN"
  mpair " 3" "Resource usage"   "$CYN"  " 4" "CPU power mode"    "$CYN"
  mpair " 5" "Memory behavior"  "$CYN"  " 6" "Reclaim memory"    "$CYN"
  mpair " 7" "Swap control"     "$CYN"  " R" "Restart machine"   "$RED"

  msec "Maintenance"
  mpair " 8" "System updates"   "$CYN"  " 9" "Update Flatpaks"   "$CYN"
  mpair "10" "Empty trash"      "$CYN"  "11" "Fix permissions"   "$CYN"

  msec "Network, storage & setup"
  mpair "12" "Network info"     "$CYN"  "13" "Send files over LAN" "$CYN"
  mpair "14" "Disk space"       "$CYN"  "15" "Package inspector" "$CYN"
  mpair "16" "Firewall"         "$CYN"  "17" "Services"          "$CYN"
  mpair "18" "Fix a problem"     "$CYN" "19" "Move to a new PC" "$CYN"
  if declare -F extra_rows >/dev/null; then extra_rows; fi

  border_line "$MID"
  PROMPT_ROW=$LINE_COUNT
  menu_prompt "${CYN}[ 0]${RST}  Exit"
}

cleanup() {
  stop_stats_refresh
  tput cnorm
  echo ''
  [ -n "$SUDO_KEEPALIVE_PID" ] && kill "$SUDO_KEEPALIVE_PID" 2>/dev/null
}
trap cleanup EXIT INT TERM

balanced_defaults() {
  ensure_sudo || return
  printf "  ${YLW}Applying balanced ReyOS defaults...${RST}\n"
  if compgen -G "/sys/devices/system/cpu/cpu*/cpufreq/scaling_governor" > /dev/null; then
    BALANCED_GOV="schedutil"
    # Newer processors only have performance and powersave; there powersave is the balanced one.
    for gov in schedutil ondemand powersave; do
      if grep -qw "$gov" /sys/devices/system/cpu/cpu0/cpufreq/scaling_available_governors 2>/dev/null; then BALANCED_GOV=$gov; break; fi
    done
    for cpu_path in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do
      echo "$BALANCED_GOV" | sudo tee "$cpu_path" > /dev/null 2>&1 || { printf "  ${RED}The processor mode couldn't be set.${RST}\n"; return 1; }
    done
    GOVERNOR="$BALANCED_GOV"
  else
    printf "  ${DIM}No CPU power controls available on this system (common in VMs).${RST}\n"
  fi
  sudo sysctl -w vm.swappiness=60 > /dev/null && persist_swappiness 60 ||
    { printf "  ${RED}The memory setting couldn't be saved.${RST}\n"; return 1; }
  SWAPPINESS=60
  printf "  ${GRN}Balanced defaults applied.${RST} Normal memory behavior now persists across reboots.\n"
}

cpu_power_mode() {
  printf "  ${YLW}Select CPU power mode - [1] balanced (schedutil)  [2] responsive (ondemand)  [3] saver:${RST} "
  read -r gov_choice
  case $gov_choice in
    1) GOV="schedutil" ;;
    2) GOV="ondemand" ;;
    3) GOV="powersave" ;;
    *) printf "  ${RED}Invalid.${RST}\n"; return 1 ;;
  esac
  ensure_sudo || return
  if compgen -G "/sys/devices/system/cpu/cpu*/cpufreq/scaling_governor" > /dev/null; then
    for cpu_path in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do
      echo "$GOV" | sudo tee "$cpu_path" > /dev/null 2>&1 ||
        { printf "  ${RED}This processor doesn't have that mode (${GOV}). It has: %s${RST}\n" "$(cat "${cpu_path%governor}available_governors" 2>/dev/null)"; return 1; }
    done
    printf "  ${GRN}Governor set to: ${GOV}${RST}\n"
  else
    printf "  ${DIM}No cpufreq scaling available on this system (common in VMs) - skipped.${RST}\n"
  fi
}

memory_behavior() {
  printf "  ${YLW}Current swappiness: ${SWAPPINESS}. New value (0-100):${RST} "
  read -r new_swap
  if [[ "$new_swap" =~ ^[0-9]+$ ]] && [ "$new_swap" -ge 0 ] && [ "$new_swap" -le 100 ]; then
    ensure_sudo || return
    sudo sysctl -w vm.swappiness="$new_swap" > /dev/null && persist_swappiness "$new_swap" ||
      { printf "  ${RED}That couldn't be set.${RST}\n"; return 1; }
    printf "  ${GRN}Swappiness set to: ${new_swap} (persists across reboots)${RST}\n"
  else
    printf "  ${RED}Invalid. Must be 0-100.${RST}\n"; return 1
  fi
}

reclaim_memory() {
  ensure_sudo || return
  printf "  ${YLW}Dropping caches...${RST}\n"
  sync
  sudo /usr/share/reyos/bin/reyos-admin drop-caches || { printf "  ${RED}That didn't work.${RST}\n"; return 1; }
  read -r _ _ MEM_FREE _ < <(free -m | grep '^Mem:')
  printf "  ${GRN}Done. Free RAM: ${MEM_FREE} MB${RST}\n"
}

swap_control() {
  local back=""
  ensure_sudo || return
  SWAP_ON=$(swapon --show 2>/dev/null | tail -n +2 | grep -c ".")
  if [ "$SWAP_ON" -gt 0 ]; then
    printf "  ${YLW}Disabling swap...${RST}\n"
    # swapoff -a only affects the running session -- systemd regenerates
    # the swap unit from fstab on every boot, so mask it (an
    # /etc/systemd/system mask always wins over that generated unit)
    # instead of editing fstab directly.
    mapfile -t SWAP_UNITS < <(swapon --show=NAME --noheadings 2>/dev/null | \
      while read -r dev; do systemd-escape --path --suffix=swap "$dev"; done)
    sudo swapoff -a || { printf "  ${RED}Not all swap could be turned off (is there enough free memory?). After a restart it's as before.${RST}\n"; return 1; }
    for unit in "${SWAP_UNITS[@]}"; do
      [ -z "$unit" ] || sudo systemctl mask "$unit" > /dev/null 2>&1 || back=1
    done
    if [ -n "$back" ]; then printf "  ${YLW}Swap is off now, but some of it comes back after a restart.${RST}\n"; return 1; fi
    printf "  ${GRN}Swap disabled${RST} (stays off after reboot)\n"
  else
    printf "  ${YLW}Enabling swap...${RST}\n"
    mapfile -t MASKED_UNITS < <(systemctl list-unit-files --type=swap --state=masked \
      --no-legend --plain 2>/dev/null | awk '{print $1}')
    for unit in "${MASKED_UNITS[@]}"; do
      [ -n "$unit" ] && sudo systemctl unmask "$unit" > /dev/null 2>&1
    done
    sudo swapon -a && printf "  ${GRN}Swap enabled.${RST}\n" || { printf "  ${RED}Swap couldn't be turned on.${RST}\n"; return 1; }
  fi
}

empty_trash() {
  TRASH_SIZE=$(du -sh ~/.local/share/Trash/files/ 2>/dev/null | cut -f1)
  printf "  ${DIM}Trash size: ${TRASH_SIZE:-0}${RST}\n"
  find ~/.local/share/Trash/files -mindepth 1 -maxdepth 1 -printf '    %f\n' 2>/dev/null
  printf "  ${YLW}Empty trash? (y/N):${RST} "
  read -r confirm
  if [[ "$confirm" =~ ^[Yy]$ ]]; then
    rm -rf ~/.local/share/Trash/files/* ~/.local/share/Trash/info/* 2>/dev/null
    printf "  ${GRN}Trash emptied.${RST}\n"
  else
    printf "  ${DIM}Cancelled.${RST}\n"
  fi
}

flatpak_updates() {
  if flatpak update -y --noninteractive; then printf "  ${GRN}Done.${RST}\n"; else printf "  ${RED}Some couldn't be updated.${RST}\n"; return 1; fi
}

restart_machine() {
  local confirm
  printf "  ${RED}Restart machine? (y/N):${RST} "
  read -r confirm
  if [[ "$confirm" =~ ^[Yy]$ ]]; then
    printf "  ${YLW}Restarting...${RST}\n"
    sudo reboot   # allowed without a password, like updates
  else
    printf "  ${DIM}Cancelled.${RST}\n"
  fi
}

# Someone's own additions: a script that starts this menu can name a file with
# MENU_TITLE, extra_rows (draws rows with crow) and extra_choice (gets what was
# typed; returns 1 if it isn't one of its own).
if [ -n "${REYOS_TOOLS_EXTRA:-}" ] && [ -f "$REYOS_TOOLS_EXTRA" ]; then
  # shellcheck source=/dev/null
  . "$REYOS_TOOLS_EXTRA"
fi

while true; do
  reopen_if_updated
  start_update_check
  draw_menu
  start_stats_refresh

  read -r choice
  stop_stats_refresh

  case $choice in
    1) htop ;;
    2) box_run "BALANCED DEFAULTS" balanced_defaults ;;
    3) show_cpu_hogs ;;
    4) box_run "CPU POWER MODE" cpu_power_mode ;;
    5) box_run "MEMORY BEHAVIOR" memory_behavior ;;
    6) box_run "RECLAIM MEMORY" reclaim_memory ;;
    7) box_run "SWAP CONTROL" swap_control ;;
    8) system_updates ;;
    9) box_run "UPDATE FLATPAK APPS" flatpak_updates ;;
    10) box_run "EMPTY TRASH" empty_trash ;;
    11) box_run "FIX PERMISSIONS" fix_permissions ;;
    12) show_network ;;
    13) box_run "SEND FILES OVER LAN" copy_network ;;
    14) show_disk ;;
    15) package_inspector ;;
    16) firewall_menu ;;
    17) services_menu ;;
    18) fix_menu ;;
    19) move_menu ;;
    r|R) box_run "RESTART MACHINE" restart_machine ;;
    0) printf "\n  ${GRN}Goodbye!${RST}\n\n"; exit 0 ;;
    "") : ;;
    *) if ! declare -F extra_choice >/dev/null || ! extra_choice "$choice"; then
         printf "  ${RED}Invalid option.${RST}\n"; sleep 1
       fi ;;
  esac
done
# End of the menu.
