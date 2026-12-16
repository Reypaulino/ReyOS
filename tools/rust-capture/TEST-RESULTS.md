# Test results, 2026-12-16 (0.3.0)

Developer preview. Not merged, signed or published; `reyos-screenshot`, Spectacle and the current shortcuts stay.

**Fixed**
- Every screenshot crashed: `ashpd` was built for tokio but driven from async-std. It now uses its async-std feature.
- Cancelling a new screenshot threw away the edited image already open.
- Horizontal and vertical arrows were refused.
- KDE keeps the unedited original in `~/Pictures`. The app now shows its path, because redacting doesn't change that file.
- Recording: a finished or partial video was deleted if saving, the encoder or the disk failed. It is now kept and its path shown.
- Recording: Stop and Close did nothing while KDE's consent dialog was open, and Close during a recording left the window open.
- `PKGBUILD` needed `gst-plugin-pulse`, which Arch doesn't have (`gst-plugins-good` holds the plugin), so it could never install.
- `PKGBUILD` moved to `packaging/`: makepkg uses `./src` as scratch space, so `makepkg -c` or `-C` next to the crate would have deleted the Rust source.
- rustfmt, clippy, `Cargo.lock` added.

**Checks** (Arch 2026/12/12, Rust 1.100.1): fmt and clippy `-D warnings` clean, 6 tests pass, `makepkg` OK. Codex review: several passes, serious findings fixed, last verdict SHIP as a branch commit.

**Run on the released ReyOS 2026.10.18 ISO (VM)**

| Session | Tested |
|---|---|
| X11 (what the live ISO starts) | Screenshot, cancel. On 0.2 plus these fixes: crop, redact (pixels checked black), undo, copy (same pixels as the saved file), save (mode 600), refuse to overwrite, bad coordinates, Ctrl+C in a text field |
| Wayland | Screenshot, blur, text, save. Recording: playable VP8 `.mkv` at 1280x800, refuse to overwrite, consent denied, target created during the recording, full disk, Close during consent, Close during recording |

**Recording doesn't work on X11.** KDE's portal refuses: "screen sharing is not available in X11 sessions". This needs an owner decision before it can replace anything.

**Not tested:** microphone and system audio, hardware encoding, real hardware, several or scaled screens, long recordings, suspend, the Spectacle buttons and `--legacy-mode`, the shortcut template, rectangle and arrow through the window (arrow has a unit test).

**Known gaps:** white window on X11 (dark on Wayland); coordinates are typed, not drawn; full-screen shots on X11 can include KDE's own dialog; a kept recording has a hidden name like `.tmpXXXXXX`.
