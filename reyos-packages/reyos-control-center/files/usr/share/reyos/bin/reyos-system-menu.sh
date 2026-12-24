#!/bin/bash
#
# ReyOS System Tools — terminal quick-launcher for system care, updates,
# network, and disk utilities. Adapted from a personal dev-machine tool;
# trimmed to remove anything tied to one person's own infrastructure
# (hardcoded passwords, a specific Raspberry Pi, a curated personal app
# list) so it's safe to ship to every real ReyOS install.

# Force a UTF-8 locale for this script's own string-length math regardless
# of the caller's environment. Without it (confirmed live: LANG/LC_ALL both
# empty, LC_CTYPE falls back to POSIX/C), bash's ${#var} counts *bytes*,
# not characters -- every row renders fine except the CPU/RAM stats row,
# whose progress bars use multi-byte UTF-8 block characters (█/░, 3 bytes
# each in UTF-8). That row's padding came out short by 2 bytes per filled
# bar segment, so its right border landed several columns before every
# other row's, making the whole box's right edge visibly ragged.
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

STAT_ROW=0     # zero-indexed row where stats start -- computed fresh in draw_menu()
STATS_PID=""   # background live-stats loop, running only while the menu waits for input
PROMPT_ROW=0   # zero-indexed row of the in-menu input field -- computed fresh in draw_menu()
PROMPT_COL=19  # column immediately after "  Select option: "

SUDO_READY=0
SUDO_KEEPALIVE_PID=""
ensure_sudo() {
  [ "$SUDO_READY" -eq 1 ] && return 0
  if ! sudo -n true 2>/dev/null; then
    echo ""
    printf "  ${YLW}Sudo password required for this action.${RST}\n"
    sudo -v || { printf "  ${RED}Authentication failed.${RST}\n"; return 1; }
  fi
  # keep the sudo credential cache alive for the rest of the session so
  # later actions (updates, system care, permissions, reboot...)
  # don't prompt again
  ( while kill -0 "$$" 2>/dev/null; do sudo -n true 2>/dev/null; sleep 60; done ) &
  disown
  SUDO_KEEPALIVE_PID=$!
  SUDO_READY=1
}

# `sysctl -w` only changes live kernel state -- persist the same value to a
# sysctl.d drop-in so it survives reboot instead of silently reverting.
persist_swappiness() {
  printf 'vm.swappiness=%s\n' "$1" | sudo tee /etc/sysctl.d/99-reyos-swappiness.conf > /dev/null
}

pkg_check_updates() { checkupdates 2>/dev/null; }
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
  if command -v reyos-channel >/dev/null; then
    sudo reyos-channel upgrade --yes
  else
    sudo pacman -Syu
  fi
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
  [ "$TW" -gt 100 ] && TW=100
  IW=$((TW - 4))
  LINE=$(printf '═%.0s' $(seq 1 $((TW - 2))))
  TOP="${CYN}╔${LINE}╗${RST}"
  MID="${CYN}╠${LINE}╣${RST}"
  BOT="${CYN}╚${LINE}╝${RST}"
}

row() {
  printf "${CYN}║${RST} %-${IW}s ${CYN}║${RST}\n" "$1"
  LINE_COUNT=$((LINE_COUNT + 1))
}

crow() {
  local visible
  visible=$(printf '%s' "$1" | sed 's/\x1b\[[0-9;]*m//g')
  local pad=$(( IW - ${#visible} ))
  [ "$pad" -lt 0 ] && pad=0
  printf "${CYN}║${RST} %s%${pad}s ${CYN}║${RST}\n" "$1" ""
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

# Exactly 5 lines — called for both initial draw and live refresh
print_stats() {
  local cpu_bar="" ram_bar="" i filled empty
  filled=$(awk -v c="$CPU" 'BEGIN{printf "%d", c/10+0}')
  empty=$(( 10 - filled ))
  for ((i=0; i<filled; i++)); do cpu_bar+="█"; done
  for ((i=0; i<empty;  i++)); do cpu_bar+="░"; done
  filled=$(awk -v u="$MEM_USED" -v t="$MEM_TOTAL" 'BEGIN{if(t>0)printf "%d",(u/t)*10;else print 0}')
  empty=$(( 10 - filled ))
  for ((i=0; i<filled; i++)); do ram_bar+="█"; done
  for ((i=0; i<empty;  i++)); do ram_bar+="░"; done
  crow "  ${YLW}CPU${RST}  ${cpu_bar}  ${YLW}${CPU}%${RST}          ${GRN}RAM${RST}  ${ram_bar}  ${GRN}${MEM_USED} / ${MEM_TOTAL} MB  (${MEM_PCT}%)${RST}"
  crow "  ${DIM}Swap  ${SWAP_USED} / ${SWAP_TOTAL} MB   ·   Status  ${RST}${CYN}${SWAP_STATUS}${RST}"
  row  ""
  crow "  ${DIM}Governor${RST}  ${CYN}${GOVERNOR}${RST}   ${DIM}·   Swappiness${RST}  ${CYN}${SWAPPINESS}${RST}   ${DIM}·   Up${RST}  ${CYN}${UPTIME}${RST}"
  row  ""
}

refresh_stats() {
  gather_stats
  tput cup $STAT_ROW 0
  print_stats
}

# Redraw the stats rows once a second while the menu waits for a choice.
# Each frame is built first and written in one printf, between a cursor
# save/restore, so whatever the user is typing at the prompt stays put.
start_stats_refresh() {
  # If the menu is taller than the window it has scrolled and the stats
  # rows are no longer where STAT_ROW says, so leave them alone.
  [ "$((PROMPT_ROW + 2))" -lt "$TERM_ROWS" ] 2>/dev/null || return
  (
    trap 'exit 0' TERM
    while sleep 0.8; do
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
    crow "  ${WHT}CPU HOGS${RST}   ${DIM}$(date '+%H:%M:%S')${RST}    ${YLW}[R]${RST} refresh   ${YLW}[K]${RST} kill   ${RED}[Q]${RST} quit"
    printf '%s\n' "$MID"
    crow "  ${WHT}$(printf '%-7s  %-12s  %-6s  %-6s  %-6s  %-9s  %s' 'PID' 'USER' 'CPU%' 'MEM%' 'STAT' 'TIME' 'COMMAND')${RST}"
    printf '%s\n' "$MID"
    while read -r user pid cpu mem stat time cmd; do
      if   awk "BEGIN{exit !($cpu+0 >= 50)}"; then col=$RED
      elif awk "BEGIN{exit !($cpu+0 >= 20)}"; then col=$YLW
      else col=$GRN; fi
      crow "  $(printf '%-7s  %-12s' "$pid" "$user")  ${col}$(printf '%-6s' "$cpu")${RST}  $(printf '%-6s  %-6s  %-9s  %s' "$mem" "$stat" "$time" "$cmd")"
    done < <(ps aux --sort=-%cpu | awk 'NR>1 {print $1,$2,$3,$4,$8,$10,$11}' | head -20)
    printf '%s\n' "$BOT"
    echo ""
    printf "  ${YLW}Press R to refresh, K to kill a process, Q to quit:${RST} "
    read -rn1 key
    echo ""
    case "$key" in
      [Qq]) break ;;
      [Kk]) kill_process ;;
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
  echo ""
  printf "  ${YLW}PID to kill (blank to cancel):${RST} "
  read -r pid
  [ -z "$pid" ] && return
  if ! [[ "$pid" =~ ^[0-9]+$ ]]; then
    printf "  ${RED}Not a valid PID.${RST}\n"; sleep 1; return
  fi
  if ! kill -0 "$pid" 2>/dev/null && ! sudo kill -0 "$pid" 2>/dev/null; then
    printf "  ${RED}No such process (PID %s).${RST}\n" "$pid"; sleep 1; return
  fi
  if [ "$pid" -eq 1 ]; then
    printf "  ${RED}Refusing to kill PID 1 (init) -- this would take down the whole system.${RST}\n"; sleep 2; return
  fi
  # Walk up from this menu's own PID through its parents (shell, sudo
  # keepalive) -- refuses killing any process this session's own control
  # flow depends on, not just an exact-PID match on $$.
  target_pgid=$$
  while [ -n "$target_pgid" ] && [ "$target_pgid" -ne 0 ]; do
    if [ "$pid" -eq "$target_pgid" ]; then
      printf "  ${RED}Refusing to kill PID %s -- it's part of this menu's own process tree.${RST}\n" "$pid"; sleep 2; return
    fi
    target_pgid=$(ps -o ppid= -p "$target_pgid" 2>/dev/null | tr -d ' ')
  done

  pname=$(ps -o comm= -p "$pid" 2>/dev/null)
  powner=$(ps -o user= -p "$pid" 2>/dev/null)
  printf "  ${GRN}PID %s${RST}  %s  ${DIM}(owner: %s)${RST}\n" "$pid" "${pname:-?}" "${powner:-?}"
  printf "  ${YLW}Send SIGTERM? (y/N):${RST} "
  read -r confirm
  [[ "$confirm" =~ ^[Yy]$ ]] || { printf "  ${DIM}Cancelled.${RST}\n"; sleep 1; return; }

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
  sleep 1
}

copy_network() {
  echo ""
  printf "  ${YLW}What to copy?  [1] File   [2] Folder   [0] Cancel:${RST} "
  read -r type_choice
  case $type_choice in
    1) src=$(zenity --file-selection \
         --title="Select file to copy" \
         --filename="$HOME/" 2>/dev/null) ;;
    2) src=$(zenity --file-selection --directory \
         --title="Select folder to copy" \
         --filename="$HOME/" 2>/dev/null) ;;
    0|"") printf "  ${DIM}Cancelled.${RST}\n"; sleep 1; return ;;
    *)    printf "  ${RED}Invalid.${RST}\n"; sleep 1; return ;;
  esac
  [ -z "$src" ] && printf "  ${DIM}Cancelled.${RST}\n" && return
  printf "  ${GRN}Selected:${RST} %s\n" "$src"
  echo ""
  printf "  ${YLW}Host (user@ip):${RST} "; read -r RHOST
  [ -z "$RHOST" ] && printf "  ${DIM}Cancelled.${RST}\n" && return
  printf "  ${YLW}Destination path [default: ~/]:${RST} "; read -r rdest
  [ -z "$rdest" ] && rdest="~/"

  echo ""
  printf "  ${CYN}Copying '%s'  →  %s:%s ...${RST}\n\n" "$src" "$RHOST" "$rdest"
  rsync -avh --progress -e "ssh -o StrictHostKeyChecking=accept-new" "$src" "${RHOST}:${rdest}"
  local rc=$?
  echo ""
  [ $rc -eq 0 ] && printf "  ${GRN}Done.${RST}\n" || printf "  ${RED}rsync failed (exit %d).${RST}\n" "$rc"
  read -rp "  Press Enter to return to menu..."
}

show_network() {
  local key
  while true; do
    clear
    borders
    printf '%s\n' "$TOP"
    crow "  ${WHT}NETWORK INFO${RST}   ${DIM}$(date '+%H:%M:%S')${RST}    ${YLW}[R]${RST} refresh   ${RED}[Q]${RST} quit"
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
    printf '%s\n' "$BOT"
    echo ""
    printf "  ${YLW}Press R to refresh, Q to quit:${RST} "
    read -rn1 key
    [[ "$key" =~ ^[Qq]$ ]] && break
  done
}

# Same boxed look as the main menu, prompt inside the box.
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
  crow "  ${CYN}[2]${RST}  Install updates (whole system, from your update channel)"
  crow "  ${CYN}[3]${RST}  Remove old packages (frees disk space)"
  border_line "$MID"
  crow "  ${RED}[0]${RST}  Back"
  border_line "$MID"
  crow "  ${YLW}Select option:${RST} "
  printf '%s\n' "$BOT"
  # Back up onto the prompt line, after "║   Select option: ".
  printf '\033[2A\r\033[19C'
}

move_menu() {
  local ch tool=/usr/share/reyos/bin/reyos-move.sh
  while true; do
    clear
    borders
    border_line "$TOP"
    crow "  ${WHT}MOVE TO A NEW COMPUTER${RST}   ${DIM}both on the same network, both with ReyOS${RST}"
    border_line "$MID"
    crow "  ${DIM}On the NEW computer${RST}"
    crow "  ${CYN}[1]${RST}  Get ready to receive"
    crow "  ${DIM}On the OLD computer${RST}"
    crow "  ${CYN}[2]${RST}  Copy to a new computer (nothing is deleted here)"
    crow "  ${DIM}On the NEW computer, after the copy${RST}"
    crow "  ${CYN}[3]${RST}  Install the apps the old computer had"
    crow "  ${CYN}[4]${RST}  Stop receiving"
    border_line "$MID"
    crow "  ${RED}[0]${RST}  Back"
    border_line "$MID"
    crow "  ${YLW}Select option:${RST} "
    printf '%s\n' "$BOT"
    printf '\033[2A\r\033[19C'
    read -r ch
    printf '\n\n'
    case $ch in
      1) ensure_sudo && "$tool" receive ;;
      2) "$tool" send ;;
      3) ensure_sudo && "$tool" apps ;;
      4) ensure_sudo && "$tool" stop ;;
      0|"") return ;;
      *) printf "  Invalid selection.\n" ;;
    esac
    read -rp "  Press Enter to return..."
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
    crow "  ${RED}[0]${RST}  Back"
    border_line "$MID"
    crow "  ${YLW}Select option:${RST} "
    printf '%s\n' "$BOT"
    printf '\033[2A\r\033[19C'
    read -r ch
    printf '\n\n'
    case $ch in
      1) "$tool" check ;;
      2) ensure_sudo && "$tool" repair ;;
      3) system_updates; continue ;;
      4) ensure_sudo && "$tool" desktop ;;
      0|"") return ;;
      *) printf "  Invalid selection.\n" ;;
    esac
    read -rp "  Press Enter to return..."
  done
}

system_updates() {
  local updates update_rc confirm log_before changed
  while true; do
    draw_updates_menu
    read -r upd_choice
    # Enter left the cursor on the box's bottom border; start below it.
    printf '\n'
    case $upd_choice in
      1) printf "\n  ${CYN}Checking for updates...${RST}\n"
         updates=$(pkg_check_updates); update_rc=$?
         if [ "$update_rc" -eq 0 ]; then printf "%s\n" "$updates"; elif [ "$update_rc" -eq 2 ]; then printf "  Your packages are up to date.\n"; else printf "  Could not check updates. Verify your network connection.\n"; fi
         read -rp "  Press Enter to return..." ;;
      2) ensure_sudo || continue
         log_before=$(wc -l < /var/log/pacman.log 2>/dev/null || echo 0)
         printf "\n  ${CYN}Updating the whole system from your update channel...${RST}\n\n"
         if pkg_full; then
           touch "$UPDATE_STAMP"
           # Only what this run actually upgraded/installed counts (pacman
           # says "there is nothing to do" otherwise).
           changed=$(tail -n +"$((log_before + 1))" /var/log/pacman.log 2>/dev/null | grep -cE '\[ALPM\] (upgraded|installed|reinstalled|downgraded) ')
           if [ "${changed:-0}" -eq 0 ]; then
             printf "\n  ${GRN}Already up to date${RST} -- nothing to install.\n"
           else
             printf "\n  ${GRN}Updates installed:${RST} %s package(s).\n" "$changed"
           fi
           # Same restart prompt as Control Center's Updates page.
           if [ "${changed:-0}" -gt 0 ]; then
             printf "\n  ${YLW}Restart to finish updating${RST} -- the desktop and your apps keep\n  using the old versions until you restart. Save any open work first.\n"
             printf "  Restart now? (y/N): "; read -r confirm
             if [[ "$confirm" =~ ^[Yy]$ ]]; then
               qdbus6 org.kde.Shutdown /Shutdown org.kde.Shutdown.logoutAndReboot 2>/dev/null || systemctl reboot
               return
             fi
           fi
         else printf "\n  ${RED}Update failed${RST} -- see the messages above.\n"; fi
         read -rp "  Press Enter to return..." ;;
      3) ensure_sudo || continue
         printf "\n  Removes packages nothing needs anymore and deletes downloaded\n  copies of old package versions (frees disk space).\n"
         printf "  Remove old packages now? (y/N): "; read -r confirm
         if [[ "$confirm" =~ ^[Yy]$ ]]; then pkg_clean; else printf "  ${DIM}Cancelled.${RST}\n"; fi
         read -rp "  Press Enter to return..." ;;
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
    crow "  ${WHT}DISK SPACE${RST}   ${DIM}$(date '+%a %d %b %Y  %H:%M:%S')${RST}    ${YLW}[R]${RST} refresh   ${RED}[Q]${RST} quit"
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

    crow "  ${YLW}LARGEST ITEMS IN ~/${RST}   ${DIM}(top 15 — node_modules/.git excluded)${RST}"
    printf '%s\n' "$MID"
    while IFS=$'\t' read -r sz path; do
      crow "  ${CYN}$(printf '%7s' "$sz")${RST}  $path"
    done < <(du -sh \
               --exclude='node_modules' \
               --exclude='.git' \
               --exclude='.cache' \
               "$HOME"/* 2>/dev/null \
             | sort -rh | head -15)
    printf '%s\n' "$BOT"
    echo ""
    printf "  ${YLW}Press R to refresh, Q to quit:${RST} "
    read -rn1 key
    [[ "$key" =~ ^[Qq]$ ]] && break
  done
}

package_inspector() {
  local term matches count idx choice pkg action confirm required_by
  echo ""
  printf "  ${WHT}Package Inspector${RST}\n\n"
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
    printf '%s\n' "$BOT"
    echo ""
    printf "  ${RED}[D]${RST}  Delete this package    ${RED}[Q]${RST}  Back to menu\n"
    printf "  ${YLW}Select: ${RST}"
    read -rn1 action
    echo ""
    case $action in
      [Dd])
        required_by=$(pacman -Qi -- "$pkg" 2>/dev/null | awk -F': ' '/^Required By/{print $2}')
        echo ""
        if [ -n "$required_by" ] && [ "$required_by" != "None" ]; then
          printf "  ${RED}Warning: other installed packages depend on this one:${RST}\n  %s\n" "$required_by"
        fi
        printf "  ${RED}Remove %s and its unused dependencies? Type the package name to confirm: ${RST}" "$pkg"
        read -r confirm
        if [ "$confirm" != "$pkg" ]; then
          printf "  ${DIM}Cancelled -- typed name didn't match.${RST}\n"
          read -rp "  Press Enter to return..."
          continue
        fi
        ensure_sudo || { read -rp "  Press Enter to return..."; continue; }
        if sudo pacman -Rns --noconfirm -- "$pkg"; then
          printf "  ${GRN}Removed: %s${RST}\n" "$pkg"
          read -rp "  Press Enter to return to menu..."
          return
        else
          printf "  ${RED}Removal failed -- see pacman's output above.${RST}\n"
          read -rp "  Press Enter to return..."
        fi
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
    crow "  ${WHT}${title}${RST}   ${DIM}$(date '+%H:%M:%S')${RST}    ${YLW}[R]${RST} refresh   ${RED}[Q]${RST} quit"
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
    printf '%s\n' "$BOT"
    echo ""
    printf "  ${YLW}Press R to refresh, Q to quit:${RST} "
    read -rn1 key
    [[ "$key" =~ ^[Qq]$ ]] && break
  done
}

toggle_service() {
  local action="$1" svc_input matches count idx choice unit confirm cur_state verb
  echo ""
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
  read -rp "  Press Enter to return..."
}

services_menu() {
  local svc_choice
  while true; do
    echo ""
    printf "  ${WHT}Services${RST}\n\n"
    printf "  ${YLW}[1]${RST}  List enabled services\n"
    printf "  ${YLW}[2]${RST}  List disabled services\n"
    printf "  ${YLW}[3]${RST}  Enable a service (by name)\n"
    printf "  ${YLW}[4]${RST}  Disable a service (by name)\n"
    printf "  ${RED}[0]${RST}  Back\n\n  Select: "
    read -r svc_choice
    case $svc_choice in
      1) show_service_list enabled ;;
      2) show_service_list disabled ;;
      3) toggle_service enable ;;
      4) toggle_service disable ;;
      0|"") return ;;
      *) printf "  ${RED}Invalid selection.${RST}\n" ;;
    esac
  done
}

firewall_menu() {
  local fw_choice rule_input confirm status_line
  while true; do
    echo ""
    printf "  ${WHT}Firewall (ufw)${RST}\n\n"
    status_line=$(sudo ufw status verbose 2>/dev/null | head -1)
    printf "  ${DIM}%s${RST}\n\n" "${status_line:-Status unknown -- try Enter to authenticate.}"
    printf "  ${YLW}[1]${RST}  Enable firewall\n"
    printf "  ${YLW}[2]${RST}  Disable firewall\n"
    printf "  ${YLW}[3]${RST}  Allow a port/service\n"
    printf "  ${YLW}[4]${RST}  Deny a port/service\n"
    printf "  ${YLW}[5]${RST}  Remove a rule\n"
    printf "  ${RED}[0]${RST}  Back\n\n  Select: "
    read -r fw_choice
    case $fw_choice in
      1) ensure_sudo || continue
         # Enabling with default-deny-incoming and no SSH rule cuts off the
         # very session used to enable it if sshd is running -- keep 22/tcp
         # open automatically, same safety the GUI's Firewall page applies.
         if sudo systemctl is-active --quiet sshd 2>/dev/null; then
           sudo ufw allow 22/tcp > /dev/null 2>&1
           printf "  ${DIM}SSH access on 22/tcp kept open automatically.${RST}\n"
         fi
         sudo ufw --force enable && printf "  ${GRN}Firewall enabled.${RST}\n" || printf "  ${RED}Failed to enable firewall.${RST}\n"
         read -rp "  Press Enter to return..." ;;
      2) ensure_sudo || continue
         sudo ufw disable && printf "  ${GRN}Firewall disabled.${RST}\n" || printf "  ${RED}Failed to disable firewall.${RST}\n"
         read -rp "  Press Enter to return..." ;;
      3) printf "  ${YLW}Port/service to allow (e.g. 22, 8080/tcp, ssh): ${RST}"; read -r rule_input
         [ -z "$rule_input" ] && { printf "  ${DIM}Cancelled.${RST}\n"; continue; }
         ensure_sudo || continue
         sudo ufw allow "$rule_input" && printf "  ${GRN}Allowed: %s${RST}\n" "$rule_input" || printf "  ${RED}Failed to add rule.${RST}\n"
         read -rp "  Press Enter to return..." ;;
      4) printf "  ${YLW}Port/service to deny (e.g. 22, 8080/tcp, ssh): ${RST}"; read -r rule_input
         [ -z "$rule_input" ] && { printf "  ${DIM}Cancelled.${RST}\n"; continue; }
         ensure_sudo || continue
         sudo ufw deny "$rule_input" && printf "  ${GRN}Denied: %s${RST}\n" "$rule_input" || printf "  ${RED}Failed to add rule.${RST}\n"
         read -rp "  Press Enter to return..." ;;
      5) ensure_sudo || continue
         echo ""
         sudo ufw status numbered 2>/dev/null | grep '^\[' | while IFS= read -r l; do printf "  %s\n" "$l"; done
         echo ""
         printf "  ${YLW}Rule number to delete (blank to cancel): ${RST}"; read -r rule_input
         [ -z "$rule_input" ] && { printf "  ${DIM}Cancelled.${RST}\n"; continue; }
         [[ "$rule_input" =~ ^[0-9]+$ ]] || { printf "  ${RED}Invalid -- enter the number shown in brackets.${RST}\n"; continue; }
         sudo ufw --force delete "$rule_input" && printf "  ${GRN}Rule removed.${RST}\n" || printf "  ${RED}Failed to remove rule.${RST}\n"
         read -rp "  Press Enter to return..." ;;
      0|"") return ;;
      *) printf "  ${RED}Invalid selection.${RST}\n" ;;
    esac
  done
}

fix_permissions() {
  local mode choice target canonical file_count pm_type pm_val confirm
  echo ""
  printf "  ${WHT}Fix Permissions${RST}\n\n"
  printf "  ${YLW}[1]${RST}  Fix a folder inside your home directory\n"
  printf "  ${YLW}[2]${RST}  Make a file executable inside your home directory\n"
  printf "  ${RED}[0]${RST}  Cancel\n\n"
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
      printf "  ${YLW}[1]${RST}  Pick a folder\n  ${YLW}[2]${RST}  Enter a path\n  ${RED}[0]${RST}  Cancel\n\n  Select: "; read -r choice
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
      printf "  ${YLW}[1]${RST} Add owner write access\n  ${YLW}[2]${RST} Take ownership and add owner read/write\n  ${YLW}[3]${RST} Apply a numeric chmod mode\n  ${RED}[0]${RST} Cancel\n\n  Select: "; read -r pm_type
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

msec() { crow "  ${DIM}── $1${RST}"; }

draw_menu() {
  clear
  borders
  gather_stats
  LINE_COUNT=0

  # ── Header ──────────────────────────────────────────────
  border_line "$TOP"
  crow "  ${WHT}${MENU_TITLE:-REYOS SYSTEM TOOLS}${RST}   ${DIM}${USER}${RST}"
  border_line "$MID"
  STAT_ROW=$LINE_COUNT
  print_stats

  # ── PERFORMANCE ─────────────────────────────────────────
  msec "SYSTEM CARE"
  mpair " 1" "Manage processes"     "$GRN"  " 2" "Balanced defaults"   "$YLW"
  mpair " 3" "Resource usage"       "$GRN"  " 4" "CPU power mode"      "$GRN"
  mpair " 5" "Memory behavior"      "$GRN"  " 6" "Reclaim memory"      "$GRN"
  mpair " 7" "Swap control"         "$GRN"  " R" "Restart machine"     "$RED"

  # ── SYSTEM ──────────────────────────────────────────────
  msec "SYSTEM"
  mpair " 8" "System updates"       "$CYN"  " 9" "Flatpak update"      "$CYN"
  mpair "10" "Empty trash"          "$CYN"  "11" "Fix permissions"     "$CYN"

  # ── NETWORK & STORAGE ───────────────────────────────────
  msec "NETWORK & STORAGE"
  mpair "12" "Network info"         "$CYN"  "13" "Send file/folder to network"  "$CYN"
  crow  "  ${CYN}[14]${RST}  Disk space"

  # ── SECURITY ─────────────────────────────────────────────
  msec "SECURITY"
  crow  "  ${CYN}[15]${RST}  Package inspector — view info, delete"
  crow  "  ${CYN}[16]${RST}  Firewall — enable/disable, allow/deny, remove rules"
  crow  "  ${CYN}[17]${RST}  Services — enable/disable by name, view enabled/disabled"

  msec "REPAIR & SETUP"
  crow  "  ${CYN}[18]${RST}  Login screen is black — check, repair, start the desktop"
  crow  "  ${CYN}[19]${RST}  Move to a new computer — copy files, settings and apps"
  if declare -F extra_rows >/dev/null; then extra_rows; fi

  border_line "$MID"
  crow "  ${RED}[ 0]${RST}  Exit"
  border_line "$MID"
  # Capture the row the "Select option:" line lands on before printing it --
  # LINE_COUNT is a running tally of every line drawn so far (incremented by
  # row()/crow()/border_line()), so this stays correct no matter how many
  # rows the menu above it grows or shrinks by, instead of a hardcoded
  # row number silently going stale every time a menu item is added.
  PROMPT_ROW=$LINE_COUNT
  crow "  ${YLW}Select option:${RST} "
  printf '%s\n' "$BOT"
  # Keep typed input on the Select option line without resizing the
  # terminal. If the whole menu is taller than the terminal window, it has
  # already auto-scrolled by the time we get here -- the "Select option:"
  # line we just printed is guaranteed to be sitting on the terminal's own
  # last visible row (it was the last thing printed), so target that row
  # directly instead of the original absolute PROMPT_ROW, which would now
  # point above the visible area and put the cursor in the wrong place (or,
  # with the old skip-entirely guard, leave it wherever printf happened to
  # land -- one row below the box).
  read_term_size
  if [ -n "$TERM_ROWS" ] && [ "$TERM_ROWS" -gt 0 ] 2>/dev/null; then
    # Once total output (PROMPT_ROW + the prompt's own line + $BOT after
    # it = PROMPT_ROW+2 lines) exceeds the terminal's height, the terminal
    # has auto-scrolled and $BOT -- not the prompt line -- sits on the
    # actual bottom row; the prompt is exactly one row above that. Below
    # that threshold nothing has scrolled and the absolute PROMPT_ROW is
    # still correct as-is. min() unifies both cases in one formula instead
    # of a hand-tuned threshold that has to be re-derived by hand (and has
    # twice landed off-by-one) every time the menu's line count changes.
    LAST_ROW=$((TERM_ROWS - 2))
    [ "$LAST_ROW" -lt 0 ] && LAST_ROW=0
    CUP_ROW=$PROMPT_ROW
    [ "$LAST_ROW" -lt "$CUP_ROW" ] && CUP_ROW=$LAST_ROW
    tput cup "$CUP_ROW" "$PROMPT_COL"
  fi
}

cleanup() {
  stop_stats_refresh
  tput cnorm
  echo ''
  [ -n "$SUDO_KEEPALIVE_PID" ] && kill "$SUDO_KEEPALIVE_PID" 2>/dev/null
}
trap cleanup EXIT INT TERM

# Someone's own additions: a script that starts this menu can name a file with
# MENU_TITLE, extra_rows (draws rows with crow) and extra_choice (gets what was
# typed; returns 1 if it isn't one of its own).
if [ -n "${REYOS_TOOLS_EXTRA:-}" ] && [ -f "$REYOS_TOOLS_EXTRA" ]; then
  # shellcheck source=/dev/null
  . "$REYOS_TOOLS_EXTRA"
fi

while true; do
  draw_menu
  start_stats_refresh

  read -r choice
  stop_stats_refresh

  case $choice in
    1) htop ;;
    2) echo ""
       ensure_sudo || { read -rp "  Press Enter to return to menu..."; continue; }
       printf "  ${YLW}Applying balanced ReyOS defaults...${RST}\n"
       if compgen -G "/sys/devices/system/cpu/cpu*/cpufreq/scaling_governor" > /dev/null; then
         BALANCED_GOV="schedutil"
         grep -qw "$BALANCED_GOV" /sys/devices/system/cpu/cpu0/cpufreq/scaling_available_governors 2>/dev/null || BALANCED_GOV="ondemand"
         for cpu_path in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do
           echo "$BALANCED_GOV" | sudo tee "$cpu_path" > /dev/null
         done
         GOVERNOR="$BALANCED_GOV"
       else
         printf "  ${DIM}No CPU power controls available on this system (common in VMs).${RST}\n"
       fi
       sudo sysctl -w vm.swappiness=60 > /dev/null
       persist_swappiness 60
       SWAPPINESS=60
       printf "  ${GRN}Balanced defaults applied.${RST} Normal memory behavior now persists across reboots.\n"
       read -rp "  Press Enter to return to menu..." ;;
    3) show_cpu_hogs ;;
    4) echo ""
       printf "  ${YLW}Select CPU power mode — [1] balanced (schedutil)  [2] responsive (ondemand)  [3] saver:${RST} "
       read -r gov_choice
       case $gov_choice in
         1) GOV="schedutil" ;;
         2) GOV="ondemand" ;;
         3) GOV="powersave" ;;
         *) printf "  ${RED}Invalid.${RST}\n"; sleep 1; continue ;;
       esac
       ensure_sudo || { read -rp "  Press Enter to return to menu..."; continue; }
       if compgen -G "/sys/devices/system/cpu/cpu*/cpufreq/scaling_governor" > /dev/null; then
         for cpu_path in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do
           echo "$GOV" | sudo tee "$cpu_path" > /dev/null
         done
         printf "  ${GRN}Governor set to: ${GOV}${RST}\n"
       else
         printf "  ${DIM}No cpufreq scaling available on this system (common in VMs) — skipped.${RST}\n"
       fi
       read -rp "  Press Enter to return to menu..." ;;
    5) echo ""
       printf "  ${YLW}Current swappiness: ${SWAPPINESS}. New value (0–100):${RST} "
       read -r new_swap
       if [[ "$new_swap" =~ ^[0-9]+$ ]] && [ "$new_swap" -ge 0 ] && [ "$new_swap" -le 100 ]; then
         ensure_sudo || { read -rp "  Press Enter to return to menu..."; continue; }
         sudo sysctl -w vm.swappiness="$new_swap" > /dev/null
         persist_swappiness "$new_swap"
         printf "  ${GRN}Swappiness set to: ${new_swap} (persists across reboots)${RST}\n"
       else
         printf "  ${RED}Invalid. Must be 0–100.${RST}\n"
       fi
       read -rp "  Press Enter to return to menu..." ;;
    6) echo ""
       ensure_sudo || { read -rp "  Press Enter to return to menu..."; continue; }
       printf "  ${YLW}Dropping caches...${RST}\n"
       sync
       sudo /usr/share/reyos/bin/reyos-admin drop-caches
       read -r _ _ MEM_FREE _ < <(free -m | grep '^Mem:')
       printf "  ${GRN}Done. Free RAM: ${MEM_FREE} MB${RST}\n"
       read -rp "  Press Enter to return to menu..." ;;
    7) echo ""
       ensure_sudo || { read -rp "  Press Enter to return to menu..."; continue; }
       SWAP_ON=$(swapon --show 2>/dev/null | tail -n +2 | grep -c ".")
       if [ "$SWAP_ON" -gt 0 ]; then
         printf "  ${YLW}Disabling swap...${RST}\n"
         # swapoff -a only affects the running session -- systemd regenerates
         # the swap unit from fstab on every boot, so mask it (an
         # /etc/systemd/system mask always wins over that generated unit)
         # instead of editing fstab directly.
         mapfile -t SWAP_UNITS < <(swapon --show=NAME --noheadings 2>/dev/null | \
           while read -r dev; do systemd-escape --path --suffix=swap "$dev"; done)
         sudo swapoff -a && printf "  ${GRN}Swap disabled${RST} (stays off after reboot)\n"
         for unit in "${SWAP_UNITS[@]}"; do
           [ -n "$unit" ] && sudo systemctl mask "$unit" > /dev/null 2>&1
         done
       else
         printf "  ${YLW}Enabling swap...${RST}\n"
         mapfile -t MASKED_UNITS < <(systemctl list-unit-files --type=swap --state=masked \
           --no-legend --plain 2>/dev/null | awk '{print $1}')
         for unit in "${MASKED_UNITS[@]}"; do
           [ -n "$unit" ] && sudo systemctl unmask "$unit" > /dev/null 2>&1
         done
         sudo swapon -a  && printf "  ${GRN}Swap enabled.${RST}\n"
       fi
       read -rp "  Press Enter to return to menu..." ;;
    8) system_updates ;;
    9) echo ""
       printf "  ${CYN}Running flatpak update...${RST}\n\n"
       flatpak update -y
       read -rp "  Press Enter to return to menu..." ;;
    10) echo ""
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
       read -rp "  Press Enter to return to menu..." ;;
    11) fix_permissions
       read -rp "  Press Enter to return to menu..." ;;
    12) show_network ;;
    13) copy_network ;;
    14) show_disk ;;
    15) package_inspector ;;
    16) firewall_menu ;;
    17) services_menu ;;
    18) repair_login_menu ;;
    19) move_menu ;;
    r|R) echo ""
       printf "  ${RED}Restart machine? (y/N):${RST} "
       read -r confirm
       if [[ "$confirm" =~ ^[Yy]$ ]]; then
         ensure_sudo || continue
         printf "  ${YLW}Restarting...${RST}\n"
         sudo reboot
       else
         printf "  ${DIM}Cancelled.${RST}\n"
         sleep 1
       fi ;;
    0) printf "\n  ${GRN}Goodbye!${RST}\n\n"; exit 0 ;;
    "") : ;;
    *) if ! declare -F extra_choice >/dev/null || ! extra_choice "$choice"; then
         printf "  ${RED}Invalid option.${RST}\n"; sleep 1
       fi ;;
  esac
done
