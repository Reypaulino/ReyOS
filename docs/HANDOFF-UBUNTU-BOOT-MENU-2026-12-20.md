# Claude handoff: Restore missing Ubuntu entry from ReyOS
2026-12-20 | branch feature/ubuntu-boot-recovery
Parent: feature/rust-system-health 0c00ad09505212566a4d2994fc1657b9440f9d49
(owner wants no new ISO; parent System Health CI passed 37 tests.)

## Owner symptom
Ubuntu is **missing from the startup boot menu** after prior partition work.
ReyOS is the intended working installation. No current disk inventory or
Ubuntu boot error was provided, so do not assume partition numbers, shared ESP,
damaged GRUB, Secure Boot state or Ubuntu filesystem. If an Ubuntu option
still exists in the firmware one-time boot menu, try that first (without
changing firmware defaults); this is not proof Ubuntu's filesystem is healthy.

## Implemented
Control Center > Boot & Recovery > Ubuntu boot menu recovery:
1. Scan Ubuntu (admin authentication to inspect protected EFI files).
2. On exactly one supported candidate the card identifies the EFI device and
   referenced GRUB filesystem. One explicit restore confirmation, administrator
   authentication again, fresh scan under the existing root-only Limine writer
   lock. Scan token binds original menu bytes and EFI loader/stub hashes plus
   selected device/partition/GRUB filesystem identity. Stale token refuses.
3. Backup the exact /boot/limine.conf and fsync, append a top-level
   Ubuntu (existing EFI loader) entry using the candidate GPT PARTUUID:
   protocol efi_chainload, image_path guid(PARTUUID):/EFI/ubuntu/shimx64.efi.
   The previous bytes, entries, default and settings are untouched. A unique
   backup name is shown; no old backup is overwritten. Leave 32 MiB EFI
   reserve plus staging size. Re-run the existing installed-ReyOS/UEFI/root/
   fstab/normal-kernel/initramfs preflight before replacing config atomically.
4. Manual restart and choose the new entry. No automatic restart, NVRAM
   entry/BootNext changes, GRUB install/chroot, partition resizing, filesystem
   repair or modification of Ubuntu's EFI files. No automatic fallback
   attempts. The checked menu text is not proof Ubuntu boots.

Scan uses only internal nonremovable/nonhotplug GPT FAT ESPs. Shared /boot or
verified /boot/efi, /efi can be inspected directly. Separate unmounted ESP
is temporarily mounted **ro,nodev,nosuid,noexec** in a new private mount
namespace with no propagation, then normally unmounted; no forced unmount,
no recursive temporary mount deletion, no persistent changes. Refuses mounted
ESP outside standard paths, duplicate GPT UUID, multiple Ubuntu candidates,
invalid or missing shim/GRUB/stub, missing/duplicate GRUB filesystem UUID,
running ReyOS root, unsupported layered/removable storage, non-x64 EFI
binaries, custom/default/shadowed Limine config and enabled/unverified
Secure Boot. Presence and structural/hash checks are not signature validation
or confirmation of Ubuntu OS/version (derivatives can use EFI/ubuntu).
Custom, encrypted, broken/rootless or legacy BIOS layouts require review.
Existing Ubuntu menu entries are not overwritten, even if currently hidden.

New root-only installed helper and PolicyKit auth_admin action; no sudo
allowlist or passwordless root scan. No external device paths or arbitrary
commands passed from GUI. The current recovery console remains Rust; the
narrow authenticated menu operation reuses existing validated Python boot
guards, with no migration of privileged partition operations.

## Tests
Local: 18 Ubuntu synthetic fixture tests, 17 existing boot recovery tests,
Python compile, policy XML and PKGBUILD syntax. Includes valid shared/other ESP
discovery fixtures, mocked private read-only mount/unmount, invalid PE and
UUID, missing/duplicate UUID/stale token, separate root, exact preservation
and backup, insufficient space/no overwrite, Secure Boot refusal, and
compatibility with the real Limine generator (fixture update preserves Ubuntu).
No actual mounts, disk writes to block devices, EFI variable changes, real
boot or QML runtime executed. Verify final GitHub Actions run; internal
recovery fixture suite also runs there.

## Claude: acceptance on disposable VM first
- Verify current branch CI, inspect package and polkit helper permissions.
  Test normal ReyOS+Ubuntu installed on shared GPT FAT ESP, secure boot off.
  Confirm both boot. Back up virtual disks, remove only Ubuntu menu entry
  from VM config to reproduce. Run ordinary user UI scan, confirm cancellation
  no changes, restore and compare exact original bytes/default/other entries,
  backup hash, expected new entry and EFI free-space margin. Reboot select
  Ubuntu, then ReyOS, then boot a normal ReyOS snapshot/LTS as applicable.
  Run full update or Limine generator and confirm Ubuntu entry remains.
- Separate internal ESP case (emulated SATA/NVMe): verify private mount has
  all required flags, never appears in host mount table, clean teardown on
  missing shim/stub, probe error/cancel, timeout and concurrent update. Verify
  actual PARTUUID path resolution with shipped Limine version. Official
  upstream CONFIG.md: https://github.com/Limine-Bootloader/Limine/blob/v12.x/CONFIG.md
  (efi_chainload alias and guid() partition selection). Real boot is essential.
- Try Secure Boot/unavailable efivar, duplicate partuuid/FS UUID, stale token,
  multiple Ubuntu dirs (no ambiguous selection), missing target filesystem,
  legacy BIOS, read-only /boot, root-owned /boot, low space, nonstandard
  loader configuration, corrupted PE, existing custom Ubuntu entry, shared
  other distro, simultaneous updater. Verify no unintended writes or mount
  propagation. Do not loosen safeguards to make a VM pass. Observe possible
  conservative refusal on firmware that doesn't expose SecureBoot or SATA
  marked hotplug. Review actual owner's layout only with non-destructive
  inspection and their consent.
- If missing loader or grub.cfg references absent UUID, don't reinstall
  blindly. Capture exact error, inventory and expected Ubuntu root identity,
  design separately reviewed offline recovery/grub repair. If Ubuntu not
  listed in Limine but still in firmware one-time menu, test that path.
  If internal Limine/ESP cannot boot, external boot media is still required.
- Build/review GUI 1.0.0-161 together with parent native system-services
  0.1.0-2 in the signed staging repo. Reconcile latest main and pending
  feature/rust-update-delivery GUI dependencies; never lower versions.
  Verify installed helper mode 0755, root-owned GUI modules, PolicyKit
  policy and util-linux mount tools. Existing Update Everything should
  deliver the new package; do not build an ISO or publish stable yet.
- After owner-authorized VM and package acceptance, use the feature on the
  owner's laptop. Confirm precise result before calling Ubuntu repaired.
