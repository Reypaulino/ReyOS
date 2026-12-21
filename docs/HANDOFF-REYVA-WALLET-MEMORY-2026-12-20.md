# Claude handoff — Reyva wallet and memory stability
Date: 2026-12-20
Parent: feature/rust-reyva at 607be8e1dfefd28d302db29031f8cc8dd9802a87
Candidate: feature/rust-reyva-stability

## Owner report and scope

Reyva asked for KDE Wallet while installing/updating after a fresh ReyOS
installation; the owner also noticed jumping memory consumption. The Arch
launcher first installs the Flatpak and then opens it; the launcher itself
does not explicitly call KDE Wallet. The wallet prompt on initial browser
launch is plausible, but the actual Flatpak install-time prompt has NOT
been reproduced. Distinguish them before declaring the incident resolved.
Do not disable KWallet, change PAM, delete a user's wallet, weaken Flatpak
permissions, remove stored browser data, or write credentials to plaintext.

No new ISO, snapshot, production Flatpak pin, app version, signed package
repository or release has been changed. Ship regular package/Flatpak updates
only after tests and owner approval. Reserve an ISO rebuild for ReyOS V2.

## Changes in this candidate

- Linux password policy extracted into wallet_access.py. Passive calls inspect
  an existing default alias without activation; no session opened for missing
  or locked wallet; no use of SecretStorage's creating get_default_collection.
  A failed passive lookup is backed off for 30 seconds. Stale sessions and
  aliases are cleaned up, including on browser exit.
- Flatpak's Jeepney Secret Service helper sends no-auto-start for passive
  requests and releases prompt match rules. Explicit actions may activate the
  provider, and unlock an existing wallet; no default wallet is created by Reyva.
  Existing SecretStorage provider and password attributes are preserved.
- Saved Passwords has a distinct unavailable/locked state and an explicit
  Unlock Wallet button. Save/import/delete can still unlock an existing wallet.
  A new wallet, if desired, must be set up deliberately by the user via their
  desktop wallet manager. Show/Copy access is user-initiated.
- Autofill asks only for visible empty login forms, throttles dynamic forms,
  bounds attempts and releases document observers on pagehide. No long-lived
  cached password array. Existing save-on-submit and origin checks remain.
- QML disconnects completed download callbacks and removes request references,
  while preserving plain history rows and active cancellation; clears password
  save popup fields; rechecks frozen tabs for Qt's recommended discard state.
  Does NOT force active/media tabs to discard or alter profile persistence.
- Native Rust Shields preview and legacy fallback unchanged. The whole browser
  is not Rust: Qt/QML and Python integration remain necessary.

## Automated checks

From the repo root:
    python3 tests/test_reyva_wallet.py
    node tests/test_reyva_autofill.js
    python3 tests/test_reyva_core.py
    python3 tests/test_rust_reyva.py
    python3 -m py_compile reyos-packages/reyos-browser/files/usr/share/reyos/browser/{main,linux_dbus,wallet_access}.py

Local results: 13 wallet tests (10 passed, 3 skipped without Jeepney), 4
JS fixtures passed, 29 core tests (28 passed, 1 skipped), 11 Rust integration
tests (10 passed, 1 skipped without compiled engine). CI installs the exact
hashed Jeepney wheel from the Flatpak manifest and runs the native Rust build,
test, clippy and parity checks; verify final head run before advancing.

## Required real-machine tests (Claude)

Use a disposable ReyOS VM or separate test user and test credentials.
Never use the owner's wallet or personal browser profile. Preview app ID
is identical to production: changing the Flatpak branch is NOT data isolation.
Follow tools/rust-reyva/README.md for local preview build instructions.

1. Fresh account, no wallet and no browser data: separately run the Flatpak
   install/update transaction without launching; then launch Reyva. Record which
   process/window requests KDE Wallet and whether it happens before browser
   start. Try ordinary browsing, start page, settings and web apps. Expect no
   Reyva-initiated wallet creation/activation or prompt on passive access.
   Qt/portal or installer-originated dialogs must be identified independently.
2. Existing locked wallet: ordinary browsing and login pages must not unlock.
   Saved Passwords must explain locked/unavailable state. Explicit Unlock Wallet
   and Save/Import can prompt; cancelling must leave data unchanged. Existing
   unlocked wallet: verify same-origin autofill, Show/Copy and Delete. Repeat
   after provider restart, canceled prompts, and wallet alias changes. Check
   SecretStorage and Flatpak/Jeepney paths separately. Native provider has a
   possible service-restart race after preflight; inspect activation if seen.
3. Browser with no service: a blank/unavailable password store must not prevent
   launch, ordinary browsing, or web-app operation. Check UI responsiveness if
   a service hangs (existing D-Bus timeout is 10s; explicit prompts can wait).
   Verify real JS forms, forms inserted later, multi-account and frame/origin
   behavior; fixtures are not equivalent to live QtWebEngine.
4. Download 20 small controlled test files; test completion/cancel/failure and
   custom save paths; verify UI/history and active counts. Open and close tabs
   repeatedly, including video and frozen tabs; ensure no lost downloads or
   active playback. Measure browser plus QtWebEngine child process RSS/PSS
   before, during and after cycles using existing ReyOS memory-watch or standard
   process tools. Compare same pages with native Shields off/on and prior build.
   A rising RSS sample alone is not proof of a leak; check steady-state and
   repeated-cycle growth. Capture no personal URLs, passwords or wallet data.
5. Real Flatpak preview build and GUI runtime test: startup, bookmarks, web app
   login persistence, Windows/native unaffected, existing password storage,
   Rust opt-in and fallback. Verify QML warning logs and no callbacks after
   completed downloads; confirm the original password setup note still works.

## Delivery

Rebase/merge onto the latest reviewed ReyOS main with Claude (the Rust Reyva
branch predates other migration merges). Review the candidate changes first.
Build the app/package for preview only, not an ISO. After test evidence and
owner approval, update the production Flatpak through the usual release path,
then verify Update Everything from the Control Center can install/update it
and other signed packages, without a KDE Wallet prompt due to ordinary
browser launch. Confirm actual NVIDIA hardware/package issue separately;
this patch does not change drivers, kernel, bootloader or partitions.
