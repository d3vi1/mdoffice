"""Scene emitters: OOXML schema order, ids, scaling, glue, theme colours and real packages."""
from __future__ import annotations

import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from mdoffice import build_docx, build_pptx
from mermaid_ooxml.ns import A, P, W, WP, WPC, WPS, emu, serialize
from mdoffice.reference_pptx import read_package, write_package, xml
from mermaid_ooxml.scene import DASHES, ENDS, GEOMS, INK, PAPER, Line, Paint, Scene, Shape, Text
from mermaid_ooxml.scene import Path as ScenePath
from mermaid_ooxml.scene_docx import build_scene_drawing
from mermaid_ooxml.scene_pptx import scene_group

AREA = (685800, 1325880, 7863840, 2997200)  # 619 x 236 pt


def demo_scene() -> Scene:
    """An oversized scene (900 x 700 pt) using every primitive and option."""
    items: list = []
    aligns = [("l", "t"), ("ctr", "ctr"), ("r", "b")]
    paints = [Paint("accent1"), Paint("accent2", tint=30), Paint("accent3", shade=75), Paint("accent4", alpha=40),
              Paint("dk2"), Paint("lt2"), Paint("accent5", tint=20, alpha=80), Paint("accent6")]
    for i, geom in enumerate(sorted(GEOMS)):
        align, anchor = aligns[i % 3]
        text = Text(["Row one", f"{geom} ä ß"], size=10 + i % 3, bold=i % 2 == 0, italic=i % 3 == 0, mono=i % 4 == 0,
                    color=[INK, PAPER, Paint('accent1', tint=60), Paint('dk2', shade=50)][i % 4], align=align, anchor=anchor, inset=3)
        items.append(Shape(20 + 95 * i, 20, 80, 50, geom, fill=paints[i % 8], line=paints[(i + 3) % 8], line_w=1 + i % 3,
                           dash=sorted(DASHES)[i % len(DASHES)], text=text if i != 7 else None, name=f"Shape {geom}",
                           adj={"adj": 25000} if geom == "roundRect" else {}, key=f"s{i}"))
    items.append(Shape(20, 100, 60, 40, fill=None, line=None, text=Text(["no fill"], size=8), key="plain"))
    items.append(Shape(120, 100, 60, 40, fill=PAPER, line=None, key="solid"))
    ends = sorted(ENDS)
    for i, end in enumerate(ends):
        y = 200 + 30 * i
        items.append(Line(20, y, 220, y, head=end, tail=ends[(i + 1) % len(ends)], dash=sorted(DASHES)[i % 5], width=0.4 + i))
    items += [Line(300, 300, 400, 200, tail="arrow", name="Diagonal"), Line(500, 200, 400, 300, head="oval"), Line(520, 300, 480, 260, tail="arrow"),
              Line(500, 400, 450, 450, tail="stealth", color=Paint("accent2", tint=50)),
              Line(600, 300, 600, 400, tail="triangle"),  # zero width
              Line(600, 420, 700, 420, tail="triangle"),  # zero height
              Line(0, 0, 0, 0.0 + 1)]  # almost zero, still valid
    items.append(Line(20, 70, 20, 100, start=("s0", 2), end=("plain", 0), tail="triangle", name="Glued 1"))
    items.append(Line(200, 70, 300, 100, start=("s1", 3), end=("solid", 1), tail="triangle"))
    items.append(Line(100, 70, 120, 100, start=("s2", 0), end=("s5", 2), head="triangle"))  # ellipse/triangle
    items.append(ScenePath([("M", 600, 500), ("L", 700, 500), ("C", 750, 500, 780, 560, 700, 600), ("L", 600, 600), ("Z",)],
                      color=Paint("accent1"), width=2, fill=Paint("accent2", tint=30), name="Filled path"))
    items.append(ScenePath([("M", 100, 500), ("C", 150, 450, 250, 650, 300, 500)], color=Paint("accent3"), width=1.5,
                      dash="dash", head="oval", tail="arrow"))
    items.append(ScenePath([("M", 100, 650), ("L", 300, 650)], color=None, fill=Paint("accent4"), width=1))  # degenerate
    return Scene("sequence", 900, 700, items, descr="Test diagram with every primitive.")


ORDER = {  # child order in the schema; items of equal rank are mutually exclusive
    "spPr": ["xfrm", ("prstGeom", "custGeom"), ("noFill", "solidFill"), "ln"],
    "ln": [("noFill", "solidFill"), "prstDash", "headEnd", "tailEnd"],
    "bodyPr": ["noAutofit"],
    "pPr": ["pStyle", "lnSpc", "spcBef", "spcAft", "buNone", "spacing", "jc"],
    "rPr": ["rFonts", "b", "i", "color", "sz", "szCs", "solidFill", "latin"],
    "custGeom": ["avLst", "gdLst", "ahLst", "cxnLst", "rect", "pathLst"],
    "xfrm": ["off", "ext", "chOff", "chExt"],
    "schemeClr": ["lumMod", "lumOff", "alpha"],
    "grpSp": ["nvGrpSpPr", "grpSpPr"],
    "sp": ["nvSpPr", "spPr", "txBody"],
    "cxnSp": ["nvCxnSpPr", "spPr"],
    "wsp": ["cNvPr", ("cNvSpPr", "cNvCnPr"), "spPr", "txbx", "bodyPr"],
    "txBody": ["bodyPr", "lstStyle", "p"],
}
LOOSE = {"grpSp", "txBody"}  # leading children in order, the rest free


def local(el: ET.Element) -> str:
    return el.tag.rpartition("}")[2]


def ranks(kind: str) -> dict[str, int]:
    return {n: i for i, group in enumerate(ORDER[kind]) for n in ((group,) if isinstance(group, str) else group)}


class SceneEmitTest(unittest.TestCase):
    def check_order(self, root: ET.Element) -> int:
        checked = 0
        for el in root.iter():
            kind = local(el)
            if kind not in ORDER:
                continue
            rank = ranks(kind)
            names = [local(c) for c in el if not (kind in LOOSE and local(c) not in rank)]
            self.assertTrue(all(n in rank for n in names), (kind, names))
            seq = [rank[n] for n in names]
            self.assertEqual(seq, sorted(seq), (kind, names))
            if kind not in {"schemeClr", "txBody"}:
                self.assertEqual(len(seq), len(set(seq)) if kind != "pPr" else len(seq), (kind, names))
            checked += 1
        return checked

    def word(self, scene: Scene | None = None, ids: dict | None = None):
        ids = ids if ids is not None else {"docpr": 1000, "shape": 5, "textbox": 1}
        drawing = build_scene_drawing(scene or demo_scene(), ids, "Figure 3")
        return drawing, ET.fromstring(ET.tostring(drawing)), ids

    def test_word_structure_and_ids(self):
        scene = demo_scene()
        drawing, root, ids = self.word(scene)
        self.assertNotIn(b"ns0:", ET.tostring(drawing))
        self.assertGreater(self.check_order(root), 100)
        docpr = root.find(f".//{WP}docPr")
        self.assertEqual((docpr.get("id"), docpr.get("name"), docpr.get("title"), docpr.get("descr")),
                         ("1000", "Figure 3", "Figure 3", scene.descr))
        wsps = root.findall(f".//{WPC}wpc/{WPS}wsp")
        self.assertEqual(len(wsps), len(scene.items))
        sids = [int(w.find(WPS + "cNvPr").get("id")) for w in wsps]
        self.assertEqual(sids, list(range(5, 5 + len(wsps))))
        self.assertEqual(ids, {"docpr": 1001, "shape": 5 + len(wsps), "textbox": 1 + sum(
            bool(i.text) for i in scene.items if isinstance(i, Shape))})
        self.assertEqual([w[-1].tag for w in wsps], [WPS + "bodyPr"] * len(wsps))
        self.assertEqual(sum(w.find(WPS + "cNvCnPr") is not None for w in wsps), sum(isinstance(i, Line) for i in scene.items))
        self.assertTrue(all(w.get(W + "val") for w in root.iter(W + "pStyle")))
        sizes = [int(e.get(W + "val")) for e in root.iter(W + "sz")]
        self.assertTrue(all(s >= 10 for s in sizes))
        tx = root.find(f".//{WPS}txbx")
        self.assertEqual(tx.find(f".//{W}pStyle").get(W + "val"), "DiagramText")
        self.assertIsNotNone(root.find(f".//{W}color[@{W}themeColor='dark1']"))
        self.assertIsNotNone(root.find(f".//{W}color[@{W}themeTint]"))

    def test_word_scaling(self):
        scene = demo_scene()
        _, root, _ = self.word(scene)
        k = min(468 / 900, 620 / 700)
        ext = root.find(f".//{WP}extent")
        self.assertEqual((int(ext.get("cx")), int(ext.get("cy"))), (emu(900 * k), emu(700 * k)))
        first = root.find(f".//{WPS}wsp")
        off = first.find(f".//{A}off")
        self.assertEqual(int(off.get("x")), emu(20 * k))
        self.assertEqual(int(first.find(f".//{A}ln").get("w")), emu(max(0.5, 1 * k)))
        sz = first.find(f".//{W}sz")
        self.assertEqual(int(sz.get(W + "val")), round(max(5.0, round(10 * k * 2) / 2) * 2))
        small = Scene("gitgraph", 100, 50, [Shape(0, 0, 100, 50, text=Text(["x"], size=9, inset=2))])
        _, root, _ = self.word(small)
        # No enlargement: the canvas spans the page width and the drawing stays at scale 1, centred.
        self.assertEqual(int(root.find(f".//{WP}extent").get("cx")), emu(468))
        self.assertEqual(int(root.find(f".//{A}off").get("x")), emu(184))
        self.assertEqual(int(root.find(f".//{A}ext").get("cx")), emu(100))
        self.assertEqual(int(root.find(f".//{W}sz").get(W + "val")), 18)
        self.assertEqual(root.find(f".//{WPS}bodyPr").get("lIns"), str(emu(2)))

    def test_lines_and_paths(self):
        for root in (self.word()[1], ET.fromstring(ET.tostring(scene_group(demo_scene(), 10, AREA)))):
            lines = [e for e in root.iter() if local(e) in {"wsp", "cxnSp"} and e.find(f".//{A}prstGeom[@prst='line']") is not None]
            flips = {(e.get("flipH"), e.get("flipV")) for e in (l.find(f".//{A}xfrm") for l in lines)}
            self.assertTrue({(None, None), ("1", None), (None, "1"), ("1", "1")} <= flips, flips)
            exts = {(x.get("cx"), x.get("cy")) for x in (l.find(f".//{A}ext") for l in lines)}
            self.assertTrue(any(cx == "0" for cx, _ in exts) and any(cy == "0" for _, cy in exts))
            kinds = {t.get("type") for l in lines for t in l.iter() if local(t) in {"headEnd", "tailEnd"}}
            self.assertEqual(kinds, ENDS - {"none"})
            paths = root.findall(f".//{A}custGeom")
            self.assertEqual(len(paths), 3)
            for geom in paths:
                path = geom.find(f"{A}pathLst/{A}path")
                for pt in path.iter(A + "pt"):
                    self.assertTrue(0 <= int(pt.get("x")) <= int(path.get("w")) and 0 <= int(pt.get("y")) <= int(path.get("h")))
            self.assertEqual([p.get("fill") for p in root.iter(A + "path")], [None, "none", None])
            self.assertEqual([c.tag for c in paths[0].find(f"{A}pathLst/{A}path")],
                             [A + t for t in ("moveTo", "lnTo", "cubicBezTo", "lnTo", "close")])
            self.assertEqual(len(paths[0].find(f"{A}pathLst/{A}path/{A}cubicBezTo")), 3)
            self.assertTrue(any(e.get("prst") == "roundRect" and e[0][0].get("fmla") == "val 25000" for e in root.iter(A + "prstGeom")))
            self.assertEqual({e.get("prst") for e in root.iter(A + "prstGeom")} - {"line"}, GEOMS)

    def test_glue(self):
        """Glue refers to the id of the keyed shape; indices follow the real connection sites of the preset."""
        names = {"r": "rect", "e": "ellipse", "t": "triangle", "c": "can"}
        shapes = [Shape(10 + 60 * i, 10, 50, 40, geom, fill=PAPER, name=f"n-{key}", key=key)
                  for i, (key, geom) in enumerate(names.items())]
        lines = [Line(10, 60, 70, 60, start=("r", 2), end=("e", 0)), Line(70, 70, 130, 70, start=("e", 3), end=("t", 1)),
                 Line(130, 80, 190, 80, start=("t", 2), end=("c", 3)), Line(10, 90, 190, 90, start=("c", 0), end=("r", 1))]
        scene = Scene("sequence", 250, 100, shapes + lines)
        expected = [("r", "2"), ("e", "0"), ("e", "6"), ("t", "1"), ("t", "3"), ("c", "4"), ("c", "1"), ("r", "1")]
        for root in (self.word(scene)[1], ET.fromstring(ET.tostring(scene_group(scene, 10, AREA)))):
            ids = {e.get("name"): e.get("id") for e in root.iter() if local(e) == "cNvPr"}
            glued = [e for e in root.iter() if local(e) in {"stCxn", "endCxn"}]
            self.assertEqual([(g.get("id"), g.get("idx")) for g in glued], [(ids[f"n-{k}"], i) for k, i in expected])

    def test_pptx_structure_scaling_and_colours(self):
        scene = demo_scene()
        group = scene_group(scene, 40, AREA)
        data = ET.tostring(group)
        self.assertNotIn(b"ns0:", data)
        root = ET.fromstring(data)
        self.assertGreater(self.check_order(root), 100)
        self.assertEqual(len(list(root.iter(P + "grpSp"))), 1)
        nv = root.find(f"{P}nvGrpSpPr/{P}cNvPr")
        self.assertEqual((nv.get("id"), nv.get("name"), nv.get("descr")), ("40", "Mermaid diagram", scene.descr))
        ids = [int(e.get("id")) for e in root.iter(P + "cNvPr")]
        self.assertEqual(ids, list(range(40, 41 + len(scene.items))))
        k = min(619 / 900, 236 / 700)
        xf = root.find(f"{P}grpSpPr/{A}xfrm")
        ext = (int(xf.find(A + "ext").get("cx")), int(xf.find(A + "ext").get("cy")))
        self.assertAlmostEqual(ext[0], 900 * k * 12700, delta=1)
        self.assertAlmostEqual(ext[1], 700 * k * 12700, delta=1)
        off = (int(xf.find(A + "off").get("x")), int(xf.find(A + "off").get("y")))
        self.assertAlmostEqual(off[0], AREA[0] + (AREA[2] - ext[0]) / 2, delta=1)
        self.assertAlmostEqual(off[1], AREA[1] + (AREA[3] - ext[1]) / 2, delta=1)
        self.assertEqual((xf.find(A + "chOff").attrib, xf.find(A + "chExt").attrib),
                         ({"x": "0", "y": "0"}, {"cx": str(900 * 12700), "cy": str(700 * 12700)}))
        first = root.find(P + "sp")
        self.assertEqual(first.find(f".//{A}off").get("x"), str(20 * 12700))  # unscaled coordinates
        self.assertEqual(int(first.find(f".//{A}ln").get("w")), emu(max(0.5, 1 * k)))
        self.assertEqual(int(first.find(f".//{A}rPr").get("sz")), round(max(5.0, round(10 * k * 2) / 2) * 100))
        self.assertEqual(first.find(f".//{A}bodyPr").get("lIns"), str(emu(3 * k)))
        self.assertEqual(first.find(f".//{A}bodyPr").get("wrap"), "none")
        schemes = {c.get("val") for c in root.iter(A + "schemeClr")}
        self.assertTrue({"tx1", "bg1", "tx2", "bg2", "accent1"} <= schemes)
        self.assertFalse(schemes & {"dk1", "lt1", "dk2", "lt2"})
        tint = next(c for c in root.iter(A + "schemeClr") if c.find(A + "lumOff") is not None and c.get("val") == "accent2")
        self.assertEqual([(c.tag.rpartition("}")[2], c.get("val")) for c in tint], [("lumMod", "30000"), ("lumOff", "70000")])
        alpha = next(c for c in root.iter(A + "schemeClr") if c.find(A + "alpha") is not None)
        self.assertEqual(alpha[-1].tag, A + "alpha")
        self.assertIsNone(root.find(f".//{P}cxnSp/{P}txBody"))
        self.assertEqual(sorted({e.get("typeface") for e in root.iter(A + "latin")}), ["+mn-lt", "Consolas"])
        self.assertTrue(all(int(e.get("sz")) >= 500 and int(e.get("sz")) % 50 == 0 for e in root.iter(A + "rPr")))
        # no text: no txBody; one paragraph per text line
        shapes = root.findall(P + "sp")
        self.assertEqual(sum(s.find(P + "txBody") is not None for s in shapes), len(GEOMS))  # all presets but one + "plain"
        self.assertEqual(len(shapes[0].findall(f"{P}txBody/{A}p")), 2)

    def test_pptx_small_scene_is_not_enlarged(self):
        scene = Scene("gitgraph", 100, 50, [Shape(0, 0, 100, 50, text=Text(["x"], size=9))])
        xf = scene_group(scene, 7, AREA).find(f"{P}grpSpPr/{A}xfrm")
        self.assertEqual(xf.find(A + "ext").attrib, {"cx": str(100 * 12700), "cy": str(50 * 12700)})

    def test_demo_documents(self):
        """Real packages with the demo scene; with SCENE_DEMO_DIR set the files are kept for inspection in Office."""
        target = os.environ.get("SCENE_DEMO_DIR")
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(target) if target else Path(tmp) / "out"
            out_dir.mkdir(parents=True, exist_ok=True)
            source = Path(tmp) / "x.md"
            source.write_text("# Diagram\n\nBefore.\n\n```mermaid\nflowchart LR\n A[Start] --> B[End]\n```\n\nAfter.\n",
                              encoding="utf-8")
            pptx, docx = out_dir / "demo.pptx", out_dir / "demo.docx"
            build_pptx([source], pptx, root=Path(tmp), report=False)
            build_docx([source], docx, root=Path(tmp), report=False)
            inject_pptx(pptx, demo_scene())
            inject_docx(docx, demo_scene())
            slide = next(ET.fromstring(d) for n, d in read_package(pptx).items() if n.startswith("ppt/slides/slide") and n.endswith(".xml")
                         and ET.fromstring(d).find(f".//{P}grpSp") is not None)
            self.assertEqual(len(list(slide.iter(P + "grpSp"))), 1)
            ids = [e.get("id") for e in slide.iter(P + "cNvPr")]
            self.assertEqual(len(ids), len(set(ids)))
            with zipfile.ZipFile(docx) as z:
                doc = ET.fromstring(z.read("word/document.xml"))
            self.assertEqual(len(list(doc.iter(WPC + "wpc"))), 1)
            self.assertEqual(len(list(doc.iter(WPS + "wsp"))), len(demo_scene().items))
            self.assertNotIn(b"ns0:", zipfile.ZipFile(docx).read("word/document.xml"))


def inject_pptx(path: Path, scene: Scene) -> None:
    """Replace the slide's flowchart group with the scene group, with fresh slide ids."""
    parts = read_package(path)
    for name, data in parts.items():
        if not (name.startswith("ppt/slides/slide") and name.endswith(".xml")):
            continue
        root = ET.fromstring(data)
        tree = root.find(f".//{P}spTree")
        old = tree.find(P + "grpSp")
        if old is None:
            continue
        xf = old.find(f"{P}grpSpPr/{A}xfrm")
        area = (int(xf.find(A + "off").get("x")), int(xf.find(A + "off").get("y")),
                int(xf.find(A + "ext").get("cx")), int(xf.find(A + "ext").get("cy")))
        index = list(tree).index(old)
        tree.remove(old)
        first = max(int(e.get("id")) for e in root.iter(P + "cNvPr")) + 1
        tree.insert(index, scene_group(scene, first, area))
        parts[name] = xml(root)
    write_package(path, parts)


def inject_docx(path: Path, scene: Scene) -> None:
    """Replace the flowchart drawing (w:drawing) in document.xml with the scene canvas."""
    parts = read_package(path)
    root = ET.fromstring(parts["word/document.xml"])
    ids = {"docpr": max(int(e.get("id")) for e in root.iter(WP + "docPr")) + 1,
           "shape": max(int(e.get("id")) for e in root.iter(WPS + "cNvPr")) + 1, "textbox": 1}
    for run in root.iter(W + "r"):
        old = run.find(W + "drawing")
        if old is not None and old.find(f".//{WPC}wpc") is not None:
            run.remove(old)
            run.append(build_scene_drawing(scene, ids, "Figure demo"))
            break
    parts["word/document.xml"] = serialize(root)
    write_package(path, parts)


if __name__ == "__main__":
    unittest.main()
