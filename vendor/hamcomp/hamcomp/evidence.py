"""Digest-bound evidence for a candidate build (the immutable contract).

Pure deterministic code: no model output decides anything here. Any required
check that is not PASS blocks promotion; unknown statuses are not PASS.

Evidence is versioned (``evidence_schema``):

- 1 (implicit: records written before 2026-12-22 carry no ``evidence_schema``):
  the eight REQUIRED_CHECKS. Still readable and still evaluated by its own
  rules, so every published version stays launchable and roll-back-able.
- 2: adds ``controller_acceptance`` and a ``controller`` record (schema
  CONTROLLER_SCHEMA) that the owner made through ``hamcomp accept``'s guided
  checklist (``recorded_by`` == OWNER_FLOW). Only schema 2 is ever published
  (publish.publish refuses anything else and re-verifies the controller
  evidence with the key): missing or failed required controller evidence
  blocks publication. Schema 1 is for reading old versions only.

This module only judges a record's form and outcome. Whether a controller
record really came from the owner's attended flow is the verifier's decision
(its sealed session; see verifier.open_attended_session), because only the
verifier holds the key.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat

PASS, FAIL, UNKNOWN, SKIPPED = "PASS", "FAIL", "UNKNOWN", "SKIPPED"
STATUSES = frozenset({PASS, FAIL, UNKNOWN, SKIPPED})
REQUIRED_CHECKS = (
    "sandbox_preflight", "mount_preflight", "rom_verification", "build",
    "tests", "install_tree_digest", "runtime_smoke", "save_recovery",
)
BINDINGS = ("candidate_commit", "recipe_digest", "upstream_revision",
            "artifact_sha256", "toolchain", "policy_version", "evaluator")
SHA256 = re.compile(r"[0-9a-f]{64}")
MAX_FILES = 200_000
MAX_BYTES = 8 * 1024 ** 3


class EvidenceError(ValueError):
    pass


# --- evidence schema versions ------------------------------------------------
EVIDENCE_SCHEMA = 2
CONTROLLER_CHECK = "controller_acceptance"
REQUIRED_CHECKS_V2 = REQUIRED_CHECKS + (CONTROLLER_CHECK,)
CHECKS_BY_SCHEMA = {1: REQUIRED_CHECKS, 2: REQUIRED_CHECKS_V2}

# --- controller evidence (schema 1 of the controller record) -----------------
CONTROLLER_SCHEMA = 1
OWNER_FLOW = "hamcomp-accept-checklist"
CONTROLLER_MODELS = ("dualsense", "dualsense-edge")
TRANSPORTS = ("usb", "bluetooth")
UNSUPPORTED, NOT_APPLICABLE = "UNSUPPORTED", "NOT_APPLICABLE"
# Order is the checklist's order. Controller items are NOT_APPLICABLE only for a
# game the owner classifies as not controller-suitable, with a rationale.
CONTROLLER_ITEMS = ("buttons", "sticks", "rumble", "audio", "save_load", "clean_exit")
CONTROLLER_ONLY_ITEMS = ("buttons", "sticks", "rumble")
# Rumble is "where the engine supports" it: UNSUPPORTED (with a note) is not a failure.
OPTIONAL_ITEMS = ("rumble",)
CONTROLLER_KEYS = frozenset({"schema", "recorded_by", "game", "artifact_sha256",
                             "controller_suitable", "controller", "rationale", "results",
                             "notes", "recorded_at", "session"})
GAME_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
MAX_NOTE = 500


def controller_problems(record) -> tuple[list[str], list[str]]:
    """(invalid, failed) for a controller record.

    ``invalid`` lists form errors: such a record is not evidence at all.
    ``failed`` lists required items the owner reported as FAIL (also an
    optional item reported FAIL: a feature the engine has that did not work).
    """
    if not isinstance(record, dict):
        return ["controller evidence is not a record"], []
    bad = []
    extra = sorted(set(record) - CONTROLLER_KEYS)
    if extra:
        bad.append(f"unexpected controller fields: {extra}")
    missing = sorted(CONTROLLER_KEYS - set(record))
    if missing:
        bad.append(f"missing controller fields: {missing}")
    if record.get("schema") != CONTROLLER_SCHEMA or type(record.get("schema")) is not int:
        bad.append(f"controller schema must be {CONTROLLER_SCHEMA}")
    if not isinstance(record.get("recorded_by"), str) or not record.get("recorded_by"):
        bad.append("recorded_by missing")
    if not isinstance(record.get("game"), str) or not GAME_ID.fullmatch(record["game"]):
        bad.append("game is not a game id")
    if not SHA256.fullmatch(str(record.get("artifact_sha256", ""))):
        bad.append("artifact_sha256 is not a SHA-256")
    if not isinstance(record.get("recorded_at"), str) or not record["recorded_at"]:
        bad.append("recorded_at missing")
    if not isinstance(record.get("session"), dict):
        bad.append("session missing")
    suitable = record.get("controller_suitable")
    if type(suitable) is not bool:
        bad.append("controller_suitable must be true or false")
    results = record.get("results")
    notes = record.get("notes")
    if not isinstance(notes, dict) or not all(
            k in CONTROLLER_ITEMS and isinstance(v, str) and len(v) <= MAX_NOTE
            for k, v in notes.items()):
        bad.append("notes must map checklist items to short text")
        notes = {}
    if not isinstance(results, dict) or set(results) != set(CONTROLLER_ITEMS):
        bad.append(f"results must cover exactly {list(CONTROLLER_ITEMS)}")
        return bad, []
    controller, rationale = record.get("controller"), record.get("rationale")
    if suitable is True:
        if (not isinstance(controller, dict) or set(controller) != {"model", "transport"}
                or controller.get("model") not in CONTROLLER_MODELS
                or controller.get("transport") not in TRANSPORTS):
            bad.append(f"controller must name a model in {list(CONTROLLER_MODELS)} "
                       f"and a transport in {list(TRANSPORTS)}")
        if rationale not in ("", None):
            bad.append("rationale is only for a game that is not controller-suitable")
    elif suitable is False:
        if controller is not None:
            bad.append("a game that is not controller-suitable records no controller")
        if not isinstance(rationale, str) or len(rationale.strip()) < 10:
            bad.append("not controller-suitable needs a rationale (at least 10 characters)")
    failed = []
    for item in CONTROLLER_ITEMS:
        status = results[item]
        if suitable is False and item in CONTROLLER_ONLY_ITEMS:
            allowed = (NOT_APPLICABLE,)
        elif item in OPTIONAL_ITEMS:
            allowed = (PASS, FAIL, UNSUPPORTED)
        else:
            allowed = (PASS, FAIL)
        if status not in allowed:
            bad.append(f"{item}: {status!r} is not one of {list(allowed)}")
            continue
        if status == UNSUPPORTED and not str(notes.get(item, "")).strip():
            bad.append(f"{item}: UNSUPPORTED needs a note saying what the engine lacks")
        if status == FAIL:
            failed.append(f"{item}: FAIL")
    return bad, failed


def schema_of(record: dict) -> int:
    """The evidence schema of a record: 1 when it predates versioning."""
    version = record.get("evidence_schema", 1)
    if type(version) is not int or version not in CHECKS_BY_SCHEMA:
        raise EvidenceError(f"unknown evidence schema: {version!r}")
    return version


def read_evidence(data) -> dict:
    """A published ``evidence.json`` in a uniform shape, whatever its schema.

    {"schema": n, "checks": {...}, "controller": record or None,
    "qualified": bool, "reasons": [...]}. Schema 1 records (no controller
    evidence) stay readable; an unknown future schema is an EvidenceError,
    never a guess.
    """
    if not isinstance(data, dict):
        raise EvidenceError("evidence is not a record")
    version = schema_of(data)
    reasons = evaluate(data)
    return {"schema": version, "checks": dict(data.get("checks") or {}),
            "controller": data.get("controller") if version >= 2 else None,
            "qualified": not reasons, "reasons": reasons}


def digest_record(record: dict) -> str:
    payload = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def tree_modes(root: Path) -> dict[str, bool]:
    """Which files are executable, by relative path."""
    root = Path(root)
    return {p.relative_to(root).as_posix(): bool(p.lstat().st_mode & 0o100)
            for p in sorted(root.rglob("*")) if p.is_file() and not p.is_symlink()}


def tree_digest(root: Path, *, allow_links: bool = False,
                exec_override: dict[str, bool] | None = None) -> str:
    """SHA-256 over sorted relative paths, executable bit and file content.

    Rejects symlinks, special files, hard-linked files and oversized trees: an
    installed tree must be plain data reproducible from its digest.
    ``allow_links`` tolerates hard links only (the Nix store dedups files); it
    is for verifying public source trees, never for installed trees.
    """
    root = Path(root)
    entries, total = [], 0
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs.sort()
        for name in sorted(dirs + files):
            path = Path(directory, name)
            info = path.lstat()
            if stat.S_ISDIR(info.st_mode):
                continue
            if not stat.S_ISREG(info.st_mode) or (info.st_nlink != 1 and not allow_links):
                raise EvidenceError(f"unsafe entry in tree: {path.relative_to(root)}")
            total += info.st_size
            if len(entries) >= MAX_FILES or total > MAX_BYTES:
                raise EvidenceError("tree exceeds limits")
            rel = path.relative_to(root).as_posix()
            # ``exec_override`` supplies the intended modes for a filesystem that
            # cannot carry them (the NAS mount forces file_mode=0664).
            executable = exec_override.get(rel, False) if exec_override is not None \
                else bool(info.st_mode & 0o100)
            entries.append((rel, executable, path))
    outer = hashlib.sha256()
    for rel, executable, path in sorted(entries, key=lambda e: e[0]):
        inner = hashlib.sha256()
        with open(path, "rb") as stream:
            for block in iter(lambda: stream.read(1 << 20), b""):
                inner.update(block)
        outer.update(f"{rel}\0{int(executable)}\0{inner.hexdigest()}\n".encode())
    return outer.hexdigest()


def evaluate(record: dict) -> list[str]:
    """Return the reasons the record blocks promotion; empty means qualified.

    Judged by the record's own schema (see schema_of). Schema 2 also needs a
    well-formed owner-flow controller record whose required items all PASS.
    """
    try:
        version = schema_of(record)
    except EvidenceError as exc:
        return [str(exc)]
    required = CHECKS_BY_SCHEMA[version]
    reasons = []
    for key in BINDINGS:
        if not isinstance(record.get(key), str) or not record[key]:
            reasons.append(f"missing binding: {key}")
    if not SHA256.fullmatch(str(record.get("artifact_sha256", ""))):
        reasons.append("artifact_sha256 is not a SHA-256")
    checks = record.get("checks")
    if not isinstance(checks, dict):
        return reasons + ["missing checks"]
    for name in required:
        status = checks.get(name)
        if status not in STATUSES:
            reasons.append(f"{name}: missing or invalid status")
        elif status != PASS:
            reasons.append(f"{name}: {status}")
    for name in checks:
        if name not in required:
            reasons.append(f"{name}: unexpected check")
    if version >= 2:
        controller = record.get("controller")
        invalid, failed = controller_problems(controller)
        reasons += [f"controller evidence: {r}" for r in invalid + failed]
        if isinstance(controller, dict):
            if controller.get("recorded_by") != OWNER_FLOW:
                reasons.append("controller evidence was not recorded by the owner's accept checklist")
            if controller.get("artifact_sha256") != record.get("artifact_sha256"):
                reasons.append("controller evidence names a different artifact")
    return reasons
