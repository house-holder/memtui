"""The machine: memory, registers, flags, an execution engine, and an undo journal.

Every change (a CPU step, a console instruction, a fill...) runs inside a
transaction. The journal records old byte values and old register state, so
any transaction can be rolled back (on a fault) or undone later (step back).
"""

import re
from collections import deque

from .isa import (FLAGS, IMM, KIND, MASK64, MEM, REG, RSP, Opnd, decode)
from .vterm import VTerm

SYS_READ, SYS_WRITE, SYS_EXIT, SYS_EXIT_GROUP = 0, 1, 60, 231
EBADF, EFAULT, ENOSYS = 9, 14, 38

MAX_HISTORY = 20000

CONDITIONS = {
    "jmp": lambda f: True,
    "je": lambda f: f["ZF"],
    "jne": lambda f: not f["ZF"],
    "jl": lambda f: f["SF"] != f["OF"],
    "jge": lambda f: f["SF"] == f["OF"],
    "jle": lambda f: f["ZF"] or f["SF"] != f["OF"],
    "jg": lambda f: not f["ZF"] and f["SF"] == f["OF"],
    "jb": lambda f: f["CF"],
    "jae": lambda f: not f["CF"],
    "jbe": lambda f: f["CF"] or f["ZF"],
    "ja": lambda f: not f["CF"] and not f["ZF"],
    "js": lambda f: f["SF"],
    "jns": lambda f: not f["SF"],
}


class Fault(Exception):
    pass


ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def printable(raw):
    text = ANSI.sub("", bytes(raw).decode("utf-8", "replace")).expandtabs(4)
    return "".join(ch if ch.isprintable() else "·" for ch in text)


def mask(size):
    return (1 << (8 * size)) - 1


def sign_extend(v, size):
    bits = 8 * size
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


class Machine:
    def __init__(self, size, emit=print):
        self.size = size
        self.mem = bytearray(size)
        self.regs = [0] * 16
        self.regs[RSP] = size
        self.rip = 0
        self.flags = dict.fromkeys(FLAGS, 0)
        self.halted = False
        self.steps = 0
        self.emit = emit             # emit(kind, text): "stdout", "stderr", "out", ...
        self.streams = {1: bytearray(), 2: bytearray()}   # partial output lines
        self.stdin = b""             # emulated stdin contents
        self.stdin_pos = 0           # how much of it has been read
        self.exit_code = None
        self.tty = VTerm()           # the screen stdout draws on (see vterm.py)
        self.stack_limit = 0         # lowest address the stack may grow to
        self.stack_peak = size       # lowest rsp seen so far (high-water mark)

        # "generation" bookkeeping, used by the UI for change heat-maps
        self.gen = 0
        self.mem_gen = [-99] * size
        self.reg_gen = [-99] * 16
        self.flag_gen = dict.fromkeys(FLAGS, -99)
        self.rip_moved = False

        self.tx = None
        self.history = deque(maxlen=MAX_HISTORY)
        self.first_write = None      # first non-stack address written in last tx
        self.counts = {}             # addr -> times executed (a tiny profiler)
        self._dcache = {}            # addr -> (bytes there, decoded Instr)
        self.last_tx = None          # the most recent transaction (for explanations)

    # ------------------------------------------------------------ journal

    def _state(self):
        return (tuple(self.regs), self.rip, dict(self.flags), self.halted, self.steps,
                self.stdin_pos, self.exit_code, tuple(self.reg_gen), dict(self.flag_gen))

    def begin(self):
        self.tx = {"mem": [], "state": self._state()}
        self.first_write = None

    def commit(self, record=True):
        tx, self.tx = self.tx, None
        self.last_tx = tx
        old = tx["state"]
        # fast path: a CPU step always bumps `steps`, so no need to compare everything
        changed = bool(tx["mem"]) or old[4] != self.steps or old[:7] != self._state()[:7]
        if changed:
            self.gen += 1
            if record:
                self.history.append(tx)
        return changed

    def rollback(self):
        tx, self.tx = self.tx, None
        for addr, old, old_gen in reversed(tx["mem"]):
            self.mem[addr], self.mem_gen[addr] = old, old_gen
        (regs, self.rip, flags, self.halted, self.steps, self.stdin_pos, self.exit_code,
         reg_gen, flag_gen) = tx["state"]
        self.regs, self.flags = list(regs), dict(flags)
        self.reg_gen, self.flag_gen = list(reg_gen), dict(flag_gen)

    def undo(self):
        """Revert the last recorded transaction, as a new (highlighted) change."""
        if not self.history:
            return False
        tx = self.history.pop()
        self.begin()
        for addr, old, _ in reversed(tx["mem"]):
            self.w8(addr, old)
        regs, rip, flags, halted, steps, stdin_pos, exit_code, _, _ = tx["state"]
        if steps < self.steps and self.counts.get(rip):   # un-count an undone CPU step
            self.counts[rip] -= 1
            if not self.counts[rip]:
                del self.counts[rip]
        for i, v in enumerate(regs):
            self.set_reg(i, v)
        self.rip, self.halted, self.steps = rip, halted, steps
        self.stdin_pos, self.exit_code = stdin_pos, exit_code
        for k, v in flags.items():
            self.set_flag(k, v)
        self.commit(record=False)
        return True

    # ------------------------------------------------------------ raw access

    def check(self, addr, n=1):
        if addr < 0 or addr + n > self.size:
            raise Fault(f"memory access {addr:#x}+{n} outside 0..{self.size - 1:#x}")

    def w8(self, addr, v):
        self.check(addr)
        v &= 0xFF
        if self.mem[addr] != v:
            self.tx["mem"].append((addr, self.mem[addr], self.mem_gen[addr]))
            self.mem[addr] = v
            self.mem_gen[addr] = self.gen + 1
            if self.first_write is None and not (self.regs[RSP] - 8 <= addr):
                self.first_write = addr

    def write_bytes(self, addr, data):
        self.check(addr, len(data))
        for i, b in enumerate(data):
            self.w8(addr + i, b)

    def rd(self, addr, size):
        self.check(addr, size)
        return int.from_bytes(self.mem[addr:addr + size], "little")

    def wr(self, addr, size, v):
        self.write_bytes(addr, (v & mask(size)).to_bytes(size, "little"))

    def set_reg(self, i, v):
        v &= MASK64
        if i == RSP and v < self.stack_peak:
            self.stack_peak = v
        if self.regs[i] != v:
            self.regs[i] = v
            self.reg_gen[i] = self.gen + 1

    def set_flag(self, name, v):
        v = int(bool(v))
        if self.flags[name] != v:
            self.flags[name] = v
            self.flag_gen[name] = self.gen + 1

    # ------------------------------------------------------------ operands

    def ea(self, o):
        base = 0 if o.abs else self.regs[o.reg]
        return (base + o.val) & MASK64

    def read(self, o):
        if o.mode == REG:
            return self.regs[o.reg] & mask(o.size)
        if o.mode == IMM:
            return o.val & mask(o.size)
        if o.mode == MEM:
            return self.rd(self.ea(o), o.size)
        raise Fault("missing operand")

    def write(self, o, v):
        v &= mask(o.size)
        if o.mode == REG:
            if o.size == 8:
                self.set_reg(o.reg, v)
            elif o.size == 4:           # x86: 32-bit writes zero the upper half
                self.set_reg(o.reg, v)
            else:                       # 8/16-bit writes merge
                m = mask(o.size)
                self.set_reg(o.reg, (self.regs[o.reg] & ~m) | v)
        elif o.mode == MEM:
            self.wr(self.ea(o), o.size, v)
        else:
            raise Fault("can't write to an immediate")

    def push(self, v):
        sp = (self.regs[RSP] - 8) & MASK64
        if sp < self.stack_limit:    # like a guard page below a real stack
            raise Fault(f"stack overflow: push to {sp:#x} is below the stack "
                        f"limit {self.stack_limit:#x}")
        self.wr(sp, 8, v)
        self.set_reg(RSP, sp)

    def pop(self):
        sp = self.regs[RSP]
        v = self.rd(sp, 8)
        self.set_reg(RSP, sp + 8)
        return v

    # ------------------------------------------------------------ flags

    def _flags_zs(self, r, size):
        self.set_flag("ZF", r == 0)
        self.set_flag("SF", r >> (8 * size - 1) & 1)

    def _add(self, a, b, size, keep_cf=False):
        full = a + b
        r = full & mask(size)
        sign = 1 << (8 * size - 1)
        self._flags_zs(r, size)
        if not keep_cf:
            self.set_flag("CF", full > mask(size))
        self.set_flag("OF", ~(a ^ b) & (a ^ r) & sign)
        return r

    def _sub(self, a, b, size, keep_cf=False):
        r = (a - b) & mask(size)
        sign = 1 << (8 * size - 1)
        self._flags_zs(r, size)
        if not keep_cf:
            self.set_flag("CF", a < b)
        self.set_flag("OF", (a ^ b) & (a ^ r) & sign)
        return r

    def _logic(self, r, size):
        self._flags_zs(r, size)
        self.set_flag("CF", 0)
        self.set_flag("OF", 0)
        return r

    # ------------------------------------------------------------ execution

    def fetch(self, addr):
        """Decode the instruction at addr, cached until its bytes change."""
        raw = self.mem[addr:addr + 16]
        hit = self._dcache.get(addr)
        if hit is not None and hit[0] == raw:
            return hit[1]
        ins = decode(self.mem, addr)
        self._dcache[addr] = (raw, ins)
        return ins

    def step(self):
        """Fetch, decode, execute one instruction at rip; returns it. Raises Fault."""
        if self.halted:
            raise Fault("cpu is halted (reset, or jmp somewhere)")
        rip = self.rip
        ins = self.fetch(rip)
        if ins is None:
            raise Fault(f"invalid instruction at {rip:#06x}")
        nxt = self.execute(ins, (rip + ins.length) & MASK64)
        if not self.halted:
            self.rip = nxt
        self.steps += 1
        self.counts[rip] = self.counts.get(rip, 0) + 1
        return ins

    def execute(self, ins, next_ip):
        """Execute one decoded instruction; return the address to continue at."""
        op, d, s = ins.op, ins.dst, ins.src
        size = d.size if d else 8
        kind = KIND[op]

        if op == "hlt":
            self.halted = True
            self.flush()
            return self.rip
        if op == "nop":
            return next_ip

        if kind == "target":
            target = self.read(d)
            if op == "call":
                self.push(next_ip)
                return target
            return target if CONDITIONS[op](self.flags) else next_ip
        if op == "ret":
            return self.pop()
        if op == "push":
            self.push(self.read(d) if d.mode != IMM else d.val & MASK64)
            return next_ip
        if op == "pop":
            self.write(d, self.pop())
            return next_ip

        if op in ("mov", "movabs", "movzx"):
            self.write(d, self.read(s))
        elif op == "movsx":
            self.write(d, sign_extend(self.read(s), s.size))
        elif op == "lea":
            self.write(d, self.ea(s))
        elif op == "xchg":
            a, b = self.read(d), self.read(s)
            self.write(d, b)
            self.write(s, a)
        elif op in ("add", "sub", "cmp"):
            a, b = self.read(d), self.read(s)
            r = self._add(a, b, size) if op == "add" else self._sub(a, b, size)
            if op != "cmp":
                self.write(d, r)
        elif op in ("and", "or", "xor", "test"):
            a, b = self.read(d), self.read(s)
            r = {"and": a & b, "test": a & b, "or": a | b, "xor": a ^ b}[op]
            self._logic(r, size)
            if op != "test":
                self.write(d, r)
        elif op == "imul":
            full = sign_extend(self.read(d), size) * sign_extend(self.read(s), size)
            r = full & mask(size)
            over = sign_extend(r, size) != full
            self._flags_zs(r, size)
            self.set_flag("CF", over)
            self.set_flag("OF", over)
            self.write(d, r)
        elif op in ("inc", "dec"):
            a = self.read(d)
            self.write(d, self._add(a, 1, size, True) if op == "inc"
                       else self._sub(a, 1, size, True))
        elif op == "neg":
            a = self.read(d)
            self.write(d, self._sub(0, a, size))
            self.set_flag("CF", a != 0)
        elif op == "not":
            self.write(d, ~self.read(d))
        elif kind == "shift":
            self._shift(op, d, self.read(s), size)
        elif op in ("mul", "div", "idiv"):
            self._muldiv(op, d, size)
        elif op == "syscall":
            return self._syscall(next_ip)
        elif op == "out":
            v = self.read(d)
            sv = sign_extend(v, d.size)
            self.flush(1)
            self.emit("out", f"out ← {v:#x}  ({v}" + (f", {sv}" if sv < 0 else "") + ")")
        elif op == "putc":
            self.write_stream(1, bytes([self.read(d) & 0xFF]))
        else:
            raise Fault(f"unimplemented: {op}")
        return next_ip

    def _shift(self, op, d, count, size):
        bits = 8 * size
        count &= 63 if size == 8 else 31
        if count == 0:
            return
        a = self.read(d)
        m = mask(size)
        if op == "shl":
            r = (a << count) & m
            self.set_flag("CF", (a >> (bits - count)) & 1 if count <= bits else 0)
        elif op == "shr":
            r = a >> count
            self.set_flag("CF", (a >> (count - 1)) & 1)
        elif op == "sar":
            r = (sign_extend(a, size) >> count) & m
            self.set_flag("CF", (sign_extend(a, size) >> (count - 1)) & 1)
        else:
            c = count % bits
            r = ((a << c) | (a >> (bits - c))) & m if op == "rol" \
                else ((a >> c) | (a << (bits - c))) & m
            self.set_flag("CF", (r & 1) if op == "rol" else (r >> (bits - 1)) & 1)
            self.write(d, r)
            return
        self._flags_zs(r, size)
        self.write(d, r)

    # ------------------------------------------------------------ mul / div

    def _muldiv(self, op, d, size):
        """x86 one-operand forms: the other operand and the results live in
        rax/rdx (or ax / al:ah for bytes)."""
        bits, m = 8 * size, mask(size)
        src = self.read(d)
        acc = lambda reg: Opnd(REG, size, reg)  # noqa: E731  sized rax / rdx
        if op == "mul":
            full = (self.regs[0] & m) * src
            if size == 1:
                self.write(Opnd(REG, 2, 0), full)          # ax = al * src
            else:
                self.write(acc(0), full)                   # rdx:rax = rax * src
                self.write(acc(2), full >> bits)
            self.set_flag("CF", full >> bits)
            self.set_flag("OF", full >> bits)
            return
        if size == 1:
            dividend = self.regs[0] & 0xFFFF               # ax
        else:
            dividend = ((self.regs[2] & m) << bits) | (self.regs[0] & m)  # rdx:rax
        if src == 0:
            raise Fault("divide error: division by zero")
        if op == "div":
            q, r = divmod(dividend, src)
            if q > m:
                raise Fault("divide error: quotient doesn't fit")
        else:  # idiv truncates toward zero
            dv, sv = sign_extend(dividend, 2 * size), sign_extend(src, size)
            q = abs(dv) // abs(sv) * (-1 if (dv < 0) != (sv < 0) else 1)
            r = dv - q * sv
            if not -(1 << (bits - 1)) <= q < (1 << (bits - 1)):
                raise Fault("divide error: quotient doesn't fit")
        if size == 1:                                      # al = quotient, ah = remainder
            self.set_reg(0, (self.regs[0] & ~0xFFFF) | ((r & 0xFF) << 8) | (q & 0xFF))
        else:
            self.write(acc(0), q)
            self.write(acc(2), r)

    # ------------------------------------------------------------ syscalls

    def rflags(self):
        f = self.flags
        return f["CF"] | 2 | f["ZF"] << 6 | f["SF"] << 7 | f["OF"] << 11

    def _syscall(self, next_ip):
        """Linux x86-64 ABI: rax = number, args in rdi, rsi, rdx; result in rax.
        Like the real instruction, it clobbers rcx (return rip) and r11 (rflags)."""
        nr, fd, buf, count = self.regs[0], self.regs[7], self.regs[6], self.regs[2]
        self.set_reg(1, next_ip)
        self.set_reg(11, self.rflags())
        in_bounds = lambda n: buf + n <= self.size  # noqa: E731
        if nr == SYS_READ:
            if fd != 0:
                ret = -EBADF
            else:
                n = min(count, len(self.stdin) - self.stdin_pos)
                if not in_bounds(n):
                    ret = -EFAULT
                else:
                    self.write_bytes(buf, self.stdin[self.stdin_pos:self.stdin_pos + n])
                    self.stdin_pos += n
                    ret = n
        elif nr == SYS_WRITE:
            if fd not in (1, 2):
                ret = -EBADF
            elif not in_bounds(count):
                ret = -EFAULT
            else:
                self.write_stream(fd, bytes(self.mem[buf:buf + count]))
                ret = count
        elif nr in (SYS_EXIT, SYS_EXIT_GROUP):
            self.exit_code = fd & 0xFF
            self.halted = True
            self.flush()
            self.emit("exit" if self.exit_code == 0 else "exit_err", f"exit({self.exit_code})")
            return self.rip
        else:
            ret = -ENOSYS
        self.set_reg(0, ret)
        return next_ip

    # ------------------------------------------------------------ output

    def write_stream(self, fd, data):
        """Line-buffered, like a terminal: complete lines go out on newline."""
        if fd == 1:
            self.tty.feed(data)
            if self.tty.active:      # stdout is a picture now, not lines
                self.streams[1].clear()
                return
        buf = self.streams[fd]
        buf += data
        while b"\n" in buf:
            line, _, rest = bytes(buf).partition(b"\n")
            self.emit("stdout" if fd == 1 else "stderr", printable(line))
            buf[:] = rest

    def pending(self, fd):
        return printable(self.streams[fd])

    def flush(self, *fds):
        for fd in fds or (1, 2):
            if self.streams[fd]:
                self.emit("stdout" if fd == 1 else "stderr", printable(self.streams[fd]))
                self.streams[fd].clear()

    # ------------------------------------------------------------ programs

    def reset_cpu(self, entry=0):
        for i in range(16):
            self.set_reg(i, 0)
        self.set_reg(RSP, self.size)
        self.rip = entry
        for f in FLAGS:
            self.set_flag(f, 0)
        self.halted = False
        self.steps = 0
        self.stdin_pos = 0
        self.exit_code = None
        self.tty.reset()
        self.stack_peak = self.size
        self.counts = {}

    def load(self, prog):
        """Zero memory, write the program image, reset the CPU to its entry."""
        for addr, data in prog.chunks:
            self.check(addr, len(data))
        image = bytearray(self.size)
        for addr, data in prog.chunks:
            image[addr:addr + len(data)] = data
        for i, b in enumerate(image):
            if self.mem[i] != b:
                self.w8(i, b)
        self.reset_cpu(prog.entry)
