"""Theme-aware adjustments of a laid-out :class:`Scene`.

Shapes are filled with theme slots (``accent1`` …), whose real colours depend on the document
theme: a label that is readable on a dark blue accent becomes unreadable on a pale yellow one.
:func:`adapt` resolves every filled text shape against the actual theme and switches the label
to ``dk1``/``lt1`` when its contrast falls below the WCAG threshold. The scene still references
theme slots only, so Office keeps following the theme.
"""
from __future__ import annotations

from .scene import Paint, Scene, Shape
from .theme import Theme, contrast

MIN_CONTRAST = 4.5  # WCAG AA for normal text


def adapt(scene: Scene, theme: Theme, min_contrast: float = MIN_CONTRAST) -> int:
    """Fix label colours in place; returns the number of labels changed."""
    changed = 0
    background = theme.hex("lt1")
    for item in scene.items:
        if not isinstance(item, Shape) or item.text is None:
            continue
        fill = theme.rgb(item.fill) if item.fill is not None else background
        current = theme.rgb(item.text.color)
        if contrast(current, fill) >= min_contrast:
            continue
        best = theme.ink_for(fill)
        if contrast(theme.hex(best), fill) > contrast(current, fill):
            item.text.color = Paint(best)
            changed += 1
    return changed
