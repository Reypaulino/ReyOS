# Claude handoff: Rust Connect + update-only migration
December 19, 2026 — owner direction: keep current ReyOS release, no new ISO
until ReyOS v2. Existing installations should receive approved migrations
through Control Center > Updates > Update Everything.

Branch feature/rust-connect-update is a candidate from main 519e6378 with
Connect feature fda648ba carried forward. Previous branches are untouched.
No signed package repository, default backend, ISO profile, or main changed.

## Work completed in this candidate

- Package reyos-connect 1.0.0-23 builds and includes the engine instead of
  requiring an extra user installation. Source is in engine/src, separate
  from makepkg's scratch src directory. Keep existing desktop ID/settings.
- Fixed prior CLI invalid Result operators, Tailscale IPv4/IPv6 serde field
  spelling and ordered peers; shadow parity protects VPN status. Four-second,
  4 MiB capped bridge; no new background listener. Batch sync summary uses
  actual optional values instead of interpreting missing as 0.
- Preserve explicit linked devices with atomic mode-0600 writes and a
  nonblocking lock around read/update/write; corrupt files are not replaced.
  Existing KDE Connect certificates/configuration stay untouched.
- Keep existing firewall install hook/marker; no new firewall rules, pairing
  reset or privileged behavior. Syncthing API no redirects/proxy.
- Local: 10 Python tests passed, 2 native tests skipped (no Rust binary);
  compileall of changed Python and bash -n PKGBUILD passed. Not built or
  installed in this workspace. No actual phone, D-Bus, QML or pacman test.
- GitHub CI run [50542251386](https://github.com/Reypaulino/ReyOS/actions/runs/50542251386):
  Rust build + 9 unit tests and all 12 adapter/native tests passed; one Clippy
  warning was fixed. Run [50542529986](https://github.com/Reypaulino/ReyOS/actions/runs/50542529986):
  build/tests/Clippy passed, final formatting gate failed because formatting
  had not yet been committed. Both artifacts were retrieved with verified
  SHA-256; Cargo.lock and rustfmt output are now committed. Lock has 91 entries
  including root, all external sources crates.io and checksummed. Final CI
  uses locked deps and fmt --check at 82fa108bd83147a63772f99932a1d239d7e552d0.
  Check [final run](https://github.com/Reypaulino/ReyOS/actions/runs/50542658586)
  and any newer head. License/advisory review, Arch package and physical
  device tests remain.

## Test in order
1. Fetch branch, inspect current main and reconcile any newer Connect package
   release; review committed Cargo.lock and format (do not regenerate it
   casually). Check dependency licenses/advisories and exact final head.
   Run cargo test --locked, cargo clippy --locked --all-targets -- -D warnings,
   cargo build --release --locked from engine/. Verify zbus feature/API
   compatibility and actual session/system D-Bus methods. Run Python tests
   with REYOS_TEST_CONNECT_ENGINE pointing to the compiled binary.
2. Build with makepkg -s as an unprivileged user on supported ReyOS snapshot,
   inspect package contains existing GUI and /usr/bin/reyos-connect-engine.
   Validate -C clean build; no source deleted. In disposable VM test upgrade
   from any-arch 1.0.0-22 to x86_64 1.0.0-23, and from an installation with
   the old developer engine, then rollback to prior package. Preserve
   user KDE Connect trust, VPN preferences, linked devices and service state.
3. Run ordinary user GUI with REYOS_RUST_CONNECT=1, then legacy override.
   Verify retained iPhone pairing, clipboard, file/share both directions,
   Android, Wi-Fi toggle, daemon restart, suspend, Tailscale expired/login
   (auth URL only in original flow), WireGuard profile names and permission,
   BlueZ and remote desktop, Syncthing unknown/offline/paused/errors. Confirm
   no extra helper or worker leak, no QML stall, no extra credentials/logs.
   Check D-Bus and real GUI on Wayland. Record exact package/CI test results.
4. Once parity and hardware acceptance pass, revise candidate for normal
   default Rust status with legacy escape switch (do not enable today).
   Native event integration and transfer progress are still pending actual
   daemon APIs; keep original trusted Qt paths and existing supported
   functionality. Do not represent this as a complete Rust rewrite.

## Update-only rollout for all projects (no ISO rebuild)
Existing README main establishes update-only policy. reyos-channel runs full
protected updates against the selected snapshot and existing Control Center
combines system/ReyOS packages and Flatpak updates. No parallel updater,
partial pacman upgrades or changes to signature verification. Keep rollback
snapshots and LTS. ISO 2026.12.18 stays the public install media until v2.

Important: pacman full update upgrades installed packages and required
dependencies; it will not automatically install unrelated new packages or
optional dependencies. Do not assume a merge alone delivers a helper.
For optional/native engines already in main (Control Center, Package Manager,
System Services, Recovery), make a separately reviewed package-promotion
candidate and test against the actual signed repo. Bundle safe helpers or
declare required dependencies only once tested and explicitly approved. Keep
Recovery optional and read-only by default because it must not silently
prepare EFI artifacts or operate on the owner's partitions.

Package rollout manifest/checklist:
- Connect: same reyos-connect name, new release, bundled helper.
- Preload: same package; finish previous laptop acceptance, upgrade/service
  lifecycle and rollback. Do not turn on a disabled service.
- Box/File Explorer, Terminal: new preview names are not installed
  automatically. Package-release candidate must use tested migration
  dependencies from the existing appropriate ReyOS package only after
  desktop/Wayland and file integrity parity. Keep Dolphin/Konsole in place
  until explicitly approved. No forced MIME or shortcut overwrite.
- Capture: preserve reyos-screenshot and existing shortcuts, add tested
  native binary/provider to existing package or tested dependency.
- Gaming: integrate shadow helper into existing Control Center package
  release or tested dependency; do not change existing game launch paths.
- Reyva: existing app is Flatpak; test same ID/runtime release through
  supported remote. Host pacman upgrade cannot update sandbox code alone.
  Actual Flatpak build is needed, not ISO build. Reproduce KDE Wallet prompt
  without disabling it; investigate memory via RSS/PSS before claiming fix.
- Installer: package updates may fix the installed package, not an already
  downloaded ISO. Existing users should not have to reinstall. Current
  install media stays frozen. EAC v2 remains read-only readiness only.
- NVIDIA 940MX: test 580xx driver on current snapshot and hybrid offload;
  no guessed upgrade, no repo mixing, no forced driver replacement.

After each branch is tested, prepare separate integration candidate, reconcile
pkgrel against current stable, build only changed packages, verify package
contents and dependencies, sign using established release process, and
publish only on owner approval. Stage a signed test repo with all affected
packages and metadata; test Update Everything starting from ISO 2026.12.18
(and earlier supported install), verify native binaries installed and active
as intended, all versions new, Flatpak errors surfaced, rollback preserved.
A fresh ISO is not a requirement; building updated package/Flatpak artifacts
is still necessary. For v2 only: rebuild ISO after the approved migration set
passes clean install and upgrade tests. No v2 version or release date assumed.

Return to Rey: branch SHA, builds, CI, VM and laptop results, pending failures,
rollback, package versions and approval request. One project at a time;
next after Connect: File Explorer, then Reyva, recovery and EAC evaluation.
