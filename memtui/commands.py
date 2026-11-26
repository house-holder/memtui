"""Console commands, Tab completion and the live hint line. Mixed into UI."""

import difflib
import glob
import os
import random
import re
import shutil

from . import explain, helpdocs, lessons, programs, themes
from .assembler import AsmError, assemble_instr, split_label, unescape
from .common import DEFAULT_SIZE, MAX_SIZE, MIN_LOG, MIN_SIZE, REG_ORDER, CmdError
from .cpu import Fault
from .isa import ALIASES, OPCODE, REG_NAMES, REGS, RSP, decode, disasm
from .settings import SPEC, choices, parse_value, show

# command name -> handler method; aliases map to the same handler
COMMANDS = {
    "step": "c_step", "s": "c_step", "next": "c_next", "n": "c_next",
    "finish": "c_finish", "fin": "c_finish", "until": "c_until", "u": "c_until",
    "run": "c_run", "r": "c_run", "c": "c_run", "continue": "c_run", "pause": "c_pause",
    "back": "c_back", "undo": "c_back", "reset": "c_reset", "wipe": "c_wipe", "unload": "c_wipe",
    "load": "c_load", "open": "c_open", "edit": "c_edit", "new": "c_new", "size": "c_size",
    "break": "c_break", "bp": "c_break", "watch": "c_watch", "unwatch": "c_unwatch",
    "asm": "c_asm", "org": "c_org", "fill": "c_fill", "cpy": "c_cpy", "copy": "c_cpy",
    "rand": "c_rand", "str": "c_str", "bits": "c_bits", "peek": "c_peek", "x": "c_peek",
    "dump": "c_dump", "goto": "c_goto", "g": "c_goto", "calc": "c_calc", "regs": "c_regs",
    "mem": "c_mem", "theme": "c_theme", "set": "c_set", "explain": "c_explain",
    "source": "c_source", "src": "c_source", "counts": "c_counts", "profile": "c_counts",
    "syms": "c_syms", "labels": "c_syms", "bt": "c_bt", "backtrace": "c_bt", "stdin": "c_stdin", "cols": "c_cols",
    "screen": "c_screen", "speed": "c_speed", "log": "c_log", "clear": "c_clear",
    "cls": "c_clear", "learn": "c_learn", "help": "c_help", "quit": "c_quit", "q": "c_quit",
    "exit": "c_quit",
}
SIZE_WORDS = ["byte", "word", "dword", "qword"]


def mnemonics():
    return sorted(set(OPCODE) - {"movabs"} | set(ALIASES))


def common_prefix(words):
    if not words:
        return ""
    s1, s2 = min(words), max(words)
    for i, ch in enumerate(s1):
        if ch != s2[i]:
            return s1[:i]
    return s1


class CommandMixin:
    # ------------------------------------------------------------ dispatch

    def execute(self, line):
        line = line.strip()
        if not line:
            if self.view == "help":
                self.close_help()
                return
            self.step_once(trace=True)
            return
        if not self.hist or self.hist[-1] != line:
            self.hist.append(line)
            if self.settings["history"]:
                self.state.add_history(line)
        self.hidx = len(self.hist)
        self.say("> " + line, "dim")
        self.last_cmd = line
        try:
            if line.startswith("="):
                self.c_calc(line[1:])
                return
            word = line.split()[0].lower()
            if word in COMMANDS:
                self.tool(word, line[len(word):].strip())
            elif word in OPCODE or word in ALIASES:
                self.immediate(line)
            else:
                lbl, _ = split_label(line)
                if lbl:
                    raise CmdError("labels go through asm:  asm loop: dec rcx")
                near = difflib.get_close_matches(word, list(COMMANDS) + mnemonics(), n=3,
                                                 cutoff=0.6)
                raise CmdError(f"unknown command or instruction '{word}'"
                               + (f" (did you mean {', '.join(near)}?)" if near else
                                  " · try help, or Tab to complete"))
        except (CmdError, AsmError, Fault) as e:
            self.say(str(e), "err")

    def tool(self, op, rest):
        getattr(self, COMMANDS[op])(rest)

    # ------------------------------------------------------------ running

    def c_step(self, rest):
        (n,) = self.args(rest, 1, "step [count]", 1) or [1]
        for _ in range(max(1, n)):
            if not self.step_once(trace=True):
                break

    def c_next(self, rest):
        m = self.m
        ins = m.fetch(m.rip) if 0 <= m.rip < m.size else None
        if ins and ins.op == "call":
            self.run_until(m.rip + ins.length, "stepped over the call", rsp=m.regs[RSP])
        else:
            self.step_once(trace=True)

    def c_finish(self, rest):
        self.start_run({"kind": "finish", "rsp": self.m.regs[RSP]})
        self.say("running until this function returns…", "dim")

    def c_until(self, rest):
        (a,) = self.args(rest, 1, "until addr|label")
        self.run_until(a, "reached")

    def c_run(self, rest):
        if rest:
            (ms,) = self.args(rest, 1, "run [ms per step]")
            self.settings.set("speed", max(0, min(5000, ms)))
        self.start_run()

    def c_pause(self, rest):
        self.stop_run()

    def c_back(self, rest):
        (n,) = self.args(rest, 1, "back [count]", 1) or [1]
        m = self.m
        self.stop_run()
        done = 0
        while done < n and m.undo():
            done += 1
        self.last_exec = None
        if m.history:                       # explain the step we're now just after
            tx = m.history[-1]
            if tx["state"][4] == m.steps - 1:
                bf = explain.Before(m, tx)
                rip = tx["state"][1]
                code = bytes(bf.byte(rip + i) for i in range(16))
                ins = decode(code, 0)
                if ins:
                    self.last_exec = {"addr": rip, "ins": ins, "gen": m.gen, "tx": tx}
        self.say(f"stepped back {done}" if done else "nothing to undo", "ok" if done else "err")

    def c_reset(self, rest):
        self.stop_run()
        if self.prog_path:
            self.load(self.prog_path)
        else:
            self.transact(lambda: self.m.reset_cpu(0))

    def c_wipe(self, rest):
        """A brand-new machine and UI: no memory contents, registers, change
        colors, undo history, program, labels, breakpoints, or stdin."""
        self.fresh(self.pinned or DEFAULT_SIZE)
        self.say("wiped: fresh start (settings kept; ↑ still recalls commands)", "dim")

    # ------------------------------------------------------------ programs

    def c_load(self, rest):
        if not rest:
            self.c_open("")
            return
        self.load_named(rest)

    def c_open(self, rest):
        from .picker import Picker
        self.picker = Picker(self, rest.strip())

    def c_edit(self, rest):
        if rest:
            try:
                path = programs.resolve(rest)
            except FileNotFoundError:
                raise CmdError(f"no such file: {rest} (new {rest} creates it)") from None
        elif self.prog_path:
            path = self.prog_path
        else:
            raise CmdError("nothing loaded: edit file.asm, or new file.asm to start one")
        self.edit(self.editable(path))

    def editable(self, path):
        """Bundled examples are edited as a copy in the current folder."""
        if os.path.dirname(os.path.realpath(path)) == os.path.realpath(programs.EXAMPLES):
            local = os.path.basename(path)
            if not os.path.exists(local):
                shutil.copyfile(path, local)
                self.say(f"copied the example to ./{local} so the original stays intact", "dim")
            elif os.path.realpath(local) != os.path.realpath(path):
                self.say(f"editing your copy ./{local}", "dim")
            return local
        return path

    def c_new(self, rest):
        name = rest.strip().strip('"')
        if not name:
            raise CmdError("usage: new file.asm")
        if not name.endswith(".asm"):
            name += ".asm"
        if os.path.exists(name):
            raise CmdError(f"{name} already exists: edit {name}")
        try:
            with open(name, "w") as f:
                f.write(programs.TEMPLATE.format(name=os.path.basename(name)))
        except OSError as e:
            raise CmdError(f"new: {e.strerror}: {name}") from None
        self.say(f"created {name} from a template", "ok")
        self.edit(name)

    def c_size(self, rest):
        if rest:
            if rest.strip() == "auto":
                self.pinned = None
            else:
                (n,) = self.args(rest, 1, "size N | auto")
                if not MIN_SIZE <= n <= MAX_SIZE:
                    raise CmdError(f"size: {MIN_SIZE:#x}..{MAX_SIZE:#x}")
                self.pinned = n
            if self.prog_path:
                self.load(self.prog_path)       # re-fit the program
            else:
                self.new_machine(self.pinned or DEFAULT_SIZE)
                self.say("blank machine resized (memory cleared)", "dim")
        m = self.m
        self.say(f"memory {m.size:#x} ({'pinned' if self.pinned else 'auto'}) · stack "
                 f"{self.fa(m.stack_limit)}–{self.fa(m.size - 1)}", "ok")

    # ------------------------------------------------------------ breakpoints

    def c_break(self, rest):
        if not rest:
            if not self.bps:
                self.say("no breakpoints · break label, or F9 / space in nav mode", "dim")
            for b, cond in sorted(self.bps.items()):
                self.say(f"  ● {self.fa(b)} {self.where(b)}" + (f"  if {cond}" if cond else ""),
                         "err")
            return
        if rest.strip() == "clear":
            self.bps.clear()
            self.say("all breakpoints cleared", "ok")
            return
        m = re.match(r"(.*?)\s+if\s+(.+)$", rest)
        target, cond = (m.group(1), m.group(2).strip()) if m else (rest, "")
        (a,) = self.args(target, 1, "break addr|label [if condition]")
        if cond:
            self.evaluate(cond)                 # check it parses now, not mid-run
        self.toggle_bp(a, cond or None)

    def c_watch(self, rest):
        if not rest:
            if not self.watches:
                self.say("not watching anything · watch label, watch 0x100, 4, watch rax",
                         "dim")
            for w in self.watches:
                self.say(f"  watching {w['name']}", "warn")
            return
        if rest.strip() == "clear":
            self.watches.clear()
            self.say("watches cleared", "ok")
            return
        r = rest.strip().lower()
        if r in REGS:
            idx = REGS[r][0]
            w = {"kind": "reg", "reg": idx, "name": REG_NAMES[8][idx]}
        else:
            vals = self.args(rest, 2, "watch addr[, len] | register", 1)
            a, n = vals if len(vals) == 2 else (vals[0], 8)
            self.m.check(a, n)
            lab = self.where(a)
            w = {"kind": "mem", "addr": a, "len": n,
                 "name": f"[{self.fa(a)}" + (f"..+{n}" if n > 1 else "") + "]"
                 + (f" ({lab})" if lab else "")}
        same = [x for x in self.watches if x["name"] == w["name"]]
        if same:
            self.watches.remove(same[0])
            self.say(f"stopped watching {w['name']}", "ok")
        else:
            self.watches.append(w)
            self.say(f"watching {w['name']}: runs stop when it changes", "ok")

    def c_unwatch(self, rest):
        if not rest or rest.strip() == "all":
            self.watches.clear()
            self.say("watches cleared", "ok")
        else:
            self.c_watch(rest)

    # ------------------------------------------------------------ memory

    def c_asm(self, rest):
        label, rest = split_label(rest)
        pc = self.asm_pc
        if label:
            self.symbols[label] = pc
            labels = dict(self.labels)
            labels.setdefault(pc, label)
            all_labels = dict(self.all_labels)
            all_labels.setdefault(pc, []).append(label)
            self.set_labels(labels, all_labels)
        rest = rest.strip()
        if not rest:
            self.say(f"{label} = {self.fa(pc)}", "ok")
            return
        mn, _, args = rest.partition(" ")
        code = assemble_instr(mn, args, self.symbols, pc)
        if self.transact(lambda: self.m.write_bytes(pc, code)):
            self.say(f"{self.fa(pc)}: {code.hex(' ')}  {disasm(decode(code, 0), self.labels)}",
                     "ok")
            self.asm_pc = pc + len(code)
            self.code_end = max(self.code_end, self.asm_pc)

    def c_org(self, rest):
        (self.asm_pc,) = self.args(rest, 1, "org addr")
        self.say(f"asm cursor → {self.fa(self.asm_pc)}", "ok")

    def c_fill(self, rest):
        a, n, v = self.args(rest, 3, "fill addr, len, value")
        self.transact(lambda: self.m.write_bytes(a, bytes([v & 0xFF]) * n))

    def c_cpy(self, rest):
        d, s, n = self.args(rest, 3, "cpy dst, src, len")
        self.m.check(s, n)
        data = bytes(self.m.mem[s:s + n])
        self.transact(lambda: self.m.write_bytes(d, data))

    def c_rand(self, rest):
        a, n = self.args(rest, 2, "rand addr, len")
        self.transact(lambda: self.m.write_bytes(a, random.randbytes(n)))

    def c_str(self, rest):
        atok, _, s = rest.partition(",")
        s = s.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
            s = s[1:-1]
        (a,) = self.args(atok, 1, 'str addr, "text"')
        data = unescape(s).encode()
        if self.transact(lambda: self.m.write_bytes(a, data)):
            self.say(f"wrote {len(data)} bytes @ {self.fa(a)}", "ok")

    def c_bits(self, rest):
        (a,) = self.args(rest, 1, "bits addr")
        self.m.check(a)
        v = self.m.mem[a]
        self.bits = {"addr": a, "orig": v, "val": v, "pos": 0}
        self.focus = a

    def c_peek(self, rest):
        (a,) = self.args(rest, 1, "peek addr")
        self.m.check(a)
        lab = self.where(a)
        self.say(f"[{self.fa(a)}]" + (f" {lab}" if lab else ""), "label")
        for row in explain.inspect(self.m, a, self.symbols):
            self.say(row, "rich")
        self.focus = a

    def c_dump(self, rest):
        vals = self.args(rest, 2, "dump addr[, len]", 1)
        a, n = vals if len(vals) == 2 else (vals[0], 64)
        m = self.m
        n = max(1, min(n, m.size - a))
        m.check(a, n)
        for base in range(a, a + n, 16):
            chunk = m.mem[base:min(base + 16, a + n)]
            hx = " ".join(f"{b:02x}" for b in chunk[:8])
            if len(chunk) > 8:
                hx += "  " + " ".join(f"{b:02x}" for b in chunk[8:])
            asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
            self.say(f"{base:08x}  {hx:<49} |{asc}|", "")

    def c_goto(self, rest):
        (a,) = self.args(rest, 1, "goto addr")
        self.m.check(a)
        if self.view not in ("mem",):
            self.view = "mem"
        self.top, self.focus = a, None   # put it at the top of the view

    def c_calc(self, rest):
        if not rest.strip():
            raise CmdError("usage: = expression   e.g.  = 0x41 | 0x20   = -5   = rax * 2")
        v = self.evaluate(rest)
        u = v & ((1 << 64) - 1)
        self.last_exec = {"calc": v, "expr": rest.strip(), "gen": self.m.gen}
        ch = f"  '{chr(v)}'" if 32 <= v < 127 else ""
        self.say([("= ", "dim"), (f"{v}", "ok"), (f"  {u:#x}", "label"),
                  (f"  0b{u:_b}" if u < 1 << 32 else "", ""), (ch, "out")], "rich")
        if not self.explain_visible():
            for row in explain.calc_rows(v):
                self.say(row, "rich")

    def c_regs(self, rest):
        if rest:
            self.set_setting("regs", rest)
            return
        m = self.m
        for name in sorted(REG_ORDER, key=lambda r: REGS[r][0]):
            v = m.regs[REGS[name][0]]
            s = v - (1 << 64) if v >> 63 else v
            self.say(f"  {name:>3} {v:#018x}  {v:<20}" + (f" ({s})" if s < 0 else ""), "")
        self.say(f"  rip {m.rip:#018x}  " + "  ".join(f"{f}={v}" for f, v in m.flags.items()),
                 "label")

    def c_mem(self, rest):
        words = rest.split()
        if not words:
            s = self.settings
            self.say(f"memory view: {s['mem']}, {s['group']}-byte cells, ascii "
                     f"{show('ascii', s['ascii'])} · mem hex|dec|sdec|bin  mem 1|2|4|8", "ok")
        for w in words:
            self.set_setting("group" if w.isdigit() else "mem", w)

    def c_theme(self, rest):
        if not rest:
            for name, t in themes.THEMES.items():
                mark = "▶" if name == self.theme else " "
                self.say(f" {mark} {name:<11} {t['about']}", "ok" if mark != " " else "")
            self.say("theme <name> to switch · F6 cycles", "dim")
            if self.c["name"] == "mono" and self.theme != "mono":
                self.say("(this terminal reports no colors, so every theme looks like mono)",
                         "warn")
            return
        name = rest.strip().lower()
        hits = [t for t in themes.THEMES if t == name] or \
            [t for t in themes.THEMES if t.startswith(name)]
        if len(hits) != 1:
            raise CmdError(f"theme: one of {', '.join(themes.THEMES)}")
        self.set_theme(hits[0])

    def set_setting(self, name, value):
        try:
            v = parse_value(name, value)
        except ValueError as e:
            raise CmdError(str(e)) from None
        if name == "theme":
            self.set_theme(v)
            return
        self.settings.set(name, v)
        if name == "mouse":
            self.apply_mouse()
        if name == "group":
            self.nav = None if self.nav is None else self.nav - self.nav % v
        self.say(f"{name} = {show(name, v)}", "ok")

    def c_set(self, rest):
        words = rest.split(None, 1)
        if not words:
            for name, (default, _, desc) in SPEC.items():
                v = self.theme if name == "theme" else self.settings[name]
                mark = "*" if v != default else " "
                self.say(f" {mark}{name:<8} {show(name, v):<8} {desc}"
                         f"  [{' '.join(choices(name))}]", "")
            saved = "saved in " + self.settings.path if self.settings.persist else \
                "not saved (--defaults)"
            self.say(f"set <name> <value> · set reset · * = changed · {saved}", "dim")
            return
        name = words[0].lower()
        if name == "reset":
            for k, (default, _, _) in SPEC.items():
                self.settings[k] = default
            self.settings.save()
            self.theme = self.settings["theme"]
            self.apply_theme(self.theme)
            self.apply_mouse()
            self.say("all settings back to defaults", "ok")
            return
        if name not in SPEC:
            near = difflib.get_close_matches(name, list(SPEC), n=3, cutoff=0.5)
            raise CmdError(f"no setting '{name}'" + (f" (did you mean {', '.join(near)}?)"
                                                      if near else " · set lists them"))
        if len(words) == 1:
            if SPEC[name][1] is bool:
                self.set_setting(name, "off" if self.settings[name] else "on")
            else:
                self.say(f"{name} = {show(name, self.settings[name])} · {SPEC[name][2]} "
                         f"[{' '.join(choices(name))}]", "ok")
            return
        value = words[1].strip()
        self.set_setting(name, str(SPEC[name][0]) if value == "default" else value)

    def toggle_explain(self, value=None):
        cur = self.explain_visible()
        self.settings.set("explain", value or ("off" if cur else "on"))

    def c_explain(self, rest):
        if rest:
            self.set_setting("explain", rest)
        else:
            self.toggle_explain()
            self.say(f"explain panel {'on' if self.explain_visible() else 'off'} (F4)", "ok")

    def toggle_source(self):
        if self.view == "source":
            self.view, self.src_cur = "mem", None
        elif not self.prog:
            self.say("no program loaded · Ctrl-O to open one · the source view shows it here",
                     "err")
        else:
            self.view, self.src_follow = "source", True

    def c_source(self, rest):
        self.toggle_source()

    def c_counts(self, rest):
        (n,) = self.args(rest, 1, "counts [how many]", 1) or [12]
        m = self.m
        total = sum(m.counts.values())
        if not total:
            self.say("nothing has run yet", "dim")
            return
        self.say(f"hottest instructions ({total} steps, {len(m.counts)} distinct addresses):",
                 "ok")
        for addr, cnt in sorted(m.counts.items(), key=lambda kv: -kv[1])[:n]:
            ins = m.fetch(addr)
            text = disasm(ins, self.labels) if ins else "?"
            line = self.prog.line_of.get(addr) if self.prog else None
            self.say(f"  {cnt:>8}× {100 * cnt / total:5.1f}%  {self.fa(addr)}  {text:<26}"
                     + (f" line {line}" if line else "") + f"  {self.where(addr)}", "")

    def c_bt(self, rest):
        """Backtrace: who called whom, found by scanning the stack for return
        addresses (values that point just past a call)."""
        m = self.m
        ins = m.fetch(m.rip) if 0 <= m.rip < m.size else None
        self.say(f"  #0  {self.fa(m.rip)} {self.where(m.rip) or '?':<16} ← rip: "
                 f"{disasm(ins, self.labels) if ins else '?'}", "label")
        depth = 0
        for a in range(m.regs[RSP], m.size - 7, 8):
            v = m.rd(a, 8)
            if self.is_return_address(v):
                depth += 1
                self.say(f"  #{depth:<2} {self.fa(v)} {self.where(v) or '?':<16} ↩ return "
                         f"address at [{self.fa(a)}]", "")
        if not depth:
            self.say("  no return addresses on the stack: not inside a call", "dim")

    def c_syms(self, rest):
        if not self.symbols:
            self.say("no symbols (load a program, or asm name: ...)", "dim")
            return
        labels = {n for names in self.all_labels.values() for n in names}
        for name, v in sorted(self.symbols.items(), key=lambda kv: (kv[0] not in labels, kv[1])):
            kind = "label" if name in labels else "equ"
            self.say(f"  {name:<20} {v:#06x}" + (f"  = {v}" if kind == "equ" else ""),
                     "label" if kind == "label" else "")

    # ------------------------------------------------------------ view & misc

    def c_stdin(self, rest):
        self.stdin_cmd(rest)

    def stdin_cmd(self, rest):
        m = self.m
        if rest == "clear":
            m.stdin, m.stdin_pos = b"", 0
        elif rest.startswith("@"):
            path = os.path.expanduser(rest[1:].strip().strip('"'))
            if not os.path.exists(path):
                try:                            # @hello.asm finds a bundled example
                    path = programs.resolve(path)
                except FileNotFoundError:
                    pass
            try:
                with open(path, "rb") as f:
                    m.stdin += f.read()
            except OSError as e:
                raise CmdError(f"stdin: {e.strerror}: {path}") from None
        elif rest:
            if len(rest) >= 2 and rest[0] == rest[-1] and rest[0] in "\"'":
                rest = rest[1:-1]
            m.stdin += unescape(rest).encode()
        left = len(m.stdin) - m.stdin_pos
        self.say(f"stdin: {len(m.stdin)} bytes, {m.stdin_pos} read, {left} left", "ok")

    def c_cols(self, rest):
        if rest.strip() in ("", "auto", "0"):
            self.settings.set("cols", 0)
        else:
            (n,) = self.args(rest, 1, "cols N | auto")
            if not 1 <= n <= 256:
                raise CmdError("cols: 1..256")
            self.settings.set("cols", n)
        c = self.settings["cols"]
        self.say(f"bytes per row: {c or 'auto'}" + (" (if it fits)" if c else ""), "ok")

    def c_screen(self, rest):
        self.view = "mem" if self.view == "screen" else "screen"

    def c_speed(self, rest):
        (ms,) = self.args(rest, 1, "speed ms (0 = flat out)")
        self.settings.set("speed", max(0, min(5000, ms)))
        self.say(f"run speed: {self.delay} ms/step" if self.delay else "run speed: flat out",
                 "ok")

    def c_log(self, rest):
        if rest:
            (n,) = self.args(rest, 1, "log lines")
            self.settings.set("log", max(MIN_LOG, min(60, n)))
        self.say(f"console height {self.settings['log']} (Ctrl+↑/↓)", "ok")

    def c_clear(self, rest):
        self.log.clear()

    def c_learn(self, rest):
        lessons.command(self, rest)

    def c_help(self, rest):
        self.open_help(rest)

    def c_quit(self, rest):
        self.alive = False

    def open_help(self, word):
        title, lines = helpdocs.page(word)
        if title is None:
            hint = f" (did you mean: {', '.join(lines)}?)" if lines else ""
            self.say(f"no help for '{word.strip()}'{hint} · `help` lists everything", "err")
            return
        if self.view != "help":
            self.prev_view = self.view
        self.view, self.help_title, self.help_lines, self.help_scroll = "help", title, lines, 0
        self.nav = self.src_cur = None

    def close_help(self):
        self.view = self.prev_view if self.prev_view != "help" else "mem"

    # ------------------------------------------------------------ completion

    def word_at_cursor(self):
        before = self.inp[:self.cur]
        m = re.search(r"[^\s,\[\]()*+]*$", before)
        return m.start(), before[m.start():]

    def completions(self):
        start, word = self.word_at_cursor()
        head = self.inp[:start].split()
        if not head:
            pool = list(COMMANDS) + mnemonics()
            return start, word, sorted({p for p in pool if p.startswith(word.lower())})
        cmd = head[0].lower()
        pos = len(head)
        low = word.lower()
        if cmd in ("load", "edit", "open", "new") or (cmd == "stdin" and word.startswith("@")):
            at = "@" if word.startswith("@") else ""
            w = word[len(at):]
            found = []
            for p in sorted(glob.glob(os.path.expanduser(w) + "*")):
                if os.path.isdir(p):
                    found.append(at + p + "/")
                elif p.endswith(".asm") or at:
                    found.append(at + p)
            if not at and "/" not in w:
                found += [n for n in programs.example_names() if n.startswith(w)]
            return start, word, sorted(set(found))
        if cmd == "help":
            names = (list(helpdocs.INSTR) + list(helpdocs.COMMANDS) + list(helpdocs.TOPICS)
                     + list(helpdocs.INSTR_ALIAS) + list(helpdocs.TOPIC_ALIAS))
            return start, word, sorted({n for n in names if n.startswith(low)})
        if cmd == "set":
            if pos == 1:
                return start, word, [n for n in list(SPEC) + ["reset"] if n.startswith(low)]
            name = head[1].lower()
            opts = choices(name) + ["default"] if name in SPEC else []
            return start, word, [o for o in opts if o.startswith(low) and ".." not in o]
        fixed = {"theme": list(themes.THEMES), "mem": ["hex", "dec", "sdec", "bin", "1", "2",
                                                        "4", "8"],
                 "regs": ["hex", "dec", "signed"], "explain": ["on", "off", "auto"],
                 "learn": lessons.completions(), "size": ["auto"], "cols": ["auto"]}
        if cmd in fixed:
            return start, word, [o for o in fixed[cmd] if o.startswith(low)]
        pool = set(REGS) | set(self.symbols) | set(SIZE_WORDS)
        if cmd in ("break", "bp"):
            pool |= {"clear", "if"}
        if cmd == "watch":
            pool |= {"clear"}
        return start, word, sorted(p for p in pool if p.startswith(word) or
                                   p.startswith(low))

    def complete(self):
        c = self.completion
        if c and c["line"] == self.inp and c["cur"] == self.cur and c["cands"]:
            c["i"] = (c["i"] + 1) % len(c["cands"])           # repeated Tab cycles
            self.replace_word(c["start"], c["end"], c["cands"][c["i"]], c)
            return
        start, word, cands = self.completions()
        if not cands:
            self.completion = None
            return
        if len(cands) == 1:
            add = "" if cands[0].endswith("/") else " "
            self.replace_word(start, self.cur, cands[0] + add, None)
            self.completion = None
            return
        prefix = common_prefix(cands)
        if len(prefix) > len(word):
            self.replace_word(start, self.cur, prefix, None)
        self.completion = {"cands": cands, "i": -1, "start": start, "end": self.cur,
                           "line": self.inp, "cur": self.cur}

    def replace_word(self, start, end, text, state):
        self.inp = self.inp[:start] + text + self.inp[end:]
        self.cur = start + len(text)
        if state is not None:
            state.update(end=self.cur, line=self.inp, cur=self.cur)

    # ------------------------------------------------------------ live hint

    def input_hint(self):
        """One line of help for what's being typed: syntax, encoding, results."""
        c = self.completion
        if c and len(c["cands"]) > 1:
            segs = [("tab ", "dim")]
            for i, cand in enumerate(c["cands"][:40]):
                segs.append((cand + " ", "sel" if i == c["i"] else "label"))
            return segs
        text = self.inp.strip()
        if not text:
            return None
        if text.startswith("="):
            expr = text[1:].strip()
            if not expr:
                return [("= expression: numbers, labels, registers, [memory], "
                         "+ - * / % & | ^ ~ << >> == < >", "dim")]
            try:
                v = self.evaluate(expr)
            except (AsmError, CmdError, Fault) as e:
                return [("= ", "dim"), (str(e), "err")]
            u = v & ((1 << 64) - 1)
            return [("= ", "dim"), (f"{v}", "ok"), (f"  {u:#x}", "label"),
                    (f"  0b{u:_b}" if u < 1 << 32 else "", ""),
                    (f"  '{chr(v)}'" if 32 <= v < 127 else "", "out"), ("   ⏎ for every size", "dim")]
        word, _, rest = text.partition(" ")
        w = word.lower()
        if w in OPCODE or w in ALIASES:
            key = helpdocs.INSTR_ALIAS.get(w, ALIASES.get(w, w))
            if key not in helpdocs.INSTR:
                key = "jcc"
            summary, forms = helpdocs.INSTR[key][0], helpdocs.INSTR[key][1]
            segs = [(w, "syn_op"), (f"  {summary}", "")]
            if rest.strip():
                try:
                    code = assemble_instr(w, rest, self.symbols, self.m.rip)
                    segs += [("   → bytes ", "dim"), (code.hex(" ").upper(), "label"),
                             ("   ⏎ runs it now", "dim")]
                except AsmError as e:
                    segs += [("   ", ""), (str(e), "warn")]
            else:
                segs += [("   ", ""), ("   ".join(forms[:3]), "dim")]
            return segs
        if w in COMMANDS:
            name = helpdocs.CMD_ALIAS.get(w, w)
            if name in helpdocs.COMMANDS:
                usage, desc = helpdocs.COMMANDS[name][:2]
                first = desc.split(". ")[0].rstrip(".")
                return [(usage, "label"), ("   " + first, "dim")]
            return None
        if " " not in text:
            pool = [p for p in list(COMMANDS) + mnemonics() if p.startswith(w)]
            if pool:
                return [("tab ", "dim")] + [(p + " ", "label") for p in pool[:30]]
            near = difflib.get_close_matches(w, list(COMMANDS) + mnemonics(), n=3, cutoff=0.6)
            if near:
                return [("unknown · did you mean ", "warn"), (", ".join(near), "label")]
        return None

