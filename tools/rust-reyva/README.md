# Reyva Rust preview — Phase 1 (Claude review)

The hosts/filter-list parser is now a dependency-free, memory-safe Rust CLI
engine. It runs only at filter-list parsing time, not on each network request.
The matching logic, HTTPS upgrades, QtWebEngine, QML, browsing profiles,
password vault and web-app session behavior are unchanged. A native list
parse uses exactly the same normalization and exclusions for supported ASCII
input; Unicode, incompatible protocol, missing executable and process errors
fall back to the legacy parser. No list text is sent to a new network service.
Downloaded lists are capped at 32 MiB per source; another valid source can
still succeed. Cached lists and the existing minimum rule count remain intact.

## Test and build

From the repo root:
```sh
cargo test --manifest-path tools/rust-reyva/Cargo.toml --locked --offline
cargo build --manifest-path tools/rust-reyva/Cargo.toml --release --locked --offline
REYVA_TEST_ENGINE="$PWD/tools/rust-reyva/target/release/reyva-shields-engine" python3 tests/test_rust_reyva.py
python3 tests/test_reyva_core.py
```

The current Arch package is a Flatpak launcher; installing a host executable
alone does not make it accessible inside the sandbox. Generate a local
preview manifest instead of changing the pinned release manifest:
```sh
python3 flatpak/prepare-rust-preview.py
cd flatpak
flatpak-builder --user --force-clean --disable-rofiles-fuse --install-deps-from=flathub --default-branch=rust-preview build-dir local-rust-preview.yaml
flatpak-builder --run build-dir local-rust-preview.yaml env REYVA_RUST_SHIELDS=1 /app/bin/com.reyapps.Reyva
```
Use a disposable Linux test account/VM with no existing browser data. The
preview uses the original app ID and runtime, so a different branch alone
does not isolate the user's profile. The generator adds the matching Rust
SDK extension, builds offline in the sandbox and places the executable next
to reyva_core.py. Check extension availability for the installed KDE SDK.
No production manifest pin, Flathub submission, signed release, or app
version has changed. The feature is opt-in with REYVA_RUST_SHIELDS=1.

## Release checklist

- Verify the native and fallback domain counts on real cached/fetched lists,
  Shields site exceptions, blank/error responses, page loading and web apps.
- Benchmark parsing and peak RSS before claiming a speed or memory improvement.
- Compare browser and QtWebEngine renderer RSS/PSS during extended browsing
  and after tab close; this parser change does not diagnose renderer leaks.
- Reproduce the fresh install/update KDE Wallet prompt separately; never
  disable the wallet or expose credentials. Confirm explicit password
  operations, ordinary launch, and Flatpak installation in a clean account.
- Validate actual Flatpak runtime build/start and both opt-in and opt-out.
- Do not merge or publish until Claude and the owner approve the results.

## Follow-up: wallet and memory stability (2026-12-20)

See [Claude's test and release handoff](../../docs/HANDOFF-REYVA-WALLET-MEMORY-2026-12-20.md).
The separate stability branch includes non-activating passive wallet access,
an explicit Unlock Wallet action, bounded autofill, and download/tab cleanup.
Run `python3 tests/test_reyva_wallet.py` and `node tests/test_reyva_autofill.js`;
the preview workflow also runs the Jeepney-specific tests using the same
verified wheel as the Flatpak manifest. Real KDE and QtWebEngine behavior
must still be tested before release.
