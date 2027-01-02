# ReyOS Games with a controller

In reyos-control-center-gui 1.0.0-169.

| Button | Does |
|---|---|
| D-pad, left stick | Move (hold to repeat) |
| Bottom button (A, ✕; Nintendo: A on the right) | Choose, start the game |
| Right button (B, ○; Nintendo: B at the bottom) | Close the menu or dialog, else back to Home |
| Start, top button (Y, △) | The chosen game's menu |
| LB / RB | Previous, next tab |

- `pad_navigation.py` reads the pads through evdev without grabbing them, only while a ReyOS Games window has the focus, so playing never moves the library behind the game. Nothing is acted on for 0.3 s after coming back, 1 s after starting a game, and during the controller setup. Steam's virtual copy of a pad is skipped.
- The same game isn't started again for 15 s, unless another window came to the front meanwhile (also for mouse and keyboard).
- Pads with the kernel's usual button codes work at once; others need ReyOS's controller setup first (its profile says which button is which).
- `qml/PadNavigation.qml` moves the keyboard focus to the nearest control, stays inside an open dialog, and sends keys to menus and lists. A line with the buttons shows at the bottom once a controller was used.
- Text and number fields are skipped: searching still needs a keyboard. Other programs' windows (the file picker, Control Center, Lutris) don't follow the controller.
- Tests: `tests/test_games_pad.py` (reader through pipes, and the real window offscreen).

The owner tried it on the laptop with a real controller (2027-01-02). Only one real controller was tried, so Nintendo pads and pads that need the setup first are tested with simulated input only.
