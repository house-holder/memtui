"""Color themes.

A theme maps *roles* (what something is: "hot" = just changed, "pc" = the
instruction at rip, "syn_reg" = a register name in source code...) to a style
spec string:

    "fg[/bg] [bold] [dim] [reverse] [underline] [italic]"

fg/bg are xterm-256 color numbers or names ("red", "gray", "default"...).
Names 0-15 follow your terminal's own palette, so the default theme respects
whatever colors your terminal already uses. On terminals with fewer colors,
256-color numbers are mapped to the nearest basic color automatically.
"""

import curses

NAMES = {"default": -1, "black": 0, "red": 1, "green": 2, "yellow": 3, "blue": 4,
         "magenta": 5, "cyan": 6, "white": 7, "gray": 8, "grey": 8}

ROLES = ["text", "dim", "hot", "warm", "cool", "label", "edit", "err", "ok", "warn", "head",
         "out", "exit", "exit_err", "pc", "bp", "cursor", "sel", "bit1", "bit0", "box", "title",
         "syn_op", "syn_reg", "syn_num", "syn_str", "syn_com", "syn_lbl", "syn_dir",
         "map_code", "map_data", "map_free", "map_stack"]

THEMES = {
    "default": {
        "about": "your terminal's own palette (the original look)",
        "bg": None, "tints": (234, 237),
        "roles": {
            "text": "default", "dim": "gray", "hot": "red bold", "warm": "yellow",
            "cool": "green", "label": "cyan", "edit": "magenta", "err": "red", "ok": "green",
            "warn": "yellow bold", "head": "blue reverse bold", "out": "yellow", "exit": "green",
            "exit_err": "red bold", "pc": "cyan reverse", "bp": "red reverse",
            "cursor": "yellow reverse", "sel": "magenta reverse bold", "bit1": "default bold",
            "bit0": "gray", "box": "gray", "title": "cyan bold", "syn_op": "cyan",
            "syn_reg": "magenta", "syn_num": "yellow", "syn_str": "green", "syn_com": "gray",
            "syn_lbl": "cyan bold", "syn_dir": "blue bold", "map_code": "cyan",
            "map_data": "green", "map_free": "gray", "map_stack": "magenta"}},
    "phosphor": {
        "about": "green CRT terminal",
        "bg": None, "tints": (233, 22),
        "roles": {
            "text": "40", "dim": "28", "hot": "157 bold", "warm": "120", "cool": "71",
            "label": "48", "edit": "114", "err": "203 bold", "ok": "84", "warn": "190 bold",
            "head": "16/40 bold", "out": "190", "exit": "84", "exit_err": "203 bold",
            "pc": "16/40", "bp": "16/203", "cursor": "16/190", "sel": "16/157 bold",
            "bit1": "157 bold", "bit0": "28", "box": "28", "title": "48 bold", "syn_op": "48",
            "syn_reg": "120", "syn_num": "190", "syn_str": "84", "syn_com": "28",
            "syn_lbl": "157 bold", "syn_dir": "71", "map_code": "48", "map_data": "84",
            "map_free": "28", "map_stack": "120"}},
    "amber": {
        "about": "amber monochrome monitor",
        "bg": None, "tints": (233, 52),
        "roles": {
            "text": "214", "dim": "94", "hot": "229 bold", "warm": "220", "cool": "172",
            "label": "215", "edit": "180", "err": "196 bold", "ok": "179", "warn": "226 bold",
            "head": "16/214 bold", "out": "222", "exit": "179", "exit_err": "196 bold",
            "pc": "16/214", "bp": "16/196", "cursor": "16/226", "sel": "16/229 bold",
            "bit1": "229 bold", "bit0": "94", "box": "94", "title": "215 bold",
            "syn_op": "215", "syn_reg": "180", "syn_num": "229", "syn_str": "179",
            "syn_com": "94", "syn_lbl": "222 bold", "syn_dir": "172", "map_code": "215",
            "map_data": "179", "map_free": "94", "map_stack": "180"}},
    "ocean": {
        "about": "cool blues and cyans",
        "bg": None, "tints": (234, 17),
        "roles": {
            "text": "default", "dim": "60", "hot": "51 bold", "warm": "45", "cool": "32",
            "label": "39", "edit": "141", "err": "203 bold", "ok": "79", "warn": "221 bold",
            "head": "255/24 bold", "out": "117", "exit": "79", "exit_err": "203 bold",
            "pc": "16/45", "bp": "16/203", "cursor": "16/221", "sel": "16/141 bold",
            "bit1": "195 bold", "bit0": "60", "box": "24", "title": "39 bold", "syn_op": "39",
            "syn_reg": "141", "syn_num": "117", "syn_str": "79", "syn_com": "60",
            "syn_lbl": "45 bold", "syn_dir": "75", "map_code": "39", "map_data": "79",
            "map_free": "60", "map_stack": "141"}},
    "solarized": {
        "about": "solarized dark accents",
        "bg": None, "tints": (235, 236),
        "roles": {
            "text": "246", "dim": "240", "hot": "160 bold", "warm": "136", "cool": "64",
            "label": "37", "edit": "125", "err": "160 bold", "ok": "64", "warn": "136 bold",
            "head": "230/33 bold", "out": "136", "exit": "64", "exit_err": "160 bold",
            "pc": "234/37", "bp": "234/160", "cursor": "234/136", "sel": "234/125 bold",
            "bit1": "230 bold", "bit0": "240", "box": "240", "title": "33 bold",
            "syn_op": "33", "syn_reg": "125", "syn_num": "37", "syn_str": "64", "syn_com": "240",
            "syn_lbl": "166 bold", "syn_dir": "61", "map_code": "33", "map_data": "64",
            "map_free": "240", "map_stack": "125"}},
    "paper": {
        "about": "light background, dark ink",
        "bg": 255, "tints": (254, 252),
        "roles": {
            "text": "235", "dim": "246", "hot": "160 bold", "warm": "130", "cool": "28",
            "label": "25", "edit": "90", "err": "160 bold", "ok": "28", "warn": "130 bold",
            "head": "255/25 bold", "out": "130", "exit": "28", "exit_err": "160 bold",
            "pc": "255/25", "bp": "255/160", "cursor": "16/221", "sel": "255/90 bold",
            "bit1": "16 bold", "bit0": "248", "box": "248", "title": "25 bold", "syn_op": "25",
            "syn_reg": "90", "syn_num": "130", "syn_str": "28", "syn_com": "246",
            "syn_lbl": "25 bold", "syn_dir": "30", "map_code": "25", "map_data": "28",
            "map_free": "250", "map_stack": "90"}},
    "colorblind": {
        "about": "Okabe-Ito palette: no red/green distinctions",
        "bg": None, "tints": (234, 237),
        "roles": {
            "text": "default", "dim": "244", "hot": "214 bold", "warm": "227", "cool": "117",
            "label": "75", "edit": "140", "err": "166 bold underline", "ok": "36",
            "warn": "227 bold", "head": "16/117 bold", "out": "227", "exit": "36",
            "exit_err": "166 bold", "pc": "16/75", "bp": "16/166", "cursor": "16/227",
            "sel": "16/175 bold", "bit1": "231 bold", "bit0": "244", "box": "244",
            "title": "75 bold", "syn_op": "75", "syn_reg": "175", "syn_num": "227",
            "syn_str": "36", "syn_com": "244", "syn_lbl": "117 bold", "syn_dir": "140",
            "map_code": "75", "map_data": "36", "map_free": "244", "map_stack": "175"}},
    "mono": {
        "about": "no color at all: bold/dim/underline/reverse only (also NO_COLOR)",
        "bg": None, "tints": None,
        "roles": {
            "text": "", "dim": "dim", "hot": "bold underline", "warm": "bold", "cool": "underline",
            "label": "bold", "edit": "", "err": "bold underline", "ok": "", "warn": "bold",
            "head": "reverse bold", "out": "", "exit": "", "exit_err": "bold", "pc": "reverse",
            "bp": "reverse underline", "cursor": "reverse bold", "sel": "reverse bold",
            "bit1": "bold", "bit0": "dim", "box": "dim", "title": "bold", "syn_op": "bold",
            "syn_reg": "", "syn_num": "", "syn_str": "", "syn_com": "dim",
            "syn_lbl": "bold underline", "syn_dir": "bold", "map_code": "bold", "map_data": "",
            "map_free": "dim", "map_stack": "underline"}},
}

ATTRS = {"bold": curses.A_BOLD, "dim": curses.A_DIM, "reverse": curses.A_REVERSE,
         "underline": curses.A_UNDERLINE, "italic": getattr(curses, "A_ITALIC", 0)}

# xterm's default RGB for the 16 basic colors (used to map 256-color numbers down)
BASIC16 = [(0, 0, 0), (205, 0, 0), (0, 205, 0), (205, 205, 0), (0, 0, 238), (205, 0, 205),
           (0, 205, 205), (229, 229, 229), (127, 127, 127), (255, 0, 0), (0, 255, 0),
           (255, 255, 0), (92, 92, 255), (255, 0, 255), (0, 255, 255), (255, 255, 255)]


def rgb256(i):
    if i < 16:
        return BASIC16[i]
    if i < 232:
        i -= 16
        levels = (0, 95, 135, 175, 215, 255)
        return levels[i // 36], levels[(i // 6) % 6], levels[i % 6]
    v = 8 + (i - 232) * 10
    return v, v, v


def nearest(i, n):
    """Closest of the first n palette colors to xterm color i."""
    r, g, b = rgb256(i)
    return min(range(n), key=lambda k: (BASIC16[k][0] - r) ** 2 + (BASIC16[k][1] - g) ** 2
               + (BASIC16[k][2] - b) ** 2)


def parse(spec):
    """'214/16 bold' -> (fg, bg or None, attrs)."""
    fg, bg, attrs = -1, None, 0
    for word in spec.split():
        if word in ATTRS:
            attrs |= ATTRS[word]
            continue
        f, _, b = word.partition("/")
        fg = NAMES[f] if f in NAMES else int(f)
        if b:
            bg = NAMES[b] if b in NAMES else int(b)
    return fg, bg, attrs


class Palette(dict):
    """role -> curses attribute, plus 'tint_free'/'tint_used' sub-palettes for the
    stack region (or None) and 'screen' colors for the program's terminal."""


def build(name):
    """Initialise color pairs for a theme; returns a Palette. Call after
    curses.start_color()."""
    theme = THEMES.get(name, THEMES["default"])
    colors = curses.COLORS if curses.has_colors() else 0
    if colors < 8:
        theme = THEMES["mono"]
    pairs, nxt = {}, [1]

    def color(c):
        if c is None or c < 0:
            return -1
        if colors >= 256 or c < min(colors, 16):
            return c
        return nearest(c, 16 if colors >= 16 else 8)

    theme_bg = color(theme["bg"]) if theme["bg"] is not None else -1

    def attr(spec, bg_override=None):
        fg, bg, a = parse(spec)
        if colors < 8:
            return a
        if colors < 16 and fg in range(8, 16):       # bright colors -> bold basic
            fg, a = fg - 8, a | (curses.A_DIM if fg == 8 else curses.A_BOLD)
            if fg == 0:
                fg = 7
        fg = color(fg)
        bg = color(bg) if bg is not None else (bg_override if bg_override is not None
                                                else theme_bg)
        if fg == -1 and bg == -1:
            return a
        key = (fg, bg)
        if key not in pairs:
            if nxt[0] >= curses.COLOR_PAIRS:
                return a
            curses.init_pair(nxt[0], fg, bg)
            pairs[key] = nxt[0]
            nxt[0] += 1
        return curses.color_pair(pairs[key]) | a

    pal = Palette()
    for role in ROLES:
        pal[role] = attr(theme["roles"].get(role, ""))
    pal[""] = pal["text"]
    pal["tint_free"] = pal["tint_used"] = None
    if theme["tints"] and colors >= 256:
        for key, tint in zip(("tint_free", "tint_used"), theme["tints"]):
            sub = {role: attr(theme["roles"].get(role, ""), bg_override=tint)
                   for role in ROLES}
            sub[""] = sub["text"]
            pal[key] = sub
    pal["screen"] = [attr(str(i)) for i in range(8)] if colors >= 8 else [0] * 8
    pal["background"] = attr(theme["roles"]["text"]) if theme["bg"] is not None else 0
    pal["name"] = name if name in THEMES and colors >= 8 else "mono"
    return pal
