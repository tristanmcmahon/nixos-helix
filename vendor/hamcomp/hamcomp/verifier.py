"""Independent verifier and trusted-publication attestation.

Runs under an identity the build worker does not control: it holds the MAC key
and the policy file, neither of which is writable or readable by the builder.
It never trusts a candidate's self-reported check statuses. It recomputes what
it can (tree digest, independent rebuild, ROM hash, sandbox preflight, mount
check), takes human results only from an explicit attended attestation, and
seals the outcome to the exact artifact digest. The publisher accepts only a
sealed attestation that matches policy, record bindings and the staged tree.

Key custody: one root/verifier-owned 0600 key shared by verifier and publisher
(both inside the trusted domain). The builder holds no key, so it cannot forge
an attestation; this is not a defence against a compromised verifier host.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import stat

from . import evidence, publish

HUMAN_CHECKS = ("runtime_smoke", "save_recovery")


class VerifierError(RuntimeError):
    pass


@dataclass(frozen=True)
class Policy:
    version: str
    evaluator: str
    recipes: dict[str, str]           # recipe_id -> recipe_digest
    max_age_seconds: int = 3600


def load_policy(path: Path) -> Policy:
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o022:
        raise VerifierError("policy must be a regular file not writable by group or others")
    data = json.loads(path.read_text())
    if (set(data) - {"version", "evaluator", "recipes", "max_age_seconds"}
            or not isinstance(data.get("recipes"), dict) or not data.get("evaluator")
            or data["evaluator"] == "builder-self-report-unverified"):
        raise VerifierError("invalid policy")
    return Policy(str(data["version"]), data["evaluator"], dict(data["recipes"]),
                  int(data.get("max_age_seconds", 3600)))


def load_key(path: Path) -> bytes:
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_size < 32:
        raise VerifierError("key must be a regular 0600 file of at least 32 bytes")
    return path.read_bytes()


def _mac(payload: dict, key: bytes) -> str:
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(key, body, hashlib.sha256).hexdigest()


def _seal(payload: dict, key: bytes) -> dict:
    return {**payload, "mac": _mac(payload, key)}


def _open(attestation: dict, key: bytes) -> dict:
    payload = {k: v for k, v in attestation.items() if k != "mac"}
    if not hmac.compare_digest(str(attestation.get("mac", "")), _mac(payload, key)):
        raise VerifierError("attestation MAC invalid")
    return payload


def verify_candidate(candidate: dict, staged: Path, *, recipe_id: str, policy: Policy, key: bytes,
                     rebuild, mount_check, now: datetime | None = None) -> dict:
    """Return a sealed machine attestation for ``candidate`` (never self-trusting).

    ``rebuild()`` performs an independent build in the verifier's own scratch
    and returns a pipeline.Build; ``mount_check()`` returns True when storage
    identities and the workspace ceiling verify on this host.
    """
    now = now or datetime.now(timezone.utc)
    expected = policy.recipes.get(recipe_id)
    reasons = []
    if expected is None or candidate.get("recipe_digest") != expected:
        reasons.append("recipe is not approved by policy")
    try:
        actual = evidence.tree_digest(staged)
    except evidence.EvidenceError as exc:
        raise VerifierError(str(exc)) from exc
    if actual != candidate.get("artifact_sha256"):
        reasons.append("staged tree does not match the candidate record")
    if reasons:
        raise VerifierError("; ".join(reasons))

    independent = rebuild()
    own = independent.record["checks"]
    checks = {name: evidence.UNKNOWN for name in evidence.REQUIRED_CHECKS}
    checks["sandbox_preflight"] = own["sandbox_preflight"]
    checks["rom_verification"] = own["rom_verification"]
    checks["build"] = own["build"]
    checks["mount_preflight"] = evidence.PASS if mount_check() else evidence.FAIL
    checks["install_tree_digest"] = evidence.PASS if actual == independent.record["artifact_sha256"] \
        and own["install_tree_digest"] == evidence.PASS else evidence.FAIL
    # Reproducibility is this pilot's "tests" check: an independent rebuild
    # from the same pinned inputs must yield the identical artifact digest.
    checks["tests"] = checks["install_tree_digest"]
    return _seal({
        "kind": "machine", "artifact_sha256": actual,
        "record_sha256": evidence.digest_record({k: v for k, v in candidate.items() if k != "checks"}),
        "policy_version": policy.version, "evaluator": policy.evaluator,
        "issued": now.isoformat(), "checks": checks,
    }, key)


def attest_human(machine: dict, *, key: bytes, approver: str, game: str,
                 runtime_smoke: str, save_recovery: str, now: datetime | None = None) -> dict:
    """Attended attestation bound to the exact machine-verified artifact."""
    payload = _open(machine, key)
    if payload.get("kind") != "machine":
        raise VerifierError("human attestation must extend a machine attestation")
    for status in (runtime_smoke, save_recovery):
        if status not in evidence.STATUSES:
            raise VerifierError("invalid human status")
    now = now or datetime.now(timezone.utc)
    return _seal({**payload, "kind": "final", "approver": approver,
                  "approval_scope": f"install:{game}:{payload['artifact_sha256']}",
                  "issued": now.isoformat(), "machine_issued": payload["issued"],
                  "checks": {**payload["checks"], "runtime_smoke": runtime_smoke,
                             "save_recovery": save_recovery}}, key)


def publish_attested(library: Path, game: str, staged: Path, candidate: dict, attestation: dict, *,
                     policy: Policy, key: bytes, now: datetime | None = None) -> str:
    """Trusted publisher: act only on a fresh, sealed, exactly matching attestation."""
    now = now or datetime.now(timezone.utc)
    payload = _open(attestation, key)
    if payload.get("kind") != "final":
        raise VerifierError("a human-attested final attestation is required")
    if (payload["policy_version"], payload["evaluator"]) != (policy.version, policy.evaluator):
        raise VerifierError("attestation was issued under a different policy")
    if now - datetime.fromisoformat(payload["issued"]) > timedelta(seconds=policy.max_age_seconds) \
            or datetime.fromisoformat(payload["issued"]) > now + timedelta(seconds=60):
        raise VerifierError("attestation is stale")
    if payload["approval_scope"] != f"install:{game}:{payload['artifact_sha256']}":
        raise VerifierError("approval scope does not name this game and artifact")
    if payload["record_sha256"] != evidence.digest_record(
            {k: v for k, v in candidate.items() if k != "checks"}):
        raise VerifierError("candidate record changed after verification")
    qualified = {**candidate, "evaluator": payload["evaluator"],
                 "policy_version": payload["policy_version"], "checks": payload["checks"],
                 "approver": payload["approver"], "approval_scope": payload["approval_scope"]}
    try:
        return publish.publish(library, game, staged, qualified, payload["artifact_sha256"])
    except publish.PublishError as exc:
        raise VerifierError(str(exc)) from exc
