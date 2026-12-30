"""Terminal output: colour, and picture previews drawn with half-block characters."""
from __future__ import annotations

import os
import shutil
import sys

import numpy as np


def color_on(stream=None):
    stream = stream or sys.stderr
    if os.environ.get("NO_COLOR"):
        return False
    return bool(os.environ.get("FORCE_COLOR")) or (hasattr(stream, "isatty") and stream.isatty())


def style(text, code, stream=None):
    return f"\033[{code}m{text}\033[0m" if color_on(stream) else text


def bold(t, s=None):
    return style(t, 1, s)


def dim(t, s=None):
    return style(t, 2, s)


def red(t, s=None):
    return style(t, 31, s)


def green(t, s=None):
    return style(t, 32, s)


def yellow(t, s=None):
    return style(t, 33, s)


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def show(image, width=None):
    """Print a Pillow image using two pixels per character cell."""
    from PIL import Image
    im = image.convert("RGBA")
    bg = Image.new("RGBA", im.size, (128, 128, 128, 255))
    im = Image.alpha_composite(bg, im).convert("RGB")
    cols, rows = shutil.get_terminal_size((100, 40))
    if width is None:
        width = min(cols - 1, int((rows - 3) * 2 * im.width / im.height), im.width)
    width = max(4, int(width))
    h = max(2, round(width * im.height / im.width / 2) * 2)
    a = np.asarray(im.resize((width, h), Image.LANCZOS))
    out = []
    for y in range(0, h, 2):
        row, last = [], None
        for t, b in zip(a[y], a[y + 1]):
            c = (*map(int, t), *map(int, b))
            if c != last:
                row.append("\033[38;2;%d;%d;%d;48;2;%d;%d;%dm" % c)
                last = c
            row.append("▀")
        out.append("".join(row) + "\033[0m")
    print("\n".join(out))
