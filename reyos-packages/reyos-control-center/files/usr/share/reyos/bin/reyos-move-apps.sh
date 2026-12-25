#!/bin/bash
# Installs the apps of a ReyOS computer on Ubuntu/Debian, Arch or Fedora.
# reyos-move.sh puts this file on the new computer, next to the lists
# "packages" (Arch package names) and "flatpaks". Nothing is installed unasked.
set -uo pipefail
dir=$(dirname "$(readlink -f "$0")")
say() { printf '  %s\n' "$*"; }
[ -f "$dir/packages" ] || { say "The list of apps is missing. Copy from the old computer again."; exit 1; }
[ "$(id -u)" != 0 ] || { say "Start this as your own user, without sudo."; exit 1; }

# Apps with another name there: Arch, Ubuntu/Debian (first one that exists), Fedora.
NAMES="
chromium            chromium,chromium-browser   chromium
discord             discord                     discord
docker              docker.io                   moby-engine
docker-compose      docker-compose-v2,docker-compose  docker-compose
fd                  fd-find                     fd-find
firefox             firefox,firefox-esr         firefox
github-cli          gh                          gh
go                  golang                      golang
imagemagick         imagemagick                 ImageMagick
libreoffice-fresh   libreoffice                 libreoffice
libreoffice-still   libreoffice                 libreoffice
networkmanager-openvpn  network-manager-openvpn NetworkManager-openvpn
noto-fonts          fonts-noto-core             google-noto-sans-fonts
noto-fonts-cjk      fonts-noto-cjk              google-noto-sans-cjk-fonts
noto-fonts-emoji    fonts-noto-color-emoji      google-noto-color-emoji-fonts
nodejs              nodejs                      nodejs
openssh             openssh-client              openssh-clients
p7zip               p7zip-full,7zip             p7zip
python              python3                     python3
python-pip          python3-pip                 python3-pip
python-pipx         pipx                        pipx
qemu-full           qemu-system                 qemu-kvm
steam               steam-installer             steam
thunderbird         thunderbird                 thunderbird
virt-manager        virt-manager                virt-manager
"

# By the system's own name first: Ubuntu, for one, can have pacman installed as a tool.
tool=""
case " $(. "${OS_RELEASE:-/etc/os-release}" 2>/dev/null; echo "${ID:-} ${ID_LIKE:-}") " in
    *" arch "*) tool=pacman ;;
    *" debian "*|*" ubuntu "*) tool=apt-get ;;
    *" fedora "*|*" rhel "*) tool=dnf ;;
esac
for t in pacman apt-get dnf; do [ -n "$tool" ] || ! command -v $t >/dev/null || tool=$t; done
command -v "${tool:-none}" >/dev/null || { say "This system has no pacman, apt or dnf."; exit 1; }
if [ "$tool" = pacman ]; then
    column=1
    have=$(pacman -Qq); avail=$(pacman -Slq)
    install() { sudo pacman -Syu --needed --noconfirm -- "$@"; }
elif [ "$tool" = apt-get ]; then
    column=2
    say "Getting the list of programs (your password is needed)..."
    sudo apt-get update -qq || say "The list couldn't be refreshed; going on with the one that's here."
    have=$(dpkg-query -W -f '${db:Status-Abbrev} ${Package}\n' | sed -n 's/^ii  *//p'); avail=$(apt-cache dumpavail | sed -n 's/^Package: //p')
    install() { sudo apt-get install -y --no-remove -o DPkg::Lock::Timeout=900 -- "$@"; }   # never at the cost of what is there; waits for automatic updates
else
    column=3
    say "Getting the list of programs..."
    have=$(rpm -qa --qf '%{NAME}\n'); avail=$(dnf -q repoquery --available --qf '%{name}\n' 2>/dev/null)
    install() { sudo dnf install -y -- "$@"; }
fi
[ -n "$have" ] && [ -n "$avail" ] || { say "The list of programs couldn't be read. Is there a connection?"; exit 1; }
declare -A HAVE=() AVAIL=() OTHER=()
while read -r p; do [ -z "$p" ] || HAVE[$p]=1; done <<<"$have"
while read -r p; do [ -z "$p" ] || AVAIL[$p]=1; done <<<"$avail"
if [ $column != 1 ]; then
    while read -r p deb rpm; do
        [ -z "$p" ] || { if [ $column = 2 ]; then OTHER[$p]=$deb; else OTHER[$p]=$rpm; fi; }
    done <<<"$NAMES"
fi

new=() gone=()
while read -r p; do
    [[ $p =~ ^[a-z0-9@_+][a-z0-9@._+-]*$ ]] || continue
    found="" here=""
    # Libraries and Python modules have other names there, and apps bring their own.
    [ $column = 1 ] || case $p in lib[a-z0-9]*|python-*|lib32-*) [ -n "${OTHER[$p]:-}" ] || continue ;; esac
    IFS=, read -ra names <<<"${OTHER[$p]:-$p}"
    for n in "${names[@]}"; do
        if [ -n "${HAVE[$n]:-}" ]; then here=1; break; fi
        if [ -n "${AVAIL[$n]:-}" ]; then found=$n; break; fi
    done
    if [ -n "$here" ]; then :; elif [ -n "$found" ]; then new+=("$found"); AVAIL[$found]=""; HAVE[$found]=1; else gone+=("$p"); fi
done < "$dir/packages"
flats=()
if [ -s "$dir/flatpaks" ]; then
    mapfile -t flats < <(grep -xE '[A-Za-z0-9_][A-Za-z0-9._-]*' "$dir/flatpaks" | grep -Fxv -f <(flatpak list --app --columns=application 2>/dev/null; echo -))
fi

list() { printf '%s ' "$@" | fold -s -w 74 | sed 's/^/    /'; echo; }
[ ${#gone[@]} = 0 ] || { say "Not found here under the same name, so left out:"; list "${gone[@]}"; }
if [ $((${#new[@]} + ${#flats[@]})) = 0 ]; then say "Nothing more to install."; exit 0; fi
[ ${#new[@]} = 0 ] || { say "${#new[@]} program(s):"; list "${new[@]}"; }
[ ${#flats[@]} = 0 ] || { say "${#flats[@]} Flatpak app(s):"; list "${flats[@]}"; }
printf '  Install them now? (y/N): '; read -r answer
[[ $answer =~ ^[Yy]$ ]] || exit 0
rc=0
if [ ${#new[@]} != 0 ] && ! install "${new[@]}"; then
    if [ $column = 1 ]; then rc=1; else
        say "Not all together, so one by one..."
        for p in "${new[@]}"; do install "$p" || { say "Couldn't be installed: $p"; rc=1; }; done
    fi
fi
if [ ${#flats[@]} != 0 ]; then
    command -v flatpak >/dev/null || install flatpak
    flatpak remote-add --user --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo &&
        flatpak install --user -y --noninteractive flathub "${flats[@]}" || rc=1
fi
if [ $rc = 0 ]; then say "All installed."; else say "Some couldn't be installed: see above. You can start this again."; fi
exit $rc
