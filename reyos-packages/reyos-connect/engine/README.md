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
Run 50542251386 compiled, passed 9 Rust tests and all 12 Python/native
adapter tests; one Clippy finding was fixed. The candidate Cargo.lock from
that run was downloaded and its artifact SHA-256 verified; all 90 external
entries are checksummed crates.io registry packages. Run 50542529986 passed
compilation, 12 adapter tests and Clippy; its final formatting gate failed,
so the verified formatted output was committed. The final pinned/format-check
workflow was started at 82fa108bd83147a63772f99932a1d239d7e552d0. Claude:
review dependency licenses/advisories, validate final CI, then makepkg and
test on ReyOS. The workspace lacked local cargo and makepkg; no Arch package
or real device test has been performed here.
