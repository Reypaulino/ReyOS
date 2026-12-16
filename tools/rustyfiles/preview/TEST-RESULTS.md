# Test results, 2026-12-16 (0.2.0)

Developer preview. Not merged, signed or published; Dolphin stays the file manager.

**Fixed**
- Copy or Move while a folder was still loading used the previous folder. Actions now wait for the load.
- "Desktop Trash" did nothing on ReyOS: GIO's `trash:///` needs gvfs, which ReyOS doesn't ship. It now opens Dolphin's trash through `xdg-open`.
- One deleted or unreadable entry stopped the whole folder from opening.
- Names that aren't UTF-8 looked the same in the list and the trash dialog. They are now shown escaped.
- Text preview failed on files over 64 KB when the cut split a character, and on symlinks.
- Both panes reload after an operation; dialogs belong to the main window; a failed folder says which one is still shown.
- `PKGBUILD` moved to `packaging/`: makepkg uses `./src` as scratch space, so `makepkg -c` or `-C` next to the crate would have deleted the Rust source.
- rustfmt, `Cargo.lock` added.

**Checks** (Arch 2026/12/12, Rust 1.100.1): fmt and clippy `-D warnings` clean, 4 tests pass, `makepkg` OK. Status text now wraps (checked on X11, after that review). Codex reviewed four times and its serious findings were fixed; last verdict SHIP as a branch commit.

**Run on the released ReyOS 2026.10.18 ISO** (VM, Plasma X11): browse, copy, move, rename, trash, open the trash, preview, refuse to overwrite on copy and move (contents checked on disk), FIFO refused, non-UTF-8 name, unreadable folder, install, launch from the desktop file.

**Open, low severity (Codex):** finishing an operation can cancel a folder change that is still loading; a file of exactly 65,537 bytes with a broken last character is previewed as text.

**Not tested:** Wayland, real hardware, USB or network drives, large folders, partial copies on a full disk, speed or memory against Dolphin.

**Known gaps:** white window on ReyOS's dark desktop; regular files and links only, no folder copy or move; the rest is in `README.md`.
