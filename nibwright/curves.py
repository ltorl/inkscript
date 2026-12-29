"""Curves: smooth splines through points (with optional angles), SVG paths and basic shapes.

A path is a list of :class:`Sub`, each a chain of cubic Beziers ``(n, 4, 2)``.
Angles are in degrees, clockwise on screen: 0 = right, 90 = down, 180 = left, 270 (or -90) = up.
"""
from __future__ import annotations

import cmath
import math
import re

import numpy as np

from .errors import DrawError


class Sub:
    __slots__ = ("bez", "closed", "near")

    def __init__(self, bez, closed=False):
        self.bez = np.asarray(bez, float).reshape(-1, 4, 2)
        self.closed = closed
        self.near = None  # 1 / distance at each knot, for shapes written in 3D


# --------------------------------------------------------------------- Hobby splines
def _velocity(t, p):
    st, sp, ct, cp = math.sin(t), math.sin(p), math.cos(t), math.cos(p)
    n = 2 + math.sqrt(2) * (st - sp / 16) * (sp - st / 16) * (ct - cp)
    d = 3 * (1 + 0.5 * (math.sqrt(5) - 1) * ct + 0.5 * (3 - math.sqrt(5)) * cp)
    return min(max(n / d, 0.05), 1.6)


def _wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


def _segments(z, theta, phi, tension):
    out = []
    for k in range(len(theta)):
        a, b = z[k], z[k + 1]
        c = b - a
        u = a + cmath.exp(1j * theta[k]) * c * _velocity(theta[k], phi[k]) / tension
        v = b - cmath.exp(-1j * phi[k]) * c * _velocity(phi[k], theta[k]) / tension
        out.append([(a.real, a.imag), (u.real, u.imag), (v.real, v.imag), (b.real, b.imag)])
    return out


def _open(z, a0, a1, tension):
    """Hobby spline through complex points z; a0/a1 are the fixed end directions (radians) or None."""
    n = len(z) - 1
    ch = [z[k + 1] - z[k] for k in range(n)]
    d = [abs(c) for c in ch]
    arg = [cmath.phase(c) for c in ch]
    psi = [0.0] * (n + 1)
    for k in range(1, n):
        psi[k] = _wrap(arg[k] - arg[k - 1])
    lo, di, up, rhs = [0.0] * (n + 1), [1.0] * (n + 1), [0.0] * (n + 1), [0.0] * (n + 1)
    if a0 is None:
        up[0], rhs[0] = 1.0, -psi[1]
    else:
        rhs[0] = _wrap(a0 - arg[0])
    for k in range(1, n):
        lo[k], up[k] = 1 / d[k - 1], 1 / d[k]
        di[k] = 2 / d[k - 1] + 2 / d[k]
        rhs[k] = -(2 * psi[k] / d[k - 1] + psi[k + 1] / d[k])
    if a1 is None:
        lo[n] = 1.0
    else:
        rhs[n] = _wrap(a1 - arg[n - 1])
    if n == 1 and a0 is None and a1 is None:
        th = [0.0, 0.0]
    else:
        for k in range(1, n + 1):
            m = lo[k] / di[k - 1]
            di[k] -= m * up[k - 1]
            rhs[k] -= m * rhs[k - 1]
            if abs(di[k]) < 1e-12:
                di[k] = 1e-12
        th = [0.0] * (n + 1)
        th[n] = rhs[n] / di[n]
        for k in range(n - 1, -1, -1):
            th[k] = (rhs[k] - up[k] * th[k + 1]) / di[k]
    return _segments(z, th[:n], [-psi[k + 1] - th[k + 1] for k in range(n)], tension)


def _cyclic(z, tension):
    n = len(z)
    ch = [z[(k + 1) % n] - z[k] for k in range(n)]
    d = [abs(c) for c in ch]
    psi = [_wrap(cmath.phase(ch[k]) - cmath.phase(ch[k - 1])) for k in range(n)]
    A, b = np.zeros((n, n)), np.zeros(n)
    for k in range(n):
        p, q = (k - 1) % n, (k + 1) % n
        A[k, p] += 1 / d[p]
        A[k, k] += 2 / d[p] + 2 / d[k]
        A[k, q] += 1 / d[k]
        b[k] = -(2 * psi[k] / d[p] + psi[q] / d[k])
    th = np.linalg.solve(A, b)
    return _segments(list(z) + [z[0]], list(th), [-psi[(k + 1) % n] - th[(k + 1) % n] for k in range(n)], tension)


def spline(points, angles=None, corners=None, closed=False, tension=1.0):
    """Smooth curve through ``points``. ``angles[i]`` fixes the direction of travel at a point
    (degrees, or None) and ``corners[i]`` makes a sharp corner there."""
    n = len(points)
    angles = list(angles) if angles else [None] * n
    corners = list(corners) if corners else [False] * n
    z, ang, cor = [], [], []
    for p, a, c in zip(points, angles, corners):
        q = complex(float(p[0]), float(p[1]))
        if z and abs(q - z[-1]) < 1e-9:  # a repeated point is a corner
            cor[-1] = True
            continue
        z.append(q), ang.append(None if a is None else math.radians(a)), cor.append(bool(c))
    if closed and len(z) > 1 and abs(z[0] - z[-1]) < 1e-9:
        cor[0] = cor[0] or cor[-1]
        ang[0] = ang[0] if ang[0] is not None else ang[-1]
        z.pop(), ang.pop(), cor.pop()
    if len(z) == 1:
        p = (z[0].real, z[0].imag)
        return Sub([[p] * 4], closed)
    brk = [i for i in range(len(z)) if cor[i] or ang[i] is not None]
    if closed:
        if len(z) == 2 and not brk:  # a lens-free loop: treat as a circle on that diameter
            m, r = (z[0] + z[1]) / 2, (z[1] - z[0]) / 2
            z = [z[0], m + r * 1j, z[1], m - r * 1j]
        if not brk:
            return Sub(_cyclic(z, tension), True)
        s = brk[0]
        z, ang, cor = z[s:] + z[:s + 1], ang[s:] + ang[:s + 1], cor[s:] + cor[:s + 1]
        brk = [i for i in range(len(z)) if cor[i] or ang[i] is not None]
    cuts = sorted({0, len(z) - 1, *brk})
    out = []
    for i, j in zip(cuts, cuts[1:]):
        a0 = ang[i] if ang[i] is not None else None
        a1 = ang[j] if ang[j] is not None else None
        out += _open(z[i:j + 1], a0, a1, tension)
    return Sub(out, closed)


# --------------------------------------------------------------------- straight lines and shapes
class Union(list):
    """Several clip shapes, each a list of sub-paths. A point inside any of them is visible."""


def polyline(points, closed=False):
    p = np.asarray(points, float)
    if closed and len(p) > 2 and np.allclose(p[0], p[-1]):
        p = p[:-1]
    a, b = (p, np.roll(p, -1, 0)) if closed else (p[:-1], p[1:])
    if len(a) == 0:
        a = b = p[:1]
    return Sub(np.stack([a, a + (b - a) / 3, a + (b - a) * 2 / 3, b], 1), closed)


def bumps(sub, size, height, kind="round", jitter=0.0, seed=1, lean=0.0):
    """Replace an outline by a chain of bulges (clouds, curls, lace) or spikes (fur, leaves, bursts).
    Positive heights point out of a closed shape, or to the left of an open line's direction."""
    p = flatten(sub, 0.25)
    if sub.closed:
        p = np.concatenate([p, p[:1]])
        x, y = p[:, 0], p[:, 1]
        height = -height if np.sum(x[:-1] * y[1:] - x[1:] * y[:-1]) < 0 else height
    else:
        height = -height
    at = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    if at[-1] < 1e-9:
        return sub
    n = max(3 if sub.closed else 1, int(round(at[-1] / size)))
    rng = np.random.default_rng(seed)
    t = np.arange(n + 1, dtype=float)
    t[1:-1] += jitter * 0.6 * (rng.random(n - 1) - 0.5)
    q = np.stack([np.interp(t / n * at[-1], at, p[:, i]) for i in (0, 1)], 1)
    out = []
    for a, b in zip(q[:-1], q[1:]):
        d = b - a
        ln = max(float(np.hypot(*d)), 1e-9)
        k = height * (1 + jitter * (rng.random() - 0.5))
        nrm = np.array([d[1], -d[0]]) / ln * k
        if kind == "round":
            out.append([a, a + nrm * 4 / 3 - d * 0.06, b + nrm * 4 / 3 + d * 0.06, b])
        else:
            tip = (a + b) / 2 + nrm + d * lean
            out += [[a, a + (tip - a) * 0.35 + nrm * 0.12, a + (tip - a) * 0.7 + nrm * 0.1, tip],
                    [tip, tip + (b - tip) * 0.3 - nrm * 0.1, tip + (b - tip) * 0.65 - nrm * 0.02, b]]
    return Sub(out, sub.closed)


K = 0.5522847498307936


def ellipse(cx, cy, rx, ry, rot=0.0):
    u = [[(1, 0), (1, K), (K, 1), (0, 1)], [(0, 1), (-K, 1), (-1, K), (-1, 0)],
         [(-1, 0), (-1, -K), (-K, -1), (0, -1)], [(0, -1), (K, -1), (1, -K), (1, 0)]]
    p = np.asarray(u, float) * (rx, ry)
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    return Sub(p @ np.array([[c, s], [-s, c]]) + (cx, cy), True)


def rect(x, y, w, h, radius=0.0):
    r = min(abs(radius), abs(w) / 2, abs(h) / 2)
    if r <= 0:
        return polyline([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], True)
    k = r * (1 - K)
    X, Y = x + w, y + h
    segs = []

    def line(a, b):
        a, b = np.array(a, float), np.array(b, float)
        if np.hypot(*(b - a)) > 1e-9:
            segs.append([a, a + (b - a) / 3, a + (b - a) * 2 / 3, b])
    line((x + r, y), (X - r, y))
    segs.append([(X - r, y), (X - k, y), (X, y + k), (X, y + r)])
    line((X, y + r), (X, Y - r))
    segs.append([(X, Y - r), (X, Y - k), (X - k, Y), (X - r, Y)])
    line((X - r, Y), (x + r, Y))
    segs.append([(x + r, Y), (x + k, Y), (x, Y - k), (x, Y - r)])
    line((x, Y - r), (x, y + r))
    segs.append([(x, y + r), (x, y + k), (x + k, y), (x + r, y)])
    return Sub([[tuple(q) for q in s] for s in segs], True)


def arc(cx, cy, rx, ry, a0, a1, rot=0.0):
    """Elliptical arc from angle a0 to a1 (degrees, clockwise on screen when a1 > a0)."""
    n = max(1, math.ceil(abs(a1 - a0) / 90 - 1e-9))
    st = math.radians(a1 - a0) / n
    k = 4 / 3 * math.tan(st / 4)
    segs = []
    for i in range(n):
        t0 = math.radians(a0) + i * st
        t1 = t0 + st
        p0, p1 = (math.cos(t0), math.sin(t0)), (math.cos(t1), math.sin(t1))
        segs.append([p0, (p0[0] - k * p0[1], p0[1] + k * p0[0]), (p1[0] + k * p1[1], p1[1] - k * p1[0]), p1])
    p = np.asarray(segs) * (rx, ry)
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    return Sub(p @ np.array([[c, s], [-s, c]]) + (cx, cy))


# --------------------------------------------------------------------- SVG path data
_TOK = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])|([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


def _svg_arc(p0, rx, ry, rot, large, sweep, p1):
    rx, ry = abs(rx), abs(ry)
    if rx < 1e-9 or ry < 1e-9 or p0 == p1:
        return [[p0, p0, p1, p1]]
    f = math.radians(rot)
    c, s = math.cos(f), math.sin(f)
    dx, dy = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2
    x, y = c * dx + s * dy, -s * dx + c * dy
    lam = (x / rx) ** 2 + (y / ry) ** 2
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    q = max(0, (rx * ry) ** 2 - (rx * y) ** 2 - (ry * x) ** 2) / max((rx * y) ** 2 + (ry * x) ** 2, 1e-12)
    k = math.sqrt(q) * (-1 if large == sweep else 1)
    cxp, cyp = k * rx * y / ry, -k * ry * x / rx
    cx, cy = c * cxp - s * cyp + (p0[0] + p1[0]) / 2, s * cxp + c * cyp + (p0[1] + p1[1]) / 2
    a0 = math.atan2((y - cyp) / ry, (x - cxp) / rx)
    a1 = math.atan2((-y - cyp) / ry, (-x - cxp) / rx)
    if sweep and a1 < a0:
        a1 += 2 * math.pi
    if not sweep and a1 > a0:
        a1 -= 2 * math.pi
    return arc(cx, cy, rx, ry, math.degrees(a0), math.degrees(a1), rot).bez.tolist()


def svg_path(d, where=""):
    toks = []
    pos = 0
    for m in _TOK.finditer(d):
        if d[pos:m.start()].strip(" ,\t\r\n"):
            raise DrawError(where, f"cannot read path near {d[pos:pos + 12]!r}")
        toks.append(m.group(1) or float(m.group(2)))
        pos = m.end()
    if d[pos:].strip(" ,\t\r\n"):
        raise DrawError(where, f"cannot read path near {d[pos:pos + 12]!r}")
    subs, cur, segs, start, prev, i, cmd = [], (0.0, 0.0), [], (0.0, 0.0), None, 0, None

    def flush(closed):
        nonlocal segs
        if segs:
            subs.append(Sub(segs, closed))
        segs = []

    def line(a, b):
        segs.append([a, (a[0] + (b[0] - a[0]) / 3, a[1] + (b[1] - a[1]) / 3),
                     (a[0] + (b[0] - a[0]) * 2 / 3, a[1] + (b[1] - a[1]) * 2 / 3), b])
    while i < len(toks):
        if isinstance(toks[i], str):
            cmd = toks[i]
            i += 1
        elif cmd is None or cmd in "Zz":
            raise DrawError(where, "path data must start with M")
        elif cmd in "Mm":
            cmd = "L" if cmd == "M" else "l"
        C, rel = cmd.upper(), cmd.islower()
        n = _ARGS[C]
        a = toks[i:i + n]
        if len(a) < n or any(isinstance(v, str) for v in a):
            raise DrawError(where, f"path command '{cmd}' needs {n} numbers")
        i += n
        ox, oy = cur if rel else (0.0, 0.0)
        if C == "Z":
            if segs:
                if math.dist(cur, start) > 1e-9:
                    line(cur, start)
                flush(True)
            cur, prev = start, None
            continue
        if C == "M":
            flush(False)
            cur = start = (a[0] + ox, a[1] + oy)
            prev = None
            continue
        if C == "A":
            end = (a[5] + ox, a[6] + oy)
            segs += _svg_arc(cur, a[0], a[1], a[2], bool(a[3]), bool(a[4]), end)
            cur, prev = end, None
            continue
        if C == "H":
            end = (a[0] + ox, cur[1])
        elif C == "V":
            end = (cur[0], a[0] + oy)
        else:
            end = (a[-2] + ox, a[-1] + oy)
        if C in "LHV":
            line(cur, end)
            prev = None
        elif C in "CS":
            if C == "C":
                c1, c2 = (a[0] + ox, a[1] + oy), (a[2] + ox, a[3] + oy)
            else:
                c1 = (2 * cur[0] - prev[1][0], 2 * cur[1] - prev[1][1]) if prev and prev[0] == "C" else cur
                c2 = (a[0] + ox, a[1] + oy)
            segs.append([cur, c1, c2, end])
            prev = ("C", c2)
        else:
            if C == "Q":
                q = (a[0] + ox, a[1] + oy)
            else:
                q = (2 * cur[0] - prev[1][0], 2 * cur[1] - prev[1][1]) if prev and prev[0] == "Q" else cur
            segs.append([cur, tuple(cur[k] + (q[k] - cur[k]) * 2 / 3 for k in (0, 1)),
                         tuple(end[k] + (q[k] - end[k]) * 2 / 3 for k in (0, 1)), end])
            prev = ("Q", q)
        cur = end
    flush(False)
    if not subs:
        raise DrawError(where, "path is empty")
    return subs


# --------------------------------------------------------------------- flattening and measuring
def flatten(sub, tol=0.12):
    """Points along a sub-path (units of the input), dense enough to look smooth."""
    b = sub.bez
    d1 = np.hypot(*(b[:, 0] - 2 * b[:, 1] + b[:, 2]).T)
    d2 = np.hypot(*(b[:, 1] - 2 * b[:, 2] + b[:, 3]).T)
    n = np.clip(np.ceil(np.sqrt(0.75 * np.maximum(d1, d2) / tol)), 1, 400).astype(int)
    out = [b[0, :1]]
    for k in range(len(b)):
        if n[k] == 1:
            out.append(b[k, 3:4])
            continue
        t = (np.arange(1, n[k] + 1) / n[k])[:, None]
        s = 1 - t
        p = b[k]
        out.append(s ** 3 * p[0] + 3 * s * s * t * p[1] + 3 * s * t * t * p[2] + t ** 3 * p[3])
    return np.concatenate(out)


def lengths(p):
    return np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(p, axis=0).T))])


def resample(p, step):
    """Insert points so no segment is longer than ``step``; original vertices are kept."""
    seg = np.hypot(*np.diff(p, axis=0).T)
    if len(seg) == 0 or seg.max() <= step:
        return p
    n = np.maximum(1, np.ceil(seg / step)).astype(int)
    i = np.repeat(np.arange(len(seg)), n)
    t = (np.arange(len(i)) - np.repeat(np.cumsum(n) - n, n) + 1) / n[i]
    return np.concatenate([p[:1], p[i] + (p[i + 1] - p[i]) * t[:, None]])


def slice_polyline(p, s, a, b):
    """The part of polyline ``p`` (cumulative lengths ``s``) between distances a and b."""
    i = np.searchsorted(s, [a, b])
    mid = p[i[0]:i[1]]
    ends = np.stack([np.interp([a, b], s, p[:, k]) for k in (0, 1)], 1)
    return np.concatenate([ends[:1], mid[(np.arange(i[0], i[1]) < len(p))], ends[1:]])
