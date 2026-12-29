"""Speech bubbles: they size themselves to their text and grow a tail toward the speaker."""
from __future__ import annotations

import math

import numpy as np

from . import curves, matrix, native
from .errors import DrawError, check_keys, choice, is_num, num, nums
from .text import ANCHORS, TYPE_KEYS, Text, Type

TYPES = ("speech", "round", "box", "caption", "thought", "shout", "whisper", "electric", "wavy", "none", "custom")
BUBBLE_KEYS = TYPE_KEYS | {"id", "style", "type", "text", "position", "anchor", "size", "width", "padding", "fill", "outline", "tail",
                           "text_fill", "opacity", "shape", "radius", "spikes", "depth", "seed", "join", "panel", "hidden",
                           "shadow", "rotate", "edge", "clip", "roundness", "aspect", "text_offset", "wobble"}
TAIL_KEYS = {"to", "width", "bend", "type", "from", "gap", "zigzags"}
EDGE_KEYS = {"side", "at", "inset", "cut", "span", "line"}
SIDES = {"left": "l", "right": "r", "top": "t", "bottom": "b", "top-left": "tl", "top-right": "tr", "bottom-left": "bl", "bottom-right": "br"}
FAR = 1e6


class Frame:
    """What a bubble can stick to: the page, or a panel (possibly slanted). ``inset`` keeps clear of the border line."""

    def __init__(self, box, poly=None, inset=0.0):
        self.x, self.y, self.w, self.h = (float(v) for v in box)
        self.poly, self.inset = poly, inset

    def limits(self, at):
        """(left, top, right, bottom) of the frame along the row and column through a point."""
        out = [self.x, self.y, self.x + self.w, self.y + self.h]
        if self.poly is not None:
            for k in (0, 1):  # crossings with the horizontal, then the vertical, line through the point
                a, b = self.poly, np.roll(self.poly, -1, 0)
                o = 1 - k
                hit = (a[:, o] > at[o]) != (b[:, o] > at[o])
                if hit.any():
                    t = (at[o] - a[hit, o]) / (b[hit, o] - a[hit, o])
                    v = a[hit, k] + (b[hit, k] - a[hit, k]) * t
                    out[k], out[k + 2] = float(v.min()), float(v.max())
        return out


def _super(cx, cy, a, b, n=2.5, count=96):
    t = np.linspace(0, 2 * math.pi, count, endpoint=False)
    c, s = np.cos(t), np.sin(t)
    return np.stack([cx + a * np.sign(c) * np.abs(c) ** (2 / n), cy + b * np.sign(s) * np.abs(s) ** (2 / n)], 1)


class Bubble:
    def __init__(self, obj, ctx, path, index=0, frame=None):
        from .color import Fill
        self.frame = frame or Frame((0, 0, *ctx.size))
        self.path, self.id = path, obj.get("id")
        check_keys(obj, BUBBLE_KEYS, path)
        self.kind = t = choice(obj.get("type", "speech"), TYPES, f"{path}.type")
        txt = obj.get("text", "")
        td = {k: obj[k] for k in TYPE_KEYS if k in obj}
        td.setdefault("align", "left" if t == "caption" else "center")
        if t == "whisper":
            td.setdefault("font_size", ctx.font_size * 0.85)
        elif t == "shout":
            td.setdefault("bold", True)
            td.setdefault("font_size", ctx.font_size * 1.2)
        self.type = ty = Type(td, txt, ctx, path)
        fs = ty.size
        pad = obj.get("padding", fs * (0.62 if t in ("caption", "box") else 0.6))
        self.pad, self.pad_y = (num(pad, f"{path}.padding", 0),) * 2 if is_num(pad) or not isinstance(pad, list) else nums(pad, f"{path}.padding", 2, 0)
        self.power = num(obj.get("roundness", 2.0 if t == "round" else 2.5), f"{path}.roundness", 1.2, 20)
        self.aspect = num(obj["aspect"], f"{path}.aspect", 0.2, 20) if "aspect" in obj else 3.2 if t == "caption" else 1.75
        self.wobble = num(obj.get("wobble", 0), f"{path}.wobble", 0)
        self.fill = Fill(obj.get("fill", {"caption": "#fff6d6"}.get(t, "#fff")), ctx.palette, f"{path}.fill")
        o = obj.get("outline", {})
        rings = o if isinstance(o, list) else [o]
        if not rings:
            rings = [0]
        rings = [{"thickness": r} if is_num(r) else r for r in rings]
        o = rings[0]
        for i, r in enumerate(rings):
            check_keys(r, {"thickness", "fill", "dash"} if i == 0 else {"thickness", "fill"}, f"{path}.outline" + (f"[{i}]" if len(rings) > 1 else ""))
        self.rings = [(num(r.get("thickness", max(1.0, fs * 0.09)), f"{path}.outline[{i}].thickness", 0),
                       Fill(r.get("fill", "#111"), ctx.palette, f"{path}.outline[{i}].fill")) for i, r in enumerate(rings) if i]
        self.edge = num(o.get("thickness", max(1.0, fs * 0.09)), f"{path}.outline.thickness", 0)
        self.edge_fill = Fill(o.get("fill", "#111"), ctx.palette, f"{path}.outline.fill")
        self.dash = nums(o["dash"], f"{path}.outline.dash", 2, 0) if "dash" in o else [fs * 0.32, fs * 0.3] if t == "whisper" else None
        self.opacity = num(obj.get("opacity", 1), f"{path}.opacity", 0, 1)
        self.seed = int(num(obj.get("seed", index + 1), f"{path}.seed", 0))
        self.spikes = int(num(obj.get("spikes", 0), f"{path}.spikes", 0, 400))
        self.depth = num(obj.get("depth", 1), f"{path}.depth", 0, 10)
        self.radius = num(obj.get("radius", fs * 0.7), f"{path}.radius", 0)
        self.rotate = num(obj.get("rotate", 0), f"{path}.rotate")
        self.shadow = None
        if "shadow" in obj:
            s = obj["shadow"]
            check_keys(s, {"offset", "fill", "blur"}, f"{path}.shadow")
            self.shadow = (nums(s.get("offset", [5, 5]), f"{path}.shadow.offset", 2),
                           Fill(s.get("fill", "#000@0.35"), ctx.palette, f"{path}.shadow.fill"), num(s.get("blur", 0), f"{path}.shadow.blur", 0))
        self.warnings = []
        self.custom = None
        size = obj.get("size")
        size = nums(size, f"{path}.size", 2, 1) if size is not None else None
        self.sides, self.clip, self.cut_line = "", None, False
        shift = nums(obj.get("text_offset", [0, 0]), f"{path}.text_offset", 2)
        if "edge" in obj:
            if t == "custom":
                raise DrawError(f"{path}.edge", "a custom bubble has its own shape; use \"clip\": true to cut it at the edge")
            lines = self._stick(ty, obj, size, path)
        elif t == "custom":
            from .lines import bounds, build_all
            if not isinstance(obj.get("shape"), dict):
                raise DrawError(path, "a custom bubble needs 'shape', e.g. {\"points\": [[...], ...], \"closed\": true}")
            self.custom = build_all(obj["shape"], ctx, f"{path}.shape")
            x, y, w, h = bounds(self.custom)
            self.cx, self.cy, self.hw, self.hh = x + w / 2, y + h / 2, w / 2, h / 2
            lines = self._fit(ty, obj, (w, h))
        else:
            if "position" not in obj:
                raise DrawError(path, "needs a 'position': [x, y]")
            if size is None:
                lines = self._auto(ty, obj.get("width"), path)
            else:
                self.hw, self.hh = size[0] / 2, size[1] / 2
                lines = self._fit(ty, obj, size)
            ax, ay = ANCHORS[choice(obj.get("anchor", "center"), ANCHORS, f"{path}.anchor")]
            x, y = nums(obj["position"], f"{path}.position", 2)
            self.cx, self.cy = x + (1 - 2 * ax) * self.hw, y + (1 - 2 * ay) * self.hh
        if not self.sides:
            self.tx, self.ty = self.cx, self.cy
        if obj.get("clip") and self.clip is None:
            self.clip = self._clip_box("ltrb")
        self.tx, self.ty = self.tx + shift[0], self.ty + shift[1]
        if self.rotate:
            self.tx, self.ty = (float(v) for v in matrix.apply(matrix.about(matrix.rotate(self.rotate), self.cx, self.cy), [self.tx, self.ty]))
        self.text = None
        if txt:
            self.text = Text({"position": [self.tx, self.ty], "anchor": "center", "fill": obj.get("text_fill", "#111"),
                              "opacity": 1, "rotate": self.rotate}, ctx, path, ty, lines)
        self.tails = self._parse_tails(obj.get("tail"), fs, path)
        j = obj.get("join", [])
        self.joins = [j] if isinstance(j, str) else list(j)
        self._body = self._shape()

    # -- layout
    @property
    def rectangular(self):
        return self.kind in ("caption", "box", "none")

    def _radii(self, lines, ty):
        """Half-size of the body that just holds the lines plus padding."""
        ws = np.array([w for _, w in lines]) / 2
        h = ty.cap * ty.size + (len(lines) - 1) * ty.lead * ty.size
        if self.rectangular:
            return ws.max() + self.pad, h / 2 + self.pad_y
        top = -h / 2 + np.arange(len(lines)) * ty.lead * ty.size
        y = np.maximum(np.abs(top), np.abs(top + ty.cap * ty.size))
        a, b = max(ws.max(), 1), max(h / 2, 1)
        n = self.power
        s = max(1.0, float((((ws / a) ** n + (y / b) ** n) ** (1 / n)).max()))
        # the spare room goes mostly to the width, which is what a letterer would do
        return a * s + self.pad, b * s + self.pad_y * 0.85

    def _auto(self, ty, width, path):
        if width is not None:
            lines = ty.wrap(num(width, f"{path}.width", 1))
        else:
            whole = sum(w for _, w in ty.wrap())
            best = None
            lo = max(ty.longest_word(), ty.size * 2)
            target = self.aspect
            for wrap in np.geomspace(lo, max(lo * 1.01, min(whole + 1, ty.size * 22)), 28):
                ls = ty.wrap(wrap)
                ws = [w for _, w in ls]
                a, b = self._radii(ls, ty)
                cost = abs(math.log(a / b / target)) + 0.55 * (1 - sum(ws) / (len(ws) * max(ws) + 1e-6))
                if not self.rectangular and len(ws) > 2:  # prefer lines that swell in the middle
                    cost += 0.25 * max(0, max(ws[0], ws[-1]) - max(ws[1:-1])) / max(ws)
                if len(ws) > 1 and ws[-1] < 0.3 * max(ws):
                    cost += 0.2  # avoid a lonely last word
                if best is None or cost < best[0] - 1e-9:
                    best = (cost, ls)
            lines = best[1]
        self.hw, self.hh = self._radii(lines, ty)
        self.hw = max(self.hw, self.hh * min(0.9, self.aspect)) if not self.rectangular else self.hw
        return lines

    # -- sticking to the edge of the page or a panel
    def _clip_box(self, sides):
        """(left, top, right, bottom) the bubble is cut to; open sides are far away."""
        f = self.frame
        if f.poly is not None:  # slanted: the panel's own outline does the cutting, see _clip_mask
            return f.x, f.y, f.x + f.w, f.y + f.h
        l, t, r, b = f.limits((self.cx, self.cy))
        i = self.inset if self.sides else self.frame.inset
        return (l + i if "l" in sides else -FAR, t + i if "t" in sides else -FAR, r - i if "r" in sides else FAR, b - i if "b" in sides else FAR)

    def _stick(self, ty, obj, size, path):
        """Grow the balloon out of one side or corner of its frame. The frame cuts it; the lettering stays inside."""
        e = obj["edge"]
        e = {"side": e} if isinstance(e, str) else e
        p = f"{path}.edge"
        check_keys(e, EDGE_KEYS, p)
        side = choice(e.get("side", "bottom"), SIDES, f"{p}.side")
        self.sides = sides = SIDES[side]
        if "anchor" in obj or (len(sides) == 2 and "position" in obj):
            raise DrawError(path, "edge decides where the bubble goes; leave out " + ("anchor" if "anchor" in obj else "position (use inset to move it off the corner)"))
        span = bool(e.get("span", False))
        if span and len(sides) == 2:
            raise DrawError(f"{p}.span", "works with a single side: left, right, top or bottom")
        fr = self.frame
        self.inset = num(e.get("inset", fr.inset), f"{p}.inset", 0)
        self.cut_line = bool(e.get("line", False))
        cut = num(e.get("cut", 0.25), f"{p}.cut", 0, 0.49)
        tall = sides in ("l", "r")  # runs along a vertical edge
        room = (fr.h if tall else fr.w) - 2 * self.inset
        where = num(e.get("at", 0.5), f"{p}.at", 0, 1)
        along = (fr.y if tall else fr.x) + self.inset + room * where
        if "position" in obj:
            if "at" in e:
                raise DrawError(p, "use either at (0-1 along the edge) or position, not both")
            along = nums(obj["position"], f"{path}.position", 2)[1 if tall else 0]
        ask = obj.get("width")
        if span and not tall and size is None and ask is None:
            ask = room - 2 * self.pad if self.rectangular else room * 0.72
        self.fixed_along = "position" in obj
        full = ty.size
        while True:
            if size is not None:
                ask = size[0] - 2 * self.pad
                lines = ty.wrap(ask)
            else:
                lines = self._auto(ty, ask, path)
            a0, b0 = self._radii(lines, ty)
            ok = self._place(lines, ty, a0, b0, size, cut, along, room, span, tall)
            if ok or "font_size" in obj or ty.size < full * 0.45:
                break
            ty.size *= 0.95
        if not ok:
            self.warnings.append("the text does not fit inside the bubble's size; make it bigger, lower font_size, or leave out size so the bubble fits itself")
        self.clip = self._clip_box(sides if not span else sides + ("tb" if tall else "lr"))
        return lines

    def _place(self, lines, ty, a0, b0, size, cut, along, room, span, tall):
        """Find the smallest balloon whose visible part holds the lettering; sets the body and the text centre."""
        ws = np.array([w for _, w in lines]) / 2
        th = ty.cap * ty.size + (len(lines) - 1) * ty.lead * ty.size
        top = -th / 2 + np.arange(len(lines)) * ty.lead * ty.size
        px = np.concatenate([-ws, ws, -ws, ws])
        py = np.concatenate([top, top, top + ty.cap * ty.size, top + ty.cap * ty.size])
        over = max(self.pad, self.pad_y, self.radius * 1.6) + 2 * self.edge + sum(r[0] for r in self.rings) + self.inset
        L, T, R, B = "l" in self.sides, "t" in self.sides, "r" in self.sides, "b" in self.sides
        horiz, vert = L or R, T or B
        for s in np.geomspace(0.5, 6, 150) if size is None and not self.rectangular else (1.0,):
            if self.rectangular:
                w = size[0] if size else 2 * a0
                h = size[1] if size else 2 * b0
                a, b = (w + (over if horiz else 0)) / 2, (h + (over if vert else 0)) / 2
                if span:
                    a, b = (a, room / 2 + over) if tall else (room / 2 + over, b)
            else:
                a, b = a0 * s, b0 * s
                if size:
                    a, b = size[0] / 2 / (1 - cut if horiz else 1), size[1] / 2 / (1 - cut if vert else 1)
                if span:
                    a, b = (a, room * 0.68) if tall else (room * 0.68, b)
            vis = [2 * v - (over if stuck else 0) if self.rectangular else 2 * v * (1 - cut) for v, stuck in ((a, horiz), (b, vert))]
            if not span and not (horiz and vert):  # keep the free ends of the balloon inside the frame
                half = b if tall else a
                lo = (self.frame.y if tall else self.frame.x) + self.inset
                mid = min(max(along, lo + half), lo + room - half) if 2 * half <= room and not self.fixed_along else along
            else:
                mid = along if not span else (self.frame.y if tall else self.frame.x) + self.inset + room / 2
            cx, cy = mid, mid
            for _ in range(3):  # a slanted frame: its edge depends on where the bubble ends up
                l, t, r, bt = self.frame.limits((min(max(cx, self.frame.x + 1), self.frame.x + self.frame.w - 1),
                                                 min(max(cy, self.frame.y + 1), self.frame.y + self.frame.h - 1)))
                l, t, r, bt = l + self.inset, t + self.inset, r - self.inset, bt - self.inset
                cx = l + vis[0] - a if L else r - vis[0] + a if R else mid
                cy = t + vis[1] - b if T else bt - vis[1] + b if B else mid
            tx, ty_ = cx, cy
            n = self.power

            def reach(d, x, y):  # half-length of the body along a line at distance d from its centre
                return x * max(0.0, 1 - min(1.0, abs(d) / y) ** n) ** (1 / n)
            for _ in range(4):  # centre the lettering in what can be seen of the balloon
                if horiz:
                    h = a if self.rectangular else reach(abs(ty_ - cy) + th * 0.3, a, b)
                    tx = (l + cx + h) / 2 if L else (cx - h + r) / 2
                if vert:
                    h = b if self.rectangular else reach(abs(tx - cx) + ws.max() * 0.6, b, a)
                    ty_ = (t + cy + h) / 2 if T else (cy - h + bt) / 2
            gx, gy = self.pad * (1 if self.rectangular else 0.75), self.pad_y * (1 if self.rectangular else 0.75)
            if self.rectangular:
                ok = ws.max() * 2 + 2 * gx <= (vis[0] if not span or tall else room) + 0.6 and th + 2 * gy <= (vis[1] if not span or not tall else room) + 0.6
            else:
                ex, ey = np.abs(px + np.sign(px) * gx * 0.8 + tx - cx) / a, np.abs(py + np.sign(py) * gy * 0.8 + ty_ - cy) / b
                ok = bool((ex ** n + ey ** n <= 1).all())
                ok = ok and (not L or tx - ws.max() - gx >= l) and (not R or tx + ws.max() + gx <= r)
                ok = ok and (not T or ty_ - th / 2 - gy >= t) and (not B or ty_ + th / 2 + gy <= bt)
            if ok:
                break
        self.hw, self.hh, self.cx, self.cy, self.tx, self.ty = a, b, cx, cy, tx, ty_
        return ok

    def visible(self):
        """(x0, y0, x1, y1) of the body after its frame has cut it."""
        v = (self.cx - self.hw, self.cy - self.hh, self.cx + self.hw, self.cy + self.hh)
        if self.clip is None:
            return v
        c = self.clip
        return (max(v[0], c[0]), max(v[1], c[1]), min(v[2], c[2]), min(v[3], c[3]))

    def _fit(self, ty, obj, size):
        """Wrap into a fixed size; shrink the lettering only when no font_size was asked for."""
        full = ty.size
        while True:
            for k in np.linspace(1, 0.4, 16):
                lines = ty.wrap((size[0] - 2 * self.pad) * k)
                a, b = self._radii(lines, ty)
                if a <= size[0] / 2 + 0.5 and b <= size[1] / 2 + 0.5:
                    return lines
            if "font_size" in obj or ty.size < full * 0.45:
                self.warnings.append("the text does not fit inside the bubble's size; make it bigger, lower font_size, or "
                                     "leave out size so the bubble fits itself")
                return lines
            ty.size *= 0.95

    # -- shape
    def _parse_tails(self, v, fs, path):
        if v is None:
            return []
        p = f"{path}.tail"
        many = isinstance(v, list) and v and not is_num(v[0])
        out = []
        for i, t in enumerate(v if many else [v]):
            q = f"{p}[{i}]" if many else p
            t = t if isinstance(t, dict) else {"to": t}
            check_keys(t, TAIL_KEYS, q)
            if "to" not in t:
                raise DrawError(q, "needs 'to': [x, y], the point it aims at (the speaker's mouth)")
            kind = choice(t.get("type", "bubbles" if self.kind == "thought" else "point"), ("point", "bubbles", "line", "zigzag"), f"{q}.type")
            more = {"from": None if t.get("from") is None else math.radians(num(t["from"], f"{q}.from")),
                    "gap": num(t.get("gap", 0), f"{q}.gap", 0), "zigzags": int(num(t.get("zigzags", 2), f"{q}.zigzags", 1, 12))}
            w = num(t.get("width", min(fs * 1.0, self.hw * 0.7)), f"{q}.width", 0)
            out.append((np.array(nums(t["to"], f"{q}.to", 2)), w, num(t.get("bend", 0.15), f"{q}.bend", -1, 1), kind, more))
        return out

    def _shape(self):
        """Closed polygons (counted together as one silhouette) in local coordinates."""
        c, a, b, t = np.array([self.cx, self.cy]), self.hw, self.hh, self.kind
        rng = np.random.default_rng(self.seed)
        per = 2 * math.pi * math.sqrt((a * a + b * b) / 2)
        fs = self.type.size
        if t == "none":
            return []
        if self.custom is not None:
            polys = [curves.flatten(s, 0.1) for s in self.custom]
        elif t == "caption":
            polys = [curves.flatten(curves.rect(self.cx - a, self.cy - b, 2 * a, 2 * b))]
        elif t == "box":
            polys = [curves.flatten(curves.rect(self.cx - a, self.cy - b, 2 * a, 2 * b, self.radius), 0.1)]
        elif t == "round":
            polys = [_super(*c, a, b, self.power, 128)]
        elif t == "thought":
            n = self.spikes or max(7, int(round(per / (fs * 1.9))))
            ang = np.linspace(0, 2 * math.pi, 721)
            e = np.stack([a * np.cos(ang), b * np.sin(ang)], 1)
            L = curves.lengths(e)
            s = (np.arange(n) + rng.uniform(-0.12, 0.12, n)) / n * L[-1]
            ctr = np.stack([np.interp(s % L[-1], L, e[:, k]) for k in (0, 1)], 1)
            r = L[-1] / n * (0.62 + 0.1 * rng.random(n)) * (0.6 + 0.4 * self.depth)
            ctr = ctr * (1 - 0.42 * r[:, None] / np.maximum(np.hypot(*ctr.T), 1)[:, None])
            polys = [_super(*c, a, b, 2.2)] + [curves.flatten(curves.ellipse(*(c + p), q, q), 0.1) for p, q in zip(ctr, r)]
        elif t in ("shout", "electric"):
            n = self.spikes or max(10, int(round(per / (fs * (1.5 if t == "shout" else 0.8)))))
            ang = (np.arange(2 * n) + np.where(np.arange(2 * n) % 2, 0, rng.uniform(-0.35, 0.35, 2 * n))) * math.pi / n
            sp = fs * (rng.uniform(0.7, 1.7, 2 * n) if t == "shout" else rng.uniform(0.35, 0.6, 2 * n)) * self.depth
            out = np.where(np.arange(2 * n) % 2 == 0, sp, 0)
            base = np.stack([a * np.sign(np.cos(ang)) * np.abs(np.cos(ang)) ** 0.85, b * np.sign(np.sin(ang)) * np.abs(np.sin(ang)) ** 0.85], 1) * 1.04
            d = base / np.maximum(np.hypot(*base.T), 1e-6)[:, None]
            p = c + base + d * out[:, None]
            if t == "shout":  # the edge between two spikes bows inwards
                q = []
                for i in range(0, 2 * n, 2):
                    q += [p[i], p[i] * 0.45 + p[i + 1] * 0.55 - d[i] * out[i] * 0.10, p[i + 1],
                          p[(i + 2) % (2 * n)] * 0.45 + p[i + 1] * 0.55 - d[(i + 2) % (2 * n)] * out[(i + 2) % (2 * n)] * 0.10]
                p = np.array(q)
            polys = [p]
        elif t == "wavy":
            n = self.spikes or max(8, int(round(per / (fs * 1.6))))
            ang = np.linspace(0, 2 * math.pi, 360, endpoint=False)
            k = 1 + 0.16 * self.depth * fs / max(min(a, b), 1) * np.sin(ang * n)
            polys = [c + np.stack([a * np.cos(ang), b * np.sin(ang)], 1) * (k[:, None] + 0.04)]
        else:
            polys = [_super(*c, a, b, self.power, 160)]
        if self.wobble:
            polys = [self._shaky(p, rng) for p in polys]
        for to, w, bend, kind, more in self.tails:
            polys += self._tail(c, to, w, bend, kind, more)
        if self.rotate:
            m = matrix.about(matrix.rotate(self.rotate), *c)
            polys = [matrix.apply(m, p) for p in polys]
        return [p if _area(p) > 0 else p[::-1] for p in polys]

    def _shaky(self, p, rng):
        """An uneven, hand-drawn outline."""
        q = curves.resample(np.concatenate([p, p[:1]]), self.type.size * 0.25)[:-1]
        L = curves.lengths(np.concatenate([q, q[:1]]))
        u = L[:-1] / L[-1] * 2 * math.pi
        n = max(3, int(L[-1] / (self.type.size * 2.6)))
        v = sum(rng.uniform(0.4, 1) / (1 + 0.4 * i) * np.sin(u * (n + i) + rng.uniform(0, 6.28)) for i in range(-1, 3)) / 2
        t = np.roll(q, -1, 0) - np.roll(q, 1, 0)
        t /= np.maximum(np.hypot(*t.T), 1e-9)[:, None]
        return q + np.stack([-t[:, 1], t[:, 0]], 1) * (v * self.wobble)[:, None]

    def _edge_point(self, d):
        """Where a ray from the centre along unit vector d leaves the body."""
        if self.rectangular:
            return min(self.hw / max(abs(d[0]), 1e-9), self.hh / max(abs(d[1]), 1e-9))
        n = 2.0 if self.kind == "wavy" else self.power
        return 1 / ((abs(d[0]) / self.hw) ** n + (abs(d[1]) / self.hh) ** n) ** (1 / n)

    def _tail(self, c, to, w, bend, kind, more):
        if self.sides:  # leave from the part that can be seen
            c = np.array([self.tx, self.ty])
        v = to - c
        if more["gap"]:
            d = float(np.hypot(*v))
            to = c + v * max(0.0, 1 - more["gap"] / max(d, 1e-9))
            v = to - c
        # Aim the root part-way toward the tip so tails leave the body cleanly.
        root = c + np.array([np.clip(v[0], -self.hw * 0.55, self.hw * 0.55), np.clip(v[1], -self.hh * 0.3, self.hh * 0.3)]) * 0.8
        if more["from"] is not None:
            u = np.array([math.cos(more["from"]), math.sin(more["from"])])
            root = np.array([self.cx, self.cy]) + u * max(0.0, min(self._edge_point(u) * 0.72, self._edge_point(u) - w - self.edge))
        d = to - root
        dist = np.hypot(*d)
        if dist < 1e-6:
            return []
        d = d / dist
        nrm = np.array([-d[1], d[0]])
        body = np.array([self.cx, self.cy])
        e = self._edge_point((to - body) / max(np.hypot(*(to - body)), 1e-9))
        gap = np.hypot(*(to - body)) - e
        if self.sides:
            v = to - body
            c = body
        if gap <= 0:
            self.warnings.append("the tail points inside its own bubble, so it cannot be seen; move the bubble or the tail")
            return []
        if kind == "bubbles":
            p0 = c + v / np.hypot(*v) * (e + self.type.size * (1.35 if self.kind == "thought" else 0.75))
            n = max(2, min(5, int(np.hypot(*(to - p0)) / (self.type.size * 0.8)) + 1))
            return [curves.flatten(curves.ellipse(*(p0 + (to - p0) * i / max(n - 1, 1) + nrm * math.sin(math.pi * i / max(n - 1, 1)) * bend * gap),
                                                  *(np.array([1.15, 0.9]) * self.type.size * (0.55 - 0.36 * i / max(n - 1, 1)))), 0.1) for i in range(n)]
        if kind == "zigzag":  # a lightning bolt, for radios and loudspeakers
            n = more["zigzags"]
            left, right = [root - nrm * w * 0.6], [root + nrm * w * 0.6]
            for i in range(1, n + 1):
                at = root + d * dist * i / (n + 1)
                s = (1 if i % 2 else -1) * w * 0.7
                thin = w * 0.5 * (1 - i / (n + 1))
                left.append(at + nrm * (s - thin) - d * s * 0.5)
                right.append(at + nrm * (s + thin) - d * s * 0.5)
            return [np.array([*left, to, *right[::-1]])]
        side = bend * dist
        ctl = root + d * dist * 0.55 + nrm * side
        if kind == "line":
            w = self.edge * 0.5
        s = np.linspace(0, 1, 40)[:, None]
        mid = (1 - s) ** 2 * root + 2 * s * (1 - s) * ctl + s * s * to
        tg = 2 * (1 - s) * (ctl - root) + 2 * s * (to - ctl)
        tg /= np.maximum(np.hypot(*tg.T), 1e-9)[:, None]
        off = np.stack([-tg[:, 1], tg[:, 0]], 1) * (w / 2) * (1.25 * (1 - s) ** 0.9 if kind != "line" else 1 - 0 * s)
        return [np.concatenate([mid - off, (mid + off)[::-1]])]

    def link(self, other):
        """A bridge that merges two balloons of the same speaker."""
        a, b = np.array([self.tx, self.ty]), np.array([other.tx, other.ty])
        d = b - a
        n = np.array([-d[1], d[0]]) / max(np.hypot(*d), 1e-9) * self.type.size * 0.55
        p = np.array([a - n, b - n, b + n, a + n])
        return p if _area(p) > 0 else p[::-1]

    def bbox(self):
        if not self._body:
            return (self.cx - self.hw, self.cy - self.hh, 2 * self.hw, 2 * self.hh)
        a = np.concatenate(self._body)
        lo, hi = a.min(0), a.max(0)
        return (*lo, *(hi - lo))


def _clip_mask(group, m, box):
    """What the frames of these bubbles leave visible, or None."""
    out = None
    for b in group:
        if b.clip is None:
            continue
        lo, hi = matrix.apply(matrix.invert(m), [(box[0] - 9, box[1] - 9), (box[0] + box[2] + 9, box[1] + box[3] + 9)])
        x0, y0, x1, y1 = max(b.clip[0], lo[0]), max(b.clip[1], lo[1]), min(b.clip[2], hi[0]), min(b.clip[3], hi[1])
        q = native.fill([matrix.apply(m, np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], float))], box) if x1 > x0 and y1 > y0 else np.zeros((box[3], box[2]), np.float32)
        if b.frame.poly is not None:  # a slanted panel, minus its border
            pts = matrix.apply(m, b.frame.poly)
            q = q * native.fill([pts], box)
            inset = b.inset if b.sides else b.frame.inset
            if inset > 0:
                q = q * (1 - native.stroke([(pts, np.full(len(pts), 2 * inset * matrix.factor(m)), True, 0, 0)], box, 1, 9.0))
        out = q if out is None else out * q
    return None if out is None else np.ascontiguousarray(out.astype(np.float32))


def _area(p):
    x, y = p[:, 0], p[:, 1]
    return float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y))


def groups(bubbles, path="bubbles"):
    """Bubbles connected by ``join`` are drawn as a single shape. Returns [[bubble, ...], ...]."""
    ids = {b.id: b for b in bubbles if b.id}
    parent = {id(b): id(b) for b in bubbles}

    def root(k):
        while parent[k] != k:
            k = parent[k]
        return k
    for b in bubbles:
        for j in b.joins:
            if j not in ids or ids[j] is b:
                from .errors import suggest
                raise DrawError(f"{b.path}.join", f"no other bubble has the id '{j}'{suggest(j, ids)}")
            parent[root(id(b))] = root(id(ids[j]))
    out = {}
    for b in bubbles:
        out.setdefault(root(id(b)), []).append(b)
    return list(out.values()), ids


def draw(buf, bubbles, m):
    """Draw every bubble body (all outlines of a joined group first, then their fills)."""
    H, W = buf.shape[:2]
    k = matrix.factor(m)
    grp, ids = groups(bubbles)
    for g in grp:
        polys, strokes = [], []
        for b in g:
            body = [matrix.apply(m, p) for p in b._body]
            links = [matrix.apply(m, b.link(ids[j])) for j in b.joins]
            polys.append(body + links)
            strokes.append(b)
        flat = [p for ps in polys for p in ps]
        if not flat:
            continue
        a = np.concatenate(flat)
        sh = max((np.abs(b.shadow[0]).max() + 3 * b.shadow[2] for b in g if b.shadow), default=0) * k
        pad = max(b.edge + sum(r[0] for r in b.rings) for b in g) * k * 9 + 3 + sh
        lo = np.maximum(np.floor(a.min(0) - pad), 0).astype(int)
        hi = np.minimum(np.ceil(a.max(0) + pad), [W, H]).astype(int)
        if (hi <= lo).any():
            continue
        box = (int(lo[0]), int(lo[1]), int(hi[0] - lo[0]), int(hi[1] - lo[1]))
        tmp = np.zeros((box[3], box[2], 4), np.float32)
        lbox = (0, 0, box[2], box[3])
        m2 = matrix.mul(matrix.translate(-lo[0], -lo[1]), m)
        union = native.fill(flat, box)
        for b, ps in zip(g, polys):  # extra outlines, the outermost first
            wide = [b.edge + sum(r[0] for r in b.rings[:i + 1]) for i in range(len(b.rings))]
            for w, (_, fill) in list(zip(wide, b.rings))[::-1]:
                if ps and w > 0:
                    pnt, lut = fill.paint(b.bbox(), m2)
                    native.paint(tmp, native.stroke([(p, np.full(len(p), 2 * w * k), True, 0, 0) for p in ps], box, 1, 9.0), lbox, pnt, lut)
        for b, ps in zip(g, polys):  # outlines, doubled in width; the fill then covers the inner half
            if b.edge <= 0 or not ps:
                continue
            lines = []
            w = 2 * b.edge * k
            for p in ps:
                q = np.concatenate([p, p[:1]])
                if b.dash:
                    L = curves.lengths(q)
                    n = max(1, round(L[-1] / (sum(b.dash) * k)))
                    per = L[-1] / n
                    on = per * b.dash[0] / sum(b.dash)
                    lines += [(s, np.full(len(s), w), False, 0, 0) for s in
                              (curves.slice_polyline(q, L, i * per, i * per + on) for i in range(n))]
                else:
                    lines.append((p, np.full(len(p), w), True, 0, 0))
            pnt, lut = b.edge_fill.paint(b.bbox(), m2)
            native.paint(tmp, native.stroke(lines, box, 1, 9.0), lbox, pnt, lut)
        black = type(g[0].fill)("#000").paint((0, 0, 1, 1), m2)[0]
        native.paint(tmp, union, lbox, black, None, 1, "erase")
        done = np.zeros_like(union)
        for b, ps in zip(g, polys):
            if ps:
                part = native.fill(ps, box) if len(g) > 1 else union
                pnt, lut = b.fill.paint(b.bbox(), m2)
                native.paint(tmp, np.clip(part - done, 0, 1), lbox, pnt, lut)
                done = np.maximum(done, part)
        keep = _clip_mask(g, m, box)
        if keep is not None:
            for b in g:
                if b.cut_line and b.edge > 0:  # ink the cut as well
                    x0, y0, x1, y1 = b.clip
                    e = [((x0, -FAR), (x0, FAR)), ((x1, -FAR), (x1, FAR)), ((-FAR, y0), (FAR, y0)), ((-FAR, y1), (FAR, y1))]
                    e = [q for q, v in zip(e, (x0, x1, y0, y1)) if abs(v) < FAR]
                    lo2, hi2 = matrix.apply(matrix.invert(m), [(box[0] - 9, box[1] - 9), (box[0] + box[2] + 9, box[1] + box[3] + 9)])
                    e = [matrix.apply(m, np.clip(np.array(q, float), lo2, hi2)) for q in e]
                    s = native.stroke([(q, np.full(2, 2 * b.edge * k), False, 0, 0) for q in e], box, 0)
                    pnt, lut = b.edge_fill.paint(b.bbox(), m2)
                    native.paint(tmp, s * union, lbox, pnt, lut)
            tmp *= keep[..., None]
        b = g[0]
        if b.shadow:
            off, fill, blur = b.shadow
            d = np.array(off) * k
            s = native.fill([p + d for p in flat], box)
            if blur:
                native.blur(s, blur * k)
            if keep is not None:
                s *= keep
            pnt, lut = fill.paint(b.bbox(), m)
            native.paint(buf, s * (1 - np.minimum(1, tmp[..., 3])), box, pnt, lut)
        native.composite(buf, tmp, lo, opacity=b.opacity)
