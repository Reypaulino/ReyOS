"""Moving around ReyOS Games with a game controller.

Reads the connected controllers (evdev, never grabbed) only while the
window is in front, so playing a game never moves the library behind it,
and turns buttons, D-pad and left stick into a few actions for the window.
"""
import os
import re
import time

from PySide6.QtCore import QObject, QSocketNotifier, QTimer, Signal

import emulation

EV_SYN, SYN_DROPPED = 0x00, 3
ABS_X, ABS_Y, ABS_HAT0X, ABS_HAT0Y = 0x00, 0x01, 0x10, 0x11
DPAD = {0x220: "up", 0x221: "down", 0x222: "left", 0x223: "right"}
# The kernel's names for the usual gamepad buttons: by place, not by letter.
SOUTH, EAST, NORTH = 0x130, 0x131, 0x133
BUTTONS = {SOUTH: "accept", EAST: "back", NORTH: "menu", 0x13B: "menu", 0x136: "previous", 0x137: "next", **DPAD}
# Pads without those codes need ReyOS's controller setup (RetroPad names).
PROFILE = {"b": "accept", "a": "back", "x": "menu", "start": "menu", "l": "previous", "r": "next",
           "up": "up", "down": "down", "left": "left", "right": "right"}
AXIS_NAMES = {ABS_X: ("left", "right"), ABS_Y: ("up", "down")}
DIRECTIONS = ("up", "down", "left", "right")
# Steam's virtual copy of a pad: following it too would do everything twice.
STEAM_VIRTUAL = (0x28DE, 0x11FF)
REPEAT_FIRST, REPEAT_NEXT = 400, 130
STICK_ON, STICK_OFF = 0.6, 0.4


def button_actions(info, fd, brand):
    if SOUTH in info["keys"]:
        actions = dict(BUTTONS)
        if brand == "nintendo":  # A, the one that confirms, is on the right
            actions[SOUTH], actions[EAST] = "back", "accept"
        return actions
    try:
        text = emulation.profile_path(info["name"]).read_text()
    except (OSError, UnicodeDecodeError):
        return dict(DPAD)
    codes = {str(n): code for code, n in emulation._button_indices(info, fd)[0].items()}
    actions = dict(DPAD)
    for key, number in re.findall(r'^input_(\w+)_btn\s*=\s*"(\d+)"', text, re.M):
        if key in PROFILE and number in codes:
            actions[codes[number]] = PROFILE[key]
    return actions


class _Pad:
    def __init__(self, path, fd, info, brand):
        self.path, self.fd = path, fd
        self.buttons = button_actions(info, fd, brand)
        self.ranges = {}
        self.held = {}  # button code or axis -> direction
        for axis in (ABS_X, ABS_Y):
            if axis in info["axes"]:
                value, low, high = emulation._absinfo(fd, axis)
                if high > low:
                    self.ranges[axis] = (low, high)
                    # Already pushed (from the game): only counts once let go.
                    where = emulation._norm(value, low, high)
                    if abs(where) >= STICK_ON:
                        self.held[-1 - axis] = AXIS_NAMES[axis][where > 0]


class PadNavigator(QObject):
    """action: up, down, left, right, accept, back, menu, previous, next."""
    action = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._known, self._pads, self._notifiers = [], {}, {}
        self._active = self._setup = False
        self._quiet_until = 0.0
        self._repeat = QTimer(self)
        self._repeat.timeout.connect(self._repeat_now)
        self._direction = ""

    def set_active(self, active):
        """The window came to the front, or left it."""
        if active == self._active:
            return
        self._active = active
        if active:
            # The press that closed the game isn't meant for the library.
            self.quiet(300)
        self._update()

    def set_controllers(self, pads):
        self._known = [p["path"] for p in pads]
        self._update()

    def set_setup(self, running):
        """The step-by-step setup asks for every button: don't act on them.
        Closed meanwhile, so they're opened with the new setup afterwards."""
        self._setup = running
        if not running:
            self.quiet(500)
        self._update()

    def quiet(self, milliseconds):
        self._quiet_until = max(self._quiet_until, time.monotonic() + milliseconds / 1000)
        self._stop_repeat()

    def close(self):
        self._active = False
        self._update()

    def _update(self):
        wanted = self._known if self._active and not self._setup else []
        for path in [p for p in self._pads if p not in wanted]:
            self._drop(path)
        for path in wanted:
            if path not in self._pads:
                self._open(path)

    def _open(self, path):
        try:
            fd, info = emulation._open_pad(path)
        except OSError:
            return
        # Looked at again: another device can have taken over the path.
        if not emulation._is_gamepad(info) or (info["vendor"], info["product"]) == STEAM_VIRTUAL:
            os.close(fd)
            return
        try:
            pad = _Pad(path, fd, info, emulation.controller_brand(info["vendor"], info["name"]))
        except OSError:
            os.close(fd)
            return
        self._pads[path] = pad
        notifier = QSocketNotifier(fd, QSocketNotifier.Type.Read, self)
        notifier.activated.connect(lambda *_: self._read(path))
        self._notifiers[path] = notifier

    def _drop(self, path):
        notifier = self._notifiers.pop(path)
        notifier.setEnabled(False)
        notifier.deleteLater()
        os.close(self._pads.pop(path).fd)
        self._stop_repeat()

    def _read(self, path):
        pad = self._pads.get(path)
        if pad is None:
            return
        size = emulation._EVENT.size
        try:
            data = os.read(pad.fd, size * 64)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:  # unplugged or switched off
            self._drop(path)
            return
        for at in range(0, len(data) - size + 1, size):
            _s, _us, kind, code, value = emulation._EVENT.unpack_from(data, at)
            # An action can close this pad (the window went away).
            if path not in self._pads:
                return
            self._event(pad, kind, code, value)

    def _event(self, pad, kind, code, value):
        if kind == EV_SYN and code == SYN_DROPPED:
            pad.held.clear()
            self._stop_repeat()
        elif kind == emulation.EV_KEY and code in pad.buttons and value in (0, 1):
            action = pad.buttons[code]
            if action in DIRECTIONS:
                self._hold(pad, code, action if value else "")
            elif value:
                self._emit(action)
        elif kind == emulation.EV_ABS and code in (ABS_HAT0X, ABS_HAT0Y):
            names = ("left", "right") if code == ABS_HAT0X else ("up", "down")
            self._hold(pad, -1 - code, "" if value == 0 else names[value > 0])
        elif kind == emulation.EV_ABS and code in pad.ranges:
            names = AXIS_NAMES[code]
            where = emulation._norm(value, *pad.ranges[code])
            held = pad.held.get(-1 - code, "")
            if abs(where) >= STICK_ON:
                # Pushed diagonally, the first direction stays the one.
                other = pad.held.get(-1 - (ABS_Y if code == ABS_X else ABS_X), "")
                if not other:
                    self._hold(pad, -1 - code, names[where > 0])
            elif held and abs(where) < STICK_OFF:
                self._hold(pad, -1 - code, "")

    def _hold(self, pad, source, direction):
        if pad.held.get(source, "") == direction:
            return
        if direction:
            pad.held[source] = direction
            if self._muted():
                return  # held since before: it counts from the next press
            self._direction = direction
            self._repeat.start(REPEAT_FIRST)
            self._emit(direction)
        else:
            released = pad.held.pop(source, "")
            if released == self._direction:
                self._stop_repeat()

    def _repeat_now(self):
        self._repeat.setInterval(REPEAT_NEXT)
        self._emit(self._direction)

    def _stop_repeat(self):
        self._repeat.stop()
        self._direction = ""

    def _muted(self):
        return not self._active or self._setup or time.monotonic() < self._quiet_until

    def _emit(self, action):
        if action and not self._muted():
            self.action.emit(action)
