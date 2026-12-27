"""Reconcile owner-selected batches to durable, non-authoritative work items.

This is the queue intake/planning side, not a build or promotion authority.
A future independently admitted executor can consume the plan. A successful
selection never substitutes for a reviewed recipe or artifact acceptance.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile

from . import desktop_model, game, manifest, publish, research
from .paths import default_paths
from .storage import checked_state

MAX_JOBS = 500
MAX_BYTES = 2 * 1024 * 1024


def plan(paths):
    """Read the owner's inbox and real catalogue, never run a build."""
    manifests, errors = manifest.load_dir(paths.manifests)
    if errors:
        raise ValueError("manifest validation failed")
    by_repo = {m.repo.lower(): m for m in manifests}
    with checked_state(paths) as checked:
        state = checked.state
        wanted = desktop_model._queued(state)
        if len(wanted) > MAX_JOBS:
            raise ValueError("request backlog exceeds bound")
        cat = desktop_model._json(state / "autonomy/discovery/catalogue.json", {}).get("candidates", {})
        if not isinstance(cat, dict):
            raise ValueError("invalid catalogue")
        jobs = {}
        for repo in sorted(wanted):
            m = by_repo.get(repo)
            raw = cat.get(repo, {})
            identity = raw.get("research", {}) if isinstance(raw, dict) else {}
            if not isinstance(identity, dict):
                identity = {}
            row = {"repo": repo, "title": m.name if m else str(identity.get("title") or "")[:160]}
            prov = raw.get("provenance") if isinstance(raw, dict) else None
            if not m and isinstance(prov, dict) and prov.get("verdict") == "suspect":
                row["state"] = "provenance-suspect"     # never planned, never given findings, never built
                row["next"] = "none: screened out by provenance"
                jobs[repo] = row
                continue
            if m and (m.id in game.RECIPES or (getattr(m, "route", None) == "nix" and getattr(m, "entrypoint", None))):
                row["game"] = m.id
                pointer = publish.read_pointer(state / "library" / m.id)
                if pointer:
                    actual = publish.version_digest(state / "library" / m.id / "versions" / pointer["version"])
                    row["state"] = "installed" if actual == pointer["version"] else "integrity-blocked"
                else:
                    row["state"] = "reviewed-recipe"
                    row["next"] = "independent build admission and input verification"
            elif identity.get("kind") in research.PLAYABLE:
                row["state"] = "recipe-needed"
                row["next"] = "produce pinned recipe proposal; independently review before execution"
                investigation = raw.get("investigation")
                if isinstance(investigation, dict):
                    row["findings"] = investigation.get("findings", [])[:12]
            elif identity.get("kind") and identity.get("kind") != "unknown":
                row["state"] = "not-playable"
            else:
                row["state"] = "research-needed"
            jobs[repo] = row
        return {"schema": 1, "jobs": jobs}


def reconcile(paths):
    # Only an owner-side caller can write here; never call inside discovery's
    # service identity. Atomic replacement; rerunning is idempotent.
    result = plan(paths)
    with checked_state(paths) as checked:
        root = desktop_model._dir(checked.state / "requests", True)
        payload = json.dumps(result, ensure_ascii=True, sort_keys=True).encode()
        if len(payload) > MAX_BYTES:
            raise ValueError("work plan exceeds bound")
        fd, name = tempfile.mkstemp(prefix=".work-plan-", dir=root)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, root / "work-plan.json")
        finally:
            Path(name).unlink(missing_ok=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="persist reconciled work plan; never build")
    args = parser.parse_args()
    paths = default_paths()
    print(json.dumps(reconcile(paths) if args.write else plan(paths), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
