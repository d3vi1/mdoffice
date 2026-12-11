"""Mermaid sequence diagram → `Scene`: participants, messages, activations, notes and blocks.

`parse` builds a neutral model (`Seq`); `_Draw` lays it out on lifelines at fixed positions;
`build` picks the label width, column spread and vertical rhythm that suit the profile.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .flowchart import MermaidUnsupported, clean_label
from .scene import (HAIRLINE, INK, MUTED, PAPER, SLIDE, Line, Paint, Path, Profile, Scene, Shape, Text,
                    line_height, shorten, text_block, text_width, wrap_text)

# arrow -> (dashed, source end, target end)
ARROWS = {
    "->>": (False, "none", "triangle"), "-->>": (True, "none", "triangle"),
    "->": (False, "none", "none"), "-->": (True, "none", "none"),
    "-x": (False, "none", "cross"), "--x": (True, "none", "cross"),
    "-)": (False, "none", "arrow"), "--)": (True, "none", "arrow"),
    "<<->>": (False, "triangle", "triangle"), "<<-->>": (True, "triangle", "triangle"),
}
SEPS = {"else": "alt", "and": "par", "option": "critical"}
ROW_GAPS = (9, 8, 7, 6, 5, 4.5, 4)  # vertical rhythm, from airy to tight
SELF_W, BAR_W, BAR_STEP, ACTOR_H, MARGIN = 24.0, 7.0, 4.0, 27.0, 1.5

_ID = r"[\w.]+(?:-[\w.]+)*"
_MSG = re.compile(rf"^({_ID})\s*(<<-->>|<<->>|-->>|->>|--x|-x|--\)|-\)|-->|->)\s*([+-]?)\s*({_ID})\s*:\s*(.*)$")
_PART = re.compile(rf"^(participant|actor)\s+({_ID})(?:\s+as\s+(.+))?$", re.I)
_NOTE = re.compile(rf"^note\s+(left of|right of|over)\s+({_ID})(?:\s*,\s*({_ID}))?\s*:\s*(.*)$", re.I)
_ACT = re.compile(rf"^(activate|deactivate)\s+({_ID})$", re.I)
_BLOCK = re.compile(r"^(loop|alt|opt|par|critical|break|rect)\b\s*(.*)$", re.I)
_SEP = re.compile(r"^(else|and|option)\b\s*(.*)$", re.I)
_AUTO = re.compile(r"^autonumber(?:\s+(off|\d+)(?:\s+(\d+))?)?$", re.I)


@dataclass
class Ev:
    kind: str  # msg | note | act | deact | open | sep | close
    ids: tuple[str, ...] = ()
    text: str = ""
    tag: str = ""  # msg: ARROWS key; note: left|right|over; open/sep: the keyword
    mark: str = ""  # msg: + or - (activation shorthand)
    num: int | None = None  # msg: autonumber value


@dataclass
class Seq:
    parts: dict[str, tuple[str, bool]]  # id -> (label, is actor)
    evs: list[Ev]
    title: str = ""


def parse(source: str) -> Seq:
    rows = [r.strip() for r in re.sub(r"%%\{.*?\}%%", "", source.replace("\r", ""), flags=re.S).split("\n")]
    rows = rows[next((k for k, r in enumerate(rows) if r), 0):]
    if rows and rows[0] == "---":  # front matter YAML
        end = next((k for k in range(1, len(rows)) if rows[k] == "---"), None)
        if end is None:
            raise MermaidUnsupported("unclosed front matter")
        rows = rows[end + 1:]
    stmts = [r.rstrip(";").strip() for r in rows if r and not r.startswith("%%")]
    if not stmts or stmts[0].lower() != "sequencediagram":
        raise MermaidUnsupported("not a sequence diagram")
    parts: dict[str, tuple[str, bool]] = {}
    evs: list[Ev] = []
    stack: list[str] = []
    auto: int | None = None
    step, title = 1, ""

    def touch(*ids: str) -> None:
        for pid in ids:
            parts.setdefault(pid, (pid, False))

    for s in stmts[1:]:
        if m := _PART.match(s):
            parts[m[2]] = (clean_label(m[3]) if m[3] else m[2], m[1].lower() == "actor")
        elif m := _MSG.match(s):
            touch(m[1], m[4])
            evs.append(Ev("msg", (m[1], m[4]), clean_label(m[5]), m[2], m[3], auto))
            if auto is not None:
                auto += step
        elif m := _NOTE.match(s):
            ids = tuple(i for i in (m[2], m[3]) if i)
            if m[3] and m[1].lower() != "over":
                raise MermaidUnsupported(f"note over two participants outside `over`: `{shorten(s, 40)}`")
            touch(*ids)
            evs.append(Ev("note", ids, clean_label(m[4]), m[1].split()[0].lower()))
        elif m := _ACT.match(s):
            touch(m[2])
            evs.append(Ev("act" if m[1].lower() == "activate" else "deact", (m[2],)))
        elif m := _AUTO.match(s):
            if m[1] and m[1].lower() == "off":
                auto = None
            else:
                auto, step = int(m[1]) if m[1] else 1, int(m[2]) if m[2] else 1
        elif m := re.match(r"^title\b\s*:?\s*(.+)$", s, re.I):
            title = clean_label(m[1])
        elif m := _BLOCK.match(s):
            stack.append(m[1].lower())
            evs.append(Ev("open", text=clean_label(m[2]), tag=stack[-1]))
        elif m := _SEP.match(s):
            if not stack or SEPS[m[1].lower()] != stack[-1]:
                raise MermaidUnsupported(f"`{m[1]}` outside a matching block")
            evs.append(Ev("sep", text=clean_label(m[2]), tag=m[1].lower()))
        elif s.lower() == "end":
            if not stack:
                raise MermaidUnsupported("`end` without an open block")
            stack.pop()
            evs.append(Ev("close"))
        else:
            raise MermaidUnsupported(f"unsupported sequence statement: `{shorten(s, 40)}`")
    if stack:
        raise MermaidUnsupported(f"unclosed `{stack[-1]}` block")
    if not parts:
        raise MermaidUnsupported("sequence diagram without participants")
    return Seq(parts, evs, title)


class _Metrics:
    """Text-derived sizes shared by the column computation and the drawing."""

    def __init__(self, seq: Seq, profile: Profile, cap: float):
        self.seq, self.f, self.cap = seq, profile.font, cap
        self.lh = line_height(self.f)
        self.ids = list(seq.parts)
        self.idx = {p: i for i, p in enumerate(self.ids)}
        self.heads: dict[str, tuple[list[str], float, float]] = {}
        for pid, (label, actor) in seq.parts.items():
            lines = wrap_text(label, self.f, min(10 if actor else 13, cap * 0.6 / self.f) * self.f, bold=True)
            tw = text_block(lines, self.f, bold=True)[0]
            self.heads[pid] = ((lines, max(tw + 6, 16), ACTOR_H + len(lines) * self.lh + 3) if actor
                               else (lines, max(tw + 1.7 * self.f, 36), len(lines) * self.lh + self.f))
        self.box_h = max((h for p, (_, _, h) in self.heads.items() if not seq.parts[p][1]), default=0.0)
        self.band = max(self.box_h, *(h for p, (_, _, h) in self.heads.items() if seq.parts[p][1]), 0.0)
        nums = [e.num for e in seq.evs if e.kind == "msg" and e.num is not None]
        self.nsz = self.f * 0.72
        self.nd = max(self.f * 1.15, text_width(str(max(nums)), self.nsz, True) + 3) if nums else 0.0

    def lab(self, text: str) -> list[str]:
        return wrap_text(text, self.f, self.cap) if text else []

    def lab_size(self, lines: list[str]) -> tuple[float, float]:
        return (text_block(lines, self.f)[0] + 5, len(lines) * self.lh + 3) if lines else (0.0, 0.0)

    def note_size(self, text: str) -> tuple[list[str], float, float]:
        nf = self.f * 0.92
        lines = wrap_text(text, nf, 14 * self.f)
        return lines, max(text_block(lines, nf)[0] + 12, 36), len(lines) * line_height(nf) + 9

    def gaps(self) -> list[float]:
        """Minimum distances between neighbouring lifelines (every label fits its span)."""
        n, f = len(self.ids), self.f
        pad = 2.2 * f + 8
        hw = [self.heads[p][1] for p in self.ids]
        need = [(k, k + 1, (hw[k] + hw[k + 1]) / 2 + 1.2 * f) for k in range(n - 1)]
        for ev in self.seq.evs:
            ij = sorted(self.idx[p] for p in ev.ids)
            if ev.kind == "msg":
                w = self.lab_size(self.lab(ev.text))[0]
                if ij[0] != ij[1]:
                    need.append((ij[0], ij[1], w + pad + (self.nd + 3 if ev.num is not None else 0)))
                elif ij[0] < n - 1:
                    need.append((ij[0], ij[0] + 1, SELF_W + 4 + w + pad))
            elif ev.kind == "note":
                w = self.note_size(ev.text)[1]
                if ev.tag == "left" and ij[0] > 0:
                    need.append((ij[0] - 1, ij[0], w + 10 + pad / 2))
                elif ev.tag == "right" and ij[0] < n - 1:
                    need.append((ij[0], ij[0] + 1, w + 10 + pad / 2))
                elif ev.tag == "over" and len(ij) == 2 and ij[0] != ij[1]:
                    need.append((ij[0], ij[1], w - 20))
        gaps = [0.0] * (n - 1)
        for i, j, w in sorted(need, key=lambda t: t[1] - t[0]):
            short = w - sum(gaps[i:j])
            for k in range(i, j) if short > 0 else ():
                gaps[k] += short / (j - i)
        return gaps


@dataclass
class _Block:
    kw: str
    cond: list[str]
    y0: float
    slot: int
    hrow: float = 0.0
    fill: Paint | None = None
    lo: float = float("inf")
    hi: float = float("-inf")
    seps: list = field(default_factory=list)  # (y, lines)

    def add(self, lo: float, hi: float) -> None:
        self.lo, self.hi = min(self.lo, lo), max(self.hi, hi)


class _Draw(_Metrics):
    """Draw the sequence at fixed coordinates; `run` returns self with `items`, `width`, `height`."""

    def __init__(self, seq: Seq, profile: Profile, cap: float, scale: float, g: float):
        super().__init__(seq, profile, cap)
        self.g, self.mirror, self.profile = max(g, self.nd / 2 + 1.5), profile.name != "pptx", profile
        self.xs = [0.0]
        for gap in self.gaps():
            self.xs.append(self.xs[-1] + gap * scale)
        self.under: list = []
        self.back: list = []  # highlights and frames, in opening order
        self.bars: list = []
        self.front: list = []
        self.blocks: list[_Block] = []
        self.active: dict[str, list[tuple[int, float]]] = {p: [] for p in self.ids}
        self.warnings: list[str] = []
        self.y = self.last = 0.0
        self.nmsg = 0
        self.fs = self.f * 0.92  # block label text

    # ---- helpers
    def bg(self) -> Paint:
        return next((b.fill for b in reversed(self.blocks) if b.fill), PAPER)

    def ext(self, lo: float, hi: float) -> None:
        if self.blocks:
            self.blocks[-1].add(lo, hi)

    def redge(self, pid: str) -> float:
        a = self.active[pid]
        return (len(a) - 1) * BAR_STEP + BAR_W / 2 if a else 0.0

    def ledge(self, pid: str) -> float:
        return BAR_W / 2 if self.active[pid] else 0.0

    def activate(self, pid: str, y: float) -> None:
        self.bars.append(None)
        self.active[pid].append((len(self.bars) - 1, y))

    def deactivate(self, pid: str, y: float) -> None:
        if not self.active[pid]:
            self.warnings.append(f"`deactivate {pid}` without activation; ignored")
            return
        slot, y0 = self.active[pid].pop()
        x = self.xs[self.idx[pid]] + len(self.active[pid]) * BAR_STEP
        self.bars[slot] = Shape(x - BAR_W / 2, y0, BAR_W, max(y - y0, 4.0), fill=Paint("accent1", tint=20),
                                line=Paint("accent1"), line_w=0.75, name=f"Activation {self.seq.parts[pid][0]}")

    def label(self, lines: list[str], cx: float, y: float, name: str, align: str = "ctr") -> None:
        w, h = self.lab_size(lines)
        # Background only where the label crosses a lifeline; otherwise transparent (gradient slides).
        fill = self.bg() if any(cx - w / 2 < x < cx + w / 2 for x in self.xs) else None
        self.front.append(Shape(cx - w / 2, y, w, h, fill=fill, text=Text(lines, self.f, align=align, inset=1.5),
                                name=name))

    def number(self, ev: Ev, x: float, y: float, sgn: int) -> None:
        if ev.num is not None:
            cx = x + sgn * (self.nd / 2 + 0.5)
            self.front.append(Shape(cx - self.nd / 2, y - self.nd / 2, self.nd, self.nd, "ellipse", INK, INK, 0.75,
                                    text=Text([str(ev.num)], self.nsz, bold=True, color=PAPER, inset=0),
                                    name=f"Message number {ev.num}"))

    def finish(self, tail: str, x: float, y: float, sgn: int, name: str) -> tuple[str, float]:
        """Line end: for `cross`, add the two strokes of the X and shorten the line."""
        if tail != "cross":
            return tail, x
        cx = x - sgn * 3.5
        self.front += [Line(cx - 3.5, y - 3.5, cx + 3.5, y + 3.5, name=f"{name}: end"),
                       Line(cx - 3.5, y + 3.5, cx + 3.5, y - 3.5, name=f"{name}: end")]
        return "none", cx

    # ---- headers
    def header(self, i: int, ytop: float, top: bool) -> None:
        pid = self.ids[i]
        label, actor = self.seq.parts[pid]
        lines, w, h = self.heads[pid]
        cx, f, flat = self.xs[i], self.f, label.replace("\n", " ")
        suffix = "" if top else " (jos)"
        if not actor:
            y = ytop + (self.band - self.box_h if top else 0)
            self.front.append(Shape(cx - w / 2, y, w, self.box_h, "roundRect", Paint("accent1"), Paint("accent1"), 0.75,
                                    text=Text(lines, f, bold=True, color=PAPER, inset=3), adj={"adj": 12000},
                                    name=f"Participant {flat}{suffix}", key=f"p{i}" if top else ""))
            return
        y0 = ytop + (self.band - h if top else 0)
        accent = Paint("accent1")
        self.front.append(Shape(cx - 4.5, y0, 9, 9, "ellipse", PAPER, accent, 1.25, name=f"Actor {flat}{suffix}: head",
                                key=f"p{i}" if top else ""))
        for k, (x1, y1, x2, y2) in enumerate([(0, 9, 0, 18), (-6, 12.5, 6, 12.5), (0, 18, -5, 25), (0, 18, 5, 25)]):
            self.front.append(Line(cx + x1, y0 + y1, cx + x2, y0 + y2, accent, 1.25,
                                   name=f"Actor {flat}{suffix}: {('body', 'arms', 'left leg', 'right leg')[k]}"))
        self.front.append(Shape(cx - w / 2, y0 + ACTOR_H, w, h - ACTOR_H, text=Text(lines, f, bold=True, inset=1.5),
                                name=f"Actor label {flat}{suffix}"))

    # ---- events
    def message(self, ev: Ev) -> None:
        dashed, head, tail = ARROWS[ev.tag]
        i, j = (self.idx[p] for p in ev.ids)
        lines = self.lab(ev.text)
        lbh = self.lab_size(lines)[1]
        ly = self.y + (lbh + 1.5 if lines else 6.5)
        name = f"Message {self.nmsg}: {shorten(ev.text.replace(chr(10), ' '), 40)}"
        if ev.mark == "+":
            self.activate(ev.ids[1], ly)
        sgn = 1 if self.xs[j] > self.xs[i] else -1
        x1 = self.xs[i] + (self.redge(ev.ids[0]) if sgn > 0 else -self.ledge(ev.ids[0]))
        x2 = self.xs[j] + (-self.ledge(ev.ids[1]) if sgn > 0 else self.redge(ev.ids[1]))
        tail, x2 = self.finish(tail, x2, ly, sgn, name)
        skip = sgn * (self.nd + 3) if ev.num is not None else 0
        xs1 = x1 + sgn * (self.nd + 1) if head != "none" and ev.num is not None else x1  # the arrow head must not hide under the number
        self.front.append(Line(xs1, ly, x2, ly, INK, 1.25, "dash" if dashed else "solid", head, tail, name))
        self.number(ev, x1, ly, sgn)
        if lines:
            self.label(lines, (x1 + skip + x2) / 2, self.y, f"Message text {self.nmsg}")
        self.ext(min(x1, x2) - 2, max(x1, x2) + 2)
        if ev.mark == "-":
            self.deactivate(ev.ids[0], ly)
        self.last, self.y = ly, ly + self.g

    def selfmessage(self, ev: Ev) -> None:
        dashed, _, tail = ARROWS[ev.tag]
        pid = ev.ids[0]
        lines = self.lab(ev.text)
        lw, lbh = self.lab_size(lines)
        loop_h = max(lbh + 2, 16.0)
        yt = self.y + 2
        yb = yt + loop_h
        name = f"Message {self.nmsg} (self): {shorten(ev.text.replace(chr(10), ' '), 40)}"
        x0 = self.xs[self.idx[pid]] + self.redge(pid)
        if ev.mark == "+":
            self.activate(pid, yb)
        xr = self.xs[self.idx[pid]] + self.redge(pid)
        tail, xe = self.finish(tail, xr, yb, -1, name)
        self.front.append(Path([("M", x0, yt), ("L", x0 + SELF_W, yt), ("L", x0 + SELF_W, yb), ("L", xe, yb)], INK, 1.25,
                                "dash" if dashed else "solid", tail=tail, name=name))
        self.number(ev, x0, yt, 1)
        if lines:
            self.label(lines, x0 + SELF_W + 4 + lw / 2, yt + (loop_h - lbh) / 2, f"Message text {self.nmsg}", "l")
        self.ext(x0 - 2, x0 + SELF_W + 4 + lw)
        if ev.mark == "-":
            self.deactivate(pid, yb)
        self.last, self.y = yb, yb + self.g

    def note(self, ev: Ev) -> None:
        lines, w, h = self.note_size(ev.text)
        xi = [self.xs[self.idx[p]] for p in ev.ids]
        if ev.tag == "left":
            x = xi[0] - 10 - w
        elif ev.tag == "right":
            x = xi[0] + max(10.0, self.redge(ev.ids[0]) + 6)
        else:
            w = max(w, abs(xi[-1] - xi[0]) + 20)
            x = (xi[0] + xi[-1]) / 2 - w / 2
        self.front.append(Shape(x, self.y, w, h, "foldedCorner", Paint("accent4", tint=30), Paint("accent4", shade=75), 0.75,
                                text=Text(lines, self.f * 0.92, inset=4),
                                name=f"Note: {shorten(ev.text.replace(chr(10), ' '), 40)}"))
        self.ext(x, x + w)
        self.y += h + self.g

    def open(self, ev: Ev) -> None:
        self.back.append(None)
        slot, g = len(self.back) - 1, self.g
        if ev.tag == "rect":
            depth = sum(b.kw == "rect" for b in self.blocks)
            self.blocks.append(_Block("rect", [], self.y - 0.2 * g, slot,
                                      fill=Paint("lt2", shade=100 - 6 * depth if depth else None)))
            self.y += 0.3 * g
            return
        cond = wrap_text(f"[{ev.text}]", self.fs, 24 * self.f) if ev.text else []
        hrow = max(line_height(self.fs) + 4, len(cond) * line_height(self.fs) + 2)
        self.blocks.append(_Block(ev.tag, cond, self.y, slot, hrow))
        self.y += hrow + 0.5 * g

    def sep(self, ev: Ev) -> None:
        cond = wrap_text(f"[{ev.text}]", self.fs, 24 * self.f) if ev.text else []
        self.blocks[-1].seps.append((self.y, cond))
        self.y += (len(cond) * line_height(self.fs) + 2 if cond else 0) + 0.5 * self.g

    def close(self) -> None:
        b, g, fs = self.blocks.pop(), self.g, self.fs
        if b.lo > b.hi:
            b.lo, b.hi = self.xs[0], self.xs[-1]
        if b.kw == "rect":
            x0, x1, y1 = b.lo - 4, b.hi + 4, self.y - 0.2 * g
            self.back[b.slot] = Shape(x0, b.y0, x1 - x0, y1 - b.y0, fill=b.fill, name="Highlight")
            self.y += 0.3 * g
        else:
            x0, y1 = b.lo - 6, self.y
            tabh = line_height(fs) + 4
            tabw = text_width(b.kw, fs, True) + 12 + tabh * 0.35
            cw = max((text_width(t, fs) for t in b.cond), default=0.0)
            need = tabw + 8 + (cw + 4 if b.cond else 0)
            for _, lines in b.seps:
                need = max(need, 18 + max((text_width(t, fs) for t in lines), default=0.0))
            x1 = max(b.hi + 6, x0 + need)
            what = f"{b.kw} {b.cond[0] if b.cond else ''}".strip()
            self.back[b.slot] = Shape(x0, b.y0, x1 - x0, y1 - b.y0, line=MUTED, line_w=0.75, name=f"Block {what}")
            self.front.append(Shape(x0, b.y0, tabw, tabh, "homePlate", Paint("lt2"), MUTED, 0.75, adj={"adj": 35000},
                                    text=Text([b.kw], fs, bold=True, inset=2), name=f"Label of block {b.kw}"))
            if b.cond:
                self.front.append(Shape(x0 + tabw + 4, b.y0, cw + 6, b.hrow, text=Text(b.cond, fs, italic=True, align="l",
                                                                                       anchor="t", inset=2),
                                        name=f"Condition of block {b.kw}"))
            for sy, lines in b.seps:
                self.front.append(Line(x0, sy, x1, sy, MUTED, 0.75, "dash", name=f"Separator {b.kw}"))
                if lines:
                    cwid = max(text_width(t, fs) for t in lines) + 6
                    self.front.append(Shape(x0 + 6, sy + 1, cwid, len(lines) * line_height(fs) + 2,
                                            text=Text(lines, fs, italic=True, align="l", anchor="t", inset=1.5),
                                            name=f"Condition of separator {b.kw}"))
            self.y = y1 + 0.7 * g
        if self.blocks:
            self.blocks[-1].add(x0, x1)

    # ---- assembly
    def run(self) -> "_Draw":
        seq, g, xs = self.seq, self.g, self.xs
        top = 0.0
        if seq.title:
            lines = wrap_text(seq.title, self.f * 1.15, self.profile.max_width - 20, bold=True)
            tw, th = text_block(lines, self.f * 1.15, True)
            self.front.append(Shape((xs[0] + xs[-1]) / 2 - tw / 2 - 4, 0, tw + 8, th + 4,
                                    text=Text(lines, self.f * 1.15, bold=True), name="Diagram title"))
            top = th + 4 + 0.6 * g
        for i in range(len(self.ids)):
            self.header(i, top, True)
        self.y = self.last = top + self.band + 0.6 * g
        start = top + self.band
        for ev in seq.evs:
            if ev.kind == "msg":
                self.nmsg += 1
                (self.selfmessage if ev.ids[0] == ev.ids[1] else self.message)(ev)
            elif ev.kind == "note":
                self.note(ev)
            elif ev.kind == "act":
                self.activate(ev.ids[0], self.last)
            elif ev.kind == "deact":
                self.deactivate(ev.ids[0], self.last)
            elif ev.kind == "open":
                self.open(ev)
            elif ev.kind == "sep":
                self.sep(ev)
            else:
                self.close()
        y_end = self.y
        for pid in self.ids:
            while self.active[pid]:
                self.deactivate(pid, y_end)
        for i, pid in enumerate(self.ids):
            self.under.append(Line(xs[i], start, xs[i], y_end, HAIRLINE, 0.75, "dash",
                                   name=f"Lifeline {seq.parts[pid][0].replace(chr(10), ' ')}"))
            if self.mirror:
                self.header(i, y_end, False)
        items = self.under + [s for s in self.back + self.bars if s] + self.front
        self.height = y_end + (self.band if self.mirror else 0.0)
        pts = [x for it in items for x in
               ([it.x, it.x + it.w] if isinstance(it, Shape) else [it.x1, it.x2] if isinstance(it, Line)
                else [p[0] for p in it.points()])]
        dx = MARGIN - min(pts)
        for it in items:
            _shift(it, dx)
        self.items, self.width = items, max(pts) - min(pts) + 2 * MARGIN
        return self


def _shift(it, dx: float) -> None:
    if isinstance(it, Shape):
        it.x += dx
    elif isinstance(it, Line):
        it.x1 += dx
        it.x2 += dx
    else:
        it.commands = [(c[0], *(v + dx if k % 2 == 0 else v for k, v in enumerate(c[1:]))) for c in it.commands]


def build(source: str, profile: Profile) -> Scene:
    seq = parse(source)

    def lay(cap: float, scale: float, g: float) -> _Draw:
        return _Draw(seq, profile, cap, scale, g).run()

    def fit(cap: float) -> float:  # how little the diagram must shrink at this label width
        d = lay(cap, 1.0, ROW_GAPS[3])
        return round(min(1.0, profile.max_width / d.width, profile.max_height / d.height), 3)

    scale = 1.0
    cap = max((1e9, *(k * profile.font for k in (22, 16, 12, 9))), key=fit)
    d = lay(cap, scale, ROW_GAPS[0])
    # on a slide the diagram fills the width (below 85%); in a document it takes at least 60%
    floor, goal = (0.85, profile.max_width - 2) if profile.name == "pptx" else (0.6, 0.6 * profile.max_width)
    goal = goal if d.width < floor * profile.max_width else 0
    span = d.xs[-1] - d.xs[0]
    if goal and span > 0:
        for _ in range(2):
            scale = min(2.2, max(1.0, scale * (goal - (d.width - span)) / span))
            d = lay(cap, scale, ROW_GAPS[0])
            span = d.xs[-1] - d.xs[0]
        if d.width > profile.max_width:
            scale, d = 1.0, lay(cap, 1.0, ROW_GAPS[0])
    for g in ROW_GAPS:
        d = lay(cap, scale, g)
        if d.height <= profile.max_height:
            break
    warnings = d.warnings
    if d.width > profile.max_width or d.height > profile.max_height:
        warnings.append(f"diagram ({d.width:.0f}×{d.height:.0f} pt) exceeds the target; the emitter will scale it")
    label = {p: v[0].replace("\n", " ") for p, v in seq.parts.items()}
    msgs = "; ".join(f"{label[e.ids[0]]} → {label[e.ids[1]]}: {e.text.replace(chr(10), ' ')}"
                     for e in seq.evs if e.kind == "msg")
    descr = shorten(f"Sequence diagram. Participants: {', '.join(label.values())}. Messages: {msgs}.")
    return Scene("sequence", d.width, d.height, d.items, descr, warnings)
