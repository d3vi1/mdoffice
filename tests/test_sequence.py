"""Mermaid sequence diagram → Scene: parsing, layout, profile limits and rejection of unsupported syntax."""
from __future__ import annotations

import unittest

from mermaid_ooxml.flowchart import MermaidUnsupported
from mermaid_ooxml.registry import build_scene
from mermaid_ooxml.scene import DOC, SLIDE, Line, Path, Shape

WEB = """sequenceDiagram
    participant B as Browser with a web app
    participant A as API service in a container
    participant P as PostgreSQL database
    B->>A: GET /
    A-->>B: index.html from the static root
    B->>A: GET /assets/... for JavaScript and CSS
    A-->>B: Compiled static resources
    B->>A: GET /api/items?page=1
    A->>P: Query through the ORM driver
    P-->>A: Rows
    A-->>B: JSON
"""


def scene(src: str, profile=SLIDE):
    sc = build_scene(src if src.lstrip().startswith(("---", "%%")) else "sequenceDiagram\n" + src, profile)
    sc.validate()
    return sc


def named(sc, prefix: str) -> list:
    return [it for it in sc.items if it.name.startswith(prefix)]


def texts(sc) -> list[str]:
    return [ln for it in sc.items if isinstance(it, Shape) and it.text for ln in it.text.lines]


class WebDiagram(unittest.TestCase):
    def test_profiles(self):
        for profile, headers in ((SLIDE, 3), (DOC, 6)):
            with self.subTest(profile=profile.name):
                sc = build_scene(WEB, profile)
                sc.validate()
                self.assertEqual(sc.kind, "sequence")
                self.assertLessEqual(sc.width_pt, profile.max_width)
                self.assertLessEqual(sc.height_pt, profile.max_height if profile == SLIDE else 300)
                self.assertEqual(len(named(sc, "Participant ")), headers)
                self.assertEqual(sc.warnings, [])
                for label in ("GET /", "index.html from the static root", "JSON", "Rows"):
                    self.assertIn(label, texts(sc))
                self.assertIn("API service in a container", sc.descr)

    def test_slide_fills_width_and_is_compact(self):
        sc = build_scene(WEB, SLIDE)
        self.assertGreater(sc.width_pt, 0.85 * SLIDE.max_width)
        self.assertLessEqual(sc.height_pt, 236)

    def test_messages(self):
        sc = build_scene(WEB, SLIDE)
        lines = [it for it in sc.items if isinstance(it, Line) and it.name.startswith("Message ")]
        self.assertEqual(len(lines), 8)
        self.assertEqual([ln.dash for ln in lines], ["solid", "dash", "solid", "dash", "solid", "solid", "dash", "dash"])
        self.assertTrue(all(ln.tail == "triangle" and ln.head == "none" for ln in lines))

    def test_lifelines_first_and_dashed(self):
        sc = build_scene(WEB, SLIDE)
        self.assertTrue(all(it.name.startswith("Lifeline") and it.dash == "dash" for it in sc.items[:3]))


class Syntax(unittest.TestCase):
    def test_arrow_types(self):
        src = "\n".join(f"A{op}B: m{i}" for i, op in enumerate(["->>", "-->>", "->", "-->", "-x", "--x", "-)", "--)", "<<->>", "<<-->>"]))
        sc = scene(src)
        msgs = {it.name.split(": ")[1]: it for it in sc.items if isinstance(it, Line) and it.name.startswith("Message ")}
        self.assertEqual((msgs["m0"].dash, msgs["m0"].tail), ("solid", "triangle"))
        self.assertEqual((msgs["m1"].dash, msgs["m1"].tail), ("dash", "triangle"))
        self.assertEqual((msgs["m2"].dash, msgs["m2"].tail), ("solid", "none"))
        self.assertEqual(msgs["m3"].dash, "dash")
        self.assertEqual(msgs["m6"].tail, "arrow")
        self.assertEqual(msgs["m7"].dash, "dash")
        self.assertEqual((msgs["m8"].head, msgs["m8"].tail), ("triangle", "triangle"))
        self.assertEqual(msgs["m9"].dash, "dash")
        for k in ("m4", "m5"):  # the X: no arrow head, two short strokes at the end
            self.assertEqual(msgs[k].tail, "none")
        self.assertEqual(len(named(sc, "Message 5: m4: end")), 2)
        self.assertEqual(msgs["m5"].dash, "dash")

    def test_actor_and_implicit_participants(self):
        sc = scene("actor U as User\nU->>S: hello<br/>world\nS->>T: x")
        self.assertEqual([it.name for it in named(sc, "Actor ") if isinstance(it, Shape) and it.geom == "ellipse"],
                         ["Actor User: head"])
        self.assertEqual(len(named(sc, "Participant ")), 2)
        self.assertIn("hello", texts(sc))
        self.assertIn("world", texts(sc))

    def test_activations(self):
        sc = scene("A->>+B: ask\nB->>+B: nested\nB-->>-A: answer\nB-->>-A: done")
        bars = [it for it in sc.items if isinstance(it, Shape) and it.name.startswith("Activation")]
        self.assertEqual(len(bars), 2)
        self.assertEqual(len({round(b.x, 1) for b in bars}), 2)  # nested activations are offset sideways
        self.assertTrue(all(b.w == 7 and b.geom == "rect" for b in bars))
        sc = scene("A->>B: x\nactivate B\nB->>A: y\ndeactivate B")
        self.assertEqual(len(named(sc, "Activation")), 1)

    def test_notes(self):
        sc = scene("A->>B: x\nNote left of A: left\nNote right of B: right\nNote over A,B: over both")
        notes = named(sc, "Note")
        self.assertEqual(len(notes), 3)
        self.assertTrue(all(n.geom == "foldedCorner" for n in notes))
        over = notes[2]
        a, b = (it for it in sc.items if isinstance(it, Shape) and it.name.startswith("Participant "))
        self.assertLessEqual(over.x, a.x + a.w / 2)
        self.assertGreaterEqual(over.x + over.w, b.x + b.w / 2)

    def test_self_message(self):
        sc = scene("A->>A: compute\nA->>B: x")
        loop = next(it for it in sc.items if isinstance(it, Path))
        self.assertEqual(len(loop.commands), 4)
        self.assertEqual(loop.tail, "triangle")
        label = named(sc, "Message text 1")[0]
        self.assertGreater(label.x, max(p[0] for p in loop.points()) - 1)

    def test_autonumber(self):
        sc = scene("autonumber 5 5\nA->>B: x\nB-->>A: y\nautonumber off\nA->>B: z")
        circles = [it for it in sc.items if isinstance(it, Shape) and it.geom == "ellipse"]
        self.assertEqual([c.text.lines[0] for c in circles], ["5", "10"])

    def test_nested_blocks(self):
        src = """loop Fiecare minut
            A->>B: ping
            alt Succes
                B-->>A: ok
            else Failure
                B-->>A: eroare
            end
            par Unu
                A->>B: a
            and Doi
                A->>B: b
            end
        end
        rect rgb(1,2,3)
            A->>B: highlighted
        end"""
        sc = scene(src)
        frames = [it for it in sc.items if isinstance(it, Shape) and it.name.startswith("Block ")]
        self.assertEqual([f.name.split()[1] for f in frames], ["loop", "alt", "par"])
        outer, alt, par = frames
        for inner in (alt, par):
            self.assertLess(outer.x, inner.x)
            self.assertGreater(outer.x + outer.w, inner.x + inner.w)
            self.assertLess(inner.y, inner.y + inner.h)
            self.assertLessEqual(inner.y + inner.h, outer.y + outer.h)
        self.assertEqual(len(named(sc, "Separator")), 2)
        self.assertEqual({t.geom for t in named(sc, "Label of block")}, {"homePlate"})
        self.assertIn("[Failure]", texts(sc))
        self.assertEqual(len(named(sc, "Highlight")), 1)

    def test_title_comments_front_matter_and_init(self):
        src = "---\ntitle: x\n---\n%%{init: {'theme': 'base'}}%%\nsequenceDiagram\n%% comment\n\ntitle: My title\nA->>B: hello;\n"
        sc = scene(src)
        self.assertIn("My title", texts(sc))
        self.assertIn("hello", texts(sc))

    def test_unsupported(self):
        for src in ("box Grup\nparticipant A\nend\nA->>B: x", "create participant C\nA->>C: x", "link A: Doc @ http://x",
                    "A->>B: x\nend", "loop x\nA->>B: y", "else x", "alt x\nand y\nend", "participant A@{ \"type\": \"database\" }"):
            with self.subTest(src=src), self.assertRaises(MermaidUnsupported):
                build_scene("sequenceDiagram\n" + src, SLIDE)
        with self.assertRaises(MermaidUnsupported):
            build_scene("sequenceDiagram", SLIDE)


class Geometry(unittest.TestCase):
    STRESS = """sequenceDiagram
    autonumber
    actor U as Utilizator
    participant W as Web application with a fairly long name
    participant S as Serviciu
    U->>+W: Opens the start page of the application
    W->>+S: Cere sesiune
    S->>S: Validates the access token
    Note right of S: Valabil 15 minute
    S-->>-W: Sesiune
    loop Fiecare minut
        alt Succes
            W->>U: Refresh
        else Eroare
            W--xU: Failure
        end
    end
    Note over U,S: The end
    W-->>-U: Gata
"""

    def test_everything_inside_bounds(self):
        for profile in (SLIDE, DOC):
            sc = build_scene(self.STRESS, profile)
            sc.validate()
            for it in sc.items:
                if isinstance(it, Line):
                    pts = [(it.x1, it.y1), (it.x2, it.y2)]
                elif isinstance(it, Path):
                    pts = it.points()
                else:
                    continue
                for x, y in pts:
                    self.assertTrue(0 <= x <= sc.width_pt and 0 <= y <= sc.height_pt, (it.name, x, y))

    def test_message_labels_do_not_overlap(self):
        for profile in (SLIDE, DOC):
            sc = build_scene(self.STRESS, profile)
            boxes = named(sc, "Message text")
            self.assertGreaterEqual(len(boxes), 6)
            for i, a in enumerate(boxes):
                for b in boxes[i + 1:]:
                    apart = a.x + a.w <= b.x or b.x + b.w <= a.x or a.y + a.h <= b.y or b.y + b.h <= a.y
                    self.assertTrue(apart, (a.name, b.name))

    def test_label_sits_above_its_line(self):
        sc = build_scene(WEB, SLIDE)
        lines = [it for it in sc.items if isinstance(it, Line) and it.name.startswith("Message ")]
        boxes = named(sc, "Message text")
        for ln, box in zip(lines, boxes):
            self.assertLessEqual(box.y + box.h, ln.y1)
            self.assertGreater(box.y + box.h, ln.y1 - 4)

    def test_long_labels_are_wrapped_within_profile(self):
        src = "\n".join(f"P{i}->>P{i + 1}: " + "a very long label that has to be wrapped " * 2 for i in range(5))
        sc = build_scene("sequenceDiagram\n" + src, DOC)
        sc.validate()
        self.assertTrue(any(len(it.text.lines) > 1 for it in named(sc, "Message text")))


if __name__ == "__main__":
    unittest.main()
