"""Terminal colours in a notebook's outputs as Quarto shows them: ansi_up's HTML with
classes (``ansi-red-fg``, ``ansi-bold``), as Quarto's jupyter engine writes it
(core/ansi-colors.ts in Quarto, which uses ansi_up 6)."""

from __future__ import annotations

import html
import re

_COLOURS = ("black", "red", "green", "yellow", "blue", "magenta", "cyan", "white")
# a colour: its class's stem, or None for a true colour (its rgb in a style)
_Colour = tuple[str | None, tuple[int, int, int]]

_NORMAL: list[_Colour] = [
    (f"ansi-{n}", rgb)
    for n, rgb in zip(_COLOURS, [(0, 0, 0), (187, 0, 0), (0, 187, 0), (187, 187, 0), (0, 0, 187), (187, 0, 187), (0, 187, 187), (255, 255, 255)])
]
_BRIGHT: list[_Colour] = [
    (f"ansi-bright-{n}", rgb)
    for n, rgb in zip(_COLOURS, [(85, 85, 85), (255, 85, 85), (0, 255, 0), (255, 255, 85), (85, 85, 255), (255, 85, 255), (85, 255, 255), (255, 255, 255)])
]
_LEVELS = (0, 95, 135, 175, 215, 255)
_PALETTE: list[_Colour] = (
    _NORMAL
    + _BRIGHT
    + [(None, (r, g, b)) for r in _LEVELS for g in _LEVELS for b in _LEVELS]
    + [(None, (8 + 10 * i,) * 3) for i in range(24)]  # type: ignore[misc]
)

_SGR_PRESENT = re.compile(r"\x1b\[\d+(?:;\d+)*m")
_CSI = re.compile(r"\x1b\[(?:([\x3c-\x3f]?)([\d;]*)([\x20-\x2f]?[\x40-\x7e])|[\x20-\x7e]*([\x00-\x1f:]))")
_OSC_URL = re.compile(
    r"\x1b\]8;[\x20-\x3a\x3c-\x7e]*;([\x21-\x7e]{0,512})(?:\x1b\\|\x07)([\x20-\x7e]+)\x1b\]8;;(?:\x1b\\|\x07)"
)
# what Quarto strips from output it shows as text
_ANSI = re.compile(
    "[\u001b\u009b][\\[\\]()#;?]*(?:(?:(?:(?:;[-a-zA-Z\\d\\/#&.:=?%@~_]+)*|[a-zA-Z\\d]+(?:;[-a-zA-Z\\d\\/#&.:=?%@~_]*)*)?\u0007)"
    "|(?:(?:\\d{1,4}(?:;\\d{0,4})*)?[\\dA-PR-TXZcf-nq-uy=><~]))"
)


def has_ansi(text: str) -> bool:
    return bool(_SGR_PRESENT.search(text))


def strip_ansi(text: str) -> str:
    return _ANSI.sub("", text)


def to_html(text: str) -> str:
    """The text as HTML: escaped, its coloured runs ``<span class="ansi-…-fg">``."""
    bold = faint = italic = underline = False
    fg: _Colour | None = None
    bg: _Colour | None = None
    out: list[str] = []

    def run(txt: str) -> str:
        txt = html.escape(txt, quote=False)
        if not (bold or italic or underline or fg or bg):
            return txt
        styles, classes = [], []
        # (a bold run's style becomes Quarto's ansi-bold class)
        if faint:
            styles.append("opacity:0.7")
        if italic:
            styles.append("font-style:italic")
        if underline:
            styles.append("text-decoration:underline")
        for colour, side, prop in ((fg, "fg", "color"), (bg, "bg", "background-color")):
            if colour is None:
                continue
            if colour[0] is not None:
                classes.append(f"{colour[0]}-{side}")
            else:
                styles.append(f"{prop}:rgb({','.join(map(str, colour[1]))})")
        if bold:
            if styles:
                styles.insert(0, "font-weight:bold")
            else:
                classes.append("ansi-bold")
        attrs = (f' style="{";".join(styles)}"' if styles else "") + (f' class="{" ".join(classes)}"' if classes else "")
        return f"<span{attrs}>{txt}</span>"

    i, n = 0, len(text)
    while i < n:
        esc = text.find("\x1b", i)
        if esc == -1:
            out.append(run(text[i:]))
            break
        if esc > i:
            out.append(run(text[i:esc]))
            i = esc
            continue
        if n - i < 3:
            break
        nxt = text[i + 1]
        if nxt == "[":
            m = _CSI.match(text, i)
            if m is None:
                break
            if m.group(4) is not None:
                i += 1
                continue
            i = m.end()
            if m.group(1) or m.group(3) != "m":
                continue
            cmds = m.group(2).split(";")
            while cmds:
                cmd = cmds.pop(0)
                num = int(cmd) if cmd.isdigit() else 0
                if num == 0:
                    fg = bg = None
                    bold = faint = italic = underline = False
                elif num == 1:
                    bold = True
                elif num == 2:
                    faint = True
                elif num == 3:
                    italic = True
                elif num == 4:
                    underline = True
                elif num == 21:
                    bold = False
                elif num == 22:
                    faint = bold = False
                elif num == 23:
                    italic = False
                elif num == 24:
                    underline = False
                elif num == 39:
                    fg = None
                elif num == 49:
                    bg = None
                elif 30 <= num < 38:
                    fg = _NORMAL[num - 30]
                elif 40 <= num < 48:
                    bg = _NORMAL[num - 40]
                elif 90 <= num < 98:
                    fg = _BRIGHT[num - 90]
                elif 100 <= num < 108:
                    bg = _BRIGHT[num - 100]
                elif num in (38, 48) and cmds:
                    mode = cmds.pop(0)
                    colour: _Colour | None = None
                    if mode == "5" and cmds:
                        index = int(cmds.pop(0) or -1)
                        colour = _PALETTE[index] if 0 <= index <= 255 else None
                    if mode == "2" and len(cmds) > 2:
                        r, g, b = (int(cmds.pop(0) or -1) for _ in range(3))
                        colour = (None, (r, g, b)) if all(0 <= c <= 255 for c in (r, g, b)) else None
                    if colour is not None:
                        fg, bg = (colour, bg) if num == 38 else (fg, colour)
        elif nxt == "]":
            m = _OSC_URL.match(text, i)
            if m is None:
                i += 1
                continue
            i = m.end()
            url, label = m.group(1), m.group(2)
            if url.split(":")[0] in ("http", "https"):
                out.append(f'<a href="{html.escape(url)}">{html.escape(label, quote=False)}</a>')
        elif nxt == "(":
            i += 3
        else:
            i += 1
    return "".join(out)


def block(html_text: str) -> str:
    """The Markdown Quarto writes for output with colours."""
    return f"::: {{.ansi-escaped-output}}\n```{{=html}}\n<pre>{html_text}</pre>\n```\n:::"
