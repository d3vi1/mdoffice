"""Command-line interface: ``mdoffice docx|pptx|check|preview|theme``."""
from __future__ import annotations

import argparse
import io
import sys
import zipfile
from pathlib import Path

from . import __version__
from .common import BuildError
from .config import LOCALES, Settings


def _settings(a) -> Settings:
    s = Settings.load(a.config)
    over = {}
    if a.locale:
        over["locale"] = a.locale
    if a.theme:
        over["theme"] = str(Path(a.theme).resolve())
    if getattr(a, "reference", None):
        key = "reference_docx" if a.cmd == "docx" else "reference_pptx"
        over[key] = str(Path(a.reference).resolve())
    if a.theme_fonts:
        over["theme_fonts"] = True
    if a.no_contrast:
        over["adapt_contrast"] = False
    return s.merge(over) if over else s


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("inputs", nargs="+", type=Path, help="Markdown files, concatenated in order")
    p.add_argument("-o", "--output", required=True, type=Path)
    p.add_argument("-c", "--config", type=Path, help="mdoffice.toml (default: ./mdoffice.toml if present)")
    p.add_argument("-r", "--reference", type=Path, help="template (.docx/.dotx or .pptx/.potx)")
    p.add_argument("-t", "--theme", type=Path,
                   help="take the colour scheme from this .thmx/.docx/.pptx/.potx/.dotx or theme XML")
    p.add_argument("--theme-fonts", action="store_true", help="also take the theme's font scheme")
    p.add_argument("-l", "--locale", choices=sorted(LOCALES))
    p.add_argument("--title", default="")
    p.add_argument("--root", type=Path, help="resource root for relative images (default: current folder)")
    p.add_argument("--no-contrast", action="store_true", help="do not adapt label colours to the theme")
    p.add_argument("--pandoc", default="pandoc")
    p.add_argument("--no-report", action="store_true", help="do not write <output>.build.json")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mdoffice", description="Markdown + Mermaid → Word/PowerPoint with native, "
                                 "theme-coloured diagrams.")
    ap.add_argument("--version", action="version", version=f"mdoffice {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    _common(sub.add_parser("docx", help="build a Word document"))
    pp = sub.add_parser("pptx", help="build a PowerPoint presentation")
    _common(pp)
    pp.add_argument("--subtitle", default=None)
    ck = sub.add_parser("check", help="check generated .docx/.pptx files")
    ck.add_argument("files", nargs="+")
    pv = sub.add_parser("preview", help="render one Mermaid diagram to a themed SVG")
    pv.add_argument("source", type=Path)
    pv.add_argument("-o", "--output", required=True, type=Path)
    pv.add_argument("--profile", choices=("docx", "pptx"), default="docx")
    pv.add_argument("-t", "--theme", type=Path)
    th = sub.add_parser("theme", help="show a theme's palette or re-theme a document")
    tsub = th.add_subparsers(dest="action", required=True)
    show = tsub.add_parser("show", help="print the colour and font scheme")
    show.add_argument("file", type=Path)
    apply = tsub.add_parser("apply", help="copy the colour scheme of SOURCE into DOCUMENT")
    apply.add_argument("source", type=Path)
    apply.add_argument("document", type=Path)
    apply.add_argument("-o", "--output", required=True, type=Path)
    apply.add_argument("--fonts", action="store_true", help="copy the font scheme too")
    a = ap.parse_args(argv)
    try:
        return _run(a)
    except (BuildError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _run(a) -> int:
    if a.cmd in {"docx", "pptx"}:
        settings = _settings(a)
        if a.cmd == "docx":
            from .docx import build_docx
            res = build_docx(a.inputs, a.output, settings=settings, root=a.root, title=a.title, pandoc=a.pandoc,
                             report=not a.no_report)
        else:
            from .pptx import build_pptx
            res = build_pptx(a.inputs, a.output, settings=settings, root=a.root, title=a.title,
                             subtitle=a.subtitle, pandoc=a.pandoc, report=not a.no_report)
        for w in res["warnings"]:
            print(f"warning: {w}", file=sys.stderr)
        counts = ", ".join(f"{k}={v}" for k, v in res["counts"].items() if v)
        print(f"{res['output'].name}: theme “{res['theme'].name}”; {counts}")
        return 0
    if a.cmd == "check":
        from .check import main as check_main
        return check_main(a.files)
    if a.cmd == "preview":
        from mermaid_ooxml.svg import main as svg_main
        args = [str(a.source), str(a.output), "--profile", a.profile]
        if a.theme:
            args += ["--theme", str(a.theme)]
        return svg_main(args)
    from mermaid_ooxml.theme import Theme, apply_color_scheme
    if a.action == "show":
        t = Theme.load(a.file)
        print(f"{t.name}  (major font: {t.major_font}, minor font: {t.minor_font})")
        for slot, value in t.colors.items():
            print(f"  {slot:<9} #{value}")
        if t.clr_map:
            print("  colour map: " + ", ".join(f"{k}→{v}" for k, v in sorted(t.clr_map.items())))
        return 0
    src = a.source.read_bytes()
    if zipfile.is_zipfile(io.BytesIO(src)):
        with zipfile.ZipFile(io.BytesIO(src)) as z:
            src = {n: z.read(n) for n in z.namelist()}
    with zipfile.ZipFile(a.document) as z:
        infos = z.infolist()
        parts = {i.filename: z.read(i.filename) for i in infos}
    n = apply_color_scheme(parts, src, fonts=a.fonts)
    with zipfile.ZipFile(a.output, "w", zipfile.ZIP_DEFLATED) as z:
        for info in infos:
            z.writestr(info, parts[info.filename])
    print(f"{a.output}: {n} theme part(s) updated")
    return 0 if n else 1


if __name__ == "__main__":
    sys.exit(main())
