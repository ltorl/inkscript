"""Errors that say where in the file the problem is, and helpers for reading values safely."""
from __future__ import annotations

import difflib
import math


class DrawError(ValueError):
    def __init__(self, path, msg):
        self.path, self.msg = path, msg
        super().__init__(f"{path}: {msg}" if path else msg)


class DrawErrors(ValueError):
    """Every problem found in a file, reported together."""

    def __init__(self, errors):
        self.errors = errors
        super().__init__("\n".join(str(e) for e in errors))


def suggest(word, options):
    m = difflib.get_close_matches(str(word), [str(o) for o in options], 1, 0.6)
    return f" (did you mean '{m[0]}'?)" if m else ""


def check_keys(obj, allowed, path):
    if not isinstance(obj, dict):
        raise DrawError(path, f"expected an object, got {type(obj).__name__}")
    for k in obj:
        if k not in allowed and not str(k).startswith("_") and k != "note":
            hint = suggest(k, allowed) or f"; allowed: {', '.join(sorted(allowed))}"
            raise DrawError(path, f"unknown key '{k}'{hint}")


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def num(v, path, lo=None, hi=None):
    if not is_num(v):
        raise DrawError(path, f"expected a number, got {v!r}")
    if lo is not None and v < lo:
        raise DrawError(path, f"must be at least {lo}, got {v}")
    if hi is not None and v > hi:
        raise DrawError(path, f"must be at most {hi}, got {v}")
    return float(v)


def nums(v, path, n, lo=None):
    n = n if isinstance(n, (tuple, list)) else (n,)
    if not isinstance(v, (list, tuple)) or len(v) not in n:
        raise DrawError(path, f"expected a list of {' or '.join(map(str, n))} numbers, got {v!r}")
    return [num(x, f"{path}[{i}]", lo) for i, x in enumerate(v)]


def choice(v, options, path):
    if v not in options:
        raise DrawError(path, f"unknown value {v!r}{suggest(v, options) or '; use one of: ' + ', '.join(map(str, options))}")
    return v
