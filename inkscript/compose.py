"""The compositor. Order inside a layer: child layers, colours, solids, panels and images, lines, text.
On a page, bubbles are drawn above all artwork and text above the bubbles."""
from __future__ import annotations

import math
import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import curves, matrix, native
from .color import Fill
from .sections import Sections

FULL = matrix.IDENTITY


class Canvas:
    """A rendered page: premultiplied float RGBA in ``buf``."""

    def __init__(self, buf, warnings, scale):
        self.buf, self.warnings, self.scale = buf, warnings, scale

    def array(self):
        return native.to8(self.buf)

    def image(self, alpha=None):
        from PIL import Image
        a = self.array()
        if alpha is None:
            alpha = bool((a[..., 3] < 255).any())
        return Image.fromarray(a if alpha else np.ascontiguousarray(a[..., :3]))


class _Job:
    """State shared by everything drawn into one page buffer."""

    def __init__(self, canvas, frame=None, guides=False, warnings=None):
        self.canvas, self.frame, self.guides = canvas, frame, guides
        self.warnings = [] if warnings is None else warnings
        self.painted = False  # something is already on the page below the current layer

    def warn(self, path, msg):
        s = f"{path}: {msg}"
        if s not in self.warnings:
            self.warnings.append(s)


def _mask_of(subs, m, canvas, pad=0.0):
    """Mask and box of closed sub-paths in pixels (even-odd is not needed: outlines are unions)."""
    polys = [curves.flatten(curves.Sub(matrix.apply(m, s.bez), True)) for s in subs]
    if not polys:
        return None, None
    a = np.concatenate(polys)
    lo = np.floor(np.maximum(a.min(0) - pad - 1, -pad - 1)).astype(int)
    hi = np.ceil(np.minimum(a.max(0) + pad + 1, [canvas[0] + pad + 1, canvas[1] + pad + 1])).astype(int)
    if (hi <= lo).any():
        return None, None
    box = (int(lo[0]), int(lo[1]), int(hi[0] - lo[0]), int(hi[1] - lo[1]))
    return native.fill(polys, box, evenodd=len(polys) > 1), box


def _clip_full(clip, m, canvas):
    """Canvas-sized mask of a clip: one shape, or the union of several."""
    if not isinstance(clip, curves.Union):
        return _full(*_mask_of(clip, m, canvas), canvas)
    out = np.zeros((canvas[1], canvas[0]), np.float32)
    for subs in clip:
        np.maximum(out, _clip_full(subs, m, canvas), out)
    return out


def _full(mask, box, canvas):
    """Spread a boxed mask over the whole canvas."""
    out = np.zeros((canvas[1], canvas[0]), np.float32)
    if mask is not None:
        x, y, w, h = box
        x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, canvas[0]), min(y + h, canvas[1])
        if x1 > x0 and y1 > y0:
            out[y0:y1, x0:x1] = mask[y0 - y:y1 - y, x0 - x:x1 - x]
    return out


def _cut(mask, box, full):
    """Multiply a boxed mask by a canvas-sized one."""
    x, y, w, h = box
    H, W = full.shape
    x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, W), min(y + h, H)
    if x1 <= x0 or y1 <= y0:
        return None, None
    return np.ascontiguousarray(mask[y0 - y:y1 - y, x0 - x:x1 - x] * full[y0:y1, x0:x1]), (x0, y0, x1 - x0, y1 - y0)


def _local_box(box, m):
    x, y, w, h = box
    q = matrix.apply(matrix.invert(m), [(x, y), (x + w, y), (x + w, y + h), (x, y + h)])
    lo, hi = q.min(0), q.max(0)
    return (lo[0], lo[1], hi[0] - lo[0], hi[1] - lo[1])


# ------------------------------------------------------------------------------- colours
def _tight(mask, box):
    ys, xs = np.flatnonzero(mask.max(1) > 0.01), np.flatnonzero(mask.max(0) > 0.01)
    if not len(ys):
        return box
    return (box[0] + int(xs[0]), box[1] + int(ys[0]), int(xs[-1] - xs[0]) + 1, int(ys[-1] - ys[0]) + 1)


def draw_colors(buf, layer, m, job):
    canvas = job.canvas
    maps, taken, keep = {}, {}, {}
    wanted = {i for c in layer.colors for i in c.clip_ids}
    fades = [l for l in layer.lines if l.invisible and l.blur > 0]
    last = max((i for i, c in enumerate(layer.colors) if c.seeds), default=-1)
    k = matrix.factor(m)

    def sections(gap):
        if gap not in maps:
            maps[gap] = Sections(layer, m, canvas, gap, job.frame)
        return maps[gap]
    for i, c in enumerate(layer.colors):
        gap = layer.gap if c.gap is None else c.gap
        if c.seeds:
            sec = sections(gap)
            mask, box, keys, notes = sec.mask(c.seeds)
            for n in notes:
                job.warn(c.path, n)
            for key in keys:
                if (gap, key) in taken and not c.clip_ids and c.fill.kind == "solid" and c.opacity == 1 and c.blend == "normal" and c.fill.color[3] == 1:
                    job.warn(c.path, f"fills the same section as {taken[gap, key]}. If they should differ, the lines between them "
                                     "leave an opening: close it or raise 'gap' (see `inkscript inspect`)")
                taken.setdefault((gap, key), c.path)
            if job.painted and mask is not None and _sides(mask, box, canvas) >= 3:
                job.warn(c.path, "spilled out to the page edges, so the section under 'at' is not closed. Join the ends of its lines "
                                 "(a line with thickness 0 closes a shape invisibly), raise 'gap', or use 'inside'")
            if mask is None:
                if canvas_has(c.seeds, m, canvas):
                    job.warn(c.path, "found no section to fill")
                continue
        elif c.subs == "all":
            box = (0, 0, *canvas)
            mask = np.ones((canvas[1], canvas[0]), np.float32)
        else:
            mask, box = _mask_of(c.subs, m, canvas, 3 * c.blur * k)
            if mask is None:
                continue
        area = _tight(mask, box) if c.fill.kind != "solid" and c.seeds else box
        if c.subs is not None and c.subs != "all":
            from .lines import bounds
            local = bounds(c.subs)
        else:
            local = _local_box(area, m)
        if c.blur > 0:
            if c.seeds:  # leave room for the soft edge
                p = int(math.ceil(3 * c.blur * k))
                mask, box = np.pad(mask, p), (box[0] - p, box[1] - p, box[2] + 2 * p, box[3] + 2 * p)
            native.blur(mask, c.blur * k)
        if c.clip is not None:
            mask, box = _cut(mask, box, _clip_full(c.clip, m, canvas))
        for cid in c.clip_ids:
            if mask is None:
                break
            if cid not in keep:
                job.warn(c.path, f"is clipped to '{cid}', which is drawn later or is empty; put '{cid}' first")
                mask = None
                break
            mask, box = _cut(mask, box, keep[cid])
        if c.id in wanted:
            full = _full(mask, box, canvas)
            keep[c.id] = np.maximum(keep[c.id], full) if c.id in keep else full
        if mask is not None:
            pnt, lut = c.fill.paint(local, m)
            native.paint(buf, mask, box, pnt, lut, c.opacity, c.blend)
        if i == last and fades:
            for l in fades:
                _fade(buf, l, sections(layer.gap), m, job)
    if fades and last < 0:
        job.warn(fades[0].path, "a fade line only affects colours placed with 'at' in the same layer, and there are none")


def _sides(mask, box, canvas):
    """How many edges of the page a mask runs along (at least a third of each)."""
    x, y, w, h = box
    n = 0
    for at_edge, strip, full in ((x <= 0, mask[:, max(0, -x)], canvas[1]), (y <= 0, mask[max(0, -y)], canvas[0]),
                                 (x + w >= canvas[0], mask[:, min(w, canvas[0] - x) - 1], canvas[1]),
                                 (y + h >= canvas[1], mask[min(h, canvas[1] - y) - 1], canvas[0])):
        n += bool(at_edge and strip.sum() > full / 3)
    return n


def canvas_has(seeds, m, canvas):
    q = matrix.apply(m, np.array(seeds))
    return bool(((q >= 0) & (q < canvas)).all(1).any())


def _fade(buf, line, sec, m, job):
    """Blend the sections on both sides of an invisible line, without bleeding past any other line."""
    sigma = line.blur * matrix.factor(m)
    W, H = job.canvas
    for p, closed in line.polylines(m):
        lo = np.maximum(np.floor(p.min(0) - 6 * sigma - 3), 0).astype(int)
        hi = np.minimum(np.ceil(p.max(0) + 6 * sigma + 3), [W, H]).astype(int)
        if (hi <= lo).any():
            continue
        box = (int(lo[0]), int(lo[1]), int(hi[0] - lo[0]), int(hi[1] - lo[1]))
        # which sections face each other across the line; where it pokes out past the ink, both sides are the same one
        q = curves.resample(p, max(2.0, sigma / 4))
        t = np.gradient(q, axis=0) if len(q) > 1 else np.zeros_like(q)
        t /= np.maximum(np.hypot(*t.T), 1e-9)[:, None]
        n = np.stack([-t[:, 1], t[:, 0]], 1)
        x, y, w, h = sec.crop

        def label(u, v):
            a, b = math.floor((u - x) * sec.ss), math.floor((v - y) * sec.ss)
            if 0 <= a < w * sec.ss and 0 <= b < h * sec.ss:
                return int(sec.labels[b, a])
            return sec.outer if 0 <= u < W and 0 <= v < H else 0

        count = {}
        for l, r in zip(q - 2 * n, q + 2 * n):
            pair = tuple(sorted((label(*l), label(*r))))
            if pair[0] and pair[0] != pair[1]:
                count[pair] = count.get(pair, 0) + 1
        groups = []  # pairs that share a section blend together, others stay apart
        for pair, c in count.items():
            if c >= max(2, 0.04 * len(q)):
                joined = [g for g in groups if g & set(pair)]
                groups = [g for g in groups if g not in joined] + [set(pair).union(*joined)]
        if not groups:
            if (p < 0).any() or (p >= [W, H]).any():  # cropped by the page: nothing to blend in the visible part
                continue
            job.warn(line.path, "this fade line does not separate two sections, so it has nothing to blend; "
                                "make both its ends touch other lines")
            continue
        band = native.stroke([(p, np.full(len(p), 4.6 * sigma), closed, 1, 1)], box)
        native.blur(band, 0.45 * sigma)
        for group in groups:
            zone = np.zeros((box[3], box[2]), np.float32)
            for L in group:
                zone = np.maximum(zone, native.label_mask(sec.labels, sec.ss, L, (box[0] - x, box[1] - y, box[2], box[3])))
                if L == sec.outer:
                    yy, xx = np.mgrid[box[1]:box[1] + box[3], box[0]:box[0] + box[2]]
                    zone[(xx < x) | (yy < y) | (xx >= x + w) | (yy >= y + h)] = 1
            src = np.ascontiguousarray(buf[box[1]:box[1] + box[3], box[0]:box[0] + box[2]])
            soft = np.concatenate([src, np.ones_like(src[..., :1])], 2) * zone[..., None]
            soft = native.blur(np.ascontiguousarray(soft), sigma)
            soft = soft[..., :4] / np.maximum(soft[..., 4:], 1e-4)
            mix = (band * zone)[..., None]
            buf[box[1]:box[1] + box[3], box[0]:box[0] + box[2]] = src * (1 - mix) + soft * mix


# ------------------------------------------------------------------------------- everything else
def draw_solids(buf, layer, m, job):
    dark = Fill("#000")
    k = matrix.factor(m)
    for _, faces in layer.solids:
        for f in faces:
            subs = [curves.polyline(f.points, True)]
            mask, box = _mask_of(subs, m, job.canvas, 3 * f.blur * k)
            if mask is None:
                continue
            if f.blur:
                native.blur(mask, f.blur * k)
            a, b = f.points.min(0), f.points.max(0)
            local = (*a, *(b - a))
            pnt, lut = f.fill.paint(local, m)
            native.paint(buf, mask, box, pnt, lut, f.opacity)
            if f.dark > 0:
                native.paint(buf, mask, box, dark.paint(local, m)[0], None, f.dark * f.opacity)
            if f.line and f.line[0] > 0:
                p = matrix.apply(m, f.points)
                w = f.line[0] * k * np.max(f.weight)
                s = native.stroke([(p, np.full(len(p), f.line[0] * k) * f.weight, True, 0, 0)], (box[0] - int(w * 2) - 2, box[1] - int(w * 2) - 2,
                                                                          box[2] + 2 * int(w * 2) + 4, box[3] + 2 * int(w * 2) + 4), 0)
                pnt, lut = f.line[1].paint(local, m)
                native.paint(buf, s, (box[0] - int(w * 2) - 2, box[1] - int(w * 2) - 2, s.shape[1], s.shape[0]), pnt, lut, f.opacity)


def draw_line(buf, l, m, job):
    if l.invisible or not l.subs:
        return
    local = l.bbox()
    passes = []
    if l.outline and l.outline[0] > 0:
        passes.append((l.outline[1], l.outline[0] * matrix.factor(m)))
    if l.fill.visible or any(e["fill"] for e in l.ends):
        passes.append((l.fill, 0.0))
    for fill, grow in passes:
        for own, mask, box in l.masks(m, job.canvas, grow):
            pnt, lut = (fill if grow else own or fill).paint(local, m)
            native.paint(buf, mask, box, pnt, lut, l.opacity, l.blend)


def _file_pixels(im):
    from PIL import Image as PIL
    with PIL.open(im.file) as f:
        f = f.convert("RGBA")
        k = matrix.factor(im.full)
        if k < 0.75:  # shrink with a proper filter first; sampling handles the rest
            f = f.resize((max(1, round(f.width * k)), max(1, round(f.height * k))), PIL.LANCZOS, reducing_gap=3)
        a = np.asarray(f, np.float32) / 255
    a = a.copy()
    a[..., :3] *= a[..., 3:]
    return a


def _render_image(im, m, job):
    """(pixels, corner) of a placed image, already cut to its clips."""
    W, H = job.canvas
    im_full = matrix.mul(m, im.matrix)
    w, h = im.size
    q = matrix.apply(im_full, [(0, 0), (w, 0), (w, h), (0, h)])
    pad = 3 * im.blur * matrix.factor(m)
    lo, hi = np.floor(q.min(0) + 1e-6 - pad).astype(int), np.ceil(q.max(0) - 1e-6 + pad).astype(int)
    clip = None
    for c in im.clip:
        f = _clip_full(c, m, job.canvas)
        clip = f if clip is None else clip * f
    out = None
    if im.page:
        # Drawn at final size, straight through the transform, so lines and lettering stay sharp.
        size = (int(hi[0] - lo[0]), int(hi[1] - lo[1]))
        mm = matrix.mul(matrix.translate(-lo[0], -lo[1]), im_full)
        if size[0] * size[1] > 2.5e8:
            job.warn(im.path, "is far too large at this scale and was skipped")
            return None
        if (hi <= 0).any() or lo[0] >= W or lo[1] >= H:
            return None
        frame = None if matrix.is_plain(mm) and np.allclose(q.min(0), lo, atol=0.51) and pad == 0 else matrix.apply(mm, [(0, 0), (w, 0), (w, h), (0, h)])
        out = _page_buffer(im.page, mm, size, frame, job)
        at = lo
    else:
        class V:
            file, full = im.file, im_full
        src = _file_pixels(V)
        a = np.maximum(lo, 0)
        b = np.minimum(hi, [W, H])
        if (b <= a).any():
            return None
        to_src = matrix.mul(matrix.scale(src.shape[1] / w, src.shape[0] / h), matrix.invert(im_full))
        out = native.sample(src, to_src, (int(a[0]), int(a[1]), int(b[0] - a[0]), int(b[1] - a[1])))
        at = a
    if im.blur > 0:
        native.blur(out, im.blur * matrix.factor(m))
    if clip is not None:
        x, y = int(at[0]), int(at[1])
        x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + out.shape[1], W), min(y + out.shape[0], H)
        if x1 <= x0 or y1 <= y0:
            return None
        out = np.ascontiguousarray(out[y0 - y:y1 - y, x0 - x:x1 - x])
        return out, (x0, y0), np.ascontiguousarray(clip[y0:y1, x0:x1])
    return out, (int(at[0]), int(at[1])), None


def draw_images(buf, layer, m, job):
    todo = [im for im in layer.images if im.page or im.file]
    if len(todo) > 1:  # panels are independent of each other: render them side by side
        with ThreadPoolExecutor(min(len(todo), os.cpu_count() or 4, 8)) as ex:
            done = dict(zip(map(id, todo), ex.map(lambda im: _render_image(im, m, job), todo)))
    else:
        done = {id(im): _render_image(im, m, job) for im in todo}
    for im in layer.images:
        if im.background is not None and im.subs:
            from .lines import bounds
            mask, box = _mask_of(im.subs, m, job.canvas)
            if mask is not None:
                pnt, lut = im.background.paint(bounds(im.subs), m)
                native.paint(buf, mask, box, pnt, lut, im.opacity)
        r = done.get(id(im))
        if r:
            native.composite(buf, r[0], r[1], r[2], im.opacity, im.blend)
        if im.border:
            draw_line(buf, im.border, m, job)


def draw_layer(buf, layer, m, job):
    if layer.guide and not job.guides:
        return
    m = matrix.mul(m, layer.matrix)
    fades = any(l.invisible and l.blur > 0 for l in layer.lines)
    apart = layer.opacity < 1 or layer.blend != "normal" or layer.blur > 0 or layer.clip is not None or fades
    out = np.zeros_like(buf) if apart else buf
    for c in layer.children:
        draw_layer(out, c, m, job)
    draw_colors(out, layer, m, job)
    draw_solids(out, layer, m, job)
    draw_images(out, layer, m, job)
    for s in layer.shapes:
        draw_layer(out, s, m, job)
    for l in layer.lines:
        draw_line(out, l, m, job)
    for t in layer.texts:
        t.draw(out, m)
    job.painted = job.painted or bool(layer.colors or layer.lines or layer.solids or layer.images or layer.texts)
    if apart:
        if layer.blur > 0:
            native.blur(out, layer.blur * matrix.factor(m))
        mask = _clip_full(layer.clip, m, job.canvas) if layer.clip is not None else None
        native.composite(buf, out, (0, 0), mask, layer.opacity, layer.blend)


def _page_buffer(page, m, size, frame, job, bubbles=True):
    """Render a page through transform ``m`` into a fresh buffer of ``size`` pixels."""
    from . import bubbles as bub
    buf = np.zeros((size[1], size[0], 4), np.float32)
    inner = _Job(size, frame, job.guides, job.warnings)
    W, H = page.size
    pnt, lut = page.background.paint((0, 0, W, H), m)
    if page.background.visible:
        native.paint(buf, np.ones((size[1], size[0]), np.float32), (0, 0, *size), pnt, lut)
    draw_layer(buf, page.root, m, inner)
    if bubbles:
        bub.draw(buf, page.bubbles, m)
        for t in page.texts + [b.text for b in page.bubbles if b.text]:
            t.draw(buf, m)
    if frame is not None:
        cut = native.fill([frame], (0, 0, *size))
        buf *= cut[..., None]
    return buf


def render_page(page, scale=1.0, guides=False):
    """Render one page. ``scale`` redraws every shape larger or smaller; nothing is resampled."""
    w, h = max(1, round(page.size[0] * scale)), max(1, round(page.size[1] * scale))
    if w * h > 4e8:
        raise ValueError(f"{w}x{h} is too large to render")
    job = _Job((w, h), guides=guides)
    buf = _page_buffer(page, (w / page.size[0], 0, 0, h / page.size[1], 0, 0), (w, h), None, job)
    return Canvas(buf, page.warnings + [x for x in job.warnings if x not in page.warnings], scale)
