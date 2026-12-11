"""Neutral diagram scene: vector primitives in points, independent of OOXML.

Layouts (`flowchart_scene.py`, `sequence.py`, `gitgraph.py`) produce a `Scene`; emitters
(`scene_docx.py`, `scene_pptx.py`, `svg.py`) draw it. Coordinates are typographic points,
origin top-left, y pointing down. The order of `Scene.items` is the drawing order (first
item at the back).

Colours are theme colours only (`Paint`), so diagrams follow the document theme.
"""
from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass, field, replace


@dataclass(frozen=True)
class Paint:
    """Theme colour. `tint`/`shade`/`alpha` are percentages 1..100 (as in DrawingML).

    `tint=20` means 20% colour + 80% white; `shade=75` means 75% colour + 25% black.
    """
    scheme: str  # dk1 | lt1 | dk2 | lt2 | accent1..accent6
    tint: int | None = None
    shade: int | None = None
    alpha: int | None = None


INK = Paint("dk1")
PAPER = Paint("lt1")
MUTED = Paint("dk1", tint=60)
HAIRLINE = Paint("dk1", tint=35)


@dataclass(frozen=True)
class Profile:
    """Rendering target. Layouts never exceed `max_width` and aim for `max_height`."""
    name: str
    max_width: float
    max_height: float
    font: float  # base text size, in points


DOC = Profile("docx", 468.0, 600.0, 8.5)
SLIDE = Profile("pptx", 619.0, 236.0, 11.0)


@dataclass
class Text:
    lines: list[str]
    size: float = 8.5
    bold: bool = False
    italic: bool = False
    mono: bool = False
    color: Paint = INK
    align: str = "ctr"  # l | ctr | r
    anchor: str = "ctr"  # t | ctr | b
    inset: float = 2.0  # inner margin, in points, on every side


# Common DrawingML presets (any preset name is accepted; the SVG preview draws these exactly).
GEOMS = frozenset({"rect", "roundRect", "ellipse", "diamond", "flowChartTerminator", "homePlate",
                   "foldedCorner", "can", "triangle"})
DASHES = frozenset({"solid", "dash", "sysDash", "sysDot", "lgDash"})
ENDS = frozenset({"none", "triangle", "arrow", "stealth", "oval", "diamond"})


@dataclass
class Shape:
    """Preset shape, optionally with text. No `fill`/`line` = transparent / no outline."""
    x: float
    y: float
    w: float
    h: float
    geom: str = "rect"
    fill: Paint | None = None
    line: Paint | None = None
    line_w: float = 1.0
    dash: str = "solid"
    text: Text | None = None
    name: str = ""
    adj: dict[str, int] = field(default_factory=dict)  # ghidaje avLst, ex. {"adj": 50000}
    key: str = ""  # id used to glue connectors (Line.start/end)


@dataclass
class Line:
    """Straight segment from (x1, y1) to (x2, y2). `head` is the (x1, y1) end, `tail` the (x2, y2) end."""
    x1: float
    y1: float
    x2: float
    y2: float
    color: Paint = INK
    width: float = 1.25
    dash: str = "solid"
    head: str = "none"
    tail: str = "none"
    name: str = ""
    start: tuple[str, int] | None = None  # (Shape.key, site 0=top 1=left 2=bottom 3=right)
    end: tuple[str, int] | None = None


@dataclass
class Path:
    """Free path. Commands with absolute scene coordinates:
    ("M", x, y), ("L", x, y), ("C", x1, y1, x2, y2, x, y) (Bézier cubic), ("Z",)."""
    commands: list[tuple]
    color: Paint | None = INK
    width: float = 1.25
    dash: str = "solid"
    fill: Paint | None = None
    head: str = "none"  # at the first point
    tail: str = "none"  # at the last point
    name: str = ""

    def points(self) -> list[tuple[float, float]]:
        pts = []
        for c in self.commands:
            pts.extend(zip(c[1::2], c[2::2]))
        return pts


@dataclass
class Scene:
    kind: str  # sequence | gitgraph
    width_pt: float
    height_pt: float
    items: list = field(default_factory=list)  # Shape | Line | Path
    descr: str = ""  # text alternativ (accesibilitate), max. ~500 caractere
    warnings: list[str] = field(default_factory=list)

    def centered(self, width_pt: float) -> "Scene":
        """Copy with width `width_pt`, drawing centred horizontally (the scene itself is unchanged)."""
        dx = (width_pt - self.width_pt) / 2
        if dx <= 0:
            return self
        items = []
        for it in self.items:
            if isinstance(it, Shape):
                it = replace(it, x=it.x + dx)
            elif isinstance(it, Line):
                it = replace(it, x1=it.x1 + dx, x2=it.x2 + dx)
            else:
                it = replace(it, commands=[(c[0], *(v + dx if i % 2 == 0 else v for i, v in enumerate(c[1:])))
                                           for c in it.commands])
            items.append(it)
        return replace(self, width_pt=width_pt, items=items)

    def validate(self) -> None:
        """Contract checks; emitters may assume a valid scene."""
        assert self.width_pt > 0 and self.height_pt > 0
        keys = set()
        for it in self.items:
            if isinstance(it, Shape):
                assert re.fullmatch(r"[a-z][A-Za-z0-9]*", it.geom), it.geom  # any DrawingML preset
                assert it.dash in DASHES and it.w > 0 and it.h > 0, it
                assert -0.5 <= it.x and it.x + it.w <= self.width_pt + 0.5, f"outside the scene on x: {it.name}"
                assert -0.5 <= it.y and it.y + it.h <= self.height_pt + 0.5, f"outside the scene on y: {it.name}"
                if it.key:
                    assert it.key not in keys, it.key
                    keys.add(it.key)
                if it.text:
                    assert it.text.align in {"l", "ctr", "r"} and it.text.anchor in {"t", "ctr", "b"}
            elif isinstance(it, Line):
                assert it.dash in DASHES and it.head in ENDS and it.tail in ENDS, it
                assert (it.x1, it.y1) != (it.x2, it.y2), f"zero-length line: {it.name}"
            elif isinstance(it, Path):
                assert it.commands and it.commands[0][0] == "M", it
                assert it.dash in DASHES and it.head in ENDS and it.tail in ENDS, it
            else:
                raise AssertionError(f"element necunoscut: {it!r}")
        for it in self.items:
            if isinstance(it, Line):
                for glue in (it.start, it.end):
                    assert glue is None or (glue[0] in keys and glue[1] in (0, 1, 2, 3)), glue


# ------------------------------------------------------------ text measurement
# Approximate advance widths (fractions of an em), generous for common sans fonts. No font engine.
_NARROW = set("iljI.,:;'|!`")
_SEMI = set("ftr()[]{}-\"/\\* ")
_WIDE = set("mwMW@%")


def char_width(ch: str, mono: bool = False) -> float:
    if mono:
        return 0.60
    if ch in _NARROW:
        return 0.27
    if ch in _SEMI:
        return 0.36
    if ch in _WIDE:
        return 0.86
    if ch.isupper():
        return 0.66
    if ch.isdigit():
        return 0.58
    return 0.54


def text_width(text: str, size: float, bold: bool = False, mono: bool = False) -> float:
    """Estimated width of one line, in points."""
    return sum(char_width(c, mono) for c in text) * size * (1.06 if bold and not mono else 1.0)


def wrap_text(text: str, size: float, max_width: float, bold: bool = False, mono: bool = False) -> list[str]:
    """Word-wrap so that every line fits in `max_width` points."""
    out: list[str] = []
    for raw in text.splitlines() or [text]:
        line = re.sub(r"\s+", " ", raw).strip()
        if not line:
            continue
        cur = ""
        for word in line.split(" "):
            trial = f"{cur} {word}".strip()
            if cur and text_width(trial, size, bold, mono) > max_width:
                out.append(cur)
                cur = word
            else:
                cur = trial
        out.append(cur)
    return out or [text.strip()]


def line_height(size: float) -> float:
    return size * 1.22


def text_block(lines: list[str], size: float, bold: bool = False, mono: bool = False) -> tuple[float, float]:
    """(width, height) of a block of lines, without margins."""
    return max((text_width(x, size, bold, mono) for x in lines), default=0.0), len(lines) * line_height(size)


def shorten(text: str, limit: int = 500) -> str:
    return textwrap.shorten(text, limit, placeholder="…") if len(text) > limit else text
