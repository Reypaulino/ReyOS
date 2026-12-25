"""reyos-frame: output inside the menu's border, and a real terminal for what
runs in it. Rows are read back with a tiny screen."""
import fcntl
import importlib.machinery
import importlib.util
import os
import pathlib
import pty
import re
import select
import signal
import struct
import termios
import time
import unittest

PATH = (pathlib.Path(__file__).resolve().parents[1]
        / "reyos-packages/reyos-control-center/files/usr/share/reyos/bin/reyos-frame")
loader = importlib.machinery.SourceFileLoader("reyos_frame", str(PATH))
frame = importlib.util.module_from_spec(importlib.util.spec_from_loader("reyos_frame", loader))
loader.exec_module(frame)
ON, OFF = b"\x1b]7777;on;20;1;31\x07", b"\x1b]7777;off\x07"


def rows(data):
    screen, r, c = [[]], 0, 0
    text = re.sub(r"\x1b\[[0-9;]*m", "", data.decode())
    i = 0
    while i < len(text):
        m = re.match(r"\x1b\[(\d*)([A-Z])", text[i:])
        if m:
            i += m.end()
            if m[2] == "C":
                c += int(m[1] or 1)
            elif m[2] == "K":
                screen[r] = []
            else:
                raise AssertionError(m[0])
            continue
        ch = text[i]
        i += 1
        if ch == "\r":
            c = 0
        elif ch == "\n":
            r += 1
            screen.append([])
        else:
            screen[r] += " " * (c + 1 - len(screen[r]))
            screen[r][c] = ch
            c += 1
    return ["".join(row) for row in screen]


def show(text):
    s = frame.Screen()
    return rows(s.feed(ON + text.encode() + OFF) + s.end())


class Drawing(unittest.TestCase):
    def test_every_row_has_both_borders(self):
        out = show("one\r\ntwo words that do not fit in here\r\n    indented words that wrap\r\n\r\n" + "x" * 50
                   + "\r\nwide 漢字漢字漢字漢字漢字漢字\r\n")
        self.assertEqual(out.pop(), "")
        for row in out:
            self.assertTrue(row.startswith("│ ") and row.endswith(" │"), row)
            if "漢" not in row:
                self.assertEqual(len(row), 24, row)
        text = [row[2:-2].rstrip() for row in out]
        self.assertEqual(text[:4], ["  one", "  two words that do", "  not fit in here", "    indented words"])
        self.assertEqual(text[4], "    that wrap")
        self.assertEqual("".join(text).count("x"), 50)

    def test_word_that_ends_at_the_border_keeps_its_space(self):
        self.assertEqual([r[2:-2].rstrip() for r in show("  twelve words, and a user\r\n")[:2]], ["  twelve words, and", "  a user"])
        self.assertEqual([r[2:-2].rstrip() for r in show("  twelve words, andy a user\r\n")[:2]], ["  twelve words, andy", "  a user"])

    def test_progress_backspace_colour_and_forbidden_moves(self):
        self.assertIn("  99% done", show("10%\r50%\r99% done\r\n")[0])
        self.assertIn("  short   ", show("a long line\r\x1b[Kshort\r\n")[0])
        self.assertIn("  yes ", show("yex\b \bs\r\n")[0])
        # Clearing the screen or going up would break the border.
        out = show("a\x1b[2J\x1b[H\x1b[5Ab\x1b[1;32mc\x1b[0m\x1b]0;title\x07d\r\n")
        self.assertEqual(out[0][2:-2].strip(), "abcd")

    def test_pieces_give_the_same_as_the_whole(self):
        data = b"before\r\n" + ON + "col\x1b[1;32mour é 漢 \x1b]0;t\x07 a long line of words\r\n".encode() + OFF + b"after\x1b[H"
        whole = frame.Screen()
        want = whole.feed(data) + whole.end()
        for size in (1, 2, 3, 7):
            s = frame.Screen()
            got = b"".join(s.feed(data[i:i + size]) for i in range(0, len(data), size)) + s.end()
            self.assertEqual(rows(got.replace(b"\x1b[H", b"")), rows(want.replace(b"\x1b[H", b"")), size)

    def test_outside_the_marks_nothing_is_touched(self):
        data = bytes(range(256)) + b"\x1b[2J\x1b]777"
        s = frame.Screen()
        self.assertEqual(s.feed(data) + s.end(), data)

    def test_empty_and_strange_marks(self):
        self.assertEqual(show(""), [""])
        for mark in (b"on;abc;1", b"on;5;1", b"on;99999;1", b"on;20;1m\x1b[2J", b"nothing"):
            s = frame.Screen()
            s.feed(b"\x1b]7777;" + mark + b"\x07")
            self.assertIsNone(s.frame, mark)


class Terminal(unittest.TestCase):
    def start(self, code):
        pid, fd = pty.fork()
        if pid == 0:
            os.execvp("python3", ["python3", "-B", str(PATH), "bash", "-c", code])
        self.addCleanup(os.close, fd)
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 90, 0, 0))
        return pid, fd

    def read(self, fd, text, seconds=10):
        seen, end = b"", time.time() + seconds
        while time.time() < end:
            if select.select([fd], [], [], .1)[0]:
                try:
                    seen += os.read(fd, 65536)
                except OSError:
                    break
                if text in seen:
                    return seen
        self.fail(f"{text} not in {seen}")

    def test_answers_result_and_own_terminal(self):
        pid, fd = self.start('[ "$REYOS_FRAME" = "$(tty)" ] && echo same; printf "\\033]7777;on;30;1\\007Name: "; '
                             'read -r a < /dev/tty; echo "hello $a"; printf "\\033]7777;off\\007"; exit 7')
        self.read(fd, b"Name: ")
        os.write(fd, b"rey\r")
        self.read(fd, b"hello rey")
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 7)

    def test_large_paste_and_output_at_the_same_time(self):
        pid, fd = self.start('stty -icanon -echo; echo ready; head -c 300000 /dev/zero | tr "\\0" x; echo; echo written; '
                             'n=$(head -c 60000 | wc -c); echo "read $n"')
        self.read(fd, b"ready")
        os.set_blocking(fd, False)
        left, seen, end = b"y" * 60000, b"", time.time() + 15
        while time.time() < end and b"read 60000" not in seen:
            r, w, _ = select.select([fd], [fd] if left else [], [], .1)
            if r:
                try:
                    seen += os.read(fd, 65536)
                except OSError:
                    break
            if w:
                left = left[os.write(fd, left[:4096]):]
        self.assertIn(b"read 60000", seen[-200:])
        os.waitpid(pid, 0)

    def test_killed_program_gives_the_shells_number(self):
        pid, fd = self.start("echo go; kill -TERM $$; sleep 5")
        self.read(fd, b"go")
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 143)

    def test_smaller_window_during_an_option(self):
        pid, fd = self.start('stty cols 76; printf "\\033]7777;on;78;1\\007"; echo ready; read -r a; stty size; echo ' + "w" * 70
                             + '; stty cols 90; printf "\\033]7777;off\\007"; sleep .3; stty size; echo end')
        self.read(fd, b"ready")
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 60, 0, 0))
        time.sleep(.4)
        os.write(fd, b"\r")
        seen = self.read(fd, b"end")
        self.assertIn(b"30 53", seen)
        self.assertNotIn(b"w" * 56, seen)
        self.assertIn(b"30 60", seen)
        os.waitpid(pid, 0)

    def test_ctrl_c_reaches_the_program(self):
        pid, fd = self.start('trap "echo stopped; exit 3" INT; echo ready; while :; do sleep .1; done')
        self.read(fd, b"ready")
        os.write(fd, b"\x03")
        self.read(fd, b"stopped")
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 3)

    def test_new_window_size_is_passed_on(self):
        pid, fd = self.start('trap "stty size" WINCH; echo ready; for i in {1..80}; do sleep .1; done')
        self.read(fd, b"ready")
        time.sleep(.3)
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 33, 77, 0, 0))
        self.read(fd, b"33 77")
        os.kill(pid, signal.SIGTERM)
        os.waitpid(pid, 0)

    def test_closed_window_ends_the_program(self):
        pid, fd = self.start('echo "pid $$ ."; exec sleep 60')
        inner = int(re.search(rb"pid (\d+)", self.read(fd, b" ."))[1])
        os.kill(pid, signal.SIGHUP)
        os.waitpid(pid, 0)
        for _ in range(50):
            try:
                os.kill(inner, 0)
            except ProcessLookupError:
                return
            time.sleep(.1)
        self.fail("still running")


if __name__ == "__main__":
    unittest.main()
