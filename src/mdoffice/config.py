"""Settings for a build: locale strings, fonts, templates, theme override and PowerPoint layout.

Settings come from defaults, an optional ``mdoffice.toml`` and command-line flags, in that order::

    locale = "ro"
    reference_docx = "templates/corporate.dotx"
    reference_pptx = "templates/corporate.potx"
    theme = "themes/brand.thmx"        # palette (colour scheme) for diagrams and styles
    shift_headings = ["*/slides/*"]    # in these files every H1 after the first becomes H2

    [pptx]
    notes_markers = ["Speaker notes"]
    [pptx.layouts]                     # template layout name -> name Pandoc expects
    "Corporate - Cover" = "Title Slide"
    "Corporate - Text" = "Title and Content"
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields, replace
from pathlib import Path

LOCALES: dict[str, dict] = {
    "en": {"lang": "en-US", "contents": "Contents", "figures": "List of Figures", "tables": "List of Tables",
           "figure": "Figure", "table": "Table", "missing_image": "Missing image", "continued": "(cont.)",
           "notes_markers": ["Notes", "Speaker notes"], "diagram_unsupported": "Mermaid diagram “{kind}”: no native rendering"},
    "ro": {"lang": "ro-RO", "contents": "Cuprins", "figures": "Index de figuri", "tables": "Index de tabele",
           "figure": "Figura", "table": "Tabelul", "missing_image": "Imagine lipsă", "continued": "(cont.)",
           "notes_markers": ["Note", "Note pentru prezentator"],
           "diagram_unsupported": "Diagramă Mermaid „{kind}”: fără reprezentare nativă"},
}


@dataclass
class PptxSettings:
    layouts: dict[str, str] = field(default_factory=dict)
    notes_markers: list[str] | None = None  # None → locale default
    subtitle: str = ""
    body_size: float = 18.0
    code_size: float = 12.0
    min_body_size: float = 14.0
    min_code_size: float = 10.0
    max_shrink: float = 0.20
    # Content area in points (x, y, w, h); None → taken from the "Title and Content" layout.
    content_area: list[float] | None = None
    diagram_max_scale: float = 2.2


@dataclass
class Settings:
    locale: str = "en"
    reference_docx: Path | None = None
    reference_pptx: Path | None = None
    theme: Path | None = None
    theme_fonts: bool = False
    mono_font: str = "Consolas"
    mono_fallback: str = "Courier New"
    shift_headings: list[str] = field(default_factory=list)
    title_placeholder: str = "[Document title]"
    front_matter: bool = True
    heading1_page_break: bool = True
    captions: bool = True
    landscape_tables: bool = True
    adapt_contrast: bool = True
    mmdc: bool = True
    pptx: PptxSettings = field(default_factory=PptxSettings)

    @property
    def strings(self) -> dict:
        if self.locale not in LOCALES:
            raise ValueError(f"unknown locale {self.locale!r} (available: {', '.join(LOCALES)})")
        return LOCALES[self.locale]

    @property
    def notes_markers(self) -> list[str]:
        return self.pptx.notes_markers or self.strings["notes_markers"]

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        """Defaults, then ``path`` (or ``./mdoffice.toml`` when present). Relative paths resolve
        against the config file's folder."""
        settings = cls()
        if path is None:
            candidate = Path("mdoffice.toml")
            path = candidate if candidate.is_file() else None
        if path is None:
            return settings
        data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
        base = Path(path).resolve().parent
        return settings.merge(data, base)

    def merge(self, data: dict, base: Path | None = None) -> "Settings":
        known = {f.name for f in fields(self)} - {"pptx"}
        values = {}
        for key, value in data.items():
            if key == "pptx":
                continue
            if key not in known:
                raise ValueError(f"unknown setting {key!r}")
            if key in {"reference_docx", "reference_pptx", "theme"} and value:
                value = Path(value)
                value = value if value.is_absolute() or base is None else base / value
            values[key] = value
        pptx = self.pptx
        if "pptx" in data:
            pknown = {f.name for f in fields(PptxSettings)}
            unknown = set(data["pptx"]) - pknown
            if unknown:
                raise ValueError(f"unknown [pptx] settings: {sorted(unknown)}")
            pptx = replace(pptx, **data["pptx"])
        return replace(self, **values, pptx=pptx)
