"""The instruction set: registers, opcodes, the 8-byte encoding, and disassembly.

Every instruction is exactly one 64-bit word, so each 8-byte group in the hex
view is one instruction. The single exception is `mov r64, imm64` (x86 calls
it movabs), which takes a second word for the 64-bit immediate.

    byte 0     opcode
    byte 1     dst operand   [mode:2][size:2][reg:4]
    byte 2     src operand   [mode:2][size:2][reg:4]
    byte 3     flags: bit0 dst is [absolute]   bit1 src is [absolute]
                      bit2 "packed": bytes 4-5 = imm16, bytes 6-7 = disp16
    bytes 4-7  imm32 or disp32, little-endian

    mode: 0 none, 1 register, 2 immediate, 3 memory [base + disp]
    size: 0..3 -> 1, 2, 4, 8 bytes

Jump and call targets are absolute addresses (x86 uses relative ones).
"""

from dataclasses import dataclass

MASK64 = (1 << 64) - 1
SIZES = (1, 2, 4, 8)
SIZE_CODE = {s: i for i, s in enumerate(SIZES)}
SIZE_NAMES = {1: "byte", 2: "word", 4: "dword", 8: "qword"}

# Register numbering follows real x86-64 encoding order.
R64 = "rax rcx rdx rbx rsp rbp rsi rdi".split() + [f"r{i}" for i in range(8, 16)]
R32 = "eax ecx edx ebx esp ebp esi edi".split() + [f"r{i}d" for i in range(8, 16)]
R16 = "ax cx dx bx sp bp si di".split() + [f"r{i}w" for i in range(8, 16)]
R8 = "al cl dl bl spl bpl sil dil".split() + [f"r{i}b" for i in range(8, 16)]
REG_NAMES = {8: R64, 4: R32, 2: R16, 1: R8}
REGS = {name: (i, size) for size, names in REG_NAMES.items() for i, name in enumerate(names)}
RSP, RBP = 4, 5

NONE, REG, IMM, MEM = 0, 1, 2, 3
FLAGS = ("ZF", "SF", "CF", "OF")

# (opcode, mnemonic, operand kind) -- the kind drives assembler validation.
OPCODES = [
    (0x00, "hlt", "none"), (0x01, "nop", "none"),
    (0x10, "mov", "rm_rmi"), (0x11, "movabs", "movabs"),
    (0x12, "movzx", "ext"), (0x13, "movsx", "ext"),
    (0x14, "lea", "lea"), (0x15, "xchg", "rm_rm"),
    (0x20, "add", "rm_rmi"), (0x21, "sub", "rm_rmi"), (0x22, "and", "rm_rmi"),
    (0x23, "or", "rm_rmi"), (0x24, "xor", "rm_rmi"), (0x25, "cmp", "rm_rmi"),
    (0x26, "test", "rm_rmi"), (0x27, "imul", "r_rmi"),
    (0x30, "inc", "rm"), (0x31, "dec", "rm"), (0x32, "neg", "rm"), (0x33, "not", "rm"),
    (0x34, "mul", "rm"), (0x35, "div", "rm"), (0x36, "idiv", "rm"),
    (0x38, "shl", "shift"), (0x39, "shr", "shift"), (0x3A, "sar", "shift"),
    (0x3B, "rol", "shift"), (0x3C, "ror", "shift"),
    (0x40, "jmp", "target"), (0x41, "je", "target"), (0x42, "jne", "target"),
    (0x43, "jl", "target"), (0x44, "jle", "target"), (0x45, "jg", "target"),
    (0x46, "jge", "target"), (0x47, "jb", "target"), (0x48, "jbe", "target"),
    (0x49, "ja", "target"), (0x4A, "jae", "target"), (0x4B, "js", "target"),
    (0x4C, "jns", "target"),
    (0x50, "call", "target"), (0x51, "ret", "none"),
    (0x52, "push", "push"), (0x53, "pop", "pop"),
    (0x60, "out", "any"), (0x61, "putc", "any"),
    (0x70, "syscall", "none"),
]
OPCODE = {name: code for code, name, _ in OPCODES}
MNEMONIC = {code: name for code, name, _ in OPCODES}
KIND = {name: kind for _, name, kind in OPCODES}
ALIASES = {
    "jz": "je", "jnz": "jne", "jc": "jb", "jnae": "jb", "jnc": "jae", "jnb": "jae",
    "jna": "jbe", "jnbe": "ja", "jnge": "jl", "jnl": "jge", "jng": "jle",
    "jnle": "jg", "sal": "shl",
}


@dataclass
class Opnd:
    mode: int
    size: int = 0      # 0 = not yet known (assembler fills it in)
    reg: int = 0       # register number, or base register for MEM
    abs: bool = False  # MEM with no base register: [disp]
    val: int = 0       # immediate value, or displacement for MEM


@dataclass
class Instr:
    op: str
    dst: Opnd | None
    src: Opnd | None
    length: int = 8


def _signed(v, bits):
    return v - (1 << bits) if v >> (bits - 1) else v


def _desc(o):
    if o is None:
        return 0
    return (o.mode << 6) | (SIZE_CODE[o.size or 8] << 4) | (o.reg & 15)


def encode(name, d=None, s=None):
    code = OPCODE[name]
    if name == "movabs":
        return bytes([code, _desc(d), 0, 0, 0, 0, 0, 0]) + (s.val & MASK64).to_bytes(8, "little")
    flags = (d is not None and d.abs) | ((s is not None and s.abs) << 1)
    ops = [o for o in (d, s) if o is not None]
    imm = next((o for o in ops if o.mode == IMM), None)
    mem = next((o for o in ops if o.mode == MEM), None)
    if imm and mem:
        flags |= 4
        tail = (imm.val & 0xFFFF).to_bytes(2, "little") + (mem.val & 0xFFFF).to_bytes(2, "little")
    else:
        v = imm.val if imm else (mem.val if mem else 0)
        tail = (v & 0xFFFFFFFF).to_bytes(4, "little")
    return bytes([code, _desc(d), _desc(s), flags]) + tail


def _well_formed(ins):
    """Do the operands make sense for this opcode? (Data bytes often don't.)"""
    d, s = ins.dst, ins.src
    m = lambda o: None if o is None else o.mode  # noqa: E731
    dm, sm = m(d), m(s)
    rm = (REG, MEM)
    kind = KIND[ins.op]
    if kind == "none":
        return dm is None and sm is None
    if kind == "movabs":
        return dm == REG and d.size == 8
    if kind in ("rm_rmi", "r_rmi", "rm_rm"):
        ok = dm in rm and sm in (REG, IMM, MEM) and not (dm == sm == MEM)
        if kind == "r_rmi":
            ok = ok and dm == REG
        if kind == "rm_rm":
            ok = ok and sm != IMM
        return ok and (sm == IMM or d.size == s.size)
    if kind == "rm":
        return dm in rm and sm is None
    if kind == "shift":
        return dm in rm and sm in (IMM, REG)
    if kind == "ext":
        return dm == REG and sm in rm and s.size < d.size
    if kind == "lea":
        return dm == REG and sm == MEM
    if kind == "target":
        return dm in (IMM, REG) and sm is None
    if kind == "push":
        return dm is not None and sm is None
    if kind == "pop":
        return dm in rm and sm is None
    if kind == "any":
        return dm is not None and sm is None
    return False


def decode(mem, addr):
    """Decode the instruction at addr, or return None if it isn't valid."""
    ins = _decode(mem, addr)
    return ins if ins is not None and _well_formed(ins) else None


def _decode(mem, addr):
    if addr < 0 or addr + 8 > len(mem):
        return None
    b = mem[addr:addr + 8]
    name = MNEMONIC.get(b[0])
    if name is None:
        return None

    def desc(byte, is_abs):
        mode = byte >> 6
        if mode == NONE:
            return None
        return Opnd(mode, SIZES[(byte >> 4) & 3], byte & 15, bool(is_abs))

    if name == "movabs":
        if addr + 16 > len(mem):
            return None
        d = desc(b[1], 0)
        imm = int.from_bytes(mem[addr + 8:addr + 16], "little")
        return Instr("movabs", d, Opnd(IMM, 8, val=imm), 16)

    flags = b[3]
    d, s = desc(b[1], flags & 1), desc(b[2], flags & 2)
    lo16 = int.from_bytes(b[4:6], "little")
    hi16 = int.from_bytes(b[6:8], "little")
    w32 = int.from_bytes(b[4:8], "little")
    for o in (d, s):
        if o is None:
            continue
        if flags & 4:  # packed: imm16 + disp16
            if o.mode == IMM:
                o.val = _signed(lo16, 16)
            elif o.mode == MEM:
                o.val = hi16 if o.abs else _signed(hi16, 16)
        elif o.mode == IMM:
            o.val = _signed(w32, 32)
        elif o.mode == MEM:
            o.val = w32 if o.abs else _signed(w32, 32)
    return Instr(name, d, s, 8)


MODE_NAMES = {NONE: "none", REG: "register", IMM: "immediate", MEM: "memory"}


def _field_bits(byte):
    return f"{byte >> 6:02b} {(byte >> 4) & 3:02b} {byte & 15:04b}"


def encoding_fields(mem, addr):
    """Byte-by-byte breakdown of the 8 (or 16) bytes at addr, for the inspector:
    [(hex bytes, binary or '', meaning)]. Works on any bytes, valid or not."""
    if addr < 0 or addr + 8 > len(mem):
        return []
    b = bytes(mem[addr:addr + 8])
    name = MNEMONIC.get(b[0])
    out = [(f"{b[0]:02X}", f"{b[0]:08b}", f"opcode: {name or 'not an opcode'}")]
    if name == "movabs":
        out.append((f"{b[1]:02X}", _field_bits(b[1]), "dst: " + _describe_desc(b[1], False)))
        if addr + 16 <= len(mem):
            imm = int.from_bytes(mem[addr + 8:addr + 16], "little")
            out.append((mem[addr + 8:addr + 16].hex(" ").upper(), "",
                        f"second word: imm64 = {imm:#x} (little-endian)"))
        return out
    flags = b[3]
    out.append((f"{b[1]:02X}", _field_bits(b[1]), "dst: " + _describe_desc(b[1], flags & 1)))
    out.append((f"{b[2]:02X}", _field_bits(b[2]), "src: " + _describe_desc(b[2], flags & 2)))
    bits = [n for bit, n in ((1, "dst [abs]"), (2, "src [abs]"), (4, "packed")) if flags & bit]
    out.append((f"{flags:02X}", f"{flags:08b}", "flags: " + (", ".join(bits) or "none")))
    if flags & 4:
        imm = _signed(int.from_bytes(b[4:6], "little"), 16)
        raw = int.from_bytes(b[6:8], "little")
        mem_abs = (b[1] >> 6 == MEM and flags & 1) or (b[2] >> 6 == MEM and flags & 2)
        disp = f"{raw:#x}" if mem_abs else f"{_signed(raw, 16)}"
        out.append((b[4:6].hex(" ").upper(), "", f"imm16 = {imm} (little-endian)"))
        out.append((b[6:8].hex(" ").upper(), "", f"disp16 = {disp} (little-endian)"))
    else:
        v = int.from_bytes(b[4:8], "little")
        out.append((b[4:8].hex(" ").upper(), "",
                    f"imm32/disp32 = {v:#x}" + (f" ({_signed(v, 32)})" if v >> 31 else "")
                    + " (little-endian)"))
    return out


def _describe_desc(byte, is_abs):
    mode, size, reg = byte >> 6, SIZES[(byte >> 4) & 3], byte & 15
    if mode == NONE:
        return "none (mode 00)"
    head = f"mode {mode:02b}={MODE_NAMES[mode]}, size {(byte >> 4) & 3:02b}={SIZE_NAMES[size]}"
    if mode == REG:
        return f"{head}, reg {reg}={REG_NAMES[size][reg]}"
    if mode == MEM:
        return f"{head}, " + ("absolute address" if is_abs else f"base reg {reg}={R64[reg]}")
    return head


def _hex(v):
    return str(v) if -10 < v < 10 else (f"-{-v:#x}" if v < 0 else f"{v:#x}")


def fmt_operand(o, syms=None, show_size=False, target=False):
    syms = syms or {}
    if o.mode == REG:
        return REG_NAMES[o.size][o.reg]
    if o.mode == IMM:
        if target and o.val in syms:
            return syms[o.val]
        return _hex(o.val)
    # memory
    if o.abs:
        inner = syms.get(o.val) or _hex(o.val)
    else:
        inner = R64[o.reg]
        if o.val:
            inner += f"-{-o.val:#x}" if o.val < 0 else f"+{o.val:#x}"
    prefix = SIZE_NAMES[o.size] + " " if show_size else ""
    return f"{prefix}[{inner}]"


def disasm(ins, syms=None):
    if ins.op == "movabs":
        return f"mov {fmt_operand(ins.dst)}, {ins.src.val:#x}"
    ops = [o for o in (ins.dst, ins.src) if o is not None]
    target = KIND[ins.op] == "target"
    parts = []
    for o in ops:
        others = [x for x in ops if x is not o]
        ambiguous = not any(x.mode == REG for x in others) or ins.op in ("movzx", "movsx")
        show = o.mode == MEM and ambiguous and ins.op != "lea"
        if o.mode == IMM and len(ops) == 1 and ins.op == "push" and o.size != 8:
            show = True
        if o.mode == IMM and ins.op in ("and", "or", "xor", "test") and o.val < 0:
            parts.append(f"{o.val & ((1 << (8 * o.size)) - 1):#x}")   # masks read better in hex
            continue
        parts.append(fmt_operand(o, syms, show_size=show, target=target))
    return ins.op + (" " + ", ".join(parts) if parts else "")
