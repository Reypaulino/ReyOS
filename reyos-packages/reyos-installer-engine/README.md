# Rust installer preview — phase 1 (Claude handoff, 2026-12-18)

Branch: feature/rust-installer. Base main f4dcf2e0589d3f9f66ca6d38065f1806298a6a67.
Calamares core, partition page, actual partition/format/unpack operations and
Limine configuration generation stay unchanged. The native package is a
dependency of the preview reyos-calamares pkgrel 57. No ISO or release published.

## Changes
- A pre-partition hook logs read-only partition observations: exact device
  major:minor mounts, sysfs holders, active swap, read-only status and bytes.
  This identifies common target-busy causes without unmounting, repairing,
  formatting or resizing anything. Current mount namespace only; an absence
  of observed blockers never authorizes an operation (other namespaces,
  open handles, filesystem state, etc. are not comprehensively checked).
- EFI registration migrated from the shell script. Old code deleted every
  entry labelled ReyOS before attempting creation, including other disks.
  New path requires a real mounted FAT GPT ESP, validates partition number,
  parent disk, partition UUID, and the presence/PE header of the installed
  fallback loader. The header check is not signature verification. It
  matches an existing active entry by label + partition + path, or uses
  efibootmgr --create-only, checks the resulting entry and preserves the
  complete prior BootOrder when appending. No delete, BootNext, key enrollment
  or partition modification. It never calls the destructive legacy script
  if the native engine is absent or fails. Failure is nonfatal but explicitly
  logged; firmware may retain a newly created unordered entry. No existing
  default is changed; even when only legacy USB entries exist, the new entry
  is appended. Do not assume a verified entry until real firmware test.
- Fix driver script's hardcoded Python invocation (incompatible with
  optional Rust GPU dispatcher), and remove the unattended partial
  pacman upgrade in the install chroot. NVIDIA-only Turing+ systems still get
  the open driver automatically (owner, 2026-12-18), but after the first boot:
  the installer only enables `reyos-nvidia-firstboot.timer` (Control Center
  1.0.0-155), which runs `reyos-admin install-apps` = one full update with the
  driver in reyos-channel's protected service, retried each boot until it
  works. A full update inside the installer could replace the kernel and, if
  cut off, leave an unbootable system. Hybrid/legacy unchanged (the 940MX
  laptop uses the 580xx driver from Control Center > Drivers). Needs an ISO
  built with Control Center 155; verify on a modern NVIDIA machine.
- EAC v2 read-only prerequisite report. No kernel or keys installed.
  See docs/reyos-eac-v2-evaluation.md.

## Test on disposable UEFI VM only before real hardware
```sh
cargo test --manifest-path reyos-packages/reyos-installer-engine/Cargo.toml --locked --offline
cargo build --manifest-path reyos-packages/reyos-installer-engine/Cargo.toml --release --locked --offline
REYOS_TEST_INSTALLER_ENGINE="$PWD/reyos-packages/reyos-installer-engine/target/release/reyos-installer-engine" python3 tests/test_rust_installer.py
```
Build both Arch packages with makepkg, test ISO in VM with disposable disks
and independent OVMF variables. Real efibootmgr output and actual FAT
mounts have not been exercised by CI. Test fresh empty BootOrder, existing
Ubuntu/Windows entries, second ReyOS disk, stale/duplicate labels, failed
creation, unmounted/wrong ESP and missing loader. Capture `efibootmgr -v`
before/after and verify normal default still boots, plus ReyOS, LTS and
snapshot recovery. Do not modify default order or keys to test on real
hardware before recovery/backup. The old fallback loader mechanism of
Calamares itself remains; separately audit shared-ESP file collisions
with Ubuntu/Windows (this engine does not rewrite or protect EFI files).

Read-only diagnostics after install:
```sh
reyos-installer-engine partitions
reyos-installer-engine eac-readiness
```
`efi-plan TARGET_ROOT` is read-only but needs an actual separately mounted
target ESP and access to firmware state; execute only in a VM for testing.
The Calamares wrapper explicitly invokes `efi-register TARGET_ROOT --apply`.
CI uses only fixtures for firmware writes, no real installation or resizing.
Revert the preview packages/branch to roll back code; do not delete
firmware entries by label. Separate already-published packages untouched.
Do not merge or build production ISO until Claude and owner validate.
