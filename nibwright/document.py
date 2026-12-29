"""Reading drawings: files, includes, palettes, styles, symbols, layers, panels and pages."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import numpy as np

from . import curves, matrix, native, solids
from .bubbles import Bubble, Frame, groups
from .camera import Camera
from .color import Fill
from .errors import DrawError, DrawErrors, check_keys, choice, is_num, num, nums, suggest
from .lines import GEO_EXTRA, GEOMETRY, Line, bounds, build_all, copies
from .text import ANCHORS, Text

SIZES = {"comic": [1988, 3075], "manga": [1500, 2250], "a4": [2480, 3508], "a5": [1748, 2480], "letter": [2550, 3300],
         "square": [1600, 1600], "landscape": [1920, 1080], "strip": [2400, 800], "webtoon": [1600, 4000]}
CONTENT = {"layers", "panels", "colors", "solids", "images", "shapes", "lines", "text"}
SHARED = {"palette", "styles", "symbols", "defaults"}
PAGE_KEYS = CONTENT | SHARED | {"size", "background", "bubbles", "camera", "gap", "include", "title", "layout", "name", "font_size"}
DOC_KEYS = PAGE_KEYS | {"pages", "output"}
LAYER_KEYS = CONTENT | {"name", "id", "position", "scale", "rotate", "flip", "origin", "opacity", "blend", "blur", "clip", "camera", "palette",
                        "gap", "use", "show", "hide", "hidden", "guide", "unit", "along"}
SHAPE_KEYS = GEOMETRY | GEO_EXTRA | {"id", "style", "fill", "fills", "line", "shade", "lines", "opacity", "blend", "blur", "clip", "hidden"}
ALONG_KEYS = GEOMETRY | (GEO_EXTRA - {"from", "to", "count", "repeat", "scatter"}) | {"use", "spacing", "count", "turn", "scale", "shift", "from", "to"}
COLOR_KEYS = GEOMETRY | GEO_EXTRA | {"id", "style", "at", "inside", "all", "fill", "opacity", "blend", "blur", "clip", "gap", "hidden"}
IMAGE_KEYS = {"id", "src", "drawing", "position", "scale", "size", "rotate", "flip", "anchor", "opacity", "blend", "blur", "clip", "crop",
              "panel", "fit", "hidden", "page"}
PANEL_KEYS = {"id", "box", "points", "src", "drawing", "background", "border", "fit", "position", "scale", "clip", "page", "hidden", "opacity"}


# ------------------------------------------------------------------------------- reading files
def parse_json(text, name="input"):
    """JSON, with // and /* */ comments and trailing commas allowed."""
    out = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/',
                 lambda m: m.group(1) or re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)
    out = re.sub(r'("(?:\\.|[^"\\])*")|,(?=\s*[\]}])', lambda m: m.group(1) or " ", out, flags=re.S)
    try:
        return json.loads(out)
    except json.JSONDecodeError as e:
        line = text.splitlines()[e.lineno - 1] if e.lineno <= len(text.splitlines()) else ""
        a = max(0, e.colno - 40)
        raise DrawError(name, f"not valid JSON, line {e.lineno} column {e.colno}: {e.msg}\n    {line[a:a + 80]}\n"
                              f"    {' ' * (e.colno - 1 - a)}^") from None


def read_file(path):
    path = Path(path)
    if not path.exists():
        raise DrawError(str(path), "file not found")
    ext = path.suffix.lower()
    if ext == ".py":  # a script that builds the drawing in a variable called `drawing`
        ns = {"__file__": str(path), "__name__": "__drawing__"}
        exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), ns)
        if not isinstance(ns.get("drawing"), dict):
            raise DrawError(str(path), "a .py drawing must set a variable `drawing` to a dict")
        return ns["drawing"]
    if ext in (".yaml", ".yml"):
        try:
            import yaml
        except ImportError:
            raise DrawError(str(path), "YAML drawings need PyYAML: pip install pyyaml") from None
        try:
            return yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise DrawError(str(path), f"not valid YAML: {e}") from None
    return parse_json(path.read_text(encoding="utf-8"), str(path))


def load(source, base=None):
    if isinstance(source, dict):
        return Document(source, base or os.getcwd(), "drawing")
    p = Path(source)
    return Document(read_file(p), p.resolve().parent, p.stem, p.resolve())


# ------------------------------------------------------------------------------- context
class Ctx:
    """Everything an object needs to know about its surroundings while being read."""

    def __init__(self, base, size=(0, 0), stack=()):
        self.base, self.size, self.stack = str(base), size, tuple(stack)
        self.palette, self.styles, self.symbols, self.defaults = {}, {}, {}, {}
        self.camera, self.font_size = None, 24.0
        self.show, self.hide, self.using = frozenset(), frozenset(), ()
        self.errors, self.warnings, self.seen = [], [], set()
        self.copy = ((0, 0, 0), None)  # which copy of a repeated shape is being read

    def child(self, **kw):
        c = Ctx.__new__(Ctx)
        c.__dict__.update(self.__dict__)
        c.__dict__.update(kw)
        return c

    def share(self, spec, path):
        """Merge palette / styles / symbols / defaults (and included files) into this context."""
        inc = spec.get("include", [])
        for f in [inc] if isinstance(inc, str) else inc:
            p = Path(f) if os.path.isabs(f) else Path(self.base) / f
            if str(p) in self.stack:
                raise DrawError(f"{path}include", f"{f} includes itself")
            d = read_file(p)
            check_keys(d, DOC_KEYS, str(f))
            sub = self.child(base=str(p.parent), stack=(*self.stack, str(p)))
            sub.share(d, f"{f}: ")
            self.palette, self.styles, self.symbols, self.defaults = sub.palette, sub.styles, sub.symbols, sub.defaults
        for k in SHARED:
            v = spec.get(k, {})
            if not isinstance(v, dict):
                raise DrawError(f"{path}{k}", "expected an object")
            if k == "defaults":
                check_keys(v, {"line", "color", "bubble", "text", "solid", "panel", "shape"}, f"{path}defaults")
                self.defaults = {**self.defaults, **{n: {**self.defaults.get(n, {}), **d} for n, d in v.items()}}
            elif k == "symbols":  # remember where a symbol came from, so its relative paths still work
                self.symbols = {**self.symbols, **{n: (d, self.base) for n, d in v.items()}}
            else:
                setattr(self, k, {**getattr(self, k), **v})

    def merged(self, kind, obj, path):
        """defaults < styles < the object's own keys."""
        if not isinstance(obj, dict):
            raise DrawError(path, f"expected an object, got {obj!r}")
        st = obj.get("style", [])
        out = dict(self.defaults.get(kind, {}))
        for s in [st] if isinstance(st, str) else st:
            if s not in self.styles:
                raise DrawError(f"{path}.style", f"unknown style '{s}'{suggest(s, self.styles)}")
            out.update(self.styles[s])
        out.update(obj)
        if kind == "line" and out.get("thickness") == 0 and "fill" not in obj:
            out.pop("fill", None)
        return out

    def warn(self, path, msg):
        self.warnings.append(f"{path}: {msg}")

    def attempt(self, fn, *a):
        try:
            return fn(*a)
        except DrawError as e:
            self.errors.append(e)
        except DrawErrors as e:
            self.errors += e.errors


def _label(name, i, obj):
    n = obj.get("id") or obj.get("name") or obj.get("use") if isinstance(obj, dict) else None
    return f"{name}[{i}]" + (f" ({n})" if n else "")


def _items(spec, key, path):
    v = spec.get(key, [])
    if not isinstance(v, list):
        raise DrawError(f"{path}{key}", "expected a list")
    for i, o in enumerate(v):
        if not isinstance(o, dict):
            raise DrawError(f"{path}{key}[{i}]", f"expected an object, got {o!r}")
        if not o.get("hidden") or key == "layers":
            yield i, o, path + _label(key, i, o)


# ------------------------------------------------------------------------------- colours
class Color:
    """One colour: a section (``at``), a shape, a loop of lines (``inside``) or the whole layer (``all``)."""

    def __init__(self, obj, ctx, path, lines):
        check_keys(obj, COLOR_KEYS, path)
        self.path, self.id = path, obj.get("id")
        if "fill" not in obj:
            raise DrawError(path, "needs a 'fill'")
        self.fill = Fill(obj["fill"], ctx.palette, f"{path}.fill")
        self.opacity = num(obj.get("opacity", 1), f"{path}.opacity", 0, 1)
        self.blend = choice(obj.get("blend", "normal"), native.BLENDS, f"{path}.blend")
        self.blur = num(obj.get("blur", 0), f"{path}.blur", 0)
        self.gap = num(obj["gap"], f"{path}.gap", 0) if "gap" in obj else None
        self.seeds, self.subs = None, None
        how = [k for k in ("at", "inside", "all") if k in obj]
        if len(how) > 1 or (how and GEOMETRY & set(obj)):
            raise DrawError(path, "use only one of at, inside, all or a shape")
        if "at" in obj:
            v = obj["at"]
            v = [v] if isinstance(v, list) and v and is_num(v[0]) else v
            if not isinstance(v, list) or not v:
                raise DrawError(f"{path}.at", "expected [x, y] or a list of points")
            self.seeds = []
            for i, p in enumerate(v):
                p = nums(p, f"{path}.at[{i}]", (2, 3))
                if len(p) == 3:
                    if ctx.camera is None:
                        raise DrawError(f"{path}.at", "3D points need a camera")
                    p = ctx.camera.project(p, f"{path}.at").tolist()
                self.seeds.append(p)
        elif "inside" in obj:
            self.subs = self._loop(obj["inside"], lines, ctx, f"{path}.inside")
        elif obj.get("all"):
            self.subs = "all"
        else:
            self.subs = build_all(obj, ctx, path)
            for s in self.subs:
                s.closed = True
        c = obj.get("clip")
        self.clip_ids, self.clip = [], None
        if isinstance(c, dict) or isinstance(c, list) and c and isinstance(c[0], dict):
            self.clip = parse_clip(c, ctx, f"{path}.clip")
        elif c is not None:
            self.clip_ids = [c] if isinstance(c, str) else list(c)

    @staticmethod
    def _loop(ids, lines, ctx, path):
        """Join lines end to end into one closed outline."""
        ids = [ids] if isinstance(ids, str) else ids
        table = {l.id: l for l in lines if l.id}
        chains = []
        for i in ids:
            if i not in table:
                raise DrawError(path, f"no line in this layer has the id '{i}'{suggest(i, table)}")
            for s in table[i].subs:
                chains.append(s)
        if len(chains) == 1 or all(c.closed for c in chains):
            return [curves.Sub(c.bez, True) for c in chains]

        def trace(order_free):
            left = [c.bez for c in chains]
            best = None
            for flip in (False, True):
                rest = list(left)
                cur = rest.pop(0)
                cur = cur[::-1, ::-1] if flip else cur
                out, cost = [cur], 0.0
                while rest:
                    end = out[-1][-1, 3]
                    cand = range(len(rest)) if order_free else (0,)
                    d, k, rev = min((float(np.hypot(*(end - (b[-1, 3] if r else b[0, 0])))), j, r)
                                    for j in cand for b in (rest[j],) for r in (False, True))
                    nxt = rest.pop(k)
                    out.append(nxt[::-1, ::-1] if rev else nxt)
                    cost += d
                worst = cost + float(np.hypot(*(out[-1][-1, 3] - out[0][0, 0])))
                if best is None or worst < best[0]:
                    best = (worst, out)
            return best
        a, b = trace(False), trace(True)
        cost, seq = a if a[0] <= b[0] * 1.2 + 1e-6 else b
        segs = []
        for q, nxt in zip(seq, seq[1:] + seq[:1]):
            segs.append(q)
            p0, p1 = q[-1, 3], nxt[0, 0]
            if np.hypot(*(p1 - p0)) > 1e-6:
                segs.append(np.array([[p0, p0 + (p1 - p0) / 3, p0 + (p1 - p0) * 2 / 3, p1]]))
        s = curves.Sub(np.concatenate(segs), True)
        x, y, w, h = bounds([s])
        if cost > 0.15 * (w + h) and len(chains) > 2:  # two facing contours (a neck, a sleeve) are fine
            ctx.warn(path, f"these lines do not meet end to end (total gap {cost:.0f}); straight edges bridge the gaps")
        return [s]


def parse_clip(v, ctx, path):
    if isinstance(v, list):  # several shapes: whatever is inside any of them
        return curves.Union(parse_clip(c, ctx, f"{path}[{i}]") for i, c in enumerate(v))
    check_keys(v, GEOMETRY | GEO_EXTRA, path)
    subs = build_all(v, ctx, path)
    for s in subs:
        s.closed = True
    return subs


# ------------------------------------------------------------------------------- images and panels
class Image:
    """A picture file or another drawing, placed on the page."""

    def __init__(self, ctx, path):
        self.path, self.page, self.file = path, None, None
        self.clip, self.border, self.background = None, None, None
        self.opacity, self.blend, self.blur, self.crop = 1.0, "normal", 0.0, None
        self.matrix = matrix.IDENTITY
        self.subs = None

    def source(self, obj, ctx, path, size=None):
        if ("src" in obj) == ("drawing" in obj):
            raise DrawError(path, "needs either 'src' (a file) or 'drawing' (an inline drawing)")
        n = int(num(obj.get("page", 1), f"{path}.page", 1)) - 1
        if "drawing" in obj:
            d = obj["drawing"]
            if not isinstance(d, dict):
                raise DrawError(f"{path}.drawing", "expected a drawing object")
            sub = ctx.child(errors=[], camera=None, show=frozenset(), hide=frozenset())
            self.page = Page({"size": size, **d} if size else d, sub, f"{path}.drawing.", inline=True)
            if sub.errors:
                raise DrawErrors(sub.errors)
        else:
            f = Path(str(obj["src"])).expanduser()
            f = f if f.is_absolute() else Path(ctx.base) / f
            if not f.exists():
                raise DrawError(f"{path}.src", f"file not found: {f}")
            if f.suffix.lower() in (".json", ".yaml", ".yml", ".py", ".jsonc"):
                f = f.resolve()
                if str(f) in ctx.stack:
                    raise DrawError(f"{path}.src", f"{f.name} contains itself")
                doc = Document(read_file(f), f.parent, f.stem, f, stack=ctx.stack)
                if n >= len(doc.pages):
                    raise DrawError(f"{path}.page", f"{f.name} has {len(doc.pages)} page(s)")
                self.page = doc.pages[n]
                ctx.warnings += [f"{f.name}: {w}" for w in doc.warnings]
            else:
                from PIL import Image as PIL, UnidentifiedImageError
                try:
                    with PIL.open(f) as im:
                        self.size = im.size
                        im.verify()
                except (UnidentifiedImageError, OSError, SyntaxError) as e:
                    raise DrawError(f"{path}.src", f"cannot read image {f.name}: {e}") from None
                self.file = str(f)
        if self.page:
            self.size = self.page.size

    def fit(self, mode, box):
        """Scale to fill (cover) or sit inside (contain) a box."""
        x, y, w, h = box
        W, H = self.size
        if mode == "none":
            return matrix.translate(x, y)
        if mode == "stretch":
            return (w / W, 0, 0, h / H, x, y)
        k = (max if mode == "cover" else min)(w / W, h / H)
        return (k, 0, 0, k, x + (w - W * k) / 2, y + (h - H * k) / 2)


def _scale(v, path):
    s = [v, v] if is_num(v) else nums(v, path, 2)
    if min(abs(num(x, path)) for x in s) < 1e-6:
        raise DrawError(path, "scale cannot be 0")
    return s


def _flip(v, path):
    v = choice(v, (None, False, "x", "y", "xy"), path)
    return (-1 if v and "x" in v else 1, -1 if v and "y" in v else 1)


def make_image(obj, ctx, path, panels):
    check_keys(obj, IMAGE_KEYS, path)
    im = Image(ctx, path)
    im.source(obj, ctx, path)
    if "crop" in obj:
        im.crop = nums(obj["crop"], f"{path}.crop", 4)
        if im.crop[2] <= 0 or im.crop[3] <= 0:
            raise DrawError(f"{path}.crop", "width and height must be positive")
    full = im.size
    if im.crop:
        im.size = im.crop[2:]
    pan = panel_box(obj, panels, path)
    place = "position" in obj or "scale" in obj or "size" in obj
    if "fit" in obj and not pan:
        raise DrawError(f"{path}.fit", "only works together with 'panel'")
    if pan and ("fit" in obj or not place):
        m = im.fit(choice(obj.get("fit", "cover"), ("cover", "contain", "stretch", "none"), f"{path}.fit"), pan["box"])
        if place:
            k, p = _scale(obj.get("scale", 1), f"{path}.scale"), nums(obj.get("position", [0, 0]), f"{path}.position", 2)
            cx, cy = pan["box"][0] + pan["box"][2] / 2, pan["box"][1] + pan["box"][3] / 2
            m = matrix.mul(matrix.translate(*p), matrix.mul(matrix.about(matrix.scale(*k), cx, cy), m))
    else:
        s = _scale(obj.get("scale", 1), f"{path}.scale")
        if "size" in obj:
            v = obj["size"]
            if not isinstance(v, list) or len(v) != 2 or all(x is None for x in v):
                raise DrawError(f"{path}.size", "expected [width, height]; one of them may be null to keep the proportions")
            w, h = (None if x is None else num(x, f"{path}.size", 0.01) for x in v)
            s = [(w if w is not None else h * im.size[0] / im.size[1]) / im.size[0], (h if h is not None else w * im.size[1] / im.size[0]) / im.size[1]]
        p = nums(obj.get("position", [0, 0]), f"{path}.position", 2)
        if pan:
            p = [p[0] + pan["box"][0], p[1] + pan["box"][1]]
        ax, ay = ANCHORS[choice(obj.get("anchor", "top-left"), ANCHORS, f"{path}.anchor")]
        m = matrix.mul(matrix.scale(*s), matrix.translate(-ax * im.size[0], -ay * im.size[1]))
        m = matrix.mul(matrix.translate(*p), matrix.mul(matrix.rotate(num(obj.get("rotate", 0), f"{path}.rotate")), m))
    fx, fy = _flip(obj.get("flip"), f"{path}.flip")
    if fx < 0 or fy < 0:
        m = matrix.mul(m, matrix.about(matrix.scale(fx, fy), im.size[0] / 2, im.size[1] / 2))
    if im.crop:
        im.clip_own = [curves.polyline(matrix.apply(m, [(0, 0), (im.size[0], 0), (im.size[0], im.size[1]), (0, im.size[1])]), True)]
        m = matrix.mul(m, matrix.translate(-im.crop[0], -im.crop[1]))
        im.size = full
    im.matrix = m
    im.clip = [parse_clip(obj["clip"], ctx, f"{path}.clip")] if "clip" in obj else []
    if im.crop:
        im.clip.append(im.clip_own)
    if pan:
        im.clip.append(pan["subs"])
    im.opacity = num(obj.get("opacity", 1), f"{path}.opacity", 0, 1)
    im.blend = choice(obj.get("blend", "normal"), native.BLENDS, f"{path}.blend")
    im.blur = num(obj.get("blur", 0), f"{path}.blur", 0)
    return im


def panel_box(obj, panels, path):
    p = obj.get("panel")
    if p is None:
        return None
    if p not in panels:
        raise DrawError(f"{path}.panel", f"no panel has the id '{p}'{suggest(p, panels)}")
    return panels[p]


def make_panel(obj, ctx, path, panels, cells, index):
    check_keys(obj, PANEL_KEYS, path)
    if "points" in obj:
        pts = obj["points"]
        if not isinstance(pts, list) or len(pts) < 3:
            raise DrawError(f"{path}.points", "expected at least 3 corners")
        subs = [curves.polyline([nums(p, f"{path}.points[{i}]", 2) for i, p in enumerate(pts)], True)]
        box = bounds(subs)
    else:
        if "box" in obj:
            box = nums(obj["box"], f"{path}.box", 4)
        elif index < len(cells):
            box = cells[index]
        else:
            raise DrawError(path, "needs a 'box' [x, y, w, h] or 'points'" + ("; the layout has too few cells" if cells else ""))
        if box[2] <= 0 or box[3] <= 0:
            raise DrawError(f"{path}.box", "width and height must be positive")
        subs = [curves.rect(*box)]
    pid = obj.get("id", f"panel{index + 1}")
    if pid in panels:
        raise DrawError(path, f"another panel already has the id '{pid}'")
    panels[pid] = {"box": box, "subs": subs, "slanted": "points" in obj}
    im = Image(ctx, path)
    im.subs = subs
    im.size = box[2:]
    im.opacity = num(obj.get("opacity", 1), f"{path}.opacity", 0, 1)
    if "background" in obj:
        im.background = Fill(obj["background"], ctx.palette, f"{path}.background")
    if "src" in obj or "drawing" in obj:
        im.source(obj, ctx, path, size=[box[2], box[3]])
        m = im.fit(choice(obj.get("fit", "cover"), ("cover", "contain", "stretch", "none"), f"{path}.fit"), box)
        k, p = _scale(obj.get("scale", 1), f"{path}.scale"), nums(obj.get("position", [0, 0]), f"{path}.position", 2)
        im.matrix = matrix.mul(matrix.translate(*p), matrix.mul(matrix.about(matrix.scale(*k), box[0] + box[2] / 2, box[1] + box[3] / 2), m))
    im.clip = [subs] if obj.get("clip", True) else []
    b = obj.get("border", {})
    b = {"thickness": b} if is_num(b) else b
    if b is not None and b is not False:
        b = {**{k: v for k, v in ctx.defaults.get("panel", {}).items()}, **b}
        check_keys(b, {"thickness", "fill", "wobble", "join"}, f"{path}.border")
        t = num(b.get("thickness", max(3, round(min(ctx.size) * 0.004))), f"{path}.border.thickness", 0)
        panels[pid]["border"] = t
        if t > 0:
            im.border = Line({"start": [0, 0], "end": [1, 1], "join": "miter", "barrier": False, **b, "thickness": t}, ctx, f"{path}.border", index)
            im.border.subs = subs
    return im


def layout_cells(v, size, path):
    """Rows of panels -> boxes. {"margin", "gutter", "rows": [{"height": 2, "cols": [1, 2]}, [1, 1, 1]]}"""
    if v is None:
        return []
    check_keys(v, {"margin", "gutter", "rows"}, path)
    W, H = size
    mg = v.get("margin", round(min(W, H) * 0.04))
    mx, my = (mg, mg) if is_num(mg) else nums(mg, f"{path}.margin", 2, 0)
    g = v.get("gutter", round(min(W, H) * 0.015))
    gx, gy = (g, g) if is_num(g) else nums(g, f"{path}.gutter", 2, 0)
    rows = []
    for i, r in enumerate(v.get("rows") or [[1]]):
        r = {"cols": r} if isinstance(r, list) else {"cols": [1] * int(r)} if is_num(r) else r
        check_keys(r, {"height", "cols"}, f"{path}.rows[{i}]")
        c = r.get("cols", [1])
        c = [1] * int(c) if is_num(c) else nums(c, f"{path}.rows[{i}].cols", len(c), 0.01)
        rows.append((num(r.get("height", 1), f"{path}.rows[{i}].height", 0.01), c))
    out, y = [], my
    free = H - 2 * my - gy * (len(rows) - 1)
    for h, cols in rows:
        rh = free * h / sum(r[0] for r in rows)
        x, fw = mx, W - 2 * mx - gx * (len(cols) - 1)
        for c in cols:
            cw = fw * c / sum(cols)
            if cw <= 0 or rh <= 0:
                raise DrawError(path, "margins and gutters leave no room for panels")
            out.append([round(x), round(y), round(x + cw) - round(x), round(y + rh) - round(y)])
            x += cw + gx
        y += rh + gy
    return out


# ------------------------------------------------------------------------------- layers
class Layer:
    def __init__(self, spec, ctx, path, root=None):
        self.path = path
        self.name = spec.get("name") or spec.get("id") or spec.get("use")
        self.matrix, self.opacity, self.blend, self.blur, self.clip = matrix.IDENTITY, 1.0, "normal", 0.0, None
        self.guide = bool(spec.get("guide", False))
        p = f"{path}." if path else ""
        if root is None:
            check_keys(spec, LAYER_KEYS, path)
            if "palette" in spec:
                ctx = ctx.child(palette={**ctx.palette, **spec["palette"]})
            if "camera" in spec:
                ctx = ctx.child(camera=Camera(spec["camera"], ctx.size, f"{p}camera"))
            o = nums(spec.get("origin", [0, 0]), f"{p}origin", 2)
            pos = nums(spec.get("position", o), f"{p}position", (2, 3))
            s = _scale(spec.get("scale", 1), f"{p}scale")
            if len(pos) == 3:  # a flat drawing standing in the scene: sized by its distance
                if ctx.camera is None:
                    raise DrawError(f"{p}position", "a 3D position needs a camera on the drawing or a layer around this one")
                k = ctx.camera.scale_at(pos) / num(spec.get("unit", 100), f"{p}unit", 1e-6)
                pos, s = ctx.camera.project(pos, f"{p}position").tolist(), [s[0] * k, s[1] * k]
                ctx = ctx if "camera" in spec else ctx.child(camera=None)
            elif "unit" in spec:
                raise DrawError(f"{p}unit", "only matters with a 3D position [x, y, z]")
            f = _flip(spec.get("flip"), f"{p}flip")
            m = matrix.mul(matrix.rotate(num(spec.get("rotate", 0), f"{p}rotate")), matrix.scale(s[0] * f[0], s[1] * f[1]))
            self.matrix = matrix.mul(matrix.translate(*pos), matrix.mul(m, matrix.translate(-o[0], -o[1])))
            self.opacity = num(spec.get("opacity", 1), f"{p}opacity", 0, 1)
            self.blend = choice(spec.get("blend", "normal"), native.BLENDS, f"{p}blend")
            self.blur = num(spec.get("blur", 0), f"{p}blur", 0)
            if "clip" in spec:
                self.clip = parse_clip(spec["clip"], ctx, f"{p}clip")
        self.gap = num(spec.get("gap", 4), f"{p}gap", 0)
        self.children, self.colors, self.solids, self.images, self.lines, self.texts, self.shapes = [], [], [], [], [], [], []
        if "use" in spec:
            self._use(spec, ctx, path)
        if "along" in spec:
            self.children += ctx.attempt(place_along, spec["along"], ctx, f"{p}along") or []
        for i, o, q in _items(spec, "layers", p):
            names = {o.get("name"), o.get("id"), o.get("use")} - {None}
            ctx.seen |= names
            if (o.get("hidden") and not names & ctx.show) or names & ctx.hide:
                continue
            l = ctx.attempt(Layer, o, ctx, q)
            if l:
                self.children.append(l)
        for i, o, q in _items(spec, "lines", p):
            l = ctx.attempt(lambda: Line(ctx.merged("line", o, q), ctx, q, i))
            if l:
                self.lines.append(l)
        for i, o, q in _items(spec, "colors", p):
            c = ctx.attempt(lambda: Color(ctx.merged("color", o, q), ctx, q, self.lines))
            if c:
                self.colors.append(c)
        ids = {c.id for c in self.colors if c.id}
        for c in self.colors:
            for i in c.clip_ids:
                if i not in ids:
                    ctx.errors.append(DrawError(f"{c.path}.clip", f"no colour in this layer has the id '{i}'{suggest(i, ids)}"))
        for i, o, q in _items(spec, "shapes", p):
            self.shapes += ctx.attempt(make_shape, o, ctx, q) or []
        for i, o, q in _items(spec, "solids", p):
            self.solids += ctx.attempt(lambda: solids.build(ctx.merged("solid", o, q), ctx, q)) or []
        self.solids.sort(key=lambda s: s[0])
        self.panels = {} if root is None else root.panels
        cells = layout_cells(spec.get("layout"), ctx.size, f"{p}layout") if root is not None else []
        shown = 0
        for i, o, q in _items(spec, "panels", p):
            im = ctx.attempt(make_panel, o, ctx, q, self.panels, cells, shown)
            shown += "box" not in o and "points" not in o
            if im:
                self.images.append(im)
        for i, o, q in _items(spec, "images", p):
            im = ctx.attempt(make_image, o, ctx, q, self.panels)
            if im:
                self.images.append(im)
        if root is None:
            for i, o, q in _items(spec, "text", p):
                t = ctx.attempt(make_text, o, ctx, q, self.panels)
                if t:
                    self.texts.append(t)

    def _use(self, spec, ctx, path):
        n = spec["use"]
        if n not in ctx.symbols:
            raise DrawError(f"{path}.use", f"unknown symbol '{n}'{suggest(n, ctx.symbols) or '; symbols: ' + (', '.join(ctx.symbols) or 'none')}")
        if n in ctx.using:
            raise DrawError(f"{path}.use", f"symbol '{n}' uses itself")
        body, base = ctx.symbols[n]
        if not isinstance(body, dict):
            raise DrawError(f"symbols.{n}", "expected a layer object")
        lists = {}
        for k in ("show", "hide"):
            v = spec.get(k, [])
            lists[k] = frozenset([v] if isinstance(v, str) else v)
        # the placement's palette wins over the symbol's own one
        pal = {**body.get("palette", {}), **ctx.palette} if "palette" in body and "palette" in spec else None
        sub = ctx.child(base=base, using=(*ctx.using, n), show=ctx.show | lists["show"], hide=ctx.hide | lists["hide"], seen=set())
        if pal:
            sub.palette = {**ctx.palette, **body["palette"], **spec["palette"]}
            body = {k: v for k, v in body.items() if k != "palette"}
        self.children.append(Layer(body, sub, f"symbols.{n}"))
        for k, v in lists.items():
            for name in v - sub.seen:
                raise DrawError(f"{path}.{k}", f"symbol '{n}' has no layer named '{name}'{suggest(name, sub.seen)}")

    def walk(self):
        yield self
        for c in self.children + self.shapes:
            yield from c.walk()


def make_shape(o, ctx, path):
    """An inked object in one entry: fill, clipped shading, outline, details. Becomes one small layer per copy."""
    o = ctx.merged("shape", o, path)
    check_keys(o, SHAPE_KEYS, path)
    geo = {k: v for k, v in o.items() if k in GEOMETRY | GEO_EXTRA and k not in ("repeat", "scatter")}
    if not {"rect", "ellipse", "circle", "ring", "polygon"} & set(geo):
        geo["closed"] = True
    shade = o.get("shade", [])
    shade = [shade] if isinstance(shade, dict) else shade
    details = o.get("lines", [])
    for k, v in (("shade", shade), ("lines", details)):
        if not isinstance(v, list) or any(not isinstance(x, dict) for x in v):
            raise DrawError(f"{path}.{k}", "expected a list of objects")
    for i, s in enumerate(shade):
        if "clip" in s or "at" in s or "inside" in s:
            raise DrawError(f"{path}.shade[{i}]", "is always clipped to its own shape; give it a shape (points, ellipse, ...) or \"all\": true")
    line = o.get("line", {})
    line = None if line is False or line == 0 else {} if line is True else {"thickness": line} if is_num(line) or isinstance(line, list) else line
    if line is not None:
        check_keys(line, {"thickness", "fill", "ends", "blur", "opacity", "blend", "join", "dash", "dash_offset", "wobble", "outline", "style", "depth"}, f"{path}.line")
    fills = o.get("fills", [o.get("fill", "none")])
    if not isinstance(fills, list) or not fills:
        raise DrawError(f"{path}.fills", "expected a list of fills; copies take them in turn")
    rng = np.random.default_rng(7)
    out = []
    for n, copy in enumerate(copies(o, ctx, path)):
        fill = fills[int(rng.integers(len(fills))) if "scatter" in o else n % len(fills)]
        spec = {**{k: o[k] for k in ("opacity", "blend", "blur", "clip") if k in o}, "name": o.get("id"),
                "colors": [{**geo, "id": "_base", "fill": fill},
                           *({**s, "clip": "_base"} for s in shade)],
                "lines": [*([{**geo, **line}] if line is not None else []), *details]}
        sub = ctx.child(copy=copy, errors=[], defaults={**ctx.defaults, "color": {}})
        l = sub.attempt(Layer, spec, sub, path)
        first = 0 if line is None else 1

        def fix(q):
            q = re.sub(re.escape(path) + r"\.colors\[0\]( \(_base\))?", lambda _: path, q)
            q = re.sub(re.escape(path) + r"\.colors\[(\d+)\]", lambda m: f"{path}.shade[{int(m[1]) - 1}]", q)
            return re.sub(re.escape(path) + r"\.lines\[(\d+)\]", lambda m: f"{path}.line" if int(m[1]) < first else f"{path}.lines[{int(m[1]) - first}]", q)
        if sub.errors:
            ctx.errors += [DrawError(fix(e.path), e.msg) for e in sub.errors][:1 if n else None]
            return out
        for x in l.colors + l.lines:
            x.path = fix(x.path)
        l.is_shape = True
        out.append(l)
    return out


def place_along(v, ctx, path):
    """Put symbols one after another along a curve, turned to follow it."""
    check_keys(v, ALONG_KEYS, path)
    geo = {k: x for k, x in v.items() if k in (GEOMETRY | GEO_EXTRA) - {"count", "from", "to"}}
    subs = build_all(geo, ctx, path)
    use = v.get("use")
    use = [use] if isinstance(use, str) else use
    if not isinstance(use, list) or not use or any(not isinstance(u, str) for u in use):
        raise DrawError(f"{path}.use", "expected the name of a symbol, or a list of names to go through in turn")
    if not subs:
        return []
    p = curves.flatten(subs[0], 0.25)
    if subs[0].closed:
        p = np.concatenate([p, p[:1]])
    at = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    total = float(at[-1])
    a, b = (num(v.get(k, d), f"{path}.{k}", 0, 1) * total for k, d in (("from", 0), ("to", 1)))
    s0, s1 = (v["scale"],) * 2 if is_num(v.get("scale")) else nums(v.get("scale", [1, 1]), f"{path}.scale", 2, 1e-6)
    if "count" in v:
        n = int(num(v["count"], f"{path}.count", 1, 5000))
        spots = np.linspace(a, b, n + 1)[:-1] if subs[0].closed and b - a >= total - 1e-6 else np.linspace(a, b, n) if n > 1 else [(a + b) / 2]
    else:
        gap = num(v.get("spacing", 50), f"{path}.spacing", 0.5)
        spots, d = [], a
        while d <= b + 1e-6 and len(spots) < 5000:  # spacing grows with the scale
            spots.append(d)
            d += gap * (s0 + (s1 - s0) * (d / total if total else 0))
    shift = v.get("shift", 0)
    shift = [shift] if is_num(shift) else nums(shift, f"{path}.shift", max(1, len(shift)) if isinstance(shift, list) else 1)
    turn = v.get("turn", True)
    xy = lambda d: np.array([np.interp(d, at, p[:, 0]), np.interp(d, at, p[:, 1])])  # noqa: E731
    out = []
    for i, d in enumerate(spots):
        e = total * 0.004 + 0.5
        t = xy(min(d + e, total)) - xy(max(d - e, 0))
        t = t / max(float(np.hypot(*t)), 1e-9)
        s = s0 + (s1 - s0) * (d / total if total else 0)
        q = xy(d) + np.array([-t[1], t[0]]) * shift[i % len(shift)] * s
        out.append(Layer({"use": use[i % len(use)], "position": q.tolist(), "scale": s,
                          "rotate": float(np.degrees(np.arctan2(t[1], t[0]))) if turn else 0}, ctx, f"{path}.use[{i % len(use)}]"))
    return out


def make_text(o, ctx, path, panels):
    o = ctx.merged("text", o, path)
    pan = panel_box(o, panels, path)
    if pan and "position" in o:
        o = {**o, "position": [o["position"][0] + pan["box"][0], o["position"][1] + pan["box"][1]]}
    t = Text(o, ctx, path)
    if t.type.missing:
        ctx.warn(path, f"no installed font has the characters {''.join(sorted(t.type.missing))!r}")
    if t.wrap_width and t.type.longest_word() > t.wrap_width + 1:
        ctx.warn(path, "a word is wider than the text's width")
    return t


def _shift(v, dx, dy):
    """Move a bubble's tail(s) by the panel's corner."""
    if isinstance(v, dict):
        return {**v, "to": _shift(v["to"], dx, dy)} if "to" in v else v
    if isinstance(v, list) and len(v) == 2 and all(is_num(x) for x in v):
        return [v[0] + dx, v[1] + dy]
    return [_shift(x, dx, dy) for x in v] if isinstance(v, list) else v


def make_bubble(o, ctx, path, panels, i):
    o = ctx.merged("bubble", o, path)
    pan = panel_box(o, panels, path)
    if pan:
        x, y = pan["box"][:2]
        o = dict(o)
        for k in ("position", "tail"):
            if k in o:
                o[k] = _shift(o[k], x, y)
    frame = None
    if pan:
        subs = pan["subs"]
        poly = curves.flatten(subs[0]) if pan.get("slanted") else None
        frame = Frame(pan["box"], poly, pan.get("border", 0) / 2)
    b = Bubble(o, ctx, path, i, frame)
    for w in b.warnings:
        ctx.warn(path, w)
    if b.type.missing:
        ctx.warn(path, f"no installed font has the characters {''.join(sorted(b.type.missing))!r}")
    return b


class Page:
    def __init__(self, spec, ctx, path="", inline=False):
        check_keys(spec, PAGE_KEYS | ({"output"} if not inline else set()), path.rstrip("."))
        ctx.share(spec, path)
        self.path, self.name, self.warnings = path, spec.get("title") or spec.get("name"), ctx.warnings
        s = spec.get("size")
        if s is None:
            raise DrawError(f"{path}size", "is missing. Start the file with the image size, e.g. \"size\": [1600, 2400] (or: "
                                           + ", ".join(SIZES) + ")")
        if isinstance(s, str):
            s = SIZES[choice(s, SIZES, f"{path}size")]
        self.size = tuple(nums(s, f"{path}size", 2, 1))
        if max(self.size) > 30000:
            raise DrawError(f"{path}size", "must be at most 30000 pixels per side")
        ctx.size = self.size
        if "font_size" in spec or not inline:
            ctx.font_size = num(spec.get("font_size", max(9.0, round(min(self.size) * 0.0225, 1))), f"{path}font_size", 1)
        self.font_size = ctx.font_size
        self.background = Fill(spec.get("background", "none" if inline else "#fff"), ctx.palette, f"{path}background")
        if "camera" in spec:
            ctx.camera = Camera(spec["camera"], self.size, f"{path}camera")
        self.panels = {}
        self.root = Layer(spec, ctx, path.rstrip("."), root=self)
        self.bubbles, self.texts = [], []
        for i, o, q in _items(spec, "bubbles", path):
            b = ctx.attempt(make_bubble, o, ctx, q, self.panels, i)
            if b:
                self.bubbles.append(b)
        for i, o, q in _items(spec, "text", path):
            t = ctx.attempt(make_text, o, ctx, q, self.panels)
            if t:
                self.texts.append(t)
        if not ctx.errors:
            ctx.attempt(groups, self.bubbles)
        self.ctx = ctx
        self._check()

    def _check(self):
        """Things that are legal but almost certainly not wanted."""
        W, H = self.size
        for b in self.bubbles:
            x, y, r, d = b.visible()
            w, h = r - x, d - y
            if x < -0.5 or y < -0.5 or r > W + 0.5 or d > H + 0.5:
                self.ctx.warn(b.path, f"runs off the page: it covers x {x:.0f}..{x + w:.0f}, y {y:.0f}..{y + h:.0f} of {W:.0f}x{H:.0f}")
        for i, a in enumerate(self.bubbles):
            for b in self.bubbles[i + 1:]:
                if a.id in b.joins or b.id in a.joins or "none" in (a.kind, b.kind):
                    continue
                p, q = a.visible(), b.visible()
                ox, oy = min(p[2], q[2]) - max(p[0], q[0]), min(p[3], q[3]) - max(p[1], q[1])
                if ox > 0 and oy > 0 and ox * oy > 0.06 * 4 * min(a.hw * a.hh, b.hw * b.hh):
                    self.ctx.warn(b.path, f"overlaps {a.path}; move one, or \"join\" them if the same person is speaking")
        for t in self.texts:
            x, y, w, h = t.box
            if not t.warp and (x < -1 or y < -1 or x + w > W + 1 or y + h > H + 1):
                self.ctx.warn(t.path, f"runs off the page: it covers x {x:.0f}..{x + w:.0f}, y {y:.0f}..{y + h:.0f} of {W:.0f}x{H:.0f}")


class Document:
    def __init__(self, spec, base, name="drawing", file=None, stack=()):
        if not isinstance(spec, dict):
            raise DrawErrors([DrawError(name, "the top level of a drawing must be an object {...}")])
        self.name, self.spec, self.file = name, spec, file
        self.output = spec.get("output")
        self.warnings, self.pages, errors = [], [], []
        stack = (*stack, str(file)) if file else stack
        shared = {k: v for k, v in spec.items() if k in SHARED | {"include"}}
        many = spec.get("pages")
        try:
            check_keys(spec, DOC_KEYS, "")
            if many is not None:
                if not isinstance(many, list) or not many:
                    raise DrawError("pages", "expected a list of pages")
                common = {k: v for k, v in spec.items() if k in {"size", "background", "layout", "font_size", "gap"}}
                extra = set(spec) & (CONTENT | {"bubbles", "camera"})
                if extra:
                    raise DrawError("", f"a file with 'pages' cannot also have top-level {', '.join(sorted(extra))}; put them in a page")
                todo = []
                for i, p in enumerate(many):
                    if isinstance(p, str):
                        f = Path(p) if os.path.isabs(p) else Path(base) / p
                        todo.append((read_file(f), f"pages[{i}] ({p}).", f.parent, True))
                    else:
                        todo.append((p, f"pages[{i}].", base, False))
            else:
                common, shared, todo = {}, {}, [(spec, "", base, False)]
        except DrawError as e:
            raise DrawErrors([e]) from None
        for p, path, b, own in todo:
            ctx = Ctx(b, stack=stack)
            try:
                if shared:
                    ctx.base = str(base)
                    ctx.share(shared, "")
                    ctx.base = str(b)
                self.pages.append(Page({**common, **p} if isinstance(p, dict) else p, ctx, path))
            except DrawError as e:
                errors.append(e)
            except DrawErrors as e:
                errors += e.errors
            errors += ctx.errors
            self.warnings += ctx.warnings
        if errors:
            raise DrawErrors(errors)
