"""SVG preview of a :class:`Scene`, coloured with a real OOXML theme.

  python -m mermaid_ooxml.svg diagram.mmd out.svg [--profile docx|pptx] [--theme template.pptx]

Colours are resolved from the theme exactly as Office resolves them, so the preview matches
what Word/PowerPoint will show (text metrics are approximate; Office output is the reference).
"""
from __future__ import annotations

import sys
from pathlib import Path as FsPath
from xml.sax.saxutils import escape

from .scene import DOC, SLIDE, Line, Paint, Path, Scene, Shape, line_height
from .theme import Theme

DASH = {"solid": "", "dash": "6 4", "sysDash": "3 2", "sysDot": "1 2", "lgDash": "9 4"}


def css(paint: Paint | None, theme: Theme) -> str:
    return "none" if paint is None else "#" + theme.rgb(paint).lower()


def _stroke(color, width, dash, palette) -> str:
    out = f'stroke="{css(color, palette)}" stroke-width="{width:.2f}"'
    if DASH.get(dash):
        out += f' stroke-dasharray="{DASH[dash]}"'
    return out


def _marker(kind: str, color: str, width: float, at_start: bool) -> tuple[str, str]:
    """(definition, reference) for a line end marker."""
    if kind == "none":
        return "", ""
    mid = f"m{abs(hash((kind, color, round(width * 10), at_start)))}"
    s = 3.2
    shapes = {
        "triangle": f'<path d="M0,0 L{2 * s},{s} L0,{2 * s} Z" fill="{color}"/>',
        "stealth": f'<path d="M0,0 L{2 * s},{s} L0,{2 * s} L{s * .6},{s} Z" fill="{color}"/>',
        "arrow": f'<path d="M0,0 L{2 * s},{s} L0,{2 * s}" fill="none" stroke="{color}" stroke-width="1"/>',
        "oval": f'<circle cx="{s}" cy="{s}" r="{s * .8}" fill="{color}"/>',
        "diamond": f'<path d="M0,{s} L{s},0 L{2 * s},{s} L{s},{2 * s} Z" fill="{color}"/>',
    }
    orient = "auto-start-reverse" if at_start else "auto"
    ref_x = 2 * s if kind in {"triangle", "stealth", "arrow"} else s
    d = (f'<marker id="{mid}" markerWidth="{2 * s}" markerHeight="{2 * s}" refX="{ref_x}" refY="{s}" '
         f'orient="{orient}" markerUnits="userSpaceOnUse">{shapes[kind]}</marker>')
    return d, f' marker-{"start" if at_start else "end"}="url(#{mid})"'


def _geom(s: Shape, style: str) -> str:
    x, y, w, h = s.x, s.y, s.w, s.h
    if s.geom == "ellipse":
        return f'<ellipse cx="{x + w / 2}" cy="{y + h / 2}" rx="{w / 2}" ry="{h / 2}" {style}/>'
    if s.geom in {"roundRect", "flowChartTerminator"}:
        r = min(w, h) / 2 if s.geom == "flowChartTerminator" else min(w, h) * s.adj.get("adj", 16667) / 100000
        return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" {style}/>'
    if s.geom == "diamond":
        return f'<path d="M{x + w / 2},{y} L{x + w},{y + h / 2} L{x + w / 2},{y + h} L{x},{y + h / 2} Z" {style}/>'
    if s.geom == "homePlate":
        k = min(w, h * s.adj.get("adj", 50000) / 100000)
        return f'<path d="M{x},{y} L{x + w - k},{y} L{x + w},{y + h / 2} L{x + w - k},{y + h} L{x},{y + h} Z" {style}/>'
    if s.geom == "triangle":
        return f'<path d="M{x + w / 2},{y} L{x + w},{y + h} L{x},{y + h} Z" {style}/>'
    if s.geom == "foldedCorner":
        k = min(w, h) * s.adj.get("adj", 16667) / 100000
        return (f'<path d="M{x},{y} L{x + w},{y} L{x + w},{y + h - k} L{x + w - k},{y + h} L{x},{y + h} Z" {style}/>'
                f'<path d="M{x + w - k},{y + h} L{x + w - k * .8},{y + h - k * .8} L{x + w},{y + h - k}" {style}/>')
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" {style}/>'


def to_svg(scene: Scene, theme: Theme | None = None, zoom: float = 2.0) -> str:
    """Standalone SVG document for ``scene``; ``theme`` defaults to the Office theme."""
    pal = theme or Theme.default()
    sans = f"{pal.minor_font}, Calibri, Helvetica, Arial, sans-serif"
    defs: list[str] = []
    body: list[str] = []
    for it in scene.items:
        if isinstance(it, Shape):
            style = f'fill="{css(it.fill, pal)}" ' + (_stroke(it.line, it.line_w, it.dash, pal) if it.line else 'stroke="none"')
            body.append(_geom(it, style))
            t = it.text
            if t and t.lines:
                lh = line_height(t.size)
                total = lh * len(t.lines)
                top = {"t": it.y + t.inset, "ctr": it.y + (it.h - total) / 2, "b": it.y + it.h - t.inset - total}[t.anchor]
                tx = {"l": it.x + t.inset, "ctr": it.x + it.w / 2, "r": it.x + it.w - t.inset}[t.align]
                anchor = {"l": "start", "ctr": "middle", "r": "end"}[t.align]
                family = "Menlo, Consolas, monospace" if t.mono else sans
                bold, italic = ' font-weight="bold"', ' font-style="italic"'
                for i, ln in enumerate(t.lines):
                    body.append(
                        f'<text x="{tx:.2f}" y="{top + lh * (i + .78):.2f}" font-size="{t.size}" text-anchor="{anchor}" '
                        f'font-family="{family}" fill="{css(t.color, pal)}"'
                        f'{bold if t.bold else ""}{italic if t.italic else ""}>'
                        f'{escape(ln)}</text>')
        elif isinstance(it, (Line, Path)):
            col = css(it.color, pal)
            d1, r1 = _marker(it.head, col, it.width, True)
            d2, r2 = _marker(it.tail, col, it.width, False)
            defs += [d for d in (d1, d2) if d]
            if isinstance(it, Line):
                body.append(f'<line x1="{it.x1}" y1="{it.y1}" x2="{it.x2}" y2="{it.y2}" '
                            f'{_stroke(it.color, it.width, it.dash, pal)}{r1}{r2}/>')
            else:
                d = " ".join(c[0] + ",".join(f"{v:.2f}" for v in c[1:]) for c in it.commands)
                stroke = _stroke(it.color, it.width, it.dash, pal) if it.color else 'stroke="none"'
                body.append(f'<path d="{d}" fill="{css(it.fill, pal)}" {stroke} stroke-linejoin="round"{r1}{r2}/>')
    w, h = scene.width_pt, scene.height_pt
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w * zoom:.0f}" height="{h * zoom:.0f}" viewBox="0 0 {w} {h}">'
            f'<rect width="{w}" height="{h}" fill="#{pal.hex("lt1").lower()}"/><defs>{"".join(dict.fromkeys(defs))}</defs>'
            + "".join(body) + "</svg>")


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m mermaid_ooxml.svg", description="Mermaid → themed SVG preview")
    ap.add_argument("source", type=FsPath)
    ap.add_argument("output", type=FsPath)
    ap.add_argument("--profile", choices=("docx", "pptx"), default="docx")
    ap.add_argument("--theme", type=FsPath, help=".docx/.pptx/.potx/.dotx/.thmx or theme XML")
    a = ap.parse_args(argv)
    from .registry import build_scene
    theme = Theme.load(a.theme) if a.theme else Theme.default()
    scene = build_scene(a.source.read_text(encoding="utf-8"), DOC if a.profile == "docx" else SLIDE, theme)
    a.output.write_text(to_svg(scene, theme), encoding="utf-8")
    for w in scene.warnings:
        print(f"warning: {w}", file=sys.stderr)
    print(f"{a.output}: {scene.kind} {scene.width_pt:.0f}x{scene.height_pt:.0f} pt, {len(scene.items)} items")
    return 0


if __name__ == "__main__":
    sys.exit(main())
