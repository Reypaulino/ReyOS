#!/bin/bash
# ReyOS: disk health, a snapshot on request, and freeing disk space. Used
# from System Tools > Fix a problem.
#   reyos-care.sh disk|snapshot|space
set -uo pipefail
. "${BASH_SOURCE[0]%/*}/reyos-fix-lib.sh"
R=${REYOS_ROOT:-}
BIN=${REYOS_BIN:-/usr/share/reyos/bin}
CLEANUP_LOG=${XDG_STATE_HOME:-$HOME/.local/state}/reyos/cleanup.log   # shared with Control Center

# ---- Disk health -------------------------------------------------------------
# Reads smartctl's JSON; prints "bad|note|ok<TAB>text".
read_smart() {
    python3 -I -c '
import json, sys
try:
    d = json.load(sys.stdin)
except ValueError:
    d = {}
out = []
def bad(t): out.append(("bad", t))
passed = (d.get("smart_status") or {}).get("passed")
nvme = d.get("nvme_smart_health_information_log") or {}
table = {a.get("id"): (a.get("raw") or {}).get("value", 0) for a in (d.get("ata_smart_attributes") or {}).get("table") or []}
if passed is None and not nvme and not table:
    if not d or (d.get("smartctl") or {}).get("exit_status", 0) & 2:
        print("unknown\tcouldn\u0027t be asked about its health (normal for USB sticks and memory cards)")
        sys.exit()
    print("unknown\tdoesn\u0027t report its health (normal for USB sticks and memory cards)")
    sys.exit()
if passed is False: bad("says it is failing. Copy your files to another disk today")
if nvme.get("critical_warning"): bad("reports a critical warning. Copy your files to another disk soon")
if nvme.get("media_errors"): bad("lost data %d times" % nvme["media_errors"])
if nvme and nvme.get("available_spare", 100) < nvme.get("available_spare_threshold", 0): bad("has almost no spare space left for worn parts")
used = nvme.get("percentage_used", 0)
if used >= 90: bad("has used %d%% of its expected life" % used)
for i, t in ((197, "has %d places it can\u0027t read well"), (198, "has %d places it can\u0027t read at all"), (187, "had %d errors it couldn\u0027t correct")):
    if table.get(i): bad(t % table[i])
moved = table.get(5, 0)
if moved: out.append(("bad" if moved >= 50 else "note", "replaced %d worn places with spare ones; watch if this grows" % moved))
temp = (d.get("temperature") or {}).get("current") or 0
if temp >= 70: bad("is very hot: %d C" % temp)
if not any(k == "bad" for k, _ in out) and passed is not True:
    out.insert(0, ("unknown", "answered only partly, so its health isn\u0027t sure"))
elif not any(k == "bad" for k, _ in out):
    life = ", %d%% of its expected life used" % used if nvme else ""
    out.insert(0, ("ok", "is healthy%s%s" % (life, ", %d C" % temp if temp else "")))
for k, t in out: print(k + "\t" + t)
'
}

disk() {
    local dev model kind text log line known=0 unknown=0
    command -v smartctl >/dev/null || { say "smartmontools isn't installed. Install updates first."; return 1; }
    root true || return 1
    while read -r dev model; do
        case $dev in ""|*/zram*|*/loop*|*/sr*|*/fd*|*/nbd*) continue ;; esac
        while IFS=$'\t' read -r kind text; do
            line="${model:-Disk} (${dev#/dev/}) $text"
            case $kind in bad) bad "$line." ;; note) note "$line." ;; ok) good "$line."; known=1 ;; unknown) note "$line."; unknown=1 ;; esac
        done < <(root timeout 30 smartctl -j -H -A "$dev" 2>/dev/null < /dev/null | read_smart)
    done < <(lsblk -dnpro NAME,TYPE,MODEL 2>/dev/null | awk '$2 == "disk" {m = $3; gsub(/\\x20/, " ", m); print $1, m}')
    if ! log=$(root journalctl -k -b -q --no-pager -o cat 2>/dev/null); then note "Linux's own messages couldn't be read."; unknown=1; fi
    n=$(grep -cE '(critical medium error|I/O error, dev (sd|nvme|mmcblk)|EXT4-fs error|BTRFS.*(csum failed|corrupt|errs: wr [1-9]))' <<< "$log")
    if [ "${n:-0}" -gt 0 ]; then bad "Linux had $n disk errors since the computer started. A loose cable, a USB stick pulled out early or a bad disk can cause this."
    elif [ -n "$log" ]; then good "No disk errors since the computer started."; fi
    n=$(grep -c 'Remounting filesystem read-only' <<< "$log")
    [ "${n:-0}" = 0 ] || bad "A disk was switched to read-only because of errors. Copy your files, then restart."
    echo
    if [ "$PROBLEMS" = 0 ] && [ "$known" = 1 ]; then
        say "No disk problems found$([ "$unknown" = 0 ] || printf ' on what could be checked')."
    elif [ "$PROBLEMS" = 0 ]; then say "No errors seen, but no disk told its health, so this isn't sure."
    else say "Copy important files to another disk or the cloud first, then look for a replacement."; return 1; fi
}

# ---- Snapshot ------------------------------------------------------------------
snapshot() {
    local tool=$BIN/reyos-snapshots
    root true || return 1
    if ! root "$tool" can-create >/dev/null 2>&1; then say "This needs a newer reyos-base. Install updates first, or use Timeshift."; return 1; fi
    say "Saves the system as it is now, so you can go back to it with [3]. Your"
    say "personal files aren't part of that. It stays until you delete it in Timeshift."
    ask "Make a snapshot now?" || return 1
    say "Working. The first one can take several minutes..."
    root "$tool" create || { say "That didn't work completely: see the message above."; return 1; }
    good "Snapshot made."
}

# ---- Free up space ---------------------------------------------------------------
mb() { root du -scm -- "$@" 2>/dev/null | awk 'END {print $1 + 0}'; }
size() { if [ "$1" -ge 1024 ]; then awk -v m="$1" 'BEGIN {printf "%.1f GB", m / 1024}'; else printf '%s MB' "$1"; fi; }
free_now() { df -Pm "$R/" | awk 'NR == 2 {print $4}'; }

old_downloads() { # downloaded packages that aren't the installed version
    local have
    have=$(LC_ALL=C pacman -Q 2>/dev/null | tr ' ' '-') && [ -n "$have" ] || return 0
    find "$R/var/cache/pacman/pkg" -maxdepth 1 -name '*.pkg.tar*' ! -name '*.sig' -printf '%f\t%s\n' 2>/dev/null \
        | awk -F'\t' 'NR == FNR {h[$0]; next} {n = $1; sub(/-[^-]*\.pkg\.tar.*$/, "", n); if (!(n in h)) s += $2} END {print int(s / 1048576)}' <(printf '%s\n' "$have") -
}

clean() { # KIND
    local trash=${XDG_DATA_HOME:-$HOME/.local/share}/Trash
    case $1 in
        trash) # A link could lead to files that aren't trash.
               [ ! -L "$trash" ] && [ ! -L "$trash/files" ] && [ ! -L "$trash/info" ] || return 1
               [ ! -d "$trash/files" ] || find "$trash/files" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} + 2>/dev/null || return 1
               [ ! -d "$trash/info" ] || find "$trash/info" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} + 2>/dev/null || return 1
               rm -f -- "$trash/directorysizes" ;;
        downloads) root pacman -Sc --noconfirm >/dev/null ;;
        flatpak) flatpak uninstall --unused --noninteractive ;;
        logs) root journalctl --quiet --vacuum-size=100M ;;
        crashes) root find "$R/var/lib/systemd/coredump" -mindepth 1 -maxdepth 1 -type f -delete ;;
        thumbnails) [ ! -L "${XDG_CACHE_HOME:-$HOME/.cache}/thumbnails" ] && find "${XDG_CACHE_HOME:-$HOME/.cache}/thumbnails" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} + 2>/dev/null ;;
    esac
}

space() {
    local kinds=() texts=() sizes=() i n before after a todo=()
    if [ "$(id -u)" = 0 ]; then say "Run this as yourself, not as root."; return 1; fi
    root true || return 1
    add() { if [ "$2" -gt 0 ]; then kinds+=("$1"); sizes+=("$2"); texts+=("$3"); fi; }
    say "Free now: $(size "$(free_now)"). Looking for what can go..."
    echo
    add trash "$(mb "${XDG_DATA_HOME:-$HOME/.local/share}/Trash")" "Trash: files you deleted before"
    add downloads "$(old_downloads)" "Old update downloads"
    n=$(mb "$R/var/log/journal"); add logs "$((n > 100 ? n - 100 : 0))" "Old system logs (the newest 100 MB stay)"
    add crashes "$(mb "$R/var/lib/systemd/coredump")" "Saved app crashes"
    add thumbnails "$(mb "${XDG_CACHE_HOME:-$HOME/.cache}/thumbnails")" "Small preview pictures (made again when needed)"
    for i in "${!kinds[@]}"; do printf '  [%d]  %8s  %s\n' "$((i + 1))" "$(size "${sizes[$i]}")" "${texts[$i]}"; done
    # flatpak can't say how much; it names them and asks nothing itself.
    if command -v flatpak >/dev/null; then
        kinds+=(flatpak); sizes+=(0); texts+=("App parts (Flatpak) no app uses anymore")
        printf '  [%d]  %8s  %s\n' "${#kinds[@]}" "" "${texts[-1]}"
    fi
    if [ ${#kinds[@]} = 0 ]; then say "Nothing to clean up."; return 0; fi
    echo
    printf '  Numbers to delete, with spaces (A = all, Enter to cancel): '
    read -r a || echo
    if [[ $a =~ ^[Aa]$ ]]; then todo=("${!kinds[@]}")
    elif [[ $a =~ ^[0-9\ ]+$ ]]; then
        for n in $a; do
            if [ "${#n}" -gt 2 ] || [ "$((10#$n))" -lt 1 ] || [ "$((10#$n))" -gt ${#kinds[@]} ]; then say "There's no [$n]. Nothing was deleted."; return 1; fi
            todo+=("$((10#$n - 1))")
        done
    fi
    if [ ${#todo[@]} = 0 ]; then say "Cancelled."; return 1; fi
    for i in "${todo[@]}"; do say "- ${texts[$i]}"; done
    ask "Delete this for good?" || { say "Cancelled."; return 1; }
    before=$(free_now)
    mkdir -p "${CLEANUP_LOG%/*}" && printf '%s Fix a problem\n' "$(date '+%F %T')" >> "$CLEANUP_LOG"
    for i in "${todo[@]}"; do
        if clean "${kinds[$i]}"; then
            good "${texts[$i]}"
            printf '  Deleted: %s (%s)\n' "${texts[$i]}" "$(size "${sizes[$i]}")" >> "$CLEANUP_LOG"
        else bad "This didn't work completely: ${texts[$i]}"; fi
    done
    after=$(free_now)
    say "Free now: $(size "$after") ($(size "$((after > before ? after - before : 0))") more)."
    say "Still full? Main menu [14] shows your largest files; [8] > [3] removes unused packages."
}

case ${1:-} in
    disk|snapshot|space) "$1" ;;
    *) echo "usage: reyos-care.sh disk|snapshot|space" >&2; exit 2 ;;
esac
