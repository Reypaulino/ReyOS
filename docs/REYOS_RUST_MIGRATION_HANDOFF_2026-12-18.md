# ReyOS Rust migration — consolidated Claude handoff

**Date:** December 18, 2026 (America/Chicago)  
**Repository:** https://github.com/Reypaulino/ReyOS  
**Owners:** Reynaldo (acceptance), Claude (implementation/verification), ChatGPT/Codex (migration and review).  
**Scope:** Consolidates the work from December 16–18, including Claude's earlier validation. This supersedes older planning handoffs for status, not the detailed test instructions. Read branch test reports before older "uncompiled" README sections. This file is documentation only; no feature branch is merged, no packages signed/published, and no ISO change is authorized by this handoff.

## Start here

Fetch the branches, verify the recorded commits, and work **one project at a time**. Use a separate worktree per branch, record any newer commits before proceeding, and never reset someone else's work. Base shared at review: `f4dcf2e0589d3f9f66ca6d38065f1806298a6a67`. Keep production Python/QML/KDE paths and current keybindings until parity, rollback and owner approval. A Rust helper with a Python/QML UI is a partial migration, not a complete rewrite. Do not remove working features to claim completion.

## Verified branch inventory

| Project | Branch | Reviewed head | Evidence / status | Detailed notes |
| --- | --- | --- | --- | --- |
| Preload | [`fix/rust-preload-validation`](https://github.com/Reypaulino/ReyOS/tree/fix/rust-preload-validation) | [`6de12234efc4`](https://github.com/Reypaulino/ReyOS/commit/6de12234efc48df0fe85e24322b3db79d7cd0490) | 15 tests pass, 1 ignored; package + VM pass | [Notes](https://github.com/Reypaulino/ReyOS/blob/6de12234efc48df0fe85e24322b3db79d7cd0490/docs/rust-phase1-preload.md) |
| Box / RustyFiles | [`feature/rustyfiles-desktop`](https://github.com/Reypaulino/ReyOS/tree/feature/rustyfiles-desktop) | [`b06b9793e307`](https://github.com/Reypaulino/ReyOS/commit/b06b9793e3072601562be68bf701d67b51d3c353) | 4 tests pass; package + VM X11 pass | [Notes](https://github.com/Reypaulino/ReyOS/blob/b06b9793e3072601562be68bf701d67b51d3c353/tools/rustyfiles/preview/TEST-RESULTS.md) |
| Capture | [`feature/rust-capture`](https://github.com/Reypaulino/ReyOS/tree/feature/rust-capture) | [`b0459441ae10`](https://github.com/Reypaulino/ReyOS/commit/b0459441ae10912b73655ac0a81a2add8a4b28d4) | 6 tests pass; package + VM X11/Wayland (recording Wayland only) | [Notes](https://github.com/Reypaulino/ReyOS/blob/b0459441ae10912b73655ac0a81a2add8a4b28d4/tools/rust-capture/TEST-RESULTS.md) |
| Terminal | [`feature/rust-terminal`](https://github.com/Reypaulino/ReyOS/tree/feature/rust-terminal) | [`0accda8d9a60`](https://github.com/Reypaulino/ReyOS/commit/0accda8d9a6015e8c953aea8549659e11d802937) | 3 tests pass; package + VM X11 pass | [Notes](https://github.com/Reypaulino/ReyOS/blob/0accda8d9a6015e8c953aea8549659e11d802937/tools/rust-terminal/TEST-RESULTS.md) |
| Gaming | [`feature/rust-gaming`](https://github.com/Reypaulino/ReyOS/tree/feature/rust-gaming) | [`ed1dac17d93e`](https://github.com/Reypaulino/ReyOS/commit/ed1dac17d93e72fb74fc1cd66440da041bc74460) | 5 tests pass; package + VM shadow scan pass | [Notes](https://github.com/Reypaulino/ReyOS/blob/ed1dac17d93e72fb74fc1cd66440da041bc74460/tools/rust-gaming/TEST-RESULTS.md) |
| Connect | [`feature/rust-connect`](https://github.com/Reypaulino/ReyOS/tree/feature/rust-connect) | [`fda648bae895`](https://github.com/Reypaulino/ReyOS/commit/fda648bae895190a72cf849b9c71deee6ce45500) | 0.2.0 source; build and runtime not verified | [Notes](https://github.com/Reypaulino/ReyOS/blob/fda648bae895190a72cf849b9c71deee6ce45500/tools/rust-connect/README.md) |
| Control Center + Recovery | [`feature/rust-control-center`](https://github.com/Reypaulino/ReyOS/tree/feature/rust-control-center) | [`cb75a1573988`](https://github.com/Reypaulino/ReyOS/commit/cb75a15739886326168467db432fc6d5bd7ffe4a) | CI passed; real desktop/recovery boot pending ([CI](https://github.com/Reypaulino/ReyOS/actions/runs/50223618189)) | [Notes](https://github.com/Reypaulino/ReyOS/blob/cb75a15739886326168467db432fc6d5bd7ffe4a/tools/rust-control-center/README.md) |
| Reyva | [`feature/rust-reyva`](https://github.com/Reypaulino/ReyOS/tree/feature/rust-reyva) | [`900c96397baf`](https://github.com/Reypaulino/ReyOS/commit/900c96397baff545883d0d7a7e832db7a4ec23b8) | CI passed; actual Flatpak/runtime pending ([CI](https://github.com/Reypaulino/ReyOS/actions/runs/50223926885)) | [Notes](https://github.com/Reypaulino/ReyOS/blob/900c96397baff545883d0d7a7e832db7a4ec23b8/tools/rust-reyva/README.md) |
| System Services | [`feature/rust-system-services`](https://github.com/Reypaulino/ReyOS/tree/feature/rust-system-services) | [`af7a21a176c8`](https://github.com/Reypaulino/ReyOS/commit/af7a21a176c8ac71b49f0fc6346c0784b5c12d5e) | CI passed; physical GPU/memory checks pending ([CI](https://github.com/Reypaulino/ReyOS/actions/runs/50224905586)) | [Notes](https://github.com/Reypaulino/ReyOS/blob/af7a21a176c8ac71b49f0fc6346c0784b5c12d5e/reyos-packages/reyos-system-services/README.md) |
| Package Manager | [`feature/rust-package-manager`](https://github.com/Reypaulino/ReyOS/tree/feature/rust-package-manager) | [`1a042f23a49a`](https://github.com/Reypaulino/ReyOS/commit/1a042f23a49a894872d1a652e1f48b6d1031d329) | CI passed; real package transaction integration pending ([CI](https://github.com/Reypaulino/ReyOS/actions/runs/50225793346)) | [Notes](https://github.com/Reypaulino/ReyOS/blob/1a042f23a49a894872d1a652e1f48b6d1031d329/reyos-packages/reyos-package-manager/README.md) |
| Installer / EAC evaluation | [`feature/rust-installer`](https://github.com/Reypaulino/ReyOS/tree/feature/rust-installer) | [`0b36110350e2`](https://github.com/Reypaulino/ReyOS/commit/0b36110350e2cbceb36b8f959e6f75f416b8c172) | CI passed; actual UEFI, recovery/dual boot pending ([CI](https://github.com/Reypaulino/ReyOS/actions/runs/50306048856)) | [Notes](https://github.com/Reypaulino/ReyOS/blob/0b36110350e2cbceb36b8f959e6f75f416b8c172/reyos-packages/reyos-installer-engine/README.md) |

Full pinned heads (for reproducibility):
```text
6de12234efc48df0fe85e24322b3db79d7cd0490  fix/rust-preload-validation
b06b9793e3072601562be68bf701d67b51d3c353  feature/rustyfiles-desktop
b0459441ae10912b73655ac0a81a2add8a4b28d4  feature/rust-capture
0accda8d9a6015e8c953aea8549659e11d802937  feature/rust-terminal
ed1dac17d93e72fb74fc1cd66440da041bc74460  feature/rust-gaming
fda648bae895190a72cf849b9c71deee6ce45500  feature/rust-connect
cb75a15739886326168467db432fc6d5bd7ffe4a  feature/rust-control-center
900c96397baff545883d0d7a7e832db7a4ec23b8  feature/rust-reyva
af7a21a176c8ac71b49f0fc6346c0784b5c12d5e  feature/rust-system-services
1a042f23a49a894872d1a652e1f48b6d1031d329  feature/rust-package-manager
0b36110350e2cbceb36b8f959e6f75f416b8c172  feature/rust-installer
```

CI evidence is from the exact reviewed heads, not a guarantee of on-device correctness. The five older VM-tested branches have repository test reports dated December 16; there was no GitHub Actions run at those heads. Connect has neither a demonstrated compile nor hardware test in the reviewed evidence.

## Completion queue and acceptance criteria

### 1. Preload — final hardware gate
- 1.1.0-2 validation fixes include descriptor-safe file opening, aggregate 64 MiB scan budget, idle checks, package lifecycle and systemd restrictions. Claude's latest report records successful build, 15 tests, VM upgrade/removal/suspend/rollback, and RSS 2.8 MB versus 13.2 MB in one VM reading.
- Complete P1–P6 on Rey's real laptop: compare Python, Rust and disabled with five repetitions each (boot, startup, PSS/RSS, I/O, gaming frame times/1% lows, 24-hour stability). Check memory pressure, real power cycles, ISO build and final signed-repo workflow only after approval. Rollback to old 1.0.0 requires daemon reload/restart; preserve learned state. [Validation details](https://github.com/Reypaulino/ReyOS/blob/6de12234efc48df0fe85e24322b3db79d7cd0490/docs/HANDOFF-PRELOAD-VALIDATION-FIXES.md).

### 2. Box / RustyFiles — desktop replacement is not ready
- 0.2.0 developer preview built and tested on X11 VM; browse, file copy/move, trash via Dolphin, rename, preview and no-overwrite work in tested cases. Folder copying/moving, dark theme X11, large directories, disk-full/cancellation, USB/network mounts, restore, drag/drop, archive safety and Wayland remain.
- [Preview README](https://github.com/Reypaulino/ReyOS/blob/b06b9793e3072601562be68bf701d67b51d3c353/tools/rustyfiles/preview/README.md) and [upstream assessment](https://github.com/Reypaulino/ReyOS/blob/b06b9793e3072601562be68bf701d67b51d3c353/docs/HANDOFF-RUSTYFILES-DESKTOP.md). Preserve upstream licensing; do not present the preview as a completed upstream Linux port.
- Keep Dolphin, global Super+E / Meta+/ behavior, user's custom shortcuts/MIME associations, file dialogs and FileManager1 integration. Gate any default switch with real Wayland parity, reverse dependency review, and reversible settings migration.

### 3. Capture
- 0.3.0 native screenshot/editing and experimental portal-based recording; VM tests confirm Wayland VP8 recording, screenshot, cancel, save and failure handling. X11 recording does not work with tested KDE portal. Some modes still delegate to Spectacle.
- Test hardware encoding (VA/NV), audio, scaled/multiple monitors, region/window/monitor modes, long recordings, suspend, privacy/redaction (KDE may retain an original), and disk-full recovery. Preserve existing Spectacle/package. [README and proposed shortcuts](https://github.com/Reypaulino/ReyOS/blob/b0459441ae10912b73655ac0a81a2add8a4b28d4/tools/rust-capture/README.md).
- Use **existing ReyOS global keybindings**, not new defaults. Template intentionally not installed. Check disabled/custom per-user KDE shortcuts, duplicate registrations and Meta+/ cheatsheet; validate exact actions and rollback before switching.

### 4. Terminal
- GTK4/VTE Rust frontend 0.2.0, split panes, multiple tabs, shortcuts, paste guard and search; X11 VM tests pass. Not a pure-Rust terminal engine.
- Validate Wayland, vim/tmux/SSH, IME, keyboard shortcuts, shell process lifecycle, job control, theme, middle-click/mouse behavior and large paste feedback. Compare memory/startup/throughput against Konsole. Retain Konsole, existing banner, shell config and shortcuts. [README](https://github.com/Reypaulino/ReyOS/blob/0accda8d9a6015e8c953aea8549659e11d802937/tools/rust-terminal/README.md).

### 5. Gaming
- 0.2.0 read-only scan shadow, GPU/metrics, benchmark/profile prototypes and experimental launch supervisor. VM reported matching Python order for 20,014 games (one warm run: 0.39 s helper vs 1.4–1.5 s Python); no actual game performance proof.
- Opt-in `REYOS_RUST_GAMING_SHADOW=1`; Python scan remains authoritative. Move subprocess comparison off UI thread and bound output/time; preserve non-UTF8 paths. Native launch is not connected to Play; cap logs and validate lifecycle/argv/wrappers before connecting it.
- Test Steam/Lutris/umu/GE-Proton, PCSX2, controller profiles, per-game resolution/GPU, existing malware scan and security controls, MangoHud, GameMode and Sunshine. Test 940MX and integrated GPU, PCSX2 Vulkan 4x when appropriate, recording actual frame times/1% lows; do not promise faster FPS. Persist compatibility/profile/benchmark data only after UI/backend validation. [README](https://github.com/Reypaulino/ReyOS/blob/ed1dac17d93e72fb74fc1cd66440da041bc74460/tools/rust-gaming/README.md).

### 6. Connect — priority for Rey to test
- 0.2.0 opt-in native Tailscale/WireGuard status, BlueZ read-only comparison, Syncthing summary integration, standalone event command, linked-device atomic writes. Existing KDE Connect D-Bus/Qt signal watcher and trust/transfer paths remain. Not a full network-protocol rewrite.
- Compile, lock dependencies, test Rust/Python bridge, package, D-Bus/zbus and QThread lifecycle. Check limited output/time and concurrent linked-device writes; no new network listeners or credential logging.
- On normal ReyOS user session, close installed Connect UI and launch checkout with `REYOS_RUST_CONNECT=1 python3 main.py` from its existing Connect source directory, after building/installing reviewed helper. Test retained pairing, phone file/link/clipboard both ways, daemon restart, Wi-Fi/suspend, Bluetooth, WireGuard, Tailscale expiry and auth flow, Syncthing and remote desktop. Test helper-absent/env-unset fallback. Native per-transfer progress and full native event integration remain. Do not reset existing pairing.

### 7. Control Center + Recovery
- 0.2.0 Rust engine, GUI pkgrel 156; opt-in `REYOS_RUST_CONTROL_CENTER=1`. CPU/memory/swap, uptime, governor, Flatpak disk usage, Network/About and read-only GPU diagnosis. Keep existing QML UI, privileged actions and fallback.
- User wants one-click **guided** repair/resize with no commands and ideally no live USB. Optional internal RAM recovery boot exists as a prototype; it requires working internal boot chain and sufficient RAM. A mounted active root cannot safely be shrunk in place; schedule offline work, reboot to recovery, revalidate target identity and confirm before any mutation. Never operate on a mounted/held partition; no automatic destructive repair, formatting, filesystem conversion or guessed disk identity. If internal boot/recovery itself is broken, external recovery media is still required.
- Test [recovery README](https://github.com/Reypaulino/ReyOS/blob/cb75a15739886326168467db432fc6d5bd7ffe4a/tools/rust-recovery/README.md) and [post-install triage](https://github.com/Reypaulino/ReyOS/blob/cb75a15739886326168467db432fc6d5bd7ffe4a/tools/rust-control-center/POST_INSTALL_TRIAGE.md) in disposable VM disks first: Limine/UEFI, dual-boot Ubuntu, Btrfs/ext4 support boundaries, ESP preservation, busy devices, interrupted action, backup and rollback. No real recovery boot or actual resize verified. Test GUI status, cancellation, and actionable logs.

### 8. Reyva
- Native Rust filter-list/Shields parser on opt-in `REYVA_RUST_SHIELDS=1`, bounded downloads and parser parity tested by CI; local Flatpak preview preparation, production manifest pin unchanged. This is not a rewrite of the Qt browser engine.
- Verify packaging and real Flatpak preview including behavior without helper, site exceptions, web apps, bookmarks, session clearing, download and private browsing.
- **Reported issue:** after fresh ReyOS reinstall/system update, Reyva installation or update triggered KDE Wallet. Capture exact dialog, originating process and install method; reproduce clean profile, check secret-service/portal/keyring integration. Do not suppress legitimate credential prompts, disable wallet globally, or expose stored secrets. Confirm install/update works for normal user.
- **Reported issue:** memory jumps, possible leak (unconfirmed). Compare parent/renderer/GPU process PSS/RSS, cache and tab count at fixed intervals; repeated tab navigation, close, idle and web-app lifecycle, with/without helper. Retain privacy behavior, don't blindly remove cache or kill processes. No actual leak fix or production release is established.

### 9. System services
- Optional Rust GPU detection CLI parity/dispatcher, update notifications, memory snapshot/watch; legacy Python fallback `REYOS_SYSTEM_SERVICES_LEGACY=1`. No permanent monitoring daemon. Use bounded local `reyos-system-services memory-watch 120 60 --pss` (private stdout), compare system available/cache with process PSS/RSS, do not upload private process details.
- **Reported NVIDIA issue:** GeForce 940MX laptop did not appear to install driver; user saw no error. Hybrid policy intentionally unchanged; determine whether installer intentionally deferred/skipped it or actual install failed. Record PCI IDs, active GPU/module, package/kernel ABI, supported Maxwell driver branch and actual render/offload; do not install a guessed latest driver or mix rolling repos with ReyOS snapshot. Check driver UI and fresh-install/full-update paths. Validate fallback and notifier behavior (may open multiple windows; do not kill active Center window).

### 10. Package Manager
- Native read-only search/inventory, orphan preview, cache accounting, repository plan with Arch vercmp and Flatpak inventory; opt-out `REYOS_PACKAGE_MANAGER_LEGACY=1`. Privileged transaction safeguards remain legacy. Test refresh, update, search, offline, package locks, signatures, confirmation/cancellation, orphan preview and fallback. Never automatically remove orphans or perform partial upgrades; verify local signed snapshot compatibility.
- **Known integration conflict:** both this branch and Control Center edit `reyos-packages/reyos-control-center-gui/PKGBUILD`, `files/usr/share/reyos/control-center/main.py` and `files/usr/share/reyos/control-center/flatpak_updates.py` (latter two relative to GUI package). Both native adapters' imports, calls, fallbacks and optional dependencies must be retained; resolve intentionally, not ours/theirs. GUI pkgrel 154 vs 156; assign one strictly higher release after comparing current main and all integration heads. Verify Gaming shadow too.

### 11. Installer + CachyOS EAC v2 evaluation
- Installer engine read-only partition mount/holder/swap audit and EFI registration hardened to exact ESP identity/create-only with existing default preserved; Calamares rel57. Deferred proprietary GPU installation to first-boot driver UI is intentional in this preview. Verify hw-driver command invocation aligns with system services executable dispatcher (not forced python3).
- Disposable UEFI VM first: fresh install, dual boot Ubuntu/Windows, multiple ESPs, existing EFI entries/order, inaccessible efivars, mounted targets, rollback. Shared ESP fallback filename EFI/BOOT/BOOTX64.EFI collision remains unresolved: don't overwrite another OS loader. No real disk/firmware writes or installation results verified by CI.
- [CachyOS EAC v2 evaluation](https://github.com/Reypaulino/ReyOS/blob/0b36110350e2cbceb36b8f959e6f75f416b8c172/docs/reyos-eac-v2-evaluation.md): `reyos-installer-engine eac-readiness` is read-only readiness reporting, not an anti-cheat implementation or enablement. Evaluate official current upstream and titles individually; validate signed trusted boot/kernel chain, TPM2/IOMMU where required, and signed compatible GPU drivers, especially 940MX. Keep Limine default unchanged; any experimental kernel/boot entry separate and reversible. Do not enroll keys automatically or weaken trust, spoof checks, bypass anti-cheat, or claim multiplayer compatibility. Do not blindly add CachyOS packages/repos to pinned ReyOS snapshots.

## Integration and release procedure

1. Use Ubuntu host for source review, supported Arch snapshot build environment for package validation, then actual ReyOS VM/physical laptop. Compare branch head against pinned SHA; do not overwrite newer fixes.
2. For each Rust crate: run cargo fmt --check, cargo test --locked, cargo clippy --locked --all-targets -- -D warnings, cargo build --release --locked. If lock missing, generate/review it first. Build PKGBUILD as unprivileged user (use packaging/ where present so makepkg scratch src/ never deletes Rust source); inspect package contents and dependencies. Run existing Python/GUI integration tests and validate fallback. Record exact command output and environment.
3. Stop after each project and send Rey results before moving to the next. Prioritize Connect build/test when owner is available, plus fresh-install triage (wallet, memory and 940MX); do not call a project done if a test is blocked. Existing VM records may be reused but recheck changes since them.
4. After independent gates, create a **separate integration candidate** from the actual current main. Integrate Control Center, system services, package manager, Gaming shadow, Installer in dependency order; resolve overlaps, then retest all. No bulk merges or direct changes to stable/signed repos. Review changes to package metadata, ISO manifest, hooks, service and shortcut state.
5. Boot disposable clean and upgrade paths, test rollback with verified prior packages, and do hardware acceptance using non-destructive tests. Never resize owner's actual Ubuntu/ReyOS disk until explicit confirmation, backup and VM evidence. Only Rey approves stable merge, signing, repo publication or ISO change.

## Claude's return handoff (one report per branch)

Record branch, reviewed/new SHA, actual build/package/CI results, VM results separately from physical hardware tests, bugs found and fixed (file paths), regressions/limitations, benchmarks with same conditions and units, fallback/rollback result, what remains, and recommendation: PASS / BLOCKED / NEEDS OWNER TEST. Update project-specific TEST-RESULTS.md or equivalent and existing bugs/fixes/developer notes where appropriate; do not overwrite earlier evidence. Send Rey a concise summary and exact commit links. No production readiness claims without evidence.
