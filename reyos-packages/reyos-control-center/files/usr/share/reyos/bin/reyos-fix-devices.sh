#!/bin/bash
# ReyOS: finds and repairs problems with the internet, sound, Bluetooth,
# printers and the desktop. Used from System Tools > Fix a problem. Every
# repair asks first; looking changes nothing.
#   reyos-fix-devices.sh internet|sound|bluetooth|printer|desktop
set -uo pipefail
. "${BASH_SOURCE[0]%/*}/reyos-fix-lib.sh"
R=${REYOS_ROOT:-}               # another root, for tests
BIN=${REYOS_BIN:-/usr/share/reyos/bin}
export LC_ALL=C.UTF-8           # the tools' answers are read below

# "soft", "hard" or nothing for a kind of radio (wlan, bluetooth).
blocked() {
    rfkill --noheadings --raw --output TYPE,SOFT,HARD 2>/dev/null \
        | awk -v t="$1" '$1 == t && $3 == "blocked" {h = 1} $1 == t && $2 == "blocked" {s = 1} END {if (h) print "hard"; else if (s) print "soft"}'
}
unblock() { # KIND NAME
    case $(blocked "$1") in
        hard) bad "$2 is switched off by a switch or key on the computer. Turn it on there."; return 1 ;;
        soft) bad "$2 is switched off (airplane mode)."
              ask "Switch $2 on?" && root rfkill unblock "$1" && good "$2 is on." ;;
    esac
}

# ---- Internet --------------------------------------------------------------
connected() { nmcli -t -f TYPE,STATE device 2>/dev/null | grep -E '^(ethernet|wifi|gsm|bridge|bond|vlan):connected$' >/dev/null; }
default_route() { ip -4 route show default 2>/dev/null | grep . || ip -6 route show default 2>/dev/null; }
by_address() { local a; for a in 1.1.1.1 9.9.9.9 2606:4700:4700::1111; do ping -c 1 -W 3 "$a" >/dev/null 2>&1 && return 0; done; return 1; }
by_name() { local n; for n in reypaulino.github.io archlinux.org; do timeout 10 getent ahosts "$n" >/dev/null 2>&1 && return 0; done; return 1; }
web() { curl -fsIL --max-time 10 -o /dev/null "$1" 2>/dev/null; }

# Says what works, from the computer outwards. NET is the first thing that doesn't.
look_at_internet() {
    local gw dev
    NET=ok
    if ! connected && nmcli -t -f TYPE,STATE device 2>/dev/null | grep -E '^(ethernet|wifi):connecting' >/dev/null; then
        bad "The network is there, but the router gives this computer no address. If this stays, restart the router; on Wi-Fi, check the password."
        NET=link; return
    fi
    if ! connected; then bad "Not connected to a network."; NET=link; return; fi
    good "Connected: $(nmcli -t -f DEVICE,TYPE,STATE device 2>/dev/null | awk -F: '$2 ~ /^(ethernet|wifi|gsm|bridge|bond|vlan)$/ && $3 == "connected" {printf "%s%s", s, ($2 == "wifi" ? "Wi-Fi" : $2 == "ethernet" ? "cable" : $1); s = ", "}')"
    read -r gw dev < <(default_route | awk '{for (i = 1; i < NF; i++) {if ($i == "via") g = $(i + 1); if ($i == "dev") d = $(i + 1)}; print (g ? g : "-"), d; exit}')
    if [ -z "${dev:-}" ]; then bad "The router didn't say where the internet is."; NET=route; return; fi
    case $dev in tun*|wg*|ppp*|proton*|nordlynx*) note "A VPN is on ($dev). If nothing loads, switch it off and look again." ;; esac
    if [ "$gw" != - ]; then
        # Some routers never answer, so this alone isn't a problem.
        if ping -c 1 -W 3 "$gw" >/dev/null 2>&1; then good "The router answers."; else note "The router doesn't answer (some never do)."; fi
    fi
    if [ "$(nmcli networking connectivity check 2>/dev/null)" = portal ]; then
        bad "This network wants you to sign in first. Open a browser; the sign-in page appears by itself."
        NET=portal; return
    fi
    if by_name; then good "Website names are found (DNS)."
    elif by_address; then bad "The internet works, but website names aren't found (DNS)."; NET=dns; return
    else bad "The router has no internet. Restart the router; if that doesn't help, call the internet provider."; NET=outside; return; fi
    if web https://reypaulino.github.io/ReyOS/reyos-local.db; then good "Websites and the ReyOS update server load."
    elif web https://archlinux.org/; then note "Websites load, but the ReyOS update server doesn't answer. Try updates again later."
    else bad "Websites don't load although names are found. A VPN, a firewall or a wrong clock can cause this."; NET=web; fi
}

again() { # after a repair: wait for the network, then look
    say "Looking again..."
    for _ in $(seq 1 20); do connected && by_name && break; sleep 1; done
    PROBLEMS=0
    look_at_internet
    [ "$NET" = ok ] && say "The internet works again."
}

internet() {
    local dev
    need nmcli NetworkManager || return 1
    if ! systemctl is-active --quiet NetworkManager; then
        bad "NetworkManager, which makes the connections, isn't running."
        ask "Start it?" || return 1
        root systemctl start NetworkManager || return 1
        sleep 3
    fi
    unblock wlan Wi-Fi
    if [ "$(nmcli networking 2>/dev/null)" = disabled ]; then
        bad "Networking is switched off."
        ask "Switch it on?" && root nmcli networking on && sleep 3
    fi
    if [ "$(nmcli radio wifi 2>/dev/null)" = disabled ] && nmcli -t -f TYPE device 2>/dev/null | grep -qx wifi; then
        bad "Wi-Fi is switched off."
        ask "Switch it on?" && root nmcli radio wifi on && sleep 3
    fi
    look_at_internet
    if [ "$NET" = ok ]; then
        say "The internet works."
        return 0
    fi
    if [ "$NET" = portal ]; then return 1; fi
    if [ "$NET" = dns ]; then
        ask "Restart the part that finds website names?" && root systemctl restart systemd-resolved && again && [ "$NET" = ok ] && return 0
        dev=$(default_route | awk '{for (i = 1; i < NF; i++) if ($i == "dev") {print $(i + 1); exit}}')
        if [ "$NET" = dns ] && [ -n "$dev" ]; then
            say "Your router's name service may be broken. Two public ones (Cloudflare and Quad9)"
            say "can be used until you reconnect or restart. Names inside your network may stop working."
            ask "Use them?" && root resolvectl dns "$dev" 1.1.1.1 9.9.9.9 && again
        fi
        [ "$NET" = ok ]; return
    fi
    say "Restarting the network cuts every connection for a few seconds, also remote ones."
    if ask "Restart the network?"; then
        root systemctl restart NetworkManager || return 1
        sleep 3
        again
    fi
    if [ "$NET" = link ] && command -v nmtui >/dev/null; then
        ask "Pick a network by hand?" && nmtui connect && again
    fi
    [ "$NET" = ok ]
}

# ---- Sound -----------------------------------------------------------------
# A sound service that hangs would hold these up forever.
wpctl() { timeout 5 wpctl "$@"; }
pactl() { timeout 5 pactl "$@"; }
sound_services() { systemctl --user is-active --quiet pipewire.service && systemctl --user is-active --quiet wireplumber.service && wpctl status >/dev/null 2>&1; }
device_name() { wpctl inspect "$1" 2>/dev/null | sed -nE 's/^[ *]*node\.description = "(.*)"$/\1/p' | head -n 1; }

restart_sound() {
    systemctl --user restart pipewire.service pipewire-pulse.service wireplumber.service || return 1
    for _ in $(seq 1 10); do sleep 1; sound_services && [ -n "$(device_name @DEFAULT_AUDIO_SINK@)" ] && break; done
    sound_services
}

look_at_device() { # DEVICE WORD
    local name vol
    name=$(device_name "$1"); vol=$(wpctl get-volume "$1" 2>/dev/null)
    if [ -z "$name" ] || [ "$name" = "Dummy Output" ]; then bad "No $2 found."; return 1; fi
    if [[ $vol == *MUTED* ]]; then
        bad "The $2 is muted: $name"
        ask "Unmute it?" && wpctl set-mute "$1" 0 && good "Unmuted."
    else good "The $2 in use: $name"; fi
    vol=$(awk '$2 ~ /^[0-9.]+$/ {print int($2 * 100 + 0.5)}' <<< "$vol")
    if [ "${vol:-100}" -lt 10 ]; then
        bad "Its volume is only $vol%."
        ask "Set it to 50%?" && wpctl set-volume "$1" 50% && good "Set to 50%."
    fi
    return 0
}

choose_speaker() {
    local names=() texts=() line i
    while IFS= read -r line; do
        case $line in
            *"Name: "*) names+=("${line#*Name: }") ;;
            *"Description: "*) texts+=("${line#*Description: }") ;;
        esac
    done < <(pactl list sinks 2>/dev/null | grep -E '^[[:space:]]*(Name|Description): ')
    [ ${#names[@]} -gt 1 ] && [ ${#names[@]} = ${#texts[@]} ] || return 1
    say "Speakers and headphones:"
    for i in "${!texts[@]}"; do printf '  [%d]  %s\n' "$((i + 1))" "${texts[$i]}"; done
    pick ${#names[@]} || return 1
    pactl set-default-sink "${names[$((PICK - 1))]}" && good "Now in use: ${texts[$((PICK - 1))]}"
}

test_sound() {
    local file=$R/usr/share/sounds/freedesktop/stereo/complete.oga
    [ -r "$file" ] || return 1
    ask "Play a test sound?" || return 1
    timeout 15 pw-play "$file" >/dev/null 2>&1 || { say "It couldn't be played."; return 1; }
    ask "Did you hear it?"
}

sound() {
    local state=${XDG_STATE_HOME:-$HOME/.local/state}/wireplumber old
    if [ "$(id -u)" = 0 ]; then say "Run this as yourself, not as root: sound belongs to your session."; return 1; fi
    type -P wpctl >/dev/null || { say "This needs WirePlumber, which isn't installed."; return 1; }
    if grep -q 'no soundcards' "$R/proc/asound/cards" 2>/dev/null || [ ! -e "$R/proc/asound/cards" ]; then
        bad "Linux doesn't see a sound card. Restart; if it stays like this, install updates or save a problem report."
    fi
    if ! sound_services; then
        bad "The sound service isn't working."
        ask "Restart it?" && { restart_sound && good "It works again." || bad "It still doesn't work."; }
    fi
    look_at_device @DEFAULT_AUDIO_SINK@ "speaker or headphone"
    look_at_device @DEFAULT_AUDIO_SOURCE@ microphone
    test_sound && { say "Sound works."; return 0; }
    choose_speaker && test_sound && { say "Sound works."; return 0; }
    ask "Restart sound? (it stops for a few seconds)" || return 1
    restart_sound || bad "The sound service doesn't start."
    test_sound && { say "Sound works."; return 0; }
    if [ -d "$state" ]; then
        say "The saved sound settings (volumes, chosen devices) may be damaged."
        ask "Start with new ones? (the old ones are kept)" || return 1
        old=$state.off-$(date +%Y%m%d-%H%M%S)
        systemctl --user stop wireplumber.service
        mv -n -- "$state" "$old" && say "Kept as $old"
        restart_sound || bad "The sound service doesn't start."
        test_sound && { say "Sound works."; return 0; }
    fi
    say "If there's still no sound, check the cable, or save a problem report [13]."
    return 1
}

# ---- Bluetooth ---------------------------------------------------------------
# bluetoothctl waits forever when the service is gone.
bt() { timeout 8 bluetoothctl "$@" 2>/dev/null; }

bluetooth() {
    local list on=0
    need bluetoothctl bluez-utils || return 1
    if ! compgen -G "$R/sys/class/bluetooth/hci*" >/dev/null; then
        # Switched off by a key, some laptops hide it altogether.
        unblock bluetooth Bluetooth
        sleep 1
        if ! compgen -G "$R/sys/class/bluetooth/hci*" >/dev/null; then
            bad "This computer has no Bluetooth, or it's switched off by a key or in the BIOS."
            return 1
        fi
    fi
    unblock bluetooth Bluetooth || return 1
    if ! systemctl is-active --quiet bluetooth.service; then
        bad "The Bluetooth service isn't running."
        ask "Start it?" || return 1
        root systemctl start bluetooth.service || { say "It doesn't start. Save a problem report [13]."; return 1; }
        sleep 2
    fi
    if bt show | grep -q 'Powered: yes'; then good "Bluetooth is on."; on=1
    else
        bad "Bluetooth is off."
        ask "Switch it on?" && bt power on >/dev/null && good "It's on." && on=1
    fi
    list=$(bt devices Connected | cut -d' ' -f3-)
    if [ -n "$list" ]; then good "Connected: $(paste -sd, <<< "$list" | sed 's/,/, /g')"; else note "Nothing is connected."; fi
    list=$(bt devices Paired | cut -d' ' -f3-)
    [ -z "$list" ] || note "Known devices: $(paste -sd, <<< "$list" | sed 's/,/, /g')"
    say "Restarting Bluetooth disconnects its devices, also a mouse or keyboard, for a moment."
    if ask "Restart Bluetooth?"; then
        root systemctl restart bluetooth.service || return 1
        sleep 3
        [ "$on" = 0 ] || bt power on >/dev/null
        if [ "$on" = 0 ]; then say "It was restarted, and stays off."; elif bt show | grep -q 'Powered: yes'; then good "Bluetooth is running again."; else bad "Bluetooth doesn't come back. Restart the computer."; return 1; fi
    fi
    say "A device still doesn't connect? Remove it in System Settings > Bluetooth and pair it again."
}

# ---- Printer -----------------------------------------------------------------
printer() {
    local jobs off p
    need lpstat "printing (cups)" || return 1
    if ! systemctl is-active --quiet cups.service && ! systemctl is-active --quiet cups.socket; then
        bad "The printing service isn't running."
        ask "Start it?" || return 1
        root systemctl start cups.service || return 1
        sleep 2
    fi
    if ! timeout 10 lpstat -e 2>/dev/null | grep -q .; then
        bad "No printer is set up. Add one in System Settings > Printers."
        return 1
    fi
    good "Printers: $(timeout 10 lpstat -e 2>/dev/null | paste -sd, | sed 's/,/, /g')"
    # "printer NAME disabled since ..."
    off=$(timeout 10 lpstat -p 2>/dev/null | awk '$1 == "printer" && $3 == "disabled" {print $2}')
    for p in $off; do
        case $p in -*) continue ;; esac     # these commands don't know "--"
        bad "$p is paused (printers pause themselves after an error)."
        ask "Let it print again?" && root cupsenable "$p" && root cupsaccept "$p" && good "$p can print."
    done
    jobs=$(timeout 10 lpstat -o 2>/dev/null)
    if [ -n "$jobs" ]; then
        bad "Printing or waiting to print: $(wc -l <<< "$jobs")"
        awk '{print "          " $1}' <<< "$jobs" | head -n 10
        ask "Delete all of them, also one that is printing now and those of other users?" && root cancel -a && good "Deleted. Print again what you still need."
    else good "Nothing is stuck."; fi
    if ask "Restart printing?"; then
        root systemctl restart cups.service && good "Printing was restarted." || { bad "Printing doesn't start."; return 1; }
    fi
    say "Still nothing? Check paper, ink and that the printer is on and on the same network."
}

# ---- Desktop -----------------------------------------------------------------
in_desktop() { pgrep -u "$(id -u)" -x 'kwin_wayland|kwin_x11' >/dev/null; }
panel_answers() { timeout 5 busctl --user --auto-start=no call org.kde.plasmashell /PlasmaShell org.freedesktop.DBus.Peer Ping >/dev/null 2>&1; }

stop_panel() {
    systemctl --user stop plasma-plasmashell.service 2>/dev/null
    timeout 10 kquitapp6 plasmashell >/dev/null 2>&1 || pkill -u "$(id -u)" -x plasmashell
    # It still answers for a moment after "quit"; a new one started then sees
    # it and stops again. (-r: not the ones that are gone already.)
    for _ in $(seq 1 10); do pgrep -r D,R,S -u "$(id -u)" -x plasmashell >/dev/null || return 0; sleep 1; done
    pkill -9 -u "$(id -u)" -x plasmashell
}

restart_panel() {
    stop_panel
    if [ "$BY_SYSTEMD" = 1 ]; then
        systemctl --user reset-failed plasma-plasmashell.service 2>/dev/null
        systemctl --user start plasma-plasmashell.service
    else
        (setsid kstart plasmashell >/dev/null 2>&1 &)
    fi
    for _ in $(seq 1 30); do sleep 1; panel_answers && return 0; done
    return 1
}

put_back_mine() { # DIR
    local f
    stop_panel      # it would write its own over them
    for f in plasma-org.kde.plasma.desktop-appletsrc plasmashellrc; do
        [ ! -e "$1/$f" ] || cp -p -- "$1/$f" "${XDG_CONFIG_HOME:-$HOME/.config}/$f"
    done
}

desktop() {
    local config=${XDG_CONFIG_HOME:-$HOME/.config} keep f dead=0
    if [ "$(id -u)" = 0 ]; then say "Run this as yourself, not as root."; return 1; fi
    # Asked before anything is stopped. Started another way (startplasma by
    # hand), systemd would start the panel for a session that isn't this one.
    BY_SYSTEMD=0
    for f in plasma-plasmashell.service plasma-workspace.target; do systemctl --user is-active --quiet "$f" 2>/dev/null && BY_SYSTEMD=1; done
    if ! in_desktop; then say "Your desktop isn't open. If the login screen is black, use [4]."; return 1; fi
    if panel_answers; then good "The panel and desktop answer."; else bad "The panel and desktop don't answer."; fi
    say "Your open apps stay open."
    if ask "Restart the panel and desktop?"; then
        if restart_panel; then good "They were restarted."; ask "Is everything all right now?" && return 0
        else bad "They don't come back."; fi
    fi
    if [ ! -x "$BIN/reyos-apply-branding.sh" ] || ! grep -q -- --panels-only "$BIN/reyos-apply-branding.sh"; then
        say "This needs a newer reyos-themes. Install updates first."
        return 1
    fi
    say "The panels can be put back to how ReyOS sets them up. Apps you pinned and"
    say "widgets you added to the panels are gone then; files, apps, colors stay."
    panel_answers || { dead=1; say "Because the desktop doesn't start, its wallpaper and widgets are reset too."; }
    ask "Put the panels back?" || return 1
    keep=$(mktemp -d "$config/reyos-panel-backup-$(date +%Y%m%d-%H%M%S)-XXX") || return 1
    for f in plasma-org.kde.plasma.desktop-appletsrc plasmashellrc; do
        [ ! -e "$config/$f" ] || cp -p -- "$config/$f" "$keep/" || { say "The current panels couldn't be saved, so nothing was changed."; return 1; }
    done
    say "Your current panels are saved in $keep"
    if [ "$dead" = 1 ]; then
        # It can't start with these settings: begin with none.
        stop_panel
        rm -f -- "$config/plasma-org.kde.plasma.desktop-appletsrc" "$config/plasmashellrc"
        restart_panel || { put_back_mine "$keep"; say "The desktop still doesn't start, so it wasn't these settings. Install updates, or go back to a snapshot [3]."; return 1; }
        sleep 5
    fi
    "$BIN/reyos-apply-branding.sh" --panels-only || { say "That didn't work, so your own panels come back."; put_back_mine "$keep"; restart_panel; return 1; }
    restart_panel && good "The panels are back." || {
        bad "The panel doesn't come back, so your own settings are put back. Log out and in again."
        put_back_mine "$keep"; restart_panel; return 1
    }
}

case ${1:-} in
    internet|sound|bluetooth|printer|desktop) "$1" ;;
    *) echo "usage: reyos-fix-devices.sh internet|sound|bluetooth|printer|desktop" >&2; exit 2 ;;
esac
