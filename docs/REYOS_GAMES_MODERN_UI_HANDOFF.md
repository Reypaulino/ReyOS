# ReyOS Games modern UI — experimental branch

## Scope
Redesign the existing Kirigami/QML ReyOS Games application without replacing its emulators or the Control Center backend. Owner requested a simple game-first home with the connected controller visible and setup actions moved to Settings; collections can contain thousands of games.

## Implementation
- Home: most recently accepted/successful launch (not automatic save-state resume), up to six additional games and real names of currently connected controllers. Controller polling only while the window is active; existing setup wizard reused.
- Library: original PC/console filters and global debounced search, 48 games per page with previous/next and direct page number. GridView remains virtualized; smaller capped asynchronous cover decoding. No new emulator or Rust runtime dependency.
- Consoles: use existing installed systems and collection counts; choose a console to browse its library or open Settings when empty.
- Settings: both import paths, games folder, refresh, cover download preference, controller wizard, Lutris, Remote Play and links to existing Gaming Setup for emulator/BIOS/storage/GPU/GameMode/MangoHud controls. Existing right-click per-game operations, malware scan/quarantine, uninstall, shrink, resolution, GPU, windowed mode and controller layouts are preserved.
- Cover worker receives only the current page plus, on Home, the featured game. It cancels superseded requests and retains just the latest pending selection, rather than enqueuing a large collection. Discovery/metadata still scans the filesystem; benchmark cold library scans on real hardware.
- Local launch history is capped at 24 paths in QSettings; missing games are ignored. No automatic emulator save-state restoration.
- No package version bump, no publishing or ISO build. Test this branch before merging. Follow the current app update workflow once approved.

## Validation
- `node tests/test_games_ui_model.js` executes actual QML pagination/filter functions in a JS harness with 10,000 generated game entries, including the last page, global search, console filters, Home recents, missing entries and empty library; each cover request is bounded.
- Python syntax compile for games.py passed. No Qt runtime/PySide6/Kirigami renderer was available in this environment, so visual sizing and native integration remain unverified. Test on real ReyOS before shipping.

## Claude checklist
1. Run QML lint, launch ReyOS Games with a scratch home and no ROMs; fix any QML warnings or clipping at 1366×768, 1920×1080 and window minimum size. Verify keyboard focus, arrow navigation, Enter and right-click actions.
2. Test real controller connect/disconnect (Xbox/other pad), setup, two pads, after focus change and game launch. Verify no scan loop or excessive CPU.
3. Test a scratch library with 1,000 and 10,000 placeholder entries; measure initial discovery time, page changes, search, cover CPU/RAM and remote/network storage. Do not invoke launch on dummy files. Confirm only visible page covers are fetched, changing pages rapidly and toggling downloads during fetch is safe.
4. Verify actual PS2/DS/GBA/PC launches, failure history handling, history persistence, add/shrink/import progress, PC install/uninstall, scan, per-game settings, custom covers, external library folders and Sunshine.
5. Check all six system color themes and ensure dark/light theme legibility; UI follows Kirigami colors. Prototype had extra favorites/theme switches; native branch deliberately keeps current system theme and original library controls. Compare the prototype with the native layout before publishing.
6. Run existing regression tests, bump reyos-control-center-gui pkgrel only when approved, then build/sign/publish the app-only package using normal ReyOS workflow. No ISO rebuild.
