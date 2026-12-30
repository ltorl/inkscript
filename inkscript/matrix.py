"""2D affine transforms as (a, b, c, d, e, f): x' = a*x + c*y + e, y' = b*x + d*y + f."""
from __future__ import annotations

import math

import numpy as np

IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def mul(m, n):
    """Apply n first, then m."""
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return (a * A + c * B, b * A + d * B, a * C + c * D, b * C + d * D, a * E + c * F + e, b * E + d * F + f)


def translate(x, y):
    return (1.0, 0.0, 0.0, 1.0, x, y)


def scale(x, y=None):
    return (x, 0.0, 0.0, x if y is None else y, 0.0, 0.0)


def rotate(deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return (c, s, -s, c, 0.0, 0.0)


def skew(x, y=0):
    return (1.0, math.tan(math.radians(y)), math.tan(math.radians(x)), 1.0, 0.0, 0.0)


def about(m, x, y):
    return mul(translate(x, y), mul(m, translate(-x, -y)))


def invert(m):
    a, b, c, d, e, f = m
    k = a * d - b * c
    if abs(k) < 1e-12:
        raise ValueError("this transform squashes the drawing flat (scale of 0)")
    return (d / k, -b / k, -c / k, a / k, (c * f - d * e) / k, (b * e - a * f) / k)


def apply(m, p):
    p = np.asarray(p, float)
    x, y = p[..., 0], p[..., 1]
    return np.stack([m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]], -1)


def factor(m):
    """Average scale of a transform."""
    return math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))


def is_plain(m):
    """True when the transform only scales and moves (no rotation, skew or flip)."""
    return abs(m[1]) < 1e-9 and abs(m[2]) < 1e-9 and m[0] > 0 and m[3] > 0
