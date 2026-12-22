"""The candidate queue: discovered projects awaiting human approval.

Discovery (models, crawlers) proposes; this module only records, dedupes and
tracks the decision. Nothing here fetches or runs anything.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

STATES = ("proposed", "approved", "rejected")


class CandidateError(ValueError):
    pass


def _load(path: Path) -> dict[str, dict]:
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError:
        raise CandidateError(f"candidate file unreadable: {path.name}") from None
    if not isinstance(data, dict):
        raise CandidateError(f"candidate file unreadable: {path.name}")
    return data


def _save(path: Path, data: dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
    tmp.replace(path)


def add(path: Path, repo: str, source: str, url: str, note: str = "", now: float | None = None) -> bool:
    """Record a candidate. Returns False when the repo is already known."""
    key = repo.lower()
    data = _load(path)
    if key in data:
        sightings = data[key].setdefault("sightings", [])
        sighting = {"source": source, "url": url}
        if sighting not in sightings:
            sightings.append(sighting)
            _save(path, data)
        return False
    data[key] = {
        "repo": repo,
        "state": "proposed",
        "note": note,
        "found": time.time() if now is None else now,
        "sightings": [{"source": source, "url": url}],
    }
    _save(path, data)
    return True


def decide(path: Path, repo: str, state: str) -> None:
    if state not in ("approved", "rejected"):
        raise CandidateError(f"cannot set state '{state}'")
    data = _load(path)
    key = repo.lower()
    if key not in data:
        raise CandidateError(f"unknown candidate {repo}")
    data[key]["state"] = state
    _save(path, data)


def listing(path: Path, state: str | None = None) -> list[dict]:
    items = sorted(_load(path).values(), key=lambda c: c["found"])
    return [c for c in items if state is None or c["state"] == state]
