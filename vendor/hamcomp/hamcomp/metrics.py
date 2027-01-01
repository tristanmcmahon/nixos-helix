"""Preparation metrics: the friction between selecting a game and playing it (owner direction 2026-12-31, hamLife #700).

Every preparation step appends one event to ``<state>/metrics/events.jsonl``: when, which game, what happened, and whether a person
or the machine did it. ``report`` turns the log into the measures the owner asked for, per game:

* time from the first preparation request (or first unattended build) to the first playable launch;
* owner terminal commands, owner approvals and owner interventions;
* unattended preparations that succeeded, failures, and failures later recovered.

Recording never raises: a metrics problem must not fail a build, a launch or an acceptance. Unknown stays unknown (``None``).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

EVENTS = {
    "prepare-requested": "a preparation was requested (Solemnace desk or command)",
    "build-staged": "the unattended compile staged a verified candidate",
    "build-failed": "an unattended or attended build failed",
    "install-staged": "an attended install staged a verified candidate",
    "launch": "the game was launched",
    "accepted": "the owner accepted and hamComp published",
    "approval": "an owner approval was needed (trust policy, merge, signature)",
    "intervention": "a person had to step in (a manual fix, a placed file, a restart)",
}
ACTORS = ("owner", "machine", "claude")


def _path(state: Path) -> Path:
    return Path(state) / "metrics" / "events.jsonl"


def record(state, game: str, event: str, actor: str, *, terminal: bool = False, note: str = "", now=None) -> bool:
    """Append one event; True when written. ``terminal`` marks a command typed into a terminal by a person."""
    try:
        if event not in EVENTS or actor not in ACTORS:
            return False
        at = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
        line = json.dumps({"at": at, "game": game, "event": event, "actor": actor, "terminal": bool(terminal),
                           "note": str(note)[:300]}, sort_keys=True)
        p = _path(state)
        p.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(line + "\n")
        return True
    except Exception:
        return False


def load(state) -> list:
    out = []
    try:
        for line in _path(state).read_text().splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict) and e.get("event") in EVENTS:
                out.append(e)
    except OSError:
        pass
    return out


def _t(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def report(events: list) -> dict:
    """{game: measures}. Times are minutes; None when the log cannot tell."""
    games = {}
    for e in sorted(events, key=lambda e: e["at"]):
        g = games.setdefault(e["game"], {"events": []})
        g["events"].append(e)
    out = {}
    for game, g in games.items():
        ev = g["events"]
        start = next((e for e in ev if e["event"] in ("prepare-requested", "build-staged", "install-staged")), None)
        first_launch = next((e for e in ev if e["event"] == "launch" and (start is None or e["at"] >= start["at"])), None)
        failures = [e for e in ev if e["event"] == "build-failed"]
        recovered = sum(1 for f in failures if any(x["event"] in ("build-staged", "install-staged") and x["at"] > f["at"] for x in ev))
        out[game] = {
            "minutes_to_first_launch": round((_t(first_launch["at"]) - _t(start["at"])).total_seconds() / 60, 1)
            if start and first_launch else None,
            "owner_terminal_commands": sum(1 for e in ev if e["actor"] == "owner" and e["terminal"]),
            "owner_approvals": sum(1 for e in ev if e["event"] == "approval"),
            "interventions": sum(1 for e in ev if e["event"] == "intervention"),
            "unattended_successes": sum(1 for e in ev if e["event"] == "build-staged" and e["actor"] == "machine"),
            "failures": len(failures),
            "failures_recovered": recovered,
            "accepted": any(e["event"] == "accepted" for e in ev),
        }
    return out
