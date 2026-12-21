# ReyOS Package Manager — Rust phase 1 (0.1.0)
Separate preview branch `feature/rust-package-manager` from main
`f4dcf2e0589d3f9f66ca6d38065f1806298a6a67`. No release or signed repo update.

## What is native
- Installed package search reads one `pacman -Q` inventory rather than up to
  61 invocations; case-insensitive substring search, sorted, maximum 60.
- Installed names for missing default-app detection.
- Orphan **preview** via `pacman -Qtdq`, moved off the Qt main thread.
- Package cache apparent-size measurement, same suffix and units as before.
- User/system installed Flatpak app inventory, user entry wins on duplicate ID.
- ReyOS repository update planning: validate metadata, compare installed and
  remote rows in Rust using Arch's actual `vercmp` for version semantics.
  Only installed packages with newer remote versions become update candidates.
- Python's existing HTTPS repo reader now caps downloaded metadata at 16 MiB,
  scans tar members without extracting to disk, bounds member count/declared
  sizes, ignores malformed package names/versions, and protects fallback
  pacman query arguments with `--`. These are preview metadata, not a
  substitute for Pacman's package signature verification.

The native crate has no third-party dependencies, no unsafe Rust, and no
network clients or transaction verbs. It calls fixed absolute query tools,
never uses a shell, and bounds subprocess query times. The existing
Control Center GUI and Python fallback remain. Installing the optional
`reyos-package-manager` package and rebuilt GUI package enables the backend;
`REYOS_PACKAGE_MANAGER_LEGACY=1` disables it, or remove the optional package.
A failed/missing native helper falls back per call; successful empty results
are not treated as failures. Flatpak remote updates and refresh are still
the existing Python logic; native inventory preserves user-first precedence
but sorts results by application ID.

## Safety boundary
Actual Pacman/Flatpak installation, signatures, dependencies, snapshot
hooks, stable/rolling channel switching, shutdown inhibition and protected
systemd update units, sudo/polkit allowlist, disk cleanup and orphan removal
are unchanged. In particular, native orphan rows never authorize removal;
the existing protected helper recomputes and filters candidates. No database
lock is removed. The plan is advisory and gets revalidated by Pacman via
the existing update transaction. The original root helper and terminal
System Tools remain untouched.

## Build and verification
From repo root:
```sh
cargo test --manifest-path reyos-packages/reyos-package-manager/Cargo.toml --locked --offline
cargo build --manifest-path reyos-packages/reyos-package-manager/Cargo.toml --release --locked --offline
REYOS_TEST_PACKAGE_ENGINE="$PWD/reyos-packages/reyos-package-manager/target/release/reyos-package-manager" python3 tests/test_rust_package_manager.py
python3 tests/test_cleanup_safety.py
```
In a disposable ReyOS VM build both packages with makepkg as a normal user;
install the preview packages together, not from production repo. GUI pkgrel
156 is based on main 154 (155 is taken by feature/rust-installer); when integrating the separate Control Center
Rust branch, resolve the additive Python import/call-site changes and choose
a pkgrel higher than every integrated branch. Do not overwrite Claude's work.

## Claude handoff / release gate
1. CI validates Rust parser/planner fixtures, adapter and original cleanup
   tests. It does not run real Arch transactions or the Qt GUI.
2. On actual ReyOS compare search, orphan preview, cache, Flatpak inventory,
   and update offers with native enabled and disabled. Compare actual
   vercmp outputs including epoch and pkgrel, stable/rolling and third-party
   ReyOS repo packages. Test offline/missing tools, no-package results,
   archive errors, duplicate Flatpak app IDs, and timeout fallback.
3. Measure package search wall time and RSS on the 940MX laptop; no speed
   claim without benchmarks. Test GUI rapid search and opening Updates.
4. Verify actual update with a disposable VM/snapshot: signature enforcement,
   stable snapshot behavior, transaction protection through desktop restart,
   cleanup protected packages, lock handling, and package rollback.
5. Review any conflicts with the Control Center Rust branch. Do not merge,
   release, or update the production package repo until owner approves.
