"""Neutral model for Mermaid flowcharts (flowchart/graph): parser and layout.

Independent of OOXML: `flowchart_scene.to_scene` turns the `Layout` into a `Scene`.
"""
from __future__ import annotations

import html
import re
import textwrap
from dataclasses import dataclass, field

CANVAS_WIDTH_PT = 468.0
MARGIN_PT = 24.0
CHAR_W_PT = 4.8
LINE_H_PT = 10.2
BAND_GAP_PT = 36.0
NODE_GAP_PT = 26.0


class MermaidUnsupported(Exception):
    """Syntax or diagram type outside the natively supported subset."""


@dataclass
class Node:
    id: str
    label: str
    shape: str = "rect"  # DrawingML preset (rect, roundRect, diamond, ellipse, can, hexagon …)
    lines: list[str] = field(default_factory=list)
    style: str = "accent1-soft"
    text_style: str = "DiagramText"


@dataclass
class Edge:
    source: str
    target: str
    label: str = ""
    dashed: bool = False
    back: bool = False
    thick: bool = False
    invisible: bool = False
    head: str = "none"  # marker at the source end
    tail: str = "triangle"  # marker at the target end


@dataclass
class Flowchart:
    direction: str  # TD | LR
    nodes: dict[str, Node]
    edges: list[Edge]
    warnings: list[str] = field(default_factory=list)


@dataclass
class Box:
    x: float
    y: float
    w: float
    h: float
    band: int = 0
    band_bottom: float = 0.0

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2


@dataclass
class Route:
    points: list[tuple[float, float]]
    start_site: str = ""  # top|left|bottom|right, only for straight connectors
    end_site: str = ""
    label_xy: tuple[float, float] = (0.0, 0.0)
    edge: Edge | None = None
    label_vertical: bool = False


@dataclass
class Layout:
    chart: Flowchart
    boxes: dict[str, Box]
    routes: list[Route]
    width_pt: float
    height_pt: float


def detect_kind(source: str) -> str:
    for raw in source.splitlines():
        s = raw.strip()
        if not s or s.startswith("%%"):
            continue
        first = s.split()[0].rstrip(";").casefold()
        return "flowchart" if first in {"flowchart", "graph"} else first
    return "empty"


def clean_label(text: str) -> str:
    """Plain label text: quotes, Markdown strings, <br>, entity codes and icons removed."""
    t = text.strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'":
        t = t[1:-1]
    if len(t) >= 2 and t[0] == t[-1] == "`":  # Markdown string: keep the text, drop the markup
        t = re.sub(r"(\*\*|__|\*|_)(.+?)\1", r"\2", t[1:-1], flags=re.S)
    t = re.sub(r"#(\d+|[A-Za-z]+);", lambda m: f"&#{m.group(1)};" if m.group(1).isdigit() else f"&{m.group(1)};", t)
    t = re.sub(r"\b(?:fa[bsrkl]?|fab|fas):fa-[\w-]+\s*", "", t)
    t = re.sub(r"<br\s*/?>", "\n", t, flags=re.I)
    t = html.unescape(t).replace("\xa0", " ")
    return "\n".join(re.sub(r"\s+", " ", p).strip() for p in t.splitlines()).strip()


def wrap_label(text: str, max_chars: int) -> list[str]:
    out: list[str] = []
    for raw in text.splitlines() or [text]:
        line = re.sub(r"\s+", " ", raw).strip()
        if line:
            out.extend(textwrap.wrap(line, width=max(8, max_chars), break_long_words=False,
                                     break_on_hyphens=False) or [line])
    return out or [text.strip()]


# Classic node shapes, longest delimiters first: (open, close, DrawingML preset).
_SHAPES = [
    ("(((", ")))", "ellipse"), ("((", "))", "ellipse"), ("([", "])", "flowChartTerminator"),
    ("[[", "]]", "flowChartPredefinedProcess"), ("[(", ")]", "can"), ("{{", "}}", "hexagon"),
    ("[/", "/]", "parallelogram"), ("[\\", "\\]", "parallelogram"), ("[/", "\\]", "trapezoid"),
    ("[\\", "/]", "trapezoid"), ("[", "]", "rect"), ("(", ")", "roundRect"), ("{", "}", "diamond"),
    (">", "]", "homePlate"),
]
# Mermaid 11 `A@{ shape: … }` names → DrawingML presets (closest match).
NAMED_SHAPES = {
    "rect": "rect", "proc": "rect", "process": "rect", "rectangle": "rect", "rounded": "roundRect",
    "event": "roundRect", "stadium": "flowChartTerminator", "pill": "flowChartTerminator",
    "terminal": "flowChartTerminator", "subproc": "flowChartPredefinedProcess",
    "subprocess": "flowChartPredefinedProcess", "subroutine": "flowChartPredefinedProcess",
    "fr-rect": "flowChartPredefinedProcess", "framed-rectangle": "flowChartPredefinedProcess",
    "cyl": "can", "db": "can", "database": "can", "cylinder": "can", "h-cyl": "can", "das": "can",
    "horizontal-cylinder": "can", "lin-cyl": "can", "disk": "can", "lined-cylinder": "can",
    "circle": "ellipse", "circ": "ellipse", "dbl-circ": "ellipse", "double-circle": "ellipse",
    "sm-circ": "ellipse", "small-circle": "ellipse", "start": "ellipse", "framed-circle": "ellipse",
    "stop": "ellipse", "f-circ": "ellipse", "filled-circle": "ellipse", "junction": "ellipse",
    "cross-circ": "flowChartSummingJunction", "summary": "flowChartSummingJunction",
    "crossed-circle": "flowChartSummingJunction", "odd": "homePlate", "diamond": "diamond",
    "diam": "diamond", "decision": "diamond", "question": "diamond", "hex": "hexagon", "hexagon": "hexagon",
    "prepare": "hexagon", "lean-r": "parallelogram", "lean-right": "parallelogram", "in-out": "parallelogram",
    "lean-l": "parallelogram", "lean-left": "parallelogram", "out-in": "parallelogram",
    "trap-b": "trapezoid", "trapezoid": "trapezoid", "priority": "trapezoid", "trapezoid-bottom": "trapezoid",
    "trap-t": "flowChartManualOperation", "manual": "flowChartManualOperation",
    "inv-trapezoid": "flowChartManualOperation", "trapezoid-top": "flowChartManualOperation",
    "text": "text", "notch-rect": "flowChartPunchedCard", "card": "flowChartPunchedCard",
    "notched-rectangle": "flowChartPunchedCard", "lin-rect": "flowChartPredefinedProcess",
    "lined-rectangle": "flowChartPredefinedProcess", "lined-process": "flowChartPredefinedProcess",
    "shaded-process": "flowChartPredefinedProcess", "fork": "rect", "join": "rect",
    "hourglass": "flowChartCollate", "collate": "flowChartCollate", "comment": "leftBracket",
    "brace": "leftBrace", "brace-l": "leftBrace", "brace-r": "rightBrace", "braces": "bracePair",
    "bolt": "lightningBolt", "com-link": "lightningBolt", "lightning-bolt": "lightningBolt",
    "doc": "flowChartDocument", "document": "flowChartDocument", "lin-doc": "flowChartDocument",
    "lined-document": "flowChartDocument", "tag-doc": "flowChartDocument", "tagged-document": "flowChartDocument",
    "docs": "flowChartMultidocument", "documents": "flowChartMultidocument", "st-doc": "flowChartMultidocument",
    "stacked-document": "flowChartMultidocument", "delay": "flowChartDelay", "half-rounded-rectangle": "flowChartDelay",
    "curv-trap": "flowChartDisplay", "display": "flowChartDisplay", "curved-trapezoid": "flowChartDisplay",
    "div-rect": "flowChartAlternateProcess", "div-proc": "flowChartAlternateProcess",
    "divided-rectangle": "flowChartAlternateProcess", "divided-process": "flowChartAlternateProcess",
    "tri": "triangle", "extract": "triangle", "triangle": "triangle", "flip-tri": "flowChartMerge",
    "manual-file": "flowChartMerge", "flipped-triangle": "flowChartMerge", "flag": "wave", "paper-tape": "wave",
    "bow-rect": "flowChartOnlineStorage", "stored-data": "flowChartOnlineStorage",
    "bow-tie-rectangle": "flowChartOnlineStorage", "sl-rect": "flowChartManualInput",
    "manual-input": "flowChartManualInput", "sloped-rectangle": "flowChartManualInput",
    "procs": "rect", "processes": "rect", "st-rect": "rect", "stacked-rectangle": "rect",
    "win-pane": "flowChartInternalStorage", "internal-storage": "flowChartInternalStorage",
    "window-pane": "flowChartInternalStorage", "notch-pent": "flowChartPreparation",
    "loop-limit": "flowChartPreparation", "notched-pentagon": "flowChartPreparation",
    "tag-rect": "rect", "tagged-rectangle": "rect", "tag-proc": "rect", "tagged-process": "rect",
    "datastore": "can", "data-store": "can",
}
_ID = re.compile(r"\s*([A-Za-z0-9_][\w-]*?)(?=[\s\[\(\{>@&:;]|--|==|-\.|~~|[<ox]--|$)")
_CLASS = re.compile(r":::[\w-]+")
_AT = re.compile(r"@\{(.*?)\}")
_OP = r"(?P<sh>[<ox])?(?P<body>-{2,}|={2,}|-\.+-|~{3,})(?P<eh>[>ox])?"
_EDGE_TEXT = re.compile(r"\s*(?P<sh>[<ox])?(?:--|==|-\.)\s+(?P<text>[^>|]*?)\s+"
                        r"(?P<body>-{2,}|={2,}|\.+-)(?P<eh>[>ox])?")
_EDGE = re.compile(r"\s*(?:[A-Za-z]\w*@)?" + _OP + r"(?:\|(?P<lab>[^|]*)\|)?")
_HEADS = {">": "triangle", "<": "triangle", "o": "oval", "x": "cross", None: "none"}


def _bracket(s: str, pos: int) -> tuple[str, str, int] | None:
    """Shape delimiters at ``pos`` → (preset, raw label, end)."""
    for open_, close, shape in _SHAPES:
        if not s.startswith(open_, pos):
            continue
        i, quoted = pos + len(open_), False
        while i < len(s):
            if s[i] == '"':
                quoted = not quoted
            elif not quoted and s.startswith(close, i):
                inner = s[pos + len(open_):i]
                # `[/a\]` must not be read as `[/a/]`: the closing delimiter has to be the first one.
                return shape, inner, i + len(close)
            i += 1
    return None


def _parse_node(s: str, pos: int) -> tuple[str, str, str | None, int]:
    m = _ID.match(s, pos)
    if not m:
        raise MermaidUnsupported(f"cannot read a node at `{s[pos:pos + 30]}`")
    nid, pos = m.group(1), m.end()
    shape, label = "rect", None
    if (cm := _CLASS.match(s, pos)):
        pos = cm.end()
    if (am := _AT.match(s, pos)):
        attrs = dict(re.findall(r'(\w+)\s*:\s*("[^"]*"|[^,}]+)', am.group(1)))
        name = attrs.get("shape", "rect").strip().strip('"')
        shape = NAMED_SHAPES.get(name, "rect")
        label = clean_label(attrs.get("label", f'"{nid}"').strip())
        pos = am.end()
    elif (br := _bracket(s, pos)):
        shape, raw, pos = br
        label = clean_label(raw)
    if (cm := _CLASS.match(s, pos)):
        pos = cm.end()
    return nid, shape, label, pos


def _parse_group(s: str, pos: int, touch) -> tuple[list[str], int]:
    """``A`` or ``A & B & C`` → ([ids], end)."""
    ids = []
    while True:
        nid, shape, label, pos = _parse_node(s, pos)
        touch(nid, shape, label)
        ids.append(nid)
        amp = re.compile(r"\s*&\s*").match(s, pos)
        if not amp:
            return ids, pos
        pos = amp.end()


_SKIP = ("classdef ", "class ", "style ", "linkstyle ", "click ", "direction ", "acctitle", "accdescr")


def _logical_lines(source: str) -> list[str]:
    """Strip front matter and %% comments; join quoted labels that span several lines."""
    source = re.sub(r"\A\s*---\n.*?\n---[ \t]*\n", "", source.replace("\r", ""), flags=re.S)
    source = re.sub(r"%%\{.*?\}%%", "", source, flags=re.S)
    out, cur = [], ""
    for raw in source.split("\n"):
        line = raw.strip()
        if not cur and (not line or line.startswith("%%")):
            continue
        cur = f"{cur}\n{line}" if cur else line
        if cur.count('"') % 2 == 0:
            out.append(cur)
            cur = ""
    if cur:
        out.append(cur)
    return out


def parse_flowchart(source: str) -> Flowchart:
    lines = _logical_lines(source)
    if not lines:
        raise MermaidUnsupported("empty diagram")
    head = lines[0].rstrip(";").split()
    direction = (head[1].upper() if len(head) > 1 else "TD")
    warnings: list[str] = []
    if direction in {"TB", "BT"}:
        direction = "TD"
    elif direction == "RL":
        direction = "LR"
    if direction not in {"TD", "LR"}:
        raise MermaidUnsupported(f"direction `{direction}` is not supported")
    nodes: dict[str, Node] = {}
    edges: list[Edge] = []

    def touch(nid: str, shape: str, label: str | None) -> None:
        n = nodes.setdefault(nid, Node(nid, nid))
        if label is not None:
            n.label, n.shape = label, shape

    flagged: set[str] = set()
    for line in lines[1:]:
        for stmt in re.split(r';(?=(?:[^"]*"[^"]*")*[^"]*$)', line):
            stmt = stmt.strip()
            if stmt:
                _statement(stmt, touch, edges, warnings, flagged)
    if not nodes:
        raise MermaidUnsupported("the diagram has no nodes")
    return Flowchart(direction, nodes, edges, warnings)


def _statement(line, touch, edges, warnings, flagged) -> None:
    low = line.casefold()
    if low.startswith("subgraph") or low == "end":
        if "subgraph" not in flagged:
            warnings.append("subgraph ignored (the diagram is flattened)")
            flagged.add("subgraph")
        return
    if low.startswith(_SKIP):
        return
    prev, pos = _parse_group(line, 0, touch)
    while pos < len(line):
        em = _EDGE_TEXT.match(line, pos) or _EDGE.match(line, pos)
        if not em or em.end() == pos:
            raise MermaidUnsupported(f"cannot read an edge at `{line[pos:pos + 30]}`")
        pos = em.end()
        groups = em.groupdict()
        label = clean_label(groups.get("lab") or groups.get("text") or "")
        body = em.group("body")
        heads = (_HEADS[em.group("sh")], _HEADS[em.group("eh")])
        if "cross" in heads and "cross" not in flagged:
            warnings.append("cross (x) edge ends are drawn without a marker")
            flagged.add("cross")
        heads = tuple("none" if h == "cross" else h for h in heads)
        targets, pos = _parse_group(line, pos, touch)
        for src in prev:
            for dst in targets:
                edges.append(Edge(src, dst, label, dashed="." in body, thick="=" in body,
                                  invisible="~" in body, head=heads[0], tail=heads[1]))
        prev = targets


# ----------------------------------------------------------------- layout

def _levels(fc: Flowchart) -> list[list[str]]:
    nodes, edges = fc.nodes, fc.edges
    out: dict[str, list[int]] = {n: [] for n in nodes}
    for i, e in enumerate(edges):
        out[e.source].append(i)
    seen: set[str] = set()
    stack: set[str] = set()

    def visit(n: str) -> None:
        seen.add(n)
        stack.add(n)
        for i in out[n]:
            t = edges[i].target
            if t not in seen:
                visit(t)
            elif t in stack:
                edges[i].back = True
        stack.discard(n)

    for n in nodes:
        if n not in seen:
            visit(n)
    indeg = {n: 0 for n in nodes}
    for e in edges:
        if not e.back:
            indeg[e.target] += 1
    queue = [n for n, d in indeg.items() if d == 0] or [next(iter(nodes))]
    order: list[str] = []
    deg = dict(indeg)
    while queue:
        n = queue.pop(0)
        order.append(n)
        for i in out[n]:
            if edges[i].back:
                continue
            t = edges[i].target
            deg[t] -= 1
            if deg[t] == 0:
                queue.append(t)
    order += [n for n in nodes if n not in order]
    level = {n: 0 for n in nodes}
    for n in order:
        for i in out[n]:
            if not edges[i].back:
                t = edges[i].target
                level[t] = max(level[t], level[n] + 1)
    ins = {n: 0 for n in nodes}
    outs = {n: 0 for n in nodes}
    for e in edges:
        if not e.back:
            ins[e.target] += 1
            outs[e.source] += 1
    pos = {n: i for i, n in enumerate(nodes)}
    for n, node in nodes.items():  # neutral role palette
        if node.shape == "diamond":
            node.style = "accent2-soft"
        elif ins[n] == 0:
            node.style, node.text_style = "accent1", "DiagramTextInverse"
        elif outs[n] == 0:
            node.style = "accent4-soft"
    groups: dict[int, list[str]] = {}
    for n, lv in level.items():
        groups.setdefault(lv, []).append(n)
    return [sorted(groups[k], key=pos.get) for k in sorted(groups)]


def layout_flowchart(fc: Flowchart) -> Layout:
    horizontal = fc.direction == "LR"
    levels = _levels(fc)
    area_w = CANVAS_WIDTH_PT - 2 * MARGIN_PT
    size: dict[str, tuple[float, float]] = {}
    for n in fc.nodes.values():
        n.lines = wrap_label(n.label, 16 if n.shape == "diamond" else (18 if horizontal else 24))
        wmin, wmax = (62.0, 130.0) if horizontal else (108.0, 176.0)
        w = min(wmax, max(wmin, max(len(x) for x in n.lines) * CHAR_W_PT + 26.0))
        h = max(34.0, len(n.lines) * LINE_H_PT + 18.0)
        if n.shape == "diamond":
            w, h = max(118.0, w), max(58.0, h + 8.0)
        size[n.id] = (w, h)

    boxes: dict[str, Box] = {}
    bands: list[tuple[float, float]] = []  # (top, bottom)
    y = 0.0
    if not horizontal:
        groups = [[lv] for lv in levels]  # one band per level
    else:
        groups, cur, cur_w = [], [], 0.0
        for lv in levels:
            cw = max(size[n][0] for n in lv)
            need = cw + (NODE_GAP_PT if cur else 0.0)
            if cur and cur_w + need > area_w:
                groups.append(cur)
                cur, cur_w, need = [], 0.0, cw
            cur.append(lv)
            cur_w += need
        groups.append(cur)
    for bi, band in enumerate(groups):
        cols = []  # per column: (width, stack height)
        for lv in band:
            cols.append((max(size[n][0] for n in lv), sum(size[n][1] for n in lv) + 14.0 * (len(lv) - 1)))
        if not horizontal:  # one level per band: nodes side by side
            lv = band[0]
            ws = [size[n][0] for n in lv]
            total = sum(ws) + NODE_GAP_PT * (len(ws) - 1)
            if total > area_w:
                k = (area_w - NODE_GAP_PT * (len(ws) - 1)) / sum(ws)
                ws = [max(60.0, w * k) for w in ws]
                total = sum(ws) + NODE_GAP_PT * (len(ws) - 1)
            x = max(MARGIN_PT, (CANVAS_WIDTH_PT - total) / 2)
            bh = max(size[n][1] for n in lv)
            for n, w in zip(lv, ws):
                boxes[n] = Box(x, y, w, size[n][1], bi)
                x += w + NODE_GAP_PT
        else:
            total = sum(c[0] for c in cols) + NODE_GAP_PT * (len(cols) - 1)
            x = max(MARGIN_PT, (CANVAS_WIDTH_PT - total) / 2)
            bh = max(c[1] for c in cols)
            for lv, (cw, ch) in zip(band, cols):
                yy = y + (bh - ch) / 2
                for n in lv:
                    w, h = size[n]
                    boxes[n] = Box(x + (cw - w) / 2, yy, w, h, bi)
                    yy += h + 14.0
                x += cw + NODE_GAP_PT
        bands.append((y, y + bh))
        y += bh + BAND_GAP_PT
    for b in boxes.values():
        b.band_bottom = bands[b.band][1]
    bottom = bands[-1][1]
    right_max = max(b.x + b.w for b in boxes.values())

    routes: list[Route] = []
    right_k = under_k = 0
    for e in fc.edges:
        if e.source == e.target:
            fc.warnings.append(f"self-loop on node {e.source} omitted")
            continue
        s, t = boxes[e.source], boxes[e.target]
        pts: list[tuple[float, float]]
        ss = es = ""
        if not e.back and horizontal and s.band == t.band:
            sx, tx = s.x + s.w, t.x
            if abs(s.cy - t.cy) < 1:
                pts, ss, es = [(sx, s.cy), (tx, t.cy)], "right", "left"
            else:
                xm = (sx + tx) / 2
                pts = [(sx, s.cy), (xm, s.cy), (xm, t.cy), (tx, t.cy)]
        elif not e.back:
            ym = s.band_bottom + BAND_GAP_PT / 2
            if abs(s.cx - t.cx) < 2 and abs(ym - (s.y + s.h)) < BAND_GAP_PT:
                pts, ss, es = [(s.cx, s.y + s.h), (t.cx, t.y)], "bottom", "top"
            else:
                pts = [(s.cx, s.y + s.h), (s.cx, ym), (t.cx, ym), (t.cx, t.y)]
        elif not horizontal:
            xo = right_max + 12.0 + 8.0 * right_k
            right_k += 1
            pts = [(s.x + s.w, s.cy), (xo, s.cy), (xo, t.cy), (t.x + t.w, t.cy)]
        elif t.band < s.band:
            yb = s.y + s.h + 10.0
            pts = [(s.cx, s.y + s.h), (s.cx, yb), (8.0, yb), (8.0, t.cy), (t.x, t.cy)]
        else:
            under_k += 1
            yb = bottom + 8.0 + 6.0 * under_k
            pts = [(s.cx, s.y + s.h), (s.cx, yb), (t.cx, yb), (t.cx, t.y + t.h)]
        # label: middle of the longest segment
        segs = list(zip(pts, pts[1:]))
        (x1, y1), (x2, y2) = max(segs, key=lambda p: abs(p[0][0] - p[1][0]) + abs(p[0][1] - p[1][1]))
        routes.append(Route(pts, ss, es, ((x1 + x2) / 2, (y1 + y2) / 2), e, abs(x1 - x2) < 0.3))
    height = bottom + (14.0 + 6.0 * under_k if under_k else 4.0)
    return Layout(fc, boxes, routes, CANVAS_WIDTH_PT, max(80.0, height))


def describe(fc: Flowchart) -> str:
    return "Diagram: " + "; ".join(
        f"{fc.nodes[e.source].label} → {fc.nodes[e.target].label}" for e in fc.edges)[:500]
