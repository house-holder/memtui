"""A stand-in for a curses window, so the whole UI can run headless in tests.

    ui = make_ui()                  # a UI on a 150x45 fake screen
    keys(ui, "mov rax, 42\\n")       # type, as if at the keyboard
    assert "000000000000002A" in screen(ui)
"""

import curses
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class FakeScreen:
    def __init__(self, h=45, w=150):
        self.h, self.w = h, w
        self.erase()

    def getmaxyx(self):
        return self.h, self.w

    def addstr(self, y, x, s, attr=0):
        for i, ch in enumerate(s):
            if not (0 <= y < self.h and 0 <= x + i < self.w):
                raise curses.error("addstr out of range")
            self.grid[y][x + i] = ch

    def erase(self):
        self.grid = [[" "] * self.w for _ in range(self.h)]

    clear = erase

    def text(self):
        return "\n".join("".join(r).rstrip() for r in self.grid)

    def refresh(self): pass
    def move(self, y, x): pass
    def keypad(self, flag): pass
    def bkgd(self, ch, attr=0): pass
    def timeout(self, ms): pass


def fake_curses():
    """Patch the curses functions that need a real terminal."""
    curses.COLORS, curses.COLOR_PAIRS = 256, 32767
    for name, fn in {
        "start_color": lambda: None, "use_default_colors": lambda: None,
        "init_pair": lambda *a: None, "has_colors": lambda: True,
        "color_pair": lambda n: n << 8, "curs_set": lambda v: None,
        "mousemask": lambda m: (m, 0), "mouseinterval": lambda v: None,
        "def_prog_mode": lambda: None, "reset_prog_mode": lambda: None,
        "endwin": lambda: None, "update_lines_cols": lambda: None,
        "keyname": lambda k: {546: b"kLFT5", 561: b"kRIT5", 567: b"kUP5", 526: b"kDN5"}.get(
            k, b"?"),
    }.items():
        setattr(curses, name, fn)


_tmp = tempfile.mkdtemp(prefix="memtui-test-")
os.environ["XDG_CONFIG_HOME"] = os.path.join(_tmp, "config")
os.environ["XDG_STATE_HOME"] = os.path.join(_tmp, "state")


def make_ui(h=45, w=150, path=None, persist=False, size=None):
    fake_curses()
    from memtui.tui import UI
    ui = UI(FakeScreen(h, w), size, path, persist=persist)
    ui.draw()
    return ui


def keys(ui, *seq, run_limit=2_000_000):
    """Feed keys: strings are typed char by char ('\\n' = Enter), ints are
    curses key codes. Runs started by a key are driven to completion."""
    for item in seq:
        for ch in ([item] if isinstance(item, int) else list(item)):
            ui.handle_key(ch)
            steps = 0
            while ui.running and steps < run_limit:
                before = ui.m.steps
                ui.run_tick()
                steps += max(1, ui.m.steps - before)
            if ui.lesson:
                ui.lesson.check()
            ui.draw()


def screen(ui):
    return ui.scr.text()
