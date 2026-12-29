"""Sections: the areas a layer's lines divide the canvas into, for pouring colour."""
from __future__ import annotations

import math

import numpy as np

from . import matrix, native


class Sections:
    """Label map of one layer at one gap size. ``frame`` is the page outline in pixels when it is rotated."""

    def __init__(self, layer, m, canvas, gap, frame=None, points=False):
        self.points = points
        self.canvas, self.m = canvas, m
        W, H = canvas
        self.k = matrix.factor(m)
        self.lines = [l for l in layer.lines if l.barrier]
        self.polys = [(p, c) for l in self.lines for p, c in l.polylines(m) if len(p)]
        if frame is not None:
            self.polys.append((frame, True))
        fades = any(l.invisible for l in self.lines)
        self.gap = gap * self.k
        pad = int(math.ceil(self.gap)) + 3
        if self.polys:
            a = np.concatenate([p for p, _ in self.polys])
            lo, hi = np.floor(a.min(0)).astype(int) - pad, np.ceil(a.max(0)).astype(int) + pad
        else:
            lo, hi = np.array([0, 0]), np.array([pad, pad])
        self.spill = bool((lo + pad < -3).any() or hi[0] - pad > W + 3 or hi[1] - pad > H + 3)
        self.lo, self.hi = lo, hi
        x0, y0, x1, y1 = max(lo[0], 0), max(lo[1], 0), min(hi[0], W), min(hi[1], H)
        # The area outside the crop must be one connected section; otherwise use the whole canvas.
        if x1 - x0 < 1 or y1 - y0 < 1 or (x0 == 0 and x1 == W) or (y0 == 0 and y1 == H):
            x0, y0, x1, y1 = 0, 0, W, H
        area = (x1 - x0) * (y1 - y0)
        self.ss = 3 if fades and area < 1.6e6 else 2 if area < 2.5e7 else 1
        self.crop = (int(x0), int(y0), int(x1 - x0), int(y1 - y0))
        self.labels, self.stats = self._label(self.crop, self.ss)
        self.outer = 0
        x, y, w, h = self.crop
        if (x, y, w, h) != (0, 0, W, H):
            corner = (0 if x > 0 else w * self.ss - 1, 0 if y > 0 else h * self.ss - 1)
            self.outer = int(self.labels[corner[1], corner[0]])
        self._wide = None

    def _label(self, box, ss):
        x, y, w, h = box
        B = np.zeros((h * ss, w * ss), np.uint8)
        for p, closed in self.polys:
            native.barrier(B, (p - (x, y)) * ss, closed)
        return native.label(B, self.gap * ss, 1.3 * ss, self.points)

    def _wide_map(self):
        """The same lines without the canvas edge, for shapes that hang off the page."""
        if self._wide is None:
            W, H = self.canvas
            lo = np.maximum(np.minimum(self.lo, 0), [-W, -H])
            hi = np.minimum(np.maximum(self.hi, [W, H]), [2 * W, 2 * H])
            self._wide = ((int(lo[0]), int(lo[1]), int(hi[0] - lo[0]), int(hi[1] - lo[1])),
                          *self._label((int(lo[0]), int(lo[1]), int(hi[0] - lo[0]), int(hi[1] - lo[1])), 1))
        return self._wide

    @staticmethod
    def _pick(labels, x, y, reach):
        """Label at a subpixel, or the nearest one when the seed sits right on a line."""
        h, w = labels.shape
        if not (0 <= x < w and 0 <= y < h):
            return 0, False
        if labels[y, x]:
            return int(labels[y, x]), False
        for r in range(1, reach):
            a = labels[max(0, y - r):y + r + 1, max(0, x - r):x + r + 1]
            if a.any():
                return int(a[a > 0][0]), True
        return 0, True

    def find(self, seed):
        """(key, on_line) for a seed in layer coordinates. key 0 = nothing there."""
        q = matrix.apply(self.m, seed)
        x, y, w, h = self.crop
        W, H = self.canvas
        if 0 <= q[0] < W and 0 <= q[1] < H:
            u, v = int((q[0] - x) * self.ss), int((q[1] - y) * self.ss)
            if not (0 <= u < w * self.ss and 0 <= v < h * self.ss):
                return self.outer, False
            return self._pick(self.labels, u, v, 6 * self.ss)
        return 0, False

    def mask(self, seeds):
        """(mask, box, labels, notes) covering the sections under all the seeds."""
        W, H = self.canvas
        keys, notes, wide = [], [], []
        for s in seeds:
            k, on = self.find(s)
            if on:
                notes.append(f"the point {[round(float(v), 1) for v in s]} sits on a line; the section beside it was used")
            if k and k not in keys:
                keys.append(k)
            # a closed shape that hangs off the page is one section, even where the page edge cuts it in two
            if self.spill and (not k or k == self.outer or self.stats[k - 1][5]):
                q = matrix.apply(self.m, s)
                box, L, S = self._wide_map()
                n, _ = self._pick(L, int(q[0] - box[0]), int(q[1] - box[1]), 4)
                if n and not S[n - 1][5] and n not in wide:
                    wide.append(n)
        parts = []
        for k in keys:
            if k == self.outer:
                parts.append((0, 0, W, H))
            else:
                a, b, c, d = self.stats[k - 1][1:5]
                x, y = self.crop[:2]
                parts.append((x + int(a // self.ss) - 2, y + int(b // self.ss) - 2, x + int(c // self.ss) + 3, y + int(d // self.ss) + 3))
        for n in wide:
            b, L, S = self._wide_map()
            parts.append((b[0] + int(S[n - 1][1]) - 1, b[1] + int(S[n - 1][2]) - 1, b[0] + int(S[n - 1][3]) + 2, b[1] + int(S[n - 1][4]) + 2))
        if not parts:
            return None, None, keys, notes
        a = np.array(parts)
        x0, y0 = np.maximum(a[:, :2].min(0), 0)
        x1, y1 = np.minimum(a[:, 2:].max(0), [W, H])
        if x1 <= x0 or y1 <= y0:
            return None, None, keys, notes
        box = (int(x0), int(y0), int(x1 - x0), int(y1 - y0))
        out = np.zeros((box[3], box[2]), np.float32)
        cx, cy, cw, ch = self.crop
        for k in keys:
            m = native.label_mask(self.labels, self.ss, k, (box[0] - cx, box[1] - cy, box[2], box[3]))
            if k == self.outer:
                full = np.ones_like(m)
                a0, b0, a1, b1 = max(cx - box[0], 0), max(cy - box[1], 0), min(cx + cw - box[0], box[2]), min(cy + ch - box[1], box[3])
                full[b0:b1, a0:a1] = m[b0:b1, a0:a1]
                m = full
            out = np.minimum(1, out + m)
        for n in wide:
            b, L, S = self._wide_map()
            out = np.maximum(out, native.label_mask(L, 1, n, (box[0] - b[0], box[1] - b[1], box[2], box[3])))
        return out, box, keys, notes

    def report(self):
        """Every section in layer coordinates: area share, bounding box, a good seed point."""
        inv = matrix.invert(self.m)
        x, y, w, h = self.crop
        out = []
        for i, s in enumerate(self.stats):
            n = i + 1
            area = s[0] / self.ss ** 2
            a, b = matrix.apply(inv, [s[1] / self.ss + x, s[2] / self.ss + y]), matrix.apply(inv, [s[3] / self.ss + x, s[4] / self.ss + y])
            seed = matrix.apply(inv, [(s[6] + 0.5) / self.ss + x, (s[7] + 0.5) / self.ss + y])
            if n == self.outer:
                area += self.canvas[0] * self.canvas[1] - w * h
                a, b = matrix.apply(inv, [0, 0]), matrix.apply(inv, self.canvas)
            if area < 6:
                continue
            out.append({"label": n, "seed": [round(float(v), 1) for v in seed], "area": round(area / self.k ** 2),
                        "box": [round(float(v), 1) for v in (min(a[0], b[0]), min(a[1], b[1]), abs(b[0] - a[0]), abs(b[1] - a[1]))],
                        "touches_edge": bool(s[5]) or n == self.outer})
        return sorted(out, key=lambda r: -r["area"])
