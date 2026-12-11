"""DOCX post-processing: native diagrams, numbered captions, character styles, Heading 1 on a new
page and wide tables in landscape sections. Contents/index fields are emitted in Markdown (see front_matter)."""
from __future__ import annotations

import copy
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from xml.sax.saxutils import escape

from mermaid_ooxml.ns import NSMAP, W, serialize
from mermaid_ooxml.scene import Scene
from mermaid_ooxml.scene_docx import build_scene_drawing

from .config import Settings

NS = {k: v for k, v in NSMAP.items()}
LANDSCAPE_MIN_COLUMNS = 5
LANDSCAPE_WIDE_SCORE = 135
LANDSCAPE_VERY_WIDE_SCORE = 180


def custom_style_block(style: str, text: str) -> str:
    return f'::: {{custom-style="{style}"}}\n{text}\n:::\n\n'


def word_field_block(instr: str) -> str:
    return ("```{=openxml}\n<w:p xmlns:w=\"" + NSMAP["w"] + "\"><w:r><w:fldChar w:fldCharType=\"begin\" "
            f"w:dirty=\"true\"/><w:instrText xml:space=\"preserve\">{escape(instr)}</w:instrText>"
            "<w:fldChar w:fldCharType=\"separate\"/><w:fldChar w:fldCharType=\"end\"/></w:r></w:p>\n```\n\n")


def front_matter(strings: dict) -> str:
    """Table of contents plus lists of figures and tables (Word fills them in on open)."""
    return (custom_style_block("FrontMatterHeading", strings["contents"]) + word_field_block(r'TOC \o "1-3" \h \z \u')
            + custom_style_block("FrontMatterHeading", strings["figures"])
            + word_field_block(f'TOC \\h \\z \\c "{strings["figure"]}"')
            + custom_style_block("FrontMatterHeading", strings["tables"])
            + word_field_block(f'TOC \\h \\z \\c "{strings["table"]}"'))


def _pstyle(p):
    st = p.find("w:pPr/w:pStyle", NS)
    return st.get(W + "val") if st is not None else None


def _text(p):
    return "".join(t.text or "" for t in p.iter(W + "t")).strip()


def _caption(style: str, label: str, number: int, heading: str) -> ET.Element:
    """``<label> <SEQ field>. <heading>``; the SEQ identifier is the label, as Word does it."""
    p = ET.Element(W + "p")
    ET.SubElement(ET.SubElement(p, W + "pPr"), W + "pStyle", {W + "val": style})
    tail = f". {heading}" if heading else ""
    number = str(number)
    ET.SubElement(ET.SubElement(p, W + "r"), W + "t", {"{http://www.w3.org/XML/1998/namespace}space": "preserve"}).text = label + " "
    field = ET.SubElement(p, W + "fldSimple", {W + "instr": f" SEQ {label} \\* ARABIC ", W + "dirty": "true"})
    ET.SubElement(ET.SubElement(field, W + "r"), W + "t").text = number
    ET.SubElement(ET.SubElement(p, W + "r"), W + "t").text = tail
    return p


def _character_styles(root) -> int:
    n = 0
    for run in root.iter(W + "r"):
        pr = run.find("w:rPr", NS)
        if pr is None or pr.find("w:rStyle", NS) is not None:
            continue
        b = pr.find("w:b", NS) is not None or pr.find("w:bCs", NS) is not None
        i = pr.find("w:i", NS) is not None or pr.find("w:iCs", NS) is not None
        if not (b or i):
            continue
        sid = "StrongEmphasis" if b and i else "Strong" if b else "Emphasis"
        pr.insert(0, ET.Element(W + "rStyle", {W + "val": sid}))
        for tag in ("b", "bCs", "i", "iCs"):
            if (node := pr.find(f"w:{tag}", NS)) is not None:
                pr.remove(node)
        n += 1
    return n


def _heading1_breaks(root) -> int:
    n = 0
    for p in root.iter(W + "p"):
        if _pstyle(p) != "Heading1":
            continue
        ppr = p.find("w:pPr", NS)
        if ppr.find("w:pageBreakBefore", NS) is None:
            # schema order: after keepNext/keepLines and before spacing/ind/jc/outlineLvl/rPr/sectPr
            idx = len(ppr)
            for k, ch in enumerate(ppr):
                if ch.tag in (W + "spacing", W + "ind", W + "jc", W + "outlineLvl", W + "rPr", W + "sectPr"):
                    idx = k
                    break
            ppr.insert(idx, ET.Element(W + "pageBreakBefore"))
            n += 1
    return n


def _ids(root) -> dict[str, int]:
    docpr = [int(e.get("id")) for e in root.iter(f"{{{NS['wp']}}}docPr") if e.get("id", "").isdigit()]
    shapes = [int(e.get("id")) for e in root.iter(f"{{{NS['wps']}}}cNvPr") if e.get("id", "").isdigit()]
    return {"docpr": max(docpr, default=999) + 1, "shape": max(shapes, default=0) + 1, "textbox": 1}


def _is_wide(tbl) -> bool:
    maxlen: list[int] = []
    cols = 0
    for tr in tbl.findall("w:tr", NS):
        cells = tr.findall("w:tc", NS)
        cols = max(cols, len(cells))
        for i, tc in enumerate(cells):
            while len(maxlen) <= i:
                maxlen.append(0)
            maxlen[i] = max(maxlen[i], len(" ".join(_text(p) for p in tc.iter(W + "p"))))
    score = sum(min(x, 40) for x in maxlen)
    return cols >= LANDSCAPE_MIN_COLUMNS or (cols >= 4 and score >= LANDSCAPE_WIDE_SCORE) \
        or score >= LANDSCAPE_VERY_WIDE_SCORE


def _sect(base, landscape: bool, break_type: str | None):
    s = copy.deepcopy(base)
    pg = s.find("w:pgSz", NS)
    if pg is None:
        pg = ET.SubElement(s, W + "pgSz")
    w, h = int(pg.get(W + "w", "11906")), int(pg.get(W + "h", "16838"))
    lo, hi = min(w, h), max(w, h)
    pg.set(W + "w", str(hi if landscape else lo))
    pg.set(W + "h", str(lo if landscape else hi))
    if landscape:
        pg.set(W + "orient", "landscape")
    else:
        pg.attrib.pop(W + "orient", None)
    t = s.find("w:type", NS)
    if t is not None:
        s.remove(t)
    if break_type:  # schema order: type right before pgSz
        s.insert(list(s).index(pg), ET.Element(W + "type", {W + "val": break_type}))
    return s


def _break_paragraph(sect) -> ET.Element:
    p = ET.Element(W + "p")
    ppr = ET.SubElement(p, W + "pPr")
    ET.SubElement(ppr, W + "spacing", {W + "before": "0", W + "after": "0"})
    ppr.append(sect)
    return p


def _landscape_tables(root) -> int:
    body = root.find("w:body", NS)
    base = body.find("w:sectPr", NS)
    if base is None:
        return 0
    kids = list(body)
    spans: list[list[int]] = []
    for i, k in enumerate(kids):
        if k.tag != W + "tbl" or not _is_wide(k):
            continue
        start = i - 1 if i and kids[i - 1].tag == W + "p" and _pstyle(kids[i - 1]) == "TableCaption" else i
        if spans and start <= spans[-1][1] + 1:
            spans[-1][1] = i
        else:
            spans.append([start, i])
    portrait = _sect(base, False, None)
    count = len(spans)
    for start, end in reversed(spans):
        after = any(k.tag == W + "tbl" or (k.tag == W + "p" and _text(k)) for k in kids[end + 1:])
        before = any(k.tag == W + "tbl" or (k.tag == W + "p" and _text(k)) for k in kids[:start])
        if after:
            body.insert(end + 1, _break_paragraph(_sect(portrait, True, "nextPage")))
        else:
            new = _sect(base, True, None)
            body.remove(base)
            body.append(new)
        if before:
            body.insert(start, _break_paragraph(_sect(portrait, False, "nextPage")))
    return count


@dataclass
class DiagramJob:
    token: str
    layout: Scene


def postprocess_docx(path, diagrams: list[DiagramJob], title: str = "", *, settings: Settings | None = None,
                     page: tuple[float, float] = (468.0, 648.0)) -> dict[str, int]:
    settings = settings or Settings()
    strings = settings.strings
    fig_label, tab_label = strings["figure"], strings["table"]
    with zipfile.ZipFile(path) as z:
        members = {n: z.read(n) for n in z.namelist()}
    root = ET.fromstring(members["word/document.xml"])
    stats = {"native_diagrams": 0, "tables": 0, "landscape_sections": 0, "heading1_breaks": 0, "char_styles": 0}
    stats["char_styles"] = _character_styles(root)
    if settings.heading1_page_break:
        stats["heading1_breaks"] = _heading1_breaks(root)
    body = root.find("w:body", NS)
    jobs = {d.token: d for d in diagrams}
    ids = _ids(root)
    heading, fig_n, tab_n = "", 0, 0
    for child in list(body):
        style = _pstyle(child) if child.tag == W + "p" else None
        if style in {"Heading1", "Heading2", "Heading3"}:
            heading = _text(child)
        elif style == "MdofficeDiagram" and _text(child) in jobs:
            job = jobs[_text(child)]
            fig_n += 1
            for c in list(child):
                if c.tag != W + "pPr":
                    child.remove(c)
            drawing = build_scene_drawing(job.layout, ids, f"{fig_label} {fig_n}", max_width=page[0],
                                          max_height=min(page[1] - 48, 620.0), mono_font=settings.mono_font)
            ET.SubElement(child, W + "r").append(drawing)
            if settings.captions:
                body.insert(list(body).index(child) + 1, _caption("FigureCaption", fig_label, fig_n, heading))
            stats["native_diagrams"] += 1
        elif child.tag == W + "tbl":
            tab_n += 1
            if settings.captions:
                body.insert(list(body).index(child), _caption("TableCaption", tab_label, tab_n, heading))
            stats["tables"] += 1
    if settings.landscape_tables:
        stats["landscape_sections"] = _landscape_tables(root)
    members["word/document.xml"] = serialize(root)
    if title:
        # xsi:type holds a QName value: the dcterms prefix must be kept.
        ET.register_namespace("cp", "http://schemas.openxmlformats.org/package/2006/metadata/core-properties")
        ET.register_namespace("dc", "http://purl.org/dc/elements/1.1/")
        ET.register_namespace("dcterms", "http://purl.org/dc/terms/")
        core = ET.fromstring(members["docProps/core.xml"])
        tag = "{http://purl.org/dc/elements/1.1/}title"
        node = core.find(tag)
        if node is None:
            node = ET.SubElement(core, tag)
        node.text = title
        members["docProps/core.xml"] = ET.tostring(core, encoding="utf-8", xml_declaration=True)
        for name in members:
            if not re.fullmatch(r"word/header[^/]*\.xml", name):
                continue
            header = ET.fromstring(members[name])
            for run in list(header.iter(W + "r")):
                for t in list(run.findall("w:t", NS)):
                    marker = settings.title_placeholder
                    if not marker or marker not in (t.text or ""):
                        continue
                    # Keep the template's tab stops and run properties.
                    before, after = t.text.split(marker, 1)
                    t.text = before
                    parent = next(p for p in header.iter() if run in list(p))
                    field = ET.Element(W + "fldSimple", {W + "instr": " TITLE ", W + "dirty": "true"})
                    cached = ET.SubElement(field, W + "r")
                    if (pr := run.find("w:rPr", NS)) is not None:
                        cached.append(copy.deepcopy(pr))
                    ET.SubElement(cached, W + "t").text = title
                    parent.insert(list(parent).index(run) + 1, field)
                    if after:
                        trailing = ET.Element(W + "r")
                        ET.SubElement(trailing, W + "t").text = after
                        parent.insert(list(parent).index(field) + 1, trailing)
            members[name] = serialize(header)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in members.items():
            z.writestr(n, d)
    return stats
