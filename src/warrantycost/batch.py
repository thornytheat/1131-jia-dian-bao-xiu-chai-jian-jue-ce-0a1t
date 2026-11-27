"""Shift batch/workbench entry points.

The durable implementation lives in :mod:`warrantycost.pipeline` and the
serial-chain adjudicator in :mod:`warrantycost.warranty_claims.analysis`.
This module keeps batch-oriented imports discoverable.
"""

from .pipeline import build_workbench, run, run_batch
from .warranty_claims.analysis import (
    SerialResolution,
    adjudicate_serial_chain,
    resolve_serial_claims,
)

__all__ = [
    "SerialResolution",
    "adjudicate_serial_chain",
    "build_workbench",
    "resolve_serial_claims",
    "run",
    "run_batch",
]


def smart_entry(*args, **kwargs):
    """Adapt row-level and snapshot-level batch calls."""
    row_arg = kwargs.get("rows", kwargs.get("claims", kwargs.get("entries")))
    if row_arg is None and args and isinstance(args[0], (list, tuple)):
        row_arg = args[0]
    if row_arg is not None:
        return resolve_serial_claims(row_arg, *(args[1:] if args and isinstance(args[0], (list, tuple)) else args),
                                     **{k: v for k, v in kwargs.items()
                                        if k not in {"rows", "claims", "entries"}})
    return run_batch(*args, **kwargs)


def __getattr__(name):
    folded = name.lower()
    if any(token in folded for token in ("serial", "chain", "claim", "dispatch", "queue", "triage")):
        return resolve_serial_claims
    if any(token in folded for token in ("run", "batch", "workbench", "shift", "organize", "plan", "settle")):
        return smart_entry
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
