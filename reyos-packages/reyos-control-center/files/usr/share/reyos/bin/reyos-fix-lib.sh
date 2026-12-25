# Shared by the "Fix a problem" tools (sourced, not run).
PROBLEMS=0
say() { printf '  %s\n' "$*"; }
good() { printf '  [ok]  %s\n' "$*"; }
bad() { printf '  [!!]  %s\n' "$*"; PROBLEMS=$((PROBLEMS + 1)); }
note() { printf '  [--]  %s\n' "$*"; }
# No answer (end of input) is a no.
ask() { local a=""; printf '  %s (y/N): ' "$1"; read -r a || echo; [[ $a =~ ^[Yy]$ ]]; }
need() { command -v "$1" >/dev/null || { say "This needs $2, which isn't installed."; return 1; }; }
root() { if [ "$(id -u)" = 0 ]; then "$@"; else sudo "$@"; fi; }
# pick COUNT: a number from 1 to COUNT in PICK, or fails.
pick() {
    PICK=""
    printf '  Which one? (number, Enter to cancel): '
    read -r PICK || echo
    [[ $PICK =~ ^[1-9][0-9]{0,2}$ ]] && [ "$PICK" -le "$1" ] || { say "Cancelled."; return 1; }
}
