"""Font lookup: bundled comic fonts first, then font files, then the fonts installed on the system."""
from __future__ import annotations

import json
import os
import platform
from functools import lru_cache
from pathlib import Path

import numpy as np
import uharfbuzz as hb

from ..curves import Sub, flatten

HERE = Path(__file__).resolve().parent
BUNDLED = {
    "Comic Neue": {"00": "ComicNeue-Regular.ttf", "10": "ComicNeue-Bold.ttf", "01": "ComicNeue-Italic.ttf",
                   "11": "ComicNeue-BoldItalic.ttf"},
    "Bangers": {"00": "Bangers-Regular.ttf"},
    "Patrick Hand": {"00": "PatrickHand-Regular.ttf"},
}
ALIASES = {"comic": "Comic Neue", "dialogue": "Comic Neue", "default": "Comic Neue", "sfx": "Bangers",
           "hand": "Patrick Hand", "handwriting": "Patrick Hand"}


def font_dirs():
    home = Path.home()
    if platform.system() == "Darwin":
        return [home / "Library/Fonts", Path("/Library/Fonts"), Path("/System/Library/Fonts")]
    if platform.system() == "Windows":
        return [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts",
                Path(os.environ.get("LOCALAPPDATA", str(home))) / "Microsoft/Windows/Fonts"]
    return [home / ".fonts", home / ".local/share/fonts", Path("/usr/local/share/fonts"), Path("/usr/share/fonts")]


def _scan():
    from PIL import ImageFont
    fams = {}
    for d in font_dirs():
        if not d.is_dir():
            continue
        for f in sorted(d.rglob("*")):
            if f.suffix.lower() not in (".ttf", ".otf", ".ttc", ".otc"):
                continue
            for i in range(64):
                try:
                    fam, style = ImageFont.truetype(str(f), 10, index=i).getname()
                except (OSError, ValueError, UnicodeError):
                    break
                if fam and not fam.startswith("."):
                    s = (style or "").lower()
                    b = any(w in s for w in ("bold", "black", "heavy")) and not any(w in s for w in ("semi", "demi", "extra"))
                    key = f"{int(b)}{int('italic' in s or 'oblique' in s)}"
                    plain = s in ("regular", "bold", "italic", "bold italic", "roman", "book", "medium", "oblique")
                    if key not in fams.setdefault(fam, {}) or (plain and not fams[fam][key][2]):
                        fams[fam][key] = [str(f), i, plain]
                if f.suffix.lower() not in (".ttc", ".otc"):
                    break
    return fams


@lru_cache(1)
def system_fonts():
    from ..native import cache_dir
    stamp = [[str(d), d.stat().st_mtime] for d in font_dirs() if d.is_dir()]
    f = cache_dir() / "fonts.json"
    try:
        c = json.loads(f.read_text())
        if c["stamp"] == stamp:
            return c["fonts"]
    except (OSError, ValueError, KeyError):
        pass
    fonts = _scan()
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"stamp": stamp, "fonts": fonts}))
    except OSError:
        pass
    return fonts


class Face:
    """One font file: shaping, metrics and glyph outlines (in em units, y down)."""

    def __init__(self, file, index=0, bold=False):
        blob = hb.Blob.from_file_path(str(file))
        self.face = hb.Face(blob, index)
        self.font = hb.Font(self.face)
        self.upem = self.face.upem
        self.synthetic_bold = bold
        if bold and any(a.tag == "wght" for a in getattr(self.face, "axis_infos", [])):
            self.font.set_variations({"wght": 700})
            self.synthetic_bold = False
        self._glyphs = {}
        cap = self.outline(self.font.get_nominal_glyph(ord("H")) or 0)
        self.cap_height = float(-min((c[:, 1].min() for c in cap), default=-0.7)) or 0.7

    def outline(self, gid):
        if gid not in self._glyphs:
            pen = _Pen(self.upem)
            self.font.draw_glyph_with_pen(gid, pen)
            pen.finish()
            self._glyphs[gid] = pen.contours
        return self._glyphs[gid]

    @lru_cache(4096)
    def shape(self, text):
        """[(glyph id, x advance, dx, dy)] in em units, whether it runs right to left, and missing characters."""
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(self.font, buf)
        u = self.upem
        g = [(i.codepoint, p.x_advance / u, p.x_offset / u, -p.y_offset / u)
             for i, p in zip(buf.glyph_infos, buf.glyph_positions)]
        missing = {text[i.cluster] for i in buf.glyph_infos if i.codepoint == 0 and i.cluster < len(text)}
        return g, buf.direction == "rtl", missing


class _Pen:
    def __init__(self, upem):
        self.k, self.contours, self.seg, self.cur = 1 / upem, [], [], None

    def _pt(self, p):
        return (p[0] * self.k, -p[1] * self.k)

    def moveTo(self, p):
        self.finish()
        self.cur = self._pt(p)

    def lineTo(self, p):
        a, b = self.cur, self._pt(p)
        self.seg.append([a, a, b, b])
        self.cur = b

    def curveTo(self, *p):
        q = [self._pt(v) for v in p]
        self.seg.append([self.cur, *q])
        self.cur = q[-1]

    def qCurveTo(self, *p):
        q = [self._pt(v) for v in p]
        for i in range(len(q) - 1):
            c = q[i]
            e = q[i + 1] if i == len(q) - 2 else ((q[i][0] + q[i + 1][0]) / 2, (q[i][1] + q[i + 1][1]) / 2)
            a = self.cur
            self.seg.append([a, (a[0] + (c[0] - a[0]) * 2 / 3, a[1] + (c[1] - a[1]) * 2 / 3),
                             (e[0] + (c[0] - e[0]) * 2 / 3, e[1] + (c[1] - e[1]) * 2 / 3), e])
            self.cur = e

    def closePath(self):
        self.finish()

    endPath = closePath

    def finish(self):
        if self.seg:
            p = flatten(Sub(self.seg, True), 0.0005)
            keep = np.concatenate([[True], np.hypot(*np.diff(p, axis=0).T) > 1e-7])
            self.contours.append(p[keep])
        self.seg = []


@lru_cache(256)
def _face(file, index, bold):
    return Face(file, index, bold)


def _pick(styles, bold, italic):
    """Best available style: (key, fake bold, fake italic)."""
    b, i = int(bold), int(italic)
    for k in (f"{b}{i}", f"{b}0", f"0{i}", "00", "10", "01", "11"):
        if k in styles:
            return k, bold and k[0] == "0", italic and k[1] == "0"
    raise KeyError


@lru_cache(512)
def find(family, bold=False, italic=False, base=None):
    """Return (Face, slant) for a family name, alias or font file path. Raises KeyError when unknown."""
    name = ALIASES.get(family.lower(), family)
    if name.lower().endswith((".ttf", ".otf", ".ttc", ".otc")):
        f = Path(name).expanduser()
        f = f if f.is_absolute() else Path(base or ".") / f
        if not f.exists():
            raise KeyError(f"font file not found: {f}")
        return _face(str(f), 0, bold), 0.21 if italic else 0.0
    for fam, st in BUNDLED.items():
        if fam.lower() == name.lower():
            k, fb, fi = _pick(st, bold, italic)
            return _face(str(HERE / st[k]), 0, fb), 0.21 if fi else 0.0
    fonts = system_fonts()
    low = {f.lower(): f for f in fonts}
    if name.lower() in low:
        st = fonts[low[name.lower()]]
        k, fb, fi = _pick(st, bold, italic)
        return _face(st[k][0], st[k][1], fb), 0.21 if fi else 0.0
    from ..errors import suggest
    raise KeyError(f"unknown font '{family}'{suggest(name, [*BUNDLED, *fonts])}. `nibwright fonts` lists what is available")


@lru_cache(8)
def fallback(bold=False):
    """Fonts tried, in order, for characters the chosen font does not have."""
    out = []
    for f in ("Arial Unicode MS", "Hiragino Sans", "PingFang SC", "Apple Symbols", "Noto Sans CJK SC", "Noto Sans", "DejaVu Sans"):
        try:
            out.append(find(f, bold)[0])
        except KeyError:
            pass
    return out
