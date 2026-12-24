#!/bin/bash
# ReyOS: finds out why the login screen is black and repairs it. Used from
# System Tools, which a text login (Ctrl+Alt+F3) offers even when nothing
# graphical starts.
#   reyos-repair-login.sh check     say what's wrong; changes nothing
#   reyos-repair-login.sh repair    fix what can be fixed, restart the login screen
#   reyos-repair-login.sh desktop   start the desktop without the login screen
set -uo pipefail
XLOG=${REYOS_XORG_LOG:-/var/log/Xorg.0.log}   # overridable for tests
XCONF=${REYOS_XORG_CONF:-/etc/X11}
GPU_FIX=${REYOS_GPU_FIX:-/usr/share/X11/xorg.conf.d/20-reyos-login-gpu.conf}
BOOTED=${REYOS_BOOT_TIME:-$(awk '/^btime/ {print $2}' /proc/stat)}

say() { printf '  %s\n' "$*"; }

# Any open desktop, also one started by hand from a text login (logind calls
# that session "tty"). Restarting or stopping SDDM could close it.
desktop_open() {
    pgrep -x 'kwin_wayland|kwin_wayland_wr|plasmashell|startplasma-way' >/dev/null && return 0
    local id
    for id in $(loginctl list-sessions --no-legend 2>/dev/null | awk '{print $1}'); do
        case $(loginctl show-session "$id" -p Class -p Type -p State 2>/dev/null | sort | tr '\n' ' ') in
            "Class=user State=closing "*) ;;
            "Class=user "*"Type=wayland "|"Class=user "*"Type=x11 ") return 0 ;;
        esac
    done
    return 1
}
greeter_runs() { pgrep -f '^(/usr/bin/)?sddm-greeter' >/dev/null; }

# Only a log from this start of the computer says anything about now.
fresh_log() { [ -r "$XLOG" ] && [ "$(stat -c %Y "$XLOG")" -ge "$BOOTED" ]; }

# The settings file Xorg refused to read, if that is what stopped it.
bad_config() {
    fresh_log && grep -q 'Error parsing the config file' "$XLOG" || return 1
    local file
    file=$(sed -nE 's/^.*(Parse error|Data incomplete|Error) .*in (config )?file "?([^"]+[^" ])"?.*$/\3/p' "$XLOG" | head -n 1)
    # Corrected or removed since that start: the log is about the old file.
    [ -z "$file" ] || { [ -e "$file" ] && [ ! "$file" -nt "$XLOG" ]; } || return 1
    printf '%s\n' "$file"
}
xorg_crashed() { fresh_log && grep -qE 'Segmentation fault|Caught signal' "$XLOG"; }

# PROBLEM: none (a desktop is open) | running | off | config | crash | unknown
find_problem() {
    PROBLEM=unknown BAD_FILE=""
    if desktop_open; then PROBLEM=none
    elif greeter_runs; then PROBLEM=running
    elif ! systemctl is-enabled --quiet sddm 2>/dev/null || [ "$(systemctl get-default 2>/dev/null)" != graphical.target ]; then PROBLEM=off
    elif BAD_FILE=$(bad_config); then PROBLEM=config
    elif xorg_crashed; then PROBLEM=crash
    fi
}

explain() {
    case $PROBLEM in
        none) say "A desktop is open on this computer, so there's nothing to repair right now."
              if BAD_FILE=$(bad_config) && [ -n "$BAD_FILE" ]; then
                  say "But the login screen didn't start last time: there's a mistake in"
                  say "    $BAD_FILE"
                  say "Correct or rename that file before you restart."
              fi ;;
        running) say "The login screen is running (Ctrl+Alt+F1 or Ctrl+Alt+F2). If it's black, restarting it may help." ;;
        off) say "The login screen is switched off, so the computer starts in text mode."
             say "Someone may have done that on purpose." ;;
        config) say "A graphics settings file has a mistake in it, so the login screen can't start:"
                say "    ${BAD_FILE:-a file in $XCONF/xorg.conf.d}" ;;
        crash) say "Xorg, which draws the login screen, crashed when it started."
               [ -e "$GPU_FIX" ] || say "ReyOS's fix for computers with two graphics cards isn't installed yet: install updates." ;;
        unknown) say "The login screen isn't running, and its log doesn't say why." ;;
    esac
}

ask() { local a; printf '  %s (y/N): ' "$1"; read -r a; [[ $a =~ ^[Yy]$ ]]; }

# Never deletes: the file is renamed next to where it was, and Xorg only
# reads names ending in .conf. Only for files someone made by hand.
set_aside() {
    local file=$1 to owner
    # Exits 1 both for "no package owns it" and for errors: go by the message.
    owner=$(LC_ALL=C pacman -Qqo -- "$file" 2>&1) || true
    if { [ "$file" != "$XCONF/xorg.conf" ] && [ "$(dirname -- "$file")" != "$XCONF/xorg.conf.d" ]; } \
        || [ -L "$file" ] || [ ! -f "$file" ] || [[ $owner != *"No package owns"* ]]; then
        say "Not touching $file: it isn't a plain hand-made file in $XCONF. Install updates instead."
        return 1
    fi
    to="$file.off-$(date +%Y%m%d-%H%M%S)"
    sudo mv -n -- "$file" "$to" && say "Switched off. It's kept as $to"
}

repair() {
    find_problem
    explain
    [ "$PROBLEM" != none ] || return 0
    case $PROBLEM in
        off) ask "Switch the login screen back on?" || return 1
             sudo systemctl enable sddm && sudo systemctl set-default graphical.target || return 1 ;;
        config) [ -n "$BAD_FILE" ] || { say "Look at the end of $XLOG for the file's name."; return 1; }
                ask "Switch this file off? (it's renamed, not deleted)" || return 1
                set_aside "$BAD_FILE" || return 1 ;;
        crash) if [ ! -e "$GPU_FIX" ]; then
                   ask "Install updates now? (needs internet)" || return 1
                   sudo reyos-channel upgrade --yes || { say "The update failed: see the messages above."; return 1; }
               fi ;;
    esac
    ask "Restart the login screen now?" || return 0
    restart_login
}

no_desktop() {
    desktop_open || return 0
    say "A desktop is open on this computer. Save your work and log out of it first."
    return 1
}

restart_login() {
    local vt pid last='' up=0
    no_desktop || return 1
    vt=$(sudo fgconsole 2>/dev/null) || vt=""
    sudo systemctl restart sddm || { say "The login screen couldn't be restarted."; return 1; }
    for _ in $(seq 1 20); do
        sleep 1
        # Up for a few seconds, not one that starts and dies again.
        pid=$(pgrep -o -f '^(/usr/bin/)?sddm-greeter')
        if [ -n "$pid" ] && [ "$pid" = "$last" ]; then up=$((up + 1)); else up=0; fi
        last=$pid
        if [ "$up" -ge 3 ]; then say "The login screen is running again."; return 0; fi
    done
    [ -z "$vt" ] || sudo chvt "$vt"
    say "It still doesn't start. Install updates, or start the desktop without the login screen."
    return 1
}

desktop() {
    if [ -n "${WAYLAND_DISPLAY:-}${DISPLAY:-}" ]; then say "You're already in the desktop."; return 1; fi
    case $(tty) in /dev/tty[0-9]*) ;; *) say "This only works on the computer itself: press Ctrl+Alt+F3 and log in."; return 1 ;; esac
    no_desktop || return 1
    say "This starts the desktop once. The login screen stays broken until it's repaired."
    ask "Start the desktop now?" || return 1
    no_desktop || return 1
    sudo systemctl stop sddm || { say "The login screen couldn't be stopped, so nothing was started."; return 1; }
    # What SDDM itself runs. A bare dbus-run-session gives the desktop a
    # private message bus, where background services can't be reached.
    /usr/lib/plasma-dbus-run-session-if-needed /usr/bin/startplasma-wayland \
        || say "The desktop ended with an error. Installing updates may help."
    ask "Start the login screen again?" && restart_login
}

case ${1:-check} in
    check) find_problem; explain; [ "$PROBLEM" = none ] ;;
    repair) repair ;;
    desktop) desktop ;;
    *) echo "usage: reyos-repair-login.sh check|repair|desktop" >&2; exit 2 ;;
esac
