"""Mermaid `gitGraph` → `Scene`: parser with Git semantics and a horizontal (LR) layout, one lane per branch.

Time flows left to right, one column per commit (source order), the `main` branch on top.
Labels (id, message, tag) sit on the outer side of the lane and avoid vertical edges.
TB/BT orientations are not drawn: they raise `MermaidUnsupported` and the pipeline falls back.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import combinations

from .flowchart import MermaidUnsupported
from .scene import INK, MUTED, PAPER, Line, Paint, Path, Profile, Scene, Shape, Text, line_height, shorten, text_width

LANES = [Paint("accent1"), Paint("accent2"), Paint("accent4", shade=75),
         Paint("accent6", shade=60), Paint("accent3", shade=75), Paint("accent5", shade=60)]
TAG_FILL, TAG_LINE = Paint("accent4", tint=30), Paint("accent4", shade=75)
TYPES = {"NORMAL", "REVERSE", "HIGHLIGHT"}
KEYS = {"commit": {"id", "tag", "type", "msg"}, "merge": {"id", "tag", "type"},
        "cherry-pick": {"id", "parent", "tag"}, "branch": {"order"}, "checkout": set(), "switch": set()}

HEADER = re.compile(r"gitGraph(?:\s+(LR|TB|BT))?\s*:?$", re.I)
STATEMENT = re.compile(r"(cherry-pick|commit|branch|checkout|switch|merge)(?:\s+(.*))?$")
NAME = re.compile(r"""("[^"]+"|'[^']+'|[^\s"']+)\s*(.*)$""")
ATTR = re.compile(r"""(\w+)\s*:\s*("[^"]*"|'[^']*'|[^\s"']+)""")


# ------------------------------------------------------------------ model
@dataclass
class Branch:
    name: str
    n: int  # creation order
    order: int  # lane sort key (`order:` or creation order)
    origin: int | None  # commit it branches from


@dataclass
class Commit:
    idx: int
    id: str
    explicit: bool  # id written in the source (generated ids are not shown)
    branch: str
    parents: list[int]
    kind: str = "NORMAL"
    role: str = "commit"  # commit | merge | cherry
    tag: str = ""
    msg: str = ""
    source: int | None = None  # cherry-pick: the copied commit
    via: str = ""  # merge: the merged branch

    @property
    def label(self) -> str:
        return self.id if self.explicit else f"#{self.idx + 1}"


def _prepare(source: str) -> tuple[str, list[str]]:
    """Strip front matter, `%%{…}%%` directives and comments; return (main branch name, lines)."""
    config = re.findall(r"%%\{.*?\}%%", source, re.S)
    lines = re.sub(r"%%\{.*?\}%%", "", source, flags=re.S).splitlines()
    first = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    if first is not None and lines[first].strip() == "---":
        end = next((i for i in range(first + 1, len(lines)) if lines[i].strip() == "---"), None)
        if end is None:
            raise MermaidUnsupported("unclosed front matter in gitGraph")
        config.append("\n".join(lines[first + 1:end]))
        lines = lines[end + 1:]
    found = re.search(r"""mainBranchName["']?\s*:\s*["']?([^"'\s,}]+)""", "\n".join(config))
    return (found[1] if found else "main"), [s for s in (ln.strip() for ln in lines) if s and not s.startswith("%%")]


def _attrs(cmd: str, rest: str) -> dict[str, str]:
    out = {m[1]: m[2][1:-1] if m[2][0] in "\"'" else m[2] for m in ATTR.finditer(rest)}
    if ATTR.sub("", rest).strip() or not out.keys() <= KEYS[cmd]:
        raise MermaidUnsupported(f"unsupported syntax in `{cmd}`: `{rest}`")
    return out


def parse(source: str) -> tuple[list[Commit], dict[str, Branch]]:
    main, body = _prepare(source)
    head = HEADER.match(body[0]) if body else None
    if not head:
        raise MermaidUnsupported("missing or unreadable `gitGraph` header")
    if (head[1] or "LR").upper() != "LR":
        raise MermaidUnsupported(f"orientation `{head[1]}` is not drawn natively (LR only)")
    branches = {main: Branch(main, 0, 0, None)}
    heads: dict[str, int | None] = {main: None}
    commits: list[Commit] = []
    ids: dict[str, int] = {}
    cur = main

    def add(role: str, a: dict[str, str], parents: list[int], **extra) -> None:
        cid = a.get("id") or None
        if cid in ids:
            raise MermaidUnsupported(f"duplicate commit id: `{cid}`")
        kind = a.get("type", "NORMAL").upper()
        if kind not in TYPES:
            raise MermaidUnsupported(f"unknown commit type: `{kind}`")
        if cid:
            ids[cid] = len(commits)
        commits.append(Commit(len(commits), cid or "", bool(cid), cur, parents, kind, role,
                              a.get("tag", ""), a.get("msg", ""), **extra))
        heads[cur] = commits[-1].idx

    for line in body[1:]:
        st = STATEMENT.match(line)
        if not st:
            raise MermaidUnsupported(f"unknown gitGraph statement: `{line}`")
        cmd, rest = st[1], st[2] or ""
        name = ""
        if cmd in {"branch", "checkout", "switch", "merge"}:
            nm = NAME.match(rest)
            if not nm:
                raise MermaidUnsupported(f"`{cmd}` without a branch name")
            name, rest = nm[1].strip("\"'"), nm[2]
        a = _attrs(cmd, rest)
        mine = [heads[cur]] if heads[cur] is not None else []
        if cmd == "commit":
            add("commit", a, mine)
        elif cmd == "branch":
            if name in branches:
                raise MermaidUnsupported(f"branch `{name}` already exists")
            if not re.fullmatch(r"-?\d+", a.get("order", "0")):
                raise MermaidUnsupported(f"`order` must be an integer: `{a['order']}`")
            n = len(branches)
            branches[name] = Branch(name, n, int(a.get("order", n)), heads[cur])
            heads[name], cur = heads[cur], name
        elif cmd in {"checkout", "switch"}:
            if name not in branches:
                raise MermaidUnsupported(f"checkout of an unknown branch: `{name}`")
            cur = name
        elif cmd == "merge":
            if name not in branches:
                raise MermaidUnsupported(f"merge from an unknown branch: `{name}`")
            if name == cur:
                raise MermaidUnsupported(f"merge of branch `{name}` into itself")
            if heads[name] is None or heads[cur] is None:
                raise MermaidUnsupported("merge between branches without commits")
            add("merge", a, [heads[cur], heads[name]], via=name)
        else:
            src = ids.get(a.get("id", ""))
            if src is None:
                raise MermaidUnsupported(f"cherry-pick of an unknown commit: `{a.get('id', '')}`")
            if commits[src].branch == cur or commits[src].role == "merge" or "parent" in a:
                raise MermaidUnsupported("cherry-pick only of a regular commit from another branch")
            a = {"tag": a.get("tag") or f"cherry-pick:{commits[src].id}"}
            add("cherry", a, mine, source=src)
    if not commits:
        raise MermaidUnsupported("gitGraph without commits")
    return commits, branches


# ------------------------------------------------------------------ layout
def _fit(text: str, size: float, limit: float, bold: bool = True) -> str:
    while len(text) > 1 and text_width(text, size, bold) > limit:
        text = text[:-2].rstrip() + "…"
    return text


def build(source: str, profile: Profile) -> Scene:
    commits, branches = parse(source)
    f = profile.font
    lanes = sorted(branches.values(), key=lambda b: (b.order, b.n))
    row = {b.name: i for i, b in enumerate(lanes)}
    rad, mg = 0.65 * f, 0.55 * f
    ew, ring = round(0.265 * f, 2), round(0.18 * f, 2)
    ts, ms = 0.85 * f, 0.8 * f
    ph = 1.9 * f
    hue = [LANES[i % len(LANES)] for i in range(len(lanes))]
    cx_of = lambda c: hue[row[c.branch]]  # noqa: E731
    warnings: list[str] = []

    # edges and the vertical sides taken at every commit
    edges = [("line" if commits[p].branch == c.branch else "out" if k == 0 else "in", p, c.idx)
             for c in commits for k, p in enumerate(c.parents)]
    edges += [("pick", c.source, c.idx) for c in commits if c.source is not None]
    busy: dict[int, set[str]] = {c.idx: set() for c in commits}
    toward = lambda a, b: "down" if row[commits[b].branch] > row[commits[a].branch] else "up"  # noqa: E731
    for kind, a, b in edges:
        if kind in {"out", "pick"}:
            busy[a].add(toward(a, b))
        if kind in {"in", "pick"}:
            busy[b].add(toward(b, a))
    prefer = []
    for r in range(len(lanes)):
        used = [d for c in commits if row[c.branch] == r for d in busy[c.idx]]
        prefer.append("up" if used.count("down") > used.count("up") else "down")

    # labels: (kind, text, width, height, side, distance from the commit centre, with stem?)
    def labels(c: Commit) -> list[tuple]:
        def side(want: str) -> str:
            free = [s for s in (want, "up" if want == "down" else "down") if s not in busy[c.idx]]
            if not free:
                warnings.append(f"labels of commit {c.label} cross edges")
            return (free or [want])[0]

        stack: dict[str, list[tuple]] = {"up": [], "down": []}
        body = []
        if c.explicit:
            body.append(("id", c.id, text_width(c.id, f, True) * 1.1 + 3, line_height(f)))
        if c.msg:
            body.append(("msg", c.msg, text_width(c.msg, ms) * 1.1 + 3, line_height(ms)))
        want = prefer[row[c.branch]]
        mine = side(want)
        stack[mine] += body[::-1] if mine == "up" else body
        if c.tag:
            stack[side("up")].append(
                ("tag", c.tag, text_width(c.tag, ts) * 1.08 + f, line_height(ts) + 0.45 * f))
        out = []
        for s, items in stack.items():
            off = rad + (0.55 * f if items and items[0][0] == "tag" else 0.3 * f)
            for i, (kind, text, w, h) in enumerate(items):
                out.append((kind, text, w, h, s, off, kind == "tag" and i == 0))
                off += h + 0.1 * f
        return out

    labelled = {c.idx: labels(c) for c in commits}
    reach = [{"up": max(ph / 2, rad + ew), "down": max(ph / 2, rad + ew)} for _ in lanes]
    wide: dict[tuple[int, str], dict[int, float]] = {}
    for c in commits:
        for _, _, w, h, s, off, _ in labelled[c.idx]:
            reach[row[c.branch]][s] = max(reach[row[c.branch]][s], off + h)
            lane_side = wide.setdefault((row[c.branch], s), {})
            lane_side[c.idx] = max(lane_side.get(c.idx, 0), w)
    need = max([((wa + wb) / 2 + 0.6 * f) / (cb - ca) for lst in wide.values()
                for (ca, wa), (cb, wb) in combinations(sorted(lst.items()), 2)] + [0.0])

    # width: aligned pills, uniform column pitch
    n = len(commits)
    pw = max(text_width(_fit(b.name, f, 0.3 * profile.max_width), f, True) for b in lanes) + 1.9 * f
    edge_w = lambda i: max([w for lst in wide.values() for j, w in lst.items() if j == i] + [2 * rad]) / 2 + 0.5 * f  # noqa: E731
    floor = max(2.1 * f, need, 2 * rad + ew + 0.5 * f)

    def total(step: float) -> float:
        return 2 * mg + pw + (n - 1) * step + max(0.8 * step, edge_w(0)) + max(0.8 * step, edge_w(n - 1))

    lo, hi = floor, max(floor, 6.0 * f)
    if total(hi) <= profile.max_width:
        lo = hi
    else:
        for _ in range(30):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if total(mid) <= profile.max_width else (lo, mid)
    step = lo
    if total(step) > profile.max_width:
        warnings.append("diagram exceeds the target width; the emitter will scale it")
    x0 = mg + pw + max(0.8 * step, edge_w(0))
    width = total(step)
    xs = [x0 + i * step for i in range(n)]

    ys = [mg + reach[0]["up"]]
    for r in range(1, len(lanes)):
        ys.append(ys[-1] + max(2.8 * f, reach[r - 1]["down"] + reach[r]["up"] + 0.4 * f))
    height = ys[-1] + reach[-1]["down"] + mg
    pos = {c.idx: (xs[c.idx], ys[row[c.branch]]) for c in commits}

    # ------------------------------------------------------------ items, back to front
    items: list = []
    for r, b in enumerate(lanes):
        items.append(Line(mg + pw, ys[r], width - mg, ys[r], Paint(hue[r].scheme, tint=35),
                          0.75, "dash", name=f"Branch guide {b.name}"))
    for r, b in enumerate(lanes):
        items.append(Shape(mg, ys[r] - ph / 2, pw, ph, "flowChartTerminator", fill=hue[r],
                           text=Text([_fit(b.name, f, 0.3 * profile.max_width)], f, bold=True, color=PAPER),
                           name=f"Branch {b.name}"))
    for kind, a, b in sorted(edges, key=lambda e: e[0] == "line"):
        (xa, ya), (xb, yb) = pos[a], pos[b]
        nm = f"Link {commits[a].label} → {commits[b].label}"
        if kind == "line":
            items.append(Line(xa, ya, xb, yb, cx_of(commits[b]), ew, name=nm))
        elif kind == "out":
            items.append(Path([("M", xa, ya), ("C", xa, yb, xa, yb, xb, yb)], cx_of(commits[b]), ew, name=nm))
        elif kind == "in":
            items.append(Path([("M", xa, ya), ("C", xb, ya, xb, ya, xb, yb)], cx_of(commits[a]), ew,
                              name=nm + " (merge)"))
        else:
            ym = (ya + yb) / 2
            items.append(Path([("M", xa, ya), ("C", xa, ym, xb, ym, xb, yb)], MUTED, round(0.14 * f, 2), "dash",
                              name=nm + " (cherry-pick)"))
    for c in commits:
        items += _dot(c, *pos[c.idx], cx_of(c), 2 * rad, ew, ring, commits)
    for c in commits:
        x, y = pos[c.idx]
        for kind, text, w, h, s, off, stem in labelled[c.idx]:
            top = y + off if s == "down" else y - off - h
            if kind == "tag":
                if stem:
                    a, b = (y + rad, top) if s == "down" else (y - rad, top + h)
                    items.append(Line(x, a, x, b, TAG_LINE, 0.75, name=f"Tag stem {text}"))
                items.append(Shape(x - w / 2, top, w, h, "roundRect", TAG_FILL, TAG_LINE, 0.75,
                                   text=Text([text], ts, color=INK, inset=0), name=f"Tag {text} ({c.label})",
                                   adj={"adj": 30000}))
            else:
                size, bold, color = (f, True, INK) if kind == "id" else (ms, False, MUTED)
                items.append(Shape(x - w / 2, top, w, h, text=Text([text], size, bold, color=color, inset=0),
                                   name=f"Commit {'id' if kind == 'id' else 'message'} {c.label}"))
    return Scene("gitgraph", width, height, items, _descr(commits, lanes), warnings)


def _dot(c: Commit, x: float, y: float, color: Paint, d: float, ew: float, ring: float, commits: list[Commit]) -> list:
    """Commit dot: filled disc (normal), ring (merge/cherry-pick), rounded square (HIGHLIGHT), with × (REVERSE)."""
    size = d * 1.15 if c.kind == "HIGHLIGHT" else d
    geom, adj = ("roundRect", {"adj": 25000}) if c.kind == "HIGHLIGHT" else ("ellipse", {})
    hollow = c.role != "commit"
    if c.role == "merge":
        name = f"Merge {c.label}: {c.via} → {c.branch}"
    elif c.role == "cherry":
        name = f"Cherry-pick {c.label} from {commits[c.source].label} ({c.branch})"
    else:
        name = f"Commit {c.label} ({c.branch})"
    out = [Shape(x - size / 2, y - size / 2, size, size, geom, PAPER if hollow else color,
                 color if hollow else PAPER, ew if hollow else ring, name=name, adj=adj, key=f"commit-{c.id}" if c.explicit else f"commit~{c.idx}")]
    if c.kind == "REVERSE":
        a, glyph = d * 0.17, (color if hollow else PAPER)
        out += [Line(x - a, y - a, x + a, y + a, glyph, round(d * 0.11, 2), name=f"× commit {c.label}"),
                Line(x - a, y + a, x + a, y - a, glyph, round(d * 0.11, 2), name=f"× commit {c.label}")]
    elif hollow:
        k = d * 0.38
        out.append(Shape(x - k / 2, y - k / 2, k, k, "ellipse", color if c.role == "merge" else MUTED,
                         name=f"Commit centre {c.label}"))
    return out


def _descr(commits: list[Commit], lanes: list[Branch]) -> str:
    parts = []
    for b in lanes:
        names = []
        for c in (c for c in commits if c.branch == b.name):
            extra = f" (merge from {c.via})" if c.role == "merge" else \
                f" (cherry-pick from {commits[c.source].label})" if c.role == "cherry" else ""
            names.append(c.label + extra)
        origin = f" (branched from {commits[b.origin].label})" if b.origin is not None else ""
        parts.append(f"{b.name}: {', '.join(names) or 'no commits'}{origin}.")
    return shorten("Git graph. " + " ".join(parts))
