"""Theme support: reading palettes, Office colour maths, contrast adaptation and re-theming."""
from __future__ import annotations

import io
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from mdoffice import Settings, build_docx
from mermaid_ooxml import DOC, Paint, Theme, apply_color_scheme, build_scene, to_svg
from mermaid_ooxml.scene import Shape
from mermaid_ooxml.theme import contrast, scheme_xml, transform

SUNLIT = {"dk1": "1D1D1F", "lt1": "FFFFFF", "dk2": "073B4C", "lt2": "F4F1EA", "accent1": "FFD166",
          "accent2": "06D6A0", "accent3": "118AB2", "accent4": "EF476F", "accent5": "073B4C", "accent6": "8D99AE"}
FLOW = "flowchart LR\n A[Start] --> B{Choice}\n B --> C[End]"


def pandoc_reference(name: str) -> dict[str, bytes]:
    data = subprocess.run(["pandoc", "--print-default-data-file", name], capture_output=True, check=True).stdout
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist()}


class ThemeTest(unittest.TestCase):
    def test_load_packages(self):
        for name in ("reference.docx", "reference.pptx"):
            with self.subTest(name=name):
                theme = Theme.from_parts(pandoc_reference(name), name)
                self.assertEqual(len(theme.colors), 12)
                self.assertTrue(all(len(v) == 6 for v in theme.colors.values()))
                self.assertEqual(theme.presentation, name.endswith("pptx"))

    def test_office_colour_maths(self):
        theme = Theme(colors={**Theme().colors, "accent1": "4472C4"})
        self.assertEqual(theme.rgb(Paint("accent1")), "4472C4")
        self.assertEqual(theme.rgb(Paint("accent1", tint=100)), "4472C4")
        self.assertEqual(theme.rgb(Paint("accent1", tint=0)), "FFFFFF")
        self.assertEqual(theme.rgb(Paint("accent1", shade=0)), "000000")
        self.assertEqual(transform("808080", lum_mod=0.5), "404040")
        self.assertAlmostEqual(contrast("000000", "FFFFFF"), 21.0, places=1)

    def test_presentation_colour_map(self):
        # A dark template maps the background (bg1) to dk1 and the text (tx1) to lt1.
        dark = Theme(presentation=True, clr_map={"bg1": "dk1", "tx1": "lt1"})
        self.assertEqual(dark.hex("dk1"), "FFFFFF")  # scene ink (dk1) is written as tx1 → lt1
        self.assertEqual(dark.hex("lt1"), "000000")  # scene paper (lt1) is written as bg1 → dk1
        self.assertTrue(dark.is_dark())

    def test_contrast_adaptation(self):
        theme = Theme(colors={**Theme().colors, **SUNLIT})
        plain = build_scene(FLOW, DOC)
        adapted = build_scene(FLOW, DOC, theme)
        start = lambda s: next(i for i in s.items if isinstance(i, Shape) and i.name == "Start")  # noqa: E731
        self.assertEqual(start(plain).text.color.scheme, "lt1")  # white on solid accent1 by default
        self.assertEqual(start(adapted).text.color.scheme, "dk1")  # pale yellow accent: dark text
        fill = theme.rgb(start(adapted).fill)
        self.assertGreaterEqual(contrast(theme.hex("dk1"), fill), 4.5)
        self.assertIn("#ffd166", to_svg(adapted, theme))

    def test_apply_color_scheme(self):
        parts = pandoc_reference("reference.pptx")
        n = apply_color_scheme(parts, scheme_xml("Sunlit", SUNLIT))
        self.assertGreaterEqual(n, 1)
        self.assertEqual(Theme.from_parts(parts).colors["accent1"], "FFD166")

    def test_build_with_theme_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            theme_file = Path(tmp) / "sunlit.xml"
            theme_file.write_bytes(scheme_xml("Sunlit", SUNLIT))
            src = Path(tmp) / "doc.md"
            src.write_text(f"# Doc\n\n```mermaid\n{FLOW}\n```\n", encoding="utf-8")
            out = Path(tmp) / "doc.docx"
            build_docx([src], out, settings=Settings(theme=theme_file), root=Path(tmp), report=False)
            self.assertEqual(Theme.load(out).colors["accent1"], "FFD166")


class FlowchartSyntaxTest(unittest.TestCase):
    def test_shapes_and_links(self):
        src = """flowchart LR
            a[(Database)] --> b{{Hexagon}} & c[/Lean/]
            b -.-> d([Stadium]) ==> e(((Double)))
            c ~~~ d
            d --o f@{ shape: doc, label: "Document" }
            f <--> g>Flag]
            g -- text --- h[["Sub #quot;routine#quot;"]]
        """
        scene = build_scene(src, DOC)
        shapes = {i.name: i.geom for i in scene.items if isinstance(i, Shape) and i.key}
        self.assertEqual(shapes["Database"], "can")
        self.assertEqual(shapes["Hexagon"], "hexagon")
        self.assertEqual(shapes["Lean"], "parallelogram")
        self.assertEqual(shapes["Stadium"], "flowChartTerminator")
        self.assertEqual(shapes["Document"], "flowChartDocument")
        self.assertEqual(shapes["Flag"], "homePlate")
        self.assertEqual(shapes['Sub "routine"'], "flowChartPredefinedProcess")
        edges = [i for i in scene.items if i.name.startswith("Edge ")]
        self.assertEqual(len(edges), 7)  # a→b, a→c, b→d, d→e, d→f, f→g, g→h; c~~~d is invisible
        self.assertTrue(any(getattr(e, "head", "") == "triangle" and e.tail == "triangle" for e in edges))
        self.assertTrue(any(e.tail == "oval" for e in edges))
        self.assertTrue(any(e.width == 3.0 for e in edges))

    def test_single_node_and_front_matter(self):
        scene = build_scene("---\ntitle: Node\n---\nflowchart LR\n    id1[This is the text in the box]", DOC)
        self.assertEqual(len([i for i in scene.items if isinstance(i, Shape)]), 1)


if __name__ == "__main__":
    unittest.main()
