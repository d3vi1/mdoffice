"""OOXML themes: read the colour scheme of a document, resolve theme colours, pick readable ink.

Diagrams are always emitted with *theme colour references* (``schemeClr``), never with
hard-coded RGB, so Word and PowerPoint repaint them whenever the document theme changes.
This module is what lets the rest of the code *reason* about those colours:

* :meth:`Theme.load` reads the ``a:clrScheme`` (and font scheme) from a ``.docx``,
  ``.dotx``, ``.pptx``, ``.potx``, ``.thmx`` or a bare ``theme1.xml``;
* :meth:`Theme.rgb` resolves a :class:`~mermaid_ooxml.scene.Paint` to RGB exactly the way
  Office does (``lumMod``/``lumOff`` in HSL space);
* :meth:`Theme.ink_for` chooses ``dk1`` or ``lt1`` for text on a given fill, so labels stay
  legible with light *and* dark accents;
* :func:`apply_color_scheme` copies the palette of one theme into another package.
"""
from __future__ import annotations

import colorsys
import io
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from .ns import A, P

SLOTS = ("dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6",
         "hlink", "folHlink")
# PresentationML/WordprocessingML aliases resolved through the colour map.
ALIASES = {"tx1": "dk1", "bg1": "lt1", "tx2": "dk2", "bg2": "lt2",
           "text1": "dk1", "background1": "lt1", "text2": "dk2", "background2": "lt2",
           "dark1": "dk1", "light1": "lt1", "dark2": "dk2", "light2": "lt2"}

_PRESENTATION = {"dk1": "tx1", "lt1": "bg1", "dk2": "tx2", "lt2": "bg2"}

# Office 2013–2022 default theme ("Office Theme").
OFFICE = {"dk1": "000000", "lt1": "FFFFFF", "dk2": "44546A", "lt2": "E7E6E6", "accent1": "4472C4",
          "accent2": "ED7D31", "accent3": "A5A5A5", "accent4": "FFC000", "accent5": "5B9BD5",
          "accent6": "70AD47", "hlink": "0563C1", "folHlink": "954F72"}


class ThemeError(ValueError):
    pass


def _hex(rgb: tuple[float, float, float]) -> str:
    return "".join(f"{max(0, min(255, round(c * 255))):02X}" for c in rgb)


def _rgb(hex_: str) -> tuple[float, float, float]:
    return tuple(int(hex_[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def _linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(hex_: str) -> float:
    """WCAG relative luminance of an ``RRGGBB`` colour."""
    r, g, b = (_linear(c) for c in _rgb(hex_))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio between two ``RRGGBB`` colours (1–21)."""
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def transform(hex_: str, lum_mod: float = 1.0, lum_off: float = 0.0, tint: float | None = None,
              shade: float | None = None) -> str:
    """Apply DrawingML colour transforms (fractions 0–1) to ``RRGGBB``."""
    r, g, b = _rgb(hex_)
    if tint is not None:  # a:tint: mix towards white
        r, g, b = (1 - (1 - c) * tint for c in (r, g, b))
    if shade is not None:  # a:shade: mix towards black
        r, g, b = (c * shade for c in (r, g, b))
    if lum_mod != 1.0 or lum_off:
        h, l, s = colorsys.rgb_to_hls(r, g, b)
        l = max(0.0, min(1.0, l * lum_mod + lum_off))
        r, g, b = colorsys.hls_to_rgb(h, l, s)
    return _hex((r, g, b))


@dataclass
class Theme:
    """The colour and font scheme of an OOXML theme."""
    name: str = "Office Theme"
    colors: dict[str, str] = field(default_factory=lambda: dict(OFFICE))
    major_font: str = "Calibri Light"
    minor_font: str = "Calibri"
    # PresentationML colour map (bg1 → lt1 …); dark templates swap it.
    clr_map: dict[str, str] = field(default_factory=dict)
    # True for presentations: the emitters write dk1/lt1 as tx1/bg1 there, so they follow ``clr_map``.
    presentation: bool = False
    source: str = ""

    # ------------------------------------------------------------------ loading
    @classmethod
    def default(cls) -> "Theme":
        return cls()

    @classmethod
    def from_xml(cls, data: bytes, source: str = "") -> "Theme":
        root = ET.fromstring(data)
        scheme = root.find(f".//{A}clrScheme")
        if scheme is None:
            raise ThemeError(f"no a:clrScheme in {source or 'theme XML'}")
        colors = dict(OFFICE)
        for slot in SLOTS:
            node = scheme.find(A + slot)
            if node is None or not len(node):
                continue
            value = node[0]
            if value.tag == A + "srgbClr":
                colors[slot] = value.get("val", colors[slot]).upper()
            elif value.tag == A + "sysClr":
                colors[slot] = (value.get("lastClr") or {"windowText": "000000", "window": "FFFFFF"}
                                .get(value.get("val", ""), colors[slot])).upper()
        fonts = root.find(f".//{A}fontScheme")
        major = minor = None
        if fonts is not None:
            major = fonts.find(f"{A}majorFont/{A}latin")
            minor = fonts.find(f"{A}minorFont/{A}latin")
        return cls(name=root.get("name") or scheme.get("name") or "Theme", colors=colors,
                   major_font=(major.get("typeface") if major is not None else None) or "Calibri Light",
                   minor_font=(minor.get("typeface") if minor is not None else None) or "Calibri",
                   source=source)

    @classmethod
    def load(cls, path: str | Path) -> "Theme":
        """Theme of a Word/PowerPoint document or template, a ``.thmx`` or a theme XML file."""
        path = Path(path)
        data = path.read_bytes()
        if not zipfile.is_zipfile(io.BytesIO(data)):
            return cls.from_xml(data, str(path))
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            parts = {n: z.read(n) for n in z.namelist()}
        return cls.from_parts(parts, str(path))

    @classmethod
    def from_parts(cls, parts: dict[str, bytes], source: str = "") -> "Theme":
        part, clr_map = theme_part(parts)
        theme = cls.from_xml(parts[part], f"{source}:{part}")
        theme.clr_map = clr_map
        theme.presentation = part.startswith("ppt/")
        return theme

    # ---------------------------------------------------------------- resolving
    def slot(self, name: str) -> str:
        """Canonical scheme slot for ``name`` (``tx1``/``bg1``… go through the colour map)."""
        if self.presentation and name in _PRESENTATION:
            name = _PRESENTATION[name]
        if name in self.clr_map:
            return self.clr_map[name]
        return ALIASES.get(name, name)

    def hex(self, name: str) -> str:
        return self.colors[self.slot(name)]

    def rgb(self, paint) -> str:
        """``RRGGBB`` of a :class:`~mermaid_ooxml.scene.Paint`, as rendered by Office.

        ``Paint`` tints/shades are emitted as ``lumMod``/``lumOff`` (see ``scene_docx.Mapper``),
        so they are resolved in HSL space here too. ``alpha`` is composited over ``lt1``.
        """
        base = self.hex(paint.scheme)
        if paint.tint is not None:
            base = transform(base, lum_mod=paint.tint / 100, lum_off=1 - paint.tint / 100)
        if paint.shade is not None:
            base = transform(base, lum_mod=paint.shade / 100)
        if paint.alpha is not None:
            bg, a = _rgb(self.hex("lt1")), paint.alpha / 100
            base = _hex(tuple(c * a + b * (1 - a) for c, b in zip(_rgb(base), bg)))
        return base

    def ink_for(self, fill_hex: str, candidates: tuple[str, ...] = ("dk1", "lt1")) -> str:
        """The candidate slot with the best contrast against ``fill_hex``."""
        return max(candidates, key=lambda c: contrast(self.hex(c), fill_hex))

    def is_dark(self) -> bool:
        """True when the page/slide background (``bg1``) is dark."""
        return luminance(self.hex("bg1")) < 0.3

    def palette(self) -> dict[str, str]:
        """Slot → ``RRGGBB``, including the ``tx1``/``bg1`` aliases."""
        out = dict(self.colors)
        for alias in ("tx1", "bg1", "tx2", "bg2"):
            out[alias] = self.hex(alias)
        return out


# ------------------------------------------------------------------- packages
def _rels(parts: dict[str, bytes], owner: str) -> list[tuple[str, str]]:
    """(type, absolute target) pairs of the relationships of part ``owner``."""
    rels = posixpath.join(posixpath.dirname(owner), "_rels", posixpath.basename(owner) + ".rels")
    if rels not in parts:
        return []
    out = []
    for rel in ET.fromstring(parts[rels]):
        if rel.get("TargetMode") == "External":
            continue
        target = rel.get("Target", "")
        target = target.lstrip("/") if target.startswith("/") else posixpath.normpath(
            posixpath.join(posixpath.dirname(owner), target))
        out.append((rel.get("Type", ""), target))
    return out


def theme_part(parts: dict[str, bytes]) -> tuple[str, dict[str, str]]:
    """Name of the theme part that governs the document body, plus the PresentationML colour map."""
    if "word/document.xml" in parts:
        for kind, target in _rels(parts, "word/document.xml"):
            if kind.endswith("/theme") and target in parts:
                return target, {}
    masters = sorted(n for n in parts if re.fullmatch(r"ppt/slideMasters/slideMaster\d+\.xml", n))
    if masters:
        master = masters[0]
        clr_map = {}
        node = ET.fromstring(parts[master]).find(P + "clrMap")
        if node is not None:
            clr_map = {k: v for k, v in node.attrib.items() if k in ALIASES}
        for kind, target in _rels(parts, master):
            if kind.endswith("/theme") and target in parts:
                return target, clr_map
    candidates = sorted(n for n in parts if re.fullmatch(r"(word|ppt|theme/theme)/theme/theme\d+\.xml", n)
                        or re.fullmatch(r"theme/theme/theme\d+\.xml", n))
    if candidates:
        return candidates[0], {}
    raise ThemeError("package has no theme part")


_SCHEME = re.compile(rb"<(?P<p>[A-Za-z_][\w.-]*:)?(?P<tag>clrScheme|fontScheme)\b.*?</(?P=p)(?P=tag)>", re.S)


def _block(data: bytes, tag: str) -> tuple[bytes, bytes] | None:
    for m in _SCHEME.finditer(data):
        if m.group("tag").decode() == tag:
            return m.group(0), (m.group("p") or b"")
    return None


def apply_color_scheme(parts: dict[str, bytes], source: "dict[str, bytes] | bytes", fonts: bool = False) -> int:
    """Copy the colour scheme (and optionally the font scheme) of ``source`` into every theme of ``parts``.

    ``source`` is the parts of another package or a bare theme XML. Returns the number of
    theme parts changed. The edit is textual so the rest of each theme part is preserved byte for byte.
    """
    src = source if isinstance(source, (bytes, bytearray)) else source[theme_part(source)[0]]
    changed = 0
    for name in [n for n in parts if re.fullmatch(r"(word|ppt)/theme/theme\d+\.xml", n)]:
        data = parts[name]
        for tag in ("clrScheme",) + (("fontScheme",) if fonts else ()):
            new, old = _block(src, tag), _block(data, tag)
            if not new or not old:
                continue
            block, prefix = new
            if prefix != old[1]:
                block = re.sub(rb"(</?)" + re.escape(prefix), rb"\1" + old[1], block) if prefix else \
                    re.sub(rb"(</?)(?=[A-Za-z])", rb"\1" + old[1], block)
            data = data.replace(old[0], block, 1)
        if data != parts[name]:
            parts[name] = data
            changed += 1
    return changed


def scheme_xml(name: str, colors: dict[str, str]) -> bytes:
    """A minimal ``a:clrScheme`` document (usable as ``source`` for :func:`apply_color_scheme`)."""
    body = "".join(f"<a:{slot}><a:srgbClr val=\"{colors.get(slot, OFFICE[slot]).upper()}\"/></a:{slot}>"
                   for slot in SLOTS)
    return (f'<a:theme xmlns:a="{A[1:-1]}" name="{name}"><a:themeElements>'
            f'<a:clrScheme name="{name}">{body}</a:clrScheme></a:themeElements></a:theme>').encode()

