"""Markdown (GFM) → Word, with native, theme-coloured Mermaid diagrams."""
from __future__ import annotations

import re
import subprocess
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from mermaid_ooxml.flowchart import MermaidUnsupported
from mermaid_ooxml.ns import NSMAP, W
from mermaid_ooxml.registry import build_scene
from mermaid_ooxml.scene import Profile
from mermaid_ooxml.theme import Theme

from .common import FENCE, IMG, LINK, RULE, TODO_ALT, BuildError, display_path, matches, png_via_mmdc, \
    require_pandoc, write_report, gfm
from .config import Settings
from .postprocess import DiagramJob, custom_style_block, front_matter, postprocess_docx
from .reference import build_reference

NS = {"w": NSMAP["w"]}


def page_area(reference: Path) -> tuple[float, float]:
    """Usable width and height (points) of the reference document's last section."""
    with zipfile.ZipFile(reference) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    sect = root.find(".//w:body/w:sectPr", NS)
    width, height = 468.0, 648.0
    if sect is not None:
        size, mar = sect.find("w:pgSz", NS), sect.find("w:pgMar", NS)
        if size is not None and mar is not None:
            def tw(el, key, default):  # twips → points
                return int(el.get(W + key, default)) / 20
            width = tw(size, "w", 11906) - tw(mar, "left", 1440) - tw(mar, "right", 1440)
            height = tw(size, "h", 16838) - tw(mar, "top", 1440) - tw(mar, "bottom", 1440)
    return width, height


def theme_source(settings: Settings):
    """Parts (or bare XML) of the package whose colour scheme should re-theme the output."""
    if settings.theme is None:
        return None
    path = Path(settings.theme)
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            return {n: z.read(n) for n in z.namelist()}
    return path.read_bytes()


def prepare(files: list[Path], root: Path, workdir: Path, stats: dict, warnings: list[str], settings: Settings,
            profile: Profile, theme: Theme | None):
    """Pre-process the Markdown; returns (text, DiagramJob[])."""
    out: list[str] = []
    jobs: list[DiagramJob] = []
    missing = settings.strings["missing_image"]
    for f in files:
        rel = display_path(f, root)
        lines = f.read_text(encoding="utf-8").splitlines()
        shift = matches(f, root, settings.shift_headings)
        seen_h1 = False
        i = 0
        while i < len(lines):
            line = lines[i]
            m = FENCE.match(line)
            if m:
                fence, lang = m.group(1), m.group(2).lower()
                j = i + 1
                while j < len(lines) and not lines[j].strip().startswith(fence):
                    j += 1
                block = lines[i + 1:j]
                if lang == "mermaid":
                    out.extend(_mermaid(block, f"{rel}:{i + 1}", jobs, workdir, stats, warnings, settings,
                                        profile, theme))
                else:
                    out.extend(lines[i:j + 1])
                i = j + 1
                continue
            i += 1
            if RULE.match(line):  # slide separators mean nothing in a document
                out.append("")
                continue
            line = LINK.sub(r"\1", line)  # links to other Markdown files become plain text
            if shift and line.startswith("#") and (hm := re.match(r"(#{1,5})(\s.*)", line)):
                if hm.group(1) == "#" and not seen_h1:
                    seen_h1 = True
                else:
                    line = "#" + line

            def img(mm, f=f):
                alt, target = mm.group(1), mm.group(2)
                if re.match(r"https?:", target):
                    return mm.group(0)
                p = (f.parent / target).resolve()
                if p.exists():
                    return f"![{alt}](<{p.as_posix()}>)"
                stats["missing_images"] += 1
                warnings.append(f"{rel}: missing image {target}")
                return f"[{missing}: {TODO_ALT.sub('', alt).strip()}]"
            line = IMG.sub(img, line)
            out.append(line)
        out.append("")
    return "\n".join(out), jobs


def _mermaid(block, where, jobs, workdir, stats, warnings, settings, profile, theme):
    source = "\n".join(block)
    try:
        scene = build_scene(source, profile, theme)
        warnings += [f"{where}: {w}" for w in scene.warnings]
        token = f"MDOFFICE-DIAGRAM-{len(jobs) + 1:04d}"
        jobs.append(DiagramJob(token, scene))
        stats["native_diagrams"] += 1
        return ["", custom_style_block("MdofficeDiagram", token).rstrip("\n"), ""]
    except MermaidUnsupported as exc:
        reason = str(exc)
    png = png_via_mmdc(source, workdir, stats["fallback_png"] + stats["fallback_code"] + 1) if settings.mmdc else None
    if png:
        stats["fallback_png"] += 1
        warnings.append(f"{where}: {reason}; rendered as PNG with mmdc")
        return ["", f"![](<{png.as_posix()}>)", ""]
    stats["fallback_code"] += 1
    warnings.append(f"{where}: {reason}; kept as a code block (mmdc unavailable or failed)")
    return ["", "```mermaid", *block, "```", ""]


def build_docx(inputs: list[Path], out: Path, *, settings: Settings | None = None, root: Path | None = None,
               title: str = "", pandoc: str = "pandoc", report: bool = True) -> dict:
    """Build ``out`` from ``inputs`` (concatenated in order). Returns counts, warnings and the theme."""
    settings = settings or Settings()
    require_pandoc(pandoc)
    files = [Path(f).resolve() for f in inputs]
    root = (root or Path.cwd()).resolve()
    out = Path(out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    strings = settings.strings
    with tempfile.TemporaryDirectory(prefix="mdoffice-") as tmp:
        workdir = Path(tmp)
        ref = workdir / "reference.docx"
        added = build_reference(settings.reference_docx, ref, pandoc, lang=strings["lang"], mono=settings.mono_font,
                                mono_fallback=settings.mono_fallback, theme_source=theme_source(settings),
                                theme_fonts=settings.theme_fonts)
        theme = Theme.load(ref)
        width, height = page_area(ref)
        profile = Profile("docx", width, min(600.0, height - 48), 8.5)
        stats = {"native_diagrams": 0, "fallback_png": 0, "fallback_code": 0, "missing_images": 0}
        warnings: list[str] = []
        text, jobs = prepare(files, root, workdir, stats, warnings, settings, profile,
                             theme if settings.adapt_contrast else None)
        title = title or next((m.group(1) for m in (re.match(r"#\s+(.*)", ln) for ln in text.splitlines()) if m),
                              out.stem)
        md = custom_style_block("Title", title)
        if settings.front_matter:
            md += front_matter(strings)
        md_path = workdir / "input.md"
        md_path.write_text(md + text, encoding="utf-8")
        cmd = [pandoc, "--from", gfm(pandoc, "+raw_attribute+fenced_divs-tex_math_dollars-tex_math_gfm"), "--to", "docx",
               "--reference-doc", str(ref), "--resource-path", str(root), str(md_path), "-o", str(out)]
        res = subprocess.run(cmd, capture_output=True, text=True, cwd=root)
        if res.returncode:
            raise BuildError(f"pandoc failed: {res.stderr.strip()}")
        warnings += [f"pandoc: {ln}" for ln in res.stderr.splitlines() if ln.strip()]
        post = postprocess_docx(out, jobs, title, settings=settings, page=(width, height))
    counts = {**stats, **post}
    if report:
        write_report(out, root, files, settings.reference_docx, counts, warnings,
                     {"theme": theme.name, "styles_added": added})
    return {"output": out, "counts": counts, "warnings": warnings, "theme": theme}
