# ReyOS internal Recovery Mode — experimental 0.1

For Claude: branch `feature/rust-control-center`, based on the previously
validated Control Center 1.0.0-154 preview. GUI package release 155. Optional
`reyos-recovery` package (build separately); no ISO, default boot, partition
layout or installed bootloader changes happen at package install. No merge.

## User workflow

In Control Center → Boot & Recovery → Internal recovery, choose **Prepare
internal recovery** and authenticate. The helper verifies the expected
mounted GPT EFI partition using the existing guard, builds a separate image
from the installed LTS kernel and places its matching kernel and initramfs
on EFI. It keeps an exact config backup and appends/replaces one managed
Limine entry only, leaving other entries and indices unchanged. It requires
free EFI space and retains earlier image generations (no auto-delete).

Scan again, then choose Restart into Recovery and confirm. Select **ReyOS
Recovery** at the Limine menu. The default/firmware BootNext is not modified.
The image boots without the installed root or USB, as a RAM initramfs after
udev discovery and before root mounting. The Rust menu is keyboard-driven
(not a shell prompt, not a graphical desktop). It inventories storage, checks
supported ext4 read-only and previews same-start partition resizing. Starting
recovery clears Limine's remembered last entry, so the next restart goes
back to normal ReyOS. If the internal bootloader, EFI disk or
recovery image is damaged, external recovery media are still needed.

## Mutation gate

Packaged builds contain **no disk-writing code**: repair, resize and GPT
edits live behind the Cargo feature `experimental-writes`, which the PKGBUILD
never enables (CI checks the packaged binary for writer strings). The
preparation helper takes no options and never writes a write flag; an older
entry that had `reyos.recovery_writes=1` is replaced by a plain one.
For a **disposable VM** only, build a separate test image with
`cargo build --release --features experimental-writes`, then boot it with
`reyos.recovery_writes=1`. Do not use it on a real dual-boot disk yet; the
VM test plan (shrink, grow, power interruption, sibling partitions, ESP
exhaustion, rollback) must pass first.
In that test image the menu requires the full selected PARTUUID and a
separate data backup before writes. It never auto-runs a queued operation after reboot.

Supported write preview only: simple, physical non-removable GPT ext4
Linux filesystem/root partitions, 512-byte logical sectors for resizing.
Refuses mounted or held partitions anywhere on target disk, active swap,
non-RAM session, removable/virtual disks, unknown identities and invalid
geometry. Re-probes identity and geometry before each stage, dry-runs sfdisk,
never moves partition start, never force-unmounts, never formats. For shrink,
reduce ext4 before reducing GPT size and verify filesystem geometry; for grow,
increase GPT first then expand ext4; stop on errors or discrepancies. A write
marker blocks subsequent mutations after an incomplete operation until reboot.
The dump in RAM is diagnostic only, not a durable backup. An independent
backup of actual data and partition metadata is mandatory; power failure and
partial failures cannot be made atomic. Do not remove check/confirmation gates.

**Not supported here:** Btrfs partition resizing, moving partition starts,
left-side free-space relocation, encrypted/LVM/RAID, NTFS, EFI repair, or
automatically reinstalling Ubuntu GRUB. A Btrfs ReyOS root can be recovered
from this RAM environment, but its partition cannot yet be resized by this
console. Those need a separately validated mature partition editor (future
graphical RAM image), and a completely broken EFI boot still requires USB.
The existing desktop KDE Partition Manager is unchanged. No cron or
automatic install hooks.

## Build and test gate

On Arch/ReyOS test VM, package from `tools/rust-recovery` with `makepkg -s`
and the updated GUI package from `reyos-packages/reyos-control-center-gui`.
Use the team's usual local package installation workflow. Do not run the
preparation script from a writable checkout as root. Prerequisites include
installed linux-lts modules, mkinitcpio, verified /boot EFI mount, enough
free EFI capacity for the image and kernel plus reserve, RAM sufficient to
load them. Preparation uses the fixed root-owned package files.

1. CI compile/test/clippy and Python mock tests. No real device writes in CI.
2. In a disposable UEFI/Limine VM, snapshot disks and confirm normal ReyOS
   and Ubuntu boot paths before testing. Prepare image, check archive
   contains the expected Rust binary, hook, drivers, lib dependencies;
   verify default entry and all existing entries unchanged. Test boot with
   disk root deliberately unavailable; verify root is RAM and no installed
   filesystem mounted. Verify display/keyboard, NVMe/SATA and reboot.
3. Boot the read-only recovery image; confirm scan/check and resize dry-run,
   no disk changes before/after and writes refused. Test missing tools,
   low EFI space and corrupted image; no automatic fallback changes.
4. Only then, on a disposable backed-up VM with two sample ext4 partitions,
   create a test write-enabled image. Test shrink/grow of an end boundary
   into adjacent free space and ext4 preen, invalid targets, interrupted
   operations, no room, sibling mounts, swap, wrong UUID/geometry, 4Kn,
   Btrfs, and VMs with both OSes. Validate GPT and file hashes and both
   boots before and after. VM virtual disks may fail physical-device
   guard depending on controller; test with emulated SATA/NVMe, never
   weaken guard just to run tests. Record actual results.
5. After all checks pass, revisit graphical recovery (a RAM-resident desktop
   partition manager for broader filesystem/move support) and persistent
   recovery log/backup strategy. Do not turn write mode on by default yet.

Packaging rollback: uninstalling the optional package does not remove
existing boot artifacts (they may still be in use). Restore the saved
Limine config only after reviewing other system changes; remove only the
specific managed recovery-generation directory when it is no longer
referenced. No deletion or default modifications are automated.

Local validation: Python configuration/status tests, syntax and legacy
cleanup tests executed; actual EFI preparation, mkinitcpio image generation,
RAM boot and real filesystem writes not executed in this workspace. CI is
configured to compile the Rust menu; check actual workflow status.

## EFI space

Each run first brings the ESP to the state a finished run leaves (in case an
earlier one was interrupted); the new image is built and published before
anything else is removed. Afterwards only the recovery
image the live menu uses is kept (one generation) plus the newest recovery
config backup. A restored older backup may show a recovery entry whose image
is gone; its ReyOS entries still boot, and preparing again fixes it. It refuses
unless the build fits now and the ESP keeps room after cleanup for a new copy of every existing kernel
and initramfs plus 64 MiB (at least 256 MiB), so kernel updates still fit.
