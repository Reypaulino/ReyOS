# ReyOS Gaming — Easy Anti-Cheat Linux v2 evaluation
Checked 2026-12-18. Research/diagnostic only; no EAC installation, trust
changes, kernel replacement or game-compatibility promise.

## Upstream
- Epic Online Services: https://onlineservices.epicgames.com/news/introducing-easy-anti-cheat-linux-v2
- CachyOS guide: https://wiki.cachyos.org/configuration/easy_anti_cheat/
- CachyOS November release: https://www.cachyos.org/blog/2611-november-release/
- Upstream setup/status: https://github.com/CachyOS/CachyOS-Settings

EAC v2 verifies boot integrity using trusted signatures, TPM-based measured
boot, kernel lockdown, signed modules, IOMMU and other kernel restrictions.
Epic invites distro maintainers to coordinate signing-key trust. Game vendors
must support/enable EAC v2; games with other anti-cheat systems are not covered.

CachyOS distributions use a dedicated signed kernel and systemd-boot, with
separate firmware boot entry for users on Limine. CachyOS supplies separately
signed NVIDIA module packages including its 580xx legacy family. DKMS
modules cannot simply be loaded into that integrity-locked kernel. The
ReyOS 940MX is in the Maxwell family; matching kernel/modules/userspace
and actual hybrid offloading must be verified on the laptop. TPM 2.0 and
IOMMU availability remain unknown. ReyOS must not claim certification based
on booting a kernel or superficially checking flags.

## Proposed design (not implemented)
In Gaming, display read-only hardware prerequisites and upstream eac-status
verification if the actual upstream tools are installed. A separate signed
gaming boot entry, not a replacement for the primary ReyOS/LTS or recovery
entries. Never enroll keys, enable Secure Boot, import a third-party repo,
alter EFI files or reboot until explicit informed owner approval, recovery
keys and backup; changes may prompt BitLocker recovery or TPM-bound disk
decryption. Do not import the full CachyOS settings package blindly or mix
its rolling packages with the tested ReyOS snapshot. Evaluate signed kernel,
signed boot manager, matching signed driver packages, package signatures,
CPU requirements and ongoing security updates in disposable VM first.
Alternatively contact Epic to coordinate a ReyOS-managed signing key and
supported kernel configuration. Do not generate an unapproved key or
attempt to bypass anti-cheat attestation.

## Native readiness report
reyos-installer-engine eac-readiness checks local observations (UEFI,
Secure Boot efivar, TPM version, IOMMU groups, lockdown integrity, BPF LSM
and kexec flag). Missing/inaccessible evidence is not proof of incompatibility.
Reports explicit not-verified for Epic trust, measured boot and per-game
support. This is a preflight checklist, not an anti-cheat test. Keep any
actual EAC setup/reboot implementation separate from this installer
migration until the hardware/firmware test plan is approved.
