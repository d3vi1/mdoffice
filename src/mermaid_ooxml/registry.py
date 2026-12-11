"""Entry point of the diagram pipeline: Mermaid source → laid-out :class:`Scene`."""
from __future__ import annotations

import re

from .flowchart import MermaidUnsupported, detect_kind, layout_flowchart, parse_flowchart
from .scene import DOC, Profile, Scene

KINDS = {"flowchart": "flowchart", "graph": "flowchart", "sequencediagram": "sequence", "gitgraph": "gitgraph"}


def diagram_kind(source: str) -> str | None:
    """``flowchart`` / ``sequence`` / ``gitgraph`` for a supported diagram, else ``None``."""
    # YAML front matter and %%{init}%% directives may precede the diagram header.
    body = re.sub(r"\A\s*---\n.*?\n---[ \t]*\n", "", source, flags=re.S)
    body = re.sub(r"%%\{.*?\}%%", "", body, flags=re.S)
    return KINDS.get(detect_kind(body).rstrip(":"))


def scene_kind(source: str) -> str | None:
    """Backwards-compatible alias of :func:`diagram_kind` restricted to non-flowchart kinds."""
    kind = diagram_kind(source)
    return kind if kind in {"sequence", "gitgraph"} else None


def build_scene(source: str, profile: Profile = DOC, theme=None) -> Scene:
    """Parse and lay out ``source`` for ``profile``. Raises :class:`MermaidUnsupported`.

    With a :class:`~mermaid_ooxml.theme.Theme`, label colours are adapted for contrast
    against the actual theme colours (the output still references theme slots).
    """
    kind = diagram_kind(source)
    if kind == "flowchart":
        from .flowchart_scene import to_scene
        chart = parse_flowchart(source)
        scene = to_scene(layout_flowchart(chart), profile)
    elif kind == "sequence":
        from .sequence import build
        scene = build(source, profile)
    elif kind == "gitgraph":
        from .gitgraph import build
        scene = build(source, profile)
    else:
        raise MermaidUnsupported(f"diagram type `{detect_kind(source)}` is not supported natively")
    try:
        scene.validate()
    except AssertionError as exc:  # layout bug: a fallback is better than a broken file
        raise MermaidUnsupported(f"invalid scene: {exc}") from exc
    if theme is not None:
        from .adapt import adapt
        adapt(scene, theme)
    return scene
