# ReyOS Games modern UI: review (2027-01-01)

Reviewed `feature/reyos-games-modern-ui` at dd556b6 (Claude: real app run; Codex: independent read-only review). **Verdict on dd556b6: FIX before merging.** The findings below were then fixed on `review/games-modern-ui`.

## Fixed on this branch (2027-01-01)
- All three "Must fix" bugs and the whole "Should fix" list.
- Found while fixing: every page change froze the window for about 0.9 s, because each card built its whole right-click menu. It's now built when first opened: about 0.1 s (software drawing, 300 games).
- Found by Codex in the fixes: when the chosen console's last game went away, Enter could start an unrelated game. Fixed.
- New `tests/test_games_ui.py`: the real window and backend, offscreen, 8 tests. It fails on dd556b6 and passes here. The Node test and the 43 other Python test files pass too.
- Found by the owner (2027-01-02), also in main: no cover for God of War and Devil May Cry 3. thumbnails.libretro.com lists their USA picture but the link is a 404, and only that one was tried. Now the game's other releases are tried too (`tests/test_boxart.py`; both real covers downloaded).
- Found while adding controller navigation: the arrow keys stopped on a game menu's hidden entries ("Uninstall…" on a console game), and the message after changing a controller button never showed. Both fixed.
- Found by Codex, also in main: closing one Windows game's Uninstall window while it was still measuring and opening another's could uninstall the first game under the second one's name. Late answers are now ignored.
- Unchanged: the folder scan still blocks the window with very large libraries (about 1.4 s for 10,000 games, 1.8 s on main), and there is no navigation with a controller.

## How it was tested
The real `games.py` and QML, offscreen (software drawing) on ReyOS, in a throwaway home with empty placeholder ROMs. Starting a game, cover downloads and controllers were replaced with fakes. Sizes: 1366x768 (300 games), 522x504 minimum (40), 1920x1080 (10,000), and an empty library.

## Must fix (reproduced in the real app)
1. **Downloaded covers vanish after changing page** (`onCoverReady`). It updates `gamesByPath`, a separate copy from `allGames`. Coming back shows no cover, and it isn't fetched again because it is already cached. Update `allGames` by index together with the visible model.
2. **Refresh can start the wrong game** (`fillGrid`). Selected game 32, refreshed, pressed Return: game 0 started. Restore the selection by path after rebuilding.
3. **Arrow keys on the top tabs** move the highlighted tab but not the page (Consoles highlighted, Library shown). Space then opens it. Check `systemTabs` too.

## Should fix
- Keypad Enter does nothing in the grid (reproduced); the right-click menu has no keyboard access (code reading).
- At minimum size on Home, "Controller settings" spills out of its card with two pads, and only a strip of the games is visible (seen).
- Empty library: the Home cards float with large gaps above and below (seen).
- From code reading, not reproduced: opening Settings/Consoles doesn't cancel cover downloads; a cancelled download can still replace a newer cover; an old cover worker finishing can cause 50 ms polling during the next download; "Open games folder" no longer opens the chosen console's folder; the text saying covers come from thumbnails.libretro.com is gone; uninstalled games stay in the launch history; cards have no accessibility names; turning off a game's controller list isn't kept across pages.

## Passed
- No QML warnings; paging, last page (209 pages), search, console filter, launch history, controller connect (fake pads), covers switched off.
- 10,000 games: scan plus console counts about 1.4 s, was about 1.8 s on main (empty files, local disk). It still blocks the window on each return to it, as before.
- Controller check about 7 ms every 1.8 s while the window is active.
- `tests/test_games_ui_model.js` passes, but its mock shares objects, so it can't see bug 1.
- Six existing test files pass (pc_games_drives_saves, ps2_gpu, remote_play, kernel_status, steam_vulkan, system_health). The rest of the suite was not run.

## Not tested
Real controllers, real game starts, real cover downloads, PC games in the list, GPU drawing/Wayland, the six Looks, network storage.

## Next
The owner tries it on the laptop with a real controller and game. Then, with the owner's OK: merge, version bump, publish. "Not tested" above still applies.
