# ReyOS Connect — Bluetooth, diagnostics, and system Look fix
**Claude first-read handoff · 2026-12-28**

**Status (Claude, 2026-12-28): checked on the owner's laptop, two root problems fixed. Owner approved the release on 2026-12-28.**

## Results on real hardware

ReyOS laptop, reyos-connect 1.0.0-23 (same as main), Plasma 6.8.4 Wayland, PySide6 6.12.1.

- **Root cause of both empty pages:** PySide6 returns BlueZ's `GetManagedObjects` as a `QDBusArgument` Python can't read. 23 logs `TypeError: 'QDBusArgument' object is not iterable`; Bluetooth then says "isn't available" and Diagnostics is empty. The first candidate (3379aa4) would only have shown an error. The inventory now comes from `busctl --json` (systemd, read-only, time limit).
- Also fixed: abort when the app closes during a check; phone test used the text form of an object path, so contacts could never work; device names shown as plain text; Connect can't be pressed twice; firewall check reads rule action, direction and protocol; a powered adapter wins if there are several. A phone's Bluetooth address and name are removed from the code comment and `docs/connect.md` (still in git history).

| Check | Result |
|---|---|
| Adapter on, one paired accessory (game controller) | shown, matches `bluetoothctl` |
| Diagnostics | 13 rows; 23 shows none |
| Pair new device | `kcmshell6 kcm_bluetooth` exists and opens |
| Looks | fresh start and live changes in all six Looks and Light; narrow window; 2x scale |
| Close during checks | clean exit (aborted before) |
| Default Look never changed | was light blue with the first candidate (KDE stores no colors until a Look is applied); fixed in `look_colors.py`, first live change works too |
| Unit tests | 41 pass, Codex review |
| Update 23 to 24 and back to 23 | pass, clean container on the stable snapshot |

The app ran in a private offscreen session with its own settings, so KDE Connect shows "not running" there. In that session 23 fell back to plain Qt colors; what 23 does on the real desktop was not compared.

**Not tested:** pairing a real phone, Connect/Disconnect, the phone test, adapter off or missing on hardware, WireGuard connected, the installed package on the real desktop.

A VPN that is off or not set up shows a grey "Not connected" instead of a red "Fail".

## User report and branch

Owner says Bluetooth pairing and the Diagnostics screen are not showing up, and ReyConnect does not follow ReyOS themes. Candidate on `fix/reyconnect-pairing-diagnostics-theme`, based on stable main `dc55edf3a66f1fd135edd838914ce39efa148c0f`. Proposed update package `reyos-connect 1.0.0-24`. No changes to main, ISO, OS version, VPN setup, pairing records, or ReyRemote.
The separate `feature/rust-connect-update` branch at 08d6c02c195df6951cf4cdcea41c759e60e6ac0b is an unmerged optional Rust status/diagnostic engine migration with the same Bluetooth and Diagnostics QML. It has differences in main.py/PKGBUILD and does not contain all newer stable RustDesk UI changes. Determine the owner's installed package and source first. Port this focused patch to the actual Rust update candidate if needed, retaining the native bridge, locked Rust dependencies, portable remote-provider changes and existing UI; do not wholesale replace the files from either branch. No merge or release until approved.

## Confirmed source findings

- BluetoothPage previously only rendered the already-paired inventory, with Connect/Disconnect, Refresh and probes. There was no Pair new device action; an empty list had no actionable recovery. KDE Connect LAN pairing is distinct from BlueZ Bluetooth pairing.
- A Bluetooth refresh replaced its running QThread on every refresh/signal in stable main. A failed inventory was emitted as an empty object, visually indistinguishable from a missing service. GetManagedObjects errors also looked like empty inventory. The actual current hardware bus behavior (including PySide6 nested D-Bus map decoding) is not yet verified.
- Diagnostics built all rows in a single worker; one provider exception became None, then [] in the UI. Tailscale's presence masked WireGuard's state. Diagnostics launched phone profile probes automatically when a name matched iPhone; that is not necessary for passive health checks.
- QML already uses Kirigami.Theme instead of fixed accent colors on shared cards and pills. Bootstrap used QGuiApplication and no explicit KDE platform/desktop controls choice. The owner reports a theme mismatch; the exact failure on the installed desktop has not been reproduced here. The candidate uses QApplication with the KDE platform integration and desktop Quick Controls style selected on KDE sessions only, while honoring explicit environment overrides. Do not claim that live theme updates are proven.

## Implemented candidate

- Pair new device opens the existing KDE BlueDevil Bluetooth Settings KCM, allowing its real pairing/PIN confirmation instead of inventing a BlueZ agent. Pair button visible even with an empty list or adapter off; status, retry and return-to-app refresh. Existing paired device actions remain. No automatic trust/discovery, no custom credentials, no system-service enable.
- Bluetooth worker coalesces refreshes. Strict inventory failures surface a distinct error, preserving previous rows as stale. Bound Qt D-Bus method timeouts; explicit capability probe errors have actual error results. Historical untested call-control support is not marked as a current live result.
- Independent diagnostics collector checks KDE Connect, BlueZ, adapter power, pairing, Tailscale, WireGuard, SSH and firewall. One failure produces an Error row while other checks still appear. VPN connection state is not a proof of reachability; active remote route and phone capability tests are explicitly run from VPN and Bluetooth pages instead of probing the phone automatically. This changes previous automatic route/phone tests deliberately.
- Uses package dependencies for KDE platform/theme, desktop controls and BlueDevil/KCM launcher; increments package release only. Verify actual package names/ownership and KCM module on ReyOS before distributing. No change to ReyRemote.

## Validation performed here

Python 3.12: 14 headless unit tests across `tests/test_reyconnect_diagnostics.py` and `tests/test_reyconnect_bluetooth_inventory.py`, covering real collector logic with mocked providers / inventory responses, service missing, adapter off, pairing empty and errors, independent VPN paths, firewall access/timeout, no automatic phone probe, and no falsely tested call-control. Passed Python compileall and Bash syntax checks for launcher and PKGBUILD.
PySide6/Kirigami are absent in this sandbox and no physical adapter/system bus is accessible. QML runtime, native theme behavior, actual Qt D-Bus map decoding, pairing KCM launch, iPhone discovery and real diagnostics results remain untested. No package was installed or built on user's machine.

## Required hardware acceptance (Claude)

1. Record `pacman -Q reyos-connect`, installed launcher, current branch/source, KDE/Qt versions and session X11/Wayland. Collect redacted application log and QML errors. Reproduce in currently installed app before install. Review dependencies `bluedevil`, `kcmutils`, `plasma-integration`, `qqc2-desktop-style`, verify `kcmshell6 --list` exposes Bluetooth KCM and exact identifier. If not, correct launch command from installed packages. Do not add another agent.
2. Use `python3 -m unittest discover -s tests -p 'test_reyconnect_*.py' -v`, `python3 -m compileall -q reyos-packages/reyos-connect/files/usr/share/reyos/connect`, QML lint and interpreter startup, then `makepkg` from the package folder. Check package release and file ownership. Install development package only with owner's consent. Preserve pairing records/link database.
3. Test physical laptop with powered off, powered on, no adapter (where available), empty pairing list, real paired accessory, and iPhone. Compare masked records with BlueDevil/Bluetooth Settings and BlueZ. Pair new device opens KDE settings; user must explicitly initiate/approve matching PIN if prompted. Cancel, retry and confirm connection, then return and refresh. Distinguish paired vs connected. Confirm new pairing shows after focus returns; test rapid refresh and navigation while operations are active. If Qt GetManagedObjects returns QDBusArgument instead of a Python dictionary, capture type only; fix decoding or implement a separately reviewed bounded read-only fallback and regression fixture rather than claiming no devices. Test clean shutdown when workers are active. Do not auto-trust devices.
4. Diagnostics: simulate each unavailable provider and verify other rows survive, error/read-failure not a false "No adapter", powered-off state; each VPN independently installed/connected/disconnected. Test Tailscale and WireGuard using already approved configurations, including one connected and other disconnected. Use the VPN page for explicit route checks; no public port exposure or new login. Test contact/message profiles only on the owner's selected phone with consent, retain realistic iOS limits and do not mark advertised profiles as live. No private content in evidence.
5. Theme: verify both fresh app launches and live color/Light-Dark changes through ReyOS Control Center for Copper, Crimson, Forest, Graphite, Slate, Violet. Check sidebar, cards, buttons, dialogs, status indicators, text legibility, icons, focus and progress bar at normal/high DPI and narrow/wide windows. Compare with KDE apps. Verify Qt platform/Quick style resolution, actual active palette, and explicit user environment overrides; if colors remain stale, implement shared palette/Look-change integration with no hardcoded Copper or global config writes. Never restart desktop or forcibly terminate an active session to sync.
6. Capture redacted screenshots of empty Bluetooth/PIN handoff (no PIN captured), paired device and Diagnostics in at least two distinct Looks. Report tests pass/fail/not tested, changed paths, build logs, rollback package, and remaining bugs. Keep main and stable update untouched pending owner review. If the Rust candidate is the currently installed version, port and re-run native engine parity and Rust locked tests before shipping.

No live validation has been represented as completed. ReyRemote v0.3 remains a separate project/branch.
