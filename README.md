# memtui

A tiny x86-64-flavored computer in your terminal. Type an instruction and it
runs; load a program and step through it. You see every byte of memory, every
register and flag, and an explanation of exactly what each instruction did,
bit by bit.

It's a toy, built for poking at the things that are usually invisible: how
`and al, 0x0F` masks bits, why `cmp` sets the carry flag, what "little-endian"
looks like in memory, how `call` and `ret` use the stack, what a syscall is.

```
 memtui │ fact.asm │ READY │ step 13 │ 0x200 B auto     F1 help · ^O open · F5 run · F8 step · F3 source · F4 explain
 map │ ███████▲███████████············░░░░░░░░░░░░░░░░░░░░░░░░░░██████ │─ registers ──────────────────────────────────
addr   00 01 02 03 04 05 06 07   ascii                                 │ rax 0000000000000000  rbx 0000000000000000
0000 │ 10 77 B0 00 06 00 00 00 │ ·w······                              │ rcx 0000000000000000  rdx 0000000000000000
0008 │ 50 B0 00 00 20 00 00 00 │ P··· ···                              │ rsi 0000000000000000  rdi 0000000000000005
0010 │ 60 70 00 00 00 00 00 00 │ `p······                              │ rbp 00000000000001D8  rsp 00000000000001D0
0018 │ 00 00 00 00 00 00 00 00 │ ········                              │  r8 0000000000000000   r9 0000000000000000
0020 │ 52 75 00 00 00 00 00 00 │ Ru······                              │ r10 0000000000000000  r11 0000000000000000
0028 │ 10 75 74 00 00 00 00 00 │ ·ut·····                              │ r12 0000000000000000  r13 0000000000000000
0030 │ 52 77 00 00 00 00 00 00 │ Rw······                              │ r14 0000000000000000  r15 0000000000000000
0038 │ 25 77 B0 00 01 00 00 00 │ %w······                              │ rip 0000000000000040  zf sf cf of
0040 │ 48 B0 00 00 78 00 00 00 │ H···x···                              │─ stack 0x30/0x100 ██────────── peak 0x30 ────
0048 │ 31 77 00 00 00 00 00 00 │ 1w······                              │ 01D0 0000000000000005  ◀ rsp
0050 │ 50 B0 00 00 20 00 00 00 │ P··· ···                              │ 01D8 00000000000001F0  ◀ rbp
0058 │ 53 77 00 00 00 00 00 00 │ Sw······                              │ 01E0 0000000000000058  fact+0x38
0060 │ 27 70 77 00 00 00 00 00 │ 'pw·····                              │ 01E8 0000000000000006
0068 │ 53 75 00 00 00 00 00 00 │ Su······                              │─ code ───────────────────────────────────────
0070 │ 51 00 00 00 00 00 00 00 │ Q·······                              │  0038  cmp rdi, 1                          2×
0078 │ 53 77 00 00 00 00 00 00 │ Sw······                              │▶ 0040  jbe fact.base                       1×
0080 │ 10 70 B0 00 01 00 00 00 │ ·p······                              │  0048  dec rdi                             1×
0088 │ 53 75 00 00 00 00 00 00 │ Su······                              │  0050  call fact                           1×
0090 │ 51 00 00 00 00 00 00 00 │ Q·······                              │
─ explain 0x0038 cmp rdi, 1 ──────────────────────────────────────────────────────────────────────────────── F4 hides
 what   compute dst - src for the flags only
    rdi      0x0000000000000005  5  …0000 0101
  - imm      0x0000000000000001  1  …0000 0001
  = (result) 0x0000000000000004  4  …0000 0100
        result thrown away; only the flags keep it
 flags  ZF=0 result isn't 0   SF=0 top bit (63) is 0   CF=0 no borrow: 5 ≥ 1 unsigned   OF=0 no signed overflow
 next   0x0040  jbe fact.base   jump only if the condition holds, else fall through


── 0x0000–0x0097 ─────────────────────────────── console ──┬── output ────────────────────────────────────────────────
```

## Run it

Needs Python 3.10+ and a terminal (Linux, macOS, or WSL on Windows). There are
no dependencies.

```sh
python3 -m memtui            # from this folder: a blank machine
python3 -m memtui fact       # start with a bundled example
pip install .                # or install it, then just: memtui
```

New here? Type `learn` for seven short interactive lessons. They cover
registers, bits, flags, memory, the stack, loops and debugging, and syscalls,
and each one checks your work as you go. Or press **Ctrl-O** to pick an
example program, and **F1** for help on anything (`help mov`, `help flags`,
`help bitwise`).

## Keys

| key | does |
|---|---|
| Enter (empty prompt), F8 | step one instruction |
| F5 | run / pause (`+`/`-` change speed while running) |
| F10 / `finish` / `until x` | step over a call / run to the end of a function / run to a place |
| F7 / `back n` | step back: every change can be undone |
| F9 | breakpoint at rip (or at the cursor) |
| F1 · F2 · F3 · F4 | help · program screen · source view · explain panel |
| F6 | next color theme |
| Ctrl-O | open a program |
| Tab | on an empty prompt: a cursor for memory (or source lines); while typing: complete |
| PgUp/PgDn · Shift+PgUp/PgDn | scroll memory · scroll the console |
| Ctrl+↑/↓ · Ctrl+←/→ | console height · console/output split |

## What's in it

- **The machine**: 16 registers (with `eax`/`ax`/`al` views), ZF/SF/CF/OF,
  0x100 to 0x10000 bytes of memory with a stack at the top, Linux-style
  `read`/`write`/`exit` syscalls, and an 80×25 terminal that programs can draw
  on with ANSI escapes.
- **Seeing it**: a memory view in hex, decimal, signed or binary, with 1-, 2-,
  4- or 8-byte little-endian cells (`mem bin`, `mem 8`) and an ASCII column.
  Recent changes glow and fade. A one-row map shows code, data, free space and
  the stack. The source view shows the line about to run and how often each
  line has run.
- **Understanding it**: the explain panel shows every operand in hex,
  decimal and binary with the changed bits highlighted. It gives the reason
  for each flag ("carry out of bit 63", "signed overflow: 127 + 1 won't fit"),
  says whether each jump is taken and why, and notes the byte order of each
  memory access. In cursor mode it shows what any byte could mean, including
  how it decodes as an instruction, field by field.
- **The calculator**: `= 0x41 | 0x20`, `= -5`, `= rax << 3`, `= byte [msg]`.
  Results come in every base, with two's complement at every size.
- **Debugging**: breakpoints, including conditional ones (`break loop if
  rcx == 3`), watchpoints (`watch total`, `watch rsp`), step over / finish /
  until, unlimited rewind (up to 20000 changes), and a profiler (`counts`).
- **Writing code**: `new file.asm` starts from a template in your `$EDITOR`.
  `edit` reopens the program and reloads it when you quit. Errors point at
  the line and suggest fixes. As you type an instruction, the hint line shows
  its machine code.
- **Comfort**: 8 themes (`theme`, F6), including a light one, a colorblind-safe
  one and plain mono (respects `NO_COLOR`). Settings and history are saved
  (`set`). There's optional mouse support (`set mouse on`), and it works on an
  80×24 terminal.

## The examples

| | |
|---|---|
| `hello` | print a string one byte at a time |
| `fib` | Fibonacci numbers into a table |
| `fact` | recursive factorial: watch the stack grow and unwind |
| `sort` | bubble sort a byte array |
| `greet` | read your name with a syscall, write a greeting |
| `binary` | numbers in binary, popcount, powers of two (bit tricks) |
| `upper` | uppercase text by clearing bit 5 |
| `endian` | byte order, and three ways to swap it |
| `crc32` | the zip/png checksum, bit by bit (matches Python's `zlib.crc32`) |
| `count` | count every byte of stdin |
| `sieve` | the Sieve of Eratosthenes over all free memory |
| `hexdump` | a clone of `hexdump -C` |
| `life` | Conway's Game of Life, drawn on the program's own screen |

Programs that read input want some first, e.g. `stdin "hello"` or
`stdin @file.txt`.

## Writing programs

```asm
; double.asm -- a one-line description for the picker
;
; concepts: what it shows          (optional, shown in the picker too)
; try: what to do with it

_start:
    mov rax, [value]
    shl rax, 1              ; times two
    out rax                 ; print it in the output pane
    hlt

value: dq 21
```

It's NASM-flavored Intel syntax with:
- labels, including `.local` ones, and `equ`
- `db`/`dw`/`dd`/`dq`, `resb`…`resq`, `times`, `align` and `org`
- expressions with C operators, `$` and character literals
- `.stack` and `.memory` directives

`help asm` has the details.

**How it differs from real x86-64:**
- every instruction is a fixed 8 bytes, 16 for a 64-bit immediate (`help encoding`)
- addressing is base + displacement only
- jumps are absolute
- there are about 50 instructions

So the programs are real assembly, but the machine code isn't real x86.

## Settings and files

- Settings: `~/.config/memtui/settings.json` (or `$XDG_CONFIG_HOME`).
- History, recent files and lesson progress: `~/.local/state/memtui/`.
- `memtui --defaults` ignores all of these and saves nothing.
- `memtui --list` lists the examples.
- `python3 -m unittest discover -s tests` runs the tests. Most of them drive
  the real UI on a fake screen.

## License

MIT, see [LICENSE](LICENSE).
