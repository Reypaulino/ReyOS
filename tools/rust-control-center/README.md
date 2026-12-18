# Control Center Rust migration — phase 1 (review gate)

Branch: `feature/rust-control-center`. Base: main at
`f4dcf2e0589d3f9f66ca6d38065f1806298a6a67`, Control Center GUI 1.0.0-153.
Preview GUI pkgrel 154; optional engine 0.1.0-1. No main merge or ISO publication.

## What's migrated

- Read-only CPU, memory, swap, swappiness, CPU governor and uptime telemetry.
  Rust reads procfs/sysfs and samples CPU over the same 200 ms window. The
  existing QThread remains responsible for page visibility, refresh pacing,
  Qt signals and shutdown; no persistent daemon or new background timer.
- Flatpak allocated disk-usage accounting, deduplicating hard links across user
  and system installations. Symlink entries are counted without following
  directory links during a normal traversal (same semantics as Python);
  missing/unreadable entries are skipped. Traversal is not an atomic snapshot
  and results can differ when files change concurrently.
- Versioned schema-1 JSON subprocess protocol; fixed executable path, no shell,
  no sudo, bounded call time, response validation and per-capability fallback.
  No new Rust dependencies, no unsafe code. The fallback is retained and
  defaults to active until a user explicitly opts into Rust.
- Intentional edge-case changes: zero CPU counter delta returns 0 instead of
  100%; reset counters cause fallback; impossible memory counters saturate
  instead of going negative. Missing governor yields N/A.

## Protected existing improvements

Unchanged QML, KDE/Wayland behavior, themes, lightweight progress bar,
gaming settings, stable/rolling updates, package cleanup protections, per-user
cleanup logs, atomic settings writes, error explanations, kernel restart
checks, malware scan and permissions/polkit/sudo policy. The native helper
measures disk use only. It cannot remove packages, Flatpaks or files.
No changes to reyos-admin or system update commands.

## Build and test on ReyOS / Arch

From a clean checkout (do not switch an in-progress Claude working tree):

```sh
git fetch origin feature/rust-control-center
git worktree add ../reyos-cc-rust origin/feature/rust-control-center
cd ../reyos-cc-rust/tools/rust-control-center
cargo fmt --check
cargo test --locked --offline
cargo clippy --locked --offline --all-targets -- -D warnings
cargo build --release --locked --offline
./target/release/reyos-control-center-engine stats
makepkg -s
```

If formatting is needed, apply cargo fmt and rerun. Install only the locally
reviewed engine package with pacman -U (give it the actual package filename).
Then from the worktree root, as the logged-in desktop user, close any existing
Control Center window and launch the checkout (installed GUI dependencies
must already be present):

```sh
cd reyos-packages/reyos-control-center-gui/files/usr/share/reyos/control-center
REYOS_RUST_CONTROL_CENTER=1 python3 main.py
```

For an A/B check, exit and launch with REYOS_RUST_CONTROL_CENTER=0. Missing,
timed-out or malformed native responses also switch that capability to Python
for the rest of the session. No configuration reset is needed. The old
installed GUI is unchanged by testing from the checkout. Do not run the GUI as
root. Building/installing GUI pkgrel 154 is optional and should be done only
after the test gate, in a disposable ReyOS test snapshot.

Integration tests (from repo root, after native build):

```sh
REYOS_TEST_ENGINE="$PWD/tools/rust-control-center/target/release/reyos-control-center-engine" \
  python3 tests/test_rust_control_center.py
python3 tests/test_cleanup_safety.py
```

## Review / release gate (Claude)

1. Compile, format, run test suite and clippy. Record actual results.
2. Compare Overview/Performance readouts with legacy backend and free -m;
   CPU/uptime samples are taken at different instants, compare within normal
   variance. Check swap off/on, no CPU governor, suspend/resume and shutdown.
3. Switch rapidly between stats pages and other tabs. Verify no native
   monitoring when stats pages are closed, no QThread shutdown warnings,
   and no graphics redraw regression. Test on the user's NVIDIA/Intel laptop.
4. On a disposable snapshot, compare cleanup output and reclaimed disk size
   before/after; validate protected system packages remain installed.
   Test native absence/failure and verify Python fallback; do not intentionally
   fill the user's primary system disk or run destructive tests on live data.
5. Test existing theme changes, stable/rolling status, update offer, gaming,
   Remote Play, security and network pages. Compare peak/idle RSS and CPU,
   page load and Flatpak calculation timings (five runs with same workload).
   A subprocess every two seconds may be slower than today's direct Python
   procfs reads. Do not claim a speedup or turn Rust on by default unless
   measurements justify it.
6. Review packaging and rollback: close the preview, relaunch normally
   (no environment flag), uninstall optional engine if wanted. No sudoers,
   permissions, existing package ABI or snapshot changes needed.

## Validation status

Locally: Python syntax valid; six adapter tests passed, one real-binary test
skipped (Rust compiler unavailable in this workspace). Four existing
cleanup safety regression tests passed using fake pacman, no real cleanup.
Both PKGBUILDs pass bash -n. A branch-scoped CI workflow is provided for
native compilation, Rust unit tests and real native/Python parity; CI status
must be checked rather than assumed successful. No native desktop tests or
performance measurements have been completed here.

## Later phase (not implemented)

Profile the remaining 214 KB Python/QML backend and migrate isolated,
measurable bottlenecks (hardware inventory, selected network/status parsers,
possibly durable user settings via compatible interfaces). Keep the existing
admin boundary and package manager transaction/audit semantics intact. Do
not replace the current working UI or privileged commands without a dedicated
security review. Coordinate gaming/Connect migrations separately.

## Additional request: Boot & Partition Recovery

The new Advanced > Boot & Recovery page (also searchable by Ubuntu, EFI,
Limine, GRUB and partition) inventories block devices and current mounts,
flags busy partitions, verifies the running system's fstab, reads available
UEFI entries, and identifies live sessions. No automatic unmount/format,
filesystem repair, partition resize, boot-order write, or EFI loader install.
The page works without the Rust helper; disk/boot orchestration remains Python.

It opens KDE Partition Manager when installed (optional dependency), so the
user can explicitly choose supported operations there. Boot from trusted live
media for root-partition work; a partition shown as unmounted in this session
is not proof resizing/checking is safe. No repair on active swap, encrypted
containers, LVM, RAID or unknown layouts without specialist review.

The optional **Refresh existing ReyOS Limine menu** action is deliberately
narrow. It invokes the existing installed reyos-limine-entries generator
through an authenticated pkexec wrapper, after confirmation and after
revalidating at root: installed ReyOS, non-snapshot block-device root, UEFI,
no pacman lock, expected /boot matching fstab, writable GPT ESP, recognized
existing Limine config, normal kernel/initramfs present. It may make ReyOS
default in Limine; Ubuntu loader files are not reinstalled. It doesn't repair
missing EFI binaries/NVRAM, missing kernel files, corrupt or missing config,
wrong root UUID, BIOS GRUB, or physical disk damage. No new sudoers rules.
The wrapper must be installed by the reviewed GUI package; do not run it from
a writable checkout. Never test mutation on a real dual-boot system first.

Existing `tools/repair-interrupted-update.sh` is a separate recovery script
for kernel files lost after interrupted updates. It mounts the selected
system and can modify pacman state and boot files; even its check mode
mounts filesystems. Do not auto-run it or treat it as a generic boot or
partition repair. Review it manually on a disposable snapshot/VM.

Test gate:
- `python3 tests/test_boot_recovery.py` (seven mock tests passed locally).
- Test the read-only recovery page against UEFI/BIOS, live USB and installed
  ext4/btrfs, Ubuntu dual boot, mounted/busy storage, missing EFI, wrong fstab,
  encrypted storage, and tool absence. Confirm accurate unknown/failure
  states and that scanning issues no mutation commands.
- Build and install the reviewed package in a disposable test VM with
  snapshot/EFI backups. Check that menu repair is unavailable in live,
  snapshot, wrong-ESP, non-ReyOS and update-in-progress sessions. Authenticate
  and refresh a known-good installed Limine menu only; compare config backup,
  other OS entries, firmware entries and both boot paths before/after.
- Verify KDE Partition Manager launch and native check/repair options in the
  VM; no arbitrary destructive operations should be triggered by Control Center.
- The offline live-USB rescue workflow must be packaged/tested separately
  before offering automated repair of a non-booting system.

Actual local validation: seven recovery unit tests passed; read-only probe in
this sandbox returned unavailable storage and refused repair. No privileged
operation, real EFI repair or QML desktop launch was performed.

CI run [50218468229](https://github.com/Reypaulino/ReyOS/actions/runs/50218468229)
passed native compilation, unit tests, Clippy, real binary/Python parity,
cleanup and recovery tests at commit 0d259f3a58bc46e4e36188ee1f75979a28db23bb.
The subsequent safeguard makes the boot menu mutation separately opt-in:
start the installed preview with REYOS_ENABLE_BOOT_REPAIR=1 only in a
backed-up test VM (and optionally REYOS_RUST_CONTROL_CENTER=1 for Rust).
Control Center also blocks its own package actions while boot repair runs.
External package actions must not run concurrently. Root preflight is still
required after pkexec authentication. The final commit must pass CI again.


### Phase 2 (0.2.0)

The opt-in engine now also provides Network (IPv4 addresses, default route,
listening TCP rows, using the same iproute2 tools) and About (OS, kernel,
architecture, hostname, CPU and GPU names). Existing QML data shape and
background workers remain unchanged. Missing tools, invalid responses or
timeouts fall back to the previous implementation until restart. The helper
does not install drivers, modify partitions, change firewall policy or run
with elevated permissions. GUI package release 156 supports it.

Claude review: compare Network/About against the existing Python backend
on bare metal, including VPN/virtual interfaces and multiple GPUs. Run
the preview workflow, then test launch with and without
REYOS_RUST_CONTROL_CENTER=1. Do not merge or ship until validated.
