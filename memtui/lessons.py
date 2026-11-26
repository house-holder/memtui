"""Interactive lessons: `learn`.

Each lesson is a list of steps. A step explains one idea, suggests a command,
and checks the machine after every key press; when its check passes, the
lesson moves on by itself. Checks only count things done since the step
began, so nothing passes by accident.
"""

import json
import os

from .common import CmdError
from .isa import REGS, RSP


def reg(ui, name):
    i, size = REGS[name]
    return ui.m.regs[i] & ((1 << (8 * size)) - 1)


def flag(ui, f):
    return ui.m.flags[f]


def mem(ui, addr, size=1):
    m = ui.m
    if addr + size > m.size:
        return None
    return int.from_bytes(m.mem[addr:addr + size], "little")


def last_syscall(ui, nr):
    le = ui.last_exec
    return bool(le and le["ins"] and le["ins"].op == "syscall" and le["tx"]
                and le["tx"]["state"][0][0] == nr and le["gen"] == ui.m.gen)


def blank(ui):
    ui.fresh(ui.pinned or 0x1000)


def load(name):
    def setup(ui):
        from .programs import resolve
        ui.fresh(0x1000)
        ui.load(resolve(name))
    return setup


def S(text, try_, check, done, hint=None):
    return {"text": text, "try": try_, "check": check, "done": done, "hint": hint}


LESSONS = [
    ("registers", "registers: the CPU's own variables", blank, [
        S("Registers are 16 named 64-bit slots inside the CPU (top of the sidebar). "
          "Put the number 42 into rax:",
          "mov rax, 42", lambda ui, b: reg(ui, "rax") == 42,
          "rax = 42 = 0x2A. The sidebar shows 000000000000002A, red because it just changed. "
          "The explain panel below the memory says what happened, bit by bit."),
        S("mov reads right to left: `mov dst, src` means dst = src. Copy rax into rbx:",
          "mov rbx, rax", lambda ui, b: reg(ui, "rbx") == 42,
          "Both hold 42. mov copies; nothing is moved out of rax."),
        S("Arithmetic works in place. Add rbx to rax:",
          "add rax, rbx", lambda ui, b: reg(ui, "rax") == 84,
          "rax = 42 + 42 = 84 (0x54). Most instructions are 'dst = dst op src'."),
        S("Registers have smaller views: eax is the low 32 bits of rax, ax the low 16, al the "
          "low 8. Write -1 into eax:",
          "mov eax, -1", lambda ui, b: reg(ui, "rax") == 0xFFFFFFFF,
          "rax = 0x00000000FFFFFFFF: writing a 32-bit register zeroes the top half. "
          "That's an x86 rule, and -1 is all ones in binary."),
        S("8- and 16-bit writes don't zero anything; they only replace their part. Set al:",
          "mov al, 0x12", lambda ui, b: reg(ui, "rax") == 0xFFFFFF12,
          "Only the lowest byte changed: rax = 0xFFFFFF12."),
        S("Swap two registers in one instruction:",
          "xchg rax, rbx", lambda ui, b: reg(ui, "rax") == 42 and reg(ui, "rbx") == 0xFFFFFF12,
          "Swapped. Registers are fast but few; memory is big but further away. "
          "That's next: learn next."),
    ]),
    ("bits", "bits, masks and shifts", blank, [
        S("Every number is just bits. Load a bit pattern into al (0b means binary, _ is only "
          "a separator):",
          "mov al, 0b1010_1010", lambda ui, b: reg(ui, "al") == 0xAA,
          "0b1010_1010 = 0xAA = 170. Each hex digit is exactly 4 bits: A = 1010."),
        S("AND keeps a bit only where both sides have a 1, so a 'mask' picks bits out. Keep "
          "the low 4 bits (the low nibble):",
          "and al, 0x0F", lambda ui, b: reg(ui, "al") == 0x0A,
          "1010_1010 AND 0000_1111 = 0000_1010. Masks pull fields out of packed bytes."),
        S("OR sets bits: every 1 in the mask switches that bit on. Set the top bit:",
          "or al, 0x80", lambda ui, b: reg(ui, "al") == 0x8A,
          "0000_1010 OR 1000_0000 = 1000_1010 = 0x8A."),
        S("XOR flips bits wherever the mask has a 1. Flip all eight:",
          "xor al, 0xFF", lambda ui, b: reg(ui, "al") == 0x75,
          "0x8A became 0x75. XOR with all ones is NOT, and x XOR x = 0, which is why "
          "`xor eax, eax` is the classic way to zero a register."),
        S("Shifting left by 1 moves every bit up a place, which doubles the number:",
          "shl al, 1", lambda ui, b: reg(ui, "al") == 0xEA,
          "0x75 (117) became 0xEA (234). shl by n multiplies by 2^n, until bits fall off "
          "the top (into CF)."),
        S("Shifting right divides by 2 per place (unsigned). Move the high nibble down:",
          "shr al, 4", lambda ui, b: reg(ui, "al") == 0x0E,
          "0xEA >> 4 = 0x0E: the high hex digit became the low one."),
        S("The = calculator shows any expression in every base and size. Try one:",
          "= 0b1010 ^ 0b0110", lambda ui, b: ui.last_cmd.startswith("=") or
          ui.last_cmd.startswith("calc"),
          "= works with registers, labels and [memory] too: = al << 2, = 'A' | 0x20 "
          "(that's 'a': bit 5 is the case bit). On to flags: learn next."),
    ]),
    ("flags", "flags, compares and overflow", blank, [
        S("Arithmetic leaves four flags behind: ZF (zero), SF (sign), CF (carry) and OF "
          "(overflow). Start with a value:",
          "mov rax, 5", lambda ui, b: reg(ui, "rax") == 5,
          "rax = 5. mov never touches the flags."),
        S("cmp subtracts without storing the result; only the flags change. Compare rax "
          "with 5:",
          "cmp rax, 5", lambda ui, b: flag(ui, "ZF") == 1 and ui.last_cmd.startswith("cmp"),
          "5 - 5 = 0, so ZF=1: 'equal'. je (jump if equal) tests exactly that."),
        S("Now compare with something bigger:",
          "cmp rax, 7", lambda ui, b: flag(ui, "CF") == 1 and flag(ui, "SF") == 1,
          "5 - 7 needs a borrow: CF=1 means 'below' (unsigned). SF=1 because the result's "
          "top bit is set. jb jumps when CF=1, jl when SF≠OF."),
        S("Unsigned overflow: a byte holds 0..255. Two commands: `mov al, 255`, then:",
          "add al, 1", lambda ui, b: reg(ui, "al") == 0 and flag(ui, "CF") == 1,
          "255 + 1 = 256 doesn't fit: al wrapped to 0, the carry went into CF, and ZF=1.",
          hint="first mov al, 255  then  add al, 1"),
        S("Signed overflow: as a signed byte, 127 is the biggest. `mov al, 127`, then:",
          "add al, 1", lambda ui, b: reg(ui, "al") == 0x80 and flag(ui, "OF") == 1,
          "0x80 is 128 unsigned but -128 signed. OF=1 says the signed answer is wrong; "
          "CF=0 because the unsigned one (128) is fine. Same bits, two meanings.",
          hint="first mov al, 127  then  add al, 1"),
        S("Conditional jumps read these flags. The help page lists them all:",
          "help jcc", lambda ui, b: ui.view == "help" and "jcc" in ui.help_title,
          "Esc closes help. Next: memory, and why bytes look backwards. learn next"),
    ]),
    ("memory", "memory, addresses and little-endian", blank, [
        S("Memory is one long row of bytes; [addr] means 'the bytes at addr'. Store an "
          "8-byte (qword) number at address 0x100:",
          "mov qword [0x100], 0x1234", lambda ui, b: mem(ui, 0x100, 8) == 0x1234,
          "Find row 0x100 in the memory view: 34 12 00 00 00 00 00 00. The lowest byte comes "
          "first. That's little-endian, and every x86 does it."),
        S("Read back just the first byte:",
          "mov al, [0x100]", lambda ui, b: reg(ui, "al") == 0x34,
          "al = 0x34: the byte at the lowest address is the least significant one."),
        S("Text is bytes too. str writes a string (one ASCII byte per character):",
          'str 0x200, "Hi!"', lambda ui, b: mem(ui, 0x200, 3) == int.from_bytes(b"Hi!", "little"),
          "H = 0x48, i = 0x69, ! = 0x21. The ascii column on the right shows the text."),
        S("Load those bytes as one 32-bit number:",
          "mov eax, [0x200]", lambda ui, b: reg(ui, "eax") == 0x00216948,
          "eax = 0x00216948: the string reads backwards, because the first byte ('H') is the "
          "least significant."),
        S("Addresses are numbers you can compute with. Point rsi at the '!' (two bytes "
          "after 0x200). lea calculates an address without reading memory:",
          "lea rsi, [0x200 + 2]", lambda ui, b: reg(ui, "rsi") == 0x202,
          "rsi = 0x202. A register holding an address is a pointer."),
        S("Read one byte through the pointer:",
          "movzx eax, byte [rsi]", lambda ui, b: reg(ui, "eax") == 0x21,
          "eax = 0x21 = '!'. byte says how many bytes to read; movzx fills the rest with "
          "zeros. Next: the stack. learn next"),
    ]),
    ("stack", "the stack: push, pop, call, ret", blank, [
        S("The stack sits at the top of memory and grows down; rsp points at its top item. "
          "Push a value:",
          "push 1", lambda ui, b: ui.m.regs[RSP] == b["rsp"] - 8 and mem(ui, ui.m.regs[RSP], 8)
          == 1,
          "rsp went down by 8 and the value sits at [rsp]: see the stack pane in the sidebar "
          "and the tinted rows at the bottom of memory."),
        S("Push another:",
          "push 2", lambda ui, b: ui.m.regs[RSP] == b["rsp"] - 8 and mem(ui, ui.m.regs[RSP], 8)
          == 2,
          "Two items. The newest is always on top (at the lowest address)."),
        S("pop takes the newest item back (last in, first out):",
          "pop rax", lambda ui, b: reg(ui, "rax") == 2,
          "rax = 2, and rsp went back up by 8."),
        S("And the older one:",
          "pop rbx", lambda ui, b: reg(ui, "rbx") == 1 and ui.m.regs[RSP] == ui.m.size,
          "The stack is empty again. The bytes are still in memory; only rsp moved."),
        S("call jumps somewhere and pushes the address to come back to. Call address 0x80:",
          "call 0x80", lambda ui, b: ui.m.rip == 0x80 and ui.m.regs[RSP] == ui.m.size - 8,
          "rip = 0x80 and the return address is on the stack."),
        S("ret pops that address back into rip:",
          "ret", lambda ui, b: ui.m.regs[RSP] == ui.m.size and ui.m.rip == 0,
          "Back where we started. Every function call works this way, so the stack doubles "
          "as a trail of breadcrumbs. Next: a real program. learn next"),
    ]),
    ("loops", "a real program: loops and debugging", load("fib"), [
        S("This is fib.asm: a loop that fills a table with Fibonacci numbers. Show its "
          "source:",
          "F3", lambda ui, b: ui.view == "source",
          "▶ marks the line about to run. F3 again goes back to memory."),
        S("Step into it: press Enter on an empty prompt (or F8) a few times, until ▶ is "
          "inside the loop.",
          "⏎ ⏎ ⏎ ⏎ ⏎", lambda ui, b: ui.m.steps >= 5 and "loop" in ui.symbols
          and ui.m.rip >= ui.symbols["loop"],
          "Each pass stores one number, computes the next, and counts rcx down."),
        S("Breakpoints stop a run before an instruction. Set one at the top of the loop:",
          "break loop", lambda ui, b: ui.symbols.get("loop") in ui.bps,
          "● marks it (in the source, the code pane, and red in memory)."),
        S("Run (F5). It stops at the breakpoint after every pass. Press F5 a few more times "
          "and watch rcx count down.",
          "F5", lambda ui, b: not ui.running and ui.m.steps >= b["steps"] + 4
          and ui.m.rip == ui.symbols.get("loop"),
          "rcx is the loop counter: dec rcx / jnz loop repeats until it hits 0."),
        S("Remove the breakpoint (break loop again toggles it), then run to the end.",
          "break loop  then  F5", lambda ui, b: ui.m.halted,
          "Done: the table holds 16 Fibonacci numbers as qwords. counts shows which "
          "instructions ran most.", hint="break loop removes it, then F5 runs to hlt"),
        S("Time travel: every step can be undone. Rewind 10:",
          "back 10", lambda ui, b: ui.last_cmd.startswith("back") or ui.last_cmd.startswith(
              "undo"),
          "That's debugging: look, step, break, rewind. Last lesson: talking to the OS. "
          "learn next"),
    ]),
    ("syscalls", "syscalls: read, write, exit", load("greet"), [
        S("greet.asm asks the operating system for input with a syscall. Give it some:",
          'stdin "Ada"', lambda ui, b: len(ui.m.stdin) > 0,
          "That's queued as the program's standard input."),
        S("Step (Enter or F8) until the first syscall runs. Watch the explain panel: it "
          "will say read(fd=0, …).",
          "⏎ ⏎ ⏎ ⏎ ⏎", lambda ui, b: last_syscall(ui, 0),
          "read copied your input into the buffer and returned the byte count in rax."),
        S("Keep stepping to the first write:",
          "⏎ …", lambda ui, b: last_syscall(ui, 1),
          "write(1, buf, count) sends bytes to stdout: see the output pane on the right."),
        S("Let it finish: run (F5).",
          "F5", lambda ui, b: ui.m.halted and ui.m.exit_code == 0,
          "exit(0) ended it, and 0 means success. That's all the lessons! Ctrl-O opens more "
          "programs, help lists everything, and = is your calculator."),
    ]),
]


def completions():
    return ["list", "next", "skip", "back", "hint", "quit"] + [n for n, *_ in LESSONS] + \
        [str(i + 1) for i in range(len(LESSONS))]


def _progress_path():
    from .settings import state_dir
    return os.path.join(state_dir(), "lessons.json")


def load_done(ui):
    if not ui.state.persist:
        return set(getattr(ui, "_lessons_done", set()))
    try:
        with open(_progress_path()) as f:
            return set(json.load(f))
    except (OSError, ValueError):
        return set()


def save_done(ui, done):
    ui._lessons_done = set(done)
    if not ui.state.persist:
        return
    try:
        os.makedirs(os.path.dirname(_progress_path()), exist_ok=True)
        with open(_progress_path(), "w") as f:
            json.dump(sorted(done), f)
    except OSError:
        pass


class Lesson:
    def __init__(self, ui, idx):
        self.ui, self.idx = ui, idx
        self.name, self.title, setup, self.steps = LESSONS[idx]
        if setup:
            setup(ui)
        self.step, self.flash, self.complete = 0, None, False
        self.begin_step()

    def begin_step(self):
        m = self.ui.m
        self.base = {"serial": self.ui.serial, "rsp": m.regs[RSP], "rip": m.rip,
                     "steps": m.steps}

    def check(self):
        if self.complete or self.ui.serial == self.base["serial"]:
            return
        st = self.steps[self.step]
        try:
            ok = st["check"](self.ui, self.base)
        except Exception:
            ok = False
        if ok:
            self.advance(st["done"])

    def advance(self, flash):
        self.flash = flash
        self.step += 1
        if self.step >= len(self.steps):
            self.complete = True
            done = load_done(self.ui)
            done.add(self.name)
            save_done(self.ui, done)
        else:
            self.begin_step()

    def render(self, width):
        ui = self.ui
        rows = []
        if self.flash:
            rows += [[("✓ ", "ok")] + r for r in ui.wrap_rich(self.flash, width - 2)][:3]
        n = len(LESSONS)
        if self.complete:
            title = f"lesson {self.idx + 1}/{n} · {self.title} · complete"
            nxt = (f"next: learn next  (lesson {self.idx + 2}: {LESSONS[self.idx + 1][1]})"
                   if self.idx + 1 < n else "you've done them all. learn list to revisit any")
            rows.append([("★ lesson complete! ", "warn"), (nxt, "label")])
            return title, rows, "learn next · learn list · learn quit"
        st = self.steps[self.step]
        title = f"lesson {self.idx + 1}/{n} · {self.title} · step {self.step + 1}/{len(self.steps)}"
        rows += ui.wrap_rich(st["text"], width)
        rows.append([("   " + st["try"], "syn_op")] + ([("    ← type this, then ⏎", "dim")]
                                                       if st["try"][:1].isalpha() and " " in
                                                       st["try"] else []))
        return title, rows, "learn hint · learn skip · learn quit"

    def height(self, width):
        return 2 + len(self.render(max(20, width - 4))[1])


def command(ui, rest):
    words = rest.split()
    arg = words[0].lower() if words else ""
    les = ui.lesson
    if not arg or arg == "list":
        done = load_done(ui)
        ui.say("lessons (learn <number> starts one; each takes a few minutes):", "ok")
        for i, (name, title, _, steps) in enumerate(LESSONS):
            mark = "✓" if name in done else " "
            ui.say(f"  {mark} {i + 1}. {name:<10} {title} ({len(steps)} steps)",
                   "label" if mark == " " else "dim")
        if not les:
            first = next((i for i, (n, *_) in enumerate(LESSONS) if n not in done), 0)
            ui.say(f"start with:  learn {first + 1}", "warn")
        return
    if arg in ("quit", "stop", "exit", "off"):
        ui.lesson = None
        ui.say("lesson closed · learn picks up again any time", "dim")
        return
    if arg == "next":
        nxt = les.idx + 1 if les else 0
        if nxt >= len(LESSONS):
            raise CmdError("that was the last lesson · learn list shows them all")
        start(ui, nxt)
        return
    if arg in ("skip", "back", "hint"):
        if not les:
            raise CmdError("no lesson running · learn starts one")
        if arg == "hint":
            if les.complete:
                ui.say("lesson complete: learn next", "dim")
            else:
                st = les.steps[les.step]
                ui.say("hint: " + (st["hint"] or f"type  {st['try']}  and press Enter"), "warn")
        elif arg == "skip" and not les.complete:
            les.advance("skipped")
        elif arg == "back" and les.step > 0:
            les.step -= 1
            les.complete, les.flash = False, None
            les.begin_step()
        return
    idx = None
    if arg.isdigit():
        idx = int(arg) - 1
    else:
        idx = next((i for i, (n, *_) in enumerate(LESSONS) if n.startswith(arg)), None)
    if idx is None or not 0 <= idx < len(LESSONS):
        raise CmdError(f"no lesson '{arg}' · learn list shows them")
    start(ui, idx)


def start(ui, idx):
    ui.lesson = Lesson(ui, idx)
    ui.say(f"lesson {idx + 1}: {LESSONS[idx][1]} · the box at the top tells you what to "
           "do; it moves on by itself", "ok")
