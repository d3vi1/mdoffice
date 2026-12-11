"""PowerPoint emitter for :class:`Scene`: one flat ``p:grpSp`` of editable shapes and connectors."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from .ns import EMU_PER_PT as EMU
from .ns import A, P
from .scene import Line, Scene, Shape, Text
from .scene_docx import Mapper, item_name, keyed_shapes

SCHEMES = {"dk1": "tx1", "lt1": "bg1", "dk2": "tx2", "lt2": "bg2"}


def _run(para: ET.Element, line: str, text: Text, m: Mapper) -> None:
    attrs = {"lang": m.lang, "sz": str(round(m.font(text.size) * 100))}
    attrs.update({tag: "1" for on, tag in ((text.bold, "b"), (text.italic, "i")) if on})
    run = ET.SubElement(para, A + "r")
    rpr = ET.SubElement(run, A + "rPr", attrs)
    m.color(ET.SubElement(rpr, A + "solidFill"), text.color)
    ET.SubElement(rpr, A + "latin", {"typeface": m.mono_font if text.mono else "+mn-lt"})
    ET.SubElement(run, A + "t").text = line


def _text_body(sp: ET.Element, text: Text, m: Mapper) -> None:
    body = ET.SubElement(sp, P + "txBody")
    m.body_pr(body, A + "bodyPr", text)
    ET.SubElement(body, A + "lstStyle")
    for line in text.lines:
        para = ET.SubElement(body, A + "p")
        ppr = ET.SubElement(para, A + "pPr", {"algn": text.align})
        ET.SubElement(ET.SubElement(ppr, A + "lnSpc"), A + "spcPct", {"val": "100000"})
        for tag in ("spcBef", "spcAft"):
            ET.SubElement(ET.SubElement(ppr, A + tag), A + "spcPts", {"val": "0"})
        ET.SubElement(ppr, A + "buNone")
        _run(para, line, text, m)


def scene_group(scene: Scene, first_id: int, area: tuple[float, float, float, float], *,
                max_scale: float = 1.0, lang: str = "en-US", mono_font: str = "Consolas") -> ET.Element:
    """A flat ``p:grpSp`` for ``scene``, fitted and centred in ``area`` (x, y, w, h in EMU).

    Ids are assigned consecutively from ``first_id`` (the group first); callers renumber them.
    ``max_scale`` > 1 lets small diagrams grow to fill the area (fonts and strokes scale too)."""
    scene.validate()
    x, y, w, h = area
    k = min(max_scale, w / EMU / scene.width_pt, h / EMU / scene.height_pt)
    m = Mapper(1.0, k, SCHEMES, lang=lang, mono_font=mono_font)
    gw, gh = scene.width_pt * EMU, scene.height_pt * EMU
    group = ET.Element(P + "grpSp")
    nv = ET.SubElement(group, P + "nvGrpSpPr")
    ET.SubElement(nv, P + "cNvPr", {"id": str(first_id), "name": "Mermaid diagram", "descr": scene.descr})
    ET.SubElement(nv, P + "cNvGrpSpPr")
    ET.SubElement(nv, P + "nvPr")
    xf = Mapper.xfrm(ET.SubElement(group, P + "grpSpPr"), round(x + (w - gw * k) / 2), round(y + (h - gh * k) / 2),
                     max(1, round(gw * k)), max(1, round(gh * k)))
    ET.SubElement(xf, A + "chOff", {"x": "0", "y": "0"})
    ET.SubElement(xf, A + "chExt", {"cx": str(round(gw)), "cy": str(round(gh))})
    item_ids = [first_id + 1 + i for i in range(len(scene.items))]
    keyed = keyed_shapes(scene.items, item_ids)
    for item, sid in zip(scene.items, item_ids):
        is_line = isinstance(item, Line)
        shape = ET.SubElement(group, P + ("cxnSp" if is_line else "sp"))
        nv = ET.SubElement(shape, P + ("nvCxnSpPr" if is_line else "nvSpPr"))
        ET.SubElement(nv, P + "cNvPr", {"id": str(sid), "name": item_name(item, sid)})
        cnv = ET.SubElement(nv, P + ("cNvCxnSpPr" if is_line else "cNvSpPr"))
        if is_line:
            m.glue(cnv, item, keyed)
        ET.SubElement(nv, P + "nvPr")
        m.sp_pr(shape, P + "spPr", item)
        if isinstance(item, Shape) and item.text:
            _text_body(shape, item.text, m)
    return group
