"""The workspace work lock: one builder (compile-pending or an attended install) at a time.

compile-pending sweeps unfinished scratch and stages at the start of each run, so
anything else that writes build-*/verify-* scratch or stages into the workspace
must hold this lock while it does.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
from pathlib import Path

LOCK_NAME = ".compile-pending.lock"


@contextmanager
def held(workspace: Path):
    """Yields True when held, False when another holder has it, None when the workspace cannot be opened."""
    try:
        handle = open(workspace / LOCK_NAME, "a")
    except OSError:
        yield None
        return
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True
    finally:
        handle.close()
