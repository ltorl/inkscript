"""3D boxes, prisms, cylinders and planes drawn in perspective: hidden faces removed, far things first."""
from __future__ import annotations

import math

import numpy as np

from .errors import DrawError, check_keys, is_num, num, nums

KEYS = {"id", "style", "box", "prism", "plane", "base", "height", "rotate", "fill", "fills", "shade", "light", "line", "windows",
        "inside", "order", "repeat", "hidden", "opacity", "cylinder", "top", "shadow"}
FACES = ("front", "back", "left", "right", "top", "bottom")
WIN_KEYS = {"faces", "grid", "size", "margin", "fill", "lit", "lit_fill", "seed", "line"}


class Face:
    __slots__ = ("points", "fill", "dark", "line", "opacity", "blur", "weight")

    def __init__(self, points, fill, dark, line, opacity, blur=0.0, weight=1.0):
        self.blur, self.weight = blur, weight
        self.points, self.fill, self.dark, self.line, self.opacity = points, fill, dark, line, opacity


def _line(v, base, ctx, path):
    from .color import Fill
    if v is False or v == 0:
        return None
    v = {} if v is None or v is True else v
    v = {"thickness": v} if is_num(v) else v
    check_keys(v, {"thickness", "fill", "depth"}, path)
    v = {**base, **v}
    return num(v.get("thickness", 3), f"{path}.thickness", 0), Fill(v.get("fill", "#000"), ctx.palette, f"{path}.fill"), v.get("depth")


def hull(p):
    """Convex hull of 2D points, in order."""
    p = sorted(map(tuple, np.round(np.asarray(p, float), 9).tolist()))
    out = []
    for run in (p, p[::-1]):
        h = []
        for q in run:
            while len(h) > 1 and (h[-1][0] - h[-2][0]) * (q[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (q[0] - h[-2][0]) <= 1e-12:
                h.pop()
            h.append(q)
        out += h[:-1]
    return np.array(out)


def _cylinder(obj, path):
    """Bottom and top rim of an upright cylinder, cone or lampshade."""
    x, y, z, r, h = nums(obj["cylinder"], f"{path}.cylinder", 5)
    top = num(obj.get("top", r), f"{path}.top", 0)
    t = np.radians(np.arange(0, 360, 5))
    rim = lambda rad, lv: np.stack([x + rad * np.cos(t), np.full(len(t), lv), z + rad * np.sin(t)], 1)  # noqa: E731
    return rim(r, y), rim(top, y + h)


def _shadow(obj, corners, L, ctx, path):
    """The shadow of a solid on the floor: its corners pushed along the light."""
    from .color import Fill
    v = obj["shadow"]
    v = {"fill": v} if not isinstance(v, dict) or "type" in v else v
    check_keys(v, {"fill", "blur", "on"}, f"{path}.shadow")
    if L[1] <= 0.02:
        raise DrawError(f"{path}.light", "must come from above (a positive second number) to cast a shadow")
    level = num(v.get("on", 0), f"{path}.shadow.on")
    c = corners[corners[:, 1] >= level - 1e-6]
    if len(c) < 3:
        return None
    flat = c - L * ((c[:, 1] - level) / L[1])[:, None]
    ring = hull(flat[:, [0, 2]])
    p = ctx.camera.project_poly(np.stack([ring[:, 0], np.full(len(ring), level), ring[:, 1]], 1), True)
    return None if p is None or len(p) < 3 else Face(p, Fill(v.get("fill", "#101030@0.35"), ctx.palette, f"{path}.shadow.fill"), 0, None, 1,
                                                     num(v.get("blur", 0), f"{path}.shadow.blur", 0))


def build(obj, ctx, path):
    """[(sort key, [Face])] for one solid and its repeats."""
    from .color import Fill
    from .lines import depth_factor, repeats, spin
    check_keys(obj, KEYS, path)
    if ctx.camera is None:
        raise DrawError(path, "solids are 3D and need a camera on this layer or drawing")
    cam = ctx.camera
    kinds = [k for k in ("box", "prism", "plane", "cylinder") if k in obj]
    if len(kinds) != 1:
        raise DrawError(path, "needs exactly one of box, prism, cylinder or plane")
    names, quads = [], []
    if kinds[0] == "box":
        x, y, z, w, h, d = nums(obj["box"], f"{path}.box", 6)
        P = lambda i, j, k: (x + i * w, y + j * h, z + k * d)  # noqa: E731
        quads = [[P(0, 1, 0), P(1, 1, 0), P(1, 0, 0), P(0, 0, 0)], [P(1, 1, 1), P(0, 1, 1), P(0, 0, 1), P(1, 0, 1)],
                 [P(0, 1, 1), P(0, 1, 0), P(0, 0, 0), P(0, 0, 1)], [P(1, 1, 0), P(1, 1, 1), P(1, 0, 1), P(1, 0, 0)],
                 [P(0, 1, 1), P(1, 1, 1), P(1, 1, 0), P(0, 1, 0)], [P(0, 0, 0), P(1, 0, 0), P(1, 0, 1), P(0, 0, 1)]]
        names = list(FACES)
    elif kinds[0] == "prism":
        v = obj["prism"]
        if not isinstance(v, list) or len(v) < 3:
            raise DrawError(f"{path}.prism", "expected a footprint: at least 3 [x, z] points")
        f = [nums(p, f"{path}.prism[{i}]", 2) for i, p in enumerate(v)]
        if sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(f, f[1:] + f[:1])) < 0:
            f = f[::-1]
        y0 = num(obj.get("base", 0), f"{path}.base")
        y1 = y0 + num(obj.get("height", 1), f"{path}.height", 0)
        for a, b in zip(f, f[1:] + f[:1]):
            quads.append([(a[0], y1, a[1]), (b[0], y1, b[1]), (b[0], y0, b[1]), (a[0], y0, a[1])])
            names.append("side")
        quads += [[(p[0], y1, p[1]) for p in f[::-1]], [(p[0], y0, p[1]) for p in f]]
        names += ["top", "bottom"]
    elif kinds[0] == "cylinder":
        quads, names = list(_cylinder(obj, path)), ["bottom", "top"]
    else:
        quads, names = [[tuple(nums(p, f"{path}.plane[{i}]", 3)) for i, p in enumerate(obj["plane"])]], ["plane"]
    quads = [np.array(q, float) for q in quads]
    if "rotate" in obj:
        a = math.radians(num(obj["rotate"], f"{path}.rotate"))
        c = np.concatenate(quads).mean(0)
        R = np.array([[math.cos(a), 0, -math.sin(a)], [0, 1, 0], [math.sin(a), 0, math.cos(a)]])
        quads = [(q - c) @ R.T + c for q in quads]
    fills = obj.get("fills", {})
    check_keys(fills, set(FACES) | {"side"}, f"{path}.fills")
    base = Fill(obj.get("fill", "#ddd"), ctx.palette, f"{path}.fill")
    fills = {k: Fill(v, ctx.palette, f"{path}.fills.{k}") for k, v in fills.items()}
    if "side" in fills:
        fills = {**{k: fills["side"] for k in ("front", "back", "left", "right")}, **fills}
    shade = num(obj.get("shade", 0.35), f"{path}.shade", 0, 1)
    L = np.array(nums(obj.get("light", [-0.5, 0.8, -0.6]), f"{path}.light", 3))
    L = L / max(np.linalg.norm(L), 1e-9)
    ink = ctx.defaults.get("line", {})
    line = _line(obj.get("line"), {k: ink[k] for k in ("thickness", "fill", "depth") if k in ink and ink.get("thickness") != 0}, ctx, f"{path}.line")
    inside = bool(obj.get("inside", False))
    order = num(obj.get("order", -1 if inside else 0), f"{path}.order")
    opacity = num(obj.get("opacity", 1), f"{path}.opacity", 0, 1)
    win = obj.get("windows")
    if win is not None:
        check_keys(win, WIN_KEYS, f"{path}.windows")
        w_grid = [int(v) for v in nums(win.get("grid", [3, 4]), f"{path}.windows.grid", 2, 1)]
        w_size = nums(win.get("size", [0.55, 0.6]), f"{path}.windows.size", 2, 0)
        w_margin = num(win.get("margin", 0.06), f"{path}.windows.margin", 0, 0.45)
        w_fill = Fill(win.get("fill", "#5b6b7d"), ctx.palette, f"{path}.windows.fill")
        w_lit = num(win.get("lit", 0), f"{path}.windows.lit", 0, 1)
        w_litf = Fill(win.get("lit_fill", "#ffd873"), ctx.palette, f"{path}.windows.lit_fill")
        w_line = _line(win.get("line"), {"thickness": 1.5, "fill": ink.get("fill", "#000"), "depth": ink.get("depth")}, ctx, f"{path}.windows.line")
        w_faces = win.get("faces", ["front", "back", "left", "right", "side", "plane"])
    out, first = [], quads
    for n, (off, m) in enumerate(repeats(obj, path)):
        if m is not None and m[0] != "spin":
            raise DrawError(f"{path}.repeat", "solids can only repeat with an offset or around an axis")
        faces, near = [], []
        quads = first if m is None else [np.array([spin(p, m) for p in q]) for q in first]
        if "shadow" in obj:
            s = _shadow(obj, np.concatenate(quads) + np.array(off), L, ctx, path)
            if s:
                out.append(((order - 0.5, 0), [s]))
        if kinds[0] == "cylinder":
            rims = [q + np.array(off) for q in quads]
            flat = [cam.project_poly(q, True) for q in rims]
            if any(p is None or len(p) < 3 for p in flat):
                continue
            seen = "top" if cam.pos[1] > rims[1][0, 1] else "bottom" if cam.pos[1] < rims[0][0, 1] else None
            wt = float(depth_factor(cam.near(np.concatenate(rims).mean(0)), line[2])) if line and line[2] else 1.0
            faces.append(Face(hull(np.concatenate(flat)), fills.get("side", base), 0, line, opacity, weight=wt))
            if seen:
                f = fills.get(seen, base)
                faces.append(Face(flat[seen == "top"], f, 0 if seen in fills else shade * (0.0 if seen == "top" else 1.0), line, opacity, weight=wt))
            out.append(((order, -float(min(np.linalg.norm(q.mean(0) - cam.pos) for q in rims))), faces))
            continue
        rng = np.random.default_rng(int(num(win.get("seed", 1), f"{path}.windows.seed", 0)) + n) if win else None
        for q, name in zip(quads, names):
            q = q + np.array(off)
            nrm = np.cross(q[1] - q[0], q[2] - q[1])
            nrm = nrm / max(np.linalg.norm(nrm), 1e-9)
            c = q.mean(0)
            facing = float(np.dot(nrm, c - cam.pos))
            if name == "plane":
                nrm = nrm if facing < 0 else -nrm
            elif (facing >= 0) != inside:
                continue
            near.append(np.linalg.norm(c - cam.pos))
            p, zs = cam.project_poly(q, True, True)
            if p is None or len(p) < 3:
                continue
            dark = shade * (1 - max(0.0, float(np.dot(-nrm if inside else nrm, L))))
            faces.append(Face(p, fills.get(name, base), dark, line, opacity, weight=depth_factor(zs, line[2]) if line and line[2] else 1.0))
            if win and name in w_faces and len(q) == 4:
                a, b, d = q[3], q[2] - q[3], q[0] - q[3]  # bottom-left corner, along, up
                C, Rr = w_grid
                for r in range(Rr):
                    for k in range(C):
                        u0 = w_margin + (1 - 2 * w_margin) * (k + 0.5 - w_size[0] / 2) / C
                        v0 = w_margin + (1 - 2 * w_margin) * (r + 0.5 - w_size[1] / 2) / Rr
                        du, dv = (1 - 2 * w_margin) * w_size[0] / C, (1 - 2 * w_margin) * w_size[1] / Rr
                        lit = rng.random() < w_lit
                        pw, zs = cam.project_poly([a + b * u + d * v for u, v in
                                               ((u0, v0), (u0 + du, v0), (u0 + du, v0 + dv), (u0, v0 + dv))], True, True)
                        if pw is not None and len(pw) > 2:
                            faces.append(Face(pw, w_litf if lit else w_fill, 0 if lit else dark, w_line, opacity,
                                              weight=depth_factor(zs, w_line[2]) if w_line and w_line[2] else 1.0))
        if faces:
            out.append(((order, -min(near) if kinds[0] != "plane" else -max(near)), faces))
    return out
