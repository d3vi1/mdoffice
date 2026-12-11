"""Word emitter for `Scene`: a native canvas (wpc/wps) of editable shapes, connectors and paths.

Also holds `Mapper`, the translation of `Scene` primitives into DrawingML shared by Word and
PowerPoint (theme colours, geometry, outline); `scene_pptx.py` reuses it.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET

from .ns import A, W, WP, WPC, WPC_URI, WPS, emu
from .scene import Line, Path, Scene, Shape, Text

MAX_W, MAX_H = 468.0, 620.0  # default usable page area in Word, in points
MIN_LINE, MIN_FONT = 0.5, 5.0
# Connection-site indices (top, left, bottom, right) for presets with more than 4 sites.
SITES = {"ellipse": (0, 2, 4, 6), "triangle": (0, 1, 3, 5), "can": (1, 2, 3, 4)}
CONNECT_TAGS = (("stCxn", "start"), ("endCxn", "end"))


class _Ids:
    """Running counters for ``docPr``/shape/text box ids inside one document part."""

    def __init__(self, ids: dict[str, int]):
        self.ids = ids

    def next(self, key: str) -> int:
        v = self.ids[key]
        self.ids[key] += 1
        return v


class Mapper:
    """Translate `Scene` primitives into DrawingML. `coord` scales coordinates (on top of EMU/point),
    `k` scales sizes (fonts, strokes, insets); PowerPoint groups keep coordinates unchanged."""

    def __init__(self, coord: float, k: float, schemes: dict[str, str] | None = None, *,
                 lang: str = "en-US", mono_font: str = "Consolas"):
        self.coord, self.k, self.schemes = coord, k, schemes or {}
        self.lang, self.mono_font = lang, mono_font

    def e(self, v: float) -> int:
        return emu(v * self.coord)

    def font(self, size: float) -> float:
        return max(MIN_FONT, round(size * self.k * 2) / 2)

    def color(self, parent: ET.Element, paint) -> None:
        node = ET.SubElement(parent, A + "schemeClr", {"val": self.schemes.get(paint.scheme, paint.scheme)})
        if paint.tint is not None:
            ET.SubElement(node, A + "lumMod", {"val": str(paint.tint * 1000)})
            ET.SubElement(node, A + "lumOff", {"val": str((100 - paint.tint) * 1000)})
        if paint.shade is not None:
            ET.SubElement(node, A + "lumMod", {"val": str(paint.shade * 1000)})
        if paint.alpha is not None:
            ET.SubElement(node, A + "alpha", {"val": str(paint.alpha * 1000)})

    def _fill(self, sp_pr: ET.Element, paint) -> None:
        if paint is None:
            ET.SubElement(sp_pr, A + "noFill")
        else:
            self.color(ET.SubElement(sp_pr, A + "solidFill"), paint)

    def _outline(self, sp_pr: ET.Element, paint, width: float, dash: str, head="none", tail="none") -> None:
        ln = ET.SubElement(sp_pr, A + "ln")
        if paint is None:
            ET.SubElement(ln, A + "noFill")
            return
        w = max(MIN_LINE, width * self.k)
        ln.set("w", str(emu(w)))
        self._fill(ln, paint)
        if dash != "solid":
            ET.SubElement(ln, A + "prstDash", {"val": dash})
        size = "sm" if w < 1 else "med"
        for tag, end in (("headEnd", head), ("tailEnd", tail)):
            if end != "none":
                ET.SubElement(ln, A + tag, {"type": end, "w": size, "len": size})

    @staticmethod
    def xfrm(sp_pr: ET.Element, x: int, y: int, cx: int, cy: int, flip_h=False, flip_v=False) -> ET.Element:
        flips = {a: "1" for a, on in (("flipH", flip_h), ("flipV", flip_v)) if on}
        xf = ET.SubElement(sp_pr, A + "xfrm", flips)
        ET.SubElement(xf, A + "off", {"x": str(x), "y": str(y)})
        ET.SubElement(xf, A + "ext", {"cx": str(cx), "cy": str(cy)})
        return xf

    def _custom_geometry(self, sp_pr: ET.Element, path: Path, ox: int, oy: int, w: int, h: int) -> None:
        geom = ET.SubElement(sp_pr, A + "custGeom")
        for tag in ("avLst", "gdLst", "ahLst", "cxnLst"):
            ET.SubElement(geom, A + tag)
        ET.SubElement(geom, A + "rect", {"l": "0", "t": "0", "r": "r", "b": "b"})
        attrs = {"w": str(w), "h": str(h)}
        if path.fill is None:
            attrs["fill"] = "none"
        out = ET.SubElement(ET.SubElement(geom, A + "pathLst"), A + "path", attrs)
        tags = {"M": "moveTo", "L": "lnTo", "C": "cubicBezTo", "Z": "close"}
        for cmd in path.commands:
            node = ET.SubElement(out, A + tags[cmd[0]])
            for px, py in zip(cmd[1::2], cmd[2::2]):
                ET.SubElement(node, A + "pt", {"x": str(self.e(px) - ox), "y": str(self.e(py) - oy)})

    def sp_pr(self, parent: ET.Element, tag: str, item) -> ET.Element:
        """Complete `spPr` in schema order: xfrm, geometry, fill, outline."""
        sp = ET.SubElement(parent, tag)
        if isinstance(item, Shape):
            self.xfrm(sp, self.e(item.x), self.e(item.y), max(1, self.e(item.w)), max(1, self.e(item.h)))
            av = ET.SubElement(ET.SubElement(sp, A + "prstGeom", {"prst": item.geom}), A + "avLst")
            for name, val in item.adj.items():
                ET.SubElement(av, A + "gd", {"name": name, "fmla": f"val {val}"})
            self._fill(sp, item.fill)
            self._outline(sp, item.line, item.line_w, item.dash)
        elif isinstance(item, Line):
            x1, x2, y1, y2 = self.e(item.x1), self.e(item.x2), self.e(item.y1), self.e(item.y2)
            self.xfrm(sp, min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1), x2 < x1, y2 < y1)
            ET.SubElement(ET.SubElement(sp, A + "prstGeom", {"prst": "line"}), A + "avLst")
            self._outline(sp, item.color, item.width, item.dash, item.head, item.tail)
        else:
            xs = [self.e(px) for px, _ in item.points()]
            ys = [self.e(py) for _, py in item.points()]
            w, h = max(1, max(xs) - min(xs)), max(1, max(ys) - min(ys))
            self.xfrm(sp, min(xs), min(ys), w, h)
            self._custom_geometry(sp, item, min(xs), min(ys), w, h)
            self._fill(sp, item.fill)
            self._outline(sp, item.color, item.width, item.dash, item.head, item.tail)
        return sp

    def body_pr(self, parent: ET.Element, tag: str, text: Text | None) -> ET.Element:
        """Text body without re-wrapping: the layout has already broken the lines."""
        if text is None:
            return ET.SubElement(parent, tag)
        ins = str(emu(text.inset * self.k))
        bp = ET.SubElement(parent, tag, {"wrap": "none", "lIns": ins, "tIns": ins, "rIns": ins, "bIns": ins,
                                         "anchor": text.anchor})
        ET.SubElement(bp, A + "noAutofit")
        return bp

    def glue(self, parent: ET.Element, line: Line, keyed: dict[str, tuple[int, str]]) -> None:
        """`stCxn`/`endCxn` to the shape with that key."""
        for tag, side in CONNECT_TAGS:
            link = getattr(line, side)
            if link:
                sid, geom = keyed[link[0]]
                ET.SubElement(parent, A + tag, {"id": str(sid), "idx": str(SITES.get(geom, range(4))[link[1]])})


def item_name(item, sid: int) -> str:
    default = {Shape: "Shape", Line: "Connector", Path: "Path"}[type(item)]
    return (item.name or f"{default} {sid}")[:255]


def keyed_shapes(items: list, item_ids: list[int]) -> dict[str, tuple[int, str]]:
    return {it.key: (sid, it.geom) for it, sid in zip(items, item_ids) if isinstance(it, Shape) and it.key}


# ---------------------------------------------------------------- Word
_THEME = {"dk1": "dark1", "lt1": "light1", "dk2": "dark2", "lt2": "light2"}
_JC = {"l": "left", "ctr": "center", "r": "right"}


def _run_props(parent: ET.Element, text: Text, m: Mapper) -> None:
    rpr = ET.SubElement(parent, W + "rPr")
    if text.mono:
        f = m.mono_font
        ET.SubElement(rpr, W + "rFonts", {W + "ascii": f, W + "hAnsi": f, W + "cs": f})
    for on, tag in ((text.bold, "b"), (text.italic, "i")):
        if on:
            ET.SubElement(rpr, W + tag)
    p = text.color
    attrs = {W + "val": {"dk1": "000000", "lt1": "FFFFFF"}.get(p.scheme, "404040"),
             W + "themeColor": _THEME.get(p.scheme, p.scheme)}
    for name, pct in (("themeTint", p.tint), ("themeShade", p.shade)):
        if pct is not None:
            attrs[W + name] = f"{round(255 * pct / 100):02X}"
    ET.SubElement(rpr, W + "color", attrs)
    half = str(round(m.font(text.size) * 2))
    ET.SubElement(rpr, W + "sz", {W + "val": half})
    ET.SubElement(rpr, W + "szCs", {W + "val": half})


def _text_box(wsp: ET.Element, text: Text, m: Mapper, ids: _Ids) -> None:
    box = ET.SubElement(wsp, WPS + "txbx", {"id": str(ids.next("textbox"))})
    para = ET.SubElement(ET.SubElement(box, W + "txbxContent"), W + "p")
    ppr = ET.SubElement(para, W + "pPr")
    ET.SubElement(ppr, W + "pStyle", {W + "val": "DiagramText"})
    ET.SubElement(ppr, W + "spacing", {W + "before": "0", W + "after": "0", W + "line": "240", W + "lineRule": "auto"})
    ET.SubElement(ppr, W + "jc", {W + "val": _JC[text.align]})
    for i, line in enumerate(text.lines):
        if i:  # the break carries the same size so it does not grow the line height
            br = ET.SubElement(para, W + "r")
            _run_props(br, text, m)
            ET.SubElement(br, W + "br")
        run = ET.SubElement(para, W + "r")
        _run_props(run, text, m)
        t = ET.SubElement(run, W + "t")
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        t.text = line


def build_scene_drawing(scene: Scene, ids: dict[str, int] | None = None, title: str = "", *,
                        max_width: float = MAX_W, max_height: float = MAX_H,
                        mono_font: str = "Consolas") -> ET.Element:
    """``<w:drawing>`` holding a native canvas for ``scene``.

    ``ids`` are the running ``docpr``/``shape``/``textbox`` counters of the document part
    (updated in place); ``max_width``/``max_height`` are the usable page area in points."""
    scene.validate()
    counter = _Ids(ids if ids is not None else {"docpr": 1000, "shape": 1, "textbox": 1})
    k = min(1.0, max_width / scene.width_pt, max_height / scene.height_pt)
    m = Mapper(k, k, mono_font=mono_font)
    # Full-width canvas with the drawing centred: Word does not centre narrow canvases reliably.
    scene = scene.centered(max_width / k)
    drawing = ET.Element(W + "drawing")
    inline = ET.SubElement(drawing, WP + "inline")
    ET.SubElement(inline, WP + "extent", {"cx": str(m.e(scene.width_pt)), "cy": str(m.e(scene.height_pt))})
    ET.SubElement(inline, WP + "effectExtent", {"l": "0", "t": "0", "r": "0", "b": "0"})
    ET.SubElement(inline, WP + "docPr", {"id": str(counter.next("docpr")), "name": title[:255],
                                         "title": title[:255], "descr": scene.descr})
    ET.SubElement(inline, WP + "cNvGraphicFramePr")
    graphic = ET.SubElement(inline, A + "graphic")
    canvas = ET.SubElement(ET.SubElement(graphic, A + "graphicData", {"uri": WPC_URI}), WPC + "wpc")
    ET.SubElement(canvas, WPC + "bg")
    ET.SubElement(canvas, WPC + "whole")
    item_ids = [counter.next("shape") for _ in scene.items]
    keyed = keyed_shapes(scene.items, item_ids)
    for item, sid in zip(scene.items, item_ids):
        wsp = ET.SubElement(canvas, WPS + "wsp")
        ET.SubElement(wsp, WPS + "cNvPr", {"id": str(sid), "name": item_name(item, sid)})
        text = item.text if isinstance(item, Shape) else None
        if isinstance(item, Line):
            m.glue(ET.SubElement(wsp, WPS + "cNvCnPr"), item, keyed)
        else:
            ET.SubElement(wsp, WPS + "cNvSpPr", {"txBox": "1"} if text else {})
        m.sp_pr(wsp, WPS + "spPr", item)
        if text:
            _text_box(wsp, text, m, counter)
        m.body_pr(wsp, WPS + "bodyPr", text)
    return drawing
