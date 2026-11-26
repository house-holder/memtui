"""Plain-English explanations of what one instruction just did, and of what
any byte in memory could mean.

Explanations are computed after the fact from the undo journal: the
transaction holds the registers/flags from before the step and the old value
of every byte it overwrote, and the machine holds the state after.

Each explanation is a list of rows; a row is a list of (text, role) segments,
where role is a theme role name ("" for plain text).
"""

from .cpu import CONDITIONS, SYS_EXIT, SYS_EXIT_GROUP, SYS_READ, SYS_WRITE, sign_extend
from .isa import FLAGS, IMM, KIND, MEM, REG, REG_NAMES, RSP, SIZE_NAMES, encoding_fields

WHAT = {
    "mov": "dst = src", "movabs": "dst = 64-bit constant", "movzx": "dst = src, zero-extended",
    "movsx": "dst = src, sign-extended", "lea": "dst = the address itself (no memory read)",
    "xchg": "swap dst and src", "add": "dst = dst + src", "sub": "dst = dst - src",
    "cmp": "compute dst - src for the flags only", "and": "keep bits set in both",
    "or": "set bits set in either", "xor": "flip dst's bits where src has 1s",
    "test": "dst AND src for the flags only", "imul": "dst = dst × src (signed)",
    "inc": "dst = dst + 1 (CF untouched)", "dec": "dst = dst - 1 (CF untouched)",
    "neg": "dst = 0 - dst (flip all bits, add 1)", "not": "flip every bit (no flags)",
    "mul": "rdx:rax = rax × src (unsigned)", "div": "rax = rdx:rax ÷ src, rdx = remainder",
    "idiv": "signed rax = rdx:rax ÷ src, rdx = remainder",
    "shl": "shift bits left: × 2 per step", "shr": "shift bits right: ÷ 2 per step (unsigned)",
    "sar": "shift right, copying the sign bit: ÷ 2 per step (signed)",
    "rol": "rotate left: bits leaving the top re-enter at the bottom",
    "ror": "rotate right: bits leaving the bottom re-enter at the top",
    "jmp": "always jump", "call": "push the return address, then jump",
    **{j: "jump only if the condition holds, else fall through" for j in (
        "je", "jne", "jl", "jle", "jg", "jge", "jb", "jbe", "ja", "jae", "js", "jns")},
    "ret": "pop the return address into rip", "push": "rsp -= 8, then store at [rsp]",
    "pop": "load from [rsp], then rsp += 8", "hlt": "stop the CPU", "nop": "do nothing",
    "out": "debug-print a number", "putc": "write one byte to stdout",
    "syscall": "ask the 'OS': rax = number, args in rdi, rsi, rdx",
}

COND_TEXT = {
    "je": ("ZF=1", "equal / zero"), "jne": ("ZF=0", "not equal / not zero"),
    "jl": ("SF≠OF", "signed less"), "jge": ("SF=OF", "signed greater or equal"),
    "jle": ("ZF=1 or SF≠OF", "signed less or equal"),
    "jg": ("ZF=0 and SF=OF", "signed greater"),
    "jb": ("CF=1", "unsigned below"), "jae": ("CF=0", "unsigned above or equal"),
    "jbe": ("CF=1 or ZF=1", "unsigned below or equal"),
    "ja": ("CF=0 and ZF=0", "unsigned above"), "js": ("SF=1", "negative"),
    "jns": ("SF=0", "not negative"),
}

SYSCALL_NAMES = {SYS_READ: "read", SYS_WRITE: "write", SYS_EXIT: "exit",
                 SYS_EXIT_GROUP: "exit_group"}
ERRNO = {9: "EBADF: bad file descriptor", 14: "EFAULT: buffer outside memory",
         38: "ENOSYS: no such syscall"}


def mask(size):
    return (1 << (8 * size)) - 1


def hexv(v, size):
    return f"0x{v & mask(size):0{2 * size}X}"


def sig_bytes(v, size):
    """Fewest bytes (1/2/4/8, at most size) that hold v as a zero- or
    sign-extension, so 64-bit values like -3 don't need 64 binary digits."""
    v &= mask(size)
    s = sign_extend(v, size)
    for k in (1, 2, 4, 8):
        if k >= size:
            return size
        if v <= mask(k) or -(1 << (8 * k - 1)) <= s < 0:
            return k
    return size


def bits(v, nbytes, full_size):
    """Binary in nibble groups; '…' marks hidden upper bits (copies of the
    first shown bit, or zeros)."""
    v &= mask(nbytes)
    s = " ".join(f"{(v >> (4 * i)) & 15:04b}" for i in range(2 * nbytes - 1, -1, -1))
    return ("…" if nbytes < full_size else "") + s


def bit_segments(v, old, nbytes, full_size, changed_role="hot"):
    """Binary for v as segments: 1s bright, 0s dim, bits that differ from old
    (if given) highlighted."""
    segs = [("…" if nbytes < full_size else "", "dim")]
    for i in range(8 * nbytes - 1, -1, -1):
        b = (v >> i) & 1
        role = "bit1" if b else "bit0"
        if old is not None and ((old >> i) & 1) != b:
            role = changed_role
        segs.append((str(b), role))
        if i and i % 4 == 0:
            segs.append((" ", ""))
    return segs


def dec_text(v, size):
    """'250' or '250 = -6 signed' when the top bit is set."""
    v &= mask(size)
    s = sign_extend(v, size)
    return f"{v}" if s == v else f"{v} = {s} signed"


def char_text(v):
    return f"'{chr(v)}'" if 32 <= v < 127 else ""


class Before:
    """The machine as it was before a transaction (registers, flags, memory)."""

    def __init__(self, m, tx):
        regs, rip, flags = tx["state"][:3]
        self.regs, self.rip, self.flags = list(regs), rip, dict(flags)
        self.m = m
        self.old = {}
        for addr, old, _ in tx["mem"]:
            self.old.setdefault(addr, old)   # first entry holds the original byte

    def byte(self, a):
        return self.old.get(a, self.m.mem[a] if 0 <= a < self.m.size else 0)

    def rd(self, a, size):
        return int.from_bytes(bytes(self.byte(a + i) for i in range(size)), "little")

    def ea(self, o):
        return ((0 if o.abs else self.regs[o.reg]) + o.val) & ((1 << 64) - 1)

    def read(self, o):
        if o.mode == REG:
            return self.regs[o.reg] & mask(o.size)
        if o.mode == IMM:
            return o.val & mask(o.size)
        return self.rd(self.ea(o), o.size)


def opnd_name(o, before=None, syms=None):
    if o.mode == REG:
        return REG_NAMES[o.size][o.reg]
    if o.mode == IMM:
        return "imm"
    a = before.ea(o) if before else o.val
    return f"[{a:#06x}]"


def after_read(m, o, before):
    """Value of operand o after the instruction (memory at the address
    computed with the *old* registers, since that's where it was written)."""
    if o.mode == REG:
        return m.regs[o.reg] & mask(o.size)
    if o.mode == IMM:
        return o.val & mask(o.size)
    a = before.ea(o)
    if 0 <= a and a + o.size <= m.size:
        return int.from_bytes(m.mem[a:a + o.size], "little")
    return 0


class Table:
    """Aligned value rows:  sign  name  hex  decimal  binary  note."""

    def __init__(self, width):
        self.items, self.width = [], width

    def add(self, sign, name, v, size, old=None, note=""):
        self.items.append((sign, name, v & mask(size), size, old, note))

    def rows(self):
        if not self.items:
            return []
        nb_all = max(max(sig_bytes(v, sz), sig_bytes(old, sz) if old is not None else 1)
                     for _, _, v, sz, old, _ in self.items)
        hex_w = max(2 + 2 * sz for _, _, _, sz, _, _ in self.items) + 2
        dec_w = max(len(dec_text(v, sz)) for _, _, v, sz, _, _ in self.items) + 2
        bin_w = 10 * nb_all
        show_dec = 3 + 9 + hex_w + dec_w + bin_w <= self.width
        out = []
        for sign, name, v, sz, old, note in self.items:
            nb = min(nb_all, sz)
            row = [(f" {sign} ", "dim"), (f"{name:<9}", "label"), (f"{hexv(v, sz):<{hex_w}}", "")]
            if show_dec:
                row.append((f"{dec_text(v, sz):<{dec_w}}", ""))
            row += bit_segments(v, old, nb, sz)
            if note:
                row.append(("  " + note, "dim"))
            out.append(row)
        return out


def pack(items, width, lead="flags  "):
    """Lay out (text, role) groups in as few rows as fit the width."""
    rows, row, used = [], [(lead, "dim")], len(lead)
    for group in items:
        glen = sum(len(t) for t, _ in group) + 3
        if used + glen > width and len(row) > 1:
            rows.append(row)
            row, used = [(" " * len(lead), "")], len(lead)
        row += group + [("   ", "")]
        used += glen
    if len(row) > 1:
        rows.append(row)
    return rows


def short(n):
    return len(str(abs(n))) <= 6


def flag_reasons(op, size, a, b, r, cf_out=None):
    """Why each flag has its value, per flag name."""
    top = 8 * size - 1
    sa, sb, sr = (sign_extend(x, size) for x in (a, b, r))
    why = {"ZF": "result is 0" if r == 0 else "result isn't 0",
           "SF": f"top bit ({top}) is {(r >> top) & 1}" + (": negative if signed"
                                                            if (r >> top) & 1 else "")}
    if op == "add":
        why["CF"] = (f"unsigned overflow: carried out of bit {top}" if a + b > mask(size)
                     else "no carry out")
        ovf = not -(1 << top) <= sa + sb < (1 << top)
        why["OF"] = ((f"signed overflow: {sa} + {sb} = {sa + sb} won't fit" if short(sa + sb)
                      else "signed overflow: result's sign is wrong") if ovf
                     else "no signed overflow")
    elif op in ("sub", "cmp"):
        if short(a) and short(b):
            why["CF"] = f"borrow: {a} < {b} unsigned" if a < b else f"no borrow: {a} ≥ {b} unsigned"
        else:
            why["CF"] = "borrow: dst < src unsigned" if a < b else "no borrow: dst ≥ src unsigned"
        ovf = not -(1 << top) <= sa - sb < (1 << top)
        why["OF"] = ((f"signed overflow: {sa} - {sb} = {sa - sb} won't fit" if short(sa - sb)
                      else "signed overflow: result's sign is wrong") if ovf
                     else "no signed overflow")
    elif op in ("inc", "dec"):
        why["CF"] = f"{op} never changes CF"
        res = sa + (1 if op == "inc" else -1)
        why["OF"] = (f"signed overflow: {sa} {'+' if op == 'inc' else '-'} 1 wraps"
                     if not -(1 << top) <= res < (1 << top) else "no signed overflow")
    elif op == "neg":
        why["CF"] = "operand wasn't 0" if a else "operand was 0"
        why["OF"] = (f"{sa} has no positive twin in {SIZE_NAMES[size]}" if a == 1 << top
                     else "no signed overflow")
    elif op in ("and", "or", "xor", "test"):
        why["CF"] = why["OF"] = "always cleared by logic ops"
    elif op in ("shl", "shr", "sar", "rol", "ror"):
        why["CF"] = f"last bit shifted out was {cf_out}" if cf_out is not None else "unchanged"
    elif op == "imul":
        why["CF"] = why["OF"] = ("full product didn't fit, truncated" if cf_out
                                 else "product fits")
    elif op == "mul":
        return {"CF": "upper half is nonzero" if cf_out else "upper half is zero",
                "OF": "same as CF for mul"}
    return why


def explain_step(m, addr, ins, tx, syms=None, width=100):
    """Rows explaining instruction `ins` (at addr, or None if typed at the
    console) given its transaction tx and the machine after it ran."""
    syms = syms or {}
    rows = []
    if tx is None:
        return rows
    bf = Before(m, tx)
    op, d, s = ins.op, ins.dst, ins.src
    kind = KIND[op]
    size = d.size if d else 8
    rows.append([("what   ", "dim"), (WHAT.get(op, ""), "")])

    def value_row(sign, name, v, old=None, nbytes=None, size_=None, note=""):
        t = Table(width)
        t.add(sign, name, v, size_ or size, old, note)
        return t.rows()[0]

    def table(pairs, result=None, note=""):
        """pairs: [(sign, name, value)], result: (name, value, old) -> aligned rows."""
        t = Table(width)
        for sign, name, v in pairs:
            t.add(sign, name, v, size)
        if result:
            name, v, old = result
            t.add("=", name, v, size, old, note)
        rows.extend(t.rows())

    def flags_row(why):
        groups = []
        for f in FLAGS:
            if f not in why:
                continue
            was, now = bf.flags[f], m.flags[f]
            role = "hot" if was != now else ("ok" if now else "dim")
            change = f"{was}→{now}" if was != now else f"={now}"
            groups.append([(f"{f}{change}", role), (f" {why[f]}", "dim")])
        rows.extend(pack(groups, width))

    def mem_note(o, before_v, after_v):
        """Little-endian byte layout for a memory operand."""
        if o is None or o.mode != MEM:
            return
        a = bf.ea(o)
        raw = " ".join(f"{(after_v >> (8 * i)) & 0xFF:02X}" for i in range(o.size))
        rows.append([("memory ", "dim"), (f"[{a:#06x}]", "label"),
                     (f" holds bytes {raw}", ""),
                     ("  (little-endian: lowest byte first)" if o.size > 1 else "", "dim")])

    if op in ("mov", "movabs", "movzx", "movsx"):
        v = bf.read(s)
        new = after_read(m, d, bf)
        old = bf.read(d)
        if op == "movabs":
            v = s.val & mask(8)
        note = ""
        if op == "movzx":
            note = "upper bits filled with 0"
        elif op == "movsx":
            note = f"upper bits copy the sign bit ({(v >> (8 * s.size - 1)) & 1})"
        elif d.mode == REG and d.size == 4:
            note = f"writing {REG_NAMES[4][d.reg]} zeroes the top half of {REG_NAMES[8][d.reg]}"
        elif d.mode == REG and d.size < 4:
            note = f"the rest of {REG_NAMES[8][d.reg]} is unchanged"
        t = Table(width)
        t.add(" ", opnd_name(s, bf) if s.mode != IMM else "constant", v, s.size)
        t.add("→", opnd_name(d, bf), new, d.size, old, note)
        rows.extend(t.rows())
        mem_note(d, old, new)
        if s.mode == MEM:
            raw = " ".join(f"{bf.byte(bf.ea(s) + i):02X}" for i in range(s.size))
            rows.append([("memory ", "dim"), (f"[{bf.ea(s):#06x}]", "label"),
                         (f" had bytes {raw}", ""),
                         (" → read lowest byte first (little-endian)" if s.size > 1 else "",
                          "dim")])
    elif op == "lea":
        base = f"{REG_NAMES[8][s.reg]}={bf.regs[s.reg]:#x}" if not s.abs else ""
        disp = sign_extend(s.val, 8) if not s.abs else s.val
        expr = f"{base} {'+' if disp >= 0 else '-'} {abs(disp):#x}" if base else \
            (syms.get(disp) or f"{disp:#x}")
        rows.append([("calc   ", "dim"), (f"{expr} = {bf.ea(s):#x}", ""),
                     ("   memory isn't touched: lea is just arithmetic", "dim")])
        rows.append(value_row("→", opnd_name(d, bf), after_read(m, d, bf), bf.read(d)))
    elif op == "xchg":
        a, b = bf.read(d), bf.read(s)
        table([(" ", opnd_name(d, bf), a), (" ", opnd_name(s, bf), b)])
        rows.append([("       ", ""), ("swapped: ", "dim"), (f"{opnd_name(d, bf)}={hexv(b, size)}"
                     f"  {opnd_name(s, bf)}={hexv(a, size)}", "")])
    elif op in ("add", "sub", "cmp", "and", "or", "xor", "test"):
        a, b = bf.read(d), bf.read(s)
        r = {"add": a + b, "sub": a - b, "cmp": a - b, "and": a & b, "or": a | b,
             "xor": a ^ b, "test": a & b}[op] & mask(size)
        sym = {"add": "+", "sub": "-", "cmp": "-", "and": "&", "or": "|", "xor": "^",
               "test": "&"}[op]
        res_name = opnd_name(d, bf) if op not in ("cmp", "test") else "(result)"
        table([(" ", opnd_name(d, bf), a), (sym, opnd_name(s, bf) if s.mode != IMM
                                            else "imm", b)],
              (res_name, r, a if op not in ("cmp", "test") else None))
        if op in ("cmp", "test"):
            rows.append([("       ", ""), ("result thrown away; only the flags keep it", "dim")])
        if op == "xor" and d.mode == REG and s.mode == REG and d.reg == s.reg:
            rows.append([("idiom  ", "dim"),
                         ("x ^ x = 0: the classic way to zero a register", "warn")])
        if op == "and" and s.mode == IMM:
            rows.append([("idiom  ", "dim"), ("AND with a mask keeps only the 1-bits of the mask",
                                              "dim")])
        flags_row(flag_reasons(op, size, a, b, r))
    elif op in ("inc", "dec", "neg", "not"):
        a = bf.read(d)
        r = after_read(m, d, bf)
        table([(" ", opnd_name(d, bf), a)], (opnd_name(d, bf), r, a))
        if op == "neg":
            rows.append([("       ", ""), (f"two's complement: ~{hexv(a, size)} + 1 = "
                                           f"{hexv(r, size)} ({sign_extend(r, size)})", "dim")])
        if op != "not":
            flags_row({k: v for k, v in flag_reasons(op, size, a, 1, r).items()})
    elif kind == "shift":
        a = bf.read(d)
        cnt = bf.read(s) & (63 if size == 8 else 31)
        r = after_read(m, d, bf)
        table([(" ", opnd_name(d, bf), a)], (opnd_name(d, bf), r, a))
        if cnt:
            bitsz = 8 * size
            note = {"shl": f"= {a} × 2^{cnt} (mod 2^{bitsz})" if cnt < bitsz else "",
                    "shr": f"= {a} ÷ 2^{cnt}, rounded down",
                    "sar": f"= {sign_extend(a, size)} ÷ 2^{cnt}, rounded toward -∞",
                    "rol": "no bits lost", "ror": "no bits lost"}[op]
            rows.append([("       ", ""), (note, "dim")])
            why = flag_reasons(op, size, a, cnt, r, cf_out=m.flags["CF"])
            if op in ("rol", "ror"):
                why = {"CF": f"copy of the bit that wrapped around ({m.flags['CF']})"}
            flags_row(why)
        else:
            rows.append([("       ", ""), ("shift by 0: nothing changes, flags untouched", "dim")])
    elif op == "imul":
        a, b = bf.read(d), bf.read(s)
        r = after_read(m, d, bf)
        full = sign_extend(a, size) * sign_extend(b, size)
        table([(" ", opnd_name(d, bf), a), ("×", opnd_name(s, bf) if s.mode != IMM
                                            else "imm", b)], (opnd_name(d, bf), r, a))
        flags_row(flag_reasons("imul", size, a, b, r, cf_out=sign_extend(r, size) != full))
    elif op in ("mul", "div", "idiv"):
        src = bf.read(d)
        acc = REG_NAMES[size][0]
        hi = REG_NAMES[size][2] if size > 1 else "ah"
        if op == "mul":
            a = bf.regs[0] & mask(size)
            full = a * src
            t = Table(width)
            t.add(" ", acc, a, size)
            t.add("×", opnd_name(d, bf), src, size)
            rows.extend(t.rows())
            rows.append([(" = ", "dim"), (f"{full:#x} = {full}", ""),
                         (f"   low half → {acc}, high half → {hi if size > 1 else 'ah'}", "dim")])
            flags_row(flag_reasons("mul", size, a, src, full & mask(size),
                                   cf_out=full >> (8 * size)))
        else:
            if size == 1:
                dividend = bf.regs[0] & 0xFFFF
                rows.append([(" ", ""), ("dividend ax = ", "dim"), (f"{dividend:#x} = {dividend}", "")])
            else:
                dividend = ((bf.regs[2] & mask(size)) << (8 * size)) | (bf.regs[0] & mask(size))
                rows.append([(" ", ""), (f"dividend {hi}:{acc} = ", "dim"),
                             (f"{dividend:#x} = {dividend}", "")])
            rows.append(value_row("÷", opnd_name(d, bf), src, size_=size))
            q_reg = "al" if size == 1 else acc
            r_reg = "ah" if size == 1 else hi
            q = m.regs[0] & mask(size)
            rem = (m.regs[0] >> 8) & 0xFF if size == 1 else m.regs[2] & mask(size)
            rows.append([(" = ", "dim"), (f"quotient {sign_extend(q, size) if op == 'idiv' else q}",
                                          "hot"), (f" → {q_reg}", "dim"),
                         (f"   remainder {sign_extend(rem, size) if op == 'idiv' else rem}", "warm"),
                         (f" → {r_reg}", "dim")])
            if size > 1 and not (bf.regs[2] & mask(size)) and op == "div":
                rows.append([("       ", ""), (f"tip: zero {hi} before div (xor edx, edx), "
                                               "it's the top half of the dividend", "dim")])
    elif kind == "target" or op == "ret":
        target = m.rip
        name = syms.get(target, "")
        tgt = f"{target:#06x}" + (f" ({name})" if name else "")
        if op == "call":
            ret_addr = m.rd(m.regs[RSP], 8) if m.regs[RSP] + 8 <= m.size else 0
            rows.append([("stack  ", "dim"), (f"push return address {ret_addr:#06x}", ""),
                         (f" at [{m.regs[RSP]:#06x}]", "label"),
                         (f"   rsp {bf.regs[RSP]:#x} → {m.regs[RSP]:#x}", "dim")])
            rows.append([("jump   ", "dim"), (f"rip → {tgt}", "hot")])
        elif op == "ret":
            rows.append([("stack  ", "dim"), (f"pop {target:#06x}", ""),
                         (f" from [{bf.regs[RSP]:#06x}]", "label"),
                         (f"   rsp {bf.regs[RSP]:#x} → {m.regs[RSP]:#x}", "dim")])
            rows.append([("jump   ", "dim"), (f"back to {tgt}", "hot")])
        elif op == "jmp":
            rows.append([("jump   ", "dim"), (f"rip → {tgt}", "hot")])
        else:
            test, meaning = COND_TEXT[op]
            taken = CONDITIONS[op](bf.flags)
            fl = "  ".join(f"{f}={bf.flags[f]}" for f in FLAGS if f in test)
            rows.append([("test   ", "dim"), (f"{op}: jump if {test}", ""),
                         (f"  ({meaning})", "dim")])
            dest = ins.dst.val if ins.dst.mode == IMM else bf.read(ins.dst)
            dname = syms.get(dest, "")
            rows.append([("flags  ", "dim"), (fl, "label"), ("  →  ", "dim"),
                         ("TAKEN" if taken else "not taken", "hot" if taken else "warm"),
                         (f": rip → {tgt}" if taken else
                          f": falls through to {target:#06x} (not {dest:#06x}"
                          + (f" {dname}" if dname else "") + ")", "")])
    elif op == "push":
        v = d.val & mask(8) if d.mode == IMM else bf.read(d)
        rows.append(value_row(" ", opnd_name(d, bf) if d.mode != IMM else "imm", v, size_=8))
        rows.append([("stack  ", "dim"), (f"rsp {bf.regs[RSP]:#x} - 8 = {m.regs[RSP]:#x}", ""),
                     (f", value stored at [{m.regs[RSP]:#06x}]", "label"),
                     ("  the stack grows down", "dim")])
    elif op == "pop":
        v = after_read(m, d, bf)
        rows.append(value_row("→", opnd_name(d, bf), v, bf.read(d), size_=8))
        rows.append([("stack  ", "dim"), (f"read [{bf.regs[RSP]:#06x}]", "label"),
                     (f", rsp {bf.regs[RSP]:#x} + 8 = {m.regs[RSP]:#x}", ""),
                     ("  (the bytes stay in memory)", "dim")])
    elif op == "syscall":
        nr, fd, buf, cnt = bf.regs[0], bf.regs[7], bf.regs[6], bf.regs[2]
        name = SYSCALL_NAMES.get(nr)
        ret = sign_extend(m.regs[0], 8)
        if name == "write":
            text = bytes(m.mem[buf:buf + min(cnt, 40)]) if buf + cnt <= m.size else b""
            rows.append([("call   ", "dim"), (f"write(fd={fd}, buf={buf:#x}, count={cnt})", ""),
                         ("  ", ""), (repr(text.decode('utf-8', 'replace'))
                                      + ("…" if cnt > 40 else ""), "out")])
        elif name == "read":
            got = ret if 0 < ret <= cnt and buf + ret <= m.size else 0
            text = bytes(m.mem[buf:buf + min(got, 40)])
            rows.append([("call   ", "dim"), (f"read(fd={fd}, buf={buf:#x}, count={cnt})", ""),
                         ("  got ", "dim"), (repr(text.decode("utf-8", "replace"))
                                             + ("…" if got > 40 else ""), "out")])
        elif name in ("exit", "exit_group"):
            rows.append([("call   ", "dim"), (f"{name}(status={fd & 0xFF})", ""),
                         ("  the program ends", "dim")])
        else:
            rows.append([("call   ", "dim"), (f"syscall {nr}", ""), ("  (unknown)", "err")])
        if name not in ("exit", "exit_group"):
            rows.append([("result ", "dim"), (f"rax = {ret}", "hot" if ret >= 0 else "err"),
                         (f"  {ERRNO.get(-ret, '')}" if ret < 0 else
                          ("  bytes transferred" if name in ("read", "write") else ""), "dim"),
                         ("   (rcx, r11 clobbered, like real x86)", "dim")])
    elif op == "putc":
        v = bf.read(d) & 0xFF
        rows.append([("output ", "dim"), (f"byte {v:#04x} = {v}", ""),
                     (f"  {char_text(v) or ('newline' if v == 10 else 'not printable')}", "out")])
    elif op == "out":
        v = bf.read(d)
        rows.append(value_row(" ", opnd_name(d, bf) if d.mode != IMM else "imm", v,
                              size_=d.size))
    elif op == "hlt":
        rows.append([("       ", ""), ("the CPU stops here; reset or load to start over", "dim")])
    return rows


def inspect(m, addr, syms=None, labels=None):
    """Rows describing what the bytes at addr could mean."""
    syms = syms or {}
    rows = []
    if not 0 <= addr < m.size:
        return rows
    b = m.mem[addr]
    s8 = sign_extend(b, 1)
    rows.append([("byte   ", "dim"), (f"0x{b:02X}", "label"), (f"  {b}", ""),
                 (f" ({s8} signed)" if s8 < 0 else "", "dim"), ("  ", "")]
                + bit_segments(b, None, 1, 1)
                + [(f"  {char_text(b)}" if char_text(b) else
                    ("  NUL" if b == 0 else ("  newline" if b == 10 else "")), "out")])
    for size in (2, 4, 8):
        if addr + size <= m.size:
            v = int.from_bytes(m.mem[addr:addr + size], "little")
            raw = " ".join(f"{x:02X}" for x in m.mem[addr:addr + size])
            sv = sign_extend(v, size)
            rows.append([(f"{SIZE_NAMES[size]:<7}", "dim"), (f"{hexv(v, size):<19}", "label"),
                         (f"{v}" + (f" ({sv})" if sv != v else ""), ""),
                         (f"   from bytes {raw}" if size < 8 else "   ← bytes read in reverse "
                          "order (little-endian)", "dim")])
    fields = encoding_fields(m.mem, addr)
    for i, (hx, bn, meaning) in enumerate(fields):
        rows.append([("as code" if i == 0 else "       ", "dim"), (f" {hx:<24}", "label"),
                     (f"{bn:<11}", "bit1"), (meaning, "")])
    return rows


def calc_rows(v):
    """`= expr`: one value in every base and every size."""
    rows = []
    neg = v < 0
    absv = -v if neg else v
    ch = char_text(v) if 0 <= v < 256 else ""
    rows.append([(f"= {v}", "ok"), (f"   {'-' if neg else ''}{absv:#x}", "label"),
                 (f"   {'-' if neg else ''}0b{absv:_b}", ""),
                 (f"   0o{absv:o}" if not neg else "", "dim"), (f"   {ch}" if ch else "", "out")])
    for size in (1, 2, 4, 8):
        bitsz = 8 * size
        u = v & mask(size)
        s = sign_extend(u, size)
        fits_u, fits_s = 0 <= v <= mask(size), -(1 << (bitsz - 1)) <= v < (1 << (bitsz - 1))
        note = "" if (fits_u or fits_s) else f"doesn't fit: wraps to {u}"
        if neg and fits_s:
            note = f"two's complement: 2^{bitsz} - {absv} = {u}"
        row = [(f"  {SIZE_NAMES[size]:<6}", "dim"), (f"{hexv(u, size):<19}", "label"),
               (f"u {u:<21}", ""), (f"s {s:<21}", "")]
        if size <= 2:
            row += bit_segments(u, None, size, size)
        if note:
            row.append(("   " + note, "warn" if "wraps" in note else "dim"))
        rows.append(row)
    return rows
