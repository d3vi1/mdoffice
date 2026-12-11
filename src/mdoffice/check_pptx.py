"""Integrity checks for generated PPTX packages."""
from __future__ import annotations

import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from urllib.parse import unquote

from mermaid_ooxml.ns import A, CT, P


def check_pptx(path):
    errors, info = [], {}
    try:
        with zipfile.ZipFile(path) as z:
            if z.testzip():
                errors.append("corrupt ZIP member")
            parts = {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
        roots = {n: ET.fromstring(d) for n, d in parts.items() if n.endswith((".xml", ".rels"))}
        content = roots["[Content_Types].xml"]
        defaults = {n.get("Extension") for n in content if n.tag == CT + "Default"}
        overrides = {n.get("PartName").lstrip("/") for n in content if n.tag == CT + "Override"}
        for name in parts:
            if name != "[Content_Types].xml" and name not in overrides and name.rsplit(".", 1)[-1] not in defaults:
                errors.append(f"missing content type: {name}")
        themes = {"notes": set(), "slides": set()}
        for name, root in roots.items():
            if not name.endswith(".rels"):
                continue
            base = posixpath.dirname(posixpath.dirname(name)) if name != "_rels/.rels" else ""
            for rel in root:
                if rel.get("TargetMode") == "External":
                    continue
                target = unquote(rel.get("Target", "")).split("#", 1)[0]
                target = posixpath.normpath(posixpath.join(base, target)) if not target.startswith("/") else target.lstrip("/")
                if target not in parts:
                    errors.append(f"dangling relationship: {name} -> {target}")
                if rel.get("Type", "").endswith("/theme"):
                    if name.startswith("ppt/notesMasters/"):
                        themes["notes"].add(target)
                    if name.startswith("ppt/slideMasters/"):
                        themes["slides"].add(target)
        has_notes = any(n.startswith(("ppt/notesMasters/", "ppt/notesSlides/")) for n in parts)
        if has_notes and (not themes["notes"] or themes["notes"] & themes["slides"]):
            errors.append("the notes master has no theme of its own")
        slides = [r for n, r in roots.items() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
        info["slides"] = len(slides)
        info["native_diagrams"] = sum(len(s.findall(".//" + P + "grpSp")) for s in slides)
        if not slides:
            errors.append("presentation without slides")
        for i, slide in enumerate(slides, 1):
            if "MDPPTXDIAGRAM" in "".join(t.text or "" for t in slide.iter(A + "t")):
                errors.append(f"slide {i}: Mermaid placeholder left in place")
            ids = [e.get("id") for e in slide.iter(P + "cNvPr")]
            if len(ids) != len(set(ids)):
                errors.append(f"slide {i}: duplicate shape ids")
            titles = [s for s in slide.iter(P + "sp") if any(ph.get("type") in {"title", "ctrTitle"} for ph in s.iter(P + "ph"))]
            if not any("".join(t.text or "" for t in s.iter(A + "t")).strip() for s in titles):
                errors.append(f"slide {i}: missing title")
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError) as exc:
        errors.append(f"invalid PPTX package: {exc}")
    return errors, info
