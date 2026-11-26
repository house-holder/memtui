"""Drawing: every pane of the UI. Mixed into the UI class.

Screen layout (top to bottom):
    title bar
    [lesson box]                        │ registers
    memory / source / screen / help     │ stack
    [explain panel]                     │ code
    ── separator ───────────────────────┴──────────
    console                │ program output
    > prompt
"""

import curses
import os
import re

from . import explain
from .assembler import DIRECTIVES, strip_comment
from .common import IO_KINDS, MIN_LOG, REG_ROWS, SIDE_W, SPLIT_MIN_W
from .isa import OPCODE, ALIASES, RBP, REGS, RSP, disasm

CELL_W = {"hex": lambda g: 2 * g, "dec": lambda g: len(str(256 ** g - 1)),
          "sdec": lambda g: len(str(-(256 ** g // 2))), "bin": lambda g: 8 * g}
SIZE_WORDS = {"byte", "word", "dword", "qword", "ptr"}
TOKEN = re.compile(r"""("(?:\\.|[^"\\])*"?|'(?:\\.|[^'\\])*'?)   # string or char
                     |(0[xX][0-9a-fA-F_]+|0[bB][01_.]+|\d[\d_]*)  # number
                     |([A-Za-z_.$][\w.$]*)                       # word
                     |(\s+)|(.)""", re.X)
LABEL_AT_START = re.compile(r"(\s*)([A-Za-z_.][\w.]*:)(?!\S)")


def fmt_cell(v, mode, g, cw):
    if mode == "hex":
        return f"{v:0{cw}X}"
    if mode == "bin":
        return f"{v:0{cw}b}"
    if mode == "sdec" and v >> (8 * g - 1):
        v -= 1 << (8 * g)
    return f"{v:>{cw}}"


def wrap_text(text, room):
    """Split text into pieces of at most room chars, at spaces when possible."""
    parts = []
    while len(text) > room:
        cut = text.rfind(" ", room // 2, room + 1)
        if cut <= 0:
            cut = room
        parts.append(text[:cut])
        text = text[cut:].lstrip(" ")
    return parts + [text]


def highlight(line):
    """Syntax-highlight one line of assembly as (text, role) segments."""
    code = strip_comment(line)
    comment = line[len(code):]
    segs, pos, first = [], 0, True
    m = LABEL_AT_START.match(code)
    if m:
        segs += [(m.group(1), ""), (m.group(2), "syn_lbl")]
        pos = m.end()
    for t in TOKEN.finditer(code, pos):
        s, num, word, space, other = t.groups()
        if s is not None:
            body = s[1:-1] if len(s) >= 2 else s
            segs.append((s, "syn_num" if s[0] == "'" and len(body.replace("\\", "")) <= 1
                         else "syn_str"))
        elif num is not None:
            segs.append((num, "syn_num"))
        elif word is not None:
            low = word.lower()
            if first and (low in OPCODE or low in ALIASES):
                role = "syn_op"
            elif low in DIRECTIVES or low in SIZE_WORDS:
                role = "syn_dir"
            elif low in REGS:
                role = "syn_reg"
            elif first and code[t.end():t.end() + 1] == ":":
                role = "syn_lbl"
            else:
                role = ""
            first = False if low not in ("times",) else first
            segs.append((word, role))
        else:
            segs.append((space or other, ""))
    if comment:
        segs.append((comment, "syn_com"))
    return segs


class DrawMixin:
    # ------------------------------------------------------------ primitives

    def put(self, y, x, s, attr=0, maxw=None):
        h, w = self.scr.getmaxyx()
        if 0 <= y < h and 0 <= x < w:
            lim = w - x if maxw is None else min(w - x, maxw)
            if lim <= 0:
                return
            try:
                self.scr.addstr(y, x, s[:lim], attr)
            except curses.error:
                pass

    def cursor(self, visible):
        try:                        # some terminals (vt100, dumb) can't hide it
            curses.curs_set(visible)
        except curses.error:
            pass

    def role(self, r):
        return r if isinstance(r, int) else self.c.get(r, 0)

    def put_segs(self, y, x, segs, maxw, base=0):
        """Draw (text, role) segments; returns the x after the last one."""
        end = x + maxw
        for text, r in segs:
            if x >= end:
                break
            self.put(y, x, text, self.role(r) | base, maxw=end - x)
            x += len(text)
        return x

    def heat(self, g, zero=False, pal=None):
        pal = pal or self.c
        age = self.m.gen - g
        if age == 0:
            return pal["hot"]
        if age == 1:
            return pal["warm"]
        if age <= 3:
            return pal["cool"]
        return pal["dim"] if zero else pal[""]

    def explain_visible(self):
        geo = getattr(self, "geo", None)
        if geo is not None:
            return geo["explain_h"] > 0
        return self.settings["explain"] != "off"

    # ------------------------------------------------------------ layout

    def layout(self, h, w):
        s = self.settings
        log_h = max(MIN_LOG, min(s["log"], h - 8))
        if h < 30:                                   # short terminal: keep room for memory
            log_h = max(MIN_LOG, min(log_h, max(MIN_LOG + 1, (h - 10) // 3)))
        sep_y = h - 2 - log_h
        body_h = sep_y - 1
        sb = s["sidebar"]
        side_w = SIDE_W if (sb == "on" and w >= SIDE_W + 24) or \
            (sb == "auto" and w >= SIDE_W + 32) else 0
        if self.view == "screen" and sb == "auto" and side_w and \
                w - side_w - 1 < self.m.tty.cols + 2 <= w:
            side_w = 0                       # let the program's 80-column screen fit
        main_w = w - side_w - (1 if side_w else 0)
        lesson_h = 0
        if self.lesson:
            lesson_h = min(self.lesson.height(main_w), max(0, body_h - 6))
        rest = body_h - lesson_h
        mode = s["explain"]
        explain_h = 0
        if mode == "on" and rest >= 10 or \
                mode == "auto" and rest >= 24 and self.view != "screen":
            explain_h = min(12, max(5, rest // 3))
        wide = bool(explain_h and side_w and main_w < 90)   # span under the sidebar too
        return {"h": h, "w": w, "log_h": log_h, "sep_y": sep_y, "body_h": body_h,
                "side_w": side_w, "main_w": main_w, "lesson_h": lesson_h,
                "explain_h": explain_h, "explain_wide": wide, "view_top": 1 + lesson_h,
                "view_h": body_h - lesson_h - explain_h, "io_x": 0}

    def draw(self):
        scr, c, m = self.scr, self.c, self.m
        scr.erase()
        h, w = scr.getmaxyx()
        geo = self.geo = self.layout(h, w)
        if geo["body_h"] < 5 or geo["main_w"] < self.lw + 12:
            self.put(0, 0, "terminal too small: make it bigger (or Ctrl+↓ shrinks the console)",
                     c["err"])
            scr.refresh()
            return
        tty = m.tty
        if tty.active and not self.tty_seen:
            self.tty_seen, self.view = True, "screen"
            self.say("program took over its screen · F2 toggles screen/memory", "warn")
        main_w, top, vh = geo["main_w"], geo["view_top"], geo["view_h"]
        if geo["lesson_h"]:
            self.draw_lesson(1, main_w - (1 if geo["side_w"] else 0), geo["lesson_h"])
        if self.view == "help":
            self.draw_help(top, main_w, vh)
        elif self.view == "screen":
            self.draw_screen(top, main_w, vh)
        elif self.view == "source":
            self.draw_source(top, main_w, vh)
        else:
            self.draw_memory(top, main_w, vh)
        side_h = geo["body_h"] - (geo["explain_h"] if geo["explain_wide"] else 0)
        if geo["side_w"]:
            for y in range(1, 1 + side_h):
                self.put(y, main_w, "│", c["box"])
            self.draw_side(main_w + 1, geo["side_w"], side_h)
        if geo["explain_h"]:
            self.draw_explain(top + vh, w if geo["explain_wide"] else main_w,
                              geo["explain_h"])
        self.draw_title(w)
        self.draw_log(geo["sep_y"], w, geo["log_h"])
        if self.picker:
            self.cursor(0)
            self.picker.draw(h, w)
        elif self.bits:
            self.draw_bits(h - 1, w)
        elif self.nav is not None:
            self.draw_nav(h - 1, w)
        elif self.src_cur is not None:
            self.draw_src_status(h - 1, w)
        else:
            self.draw_prompt(h, w)
        scr.refresh()

    # ------------------------------------------------------------ title & prompt

    def draw_title(self, w):
        m = self.m
        if self.running:
            if self.run_mode:
                state = {"until": "RUNNING to target", "finish": "FINISHING"}.get(
                    self.run_mode["kind"], "RUNNING")
            else:
                state = f"RUNNING {self.delay}ms" if self.delay else "RUNNING max"
        else:
            state = "HALTED" if m.halted else "READY"
        if m.exit_code is not None:
            state = f"EXIT {m.exit_code}"
        name = os.path.basename(self.prog_path) if self.prog_path else "no program"
        io = f"stdin {m.stdin_pos}/{len(m.stdin)} │ " if m.stdin else ""
        left = (f" memtui │ {name} │ {state} │ step {m.steps} │ {io}{m.size:#x} B"
                f"{'' if self.pinned else ' auto'} ")
        hints = ["F1 help", "^O open", "F5 run", "F8 step", "F3 source", "F4 explain",
                 "F6 theme"]
        right = ""
        for hnt in hints:
            cand = (right + " · " + hnt) if right else hnt
            if len(left) + len(cand) + 3 > w:
                break
            right = cand
        right = f" {right} " if right else ""
        bar = left + " " * max(0, w - len(left) - len(right)) + right
        self.put(0, 0, bar[:w].ljust(w), self.c["head"])

    def draw_prompt(self, h, w):
        c = self.c
        self.cursor(1)
        hint = self.input_hint() if (self.inp or self.completion) else None
        if hint and self.geo["log_h"] >= 2:
            self.put(h - 2, 0, " " * w, c["text"])
            self.put_segs(h - 2, 1, hint, w - 2)
        if self.running and not self.inp:
            self.put(h - 1, 0, "> ", c["label"] | curses.A_BOLD)
            self.put(h - 1, 2, "running · any key or F5 pauses · + faster · - slower", c["dim"])
            self.cursor(0)
            return
        room = w - 3
        off = max(0, self.cur - room)
        self.put(h - 1, 0, "> ", c["label"] | curses.A_BOLD)
        self.put(h - 1, 2, self.inp[off:off + room], c["text"])
        if not self.inp and self.view == "help":
            self.put(h - 1, 2, "try an example from the page · Esc or ⏎ closes help", c["dim"])
        try:
            self.scr.move(h - 1, min(2 + self.cur - off, w - 1))
        except curses.error:
            pass

    # ------------------------------------------------------------ memory

    def mem_geometry(self, width):
        s = self.settings
        g, mode = s["group"], s["mem"]
        cw = CELL_W[mode](g)
        gutter = self.lw + 3
        asc = s["ascii"]

        def xoff(k):
            return k * (cw + 1) + (k * g) // 8

        def need(n):
            return gutter + xoff(n // g - 1) + cw + (3 + n if asc else 0) + 1

        if asc and need(max(8, g)) > width:      # too narrow: bytes matter more than text
            asc = False
        n = None
        if s["cols"] and s["cols"] % g == 0 and need(s["cols"]) <= width:
            n = s["cols"]
        if n is None:
            for cand in (256, 128, 64, 32, 16, 8, 4, 2, 1):     # powers of 2: round rows
                if cand % g == 0 and need(cand) <= width:
                    n = cand
                    break
        n = n or g
        ascii_x = gutter + xoff(n // g - 1) + cw + 3 if asc else None
        return {"g": g, "cw": cw, "gutter": gutter, "xoff": xoff, "n": n, "mode": mode,
                "ascii_x": ascii_x}

    def draw_memory(self, y0, width, height):
        c, m, s = self.c, self.m, self.settings
        mg = self.mem_geometry(width)
        n, g, cw, gutter, xoff = mg["n"], mg["g"], mg["cw"], mg["gutter"], mg["xoff"]
        self.n = n
        map_on = s["map"] and height >= 6
        hdr_y = y0 + (1 if map_on else 0)
        data_y = hdr_y + 1
        rows = self.rows = max(1, y0 + height - data_y)
        total = -(-m.size // n)
        top_row = self.top // n
        if self.focus is not None:
            fr = self.focus // n
            if fr < top_row:
                top_row = fr
            elif fr >= top_row + rows:
                top_row = fr - rows + 1
            self.focus = None
        top_row = max(0, min(top_row, total - rows))
        self.top = top_row * n
        self.geo["mem"] = dict(mg, data_y=data_y, rows=rows, top=self.top)
        if map_on:
            self.draw_map(y0, width, gutter, self.top, self.top + rows * n)

        self.put(hdr_y, 0, "addr".rjust(self.lw), c["dim"])
        for k in range(n // g):
            self.put(hdr_y, gutter + xoff(k), f"{k * g:02X}"[:cw].ljust(min(cw, 2)), c["dim"])
        if mg["ascii_x"]:
            self.put(hdr_y, mg["ascii_x"], "ascii", c["dim"])

        ins = m.fetch(m.rip) if 0 <= m.rip < m.size else None
        pc_lo, pc_hi = m.rip, m.rip + (ins.length if ins else 8)
        sp, bm, nav = m.regs[RSP], self.bits, self.nav
        bps = self.bps
        watched = set()
        for wt in self.watches:
            if wt["kind"] == "mem":
                watched.update(range(wt["addr"], wt["addr"] + wt["len"]))
        tints = c["tint_free"] is not None
        mode = mg["mode"]
        mem, mem_gen = m.mem, m.mem_gen
        for r in range(rows):
            base = (top_row + r) * n
            if base >= m.size:
                break
            y = data_y + r
            end = min(base + n, m.size)
            hot = any(mem_gen[i] == m.gen for i in range(base, end))
            in_stack = end > m.stack_limit
            self.put(y, 0, f"{base:0{self.lw}X}",
                     (c["edit"] if in_stack else c["label"]) | (curses.A_BOLD if hot else 0))
            self.put(y, self.lw, " │ ", c["box"])
            for k in range(0, end - base, g):
                a0 = base + k
                a1 = min(a0 + g, end)
                v = int.from_bytes(mem[a0:a1], "little")
                pal = None
                if tints and a0 >= m.stack_limit:
                    pal = c["tint_used"] if a0 >= sp else c["tint_free"]
                    if a1 < end:
                        gap = xoff((k + g) // g) - xoff(k // g) - cw
                        self.put(y, gutter + xoff(k // g) + cw, " " * gap, pal[""])
                gen = max(mem_gen[a0:a1])
                attr = self.heat(gen, v == 0, pal)
                if pc_lo < a1 and a0 < pc_hi:
                    attr = c["pc"]
                elif any(a in bps for a in range(a0, a1)):
                    attr = c["bp"]
                if sp < a1 and a0 < sp + 8:
                    attr |= curses.A_UNDERLINE
                if watched and any(a in watched for a in range(a0, a1)):
                    attr |= curses.A_UNDERLINE | curses.A_BOLD
                text = fmt_cell(v, mode, a1 - a0, cw)
                if bm and a0 <= bm["addr"] < a1:
                    if g == 1:
                        text = fmt_cell(bm["val"], mode, 1, cw)
                    attr = c["sel"]
                elif nav is not None and a0 <= nav < a1:
                    attr = c["cursor"]
                self.put(y, gutter + xoff(k // g), text, attr)
            if mg["ascii_x"]:
                ax = mg["ascii_x"]
                self.put(y, ax - 2, "│", c["box"])
                for a in range(base, end):
                    v = mem[a]
                    ok = 32 <= v < 127
                    attr = self.heat(mem_gen[a], not ok)
                    if nav is not None and nav <= a < nav + g:
                        attr = c["cursor"]
                    elif pc_lo <= a < pc_hi:
                        attr = c["pc"]
                    self.put(y, ax + a - base, chr(v) if ok else "·", attr)

    def draw_map(self, y, width, gutter, vis_lo, vis_hi):
        """One row: the whole address space, squeezed. code █ data ▓ free · stack ░/█."""
        c, m = self.c, self.m
        bar_w = width - gutter - 1
        if bar_w < 8:
            return
        self.put(y, 0, "map".rjust(self.lw), c["dim"])
        self.put(y, self.lw, " │ ", c["box"])
        regions = self.prog.regions if self.prog else []
        sp = m.regs[RSP]
        per = m.size / bar_w
        mem = m.mem
        for i in range(bar_w):
            lo = int(i * per)
            hi = max(lo + 1, int((i + 1) * per))
            kinds = {k for a, b, k in regions if a < hi and lo < b}
            if "code" in kinds:
                ch, role = "█", "map_code"
            elif "data" in kinds:
                ch, role = "▓", "map_data"
            elif hi > m.stack_limit:
                ch, role = ("█", "map_stack") if hi > sp else ("░", "map_stack")
            elif any(mem[lo:hi]):
                ch, role = "▒", "map_data"
            else:
                ch, role = "·", "map_free"
            attr = c[role]
            if lo < vis_hi and vis_lo < hi:
                attr |= curses.A_UNDERLINE
            if lo <= m.rip < hi:
                ch, attr = "▲", c["pc"]
            self.put(y, gutter + i, ch, attr)

    # ------------------------------------------------------------ explain

    def draw_explain(self, y0, width, height):
        c = self.c
        title, rows = self.explain_content(width - 2)
        bar = f"─ {title} "
        tail = " F4 hides "
        self.put(y0, 0, (bar + "─" * width)[:max(0, width - len(tail))] + tail, c["box"],
                 maxw=width)
        self.put(y0, 2, title, c["title"], maxw=width - 4)
        for i, row in enumerate(rows[:height - 1]):
            self.put_segs(y0 + 1 + i, 1, row, width - 2)
        if len(rows) > height - 1:
            self.put(y0 + height - 1, max(0, width - 12), " …more ", c["dim"])

    def explain_content(self, width):
        m = self.m
        key = (m.gen, self.nav, width, id(self.last_exec), self.settings["group"])
        if self.explain_cache and self.explain_cache[0] == key:
            return self.explain_cache[1]
        if self.nav is not None:
            a = self.nav
            lab = self.where(a)
            region = self.region_of(a)
            title = f"inspect {self.fa(a)}" + (f" {lab}" if lab else "") + f" · {region}"
            rows = explain.inspect(m, a, self.symbols)
        else:
            le = self.last_exec
            if le and "calc" in le:
                title = f"calc  {le['expr']}"
                rows = explain.calc_rows(le["calc"])
                self.explain_cache = (key, (title, rows))
                return title, rows
            if le and le["gen"] == m.gen and le["ins"] and le["tx"]:
                where = f"{self.fa(le['addr'])} " if le["addr"] is not None else "typed: "
                title = f"explain {where}{disasm(le['ins'], self.labels)}"
                try:
                    rows = explain.explain_step(m, le["addr"], le["ins"], le["tx"],
                                                self.labels, width)
                except Exception as e:      # never let the explainer take the UI down
                    rows = [[(f"(can't explain this one: {e})", "dim")]]
            else:
                title, rows = "explain", []
            nxt = m.fetch(m.rip) if 0 <= m.rip < m.size and not m.halted else None
            if nxt:
                what = explain.WHAT.get(nxt.op, "")
                rows = rows + [[("next   ", "dim"), (f"{self.fa(m.rip)}  ", "label"),
                                (disasm(nxt, self.labels), "syn_op"), (f"   {what}", "dim")]]
            if not le:
                rows = self.wrap_rich("Step an instruction (⏎ or F8), or type one like "
                                      "`mov al, 0b1010`, and this panel shows exactly what it "
                                      "did, bit by bit.", width) + rows
        self.explain_cache = (key, (title, rows))
        return title, rows

    def region_of(self, a):
        m = self.m
        if self.prog:
            for lo, hi, kind in self.prog.regions:
                if lo <= a < hi:
                    return kind
        if a >= m.stack_limit:
            return "stack (in use)" if a >= m.regs[RSP] else "stack (free)"
        return "free memory"

    # ------------------------------------------------------------ lesson box

    def draw_lesson(self, y0, width, height):
        c = self.c
        title, rows, footer = self.lesson.render(width - 4)
        self.put(y0, 0, ("┌─ " + title + " ").ljust(width - 1, "─") + "┐", c["box"], maxw=width)
        self.put(y0, 3, title, c["title"], maxw=width - 6)
        for i in range(height - 2):
            y = y0 + 1 + i
            self.put(y, 0, "│", c["box"])
            self.put(y, width - 1, "│", c["box"])
            if i < len(rows):
                self.put_segs(y, 2, rows[i], width - 4)
        self.put(y0 + height - 1, 0, ("└─ " + footer + " ").ljust(width - 1, "─") + "┘",
                 c["box"], maxw=width)

    # ------------------------------------------------------------ help

    def help_rows(self, width):
        """Lay out the help markup: headings, example lines, wrapped prose with
        `code` spans. Returns a list of rows, each a list of (text, attr)."""
        c = self.c
        rows = []
        for line in self.help_lines:
            if line.startswith("# "):
                if rows:
                    rows.append([])
                rows.append([(line[2:], c["title"])])
            elif line.startswith("  "):
                code, sep, note = line.partition(" ; ")
                rows.append([(code, c["ok"])] + ([(" ; " + note, c["dim"])] if sep else []))
            elif not line.strip():
                rows.append([])
            else:
                rows += self.wrap_rich(line, width)
        return rows

    def wrap_rich(self, text, width):
        words = []                       # (word, attr, glued to previous)
        parts = text.split("`")
        for i, part in enumerate(parts):
            attr = self.c["label"] if i % 2 else self.c["text"]
            for j, w in enumerate(part.split(" ")):
                if w:   # glued: touches the previous span with no space between
                    words.append((w, attr, j == 0 and i > 0 and not parts[i - 1].endswith(" ")))
        rows, row, used = [], [], 0
        for w, attr, glued in words:
            gap = 0 if glued or not row else 1
            if row and not glued and used + gap + len(w) > width:
                rows.append(row)
                row, used, gap = [], 0, 0
            if gap:
                row.append((" ", 0))
            row.append((w, attr))
            used += gap + len(w)
        if row:
            rows.append(row)
        return rows

    def draw_help(self, y0, width, height):
        c = self.c
        rows = self.help_rows(max(20, width - 3))
        self.help_h = height - 1
        self.help_scroll = max(0, min(self.help_scroll, len(rows) - self.help_h))
        more = len(rows) - self.help_scroll - self.help_h
        bar = f"─ help: {self.help_title} "
        tail = " Esc/F1 close · PgUp/PgDn · help <name> "
        self.put(y0, 0, (bar + "─" * width)[:max(0, width - len(tail))] + tail, c["box"],
                 maxw=width)
        for i, row in enumerate(rows[self.help_scroll:self.help_scroll + self.help_h]):
            self.put_segs(y0 + 1 + i, 1, row, width - 1)
        if more > 0:
            self.put(y0 + height - 1, max(0, width - 14), f" ↓ {more} more ", c["warn"],
                     maxw=width)

    # ------------------------------------------------------------ program screen

    def draw_screen(self, y0, width, height):
        """The program's terminal (stdout through vterm), in a box."""
        c, t = self.c, self.m.tty
        title = f" /dev/tty {t.cols}×{t.rows} · F2 memory "
        self.put(y0, 0, ("┌─" + title).ljust(t.cols + 1, "─") + "┐", c["box"], maxw=width)
        colors = c["screen"]
        for y in range(t.rows):
            sy = y0 + 1 + y
            if sy >= y0 + height:
                break
            self.put(sy, 0, "│", c["box"])
            row, x = t.grid[y], 0
            while x < t.cols:                     # draw runs of same-attribute cells
                attr = row[x][1]
                end = x
                while end < t.cols and row[end][1] == attr:
                    end += 1
                fg, bold, rev = attr
                a = (colors[fg] if 0 <= fg < 8 else c["text"]) \
                    | (curses.A_BOLD if bold else 0) | (curses.A_REVERSE if rev else 0)
                self.put(sy, 1 + x, "".join(ch for ch, _ in row[x:end]), a, maxw=width - 1 - x)
                x = end
            if t.cursor_visible and y == t.cy and t.cx < t.cols:
                self.put(sy, 1 + t.cx, row[t.cx][0], curses.A_REVERSE, maxw=width - 1 - t.cx)
            self.put(sy, 1 + t.cols, "│", c["box"], maxw=width - 1 - t.cols)
        if y0 + 1 + t.rows < y0 + height:
            self.put(y0 + 1 + t.rows, 0, "└" + "─" * t.cols + "┘", c["box"], maxw=width)

    # ------------------------------------------------------------ source view

    def draw_source(self, y0, width, height):
        c, m, p = self.c, self.m, self.prog
        if not p:
            self.put(y0 + 1, 2, "no program loaded · Ctrl-O to open one", c["dim"])
            return
        lines = p.lines
        rip_line = p.line_of.get(m.rip)
        bp_lines = {p.line_of[a] for a in self.bps if a in p.line_of}
        counts = {}
        if self.settings["counts"]:
            for a, n in m.counts.items():
                ln = p.line_of.get(a)
                if ln:
                    counts[ln] = counts.get(ln, 0) + n
        rows = self.rows = max(1, height - 1)
        focus = self.src_cur or (rip_line if getattr(self, "src_follow", True) else None)
        if focus:
            if focus - 1 < self.src_top + 1 or focus - 1 >= self.src_top + rows - 1:
                self.src_top = focus - 1 - rows // 3
        self.src_top = max(0, min(self.src_top, len(lines) - rows))
        name = os.path.basename(self.prog_path or "")
        at = f"line {rip_line}" if rip_line else f"rip {self.fa(m.rip)} (not in source)"
        head = f"─ source: {name} · {at} "
        tail = " Tab: line cursor · F3 memory "
        self.put(y0, 0, (head + "─" * width)[:max(0, width - len(tail))] + tail, c["box"],
                 maxw=width)
        self.put(y0, 2, f"source: {name}", c["title"])
        cw = max((len(str(v)) for v in counts.values()), default=0)
        num_w = len(str(len(lines)))
        self.geo["src"] = {"y0": y0 + 1, "rows": rows, "top": self.src_top}
        for i in range(rows):
            ln = self.src_top + i + 1
            if ln > len(lines):
                break
            y = y0 + 1 + i
            mark = "▶" if ln == rip_line else ("●" if ln in bp_lines else " ")
            mattr = c["pc"] if ln == rip_line else (c["err"] if ln in bp_lines else c["dim"])
            self.put(y, 0, mark, mattr)
            self.put(y, 2, f"{ln:>{num_w}}", c["dim"] if ln != rip_line else c["label"])
            x = 3 + num_w
            if cw:
                n = counts.get(ln)
                self.put(y, x + 1, f"{n:>{cw}}×" if n else " " * (cw + 1), c["cool"])
                x += cw + 2
            x += 1
            text = lines[ln - 1].expandtabs(8)
            if ln == rip_line:
                self.put(y, x, text.ljust(width - x), c["pc"], maxw=width - x)
            else:
                self.put_segs(y, x, highlight(text), width - x)
            if ln == self.src_cur:
                self.put(y, 0, "›", c["cursor"])
                self.put(y, 2, f"{ln:>{num_w}}", c["cursor"])

    def draw_src_status(self, y, w):
        c = self.c
        self.cursor(0)
        addr = self.line_addr(self.src_cur)
        what = f"line {self.src_cur} → " + (f"{self.fa(addr)}" if addr is not None
                                            else "no code below")
        self.put(y, 0, " SRC ", c["cursor"])
        self.put(y, 6, what, curses.A_BOLD | c["text"])
        self.put(y, 7 + len(what), " j/k move · space bp · ⏎ rip here · r run to here · "
                 "e edit · Esc", c["dim"])

    # ------------------------------------------------------------ sidebar

    def draw_side(self, x0, w, body_h):
        c, m = self.c, self.m
        lines = []  # each line: list of (text, attr)

        def header(title):
            lines.append([("─ " + title + " " + "─" * w, c["box"])])

        mode = self.settings["regs"]
        header("registers" + ("" if mode == "hex" else f" ({mode})"))
        if mode == "hex":
            for n1, i1, n2, i2 in REG_ROWS:
                line = []
                for name, i in ((n1, i1), (n2, i2)):
                    v = m.regs[i]
                    line += [(f" {name:>3} ", c["label"]),
                             (f"{v:016X}", self.heat(m.reg_gen[i], v == 0)), (" ", 0)]
                lines.append(line)
        else:
            for n1, i1, n2, i2 in REG_ROWS:
                for name, i in ((n1, i1), (n2, i2)):
                    v = m.regs[i]
                    d = v - (1 << 64) if mode == "signed" and v >> 63 else v
                    attr = self.heat(m.reg_gen[i], v == 0)
                    lines.append([(f" {name:>3} ", c["label"]), (f"{v:016X}", attr),
                                  (f" {d:>21}", attr)])
        flags = [(" rip ", c["label"]), (f"{m.rip:016X}", curses.A_BOLD | c["text"]), ("  ", 0)]
        for f, v in m.flags.items():
            age = m.gen - m.flag_gen[f]
            attr = c["hot"] if age == 0 else (c["ok"] | curses.A_BOLD if v else c["dim"])
            flags.append((f + " " if v else f.lower() + " ", attr))
        lines.append(flags)

        rest = body_h - len(lines)
        stack_n = max(1, min(8, (rest - 2) // 2))
        sp, bp = m.regs[RSP], m.regs[RBP]
        lines.append(self.stack_header(w))
        if sp >= m.size:
            lines.append([(" (empty: rsp is at the top)", c["dim"])])
            stack_n -= 1
        for k in range(stack_n):
            a = sp + 8 * k
            if not 0 <= a <= m.size - 8:
                break
            v = m.rd(a, 8)
            g = max(m.mem_gen[a:a + 8])
            marks = ("◀ rsp " if k == 0 else "") + ("◀ rbp" if a == bp else "")
            ret = self.is_return_address(v)
            note = marks or (f"↩ {self.where(v) or hex(v)}" if ret else self.code_ref(v))
            if marks and ret:
                note += f" ↩ {self.where(v)}"
            lines.append([(f" {a:04X} ", c["dim"]), (f"{v:016X}", self.heat(g, v == 0)),
                          ("  " + note, c["edit"] if marks else c["dim"])])
        header("code")
        code_n = body_h - len(lines)
        lines += self.code_lines(code_n, w)

        for i, segs in enumerate(lines[:body_h]):
            self.put_segs(1 + i, x0, segs, w)

    def stack_header(self, w):
        """'─ stack 0x58/0x100 ███▌──── peak 0x98 ─' : used, capacity, high-water mark."""
        c, m = self.c, self.m
        cap = max(1, m.size - m.stack_limit)
        used = max(0, m.size - m.regs[RSP])
        peak = max(0, m.size - m.stack_peak)
        bar_w = 12
        fill = min(bar_w, round(used / cap * bar_w))
        mark = min(bar_w - 1, round(peak / cap * bar_w))
        bar = "".join("█" if i < fill else ("┃" if i == mark and peak > used else "─")
                      for i in range(bar_w))
        ratio = used / cap
        color = c["ok"] if ratio < 0.5 else (c["warn"] if ratio < 0.85 else c["err"])
        if m.regs[RSP] < m.stack_limit:
            return [("─ stack ", c["box"]), ("OVERFLOW below limit", c["hot"]),
                    (" " + "─" * w, c["box"])]
        return [("─ stack ", c["box"]), (f"{used:#x}/{cap:#x} ", color), (bar, color),
                (f" peak {peak:#x} ", c["dim"]), ("─" * w, c["box"])]

    def code_lines(self, count, w):
        c, m = self.c, self.m
        rip = m.rip
        if count <= 0:
            return []

        def walk(start):
            items, a = [], start
            while 0 <= a < m.size and len(items) < 4096:
                ins = m.fetch(a)
                items.append((a, ins))
                if a > rip and len(items) > count * 2:
                    break
                a += ins.length if ins else 8
            return items

        start = self.code_start if self.code_start <= rip else rip
        items = walk(start)
        idx = next((i for i, (a, _) in enumerate(items) if a == rip), None)
        if idx is None:
            items, idx = walk(rip), 0
        lo = max(0, idx - count // 3)
        show_counts = self.settings["counts"]
        out = []
        for a, ins in items[lo:]:
            if len(out) >= count:
                break
            for name in self.all_labels.get(a, []):
                short = name[name.index("."):] if "." in name[1:] else name
                out.append([(f"   {short}:", c["syn_lbl"])])
            text = disasm(ins, self.labels) if ins else "(data) " + m.mem[a:a + 8].hex(" ")
            mark = "▶" if a == rip else ("●" if a in self.bps else " ")
            line = f"{mark} {a:04X}  {text}"
            cnt = m.counts.get(a) if show_counts else None
            tail = f" {cnt}×" if cnt else ""
            if len(line) + len(tail) > w:
                line = line[:max(0, w - len(tail) - 1)] + "…"
            if a == rip:
                out.append([(line.ljust(w - len(tail)), c["pc"] | curses.A_BOLD),
                            (tail, c["pc"])])
            else:
                attr = c["err"] if a in self.bps else (c["dim"] if not ins else c["text"])
                out.append([(line.ljust(w - len(tail)), attr), (tail, c["cool"])])
        return out[:count]

    # ------------------------------------------------------------ console

    def draw_log(self, sep_y, w, log_h):
        """Bottom area: console log on the left, program I/O on the right
        (or one merged log on narrow terminals)."""
        c, m = self.c, self.m
        self.put(sep_y, 0, "─" * w, c["box"])
        if self.view == "mem":
            last = min(self.top + self.rows * self.n, m.size) - 1
            self.put(sep_y, 2, f" {self.fa(self.top)}–{self.fa(last)} ", c["dim"])
        pending = [(m.pending(fd), kind) for fd, kind in ((1, "stdout"), (2, "stderr"))
                   if m.streams[fd]]
        if self.geo["side_w"] and not self.geo["explain_wide"]:
            self.put(sep_y, self.geo["main_w"], "┴", c["box"])
        if w < SPLIT_MIN_W:
            self.log_scroll = self.draw_pane(self.log + pending, 0, w, sep_y, log_h,
                                             self.log_scroll, f"log {log_h}")
            return
        split = max(20, min(w - 20, w * self.settings["split"] // 100))
        self.geo["io_x"] = split + 1
        self.put(sep_y, split, "┬", c["box"])
        for y in range(sep_y + 1, sep_y + 1 + log_h):
            self.put(y, split, "│", c["box"])
        console = [e for e in self.log if e[1] not in IO_KINDS]
        io = [e for e in self.log if e[1] in IO_KINDS] + pending
        self.log_scroll = self.draw_pane(console, 0, split, sep_y, log_h, self.log_scroll,
                                         "console")
        stdin = f" · stdin {m.stdin_pos}/{len(m.stdin)}" if m.stdin else ""
        if m.tty.active:
            stdin = " (stdout → screen, F2)" + stdin
        self.io_scroll = self.draw_pane(io, split + 1, w - split - 1, sep_y, log_h,
                                        self.io_scroll, f"output{stdin}", title_left=True)

    def draw_pane(self, entries, x, width, sep_y, log_h, scroll, title, title_left=False):
        """Draw the last log_h entries (minus scroll) into a column; returns the
        clamped scroll offset."""
        c = self.c
        rows = []                   # wrap long lines; only as many as the view needs
        for text, kind in reversed(entries):
            io = kind in ("stdout", "stderr")
            room = max(10, width - (4 if io else 1) - 1)
            if kind == "rich" or len(text) <= room:
                rows.append((text, kind))
            else:
                parts = wrap_text(text, room)
                chunk = [(parts[0], kind)] + [(p, kind + "+" if io else kind) for p in parts[1:]]
                rows.extend(reversed(chunk))
            if len(rows) >= scroll + log_h:
                break
        rows.reverse()
        scroll = max(0, min(scroll, len(rows) - log_h))
        info = f" {title}" + (f" · ↑{scroll} more below" if scroll else "") + " "
        tx = x + 2 if title_left else x + max(0, width - len(info) - 2)
        self.put(sep_y, tx, info, c["warn"] if scroll else c["dim"], maxw=width - 2)
        end = len(rows) - scroll
        for i, (text, kind) in enumerate(rows[max(0, end - log_h):end]):
            y = sep_y + 1 + i
            if kind in ("stdout+", "stderr+"):           # continuation of a wrapped line
                self.put(y, x + 1, " │ ", c["dim"], maxw=width - 1)
                self.put(y, x + 4, text, c["text"] if kind == "stdout+" else c["err"],
                         maxw=width - 4)
                continue
            if kind == "rich":
                self.put_segs(y, x + 1, text, width - 1)
            elif kind in ("stdout", "stderr"):
                out = kind == "stdout"
                self.put(y, x + 1, "1│ " if out else "2│ ",
                         c["ok"] if out else c["err"] | curses.A_BOLD, maxw=width - 1)
                self.put(y, x + 4, text, c["text"] if out else c["err"], maxw=width - 4)
            else:
                self.put(y, x + 1, text, self.role(kind or "text"), maxw=width - 1)
        return scroll

    # ------------------------------------------------------------ modes

    def draw_bits(self, y, w):
        c, bm = self.c, self.bits
        self.cursor(0)
        val, orig, pos = bm["val"], bm["orig"], bm["pos"]
        lead = f"bits {self.fa(bm['addr'])}  "
        hint_y = y - 1
        self.put(hint_y, 0, " " * w, c["text"])
        self.put(hint_y, len(lead), "7654 3210", c["dim"])
        self.put(y, 0, lead, c["edit"] | curses.A_BOLD)
        x = len(lead)
        for i in range(8):
            bit = (val >> (7 - i)) & 1
            attr = c["warm"] | curses.A_BOLD if bit != (orig >> (7 - i)) & 1 else \
                (c["bit1"] if bit else c["bit0"])
            if i == pos:
                attr |= curses.A_REVERSE
            self.put(y, x, str(bit), attr)
            x += 1
            if i == 3:
                self.put(y, x, ".", c["dim"])
                x += 1
        sv = val - 256 if val >= 128 else val
        ch = f" '{chr(val)}'" if 32 <= val < 127 else ""
        self.put(y, x, f"  = 0x{val:02X} = {val}" + (f" = {sv} signed" if sv < 0 else "") + ch
                 + f"  (was 0x{orig:02X})   ←→ move · space flip · 0/1 set · n invert · "
                 "⏎ write · Esc cancel", c["dim"])

    def draw_nav(self, y, w):
        c, m, a = self.c, self.m, self.nav
        self.cursor(0)
        ins = m.fetch(a)
        what = disasm(ins, self.labels) if ins else "(not an instruction)"
        lab = self.where(a)
        g = self.settings["group"]
        v = int.from_bytes(m.mem[a:a + g], "little")
        text = f"{self.fa(a)}" + (f" {lab}" if lab else "") + f" = {v:0{2 * g}X} · {what}"
        self.put(y, 0, " NAV ", c["cursor"])
        self.put(y, 6, text, curses.A_BOLD | c["text"])
        hint = ("  hjkl/w b/0 $/g G move · ⏎ rip here · space bp · r run to here · i bits · "
                "W watch · p peek · Esc")
        self.put(y, 6 + len(text), hint, c["dim"])

    # ------------------------------------------------------------ mouse

    def hit_test(self, y, x):
        """What's on screen at (y, x): ("mem", addr) or ("src", line) or None."""
        geo = getattr(self, "geo", None) or {}
        if self.view == "mem" and "mem" in geo and x < geo["main_w"]:
            mg = geo["mem"]
            r = y - mg["data_y"]
            if not 0 <= r < mg["rows"]:
                return None
            base = mg["top"] + r * mg["n"]
            if mg["ascii_x"] and mg["ascii_x"] <= x < mg["ascii_x"] + mg["n"]:
                a = base + x - mg["ascii_x"]
                a -= a % mg["g"]
            else:
                a = None
                for k in range(mg["n"] // mg["g"]):
                    cx = mg["gutter"] + mg["xoff"](k)
                    if cx <= x < cx + mg["cw"] + 1:
                        a = base + k * mg["g"]
                        break
            if a is not None and 0 <= a < self.m.size:
                return ("mem", a)
        if self.view == "source" and "src" in geo and x < geo["main_w"] and self.prog:
            s = geo["src"]
            r = y - s["y0"]
            if 0 <= r < s["rows"]:
                line = s["top"] + r + 1
                if line <= len(self.prog.lines):
                    return ("src", line)
        return None
