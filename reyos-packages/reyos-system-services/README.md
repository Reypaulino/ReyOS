# ReyOS System Services — Rust preview (0.1.0)

Phase 2 of the background-services migration, based on
`main` at `f4dcf2e0589d3f9f66ca6d38065f1806298a6a67`. Separate branch
`feature/rust-system-services`; no signed repository, ISO or preload changes.
The package contains one dependency-free native executable. It is optional:
installing it alongside the updated wrappers enables the native paths;
without it, the original implementation runs. No always-running daemon,
additional elevated permission, or systemd unit is introduced.

## Migrated behavior

- **GPU detection** (`gpu --json|--packages|--lib32-vulkan`): preserves the
  Python detector's PCI ID and class policy, ordered JSON records and exact
  package recommendations. The public path used by Calamares/Steam remains
  `/usr/share/reyos/bin/reyos-gpu-detect`. Base pkgrel 12 installs a small
  Python dispatcher (still valid for `python3 reyos-gpu-detect` callers) and keeps the unchanged Python program as `reyos-gpu-detect-python`.
  Installing the optional native package selects Rust automatically. Missing
  binary or failed native execution uses Python. The 940MX/hybrid policy
  remains unchanged: the installer does NOT automatically install proprietary
  NVIDIA drivers on hybrid laptops; the existing Drivers page handles that
  choice. This is parity, not a validated universal PCI support database.
- **Login update notifier** (`update-message`): preserves the three-day
  `~/.last_pkg_update` threshold and notification action. Native counts use
  read-only `pacman -Qu` and `flatpak remote-ls --cached --updates --columns=ref`,
  bounded to 10 seconds each with a 2-second kill grace. Flatpak prefers
  existing metadata but may access its remote if needed; counts can be stale.
  Errors report unavailable checks rather than falsely claiming zero updates.
  The updated System Tools pkgrel 31 delegates to Rust, leaving notification
  presentation in the shell script. Removed the unconditional `pkill` on
  opening Updates, which could interrupt an active Control Center update.
  A second Control Center window can open, but the original process is left
  alone. Legacy fallback retains the old counting behavior.
- **New memory diagnostics**: read-only `memory` emits a versioned JSON
  snapshot of system used/available memory, cache, buffers, reclaimable
  memory, shared memory, swap, and the ten largest readable processes by
  RSS (PID, comm, process start ticks, RSS, optional PSS). No command lines,
  passwords, network transmission or persistent data collection. PSS needs
  permission to read smaps_rollup and may be null. RSS includes shared pages;
  don't add up all process RSS. A higher page cache alone isn't a leak.

- **Package update history** (`update-history`, `update-history --text`):
  read-only recent ALPM package changes from /var/log/pacman.log, max 100
  from its last 1 MiB, newest first. Displays action and prior/new versions;
  does not replay commands or infer whole transaction success. Missing logs
  are explicitly unavailable. No Flatpak/rotated-log history yet.

## Build, test and enable on a test ReyOS installation

Build the package with `makepkg` as an unprivileged user in Arch/ReyOS,
from each of the three directories `reyos-system-services`, `reyos-base`
and `reyos-control-center`. Install the generated packages together into
a disposable VM/snapshot or test account before testing real hardware.
Do not publish or promote those packages automatically. CI checks compilation,
Clippy, parity fixtures, dispatch, shell syntax and a live read-only Linux
memory sample; it does not install the packages or exercise desktop notifications.

```sh
cargo test --manifest-path reyos-packages/reyos-system-services/Cargo.toml --locked --offline
cargo build --manifest-path reyos-packages/reyos-system-services/Cargo.toml --release --locked --offline
REYOS_TEST_SYSTEM_SERVICES="$PWD/reyos-packages/reyos-system-services/target/release/reyos-system-services" python3 tests/test_rust_system_services.py
```

After installation:
```sh
reyos-system-services --version
/usr/share/reyos/bin/reyos-gpu-detect --json
REYOS_SYSTEM_SERVICES_LEGACY=1 /usr/share/reyos/bin/reyos-gpu-detect --json
reyos-system-services update-message
reyos-system-services memory
```

For the suspected memory problem: collect 120 snapshots at one-minute
intervals (about two hours), in a private local file, while reproducing the
normal workload; stop at any time with Ctrl+C. Do not use sudo:
```sh
umask 077
reyos-system-services memory-watch 120 60 --pss > "$HOME/reyos-memory-test.jsonl"
```
The monitor sleeps between samples and writes only to stdout. Compare the
same PID/startTicks across samples, PSS if accessible, MemAvailable and swap
alongside workload/reboot changes. Redact process names before sharing logs
if necessary. This does not itself identify or fix a memory leak.

## Claude review gate

1. Compare the original and native GPU outputs on the Intel/NVIDIA 940MX
   laptop, modern NVIDIA-only, AMD, Intel-only, and no-GPU VM. Confirm
   Calamares and Steam consume identical values; verify driver installation
   only through existing explicit approval/update path. No automatic driver
   replacement or sudo rules are added.
2. Test login with a fresh, aged, missing and recently updated stamp;
   offline and failed metadata checks; real desktop notification, including
   while Control Center is already open. Verify no duplicate notifier.
3. Build/install/upgrade/remove the three Arch packages on a VM. Confirm
   rollback works (set REYOS_SYSTEM_SERVICES_LEGACY=1 or remove only the optional
   package). Existing Python/notification paths still work without Rust.
4. Compare cold GPU query time, peak RSS, login notifier time and long-run
   memory trends on the same hardware; do not claim a speedup without
   measurements. Check the prior KDE Wallet report separately.
5. Only merge/publish once the owner approves the real-device tests.
Package management, cache trimming, root snapshot maintenance, updater
transactions and system installer internals remain existing code.

## System Health candidate — 2026-12-20

See [Claude handoff](../../docs/HANDOFF-SYSTEM-HEALTH-NVIDIA-2026-12-20.md).
New on-demand `health` and `gpu-inventory` commands provide read-only root,
boot, package, memory and driver evidence. Unlike the existing installer policy
command, strict PCI inventory fails on incomplete detection rather than
returning an empty GPU list. System Health uses a versioned report, with
per-check unknown/review states, not a guarantee that a system is healthy.
No repairs, block-device access, package changes or elevation by the health
command. Control Center uses an asynchronous worker and manual rescans.
