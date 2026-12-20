# Test results, 2026-12-16 (0.2.0)

Developer preview. Not merged, signed or published; Konsole, `reyos-terminal` and the shortcuts stay.

**Fixed**
- It didn't compile: `spawn_async` takes a one-argument callback, and `glib::regex_escape_string` doesn't exist.
- With a split tab, Copy, Paste, zoom and search always used the left pane. They now use the pane last used in that tab, also after switching tabs.
- Shortcuts are handled before the terminal sees them, so Ctrl+Shift+C copies and isn't sent to the shell.
- Middle-click, Shift+Insert and Ctrl+Shift+Insert skipped the multi-line paste confirmation.
- After clicking Paste, Enter pasted again. Toolbar buttons no longer take the focus.
- Search passed the wrong PCRE2 flag (VTE needs MULTILINE) and now treats the text literally.
- Folder names were dark blue on dark. The 16 colors are now readable.
- `PKGBUILD` moved to `packaging/`: makepkg uses `./src` as scratch space, so `-c` or `-C` next to the crate would have deleted the Rust source.
- rustfmt, clippy, `Cargo.lock` added.

**Checks** (Arch 2026/12/12, Rust 1.100.1): fmt and clippy `-D warnings` clean, 3 tests pass, `makepkg` OK. Codex: three passes, its findings fixed, last verdict SHIP as a branch commit.

**Run on the released ReyOS 2026.10.18 ISO** (VM, Plasma X11): ReyOS banner, accented text, split, paste target per pane and tab, paste guard (button, Ctrl+Shift+V, middle click, Shift+Insert; cancel and accept), copy, Ctrl+C, search through 3000 lines, `top`, resize, shell exit, closing tab and window (shells and foreground jobs end, a disowned job survives).

**Not tested:** Wayland, real hardware, vim, tmux, SSH, input methods, Ctrl+Shift+Insert, speed or memory against Konsole.

**Known gaps:** white toolbar on X11; middle click always pastes, so programs that use the mouse don't receive it; text over 1 MB isn't pasted and nothing says so.
