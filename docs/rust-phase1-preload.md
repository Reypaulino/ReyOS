# Rust migration, phase 1: reyos-preload 1.1.0 — results

Phase report for `docs/REYOS_RUST_MIGRATION_HANDOFF.md`. **Status: stopped at the phase gate.** Built and tested in containers and a throwaway ReyOS VM; **not published** (`reyos-pages` untouched). Waiting for the laptop tests below and the owner's approval.

## Where it is

- Source on `main`: `7cd021e6` (Rust port), `24a06650` (no `unsafe`, fmt). Package dir `reyos-packages/reyos-preload/`.
- Changed files: `Cargo.toml`, `Cargo.lock`, `rust/main.rs` (new), `PKGBUILD`, `reyos-preload.install` (new); `files/usr/share/reyos/bin/reyos-preloadd` (Python) removed from the package. The service file is unchanged.
- Built package (not in any repo): `~/junk/preload-rust/out/reyos-preload-1.1.0-1-x86_64.pkg.tar.zst`; the rollback package is the published `reyos-preload-1.0.0-1-any.pkg.tar.zst` (same folder, copied from `reyos-pages`). Both are also in the laptop handoff folder.

## Old and new

| | 1.0.0 (Python) | 1.1.0 (Rust) |
|---|---|---|
| Program | `python3 /usr/share/reyos/bin/reyos-preloadd` | `/usr/share/reyos/bin/reyos-preloadd` (one binary, 483 KB, links only libc/libgcc) |
| Arch | `any`, needs `python` | `x86_64`, `gcc-libs glibc systemd`; builds with `cargo` (`--locked`/`--frozen`, tests run in `check()`) |
| Behaviour | scan `/proc/*/maps` every 10 s, learn files per program, prefetch on launch, gated on load and free memory | same rules and limits, same `state.json` (either version reads the other's) |
| Prefetch | one `posix_fadvise(WILLNEED)` per file | `WILLNEED` in 128 KB pieces (see the bug below) |
| Stop | waits for the 10 s sleep to end | SIGTERM/SIGINT wake it at once (signal-hook socket pair), saves state, exits |
| Upgrade | — | `post_upgrade`: `systemctl try-restart` so the Rust program takes over right away (nothing happens in a chroot/ISO build) |

Unchanged: `Nice=19`, `IOSchedulingClass=idle`, `MemoryMax=64M`, `StateDirectory=reyos-preload`, enabled at build time by `customize_airootfs.sh`. It only prefetches regular files that running programs had mapped, up to 32 MiB a file and 64 MiB per launch; it never runs anything.

**Bug found in 1.0.0 (also open in `bugs.md`):** on current kernels one `WILLNEED` call reads at most the device's `read_ahead_kb` (128 KB here), so 1.0.0 only ever warmed the first 128 KB of each file. 1.1.0 asks in 128 KB pieces. This changes how much gets prefetched, so the benchmark should show whether it helps or hurts.

## Commands

- Build and test: `cargo fmt --check`, `cargo clippy --locked --all-targets -- -D warnings`, `cargo test --locked` (archlinux container); package: `makepkg -f` in an archlinux container (`~/junk/preload-rust/out/build.sh`).
- Same-results check: `PRELOAD_PARITY_IN=input.json PRELOAD_PARITY_OUT=dir cargo test parity -- --ignored` against the Python file's own functions (`~/junk/preload-rust/parity/`).
- Prefetch test: `~/junk/preload-rust/live/workload.sh` (container, file on a bind-mounted ext4 folder: overlayfs hides the page cache from `fincore`).
- Package lifecycle: `~/junk/preload-rust/out/vm-run.sh` + `vm-test.sh` (ReyOS 2026.10.18 live ISO in QEMU, from RAM, no disk).

## Tests actually run (2026-12-11)

- **Code:** `#![forbid(unsafe_code)]`; fmt clean; clippy with `-D warnings` clean; 12 unit tests pass (maps parsing, state load/bad state, prune order and ties, prefetch rules/budget/size limits, launch learning, idle rules, `/proc`/`/sys` parsing, signal wake-up). Dependencies: indexmap, serde, serde_json, rustix, signal-hook.
- **Same results as 1.0.0:** host's real state (200 programs) inflated to 260 programs / 10 060 files: pruned state identical (including order) and identical prefetch lists for all 200 kept programs.
- **Prefetch (container, ext4, 8 MB file mapped by a test app, 4 launches):**
  - Rust: launch 3 and 4 had **8 388 608 B** cached 12 s after start.
  - Python 1.0.0: **131 072 B** (the bug above).
  - Both learned launches = 4; launches 1–2 nothing yet (needs 3 launches by design).
- **Cost (container, same run):**
  - Memory (RSS): Rust 2.3–2.5 MB, Python 11.5–12.2 MB.
  - CPU to scan 400 new processes: Rust 90 ms, Python 110 ms.
  - CPU for 2 scans with nothing new: Rust 0 ms, Python 10 ms.
  - Stop after SIGTERM: Rust 1–11 ms, Python 0.88 s.
- **Real ReyOS (2026.10.18 live ISO, kernel 7.2.9, QEMU), 1.0.0 → 1.1.0 → suspend → 1.0.0 → 1.1.0 → removed:**
  - Upgrade with `pacman -U` (3.5 s): service restarted on the Rust binary (RSS 2.9 MB), limits kept (MemoryMax 64M, Nice 19, idle I/O), learned state kept (81 programs, test launches 8 → 12), one daemon process only.
  - `systemctl stop`: 36 ms.
  - Suspend to RAM (`PM: suspend entry (deep)` … `exit`, woken by QEMU): same process after resume, still learning (launches 15).
  - Rollback with `pacman -U` 1.0.0: the old Rust process keeps running until restarted (1.0.0 has no install script); after `systemctl restart`, Python runs alone, reads the Rust-written state (launches 18), no errors in the journal.
  - Remove (`pacman -R`): files gone, state kept; the running daemon keeps going until stopped or reboot (1.0.0 behaves the same: no `pre_remove`).
- **Signed-repo update (earlier build, before the `unsafe` removal):** archlinux snapshot 2026/12/05 container, 1.0.0 from the live repo → 1.1.0 from a signed `file://` copy, signature required and accepted.

## Not run yet (needs the laptop: `~/reyos-handoff/preload-rust/HANDOFF.md`, P1–P6)

- Benchmarks on the same laptop, kernel and snapshot: original vs Rust vs preload disabled, 5 runs each, median and range: idle RSS/PSS and CPU, `systemd-analyze` boot, disk I/O, cold/warm app starts (after a reboot, no cache dropping), game frame times and 1% lows (MangoHud).
- 24 h use with suspend, network changes and restarts.
- Update from the signed repo for the final build; real shutdown/reboot on hardware.
- Results go into this file even if Rust loses.

## Security review

- No `unsafe` (compiler-enforced). Runs as root like 1.0.0 (needs every `/proc/<pid>/maps`), with the same systemd limits; no network, no new privileges, no commands run.
- Reads: `/proc/*/exe`, `/proc/*/maps`, `/proc/loadavg`, `/proc/meminfo`, `/sys/devices/system/cpu/online`, its own state. Writes: only `/var/lib/reyos-preload/state.json` (temp file + rename).
- Opens files only read-only and only to `fadvise`; non-regular files, files over 32 MiB and paths that aren't UTF-8 are skipped; `[pseudo]` entries ignored.
- Missing, unreadable or broken state → starts fresh; a process that exits mid-scan is skipped; if signals can't be set up it exits with an error (systemd logs it).

## Known issues

- Rollback needs a manual `sudo systemctl restart reyos-preloadd` (1.0.0 has no install script).
- Removing the package leaves the running daemon until reboot (same as 1.0.0).
- The bigger prefetch (whole files, up to 64 MiB per launch) is untested on real hardware; if the laptop shows slower starts or stutter, the piece loop can be capped lower.
- Only x86_64 (ReyOS is x86_64 only).

## Rollback

`sudo pacman -U reyos-preload-1.0.0-1-any.pkg.tar.zst && sudo systemctl restart reyos-preloadd` — state is kept. Check: `systemctl status reyos-preloadd` shows `python3`.

## Next recommendation

Run the laptop benchmarks and 24 h test. If Rust is no worse anywhere: publish 1.1.0 to `reyos-pages` (rebuild, sign, `repo-add`, update test from the signed repo) after the owner approves. Phase 2 not started.

## 2026-12-16: 1.1.0-2 (validation fixes) built, reviewed and tested

Not merged, signed or published. The laptop tests P1–P6 are still to do.

**Changed on top of 27700901:** `open_regular()` opens with `O_PATH`, accepts only a regular file, then reopens that same file through `/proc/self/fd`. A path swapped for a device or FIFO is never opened for reading. `ScanBudget` holds the 64 MB cap for a whole scan, doesn't charge the same file twice and stops when the machine gets busy. Three new tests.

**Build checks** (Arch 2026/12/12, Rust 1.100.1): fmt and clippy `-D warnings` clean, 15 tests pass, 1 ignored (parity). `makepkg` OK. `systemd-analyze verify` clean, `security` exposure 7.3 (root is kept, it's needed to read every process's maps). Codex reviewed the code, unit, scriptlet and PKGBUILD: no problems found.

**Tested in a VM booted from the released ReyOS 2026.10.18 ISO** (kernel 7.2.9, full Plasma session):

| Test | Result |
|---|---|
| Upgrade while 1.0.0 is running | Rust daemon running straight away, no `NeedDaemonReload`, learned launches kept (2, then 5) |
| Old state permissions | folder 755 → 700, file 644 → 600 |
| Prefetch after cache drop | 0 bytes cached below 3 launches, 8,388,608 of 8,388,608 from then on |
| Program and file in a normal user's home | learned (the hardening hides nothing needed) |
| Learned file replaced by a FIFO | daemon keeps running |
| Suspend (S3) and resume | same PID, still prefetches |
| Stop | 24 ms |
| Reinstall while disabled and stopped | stays disabled and stopped |
| Remove | no process left, learned data kept |
| Roll back to 1.0.0 | Rust daemon keeps running until `systemctl daemon-reload && systemctl restart reyos-preloadd`; then Python runs and reads the same state |
| Memory (RSS, one reading, few programs) | Rust 2.8 MB, Python 13.2 MB |

**Not tested:** real hardware, game stutter, 24 h stability, ISO build with this package, memory pressure in the VM.
