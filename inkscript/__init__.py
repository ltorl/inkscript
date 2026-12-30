"""inkscript: draw images and graphic novels from a text file.

    import inkscript
    img = inkscript.render({"size": [400, 300], "lines": [{"start": [20, 20], "end": [380, 280]}]})
    img.save("out.png")
"""
__version__ = "1.0.0"

from .errors import DrawError, DrawErrors  # noqa: E402,F401


def load(source, base=None):
    """Load a drawing from a path or a dict. See :class:`inkscript.document.Document`."""
    from .document import load as _load
    return _load(source, base)


def render(source, scale=1.0, page=0, base=None):
    """Render a drawing (path or dict) and return a Pillow image."""
    from .compose import render_page
    return render_page(load(source, base).pages[page], scale=scale).image()
