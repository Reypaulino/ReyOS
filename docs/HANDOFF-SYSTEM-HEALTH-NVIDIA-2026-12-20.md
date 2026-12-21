# Claude handoff — System Health and NVIDIA reliability
2026-12-20 | candidate: feature/rust-system-health | parent: main 656d626f7dc5ddc3bfe4b3fe7a30bbf1f4ffb4db

Owner wants regular Update Everything delivery, no new ISO until ReyOS V2.
Separate branch; no stable repo, ISO, signature policies, current desktop defaults,
existing recovery scripts or first-boot auto-install policy changed.

## Implemented
- Control Center > Advanced > System Health: on-demand diagnostics, worker
  (no QML UI-thread command execution or periodic background service), findings
  and shortcuts to Drivers, Disk, Updates and Boot & Recovery. Explicit Copy
  report omits process names, PIDs and per-process measurements. No upload.
- Rust reyos-system-services health: memory snapshot with optional PSS for
  readable processes, root mount flags and available space, UEFI/common FAT
  mount evidence, running-kernel module index, pacman local DB consistency
  (pacman-conf DBPath, lock check before/after, pacman -Dkq, bounded timeouts).
  Unknown/timeouts distinct from pass; no automatic repair, filesystem checker,
  partition resizing, bootloader verification, SMART claim or disk writes.
  A 5 GiB available warning is a conservative reminder, not an update-space
  guarantee. Firmware/boot mount checks are heuristics; custom layouts can
  legitimately need review. See existing Boot & Recovery for guided actions.
- Memory comparison matches PID and process-start ticks, uses PSS if both
  samples have it otherwise RSS, compares the top ten processes from the two
  scans within one hour. A process falling off the list or memory increase is
  not proof of a leak; original memory-watch remains available.
- New strict Rust gpu-inventory reads PCI class/vendor/device and bound kernel
  driver from actual sysfs. All display subclasses count, including 0380;
  malformed/unreadable inventory fails closed. Existing installer gpu JSON and
  package policy unchanged. Optional lspci name enrichment is bounded and
  matched by PCI slot and vendor/device; no guessed name-based selection.
  Driver page uses native inventory when installed; older/missing package uses
  bounded numerical lspci fallback only when native executable is absent.
- Driver install still explicitly confirmed and routes through existing
  reyos-admin -> supported full update. Effective multilib from pacman-conf,
  installed standard/LTS kernel packages determine headers; unknown or
  unsupported kernels abort rather than guessing. 940MX fixture selects legacy
  580xx; actual MSI/ThinkPad hybrid hardware test required. Wrong/incomplete
  packages distinguished including matching/mismatched 32-bit utilities.
- Removed existing pre-transaction pacman -Rdd removal of conflicting NVIDIA
  packages from privileged install-apps: conflict now refuses before any
  removal and calls the original full transaction only for compatible
  requests. No signature bypass or new sudo rule. Added standard linux-headers
  to existing signed-app allowlist ONLY when complete supported NVIDIA DKMS
  pair is requested; linux-lts-headers existing behavior preserved. A driver
  family transition now deliberately needs manual review, not two destructive
  transactions. Confirm no regression in Steam first install, firstboot and
  existing owner workflow. No race-free device/version proof: actual pacman
  transaction still authoritative, no automatic conflict removal.
- Driver transaction checks expected package presence before reporting success.
  Reboot and verify binding/PRIME, no claim that a game is running on GPU.
  Report Flatpak extension install failure instead of claiming it succeeded.
  Show existing updater reasons and direct reyos-admin refusal details.

## Local tests (source workspace)
- tests/test_gpu_diagnostics.py: 5 passed.
- tests/test_system_health.py: 13 tests, 12 passed, live Rust smoke skipped
  locally (toolchain not installed). Includes exact 940MX, fallback/no lspci,
  malformed PCI, 32-bit conflict, effective repos and scoped headers,
  mocked privileged admin refusal with zero remove/install, memory PID reuse,
  privacy export and error responses.
- Python py_compile and PKGBUILD shell syntax passed. No actual pacman
  installation or privileged commands invoked locally. CI checks Rust build,
  Clippy, existing parity and new tests, including live unprivileged Linux
  health snapshot. CI not a KDE or real Arch/driver install test.

## Claude acceptance, in order
1. Verify latest branch SHA and CI. Run cargo test --locked --offline,
   cargo clippy --locked --offline --all-targets -- -D warnings, cargo fmt
   (review formatting changes), cargo build --release --locked --offline
   from reyos-packages/reyos-system-services. Run tests/test_system_health.py,
   test_gpu_diagnostics.py and test_rust_system_services.py with
   REYOS_TEST_SYSTEM_SERVICES set to compiled binary. Test real pacman-conf
   DBPath and -Dkq permission/status on Arch, custom DB path, lock/busy,
   timeout, broken dependencies fixture in disposable VM, and read-only root.
   Do not remove lock files or intentionally break real owner system.
2. Launch Control Center on Plasma/Wayland with ordinary user. Check sidebar
   search, responsive scroll, keyboard focus, copy report, missing native
   helper, repeated clicks, navigation during scan, closing app mid-scan,
   24s outer deadline. Test actual QML rendering, no duplicate worker, no root
   prompt or background sampling. Compare real memory numbers to free/proc,
   measure repeated-run RSS and PSS; record no personal details.
3. 940MX Intel/NVIDIA hybrid: before install confirm exact PCI ID, nouveau
   binding and legacy recommendation, inspect signed repository driver
   packages and installed linux/linux-lts headers. Open explicit confirmation,
   test full update/driver install only on test VM or approved hardware.
   Verify pacman logs, DKMS for both kernels, reboot, NVIDIA module binding,
   nvidia-smi/PRIME offload and Flatpak GPU extensions. Test offline/missing
   packages, conflicts, unsupported GPU, and permission denial; ensure no
   -Rdd removal or unsigned/partial update. Test newer NVIDIA, AMD, Intel,
   headless VM, conflicting legacy/modern, same-family partial, prebuilt
   driver, multilib disabled. Do not switch wrong-family packages automatically.
4. On VM verify Btrfs and ext4 root, UEFI/legacy boot, read-only root
   detection, mounted/unmounted ESP and existing guided recovery links.
   Actual filesystem repair, bootloader repair and offline partition resizing
   remain separate review gates. Never test destructive operations on owner data.
5. Stage only changed signed packages: reyos-system-services 0.1.0-2 and
   reyos-control-center-gui 1.0.0-160 (depends on >=0.1.0-2). Reconcile
   pkgrel against latest main and feature/rust-update-delivery (GUI 159 has
   separate native engine dependencies that must not be lost). Publish both
   atomically to test repository, test Update Everything from current ISO's
   existing install, verify previous packages and rollback. Package contents
   include new QML/Python and Rust binary. No production release before
   Claude's evidence and owner approval. No new ISO.
