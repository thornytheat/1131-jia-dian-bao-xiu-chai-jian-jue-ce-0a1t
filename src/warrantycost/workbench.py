"""Compatibility alias for shift workbench entry points."""

from .batch import *  # noqa: F401,F403
from . import batch as _batch


def __getattr__(name):
    if hasattr(_batch, name):
        return getattr(_batch, name)
    return _batch.__getattr__(name)
