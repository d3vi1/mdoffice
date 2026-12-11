# Contributing

Thanks for helping. A few rules keep the project easy to use and maintain.

## Ground rules

- **No runtime dependencies.** The package uses only the Python standard library.
  Pandoc is called as an external program; Mermaid CLI (`mmdc`) is an optional fallback.
- **Theme colours only.** Diagram shapes reference theme slots (`schemeClr`), never
  hard-coded RGB, so documents follow their theme. Use `Paint` in the scene model.
- **Editable output.** Shapes must stay native DrawingML (no images) and connectors
  should be glued to shapes where Office allows it.
- Python 3.11+, type hints, short functions, English identifiers and messages.

## Development

```sh
git clone https://github.com/d3vi1/mdoffice && cd mdoffice
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
python3 -m unittest discover -s tests      # needs pandoc on PATH for the Office tests
python3 examples/build.py                  # rebuild the demo documents
```

Rendering previews (`examples/build.py --previews`) additionally needs LibreOffice,
`pdftoppm` (poppler) and Pillow; they are not needed for normal development.

## Adding a diagram type

1. Write a parser + layout that produces a `Scene` (see `sequence.py`, `gitgraph.py`).
2. Register it in `registry.py`.
3. Add tests (parser, scene geometry, DOCX and PPTX emission) and an example to
   `examples/showcase/showcase.md`.

## Pull requests

- One topic per pull request, with tests.
- Run the test suite and `mdoffice check` on the example outputs.
- By contributing you agree that your contribution is licensed under Apache-2.0.
