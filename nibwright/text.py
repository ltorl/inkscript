"""Text: shaping, bold/italic ranges, wrapping, warps, outlines and shadows."""
from __future__ import annotations

import math
import re
import unicodedata

import numpy as np

from . import fonts, matrix, native
from .errors import DrawError, check_keys, choice, is_num, num, nums

TYPE_KEYS = {"font", "font_size", "bold", "italic", "align", "line_height", "letter_spacing", "caps"}
TEXT_KEYS = TYPE_KEYS | {"text", "position", "anchor", "width", "fill", "outline", "shadow", "rotate", "skew", "warp", "jitter",
                         "opacity", "blend", "blur", "id", "style", "panel", "hidden"}
ANCHORS = {f"{v}-{h}" if v and h else (v or h or "center"): (x, y)
           for v, y in (("top", 0), ("", 0.5), ("bottom", 1)) for h, x in (("left", 0), ("", 0.5), ("right", 1))}
_TOKENS = re.compile(r"\s+|[\u2e80-\u9fff\uac00-\ud7af\uff00-\uffef]|[^\s\u2e80-\u9fff\uac00-\ud7af\uff00-\uffef]+?(?:[-\u2013\u2014](?=\w)|(?=[\s\u2e80-\u9fff\uac00-\ud7af\uff00-\uffef]|$))")


def parse_ranges(v, text, path):
    """bold / italic -> a flag per character.

    true | [index, range] | {"index": i, "range": n} | "words to match" | a list of any of these.
    """
    flags = [False] * len(text)
    if v is None or v is False:
        return flags
    if v is True:
        return [True] * len(text)
    if isinstance(v, (str, dict)) or (isinstance(v, list) and len(v) == 2 and all(is_num(x) for x in v)):
        v = [v]
    if not isinstance(v, list):
        raise DrawError(path, "expected true, [index, range], {\"index\", \"range\"} or the words to style")
    for i, r in enumerate(v):
        p = f"{path}[{i}]"
        if isinstance(r, str):
            at, n = text.find(r), 0
            if at < 0 or not r:
                raise DrawError(p, f"{r!r} does not appear in the text")
            while at >= 0:
                flags[at:at + len(r)] = [True] * len(r)
                at = text.find(r, at + len(r))
            continue
        if isinstance(r, dict):
            check_keys(r, {"index", "range"}, p)
            r = [r.get("index"), r.get("range")]
        at, n = (int(x) for x in nums(r, p, 2, 0))
        if at + n > len(text):
            raise DrawError(p, f"index {at} + range {n} runs past the end of the text ({len(text)} characters)")
        flags[at:at + n] = [True] * n
    return flags


class Type:
    """Font settings plus a string: measures, wraps and produces outlines."""

    def __init__(self, obj, text, ctx, path):
        if not isinstance(text, str):
            raise DrawError(f"{path}.text", f"expected a string, got {text!r}")
        b, i = parse_ranges(obj.get("bold"), text, f"{path}.bold"), parse_ranges(obj.get("italic"), text, f"{path}.italic")
        if obj.get("caps"):  # upper-case character by character, so ranges stay aligned
            up = [c.upper() for c in text]
            b = [f for f, u in zip(b, up) for _ in u]
            i = [f for f, u in zip(i, up) for _ in u]
            text = "".join(up)
        self.text, self.flags = text, list(zip(b, i))
        self.family = obj.get("font", "Comic Neue")
        if not isinstance(self.family, str):
            raise DrawError(f"{path}.font", "expected a font name or file")
        self.size = num(obj.get("font_size", ctx.font_size), f"{path}.font_size", 0.5)
        self.lead = num(obj.get("line_height", 1.15), f"{path}.line_height", 0.1)
        self.track = num(obj.get("letter_spacing", 0), f"{path}.letter_spacing")
        self.align = choice(obj.get("align", "left"), ("left", "center", "right"), f"{path}.align")
        self.base, self.path = ctx.base, path
        try:
            self.cap = fonts.find(self.family, base=self.base)[0].cap_height
        except KeyError as e:
            raise DrawError(f"{path}.font", str(e.args[0])) from None
        self.missing = set()
        self._tokens()

    def _run(self, s, flags):
        """Glyphs of one token: [(face, slant, gid, x, y)] in em units, and its advance."""
        out, x, i, rtl = [], 0.0, 0, False
        while i < len(s):
            j = i
            while j < len(s) and flags[j] == flags[i]:
                j += 1
            face, slant = fonts.find(self.family, *flags[i], self.base)
            parts = [(face, s[i:j])]
            if face.shape(s[i:j])[2]:  # some characters are missing: split and use fallback fonts
                parts = []
                for ch in s[i:j]:
                    f = face
                    if face.shape(ch)[2] and not ch.isspace():
                        f = next((q for q in fonts.fallback(flags[i][0]) if not q.shape(ch)[2]), None)
                        if f is None:
                            self.missing.add(ch)
                            f = face
                    if parts and parts[-1][0] is f:
                        parts[-1] = (f, parts[-1][1] + ch)
                    else:
                        parts.append((f, ch))
            for f, t in parts:
                g, r, _ = f.shape(t)
                rtl = rtl or r
                for gid, adv, dx, dy in g:
                    out.append((f, slant, gid, x + dx, dy))
                    x += adv + self.track / self.size
            i = j
        return out, x, rtl

    def _tokens(self):
        self.paras = []
        at = 0
        for line in self.text.split("\n"):
            toks = []
            for m in _TOKENS.finditer(line):
                g, w, rtl = self._run(m.group(), self.flags[at + m.start():at + m.end()])
                toks.append((g, w, m.group().isspace(), rtl))
            self.paras.append(toks)
            at += len(line) + 1

    def longest_word(self):
        return max((w for p in self.paras for _, w, sp, _ in p if not sp), default=0) * self.size

    def wrap(self, width=None):
        """Break into lines: [(tokens, width in px)]."""
        lim = math.inf if width is None else width / self.size + 1e-6
        lines = []
        for toks in self.paras:
            cur, w = [], 0.0
            for t in toks:
                if cur and not t[2] and w + t[1] > lim:
                    lines.append(cur)
                    cur, w = [], 0.0
                if t[2] and not cur and lines and toks[0] is not t:
                    continue
                cur.append(t)
                w += t[1]
            lines.append(cur)
        out = []
        for l in lines:
            while l and l[-1][2]:
                l = l[:-1]
            if sum(t[3] for t in l) * 2 > sum(not t[2] for t in l):
                l = l[::-1]
            out.append((l, max(0.0, sum(t[1] for t in l) * self.size - (self.track if l else 0))))
        return out

    def block(self, width=None, lines=None):
        """(line widths, total width, total height). Height runs from the top of the capitals to the last baseline."""
        lines = lines or self.wrap(width)
        ws = [w for _, w in lines]
        return lines, max(ws, default=0), self.cap * self.size + (len(lines) - 1) * self.lead * self.size

    def outlines(self, lines, width):
        """Outline polygons with the block's top-left at (0, 0): (polygons, faux-bold polygons, letters)."""
        polys, letters = [], []
        for n, (toks, w) in enumerate(lines):
            x = {"left": 0, "center": (width - w) / 2, "right": width - w}[self.align]
            y = (self.cap + n * self.lead) * self.size
            for g, adv, sp, _ in toks:
                for face, slant, gid, gx, gy in g:
                    o = face.outline(gid)
                    if o:
                        k = self.size
                        letters.append(len(polys))
                        for c in o:
                            px = c[:, 0] - slant * c[:, 1]
                            polys.append((np.stack([x + (px + gx) * k, y + (c[:, 1] + gy) * k], 1), face.synthetic_bold))
                x += adv * self.size
        letters.append(len(polys))
        return polys, letters


def parse_warp(v, path):
    if v is None:
        return None
    check_keys(v, {"arc", "wave", "waves", "grow", "bulge"}, path)
    w = {k: num(v.get(k, d), f"{path}.{k}") for k, d in (("arc", 0), ("wave", 0), ("waves", 1), ("bulge", 0))}
    w["arc"] = max(-350, min(350, w["arc"]))
    w["grow"] = nums(v["grow"], f"{path}.grow", 2, 0.01) if "grow" in v else None
    return w


def apply_warp(polys, warp, w, h):
    """Bend outlines inside the block (w, h)."""
    out = []
    for p in polys:
        q = np.concatenate([p, p[:1]])
        q = _densify(q, max(h / 14, 1.0))[:-1]
        x, y = q[:, 0] / max(w, 1e-6), q[:, 1]
        c = h / 2
        k = np.ones(len(x))
        if warp["grow"]:
            k = k * (warp["grow"][0] + (warp["grow"][1] - warp["grow"][0]) * x)
        if warp["bulge"]:
            k = k * (1 + warp["bulge"] * np.sin(np.clip(x, 0, 1) * math.pi))
        y = c + (y - c) * k
        if warp["wave"]:
            y = y + np.sin(x * 2 * math.pi * warp["waves"]) * warp["wave"] * h
        X = q[:, 0]
        if warp["arc"]:  # positive arcs the middle upwards
            a = math.radians(warp["arc"])
            r = w / a
            t = (x - 0.5) * a
            d = r + (c - y)
            X, y = w / 2 + d * np.sin(t), c + r - d * np.cos(t)
        out.append(np.stack([X, y], 1))
    return out


def _densify(p, step):
    from .curves import resample
    return resample(p, step)


class Text:
    """A placed text object, or the lettering of a bubble when ``lines``/``box`` are given."""

    def __init__(self, obj, ctx, path, type_=None, lines=None):
        from .color import Fill
        self.path = path
        self.id = obj.get("id")
        if type_ is None:
            check_keys(obj, TEXT_KEYS, path)
            if "text" not in obj:
                raise DrawError(path, "needs 'text'")
            type_ = Type(obj, obj["text"], ctx, path)
        self.type = type_
        width = num(obj["width"], f"{path}.width", 1) if "width" in obj else None
        self.lines, self.w, self.h = type_.block(width, lines)
        self.wrap_width = width
        if width is not None and type_.align != "left":
            self.w = max(self.w, width)
        ax, ay = ANCHORS[choice(obj.get("anchor", "top-left"), ANCHORS, f"{path}.anchor")]
        pos = nums(obj.get("position", [0, 0]), f"{path}.position", (2, 3))
        if len(pos) == 3:
            if ctx.camera is None:
                raise DrawError(f"{path}.position", "3D positions need a camera")
            pos = list(ctx.camera.project(pos, path))
        self.pos = pos
        self.box = (pos[0] - ax * self.w, pos[1] - ay * self.h, self.w, self.h)
        self.fill = Fill(obj.get("fill", "#000"), ctx.palette, f"{path}.fill")
        o = obj.get("outline")
        self.outlines = []
        for i, q in enumerate(o if isinstance(o, list) else [o] if o else []):
            check_keys(q, {"thickness", "fill"}, f"{path}.outline")
            self.outlines.append((num(q.get("thickness", 4), f"{path}.outline.thickness", 0),
                                  Fill(q.get("fill", "#fff"), ctx.palette, f"{path}.outline.fill")))
        s = obj.get("shadow")
        self.shadow = None
        if s is not None:
            check_keys(s, {"offset", "fill", "blur", "solid"}, f"{path}.shadow")
            self.shadow = (nums(s.get("offset", [4, 4]), f"{path}.shadow.offset", 2),
                           Fill(s.get("fill", "#000"), ctx.palette, f"{path}.shadow.fill"),
                           num(s.get("blur", 0), f"{path}.shadow.blur", 0), bool(s.get("solid")))
        self.warp = parse_warp(obj.get("warp"), f"{path}.warp")
        j = obj.get("jitter")
        j = {"rotate": j} if is_num(j) else j
        if j is not None:
            check_keys(j, {"rotate", "offset", "seed"}, f"{path}.jitter")
            j = (num(j.get("rotate", 5), f"{path}.jitter.rotate"), num(j.get("offset", 0.04), f"{path}.jitter.offset"),
                 int(num(j.get("seed", 1), f"{path}.jitter.seed", 0)))
        self.jitter = j
        self.opacity = num(obj.get("opacity", 1), f"{path}.opacity", 0, 1)
        self.blur = num(obj.get("blur", 0), f"{path}.blur", 0)
        self.blend = choice(obj.get("blend", "normal"), native.BLENDS, f"{path}.blend")
        rot, skw = num(obj.get("rotate", 0), f"{path}.rotate"), num(obj.get("skew", 0), f"{path}.skew", -80, 80)
        self.matrix = matrix.mul(matrix.about(matrix.mul(matrix.rotate(rot), matrix.skew(-skw)), *pos),
                                 matrix.translate(self.box[0], self.box[1]))
        self._polys = None

    def polygons(self):
        if self._polys is None:
            polys, letters = self.type.outlines(self.lines, self.w)
            pts, bold = [p for p, _ in polys], [b for _, b in polys]
            if self.jitter:
                rot, off, seed = self.jitter
                rng = np.random.default_rng(seed)
                for a, b in zip(letters, letters[1:]):
                    if a == b:
                        continue
                    c = np.concatenate(pts[a:b])
                    c = (c.min(0) + c.max(0)) / 2
                    d = rng.uniform(-1, 1, 3)
                    m = matrix.about(matrix.rotate(rot * d[0]), *c)
                    for i in range(a, b):
                        pts[i] = matrix.apply(m, pts[i]) + d[1:] * off * self.type.size
            if self.warp:
                pts = apply_warp(pts, self.warp, self.w, self.h)
            self._polys = pts, bold
        return self._polys

    def draw(self, buf, m, warn=None):
        pts, bold = self.polygons()
        if not pts:
            return
        m = matrix.mul(m, self.matrix)
        k = matrix.factor(m)
        H, W = buf.shape[:2]
        q = [matrix.apply(m, p) for p in pts]
        a = np.concatenate(pts)
        lo, hi = a.min(0), a.max(0)
        local = (lo[0], lo[1], hi[0] - lo[0], hi[1] - lo[1])
        fat = 0.035 * self.type.size * k

        def mask(polys, width, blur=0.0):
            c = np.concatenate(polys)
            pad = width + 3 * blur + 2
            x0, y0 = np.floor(np.maximum(c.min(0) - pad, -3 * blur - 1)).astype(int)
            x1, y1 = np.ceil(np.minimum(c.max(0) + pad, [W + 3 * blur + 1, H + 3 * blur + 1])).astype(int)
            if x1 <= x0 or y1 <= y0:
                return None
            box = (int(x0), int(y0), int(x1 - x0), int(y1 - y0))
            o = native.fill(polys, box)
            grown = [(p, width + (fat if b else 0)) for p, b in zip(polys, bold * (len(polys) // len(bold))) if width or b]
            if grown:
                s = native.stroke([(p, np.full(len(p), 2 * r), True, 0, 0) for p, r in grown], box)
                o = np.maximum(o, s)
            if blur > 0:
                native.blur(o, blur)
            return o, box

        def put(res, fill, blend="normal", op=1.0):
            if res:
                pnt, lut = fill.paint(local, m)
                native.paint(buf, res[0], res[1], pnt, lut, self.opacity * op, blend)
        edge = sum(t for t, _ in self.outlines) * k
        if self.shadow:
            off, fill, blur, solid = self.shadow
            d = np.array(off) * k
            steps = np.linspace(1 / 200, 1, max(1, int(np.hypot(*d) / 1.2))) if solid else [1.0]
            put(mask([p + d * s for s in steps for p in q], edge, blur * k), fill)
        r = edge
        for t, fill in reversed(self.outlines):
            put(mask(q, r), fill)
            r -= t * k
        put(mask(q, 0, self.blur * k), self.fill, self.blend)
