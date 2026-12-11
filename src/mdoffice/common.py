"""Helpers shared by the Word and PowerPoint builders."""
from __future__ import annotations

import datetime as dt
import fnmatch
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*([A-Za-z0-9_+-]*)")
IMG = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
LINK = re.compile(r"(?<!!)\[([^\]]+)\]\((?!https?:|mailto:|#)[^)]*\)")
RULE = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$")
TODO_ALT = re.compile(r"^\s*TODO(?: screenshot)?:\s*", re.I)


class BuildError(RuntimeError):
    pass


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def display_path(p: Path, root: Path) -> str:
    p = p.resolve()
    return p.relative_to(root).as_posix() if p.is_relative_to(root) else str(p)


def matches(path: Path, root: Path, patterns: list[str]) -> bool:
    rel = display_path(path, root)
    return any(fnmatch.fnmatch(rel, pat) for pat in patterns)


def require_pandoc(pandoc: str) -> None:
    if not shutil.which(pandoc):
        raise BuildError(f"pandoc not found ({pandoc}); install it from https://pandoc.org/installing.html")


def png_via_mmdc(source: str, workdir: Path, n: int) -> Path | None:
    """Render an unsupported diagram with mermaid-cli, when it is installed."""
    mmdc = shutil.which("mmdc")
    if not mmdc:
        return None
    src, png = workdir / f"diagram-{n:03d}.mmd", workdir / f"diagram-{n:03d}.png"
    src.write_text(source, encoding="utf-8")
    try:
        subprocess.run([mmdc, "-i", str(src), "-o", str(png), "-s", "2", "-b", "white"],
                       check=True, capture_output=True, timeout=90)
    except (subprocess.SubprocessError, OSError):
        return None
    return png if png.exists() and png.stat().st_size > 0 else None


def write_report(out: Path, root: Path, inputs: list[Path], template: Path | None, counts: dict,
                 warnings: list[str], extra: dict | None = None) -> Path:
    """``<output>.build.json``: inputs and output with SHA-256, template, counts and warnings."""
    report = {
        "output": {"path": display_path(out, root), "sha256": sha256(out)},
        "built_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "inputs": [{"path": display_path(f, root), "sha256": sha256(f)} for f in inputs],
        "template": ({"path": display_path(template, root), "sha256": sha256(template)}
                     if template is not None else {"path": "pandoc default"}),
        **(extra or {}),
        "counts": counts,
        "warnings": warnings,
    }
    path = out.with_name(out.name + ".build.json")
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


_EXTENSIONS: dict[str, set[str]] = {}


def gfm(pandoc: str, flags: str) -> str:
    """``gfm`` plus ``flags`` (e.g. ``"+raw_attribute-tex_math_dollars"``), dropping the extensions
    this Pandoc version does not know (``tex_math_gfm`` appeared in Pandoc 3.1.4)."""
    if pandoc not in _EXTENSIONS:
        out = subprocess.run([pandoc, "--list-extensions=gfm"], capture_output=True, text=True).stdout
        _EXTENSIONS[pandoc] = {ln[1:].strip() for ln in out.splitlines() if ln[:1] in "+-"}
    known = _EXTENSIONS[pandoc]
    parts = re.findall(r"([+-])([a-z_]+)", flags)
    return "gfm" + "".join(sign + ext for sign, ext in parts if ext in known)
