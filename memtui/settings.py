"""User settings with defaults, validation and persistence.

Settings live in $XDG_CONFIG_HOME/memtui/settings.json (~/.config/...);
console history and recent files in $XDG_STATE_HOME/memtui/ (~/.local/state/...).
Nothing is written until something changes, and write errors are ignored
(a read-only home just means nothing is remembered).
"""

import json
import os

from .themes import THEMES

ON, OFF = ("on", "true", "yes", "1"), ("off", "false", "no", "0")

# name: (default, choices | bool | (min, max), description)
SPEC = {
    "theme": ("default", list(THEMES), "color scheme (F6 cycles through them)"),
    "mem": ("hex", ["hex", "dec", "sdec", "bin"],
            "memory cells as hex, decimal, signed decimal, or binary"),
    "group": (1, [1, 2, 4, 8], "bytes per memory cell: 2/4/8 read little-endian words/dwords/qwords"),
    "ascii": (True, bool, "ASCII column beside the memory view"),
    "map": (True, bool, "memory map bar: code, data, free space, stack"),
    "explain": ("auto", ["auto", "on", "off"],
                "explain panel (F4): what the last instruction did, bit by bit"),
    "sidebar": ("auto", ["auto", "on", "off"], "registers / stack / code sidebar"),
    "regs": ("hex", ["hex", "dec", "signed"], "register display (dec/signed: one per line)"),
    "split": (50, (20, 80), "console vs program-output split, percent (Ctrl+←/→)"),
    "speed": (150, (0, 5000), "run delay in ms per step; 0 = flat out"),
    "cols": (0, (0, 256), "bytes per memory row; 0 = as many as fit"),
    "log": (8, (2, 60), "height of the console area (Ctrl+↑/↓)"),
    "counts": (True, bool, "show how many times each instruction ran"),
    "trace": (True, bool, "log one line per manual step"),
    "mouse": (False, bool, "mouse: wheel scrolls, click picks a byte or line"),
    "history": (True, bool, "remember console history between sessions"),
}


def _dir(env, fallback):
    return os.path.join(os.environ.get(env) or os.path.expanduser(fallback), "memtui")


def config_dir():
    return _dir("XDG_CONFIG_HOME", "~/.config")


def state_dir():
    return _dir("XDG_STATE_HOME", "~/.local/state")


def parse_value(name, text):
    """Validate text for setting name; returns the typed value or raises ValueError."""
    default, kind, _ = SPEC[name]
    t = str(text).strip().lower()
    if kind is bool:
        if t in ON:
            return True
        if t in OFF:
            return False
        raise ValueError(f"{name}: on or off")
    if isinstance(kind, tuple):
        try:
            v = int(t, 0)
        except ValueError:
            raise ValueError(f"{name}: a number {kind[0]}..{kind[1]}") from None
        if not kind[0] <= v <= kind[1]:
            raise ValueError(f"{name}: {kind[0]}..{kind[1]}")
        return v
    if isinstance(default, int):
        try:
            v = int(t, 0)
        except ValueError:
            v = None
        if v not in kind:
            raise ValueError(f"{name}: one of {', '.join(map(str, kind))}")
        return v
    matches = [c for c in kind if c == t] or [c for c in kind if c.startswith(t)]
    if len(matches) != 1:
        raise ValueError(f"{name}: one of {', '.join(kind)}")
    return matches[0]


def show(name, value):
    if SPEC[name][1] is bool:
        return "on" if value else "off"
    return str(value)


def choices(name):
    _, kind, _ = SPEC[name]
    if kind is bool:
        return ["on", "off"]
    if isinstance(kind, tuple):
        return [f"{kind[0]}..{kind[1]}"]
    return [str(c) for c in kind]


class Settings(dict):
    def __init__(self, persist=True):
        super().__init__({k: v[0] for k, v in SPEC.items()})
        self.persist = persist
        self.path = os.path.join(config_dir(), "settings.json")
        self.first_run = not os.path.exists(self.path)
        if persist and not self.first_run:
            try:
                with open(self.path) as f:
                    saved = json.load(f)
                for k, v in saved.items():
                    if k in SPEC:
                        try:
                            self[k] = parse_value(k, show(k, v) if isinstance(v, bool) else v)
                        except ValueError:
                            pass
            except (OSError, ValueError):
                pass

    def set(self, name, value):
        self[name] = value
        self.save()

    def save(self):
        if not self.persist:
            return
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            changed = {k: v for k, v in self.items() if v != SPEC[k][0]}
            tmp = self.path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(changed, f, indent=1, sort_keys=True)
            os.replace(tmp, self.path)
            self.first_run = False
        except OSError:
            pass


class State:
    """Console history and recently loaded files."""

    MAX_HISTORY, MAX_RECENT = 1000, 12

    def __init__(self, persist=True):
        self.persist = persist
        self.dir = state_dir()
        self.history, self.recent = [], []
        if not persist:
            return
        try:
            with open(os.path.join(self.dir, "history"), encoding="utf-8") as f:
                self.history = [ln.rstrip("\n") for ln in f if ln.strip()][-self.MAX_HISTORY:]
        except OSError:
            pass
        try:
            with open(os.path.join(self.dir, "recent.json")) as f:
                self.recent = [p for p in json.load(f) if isinstance(p, str)][:self.MAX_RECENT]
        except (OSError, ValueError):
            pass

    def _write(self, name, text, mode="w"):
        if not self.persist:
            return
        try:
            os.makedirs(self.dir, exist_ok=True)
            with open(os.path.join(self.dir, name), mode, encoding="utf-8") as f:
                f.write(text)
        except OSError:
            pass

    def add_history(self, line, save=True):
        self.history.append(line)
        if save:
            self._write("history", line.replace("\n", " ") + "\n", "a")

    def compact(self):
        """Rewrite the history file keeping only the newest entries."""
        if len(self.history) > self.MAX_HISTORY:
            self.history = self.history[-self.MAX_HISTORY:]
            self._write("history", "".join(h + "\n" for h in self.history))

    def add_recent(self, path):
        path = os.path.abspath(path)
        self.recent = [path] + [p for p in self.recent if p != path]
        self.recent = self.recent[:self.MAX_RECENT]
        self._write("recent.json", json.dumps(self.recent, indent=1))
