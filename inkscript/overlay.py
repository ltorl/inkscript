"""Checking aids drawn over a render: a coordinate grid, line names and a map of the colour sections."""
from __future__ import annotations

import math

import numpy as np

from . import matrix, native
from .color import Fill
from .document import Ctx
from .sections import Sections
from .text import Text


def _text(buf, s, at, size, color, anchor="top-left"):
    c = Ctx(".")
    Text({"text": str(s), "position": [float(at[0]), float(at[1])], "font_size": size, "fill": color, "anchor": anchor, "bold": True,
          "outline": {"thickness": size * 0.16, "fill": "#fff"}}, c, "overlay").draw(buf, matrix.IDENTITY)


def _bar(buf, p, q, w, color):
    H, W = buf.shape[:2]
    pts = np.array([p, q], float)
    lo = np.maximum(np.floor(pts.min(0) - w - 2), 0).astype(int)
    hi = np.minimum(np.ceil(pts.max(0) + w + 2), [W, H]).astype(int)
    if (hi <= lo).any():
        return
    box = (int(lo[0]), int(lo[1]), int(hi[0] - lo[0]), int(hi[1] - lo[1]))
    m = native.stroke([(pts, np.array([w, w], float), False, 0, 0)], box)
    native.paint(buf, m, box, Fill(color).paint((0, 0, 1, 1), matrix.IDENTITY)[0])


def nice_step(span):
    raw = span / 10
    e = 10 ** math.floor(math.log10(raw))
    return next(int(max(1, m * e)) for m in (1, 2, 5, 10) if m * e >= raw * 0.999)


def grid(buf, window, scale, step=None):
    """Coordinate grid. ``window`` = the part of the page (x, y, w, h) that ``buf`` shows."""
    x, y, w, h = window
    step = step or nice_step(max(w, h))
    H, W = buf.shape[:2]
    fs = max(11, min(W, H) / 60)
    for axis, (o, span) in enumerate(((x, w), (y, h))):
        for i in range(math.ceil(o / step), int((o + span) / step) + 1):
            p = (i * step - o) * scale
            line = ((p, 0), (p, H)) if axis == 0 else ((0, p), (W, p))
            _bar(buf, *line, 2.0 if i % 5 == 0 else 1.0, "#e0218a@0.75" if i % 5 == 0 else "#e0218a@0.4")
            if axis == 0:
                _text(buf, i * step, (p + 3, 3), fs, "#b0005f")
            elif i:
                _text(buf, i * step, (3, p + 3), fs, "#b0005f")


def names(buf, layer, m, origin, scale):
    """Write each line's id (or number) at its middle."""
    m = matrix.mul(m, layer.matrix)
    H, W = buf.shape[:2]
    fs = max(11, min(W, H) / 70)
    for c in layer.children:
        names(buf, c, m, origin, scale)
    for c in layer.shapes:
        for l in c.lines[:1]:
            l.id = l.id or c.name
            for p, _ in l.polylines(matrix.mul(m, c.matrix))[:1]:
                _text(buf, l.id or "shape", p[len(p) // 2] - np.array(origin) * scale, fs, "#0050c8", "center")
    for i, l in enumerate(layer.lines):
        for p, _ in l.polylines(m)[:1]:
            q = p[len(p) // 2] - np.array(origin) * scale
            _text(buf, l.id or i, q, fs, "#0050c8", "center")


COLORS = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#42d4f4", "#f032e6", "#9a6324", "#469990", "#808000", "#bfae00", "#000075"]


def layers_with_lines(page):
    """[(label, layer, matrix)] for every layer that has lines."""
    out = []

    def walk(l, m, name):
        m = matrix.mul(m, l.matrix)
        here = "/".join(x for x in (name, l.name) if x)
        for c in l.children:
            walk(c, m, here)
        if l.lines:
            out.append((here or "(top level)", l, m))
    walk(page.root, matrix.IDENTITY, "")
    return out


def sections(page, layer_name=None):
    """Section reports, one per layer: [{"layer", "sections"}]."""
    W, H = (int(round(v)) for v in page.size)
    out = []
    for name, l, m in layers_with_lines(page):
        if layer_name is not None and layer_name not in (name, name.split("/")[-1]):
            continue
        s = Sections(l, m, (W, H), l.gap, points=True)
        fills = {}
        for c in l.colors:
            for p in c.seeds or []:
                k, _ = s.find(p)
                fills.setdefault(k, []).append(c.path)
        rep = s.report()
        for n, r in enumerate(rep):
            r["section"] = n + 1
            r["filled_by"] = fills.get(r["label"], [])
        out.append({"layer": name, "map": s, "matrix": m, "sections": rep})
    return out


def section_map(page, report):
    """False-colour picture of one layer's sections, numbered at a good seed point."""
    from .compose import _Job, draw_line
    W, H = (int(round(v)) for v in page.size)
    buf = np.ones((H, W, 4), np.float32)
    s, m = report["map"], report["matrix"]
    full = (0, 0, W, H)
    x, y, w, h = s.crop
    for r in report["sections"]:
        mask = native.label_mask(s.labels, s.ss, r["label"], (-x, -y, W, H))
        if r["label"] == s.outer:
            yy, xx = np.mgrid[:H, :W]
            mask[(xx < x) | (yy < y) | (xx >= x + w) | (yy >= y + h)] = 1
        c = "#f1f1f1" if r["touches_edge"] else COLORS[(r["section"] - 1) % len(COLORS)] + "88"
        native.paint(buf, np.ascontiguousarray(mask), full, Fill(c).paint((0, 0, 1, 1), matrix.IDENTITY)[0])
    layer = next(l for n, l, _ in layers_with_lines(page) if n == report["layer"])
    job = _Job((W, H))
    for l in layer.lines:
        if l.invisible:
            for p, closed in l.polylines(m):
                q = np.concatenate([p, p[:1]]) if closed else p
                for a, b in zip(q[:-1], q[1:]):
                    _bar(buf, a, b, 1.5, "#ff0000")
        else:
            draw_line(buf, l, m, job)
    fs = max(12, min(W, H) / 55)
    for r in report["sections"]:
        _text(buf, r["section"], matrix.apply(m, r["seed"]), fs, "#000", "center")
    return buf
