"""Finding programs to load, and reading the description in their header.

A program describes itself in its leading comment block:

    ; fib.asm -- Fibonacci numbers in a memory table
    ;
    ; Free text, any number of lines, shown in the program picker.
    ;
    ; concepts: loops, add, memory tables
    ; try: step with Enter and watch rax/rbx leapfrog; then F5

Everything is optional. The first line's text after "name.asm --" (or ":")
is the title.
"""

import difflib
import glob
import os
import re
from dataclasses import dataclass, field

from .assembler import AsmError, assemble

EXAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "examples")
FIELDS = ("concepts", "try", "input", "level")

TEMPLATE = """\
; {name} -- what this program does, in one line
;
; A longer description: shown in the program picker (Ctrl-O).
;
; concepts: what it demonstrates
; try: what to do with it, e.g. step with Enter, then F5 to run

_start:
    mov rax, 6
    mov rbx, 7
    imul rax, rbx       ; rax = 42
    out rax             ; print it in the output pane
    hlt

; data goes after the code (or anywhere you like)
msg: db "hello", 10, 0
"""


@dataclass
class Info:
    path: str
    group: str                      # "examples", "here", "recent"
    title: str = ""
    about: list = field(default_factory=list)
    fields: dict = field(default_factory=dict)

    @property
    def name(self):
        return os.path.basename(self.path)


def parse_header(text):
    """Return (title, about lines, {field: value}) from a leading comment block."""
    title, about, fields = "", [], {}
    for i, line in enumerate(text.splitlines()):
        s = line.strip()
        if not s.startswith(";"):
            if s:
                break
            continue
        body = s.lstrip(";").strip()
        if i == 0 or (not title and not about and body):
            m = re.match(r"[\w./-]+\.asm\s*(?:--|—|:)\s*(.*)$", body)
            if m:
                title = m.group(1).strip()
                continue
            if i == 0:
                title = body
                continue
        m = re.match(r"(\w+):\s*(.*)$", body)
        if m and m.group(1).lower() in FIELDS:
            key = m.group(1).lower()
            fields[key] = (fields[key] + " " if key in fields else "") + m.group(2)
            continue
        raw = s.lstrip(";")
        if raw.startswith("   ") and body:          # indented: keep the line as it is
            about.append("  " + body)
        elif body and about and about[-1] and not about[-1].startswith("  "):
            about[-1] += " " + body                  # continue the paragraph
        else:
            about.append(body)
    while about and not about[-1]:
        about.pop()
    while about and not about[0]:
        about.pop(0)
    return title, about, fields


def info(path, group):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            head = f.read(6000)
    except OSError:
        return Info(path, group, "(unreadable)")
    title, about, fields = parse_header(head)
    return Info(path, group, title, about, fields)


def stats(path):
    """Assemble path and summarize it, for the picker preview."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            src = f.read()
    except OSError as e:
        return {"error": e.strerror}
    try:
        prog = assemble(src)
    except AsmError as e:
        return {"error": str(e), "line": e.line}
    code = sum(b - a for a, b, k in prog.regions if k == "code")
    data = sum(b - a for a, b, k in prog.regions if k == "data")
    return {"code": code, "data": data, "instructions": len(prog.line_of), "end": prog.end,
            "entry": prog.entry, "stack": prog.stack_size, "memory": prog.memory,
            "labels": len([n for n in prog.labels.values() if "." not in n]),
            "lines": len(src.splitlines())}


def _asm_files(directory):
    return sorted(glob.glob(os.path.join(directory, "*.asm")))


def discover(recent=(), cwd=None):
    """All loadable programs: bundled examples, files here (and ./asm), recent."""
    cwd = cwd or os.getcwd()
    seen, out = set(), []

    def add(path, group):
        real = os.path.realpath(path)
        if real in seen or not os.path.isfile(path):
            return
        seen.add(real)
        out.append(info(path, group))

    for p in _asm_files(EXAMPLES):
        add(p, "examples")
    for d in (cwd, os.path.join(cwd, "asm"), os.path.join(cwd, "examples")):
        for p in _asm_files(d):
            add(os.path.relpath(p, cwd) if p.startswith(cwd) else p, "here")
    for p in recent:
        add(p, "recent")
    return out


def resolve(name, cwd=None):
    """Turn what the user typed into a path: a file, a file without .asm, or the
    name of a bundled example. Raises FileNotFoundError with suggestions."""
    cwd = cwd or os.getcwd()
    name = os.path.expanduser(name.strip().strip('"').strip("'"))
    for cand in (name, name + ".asm"):
        p = cand if os.path.isabs(cand) else os.path.join(cwd, cand)
        if os.path.isfile(p):
            return cand
    for cand in (name, name + ".asm"):
        p = os.path.join(EXAMPLES, os.path.basename(cand))
        if os.path.isfile(p):
            return p
    pool = [os.path.basename(p)[:-4] for p in _asm_files(EXAMPLES) + _asm_files(cwd)]
    near = difflib.get_close_matches(os.path.basename(name).removesuffix(".asm"), pool, n=3,
                                     cutoff=0.5)
    raise FileNotFoundError(f"no such program: {name}"
                            + (f" (did you mean {', '.join(near)}?)" if near else
                               " · Ctrl-O lists what's available"))


def example_names():
    return [os.path.basename(p)[:-4] for p in _asm_files(EXAMPLES)]
