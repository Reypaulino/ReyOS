# ReyRemote v0.3 — Gate 0 report (Claude, 2026-12-28)

Baseline and design only. No engine code was written, and nothing was installed,
merged or published. Source references are to RustDesk 1.5.5,
`c8fcee54fa301850cbe22190e0c2dc38ba4f67bf`.

## Result

A ReyRemote host with its own windows is feasible, with a small separate engine
fork. The unmodified engine already ran without any RustDesk window while a test
script read the ID and status, rotated the one-time password, and rejected and
accepted real requests. The viewer (Gate 2) is a much larger job than the host.

## Baseline (0.2.1)

Program code on this branch equals `e09109b`; only the icon and notes changed.
ReyOS (Arch, Plasma 6.8.4, Wayland), Rust 1.101.0 in an Arch container, eframe
0.31.1. 14 tests, clippy, fmt, portable build and `packaging/smoke.sh` pass.
First-ID clash (`UUID_MISMATCH`) reproduced with two containers sharing a MAC
address: the dashboard waits, then shows the confirmed ID. iPhone to Wayland
desktop works (owner). Not measured yet: CPU, RAM, FPS, latency.

## What was proven live

A throwaway script in place of the connection window, two containers, X11,
RustDesk's public servers, engine started as `rustdesk --server`. The script is
not in the repo: it accepts any second caller, so it must never run on a real
computer.

| Check | Result |
|---|---|
| ID, online state and stored "key confirmed" flag | read |
| One-time password read and rotated | pass |
| Permanent password set or not | read; setting it not tested |
| Request shown with its permissions | pass |
| Reject | pass; viewer says "Closed manually by the peer" |
| Accept without password | pass; viewer shows the screen |
| RustDesk window on the host | none (a tray process does start) |

Containers have no login session. The engine then waits before it contacts the
connection window, and it clears the user name for file transfers
(`is_prelogin`), which explains the earlier "No active console user" error. The
test used a fake `loginctl`, so it says nothing about a real computer at the
login screen.

## How the engine talks to its windows

- Unix sockets `/tmp/RustDesk-<uid>/ipc` (host) and `ipc_cm` (connection window),
  mode 0600, JSON messages with a length prefix (`src/ipc.rs`, `enum Data`). This
  is internal: no stability promise, so pin the version and test every update.
- The host connects to `ipc_cm` if something listens there and otherwise starts
  `--cm` (`start_ipc`, `src/server/connection.rs`). In
  our test a socket made before the engine started was gone afterwards; the cause
  isn't pinned down (startup cleanup should only touch its own socket name).
- The connection window also writes received files. Replacing it means keeping
  `ui_cm_interface.rs`, not only answering Accept and Reject.
- The command `--password` puts the password in argv. The socket message
  `permanent-password` doesn't, and it is acknowledged.

## Why a fork is needed

1. **Own profile.** Folder, sockets and logs follow `APP_NAME`. Without a source
   change only a configuration signed with RustDesk's key can set it
   (`read_custom_client`). A shared name means a shared profile with a native
   RustDesk.
2. **The existing sockets are the wrong boundary.** Installed under `/usr` or
   `/nix/store`, the engine accepts only its own executable (or root) on the host
   socket (`authorize_unix_main_ipc_connection`), so a separate dashboard is
   refused. Elsewhere it accepts any program of the same user, including password
   changes. It also trusts whatever listens on `ipc_cm`, and `Authorize` from
   there skips a pending 2FA check.
3. **Wayland control.** With `--server` the engine uses uinput, which needs the
   root service; the portal is used only without it (`wayland_use_uinput`,
   `src/server/input_service.rs`). `libs/scrap/src/wayland/pipewire.rs` makes the
   same choice separately (`is_server_running`) and then asks for screen only, so
   both need the change. Remembering the permission isn't implemented upstream for
   the portal that allows control: expect a prompt after each restart.
4. **No third UI choice.** A build has either the Flutter or the Sciter UI
   (`src/lib.rs`), `sciter-rs` is a fixed desktop dependency, and `main.rs` calls
   `ui::start`. Calls into the UIs exist in about ten other files.
5. **Startup side effects.** On Linux `--server` checks autostart, kills trays that
   match its name and starts its own (`src/core_main.rs`).

## Proposed design

- **reyremote-engine**: separate repository, AGPL-3.0, fork of the pinned commit
  with few, separate patches: name and profile; a `headless` feature without
  Flutter or Sciter; portal screen and input for the headless host; no
  tray or autostart changes; an `InvokeUiCM` implementation that forwards events. Upstream notices stay.
- **reyremote** (this folder, MPL-2.0): stays a separate process. It talks to the
  engine over a small, versioned, documented socket protocol of our own: state,
  ID, password actions, requests, permissions. Socket in `XDG_RUNTIME_DIR`, mode
  0600, same user only; the engine starts the session with a random token passed
  over an inherited pipe, never argv or environment.
- The old sockets don't stay beside the new one. The fork handles the connection
  window inside the engine process, never connects to `ipc_cm`, and removes
  password reading and writing from the old host socket.
- Limit: another program of the same user can still read that user's files and
  memory. The token stops accidental and simple misuse, not malware.
- Authentication, consent, encryption and transport stay in the engine.
- Every decision names one pending request by a random id. The engine refuses
  late, repeated or unknown decisions, and Accept doesn't skip 2FA.
- Reject and Stop use `send_close_reason_no_retry` ("Closed manually by the peer"),
  so the other side doesn't retry. If the dashboard disappears, pending requests are refused and running sessions end.
- 0.2.1 stays as the fallback, with its own folder and profile.

Whether two processes over a documented protocol keep the MPL dashboard clear of
the AGPL is a legal question. Usual practice points that way, but it isn't
settled here. The simple safe choice is to license the dashboard AGPL-3.0 too.

Source duties for any release: publish the fork with submodules, patches, build
recipe and lock files next to the download, for as long as it is offered.

## Gate 1 order

1. Fork builds in a container with `headless`; no Flutter or Sciter linked, own
   entry point, no tray.
2. Own profile: no clash with the Flathub app or 0.2.1 on the same computer.
3. Status, ID, one-time and permanent password in ReyRemote.
4. Request window: Accept, Reject, permissions, "sharing now" sign, Stop. Tests:
   two requests at once, late decision, 2FA, dashboard killed, foreign program on
   each socket.
5. Portal input and screen on real KDE Wayland; owner's iPhone.
6. File transfer, wrong password and repeated attempts, restart.

Risk: step 1 decides the size of the work. If separating the UI proves too deep,
stop and report before going on.

## Gate 2, viewer

`InvokeUiSession` has about 60 callbacks, and ReyRemote would have to draw video,
map keys and handle files itself. Until then ReyRemote opens the engine's own
viewer, so the bundled 1.5.5 runtime stays for viewing.

## ReyOS Connect (Gate 3)

Reviewed on `origin/main` (1.0.0-23, Python and QML) and the unmerged Rust
candidate `feature/rust-connect-update`.

- Paired devices come from KDE Connect over D-Bus. Connect has no device database
  of its own, only explicit phone-to-Bluetooth links (`linked-devices.json`) and
  recent remote desktops.
- Tailscale: status, sign-in, on and off, peer list. WireGuard: lists and switches
  existing `wg-quick` and NetworkManager profiles; it has no peer or address list.
- Connect already has a Remote Desktop page (RDP and VNC through KRDC) and a card
  for the Flathub RustDesk. ReyRemote would take over that card.
- A KDE Connect device has no RustDesk ID. The link must be made by the user.

Proposed contract: Connect runs `reyremote --open-device <ID or private IPv4>
--via id|tailscale|wireguard`. ReyRemote validates it like typed input, shows it,
and waits for the user to press Connect. No keys, passwords or tokens. ReyRemote
0.2.1 doesn't have this option yet.

## Decisions for the owner

1. OK to create the separate public repository `reyremote-engine` (AGPL-3.0)?
2. Dashboard license: stay MPL-2.0 as a separate process, or move to AGPL-3.0?

## Not tested

Wayland without RustDesk's window, permanent password change, file copy, browser,
relay, the fork build itself.
