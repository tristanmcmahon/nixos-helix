"""Read-only adapter from hamLife's inbox to hamBay.

``read(pilot)`` runs hamLife's own documented feed, ``hamlife inbox --json`` (schema ``hamlife-inbox/1``,
hamLife docs/inbox-json.md; hamBay D6, owner decision 2026-12-22), in a child process with the pilot checkout
on its path, and returns a ``Snapshot``. The feed carries the inbox, the display facts, and the merge, in-use
and direct (owner-merged) records, so hamBay no longer reads hamLife's internal files. Only a pilot that
predates ``--json`` (argparse refuses the flag) falls back to the legacy ``export_probe.py``.

The child is isolated (``-I``), writes no bytecode (``-B``), is bounded in time and output, and its argv is
fixed: only the checkout path and the ``--merged-prs`` flag vary. Failures are ``unavailable`` (no checkout)
or ``unreadable`` (the inbox could not be determined) and carry a reason; they are never an empty inbox. The
Qt process never imports hamLife.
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
SCHEMA = "hambay-export/1"           # the legacy export_probe document
FEED_SCHEMA = "hamlife-inbox/1"       # ``hamlife inbox --json``
SCHEMAS = (FEED_SCHEMA, SCHEMA)
# The child imports the pilot's hamlife package from the fixed checkout (argv[1]) and runs its CLI; -I keeps the
# environment and the current directory out of the import path.
LAUNCH = "import sys; sys.path.insert(0, sys.argv[1]); from hamlife.cli import main; sys.exit(main(sys.argv[2:]))"
MERGED_PRS_EVERY = 30 * 60
# A --merged-prs read waits on GitHub (gh's own timeout is 45 s per call, several calls in parallel); it runs off the UI thread, and a
# failure falls straight back to the offline read, so the window is never blanked by GitHub.
MERGED_PRS_TIMEOUT = 120
TIMEOUT = 30
MAX_OUTPUT = 8 * 1024 * 1024
MAX_FEED = 256 * 1024


@dataclass
class Snapshot:
    state: str                      # "ok" | "unreadable" | "unavailable"
    export: dict | None = None
    reason: str | None = None
    read_at: float = field(default_factory=time.time)
    session: dict | None = None     # ``hamlife session --json`` (hamlife-session/1) when the pilot publishes it, else None
    session_why: str | None = None  # why there is no session document ("missing", or what failed)

    @property
    def ok(self):
        return self.state == "ok"


def pilot_dir():
    """The pilot checkout is fixed: a substituted checkout would run its own code in the export child (and in the
    ceremony's decide-prepare/decide-record), so there is deliberately no environment or preference override."""
    return DEFAULT_PILOT


def probe_argv(pilot, python=None):
    return [python or sys.executable, "-I", "-B", str(PROBE), str(pilot)]


def feed_argv(pilot, python=None, merged_prs=False):
    return [python or sys.executable, "-I", "-B", "-c", LAUNCH, str(pilot), "inbox", "--json"] + (["--merged-prs"] if merged_prs else [])


SESSION_SCHEMA = "hamlife-session/1"
SESSION_EVERY = 120                 # the session reads GitHub once (the exception policy's signature); at most every 2 minutes
MAX_SESSION = 1024 * 1024


def session_argv(pilot, python=None):
    return [python or sys.executable, "-I", "-B", "-c", LAUNCH, str(pilot), "session", "--json"]


def read_session(pilot=None, run=subprocess.run):
    """hamLife's session document, or None. ``read_session_why`` gives the reason for None. Read-only, same isolation and fixed argv as the feed."""
    return read_session_why(pilot, run)[0]


def read_session_why(pilot=None, run=subprocess.run):
    """(document, None) or (None, why): ``why`` is "missing" for an older pilot without ``hamlife session`` (hamBay then derives the sections
    from the inbox), else what failed (a timeout, the exit status, oversized or malformed output), so the panel says what happened."""
    pilot = Path(pilot) if pilot is not None else pilot_dir()
    if not (pilot / "hamlife" / "session.py").is_file():
        return None, "missing"
    try:
        proc = run(session_argv(pilot), cwd=str(pilot), capture_output=True, timeout=TIMEOUT, check=False, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return None, "no answer within %d s" % TIMEOUT
    except OSError as exc:
        return None, "could not start: %s" % exc.strerror
    out = proc.stdout or b""
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:]
        return None, "exit status %s%s" % (proc.returncode, (": " + err[0][:100]) if err else "")
    if len(out) > MAX_SESSION:
        return None, "output too large"
    try:
        doc = json.loads(out.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None, "output is not JSON"
    if isinstance(doc, dict) and doc.get("schema") == SESSION_SCHEMA and isinstance(doc.get("sections"), dict):
        return doc, None
    return None, "unrecognised session schema"


def _predates_feed(proc):
    """True when the pilot's CLI refused ``--json`` itself (argparse exit 2): it predates hamLife's feed."""
    err = proc.stderr or b""
    return proc.returncode == 2 and (b"unrecognized arguments" in err or b"invalid choice" in err)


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
    if not isinstance(doc, dict) or doc.get("schema") not in SCHEMAS:
        return Snapshot("unreadable", reason="export schema not recognised", read_at=now)
    box = doc.get("inbox")
    if not isinstance(box, dict) or box.get("state") != "ok":
        state = box.get("state") if isinstance(box, dict) else None
        return Snapshot("unreadable", export=doc, reason="hamLife could not determine the inbox (ledger %s)" % (state or "unknown"), read_at=now)
    if not isinstance(box.get("lanes"), dict):
        return Snapshot("unreadable", export=doc, reason="inbox lanes missing", read_at=now)
    return Snapshot("ok", export=doc, read_at=now)


def read(pilot=None, run=subprocess.run, now=None, merged_prs=False):
    """Snapshot of the inbox now. ``run`` is injectable for tests; it receives a fixed argv list (no shell).
    ``merged_prs``: also ask hamLife for the Hams' merged pull requests (read-only GitHub; slower, so callers ask rarely)."""
    pilot = Path(pilot) if pilot is not None else pilot_dir()
    if not (pilot / "hamlife" / "inbox.py").is_file():
        return Snapshot("unavailable", reason="hamLife pilot checkout not found at %s" % pilot, read_at=time.time() if now is None else now)
    try:
        proc = run(feed_argv(pilot, merged_prs=merged_prs), cwd=str(pilot), capture_output=True,
                   timeout=MERGED_PRS_TIMEOUT if merged_prs else TIMEOUT, check=False, stdin=subprocess.DEVNULL)
        if _predates_feed(proc):
            proc = run(probe_argv(pilot), cwd=str(pilot), capture_output=True, timeout=TIMEOUT, check=False,
                       stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return Snapshot("unreadable", reason="hamLife did not answer within %d s" % (MERGED_PRS_TIMEOUT if merged_prs else TIMEOUT))
    except OSError as exc:
        return Snapshot("unreadable", reason="export could not start: %s" % exc.strerror)
    return parse(proc.stdout or b"", proc.returncode, proc.stderr or b"", now)


def carry_direct(new, old):
    """Keep the GitHub-observed direct merges of ``old`` in ``new`` when ``new`` was read without them (pure).

    hamBay asks hamLife for merged pull requests only every ``MERGED_PRS_EVERY`` seconds; the reads between carry the
    last observation forward so the collection does not flicker. Rows already in ``new`` win."""
    try:
        if "github" in ((new.get("sources") or {}).get("direct") or ()) or "github" not in ((old.get("sources") or {}).get("direct") or ()):
            return new
        have = {(r.get("repo"), r.get("pr")) for r in new.get("direct") or () if isinstance(r, dict)}
        carried = [r for r in old.get("direct") or () if isinstance(r, dict) and "github" in (r.get("sources") or ())
                   and (r.get("repo"), r.get("pr")) not in have]
        out = dict(new)
        out["direct"] = list(new.get("direct") or ()) + carried
        out["sources"] = dict(new.get("sources") or {}, direct=sorted(set((new.get("sources") or {}).get("direct") or ()) | {"github"}))
        return out
    except AttributeError:
        return new


def _arrival_ids(export):
    """The ids in the owner lanes (what hamBay shows as arrivals), to notice when the bay changed."""
    lanes = ((export or {}).get("inbox") or {}).get("lanes") or {}
    return frozenset(it.get("id") for lane in ("owner_decision", "ready_for_acceptance")
                     for it in (lanes.get(lane) or ()) if isinstance(it, dict))


class Reader:
    """The window's reader: the feed every refresh, with merged pull requests at most every ``MERGED_PRS_EVERY`` seconds."""

    def __init__(self, pilot=None, run=subprocess.run, clock=time.time):
        self.pilot, self.run, self.clock = pilot, run, clock
        self.prs_at, self.last = None, None
        self.session_at, self.session, self.session_why = None, None, None
        self.arrivals = None

    def __call__(self):
        due = self.prs_at is None or self.clock() - self.prs_at >= MERGED_PRS_EVERY
        snap = read(self.pilot, run=self.run, merged_prs=due)
        if due:
            self.prs_at = self.clock()          # the ATTEMPT is recorded: a failing GitHub read backs off for MERGED_PRS_EVERY, never every refresh
            if not snap.ok:
                snap = read(self.pilot, run=self.run, merged_prs=False)       # offline retry at once: GitHub never blanks the window
                due = False
        if snap.ok and snap.export.get("schema") == FEED_SCHEMA:
            if not due and self.last is not None:
                snap.export = carry_direct(snap.export, self.last)
            self.last = snap.export
        if snap.ok:
            arrivals = _arrival_ids(snap.export)
            if arrivals != self.arrivals:
                self.arrivals, self.session_at = arrivals, None   # the bay changed (e.g. a signature): re-read the session now (review B1)
            if self.session_at is None or self.clock() - self.session_at >= SESSION_EVERY:
                self.session_at = self.clock()
                self.session, self.session_why = read_session_why(self.pilot, run=self.run)
            snap.session, snap.session_why = self.session, self.session_why
        return snap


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
