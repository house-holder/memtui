"""The curses UI: memory view, register/stack/code sidebar, explain panel,
source view, console and program output.

This file holds the core: state, execution, loading, and the key loop.
Drawing lives in draw.py, console commands in commands.py.
"""

import bisect
import curses
import os
import subprocess
import time

from . import programs, themes
from .assembler import AsmError, assemble, assemble_instr, eval_expr
from .commands import CommandMixin
from .common import (DEFAULT_SIZE, DEFAULT_STACK, IO_KINDS, MAX_SIZE, MIN_LOG, MIN_SIZE,
                     SPEEDS, SPLIT_MIN_W, CmdError, editor_command)
from .cpu import Fault, Machine
from .draw import DrawMixin
from .explain import Before
from .isa import FLAGS, RSP, decode, disasm
from .picker import Picker
from .settings import Settings, State


class UI(DrawMixin, CommandMixin):
    def __init__(self, scr, size=None, path=None, stdin_path=None, theme=None, persist=True):
        self.scr = scr
        self.settings = Settings(persist)
        self.state = State(persist)
        curses.start_color()
        try:
            curses.use_default_colors()
        except curses.error:
            pass
        self.theme = theme or self.settings["theme"]
        self.apply_theme(self.theme)
        scr.keypad(True)
        self.apply_mouse()
        self.hist = list(self.state.history) if self.settings["history"] else []
        self.hidx = len(self.hist)
        self.alive = True
        self.serial = 0                # counts key presses (lessons check after each)
        self.pinned = size             # None = size memory to fit each program
        self.lesson = None
        self.fresh(size or DEFAULT_SIZE)
        if stdin_path:
            try:
                self.stdin_cmd("@" + stdin_path)
            except CmdError as e:
                self.say(str(e), "err")
        if path:
            self.load_named(path)
        elif self.settings.first_run:
            self.say("welcome! new here? type  learn  for a guided tour (it takes a few minutes)",
                     "warn")
            self.say("Ctrl-O opens an example program · F1 is help · F6 changes colors", "dim")
            self.settings.save()          # remember that the welcome has been shown
        else:
            self.say("Ctrl-O open a program · learn for lessons · F1 help · F6 colors", "dim")

    # ------------------------------------------------------------ session

    def fresh(self, size):
        """Everything a new session starts with. Startup and `wipe` both use
        this, so a wipe is exactly a fresh start (settings and history stay)."""
        self.m = None
        self.new_machine(size)
        self.log, self.log_scroll, self.io_scroll = [], 0, 0
        self.inp, self.cur, self.completion = "", 0, None
        self.top, self.focus, self.n, self.rows = 0, None, 16, 1
        self.view = "mem"         # main panel: "mem", "screen", "help" or "source"
        self.prev_view = "mem"    # where closing help returns to
        self.nav = None           # memory cursor address while in Tab/hjkl mode
        self.src_cur = None       # source cursor line while in source-cursor mode
        self.src_top, self.src_follow = 0, True
        self.help_title, self.help_lines, self.help_scroll, self.help_h = "", [], 0, 1
        self.tty_seen = False     # auto-switch to the screen the first time it activates
        self.bits = None
        self.picker = None
        self.running, self.run_first, self.run_mode = False, False, None
        self.bps = {}             # addr -> condition text (or None)
        self.watches = []         # [{"kind": "mem"|"reg", ...}]
        self.symbols, self.labels, self.all_labels, self.label_addrs = {}, {}, {}, []
        self.prog, self.prog_path = None, None
        self.code_start, self.code_end, self.asm_pc = 0, 0, 0
        self.last_exec = None     # what the explain panel describes
        self.explain_cache = None
        self.last_cmd = ""
        self.say(f"memtui · {size:#x} bytes of memory · type help, or press F1", "ok")

    def new_machine(self, size, stack=DEFAULT_STACK, floor=0):
        """Swap in a new machine of `size` bytes (stdin carries over)."""
        old = self.m
        self.m = Machine(size, emit=lambda kind, text: self.say(text, kind))
        self.m.stack_limit = max(floor, size - stack)
        if old is not None:
            self.m.stdin = old.stdin
        self.lw = max(4, len(f"{size - 1:X}"))
        self.top, self.focus = 0, None
        self.last_exec = None

    def apply_theme(self, name):
        self.c = themes.build(name)
        try:
            self.scr.bkgd(" ", self.c["background"])
        except curses.error:
            pass

    def apply_mouse(self):
        if self.settings["mouse"]:
            curses.mousemask(curses.ALL_MOUSE_EVENTS)
            curses.mouseinterval(0)
        else:
            curses.mousemask(0)

    @property
    def delay(self):
        return self.settings["speed"]

    # ------------------------------------------------------------ helpers

    def say(self, text, kind=""):
        self.log.append((text, kind))
        del self.log[:-3000]
        if kind in IO_KINDS:
            self.io_scroll = 0
        else:
            self.log_scroll = 0

    def fa(self, a):
        return f"0x{a:0{self.lw}X}"

    def code_ref(self, v):
        """Label-relative name for v, only if v looks like a code address."""
        if not (self.code_start < v < self.code_end and (v - self.code_start) % 8 == 0):
            return ""
        return self.where(v)

    def is_return_address(self, v):
        """Does v point just past a call instruction? (Then it's probably a
        return address that call pushed.)"""
        m = self.m
        if not (8 <= v < m.size and self.code_start < v <= self.code_end):
            return False
        ins = m.fetch(v - 8)
        return bool(ins and ins.op == "call")

    def where(self, addr):
        """Nearest label at or before addr, as 'label+0x10'."""
        i = bisect.bisect_right(self.label_addrs, addr) - 1
        if i < 0:
            return ""
        a = self.label_addrs[i]
        if addr - a > 0x400:
            return ""
        return self.labels[a] + (f"+{addr - a:#x}" if addr != a else "")

    def set_labels(self, labels, all_labels=None):
        self.labels = dict(labels)
        self.all_labels = {a: list(v) for a, v in (all_labels or {}).items()} or \
            {a: [n] for a, n in self.labels.items()}
        self.label_addrs = sorted(self.labels)

    def eval_syms(self):
        syms = dict(self.symbols, rip=self.m.rip)
        for f in FLAGS:
            syms[f] = syms[f.lower()] = self.m.flags[f]
        return syms

    def evaluate(self, text):
        """An expression with registers, labels, flags, and memory reads:
        [addr] reads a qword, byte/word/dword [addr] smaller ones."""
        import re
        m = self.m

        def deref(match):
            size = {"byte": 1, "word": 2, "dword": 4, "qword": 8}[(match.group(1) or "qword")
                                                                   .lower()]
            a = self.evaluate(match.group(2))
            try:
                m.check(a, size)
            except Fault as e:
                raise CmdError(str(e)) from None
            return str(m.rd(a, size))
        text = re.sub(r"(?i)\b(?:(byte|word|dword|qword)\s+(?:ptr\s+)?)?\[([^\[\]]+)\]", deref,
                      text)
        return eval_expr(text, self.eval_syms(), m.rip, regs=m.regs)

    def args(self, rest, count, usage, optional=0):
        from .assembler import split_top
        parts = split_top(rest)
        if not count - optional <= len(parts) <= count:
            raise CmdError(f"usage: {usage}")
        return [self.evaluate(p) for p in parts]

    def transact(self, fn, record=True):
        """Run fn as one undoable change; roll everything back on any error."""
        m = self.m
        m.begin()
        try:
            fn()
        except (Fault, AsmError, CmdError) as e:
            m.rollback()
            self.say(str(e), "err")
            return False
        m.commit(record)
        if m.first_write is not None:
            self.focus = m.first_write
        return True

    # ------------------------------------------------------------ execution

    def step_once(self, trace=False):
        m, rip = self.m, self.m.rip
        m.begin()
        try:
            ins = m.step()
        except Fault as e:
            m.rollback()
            self.say(f"fault @ {self.fa(rip)}: {e}", "err")
            self.stop_run()
            return False
        m.commit()
        self.last_exec = {"addr": rip, "ins": ins, "gen": m.gen, "tx": m.last_tx}
        self.src_follow = True
        if trace and ins and self.settings["trace"]:
            self.trace(rip, ins)
        if m.first_write is not None:
            self.focus = m.first_write
        if self.watches and self.check_watches(rip, ins):
            return False
        if m.halted:
            self.stop_run()
            self.say(f"halted after {m.steps} steps"
                     + (f" · exit code {m.exit_code}" if m.exit_code is not None else ""), "ok")
            return False
        return True

    def trace(self, addr, ins):
        """Log what one step did:  0x0030  push rdi   rsp=0xFD0 [0FD0]=5"""
        m = self.m
        from .isa import REG_NAMES
        effects = [f"{REG_NAMES[8][i]}={m.regs[i]:#x}" for i in range(16)
                   if m.reg_gen[i] == m.gen]
        tx = m.last_tx
        if tx and tx["mem"]:
            lo = min(a for a, _, _ in tx["mem"])
            hi = max(a for a, _, _ in tx["mem"])
            n = hi - lo + 1
            v = int.from_bytes(m.mem[lo:lo + min(n, 8)], "little")
            effects.append(f"[{lo:04X}]={v:#x}" if n <= 8 else f"[{lo:04X}..{hi:04X}]")
        changed = [f for f in m.flags if m.flag_gen[f] == m.gen]
        if changed:
            effects.append("flags:" + " ".join(f"{f}={m.flags[f]}" for f in changed))
        if m.rip != addr + ins.length and not m.halted:
            effects.append(f"→ {self.where(m.rip) or self.fa(m.rip)}")
        self.say(f"{addr:04X}  {disasm(ins, self.labels):<24} " + "  ".join(effects), "")

    def check_watches(self, rip, ins):
        """After a step: did it touch anything being watched? Stops a run."""
        m, tx = self.m, self.m.last_tx
        hits = []
        for w in self.watches:
            if w["kind"] == "mem":
                touched = [a for a, _, _ in tx["mem"] if w["addr"] <= a < w["addr"] + w["len"]]
                if touched:
                    old = Before(m, tx).rd(w["addr"], min(w["len"], 8))
                    new = m.rd(w["addr"], min(w["len"], 8))
                    hits.append(f"{w['name']}: {old:#x} → {new:#x}")
            else:
                old, new = tx["state"][0][w["reg"]], m.regs[w["reg"]]
                if old != new:
                    hits.append(f"{w['name']}: {old:#x} → {new:#x}")
        if hits:
            self.say(f"watch @ {self.fa(rip)} {disasm(ins, self.labels) if ins else ''}: "
                     + " · ".join(hits), "warn")
            if self.running:
                self.stop_run()
                return True
        return False

    def bp_hit(self, addr):
        """Should a run stop before executing addr?"""
        if addr not in self.bps:
            return False
        cond = self.bps[addr]
        if not cond:
            return True
        try:
            return bool(self.evaluate(cond))
        except (AsmError, CmdError) as e:
            self.say(f"breakpoint condition '{cond}': {e}", "err")
            return True

    def start_run(self, mode=None):
        if self.m.halted:
            raise CmdError("cpu is halted (reset, or jmp somewhere)")
        self.running, self.run_first, self.run_mode = True, True, mode

    def stop_run(self):
        self.running, self.run_mode = False, None

    def run_tick(self):
        """One slice of a run: a single step at a set speed, or ~40 ms worth of
        steps when running flat out (so the screen still updates ~25x a second)."""
        m = self.m
        fast = self.delay == 0 or self.run_mode is not None
        deadline = time.monotonic() + 0.04
        n = 0
        while self.running:
            rip = m.rip
            mode = self.run_mode
            if not self.run_first:
                if rip in self.bps and self.bp_hit(rip):
                    self.stop_run()
                    cond = self.bps.get(rip)
                    self.say(f"breakpoint {self.fa(rip)} {self.where(rip)}"
                             + (f" (if {cond})" if cond else ""), "warn")
                    return
                if mode and mode["kind"] == "until" and rip == mode["addr"] and \
                        (mode.get("rsp") is None or m.regs[RSP] >= mode["rsp"]):
                    self.stop_run()
                    self.say(mode["done"] + f" @ {self.fa(rip)} {self.where(rip)}", "ok")
                    return
            self.run_first = False
            if not self.step_once():
                return
            if mode and mode["kind"] == "finish" and self.last_exec["ins"].op == "ret" \
                    and m.regs[RSP] > mode["rsp"]:
                self.stop_run()
                self.say(f"returned to {self.fa(m.rip)} {self.where(m.rip)}"
                         f" · rax = {m.regs[0]:#x} ({m.regs[0]})", "ok")
                return
            n += 1
            if not fast or (n & 255 == 0 and time.monotonic() > deadline):
                return

    # ------------------------------------------------------------ loading

    def load_named(self, name):
        try:
            path = programs.resolve(name)
        except FileNotFoundError as e:
            self.say(str(e), "err")
            return False
        return self.load(path)

    def load(self, path):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                src = f.read()
        except OSError as e:
            self.say(f"load: {e.strerror}: {path}", "err")
            return False
        name = os.path.basename(path)
        try:
            prog = assemble(src)
        except AsmError as e:
            self.say(f"{name}: {e}", "err")
            if e.line is not None:
                self.say(f"    {e.lineno:>4} │ {e.line.strip()}", "dim")
            self.say(f"fix it with:  edit {path}", "dim")
            return False
        stack = prog.stack_size or DEFAULT_STACK
        need = max(prog.memory or 0, prog.end + stack)
        if self.pinned:
            size = self.pinned
            if prog.end > size:
                self.say(f"{name} needs {prog.end:#x} bytes but memory is pinned at {size:#x} "
                         f"(size auto, or size {need:#x})", "err")
                return False
        else:
            size = MIN_SIZE
            while size < need:
                size *= 2
            if size > MAX_SIZE:
                self.say(f"{name} needs {need:#x} bytes (max {MAX_SIZE:#x})", "err")
                return False
        self.stop_run()
        self.new_machine(size, stack, floor=prog.end)
        if not self.transact(lambda: self.m.load(prog), record=False):
            return False
        self.prog, self.prog_path, self.symbols = prog, path, dict(prog.symbols)
        self.set_labels(prog.labels, prog.all_labels)
        self.code_start, self.code_end, self.asm_pc = prog.start, prog.end, prog.end
        self.bps = {b: c for b, c in self.bps.items() if b < self.m.size}
        self.focus = prog.start
        self.tty_seen, self.src_cur, self.src_top = False, None, 0
        if self.view == "screen":
            self.view = "mem"
        self.state.add_recent(path)
        m = self.m
        code = sum(b - a for a, b, k in prog.regions if k == "code")
        self.say(f"loaded {name}: {code} bytes of code + {prog.end - prog.start - code} of data "
                 f"at {self.fa(prog.start)}–{self.fa(prog.end - 1)}, entry {self.fa(prog.entry)}",
                 "ok")
        short = m.size - m.stack_limit < stack
        self.say(f"memory {m.size:#x} ({'pinned' if self.pinned else 'auto'}) · stack "
                 f"{self.fa(m.stack_limit)}–{self.fa(m.size - 1)} ({m.size - m.stack_limit:#x} "
                 "bytes" + (f", wanted {stack:#x}!" if short else "") + ")",
                 "warn" if short else "dim")
        hdr = programs.info(path, "")
        if hdr.fields.get("try"):
            self.say("try: " + hdr.fields["try"], "label")
        return True

    def immediate(self, line):
        """Assemble one instruction and execute it right now (rip unchanged
        unless it's control flow)."""
        mn, _, rest = line.partition(" ")
        code = assemble_instr(mn, rest, self.symbols, self.m.rip)
        ins = decode(code, 0)
        m = self.m

        def go():
            m.halted = False
            nxt = m.execute(ins, m.rip)
            if not m.halted:
                m.rip = nxt
        if self.transact(go):
            self.last_exec = {"addr": None, "ins": ins, "gen": m.gen, "tx": m.last_tx}
            if self.watches:
                self.check_watches(m.rip, ins)

    def edit(self, path, line=None):
        """Open path in the user's editor (curses suspended), then reload it."""
        argv = editor_command(path, line)
        if not argv:
            raise CmdError("no editor found: set $EDITOR (e.g. export EDITOR=nano)")
        curses.def_prog_mode()
        curses.endwin()
        try:
            subprocess.call(argv)
        except OSError as e:
            self.say(f"edit: can't run {argv[0]}: {e.strerror}", "err")
        finally:
            curses.reset_prog_mode()
            self.scr.clear()
            self.cursor(1)
        self.load(path)

    # ------------------------------------------------------------ modes

    def start_nav(self):
        m = self.m
        if self.view not in ("mem",):
            self.prev_view, self.view = self.view, "mem"
        g = self.settings["group"]
        a = m.rip if 0 <= m.rip < m.size else self.top
        self.nav = a - a % g
        self.focus = self.nav

    def key_nav(self, ch):
        """vim-style movement over memory; Enter moves rip to the cursor."""
        m, a, n, g = self.m, self.nav, self.n, self.settings["group"]
        moves = {"h": -g, curses.KEY_LEFT: -g, "l": g, curses.KEY_RIGHT: g,
                 "k": -n, curses.KEY_UP: -n, "j": n, curses.KEY_DOWN: n,
                 "b": -8, "w": 8, curses.KEY_PPAGE: -n * max(1, self.rows - 1),
                 curses.KEY_NPAGE: n * max(1, self.rows - 1)}
        if ch in moves:
            a += moves[ch]
        elif ch in ("0", curses.KEY_HOME):
            a -= a % n
        elif ch in ("$", curses.KEY_END):
            a += n - g - a % n
        elif ch == "g":
            a = 0
        elif ch == "G":
            a = m.size - g
        elif ch in ("\n", "\r", curses.KEY_ENTER):
            def go():
                m.rip, m.halted = a, False
            if self.transact(go):
                self.say(f"rip → {self.fa(a)}" + (f" ({self.where(a)})" if self.where(a) else ""),
                         "ok")
        elif ch == " ":
            self.toggle_bp(a)
        elif ch == "r":
            self.nav = None
            self.run_until(a, "reached the cursor")
            return
        elif ch == "i":
            self.nav = None
            self.tool("bits", f"{a:#x}")
            return
        elif ch == "p":
            self.tool("peek", f"{a:#x}")
        elif ch == "W":
            self.tool("watch", f"{a:#x}, {g}")
        elif ch in ("\t", "\x1b", "q"):
            self.nav = None
            return
        self.nav = max(0, min(m.size - g, a))
        self.focus = self.nav

    def code_lines_of(self):
        """source line -> first code address it assembled to."""
        out = {}
        if self.prog:
            for addr, line in self.prog.line_of.items():
                if line not in out or addr < out[line]:
                    out[line] = addr
        return out

    def start_src(self):
        if not self.prog:
            raise CmdError("no program loaded (Ctrl-O to open one)")
        self.view = "source"
        line = self.prog.line_of.get(self.m.rip)
        self.src_cur = line or max(1, self.src_top + 1)

    def line_addr(self, line):
        """Address of the first instruction at or after source line `line`."""
        lines = self.code_lines_of()
        after = [ln for ln in lines if ln >= line]
        return lines[min(after)] if after else None

    def key_src(self, ch):
        total = len(self.prog.lines) if self.prog else 0
        moves = {"k": -1, curses.KEY_UP: -1, "j": 1, curses.KEY_DOWN: 1,
                 curses.KEY_PPAGE: -max(1, self.rows - 2), curses.KEY_NPAGE: max(1, self.rows - 2)}
        cur = self.src_cur
        if ch in moves:
            cur += moves[ch]
        elif ch in ("g", curses.KEY_HOME):
            cur = 1
        elif ch in ("G", curses.KEY_END):
            cur = total
        elif ch in ("\t", "\x1b", "q"):
            self.src_cur = None
            return
        elif ch in (" ", "\n", "\r", curses.KEY_ENTER, "r", "e"):
            addr = self.line_addr(cur)
            if ch == "e":
                self.src_cur = None
                self.edit(self.editable(self.prog_path), cur)
                return
            if addr is None:
                self.say("no code at or after this line", "err")
            elif ch == " ":
                self.toggle_bp(addr)
            elif ch == "r":
                self.src_cur = None
                self.run_until(addr, f"reached line {self.prog.line_of.get(addr)}")
                return
            else:
                def go():
                    self.m.rip, self.m.halted = addr, False
                if self.transact(go):
                    self.say(f"rip → {self.fa(addr)} (line {self.prog.line_of[addr]})", "ok")
        self.src_cur = max(1, min(total, cur))

    def toggle_bp(self, addr, cond=None):
        if addr in self.bps and cond is None:
            del self.bps[addr]
            self.say(f"breakpoint cleared @ {self.fa(addr)}", "ok")
        else:
            self.bps[addr] = cond
            self.say(f"breakpoint set @ {self.fa(addr)} {self.where(addr)}"
                     + (f" if {cond}" if cond else ""), "ok")

    def run_until(self, addr, done, rsp=None):
        self.start_run({"kind": "until", "addr": addr, "rsp": rsp, "done": done})

    def key_bits(self, ch):
        bm = self.bits
        if ch in (curses.KEY_LEFT, "h"):
            bm["pos"] = max(0, bm["pos"] - 1)
        elif ch in (curses.KEY_RIGHT, "l"):
            bm["pos"] = min(7, bm["pos"] + 1)
        elif ch == " ":
            bm["val"] ^= 1 << (7 - bm["pos"])
        elif ch in ("0", "1"):
            bit = 1 << (7 - bm["pos"])
            bm["val"] = (bm["val"] | bit) if ch == "1" else (bm["val"] & ~bit)
            bm["pos"] = min(7, bm["pos"] + 1)
        elif ch in ("~", "n"):
            bm["val"] ^= 0xFF
        elif ch in ("\n", "\r", curses.KEY_ENTER):
            self.bits = None
            v = bm["val"]
            self.execute(f"mov byte [{bm['addr']:#x}], 0b{v >> 4:04b}_{v & 15:04b}")
        elif ch in ("\x1b", "q"):
            self.bits = None
            self.say("bits: cancelled", "dim")

    # ------------------------------------------------------------ keys

    def cycle_theme(self, step=1):
        names = list(themes.THEMES)
        i = names.index(self.theme) if self.theme in names else 0
        self.set_theme(names[(i + step) % len(names)])

    def set_theme(self, name):
        self.theme = name
        self.apply_theme(name)
        self.settings.set("theme", name)
        self.say(f"theme: {name} · {themes.THEMES[name]['about']}", "ok")

    def scroll_main(self, pages):
        if self.view == "help":
            self.help_scroll += pages * max(1, self.help_h - 2)
        elif self.view == "source":
            self.src_top = max(0, self.src_top + pages * max(1, self.rows - 2))
            self.src_follow = False
        else:
            self.top = max(0, self.top + pages * self.rows * self.n)

    def key_global(self, ch):
        """Keys that work regardless of the input line. Returns True if handled."""
        name = curses.keyname(ch).decode() if isinstance(ch, int) else ""
        s = self.settings
        if ch == curses.KEY_F1:
            if self.view == "help":
                self.close_help()
            else:
                self.open_help("")
        elif ch == curses.KEY_F2:
            self.view = "mem" if self.view == "screen" else "screen"
        elif ch == curses.KEY_F3:
            self.toggle_source()
        elif ch == curses.KEY_F4:
            self.toggle_explain()
        elif ch == curses.KEY_F5:
            if self.running:
                self.stop_run()
                self.say(f"paused @ {self.fa(self.m.rip)}", "warn")
            else:
                try:
                    self.start_run()
                except CmdError as e:
                    self.say(str(e), "err")
        elif ch == curses.KEY_F6:
            self.cycle_theme(1)
        elif ch == curses.KEY_F18 or name == "kf18":          # Shift+F6
            self.cycle_theme(-1)
        elif ch == curses.KEY_F7:
            self.tool("back", "")
        elif ch == curses.KEY_F8:
            self.step_once(trace=True)
        elif ch == curses.KEY_F9:
            a = self.nav if self.nav is not None else (
                self.line_addr(self.src_cur) if self.src_cur else self.m.rip)
            if a is not None:
                self.toggle_bp(a)
        elif ch == curses.KEY_F10:
            self.tool("next", "")
        elif ch == "\x0f":                                    # Ctrl-O
            self.picker = Picker(self)
        elif ch == "\x0c":                                    # Ctrl-L
            self.scr.clear()
        elif ch in (curses.KEY_PPAGE, curses.KEY_NPAGE) and self.nav is None \
                and self.src_cur is None:
            self.scroll_main(-1 if ch == curses.KEY_PPAGE else 1)
        elif ch in (curses.KEY_SPREVIOUS, curses.KEY_SNEXT) or \
                name in ("kPRV3", "kPRV5", "kNXT3", "kNXT5"):
            page = max(1, s["log"] - 1)
            up = ch == curses.KEY_SPREVIOUS or name.startswith("kPRV")
            io = name in ("kPRV3", "kPRV5", "kNXT3", "kNXT5") and \
                self.scr.getmaxyx()[1] >= SPLIT_MIN_W
            if io:
                self.io_scroll = max(0, self.io_scroll + (page if up else -page))
            else:
                self.log_scroll = max(0, self.log_scroll + (page if up else -page))
        elif name in ("kUP5", "kUP3"):
            s.set("log", min(60, s["log"] + 1))
        elif name in ("kDN5", "kDN3"):
            s.set("log", max(MIN_LOG, s["log"] - 1))
        elif name in ("kLFT5", "kLFT3"):
            s.set("split", max(20, s["split"] - 5))
        elif name in ("kRIT5", "kRIT3"):
            s.set("split", min(80, s["split"] + 5))
        else:
            return False
        return True

    def key_mouse(self):
        try:
            _, x, y, _, bstate = curses.getmouse()
        except curses.error:
            return
        up = bstate & getattr(curses, "BUTTON4_PRESSED", 0)
        down = bstate & getattr(curses, "BUTTON5_PRESSED", 0x200000)
        geo = getattr(self, "geo", None)
        if not geo:
            return
        in_log = y > geo["sep_y"]
        if up or down:
            step = -1 if up else 1
            if in_log:
                if x >= geo["io_x"] and geo["io_x"]:
                    self.io_scroll = max(0, self.io_scroll - step * 3)
                else:
                    self.log_scroll = max(0, self.log_scroll - step * 3)
            elif self.view == "help":
                self.help_scroll += 3 * step
            elif self.view == "source":
                self.src_top = max(0, self.src_top + 3 * step)
                self.src_follow = False
            else:
                self.top = max(0, self.top + 3 * step * self.n)
            return
        if not bstate & (curses.BUTTON1_CLICKED | curses.BUTTON1_PRESSED |
                         curses.BUTTON1_RELEASED):
            return
        hit = self.hit_test(y, x)
        if hit is None:
            return
        kind, val = hit
        if kind == "mem":
            if self.nav is None:
                self.start_nav()
            self.nav = val
        elif kind == "src":
            self.src_cur = val

    def key_input(self, ch):
        if ch != "\t":
            self.completion = None
        if ch in ("\n", "\r", curses.KEY_ENTER):
            line, self.inp, self.cur = self.inp, "", 0
            self.execute(line)
        elif ch in (curses.KEY_BACKSPACE, "\x7f", "\b"):
            if self.cur:
                self.inp = self.inp[:self.cur - 1] + self.inp[self.cur:]
                self.cur -= 1
        elif ch == curses.KEY_DC:
            self.inp = self.inp[:self.cur] + self.inp[self.cur + 1:]
        elif ch == curses.KEY_LEFT:
            self.cur = max(0, self.cur - 1)
        elif ch == curses.KEY_RIGHT:
            self.cur = min(len(self.inp), self.cur + 1)
        elif ch in (curses.KEY_HOME, "\x01"):
            self.cur = 0
        elif ch in (curses.KEY_END, "\x05"):
            self.cur = len(self.inp)
        elif ch == "\x17":                                    # Ctrl-W: delete word
            left = self.inp[:self.cur].rstrip()
            cut = max(left.rfind(" "), left.rfind(","), left.rfind("[")) + 1
            self.inp, self.cur = self.inp[:cut] + self.inp[self.cur:], cut
        elif ch == "\x0b":                                    # Ctrl-K: kill to end
            self.inp = self.inp[:self.cur]
        elif ch == "\x1b" and not self.inp and self.view == "help":
            self.close_help()
        elif ch in ("\x15", "\x1b"):
            self.inp, self.cur = "", 0
        elif ch == curses.KEY_UP and self.hidx > 0:
            self.hidx -= 1
            self.inp = self.hist[self.hidx]
            self.cur = len(self.inp)
        elif ch == curses.KEY_DOWN:
            self.hidx = min(len(self.hist), self.hidx + 1)
            self.inp = self.hist[self.hidx] if self.hidx < len(self.hist) else ""
            self.cur = len(self.inp)
        elif ch == "\t":
            self.complete()
        elif isinstance(ch, str) and ch.isprintable():
            self.inp = self.inp[:self.cur] + ch + self.inp[self.cur:]
            self.cur += 1

    def change_speed(self, faster):
        d = self.delay
        i = min(range(len(SPEEDS)), key=lambda k: abs(SPEEDS[k] - d))
        i = max(0, i - 1) if faster else min(len(SPEEDS) - 1, i + 1)
        self.settings.set("speed", SPEEDS[i])

    def handle_key(self, ch):
        """Everything one key press does."""
        self.serial += 1
        if ch == curses.KEY_RESIZE:
            curses.update_lines_cols()
            return
        if ch == curses.KEY_MOUSE:
            self.key_mouse()
            return
        if self.running and ch in ("+", "=", "-", "_"):
            self.change_speed(ch in ("+", "="))
            return
        if self.running and ch != curses.KEY_F5:
            self.stop_run()           # any other key pauses a run
            self.say(f"paused @ {self.fa(self.m.rip)}", "warn")
            if not (isinstance(ch, str) and ch.isprintable()):
                return
        try:
            if self.picker:
                self.picker.key(ch)
            elif self.key_global(ch):
                pass
            elif self.bits:
                self.key_bits(ch)
            elif self.nav is not None:
                self.key_nav(ch)
            elif self.src_cur is not None:
                self.key_src(ch)
            elif ch == "\t" and not self.inp:
                if self.view == "source" and self.prog:
                    self.start_src()
                else:
                    self.start_nav()
            else:
                self.key_input(ch)
        except (CmdError, AsmError, Fault) as e:
            self.say(str(e), "err")

    def run(self):
        while self.alive:
            if self.lesson:
                self.lesson.check()
            self.draw()
            fast = self.delay == 0 or self.run_mode is not None
            self.scr.timeout((0 if fast else self.delay) if self.running else -1)
            try:
                ch = self.scr.get_wch()
            except curses.error:
                if self.running:
                    self.run_tick()
                continue
            except KeyboardInterrupt:
                if self.running:
                    self.stop_run()
                    continue
                break
            self.handle_key(ch)
        self.state.compact()


def start(size=None, path=None, stdin_path=None, theme=None, persist=True):
    os.environ.setdefault("ESCDELAY", "25")
    curses.wrapper(lambda scr: UI(scr, size, path, stdin_path, theme, persist).run())
