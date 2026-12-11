"""Markdown (GFM) → PowerPoint: one slide per H1, automatic pagination, editable native diagrams.

Pagination estimates text height (word wrap at calibrated widths, no font engine): blocks are
kept together in source order when they fit, shrunk by up to ``max_shrink`` first, and split
into "(cont.)" slides otherwise. Tables repeat their header row when split.
"""
from __future__ import annotations

import copy
import json
import math
import re
import subprocess
import tempfile
import textwrap
from pathlib import Path

from mermaid_ooxml.flowchart import MermaidUnsupported, detect_kind
from mermaid_ooxml.registry import build_scene
from mermaid_ooxml.scene import Profile, Scene
from mermaid_ooxml.theme import Theme

from .docx import theme_source
from .common import IMG, LINK, TODO_ALT, BuildError, display_path, gfm, require_pandoc, write_report
from .config import Settings
from .postprocess_pptx import postprocess_pptx
from .reference_pptx import build_reference

EMU = 12700
# Content area in points; set per build from the template (see configure()). 6 pt stay free for
# rendering differences between Office versions.
WIDTH, HEIGHT, TOP = 619.2, 280.0, 104.4
BODY, CODE, MIN_BODY, MIN_CODE, MAX_SHRINK = 18.0, 12.0, 14.0, 10.0, 0.20
SLIDE_PROFILE = Profile("pptx", 619.0, 236.0, 11.0)
MAX_SCALE = 2.2


def configure(area_emu, settings: Settings) -> None:
    """Set the module geometry from the template's content area (EMU) and the settings."""
    global WIDTH, HEIGHT, TOP, BODY, CODE, MIN_BODY, MIN_CODE, MAX_SHRINK, SLIDE_PROFILE, MAX_SCALE
    p = settings.pptx
    x, y, w, h = p.content_area if p.content_area else (v / EMU for v in area_emu)
    WIDTH, HEIGHT, TOP = w, h - 6, y
    BODY, CODE, MIN_BODY, MIN_CODE, MAX_SHRINK = p.body_size, p.code_size, p.min_body_size, p.min_code_size, p.max_shrink
    SLIDE_PROFILE = Profile("pptx", round(w, 1), round((h - 6) * 0.84, 1), 11.0)
    MAX_SCALE = p.diagram_max_scale


def scale_for(scene: Scene) -> float:
    """Largest scale for a diagram: flowcharts (laid out for a page) may grow to fill the slide."""
    return MAX_SCALE if scene.kind == "flowchart" else min(MAX_SCALE, 1.5)


def plain(node):
    if isinstance(node, list):
        return "".join(plain(x) for x in node)
    if not isinstance(node, dict):
        return ""
    kind, c = node.get("t"), node.get("c")
    if kind in {"Str", "Code", "CodeBlock"}:
        return c if kind == "Str" else c[-1]
    if kind in {"Space", "SoftBreak", "LineBreak"}:
        return " "
    if kind in {"Link", "Image", "Span"}:
        return plain(c[1])
    return plain(c)


def para(text, italic=False):
    words = re.split(r"(\s+)", text)
    inlines = [{"t": "Space"} if w.isspace() else {"t": "Str", "c": w} for w in words if w]
    return {"t": "Para", "c": [{"t": "Emph", "c": inlines}] if italic else inlines}


def notes(block):
    return block["t"] == "Div" and "notes" in block["c"][0][1]


def wrapped_lines(text, size, width, mono=False):
    """Word-wrapped line count; monospace fonts advance 0.60 em per character."""
    columns = max(1, int(width / (size * (.60 if mono else .53))))
    return sum(len(textwrap.wrap(line, columns, replace_whitespace=False,
                                drop_whitespace=True)) or 1 for line in text.splitlines() or [""])


def estimate(block, size=None, width=None):
    """Same heights and margins as the OOXML output, in points."""
    size = BODY if size is None else size
    width = WIDTH if width is None else width
    kind = block["t"]
    if kind in {"BulletList", "OrderedList"}:
        items = block["c"] if kind == "BulletList" else block["c"][1]
        return sum(sum(estimate(b, size, width - 28) for b in item) for item in items)
    if kind == "BlockQuote":
        return sum(estimate(b, size, width) for b in block["c"])
    if kind == "CodeBlock":
        return wrapped_lines(block["c"][1], size, width, True) * size * 1.25 + 4
    if kind == "Table":
        return sum(table_heights(block, size))
    return wrapped_lines(plain(block), size, width) * size * 1.28 + 4


def table_heights(block, size=None):
    size = CODE if size is None else size
    widths = table_widths(block)
    c = block["c"]
    rows = c[3][1] + [r for body in c[4] for r in body[2] + body[3]] + c[5][1]
    return [max((wrapped_lines(plain(cell[4]), size, w - 12) for cell, w in zip(row[1], widths)),
                default=1) * size * 1.21 + 5.5 for row in rows]


def block_size(block, scale=1):
    small = block["t"] in {"CodeBlock", "Table"}
    return max(MIN_CODE if small else MIN_BODY, (CODE if small else BODY) * scale)


def block_height(block, jobs, scale=1):
    if plain(block) in jobs:
        scene = jobs[plain(block)]
        cap = SLIDE_PROFILE.max_height
        return scene.height_pt * min(scale_for(scene), WIDTH / scene.width_pt, cap / scene.height_pt) * scale
    if has_image(block):
        return 190 * scale
    return estimate(block, block_size(block, scale))


# Vertical gap after tables and diagrams, which have no spacing of their own below.
GAP = 6


def gaps(group, jobs):
    return sum(GAP for b in group[:-1] if b["t"] == "Table" or plain(b) in jobs)


def fit_group(group, jobs):
    # Shrink by at most MAX_SHRINK; the minimum font sizes apply per block.
    steps = max(1, round(MAX_SHRINK * 500))
    for step in range(steps + 1):
        scale = 1 - step / 500
        if sum(block_height(b, jobs, scale) for b in group) + gaps(group, jobs) <= HEIGHT:
            return scale
    return None


def table_widths(table):
    c = table["c"]
    rows = c[3][1] + [r for body in c[4] for r in body[2] + body[3]] + c[5][1]
    n = len(c[2])
    if any(cell[2] != 1 or cell[3] != 1 for row in rows for cell in row[1]):
        raise ValueError("tables with merged cells need an explicit pagination rule")
    scores = [8.0] * n
    minimums = [60.0] * n
    for row in rows:
        for i, cell in enumerate(row[1]):
            scores[i] = max(scores[i], min(60, max((len(s) for s in plain(cell[4]).splitlines()), default=1)))
            longest = max((len(word) for word in plain(cell[4]).split()), default=1)
            minimums[i] = max(minimums[i], min(18, longest)*CODE*.56 + 18)
    # Every column gets a minimum width, then space proportional to its text.
    if sum(minimums) >= WIDTH:
        fractions = [w / sum(minimums) for w in minimums]
    else:
        spare = WIDTH - sum(minimums)
        fractions = [(m + spare*s/sum(scores))/WIDTH for m, s in zip(minimums, scores)]
    c[2] = [[col[0], {"t": "ColWidth", "c": f}] for col, f in zip(c[2], fractions)]
    return [WIDTH * f for f in fractions]


def split_table(block):
    c = block["c"]
    heads = c[3][1]
    rows = [r for body in c[4] for r in body[2] + body[3]] + c[5][1]
    group = []
    for row in rows:
        candidate = table_chunk(block, group + [row])
        if group and fit_group([candidate], {}) is None:
            yield table_chunk(block, group)
            group = []
        group.append(row)
        if fit_group([table_chunk(block, group)], {}) is None:
            raise ValueError("a table row does not fit at the minimum font size")
    if group or not rows:
        yield table_chunk(block, group)


def table_chunk(block, rows):
    result = copy.deepcopy(block)
    result["c"][4] = [[["", [], []], 0, [], copy.deepcopy(rows)]]
    result["c"][5][1] = []
    return result


def paginate(ast, jobs, warnings, counts, settings: Settings, theme: Theme | None = None, deck_title: str = ""):
    strings = settings.strings
    markers = tuple(settings.notes_markers)
    slides, title, content = [], None, []
    def flush():
        if title is None:
            return
        speaker = [b for b in content if notes(b)]
        groups, current = [], []
        pieces = []
        for block in content:
            if notes(block):
                continue
            kind = block["t"]
            if kind == "CodeBlock":
                lines = [p for line in block["c"][1].expandtabs(4).splitlines()
                         for p in (textwrap.wrap(line, 84, replace_whitespace=False, drop_whitespace=False) or [""])]
                # Balanced chunks, never a lone last line.
                count = max(1, math.ceil(len(lines) / math.floor((HEIGHT-4)/(MIN_CODE*1.25))))
                chunk = math.ceil(len(lines) / count)
                for start in range(0, len(lines), chunk):
                    b = copy.deepcopy(block)
                    b["c"][1] = "\n".join(lines[start:start + chunk])
                    pieces.append(b)
            elif kind == "Table":
                pieces.extend(split_table(block))
            elif kind in {"BulletList", "OrderedList"}:
                items = block["c"] if kind == "BulletList" else block["c"][1]
                for i, item in enumerate(items):
                    b = copy.deepcopy(block)
                    b["c"] = [item] if kind == "BulletList" else [[block["c"][0][0] + i, *block["c"][0][1:]], [item]]
                    pieces.append(b)
            else:
                pieces.append(block)
        for b in pieces:
            if fit_group(current + [b], jobs) is None and current:
                groups.append(current)
                current = []
            if fit_group([b], jobs) is None:
                raise ValueError("a block does not fit at the minimum font size: " + plain(b)[:80])
            current.append(b)
        if current:
            groups.append(current)
        # Move the boundary back when a continuation would hold a single short element.
        for i in range(len(groups)-1, 0, -1):
            if len(groups[i]) == 1 and block_height(groups[i][0], jobs) < 60:
                while len(groups[i-1]) > 1:
                    candidate = [groups[i-1][-1], *groups[i]]
                    if fit_group(candidate, jobs) is None:
                        break
                    groups[i].insert(0, groups[i-1].pop())
                    if sum(block_height(b, jobs) for b in groups[i]) >= 80:
                        break
                if len(groups[i]) == 1:
                    previous = groups[i-1][-1]
                    if previous["t"] == "CodeBlock":
                        lines = previous["c"][1].splitlines()
                        if len(lines) >= 4:
                            tail = copy.deepcopy(previous)
                            tail["c"][1] = "\n".join(lines[-3:])
                            if fit_group([tail, *groups[i]], jobs) is not None:
                                previous["c"][1] = "\n".join(lines[:-3])
                                groups[i].insert(0, tail)
                    elif previous["t"] == "Table":
                        rows = [r for body in previous["c"][4] for r in body[3]]
                        if len(rows) >= 4:
                            tail = table_chunk(previous, rows[-3:])
                            if fit_group([tail, *groups[i]], jobs) is not None:
                                groups[i-1][-1] = table_chunk(previous, rows[:-3])
                                groups[i].insert(0, tail)
        for i, group in enumerate(groups or [[]]):
            heading = copy.deepcopy(title)
            if i:
                heading["c"][2].extend([{"t": "Space"}, {"t": "Str", "c": strings["continued"]}])
                counts["continuation_slides"] += 1
            slides.extend([heading, *group, *copy.deepcopy(speaker)])
    for block in ast["blocks"]:
        if block["t"] == "Header" and block["c"][0] == 1:
            flush()
            title, content = block, []
        elif block["t"] == "HorizontalRule":
            continue
        else:
            if title is None:
                title = {"t": "Header", "c": [1, ["", [], []], para(deck_title or " ")["c"]]}
            if block["t"] == "BlockQuote" and plain(block).lstrip("* ").startswith(markers):
                block = {"t": "Div", "c": [["", ["notes"], []], block["c"]]}
            if block["t"] == "CodeBlock" and "mermaid" in block["c"][0][1]:
                source = block["c"][1]
                try:
                    scene = build_scene(source, SLIDE_PROFILE, theme)
                    token = f"MDPPTXDIAGRAM{len(jobs)+1:04d}"
                    jobs[token] = scene
                    warnings.extend(scene.warnings)
                    block = para(token)
                except MermaidUnsupported as exc:
                    warnings.append(str(exc))
                    counts["unsupported_diagrams"] += 1
                    kind = detect_kind(source)
                    block = para(f"[{strings['diagram_unsupported'].format(kind=kind)}]", True)
            content.append(block)
    flush()
    ast["blocks"] = slides
    return ast


def has_image(node):
    if isinstance(node, list):
        return any(has_image(x) for x in node)
    return isinstance(node, dict) and (node.get("t") == "Image" or has_image(node.get("c")))


def build_pptx(inputs: list[Path], out: Path, *, settings: Settings | None = None, root: Path | None = None,
               title: str = "", subtitle: str | None = None, pandoc: str = "pandoc", report: bool = True) -> dict:
    """Build ``out`` from ``inputs`` (concatenated in order). Returns counts, warnings and the theme."""
    settings = settings or Settings()
    require_pandoc(pandoc)
    strings = settings.strings
    root = (root or Path.cwd()).resolve()
    out = Path(out).resolve()
    files = [Path(p).resolve() for p in inputs]
    out.parent.mkdir(parents=True, exist_ok=True)
    warnings, jobs = [], {}
    counts = {"continuation_slides": 0, "missing_images": 0, "unsupported_diagrams": 0}
    subtitle = settings.pptx.subtitle if subtitle is None else subtitle
    try:
        with tempfile.TemporaryDirectory(prefix="mdoffice-") as tmp:
            reference = Path(tmp) / "reference.pptx"
            info = build_reference(settings.reference_pptx, reference, pandoc=pandoc, layouts=settings.pptx.layouts,
                                   theme_source=theme_source(settings), theme_fonts=settings.theme_fonts)
            configure(info["area"], settings)
            theme = Theme.load(reference)
            sources = []
            for file in files:
                def image(m, file=file):
                    alt, target = m.groups()
                    if re.match(r"https?:", target):
                        return m.group(0)
                    p = (file.parent / target).resolve()
                    if p.is_file():
                        return f"![{alt}](<{p.as_posix()}>)"
                    counts["missing_images"] += 1
                    warnings.append(f"{display_path(file, root)}: missing image {target}")
                    return f"[{strings['missing_image']}: {TODO_ALT.sub('', alt).strip()}]"
                sources.append(IMG.sub(image, LINK.sub(r"\1", file.read_text(encoding="utf-8"))))
            result = subprocess.run([pandoc, "-f", gfm(pandoc, "-tex_math_dollars-tex_math_gfm"), "-t", "json"],
                                    input="\n\n".join(sources), text=True, capture_output=True, check=True)
            ast = json.loads(result.stdout)
            first_h1 = next((plain(b["c"][2]) for b in ast["blocks"] if b["t"] == "Header" and b["c"][0] == 1), "")
            title = title or first_h1 or out.stem
            ast = paginate(ast, jobs, warnings, counts, settings, theme if settings.adapt_contrast else None, title)
            counts.update({"tables": sum(b["t"] == "Table" for b in ast["blocks"]),
                           "code_blocks": sum(b["t"] == "CodeBlock" for b in ast["blocks"]),
                           "images": sum(has_image(b) for b in ast["blocks"]),
                           "speaker_notes": sum(notes(b) for b in ast["blocks"])})
            ast["meta"]["title"] = {"t": "MetaInlines", "c": para(title)["c"]}
            if subtitle:
                ast["meta"]["subtitle"] = {"t": "MetaInlines", "c": para(subtitle)["c"]}
            # One Pandoc fragment per block avoids the implicit columns and slide breaks Pandoc adds
            # after tables/images. Post-processing reassembles the logical slides.
            logical, heading, body = [], None, []
            for block in ast["blocks"]:
                if block["t"] == "Header" and block["c"][0] == 1:
                    if heading is not None:
                        logical.append((heading, body))
                    heading, body = block, []
                else:
                    body.append(block)
            if heading is not None:
                logical.append((heading, body))
            fragments, plan = [], []
            for group_id, (heading, blocks) in enumerate(logical):
                visible = [b for b in blocks if not notes(b)]
                speaker = [b for b in blocks if notes(b)]
                scale = fit_group(visible, jobs) or 1
                y = TOP
                if len(visible) == 1 and plain(visible[0]) in jobs:  # a lone diagram is centred vertically
                    y += max(0.0, (HEIGHT - block_height(visible[0], jobs, scale)) / 2)
                for j, b in enumerate(visible or [para("")]):
                    h = block_height(b, jobs, scale)
                    plan.append(dict(group=group_id, y=y, height=h, size=block_size(b, scale),
                                     kind=b["t"], token=plain(b)))
                    fragments.extend([copy.deepcopy(heading), b, *(speaker if j == 0 else [])])
                    y += h + (GAP if b["t"] == "Table" or plain(b) in jobs else 0)
            ast["blocks"] = fragments
            result = subprocess.run([pandoc, "-f", "json", "-t", "pptx", "--slide-level=1",
                                     "--reference-doc", str(reference), "--resource-path", str(root), "-o", str(out)],
                                    input=json.dumps(ast, ensure_ascii=False), text=True, capture_output=True,
                                    check=True, cwd=root)
            warnings.extend(f"pandoc: {ln}" for ln in result.stderr.splitlines() if ln.strip())
            area = tuple(v * EMU for v in (info["area"][0] / EMU if not settings.pptx.content_area
                                           else settings.pptx.content_area[0], TOP, WIDTH, HEIGHT))
            counts.update(postprocess_pptx(out, reference, jobs, plan, area=area, list_style=info["list_style"],
                                           scale_for=scale_for, lang=strings["lang"], mono=settings.mono_font))
        from .check_pptx import check_pptx
        errors, _ = check_pptx(out)
        if errors:
            raise ValueError("; ".join(errors))
    except subprocess.CalledProcessError as exc:
        out.unlink(missing_ok=True)
        raise BuildError(f"pandoc failed: {exc.stderr}") from exc
    except ValueError as exc:
        out.unlink(missing_ok=True)
        raise BuildError(str(exc)) from exc
    if report:
        write_report(out, root, files, settings.reference_pptx, counts, warnings, {"theme": theme.name})
    return {"output": out, "counts": counts, "warnings": warnings, "theme": theme}
