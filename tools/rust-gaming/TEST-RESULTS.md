# Test results, 2026-12-16 (0.2.0)

Developer preview. Not merged, signed or published. Control Center behaves as before unless `REYOS_RUST_GAMING_SHADOW=1` is set, and even then it uses the Python results.

**Fixed**
- `launch` slept 150 ms before waiting, so every short run was reported as at least 150 ms.
- `PKGBUILD` moved to `packaging/`: makepkg uses `./src` as scratch space, so `-c` or `-C` next to the crate would have deleted the Rust source.
- rustfmt, one clippy error, `Cargo.lock` added.

**Checks** (Arch 2026/12/12, Rust 1.100.1): fmt and clippy `-D warnings` clean, 5 tests pass, `makepkg` OK. Codex: no problems, SHIP as a branch commit.

**Run on the released ReyOS 2026.10.18 ISO (VM)**, with this branch's `emulation.py`:

| Test | Result |
|---|---|
| Same games, same order as Python for every console: links, broken and duplicate links, hidden and linked folders, accents, spaces, mixed case | Match |
| 20,014 games | Match. One warm run each: helper 0.39 s, Python 1.4 to 1.5 s |
| Unreadable folder and a name that isn't UTF-8 | Reported as no match, Python list used |
| Helper not installed | Python list used |
| `version`, `gpus`, `metrics`, `benchmark`, `profile` | Plausible output; benchmark figures checked by hand |
| `launch` | Runs an allowed program, log mode 600; refuses `/bin/sh` and an existing log |

**Not tested:** a real game, real GPUs (the VM has none, so no VRAM or load figures), removable drives, MangoHud data. Nothing here shows better game performance.
