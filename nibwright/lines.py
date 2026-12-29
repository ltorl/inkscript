"""Lines: geometry from JSON, pressure (variable thickness), dashes, wobble and line ends."""
from __future__ import annotations

import itertools
import math
import zlib

import numpy as np

from . import curves, matrix, native
from .errors import DrawError, check_keys, choice, is_num, num, nums

GEOMETRY = {"start", "end", "curve", "points", "polyline", "polygon", "path", "rect", "ellipse", "circle", "arc",
            "generate", "ring"}
GEO_EXTRA = {"closed", "tension", "radius", "rotate", "repeat", "center", "inner", "outer", "count", "angle", "jitter",
             "seed", "box", "length", "clear", "from", "to", "corners", "bumps", "open", "cast", "scatter"}
LINE_KEYS = GEOMETRY | GEO_EXTRA | {"id", "style", "thickness", "fill", "ends", "blur", "opacity", "blend", "join",
                                    "dash", "dash_offset", "wobble", "outline", "barrier", "hidden", "depth"}
JOINS = {"round": 0, "miter": 1, "bevel": 2}


# ------------------------------------------------------------------------------- geometry
class Geo:
    """Turns the geometry keys of an object into a list of :class:`curves.Sub`."""

    def __init__(self, ctx, path, offset=(0, 0, 0)):
        self.ctx, self.path, self.off = ctx, path, offset
        self.corners, self.first_corner, self.cast, self.spins = False, False, None, ()
        self.near = []

    def raw(self, v, path):
        n = nums(v, path, (2, 3))
        if len(n) == 3 and self.ctx.camera is None:
            raise DrawError(path, "3D points [x, y, z] need a camera on this layer or drawing "
                                  "(for the direction of a curve use {\"at\": [x, y], \"angle\": degrees})")
        for k in self.spins if len(n) == 3 else ():
            n = spin(n, k)
        n = [a + b for a, b in zip(n, self.off)]
        return self.cast(n, path) if self.cast and len(n) == 3 else n

    def pt(self, v, path):
        p = self.raw(v, path)
        if len(p) == 2:
            return tuple(p)
        self.near.append(self.ctx.camera.near(p))
        return tuple(self.ctx.camera.project(p, path))

    def poly(self, raw, closed):
        """A straight 3D polyline on the page, remembering how far away its corners are."""
        p, near = self.ctx.camera.project_poly(raw, closed, True)
        if p is None:
            return []
        s = curves.polyline(p, closed)
        s.near = near
        return [s]

    def knot(self, v, path):
        """A curve point: [x, y] or {"at": [x, y], "angle": deg, "corner": true}."""
        if isinstance(v, dict):
            check_keys(v, {"at", "angle", "corner"}, path)
            if "at" not in v:
                raise DrawError(path, "needs 'at': [x, y]")
            a = v.get("angle")
            return self.pt(v["at"], f"{path}.at"), None if a is None else num(a, f"{path}.angle"), bool(v.get("corner"))
        return self.pt(v, path), None, False

    def knots(self, vs, closed, tension):
        k = [self.knot(v, p) for v, p in vs]
        corners = [self.corners or q[2] or (self.first_corner and i == 0) for i, q in enumerate(k)]
        s = curves.spline([q[0] for q in k], [q[1] for q in k], corners, closed, tension)
        s.near = np.array(self.near) if self.near else None
        return s

    def ring(self, v, path):
        """A circle in 3D: [x, y, z, radius] lies flat; an object can stand it up or take part of it."""
        v = v if isinstance(v, dict) else dict(zip(("center", "radius"), (v[:3], v[3]))) if isinstance(v, list) and len(v) == 4 else None
        if v is None:
            raise DrawError(path, "expected [x, y, z, radius] or {\"center\": [x, y, z], \"radius\": r}")
        check_keys(v, {"center", "radius", "axis", "from", "to"}, path)
        if self.ctx.camera is None:
            raise DrawError(path, "a ring is 3D and needs a camera on this layer or drawing (use circle or ellipse in 2D)")
        c, r = nums(v.get("center"), f"{path}.center", 3), v.get("radius", 1)
        a, b = (r, r) if is_num(r) else nums(r, f"{path}.radius", 2, 0)
        i, j = {"y": (0, 2), "x": (2, 1), "z": (0, 1)}[choice(v.get("axis", "y"), ("x", "y", "z"), f"{path}.axis")]
        t0, t1 = num(v.get("from", 0), f"{path}.from"), num(v.get("to", 360), f"{path}.to")
        full = abs(t1 - t0) >= 359.99
        pts = []
        for t in np.radians(np.linspace(t0, t1, 97)[:-1] if full else np.linspace(t0, t1, max(9, int(abs(t1 - t0) / 4)))):
            p = list(c)
            p[i] += a * math.cos(t)
            p[j] += b * math.sin(t)
            pts.append(self.raw(p, path))
        return self.poly(pts, full)

    def straight(self, v, closed, path):
        if not isinstance(v, list) or len(v) < 2:
            raise DrawError(path, "expected a list of at least 2 points")
        raw = [self.raw(p, f"{path}[{i}]") for i, p in enumerate(v)]
        dims = {len(p) for p in raw}
        if dims == {3}:
            return self.poly(raw, closed)
        if dims == {2}:
            return [curves.polyline(raw, closed)]
        raise DrawError(path, "mix of 2D and 3D points; use one kind")


def parse_cast(v, path):
    """Moves 3D points along the light until they hit a floor or wall: light patches and shadows."""
    check_keys(v, {"light", "lamp", "on"}, path)
    if ("light" in v) == ("lamp" in v):
        raise DrawError(path, "needs either 'light': [dx, dy, dz], the direction the light travels, or 'lamp': [x, y, z], where it shines from")
    d = nums(v.get("light", v.get("lamp")), f"{path}.{'light' if 'light' in v else 'lamp'}", 3)
    on = v.get("on", {"y": 0})
    if not isinstance(on, dict) or len(on) != 1 or next(iter(on)) not in ("x", "y", "z"):
        raise DrawError(f"{path}.on", "expected the plane the light falls on: {\"y\": 0} for the floor, {\"x\": 3} or {\"z\": 8} for a wall")
    axis, level = next(iter(on.items()))
    i, level = "xyz".index(axis), num(level, f"{path}.on.{axis}")

    def move(p, where):
        ray = d if "light" in v else [a - b for a, b in zip(p, d)]
        if abs(ray[i]) < 1e-9 or (level - p[i]) / ray[i] < -1e-6:
            raise DrawError(where, f"light passing {[round(c, 2) for c in p]} never reaches {axis} = {level:g}; check the direction in {path}")
        t = (level - p[i]) / ray[i]
        return [a + b * t for a, b in zip(p, ray)]
    return move


def depth_factor(near, ref):
    """Line weight for points at 1/distance ``near`` when the written thickness is meant for distance ``ref``."""
    return np.clip(np.asarray(near, float) * ref, 0.2, 3)


def spin(p, k):
    """Turn a 3D point around a vertical axis; k = ("spin", x, z, degrees)."""
    _, x, z, a = k
    c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
    return [x + (p[0] - x) * c - (p[2] - z) * s, p[1], z + (p[0] - x) * s + (p[2] - z) * c]


def build(obj, ctx, path, offset=(0, 0, 0), spins=()):
    """Geometry of a line / shape / clip as sub-paths in local coordinates."""
    g = Geo(ctx, path, offset)
    g.spins = spins
    g.corners, g.first_corner = bool(obj.get("corners", False)), bool(obj.get("open"))
    if "cast" in obj:
        g.cast = parse_cast(obj["cast"], f"{path}.cast")
    kinds = [k for k in ("points", "polyline", "polygon", "path", "rect", "ellipse", "circle", "arc", "generate", "ring") if k in obj]
    if "start" in obj or "end" in obj or "curve" in obj:
        kinds.append("start")
    if len(kinds) != 1:
        raise DrawError(path, "needs a shape: start + end (+ curve), points, polyline, polygon, path, rect, ellipse, "
                              "circle, arc, ring or generate" if not kinds else f"has several shapes ({', '.join(kinds)}); use one")
    k = kinds[0]
    closed = bool(obj.get("closed", False))
    tension = num(obj.get("tension", 1), f"{path}.tension", 0.75, 20)
    ox, oy = offset[0], offset[1]
    if k == "start":
        for e in ("start", "end"):
            if e not in obj:
                raise DrawError(path, f"has no '{e}' point")
        mid = obj.get("curve", [])
        if isinstance(mid, dict) or (isinstance(mid, list) and mid and is_num(mid[0])):
            mid = [mid]  # a single curve point
        if not isinstance(mid, list):
            raise DrawError(f"{path}.curve", "expected a point or a list of points")
        if not mid and not closed and all(isinstance(obj[e], list) for e in ("start", "end")):
            subs = g.straight([obj["start"], obj["end"]], False, path)
        else:
            vs = [(obj["start"], f"{path}.start"), *((m, f"{path}.curve[{i}]") for i, m in enumerate(mid)),
                  (obj["end"], f"{path}.end")]
            subs = [g.knots(vs, closed, tension)]
    elif k == "points":
        v = obj["points"]
        if not isinstance(v, list) or len(v) < 2:
            raise DrawError(f"{path}.points", "expected a list of at least 2 points")
        subs = [g.knots([(p, f"{path}.points[{i}]") for i, p in enumerate(v)], closed, tension)]
    elif k in ("polyline", "polygon"):
        subs = g.straight(obj[k], closed or k == "polygon", f"{path}.{k}")
    elif k == "path":
        if not isinstance(obj["path"], str):
            raise DrawError(f"{path}.path", "expected SVG path data, e.g. \"M 0 0 C 10 0 20 10 20 20\"")
        subs = curves.svg_path(obj["path"], f"{path}.path")
        for s in subs:
            s.bez = s.bez + (ox, oy)
            s.closed = s.closed or closed
    elif k == "rect":
        x, y, w, h = nums(obj["rect"], f"{path}.rect", 4)
        subs = [curves.rect(x + ox, y + oy, w, h, num(obj.get("radius", 0), f"{path}.radius", 0))]
    elif k == "ellipse":
        v = nums(obj["ellipse"], f"{path}.ellipse", (4, 5))
        subs = [curves.ellipse(v[0] + ox, v[1] + oy, *v[2:])]
    elif k == "circle":
        v = nums(obj["circle"], f"{path}.circle", 3)
        subs = [curves.ellipse(v[0] + ox, v[1] + oy, v[2], v[2])]
    elif k == "arc":
        v = nums(obj["arc"], f"{path}.arc", (5, 6))
        ry = v[2] if len(v) == 5 else v[3]
        subs = [curves.arc(v[0] + ox, v[1] + oy, v[2], ry, v[-2], v[-1])]
    elif k == "ring":
        subs = g.ring(obj["ring"], f"{path}.ring")
    else:
        subs = generate(obj, ctx, path)
    if "rotate" in obj and k != "generate" and subs:
        a = np.concatenate([s.bez.reshape(-1, 2) for s in subs])
        c = (a.min(0) + a.max(0)) / 2
        m = matrix.about(matrix.rotate(num(obj["rotate"], f"{path}.rotate")), *c)
        for s in subs:
            s.bez = matrix.apply(m, s.bez)
    if "bumps" in obj and subs:
        b = obj["bumps"]
        b = {"size": b} if is_num(b) else b
        check_keys(b, {"size", "height", "type", "jitter", "seed", "lean"}, f"{path}.bumps")
        size = num(b.get("size", 20), f"{path}.bumps.size", 0.5)
        kind = choice(b.get("type", "round"), ("round", "spike"), f"{path}.bumps.type")
        subs = [curves.bumps(s, size, num(b.get("height", size * 0.35), f"{path}.bumps.height"), kind,
                             num(b.get("jitter", 0), f"{path}.bumps.jitter", 0, 1), int(num(b.get("seed", 1), f"{path}.bumps.seed", 0)),
                             num(b.get("lean", 0), f"{path}.bumps.lean", -3, 3)) for s in subs]
    return subs


def generate(obj, ctx, path):
    """Comic effect lines. ``focus``: lines converging on a centre. ``speed``: parallel streaks."""
    kind = choice(obj["generate"], ("focus", "speed"), f"{path}.generate")
    W, H = ctx.size
    rng = np.random.default_rng(int(num(obj.get("seed", 1), f"{path}.seed", 0)))
    n = int(num(obj.get("count", 90), f"{path}.count", 1, 5000))
    jit = num(obj.get("jitter", 0.5), f"{path}.jitter", 0, 1)
    out = []
    if kind == "focus":
        cx, cy = nums(obj.get("center", [W / 2, H / 2]), f"{path}.center", 2)
        r = obj.get("inner", min(W, H) * 0.3)
        rx, ry = (r, r) if is_num(r) else nums(r, f"{path}.inner", 2, 0)
        far = num(obj.get("outer", 1.05 * max(math.hypot(cx - x, cy - y) for x in (0, W) for y in (0, H))), f"{path}.outer", 0)
        for i in range(n):
            a = 2 * math.pi * (i + jit * (rng.random() - 0.5) * 1.6) / n
            k = 1 + jit * rng.random() * 0.6
            c, s = math.cos(a), math.sin(a)
            out.append(curves.polyline([(cx + far * c, cy + far * s), (cx + rx * k * c, cy + ry * k * s)]))
        return out
    x, y, w, h = nums(obj.get("box", [0, 0, W, H]), f"{path}.box", 4)
    a = math.radians(num(obj.get("angle", 0), f"{path}.angle"))
    c, s = math.cos(a), math.sin(a)
    along, across = abs(w * c) + abs(h * s), abs(w * s) + abs(h * c)
    ln = num(obj.get("length", along * 0.5), f"{path}.length", 0)
    clear = obj.get("clear")
    clear = nums(clear, f"{path}.clear", 4) if clear is not None else None
    for i in range(n):
        v = ((i + 0.5 + jit * (rng.random() - 0.5)) / n - 0.5) * across
        u = (rng.random() - 0.5) * along
        l = ln * (1 - jit * 0.7 * rng.random()) / 2
        p = [(x + w / 2 + (u + d) * c - v * s, y + h / 2 + (u + d) * s + v * c) for d in (-l, l)]
        if clear:  # keep an ellipse free of streaks (cx, cy, rx, ry)
            q = np.linspace(p[0], p[1], 24)
            if np.any(((q[:, 0] - clear[0]) / clear[2]) ** 2 + ((q[:, 1] - clear[1]) / clear[3]) ** 2 < 1):
                continue
        out.append(curves.polyline(p))
    return out


def repeats(obj, path):
    """Expand ``repeat`` or ``scatter`` into (offset, transform) pairs."""
    r = obj.get("repeat")
    if "scatter" in obj:
        if r is not None:
            raise DrawError(path, "use either repeat or scatter, not both")
        return scattered(obj["scatter"], f"{path}.scatter")
    if r is None:
        return [((0, 0, 0), None)]
    p = f"{path}.repeat"
    check_keys(r, {"count", "offset", "rotate", "scale", "about", "around", "from", "step"}, p)
    cnt = r.get("count", 2)
    if "around" in r:
        if not is_num(cnt) or {"rotate", "scale", "about"} & set(r):
            raise DrawError(p, "around takes a single count, and only from, step and offset with it")
        n = int(num(cnt, f"{p}.count", 1, 5000))
        x, z = nums(r["around"], f"{p}.around", 2)
        a0, st = num(r.get("from", 0), f"{p}.from"), num(r.get("step", 360 / n), f"{p}.step")
        o = nums(r.get("offset", [0, 0, 0]), f"{p}.offset", 3)
        return [(tuple(i * v for v in o), ("spin", x, z, a0 + i * st)) for i in range(n)]
    if "from" in r or "step" in r:
        raise DrawError(p, "from and step only work together with around: [x, z]")
    if is_num(cnt):
        cnt, off = [cnt], [r.get("offset", [0, 0])]
    else:
        off = r.get("offset")
        if not isinstance(cnt, list) or not cnt or not isinstance(off, list) or len(off) != len(cnt) or not all(isinstance(o, list) for o in off):
            raise DrawError(f"{p}.offset", "a [columns, rows] count needs one offset for each number: [[dx, dy], [dx, dy]]")
    cnt = [int(num(c, f"{p}.count", 1, 5000)) for c in cnt]
    off = [(nums(o, f"{p}.offset", (2, 3)) + [0.0])[:3] for o in off]
    rot, sc = num(r.get("rotate", 0), f"{p}.rotate"), num(r.get("scale", 1), f"{p}.scale", 1e-3)
    about = nums(r.get("about", [0, 0]), f"{p}.about", 2)
    out = []
    if math.prod(cnt) > 50000:
        raise DrawError(f"{p}.count", "makes more than 50000 copies")
    for rest in itertools.product(*(range(c) for c in cnt[:0:-1])):  # the first count runs fastest
        for i in range(cnt[0]):
            at = (i, *rest[::-1])
            o = tuple(sum(n * d[k] for n, d in zip(at, off)) for k in range(3))
            m = matrix.about(matrix.mul(matrix.rotate(rot * i), matrix.scale(sc ** i)), *about) if (rot or sc != 1) and i else None
            out.append((o, m))
    return out


def scattered(r, path):
    """Random copies inside a 2D box [x, y, w, h] or between two 3D corners. Draw the original around 0,0."""
    check_keys(r, {"count", "box", "scale", "rotate", "seed", "apart"}, path)
    box = r.get("box")
    if isinstance(box, list) and len(box) == 2:
        lo, hi = (np.array(nums(b, f"{path}.box[{i}]", 3)) for i, b in enumerate(box))
    else:
        x, y, w, h = nums(box, f"{path}.box", 4)
        lo, hi = np.array([x, y, 0.0]), np.array([x + w, y + h, 0.0])
    s0, s1 = (r["scale"],) * 2 if is_num(r.get("scale")) else nums(r.get("scale", [1, 1]), f"{path}.scale", 2, 1e-3)
    a0, a1 = nums(r.get("rotate", [0, 0]), f"{path}.rotate", 2)
    apart = num(r.get("apart", 0), f"{path}.apart", 0)
    rng = np.random.default_rng(int(num(r.get("seed", 1), f"{path}.seed", 0)))
    out, spots = [], []
    n = int(num(r.get("count", 20), f"{path}.count", 1, 5000))
    for _ in range(n * 20):
        if len(out) == n:
            break
        p = lo + (hi - lo) * rng.random(3)
        s, a = s0 + (s1 - s0) * rng.random() ** 1.5, a0 + (a1 - a0) * rng.random()
        if apart and any(np.linalg.norm(p - q) < apart for q in spots):
            continue
        spots.append(p)
        out.append((tuple(p.tolist()), (s, a) if s != 1 or a else None))
    return out


def _is_flat(obj):
    """True when the geometry is written in page coordinates, not in 3D."""
    v = next((obj[k] for k in ("points", "polyline", "polygon", "start") if k in obj), None)
    v = v[0] if isinstance(v, list) and v and not is_num(v[0]) else v
    v = v.get("at") if isinstance(v, dict) else v
    return "ring" not in obj and not (isinstance(v, list) and len(v) == 3)


def _pin(obj, ctx, path, off, m):
    """A flat drawing scattered through 3D space: put it on the page where its spot is, smaller further away."""
    lo, hi = obj["scatter"]["box"]
    k = ctx.camera.scale_at(off) / ctx.camera.scale_at([(a + b) / 2 for a, b in zip(lo, hi)])
    s, a = m or (1, 0)
    return matrix.mul(matrix.translate(*ctx.camera.project(off, path)), matrix.mul(matrix.rotate(a), matrix.scale(s * k)))


def copies(obj, ctx, path):
    """:func:`repeats`, with flat drawings scattered in 3D already pinned to the page."""
    out, box = repeats(obj, path), obj["scatter"].get("box") if "scatter" in obj else None
    if isinstance(box, list) and len(box) == 2:
        if ctx.camera is None:
            raise DrawError(f"{path}.scatter.box", "two 3D corners need a camera on this layer or drawing")
        if _is_flat(obj):
            return [((0, 0, 0), _pin(obj, ctx, path, off, m)) for off, m in out]
    return out


def build_all(obj, ctx, path):
    subs = []
    base, outer = ctx.copy
    for off, m in copies(obj, ctx, path):
        off = tuple(a + b for a, b in zip(off, base))
        part = build(obj, ctx, path, off, [k for k in (m, outer) if k and k[0] == "spin"])
        for k, o in ((m, off), (outer, base)):
            if k is None or k[0] == "spin":
                continue
            if len(k) == 2:  # scattered: (scale, angle) around the copy's own spot
                flat = o[:2] if ctx.camera is None or not o[2] else ctx.camera.project(o, path)
                k = matrix.about(matrix.mul(matrix.rotate(k[1]), matrix.scale(k[0])), *flat)
            for s in part:
                s.bez = matrix.apply(k, s.bez)
        subs += part
    return subs


def bounds(subs):
    """Tight bounding box (x, y, w, h) of sub-paths."""
    if not subs:
        return (0, 0, 0, 0)
    p = np.concatenate([curves.flatten(s, 0.5) for s in subs])
    a, b = p.min(0), p.max(0)
    return (float(a[0]), float(a[1]), float(b[0] - a[0]), float(b[1] - a[1]))


# ------------------------------------------------------------------------------- pressure
def parse_thickness(v, path):
    """A number, a pressure profile [1, 6, 2] or placed stops [[0, 1], [0.3, 8], [1, 0]]."""
    if is_num(v):
        return np.array([[0.0, num(v, path, 0)]])
    if isinstance(v, list) and len(v) >= 2:
        if all(is_num(x) for x in v):
            return np.stack([np.linspace(0, 1, len(v)), nums(v, path, len(v), 0)], 1)
        p = np.array([nums(x, f"{path}[{i}]", 2, 0) for i, x in enumerate(v)])
        if np.any(np.diff(p[:, 0]) <= 0) or p[-1, 0] > 1:
            raise DrawError(path, "stop positions must increase from 0 to 1")
        return p
    raise DrawError(path, f"expected a number, a list such as [1, 6, 2], or stops [[0, 1], [0.3, 8]], got {v!r}")


def pressure(stops, t):
    """Evaluate a pressure profile smoothly, without overshoot (monotone cubic)."""
    x, y = stops[:, 0], stops[:, 1]
    if len(x) == 1:
        return np.full(len(t), y[0])
    if len(x) == 2:
        return np.interp(t, x, y)
    h, d = np.diff(x), np.diff(y) / np.diff(x)
    m = np.zeros(len(x))
    for i in range(1, len(x) - 1):
        if d[i - 1] * d[i] > 0:
            a, b = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]
            m[i] = (a + b) / (a / d[i - 1] + b / d[i])
    m[0], m[-1] = 1.5 * d[0] - m[1] / 2, 1.5 * d[-1] - m[-2] / 2
    t = np.clip(t, x[0], x[-1])
    i = np.clip(np.searchsorted(x, t, "right") - 1, 0, len(h) - 1)
    u = (t - x[i]) / h[i]
    return np.maximum(0, (1 + 2 * u) * (1 - u) ** 2 * y[i] + u * (1 - u) ** 2 * h[i] * m[i]
                      + u * u * (3 - 2 * u) * y[i + 1] + u * u * (u - 1) * h[i] * m[i + 1])


# ------------------------------------------------------------------------------- ends
# Lengths and widths are multiples of the line's thickness, or "40px", or "30%" of the line's length.
END_DEFAULTS = {
    "round": {}, "block": {}, "flat": {},
    "taper": {"length": "35%", "width": 0.0, "curve": 0.8},
    "point": {"length": 1.5, "width": 1.0},
    "arrow": {"length": 4.0, "width": 3.6, "notch": 0.25},
    "chisel": {"angle": 35.0, "length": 0.5},
    "flare": {"length": 1.5, "width": 2.2},
    "dot": {"width": 2.4},
    "ring": {"width": 3.2, "inner": 0.6},
    "diamond": {"length": 3.0, "width": 2.4},
    "bar": {"length": 0.8, "width": 3.4},
    "fork": {"length": 2.5, "count": 2, "spread": 1.6},
    "brush": {"length": 4.0, "count": 9, "spread": 1.05, "seed": 1},
    "shape": {"points": None, "scale": 1.0},
}
END_KEYS = {"type", "offset", "rotate", "fill", "length", "width", "curve", "notch", "angle", "inner", "count", "spread",
            "seed", "points", "scale"}


def _check_len(v, path):
    if is_num(v):
        return num(v, path, 0)
    if isinstance(v, str):
        for u in ("px", "%"):
            if v.endswith(u):
                try:
                    float(v[:-len(u)])
                    return v
                except ValueError:
                    break
    raise DrawError(path, f"expected a multiple of the thickness (3), pixels (\"40px\") or a share of the line (\"30%\"), got {v!r}")


def parse_end(v, ctx, path):
    from .color import Fill
    v = {"type": v} if isinstance(v, str) else v
    if not isinstance(v, dict) or "type" not in v:
        raise DrawError(path, "expected an end type: " + ", ".join(END_DEFAULTS))
    t = choice(v["type"], END_DEFAULTS, f"{path}.type")
    check_keys(v, {"type", "offset", "rotate", "fill"} | set(END_DEFAULTS[t]), path)
    e = {"offset": 0.0, "rotate": 0.0, **END_DEFAULTS[t], **v}
    for k in ("length", "width", "offset"):
        if k in e and not (k == "offset" and is_num(e[k])):
            e[k] = _check_len(e[k], f"{path}.{k}")
    for k in ("curve", "notch", "angle", "inner", "spread", "scale", "rotate", "seed"):
        if k in e:
            e[k] = num(e[k], f"{path}.{k}")
    if "count" in e:
        e["count"] = int(num(e["count"], f"{path}.count", 1, 200))
    if t == "shape":
        if not isinstance(e["points"], list) or len(e["points"]) < 3:
            raise DrawError(f"{path}.points", "needs at least 3 [x, y] points; x points out of the line, 1 = its thickness")
        e["points"] = np.array([nums(p, f"{path}.points[{i}]", 2) for i, p in enumerate(e["points"])])
    e["fill"] = Fill(v["fill"], ctx.palette, f"{path}.fill") if "fill" in v else None
    return e


def parse_ends(v, ctx, path):
    if isinstance(v, dict) and "type" not in v and ("start" in v or "end" in v):
        check_keys(v, {"start", "end"}, path)
        return [parse_end(v.get("start", "round"), ctx, f"{path}.start"), parse_end(v.get("end", "round"), ctx, f"{path}.end")]
    e = parse_end(v, ctx, path)
    return [e, e]


def _size(v, thick, total, scale):
    if isinstance(v, str):
        return float(v[:-1]) / 100 * total if v.endswith("%") else float(v[:-2]) * scale
    return v * thick


def _end_polys(e, L, W, T):
    """Convex pieces of a decorated end in its own frame: x outward, y across, in pixels."""
    t = e["type"]
    h = T / 2
    if t == "point":
        return [[(0, -W / 2), (L, 0), (0, W / 2)]]
    if t == "arrow":
        n = L * min(e["notch"], 0.95)
        return [[(0, 0), (-L, -W / 2), (-L + n, 0)], [(0, 0), (-L + n, 0), (-L, W / 2)]]
    if t == "chisel":
        k = math.tan(math.radians(max(-80, min(80, e["angle"])))) * h
        return [[(0, -h), (max(0, L + k), -h), (max(0, L - k), h), (0, h)]]
    if t == "flare":
        return [[(0, -h), (L, -W / 2), (L, W / 2), (0, h)]]
    if t == "diamond":
        return [[(-L / 2, 0), (0, -W / 2), (L / 2, 0), (0, W / 2)]]
    if t == "bar":
        return [[(-L / 2, -W / 2), (L / 2, -W / 2), (L / 2, W / 2), (-L / 2, W / 2)]]
    if t == "dot":
        a = np.linspace(0, 2 * math.pi, 49)[:-1]
        return [np.stack([np.cos(a), np.sin(a)], 1) * W / 2]
    if t == "ring":
        a = np.linspace(0, 2 * math.pi, 65)
        o, i = np.stack([np.cos(a), np.sin(a)], 1) * W / 2, np.stack([np.cos(a), np.sin(a)], 1) * W / 2 * min(max(e["inner"], 0), 0.98)
        return [[o[k], o[k + 1], i[k + 1], i[k]] for k in range(64)]
    if t in ("fork", "brush"):
        n = e["count"]
        rng = np.random.default_rng(int(e.get("seed", 1)))
        out = []
        for k in range(n):
            y0, y1 = -h + T * k / n, -h + T * (k + 1) / n
            mid = ((k + 0.5) / n - 0.5) * T * e["spread"]
            l = L * (0.25 + 0.75 * rng.random()) if t == "brush" else L
            out.append([(-0.01 * T, y0), (l, mid), (-0.01 * T, y1)])
        return out
    return []


# ------------------------------------------------------------------------------- the line itself
class Line:
    def __init__(self, obj, ctx, path, index=0):
        from .color import Fill
        self.path = path
        check_keys(obj, LINE_KEYS, path)
        self.id = obj.get("id")
        self.subs = build_all(obj, ctx, path)
        skip = obj.get("open", 0)
        if skip:  # leave the last spans of a closed outline undrawn, e.g. where a limb joins the body
            skip = int(num(1 if skip is True else skip, f"{path}.open", 1))
            kept = [s for s in self.subs if len(s.bez) > skip]
            self.subs = [curves.Sub(s.bez[:-skip], False) for s in kept]
            for new, s in zip(self.subs, kept):
                new.near = None if s.near is None else s.near[:len(new.bez) + 1]
        self.depth = num(obj["depth"], f"{path}.depth", 1e-6) if obj.get("depth") else None
        self.stops = parse_thickness(obj.get("thickness", 3), f"{path}.thickness")
        self.max_width = float(self.stops[:, 1].max())
        self.blur = num(obj.get("blur", 0), f"{path}.blur", 0)
        self.invisible = self.max_width == 0
        if self.invisible and "fill" in obj:
            raise DrawError(f"{path}.fill", "a line with thickness 0 cannot have a fill. Remove the fill (the line still "
                                            "divides colour sections, and blur turns it into a fade) or give it a thickness")
        self.fill = Fill(obj.get("fill", "#000"), ctx.palette, f"{path}.fill")
        self.opacity = num(obj.get("opacity", 1), f"{path}.opacity", 0, 1)
        self.blend = choice(obj.get("blend", "normal"), native.BLENDS, f"{path}.blend")
        self.join = JOINS[choice(obj.get("join", "miter" if {"rect", "polygon"} & set(obj) else "round"), JOINS, f"{path}.join")]
        self.ends = parse_ends(obj.get("ends", "round"), ctx, f"{path}.ends")
        d = obj.get("dash")
        self.dash = None
        if d is not None:
            d = [d, d] if is_num(d) else d
            if not isinstance(d, list) or not d or any(not is_num(x) or x < 0 for x in d) or sum(d) <= 0:
                raise DrawError(f"{path}.dash", "expected [on, off, ...] lengths")
            self.dash = [float(x) for x in (d if len(d) % 2 == 0 else d + d)]
        self.dash_offset = num(obj.get("dash_offset", 0), f"{path}.dash_offset")
        w = obj.get("wobble", 0)
        w = {"amount": w} if is_num(w) else w
        check_keys(w, {"amount", "scale", "seed"}, f"{path}.wobble")
        self.wobble = (num(w.get("amount", 1), f"{path}.wobble.amount", 0), num(w.get("scale", 60), f"{path}.wobble.scale", 1),
                       int(num(w.get("seed", zlib.crc32(str(self.id or index).encode()) % 9999), f"{path}.wobble.seed", 0)))
        o = obj.get("outline")
        self.outline = None
        if o is not None:
            check_keys(o, {"thickness", "fill"}, f"{path}.outline")
            self.outline = (num(o.get("thickness", 3), f"{path}.outline.thickness", 0),
                            Fill(o.get("fill", "#000"), ctx.palette, f"{path}.outline.fill"))
        # Effect lines and dashes are decoration; they do not cut the picture into sections by default.
        self.barrier = bool(obj.get("barrier", "generate" not in obj))
        self._cache = None

    # -- geometry in pixels
    def polylines(self, m):
        """[(points, closed)] in pixels, wobble applied."""
        if self._cache and self._cache[0] == m:
            return self._cache[1]
        out = []
        k = matrix.factor(m)
        amt, sc, seed = self.wobble
        for i, s in enumerate(self.subs):
            p = curves.flatten(curves.Sub(matrix.apply(m, s.bez), s.closed))
            if amt > 0 and len(p) > 1:
                p = curves.resample(p, max(1.0, sc * k / 8))
                L = curves.lengths(p)
                if L[-1] > 0:
                    rng = np.random.default_rng(seed + i)
                    n = int(L[-1] / (sc * k)) + 4
                    v = rng.uniform(-1, 1, n)
                    if s.closed:
                        v[-3:] = v[:3]
                        u = L / L[-1] * (n - 3)
                    else:
                        u = L / (sc * k)
                    j = np.minimum(u.astype(int), n - 4)
                    f = u - j
                    # uniform cubic B-spline of random values: smooth, like a hand
                    b = (((1 - f) ** 3) * v[j] + (3 * f ** 3 - 6 * f * f + 4) * v[j + 1]
                         + (-3 * f ** 3 + 3 * f * f + 3 * f + 1) * v[j + 2] + f ** 3 * v[j + 3]) / 6 * 2
                    if not s.closed:  # keep the end points exactly where they were asked for
                        b = b * np.clip(np.minimum(L, L[-1] - L) / (sc * k * 0.7), 0, 1)
                    t = np.gradient(p, axis=0)
                    t /= np.maximum(np.hypot(*t.T), 1e-9)[:, None]
                    p = p + np.stack([-t[:, 1], t[:, 0]], 1) * (b * amt * k)[:, None]
            out.append((p, s.closed))
        self._cache = (m, out)
        return out

    def _weight(self, i):
        """(positions 0-1, factors): how much thinner or thicker a 3D line is along its length because of its distance."""
        s = self.subs[i]
        if self.depth is None or s.near is None:
            return None
        f = depth_factor(s.near, self.depth)
        at = np.r_[0, np.cumsum(np.hypot(*(s.bez[:, 3] - s.bez[:, 0]).T))]
        f = np.r_[f, f[:1]] if s.closed else f
        if len(f) != len(at) or at[-1] <= 0:
            return np.array([0.0, 1.0]), np.full(2, f.mean())
        return at / at[-1], f

    def _pieces(self, m, grow=0.0):
        """Polylines with widths and caps, plus end decorations: (lines, extra polygons, [(fill, polygons)], shapes)."""
        k = matrix.factor(m)
        lines, extra, own, shapes = [], [], [], []
        tapered = any(e["type"] == "taper" for e in self.ends)
        for i, (p, closed) in enumerate(self.polylines(m)):
            weight = self._weight(i)
            if closed and len(p) > 1 and np.hypot(*(p[0] - p[-1])) > 1e-6:
                p = np.concatenate([p, p[:1]])
            L = curves.lengths(p)
            total = L[-1]
            if total <= 0:
                lines.append((p[:1], np.array([self.max_width * k + 2 * grow]), False, 1, 1))
                continue
            if len(self.stops) > 1 or tapered or weight is not None:
                p = curves.resample(p, max(1.5, total / 160))
                L = curves.lengths(p)
            w = pressure(self.stops, L / total) * k
            if weight is not None:
                w = w * np.interp(L / total, *weight)
            caps = [1, 1]
            trim = [0.0, total]
            if not closed:
                for side in (0, 1):
                    e = self.ends[side]
                    t = e["type"]
                    caps[side] = {"round": 1, "block": 2, "taper": 1}.get(t, 0)
                    wend = w[0] if side == 0 else w[-1]
                    T = wend if wend > 0.25 * w.max() else w.max()
                    ln = _size(e["length"], T, total, k) if "length" in e else 0.0
                    wd = _size(e["width"], T, total, k) if "width" in e else T
                    off = _size(e["offset"], T, total, k)
                    if t == "taper":
                        u = np.clip((L if side == 0 else total - L) / max(ln, 1e-6), 0, 1)
                        r = min(wd / T, 1) if T > 0 else 0
                        w = w * (r + (1 - r) * u ** max(e["curve"], 0.05))
                    inset = {"arrow": ln * (1 - min(e.get("notch", 0), 0.95)) * 0.98, "ring": wd / 2 * 0.98}.get(t, 0.0) - off
                    trim[side] = min(max(inset, 0), total) if side == 0 else max(total - max(inset, 0), 0)
                    # direction of the end, measured over a short run so tiny kinks do not twist it
                    run = min(total, max(inset, T * 0.75, 1.0))
                    q = [np.interp(run if side == 0 else total - run, L, p[:, c]) for c in (0, 1)]
                    tip = p[0] if side == 0 else p[-1]
                    d = tip - q
                    d = d / max(np.hypot(*d), 1e-9)
                    a = math.radians(e["rotate"])
                    d = np.array([d[0] * math.cos(a) - d[1] * math.sin(a), d[0] * math.sin(a) + d[1] * math.cos(a)])
                    frame = np.array([[d[0], d[1]], [-d[1], d[0]]])
                    base = tip + d * off
                    if off > 0 and t in ("round", "block", "flat"):
                        extra.append(np.array([[0, -T / 2], [off, -T / 2], [off, T / 2], [0, T / 2]]) @ frame + tip)
                    if t == "shape":
                        poly = e["points"] * T * e["scale"] @ frame + base
                        (own.append((e["fill"], [poly])) if e["fill"] else shapes.append(poly))
                        continue
                    polys = [np.asarray(q, float) @ frame + base for q in _end_polys(e, ln, wd, T)]
                    if grow and polys and t not in ("brush",):  # approximate growth for outlines
                        c = np.concatenate(polys).mean(0)
                        r = np.abs(np.concatenate(polys) - c).max() or 1
                        polys = [c + (q - c) * (1 + 1.6 * grow / r) for q in polys]
                    if e["fill"] and polys:
                        own.append((e["fill"], polys))
                    else:
                        extra += polys
            w = w + 2 * grow
            if trim[0] > 0 or trim[1] < total:
                if trim[1] <= trim[0]:
                    continue
                q = curves.slice_polyline(p, L, *trim)
                s = trim[0] + curves.lengths(q)
                w, p, L = np.interp(s, L, w), q, s
            if self.dash:
                per = [x * k for x in self.dash]
                pos, i = trim[0] - (self.dash_offset * k) % sum(per), 0
                while pos < trim[1]:
                    a, b = max(pos, trim[0]), min(pos + per[i % len(per)], trim[1])
                    if i % 2 == 0 and b >= a and b > trim[0]:
                        q = curves.slice_polyline(p, L, a, b)
                        lines.append((q, np.interp(np.clip(a + curves.lengths(q), L[0], L[-1]), L, w), False,
                                      caps[0] if caps[0] == caps[1] else 1, caps[1] if caps[0] == caps[1] else 1))
                    pos += max(per[i % len(per)], 1e-3)
                    i += 1
            else:
                lines.append((p, w, closed, *caps))
        return lines, extra, own, shapes

    def masks(self, m, canvas, grow=0.0):
        """[(fill or None, mask, box)] ready to paint. None means the line's own fill."""
        lines, extra, own, shapes = self._pieces(m, grow)
        k = matrix.factor(m)
        out = []
        blur = self.blur * k
        reach = 6.0 if self.join == 1 else 1.0

        def box_of(pts, pad):
            if not pts:
                return None
            a = np.concatenate(pts)
            lo, hi = np.floor(a.min(0) - pad).astype(int), np.ceil(a.max(0) + pad).astype(int)
            b = 3 * blur + 1
            lo = np.maximum(lo, [-int(b), -int(b)])
            hi = np.minimum(hi, [canvas[0] + int(b), canvas[1] + int(b)])
            return None if (hi <= lo).any() else (int(lo[0]), int(lo[1]), int(hi[0] - lo[0]), int(hi[1] - lo[1]))
        wmax = max([float(l[1].max()) for l in lines] + [0])
        box = box_of([l[0] for l in lines] + [np.asarray(e) for e in extra] + shapes, wmax * 0.75 * reach + 2 + 3 * blur)
        if box:
            mask = native.stroke(lines, box, self.join, 6.0, extra)
            if shapes:
                mask = np.minimum(1, mask + native.fill(shapes, box))
            if blur > 0:
                native.blur(mask, blur)
            out.append((None, mask, box))
        for f, polys in own:
            box = box_of(polys, 2 + 3 * blur)
            if box:
                mask = native.fill(polys, box) if len(polys) == 1 else native.stroke([], box, extra=polys)
                out.append((f, native.blur(mask, blur) if blur > 0 else mask, box))
        return out

    def bbox(self):
        x, y, w, h = bounds(self.subs)
        r = self.max_width / 2
        return (x - r, y - r, w + 2 * r, h + 2 * r)
