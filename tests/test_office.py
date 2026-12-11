"""Regressions: Word fields and captions, lossless PPTX pagination, valid PPTX packages."""
from __future__ import annotations

import base64
import json
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from mdoffice import Settings, build_pptx
from mdoffice.pptx import paginate, plain
from mdoffice.check_pptx import check_pptx
from mdoffice.postprocess import front_matter, postprocess_docx
from mdoffice.reference_pptx import A, P, read_package, write_package

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
CORE = (b'<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        b'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
        b'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><dc:title/><dcterms:created '
        b'xsi:type="dcterms:W3CDTF">2026-12-07T00:00:00Z</dcterms:created></cp:coreProperties>')


def ast_of(md: str) -> dict:
    out = subprocess.run(["pandoc", "-f", "gfm", "-t", "json"], input=md, capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


class WordFields(unittest.TestCase):
    def test_title_headers_and_captions(self):
        """The title reaches every header; the dcterms QName stays valid; captions follow the locale."""
        for locale, table in (("en", "Table"), ("ro", "Tabelul")):
            with self.subTest(locale=locale), tempfile.TemporaryDirectory(prefix="office with spaces ") as tmp:
                path = Path(tmp) / "test.docx"
                header = (f'<w:hdr xmlns:w="{W[1:-1]}"><w:p><w:r><w:rPr><w:sz w:val="16"/></w:rPr>'
                          f'<w:t>\t[Document title]</w:t></w:r></w:p></w:hdr>')
                write_package(path, {
                    "word/document.xml": f'<w:document xmlns:w="{W[1:-1]}"><w:body><w:tbl/></w:body></w:document>'.encode(),
                    "word/header1.xml": header.encode(), "word/header7.xml": header.encode(),
                    "docProps/core.xml": CORE})
                settings = Settings(locale=locale)
                postprocess_docx(path, [], "Session — test äß", settings=settings)
                parts = read_package(path)
                self.assertIn(b'xmlns:dcterms=', parts["docProps/core.xml"])
                core = ET.fromstring(parts["docProps/core.xml"])
                self.assertEqual(core.find("{http://purl.org/dc/elements/1.1/}title").text, "Session — test äß")
                for name in ("word/header1.xml", "word/header7.xml"):
                    field = ET.fromstring(parts[name]).find(".//" + W + "fldSimple")
                    self.assertEqual(field.get(W + "instr").strip(), "TITLE")
                    self.assertEqual(field.find(".//" + W + "t").text, "Session — test äß")
                    self.assertNotIn(b"[Document title]", parts[name])
                seq = ET.fromstring(parts["word/document.xml"]).find(".//" + W + "fldSimple")
                self.assertIn(f"SEQ {table}", seq.get(W + "instr"))
                self.assertEqual(seq.find(".//" + W + "t").text, "1")
                self.assertIn(f'TOC \\h \\z \\c "{table}"', front_matter(settings.strings))


class PowerPointBuild(unittest.TestCase):
    def test_pagination_preserves_code_rows_and_notes(self):
        code = "\n".join(f"echo line-{i:03d}" for i in range(65))
        rows = [f"| row-{i:03d} | description-{i:03d} |" for i in range(45)]
        md = ("# Title\n\n> **Notes:** keep this note\n\n```bash\n" + code + "\n```\n\n| Code | Description |\n|---|---|\n"
              + "\n".join(rows))
        counts = {"continuation_slides": 0, "unsupported_diagrams": 0}
        result = paginate(ast_of(md), {}, [], counts, Settings())
        self.assertGreater(counts["continuation_slides"], 5)
        blocks = result["blocks"]
        self.assertEqual("\n".join(b["c"][1] for b in blocks if b["t"] == "CodeBlock"), code)
        tables = [b for b in blocks if b["t"] == "Table"]
        self.assertGreater(len(tables), 1)
        values = [plain(row) for t in tables for body in t["c"][4] for row in body[3]]
        self.assertEqual(len(set(values)), 45)
        self.assertTrue(all(plain(t["c"][3]) == "CodeDescription" for t in tables))
        headings = [b for b in blocks if b["t"] == "Header"]
        self.assertEqual(sum(b["t"] == "Div" for b in blocks), len(headings))
        self.assertTrue(all(plain(h).startswith("Title") for h in headings))

    def test_orphan_bullet_is_not_left_alone(self):
        md = "# Orphan\n\n```bash\n" + "\n".join("echo test" for _ in range(22)) + "\n```\n\n- Final"
        result = paginate(ast_of(md), {}, [], {"continuation_slides": 0, "unsupported_diagrams": 0}, Settings())
        last = [i for i, b in enumerate(result["blocks"]) if b["t"] == "Header"][-1]
        self.assertGreaterEqual(len(result["blocks"][last + 1:]), 2)

    def test_mixed_content_packing_and_shrinking(self):
        """Text, code and tables keep their order, without orphan continuations, inside the content area."""
        short = "\n".join(f"echo line-{i}" for i in range(10))
        long = "\n".join(f"echo long-{i}" for i in range(20))
        rows = "\n".join(f"| `/d{i}` | description |" for i in range(10))
        md = (f"# Packing\n\n- Before\n\n```bash\n{short}\n```\n\n- After\n\n"
              f"# Table\n\nBefore the table.\n\n| Path | Role |\n|---|---|\n{rows}\n\nAfter the table.\n\n"
              f"# Shrinking\n\n```bash\n{long}\n```\n\n- Final\n\n"
              "# Diagram\n\nBefore the diagram.\n\n```mermaid\nflowchart LR\n A[Start] --> B[End]\n```\n\n- After the diagram\n")
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "test.md"
            source.write_text(md, encoding="utf-8")
            out = Path(tmp) / "build" / "test.pptx"
            settings = Settings()
            settings.pptx.content_area = [54.0, 104.4, 619.2, 285.6]  # explicit area, independent of the template
            build_pptx([source], out, root=Path(tmp), settings=settings)
            self.assertEqual(check_pptx(out)[0], [])
            parts = read_package(out)
            pres = ET.fromstring(parts["ppt/presentation.xml"])
            self.assertEqual(len(pres.find(P + "sldIdLst")), 5)
            size = pres.find(P + "sldSz")
            slide_w, slide_h = int(size.get("cx")) / 12700, int(size.get("cy")) / 12700
            slides = [ET.fromstring(data) for name, data in parts.items()
                      if name.startswith("ppt/slides/slide") and name.endswith(".xml")]
            for slide in slides[1:]:
                for shape in slide.find(".//" + P + "spTree"):
                    if shape.tag not in {P + "sp", P + "graphicFrame", P + "grpSp"}:
                        continue
                    xf = (shape.find(P + "xfrm") if shape.tag == P + "graphicFrame"
                          else shape.find(f"./{P}grpSpPr/{A}xfrm") if shape.tag == P + "grpSp"
                          else shape.find(f"./{P}spPr/{A}xfrm"))
                    if xf is not None:
                        off, ext = xf.find(A + "off"), xf.find(A + "ext")
                        self.assertLessEqual((int(off.get("y")) + int(ext.get("cy"))) / 12700, slide_h)
                        self.assertLessEqual((int(off.get("x")) + int(ext.get("cx"))) / 12700, slide_w)
            table = next(s.find(".//" + A + "tbl") for s in slides if s.find(".//" + A + "tbl") is not None)
            self.assertEqual(len(table.findall(A + "tr")), 11)
            fonts = [el.get("typeface") for el in table.iter(A + "latin")]
            self.assertIn("Consolas", fonts)
            self.assertFalse(any("Courier" in font for font in fonts))
            text = lambda s: "|".join(t.text or "" for t in s.iter(A + "t"))  # noqa: E731
            content = [s for s in slides if s.find(f".//{P}ph[@type='ctrTitle']") is None]
            mixed = text(next(s for s in content if "Packing" in text(s)))
            self.assertLess(mixed.index("Before"), mixed.index("line-0"))
            self.assertLess(mixed.index("line-9"), mixed.index("After"))
            shrunk = next(s for s in content if "Shrinking" in text(s))
            code_sizes = [int(pr.get("sz")) for pr in shrunk.iter(A + "rPr")
                          if any(font.get("typeface") == "Consolas" for font in pr.findall(A + "latin"))]
            self.assertTrue(code_sizes)
            self.assertTrue(all(1000 <= size <= 1200 for size in code_sizes))

    def test_package_diagrams_images_notes_and_broken_relationships(self):
        with tempfile.TemporaryDirectory(prefix="office with spaces ") as tmp:
            root = Path(tmp)
            (root / "test.png").write_bytes(base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="))
            source = root / "slides.md"
            source.write_text("# Diagram\n\n```mermaid\nflowchart LR\n A[Start] --> B{Decision}\n B -->|Yes| C[End]\n```\n\n"
                              "> **Notes:** a note to check\n\n# Picture\n\n- Before the screenshot\n\n![Screenshot](test.png)\n\n"
                              "[Docs](https://example.com)\n\n# Code\n\n```bash\necho test\n```", encoding="utf-8")
            out = root / "build" / "slides.pptx"
            result = build_pptx([source], out, root=root)
            self.assertEqual(result["counts"]["speaker_notes"], 1)
            errors, info = check_pptx(out)
            self.assertEqual(errors, [])
            self.assertEqual(info["native_diagrams"], 1)
            parts = read_package(out)
            slides = [ET.fromstring(d) for n, d in parts.items() if n.startswith("ppt/slides/slide") and n.endswith(".xml")]
            self.assertTrue(any(s.find(".//" + P + "cxnSp") is not None for s in slides))
            self.assertTrue(any(s.find(".//" + P + "pic") is not None for s in slides))
            self.assertTrue(any(n.get("typeface") == "Consolas" for s in slides for n in s.iter(A + "latin")))
            report = json.loads(out.with_name(out.name + ".build.json").read_text(encoding="utf-8"))
            self.assertEqual(report["counts"]["native_diagrams"], 1)
            rel = "ppt/notesMasters/_rels/notesMaster1.xml.rels"
            target = ET.fromstring(parts[rel])[0].get("Target")
            parts[rel] = parts[rel].replace(target.encode(), b"../theme/theme1.xml")
            write_package(out, parts)
            self.assertTrue(any("theme of its own" in e for e in check_pptx(out)[0]))
            parts[rel] = parts[rel].replace(b"theme1.xml", b"missing.xml")
            write_package(out, parts)
            self.assertTrue(any("dangling relationship" in e for e in check_pptx(out)[0]))


if __name__ == "__main__":
    unittest.main()
