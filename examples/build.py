"""Rebuild the demo documents (and, with --previews, the README images).

  python examples/build.py [--previews]

Outputs go to examples/output/: the Mermaid documentation gallery and the showcase, once with the
default Office theme and once per theme in examples/themes/. Every diagram references theme
colours, so opening any of these files and picking another theme (Design → Themes/Variants in
PowerPoint, Design → Colours in Word) repaints the diagrams too.

--previews needs LibreOffice (soffice), pdftoppm and Pillow; it writes docs/images/*.png.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))

from mdoffice import Settings, build_docx, build_pptx  # noqa: E402

SOURCES = {"mermaid-gallery": HERE / "mermaid-docs" / "gallery.md", "showcase": HERE / "showcase" / "showcase.md"}
THEMES = [None, "fjord", "ember", "sunlit", "midnight"]
DARK = {"midnight"}  # light text on a dark background: slides only (Word pages stay white)


def build(out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    built = []
    for name, source in SOURCES.items():
        for theme in THEMES:
            settings = Settings(theme=HERE / "themes" / f"{theme}.xml" if theme else None)
            stem = f"{name}-{theme}" if theme else name
            built.append(build_pptx([source], out_dir / f"{stem}.pptx", settings=settings, root=HERE,
                                    report=False)["output"])
            if theme not in DARK:
                built.append(build_docx([source], out_dir / f"{stem}.docx", settings=settings, root=HERE,
                                        report=False)["output"])
    return built


def _pages(pptx: Path, tmp: Path, pages: list[int], dpi: int = 60) -> list[Path]:
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(tmp), str(pptx)],
                   check=True, capture_output=True, timeout=600)
    pdf = tmp / (pptx.stem + ".pdf")
    out = []
    for p in pages:
        prefix = tmp / f"{pptx.stem}-{p}"
        subprocess.run(["pdftoppm", "-r", str(dpi), "-f", str(p), "-l", str(p), "-png", "-singlefile", str(pdf),
                        str(prefix)], check=True)
        out.append(prefix.with_suffix(".png"))
    return out


def _grid(images, cols: int, out: Path, pad: int = 8, label=None) -> None:
    from PIL import Image, ImageDraw
    ims = [Image.open(i).convert("RGB") for i in images]
    w, h = max(i.width for i in ims), max(i.height for i in ims)
    rows = (len(ims) + cols - 1) // cols
    top = 22 if label else 0
    sheet = Image.new("RGB", (cols * w + (cols + 1) * pad, rows * (h + top) + (rows + 1) * pad), (230, 232, 236))
    draw = ImageDraw.Draw(sheet)
    for k, im in enumerate(ims):
        x, y = pad + (k % cols) * (w + pad), pad + (k // cols) * (h + top + pad)
        if label:
            draw.text((x + 4, y + 4), label[k], fill=(40, 40, 40))
        sheet.paste(im, (x, y + top))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, optimize=True)


def previews(out_dir: Path) -> None:
    images = ROOT / "docs" / "images"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        # One slide per diagram type, under every theme.
        rows, labels = [], []
        for theme in THEMES:
            stem = f"showcase-{theme}" if theme else "showcase"
            rows += _pages(out_dir / f"{stem}.pptx", tmp, [3, 4, 5])
            labels += [f"{theme or 'office'} theme"] * 3
        _grid(rows, 3, images / "themes.png", label=labels)
        # A page of the gallery (Office theme).
        _grid(_pages(out_dir / "mermaid-gallery.pptx", tmp, list(range(2, 14)), dpi=40), 4, images / "gallery.png")
    # Contrast adaptation: a pale accent with and without it.
    try:
        import cairosvg
    except ImportError:
        return
    from mermaid_ooxml import DOC, Theme, build_scene, to_svg
    theme = Theme.load(HERE / "themes" / "sunlit.xml")
    src = "flowchart LR\n  A[Start] --> B{Ready?}\n  B -->|yes| C[Ship]\n  B -->|no| D[Fix]\n  D --> B"
    import io

    from PIL import Image
    shots = []
    for th in (None, theme):  # left: no adaptation, right: label ink adapted to the theme
        svg = to_svg(build_scene(src, DOC, th), theme)
        shots.append(Image.open(io.BytesIO(cairosvg.svg2png(bytestring=svg.encode(), scale=1.4))).convert("RGB"))
    w, h = shots[0].size
    sheet = Image.new("RGB", (2 * w + 18, h + 12), "#c8c8c8")
    for i, shot in enumerate(shots):
        sheet.paste(shot, (6 + i * (w + 6), 6))
    sheet.save(images / "contrast.png")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--previews", action="store_true")
    ap.add_argument("--out", type=Path, default=HERE / "output")
    a = ap.parse_args()
    if not shutil.which("pandoc"):
        print("pandoc is required", file=sys.stderr)
        return 2
    for path in build(a.out):
        print(path.relative_to(ROOT) if path.is_relative_to(ROOT) else path)
    if a.previews:
        previews(a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
