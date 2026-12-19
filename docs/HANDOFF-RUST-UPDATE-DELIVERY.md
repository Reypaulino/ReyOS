# Rust update delivery candidate — Claude handoff
December 19, 2026. Owner wants regular package updates, not a replacement ISO
until ReyOS v2. This separate branch is based on main 519e6378 and is NOT
approved to merge or publish yet. Connect is on feature/rust-connect-update;
finish and test it separately.

## What changes
- reyos-base 1.1.0-13 and reyos-control-center 1.0.0-32 require
  reyos-system-services>=0.1.0-1, which activates native GPU detection and
  notification paths already merged with existing Python fallback.
- reyos-control-center-gui 1.0.0-159 requires reyos-package-manager>=0.1.0-1
  and reyos-control-center-engine>=0.2.0-1. Package manager native read-only
  queries activate when installed; Control Center monitoring stays opt-in
  with REYOS_RUST_CONTROL_CENTER=1. Do not change that until desktop parity.
- Recovery stays optional; its package depends on the GUI so making it a
  GUI dependency would also create a circular relationship. No new EFI,
  kernel, recovery, root, installer, user preference or shortcut actions.
- Original package names unchanged, so full pacman update installs required
  helpers along with updated parents rather than needing a new ISO or user
  manually installing helpers. Existing fallback switches are unchanged.

## Required packages in the same signed staging repo
| Package | Source directory | Version at least |
|---|---|---|
| reyos-system-services | reyos-packages/reyos-system-services | 0.1.0-1 |
| reyos-package-manager | reyos-packages/reyos-package-manager | 0.1.0-1 |
| reyos-control-center-engine | tools/rust-control-center | 0.2.0-1 |
| reyos-base | reyos-packages/reyos-base | 1.1.0-13 |
| reyos-control-center | reyos-packages/reyos-control-center | 1.0.0-32 |
| reyos-control-center-gui | reyos-packages/reyos-control-center-gui | 1.0.0-159 |

Control Center engine is under tools/, so explicitly build/export it even
if the existing packaging automation only scans reyos-packages/. Inspect
current versions in main and stable, bump releases again if needed. Each
dependency must be available, signed, tested and published atomically with
the packages that require it. Otherwise the update will fail dependency
resolution; never disable checks, omit dependencies, or use partial upgrades.
The native package dependencies target the existing supported x86_64 ReyOS.
Keep prior signed package versions and Btrfs snapshots available for rollback.

## Verification
- Local package metadata syntax/static tests in this branch; no Arch build
  in the ChatGPT workspace. Claude: run all existing Rust CI/test suites.
- Build all six packages using makepkg as an ordinary user with the supported
  stable snapshot. Review .SRCINFO, package metadata/content, signed binary
  dependencies and repository DB. Verify no install scripts added to helpers.
- Disposable VM from 2026.12.18 current ISO, plus upgrade from older supported
  version: configure signed staging repo only in the VM, no helpers initially.
  Use Control Center > Updates > Update Everything. Check full system update,
  all six package versions and binaries, automatic dependency resolution,
  existing signatures, Btrfs snapshot and update service. Inspect real output
  and failure path when one dependency is missing from staging.
- Compare native/legacy GPU detection on 940MX/hybrid, modern NVIDIA-only,
  AMD, Intel; package/Flatpak query parity and update notifier foreground UI;
  monitoring with/without opt-in. Use legacy switches for rollback, restore
  previous complete signed snapshot if needed. Check normal application
  launch and no triggering of recovery or driver changes from package
  installation alone. Validate no unapproved dependencies or unrelated
  packages were selected. Record actual results; do not claim a performance
  benefit until measured.
- Do not release if any path regresses. Only after Rey's approval, publish
  tested packages and metadata as one consistent signed repo update.
  Flatpak apps need separate tested published Flatpak versions. Existing
  installation should update without rebuilding/reinstalling ISO.
- Other branches (Box, Capture, Terminal, Gaming, Reyva, Preload) are not
  promoted by this candidate. Each needs its own validated package
  replacement or dependency mapping; see Connect update handoff.
