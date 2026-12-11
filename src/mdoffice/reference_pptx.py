"""Pandoc ``reference.pptx`` derived from a PowerPoint template (or Pandoc's default).

The template is never modified. Layouts can be renamed to the names Pandoc expects
(``Title Slide``, ``Title and Content``, ``Section Header`` …), placeholders are normalised so
Pandoc finds them, and the notes master gets a theme of its own (PowerPoint asks to repair
packages where it shares the slide theme).
"""
from __future__ import annotations

import copy
import io
import posixpath
import re
import subprocess
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from mermaid_ooxml.ns import A, CT, P, R
from mermaid_ooxml.theme import apply_color_scheme

__all__ = ["A", "P", "R", "CT", "build_reference", "read_package", "write_package", "xml"]

# OPC parts (relationships, content types, properties) use a default namespace: PowerPoint for Mac
# repairs packages where it finds generated prefixes (ns0:).
DEFAULT_NS = {R[1:-1], CT[1:-1], "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"}
EMU = 12700


def xml(root):
    ns = root.tag[1:].split("}")[0] if root.tag.startswith("{") else None
    data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    if ns in DEFAULT_NS:
        prefix = re.search(rb'xmlns:(\w+)="' + re.escape(ns.encode()) + b'"', data).group(1)
        data = re.sub(rb"(</?)" + prefix + rb":", rb"\1", data)
        data = data.replace(b"xmlns:" + prefix + b"=", b"xmlns=", 1)
    return data


def read_package(path):
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def write_package(path, parts):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, data in parts.items():
            z.writestr(n, data)


def _placeholders(tree):
    for shape in tree.findall(P + "sp"):
        ph = shape.find(".//" + P + "ph")
        if ph is not None:
            yield shape, ph


def _area(shape) -> int:
    ext = shape.find(f"{P}spPr/{A}xfrm/{A}ext")
    return int(ext.get("cx", 0)) * int(ext.get("cy", 0)) if ext is not None else 0


def _xfrm(shape):
    xf = shape.find(f"{P}spPr/{A}xfrm")
    if xf is None or xf.find(A + "off") is None or xf.find(A + "ext") is None:
        return None
    off, ext = xf.find(A + "off"), xf.find(A + "ext")
    return tuple(int(v) for v in (off.get("x"), off.get("y"), ext.get("cx"), ext.get("cy")))


def _has_bullets(style) -> bool:
    lvl = style.find(A + "lvl1pPr") if style is not None else None
    return lvl is not None and (lvl.find(A + "buChar") is not None or lvl.find(A + "buAutoNum") is not None)


def _bullets(style) -> None:
    style.clear()
    for level, char, size in ((1, "•", 1800), (2, "–", 1600), (3, "•", 1600)):
        pr = ET.SubElement(style, A + f"lvl{level}pPr",
                           {"marL": str(228600 + (level - 1) * 457200), "indent": "-228600"})
        ET.SubElement(ET.SubElement(pr, A + "spcBef"), A + "spcPts", {"val": "400"})
        ET.SubElement(ET.SubElement(pr, A + "buClr"), A + "schemeClr", {"val": "accent1"})
        ET.SubElement(pr, A + "buFont", {"typeface": "Arial"})
        ET.SubElement(pr, A + "buChar", {"char": char})
        ET.SubElement(pr, A + "defRPr", {"sz": str(size)})


def _master_body(parts: dict) -> tuple[tuple | None, bool]:
    """(xfrm of the master's body placeholder, whether the master body style has bullets)."""
    masters = sorted(n for n in parts if re.fullmatch(r"ppt/slideMasters/slideMaster\d+\.xml", n))
    if not masters:
        return None, False
    root = ET.fromstring(parts[masters[0]])
    tree = root.find(f"{P}cSld/{P}spTree")
    xfrm = None
    for shape, ph in _placeholders(tree):
        if ph.get("type") == "body":
            xfrm = _xfrm(shape)
            break
    return xfrm, _has_bullets(root.find(f"{P}txStyles/{P}bodyStyle"))


def pandoc_default_reference(pandoc: str) -> bytes:
    return subprocess.run([pandoc, "--print-default-data-file", "reference.pptx"], check=True,
                          capture_output=True).stdout


def build_reference(template: Path | None, output: Path, *, pandoc: str = "pandoc",
                    layouts: dict[str, str] | None = None, theme_source=None, theme_fonts: bool = False) -> dict:
    """Write ``output``. Returns ``{"area": (x, y, w, h) EMU of the content placeholder,
    "slide": (cx, cy), "list_style": a:lstStyle | None}``."""
    data = template.read_bytes() if template is not None else pandoc_default_reference(pandoc)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    layouts = layouts or {}
    master_xfrm, master_bullets = _master_body(parts)
    info: dict = {"area": None, "list_style": None}
    for name in sorted(parts):
        if not (name.startswith("ppt/slideLayouts/") and name.endswith(".xml")):
            continue
        root = ET.fromstring(parts[name])
        slide = root.find(P + "cSld")
        new = layouts.get(slide.get("name"), slide.get("name"))
        slide.set("name", new)
        tree = slide.find(P + "spTree")
        phs = list(_placeholders(tree))
        if new in {"Title and Content", "Section Header"}:
            content = [(s, ph) for s, ph in phs if ph.get("type") in {None, "body", "obj"}]
            if content and not any(ph.get("idx") == "1" for _, ph in content):
                _, ph = max(content, key=lambda c: _area(c[0]))
                ph.set("idx", "1")
                if new == "Title and Content":
                    ph.attrib.pop("type", None)
            if new == "Title and Content":
                for shape, ph in content:  # other body placeholders would stay empty on every slide
                    if ph.get("idx") != "1":
                        tree.remove(shape)
                for shape, ph in _placeholders(tree):
                    if ph.get("idx") == "1":
                        body = shape.find(P + "txBody")
                        style = body.find(A + "lstStyle") if body is not None else None
                        if style is not None and not _has_bullets(style) and not master_bullets:
                            _bullets(style)
                        info["list_style"] = copy.deepcopy(style) if style is not None else None
                        info["area"] = _xfrm(shape) or master_xfrm
        elif new == "Title Slide":
            types = {ph.get("type") for _, ph in phs}
            if "ctrTitle" not in types:
                for _, ph in phs:
                    if ph.get("type") == "title":
                        ph.set("type", "ctrTitle")
                        break
            if "subTitle" not in types:
                for _, ph in phs:
                    if ph.get("type") in {None, "body"}:
                        ph.set("type", "subTitle")
                        break
        parts[name] = xml(root)
    size = ET.fromstring(parts["ppt/presentation.xml"]).find(P + "sldSz")
    info["slide"] = (int(size.get("cx")), int(size.get("cy"))) if size is not None else (9144000, 6858000)
    if info["area"] is None:
        info["area"] = master_xfrm
    if info["area"] is None:  # 7.5% side margins, title band on top
        cx, cy = info["slide"]
        info["area"] = (int(cx * .075), int(cy * .22), int(cx * .85), int(cy * .68))

    # A separate theme for the notes master avoids PowerPoint's repair prompt.
    content = ET.fromstring(parts["[Content_Types].xml"])
    theme_number = 9
    for name in list(parts):
        if name.startswith("ppt/notesMasters/_rels/") and name.endswith(".rels"):
            root = ET.fromstring(parts[name])
            for rel in root:
                if rel.get("Type", "").endswith("/theme"):
                    while f"ppt/theme/theme{theme_number}.xml" in parts:
                        theme_number += 1
                    target = f"ppt/theme/theme{theme_number}.xml"
                    source = posixpath.normpath(posixpath.join("ppt/notesMasters", rel.get("Target")))
                    parts[target] = copy.copy(parts[source])
                    rel.set("Target", f"../theme/theme{theme_number}.xml")
                    ET.SubElement(content, CT + "Override", {
                        "PartName": "/" + target,
                        "ContentType": "application/vnd.openxmlformats-officedocument.theme+xml"})
            parts[name] = xml(root)
    parts["[Content_Types].xml"] = xml(content)
    if theme_source is not None:
        apply_color_scheme(parts, theme_source, fonts=theme_fonts)
    write_package(output, parts)
    return info
