# mdoffice

[![CI](https://github.com/d3vi1/mdoffice/actions/workflows/ci.yml/badge.svg)](https://github.com/d3vi1/mdoffice/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![GitHub stars](https://img.shields.io/github/stars/d3vi1/mdoffice?style=social)](https://github.com/d3vi1/mdoffice/stargazers)
[![Sponsor](https://img.shields.io/badge/sponsor-%E2%9D%A4-ea4aaa?logo=githubsponsors)](https://github.com/sponsors/d3vi1)

**Markdown + Mermaid → Word and PowerPoint, with native, editable diagrams that follow the document theme.**

Write documentation and slides in plain Markdown, keep diagrams as Mermaid code, and get
`.docx` / `.pptx` files where every diagram is made of real Office shapes and connectors:
selectable, editable, searchable, crisp at any zoom, and **coloured by the document theme**.
Change the theme in Word or PowerPoint and the diagrams repaint with it.

![The same diagrams in five themes](docs/images/themes.png)

> ⭐ **If mdoffice is useful to you, please [star the repository](https://github.com/d3vi1/mdoffice/stargazers)**
> and consider [sponsoring its development](https://github.com/sponsors/d3vi1). Both help a lot.

- **Native DrawingML**, not pictures: a drawing canvas in Word, grouped shapes in PowerPoint,
  connectors glued to their shapes.
- **Theme colours everywhere**: shapes reference theme slots (`accent1…6`, `dk1/lt1`, `dk2/lt2`)
  instead of fixed RGB. Bring your corporate template or any `.thmx` and diagrams match it.
- **Readable on any palette**: mdoffice reads the theme's actual colours and picks dark or light
  label ink per shape to keep WCAG contrast (can be disabled with `--no-contrast`).
- **Zero Python dependencies**: standard library only. [Pandoc](https://pandoc.org) does the
  Markdown → Office conversion and is called as an external program.
- **Library and CLI**: `mermaid_ooxml` turns a Mermaid string into DrawingML XML you can put in
  any OOXML document; `mdoffice` is the full Markdown pipeline.

## Demos

The [`examples/output`](examples/output) folder has ready-built files:

| File | What it is |
|---|---|
| [`mermaid-gallery.docx`](examples/output/mermaid-gallery.docx) / [`.pptx`](examples/output/mermaid-gallery.pptx) | 152 examples from the [Mermaid documentation](https://mermaid.js.org) (flowcharts, sequence diagrams, git graphs), one per page/slide |
| `mermaid-gallery-{fjord,ember,sunlit}.docx/.pptx`, `-midnight.pptx` | The same gallery in other themes |
| [`showcase.docx`](examples/output/showcase.docx) / [`.pptx`](examples/output/showcase.pptx) | A short document with diagrams, a table and code |

Open any of them and pick another theme (PowerPoint: *Design → Variants → Colors*;
Word: *Design → Colors*): the diagrams change colour too.

![Gallery slides](docs/images/gallery.png)

Rebuild them with `python examples/build.py` (add `--previews` to regenerate the images above;
that needs LibreOffice, poppler and Pillow).

## Install

Requires Python 3.11+ and Pandoc 3.x on `PATH`.

```sh
pip install git+https://github.com/d3vi1/mdoffice
# Pandoc: brew install pandoc | sudo apt install pandoc | winget install JohnMacFarlane.Pandoc
```

Optional: [Mermaid CLI](https://github.com/mermaid-js/mermaid-cli) (`mmdc`) is used as a PNG
fallback for diagram types mdoffice can't draw natively yet.

## Command line

```sh
# Word document from one or more Markdown files (concatenated in order)
mdoffice docx intro.md design.md -o design.docx

# PowerPoint deck: H1 = section, H2 = slide; long slides are split automatically
mdoffice pptx talk.md -o talk.pptx --subtitle "December 2026"

# Use a corporate template, or only its colour scheme
mdoffice docx guide.md -o guide.docx -r company.dotx
mdoffice pptx talk.md  -o talk.pptx  -t examples/themes/ember.xml --theme-fonts

# Inspect or swap themes in existing files
mdoffice theme show company.potx
mdoffice theme apply examples/themes/fjord.xml talk.pptx -o talk-fjord.pptx

# Validate generated files; preview one diagram as SVG with a theme
mdoffice check guide.docx talk.pptx
mdoffice preview diagram.mmd -o diagram.svg -t company.pptx --profile pptx
```

Every build writes `<output>.build.json` with the diagrams found, how each was rendered and any
warnings (`--no-report` to skip). Settings can live in an `mdoffice.toml`; see
[`examples/mdoffice.toml`](examples/mdoffice.toml).

### Markdown conventions

- GitHub-flavoured Markdown; Mermaid in ` ```mermaid ` fenced blocks.
- Word: the first H1 is the document title (front page + table of contents), figures and tables
  get numbered captions, wide tables go to landscape sections.
- PowerPoint: blockquotes starting with `Notes` or `Speaker notes` (configurable) become speaker notes.
- Locales: `en` (default) and `ro` for captions and generated headings (`-l ro`).

## Library

```python
from mermaid_ooxml import Theme, build_scene, to_docx_drawing, to_pptx_group, to_svg, SLIDE

theme = Theme.load("company.pptx")                 # or .docx/.potx/.thmx/theme XML
scene = build_scene("""
sequenceDiagram
    Alice->>Bob: Hello
    Bob-->>Alice: Hi!
""", SLIDE, theme)

group = to_pptx_group(scene, area=(457200, 1371600, 8229600, 4114800))  # <p:grpSp> element
drawing = to_docx_drawing(scene)                                          # <w:drawing> element
svg = to_svg(scene, theme)                                                # themed SVG string

print(theme.palette())          # resolved RGB of every slot
```

`Theme` also offers `ink_for()`, `is_dark()` and `hex()`; `mermaid_ooxml.apply_color_scheme()`
re-themes whole packages.

## Supported Mermaid syntax

| Diagram | Supported |
|---|---|
| `flowchart` / `graph` | TB/TD/BT/LR/RL; classic shapes (`[ ]`, `( )`, `([ ])`, `[[ ]]`, `[( )]`, `(( ))`, `((( )))`, `{ }`, `{{ }}`, `[/ /]`, `[\ \]`, `[/ \]`, `[\ /]`, `> ]`) and `@{ shape: … }` names; `-->`, `---`, `-.->`, `==>`, `~~~`, `o`/`x` heads, bidirectional and long links; edge labels; `&` chains; Markdown strings, entity codes |
| `sequenceDiagram` | participants/actors, aliases, all arrow types, activations, notes, `loop`/`alt`/`else`/`opt`/`par`/`and`/`critical`/`option`/`break`/`rect`, `autonumber` |
| `gitGraph` | commits (id, type, tag), branches (order), checkout/switch, merge, cherry-pick, LR orientation |

Not yet: flowchart subgraphs (flattened), participant `@{ type }`, `box`, `create`/`destroy`,
gitGraph TB/BT, and other diagram types (class, state, ER, …), which fall back to `mmdc`
images when it is installed. Coverage of the Mermaid documentation examples:
flowcharts 97/108, sequence 24/37, git graphs 31/35.

## How theming works

1. The reference document (yours, or Pandoc's default) defines the theme.
2. `--theme` replaces its colour scheme (and fonts with `--theme-fonts`).
3. Diagrams are emitted with `<a:schemeClr>` references and tints, so Office resolves the colours
   at display time: changing the theme later still works.
4. At build time mdoffice resolves the palette like Office does (including `lumMod`/`lumOff` and
   the slide colour map) to choose label colours with enough contrast.

![Contrast adaptation off (left) and on (right) with a pale theme](docs/images/contrast.png)

## Licence

Apache-2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE). The gallery examples come from the
Mermaid documentation (MIT). Pandoc is GPL and is not bundled.

## Support the project

- ⭐ **Star** [d3vi1/mdoffice](https://github.com/d3vi1/mdoffice) so more people find it.
- 💖 **Sponsor** on [GitHub Sponsors](https://github.com/sponsors/d3vi1); see [SPONSOR.md](SPONSOR.md) for what it funds.
- 🐛 Report diagrams that render badly and send pull requests ([CONTRIBUTING.md](CONTRIBUTING.md)).
