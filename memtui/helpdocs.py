"""Help pages: `help`, `help <instruction>`, `help <command>`, `help <topic>`.

Markup used by the renderer:
    # Heading
      indented line      -> example/code (not wrapped); "; ..." part is a comment
    `inline code`        -> highlighted
    everything else      -> wrapped prose
"""

import difflib

# ------------------------------------------------------------------ instructions
# name: (summary, forms, description, flags, examples, see-also)

INSTR = {
    "mov": ("copy a value",
            ["mov reg, reg|[mem]|imm", "mov [mem], reg", "mov size [mem], imm"],
            "Copies src into dst: `mov dst, src` reads as dst = src. Both sides must be the "
            "same size. Memory-to-memory isn't allowed: go through a register. Writing "
            "a 32-bit register (eax) zeroes the upper half of the 64-bit one; 8/16-bit "
            "writes (al, ax) leave the rest alone. A 64-bit constant that doesn't fit "
            "in 32 bits gets a 16-byte encoding (x86 calls it movabs).",
            "not affected",
            [("mov rax, 42", "rax = 42"),
             ("mov rbx, rax", "copy a register"),
             ("mov rcx, [0x400]", "load 8 bytes from memory"),
             ("mov [0x400], rax", "store 8 bytes"),
             ("mov byte [0x400], 7", "store 1 byte: the size word is required"),
             ("mov al, 0xff", "only the lowest byte of rax changes")],
            ["movzx", "movsx", "lea", "xchg", "memory", "registers"]),
    "movzx": ("load a smaller value, zero-extended",
              ["movzx reg, reg|size [mem]"],
              "Copies a smaller value into a bigger register, filling the new upper "
              "bits with zeros: the value is treated as unsigned. The typical way to read one "
              "byte into a full register.",
              "not affected",
              [("movzx eax, byte [rsi]", "read a byte, rax = 0..255"),
               ("movzx rax, word [0x400]", "read 2 bytes")],
              ["movsx", "mov"]),
    "movsx": ("load a smaller value, sign-extended",
              ["movsx reg, reg|size [mem]"],
              "Like movzx, but copies the top (sign) bit into the new upper bits, so "
              "negative numbers stay negative: byte 0xF0 (-16) becomes "
              "0xFFFFFFFFFFFFFFF0 (-16).",
              "not affected",
              [("mov byte [0x400], -16", ""),
               ("movsx rax, byte [0x400]", "rax = -16"),
               ("movzx rbx, byte [0x400]", "compare: rbx = 240")],
              ["movzx"]),
    "lea": ("compute an address (no memory access)",
            ["lea reg, [base + disp]"],
            "Load Effective Address: works out the address inside the brackets and "
            "puts the number in dst, without reading memory. Handy for pointers to "
            "labels and for adding without touching the flags.",
            "not affected",
            [("lea rsi, [msg]", "rsi = address of label msg"),
             ("lea rax, [rbx + 8]", "rax = rbx + 8")],
            ["mov", "memory"]),
    "xchg": ("swap two values",
             ["xchg reg, reg|[mem]"],
             "Swaps dst and src.",
             "not affected",
             [("xchg rax, rbx", "swap registers"),
              ("xchg r12, r13", "life.asm swaps its two grids this way")],
             ["mov"]),
    "add": ("add",
            ["add reg|[mem], reg|[mem]|imm"],
            "dst = dst + src.",
            "ZF SF CF OF (CF: unsigned carry out; OF: signed overflow)",
            [("add rax, 5", ""), ("add al, 1", "with al = 255: al = 0, ZF and CF set"),
             ("add qword [0x400], 1", "add to memory directly")],
            ["sub", "inc", "flags"]),
    "sub": ("subtract",
            ["sub reg|[mem], reg|[mem]|imm"],
            "dst = dst - src.",
            "ZF SF CF OF (CF set if src > dst, counting them as unsigned: a borrow)",
            [("sub rax, 1", ""), ("sub rsp, 16", "reserve 16 bytes of stack")],
            ["add", "cmp", "dec", "flags"]),
    "cmp": ("compare (subtract, discard the result)",
            ["cmp reg|[mem], reg|[mem]|imm"],
            "Works out dst - src, sets the flags, and throws the result away. "
            "Almost always followed by a conditional jump.",
            "ZF SF CF OF, exactly like sub",
            [("cmp rcx, 10", ""), ("jb loop", "jump if rcx < 10 (unsigned)"),
             ("cmp al, 'a'", "compare with a character")],
            ["jcc", "test", "flags"]),
    "and": ("bitwise AND",
            ["and reg|[mem], reg|[mem]|imm"],
            "Keeps only the bits set in both. Often used to mask: and eax, 15 keeps "
            "the low 4 bits.",
            "ZF SF set from the result; CF = OF = 0",
            [("and eax, 0xFF", "keep the low byte"), ("and al, 0b1101.1111", "clear bit 5")],
            ["or", "xor", "test"]),
    "or": ("bitwise OR",
           ["or reg|[mem], reg|[mem]|imm"],
           "Sets every bit that's set in either.",
           "ZF SF set from the result; CF = OF = 0",
           [("or al, 0x20", "set bit 5 (ASCII: uppercase -> lowercase)")],
           ["and", "xor"]),
    "xor": ("bitwise exclusive OR",
            ["xor reg|[mem], reg|[mem]|imm"],
            "Flips every bit that's set in src. xor of a register with itself is "
            "the standard way to zero it.",
            "ZF SF set from the result; CF = OF = 0",
            [("xor eax, eax", "rax = 0 (and ZF = 1)"), ("xor al, 0xFF", "flip all 8 bits")],
            ["and", "or", "not"]),
    "test": ("AND, discard the result",
             ["test reg|[mem], reg|imm"],
             "Like and, but only sets the flags. test rax, rax is the usual "
             "'is it zero / negative?' check.",
             "ZF SF set from the result; CF = OF = 0",
             [("test rax, rax", ""), ("jz empty", "jump if rax == 0"),
              ("test al, 1", ""), ("jnz odd", "jump if the low bit is set")],
             ["cmp", "and", "jcc"]),
    "imul": ("signed multiply",
             ["imul reg, reg|[mem]|imm"],
             "dst = dst * src (signed), keeping the low bits.",
             "CF = OF = 1 if the true result didn't fit; ZF SF from the result",
             [("imul rax, rbx", ""), ("imul eax, 10", "")],
             ["mul", "div"]),
    "mul": ("unsigned multiply into rdx:rax",
            ["mul reg|size [mem]"],
            "One operand, x86-style: rdx:rax = rax * src (the 128-bit product: high "
            "half in rdx). Byte form: ax = al * src.",
            "CF = OF = 1 if the high half is non-zero",
            [("mov rax, 6", ""), ("mov rcx, 7", ""), ("mul rcx", "rax = 42, rdx = 0")],
            ["imul", "div"]),
    "div": ("unsigned divide",
            ["div reg|size [mem]"],
            "rax = rdx:rax / src, rdx = remainder (128-bit dividend). Byte form: al = "
            "ax / src, ah = remainder. ZERO rdx FIRST (xor edx, edx), or you're "
            "dividing a huge number. Dividing by zero or a quotient that doesn't fit "
            "is a fault.",
            "undefined on x86 (left unchanged here)",
            [("mov rax, 100", ""), ("xor edx, edx", "high half = 0"), ("mov rcx, 7", ""),
             ("div rcx", "rax = 14, rdx = 2")],
            ["idiv", "mul"]),
    "idiv": ("signed divide",
             ["idiv reg|size [mem]"],
             "Like div, but signed, rounding toward zero. rdx must hold the sign "
             "extension of rax (all 0s or all 1s); without x86's cqo instruction, "
             "do it with mov rdx, rax then sar rdx, 63.",
             "undefined on x86 (left unchanged here)",
             [("mov rax, -7", ""), ("mov rdx, rax", ""), ("sar rdx, 63", "rdx = -1"),
              ("mov rcx, 2", ""), ("idiv rcx", "rax = -3, rdx = -1")],
             ["div"]),
    "inc": ("add 1",
            ["inc reg|size [mem]"],
            "dst = dst + 1.",
            "ZF SF OF; CF is NOT changed",
            [("inc rcx", ""), ("inc byte [0x400]", "")],
            ["dec", "add"]),
    "dec": ("subtract 1",
            ["dec reg|size [mem]"],
            "dst = dst - 1. Paired with jnz it makes a countdown loop.",
            "ZF SF OF; CF is NOT changed",
            [("dec rcx", ""), ("jnz loop", "repeat until rcx hits 0")],
            ["inc", "sub"]),
    "neg": ("negate",
            ["neg reg|size [mem]"],
            "dst = 0 - dst (two's complement).",
            "ZF SF OF; CF = 1 unless the value was 0",
            [("mov rax, 5", ""), ("neg rax", "rax = -5 = 0xFFFFFFFFFFFFFFFB")],
            ["not"]),
    "not": ("flip every bit",
            ["not reg|size [mem]"],
            "dst = ~dst.",
            "not affected",
            [("not al", "")],
            ["neg", "xor"]),
    "shl": ("shift left",
            ["shl reg|size [mem], imm|reg", "shl reg (by 1)"],
            "Moves bits toward the top, filling with zeros: shifting left by n "
            "multiplies by 2^n. The last bit shifted out lands in CF. Alias: sal.",
            "ZF SF CF",
            [("shl rax, 3", "rax * 8"), ("shl al", "by 1")],
            ["shr", "sar", "rol"]),
    "shr": ("shift right (unsigned)",
            ["shr reg|size [mem], imm|reg"],
            "Moves bits toward the bottom, filling with zeros: unsigned divide by 2^n.",
            "ZF SF CF (CF = last bit shifted out)",
            [("shr rax, 4", "drop the low hex digit")],
            ["sar", "shl"]),
    "sar": ("shift right (signed)",
            ["sar reg|size [mem], imm|reg"],
            "Like shr, but fills with copies of the sign bit, so negative numbers "
            "stay negative: signed divide by 2^n (rounding down).",
            "ZF SF CF",
            [("sar rdx, 63", "rdx = 0 or -1: the sign of rdx")],
            ["shr", "idiv"]),
    "rol": ("rotate left",
            ["rol reg|size [mem], imm|reg"],
            "Shift left, but bits falling off the top come back in at the bottom.",
            "CF only (the bit that wrapped around)",
            [("rol dword [0x400], 8", "rotate 4 bytes by one byte")],
            ["ror", "shl"]),
    "ror": ("rotate right",
            ["ror reg|size [mem], imm|reg"],
            "Shift right, with bits from the bottom coming back in at the top.",
            "CF only",
            [("ror al, 4", "swap the two hex digits of al")],
            ["rol"]),
    "jmp": ("jump",
            ["jmp label|addr|reg"],
            "Continue execution at the target: rip = target. Typed at the console, "
            "it just moves rip.",
            "not affected",
            [("jmp loop", ""), ("jmp 0", "go back to the start")],
            ["jcc", "call"]),
    "jcc": ("conditional jumps",
            ["jXX label|addr|reg"],
            "Jump only if the flags say so (otherwise fall through to the next "
            "instruction). Use after cmp a, b or test:\n"
            "  je / jz      ; a == b         ZF=1\n"
            "  jne / jnz    ; a != b         ZF=0\n"
            "  jb / jc      ; a < b   unsigned   CF=1\n"
            "  jae / jnc    ; a >= b  unsigned   CF=0\n"
            "  jbe          ; a <= b  unsigned   CF=1 or ZF=1\n"
            "  ja           ; a > b   unsigned   CF=0 and ZF=0\n"
            "  jl           ; a < b   signed     SF!=OF\n"
            "  jge          ; a >= b  signed     SF=OF\n"
            "  jle          ; a <= b  signed     ZF=1 or SF!=OF\n"
            "  jg           ; a > b   signed     ZF=0 and SF=OF\n"
            "  js / jns     ; result negative / not\n"
            "b/a (below/above) are the unsigned ones; l/g (less/greater) the signed.",
            "not affected (they read them)",
            [("cmp rcx, 17", ""), ("jb top", "loop while rcx < 17")],
            ["cmp", "test", "flags"]),
    "call": ("call a subroutine",
             ["call label|addr|reg"],
             "Pushes the address of the next instruction (the return address), "
             "then jumps. The subroutine ends with ret.",
             "not affected",
             [("call fact", "")],
             ["ret", "push", "stack"]),
    "ret": ("return from a subroutine",
            ["ret"],
            "Pops the return address that call pushed into rip.",
            "not affected",
            [("ret", "")],
            ["call", "stack"]),
    "push": ("push onto the stack",
             ["push reg64|imm|[mem]"],
             "rsp = rsp - 8, then store the 8-byte value at [rsp]. Pushing below the "
             "stack limit faults (stack overflow).",
             "not affected",
             [("push rbx", "save rbx"), ("push 0x1234", "")],
             ["pop", "stack"]),
    "pop": ("pop from the stack",
            ["pop reg64|[mem]"],
            "Load the 8 bytes at [rsp] into dst, then rsp = rsp + 8. The bytes stay "
            "in memory; they're just considered free now.",
            "not affected",
            [("pop rbx", "restore rbx")],
            ["push", "stack"]),
    "hlt": ("halt the CPU",
            ["hlt"],
            "Stops execution. Opcode 0x00, so running into zeroed memory halts too. "
            "reset or a jmp continues.",
            "not affected",
            [("hlt", "")],
            ["syscall"]),
    "nop": ("do nothing",
            ["nop"], "Takes a step and does nothing.", "not affected", [("nop", "")], []),
    "out": ("debug-print a number",
            ["out reg|imm|size [mem]"],
            "Not a real x86 instruction: prints the value in hex and decimal to the "
            "I/O pane. Quick debugging without building strings.",
            "not affected",
            [("out rax", "out ← 0x2a  (42)")],
            ["putc", "syscall"]),
    "putc": ("print one character",
             ["putc reg|imm|[mem]"],
             "Not real x86: writes one byte to stdout (memory operands default to "
             "byte). Output appears when a newline arrives.",
             "not affected",
             [("putc 'A'", ""), ("putc 10", "newline")],
             ["out", "syscall"]),
    "syscall": ("ask the 'OS' for something",
                ["syscall"],
                "Linux x86-64 convention: number in rax, arguments in rdi, rsi, rdx, "
                "result back in rax (negative = error). Like the real instruction it "
                "overwrites rcx and r11. See `help syscalls` for the table.",
                "not affected (r11 receives a copy of them)",
                [("mov eax, 1", "write"), ("mov edi, 1", "to stdout"),
                 ("lea rsi, [msg]", "from here"), ("mov edx, 5", "5 bytes"),
                 ("syscall", "")],
                ["syscalls", "screen"]),
}
for _j in "je jne jl jle jg jge jb jbe ja jae js jns".split():
    INSTR[_j] = INSTR["jcc"]

INSTR_ALIAS = {"jz": "je", "jnz": "jne", "jc": "jb", "jnae": "jb", "jnc": "jae",
               "jnb": "jae", "jna": "jbe", "jnbe": "ja", "jnge": "jl", "jnl": "jge",
               "jng": "jle", "jnle": "jg", "sal": "shl", "movabs": "mov"}

# --------------------------------------------------------------------- commands
# name: (usage, description, examples, aliases)

COMMANDS = {
    "step": ("step [n]", "Run the next n instructions (default 1), logging what each one "
             "changed. Enter on an empty prompt and F8 also step. The explain panel shows "
             "what the last one did, bit by bit.",
             [("step", ""), ("step 10", "")], ["s"]),
    "next": ("next", "Step over: like step, but a call runs all the way through its "
             "function and stops at the instruction after it. F10 does the same.",
             [("next", "on a `call` line")], ["n"]),
    "finish": ("finish", "Run until the current function returns (a ret that leaves the "
               "stack above where it is now), then stop and show rax.",
               [("finish", "inside fact in fact.asm")], ["fin"]),
    "until": ("until addr", "Run until rip reaches addr: a one-shot breakpoint. In nav mode "
              "`r` runs to the cursor; in the source cursor, `r` runs to that line.",
              [("until done", ""), ("until 0x40", "")], ["u"]),
    "run": ("run [ms]", "Run until hlt, exit, a breakpoint, a watch, or a fault. The number "
            "is the delay per step in milliseconds (it's remembered); 0 = full speed. While "
            "running, + and - change the speed, and any other key pauses. F5 toggles.",
            [("run", "at the current speed"), ("run 0", "full speed"), ("run 200", "slow")],
            ["r", "c", "continue"]),
    "pause": ("pause", "Stop a run (any key does too).", [], []),
    "back": ("back [n]", "Undo the last n changes: steps, typed instructions, fills, "
             "everything. Memory, registers and flags rewind exactly (up to 20000 "
             "changes). F7 steps back one.", [("back", ""), ("back 50", "")], ["undo"]),
    "reset": ("reset", "Reload the current program from disk (so edits to the .asm file "
              "show up) and restart it. Keeps breakpoints and stdin.", [], []),
    "wipe": ("wipe", "Start over completely, as if you'd just launched memtui. Settings "
             "and ↑/↓ command history survive.", [], ["unload"]),
    "load": ("load [name | file.asm]", "Assemble a file and load it. Bundled examples load "
             "by name. With no name, opens the program picker (Ctrl-O). Memory is sized to "
             "fit the program unless you pinned a size.",
             [("load fact", "a bundled example"), ("load my.asm", ""), ("load", "pick one")],
             []),
    "open": ("open [filter]", "The program picker: every bundled example, the .asm files "
             "here, and recent ones, each with a description and stats. ↑↓ choose, ⏎ loads, "
             "e edits, / filters. Ctrl-O opens it from anywhere.",
             [("open", ""), ("open stack", "programs about the stack")], []),
    "edit": ("edit [file]", "Open a program in your editor ($VISUAL, $EDITOR, else nano or "
             "vim), then reload it when you quit the editor. With no name, edits the loaded "
             "program. Bundled examples are copied here first, so the originals stay "
             "intact.", [("edit", ""), ("edit fib", "copies fib.asm here")], []),
    "new": ("new file.asm", "Create a program from a template and open it in your editor.",
            [("new hello2.asm", "")], []),
    "size": ("size [N | auto]", "Show the memory size, pin it to N bytes (0x100..0x10000), "
             "or go back to fitting each program. Reloads the current program.",
             [("size", ""), ("size 0x100", "tiny: watch fact.asm overflow its stack"),
              ("size auto", "")], []),
    "break": ("break [addr [if condition]] | clear", "Toggle a breakpoint: runs stop before "
              "executing it. With `if`, only when the condition is true (an expression over "
              "registers, flags, labels and [memory]). No argument lists them. F9 toggles "
              "one at rip, or at the cursor in nav/source mode.",
              [("break loop", ""), ("break loop if rcx == 3", "conditional"),
               ("break 0x40 if ZF", ""), ("break clear", "remove all")], ["bp"]),
    "watch": ("watch [addr[, len] | register | clear]", "A data watchpoint: any step that "
              "changes the watched bytes (default 8) or register is reported, and a run "
              "stops there. Watching the same thing again stops watching it. W in nav mode "
              "watches the cursor.",
              [("watch table", "a qword at a label"), ("watch 0x100, 1", "one byte"),
               ("watch rcx", "a register"), ("watch clear", "")], []),
    "unwatch": ("unwatch [thing]", "Stop watching one thing, or everything.", [], []),
    "asm": ("asm [label:] instruction", "Assemble one instruction into memory at the asm "
            "cursor (set with org) and advance it. Labels you define work in later lines.",
            [("org 0", ""), ("asm top: inc rax", ""), ("asm jmp top", "")], []),
    "org": ("org addr", "Set where the next asm line goes.", [("org 0x40", "")], []),
    "fill": ("fill addr, len, value", "Set len bytes to value.",
             [("fill 0x400, 16, 0xAA", "")], []),
    "cpy": ("cpy dst, src, len", "Copy len bytes.", [("cpy 0x500, 0x400, 16", "")], ["copy"]),
    "rand": ("rand addr, len", "Fill with random bytes.", [("rand 0x400, 32", "")], []),
    "str": ("str addr, \"text\"", "Write text bytes (\\n \\t \\0 \\e \\xNN \\\\ \\\" escapes; no "
            "terminating zero is added).", [('str 0x400, "hi\\n"', "")], []),
    "bits": ("bits addr", "Edit one byte bit by bit: ←/→ move, space flips, 0/1 set, n "
             "inverts all, Enter writes, Esc cancels.", [("bits 0x400", "")], []),
    "peek": ("peek addr", "Everything those bytes could mean: the byte (hex, decimal, signed, "
             "binary, character), the word/dword/qword starting there (little-endian), and "
             "the instruction they'd decode to, field by field. Tab mode shows the same in "
             "the explain panel as you move.",
             [("peek 0x400", ""), ("peek rsp", "")], ["x"]),
    "dump": ("dump addr[, len]", "Print memory like hexdump -C into the console (handy for "
             "copying). Default 64 bytes.", [("dump msg", ""), ("dump 0, 256", "")], []),
    "goto": ("goto addr", "Scroll the memory view so addr is at the top.",
             [("goto table", ""), ("goto rsp", "")], ["g"]),
    "calc": ("= expression", "The calculator: shows a value in decimal, hex, binary and "
             "octal, and how it's stored as a byte, word, dword and qword, signed and "
             "unsigned (two's complement). Works with registers, labels, flags and [memory].",
             [("= 0x41 | 0x20", "'a': bit 5 is the case bit"), ("= -5", "two's complement"),
              ("= rax * 2", ""), ("= 1 << 10", ""), ("= byte [msg]", "read memory")], []),
    "regs": ("regs [hex | dec | signed]", "With no argument, print every register (hex, "
             "unsigned, signed) to the console. With one, choose how the sidebar shows them: "
             "dec and signed use one line per register.",
             [("regs", ""), ("regs signed", "")], []),
    "mem": ("mem [hex | dec | sdec | bin] [1 | 2 | 4 | 8]", "How the memory view shows "
            "bytes: hex, unsigned decimal, signed decimal, or binary; and how many bytes per "
            "cell. 2/4/8 read each cell as one little-endian number, so `mem 8` shows qwords "
            "the way the CPU sees them.",
            [("mem bin", "every bit"), ("mem dec", ""), ("mem 8", "qwords"),
             ("mem hex 1", "back to normal")], []),
    "theme": ("theme [name]", "List the color themes or switch to one (remembered). F6 "
              "cycles. Themes: default, phosphor, amber, ocean, solarized, paper (light), "
              "colorblind, mono.", [("theme", ""), ("theme amber", "")], []),
    "set": ("set [name [value]]", "Show or change a setting; they're saved for next time. "
            "On/off settings toggle with just their name. `set reset` restores defaults. "
            "See `help settings`.",
            [("set", "list everything"), ("set ascii", "toggle the ascii column"),
             ("set speed 50", ""), ("set reset", "")], []),
    "explain": ("explain [on | off | auto]", "The explain panel under the memory view (F4 "
                "toggles): what the last instruction did, with every operand in hex, "
                "decimal and binary, changed bits highlighted, and why each flag is set. In "
                "nav mode it inspects the byte under the cursor. auto = when there's room.",
                [("explain on", "")], []),
    "source": ("source", "Show the program's source with syntax colors, the line about to "
               "run (▶), breakpoints (●) and how often each line ran. F3 toggles; Tab "
               "inside gives a line cursor (space = breakpoint, ⏎ = move rip, r = run to it, "
               "e = edit there).", [], ["src"]),
    "counts": ("counts [n]", "A tiny profiler: the n instructions that ran most often, with "
               "their share of all steps. The code pane and source view show counts too "
               "(set counts off hides them).", [("counts", ""), ("counts 5", "")],
               ["profile"]),
    "syms": ("syms", "List the program's labels and constants with their values.", [],
             ["labels"]),
    "bt": ("bt", "Backtrace: the chain of calls that got here. call pushes a return "
           "address; bt finds them on the stack (values pointing just past a call "
           "instruction), newest first. The stack pane marks them with ↩.",
           [("bt", "deep inside fact.asm's recursion")], ["backtrace"]),
    "stdin": ("stdin \"text\" | @file | clear", "Add input for the program to read() "
              "from fd 0. Without arguments, shows how much is left.",
              [('stdin "hello\\n"', ""), ("stdin @hello.asm", ""), ("stdin clear", "")],
              []),
    "cols": ("cols N | auto", "Force N bytes per row in the memory view (if it fits).",
             [("cols 8", "one qword per row"), ("cols 32", "life.asm grid rows")], []),
    "screen": ("screen", "Switch the main panel between memory and the program's terminal "
               "(also F2). See `help screen`.", [], []),
    "speed": ("speed ms", "Set the run delay without starting a run (+/- while running).",
              [("speed 0", "")], []),
    "log": ("log [lines]", "Set the height of the bottom area. Ctrl+↑/↓ also work.",
            [("log 14", "")], []),
    "clear": ("clear", "Empty the console and output panes.", [], ["cls"]),
    "learn": ("learn [n | next | skip | back | hint | list | quit]", "Interactive lessons. "
              "A box at the top says what to try; each step checks the machine and moves "
              "on by itself. 1 registers · 2 bits · 3 flags · 4 memory · 5 stack · 6 loops "
              "and debugging · 7 syscalls.",
              [("learn", "list them"), ("learn 1", "start"), ("learn hint", "")], []),
    "help": ("help [thing]", "This. `help` alone shows the index. Esc (on an empty prompt), "
             "Enter or F1 closes it; PgUp/PgDn scroll.",
             [("help mov", ""), ("help flags", ""), ("help bitwise", "")], []),
    "quit": ("quit", "Leave memtui.", [], ["q", "exit"]),
}
CMD_ALIAS = {a: name for name, (_, _, _, aliases) in COMMANDS.items() for a in aliases}

# ----------------------------------------------------------------------- topics

TOPICS = {
    "start": """# Getting started
You're looking at a small computer: memory (the grid of bytes), a CPU (registers in the sidebar), and a console. Anything you type is either an instruction, which runs immediately, or a command like step or load.
# The fastest way in
  learn                    ; guided lessons that check your work
# Try a program
  Ctrl+O                   ; pick an example (try fact)
  (Enter)                  ; step one instruction; read the explain panel
  F3                       ; see the source, with the line about to run
  run 100                  ; animate; any key pauses
  back 5                   ; rewind
# Or play by hand
  mov rax, 42              ; put 42 in register rax
  mov [0x100], rax         ; store it in memory at 0x100
  goto 0x100               ; look at it (bytes are stored lowest first)
  push rax                 ; put it on the stack (see the stack pane)
  = 0x2A << 4              ; the calculator
Next: `help registers`, `help memory`, `help flags`, `help bitwise`, `help debug`, `help views`.""",

    "registers": """# Registers
Sixteen 64-bit slots inside the CPU: rax rbx rcx rdx rsi rdi rbp rsp r8 … r15. Most are general purpose; a few have jobs by convention:
  rsp                      ; stack pointer: top of the stack (see help stack)
  rbp                      ; base pointer: start of the current function's stack frame
  rax                      ; syscall number in, result out; mul/div use it
  rdi rsi rdx              ; syscall arguments 1-3
  rcx r11                  ; overwritten by syscall
rip is the instruction pointer: the address of the next instruction. Only jumps, call and ret change it.
# Smaller views
Each register can be used at smaller sizes. They're the same bits, not separate registers:
  rax  eax  ax  al         ; 64 / 32 / 16 / 8 bits
  rsi  esi  si  sil
  r8   r8d  r8w r8b
Writing a 32-bit name (eax) zeroes the top half of the 64-bit register. Writing 8/16-bit names (al, ax) leaves the other bits alone. This is x86's real behavior.
  mov rax, -1              ; rax = FFFFFFFFFFFFFFFF
  mov al, 0                ; rax = FFFFFFFFFFFFFF00
  mov eax, 1               ; rax = 0000000000000001""",

    "flags": """# Flags
Four yes/no facts about the last arithmetic result. The sidebar shows them in CAPITALS when set, in red right after they change.
  ZF  zero      ; result was 0                  "equal?"
  SF  sign      ; result's top bit is 1          "negative?"
  CF  carry     ; unsigned result didn't fit     "below?" (unsigned)
  OF  overflow  ; signed result didn't fit       signed trouble
The same bits can be a signed or an unsigned number (0xFF is 255 or -1). The CPU computes both CF (unsigned) and OF (signed) every time; your next instruction chooses which to look at.
# Try
  mov al, 255
  add al, 1                ; al = 0: ZF and CF
  mov al, 127
  add al, 1                ; al = 0x80 = -128: SF and OF
  mov al, 5
  cmp al, 7                ; 5 - 7: CF (5 < 7) and SF
cmp and test set flags without storing a result. The conditional jumps read them: see `help jcc`. mov, lea, push, pop and jumps never change flags; inc and dec leave CF alone.""",

    "memory": """# Memory
One long row of bytes, numbered from 0. Addresses go in brackets: rax is a register, [rax] is the memory at the address in rax.
  [0x400]                  ; a fixed address
  [label]                  ; an address from your program
  [rbx]                    ; the address held in rbx (a pointer)
  [rbx + 8]  [rbp - 16]    ; pointer plus or minus a constant
# How many bytes?
A register operand decides the size. With a number and no register, you must say:
  mov [0x400], rax         ; 8 bytes (rax is 8 bytes)
  mov byte [0x400], 7      ; 1 byte
  mov word / dword / qword ; 2 / 4 / 8 bytes
# Byte order
Multi-byte values are stored lowest byte first (little-endian, like real x86):
  mov eax, 0x11223344
  mov [0x400], eax         ; memory: 44 33 22 11
# Limits of this machine
No memory-to-memory moves (go through a register). No scaled index like [rbx + rcx*4]: compute the address in a register. An instruction with both a memory address and a number gets 16 bits for each.""",

    "stack": """# The stack
A region at the top of memory used for saving values, return addresses and local variables. It grows DOWN: rsp points at the most recent item.
  push rax                 ; rsp -= 8, then [rsp] = rax
  pop rbx                  ; rbx = [rsp], then rsp += 8
  call f                   ; push the return address, jump to f
  ret                      ; pop the return address into rip
The stack pane lists the items from rsp upward. The header bar shows used/capacity and the peak (deepest so far). In the hex view, the stack region has a faint background: darker is free, lighter is in use.
# Stack frames
Functions keep local variables at fixed offsets from rbp:
  push rbp                 ; save the caller's rbp
  mov rbp, rsp             ; frame starts here
  sub rsp, 16              ; room for 2 locals
  mov qword [rbp - 8], 7   ; local #1
  mov rsp, rbp             ; free the locals
  pop rbp                  ; restore
# Size and overflow
Programs declare their stack with .stack N (default 0x100). Pushing below that limit faults with "stack overflow", like a real guard page. Try: load fact, size 0x100, run.""",

    "syscalls": """# System calls
How a program asks the "operating system" to do I/O. Same numbers and registers as Linux x86-64:
  rax=0   read(rdi=0, rsi=buf, rdx=max)    ; from stdin; rax = bytes read, 0 at end
  rax=1   write(rdi=1|2, rsi=buf, rdx=len) ; 1 = stdout, 2 = stderr
  rax=60  exit(rdi=code)                   ; stop; title shows EXIT n
Errors come back as negative numbers in rax (-9 bad fd, -14 bad address, -38 unknown call). syscall overwrites rcx and r11, so don't keep loop counters there.
# Hello by hand
  str 0x200, "hi\\n"
  mov eax, 1
  mov edi, 1
  mov esi, 0x200
  mov edx, 3
  syscall
Feed input with the stdin command; output appears in the stdout/stderr pane. See `help screen` for drawing a TUI.""",

    "screen": """# The program's screen
stdout is also an 80x25 terminal. Plain text just shows up as lines in the I/O pane, but once a program clears the screen or moves the cursor, the main panel switches to that terminal (F2 switches back to memory). Escape codes (27 is ESC):
  ESC[2J                   ; clear the screen
  ESC[H  ESC[row;colH      ; move the cursor (1-based)
  ESC[K                    ; clear to end of line
  ESC[31m … ESC[37m        ; text color; ESC[1m bold, ESC[7m reverse, ESC[0m reset
  ESC[?25l  ESC[?25h       ; hide / show the cursor
In assembly: db 27, "[2J". See life.asm for a full TUI.""",

    "numbers": """# Numbers and expressions
  42                       ; decimal (042 is still forty-two)
  0x2A                     ; hex
  0b0010_1010  0b0010.1010 ; binary (_ and . are just separators)
  'A'                      ; character code (65); '\\n' = 10
  -1                       ; negative: stored as two's complement
Expressions work everywhere a number does, with C-like precedence (tightest first):
  -x  ~x  !x               ; negate, bitwise not, logical not
  *  /  %                  ; multiply, divide, remainder
  +  -
  <<  >>                   ; shifts
  &   ^   |                ; and, xor, or
  == != < <= > >=          ; comparisons: 1 or 0
  &&  ||                   ; logical and / or
Labels, constants and $ (the current address) work in programs. At the console you can also use registers, flags (ZF CF…) and memory: [addr] reads a qword, byte/word/dword [addr] smaller ones.
  = (1 << 12) - 1          ; the calculator
  peek rsp + 8
  break loop if rcx == 0 && [total] > 100
See also: `bases`, `twos`, `calc`.""",

    "asm": """# Writing .asm files
  ; comment
  label:                   ; marks an address
  .loop:                   ; local label: really "label.loop", so names can repeat
  NAME equ 42              ; a constant
  org 0x100                ; place what follows at 0x100
  mov rax, 1               ; instructions: intel order, dst first
  msg: db "hi", 10, 0      ; bytes (strings allowed); dw dd dq for 2/4/8
  len equ $ - msg          ; $ is the current address: the string's length
  buf: resb 64             ; 64 zero bytes; resw resd resq
  times 4 dq -1            ; repeat any line
  align 16                 ; pad to a multiple of 16
  .stack 0x200             ; stack this program needs (default 0x100)
  .memory 0x1000           ; minimum memory (for big buffers)
Execution starts at _start (or start / main), else the first instruction. Errors show the line and suggest fixes for typos.
# The workflow
  new my.asm               ; start from a template (opens your editor)
  edit                     ; change the loaded program; it reloads when you quit
  reset                    ; reload after editing elsewhere
A header comment (title line, description, `; concepts:` and `; try:` lines) shows up in the program picker; see any example.
# Examples (Ctrl-O)
hello fib fact sort greet binary upper endian crc32 count sieve hexdump life""",

    "keys": """# Keys
  Enter (empty prompt)     ; step one instruction (closes help if it's open)
  F1                       ; help on / off
  F2                       ; memory / the program's screen
  F3                       ; source view on / off
  F4                       ; explain panel on / off
  F5                       ; run / pause (+ and - change speed while running)
  F6  Shift+F6             ; next / previous color theme
  F7                       ; step back (undo)
  F8                       ; step
  F9                       ; breakpoint at rip (or at the cursor)
  F10                      ; step over a call (next)
  Ctrl+O                   ; open a program (the picker)
  Tab                      ; empty prompt: cursor mode (memory, or source lines)
  Tab                      ; while typing: complete; again to cycle
  PgUp PgDn                ; scroll memory / source / help
  Shift+PgUp/PgDn          ; scroll the console
  Alt+PgUp/PgDn            ; scroll program output
  Ctrl+Up/Down             ; console taller / shorter
  Ctrl+Left/Right          ; move the console / output split
  Up Down                  ; command history (kept between sessions)
  Ctrl+A Ctrl+E            ; start / end of the line
  Ctrl+W Ctrl+U Ctrl+K     ; delete word / line / to the end
  Esc                      ; clear the prompt; on an empty prompt, close help
  Ctrl+L                   ; redraw the screen
  Ctrl+C                   ; pause a run; otherwise quit""",

    "nav": """# Navigating memory
Tab (on an empty prompt) puts a cursor in the memory view, starting at rip. The bottom line shows the address, the bytes, and what instruction they'd decode to; the explain panel inspects them in every format.
  h l   ← →                ; one cell left / right
  k j   ↑ ↓                ; one row up / down
  b w                      ; back / forward one instruction (8 bytes)
  0 $                      ; start / end of the row
  g G                      ; start / end of memory
  PgUp PgDn                ; a screen up / down
  Enter                    ; move rip here (undo with back)
  r                        ; run until rip gets here
  space                    ; toggle a breakpoint
  W                        ; watch these bytes
  i                        ; edit this byte's bits
  p                        ; peek (into the console)
  Esc  Tab  q              ; leave
With `set mouse on`, clicking a byte jumps the cursor there and the wheel scrolls.
In the source view (F3), Tab gives a line cursor instead: j/k move, space toggles a breakpoint, Enter moves rip to the line, r runs to it, e edits the file at that line.
Moving rip into the middle of an instruction is allowed: the CPU will decode whatever bytes are there, just like a real one. See `help views` for what the colors mean.""",
    "encoding": """# Machine code
Every instruction is 8 bytes, so each group of 8 in the hex view is one instruction (mov reg, imm64 takes 16).
  byte 0                   ; opcode (0x00 = hlt, 0x10 = mov, 0x20 = add …)
  byte 1, 2                ; dst and src: [mode:2][size:2][register:4]
  byte 3                   ; flags (absolute address, packed form)
  bytes 4-7                ; a 32-bit number or displacement
It's x86-64 assembly with a simplified, made-up encoding: real x86 instructions are 1-15 bytes. peek shows what any 8 bytes decode to.""",
    "bitwise": """# Bit tricks
Bits are numbered from 0 (the lowest, worth 1) up to 63. A mask is a number whose 1-bits pick out the bits you care about; `1 << n` is a mask with only bit n set.
  and al, 0x0F             ; keep bits 0-3, clear the rest (extract a field)
  or  al, 0x80             ; set bit 7
  and al, ~0x80            ; clear bit 7 (and with the inverted mask)
  xor al, 0x01             ; flip bit 0
  test al, 0x04            ; is bit 2 set? ZF=0 means yes (jnz / jz)
  shl rax, 3               ; multiply by 8 (2^3)
  shr rax, 1               ; unsigned divide by 2
  sar rax, 1               ; signed divide by 2 (rounds toward -infinity)
  xor eax, eax             ; zero a register: x ^ x = 0
# Classic one-liners
  x & (x - 1)              ; clears the lowest set bit; 0 means x was a power of two
  x & -x                   ; isolates the lowest set bit
  (x >> n) & 1             ; reads bit n
  x ^ y ^ y                ; is x again: XOR undoes itself
Try them in the calculator: `= 0b1011_0100 & (0b1011_0100 - 1)`.
# Letters
ASCII upper and lower case differ only in bit 5 (0x20): 'A' = 0x41, 'a' = 0x61. So `or al, 0x20` lowercases a letter, `and al, ~0x20` uppercases it, and `xor al, 0x20` swaps case. See upper.asm.
See also: `twos`, `bases`, `and`, `shl`, `rol`.""",

    "twos": """# Two's complement (negative numbers)
There's no minus sign in memory: a byte is just 8 bits. Signed instructions read the top bit as negative: in a byte, bit 7 is worth -128 instead of +128.
  0x7F  0111 1111          ; 127, the biggest signed byte
  0x80  1000 0000          ; -128 signed, 128 unsigned
  0xFF  1111 1111          ; -1 signed, 255 unsigned
To negate: flip every bit and add 1 (that's what `neg` does). -5 in a byte is 256 - 5 = 251 = 0xFB.
# Ranges
  byte                     ; 0..255 unsigned, -128..127 signed
  word                     ; 0..65535, -32768..32767
  dword                    ; 0..4294967295, about ±2.1 billion
  qword                    ; 0..2^64-1, about ±9.2 quintillion
# Same bits, two meanings
add and sub don't care: the bits come out the same either way. The flags report both views: CF = the unsigned result didn't fit, OF = the signed one didn't. That's why there are two families of jumps: jb/ja (unsigned) and jl/jg (signed).
Widening a value needs to know which you mean: `movzx` pads with zeros (unsigned), `movsx` copies the sign bit (signed).
  = -5                     ; see -5 at every size
  mov al, -1               ; then: movzx ecx, al  vs  movsx ecx, al
See also: `flags`, `bitwise`, `neg`, `movsx`.""",

    "bases": """# Number bases
The same number, four ways: 42 = 0x2A = 0b0010_1010 = 0o52. memtui accepts 42, 0x2A, 0b101010 and 'c' (a character's code).
# Why hex?
One hex digit is exactly 4 bits (a nibble), so two hex digits are exactly one byte. Converting is just a lookup:
  0 0000   4 0100   8 1000   C 1100
  1 0001   5 0101   9 1001   D 1101
  2 0010   6 0110   A 1010   E 1110
  3 0011   7 0111   B 1011   F 1111
So 0xA6 = 1010 0110. Each step left in binary doubles; each step left in hex multiplies by 16.
# Tools
  = 0x2A                   ; any value in every base and size
  mem bin                  ; show memory as bits (mem hex to go back)
  mem dec                  ; or as decimal
  regs dec                 ; registers in decimal too
See also: `twos`, `numbers`, `ascii`.""",

    "ascii": """# ASCII: bytes as text
Text is bytes. ASCII gives the codes 0..127 a meaning; the memory view's ascii column shows them (· for anything unprintable).
  0x00                     ; NUL, ends C strings
  0x09 0x0A 0x0D           ; tab, newline (\\n), carriage return
  0x1B                     ; ESC, starts terminal escape codes (\\e)
  0x20                     ; space
  0x30-0x39                ; '0'-'9': digit d is '0' + d (or d | 0x30)
  0x41-0x5A                ; 'A'-'Z'
  0x61-0x7A                ; 'a'-'z': exactly 0x20 more than the capitals
Try: `str 0x100, "Hi!"` then look at row 0x100, or `= 'A'` and `= 'a' - 'A'`. Bytes 128-255 aren't ASCII; UTF-8 uses them for other characters, several bytes each.
See also: `bitwise` (the case bit), `bases`.""",

    "endian": """# Byte order (endianness)
A qword is 8 bytes, but memory holds one byte per address. x86 stores the least significant byte first, at the lowest address: little-endian.
  mov rax, 0x1122334455667788
  mov [0x100], rax         ; memory at 0x100: 88 77 66 55 44 33 22 11
Reading reverses it again, so the CPU never notices. You notice when you look at memory as bytes, or read it with a different size:
  mov al, [0x100]          ; al = 0x88, the low byte
  mov ax, [0x100]          ; ax = 0x7788
`mem 8` (or 2 or 4) makes the memory view read cells the way the CPU does, so 88 77 66 55 44 33 22 11 shows as 1122334455667788. Network protocols and many file formats use big-endian instead; converting is a byte swap (see endian.asm).
See also: `memory`, `mem`, `peek`.""",

    "debug": """# Debugging
  ⏎ / F8  step             ; one instruction (explain panel shows what it did)
  F10  next                ; step over a call
  finish                   ; run until this function returns
  until label              ; run to a place (r in nav or source mode)
  F7  back                 ; undo a step; back 20 rewinds 20
  F5  run                  ; until a breakpoint, a watch, hlt or a fault
# Stopping in the right place
  break loop               ; stop before loop each time
  break loop if rcx == 3   ; only when the condition holds
  break 0x40 if [count] > 10  ; conditions can read memory too
  watch total              ; stop whenever these 8 bytes change
  watch rsp                ; or a register
# Looking around
  F3                       ; the source, with ▶ at rip and run counts
  Tab                      ; walk memory with a cursor; the explain panel inspects it
  peek rsp                 ; what the bytes at rsp mean
  counts                   ; which instructions ran most
  regs                     ; all registers in hex, decimal and signed
A fault (bad memory access, divide by zero, stack overflow) stops the run and leaves rip on the instruction that failed, with nothing half-done.""",

    "views": """# What's on screen
  title bar                ; program, state, step count, memory size
  map                      ; the whole address space in one row
  memory view              ; the bytes, with an ascii column
  explain panel            ; the last instruction, bit by bit (F4)
  sidebar                  ; registers, flags, stack, disassembly
  console │ output         ; your commands │ the program's stdout/stderr
# The map row
  █ code   ▓ data   ▒ written   · free   ░ stack (free)   █ stack (in use)
▲ marks rip, and the underlined part is what the memory view is showing.
# Colors
  hot / warm / cool        ; changed 1 / 2 / 3-4 steps ago
  reverse block            ; the instruction at rip (cyan) / a breakpoint (red)
  underline                ; the 8 bytes at rsp, and watched bytes (bold)
  tinted rows              ; the stack region (brighter = in use)
# Changing the view
  F2 / F3                  ; program screen / source
  mem bin, mem dec, mem 8  ; cell format and size
  set ascii, set map       ; toggle the ascii column / map row
  set sidebar off          ; more room for memory
  Ctrl+↑↓  Ctrl+←→         ; console height / console-output split
  cols 16                  ; fixed bytes per row
  theme, F6                ; colors""",

    "settings": """# Settings
`set` lists every setting with its value; `set name value` changes one, and it's remembered next time (saved in ~/.config/memtui/settings.json, or $XDG_CONFIG_HOME). Command history goes to ~/.local/state/memtui/. Start with `memtui --defaults` to ignore and not touch any of it.
  theme                    ; color scheme (F6)
  mem / group              ; memory cells: hex dec sdec bin / 1 2 4 8 bytes
  ascii / map              ; ascii column / memory map row
  explain                  ; explain panel: auto on off (F4)
  sidebar                  ; auto on off
  regs                     ; hex dec signed
  split / log              ; console layout (Ctrl+arrows)
  speed / cols             ; run delay / bytes per row
  counts / trace           ; run counts / one log line per step
  mouse                    ; wheel scrolls, click picks a byte or line
  history                  ; remember commands between sessions
`set reset` puts everything back.""",

    "themes": """# Themes
  default                  ; your terminal's palette
  phosphor                 ; green screen
  amber                    ; amber screen
  ocean                    ; blues
  solarized                ; solarized accents
  paper                    ; light background
  colorblind               ; Okabe-Ito colors, no red/green pairs
  mono                     ; no color: bold, underline, reverse
F6 cycles (Shift+F6 goes back), `theme name` picks one, and the choice is remembered. NO_COLOR in the environment starts in mono; `memtui --theme amber` picks one for a session.""",

    "lessons": """# Lessons
`learn` lists them, `learn 1` starts the first. Each step tells you what to type and checks the result itself.
  1 registers              ; mov, add, sub-registers
  2 bits                   ; and, or, xor, shifts, the calculator
  3 flags                  ; cmp, carry vs overflow
  4 memory                 ; addresses, little-endian, strings, pointers
  5 stack                  ; push, pop, call, ret
  6 loops                  ; a real program: source view, breakpoints, rewind
  7 syscalls               ; read, write, exit
  learn hint               ; what to do now
  learn skip  learn back   ; move between steps
  learn next               ; the next lesson
  learn quit               ; close the box""",

    "explain": """# The explain panel
After every instruction (stepped, or typed at the prompt), the panel under the memory view shows:
  what                     ; the operation in words
  operand rows             ; each value in hex, decimal (and signed), and binary
  result row               ; bits that changed are highlighted
  memory                   ; the bytes involved, and their little-endian order
  flags                    ; each flag's new value and why (carry out of bit 63…)
  next                     ; the instruction about to run
For jumps it says whether the jump was taken and which flags decided; for syscalls, which call it was and what came back. In nav mode (Tab) it becomes an inspector for the byte under the cursor, including how those bytes would decode as an instruction. `= expr` shows calculator results here too.
F4 toggles it; `set explain auto` shows it whenever there's room.""",
}
TOPIC_ALIAS = {"intro": "start", "basics": "start", "tour": "start", "regs": "registers",
               "register": "registers", "flag": "flags", "mem": "memory", "addressing": "memory",
               "pointers": "memory", "syscall-table": "syscalls", "sys": "syscalls",
               "tty": "screen", "terminal": "screen", "ansi": "screen", "number": "numbers",
               "expressions": "numbers", "expr": "numbers", "directives": "asm", "files": "asm",
               "editor": "asm", "key": "keys", "keyboard": "keys", "shortcuts": "keys",
               "bytes": "encoding", "machine-code": "encoding", "cursor": "nav",
               "navigate": "nav", "vim": "nav", "hjkl": "nav", "rip": "nav", "colors": "views",
               "layout": "views", "map": "views", "screen-layout": "views", "bits": "bitwise",
               "masks": "bitwise", "mask": "bitwise", "tricks": "bitwise", "shifts": "bitwise",
               "negative": "twos", "signed": "twos", "two's": "twos", "complement": "twos",
               "twoscomplement": "twos", "hex": "bases", "binary": "bases", "base": "bases",
               "octal": "bases", "decimal": "bases", "text": "ascii", "chars": "ascii",
               "characters": "ascii", "strings": "ascii", "endianness": "endian",
               "little-endian": "endian", "byteorder": "endian", "debugging": "debug",
               "debugger": "debug", "breakpoints": "debug", "watchpoints": "debug",
               "config": "settings", "options": "settings", "theme": "themes",
               "learn": "lessons", "lesson": "lessons", "tutorial": "lessons",
               "inspector": "explain", "inspect": "explain"}

CATEGORIES = [
    ("move data", "mov movzx movsx lea xchg"),
    ("arithmetic", "add sub inc dec neg imul mul div idiv"),
    ("logic & bits", "and or xor not test shl shr sar rol ror"),
    ("compare & jump", "cmp test jmp jcc (je jne jl jg jb ja …)"),
    ("stack & calls", "push pop call ret"),
    ("system", "syscall hlt nop out putc"),
]
CMD_GROUPS = [
    ("run", "step next finish until run back reset"),
    ("debug", "break watch bt counts regs peek dump"),
    ("program", "load open edit new asm org syms wipe size"),
    ("memory", "goto fill cpy rand str bits"),
    ("view", "mem source explain screen theme set cols log clear stdin"),
    ("learn", "learn  = (calculator)"),
]


def index():
    out = ["# memtui help",
           "Type `help <name>` for any instruction, command or topic below. "
           "The page stays open while you type, so you can try examples as you read. "
           "Esc or Enter on an empty prompt (or F1) closes it.",
           "# New here?",
           "  learn                    ; interactive lessons (start here)",
           "  help start               ; a 2-minute tour",
           "# Topics",
           "  start  registers  flags  memory  stack  syscalls  screen",
           "  bitwise  twos  bases  ascii  endian  numbers  encoding",
           "  debug  explain  views  keys  nav  asm  settings  themes  lessons",
           "# Instructions"]
    out += [f"  {cat:<16} ; {names}" for cat, names in CATEGORIES]
    out += ["# Commands"]
    out += [f"  {grp:<16} ; {names}" for grp, names in CMD_GROUPS]
    out += ["  help quit", ""]
    return out


def _example_lines(examples):
    w = max((len(code) for code, _ in examples), default=0)
    return [f"  {code:<{max(w, 20)}}" + (f" ; {note}" if note else "") for code, note in examples]


def page(word):
    """Return (title, lines) for a help word, or (None, suggestions)."""
    key = word.strip().lower()
    if key in ("", "index", "all", "help"):
        return "help", index() if key != "help" else _command_page("help")
    if key in ("=", "calculator"):
        key = "calc"
    key = INSTR_ALIAS.get(key, key)
    if key in INSTR:
        return key, _instr_page(key, word.strip().lower())
    key = CMD_ALIAS.get(key, key)
    if key in COMMANDS:
        return key, _command_page(key)
    key = TOPIC_ALIAS.get(key, key)
    if key in TOPICS:
        return key, TOPICS[key].splitlines()
    names = list(INSTR) + list(INSTR_ALIAS) + list(COMMANDS) + list(CMD_ALIAS) \
        + list(TOPICS) + list(TOPIC_ALIAS)
    return None, difflib.get_close_matches(key, names, n=4, cutoff=0.5)


def _instr_page(key, asked):
    summary, forms, desc, flags, examples, see = INSTR[key]
    out = [f"# {summary} (jcc)" if summary == "conditional jumps" else f"# {key}: {summary}"]
    if asked != key and asked in INSTR_ALIAS:
        out.append(f"`{asked}` is another name for `{key}`.")
    out += ["  " + f for f in forms]
    out += desc.split("\n")
    out += [f"Flags: {flags}."]
    if examples:
        out += ["# Try"] + _example_lines(examples)
    if see:
        out += ["See also: " + "  ".join(f"`{s}`" for s in see)]
    return out


def _command_page(key):
    usage, desc, examples, aliases = COMMANDS[key]
    out = [f"# {key}  (console command)", "  " + usage, desc]
    if aliases:
        out.append("Also: " + "  ".join(f"`{a}`" for a in aliases))
    if examples:
        out += ["# Examples"] + _example_lines(examples)
    return out
