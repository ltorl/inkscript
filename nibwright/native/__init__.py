"""ctypes bridge to the native raster core (``raster.cpp``).

The shared library is compiled once, on first use, and cached next to the source (or in
``$NIBWRIGHT_CACHE`` / ``~/.cache/nibwright`` when the package directory is read-only). The file
name contains a hash of the source, so editing ``raster.cpp`` triggers a rebuild on its own.
"""
from __future__ import annotations

import ctypes as C
import hashlib
import os
import platform
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

import numpy as np

SOURCE = Path(__file__).resolve().parent / "raster.cpp"
ABI = 6

_lib = None
_lock = threading.Lock()

BLENDS = {"normal": 0, "multiply": 1, "screen": 2, "overlay": 3, "add": 4, "darken": 5, "lighten": 6,
          "soft_light": 7, "dodge": 8, "burn": 9, "erase": 10}


class NativeError(RuntimeError):
    pass


class Paint(C.Structure):
    _fields_ = [("type", C.c_int32), ("shade", C.c_int32), ("spread", C.c_int32), ("seed", C.c_int32),
                ("color", C.c_float * 4), ("color2", C.c_float * 4), ("inv", C.c_double * 6), ("g", C.c_double * 6),
                ("size", C.c_double), ("angle", C.c_double), ("d0", C.c_double), ("d1", C.c_double),
                ("px", C.c_double), ("contrast", C.c_double)]


# ----------------------------------------------------------------------------- building
def cache_dir() -> Path:
    return Path(os.environ.get("NIBWRIGHT_CACHE") or
                Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "nibwright")


def _lib_name():
    tag = hashlib.sha256(SOURCE.read_bytes() + platform.machine().encode()).hexdigest()[:12]
    ext = {"Darwin": "dylib", "Windows": "dll"}.get(platform.system(), "so")
    return f"raster-{tag}.{ext}"


def _build_dirs():
    if os.environ.get("NIBWRIGHT_CACHE"):
        return [cache_dir()]
    return [SOURCE.parent / "build", cache_dir()]


def compiler():
    for c in (os.environ.get("NIBWRIGHT_CXX"), os.environ.get("CXX"), "clang++", "g++", "c++"):
        if c and shutil.which(c):
            return c
    return None


def library_path():
    for d in _build_dirs():
        if (d / _lib_name()).exists():
            return d / _lib_name()
    return None


def build(force=False) -> Path:
    """Compile the raster core and return the path of the library."""
    found = library_path()
    if found and not force:
        return found
    cxx = compiler()
    if not cxx:
        hint = "xcode-select --install" if platform.system() == "Darwin" else "sudo apt install g++"
        raise NativeError(f"no C++ compiler found; install one ({hint}) and run `nibwright build`")
    last = None
    for d in _build_dirs():
        try:
            d.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
            os.close(fd)
        except OSError as e:
            last = e
            continue
        base = [cxx, "-std=c++17", "-O3", "-ffp-contract=fast", "-fno-math-errno", "-shared", "-fPIC", "-pthread",
                str(SOURCE), "-o", tmp]
        r = None
        for extra in (["-march=native"], []):
            r = subprocess.run(base[:1] + extra + base[1:], capture_output=True, text=True)
            if r.returncode == 0:
                break
        if r.returncode != 0:
            os.unlink(tmp)
            raise NativeError(f"compiling the raster core failed:\n{r.stderr[-3000:]}")
        for old in d.glob("raster-*"):
            old.unlink(missing_ok=True)
        os.replace(tmp, d / _lib_name())
        return d / _lib_name()
    raise NativeError(f"no writable directory for the compiled core: {last}")


def lib():
    global _lib
    if _lib is None:
        with _lock:
            if _lib is None:
                L = C.CDLL(str(build()))
                if L.nw_abi() != ABI or L.nw_paint_size() != C.sizeof(Paint):
                    raise NativeError("native core does not match this version; run `nibwright build --force`")
                for f in ("nw_fill", "nw_stroke", "nw_blur", "nw_paint", "nw_composite", "nw_sample", "nw_barrier",
                          "nw_label_stats", "nw_label_mask", "nw_to8"):
                    getattr(L, f).restype = None
                L.nw_label.restype = C.c_int
                _lib = L
    return _lib


# ----------------------------------------------------------------------------- wrappers
def _p(a, t):
    return a.ctypes.data_as(C.POINTER(t)) if a is not None else None


def _arr(a, dt):
    return np.ascontiguousarray(a, dtype=dt)


def fill(polys, box, evenodd=False):
    """Anti-aliased mask of closed polygons ``[(n,2), ...]`` inside pixel ``box`` = (x, y, w, h)."""
    x, y, w, h = box
    out = np.empty((h, w), np.float32)
    parts = [np.concatenate([p, np.roll(p, -1, 0)], 1) for p in polys if len(p) > 2]
    e = _arr(np.concatenate(parts) if parts else np.zeros((0, 4)), np.float64)
    lib().nw_fill(_p(e, C.c_double), C.c_int64(len(e)), int(evenodd), x, y, w, h, _p(out, C.c_float))
    return out


def stroke(lines, box, join=0, miter=6.0, extra=()):
    """Mask of variable-width polylines. ``lines``: [(points, widths, closed, cap_start, cap_end)]."""
    x, y, w, h = box
    out = np.empty((h, w), np.float32)
    pts = _arr(np.concatenate([l[0] for l in lines]) if lines else np.zeros((0, 2)), np.float64)
    wd = _arr(np.concatenate([l[1] for l in lines]) if lines else np.zeros(0), np.float64)
    off = _arr(np.cumsum([0] + [len(l[0]) for l in lines]), np.int64)
    closed = _arr([int(l[2]) for l in lines] or [0], np.int32)
    caps = _arr([c for l in lines for c in l[3:5]] or [0, 0], np.int32)
    xp = _arr(np.concatenate(extra) if len(extra) else np.zeros((1, 2)), np.float64)
    xo = _arr(np.cumsum([0] + [len(p) for p in extra]), np.int64)
    lib().nw_stroke(_p(pts, C.c_double), _p(wd, C.c_double), _p(off, C.c_int64), len(lines), _p(closed, C.c_int32),
                    _p(caps, C.c_int32), int(join), C.c_double(miter), _p(xp, C.c_double), _p(xo, C.c_int64),
                    len(extra), x, y, w, h, _p(out, C.c_float))
    return out


def blur(buf, sigma, clamp=False):
    """Gaussian blur of an (h,w) or (h,w,c) float32 array, in place."""
    h, w = buf.shape[:2]
    part, crop = buf, None
    if h * w > 40000:  # blur only the inked area and the margin it can spread into; the rest is empty and stays so
        ink = buf != 0
        rows = np.flatnonzero(ink.reshape(h, -1).any(1))
        if not len(rows):
            return buf
        cols = np.flatnonzero(ink.any(0) if buf.ndim == 2 else ink.any((0, 2)))
        pad = int(4 * sigma) + 5
        y0, y1, x0, x1 = max(rows[0] - pad, 0), min(rows[-1] + pad + 1, h), max(cols[0] - pad, 0), min(cols[-1] + pad + 1, w)
        if (y1 - y0) * (x1 - x0) < 0.8 * h * w:
            crop = (slice(y0, y1), slice(x0, x1))
            part = np.array(buf[crop], np.float32, order="C")
    h, w = part.shape[:2]
    lib().nw_blur(_p(part, C.c_float), w, h, 1 if part.ndim == 2 else part.shape[2], C.c_float(sigma), int(clamp))
    if crop:
        buf[crop] = part
    return buf


def paint(dst, mask, box, paint_, lut=None, opacity=1.0, blend="normal"):
    H, W = dst.shape[:2]
    x, y, w, h = box
    lib().nw_paint(_p(dst, C.c_float), W, H, _p(mask, C.c_float), x, y, w, h, C.byref(paint_),
                   _p(lut, C.c_float), 0 if lut is None else len(lut), C.c_float(opacity), BLENDS[blend])


def composite(dst, src, at=(0, 0), mask=None, opacity=1.0, blend="normal"):
    H, W = dst.shape[:2]
    h, w = src.shape[:2]
    lib().nw_composite(_p(dst, C.c_float), W, H, _p(src, C.c_float), int(at[0]), int(at[1]), w, h, _p(mask, C.c_float),
                       C.c_float(opacity), BLENDS[blend])


def sample(src, inv, box):
    x, y, w, h = box
    out = np.empty((h, w, 4), np.float32)
    src = _arr(src, np.float32)
    m = _arr(inv, np.float64)
    lib().nw_sample(_p(src, C.c_float), src.shape[1], src.shape[0], _p(m, C.c_double), x, y, w, h, _p(out, C.c_float))
    return out


def barrier(buf, pts, closed):
    pts = _arr(pts, np.float64)
    lib().nw_barrier(_p(buf, C.c_uint8), buf.shape[1], buf.shape[0], _p(pts, C.c_double), C.c_int64(len(pts)), int(closed))


def label(barriers, gap, sliver=1.0, points=False):
    """Return (labels int32, stats (n,8)): area, x0, y0, x1, y1, touches edge, interior x, y."""
    h, w = barriers.shape
    L = np.empty((h, w), np.int32)
    n = lib().nw_label(_p(barriers, C.c_uint8), w, h, C.c_float(gap), C.c_float(sliver), _p(L, C.c_int32))
    S = np.zeros((max(n, 1), 8), np.float64)
    lib().nw_label_stats(_p(L, C.c_int32), w, h, n, int(points), _p(S, C.c_double))
    return L, S[:n]


def label_mask(labels, ss, lab, box):
    x, y, w, h = box
    out = np.empty((h, w), np.float32)
    H, W = labels.shape
    lib().nw_label_mask(_p(labels, C.c_int32), W, H, ss, int(lab), x, y, w, h, _p(out, C.c_float))
    return out


def to8(buf):
    h, w = buf.shape[:2]
    out = np.empty((h, w, 4), np.uint8)
    lib().nw_to8(_p(buf, C.c_float), C.c_int64(h * w), w, _p(out, C.c_uint8))
    return out
