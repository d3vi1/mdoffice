"""Flowchart :class:`~mermaid_ooxml.flowchart.Layout` → :class:`~mermaid_ooxml.scene.Scene`.

All diagram types share the scene emitters (Word canvas, PowerPoint group, SVG preview),
so a flowchart is converted to the same vector primitives as sequence and git graphs.
"""
from __future__ import annotations

from dataclasses import replace

from .flowchart import Layout, describe
from .scene import INK, PAPER, Line, Paint, Path, Profile, Scene, Shape, Text  # noqa: F401

NODE_FONT = 8.5
LABEL_FONT = 7.5
# Presets whose connection sites are, in order, top/left/bottom/right (safe for connector glue).
GLUE = {"rect", "roundRect", "diamond", "ellipse", "can", "triangle", "flowChartTerminator",
        "flowChartPredefinedProcess", "flowChartAlternateProcess"}
# Role palette (theme slots only): start = solid accent1, decision = accent2, end = accent4.
FILLS = {
    "accent1": (Paint("accent1"), Paint("accent1", shade=80), PAPER),
    "accent1-soft": (Paint("accent1", tint=22), Paint("accent1"), INK),
    "accent2-soft": (Paint("accent2", tint=30), Paint("accent2"), INK),
    "accent4-soft": (Paint("accent4", tint=30), Paint("accent4"), INK),
}
EDGE = Paint("accent1")
SITE = {"top": 0, "left": 1, "bottom": 2, "right": 3}


def to_scene(layout: Layout, profile: Profile | None = None) -> Scene:
    """Vector scene for a laid-out flowchart; coordinates stay in layout points."""
    fc = layout.chart
    items: list = []
    for route in layout.routes:
        edge, pts = route.edge, route.points
        if edge.invisible:
            continue
        dash = "dash" if edge.dashed else "solid"
        width = 3.0 if edge.thick else 1.5
        name = f"Edge {edge.source} -> {edge.target}"
        if len(pts) == 2 and route.start_site and route.end_site:
            (x1, y1), (x2, y2) = pts
            glue = (fc.nodes[edge.source].shape in GLUE and fc.nodes[edge.target].shape in GLUE)
            items.append(Line(x1, y1, x2, y2, EDGE, width, dash, head=edge.head, tail=edge.tail, name=name,
                              start=(f"n:{edge.source}", SITE[route.start_site]) if glue else None,
                              end=(f"n:{edge.target}", SITE[route.end_site]) if glue else None))
        else:
            cmds = [("M", *pts[0])] + [("L", *p) for p in pts[1:]]
            items.append(Path(cmds, EDGE, width, dash, head=edge.head, tail=edge.tail, name=name))
    for nid, box in layout.boxes.items():
        node = fc.nodes[nid]
        fill, line, ink = FILLS.get(node.style, FILLS["accent1-soft"])
        if node.text_style == "DiagramTextInverse":
            ink = PAPER
        geom = node.shape
        if geom == "text":
            geom, fill, line, ink = "rect", None, None, INK
        items.append(Shape(box.x, box.y, box.w, box.h, geom, fill, line, 1.0,
                           text=Text(list(node.lines), NODE_FONT, color=ink), name=node.label[:255],
                           key=f"n:{nid}"))
    for route in layout.routes:
        label = route.edge.label
        if not label:
            continue
        width = max(25.0, len(label) * 4.4 + 10.0)
        lx, ly = route.label_xy
        if route.start_site == "right" and len(route.points) == 2:
            # The gap between side-by-side nodes is narrower than most labels: lift it above them.
            ly = min(layout.boxes[route.edge.source].y, layout.boxes[route.edge.target].y) - 2
        x = lx - width / 2 - (width / 2 + 3 if route.label_vertical else 0)
        items.append(Shape(x, ly - 13.0, width, 12.0, "rect",
                           text=Text([label], LABEL_FONT, italic=True, color=INK, inset=0.5),
                           name=f"Label {label}"[:255]))
    scene = Scene("flowchart", layout.width_pt, layout.height_pt, items, describe(fc), list(fc.warnings))
    return _fit(scene)


def _bounds(item) -> tuple[float, float, float, float]:
    if isinstance(item, Shape):
        return item.x, item.y, item.x + item.w, item.y + item.h
    if isinstance(item, Line):
        return min(item.x1, item.x2), min(item.y1, item.y2), max(item.x1, item.x2), max(item.y1, item.y2)
    xs = [p[0] for p in item.points()]
    ys = [p[1] for p in item.points()]
    return min(xs), min(ys), max(xs), max(ys)


def _fit(scene: Scene, pad: float = 4.0) -> Scene:
    """Translate everything inside the scene: labels and feedback loops may sit outside the layout box."""
    boxes = [_bounds(i) for i in scene.items]
    left = min([0.0] + [b[0] for b in boxes]) - pad
    top = min([0.0] + [b[1] for b in boxes]) - pad
    right = max([scene.width_pt] + [b[2] for b in boxes]) + pad
    bottom = max([scene.height_pt] + [b[3] for b in boxes]) + pad
    dx, dy = -left, -top
    items = []
    for it in scene.items:
        if isinstance(it, Shape):
            it = replace(it, x=it.x + dx, y=it.y + dy)
        elif isinstance(it, Line):
            it = replace(it, x1=it.x1 + dx, y1=it.y1 + dy, x2=it.x2 + dx, y2=it.y2 + dy)
        else:
            it = replace(it, commands=[(c[0], *(v + (dx if i % 2 == 0 else dy) for i, v in enumerate(c[1:])))
                                       for c in it.commands])
        items.append(it)
    return replace(scene, width_pt=right - left, height_pt=bottom - top, items=items)
