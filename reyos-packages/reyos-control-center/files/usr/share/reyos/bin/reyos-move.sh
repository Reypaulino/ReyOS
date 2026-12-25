#!/bin/bash
# ReyOS: move files, settings and the list of apps to a new computer over the
# home network: ReyOS, Ubuntu/Debian, Arch or Fedora. Used from System Tools.
#   reyos-move.sh receive   new computer: accept the copy (SSH on, until stopped)
#   reyos-move.sh send      old computer: copy to the new one
#   reyos-move.sh apps      new computer: install the old computer's apps
#   reyos-move.sh stop      new computer: SSH off again
# Nothing is deleted on either computer. A file the copy would replace is kept
# in ~/.reyos-move-replaced/<date> on the new computer.
set -uo pipefail
APPS=.config/reyos/moved-apps            # in the home folder, on both
INSTALLER=$(dirname "$(readlink -f "$0")")/reyos-move-apps.sh   # for systems without ReyOS Tools
OPENED=${XDG_STATE_HOME:-$HOME/.local/state}/reyos/move-opened   # what receive changed

# Never copied: caches, things that belong to one machine, and what the new
# computer downloads again by itself.
SKIP=(/.cache/ /.local/share/Trash/ /.local/share/containers/ /.local/share/flatpak/
      /.local/share/baloo/ /.local/share/kscreen/ /.config/kwinoutputconfig.json /.local/state/
      steamapps/common/ steamapps/downloading/ steamapps/shadercache/ 'steamapps/appmanifest_*.acf'
      '/.var/app/*/cache/' /.Xauthority /.xinitrc /.xprofile /.Xresources /.ssh/authorized_keys
      /.reyos-move-replaced/ "/$APPS/" node_modules/ lost+found/)
# Never installed from the list: the new computer has its own hardware and system.
SYSTEM_PKGS='^(reyos-.*|base|base-devel|linux.*|.*-ucode|.*-firmware|(lib32-)?nvidia.*|opencl-nvidia.*|(lib32-)?mesa.*|(lib32-)?vulkan-.*|intel-.*|libva-.*|xf86-.*|broadcom-.*|.*-dkms|dkms|grub|limine.*|efibootmgr|os-prober|systemd.*|networkmanager.*|iwd|wpa_supplicant|pipewire.*|wireplumber|bluez.*|sddm|plasma-.*|kwin.*|mkinitcpio.*|xorg-.*)$'

# On another system than ReyOS also not copied: the look and behaviour of this
# desktop, which would break the one over there. Apps' own data is copied.
DESKTOP=(/.bashrc /.bash_profile /.profile '/.config/plasma*' /.config/kcminputrc /.config/kglobalshortcutsrc /.config/khotkeysrc
         /.config/kscreenlockerrc /.config/ksmserverrc /.config/ksplashrc /.config/ksharedrc /.config/kxkbrc /.config/kiorc
         /.config/klaunchrc /.config/kactivitymanagerdrc /.config/kded5rc /.config/kded6rc /.config/kwalletrc /.config/kdeglobals /.config/kdedefaults/ '/.config/kwin*'
         /.config/Kvantum/ '/.config/gtk-*' '/.gtkrc*' /.config/autostart/ /.config/systemd/ /.config/environment.d/
         /.config/reyos/ /.config/mimeapps.list /.config/dconf/ /.config/pulse/ '/.config/xdg-desktop-portal*'
         /.config/user-dirs.dirs /.config/user-dirs.locale /.local/share/plasma/ /.local/share/kded5/ /.local/share/kded6/
         /.local/share/color-schemes/ /.local/share/aurorae/ /.local/share/applications/ /.local/share/icons/
         /.icons/ /.themes/)

say() { printf '  %s\n' "$*"; }
ask() { local a; printf '  %s (y/N): ' "$1"; read -r a; [[ $a =~ ^[Yy]$ ]]; }
human() { numfmt --to=iec --suffix=B "$1"; }

receive() {
    say "This turns on SSH, so the old computer can copy to this one. Anyone on your"
    say "network who knows your password could log in until you turn it off again."
    say "Choose \"Stop receiving\" when you're done; don't count on a restart for that."
    ask "Turn it on?" || return 1
    mkdir -p "$(dirname "$OPENED")"
    # Written down before each change, so "Stop receiving" always knows.
    if ! systemctl is-active --quiet sshd; then
        echo sshd >> "$OPENED" || return 1
        # Started, not enabled for every start of the computer.
        sudo systemctl start sshd || { say "SSH couldn't be started."; return 1; }
    fi
    if sudo ufw status 2>/dev/null | grep -q '^Status: active' &&
       ! sudo ufw status | grep -qE '^(22|22/tcp|SSH|OpenSSH) +(ALLOW|LIMIT)'; then
        echo firewall >> "$OPENED" || return 1
        sudo ufw allow 22/tcp >/dev/null || say "The firewall couldn't be opened, so the other computer may not get in."
    fi
    echo
    say "Ready. On the old computer choose \"Copy to a new computer\" and enter:"
    say "    Username:  $(id -un)"
    say "    Address:   $(ip -4 -o addr show scope global 2>/dev/null | awk '{sub("/.*", "", $4); printf "%s%s", s, $4; s = "  or  "}')"
    say "    Security code: $(ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub 2>/dev/null | awk '{print $2}')"
    say "The old computer shows a code too (\"ED25519 key fingerprint\"): they must be the same."
    say "When the copy is done, choose \"Install the apps\" and then \"Stop receiving\" here."
}

stop_receiving() {
    local rc=0
    [ -s "$OPENED" ] || { say "Nothing to turn off: this menu didn't turn SSH on."; return 0; }
    if grep -qx sshd "$OPENED"; then
        sudo systemctl stop sshd || { say "SSH couldn't be turned off."; rc=1; }
    else say "SSH was already on before, so it stays on."; fi
    if grep -qx firewall "$OPENED"; then
        sudo ufw delete allow 22/tcp >/dev/null || { say "The firewall rule for port 22 couldn't be removed."; rc=1; }
    fi
    [ $rc = 0 ] || return 1
    rm -f -- "$OPENED"
    say "Stopped receiving."
}

save_app_list() {  # DIR; fails rather than writing half a list
    local native flats=""
    native=$(pacman -Qqen) && [ -n "$native" ] || return 1
    if command -v flatpak >/dev/null; then flats=$(flatpak list --app --columns=application,origin 2>/dev/null) || return 1; fi
    # sed, not grep: "nothing left" isn't an error, a full disk is.
    sed -E "/$SYSTEM_PKGS/d" <<<"$native" > "$1/packages" || return 1
    awk '$2 ~ /^flathub/ {print $1}' <<<"$flats" | sort -u > "$1/flatpaks"
}

# What to type on the new computer first, for a system without ReyOS Tools.
prepare_other() {
    say "First, in a terminal on the new computer:"
    case $1 in
        debian) say "    sudo apt install -y openssh-server rsync" ;;
        arch) say "    sudo pacman -Syu --needed openssh rsync" ;;
        fedora) say "    sudo dnf install -y openssh-server rsync" ;;
    esac
    case $1 in debian) say "    sudo systemctl start ssh" ;; *) say "    sudo systemctl start sshd" ;; esac
    say "Its address:        ip -4 addr"
    say "Its security code:  ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub"
}

send() {
    local user host target sock opts all system filters=() p stats bytes free id stamp rc=0
    say "Copies this computer's files to a new computer on the same network."
    say "What does the new computer have?"
    say "[1]  ReyOS     [2]  Ubuntu, Mint or Debian     [3]  Arch     [4]  Fedora"
    read -rp "  Select (Enter to cancel): " system
    echo
    case $system in
        1) say "First, on the new computer: ReyOS Tools > Move to a new computer > Get ready to receive." ;;
        2) prepare_other debian ;;
        3) prepare_other arch ;;
        4) prepare_other fedora ;;
        *) say "Cancelled."; return 0 ;;
    esac
    echo
    read -rp "  Username on the new computer (Enter to cancel): " user
    [ -n "$user" ] || return 0
    [[ $user =~ ^[a-z_][a-z0-9_-]*$ ]] || { say "That isn't a valid username."; return 1; }
    read -rp "  Address of the new computer (like 192.168.1.20): " host
    [[ $host =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]] || { say "That isn't a valid address."; return 1; }
    echo
    say "[1]  Files only (Documents, Pictures, Developer and your other folders)"
    say "[2]  Everything (also settings, browser data, saved logins and SSH keys)"
    read -rp "  Select: " all
    case $all in 1) filters+=(--exclude='/.*') ;; 2) ;; *) say "Cancelled."; return 0 ;; esac
    for p in "${SKIP[@]}"; do filters+=(--exclude="$p"); done
    [ "$all" = 1 ] || say "Close your browser and other apps first, so their data is copied complete."

    # One connection for everything, so the password is asked once.
    target=$user@$host
    sock=$(mktemp -d "${XDG_RUNTIME_DIR:-/tmp}/reyos-move.XXXXXX") || return 1
    opts=(-o "ControlPath=$sock/s" -o ControlMaster=auto -o ControlPersist=60 -o ConnectTimeout=10 -o StrictHostKeyChecking=ask)
    # shellcheck disable=SC2064
    trap "ssh -o ControlPath='$sock/s' -O exit x 2>/dev/null; rm -f -- '$sock/packages' '$sock/flatpaks'; rmdir -- '$sock' 2>/dev/null" EXIT
    say "Connecting. Compare the code with the one on the new computer before you type"
    say "yes; then type the password of the NEW computer."
    ssh -n "${opts[@]}" "$target" true || {
        say "Couldn't connect. Is SSH on there (\"Get ready to receive\" on ReyOS), and are the username, address and password right?"; return 1; }
    ssh -n "${opts[@]}" "$target" 'command -v rsync >/dev/null' || { say "rsync is missing on the new computer. Install it there, then start again."; return 1; }
    id=$(ssh -n "${opts[@]}" "$target" 'cat /etc/machine-id') && [ -n "$id" ] || { say "The new computer didn't answer."; return 1; }
    if [ "$id" = "$(cat /etc/machine-id)" ]; then say "That's this same computer."; return 1; fi
    # What it really is counts, not what was chosen.
    system=$(ssh -n "${opts[@]}" "$target" 'if command -v reyos-channel >/dev/null; then echo reyos; else . /etc/os-release && echo "$NAME"; fi') &&
        [ -n "$system" ] || { say "The new computer didn't say what system it has."; return 1; }
    if [ "$system" != reyos ]; then
        say "The new computer has $system."
        for p in "${DESKTOP[@]}"; do filters+=(--exclude="$p"); done
        [ "$all" = 1 ] || {
            say "The look of this desktop isn't copied, because that one has its own. Saved"
            say "passwords in browsers like Chrome may not open there: use the browser's sync."; }
    fi
    export RSYNC_RSH="ssh -o ControlPath=$sock/s"

    say "Adding up what has to be copied..."
    stats=$(LC_ALL=C rsync -anx --no-human-readable --stats "${filters[@]}" "$HOME/" "$target:" 2>/dev/null) || rc=$?
    case $rc in 0|24) ;; 23) say "Some files here can't be read by you; they'll be skipped." ;;
        *) say "Couldn't compare the two computers; nothing was copied."; return 1 ;; esac
    rc=0
    bytes=$(awk -F: '/^Total transferred file size/ {gsub(/[^0-9]/, "", $2); print $2}' <<<"$stats")
    free=$(ssh -n "${opts[@]}" "$target" 'df -PB1 ~ | awk "NR==2 {print \$4}"')
    [[ $bytes =~ ^[0-9]+$ && $free =~ ^[0-9]+$ ]] || { say "Couldn't work out the size; nothing was copied."; return 1; }
    say "To copy: $(human "$bytes"). Free on the new computer: $(human "$free")."
    say "Not copied: caches, Steam's games (Steam downloads them again), other drives."
    if [ "$bytes" -gt $((free - 5368709120)) ]; then say "There isn't enough space (5 GB must stay free)."; return 1; fi
    ask "Copy now?" || return 0

    stamp=$(date +%Y%m%d-%H%M%S)
    rsync -axh --partial-dir=.reyos-partial --info=progress2 --backup --backup-dir=".reyos-move-replaced/$stamp" \
        "${filters[@]}" "$HOME/" "$target:" || rc=$?
    echo
    case $rc in
        0|24) ;;
        23) say "Some files were NOT copied: the messages above say which and why." ;;
        *) say "The copy stopped before the end. Start it again: it continues where it was."; return 1 ;;
    esac
    save_app_list "$sock" || { say "The files are copied, but the list of apps couldn't be read here. Start the copy again."; return 1; }
    ssh -n "${opts[@]}" "$target" "mkdir -p ~/$APPS" &&
        rsync -a --backup --backup-dir="$(printf '../%.0s' 1 2 3).reyos-move-replaced/$stamp/$APPS" \
            "$sock/packages" "$sock/flatpaks" "$INSTALLER" "$target:$APPS/" || { say "The list of apps couldn't be sent. Start the copy again."; return 1; }
    if [ "$system" != reyos ]; then
        say "Now, in a terminal on the new computer:"
        say "    bash ~/$APPS/${INSTALLER##*/}"
        say "It looks for the same apps there and asks before it installs them."
        say "When you're done, turn SSH off there: sudo systemctl stop sshd (Ubuntu, Debian: ssh ssh.socket)."
    elif [ $rc != 23 ]; then say "Done. Now, on the new computer: Install the apps."; fi
    [ "$all" = 1 ] || say "Restart the new computer before you use it, so the copied settings are loaded."
    [ $rc != 23 ]
}

apps() {
    local dir=$HOME/$APPS have avail gone pkgs=() flats=() rc=0
    [ -f "$dir/packages" ] || { say "No app list here yet. Copy from the old computer first."; return 1; }
    have=$(pacman -Qq) && avail=$(pacman -Slq) && [ -n "$have" ] && [ -n "$avail" ] || { say "The package list couldn't be read. Install updates first."; return 1; }
    mapfile -t pkgs < <(grep -xE '[a-z0-9@_+][a-z0-9@._+-]*' "$dir/packages" | grep -vE "$SYSTEM_PKGS" \
        | grep -Fxv -f <(echo "$have") | grep -Fx -f <(echo "$avail"))
    mapfile -t flats < <(grep -xE '[A-Za-z0-9_][A-Za-z0-9._-]*' "$dir/flatpaks" 2>/dev/null \
        | grep -Fxv -f <(flatpak list --app --columns=application 2>/dev/null; echo -))
    gone=$(grep -xE '[a-z0-9@_+][a-z0-9@._+-]*' "$dir/packages" | grep -vE "$SYSTEM_PKGS" \
        | grep -Fxv -f <(echo "$have") | grep -Fxv -f <(echo "$avail") | tr '\n' ' ')
    [ -z "$gone" ] || say "Not available here, so left out: $gone"
    if [ $((${#pkgs[@]} + ${#flats[@]})) = 0 ]; then say "Nothing more to install."; return 0; fi
    [ ${#pkgs[@]} = 0 ] || { say "${#pkgs[@]} package(s):"; printf '%s\n' "${pkgs[*]}" | fold -s -w 74 | sed 's/^/    /'; }
    [ ${#flats[@]} = 0 ] || { say "${#flats[@]} Flatpak app(s):"; printf '    %s\n' "${flats[@]}"; }
    say "Drivers and system packages are left out: this computer has its own."
    ask "Install them now? (also installs system updates)" || return 0
    if [ ${#pkgs[@]} != 0 ]; then sudo reyos-channel install --yes "${pkgs[@]}" || rc=1; fi
    if [ ${#flats[@]} != 0 ]; then
        flatpak remote-add --user --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo &&
            flatpak install --user -y --noninteractive flathub "${flats[@]}" || rc=1
    fi
    if [ $rc = 0 ]; then say "All installed."; else say "Some couldn't be installed: see the messages above. You can run this again."; fi
    return $rc
}

case ${1:-} in
    receive) receive ;;
    send) send ;;
    apps) apps ;;
    stop) stop_receiving ;;
    *) echo "usage: reyos-move.sh receive|send|apps|stop" >&2; exit 2 ;;
esac
