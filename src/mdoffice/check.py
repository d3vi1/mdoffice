"""Check generated Office files: XML well-formedness, diagrams, fields, ids and PPTX integrity.

  mdoffice check build/*.docx build/*.pptx      (non-zero exit status on errors)
"""
from __future__ import annotations

import sys
from pathlib import Path
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter

import json

from mermaid_ooxml.ns import NSMAP, WPC_URI

NS = NSMAP


def check(path: str) -> tuple[list[str], dict]:
    if Path(path).suffix.lower() == ".pptx":
        from .check_pptx import check_pptx
        return check_pptx(path)
    errors: list[str] = []
    info: dict = {}
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        return [f"not a valid zip: {exc}"], info
    with z:
        bad = z.testzip()
        if bad:
            errors.append(f"corrupt zip member: {bad}")
        roots = {}
        for name in z.namelist():
            if name.endswith((".xml", ".rels")):
                try:
                    roots[name] = ET.fromstring(z.read(name))
                except ET.ParseError as exc:
                    errors.append(f"invalid XML in {name}: {exc}")
        doc = roots.get("word/document.xml")
        if doc is None:
            return errors + ["word/document.xml is missing"], info
        native = [g for g in doc.iter(f"{{{NS['a']}}}graphicData") if g.get("uri") == WPC_URI]
        info["native_diagrams"] = len(native)
        for g in native:
            if not list(g.iter(f"{{{NS['wps']}}}wsp")):
                errors.append("native diagram without shapes (wps:wsp)")
        ids = [e.get("id") for e in doc.iter(f"{{{NS['wp']}}}docPr")]
        dup = [i for i, c in Counter(ids).items() if c > 1]
        if dup:
            errors.append(f"duplicate docPr ids: {dup}")
        sids = [e.get("id") for e in doc.iter(f"{{{NS['wps']}}}cNvPr")]
        dup = [i for i, c in Counter(sids).items() if c > 1]
        if dup:
            errors.append(f"duplicate shape ids: {dup[:5]}")
        text = "".join(t.text or "" for t in doc.iter(f"{{{NS['w']}}}t"))
        if "MDOFFICE-DIAGRAM-" in text:
            errors.append("Mermaid placeholders left in place")
        instr = "".join(t.text or "" for t in doc.iter(f"{{{NS['w']}}}instrText"))
        info["toc_fields"] = instr.count("TOC ")
        pg = [p.get(f"{{{NS['w']}}}orient") for p in doc.iter(f"{{{NS['w']}}}pgSz")]
        info["landscape_sections"] = pg.count("landscape")
        info["tables"] = len(list(doc.iter(f"{{{NS['w']}}}tbl")))

        styles = roots.get("word/styles.xml")
        defined = {s.get(f"{{{NS['w']}}}styleId") for s in styles.iter(f"{{{NS['w']}}}style")} if styles is not None else set()
        used = {s.get(f"{{{NS['w']}}}val") for s in doc.iter(f"{{{NS['w']}}}pStyle")}
        missing = sorted(u for u in used if u not in defined)
        if missing:
            errors.append(f"styles used but not defined: {missing}")
    return errors, info


def main(argv=None) -> int:
    paths = (argv if argv is not None else sys.argv[1:])
    if not paths:
        print("no Office files to check", file=sys.stderr)
        return 2
    rc = 0
    for p in paths:
        errors, info = check(p)
        report = Path(p).with_name(Path(p).name + ".build.json")
        if report.is_file():  # diagrams without a native rendering, from the build report
            counts = json.loads(report.read_text(encoding="utf-8")).get("counts", {})
            info["fallbacks"] = sum(counts.get(k, 0) for k in ("fallback_png", "fallback_code", "unsupported_diagrams"))
        status = "OK" if not errors else "ERROR"
        print(f"{status} {p}: {info}")
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        rc |= bool(errors)
    return int(rc)


if __name__ == "__main__":
    sys.exit(main())
