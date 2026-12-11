# Changelog

## 0.1.0 – 2026-12-11

First public release.

- Markdown → DOCX and PPTX through Pandoc, with Mermaid code blocks turned into
  native, editable DrawingML (Word drawing canvas / PowerPoint group shapes).
- Diagram types: flowchart (most shapes, `@{ shape: … }`, link styles, `&` chains,
  edge labels), sequence diagrams (messages, activations, notes, loop/alt/opt/par/
  critical/break/rect blocks, autonumber) and git graphs (branches, merges,
  cherry-picks, tags, commit types, LR).
- Theme support: colours are theme references, so a diagram repaints when the
  document theme changes; `--theme` takes the colour (and optionally font) scheme
  from any .thmx/.docx/.pptx/.potx; label ink adapts to the theme for WCAG contrast.
- `mdoffice theme show|apply` to inspect or re-theme existing documents.
- `mdoffice preview` renders a diagram to a themed SVG.
- `mdoffice check` validates generated files; every build writes a JSON report.
- Gallery of Mermaid documentation examples as DOCX and PPTX in four themes.
