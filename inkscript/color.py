"""Colours, palettes and fills (solid, linear, radial, halftone, hatch, crosshatch, noise)."""
from __future__ import annotations

import colorsys
import math
import re

import numpy as np
from PIL import ImageColor

from . import matrix
from .errors import DrawError, check_keys, choice, is_num, num, nums, suggest
from .native import Paint

FILL_TYPES = {"linear": 1, "radial": 2, "halftone": 3, "hatch": 4, "crosshatch": 5, "noise": 6}
FILL_KEYS = {
    "linear": {"type", "angle", "colors", "from", "to", "spread"},
    "radial": {"type", "colors", "center", "radius", "angle", "spread"},
    "halftone": {"type", "color", "background", "size", "angle", "density", "direction", "center", "radius"},
    "hatch": {"type", "color", "background", "size", "angle", "density", "direction", "center", "radius"},
    "crosshatch": {"type", "color", "background", "size", "angle", "density", "direction", "center", "radius"},
    "noise": {"type", "color", "background", "size", "density", "direction", "center", "radius", "contrast", "seed"},
}
_FUNC = re.compile(r"(rgba?|hsla?)\(([^)]*)\)$")


def parse_color(v, palette=None, path="", _seen=()):
    """Colour string -> (r, g, b, a) floats 0-1. ``name@0.5`` sets the opacity of any colour."""
    if not isinstance(v, str):
        raise DrawError(path, f"expected a colour string such as '#d63a2f' or a palette name, got {v!r}")
    s = v.strip()
    if "@" in s:
        s, a = s.rsplit("@", 1)
        try:
            a = float(a)
        except ValueError:
            raise DrawError(path, f"bad opacity in colour {v!r}; write e.g. 'ink@0.5'") from None
        r = parse_color(s, palette, path, _seen)
        return (*r[:3], r[3] * min(max(a, 0), 1))
    if palette and s in palette:
        if s in _seen:
            raise DrawError(f"palette.{s}", "refers to itself")
        return parse_color(palette[s], palette, f"palette.{s}", (*_seen, s))
    low = s.lower()
    if low in ("none", "transparent"):
        return (0.0, 0.0, 0.0, 0.0)
    if re.fullmatch(r"#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})", low):
        h = low[1:]
        if len(h) <= 4:
            h = "".join(c * 2 for c in h)
        c = [int(h[i:i + 2], 16) / 255 for i in range(0, len(h), 2)]
        return tuple(c) if len(c) == 4 else (*c, 1.0)
    m = _FUNC.match(low)
    if m:
        try:
            a = [x for x in re.split(r"[\s,/]+", m.group(2).strip()) if x]
            f = [float(x.rstrip("%deg")) / (100 if x.endswith("%") else 1) for x in a]
            al = f[3] if len(f) > 3 else 1.0
            if m.group(1).startswith("rgb"):
                return (*(min(max(x if y.endswith("%") else x / 255, 0), 1) for x, y in zip(f[:3], a)), al)
            return (*colorsys.hls_to_rgb(f[0] / 360 % 1, f[2], f[1]), al)
        except (ValueError, IndexError):
            pass
    elif low in ImageColor.colormap:
        return parse_color(ImageColor.colormap[low])
    names = list(palette or {}) + list(ImageColor.colormap)
    raise DrawError(path, f"unknown colour {v!r}{suggest(s, names)}")


def _coord(v, lo, size, path):
    if isinstance(v, str) and v.endswith("%"):
        try:
            return lo + size * float(v[:-1]) / 100
        except ValueError:
            pass
    return num(v, path)


class Fill:
    """A parsed fill. :meth:`paint` binds it to a shape's bounding box and transform."""

    def __init__(self, spec, palette=None, path="fill"):
        self.path, self.kind, self.lut = path, "solid", None
        if not isinstance(spec, dict):
            self.color = parse_color(spec, palette, path)
            return
        t = spec.get("type")
        if t is None:
            raise DrawError(path, "a fill object needs a type: " + ", ".join(FILL_TYPES))
        choice(t, FILL_TYPES, f"{path}.type")
        check_keys(spec, FILL_KEYS[t], path)
        self.kind, self.spec, self.color = t, spec, None
        if t in ("linear", "radial"):
            self.lut = self._ramp(spec.get("colors"), palette, f"{path}.colors")
            choice(spec.get("spread", "pad"), ("pad", "repeat", "mirror"), f"{path}.spread")
        else:
            self.color = parse_color(spec.get("color", "#000"), palette, f"{path}.color")
            self.ground = parse_color(spec.get("background", "none"), palette, f"{path}.background")
            d = spec.get("density", 0.5 if t == "noise" else 0.3)
            d = [d, d] if is_num(d) else d
            self.density = nums(d, f"{path}.density", 2, 0)
            self.size = num(spec.get("size", 80 if t == "noise" else 8), f"{path}.size", 0.5)
        self.paint((0, 0, 100, 100), matrix.IDENTITY)  # surface errors at load time

    @staticmethod
    def _ramp(stops, palette, path):
        if not isinstance(stops, list) or len(stops) < 2:
            raise DrawError(path, "needs a list of at least 2 colours, e.g. [\"#fff\", \"#000\"] or [[\"#fff\", 0], [\"#000\", 0.6]]")
        cs, at = [], []
        for i, s in enumerate(stops):
            c, o = s if isinstance(s, (list, tuple)) and len(s) == 2 else (s, None)
            cs.append(parse_color(c, palette, f"{path}[{i}]"))
            at.append(None if o is None else num(o, f"{path}[{i}][1]", 0, 1))
        at[0] = 0.0 if at[0] is None else at[0]
        at[-1] = 1.0 if at[-1] is None else at[-1]
        i = 0
        while i < len(at):  # spread the unplaced stops evenly between their neighbours
            if at[i] is None:
                j = next(k for k in range(i, len(at)) if at[k] is not None)
                a, b, n = at[i - 1], at[j], j - i + 1
                for k in range(i, j):
                    at[k] = a + (b - a) * (k - i + 1) / n
                i = j
            i += 1
        if any(b < a for a, b in zip(at, at[1:])):
            raise DrawError(path, "colour positions must increase from 0 to 1")
        c = np.array(cs)
        # A fully transparent stop takes its neighbour's hue, so fades never pass through grey.
        for i in range(len(c)):
            if c[i, 3] == 0:
                near = [k for k in (i - 1, i + 1) if 0 <= k < len(c) and c[k, 3] > 0]
                if near:
                    c[i, :3] = c[near[0], :3]
        c[:, :3] *= c[:, 3:]
        t = np.linspace(0, 1, 1025)
        x = np.array(at)
        x = x + np.arange(len(x)) * 1e-9
        return np.stack([np.interp(t, x, c[:, k]) for k in range(4)], 1).astype(np.float32)

    @property
    def visible(self):
        return self.kind != "solid" or self.color[3] > 0

    def _linear(self, p, box, angle, a=None, b=None):
        x, y, w, h = box
        if a is None:
            c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
            r = (abs(w * c) + abs(h * s)) / 2
            cx, cy = x + w / 2, y + h / 2
            a, b = (cx - c * r, cy - s * r), (cx + c * r, cy + s * r)
        dx, dy = b[0] - a[0], b[1] - a[1]
        l2 = max(dx * dx + dy * dy, 1e-12)
        p.g[:4] = [a[0], a[1], dx / l2, dy / l2]

    def _radial(self, p, box, s, path):
        x, y, w, h = box
        c = s.get("center", ["50%", "50%"])
        if not isinstance(c, (list, tuple)) or len(c) != 2:
            raise DrawError(f"{path}.center", "expected [x, y]")
        cx, cy = _coord(c[0], x, w, f"{path}.center"), _coord(c[1], y, h, f"{path}.center")
        r = s.get("radius")
        if r is None:  # reach the farthest side of the shape, so a circle's fade ends exactly at its rim
            r = [max(cx - x, x + w - cx), max(cy - y, y + h - cy)]
        r = [r, r] if is_num(r) else r
        rx, ry = (max(v, 1e-6) for v in nums(r, f"{path}.radius", 2, 0))
        a = math.radians(num(s.get("angle", 0), f"{path}.angle")) if self.kind == "radial" else 0
        p.g[:6] = [cx, cy, math.cos(a) / rx, math.sin(a) / rx, -math.sin(a) / ry, math.cos(a) / ry]

    def paint(self, box, m):
        """(native paint, gradient table) for a shape with local bounding box ``box`` drawn through ``m``."""
        p = Paint()
        if self.kind == "solid":
            p.color[:] = self.color
            return p, None
        s, path = self.spec, self.path
        p.type = FILL_TYPES[self.kind]
        p.inv[:] = matrix.invert(m)
        p.px = matrix.factor(m)
        if self.kind == "linear":
            if ("from" in s) != ("to" in s):
                raise DrawError(path, "give both 'from' and 'to', or neither")
            if "from" in s:
                self._linear(p, box, 0, nums(s["from"], f"{path}.from", 2), nums(s["to"], f"{path}.to", 2))
            else:
                self._linear(p, box, num(s.get("angle", 90), f"{path}.angle"))
        elif self.kind == "radial":
            self._radial(p, box, s, path)
        else:
            p.color[:], p.color2[:] = self.color, self.ground
            p.size, p.angle = self.size, math.radians(num(s.get("angle", 45), f"{path}.angle"))
            p.d0, p.d1 = self.density
            p.contrast = num(s.get("contrast", 2), f"{path}.contrast", 0)
            p.seed = int(num(s.get("seed", 1), f"{path}.seed"))
            if "center" in s or "radius" in s:
                p.shade = 2
                self._radial(p, box, s, path)
            elif self.density[0] != self.density[1]:
                p.shade = 1
                self._linear(p, box, num(s.get("direction", 90), f"{path}.direction"))
        p.spread = {"pad": 0, "repeat": 1, "mirror": 2}[s.get("spread", "pad")]
        return p, self.lut
