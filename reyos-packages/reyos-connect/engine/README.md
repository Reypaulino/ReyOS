# Connect 0.3 native engine — update-only candidate

Branch feature/rust-connect-update, based on main 519e6378 and imports
reviewed feature/rust-connect 0.2 (fda648ba). This is a partial migration of
status/diagnostic logic, not a replacement of KDE Connect's wire protocol,
Qt D-Bus watcher, pairing, file/clipboard transfer, remote input, BlueZ trust,
VPN authentication, Syncthing setup or the existing Kirigami UI.

The existing package name stays reyos-connect, pkgver 1.0.0, pkgrel 23.
Its architecture becomes x86_64 because it ships the native binary in
/usr/bin/reyos-connect-engine. A normal full package update brings both
together; the previously standalone developer engine is replaced/conflicted
to avoid file collision. No ISO build, OS version bump, new service, new
privilege, new pairing, or installation/reset of phone apps is needed.
The native bridge stays opt-in for testing. REYOS_RUST_CONNECT=1 enables it
in a normal user session; REYOS_CONNECT_LEGACY=1 always wins. Tailscale and
WireGuard results must equal the legacy status until parity approval.
BlueZ remains shadow-only; Syncthing folder summaries use one bounded batch.
The existing UI remains authoritative. See docs/HANDOFF-RUST-CONNECT-UPDATE.md.

Changes: exact TailscaleIPs spelling + preserved input peer order; remove
invalid ? operators from the earlier Rust CLI's infallible summaries;
protocol 2 for the ordered peer-array input and batch sync. Bounded 4 MiB
input/output and four-second exchange, no stderr or credential logging.
Explicit link writes are locked, private, atomic and refuse corrupt files.
WireGuard profile unreadability and escaped nmcli names are retained.
Syncthing's local API uses no proxy or redirects; the API key stays in Python.
Missing sync data stays unknown in native summaries.

CI runs cargo tests, release compilation, adapter/native tests and lint.
This workspace lacked cargo and makepkg. No reviewed Cargo.lock is available
yet; CI can generate a candidate lock artifact, but its promotion gate and
PKGBUILD deliberately refuse a missing tracked lock. Claude must review the
dependency graph/licenses, commit lock and rustfmt changes, and rerun checks.
Do not publish packages with a generated unreviewed lock.
