# ReyOS — Known Open Bugs

Bugs that are confirmed real but not yet fixed. Newest first. See `fixes.md` for the ones that *are* resolved.

Started 2026-11-02. Bugs reported before then are in `bugs-old.md` (not re-checked): move one here when it's re-confirmed.

## reyos-preload 1.0.0 only prefetches the first 128 KB of each file (2026-12-11)

One `posix_fadvise(POSIX_FADV_WILLNEED)` call reads at most the device's `read_ahead_kb` (128 KB) on current kernels, and 1.0.0 makes one call per file. Measured in a container on ext4: after launch 3 of a test app mapping an 8 MB file, 131 072 B were cached with 1.0.0. The Rust 1.1.0 asks in 128 KB pieces (8 388 608 B cached in the same test). Fixed in 1.1.0, which is built but not published (`rust-phase1-preload.md`).

## Reyva .deb (and probably Windows): no H.264/AAC video (2026-11-17)

Owner: AnimeKai (`anikai.org`) videos stopped playing after switching from the Flatpak to the `.deb` (journal: `JW Player Error 102630` on every episode). Checked with `MediaSource.isTypeSupported`/`canPlayType` in a page: the `.deb`'s PySide6 6.x pip QtWebEngine says no to `avc1.*` and `mp4a.40.2`, yes to VP9; the Flatpak (Flathub's QtWebEngine) says yes to all. The Shields list was not the cause (same failure with nothing blocked). Windows uses the same pip wheels: probably the same, not checked. Fixing it needs a QtWebEngine built with `-webengine-proprietary-codecs`. Workaround: use the Flatpak (ReyOS's `reyos-browser` already runs the Flatpak).

## xdg-desktop-portal 1.22.1 (Arch/ReyOS) locked up after a DynamicLauncher icon check (2026-11-17)

Dev VM: the first Install as App of the session left `xdg-desktop-portal` deadlocked (main thread in a futex wait, a `pool-5` worker in a nested main loop since the icon check; every portal call then timed out, so no "Create launcher" dialog and other Flatpak apps' portal calls hang too). `systemctl --user restart xdg-desktop-portal` fixed it; the next installs worked. Not reproduced a second time. Reyva 0.1.14 times out its portal calls and writes the launcher itself instead. Upstream bug, not reported yet.

**Again on the laptop, 2026-12-04:** Install as App of ReyBeat at 16:52:57 (`xdg-desktop-portal-validate-icon: getpwuid_r(): failed due to unknown user id (1000)`), then every portal call got no reply until logout at 17:03: Reyva (`Settings.ReadAll`, `FileChooser version`), Dolphin (`Failed to register with host portal`). Reyva 0.1.16 no longer drops web apps or freezes on it, but Qt still waits ~25 s per portal call at Reyva's start (about 45 s before the window). Until fixed upstream: `systemctl --user restart xdg-desktop-portal` (or log out and back in).

**Third time, laptop 2026-12-11:** Install as App of ReyBeat (icon check 10:22:00, no dialog); Reyva 0.1.17 then took ~3 minutes to show a window. An install two minutes earlier had worked. A core of the stuck portal shows a worker thread in a nested main loop and the main thread in a futex wait (the lock itself is inferred). Reyva 0.1.18 no longer asks the portal to install web apps and sends a notification when the portal is stuck at start; other apps can still trigger it. Still to do: check for a newer xdg-desktop-portal, then report it upstream.
