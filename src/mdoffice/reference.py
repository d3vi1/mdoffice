"""Pandoc ``reference.docx`` derived from a Word template (or Pandoc's default).

The template is never modified. Styles Pandoc needs but the template lacks are copied from
Pandoc's own reference; mdoffice styles (captions, diagram text, code) use *theme* colours,
so they follow the template's palette.
"""
from __future__ import annotations

import copy
import io
import subprocess
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from mermaid_ooxml.ns import NSMAP, W, serialize
from mermaid_ooxml.theme import apply_color_scheme

NS = {"w": NSMAP["w"]}
# Styles Pandoc relies on; missing ones are copied from Pandoc's default reference.
FROM_PANDOC = ["DefaultParagraphFont", "BodyText", "BodyTextChar", "FirstParagraph", "Compact", "BlockText",
               "SourceCode", "VerbatimChar", "Table", "CaptionedFigure", "ImageCaption", "TOCHeading",
               "Date", "Author", "Abstract"]


class ReferenceError_(RuntimeError):
    pass


def _style(root, style_id):
    return root.find(f"w:style[@w:styleId='{style_id}']", NS)


def pandoc_default_reference(pandoc: str, name: str = "reference.docx") -> bytes:
    return subprocess.run([pandoc, "--print-default-data-file", name], check=True, capture_output=True).stdout


def _pandoc_default_styles(pandoc: str) -> ET.Element:
    with zipfile.ZipFile(io.BytesIO(pandoc_default_reference(pandoc))) as z:
        return ET.fromstring(z.read("word/styles.xml"))


def _el(tag, **attrs):
    return ET.Element(W + tag, {W + k: v for k, v in attrs.items()})


def _new_style(root, style_id, name, kind="paragraph", based_on="Normal", ppr=None, rpr=None, next_=None):
    old = _style(root, style_id)
    if old is not None:
        root.remove(old)
    st = ET.SubElement(root, W + "style", {W + "type": kind, W + "styleId": style_id, W + "customStyle": "1"})
    st.append(_el("name", val=name))
    if based_on:
        st.append(_el("basedOn", val=based_on))
    if next_:
        st.append(_el("next", val=next_))
    st.append(_el("qFormat"))
    for part in (ppr, rpr):
        if part is not None:
            st.append(part)
    return st


def _ppr(jc=None, before="0", after="0", keep_next=False):
    p = _el("pPr")
    if keep_next:
        p.append(_el("keepNext"))
    p.append(_el("spacing", before=before, after=after))
    if jc:
        p.append(_el("jc", val=jc))
    return p


def _rpr(size=None, bold=False, italic=False, theme_color=None, fallback="000000"):
    r = _el("rPr")
    if bold:
        r.extend([_el("b"), _el("bCs")])
    if italic:
        r.extend([_el("i"), _el("iCs")])
    if theme_color:
        r.append(_el("color", val=fallback, themeColor=theme_color))
    if size:
        r.extend([_el("sz", val=size), _el("szCs", val=size)])
    return r


def _grid_table_style(root):
    st = _style(root, "Table")
    if st is None:
        return
    for child in st.findall("w:tblPr", NS):
        st.remove(child)
    pr = ET.SubElement(st, W + "tblPr")
    pr.append(_el("tblInd", w="0", type="dxa"))
    borders = ET.SubElement(pr, W + "tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        borders.append(_el(side, val="single", sz="4", space="0", color="A6A6A6", themeColor="text1",
                           themeTint="80"))
    mar = ET.SubElement(pr, W + "tblCellMar")
    for side, w in (("top", "40"), ("left", "108"), ("bottom", "40"), ("right", "108")):
        mar.append(_el(side, w=w, type="dxa"))
    # header row: bold
    if st.find("w:tblStylePr", NS) is None:
        sp = ET.SubElement(st, W + "tblStylePr", {W + "type": "firstRow"})
        sp.append(_rpr(bold=True))


def _mono_rfonts(mono):
    return _el("rFonts", ascii=mono, hAnsi=mono, cs=mono, eastAsia=mono)


def _replace(parent, tag, new):
    for old in parent.findall(f"w:{tag}", NS):
        parent.remove(old)
    parent.append(new)


def _code_styles(root, mono):
    """Code blocks: monospace font, subtle border and shading (theme colours); inline code: same font."""
    verb = _style(root, "VerbatimChar")
    if verb is not None:
        rpr = verb.find("w:rPr", NS)
        if rpr is None:
            rpr = ET.SubElement(verb, W + "rPr")
        for child in list(rpr):
            if child.tag in (W + "rFonts", W + "sz", W + "szCs"):
                rpr.remove(child)
        rpr.insert(0, _mono_rfonts(mono))
        rpr.extend([_el("sz", val="18"), _el("szCs", val="18")])
    ppr = _el("pPr")
    ppr.append(_el("keepLines"))
    bdr = ET.SubElement(ppr, W + "pBdr")
    for side in ("top", "left", "bottom", "right"):
        bdr.append(_el(side, val="single", sz="4", space="4", color="BFBFBF", themeColor="background1",
                       themeShade="BF"))
    ppr.append(_el("shd", val="clear", color="auto", fill="F2F2F2", themeFill="background1", themeFillShade="F2"))
    ppr.append(_el("wordWrap", val="off"))
    ppr.append(_el("spacing", before="80", after="160", line="240", lineRule="auto"))
    ppr.append(_el("ind", left="113", right="113"))
    rpr = _el("rPr")
    rpr.extend([_mono_rfonts(mono), _el("color", val="000000", themeColor="text1"), _el("sz", val="18"),
                _el("szCs", val="18")])
    _new_style(root, "SourceCode", "Source Code", ppr=ppr, rpr=rpr)


def _font_table_mono(xml: bytes, mono: str, fallback: str) -> bytes:
    """Declare the monospace font with a fallback where it is missing (e.g. macOS without Office)."""
    ft = ET.fromstring(xml)
    for f in ft.findall("w:font", NS):
        if f.get(W + "name") == mono:
            ft.remove(f)
    f = ET.SubElement(ft, W + "font", {W + "name": mono})
    f.append(_el("altName", val=fallback))
    f.append(_el("panose1", val="020B0609020204030204"))
    f.append(_el("charset", val="00"))
    f.append(_el("family", val="modern"))
    f.append(_el("pitch", val="fixed"))
    return serialize(ft)


def build_reference(template: Path | None, out: Path, pandoc: str = "pandoc", *, lang: str = "en-US",
                    mono: str = "Consolas", mono_fallback: str = "Courier New",
                    theme_source: bytes | dict | None = None, theme_fonts: bool = False) -> list[str]:
    """Write ``out``; returns the styles added. ``template`` None → Pandoc's default reference.

    ``theme_source`` (parts of another package, or a theme XML) replaces the colour scheme
    (and the font scheme with ``theme_fonts``) of the reference, i.e. re-themes the output."""
    if template is not None and not template.exists():
        raise ReferenceError_(f"Word template not found: {template}")
    default = _pandoc_default_styles(pandoc)
    data = template.read_bytes() if template is not None else pandoc_default_reference(pandoc)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        members = {n: z.read(n) for n in z.namelist()}
    root = ET.fromstring(members["word/styles.xml"])

    # Some templates define "Strong" as a paragraph style; Pandoc needs a character style.
    strong = _style(root, "Strong")
    if strong is not None and strong.get(W + "type") != "character":
        root.remove(strong)
    added: list[str] = []
    for sid in FROM_PANDOC:
        if _style(root, sid) is None and (src := _style(default, sid)) is not None:
            root.append(copy.deepcopy(src))
            added.append(sid)
    for sid, name in (("Strong", "Strong"), ("Emphasis", "Emphasis"), ("StrongEmphasis", "Strong Emphasis")):
        _new_style(root, sid, name, "character", based_on="DefaultParagraphFont",
                   rpr=_rpr(bold=sid != "Emphasis", italic=sid != "Strong"))
        added.append(sid)

    h1 = _style(root, "Heading1")
    h1_rpr = copy.deepcopy(h1.find("w:rPr", NS)) if h1 is not None and h1.find("w:rPr", NS) is not None \
        else _rpr(size="34", bold=True)
    fm = _new_style(root, "FrontMatterHeading", "Front Matter Heading", ppr=_ppr(before="240", after="120", keep_next=True))
    fm.append(h1_rpr)
    cap = "Caption" if _style(root, "Caption") is not None else "Normal"
    _new_style(root, "FigureCaption", "Figure Caption", based_on=cap, ppr=_ppr(jc="center", before="60", after="200"),
               rpr=_rpr(size="18", italic=True))
    _new_style(root, "TableCaption", "Table Caption", based_on=cap, ppr=_ppr(before="160", after="60", keep_next=True),
               rpr=_rpr(size="18", italic=True))
    _new_style(root, "MdofficeDiagram", "Mdoffice Diagram", ppr=_ppr(jc="center", before="120", after="0", keep_next=True))
    _new_style(root, "DiagramText", "Diagram Text", ppr=_ppr(jc="center"), rpr=_rpr(size="17"))
    _new_style(root, "DiagramTextInverse", "Diagram Text Inverse", ppr=_ppr(jc="center"),
               rpr=_rpr(size="17", bold=True, theme_color="background1", fallback="FFFFFF"))
    _new_style(root, "DiagramEdgeLabel", "Diagram Edge Label", ppr=_ppr(jc="center"), rpr=_rpr(size="15", italic=True))
    added += ["FrontMatterHeading", "FigureCaption", "TableCaption", "MdofficeDiagram", "DiagramText",
              "DiagramTextInverse", "DiagramEdgeLabel"]
    _grid_table_style(root)
    _code_styles(root, mono)
    added.append("SourceCode")
    if "word/fontTable.xml" in members:
        members["word/fontTable.xml"] = _font_table_mono(members["word/fontTable.xml"], mono, mono_fallback)

    rpr = root.find("w:docDefaults/w:rPrDefault/w:rPr", NS)
    if rpr is not None:
        for old in rpr.findall("w:lang", NS):
            rpr.remove(old)
        rpr.append(_el("lang", val=lang, eastAsia=lang, bidi=lang))

    members["word/styles.xml"] = serialize(root)
    if theme_source is not None:
        apply_color_scheme(members, theme_source, fonts=theme_fonts)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in members.items():
            z.writestr(n, d)
    return added
