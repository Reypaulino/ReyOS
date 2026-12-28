# ReyConnect improvement roadmap — Claude implementation handoff
**Date:** 2026-12-28 · **Owner:** Reynaldo · **Implementation/hardware QA:** Claude · **Code review:** Codex

## Read before working

ReyConnect is the central device-management front end for ReyOS. Retain KDE Connect, BlueZ and the user's existing VPN clients; do not replace working protocols or pairings. ReyRemote remains the remote desktop engine/viewer, not a second phone-link app. Reyva may open an authenticated browser viewer when one is actually available. The roadmap is approved for planning and staged improvement; versions are proposed, not released.

- Current fix branch: `fix/reyconnect-pairing-diagnostics-theme`, inspected at `793ec8c75b971d4a884a9829261b0315c7f8891c`. Read [the hardware results and acceptance handoff](HANDOFF-REYCONNECT-PAIRING-DIAGNOSTICS-THEME.md) first; use its updated results as authoritative over older notes.
- Rust update candidate: `feature/rust-connect-update` at `08d6c02c195df6951cf4cdcea41c759e60e6ac0b`; read `docs/HANDOFF-RUST-CONNECT-UPDATE.md` and `reyos-packages/reyos-connect/engine/README.md` on that branch. It is an unmerged experimental status/diagnostics migration with a separate implementation history.
- ReyRemote: `feature/reyremote-native-v0.3` inspected at `cc648148727de540cdfddeeb2fab70b2b41a5220`; read `tools/reyremote/CLAUDE_HANDOFF_V0.3.md`. 0.2.2 and new icon have been tested/installed; v0.3 Gate 0 is done. **Gate 1 native remote host is paused at the owner's direction. Do not resume it without approval.**
- Source map: `reyos-packages/reyos-connect/PKGBUILD`, `files/usr/bin/reyos-connect`, `files/usr/share/reyos/connect/main.py`, `providers/` and `qml/` inside that app directory; `docs/connect.md` and `tests/test_reyconnect_*.py`.

This is a documentation-only branch based on the latest fix snapshot. Claude should inspect current branch heads before coding and use independent implementation branches per milestone, not rewrite history. Do not merge main, publish a stable package, create a new ISO, change OS version, configure a VPN, enable a service or install on the owner's machine absent the appropriate approval. Normal ReyOS package updates are the intended delivery method. Do not perform all milestones at once.

## Gate A — 1.0.0-24 stability and release candidate (first)

Already confirmed by Claude on the owner's ReyOS laptop in a private offscreen session:
- BlueZ nested D-Bus object returned as QDBusArgument could not be decoded by PySide; bounded read-only busctl inventory now works, the paired controller appears, Diagnostics has 13 rows (previously empty).
- Native Bluetooth KCM opens. Fresh Crimson/Light and live Forest/Light/Violet Look changes work in that session; close during diagnostics works.
- 37 unit tests pass. Candidate is not merged/installed/published; this is different from the working 1.0.0-23 package on the desktop at time of the test.

Remaining: installed real-desktop UI validation; complete all six Look colors (Copper, Crimson, Forest, Graphite, Slate, Violet), light/dark, high DPI, narrow windows; real authorized iPhone pairing and accessory connection/disconnection, adapter off/missing, manual phone capability tests, Tailscale/WireGuard independently. Verify shutdown while checks run, fresh launch vs live palette updates, persistence of existing pairing/link data. Test actual package dependencies/build and uninstall/update rollback. Correct misleading VPN inactive red failure: use a neutral Not connected/Not configured if optional backend is inactive; reserve Fail/Error for actual fault. Distinguish adapter off, unavailable, empty inventory, stale data, read error, paired and connected. Do not classify a device's OS from its name alone as proof of identity. Keep native BlueDevil PIN/confirmation workflow; no automatic trust.
Do not count a successful VPN status or advertised Bluetooth profile as an actual route or capability test. No screenshots containing pairing PINs, passwords, IPs, private names or IDs.

Acceptance: re-run candidate tests + compileall, QML lint and launch on KDE; report build results, redacted screenshots, actual hardware checks, rollback package and any unsolved limitations. If owner approves, use update-only package delivery, then stop for review. Finish this gate before other changes.

## Gate B — 1.1 unified devices, UI and Rust status engine

### Dashboard
- One device list for known/paired devices, nearby KDE Connect devices, Bluetooth accessories and reachable private-network peers. Use explicit user-approved links between provider records; stable provider IDs and provenance, never auto-merge by similar name/IP. Unlinking a record must not silently remove the underlying Bluetooth or KDE Connect pairing.
- For each device show accurate last-seen time, separate Bluetooth/KDE Connect/VPN states, connection availability, capability flags, battery data only if supplied by the relevant provider, and clear unavailable/stale indicators. No invented sample data in production.
- Actions based on provider capability: bluetooth settings, Connect/Disconnect, send file/link, clipboard, find phone/ping, notifications, diagnostics and Remote Desktop when enabled. Explain why unsupported actions are disabled; do not promise iPhone contacts/messages/calls/battery/notification parity or continuous background operation until verified.
- Empty/disconnected states have useful next actions (Pair new device, Refresh, Open settings, Troubleshoot); confirmations for removing pairings/links; progress and explicit cancellation for long operations; preserve existing functions.
- Follow native ReyOS Look via shared Qt/Kirigami palette; no fixed Copper literals outside branding assets or documented fallback. Use semantic status colors for accessibility; avoid color-only indication, check focus order, text wrapping and keyboard navigation. Screenshot all themes at desktop and narrow sizes.

### Bluetooth and diagnostics
Improve Bluetooth discovery experience via supported BlueDevil integration before contemplating custom scanning. Pairing must be explicit, user-confirmed and use existing agent. Do not permanently enable discoverability or repeatedly connect/scan. Detect service/adapter/power state, preserve existing pair records and allow manual reconnection. Auto-reconnect is opt-in per known device, bounded/backoff, respects user disconnect and platform restrictions; only implement with a supported interface.
Diagnostics sections: local services, pairing, each VPN, route/host availability, optional file/notification/phone capabilities. Report Pass / Fail / Error / Not tested / Not connected / Stale as appropriate. Timeout and cancellation per probe; keep completed results if any provider fails. Give safe, relevant remedial actions (open settings or explicit retry) rather than automatically changing config. Offer a locally generated redacted support report with timestamp/versions and provider errors, no credentials or phone private contents. Active tests require an intentional target/action.

### Rust migration (incremental, not whole rewrite)
Reconcile the existing native candidate with the tested current fix; do not replace newer main.py, provider, UI or RustDesk integration files wholesale. Inspect actual diffs, migrate tested pure status/normalization logic first, then read-only network/diagnostic probes, then bounded file-transfer metadata/workers where it reduces complexity. Keep native BlueZ and KDE Connect authorization, D-Bus event delivery, QML UI, Bluetooth trust, file/clipboard APIs, Syncthing secret handling, VPN auth in original backends until supported equivalents are proven. Don't invent a private pairing or VPN protocol.
Preserve existing engine protocol 2 validation, locked dependencies, bounded input/output/time and safe error handling, explicit `REYOS_RUST_CONNECT=1` opt-in and `REYOS_CONNECT_LEGACY=1` rollback precedence. Native BlueZ remains shadow-only until parity with proven busctl inventory. Tailscale and WireGuard states must agree with legacy before making native status the default. Version API changes; redact logs, validate/sanitize untrusted provider data and use nonblocking workers with safe teardown. Keep package naming and file conflict/upgrade handling; validate package arch and owning files. CI: cargo fmt --check, cargo test --locked, cargo clippy --locked with warnings checked, release build, Python and adapter regression tests, package smoke, update/uninstall/rollback.
Compare baseline vs proposed build on same hardware/load: startup, idle CPU/RSS, repeated refresh, long-running session, errors and closed-window behavior. Use event-driven watches and debounce/coalescing; avoid polling battery/phone aggressively. Report numbers, no promised speedup just because Rust is used.

### Acceptance
Existing paired devices remain, all actions from prior version pass, no duplicated/ghost peers, no crash or stale connected badge, native/legacy parity and measurable resource usage, UI checked across themes. Owner review before promoting any default.

## Gate C — 1.2 VPN options and ReyRemote bridge

- ReyConnect owns the one device list, VPN visibility/management and explicit launch action. It must not become an independent remote session server, credential vault or duplicate pairing system. Preserve ReyRemote's own ID, auth, consent and session indicator.
- Tailscale OR WireGuard, both optional; prioritize existing tailnet because owner's ISP uses CGNAT. Show both independent status rows, selected route and readiness. WireGuard uses owner-approved existing routed profiles; direct inbound may require a reachable endpoint. Don't add a public port or configure peer keys by default.
- Support clear distinction between discovered, paired, VPN reachable, remote host ready and actively connected. Offer explicit private-route selection, host/ID confirmation when applicable, failure reason and opt-in fallback; never silently switch private access to public relay. Keep remote authentication even on VPN.
- Inspect the actual ReyRemote supported launch/IPC interface before adding a button. Use a validated typed local contract (peer identifier/approved private endpoint and mode only); reject invalid inputs, no shell interpolation, passwords, credentials, private keys, tokens or URLs with secrets; no commands from untrusted device names. If no verified API or approved runtime, disable the action or open ReyRemote for manual entry, explicitly labeled. No native engine development while Gate 1 is paused.
- Test authorized laptop/phone and second owned PC, Tailscale, WireGuard (only approved existing setup), unavailable VPN and invalid route, offline host, declined session, interrupted session and explicit disconnect. The VPN alone is not authorization. Keep existing direct paired-device functions working. No private Pi relay deployment without separate approval.

## Gate D — file transfers, notifications, battery, phone/browser (proposed 2.0)

- File transfer across existing verified KDE Connect/Syncthing or ReyRemote interface, with scoped permissions, progress, speed, item count, visible failure, cancellation and explicit retry. Confirm overwrite/name conflicts, sanitize paths, avoid unexpected writes; do not add unknown peers, expose whole directories or collect file contents. Test interrupted/restarted transfers, empty/large/disposable files, disk-full and permission denial. Track only supported metadata, configurable local history, clear history. Never report a file delivered on a queued event only.
- Notification sharing is opt-in, per app/device where supported; hide sensitive previews by default, explicit clipboard sending and no silent continual clipboard harvest. No iOS capability promises; use only platform-provided APIs and supported profiles. Show unknown battery or offline status honestly; low battery alerts configurable and debounced, charging state if provider supplies it.
- Evaluate mobile viewer compatibility first. Preserve existing working iPhone remote client. Later branded app and browser viewer remain independent ReyRemote milestones: native SwiftUI viewer/shared Rust core candidate, browser WSS/TLS/auth/origin/session capability verified before enabling a real link in ReyConnect/Reyva. A website is not a desktop host; the PC must run the authorized host. No public gateway or relay exposure, no credential handling by Reyva. User approval before starting these later client tasks; follow the ReyRemote paused-gate decision.
- Validate real iPhone separately from Android and desktop; explicitly mark unsupported/not tested. Test authorized local/private sessions, touch controls, screen lock, reconnection, clipboard/file permissions and session end. No claims of feature completion from a mockup.

## Security and delivery rules (all gates)
Use existing provider trust and encryption; explicit authorization for device pairing and remote access, per-device/per-action permissions, local session indicator, revocation, audit events with safe metadata and user-clearing controls. Don't weaken firewall, collect credentials, bypass permissions/login screen, silently enable startup/unattended access, expose private Pi IP or distribute personal logs. No new daemon/admin service unless proven necessary and separately approved. Preserve license and source provenance; check upstream dependency and distribution obligations before publishing.
No new ISO or forced OS upgrade. Develop and test a versioned package candidate, record exact tested branch/commit and existing installed version; don't release until owner review.
At end of **each gate**, update handoff with:
- Summary and changed paths/commit.
- Passed, failed, blocked, not-tested checks with evidence and screenshots (redacted).
- Performance baseline and comparison if touched.
- Remaining risks/bugs and what Claude recommends next.
- Rollback and package status; request owner approval where necessary.
Codex reviews code and Claude tests hardware. Stop before next major gate until prior one is reviewed. If user wants a prototype, label illustrative data and do not treat prototype as live integration.
