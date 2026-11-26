"""A small two-pass, NASM-flavored assembler for the memtui ISA.

Syntax:
    label:                      ; labels end with a colon
    .loop:                      ; local label: really "label.loop" (NASM-style)
    NAME equ 42                 ; constants
    org 0x100                   ; set the assembly address
    mov rax, [rbx + 8]          ; intel order: dst, src
    mov byte [buf + 3], 'A'     ; size prefix when nothing else implies one
    db "hi", 10, 0  /  dw / dd / dq 1, 2, label
    resb 16 / resq 4            ; reserve zeroed space
    times 4 db 0xFF             ; repeat any line
    align 8
    .stack 0x200                ; stack this program needs (default 0x100)
    .memory 0x1000              ; minimum total memory (e.g. for big buffers)

Numbers: 42, 0x2a, 0b0010_1010 (dots/underscores ok), 'A'.
Expressions (NASM-like precedence, loosest first):
    ||   &&   == != < <= > >=   |   ^   &   << >>   + -   * / %   unary - + ~ !
over numbers, labels, $ (current address), and, at the console, registers.
"""

import difflib
import re
from dataclasses import dataclass, field

from .isa import (ALIASES, IMM, KIND, MEM, OPCODE, REG, REGS, SIZE_NAMES, Opnd,
                  encode)


class AsmError(Exception):
    def __init__(self, msg, lineno=None, line=None):
        super().__init__(msg)
        self.lineno, self.line = lineno, line


SIZE_WORDS = {name: size for size, name in SIZE_NAMES.items()}
DATA_WIDTH = {"db": 1, "dw": 2, "dd": 4, "dq": 8}
RES_WIDTH = {"resb": 1, "resw": 2, "resd": 4, "resq": 8}
DIRECTIVES = {"org", "align", "times", ".stack", ".memory", "equ"} | set(DATA_WIDTH) | set(RES_WIDTH)

TOKEN = re.compile(r"""\s*(
      '(?:\\.|[^'\\])'           # char literal
    | 0[xX][0-9a-fA-F_]+
    | 0[bB][01_.]+
    | \d[\d_]*
    | [A-Za-z_.$][\w.$]*
    | <<|>>|<=|>=|==|!=|&&|\|\|
    | [-+*/%()&|^~!<>]
)""", re.X)
ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "e": "\x1b", "\\": "\\", "'": "'", '"': '"'}


def unescape(s):
    """Backslash escapes: \\n \\t \\r \\0 \\e (ESC) \\\\ \\' \\" and \\xNN."""
    out, i = [], 0
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s):
            nxt = s[i + 1]
            if nxt == "x" and re.fullmatch(r"[0-9a-fA-F]{2}", s[i + 2:i + 4]):
                out.append(chr(int(s[i + 2:i + 4], 16)))
                i += 4
                continue
            out.append(ESCAPES.get(nxt, nxt))
            i += 2
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


# ---------------------------------------------------------------- expressions

# binary operators by precedence level (loosest first)
LEVELS = [("||",), ("&&",), ("==", "!=", "<", "<=", ">", ">="), ("|",), ("^",), ("&",),
          ("<<", ">>"), ("+", "-"), ("*", "/", "%")]


def _apply(op, a, b):
    if op in ("/", "%") and b == 0:
        raise AsmError("division by zero in expression")
    if op in ("<<", ">>") and not 0 <= b < 4096:
        raise AsmError(f"shift count {b} out of range")
    return {
        "||": lambda: int(bool(a) or bool(b)), "&&": lambda: int(bool(a) and bool(b)),
        "==": lambda: int(a == b), "!=": lambda: int(a != b), "<": lambda: int(a < b),
        "<=": lambda: int(a <= b), ">": lambda: int(a > b), ">=": lambda: int(a >= b),
        "|": lambda: a | b, "^": lambda: a ^ b, "&": lambda: a & b,
        "<<": lambda: a << b, ">>": lambda: a >> b, "+": lambda: a + b, "-": lambda: a - b,
        "*": lambda: a * b, "/": lambda: a // b, "%": lambda: a % b,
    }[op]()


class Expr:
    """Precedence-climbing evaluator.  `lookup(name)` resolves identifiers."""

    def __init__(self, text, lookup):
        self.toks, pos = [], 0
        text = text.strip()
        while pos < len(text):
            m = TOKEN.match(text, pos)
            if not m or not m.group(1):
                raise AsmError(f"can't parse '{text[pos:].strip()}'")
            self.toks.append(m.group(1))
            pos = m.end()
        self.i, self.lookup = 0, lookup

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else None

    def take(self):
        t = self.peek()
        self.i += 1
        return t

    def value(self):
        if not self.toks:
            raise AsmError("missing value")
        v = self.binary(0)
        if self.peek() is not None:
            raise AsmError(f"unexpected '{self.peek()}'")
        return v

    def binary(self, level):
        if level == len(LEVELS):
            return self.unary()
        v = self.binary(level + 1)
        while self.peek() in LEVELS[level]:
            op = self.take()
            v = _apply(op, v, self.binary(level + 1))
        return v

    def unary(self):
        t = self.peek()
        if t in ("-", "+", "~", "!"):
            self.take()
            v = self.unary()
            return {"-": -v, "+": v, "~": ~v, "!": int(not v)}[t]
        return self.atom()

    def atom(self):
        t = self.take()
        if t is None:
            raise AsmError("expression ends early")
        if t == "(":
            v = self.binary(0)
            if self.take() != ")":
                raise AsmError("missing ')'")
            return v
        if t[0] == "'":
            return ord(unescape(t[1:-1]))
        low = t.lower().replace("_", "")
        if low.startswith("0x"):
            return int(low, 16)
        if low.startswith("0b"):
            return int(low[2:].replace(".", ""), 2)
        if t[0].isdigit():
            return int(low)
        if not re.fullmatch(r"[A-Za-z_.$][\w.$]*", t):
            raise AsmError(f"unexpected '{t}'")
        return self.lookup(t)


def eval_expr(text, symbols, pc=0, regs=None, strict=True, scope=""):
    def lookup(name):
        if name == "$":
            return pc
        if name.startswith(".") and scope + name in symbols:   # local label
            return symbols[scope + name]
        if name in symbols:
            return symbols[name]
        if regs is not None and name.lower() in REGS:
            i, size = REGS[name.lower()]
            return regs[i] & ((1 << (8 * size)) - 1)
        if name.startswith("."):                                 # unique suffix
            hits = [k for k in symbols if k.endswith(name)]
            if len(hits) == 1:
                return symbols[hits[0]]
        if strict:
            pool = list(symbols) + (list(REGS) if regs is not None else [])
            near = difflib.get_close_matches(name, pool, n=3, cutoff=0.6)
            raise AsmError(f"unknown symbol '{name}'"
                           + (f" (did you mean {', '.join(near)}?)" if near else ""))
        return 0
    return Expr(text, lookup).value()


# ------------------------------------------------------------------ operands

def split_top(s, sep=","):
    """Split on sep, ignoring separators inside quotes or brackets."""
    parts, cur, depth, quote = [], [], 0, None
    for ch in s:
        if quote:
            cur.append(ch)
            if ch == quote and (len(cur) < 2 or cur[-2] != "\\"):
                quote = None
            continue
        if ch in "'\"":
            quote = ch
        elif ch in "[(":
            depth += 1
        elif ch in "])":
            depth -= 1
        elif ch == sep and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
            continue
        cur.append(ch)
    parts.append("".join(cur).strip())
    return [p for p in parts if p]


def split_terms(inner):
    """Split an address like 'rbp - 8' or 'table + (i << 3)' into signed
    top-level terms: [('+', 'rbp'), ('-', '8')]."""
    terms, cur, depth, quote, sign = [], "", 0, None, "+"
    for ch in inner:
        if quote:
            cur += ch
            if ch == quote:
                quote = None
            continue
        if ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch in "+-" and depth == 0 and cur.strip() \
                and cur.strip()[-1] not in "+-*/%&|^~!<>=(":
            terms.append((sign, cur.strip()))
            cur, sign = "", ch
            continue
        cur += ch
    if cur.strip():
        terms.append((sign, cur.strip()))
    return terms


def parse_operand(text, symbols, pc, strict=True, scope=""):
    t = text.strip()
    size = 0
    m = re.match(r"(byte|word|dword|qword)\s+(?:ptr\s+)?(.*)$", t, re.I)
    if m:
        size, t = SIZE_WORDS[m.group(1).lower()], m.group(2).strip()

    if t.startswith("[") and t.endswith("]"):
        base, rest = None, []
        for sign, term in split_terms(t[1:-1]):
            if term.lower() in REGS:
                idx, rsize = REGS[term.lower()]
                if rsize != 8:
                    raise AsmError(f"address register must be 64-bit, not '{term}'")
                if sign == "-" or base is not None:
                    raise AsmError("only one (added) base register per address "
                                   "(no [rbx + rcx]: add them first)")
                base = idx
            else:
                if any(w.lower() in REGS for w in re.findall(r"[A-Za-z_.$][\w.$]*", term)):
                    raise AsmError("no scaled index like [rbx + rcx*8] here: "
                                   "compute the address in a register first")
                rest.append(f"{sign}({term})")
        disp = eval_expr("".join(rest) or "0", symbols, pc, strict=strict, scope=scope)
        return Opnd(MEM, size, base or 0, abs=base is None, val=disp)

    if t.lower() in REGS:
        idx, rsize = REGS[t.lower()]
        if size and size != rsize:
            raise AsmError(f"'{t}' is {rsize} bytes, not {SIZE_NAMES[size]}")
        return Opnd(REG, rsize, idx)

    return Opnd(IMM, size, val=eval_expr(t, symbols, pc, strict=strict, scope=scope))


# --------------------------------------------------------------- validation

def _imm_ok(o, packed):
    v, bits = o.val, o.size * 8
    if packed and o.size >= 4:
        return -(1 << 15) <= v < (1 << 15)
    if o.size == 8:
        return -(1 << 31) <= v < (1 << 31)
    return -(1 << (bits - 1)) <= v < (1 << bits)


def _check_fields(name, ops):
    imm = next((o for o in ops if o.mode == IMM), None)
    mem = next((o for o in ops if o.mode == MEM), None)
    packed = bool(imm and mem)
    if imm and not _imm_ok(imm, packed):
        if packed:
            raise AsmError(f"immediate {imm.val:#x} too big next to a memory operand "
                           f"(16-bit limit) -- load it into a register first")
        raise AsmError(f"immediate {imm.val:#x} doesn't fit in {SIZE_NAMES[imm.size]}"
                       + (" (sign-extended imm32)" if imm.size == 8 else ""))
    if mem:
        lo, hi = ((0, 1 << 16) if mem.abs else (-(1 << 15), 1 << 15)) if packed \
            else ((0, 1 << 32) if mem.abs else (-(1 << 31), 1 << 31))
        if not lo <= mem.val < hi:
            raise AsmError(f"displacement {mem.val:#x} out of range"
                           + (" next to an immediate (16-bit)" if packed else ""))


def _unify(name, d, s):
    """Resolve operand sizes for a dst, src pair the way x86 assemblers do."""
    if d.mode == IMM:
        raise AsmError(f"{name}: destination can't be a plain number "
                       f"(memory needs brackets: {name} [addr], ...)")
    if d.mode == MEM and s.mode == MEM:
        raise AsmError(f"{name}: can't use memory on both sides; go through a register: "
                       f"mov rax, src  then  {name} dst, rax")
    known = [o.size for o in (d, s) if o.size and o.mode != IMM]
    if len(set(known)) > 1:
        raise AsmError(f"{name}: operand size mismatch "
                       f"({SIZE_NAMES[known[0]]} vs {SIZE_NAMES[known[1]]})")
    size = known[0] if known else s.size
    if not size:
        raise AsmError(f"{name}: how many bytes? e.g. {name} byte [addr], n  "
                       f"(byte=1 word=2 dword=4 qword=8)")
    d.size = s.size = size


def mnemonics():
    return [n for n in OPCODE if n != "movabs"] + list(ALIASES)


def assemble_instr(mnemonic, operand_text, symbols, pc=0, strict=True, scope=""):
    name = ALIASES.get(mnemonic.lower(), mnemonic.lower())
    if name not in OPCODE or name == "movabs":
        near = difflib.get_close_matches(mnemonic.lower(), mnemonics(), n=3, cutoff=0.6)
        raise AsmError(f"unknown instruction '{mnemonic}'"
                       + (f" (did you mean {', '.join(near)}?)" if near else ""))
    ops = [parse_operand(t, symbols, pc, strict, scope) for t in split_top(operand_text)]
    kind, n = KIND[name], len(ops)

    def want(count, usage):
        if n != count:
            raise AsmError(f"usage: {name} {usage}".rstrip())

    d = ops[0] if n > 0 else None
    s = ops[1] if n > 1 else None

    if kind == "none":
        want(0, "")
    elif kind in ("rm_rmi", "r_rmi", "rm_rm"):
        want(2, "dst, src")
        if kind == "r_rmi" and d.mode != REG:
            raise AsmError(f"{name}: destination must be a register")
        if kind == "rm_rm" and s.mode == IMM:
            raise AsmError(f"{name}: operands must be registers or memory")
        _unify(name, d, s)
        if name == "mov" and d.mode == REG and s.mode == IMM and d.size == 8 \
                and not -(1 << 31) <= s.val < (1 << 31):
            if not -(1 << 63) <= s.val < (1 << 64):
                raise AsmError("immediate doesn't fit in 64 bits")
            return encode("movabs", d, s)   # 16-byte form
    elif kind == "rm":
        want(1, "dst")
        if d.mode == IMM:
            raise AsmError(f"{name}: operand must be a register or memory")
        if not d.size:
            raise AsmError(f"{name}: how many bytes? e.g. {name} byte [addr]  "
                           f"(byte=1 word=2 dword=4 qword=8)")
    elif kind == "shift":
        if n == 1:
            ops.append(Opnd(IMM, 1, val=1))
            s, n = ops[1], 2
        want(2, "dst[, count]")
        if d.mode == IMM:
            raise AsmError(f"{name}: destination can't be an immediate")
        if not d.size:
            raise AsmError(f"{name}: how many bytes? e.g. {name} byte [addr], 1")
        if s.mode == MEM:
            raise AsmError(f"{name}: count must be an immediate or register")
        if s.mode == IMM:
            if not 0 <= s.val < 64:
                raise AsmError(f"{name}: shift count must be 0..63")
            s.size = 1
    elif kind == "ext":
        want(2, "reg, reg/mem")
        if d.mode != REG or s.mode == IMM:
            raise AsmError(f"{name}: needs a register destination and reg/mem source")
        if not s.size:
            raise AsmError(f"{name}: source size not specified (byte/word/dword)")
        if s.size >= d.size:
            raise AsmError(f"{name}: source must be smaller than destination")
    elif kind == "lea":
        want(2, "reg, [address]")
        if d.mode != REG or s.mode != MEM or d.size < 4:
            raise AsmError("lea: needs a 32/64-bit register and a [memory] operand")
        s.size = 8
    elif kind == "target":
        want(1, "label/address/reg")
        if d.mode == MEM or (d.mode == REG and d.size != 8):
            raise AsmError(f"{name}: target must be a label, address or 64-bit register")
        d.size = 8
    elif kind in ("push", "pop"):
        want(1, "operand")
        if kind == "pop" and d.mode == IMM:
            raise AsmError("pop: can't pop into an immediate")
        if d.size not in (0, 8) and d.mode != IMM:
            raise AsmError(f"{name}: only 64-bit operands (push rax, not push eax)")
        d.size = 8
    elif kind == "any":
        want(1, "value")
        if not d.size:
            d.size = 1 if name == "putc" else 8

    _check_fields(name, ops)
    return encode(name, d, s)


# ------------------------------------------------------------------- programs

@dataclass
class Program:
    chunks: list = field(default_factory=list)   # [(addr, bytes)]
    symbols: dict = field(default_factory=dict)  # name -> value
    labels: dict = field(default_factory=dict)   # addr -> first label there
    all_labels: dict = field(default_factory=dict)  # addr -> [every label there]
    entry: int = 0
    start: int = 0
    end: int = 0
    stack_size: int | None = None   # from .stack
    memory: int | None = None       # from .memory
    regions: list = field(default_factory=list)  # [(start, end, "code" | "data")]
    line_of: dict = field(default_factory=dict)  # instruction addr -> source line
    addr_of: dict = field(default_factory=dict)  # source line -> first addr it emitted
    lines: list = field(default_factory=list)    # the source, for the source view


def strip_comment(line):
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote and line[i - 1] != "\\":
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch == ";":
            return line[:i]
    return line


LABEL = re.compile(r"\s*([A-Za-z_.][\w.]*):(?!\S)")


def split_label(line):
    """Return (label or None, rest)."""
    m = LABEL.match(line)
    return (m.group(1), line[m.end():]) if m else (None, line)


def _data(mnemonic, args, symbols, pc, strict, scope):
    width = DATA_WIDTH[mnemonic]
    out = bytearray()
    for item in split_top(args):
        if len(item) >= 2 and item[0] == item[-1] and item[0] in "'\"" \
                and not (item[0] == "'" and len(unescape(item[1:-1])) == 1):
            for ch in unescape(item[1:-1]).encode():
                out += ch.to_bytes(width, "little")
        else:
            v = eval_expr(item, symbols, pc + len(out), strict=strict, scope=scope)
            out += (v & ((1 << (8 * width)) - 1)).to_bytes(width, "little")
    return bytes(out)


def _statement(mn, args, symbols, pc, strict, scope):
    """Assemble one statement (no label). Returns (bytes, kind) or None for
    directives that emit nothing."""
    if mn in DATA_WIDTH:
        return _data(mn, args, symbols, pc, strict, scope), "data"
    if mn in RES_WIDTH:
        n = eval_expr(args, symbols, pc, strict=strict, scope=scope)
        if n < 0:
            raise AsmError(f"{mn}: negative count")
        return bytes(RES_WIDTH[mn] * n), "data"
    if mn == "align":
        n = eval_expr(args, symbols, pc, strict=strict, scope=scope)
        return (bytes(-pc % n) if n > 0 else b""), "data"
    return assemble_instr(mn, args, symbols, pc, strict, scope), "code"


def assemble(source, origin=0):
    symbols = {}
    lines = source.splitlines()
    for strict in (False, True):
        prog = Program(symbols=symbols, lines=lines)
        pc, first, scope, seen = origin, None, "", set()
        for lineno, raw in enumerate(lines, 1):
            try:
                line = strip_comment(raw)
                label, line = split_label(line)
                while label:
                    if not label.startswith("."):
                        scope = label
                    full = scope + label if label.startswith(".") else label
                    if full in seen:
                        raise AsmError(f"label '{full}' defined twice")
                    seen.add(full)
                    symbols[full] = pc
                    prog.labels.setdefault(pc, full)
                    prog.all_labels.setdefault(pc, []).append(full)
                    label, line = split_label(line)
                line = line.strip()
                if not line:
                    continue
                m = re.match(r"([A-Za-z_.][\w.]*)\s+equ\s+(.+)$", line, re.I)
                if m:
                    symbols[m.group(1)] = eval_expr(m.group(2), symbols, pc, strict=strict,
                                                    scope=scope)
                    continue
                mn, _, args = line.partition(" ")
                mn = mn.lower()
                if mn == "org":
                    pc = eval_expr(args, symbols, pc, strict=strict, scope=scope)
                    continue
                if mn in (".stack", ".memory"):
                    v = eval_expr(args, symbols, pc, strict=strict, scope=scope)
                    if mn == ".stack":
                        prog.stack_size = v
                    else:
                        prog.memory = v
                    continue
                count = 1
                if mn == "times":
                    words = args.split()
                    at = next((i for i, w in enumerate(words) if w.lower() in DATA_WIDTH
                               or w.lower() in RES_WIDTH or w.lower() in OPCODE
                               or w.lower() in ALIASES), None)
                    if not at:
                        raise AsmError("usage: times <count> <instruction or data>")
                    count = eval_expr(" ".join(words[:at]), symbols, pc, strict=strict,
                                      scope=scope)
                    if not 0 <= count <= 0x10000:
                        raise AsmError(f"times: count {count} out of range")
                    mn, args = words[at].lower(), " ".join(words[at + 1:])
                for _ in range(count):
                    data, kind = _statement(mn, args, symbols, pc, strict, scope)
                    if not data:
                        continue
                    prog.chunks.append((pc, data))
                    prog.addr_of.setdefault(lineno, pc)
                    if kind == "code":
                        prog.line_of[pc] = lineno
                        if first is None:
                            first = pc
                    if prog.regions and prog.regions[-1][2] == kind and prog.regions[-1][1] == pc:
                        prog.regions[-1] = (prog.regions[-1][0], pc + len(data), kind)
                    else:
                        prog.regions.append((pc, pc + len(data), kind))
                    pc += len(data)
            except AsmError as e:
                raise AsmError(f"line {lineno}: {e}", lineno, raw) from None
            except (ValueError, OverflowError) as e:
                raise AsmError(f"line {lineno}: {e}", lineno, raw) from None
    for name in ("_start", "start", "main"):
        if name in symbols:
            prog.entry = symbols[name]
            break
    else:
        prog.entry = first if first is not None else origin
    addrs = [a for a, _ in prog.chunks]
    prog.start = min(addrs, default=origin)
    prog.end = max((a + len(d) for a, d in prog.chunks), default=origin)
    return prog
