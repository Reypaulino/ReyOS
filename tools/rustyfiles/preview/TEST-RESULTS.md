# Test results, 2026-12-28 (0.5.1, fixes from Codex's review of 0.5.0)

24 tests, clippy `-D warnings` and fmt pass. A text that mentions `%PDF-` is shown as text. A read that hangs no longer holds up the next file: after one second it is left behind, at most four at a time. Open in the preview looks at the file off the UI thread. Clicked through with a frozen FUSE folder: its file stays on "Loading…", the window keeps working, and files elsewhere are shown.

# Test results, 2026-12-28 (0.5.0, Quick Preview, handoff Gate 2 part 1)

23 tests, clippy `-D warnings` and fmt pass on the stable snapshot (2026/12/26); the package builds and installs.

**What it does:** Space (or the button) opens a pane that follows the selection: text (first 64 KB), PNG, JPEG, WebP, GIF (first frame) and BMP pictures, PDF pages with page and zoom buttons. Other files say so. Selecting never starts another app; double-click works as before, and Open does the same from the pane.

**Limits and safety:** by content, not by name. Pictures: Rust decoders, 100 MB file, 30000 px a side, 400 MB memory. PDF: Poppler in bubblewrap, without network, home or /etc, only the opened file as its input; 2 GB memory, 15 s. One file is read at a time, the newest wish wins, and closing the pane ends it and frees the content. Nothing is stored on disk. Without a working sandbox there is no PDF preview, never an unprotected one.

**Clicked through in a container (X11):** text, photo, two-page PDF, .docx, pipe, quick scrolling, next page, zoom, split view, 900 px window, Escape, Space inside the filter box. File checksums unchanged, no helper left running.

**Not tested:** Wayland by hand, password-locked PDF, very large real PDFs, network drives. **Not reviewed by Codex** (usage limit; the owner said to go ahead).

**Not in it yet:** Word, Excel, PowerPoint and OpenDocument files, SVG, HEIC, previous/next file buttons.

# Test results, 2026-12-28 (0.4.0, Trash view and roomier layout)

18 tests, clippy `-D warnings` and fmt pass on the stable snapshot (2026/12/26); the package builds, installs and has all its libraries.

**Trash**, clicked through in a container (X11) with throwaway files, disk checked after each step: open from the sidebar, restore a file and a folder, refuse to replace a newer file, restore an item with an empty `.trashinfo` to Home, file shortcuts do nothing in the Trash, Enter in the Empty question cancels. Empty deletes only what was counted: a file trashed meanwhile and one replaced under the same name both stay. With a filter on, the question says it includes items not shown.

**Layout** (handoff Gate 1), looked at in screenshots: 500, 720, 900, 1150 and 1280 px, single and split, 200% scale, a dark and a light palette, long path, long and non-UTF-8 names. Changed after the first look: content was cut off in narrow windows, a grey band behind the toolbar, the Appearance icon, and a long path now shows its end.

**Not tested:** Wayland by hand, 150% scale, each of the six other Looks, long drive names, a very large Trash, restoring to another drive (refused by design).

**Known limits:** a folder restored by another program at the very moment Empty deletes it can lose files. On network and FUSE drives that lack the kernel's "don't replace" rename, GIO checks first instead, as before.

# Test results, 2026-12-17 (0.3.0, Dolphin-style layout)

Developer preview, local package only. Not merged, signed or published; Dolphin stays the file manager.

**Checks** (ReyOS laptop, Rust stable via rustup, gtk4 0.10): cargo fmt, clippy `--all-targets -D warnings` clean, 5 tests pass (4 operations/lib, 1 theme parser). Release build packaged as `reyos-box-rust-preview-0.3.0-1` and installed with pacman on the owner's laptop.

**Automated UI run** (throwaway folder, scripted GTK window): copy + paste into the other view, Back, cut + paste all succeeded and were checked on disk. Split-view screenshot reviewed: Places, Devices, path bar, toolbar, active-view outline. Live theme: switching the KDE Look to ReyOS Slate recolored the open window without a restart.

**Independent review:** not done yet. Codex is not installed on the ReyOS laptop (Ubuntu partition, where it lived, is damaged). Required before any merge.

**Open:** single-view screenshot in the test harness came back empty (harness issue, the real window renders). Folder copy/move, cross-drive move, drag and drop, context menu, grid view, clipboard sharing with other apps and in-app Trash are not implemented. Not tested: Wayland on other hardware, large folders, full disk, network drives, speed or memory against Dolphin.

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

## 0.3.0 (2026-12-18, ReyOS laptop)
- Codex review of the Dolphin-style layout: FIX, then 3 follow-up rounds to SHIP.
  Fixed: unchanged rename of a non-UTF-8 name corrupted it; a program renamed to a
  document name (e.g. .pdf) was handed to the default app (now sniffed from the
  first 4 KB, on a worker thread, binary formats only); a stale open after
  navigating away.
- Accepted limits: file swapped between select and confirm (same as Dolphin);
  "Desktop Trash" opens trash:/ in the default file manager; reload after an
  operation can interrupt a navigation in progress.
- Arch container: cargo fmt --check, clippy -D warnings, release build OK; runs 6 s
  under Xvfb without crashing. Not yet tried on the laptop desktop.
