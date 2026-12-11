"""Build examples/mermaid-docs/gallery.md from the examples in the Mermaid documentation.

  python tools/mermaid_docs_gallery.py DOCS_DIR > examples/mermaid-docs/gallery.md

DOCS_DIR holds flowchart.md, sequenceDiagram.md and gitgraph.md from
https://github.com/mermaid-js/mermaid/tree/master/packages/mermaid/src/docs/syntax (MIT licence).
Only the examples mdoffice renders natively, without warnings, are kept.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from mermaid_ooxml import DOC, SLIDE, MermaidUnsupported, build_scene

FILES = [("flowchart.md", "Flowcharts"), ("sequenceDiagram.md", "Sequence diagrams"), ("gitgraph.md", "Git graphs")]
BLOCK = re.compile(r"^(#{1,6})[ \t]+([^\n]*)$|```mermaid-example\n(.*?)```", re.M | re.S)


def examples(text: str):
    heading = ""
    for m in BLOCK.finditer(text):
        if m.group(2):
            heading = re.sub(r"[`*]|\{#.*\}|\(v\d.*?\)", "", m.group(2)).strip()
        else:
            yield heading, m.group(3).strip("\n")


def main(argv: list[str]) -> int:
    docs = Path(argv[1])
    out = ["# Mermaid documentation gallery", "",
           "Examples from the Mermaid documentation (https://mermaid.js.org, MIT licence), rendered as native,",
           "editable Office shapes. Only the examples mdoffice supports natively are included.", ""]
    stats = []
    for name, title in FILES:
        kept = total = 0
        seen, titles = set(), {}
        for heading, source in examples((docs / name).read_text(encoding="utf-8")):
            total += 1
            try:
                ok = all(not [w for w in build_scene(source, p).warnings if "scale" not in w] for p in (DOC, SLIDE))
            except (MermaidUnsupported, Exception):  # noqa: BLE001 - any failure means "skip"
                ok = False
            if not ok or source in seen:
                continue
            seen.add(source)
            kept += 1
            head = f"{title}: {heading}" if heading else title
            titles[head] = titles.get(head, 0) + 1
            if titles[head] > 1:
                head += f" ({titles[head]})"
            out += [f"# {head}", "", "```mermaid", source, "```", ""]
        stats.append(f"{title}: {kept}/{total}")
    print("\n".join(out))
    print("; ".join(stats), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
