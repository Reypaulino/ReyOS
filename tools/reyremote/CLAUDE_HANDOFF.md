# Active handoff: ReyRemote v0.3

**Claude: start with [CLAUDE_HANDOFF_V0.3.md](CLAUDE_HANDOFF_V0.3.md)** for the native Rust engine, new logo, ReyConnect, Tailscale/WireGuard, phone and browser scope. The notes below record the working 0.2.1 baseline; do not interpret them as v0.3 completion.

---

# ReyRemote v0.2.0 • portable Linux preview

Current branch `feature/reyremote-standalone-v0.2` builds on Claude's fixes and the v0.1.1 dashboard. Earlier notes below are historical. The owner now uses ReyOS. Prioritize that system. The optional Pi backend is separate.

## What is in this build

- A portable x86-64 archive contains a Rust dashboard plus the unmodified RustDesk 1.5.5 runtime. It requires no separate RustDesk or Flatpak install. The Linux runtime was extracted from the official SHA-256 pinned package. No maintainer or service scripts run. The portable feature disables fallback to system clients. The dashboard, included host and viewer remain separate processes. This is not a branded engine fork.
- Open host window launches the included host. ID lookup retries for around 30 seconds while registration completes. A displayed ID does not establish online status. The host owns authentication, consent, one-time password, permanent password setup, transfer and actual screen sharing. The host may share a native RustDesk profile. Do not interfere with an existing support session. Quitting the dashboard does not close the host.
- Phone & browser links to the iOS viewer and official web client. Neither link embeds an ID, credential or session data. Browser access means using an external browser as a viewer. The PC still needs the host. No iOS app, embedded browser or self-hosted web server is included.
- Optional private Pi relay under relay/ uses a pinned multi-architecture image and Tailscale-specific port bindings. It has not been deployed. It does not provide secure WebSockets. The public web viewer will need separate WSS configuration for a private server.

## Validation for v0.2.0

13 automated tests passed, plus Clippy with warnings denied and an optimized build. The downloaded engine matched the upstream release SHA-256. The extracted package and the temporary local installation both returned RustDesk 1.5.5 from the included engine with an empty PATH. Missing runtime rejection passed. The Compose template parsed successfully and the shell helper's control flow was checked with mock commands. The Pi, live phone, web and KDE sessions remain untested. No owner desktop or credentials were accessed.
Archive SHA-256: 37296f1b1b99342ee23d26e8ba345764da255fefda54485063a1afb6a8d8f6cd

## Acceptance checks on ReyOS

1. Extract the archive on a clean ReyOS x86-64 desktop without RustDesk or Flatpak. Run `./reyremote --check-bundle`, then `./reyremote`. Verify dependencies and ensure no changes to system services. Test menu installation in a clean user account.
2. In a logged-in KDE Wayland session open the host and compare the registered ID on both windows. Confirm the screen selection dialog. From the owner's iPhone and a trusted desktop browser request an attended session separately. Test rejection and disconnect as well as acceptance. Redact all IDs, passwords, personal data and addresses from evidence.
3. In an isolated test profile verify one-time password rotation, the host's Security controls and manual approvals. Never pass passwords through command arguments. Confirm file transfer using a disposable file. Verify ending the session and explicitly quitting the host. Do not assume unattended login, post-reboot access, or a fix for the NVIDIA display issue.
4. Test the optional private relay only if needed in the owner's tailnet with access rules in place. Validate actual Docker Compose and ARM64, turn off the test service afterward, and keep private keys out of Git.
5. The next UI milestone is a single integrated password and session interface. Use the supported upstream UI bridge in a source-built, license-compliant engine fork if pursuing it. Keep the official credential and authorization checks. No change to main, system packages, or ISO in this preview.

## v0.2.0 results (Claude, 2026-12-28, ReyOS laptop)

Task: ReyRemote 0.2 acceptance. Owner: Claude. Reviewer: Codex. Status:
**passed: the owner connected from the iPhone to the Wayland desktop
(2026-12-28).** 0.2.1 installed for the owner's user on the laptop 2026-12-28. Not merged, published or deployed.

Passed: 13 tests, clippy, fmt, portable build from the pinned package,
packaging/smoke.sh. No missing linked libraries on ReyOS. Live, two clean
containers (X11, no RustDesk or Flatpak installed): dashboard and host show the
same ID; Quick connect, password prompt, remote screen; the one-time password
changed after use; the host stays open when the dashboard closes.

**Blocker on ReyOS Wayland:** the bundled engine captures with GStreamer's
`pipewiresrc`, and ReyOS doesn't ship `gst-plugin-pipewire` (checked on the
laptop). The Flathub app has its own copy, so it isn't affected. Diagnostics now
shows this. `libxdo` is also absent (X11 input). Needs the owner's OK to install,
then a real Wayland test; a ReyOS package would depend on both.

2026-12-28: the owner installed the plugin on the laptop; `pipewiresrc` loads.
Owner's decision: the ReyOS package must depend on `gst-plugin-pipewire`, so
users never install it by hand.

**0.2.1, first-ID bug fixed:** RustDesk derives its first ID from the machine, so
beside an existing RustDesk both start with the same ID; the server refuses the
second (`UUID_MISMATCH`) and the host picks a new one. The dashboard showed the
refused ID. Now an ID is shown only once RustDesk's settings say
`key_confirmed = true` (only that line is used), and it is read again for the
whole 32 s after the host is opened. Reproduced with two containers sharing a
MAC address: "Waiting for host", then the same ID as the host window. 14 tests,
Codex SHIP.

Next: ReyOS package (depends on `gst-plugin-pipewire`; `libxdo` for X11), start
at login, file copy test, one host instead of two on a computer with the
Flathub app.

Fixed after Codex's review: folder names with `:`, `;` or `$` are refused
(library path); a tracking error no longer ends the host; an ID read before the
host started is dropped; relay `stop` works without Tailscale.

Open, before the relay is ever started: check that a wrong key is really
refused (an empty key after a storage failure turns the check off), and firewall
the ports for Docker (binding to the Tailscale address alone isn't enough).
Open, before the archive is shared: host the complete RustDesk source
ourselves or confirm it stays available (AGPL section 6).

Not tested: web viewer, file copy, approval/rejection, relay.

# Claude handoff — ReyRemote v0.1 (2026-12-27)

## Scope and boundaries

Standalone Linux developer preview at `tools/reyremote`.
Keep on `feature/reyremote-v0.1`. Do not merge, add to stable ReyOS packages,
alter the ISO, deploy a new RustDesk host, or release until Reynaldo approves.
Existing ReyOS Connect, KDE preferences and RustDesk configuration remain
untouched. The user owns a Tailscale-connected ReyOS/Ubuntu environment,
Raspberry Pi 5 and an NVIDIA 940MX laptop; prioritize those machines.

### Source map

- `src/lib.rs`: validated target model, local atomic JSON storage,
  peer discovery with bounded subprocess, launch arguments and diagnostics.
- `src/main.rs`: native egui/eframe dashboard and four views; real actions,
  no demo devices by default.
- `tests/core.rs`: six core tests including exact argv against a fake
  RustDesk executable. A UI smoke test in main.rs renders/tessellates all
  four views at two viewport sizes without a display.
- `Cargo.lock`: locked Rust dependencies.
- `install-local.sh`: developer opt-in user-local installation only.
- `assets/`: desktop entry and icon.

### Verification by ChatGPT

- Rust stable 1.101.0: `cargo check --locked`, `cargo build --locked`,
  `cargo test --locked` (7 tests passed), and
  `cargo clippy --locked --all-targets -- -D warnings` passed.
- Headless egui UI construction and tessellation: passed.
- `cargo build --release --locked`: passed (stripped x86_64 ELF; 7.6 MiB; GLIBC_2.39 minimum).
- `bash -n install-local.sh` and installation into isolated temporary HOME/XDG_DATA_HOME: passed; installed executable matched the built binary.
- Actual Xorg display unavailable in the build sandbox, so no claimed
  native screenshot or visual QA on desktop hardware.
- No RustDesk/Tailscale service or authorized remote host was available
  to prove a live remote session. Mocked CLI verifies exact arguments,
  not remote accessibility or security. No claims of improved framerate.

## Gate 1 results (Claude, 2026-12-27, ReyOS laptop)

Task: ReyRemote Gate 1. Owner: Claude. Reviewer: Codex. Status: **partly done**,
live session by ID passed. Not merged or packaged; installed for the owner's user on the laptop 2026-12-27.

Environment: ReyOS (Arch, Plasma 6.8.4 Wayland), Rust 1.101.0 in an Arch
container, eframe 0.31.1, RustDesk 1.5.5 (Flathub, user installation).

Fixed:
- RustDesk from Flathub was never found (only a `rustdesk` program on PATH was).
  ReyOS Connect and Welcome install the Flathub app. Now
  `flatpak run com.rustdesk.RustDesk --connect|--file-transfer TARGET`.
- Long names ran under the card buttons; now shortened, full text on hover.
- Logo and status dots showed as empty squares (not in the built-in fonts).
- Two open windows could undo each other's saved devices: changes now reload the
  file under a lock (gives up after 1 s).
- The Tailscale list stayed "fresh" forever; it is stale after 60 s.
- A failed save was hidden by the "request opened" message.
- The installer failed when Cargo's build folder was configured elsewhere.

Passed: 10 tests, clippy, fmt, release build. On a virtual X11 display at
1030x700: Connect (exact arguments, fake `flatpak`), favorite, Add and Remove
dialogs open, corrupt file kept unchanged, RustDesk missing, Tailscale signed
out. Layout also at 850x540 and at 2x scale. Installer into a temporary HOME.
On the real Wayland desktop: starts, no listening port.

Live session (owner: this laptop only), two isolated containers on X11, both
with the official RustDesk 1.5.5 package, through RustDesk's public servers:
- Connect by ID with RustDesk already running: RustDesk asked for the password,
  then showed the target's screen (correct colors, X11, software encoding).
- Files: separate request with its own password prompt; password accepted. Then
  the target refused with "No active console user logged on" because a container
  has no login session. No file was copied.
The owner's own RustDesk was not used: it had a live incoming session.

Not tested: a completed file transfer, a session started through the Flathub
app (only its arguments), direct IP, saving from the Add dialog,
confirming Remove, clicks on the Wayland desktop, Ubuntu, X11 on real hardware.

Next: the owner clicks Connect and Files once with the Flathub app on the real
desktop; then Gate 2.

## Gate 1 — on Ubuntu developer machine

1. From a checked-out branch, run locked Cargo tests/clippy/build; report
   OS, Rust, eframe and RustDesk versions.
2. Start the native UI and capture 1030x700 and 850x540.
   Check layout with very long host names, error messages, and high DPI.
3. Test Add, Favorite, Remove (confirm), persistence across relaunch,
   missing RustDesk, disconnected/expired Tailscale, and corrupt config.
4. Use two personally authorized machines and verify ID and file-transfer
   requests trigger RustDesk's usual permission/authentication behavior.
   On trusted tailnet only, enable direct IP access on target manually,
   restrict the TCP 21118 firewall/ACL to authorized sources, and verify
   requested connection. Disable after tests if no longer needed.
5. Check no credentials are stored/passed by ReyRemote, no unexpected
   network requests, no service creation, and no ports are opened.
6. Verify user-local installer with a temporary HOME/XDG_DATA_HOME and
   then on developer machine. Do not add stable packages.

## Gate 2 — Wayland/black or green screen triage

Run on ReyOS KDE Plasma Wayland and X11 if available; Ubuntu as comparative
baseline. Use the 940MX and, if available, Intel/AMD systems. Test a valid
authorized session, monitor switching, resize, lock/unlock and suspend/resume.
Record RustDesk capture backend, codec settings, GPU driver version,
session type, portal/PipeWire status, frames, CPU and GPU use, and latency.
Compare hardware codec on/off in actual RustDesk settings. Capture only
non-sensitive logs and redact IDs, device addresses, and tokens.
Do not make display-server, driver, firewall, or systemd changes without
explicit authorization. Report reproducible errors and isolate upstream
RustDesk bugs before proposing a targeted patch.

## Gate 3 — next implementation

- Add connection profiles, explicit manual endpoint edit, accessibility,
  route diagnostics, secure opt-in retry and accurate real session status
  only with a confirmed upstream event API.
- Decide whether a fork is necessary after the benchmark. If yes, implement
  in a dedicated fork respecting RustDesk AGPL source obligations; do not
  copy RustDesk source into this MPL launcher without license review.
- Investigate integration into existing ReyOS Connect only after tests;
  share one launch API rather than duplicating unattended credentials.
- Evaluate Pi 5 relay deployment using the upstream RustDesk server on a
  private Tailscale network if needed; no public exposure or automatic
  deployment. Keep relay separate from other services.
- Consider Windows and mobile clients after desktop validation.

Report changed files, pass/fail evidence, remaining bugs and next action.
Do not proceed into a stable update or new ISO automatically.

## v0.1.1 follow-up — receive access and password setup

User clarified that the app should show its own ID like RustDesk, include
password settings, and asked whether RustDesk needs to be separately
installed. The currently implemented launcher **still requires RustDesk**.
Do not present it as a standalone remote-access app.

- Dashboard reads the existing RustDesk local ID on startup and refresh via
  `rustdesk --get-id` or `flatpak run com.rustdesk.RustDesk --get-id`.
  Copy ID uses the clipboard only on explicit request. The ID is not
  persisted or evidence of host reachability. No new ID service is created.
- Security screen explains temporary/permanent passwords and approvals.
  Actual settings and password entry remain in RustDesk's own window,
  opened by the explicit Open RustDesk button. Do not expose any password
  through argv, logs, files, or insecure IPC. No authentication change
  is performed by ReyRemote.
- Verified: 11 automated tests (including native/Flatpak mock ID commands,
  malformed replies, and all five views rendered headlessly), Clippy with
  warnings denied, and debug build. Headless UI preview used sample IDs.
  Real Flatpak ID retrieval and actual incoming connection/password setting
  still require testing on the ReyOS laptop. Existing Claude fixes retained.

### Next scope if owner confirms standalone requirements

Design the standalone ReyRemote application as its own installable package,
with the RustDesk engine built/bundled under the applicable AGPL-3.0 terms,
not a user-installed graphical client prerequisite. Keep an independently
licensed fork with upstream source and corresponding-source/build
compliance. Review the official host/client APIs and licensing before
incorporating them. Provide a persistent unique device ID, actual in-app
temporary/permanent password controls via secure in-process APIs, host
lifecycle and incoming consent, session UI, and safe startup defaults.
An own ID/relay service may be deployed separately on the private Pi 5
tailnet after user approval; no service or network policy changes yet.
Validate with a clean ReyOS machine where RustDesk is not installed. Keep
this launcher preview separate, no stable merge or ISO change.
