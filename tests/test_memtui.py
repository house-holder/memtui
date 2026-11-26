"""memtui's tests: python3 -m unittest discover -s tests   (or: python3 tests/test_memtui.py)

Most of these drive the real UI on a fake screen (see fakescreen.py), so
they exercise the same code paths as the keyboard.
"""

import curses
import os
import stat
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fakescreen import keys, make_ui, screen  # noqa: E402

from memtui import explain, helpdocs, lessons, programs, themes  # noqa: E402
from memtui.assembler import AsmError, assemble, assemble_instr, eval_expr  # noqa: E402
from memtui.commands import COMMANDS  # noqa: E402
from memtui.cpu import Machine  # noqa: E402
from memtui.isa import decode, disasm  # noqa: E402


def run_program(name, stdin=b"", limit=3_000_000):
    """Assemble an example and run it headless; returns (outputs, machine)."""
    with open(programs.resolve(name)) as f:
        prog = assemble(f.read())
    stack = prog.stack_size or 0x100
    size = 0x100
    while size < max(prog.memory or 0, prog.end + stack):
        size *= 2
    out = []
    m = Machine(size, emit=lambda kind, text: out.append((kind, text)))
    m.stack_limit = max(prog.end, size - stack)
    m.begin()
    m.load(prog)
    m.commit()
    m.stdin = stdin
    while not m.halted and m.steps < limit:
        m.begin()
        m.step()
        m.commit()
    return out, m, prog


def stdout(out):
    return "\n".join(t for k, t in out if k == "stdout")


class AssemblerTests(unittest.TestCase):
    def test_expressions(self):
        cases = {"1 << 4 | 3": 19, "0xFF & ~0x0F": 0xF0, "2 + 3 * 4": 14, "(2 + 3) * 4": 20,
                 "1 == 1 && 2 > 1": 1, "6 ^ 3": 5, "!0": 1, "~0 & 0xFF": 255,
                 "'A' | 0x20": ord("a"), "0b1010_1010": 0xAA, "-8 >> 1": -4, "10 % 3": 1}
        for text, want in cases.items():
            self.assertEqual(eval_expr(text, {}), want, text)

    def test_registers_in_expressions(self):
        regs = [0] * 16
        regs[0] = 0x1234
        self.assertEqual(eval_expr("al + 1", {}, regs=regs), 0x35)
        self.assertEqual(eval_expr("rax >> 8", {}, regs=regs), 0x12)

    def test_memory_operands(self):
        for line, text in [("mov al, [rbx + (1 << 3)]", "mov al, [rbx+0x8]"),
                           ("mov al, [rbp - 2*4]", "mov al, [rbp-0x8]"),
                           ("and al, ~0x10", "and al, 0xef"),
                           ("mov qword [rbp-8], 7", "mov qword [rbp-0x8], 7")]:
            mn, _, args = line.partition(" ")
            self.assertEqual(disasm(decode(assemble_instr(mn, args, {}), 0)), text)

    def test_local_labels_times_and_maps(self):
        p = assemble("f:  mov ecx, 3\n.loop:\n    dec rcx\n    jnz .loop\n    ret\n"
                     "g:\n.loop:\n    jmp .loop\ndata: times 4 db 0xAB\n    times 2 nop\n")
        self.assertEqual(p.symbols["f.loop"], 8)
        self.assertEqual(p.symbols["g.loop"], 32)
        self.assertEqual(disasm(decode(bytes(p.chunks[2][1]), 0), p.labels), "jne f.loop")
        self.assertEqual([k for _, _, k in p.regions], ["code", "data", "code"])
        self.assertEqual(p.line_of[0x2c], 10)          # both copies of `times 2 nop`
        self.assertEqual(p.line_of[0x34], 10)

    def test_errors_are_helpful(self):
        for src, frag in [("mvo rax, 1", "did you mean mov"),
                          ("mov rax, lable\nlabel: nop", "did you mean label"),
                          ("x: nop\nx: nop", "defined twice"),
                          ("mov rax, [rbx + rcx*8]", "scaled index"),
                          ("mov [0x10], [0x20]", "memory on both sides"),
                          ("mov [0x10], 5", "how many bytes")]:
            with self.assertRaises(AsmError) as cm:
                assemble(src)
            self.assertIn(frag, str(cm.exception))
            self.assertIsNotNone(cm.exception.lineno)

    def test_dollar_and_equ(self):
        p = assemble('msg: db "hello"\nlen equ $ - msg\nmov rax, len\n')
        self.assertEqual(p.symbols["len"], 5)


class CpuTests(unittest.TestCase):
    def test_self_modifying_code_sees_new_bytes(self):
        m = Machine(0x100, emit=lambda *a: None)
        m.begin()
        m.write_bytes(0, assemble_instr("mov", "rax, 1", {}))
        m.commit()
        m.begin()
        m.step()
        m.commit()
        self.assertEqual(m.regs[0], 1)
        m.begin()
        m.write_bytes(0, assemble_instr("mov", "rax, 2", {}))   # change cached code
        m.rip = 0
        m.commit()
        m.begin()
        m.step()
        m.commit()
        self.assertEqual(m.regs[0], 2)

    def test_counts_follow_undo(self):
        out, m, _ = run_program("fib")
        total = sum(m.counts.values())
        self.assertEqual(total, m.steps)
        m.undo()
        self.assertEqual(sum(m.counts.values()), m.steps)


class ExampleTests(unittest.TestCase):
    def test_every_example_assembles_and_documents_itself(self):
        names = programs.example_names()
        self.assertGreaterEqual(len(names), 13)
        for name in names:
            path = programs.resolve(name)
            with open(path) as f:
                assemble(f.read())
            info = programs.info(path, "examples")
            self.assertTrue(info.title, name)
            self.assertIn("concepts", info.fields, name)
            self.assertIn("try", info.fields, name)

    def test_hello(self):
        out, m, _ = run_program("hello")
        self.assertEqual(stdout(out), "hello, memory!")

    def test_fib(self):
        out, m, p = run_program("fib")
        t = p.symbols["table"]
        vals = [int.from_bytes(m.mem[t + 8 * i:t + 8 * i + 8], "little") for i in range(16)]
        self.assertEqual(vals[:8], [0, 1, 1, 2, 3, 5, 8, 13])
        self.assertEqual(vals[15], 610)

    def test_fact(self):
        out, m, _ = run_program("fact")
        self.assertIn("out ← 0x2d0  (720)", [t for k, t in out])

    def test_sort(self):
        out, m, p = run_program("sort")
        a = p.symbols["data"]
        data = bytes(m.mem[a:a + p.symbols["LEN"]])
        self.assertEqual(list(data), sorted(data))

    def test_greet(self):
        out, m, _ = run_program("greet", b"Ada\n")
        self.assertEqual(stdout(out), "hello, Ada!")
        self.assertEqual(m.exit_code, 0)
        out, m, _ = run_program("greet", b"")
        self.assertEqual(m.exit_code, 1)

    def test_upper(self):
        text = b"Hello, World! abc xyz `{@[ 123\nzz"
        out, m, _ = run_program("upper", text)
        self.assertEqual(stdout(out), text.upper().decode())

    def test_binary(self):
        out, m, _ = run_program("binary")
        lines = stdout(out).splitlines()
        self.assertEqual(lines[0], "42 = 0b101010   popcount 3")
        self.assertIn("(a power of two)", lines[1])
        self.assertTrue(lines[-1].startswith("3735928559 = 0b11011110101011011011111011101111"))

    def test_endian(self):
        out, m, _ = run_program("endian")
        vals = [t.split()[2] for k, t in out if k == "out"]
        self.assertEqual(vals, ["0x88", "0x7788", "0x11223344", "0x8877665544332211",
                                "0x44332211"])

    def test_crc32_matches_zlib(self):
        for data in (b"hello", b"", bytes(range(256)) * 2, b"The quick brown fox"):
            out, m, _ = run_program("crc32", data)
            self.assertEqual(stdout(out), f"{zlib.crc32(data):08x}", data[:20])

    def test_hexdump_matches_hexdump_C(self):
        def ref(data):
            lines, prev, star = [], None, False
            for off in range(0, len(data), 16):
                chunk = data[off:off + 16]
                if chunk == prev and len(chunk) == 16:
                    if not star:
                        lines.append("*")
                        star = True
                    continue
                prev, star = chunk, False
                hx = " ".join(f"{b:02x}" for b in chunk[:8])
                if len(chunk) > 8:
                    hx += "  " + " ".join(f"{b:02x}" for b in chunk[8:])
                asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
                lines.append(f"{off:08x}  {hx:<48}  |{asc}|")
            if data:
                lines.append(f"{len(data):08x}")
            return lines
        for data in (b"hello, world\n", bytes(40), b"A" * 16 + b"B" * 33):
            out, m, _ = run_program("hexdump", data)
            self.assertEqual(stdout(out).splitlines(), ref(data))

    def test_sieve_and_count_and_life_run_clean(self):
        out, m, _ = run_program("sieve")
        import re
        n, count, largest = map(int, re.match(r"primes below (\d+): (\d+) \(largest (\d+)\)",
                                              stdout(out)).groups())
        primes = [k for k in range(2, n) if all(k % d for d in range(2, int(k ** .5) + 1))]
        self.assertEqual((count, largest), (len(primes), primes[-1]))
        out, m, _ = run_program("count", b"hello")
        self.assertIn("'l'", stdout(out))
        out, m, _ = run_program("life")
        self.assertEqual(m.exit_code, 0)


class ExplainTests(unittest.TestCase):
    def explain(self, *lines):
        m = Machine(0x400, emit=lambda *a: None)
        m.stack_limit = 0x300
        for line in lines:
            mn, _, args = line.partition(" ")
            ins = decode(assemble_instr(mn, args, {}), 0)
            m.begin()
            nxt = m.execute(ins, m.rip)
            if not m.halted:
                m.rip = nxt
            m.commit()
        rows = explain.explain_step(m, None, ins, m.last_tx, {}, 120)
        return "\n".join("".join(t for t, _ in row) for row in rows)

    def test_add_flags(self):
        text = self.explain("mov al, 127", "add al, 1")
        self.assertIn("128 = -128 signed", text)
        self.assertIn("OF0→1 signed overflow: 127 + 1 = 128 won't fit", text)

    def test_jump_taken_or_not(self):
        self.assertIn("not taken", self.explain("mov rax, 5", "cmp rax, 7", "jge 0x80"))
        self.assertIn("TAKEN", self.explain("mov rax, 5", "cmp rax, 7", "jl 0x80"))

    def test_little_endian_note(self):
        text = self.explain("mov qword [0x100], 0x1234")
        self.assertIn("34 12 00 00 00 00 00 00", text)

    def test_calc_rows(self):
        text = "\n".join("".join(t for t, _ in r) for r in explain.calc_rows(-5))
        self.assertIn("0xFB", text)
        self.assertIn("2^8 - 5 = 251", text)


class UiTests(unittest.TestCase):
    def test_typed_instruction_updates_registers_and_explains(self):
        ui = make_ui()
        keys(ui, "mov rax, 42\n")
        self.assertIn("rax 000000000000002A", screen(ui))
        self.assertIn("explain typed: mov rax, 0x2a", screen(ui))

    def test_live_hint_shows_encoding(self):
        ui = make_ui()
        keys(ui, "mov rax, 42")
        self.assertIn("→ bytes 10 70 B0 00 2A 00 00 00", screen(ui))
        keys(ui, "\x15mvo")
        self.assertIn("did you mean", screen(ui))

    def test_tab_completion(self):
        ui = make_ui()
        keys(ui, "lo\t")                     # load / log: ambiguous, shows both
        self.assertIn("load", screen(ui).splitlines()[-2])
        keys(ui, "a\t")
        self.assertEqual(ui.inp, "load ")
        keys(ui, "fa\t")
        self.assertEqual(ui.inp, "load fact ")
        keys(ui, "\x15set exp\t")
        self.assertEqual(ui.inp, "set explain ")

    def test_load_step_and_source_view(self):
        ui = make_ui(path="fact")
        keys(ui, "\n\n", curses.KEY_F3)
        s = screen(ui)
        self.assertIn("source: fact.asm", s)
        self.assertIn("▶", s)
        self.assertEqual(ui.m.steps, 2)

    def test_picker(self):
        ui = make_ui()
        keys(ui, "\x0f")
        self.assertIn("open a program", screen(ui))
        keys(ui, "/crc\n")                  # one match: Enter loads it straight away
        self.assertIsNone(ui.picker)
        self.assertTrue(ui.prog_path.endswith("crc32.asm"))

    def test_next_steps_over_calls_and_finish_returns(self):
        ui = make_ui(path="fact")
        keys(ui, "\n")                       # mov rdi, 6
        keys(ui, "next\n")                   # call fact: runs the whole recursion
        self.assertEqual(ui.m.rip, 0x10)
        self.assertEqual(ui.m.regs[0], 720)
        ui = make_ui(path="fact")
        keys(ui, "\n\n\n\n")                 # into fact, after push rbp; mov rbp, rsp
        keys(ui, "finish\n")
        self.assertEqual(ui.m.rip, 0x10)
        self.assertEqual(ui.m.regs[0], 720)

    def test_until_and_conditional_breakpoint(self):
        ui = make_ui(path="fib")
        keys(ui, "until loop\n")
        self.assertEqual(ui.m.rip, ui.symbols["loop"])
        keys(ui, "break loop if rcx == 3\n", curses.KEY_F5)
        self.assertEqual(ui.m.regs[1], 3)
        self.assertEqual(ui.m.rip, ui.symbols["loop"])

    def test_watch_stops_a_run(self):
        ui = make_ui(path="fib")
        keys(ui, "watch table + 16\n", curses.KEY_F5)
        self.assertFalse(ui.running)
        self.assertEqual(ui.m.rd(ui.symbols["table"] + 16, 8), 1)
        self.assertIn("watch @", screen(ui))

    def test_back_explains_the_previous_step(self):
        ui = make_ui(path="fib")
        keys(ui, "\n\n\n", curses.KEY_F7)
        self.assertEqual(ui.m.steps, 2)
        self.assertIn("explain 0x0008 mov rbx, 1", screen(ui))

    def test_calc_goes_to_the_explain_panel(self):
        ui = make_ui()
        keys(ui, "= 0x41 | 0x20\n")
        s = screen(ui)
        self.assertIn("calc  0x41 | 0x20", s)
        self.assertIn("'a'", s)

    def test_memory_view_modes(self):
        ui = make_ui()
        keys(ui, "mov qword [0], 0x1234\n", "mem 8\n")
        self.assertIn("0000000000001234", screen(ui))
        keys(ui, "mem bin\n", "mem 1\n")
        self.assertIn("00110100 00010010", screen(ui))
        keys(ui, "mem hex\n")

    def test_themes_all_build(self):
        ui = make_ui()
        for name in themes.THEMES:
            keys(ui, f"theme {name}\n")
            self.assertEqual(ui.theme, name)
            self.assertTrue(all(r in ui.c for r in themes.ROLES))

    def test_every_command_has_help(self):
        for name in COMMANDS:
            self.assertIsNotNone(helpdocs.page(name)[0], name)
        for name in helpdocs.TOPICS:
            self.assertIsNotNone(helpdocs.page(name)[0], name)

    def test_lessons_run_end_to_end(self):
        script = {"flags": {3: ["mov al, 255\n", "add al, 1\n"],
                            4: ["mov al, 127\n", "add al, 1\n"]},
                  "loops": {0: [curses.KEY_F3], 1: ["\n"] * 5, 3: [curses.KEY_F5],
                            4: ["break loop\n", curses.KEY_F5]},
                  "syscalls": {1: ["\n"] * 5, 2: ["\n"] * 12, 3: [curses.KEY_F5]}}
        ui = make_ui()
        for i, (name, _, _, steps) in enumerate(lessons.LESSONS):
            keys(ui, f"learn {i + 1}\n")
            for k, st in enumerate(steps):
                for item in script.get(name, {}).get(k, [st["try"] + "\n"]):
                    keys(ui, item)
                    if ui.lesson.step > k or ui.lesson.complete:
                        break
                self.assertTrue(ui.lesson.step > k or ui.lesson.complete, f"{name} {k + 1}")
            if ui.view == "help":
                keys(ui, "\x1b")
        self.assertTrue(ui.lesson.complete)

    def test_many_terminal_sizes_draw(self):
        for h, w in ((24, 80), (20, 60), (60, 200), (30, 100), (12, 40)):
            ui = make_ui(h, w, path="life")
            keys(ui, "\n", curses.KEY_F3, curses.KEY_F4, "\t", "jjl", "\x1b", curses.KEY_F2,
                 "\x0f", "j", "\x1b", "help\n")

    def test_every_command_and_setting_runs(self):
        ui = make_ui(path="fact")
        os.environ["VISUAL"] = "true"
        lines = ["regs", "regs dec", "regs signed", "regs hex", "set sidebar off",
                 "set sidebar on", "set map off", "set map on", "set ascii off", "set ascii",
                 "set counts off", "set trace off", "set trace on", "explain off", "explain on",
                 "explain auto", "cols 8", "cols auto", "log 3", "log 8", "set split 30",
                 "set mouse on", "set mouse off", "speed 10", "dump 0", "dump rsp, 16",
                 "syms", "counts", "peek rip", "watch rax", "watch rax", "watch 0x1f0, 8",
                 "unwatch", "break fact", "break", "break clear", "step 5", "back 2",
                 "until fact.base", "finish", "next", "reset", "= rax + [rsp]",
                 "calc 1 << 63", "mem sdec 2", "mem dec 4", "mem bin 1", "mem hex",
                 "theme", "set", "set speed", "stdin \"abc\"", "stdin @hello.asm",
                 "stdin", "stdin clear", "help", "help endian", "help nosuchthing",
                 "source", "source", "screen", "screen", "open fib", "\x1b", "learn",
                 "learn 3", "learn hint", "learn skip", "learn back", "learn quit",
                 "fill 0x150, 8, 0xAA", "cpy 0x158, 0x150, 8", "rand 0x160, 8",
                 'str 0x170, "hi\\n"', "org 0x180", "asm top: inc rax", "asm jmp top",
                 "goto 0x100", "size 0x100", "size auto", "bits 0x150", "\x1b",
                 "frobnicate", "mov rax,", "x: nop", "clear", "wipe", "load nosuch",
                 "load hello", "run 0"]
        for line in lines:
            keys(ui, line if line.startswith("\x1b") else line + "\n")
        self.assertTrue(ui.m.halted)
        self.assertNotIn("Traceback", screen(ui))

    def test_mouse_events(self):
        ui = make_ui()
        keys(ui, "set mouse on\n")
        mg = ui.geo["mem"]
        click = (0, mg["gutter"] + mg["xoff"](5), mg["data_y"] + 1, 0, curses.BUTTON1_CLICKED)
        curses.getmouse = lambda: click
        keys(ui, curses.KEY_MOUSE)
        self.assertEqual(ui.nav, mg["n"] + 5)
        curses.getmouse = lambda: (0, 3, mg["data_y"] + 1, 0, curses.BUTTON5_PRESSED)
        keys(ui, "\x1b", curses.KEY_MOUSE)
        self.assertGreater(ui.top, 0)

    def test_random_keys_never_crash(self):
        import random
        rng = random.Random(7)
        pool = list("hjklwbgG0$ qrpiW/n1+-=") + ["\n", "\t", "\x1b", "\x0f", "\x15", "\x7f"] + [
            curses.KEY_UP, curses.KEY_DOWN, curses.KEY_LEFT, curses.KEY_RIGHT, curses.KEY_PPAGE,
            curses.KEY_NPAGE, curses.KEY_RESIZE] + [getattr(curses, f"KEY_F{i}")
                                                    for i in range(1, 11)]
        cwd = os.getcwd()
        os.chdir(tempfile.mkdtemp())          # e (edit) copies examples into the cwd
        os.environ["VISUAL"] = "true"
        try:
            for h, w in ((45, 150), (24, 80)):
                ui = make_ui(h, w, path="fact")
                for _ in range(1500):
                    keys(ui, rng.choice(pool), run_limit=20000)
        finally:
            os.chdir(cwd)

    def test_decoding_random_bytes_never_crashes(self):
        import random
        rng = random.Random(3)
        m = Machine(0x100, emit=lambda *a: None)
        for _ in range(20000):
            m.mem[0:16] = rng.randbytes(16)
            ins = decode(m.mem, 0)
            if ins:
                disasm(ins, {})
            explain.inspect(m, 0)

    def test_mouse_hit_test(self):
        ui = make_ui()
        mg = ui.geo["mem"]
        y, x = mg["data_y"] + 2, mg["gutter"] + mg["xoff"](3)
        self.assertEqual(ui.hit_test(y, x), ("mem", 2 * mg["n"] + 3))

    def test_settings_persist(self):
        ui = make_ui(persist=True)
        keys(ui, "set ascii off\n", "theme amber\n")
        ui2 = make_ui(persist=True)
        self.assertFalse(ui2.settings["ascii"])
        self.assertEqual(ui2.theme, "amber")
        keys(ui2, "set reset\n")
        self.assertTrue(make_ui(persist=True).settings["ascii"])

    def test_edit_reloads_after_the_editor(self):
        d = tempfile.mkdtemp()
        prog = os.path.join(d, "t.asm")
        with open(prog, "w") as f:
            f.write("_start:\n    mov rax, 1\n    hlt\n")
        editor = os.path.join(d, "ed.sh")
        with open(editor, "w") as f:
            f.write('#!/bin/sh\nsed -i "s/mov rax, 1/mov rax, 7/" "$1"\n')
        os.chmod(editor, os.stat(editor).st_mode | stat.S_IEXEC)
        old = os.environ.get("VISUAL")
        os.environ["VISUAL"] = editor
        try:
            ui = make_ui(path=prog)
            keys(ui, "edit\n", "\n")
            self.assertEqual(ui.m.regs[0], 7)
        finally:
            if old is None:
                del os.environ["VISUAL"]
            else:
                os.environ["VISUAL"] = old


if __name__ == "__main__":
    unittest.main()
