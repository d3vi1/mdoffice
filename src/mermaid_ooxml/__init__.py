"""mermaid_ooxml: Mermaid diagrams as native, editable DrawingML for Word and PowerPoint.

    >>> from mermaid_ooxml import Theme, build_scene, SLIDE
    >>> theme = Theme.load("template.pptx")
    >>> scene = build_scene("sequenceDiagram\\n  A->>B: hi", SLIDE, theme)
    >>> group = to_pptx_group(scene, area=(457200, 1371600, 8229600, 4114800))   # <p:grpSp>
    >>> drawing = to_docx_drawing(scene)                                          # <w:drawing>
    >>> svg = to_svg(scene, theme)

No third-party dependencies. Colours are always theme references (``schemeClr``), so the
diagrams follow the document theme in Office; :class:`Theme` reads the actual palette to keep
labels readable and to colour previews.
"""
from __future__ import annotations

from .flowchart import MermaidUnsupported
from .registry import build_scene, diagram_kind
from .scene import DOC, SLIDE, Paint, Profile, Scene
from .scene_docx import build_scene_drawing as to_docx_drawing
from .scene_pptx import scene_group
from .svg import to_svg
from .theme import Theme, apply_color_scheme

__version__ = "0.1.0"


def to_pptx_group(scene: Scene, area: tuple[float, float, float, float], first_id: int = 100, **kwargs):
    """``<p:grpSp>`` for ``scene`` fitted in ``area`` (x, y, w, h in EMU). See ``scene_pptx.scene_group``."""
    return scene_group(scene, first_id, area, **kwargs)


__all__ = ["DOC", "SLIDE", "MermaidUnsupported", "Paint", "Profile", "Scene", "Theme", "apply_color_scheme",
           "build_scene", "diagram_kind", "to_docx_drawing", "to_pptx_group", "to_svg", "__version__"]
