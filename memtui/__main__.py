"""memtui: a tiny x86-64-flavored computer in your terminal.

    memtui                      blank machine: type instructions, they run
    memtui fib                  load a bundled example by name (Ctrl-O lists them)
    memtui my.asm --stdin in.txt
"""

import argparse
import locale
import os
import sys


def main(argv=None):
    locale.setlocale(locale.LC_ALL, "")
    from .themes import THEMES
    ap = argparse.ArgumentParser(prog="memtui", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("program", nargs="?", help="assembly file, or the name of an example")
    ap.add_argument("--stdin", metavar="FILE", help="file to feed the program as stdin")
    ap.add_argument("--size", type=lambda s: int(s, 0), metavar="N",
                    help="pin memory to N bytes (0x100..0x10000); default: fit each program")
    ap.add_argument("--theme", choices=list(THEMES), help="color theme for this session")
    ap.add_argument("--defaults", action="store_true",
                    help="ignore saved settings and history (and don't save any)")
    ap.add_argument("--list", action="store_true", help="list the bundled examples and exit")
    args = ap.parse_args(argv)
    if args.size is not None and not 0x100 <= args.size <= 0x10000:
        ap.error("--size must be between 0x100 and 0x10000")
    if args.list:
        from . import programs
        for it in programs.discover(cwd=os.getcwd()):
            print(f"{it.name:<14} {it.title}")
        return
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        ap.error("memtui is interactive: run it in a terminal (use --stdin FILE for input)")
    theme = args.theme or ("mono" if os.environ.get("NO_COLOR") else None)
    from .tui import start
    start(args.size, args.program, args.stdin, theme, persist=not args.defaults)


if __name__ == "__main__":
    main()
