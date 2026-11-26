"""A tiny virtual terminal: the screen a program draws on through stdout.

Understands the escape sequences TUI programs actually use:
    ESC[H / ESC[row;colH   cursor position (1-based)
    ESC[2J ESC[J ESC[K     clear screen / to end of screen / to end of line
    ESC[nA B C D           cursor up/down/right/left
    ESC[...m               colors: 0 reset, 1 bold, 7 reverse, 30-37/90-97 fg, 39
    ESC[?25l / ESC[?25h    hide / show cursor
plus \\n (as CR+LF, like a tty with onlcr), \\r, \\b, \\t, and UTF-8 text.

The screen counts as "active" once a program clears it or moves the cursor:
from then on, stdout is a picture, not a stream of lines.
"""

import codecs

DEFAULT_ATTR = (-1, False, False)   # (fg color 0-7 or -1, bold, reverse)


class VTerm:
    def __init__(self, cols=80, rows=25):
        self.cols, self.rows = cols, rows
        self.reset()

    def reset(self):
        self.grid = [self._blank_row() for _ in range(self.rows)]
        self.cx = self.cy = 0
        self.attr = DEFAULT_ATTR
        self.cursor_visible = True
        self.active = False
        self.state, self.params = "text", ""
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")

    def _blank_row(self):
        return [(" ", DEFAULT_ATTR) for _ in range(self.cols)]

    def feed(self, data):
        for ch in self.decoder.decode(bytes(data)):
            self._char(ch)

    # ------------------------------------------------------------ parsing

    def _char(self, ch):
        if self.state == "esc":
            if ch == "[":
                self.state, self.params = "csi", ""
            else:
                self.state = "text"
            return
        if self.state == "csi":
            if ch.isdigit() or ch in ";?":
                self.params += ch
            else:
                self._csi(ch, self.params)
                self.state = "text"
            return
        if ch == "\x1b":
            self.state = "esc"
        elif ch == "\n":
            self.cx = 0
            self._linefeed()
        elif ch == "\r":
            self.cx = 0
        elif ch == "\b":
            self.cx = max(0, self.cx - 1)
        elif ch == "\t":
            self.cx = min(self.cols - 1, (self.cx // 8 + 1) * 8)
        elif ch.isprintable():
            if self.cx >= self.cols:          # wrap
                self.cx = 0
                self._linefeed()
            self.grid[self.cy][self.cx] = (ch, self.attr)
            self.cx += 1

    def _linefeed(self):
        self.cy += 1
        if self.cy >= self.rows:              # scroll up
            self.grid.pop(0)
            self.grid.append(self._blank_row())
            self.cy = self.rows - 1

    def _csi(self, final, params):
        private = params.startswith("?")
        nums = [int(p) if p.isdigit() else 0 for p in params.lstrip("?").split(";")]
        n = nums[0] or 1
        if private:
            if nums[0] == 25:
                self.cursor_visible = final == "h"
            return
        if final in "Hf":
            row = nums[0] or 1
            col = (nums[1] if len(nums) > 1 else 0) or 1
            self.cy = min(self.rows, row) - 1
            self.cx = min(self.cols, col) - 1
            self.active = True
        elif final == "J":
            if nums[0] == 2:
                self.grid = [self._blank_row() for _ in range(self.rows)]
                self.active = True
            elif nums[0] == 0:
                self._erase_line_from(self.cy, self.cx)
                for y in range(self.cy + 1, self.rows):
                    self.grid[y] = self._blank_row()
        elif final == "K":
            if nums[0] == 2:
                self.grid[self.cy] = self._blank_row()
            else:
                self._erase_line_from(self.cy, self.cx)
        elif final == "A":
            self.cy = max(0, self.cy - n)
        elif final == "B":
            self.cy = min(self.rows - 1, self.cy + n)
        elif final == "C":
            self.cx = min(self.cols - 1, self.cx + n)
        elif final == "D":
            self.cx = max(0, self.cx - n)
        elif final == "m":
            self._sgr(nums)

    def _erase_line_from(self, y, x):
        for i in range(min(x, self.cols), self.cols):
            self.grid[y][i] = (" ", DEFAULT_ATTR)

    def _sgr(self, nums):
        fg, bold, rev = self.attr
        for p in nums or [0]:
            if p == 0:
                fg, bold, rev = DEFAULT_ATTR
            elif p == 1:
                bold = True
            elif p == 22:
                bold = False
            elif p == 7:
                rev = True
            elif p == 27:
                rev = False
            elif 30 <= p <= 37:
                fg = p - 30
            elif 90 <= p <= 97:
                fg, bold = p - 90, True
            elif p == 39:
                fg = -1
        self.attr = (fg, bold, rev)
