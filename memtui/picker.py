"""The program picker (Ctrl-O, `open`, or `load` with no name): a pop-up list
of example and local programs with a preview of each."""

import curses
import os

from . import programs

GROUP_TITLES = {"examples": "examples (bundled)", "here": "this folder", "recent": "recent"}


class Picker:
    def __init__(self, ui, query=""):
        self.ui = ui
        self.items = programs.discover(ui.state.recent)
        self.query = query
        self.typing = bool(query)
        self.sel = 0
        self.top = 0
        self.stats = {}
        cur = os.path.realpath(ui.prog_path) if ui.prog_path else None
        for i, it in enumerate(self.visible()):
            if cur and os.path.realpath(it.path) == cur:
                self.sel = i

    def visible(self):
        q = self.query.lower()
        if not q:
            return self.items
        return [it for it in self.items
                if q in it.name.lower() or q in it.title.lower()
                or q in it.fields.get("concepts", "").lower()]

    def close(self):
        self.ui.picker = None

    def key(self, ch):
        items = self.visible()
        n = len(items)
        if self.typing:
            if ch in ("\n", "\r", curses.KEY_ENTER):
                self.typing = False
                if n == 1:
                    self.open(items[0])
                return
            if ch == "\x1b":
                self.typing, self.query = False, ""
                return
            if ch in (curses.KEY_BACKSPACE, "\x7f", "\b"):
                self.query = self.query[:-1]
                self.sel = 0
                return
            if isinstance(ch, str) and ch.isprintable():
                self.query += ch
                self.sel = 0
                return
        if ch in ("j", curses.KEY_DOWN, "\x0e"):
            self.sel += 1
        elif ch in ("k", curses.KEY_UP, "\x10"):
            self.sel -= 1
        elif ch == curses.KEY_NPAGE:
            self.sel += 10
        elif ch == curses.KEY_PPAGE:
            self.sel -= 10
        elif ch in ("g", curses.KEY_HOME):
            self.sel = 0
        elif ch in ("G", curses.KEY_END):
            self.sel = n - 1
        elif ch == "/":
            self.typing = True
        elif ch in ("\n", "\r", curses.KEY_ENTER, "l", curses.KEY_RIGHT) and items:
            self.open(items[self.sel])
            return
        elif ch == "e" and items:
            self.close()
            path = self.ui.editable(items[self.sel].path)
            self.ui.edit(path)
            return
        elif ch in ("\x1b", "q", "\x0f", curses.KEY_F1):
            self.close()
            return
        self.sel = max(0, min(n - 1, self.sel))

    def open(self, item):
        self.close()
        self.ui.say("> load " + item.name, "dim")
        self.ui.load(item.path)

    # ------------------------------------------------------------ drawing

    def draw(self, h, w):
        ui, c = self.ui, self.ui.c
        bw, bh = min(w - 2, 118), min(h - 2, 34)
        if bw < 30 or bh < 8:
            ui.put(0, 0, "picker: terminal too small (Esc)", c["err"])
            return
        x0, y0 = (w - bw) // 2, (h - bh) // 2
        frame = c["box"]
        fill = c["text"]
        for y in range(y0, y0 + bh):
            ui.put(y, x0, " " * bw, fill)
        title = " open a program "
        ui.put(y0, x0, "┌" + "─" * (bw - 2) + "┐", frame)
        ui.put(y0, x0 + 2, title, c["title"])
        keys = " ↑↓/jk move · / filter · ⏎ load · e edit · Esc close "
        ui.put(y0 + bh - 1, x0, "└" + "─" * (bw - 2) + "┘", frame)
        ui.put(y0 + bh - 1, x0 + max(1, bw - len(keys) - 2), keys, c["dim"], maxw=bw - 2)
        for y in range(y0 + 1, y0 + bh - 1):
            ui.put(y, x0, "│", frame)
            ui.put(y, x0 + bw - 1, "│", frame)

        items = self.visible()
        list_w = min(30, max(18, bw // 3))
        inner_h = bh - 2
        fy = y0 + 1
        if self.typing or self.query:
            ui.put(fy, x0 + 2, "/" + self.query + ("▏" if self.typing else ""), c["warn"],
                   maxw=list_w)
            fy += 1
        rows = []                       # (kind, payload): ("group", title) / ("item", idx)
        last_group = None
        for i, it in enumerate(items):
            if it.group != last_group:
                rows.append(("group", GROUP_TITLES.get(it.group, it.group)))
                last_group = it.group
            rows.append(("item", i))
        avail = y0 + bh - 1 - fy
        sel_row = next((r for r, (k, p) in enumerate(rows) if k == "item" and p == self.sel), 0)
        if sel_row < self.top + 1:
            self.top = max(0, sel_row - 1)
        elif sel_row >= self.top + avail:
            self.top = sel_row - avail + 1
        for r, (kind, payload) in enumerate(rows[self.top:self.top + avail]):
            y = fy + r
            if kind == "group":
                ui.put(y, x0 + 2, payload, c["dim"] | curses.A_UNDERLINE, maxw=list_w)
            else:
                it = items[payload]
                name = it.name[:-4] if it.name.endswith(".asm") else it.name
                attr = c["sel"] if payload == self.sel else c["label"]
                ui.put(y, x0 + 2, (" " + name).ljust(list_w - 1), attr, maxw=list_w - 1)
        if not items:
            ui.put(fy, x0 + 2, "nothing matches", c["dim"])
        for y in range(y0 + 1, y0 + bh - 1):
            ui.put(y, x0 + list_w + 2, "│", frame)

        px, pw = x0 + list_w + 4, bw - list_w - 6
        if items and pw > 10:
            self.draw_preview(items[self.sel], px, y0 + 1, pw, inner_h)

    def draw_preview(self, it, x, y, w, h):
        ui = self.ui
        lines = []                       # rows of (text, role)
        lines.append([(it.name, "title"), ("  " + it.title, "text")] if it.title
                     else [(it.name, "title")])
        lines.append([(it.path, "dim")])
        lines.append([])
        for para in it.about:
            if not para:
                lines.append([])
            elif para.startswith("  "):                  # preformatted sample
                lines.append([(para, "ok")])
            else:
                lines += ui.wrap_rich(para, w)
        if it.about:
            lines.append([])
        for key, label in (("concepts", "concepts"), ("try", "try"), ("input", "input")):
            if key in it.fields:
                wrapped = ui.wrap_rich(it.fields[key], w - len(label) - 2)
                for i, row in enumerate(wrapped):
                    lines.append([((label + ": ") if i == 0 else " " * (len(label) + 2),
                                   "label")] + row)
        st = self.stats.get(it.path)
        if st is None:
            st = self.stats[it.path] = programs.stats(it.path)
        lines.append([])
        if "error" in st:
            lines.append([("doesn't assemble: ", "err"), (st["error"], "err")])
            if st.get("line"):
                lines.append([("    " + st["line"].strip(), "dim")])
        else:
            size = 0x100
            need = max(st["memory"] or 0, st["end"] + (st["stack"] or 0x100))
            while size < need:
                size *= 2
            lines.append([(f"{st['instructions']} instructions", "ok"),
                          (f" · {st['code']} bytes of code · {st['data']} bytes of data", "")])
            lines.append([(f"{st['lines']} source lines · {st['labels']} labels · loads into "
                           f"{size:#x} bytes of memory", "dim")])
        for i, row in enumerate(lines[:h]):
            ui.put_segs(y + i, x, row, w)
