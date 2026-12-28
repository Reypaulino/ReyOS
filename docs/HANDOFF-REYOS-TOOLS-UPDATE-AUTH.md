# ReyOS System Tools — passwordless routine update regression
2026-12-28 · Claude test/review handoff.

## Confirmed cause
The owner reports a password when updating via the new ReyOS tool. On current main, `reyos-tools` is the symlink to `reyos-system-menu.sh` in `reyos-control-center 1.0.0-38`. Option 8 → Install updates (2) invokes `framed as_admin pkg_full`. The general `as_admin` wrapper calls `ensure_sudo`, tests `sudo -n true`, and calls `sudo -v` if that unrelated command is not authorized. This requests a general admin credential even though the actual updater already has an exact passwordless rule in `reyos-update-channel/files/etc/sudoers.d/reyos-update-channel`. This is a confirmed source-level root cause, not yet a reproduced physical-desktop result.

## Candidate
- Ordinary updates call `framed pkg_full` directly, retaining explicit menu choice, progress, live-session guard, success timestamp and restart confirmation. Use the already-authorized `sudo -n /usr/bin/reyos-channel upgrade --yes`; continue to use its protective system service and signed stable/rolling transaction.
- On a legacy install without reyos-channel, the exact existing fallback permission is `sudo -n /usr/bin/pacman -Syu --noconfirm`. Never retry or fall back after channel command refusal/failure. No partial upgrade, no skipped signatures.
- The noninteractive command fails visibly if the packaged authorization is absent instead of prompting for a general password. Does not change sudoers, polkit, user groups, system service privileges or any other privileged actions; sensitive settings, permission changes, package cleanup and reboot keep existing auth/confirmation behavior. No automatic update initiation.
- Proposed package `reyos-control-center 1.0.0-39`; reconcile with later branches/releases if needed. This is different from reyos-control-center-gui. Do not rebuild ISO, merge or publish before approval.

## Tests
Passed 6 mocked shell-function regressions (exact updater and legacy commands, denied authorization, nonzero exit, live session refusal, menu bypass only for update), plus bash -n on script and PKGBUILD. No real sudo/pacman transaction or desktop run performed here.

## Claude acceptance
1. Record installed `reyos-control-center` and `reyos-update-channel` package versions, exact current source and the user's prompt (redact private data). Reproduce on a fresh terminal with no cached general sudo token on the authorized owner's machine.
2. Verify packaged rule/ownership and syntax; inspect effective permissions without modifying policy. Test exact installed updater command authorization using non-executing sudo permission listing. Verify current account is intentionally authorized for ordinary updates. Do not add blanket NOPASSWD or disable signature checking.
3. Run `python3 -m unittest discover -s tests -p test_reyos_tools_update.py -v`; `bash -n` on menu and PKGBUILD. Build development package normally. Install/test only with owner approval, preferably first in a disposable ReyOS VM. Select System updates → Install updates, ensure no password dialogue with empty general sudo cache and real progress/success/error. Confirm generic admin actions still require authorization as before.
4. Verify no-update, permission-denied, busy package lock, actual signed update with existing protected service, update stamp only on success, menu reload and explicit restart confirmation. A denied operation must not retry with interactive sudo or switch channels/fall back. Check Flatpak option separately only if owner reports a prompt there; its existing noninteractive path is separate and may fail if authorization is absent. No broad changes to Flatpak's policy.
5. Report exact versions, test evidence and remaining issues, rollback plan; stable/ISO remain unchanged until owner approves an ordinary package update.
