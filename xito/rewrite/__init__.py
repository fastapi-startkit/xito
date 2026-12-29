"""Turns an XitoAPI app into source that Codon compiles, with every line where it was."""
from .functions import rewrite_functions
from .models import flatten
from .modules import App, BuildError

__all__ = ["App", "BuildError", "rewrite"]


def rewrite(app):
    """The new source of each module of `app`, by path."""
    flat = flatten(app)
    return rewrite_functions(App(app.file, flat, shown=app.shown))
