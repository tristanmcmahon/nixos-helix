"""Verifier key and policy custody (outside every build sandbox).

The key and policy live under the owner's trust directory, which the sandboxed
builder never sees (no home, no mounts). They are created once by an explicit
``hamcomp trust-init`` that shows the approved recipe digests.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .verifier import Policy, VerifierError, load_key, load_policy

EVALUATOR = "verifier@helix"
POLICY_VERSION = "pilot-1"


def trust_dir(env=None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get("HAMCOMP_TRUST", Path(env.get("HOME", "~")).expanduser() / ".local/share/hamcomp-trust"))


def wanted_policy(recipes: dict[str, str]) -> dict:
    """The exact policy document ``init`` writes, and accepts unchanged, for these recipes."""
    return {"version": POLICY_VERSION, "evaluator": EVALUATOR, "recipes": recipes,
            "max_age_seconds": 86400}


def init(directory: Path, recipes: dict[str, str]) -> tuple[Path, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    key, policy = directory / "verifier.key", directory / "policy.json"
    if not key.exists():
        fd = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(os.urandom(32))
    wanted = wanted_policy(recipes)
    if policy.exists():
        if json.loads(policy.read_text()) != wanted:
            raise VerifierError("policy exists and differs; review and replace it deliberately")
    else:
        tmp = directory / ".policy.tmp"
        tmp.write_text(json.dumps(wanted, indent=1, sort_keys=True))
        os.chmod(tmp, 0o644)
        os.replace(tmp, policy)
    return key, policy


def load(directory: Path) -> tuple[Policy, bytes]:
    return load_policy(directory / "policy.json"), load_key(directory / "verifier.key")
