"""``nibwright`` command-line interface. Run ``nibwright --help`` or ``nibwright <command> --help``."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
import zipfile
from pathlib import Path

from . import __version__
from . import terminal as term
from .errors import DrawError, DrawErrors

ROOT = Path(__file__).resolve().parent
FORMATS = (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".pdf", ".cbz")


# ------------------------------------------------------------------------------- helpers
def fail(msg, code=1):
    term.log(term.red(msg))
    raise SystemExit(code)


def load(path):
    from . import document
    if path == "-":
        return document.Document(document.parse_json(sys.stdin.read(), "stdin"), os.getcwd(), "drawing")
    return document.load(path)


def page_list(spec, n):
    """``1``, ``2-4``, ``1,3`` or ``all`` -> zero-based page numbers."""
    if spec in (None, "all"):
        return list(range(n))
    out = []
    for part in str(spec).split(","):
        m = re.fullmatch(r"\s*(\d+)(?:-(\d+))?\s*", part)
        if not m:
            fail(f"cannot read pages {spec!r}; use 1, 2-4 or 1,3")
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if not 1 <= a <= b <= n:
            fail(f"pages {part} do not exist; the drawing has {n}")
        out += range(a - 1, b)
    return out


def numbers(s, n, what):
    try:
        v = [float(x) for x in re.split(r"[,x ]+", s.strip())]
    except ValueError:
        v = []
    if len(v) != n:
        fail(f"{what} needs {n} numbers separated by commas, got {s!r}")
    return v


def report(warnings, errors=()):
    for e in errors:
        term.log(term.red("error: ") + str(e))
    for w in warnings:
        term.log(term.yellow("warning: ") + w)


def emit(obj, out=None):
    """Compact but readable JSON: short lists stay on one line."""
    text = json.dumps(obj, indent=2, ensure_ascii=False)
    flat = re.compile(r"[\[{]\n\s*([^\[\]{}]*?)\n\s*[\]}]")

    def squeeze(m):
        s = m.group(0)[0] + re.sub(r"\n\s*", " ", m.group(1)) + m.group(0)[-1]
        return s if len(s) < 110 else m.group(0)
    text = flat.sub(squeeze, text)
    nested = re.compile(r"\[\n\s*((?:\[[^\[\]\n]*\],?\s*)+)\n?\s*\]")
    text = nested.sub(lambda m: (lambda s: s if len(s) < 150 else m.group(0))("[" + re.sub(r"\n\s*", " ", m.group(1)).strip() + "]"), text)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text + "\n", encoding="utf-8")
        term.log(term.green(f"wrote {out}"))
    else:
        print(text)


def out_paths(output, doc, pages, name):
    """One file per page; PDF and CBZ hold all pages in one file."""
    out = output or doc.output or f"{name}.png"
    if not output and doc.output and doc.file and not os.path.isabs(out):
        out = str(doc.file.parent / out)
    p = Path(out)
    if p.is_dir() or out.endswith(("/", os.sep)):
        p = p / f"{name}.png"
    if p.suffix.lower() not in FORMATS:
        fail(f"unknown image format '{p.suffix or out}'; use one of {', '.join(FORMATS)}")
    if p.suffix.lower() in (".pdf", ".cbz") or len(doc.pages) == 1:
        return p, None
    if "#" in p.name:
        n = p.name.count("#")
        return p, [p.with_name(p.name.replace("#" * n, f"{i + 1:0{n}d}")) for i in pages]
    return p, [p.with_name(f"{p.stem}_{i + 1:03d}{p.suffix}") for i in pages]


def save(image, path, dpi, quality):
    ext = path.suffix.lower()
    path.parent.mkdir(parents=True, exist_ok=True)
    if ext in (".jpg", ".jpeg", ".bmp"):
        if image.mode == "RGBA":
            from PIL import Image
            image = Image.alpha_composite(Image.new("RGBA", image.size, "#fff"), image)
        image = image.convert("RGB")
    kw = {"dpi": (dpi, dpi)} if ext not in (".webp",) else {}
    if ext in (".jpg", ".jpeg"):
        kw |= {"quality": quality, "subsampling": 0}
    elif ext == ".webp":
        kw |= {"quality": quality, "method": 4}
    elif ext in (".tif", ".tiff"):
        kw["compression"] = "tiff_deflate"
    tmp = path.with_name(f".{path.stem}.part{ext}")  # never leave a half-written file behind
    try:
        image.save(tmp, **kw)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


# ------------------------------------------------------------------------------- commands
def render_images(doc, args, pages):
    from . import matrix, overlay
    from .compose import Canvas, render_page
    crop = numbers(args.crop, 4, "--crop") if getattr(args, "crop", None) else None
    for i in pages:
        page = doc.pages[i]
        W, H = page.size
        scale = args.scale
        if crop and scale is None:  # enlarge the detail to a comfortable viewing size
            scale = min(max(1200 / max(crop[2], crop[3]), 0.1), math.sqrt(4.5e7 / (W * H)))
        scale = scale or 1.0
        c = render_page(page, scale, guides=getattr(args, "guides", False))
        window = [0, 0, W, H]
        if crop:
            x0, y0 = max(crop[0], 0), max(crop[1], 0)
            x1, y1 = min(crop[0] + crop[2], W), min(crop[1] + crop[3], H)
            if x1 <= x0 or y1 <= y0:
                fail("--crop lies outside the page")
            a = [int(round(v * scale)) for v in (x0, y0, x1, y1)]
            c = Canvas(c.buf[a[1]:a[3], a[0]:a[2]].copy(), c.warnings, scale)
            window = [x0, y0, x1 - x0, y1 - y0]
        if getattr(args, "names", False):
            overlay.names(c.buf, page.root, matrix.scale(scale), window[:2], scale)
        if getattr(args, "grid", None) is not None:
            overlay.grid(c.buf, window, scale, args.grid or None)
        yield i, c


def cmd_render(args):
    t0 = time.time()
    doc = load(args.file)
    pages = page_list(args.pages, len(doc.pages))
    path, many = out_paths(args.output, doc, pages, doc.name)
    images, warnings, written = [], [], []
    ext = path.suffix.lower()
    for n, (i, c) in enumerate(render_images(doc, args, pages)):
        warnings += [w for w in c.warnings if w not in warnings]
        im = c.image()
        if ext in (".pdf", ".cbz"):
            images.append(im)
            continue
        target = many[n] if many else path
        save(im, target, args.dpi, args.quality)
        written.append((target, im.size))
        if args.show:
            term.show(im)
    if images:
        from PIL import Image
        path.parent.mkdir(parents=True, exist_ok=True)
        size = images[0].size
        if ext == ".pdf":
            flat = [Image.alpha_composite(Image.new("RGBA", m.size, "#fff"), m.convert("RGBA")).convert("RGB") for m in images]
            flat[0].save(path, save_all=True, append_images=flat[1:], resolution=args.dpi, quality=args.quality,
                         title=doc.spec.get("title", doc.name), producer="nibwright")
        else:
            import io
            with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as z:
                for i, m in zip(pages, images):
                    b = io.BytesIO()
                    m.save(b, "PNG")
                    z.writestr(f"page_{i + 1:03d}.png", b.getvalue())
        written.append((path, size))
    if args.json:
        print(json.dumps({"files": [{"path": str(p), "width": s[0], "height": s[1]} for p, s in written], "pages": len(pages),
                          "seconds": round(time.time() - t0, 2), "warnings": warnings}, indent=2))
        return 0
    if not args.quiet:
        report(warnings)
        for p, s in written:
            extra = f"  {len(images)} pages" if images else ""
            term.log(term.green(f"{p}") + term.dim(f"  {s[0]}x{s[1]}{extra}"))
        term.log(term.dim(f"done in {time.time() - t0:.2f}s"))
    return 0


def cmd_validate(args):
    """Load everything and, unless --fast, render small to catch problems with colour sections too."""
    warnings, errors, pages = [], [], 0
    try:
        doc = load(args.file)
        pages = len(doc.pages)
        warnings = list(doc.warnings)
        if not args.fast:
            from .compose import render_page
            for p in doc.pages:
                warnings += [w for w in render_page(p, 1.0).warnings if w not in warnings]
    except DrawErrors as e:
        errors = e.errors
    except DrawError as e:
        errors = [e]
    if args.json:
        print(json.dumps({"ok": not errors, "pages": pages, "errors": [{"path": e.path, "message": e.msg} for e in errors],
                          "warnings": warnings}, indent=2))
    else:
        report(warnings, errors)
        if not errors:
            term.log(term.green("ok") + f"  {pages} page(s), {len(warnings)} warning(s)")
    return 1 if errors or (args.strict and warnings) else 0


def cmd_info(args):
    doc = load(args.file)
    out = []
    for i, p in enumerate(doc.pages):
        ls = list(p.root.walk())
        shapes = sum(len(l.shapes) for l in ls)
        out.append({"page": i + 1, "size": [int(v) for v in p.size], "font_size": p.font_size, "layers": len(ls) - 1 - shapes, "shapes": shapes,
                    "lines": sum(len(l.lines) for l in ls), "colors": sum(len(l.colors) for l in ls),
                    "images": sum(len(l.images) for l in ls), "solids": sum(len(l.solids) for l in ls), "bubbles": len(p.bubbles),
                    "text": len(p.texts) + sum(len(l.texts) for l in ls), "panels": {k: [round(float(x), 1) for x in v["box"]] for k, v in p.panels.items()},
                    "bubble_boxes": [{"bubble": b.path, "box": [round(float(v), 1) for v in b.bbox()]} for b in p.bubbles],
                    "text_boxes": [{"text": t.path, "box": [round(float(v), 1) for v in t.box]} for t in p.texts]})
    if args.json:
        print(json.dumps(out, indent=2))
        return 0
    for o in out:
        print(term.bold(f"page {o['page']}  {o['size'][0]}x{o['size'][1]}", sys.stdout))
        print("  " + "  ".join(f"{k} {o[k]}" for k in ("layers", "shapes", "lines", "colors", "solids", "images", "bubbles", "text")))
        for k, v in o["panels"].items():
            print(f"  panel {k:<12} {v}")
        for b in o["bubble_boxes"] + o["text_boxes"]:
            print(f"  {b.get('bubble') or b.get('text'):<21} {b['box']}")
    return 0


def cmd_inspect(args):
    """List (and draw) the sections that lines create, with a seed point for each."""
    from . import overlay
    from .compose import Canvas
    doc = load(args.file)
    page = doc.pages[page_list(str(args.page), len(doc.pages))[0]]
    reps = overlay.sections(page, args.layer)
    if not reps:
        names = [n for n, _, _ in overlay.layers_with_lines(page)]
        fail(f"no layer called '{args.layer}'; layers with lines: {', '.join(names)}" if args.layer else "this page has no lines, so no sections")
    if args.image:
        p = Path(args.image)
        for n, r in enumerate(reps):
            q = p if len(reps) == 1 else p.with_name(f"{p.stem}_{re.sub(r'[^A-Za-z0-9_-]+', '-', r['layer']).strip('-') or n}{p.suffix}")
            save(Canvas(overlay.section_map(page, r), [], 1).image(), q, 72, 92)
            term.log(term.green(str(q)))
    clean = [{"layer": r["layer"], "sections": [{k: s[k] for k in ("section", "seed", "area", "box", "touches_edge", "filled_by")} for s in r["sections"]]} for r in reps]
    if args.json:
        print(json.dumps(clean, indent=2))
        return 0
    for r in clean:
        print(term.bold(f"layer {r['layer']}", sys.stdout) + f": {len(r['sections'])} section(s)")
        for s in r["sections"][:args.limit]:
            print(f"  {s['section']:>3}  seed {str(s['seed']):<18} area {s['area']:<9} box {str(s['box']):<34}"
                  f"{' open to the edge' if s['touches_edge'] else ''}{'  <- ' + ', '.join(s['filled_by']) if s['filled_by'] else ''}")
        if len(r["sections"]) > args.limit:
            print(f"  ... {len(r['sections']) - args.limit} smaller ones (--limit)")
    return 0


def cmd_view(args):
    from PIL import Image
    p = Path(args.file)
    if args.file != "-" and p.suffix.lower() in FORMATS:
        term.show(Image.open(p), args.width)
        return 0
    doc = load(args.file)
    args.scale = args.scale or min(1.0, 900 / max(doc.pages[0].size))
    for _, c in render_images(doc, args, page_list(args.pages, len(doc.pages))):
        term.show(c.image(), args.width)
        report(c.warnings)
    return 0


def cmd_watch(args):
    """Render again whenever the drawing, or anything it uses, changes."""
    def stamp():
        base = Path(args.file).resolve().parent
        skip = {x[0].resolve() for x in [out_paths(args.output, d, range(len(d.pages)), d.name)]} if (d := state["doc"]) else set()
        return {f: f.stat().st_mtime for f in base.rglob("*") if f.suffix.lower() in (".json", ".jsonc", ".yaml", ".yml", ".py", ".png", ".jpg")
                and f.resolve() not in skip and f.name.rsplit("_", 1)[0] not in {s.stem for s in skip}}
    state = {"doc": None}
    last = None
    term.log(term.dim("watching; press ctrl-c to stop"))
    try:
        while True:
            now = stamp()
            if now != last:
                try:
                    cmd_render(args)
                    state["doc"] = load(args.file)
                except (DrawError, DrawErrors) as e:
                    report([], getattr(e, "errors", [e]))
                last = stamp()
            time.sleep(0.4)
    except KeyboardInterrupt:
        return 0


def templates():
    return {p.stem: p for p in sorted((ROOT / "templates").glob("*.json"))}


def cmd_new(args):
    t = templates()
    if args.list or not args.file:
        for k, p in t.items():
            first = p.read_text(encoding="utf-8").splitlines()[0]
            print(f"  {k:<12} {first.lstrip('/ ').strip() if first.startswith('//') else ''}")
        return 0
    if args.template not in t:
        fail(f"unknown template '{args.template}'; choose from {', '.join(t)}")
    p = Path(args.file)
    if p.exists() and not args.force:
        fail(f"{p} already exists (use --force to replace it)")
    text = t[args.template].read_text(encoding="utf-8")
    if args.size:
        w, h = (int(v) for v in numbers(args.size, 2, "--size"))
        text = re.sub(r'"size":\s*\[[^\]]*\]', f'"size": [{w}, {h}]', text, count=1)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    term.log(term.green(f"wrote {p}") + term.dim(f"   next: nibwright render {p}"))
    return 0


def cmd_guide(args):
    from . import guides
    kind = args.kind
    if kind == "face":
        f = guides.face(numbers(args.at, 2, "--at"), args.height, args.yaw, args.pitch, args.roll, args.expression, args.eyes, args.jaw)
        emit(guides.face_layer(f, args.name or "face") if args.layer else f, args.output)
    elif kind == "figure":
        limbs = {}
        for s in args.set or []:
            k, _, v = s.partition("=")
            if k not in ("torso", "neck", "arm_l", "arm_r", "leg_l", "leg_r"):
                fail(f"--set {k}: use torso, neck, arm_l, arm_r, leg_l or leg_r")
            limbs[k] = numbers(v, 1, f"--set {k}")[0] if k in ("torso", "neck") else numbers(v, 2, f"--set {k}")
        f = guides.figure(numbers(args.at, 2, "--at"), args.height, args.pose, args.heads, args.flip, **limbs)
        emit(guides.figure_layer(f, args.name or "figure") if args.layer else f, args.output)
    else:
        from .camera import Camera
        from .document import load as dload
        if args.file:
            page = dload(args.file).pages[0]
            size, cam = page.size, page.ctx.camera
            if cam is None:
                fail(f"{args.file} has no top-level camera")
        else:
            size = numbers(args.size, 2, "--size")
            spec = {"position": numbers(args.position, 3, "--position"), "yaw": args.yaw, "pitch": args.pitch, "fov": args.fov}
            if args.horizon is not None:
                spec["horizon"] = args.horizon
            cam = Camera(spec, size)
        emit(guides.perspective(cam, size, [numbers(b, 6, "--box") for b in args.box or []], [numbers(p, 3, "--point") for p in args.point or []],
                                [(v + [1.75])[:3] for v in ([float(x) for x in p.split(",")] for p in args.person or [])]), args.output)
    return 0


def cmd_fonts(args):
    from . import fonts
    if args.search:
        q = args.search.lower()
        hits = [f for f in [*fonts.BUNDLED, *fonts.system_fonts()] if q in f.lower()]
        print("\n".join(hits) or f"no font matches {args.search!r}")
        return 0 if hits else 1
    print(term.bold("bundled (look the same on every machine)", sys.stdout))
    for f, st in fonts.BUNDLED.items():
        names = {"00": "regular", "10": "bold", "01": "italic", "11": "bold italic"}
        print(f"  {f:<14} {', '.join(names[k] for k in st)}")
    print(term.dim("  other weights of these are synthesised", sys.stdout))
    print(term.bold("installed on this computer", sys.stdout))
    print("  " + ", ".join(sorted(fonts.system_fonts())))
    return 0


def doc_file(name):
    for d in (ROOT.parent, Path(sys.prefix) / "share" / "nibwright"):
        if (d / name).exists():
            return d / name
    fail(f"{name} is not part of this installation")


def cmd_docs(args):
    if (args.topic or "").lower() in ("scripting", "script", "writing"):
        print(doc_file("SCRIPTING.md").read_text(encoding="utf-8"))
        return 0
    text = doc_file("DOCS.md").read_text(encoding="utf-8")
    parts = re.split(r"(?m)^(?=## )", text)
    if not args.topic:
        print(text)
        return 0
    q = args.topic.lower()
    hits = [p for p in parts[1:] if q in p.splitlines()[0].lower()]
    if not hits:  # fall back to sub-headings
        hits = [s for p in parts[1:] for s in re.split(r"(?m)^(?=### )", p)[1:] if q in s.splitlines()[0].lower()]
    if not hits:
        fail(f"no section about '{args.topic}'. Sections: " + ", ".join(p.splitlines()[0][3:] for p in parts[1:]))
    print("\n".join(hits))
    return 0


def cmd_skill(args):
    src = doc_file("SKILL.md")
    if not args.install:
        print(src.read_text(encoding="utf-8"))
        return 0
    d = Path(args.dir).expanduser() if args.dir else Path.home() / ".claude" / "skills"
    (d / "nibwright").mkdir(parents=True, exist_ok=True)
    for f in (src, doc_file("SCRIPTING.md")):  # the skill links to the script guide, so they stay together
        (d / "nibwright" / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
        term.log(term.green(f"installed {d / 'nibwright' / f.name}"))
    return 0


def cmd_build(args):
    from . import native
    t = time.time()
    p = native.build(force=args.force)
    native.lib()
    term.log(term.green(f"native core ready: {p}") + term.dim(f"  {time.time() - t:.1f}s"))
    return 0


def cmd_doctor(args):
    import platform
    from importlib.metadata import PackageNotFoundError, version
    from . import native
    ok = True

    def row(name, value, good=True):
        nonlocal ok
        ok = ok and good
        print(f"  {term.style('ok  ' if good else 'FAIL', 32 if good else 31, sys.stdout)} {name:<14} {value}")
    print(term.bold(f"nibwright {__version__}", sys.stdout))
    row("python", platform.python_version(), sys.version_info >= (3, 9))
    for m in ("numpy", "pillow", "uharfbuzz"):
        try:
            row(m, version(m))
        except PackageNotFoundError:
            row(m, "missing", False)
    try:
        row("pyyaml", version("pyyaml"))
    except PackageNotFoundError:
        print("  -    pyyaml         not installed (only needed for .yaml drawings)")
    row("compiler", native.compiler() or "none found (needed once, to build the core)", bool(native.compiler() or native.library_path()))
    try:
        row("native core", native.build())
        import nibwright
        t = time.time()
        im = nibwright.render({"size": [600, 400], "lines": [{"id": "a", "circle": [300, 200, 120], "thickness": 8}],
                               "colors": [{"at": [300, 200], "fill": "#d63a2f"}], "bubbles": [{"text": "It works", "position": [300, 200]}]})
        row("test drawing", f"{(time.time() - t) * 1000:.0f} ms", im.getpixel((300, 100))[:3] == (0xd6, 0x3a, 0x2f))
    except Exception as e:  # noqa: BLE001 - doctor reports whatever goes wrong
        row("native core", e, False)
    row("cpu threads", os.cpu_count())
    return 0 if ok else 1


# ------------------------------------------------------------------------------- argument parsing
def parser():
    p = argparse.ArgumentParser(prog="nibwright", description="Draw images and graphic novels from a text file.",
                                epilog="Start with: nibwright new page.json --template page && nibwright render page.json")
    p.add_argument("--version", action="version", version=f"nibwright {__version__}")
    sub = p.add_subparsers(dest="command", metavar="COMMAND", required=True)

    def add(name, fn, help_, file=True, aliases=()):
        s = sub.add_parser(name, help=help_, description=(fn.__doc__ or help_), aliases=aliases)
        s.set_defaults(fn=fn)
        if file:
            s.add_argument("file", help="drawing (.json, .yaml, .py) or - for standard input")
        return s

    def view_flags(s):
        s.add_argument("-p", "--pages", help="which pages: 1, 2-4, 1,3 (default: all)")
        s.add_argument("-s", "--scale", type=float, help="redraw larger or smaller, e.g. 2 for print, 0.5 for a proof")
        s.add_argument("--crop", metavar="X,Y,W,H", help="show only this part of the page, enlarged")
        s.add_argument("--grid", nargs="?", type=float, const=0, metavar="STEP", help="overlay a coordinate grid")
        s.add_argument("--names", action="store_true", help="overlay the id (or number) of every line")
        s.add_argument("--guides", action="store_true", help="also draw layers marked \"guide\": true")

    def render_flags(s):
        s.add_argument("-o", "--output", help="output file; .png .jpg .webp .tiff .bmp, or .pdf / .cbz for whole books")
        view_flags(s)
        s.add_argument("--dpi", type=int, default=300, help="resolution stored in the file (default 300)")
        s.add_argument("--quality", type=int, default=94, help="JPEG / WebP / PDF quality")
        s.add_argument("--show", action="store_true", help="also preview in the terminal")
        s.add_argument("--json", action="store_true", help="print the result as JSON")
        s.add_argument("-q", "--quiet", action="store_true")
    render_flags(add("render", cmd_render, "render a drawing to an image, PDF or CBZ"))
    render_flags(add("watch", cmd_watch, "re-render whenever the file changes"))
    s = add("view", cmd_view, "preview a drawing or an image in the terminal")
    view_flags(s)
    s.add_argument("--width", type=int, help="preview width in characters")
    s = add("validate", cmd_validate, "report every error and warning", aliases=("check",))
    s.add_argument("--json", action="store_true")
    s.add_argument("--strict", action="store_true", help="fail on warnings too")
    s.add_argument("--fast", action="store_true", help="skip the colour-section checks")
    s = add("inspect", cmd_inspect, "list the colour sections that lines create")
    s.add_argument("-l", "--layer", help="only this layer")
    s.add_argument("--page", type=int, default=1)
    s.add_argument("--image", metavar="PNG", help="also save a numbered false-colour map")
    s.add_argument("--limit", type=int, default=40)
    s.add_argument("--json", action="store_true")
    s = add("info", cmd_info, "sizes, counts, and panel and bubble boxes")
    s.add_argument("--json", action="store_true")
    s = add("new", cmd_new, "write a starter drawing", file=False)
    s.add_argument("file", nargs="?")
    s.add_argument("-t", "--template", default="blank")
    s.add_argument("--size", metavar="WxH")
    s.add_argument("--list", action="store_true", help="list templates")
    s.add_argument("--force", action="store_true")
    # guides
    g = sub.add_parser("guide", help="construction guides: face, figure, perspective",
                       description="Coordinates for a head, a figure or a scene, or (--layer) a layer ready to paste into a drawing.")
    gs = g.add_subparsers(dest="kind", metavar="KIND", required=True)
    from .guides import EXPRESSIONS, POSES
    s = gs.add_parser("face", help="where every feature goes on a turned head")
    s.add_argument("--at", default="400,400", metavar="X,Y", help="point between the eyes, at the head's centre")
    s.add_argument("--height", type=float, default=400, help="crown to chin in pixels")
    s.add_argument("--yaw", type=float, default=0, help="turn: + faces the right of the picture, 90 = profile")
    s.add_argument("--pitch", type=float, default=0, help="+ looks up, - looks down")
    s.add_argument("--roll", type=float, default=0, help="tilt, clockwise")
    s.add_argument("--expression", default="neutral", choices=list(EXPRESSIONS))
    s.add_argument("--eyes", type=float, default=1, help="eye size (1.3 = stylised)")
    s.add_argument("--jaw", type=float, default=1, help="jaw width (0.85 narrow, 1.15 square)")
    f = gs.add_parser("figure", help="joints of a posed figure")
    f.add_argument("--at", default="400,1000", metavar="X,Y", help="ground point under the figure")
    f.add_argument("--height", type=float, default=800, help="standing height in pixels")
    f.add_argument("--pose", default="stand", choices=list(POSES))
    f.add_argument("--heads", type=float, default=7.5, help="height in heads: 8 heroic, 7.5 adult, 5-6 child, 3 chibi")
    f.add_argument("--set", action="append", metavar="LIMB=A,B", help="bend a limb: arm_r=-20,-60 (degrees of upper, lower part)")
    f.add_argument("--flip", action="store_true", help="mirror left to right")
    v = gs.add_parser("perspective", help="horizon, vanishing points and projected coordinates")
    v.add_argument("file", nargs="?", help="use the camera of this drawing")
    v.add_argument("--size", default="1600,900")
    v.add_argument("--position", default="0,1.6,0", metavar="X,Y,Z", help="camera position; y is the eye height")
    v.add_argument("--yaw", type=float, default=0)
    v.add_argument("--pitch", type=float, default=0)
    v.add_argument("--fov", type=float, default=60)
    v.add_argument("--horizon", type=float, help="place the horizon at this page y")
    v.add_argument("--box", action="append", metavar="X,Y,Z,W,H,D")
    v.add_argument("--point", action="append", metavar="X,Y,Z")
    v.add_argument("--person", action="append", metavar="X,Z[,HEIGHT]", help="where a standing person's head and feet land")
    for q in (s, f):
        q.add_argument("--layer", action="store_true", help="print a drawable layer instead of raw landmarks")
        q.add_argument("--name", help="name of that layer")
    for q in (s, f, v):
        q.set_defaults(fn=cmd_guide)
        q.add_argument("-o", "--output", help="write to a file")
    s = add("fonts", cmd_fonts, "list fonts", file=False)
    s.add_argument("search", nargs="?")
    s = add("docs", cmd_docs, "print the manual, or one topic of it", file=False)
    s.add_argument("topic", nargs="?")
    s = add("skill", cmd_skill, "print or install the drawing skill for AI agents", file=False)
    s.add_argument("--install", action="store_true", help="copy it into ~/.claude/skills/nibwright")
    s.add_argument("--dir", help="another skills folder to install into")
    s = add("build", cmd_build, "compile the native core", file=False)
    s.add_argument("--force", action="store_true")
    add("doctor", cmd_doctor, "check the installation", file=False)
    return p


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    # let coordinates that start with a minus sign follow a flag: --at -20,40
    joined = []
    for a in argv:
        if joined and re.fullmatch(r"--[a-z]+", joined[-1]) and re.fullmatch(r"-[\d.]+,[-\d.,]+", a):
            joined[-1] += f"={a}"
        else:
            joined.append(a)
    args = parser().parse_args(joined)
    from .native import NativeError
    try:
        return args.fn(args) or 0
    except DrawErrors as e:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "errors": [{"path": x.path, "message": x.msg} for x in e.errors]}, indent=2))
        else:
            report([], e.errors)
        return 1
    except DrawError as e:
        report([], [e])
        return 1
    except (NativeError, ValueError, OSError) as e:
        term.log(term.red(f"error: {e}"))
        return 1
    except BrokenPipeError:
        return 0
    except KeyboardInterrupt:
        return 130
