"""mdoffice: Markdown + Mermaid → Word and PowerPoint, with native, theme-coloured diagrams."""
from __future__ import annotations

__version__ = "0.1.0"

from .config import Settings  # noqa: E402
from .docx import build_docx  # noqa: E402
from .pptx import build_pptx  # noqa: E402

__all__ = ["Settings", "build_docx", "build_pptx", "__version__"]
