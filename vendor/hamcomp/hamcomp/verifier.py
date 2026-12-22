"""Independent verifier and trusted-publication attestation.

Runs in the owner's own process, outside every build and smoke sandbox: it
holds the MAC key and the policy file, which the sandboxed builder can neither
read nor write. It never trusts a candidate's self-reported check statuses. It recomputes what
it can (tree digest, independent rebuild, ROM hash, sandbox preflight, mount
check), takes human results only from an explicit attended attestation, and
seals the outcome to the exact artifact digest. The publisher accepts only a
sealed attestation that matches policy, record bindings and the staged tree.

Key custody: one 32-byte key, ``verifier.key`` in the owner's trust directory
(``~/.local/share/hamcomp-trust/`` unless HAMCOMP_TRUST says otherwise). It is
owned by the owner's own user account with mode 0600, and verifier and
publisher both use it in the owner's own process. It is not root-owned or held
by a separate verifier identity.

Controller evidence (evidence schema 2) is accepted only from the owner's
attended flow, ``hamcomp accept``'s guided checklist:

1. ``open_attended_session`` seals a session (with a fresh nonce) to the exact
   machine-verified artifact, game and approver. It refuses unless stdin and
   stderr are terminals, no automation marker is in the environment
   (AGENT_MARKERS: the hamLife factory worker, Claude Code, CI), and the
   approver is not an automation identity.
2. The owner answers the checklist; ``accept`` records the answers with that
   sealed session and ``recorded_by`` = evidence.OWNER_FLOW.
3. ``attest_human`` re-opens the session with the key and refuses evidence
   whose session is missing, forged, of another kind or flow, stale or
   future-dated, already used (the nonce is single-use: SESSION_LEDGER in the
   trust directory), or bound to another artifact, game or approver; times
   must carry a UTC offset. Only then are runtime_smoke, save_recovery and
   controller_acceptance written, and only from the owner's answers.
4. ``publish_attested``, and ``publish.publish`` itself, re-check that
   evidence with the key: nothing that is not schema 2 with verified owner-flow
   controller evidence is ever published. They do not spend the nonce again
   (see consume_session for why that is idempotent and safe).

What this does and does not prove. The terminal and marker checks only stop an
automated run from using the owner's flow by accident: a terminal can be faked
(for example with ``script``), and markers can be unset. The real boundary is
key custody plus review:

- sandboxed factory workers cannot read the key (the build and smoke sandboxes
  have no home directory, and the factory's own workers run without the
  owner's trust directory), so they can neither open nor forge a session;
- ``game.py``, ``launch.py``, ``inputs.py`` and ``manifest.py`` run in the
  owner's process with the key loaded, so every tier-2 change to them needs
  owner review: a change there could answer the checklist for the owner.

This is not a defence against a compromised owner account or host.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import fcntl
import secrets
import stat
import sys

from . import evidence, publish

HUMAN_CHECKS = ("runtime_smoke", "save_recovery", evidence.CONTROLLER_CHECK)
SESSION_MAX_SECONDS = 6 * 3600
SESSION_LEDGER = "used-sessions"     # one used session nonce per line, in the trust directory
# Environment variables that mark an automated run: the hamLife factory's
# engineering worker, Claude Code (any agent session), and CI runners.
AGENT_MARKERS = ("HAMLIFE_DETACHED_ENGINEERING", "HAMLIFE_LOCAL_RUNNER", "CLAUDECODE",
                 "CLAUDE_CODE_ENTRYPOINT", "CI", "GITHUB_ACTIONS")
AGENT_PREFIXES = ("CLAUDE_CODE_",)
AUTOMATION_NAME = re.compile(r"claude|hamlife|factory|agent|bot\b|builder|verifier|automat",
                             re.IGNORECASE)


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


def agent_markers(environ=None) -> list[str]:
    """Automation markers present in ``environ`` (default: this process)."""
    environ = os.environ if environ is None else environ
    return sorted(k for k in environ
                  if k in AGENT_MARKERS or any(k.startswith(p) for p in AGENT_PREFIXES))


def interactive(stdin=None, stderr=None) -> bool:
    """True only when both stdin and stderr are terminals."""
    try:
        return all(os.isatty(stream.fileno())
                   for stream in (stdin or sys.stdin, stderr or sys.stderr))
    except (AttributeError, OSError, ValueError):
        return False


def automation_identity(name) -> bool:
    return not isinstance(name, str) or not name.strip() or bool(AUTOMATION_NAME.search(name))


def open_attended_session(machine: dict, *, key: bytes, game: str, approver: str,
                          now: datetime | None = None, environ=None,
                          stdin=None, stderr=None) -> dict:
    """Seal an attended acceptance session for the owner's checklist (see module doc)."""
    payload = _open(machine, key)
    if payload.get("kind") != "machine":
        raise VerifierError("an attended session must extend a machine attestation")
    markers = agent_markers(environ)
    if markers:
        raise VerifierError(f"refusing an attended session in an automated environment ({markers[0]}); "
                            "run hamcomp accept yourself in a terminal")
    if not interactive(stdin, stderr):
        raise VerifierError("an attended session needs an interactive terminal")
    if automation_identity(approver):
        raise VerifierError("the approver must be the owner, not an automation identity")
    now = now or datetime.now(timezone.utc)
    return _seal({"kind": "attended-session", "flow": evidence.OWNER_FLOW, "game": game,
                  "artifact_sha256": payload["artifact_sha256"], "approver": approver,
                  "nonce": secrets.token_hex(16), "issued": now.isoformat()}, key)


def _aware(value, what: str) -> datetime:
    """A timezone-aware datetime from an ISO string (or datetime); VerifierError otherwise."""
    try:
        when = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise VerifierError(f"{what} is unreadable") from exc
    if when.tzinfo is None or when.utcoffset() is None:
        raise VerifierError(f"{what} carries no UTC offset")
    return when


def consume_session(ledger: Path, record: dict) -> None:
    """Mark the record's session nonce used; VerifierError when it already was (replay).

    The ledger is a plain 0600 file of the owner's, one nonce per complete
    line. A symlink, a directory, another mode or owner, or content that is
    not ASCII nonce lines is refused rather than repaired or trusted. Each
    nonce is written as a whole line (after a newline if the file lacks a
    final one), so two nonces can never run together into a third.

    Only attest_human spends a nonce. The publish paths re-check the session
    without spending it, by design: a final attestation is sealed, names one
    game and one content-addressed artifact, and expires (policy
    max_age_seconds), so replaying it can only publish that same artifact
    again, which publication treats as a no-op (same version, same pointer).
    """
    nonce = record["session"]["nonce"]
    ledger = Path(ledger)
    if ledger.is_symlink():
        raise VerifierError("the session ledger is a symlink; refusing")
    try:
        ledger.parent.mkdir(parents=True, exist_ok=True)
        # O_NONBLOCK: a FIFO or device in its place must never block the owner's accept.
        fd = os.open(ledger, os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    except OSError as exc:
        raise VerifierError(f"the session ledger cannot be opened: {exc}") from exc
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        os.close(fd)
        raise VerifierError("the session ledger is not a regular file")
    if stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.getuid():
        os.close(fd)
        raise VerifierError("the session ledger must be the owner's own file with mode 0600")
    with os.fdopen(fd, "r+b") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.seek(0)
        raw = stream.read()
        try:
            lines = raw.decode("ascii").split("\n")
        except UnicodeDecodeError as exc:
            raise VerifierError("the session ledger is corrupt (not ASCII)") from exc
        used = [line for line in lines if line]
        if not all(re.fullmatch(r"[0-9a-f]{32}", line) for line in used):
            raise VerifierError("the session ledger is corrupt (a line is not a nonce)")
        if nonce in used:
            raise VerifierError("this attended session was already used; accept again")
        stream.write((b"\n" if raw and not raw.endswith(b"\n") else b"") + nonce.encode() + b"\n")
        stream.flush()
        os.fsync(stream.fileno())


def check_controller_evidence(record, *, key: bytes, game: str, artifact_sha256: str,
                              approver: str, now: datetime) -> list[str]:
    """Refuse (VerifierError) controller evidence the owner's flow did not produce.

    Returns the failed checklist items (empty when every required item passed).
    """
    invalid, failed = evidence.controller_problems(record)
    if invalid:
        raise VerifierError("controller evidence is malformed: " + "; ".join(invalid[:3]))
    if record["recorded_by"] != evidence.OWNER_FLOW:
        raise VerifierError("controller evidence was not recorded by the owner's accept checklist")
    try:
        session = _open(record["session"], key)
    except VerifierError as exc:
        raise VerifierError("controller evidence has no valid attended session") from exc
    if session.get("kind") != "attended-session":
        raise VerifierError("controller evidence's session is not an attended session")
    if session.get("flow") != evidence.OWNER_FLOW:
        raise VerifierError("controller evidence's session is not the owner's accept flow")
    if not isinstance(session.get("nonce"), str) or not re.fullmatch(r"[0-9a-f]{32}", session["nonce"]):
        raise VerifierError("controller evidence's session has no nonce")
    if (session.get("game"), session.get("artifact_sha256"), session.get("approver")) != \
            (game, artifact_sha256, approver):
        raise VerifierError("the attended session names a different game, artifact or approver")
    if (record["game"], record["artifact_sha256"]) != (game, artifact_sha256):
        raise VerifierError("controller evidence names a different game or artifact")
    if automation_identity(approver):
        raise VerifierError("the approver must be the owner, not an automation identity")
    issued = _aware(session.get("issued"), "the attended session's time")
    recorded = _aware(record["recorded_at"], "recorded_at")
    now = _aware(now, "the verification time")
    if issued > now + timedelta(seconds=60):
        raise VerifierError("the attended session is future-dated")
    if now - issued > timedelta(seconds=SESSION_MAX_SECONDS):
        raise VerifierError("the attended session is stale")
    if recorded < issued or recorded > now + timedelta(seconds=60):
        raise VerifierError("controller evidence was not recorded during its attended session")
    return failed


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
                 runtime_smoke: str, save_recovery: str, controller: dict, ledger: Path,
                 now: datetime | None = None) -> dict:
    """Attended attestation bound to the exact machine-verified artifact.

    ``controller`` is the owner's checklist record (evidence schema 2); it is
    refused unless check_controller_evidence accepts its attended session;
    the session's nonce is then spent in ``ledger`` (single use).
    controller_acceptance is PASS only when every required item passed.
    """
    payload = _open(machine, key)
    if payload.get("kind") != "machine":
        raise VerifierError("human attestation must extend a machine attestation")
    for status in (runtime_smoke, save_recovery):
        if status not in evidence.STATUSES:
            raise VerifierError("invalid human status")
    now = now or datetime.now(timezone.utc)
    failed = check_controller_evidence(controller, key=key, game=game, approver=approver,
                                       artifact_sha256=payload["artifact_sha256"], now=now)
    consume_session(ledger, controller)
    return _seal({**payload, "kind": "final", "approver": approver,
                  "approval_scope": f"install:{game}:{payload['artifact_sha256']}",
                  "issued": now.isoformat(), "machine_issued": payload["issued"],
                  "evidence_schema": evidence.EVIDENCE_SCHEMA, "controller": controller,
                  "checks": {**payload["checks"], "runtime_smoke": runtime_smoke,
                             "save_recovery": save_recovery,
                             evidence.CONTROLLER_CHECK: evidence.FAIL if failed else evidence.PASS}},
                 key)


def publish_attested(library: Path, game: str, staged: Path, candidate: dict, attestation: dict, *,
                     policy: Policy, key: bytes, now: datetime | None = None) -> str:
    """Trusted publisher: act only on a fresh, sealed, exactly matching attestation."""
    now = now or datetime.now(timezone.utc)
    payload = _open(attestation, key)
    if payload.get("kind") != "final":
        raise VerifierError("a human-attested final attestation is required")
    if payload.get("evidence_schema") != evidence.EVIDENCE_SCHEMA or "controller" not in payload:
        raise VerifierError("the attestation predates the controller evidence schema; accept again")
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
    check_controller_evidence(payload["controller"], key=key, game=game,
                              artifact_sha256=payload["artifact_sha256"],
                              approver=payload["approver"],
                              now=datetime.fromisoformat(payload["issued"]))
    qualified = {**candidate, "evaluator": payload["evaluator"],
                 "policy_version": payload["policy_version"], "checks": payload["checks"],
                 "approver": payload["approver"], "approval_scope": payload["approval_scope"],
                 "evidence_schema": payload["evidence_schema"],
                 "controller": payload["controller"]}
    try:
        return publish.publish(library, game, staged, qualified, payload["artifact_sha256"], key=key,
                               now=datetime.fromisoformat(payload["issued"]))
    except publish.PublishError as exc:
        raise VerifierError(str(exc)) from exc
