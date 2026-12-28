# ReyRemote v0.3 — native Rust engine & ReyConnect integration
**Active development handoff for Claude.** 2026-12-28

**Status: Gate 0 done, see [GATE0_V0.3.md](GATE0_V0.3.md). Gate 1 waits for the owner (2026-12-28: not now).**

**New logo in use since 0.2.2 (2026-12-28):** menu, window icon, sidebar and a new About page; `assets/reyremote.png` is rendered from the SVG. The Wayland app ID now matches the menu entry `reyremote-preview`, so the taskbar can find the icon. Seen in the taskbar on real KDE. A running panel keeps the old picture for a known icon name, so the installer uses `reyremote-preview-2`; raise the number when the logo changes. The tray icon is still RustDesk's (needs Gate 1). 15 tests, clippy, smoke test, Codex SHIP. Installed on the owner's laptop; 0.2.1 kept.

## Baseline and scope

Base: `feature/reyremote-standalone-v0.2` at `e09109b506a4700601333d08bb1969480e485387` (0.2.1).
Work only on `feature/reyremote-native-v0.3`. Do not merge to main, publish a package, modify the stable ReyOS update, change the ISO, replace ReyConnect, or deploy a relay without owner approval. Retain the working 0.2.1 fallback and existing test history in CLAUDE_HANDOFF.md.

The owner confirmed an iPhone-to-ReyOS KDE Wayland session in 0.2.1, after installing the GStreamer PipeWire plugin. Claude reported 14 tests passing and an ID-registration fix. These are baseline results, not v0.3 results. Browser sessions, file copy, rejection/approval and the private relay remain unverified. Read the historical handoff before changes.

Target: a single ReyRemote installation with a Rust-built remote desktop engine, native ReyRemote dashboard/host/viewer identity, real ID/password/session controls, and private-network options. The current Rust/egui dashboard is already native, but the bundled unmodified RustDesk runtime still opens separate branded windows. Do not call that a native engine integration. A separate end-user RustDesk installation must not be required.

## Gate 0 — preserve baseline / design (first)

- Run the locked portable build/tests, fmt, Clippy and smoke checks on the base. Record exact commit, Rust version, OS, display server, package versions and existing behavior. Reproduce the first-ID refusal regression with an isolated profile; only present the engine-confirmed registered ID, not an unconfirmed candidate. Do not equate registration to live reachability.
- Review RustDesk upstream source at the exact pinned 1.5.5 release used by packaging/SOURCES.txt. Resolve known engine/UI boundaries and licensing/source-distribution obligations before integrating. Keep the current MPL-2.0 launcher license unchanged unless reviewed. Create a dedicated source-built, license-compliant engine fork or documented separately licensed component; preserve copyright and license notices, attribution, pinned source/submodules, build recipe and corresponding sources. Confirm distribution compliance before release. Do not simply copy AGPL engine code into the MPL project.
- Document verified upstream host, client, UI and IPC interfaces; do not assume stable RustDesk library APIs exist. Prefer a narrow typed Rust adapter to an actual supported interface, or implement the adapter in the pinned fork if necessary. Keep authentication, consent, encryption, transport and session authorization in the engine. A separate packaged helper process is acceptable for platform requirements/isolation, not a separately installed application. No second custom remote-control protocol.
- Review current ReyConnect source and packaging; identify existing paired-device model, discovery and supported interfaces. Do not invent a connection API or change its database blindly.

## Gate 1 — independent native host

1. Produce a reproducible source-built Linux x86_64 engine artifact for ReyOS; preserve 0.2.1 as a fallback and version the new build independently.
2. Bind native UI to actual engine events: starting, registration pending, registered, offline/error, request pending, connected, disconnecting. Display the real assigned ID with explicit copy/refresh. Match ID and server identity on both ends; avoid ID/profile collision with existing RustDesk and keep user profiles/credentials isolated. Never delete an existing profile.
3. Password & Security inside ReyRemote: engine-generated one-time password reveal/hide/rotate, permanent password setup/confirmation/reset with secure engine-owned storage, explicit attended/manual consent, password policy and per-session permissions. No password in argv, URLs, logs, dashboard JSON, crash reports, screenshots or insecure IPC. Mask by default. No insecure custom auth. If an engine capability is unavailable, leave the setting disabled with a real explanation; no cosmetic or fake implementation.
4. Start/stop host explicitly. Show tray/host state accurately; closing a window must clearly distinguish ending the host from keeping it available. Show visible incoming request, local approve/reject, persistent indication while sharing, stop/disconnect and scoped input/clipboard/file permissions. Default to attended access. Optional startup at login requires explicit opt-in; no silently enabled unattended service, no login-screen support claim, no bypass of Wayland portal permissions.
5. Test two owned devices on a clean ReyOS user account with no RustDesk/Flatpak. Verify no conflict if the owner still has RustDesk installed. Verify failed auth, repeat attempt/rate limiting, rejection, disconnect, password rotation, restart and profile handling; redact credentials and IDs.

## Gate 2 — native viewer and ReyOS packaging

- Connect by confirmed remote ID or authorized private address and open an actual ReyRemote session view, not just upstream GUI. Keyboard/mouse, resize, monitor selection, quality options, local consent, end session, and asynchronous transfer with explicit permissions and visible progress. File copy tests use disposable files; verify cancellation and denied access.
- Use the new `assets/reyremote.svg` (graphite + copper, monitor/phone and bidirectional connection mark) for the Linux desktop entry, taskbar, tray, window icon and about screen. The tracked SVG replaces the old menu icon; revise any hard-coded dashboard mark consistently. Build icon sizes from the canonical SVG. Do not remove upstream license notices.
- Prepare an opt-in development PKGBUILD for ReyOS. Package engine and UI together, declare real dependencies including `gst-plugin-pipewire` for Wayland and `libxdo` for X11 where required (validate against the actual build), include package uninstall behavior and source notices. No separate RustDesk install, no auto-install or service enabling by the handoff itself. Do not add to stable repos yet.
- Run real KDE Wayland and X11 tests, especially owner's NVIDIA 940MX: capture colors, green/black screen, portal and PipeWire availability, permission dialog, monitor switching, suspend/resume and reconnect. Check driver/capture/encoder combinations, software fallback when needed. Compare 0.2.1 and v0.3 CPU, RAM, GPU, FPS, latency, quality and startup under matched settings. Report measurements; no promised performance improvement just because of Rust.
- Cargo tests, fmt, Clippy, locked build, packaging smoke, clean install/upgrade and uninstall test. Native screenshots at normal/high DPI with redacted IDs. Record a live authorized iPhone session, browser and file-transfer results separately.

## Gate 3 — ReyConnect and private connectivity

Goal: preserve ReyConnect for device pairing/management and use ReyRemote for remote desktop. The owner specifically wants to use **Tailscale OR WireGuard**. Neither is mandatory for standard engine ID/relay connections; these are alternative private network paths, not replacements for the remote desktop engine or its authorization.

| Layer | Proposed responsibility |
|---|---|
| ReyConnect | Existing pairing/device list, VPN reachability/route hints, explicit Remote Desktop action |
| ReyRemote | Host/ID/password/consent, actual remote-control sessions, transfer and diagnostics |
| Tailscale | Primary private transport option for owner's CGNAT environment, optional discovery |
| WireGuard | Alternative routed private VPN when a reachable endpoint and keys are already configured |
| RustDesk-compatible infrastructure | Engine-negotiated ID/relay when needed, private or approved existing backend |
| Reyva / regular browser | Viewer entry point only once browser connectivity is validated |

- First inspect ReyConnect's real architecture; propose a documented launch contract with a device ID/validated private route and connection mode only. Use safe typed arguments/deep links with validation, allowlisting and explicit action; never hand over VPN keys, passwords, session tokens or confidential profile data. Reuse paired device metadata rather than building a second pairing database. Do not assume VPN discovery means an authorized remote host is reachable. UI should distinguish pairing, VPN reachability, host readiness and an active session.
- Let the user choose standard ID, Tailscale private path, or WireGuard private path, when supported by the actual engine. Validate the chosen transport and show direct/relay/unknown using real events. Handle offline peer, expired Tailscale login, missing VPN, bad route, address changes, denied permissions and no host. No silently switching from a private connection to a public relay: make fallback explicit.
- Keep existing VPN clients/config intact. No auto-enrollment, traffic interception, disabling firewalls, opening public ports or collecting VPN private keys. Test Tailscale on owner's authorized tailnet with ACLs, and WireGuard using an already approved private routed setup; behind CGNAT direct inbound WireGuard may need a reachable endpoint. For direct-IP mode use approved private addresses and restrict listening/firewall to intended network; retain remote authentication and consent. Prefer no public ingress.
- Optional Pi 5 ID/relay remains separate. Before any real deployment, check server/key failure is fail-closed, Docker forwarding/filtering and exposure, ARM64 support, and private routing. Owner must approve configuration/deployment. Do not publish keys, IPs or credentials.

## Gate 4 — phone and browser

- Keep existing official iPhone viewer compatibility until the native ReyRemote mobile client exists; the PC requires the ReyRemote host. The validated iPhone-to-Wayland test was with the existing compatible client. Re-test on v0.3, including network switching, phone UI input/keyboard, touch pointer, orientation and disconnect.
- Browser viewer: separate approved browser-accessible frontend (Reyva or Safari/Chrome), likely WebAssembly/web transport plus a small web UI, based on verified compatible upstream web protocol. No browser-only host access to OS. Inspect WSS/TLS, server and client capabilities, trust boundary and strict origin/auth/session setup; don't expose raw remote desktop ports or the Pi. If the browser requires a gateway, explicitly document and review it. A viewer link is not proof of browser support. Test desktop browsers and iPhone Safari with an authorized session. Browser support remains future until tested.
- First prove native Linux host and compatibility. Later evaluate a branded iOS SwiftUI viewer with a shared Rust core/FFI, Android and Windows; don't promise installable native phone apps or App Store approval now.
- ReyConnect may present one device list for Phone Link and Remote Desktop; no forced merging of separate components. Reyva may link to the authenticated browser viewer rather than embedding a second browser.

## Finish and report back

Owner: Claude for implementation and hardware validation; Codex for independent review.
Proceed one gate at a time; report failures before continuing. For each gate provide changed paths and commits, exact commands/output, real screenshots and evidence, pass/fail/not-tested matrix, outstanding security/compatibility findings, and rollback. Do not tag v0.3 release until the owner approves. No unsupported claims on live phone, web, VPN, data transfer or native authentication.

This handoff and SVG are design/implementation guidance only. The v0.3 engine, package, ReyConnect bridge, VPN modes, native iOS client and web viewer have not been implemented or tested in this commit.
