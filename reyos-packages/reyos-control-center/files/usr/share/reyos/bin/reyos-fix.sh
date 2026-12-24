#!/bin/bash
# ReyOS: finds what's wrong with the system and repairs it. Used from System
# Tools > Fix a problem, which also works on a text login (Ctrl+Alt+F3).
#   reyos-fix.sh check       look at everything; changes nothing
#   reyos-fix.sh updates     repair updates that stopped or won't start
#   reyos-fix.sh snapshot    go back to the system as it was before an update
set -uo pipefail
R=${REYOS_ROOT:-}                       # another root, for tests
BIN=${REYOS_BIN:-/usr/share/reyos/bin}
KEY=9A17D49EE3929AC6402337FA66E4085621026272
KEY_FILE=$R/usr/share/reyos/reyos-signing-key.asc
GNUPG=$R/etc/pacman.d/gnupg
DB=$R/var/lib/pacman
LOCK=$DB/db.lck
LOG=$R/var/log/pacman.log
UPDATE_LOG=$R/var/log/reyos-update.log
UPDATES_URL=https://reypaulino.github.io/ReyOS/reyos-local.db
PROBLEMS=0

say() { printf '  %s\n' "$*"; }
good() { printf '  [ok]  %s\n' "$*"; }
bad() { printf '  [!!]  %s\n' "$*"; PROBLEMS=$((PROBLEMS + 1)); }
note() { printf '  [--]  %s\n' "$*"; }
ask() { local a; printf '  %s (y/N): ' "$1"; read -r a; [[ $a =~ ^[Yy]$ ]]; }
root() { if [ "$(id -u)" = 0 ]; then "$@"; else sudo "$@"; fi; }

free_mb() { df -Pm "$1" 2>/dev/null | awk 'NR == 2 {print $4}'; }
online() { curl -fsIL --max-time 10 -o /dev/null "$UPDATES_URL" 2>/dev/null; }
going_back() { # after a restore, until the restart: the disk and the running system differ
    [ -e "$R/run/reyos-snapshots/restart-needed" ] || return 1
    say "The system goes back to a snapshot at the next restart. Restart first."
}
from_snapshot() { grep -q 'subvol=/\?timeshift-btrfs/snapshots/' "$R/proc/cmdline" 2>/dev/null; }

# An update that's really going on: never take its lock away. pacman keeps
# the lock file open while it works, and so does every other package tool.
update_running() {
    pgrep -x 'pacman|makepkg|yay|paru' >/dev/null && return 0
    [ -z "$(systemctl list-units --no-legend --plain --state=active,activating 'reyos-update-[0-9]*' reyos-update-finish.service 2>/dev/null)" ] || return 0
    [ -n "$(root find /proc/[0-9]*/fd -lname "$LOCK" -print -quit 2>/dev/null)" ]
}

# The clock can't be earlier than the snapshot of Arch this system came from.
clock_ok() {
    local built
    built=$(tr -dc 0-9 < "$R/usr/share/reyos/stable-snapshot" 2>/dev/null) || return 0
    [ -z "$built" ] || [ "$(date +%Y%m%d)" -ge "$built" ]
}

keys_ok() {
    local sig=$DB/sync/reyos-local.db.sig
    root pacman-key --list-keys "$KEY" >/dev/null 2>&1 || return 1
    if [ -s "$sig" ] && [ -s "${sig%.sig}" ]; then root pacman-key --verify "$sig" >/dev/null 2>&1; fi
}

# Packages pacman was working on when it was stopped: everything after the
# last "transaction started" that has no end.
interrupted() {
    awk '/\[ALPM\] transaction started/ {open = 1; n = 0; next}
         /\[ALPM\] transaction (completed|failed|interrupted)/ {open = 0; next}
         open && /\[ALPM\] (installed|upgraded|reinstalled|downgraded) / {p[n++] = $4}
         END {if (open) for (i = 0; i < n; i++) print p[i]}' "$LOG" 2>/dev/null
}
stopped_halfway() {
    awk '/\[ALPM\] transaction started/ {open = 1} /\[ALPM\] transaction (completed|failed|interrupted)/ {open = 0}
         END {exit !open}' "$LOG" 2>/dev/null
}

# Installed packages whose entry in pacman's list is damaged.
broken_entries() {
    local d
    for d in "$DB"/local/*/; do
        d=${d%/}
        # Packages without files (no size either) have an empty list.
        if [ -s "$d/desc" ] && { [ -s "$d/files" ] || { [ -e "$d/files" ] && ! grep -qx '%SIZE%' "$d/desc"; }; }; then continue; fi
        entry_name "$d"
    done
}
installed() { local d; for d in "$DB"/local/*/; do entry_name "${d%/}"; done; }
entry_name() { local n=${1##*/}; n=${n%-*}; printf '%s\n' "${n%-*}"; }

boot_files_whole() { # MODULES KERNEL INITRAMFS
    local have want
    # Not compared byte by byte: signing for Secure Boot adds to the kernel.
    have=$(root stat -c %s -- "$2" 2>/dev/null) || return 1
    want=$(stat -c %s -- "$1/vmlinuz" 2>/dev/null) || want=1
    [ "$have" -ge "$want" ] && root test -s "$3" || return 1
    # Read to the end (no grep -q), which is what finds a file cut short.
    root lsinitcpio "$3" 2>/dev/null | grep -F "lib/modules/${1##*/}/" >/dev/null
}

boot_dir() {
    local esp
    esp=$(sed -nE 's/^ESP_PATH="?([^"]+)"?.*/\1/p' "$R/etc/default/limine" 2>/dev/null | head -n 1)
    printf '%s\n' "$R${esp:-/boot}"
}
# Kernels that are installed but can't be started: their boot files are gone,
# or a stopped update left only part of them or some for another version.
unbootable_kernels() {
    local file base boot
    boot=$(boot_dir)
    for file in "$R"/usr/lib/modules/*/pkgbase; do
        [ -r "$file" ] || continue
        base=$(< "$file")
        [[ $base =~ ^[a-z0-9._+-]+$ ]] || continue
        boot_files_whole "${file%/pkgbase}" "$boot/vmlinuz-$base" "$boot/initramfs-$base.img" || printf '%s\n' "$base"
    done
}

check() {
    local mb list out
    going_back && return 1
    say "Looking for problems. Nothing is changed."
    echo

    mb=$(free_mb "$R/")
    if [ -z "$mb" ]; then note "Couldn't read the free disk space."
    elif [ "$mb" -lt 2048 ]; then bad "The disk is almost full: $mb MB left. Free some space first ([14], [10], and [8] > [3])."
    elif [ "$mb" -lt 5120 ]; then note "Disk space is getting low: $((mb / 1024)) GB left."
    else good "Disk space: $((mb / 1024)) GB free."; fi

    if findmnt -no OPTIONS / 2>/dev/null | tr ',' '\n' | grep -qx ro; then
        bad "The system disk can't be written to. Restart; if it stays like this, the disk may be failing: back up your files."
    fi

    if from_snapshot; then
        note "You're running from a snapshot. Restart to leave it, or keep it with [3]."
    fi

    if [ -e "$LOCK" ]; then
        if update_running; then note "An update is running right now. Let it finish."
        else bad "Updates are locked by one that was stopped. Fix: [2]"; fi
    elif stopped_halfway && ! update_running; then bad "The last update stopped half-way. Fix: [2]"
    else good "No update is stuck."; fi

    list=$(broken_entries | tr '\n' ' ')
    if [ -n "$list" ]; then bad "The list of installed packages is damaged for: ${list% }. Fix: [2]"
    elif out=$(LC_ALL=C pacman -Dkq 2>&1); then good "Installed packages fit together."
    else
        bad "Some packages are missing something they need. Fix: [2]"
        printf '%s\n' "$out" | head -n 5 | sed 's/^/          /'
    fi

    if keys_ok; then good "The keys that prove updates are genuine work."
    else bad "The keys that prove updates are genuine don't work. Fix: [2]"; fi

    list=$(unbootable_kernels | tr '\n' ' ')
    if [ "$list" = "linux-lts " ]; then bad "The backup kernel (linux-lts) can't start; the normal one can. Fix: [2]"
    elif [ -n "$list" ]; then bad "Boot files are missing or damaged for: ${list% }. Don't restart before fixing this: [2]"
    else good "Boot files are there."; fi

    if clock_ok; then good "The clock is right enough for updates."
    else bad "The clock is wrong ($(date '+%d %b %Y')), so updates and websites fail. Fix: [2]"; fi

    if online; then good "Internet and the ReyOS update server work."
    else bad "Can't reach the ReyOS update server. Check your Wi-Fi or cable."; fi

    list=$(systemctl --failed --no-legend --plain 2>/dev/null | awk '{print $1}' | tr '\n' ' ')
    if [ -n "$list" ]; then bad "These services failed: ${list% }. Restarting may help; details: systemctl status NAME"
    else good "No service has failed."; fi

    if [ -x "$BIN/reyos-repair-login.sh" ]; then
        out=$("$BIN/reyos-repair-login.sh" check); mb=$?
        if [ "$mb" = 0 ] || [[ $out == *"login screen is running"* ]]; then good "The login screen or desktop is running."
        else bad "The login screen has a problem. Fix: [4]"; printf '%s\n' "$out" | sed 's/^/        /'; fi
    fi

    echo
    if [ "$PROBLEMS" = 0 ]; then say "No problems found."
    elif [ "$PROBLEMS" = 1 ]; then say "1 problem found."
    else say "$PROBLEMS problems found."; fi
    [ "$PROBLEMS" = 0 ]
}

load_keys() {
    root pacman-key --init >/dev/null 2>&1 && root pacman-key --populate >/dev/null 2>&1 || return 1
    root pacman-key --list-keys "$KEY" >/dev/null 2>&1 && return 0
    [ -r "$KEY_FILE" ] && root pacman-key --add "$KEY_FILE" >/dev/null 2>&1 \
        && root pacman-key --lsign-key "$KEY" >/dev/null 2>&1
}

fix_keys() {
    local old
    say "Checking the update keys (this can take a minute)..."
    if load_keys && keys_ok; then good "The update keys work."; return 0; fi
    say "The key store is damaged. A new one can be made; the old one is kept."
    say "Keys you added yourself for other package sources must be added again."
    ask "Make a new key store?" || return 1
    old=$GNUPG.off-$(date +%Y%m%d-%H%M%S)
    if [ -e "$GNUPG" ]; then root mv -n -- "$GNUPG" "$old" || return 1; fi
    # The saved copy of the update list may be what's damaged: it's fetched
    # again below, so only the key itself counts here.
    if load_keys && root pacman-key --list-keys "$KEY" >/dev/null 2>&1; then good "New key store made."; return 0; fi
    say "That didn't work. The old key store is still in $old"
    return 1
}

fix_lock() {
    [ -e "$LOCK" ] || return 0
    say "An update was stopped before it finished and left updates locked."
    ask "Unlock updates?" || return 1
    if update_running; then say "An update has started. Let it finish."; return 1; fi
    root rm -f -- "$LOCK" && good "Updates are unlocked."
}

# In its own system service, like reyos-channel's updates: closing the
# terminal or a desktop restart can't stop it half-way.
reinstall() { # [--overwrite '*'] PACKAGE...
    say "Installing again: ${*#--overwrite}"
    root systemd-run --quiet --wait --collect --unit="reyos-update-$(date +%s)" --description="ReyOS repair" \
        --property=StandardOutput=append:"$UPDATE_LOG" --property=StandardError=append:"$UPDATE_LOG" \
        --setenv=REYOS_SKIP_SNAPSHOT=1 \
        -- systemd-inhibit --what=shutdown:sleep --mode=block --who="ReyOS repair" --why="Repairing packages." \
        pacman -S --noconfirm "$@" && return 0
    root tail -n 8 "$UPDATE_LOG" 2>/dev/null | sed 's/^/      /'
    return 1
}

updates() {
    local mb redo=() broken=() again=() damaged=() known here left p
    going_back && return 1
    if from_snapshot; then
        say "You're running from a snapshot. Keep it with [3], or restart to leave it, then try again."
        return 1
    fi
    if update_running; then say "An update is running right now. Let it finish."; return 1; fi
    say "This unlocks updates, repairs the update keys and installs all updates."
    ask "Start?" || return 1

    # Read before anything else runs: the next update ends the story.
    mapfile -t redo < <({ interrupted; unbootable_kernels; } | sort -u)
    mapfile -t broken < <(broken_entries)
    fix_lock || return 1

    mb=$(free_mb "$R/")
    if [ -n "$mb" ] && [ "$mb" -lt 2048 ]; then
        say "Only $mb MB are free, too little for an update. Free some space first ([14], [10])."
        return 1
    fi
    if ! clock_ok; then
        say "The clock is wrong. Setting it from the internet..."
        root timedatectl set-ntp true
        for _ in $(seq 1 15); do clock_ok && break; sleep 1; done
        clock_ok || { say "Couldn't set it. Set the date by hand, then try again."; return 1; }
    fi
    online || { say "Can't reach the update server. Connect to the internet, then try again."; return 1; }
    fix_keys || return 1

    # Damaged copies of the lists would be kept if they looked up to date.
    root find "$DB/sync" -maxdepth 1 -name '*.db' -exec touch -d 2000-01-01 {} +
    # New Arch packagers' keys come with this package: it has to be first.
    root env REYOS_SKIP_SNAPSHOT=1 pacman -Sy --noconfirm --needed archlinux-keyring || say "The Arch keys couldn't be updated; trying the update anyway."
    say "Installing updates..."
    if ! root reyos-channel upgrade --yes; then
        say "The update still fails: see the messages above."
        say "Going back to a snapshot [3] may be the quickest way out."
        return 1
    fi

    # Only what's still installed, and still damaged, after the update.
    if [ ${#redo[@]} -gt 0 ] || [ ${#broken[@]} -gt 0 ]; then
        known=$(pacman -Slq 2>/dev/null) && [ -n "$known" ] || { say "The list of packages couldn't be read, so nothing was installed again. Try again."; return 1; }
        here=$(installed); left=$(broken_entries)
        for p in "${redo[@]}"; do
            grep -qxF -- "$p" <<< "$here" && grep -qxF -- "$p" <<< "$known" && ! grep -qxF -- "$p" <<< "$left" && again+=("$p")
        done
        while read -r p; do
            [ -z "$p" ] && continue
            grep -qxF -- "$p" <<< "$known" || { say "The entry for $p is damaged, and ReyOS's package sources don't have it."; return 1; }
            damaged+=("$p")
        done <<< "$left"
    fi
    if [ ${#again[@]} -gt 0 ]; then
        reinstall "${again[@]}" || { say "Some packages couldn't be repaired: see the messages above."; return 1; }
    fi
    if [ ${#damaged[@]} -gt 0 ]; then
        # pacman no longer knows which files are theirs, so it would refuse.
        say "pacman lost track of the files of: ${damaged[*]}"
        say "Installing them again replaces those files, also ones you changed yourself."
        ask "Install them again?" || return 1
        reinstall --overwrite '*' "${damaged[@]}" || { say "Some packages couldn't be repaired: see the messages above."; return 1; }
        [ -z "$(broken_entries)" ] || { say "The list of installed packages is still damaged. Go back to a snapshot [3]."; return 1; }
    fi
    p=$(unbootable_kernels | tr '\n' ' ')
    if [ -n "$p" ]; then say "Boot files are still missing or damaged for: ${p% }. Don't restart yet; go back to a snapshot [3]."; return 1; fi
    say "Updates are repaired. Restart when you're ready."
}

snapshot() {
    local tool=$BIN/reyos-snapshots known lines=() i name when comment problem pick
    going_back && return 1
    if ! root "$tool" can-restore >/dev/null 2>&1; then
        say "This needs a newer reyos-base. Install updates first, or use Timeshift."
        return 1
    fi
    if update_running; then say "An update is running right now. Let it finish."; return 1; fi
    known=$(root "$tool" list) || { say "The snapshots couldn't be read."; printf '%s\n' "$known" | sed 's/^/      /'; return 1; }
    mapfile -t lines < <(grep -E $'^[0-9]{4}(-[0-9]{2}){2}_[0-9]{2}(-[0-9]{2}){2}\t' <<< "$known")
    if [ ${#lines[@]} -eq 0 ]; then
        say "There are no snapshots on this computer. ReyOS makes one before each update"
        say "once Timeshift is set up (Control Center > Backup)."
        return 1
    fi
    say "Snapshots, newest first:"
    echo
    for i in "${!lines[@]}"; do
        IFS=$'\t' read -r name when comment problem <<< "${lines[$i]}"
        printf '  [%d]  %s   %s\n' "$((i + 1))" "$when" "$comment"
        [ -z "$problem" ] || printf '       can'\''t be used: %s\n' "$problem"
    done
    echo
    printf '  Which one? (number, Enter to cancel): '
    read -r pick
    [[ $pick =~ ^[1-9][0-9]{0,3}$ ]] && [ "$pick" -le "${#lines[@]}" ] || { say "Cancelled."; return 1; }
    IFS=$'\t' read -r name when comment problem <<< "${lines[$((pick - 1))]}"
    [ -z "$problem" ] || { say "That one can't be used: $problem"; return 1; }
    echo
    say "The system goes back to $when."
    say "Apps and updates installed after that are gone; system settings go back too."
    say "Your personal files in /home stay as they are; files you keep anywhere else"
    say "on the system disk go back too, so copy those somewhere safe first."
    say "Save your work first: the computer restarts, sometimes without asking again."
    ask "Go back to $when?" || { say "Cancelled."; return 1; }
    root "$tool" restore "$name" || { say "Going back didn't work: see the messages above."; return 1; }
    say "Done. Restart now: until then you're still using the old system, and"
    say "changes you make to it won't be there afterwards."
    ask "Restart now?" && root systemctl reboot
    return 0
}

case ${1:-check} in
    check|updates|snapshot)
        # Without it, unreadable would look like broken.
        root true || { say "This needs your password."; exit 1; } ;;
esac
case ${1:-check} in
    updates|snapshot)
        # One repair at a time.
        exec 9> "${XDG_RUNTIME_DIR:-/tmp}/reyos-fix-$(id -u).lock" && flock -n 9 \
            || { say "Another window is already repairing. Finish there first."; exit 1; } ;;
esac
case ${1:-check} in
    check) check ;;
    updates) updates ;;
    snapshot) snapshot ;;
    *) echo "usage: reyos-fix.sh check|updates|snapshot" >&2; exit 2 ;;
esac
