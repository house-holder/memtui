"""Constants and small helpers shared by the UI modules."""

SIDE_W = 46               # sidebar width: two 64-bit registers per row
MIN_LOG = 2
DEFAULT_SIZE = 0x1000     # blank machine
DEFAULT_STACK = 0x100     # when a program doesn't say (.stack)
MIN_SIZE, MAX_SIZE = 0x100, 0x10000
SPLIT_MIN_W = 100         # below this, program I/O and the console share one log
IO_KINDS = {"stdout", "stderr", "out", "exit", "exit_err"}
SPEEDS = [0, 1, 5, 10, 25, 50, 100, 150, 250, 500, 1000, 2000]   # +/- while running

REG_ROWS = [("rax", 0, "rbx", 3), ("rcx", 1, "rdx", 2), ("rsi", 6, "rdi", 7),
            ("rbp", 5, "rsp", 4), ("r8", 8, "r9", 9), ("r10", 10, "r11", 11),
            ("r12", 12, "r13", 13), ("r14", 14, "r15", 15)]
REG_ORDER = [name for row in REG_ROWS for name in (row[0], row[2])]


class CmdError(Exception):
    pass


def bin8(v):
    return f"{v >> 4:04b}.{v & 0xF:04b}"


def editor_command(path, line=None):
    """argv to edit path: $VISUAL / $EDITOR, else nano / vim / vi."""
    import os
    import shlex
    import shutil
    ed = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    argv = shlex.split(ed) if ed else None
    if not argv:
        found = next((e for e in ("nano", "vim", "vi", "micro") if shutil.which(e)), None)
        if not found:
            return None
        argv = [found]
    base = os.path.basename(argv[0])
    if line and base in ("vi", "vim", "nvim", "nano", "emacs", "emacsclient", "micro", "kak",
                         "joe", "ne", "mg", "jed"):
        argv.append(f"+{line}")
    elif line and base in ("hx", "helix"):
        return argv + [f"{path}:{line}"]
    return argv + [path]
