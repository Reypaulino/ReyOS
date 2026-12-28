# ReyRemote — 0.1.1 developer preview

A separate native Rust desktop launcher for ReyOS and other Linux desktops.
The first milestone improves the device-management and connection experience
without replacing RustDesk's remote desktop engine. RustDesk runs in its own
window; its authentication, remote permission prompts, codecs, encryption,
file-transfer and session lifetime are unchanged.

## Build and run on ReyOS or Ubuntu

Prerequisites: current stable Rust/Cargo (validated with 1.101.0), a native
X11 or Wayland graphical session with OpenGL runtime libraries, RustDesk
installed (a `rustdesk` program on PATH, or the Flathub app
`com.rustdesk.RustDesk` in the normal user or system location), and optionally
the Tailscale CLI. Install RustDesk separately from its official sources;
this repository does not redistribute it. On a build machine, use the
distribution's C compiler/build essentials and X11/Wayland/OpenGL development
packages if required by Cargo's platform dependencies.

From this directory:

```sh
cargo test --locked
cargo clippy --locked --all-targets -- -D warnings
cargo run --locked
```

For an opt-in desktop menu installation (also requires Python 3, installs
only under your user home):

```sh
bash install-local.sh
```

Run the installed executable with `~/.local/bin/reyremote` if the desktop
menu hasn't refreshed. To uninstall, remove the launcher executable, its
desktop entry and icon under your user-local data directory. Saved devices
remain until you intentionally remove the config file.

## What works in v0.1.1

- Devices, favorites, groups, search, add/remove, persistent recent request
  indicator, direct connection and file-transfer shortcuts.
- Receive remote support: the dashboard reads the existing local RustDesk ID
  via the native or Flatpak CLI, displays it, and offers Copy ID and Refresh.
  The Security screen explains temporary/permanent passwords and approvals.
  Open RustDesk for actual password setup and permission changes.
  An ID is not proof that the host is reachable, and no separate ID service
  or credentials are created or stored by ReyRemote.
- Quick connect using a RustDesk ID or private IPv4 address. This preview
  accepts IDs of 6–32 ASCII alphanumerics, hyphen and underscore, containing
  at least one digit, beginning with an alphanumeric. No URLs, custom
  server syntax, passwords, IPv6 or arbitrary ports.
- Read-only peer discovery from `tailscale status --json` using the local
  logged-in Tailscale CLI. No credentials are read from or written to
  RustDesk/Tailscale. Offline and stale statuses are explicitly labeled.
- Local checks for desktop session, RustDesk/Tailscale executable presence,
  PipeWire socket, session D-Bus and GPU vendor.
- Session launch uses separate process arguments: `rustdesk --connect TARGET`
  or `rustdesk --file-transfer TARGET`, or the same after
  `flatpak run com.rustdesk.RustDesk`. No shell, password parameters, sudo,
  scheduled reconnects, background services or network scanning. Invoked
  RustDesk process status is not the actual session status.
- JSON storage at `${XDG_CONFIG_HOME:-$HOME/.config}/reyremote/devices.json`.
  File created with owner-only permissions on Linux. No secrets, screenshots,
  recordings, or file contents stored. Invalid config is preserved rather than
  silently overwritten. Changes are made under a lock (`devices.lock`), so two
  open windows keep each other's changes.

## Direct IP with Tailscale

On a remote computer you own or have permission to administer, install
RustDesk and sign in to your authorized Tailscale network. In RustDesk's
Security settings, enable direct IP access only if desired; keep the
remote approval/authentication policy in place. The default RustDesk
direct access port is TCP 21118. Restrict access using tailnet access rules
and the remote host firewall to the trusted tailnet interface/authorized
peers. Do not open this port on your public router or use Tailscale Funnel.
Prefer Tailscale to untrusted LAN networks. Review RustDesk authentication
and transport security independently before production use.

In ReyRemote, open Tailscale network and press Refresh devices. Choose an
authorized, online peer and select Connect. A Tailscale online indicator
does not guarantee the peer has RustDesk or that the host's firewall allows
the session. If it does not work, inspect the host configuration, or use
its authorized RustDesk ID. Direct IP is not a promise of direct physical
routing: Tailscale can relay if its own peer-to-peer path is unavailable.
ReyRemote makes no network policy adjustments.

If direct IP is not required, leave it disabled and use the normal ID
connection. Native password prompts and permission handling are RustDesk's
responsibility.

## Compatibility and license

This is an original MPL-2.0 launcher within the ReyOS repository, with
RustDesk as an independently installed executable. No RustDesk source code
is copied into this project. RustDesk itself is AGPL-3.0; preserve its
license and comply with source obligations if a future version forks or
distributes RustDesk. Dependency licenses must be audited before a release.

Official sources checked:
- RustDesk CLI dispatch: https://github.com/rustdesk/rustdesk/blob/8cf22665d2fa4023bfb2f04767f30cfae449d244/src/core_main.rs
- Direct IP configuration: https://rustdesk.com/docs/en/self-host/client-configuration/advanced-settings/
- Tailscale peer status struct: https://github.com/tailscale/tailscale/blob/main/ipn/ipnstate/ipnstate.go
- RustDesk license: https://github.com/rustdesk/rustdesk/blob/master/LICENCE

## Known limitations

Flatpak apps in a custom installation location (`installations.d`) are not found.
Native X11/Wayland window presentation and live remote sessions require
testing on actual graphics hardware. The launcher does not repair
black/green screens, force a capture backend, configure codecs, report
connection latency, embed the remote viewport, provide host hosting,
deploy a relay on Raspberry Pi, or implement mobile clients. These are
subsequent milestones, not shipped features.
