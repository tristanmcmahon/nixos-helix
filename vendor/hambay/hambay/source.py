"""Read-only adapter from hamLife's inbox to hamBay.

``read(pilot)`` runs ``export_probe.py`` in a child process with the pilot checkout on its path and
returns a ``Snapshot``. The child is isolated (``-I``), writes no bytecode (``-B``), is bounded in time
and output, and its argv is fixed: only the checkout path varies. Failures are ``unavailable`` (no
checkout) or ``unreadable`` (the inbox could not be determined) and carry a reason; they are never an
empty inbox. The Qt process never imports hamLife.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

PROBE = Path(__file__).with_name("export_probe.py")
DEFAULT_PILOT = Path.home() / "Projects" / "hamlife-pilot"
SCHEMA = "hambay-export/1"
TIMEOUT = 30
MAX_OUTPUT = 8 * 1024 * 1024
MAX_FEED = 256 * 1024


@dataclass
class Snapshot:
    state: str                      # "ok" | "unreadable" | "unavailable"
    export: dict | None = None
    reason: str | None = None
    read_at: float = field(default_factory=time.time)

    @property
    def ok(self):
        return self.state == "ok"


def pilot_dir():
    """The pilot checkout is fixed: a substituted checkout would run its own code in the export child (and in the
    ceremony's decide-prepare/decide-record), so there is deliberately no environment or preference override."""
    return DEFAULT_PILOT


def probe_argv(pilot, python=None):
    return [python or sys.executable, "-I", "-B", str(PROBE), str(pilot)]


def parse(stdout, returncode, stderr=b"", now=None):
    """Snapshot from the child's output (pure; exposed for tests)."""
    now = time.time() if now is None else now
    if returncode != 0:
        why = stderr.decode("utf-8", "replace").strip().splitlines()[-1:] if stderr else []
        return Snapshot("unreadable", reason=(why[0][:200] if why else "export exited with status %s" % returncode), read_at=now)
    if len(stdout) > MAX_OUTPUT:
        return Snapshot("unreadable", reason="export output too large", read_at=now)
    try:
        doc = json.loads(stdout.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return Snapshot("unreadable", reason="export output is not JSON", read_at=now)
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        return Snapshot("unreadable", reason="export schema not recognised", read_at=now)
    box = doc.get("inbox")
    if not isinstance(box, dict) or box.get("state") != "ok":
        state = box.get("state") if isinstance(box, dict) else None
        return Snapshot("unreadable", export=doc, reason="hamLife could not determine the inbox (ledger %s)" % (state or "unknown"), read_at=now)
    if not isinstance(box.get("lanes"), dict):
        return Snapshot("unreadable", export=doc, reason="inbox lanes missing", read_at=now)
    return Snapshot("ok", export=doc, read_at=now)


def read(pilot=None, run=subprocess.run, now=None):
    """Snapshot of the inbox now. ``run`` is injectable for tests; it receives a fixed argv list (no shell)."""
    pilot = Path(pilot) if pilot is not None else pilot_dir()
    if not (pilot / "hamlife" / "inbox.py").is_file():
        return Snapshot("unavailable", reason="hamLife pilot checkout not found at %s" % pilot, read_at=time.time() if now is None else now)
    try:
        proc = run(probe_argv(pilot), cwd=str(pilot), capture_output=True, timeout=TIMEOUT, check=False,
                   stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return Snapshot("unreadable", reason="hamLife did not answer within %d s" % TIMEOUT)
    except OSError as exc:
        return Snapshot("unreadable", reason="export could not start: %s" % exc.strerror)
    return parse(proc.stdout or b"", proc.returncode, proc.stderr or b"", now)


def read_feed(path):
    """The Observatory live.json if configured and readable, else None. Bounded, no-follow."""
    if not path:
        return None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        with os.fdopen(fd, "rb") as f:
            raw = f.read(MAX_FEED + 1)
        if len(raw) > MAX_FEED:
            return None
        doc = json.loads(raw.decode("utf-8"))
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None
