"""Mermaid git graph: parser, semantics and layout (`mermaid_ooxml.gitgraph`)."""
from __future__ import annotations

import unittest
from itertools import combinations

from mermaid_ooxml.gitgraph import build
from mermaid_ooxml.flowchart import MermaidUnsupported
from mermaid_ooxml.scene import DOC, SLIDE, Line, Paint, Path, Shape

SIMPLE = """gitGraph
    commit id: "A"
    commit id: "B"
    branch feature
    commit id: "C"
    commit id: "D"
    checkout main
"""
MERGED = SIMPLE + """    commit id: "E"
    merge feature id: "M"
"""
FLOW = """gitGraph
    commit id: "init" tag: "v0.1"
    branch develop
    commit id: "setup"
    branch feature/login
    commit id: "form"
    commit id: "auth"
    checkout develop
    merge feature/login id: "m1"
    branch release/1.0
    commit id: "rc1" msg: "Fix versiune"
    checkout main
    branch hotfix
    commit id: "fix"
    checkout main
    merge hotfix id: "h1" tag: "v0.1.1"
    checkout release/1.0
    commit id: "rc2"
    checkout main
    merge release/1.0 id: "R" tag: "v1.0"
"""


def scene(source: str, profile=SLIDE):
    sc = build(source, profile)
    sc.validate()
    return sc


def commits(sc):
    return {s.key: s for s in sc.items if isinstance(s, Shape) and s.key}


def pills(sc):
    return [s for s in sc.items if isinstance(s, Shape) and s.geom == "flowChartTerminator"]


def edges(sc):
    return [i for i in sc.items if isinstance(i, (Line, Path)) and i.name.startswith("Link")]


def labels(sc):
    return [s for s in sc.items if isinstance(s, Shape) and s.text and not s.key and s.geom != "flowChartTerminator"
            and not s.name.startswith("Commit centre")]


def overlap(a: Shape, b: Shape) -> bool:
    return a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h


def texts(sc) -> list[str]:
    return [ln for s in sc.items if isinstance(s, Shape) and s.text for ln in s.text.lines]


class TypicalDiagrams(unittest.TestCase):
    def test_simple_both_profiles(self):
        for profile in (SLIDE, DOC):
            with self.subTest(profile=profile.name):
                sc = scene(SIMPLE, profile)
                self.assertEqual(sc.kind, "gitgraph")
                self.assertLessEqual(sc.width_pt, profile.max_width)
                self.assertLessEqual(sc.height_pt, 236)
                self.assertEqual(sorted(commits(sc)), ["commit-A", "commit-B", "commit-C", "commit-D"])
                self.assertEqual([p.text.lines[0] for p in pills(sc)], ["main", "feature"])
                self.assertEqual(sum(isinstance(e, Line) for e in edges(sc)), 2)
                self.assertEqual(sum(isinstance(e, Path) for e in edges(sc)), 1)
                self.assertEqual(sc.warnings, [])
                for ident in "ABCD":
                    self.assertIn(ident, texts(sc))

    def test_merge_both_profiles(self):
        for profile in (SLIDE, DOC):
            with self.subTest(profile=profile.name):
                sc = scene(MERGED, profile)
                self.assertLessEqual(sc.width_pt, profile.max_width)
                self.assertEqual(len(commits(sc)), 6)
                self.assertEqual(sum(isinstance(e, Line) for e in edges(sc)), 4)  # A-B, B-E, E-M, C-D
                self.assertEqual(sum(isinstance(e, Path) for e in edges(sc)), 2)  # B→C, D→M
                incoming = [e for e in edges(sc) if e.name.endswith("→ M") or "→ M (" in e.name]
                self.assertEqual(len(incoming), 2)
                self.assertIn("Merge M: feature → main", commits(sc)["commit-M"].name)
                self.assertEqual(sc.descr, "Git graph. main: A, B, E, M (merge from feature). "
                                           "feature: C, D (branched from B).")

    def test_slide_size_is_pleasant(self):
        sc = scene(MERGED, SLIDE)
        self.assertGreater(sc.width_pt, 0.6 * SLIDE.max_width)
        self.assertLess(sc.width_pt, 0.85 * SLIDE.max_width)

    def test_curves_have_expected_shape(self):
        sc = scene(MERGED)
        c = commits(sc)
        center = lambda k: (round(c[k].x + c[k].w / 2, 3), round(c[k].y + c[k].h / 2, 3))  # noqa: E731
        rounded = lambda p: [(cmd[0], *(round(v, 3) for v in cmd[1:])) for cmd in p.commands]  # noqa: E731
        out = next(e for e in edges(sc) if isinstance(e, Path) and "B → C" in e.name)
        (xb, yb), (xc, yc) = center("commit-B"), center("commit-C")
        self.assertEqual(rounded(out), [("M", xb, yb), ("C", xb, yc, xb, yc, xc, yc)])
        merge = next(e for e in edges(sc) if isinstance(e, Path) and "D → M" in e.name)
        (xd, yd), (xm, ym) = center("commit-D"), center("commit-M")
        self.assertEqual(rounded(merge), [("M", xd, yd), ("C", xm, yd, xm, yd, xm, ym)])


class Features(unittest.TestCase):
    def test_tags_types_and_messages(self):
        sc = scene("""gitGraph
            commit id: "A" tag: "v1.0" msg: "First release"
            commit id: "B" type: REVERSE
            commit id: "H" type: HIGHLIGHT
            commit
        """)
        self.assertIn("v1.0", texts(sc))
        self.assertIn("First release", texts(sc))
        c = commits(sc)
        self.assertEqual(c["commit-A"].geom, "ellipse")
        self.assertEqual(c["commit-H"].geom, "roundRect")
        self.assertGreater(c["commit-H"].w, c["commit-A"].w)
        crosses = [i for i in sc.items if isinstance(i, Line) and i.name.startswith("×")]
        self.assertEqual(len(crosses), 2)
        self.assertNotIn("#4", texts(sc))  # generated id: not shown
        self.assertEqual(len(c), 4)

    def test_merge_is_ring_with_centre(self):
        sc = scene(MERGED)
        m = commits(sc)["commit-M"]
        self.assertIsNone(m.fill.tint)
        self.assertEqual(m.fill.scheme, "lt1")
        self.assertTrue(any(s.name == "Commit centre M" for s in sc.items if isinstance(s, Shape)))

    def test_cherry_pick(self):
        sc = scene("""gitGraph
            commit id: "A"
            branch dev
            commit id: "X"
            checkout main
            cherry-pick id: "X"
        """)
        link = [e for e in edges(sc) if "cherry-pick" in e.name]
        self.assertEqual(len(link), 1)
        self.assertEqual(link[0].dash, "dash")
        self.assertIn("cherry-pick:X", texts(sc))
        self.assertIn("from X", [s for s in sc.items if isinstance(s, Shape) and "Cherry-pick" in s.name][0].name)
        self.assertIn("cherry-pick from X", sc.descr)

    def test_order_switch_and_main_name(self):
        sc = scene("""gitGraph
            commit id: "A"
            branch b1
            branch b2 order: 0
            switch b2
            commit id: "X"
            switch b1
            commit id: "Y"
        """)
        self.assertEqual([p.text.lines[0] for p in pills(sc)], ["main", "b2", "b1"])
        c = commits(sc)
        self.assertLess(c["commit-X"].y, c["commit-Y"].y)
        sc = scene('%%{init: {"gitGraph": {"mainBranchName": "trunk"}}}%%\ngitGraph LR:\n  commit id: "A"\n')
        self.assertEqual(pills(sc)[0].text.lines[0], "trunk")
        sc = scene('---\nconfig:\n  gitGraph:\n    mainBranchName: master\n---\n%% comentariu\ngitGraph:\n  commit id: "A"\n')
        self.assertEqual(pills(sc)[0].text.lines[0], "master")

    def test_branch_without_commits_has_pill(self):
        sc = scene('gitGraph\n  commit id: "A"\n  branch idle\n  checkout main\n  commit id: "B"\n')
        self.assertEqual([p.text.lines[0] for p in pills(sc)], ["main", "idle"])
        self.assertIn("idle: no commits", sc.descr)


class Layout(unittest.TestCase):
    SAMPLES = {"simple": SIMPLE, "merged": MERGED, "flow": FLOW}

    def test_no_overlapping_labels_or_dots(self):
        long_ids = 'gitGraph\n' + "".join(
            f'  commit id: "identificator-{i}" tag: "versiune-{i}.0" msg: "mesaj lung {i}"\n' for i in range(5))
        for name, src in {**self.SAMPLES, "long": long_ids}.items():
            for profile in (SLIDE, DOC):
                with self.subTest(sample=name, profile=profile.name):
                    sc = scene(src, profile)
                    boxes = labels(sc)
                    for a, b in combinations(boxes, 2):
                        self.assertFalse(overlap(a, b), (a.name, b.name))
                    for a in boxes:
                        for d in commits(sc).values():
                            self.assertFalse(overlap(a, d), (a.name, d.name))

    def test_everything_inside_scene(self):
        for name, src in self.SAMPLES.items():
            for profile in (SLIDE, DOC):
                with self.subTest(sample=name, profile=profile.name):
                    sc = scene(src, profile)
                    for it in sc.items:
                        pts = ([(it.x1, it.y1), (it.x2, it.y2)] if isinstance(it, Line)
                               else it.points() if isinstance(it, Path) else [])
                        for x, y in pts:
                            self.assertTrue(0 <= x <= sc.width_pt and 0 <= y <= sc.height_pt, (it.name, x, y))

    def test_fits_profile_width_when_possible(self):
        for profile in (SLIDE, DOC):
            self.assertLessEqual(scene(FLOW, profile).width_pt, profile.max_width + 0.01)
        many = "gitGraph\n" + "".join(f'  commit id: "x{i}"\n' for i in range(8)) + "  branch b\n" + "  commit\n" * 6
        self.assertLessEqual(scene(many, DOC).width_pt, DOC.max_width + 0.01)

    def test_oversized_graph_warns_instead_of_failing(self):
        sc = scene("gitGraph\n" + "  commit\n" * 60, DOC)
        self.assertGreater(sc.width_pt, DOC.max_width)
        self.assertTrue(sc.warnings)

    def test_lane_colours_cycle(self):
        sc = scene("gitGraph\n  commit id: \"A\"\n" + "".join(f"  branch b{i}\n  commit id: \"c{i}\"\n  checkout main\n"
                                                              for i in range(7)))
        c = commits(sc)
        self.assertEqual(c["commit-A"].fill, Paint("accent1"))
        self.assertEqual(c["commit-c0"].fill, Paint("accent2"))
        self.assertEqual(c["commit-c1"].fill, Paint("accent4", shade=75))
        self.assertEqual(c["commit-c5"].fill, Paint("accent1"))


class Errors(unittest.TestCase):
    def check(self, source: str):
        with self.assertRaises(MermaidUnsupported):
            build(source, SLIDE)

    def test_unsupported_semantics(self):
        self.check("gitGraph\n  commit\n  checkout nu-exista\n")
        self.check("gitGraph\n  commit\n  merge main\n")
        self.check("gitGraph\n  commit\n  merge nu-exista\n")
        self.check('gitGraph\n  commit id: "A"\n  commit id: "A"\n')
        self.check("gitGraph\n  commit\n  branch x\n  branch x\n")
        self.check("gitGraph\n  commit\n  cherry-pick id: \"Z\"\n")
        self.check('gitGraph\n  commit id: "A"\n  cherry-pick id: "A"\n')
        self.check("gitGraph\n  branch x\n  checkout main\n  merge x\n")

    def test_unsupported_syntax(self):
        self.check("gitGraph\n  commit\n  rebase main\n")
        self.check("gitGraph\n  commit bogus: 1\n")
        self.check("gitGraph\n  commit type: SHINY\n")
        self.check("gitGraph\n  commit id: \"A\" garbage\n")
        self.check("gitGraph\n  branch x order: abc\n")
        self.check("flowchart LR\n  A --> B\n")
        self.check("gitGraph\n")
        self.check("---\ntitle: x\ngitGraph\n  commit\n")

    def test_vertical_directions_fall_back(self):
        for head in ("gitGraph TB:", "gitGraph BT:"):
            self.check(f"{head}\n  commit\n")
        scene("gitGraph LR:\n  commit\n")


if __name__ == "__main__":
    unittest.main()
