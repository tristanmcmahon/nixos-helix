"""Transactional publication of a qualified tree into the game library.

The trusted publisher (not the build worker) calls this with an exact approved
digest. Versions are immutable and content-addressed; only a small pointer file
changes, atomically, and only after the destination copy is fully verified.
Saves live in a separate tree and are never touched. Nothing is deleted.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from .evidence import (EVIDENCE_SCHEMA, EvidenceError, SHA256, digest_record, evaluate, tree_digest,
                       tree_modes)

GAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


class PublishError(RuntimeError):
    pass


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_json_atomic(path: Path, data: dict) -> None:
    fd, name = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(data, stream, sort_keys=True, indent=1)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        _fsync_dir(path.parent)
    finally:
        Path(name).unlink(missing_ok=True)


def version_modes(version_dir: Path) -> dict[str, bool] | None:
    try:
        data = json.loads((version_dir / "modes.json").read_text())
    except FileNotFoundError:
        return None
    if not isinstance(data, dict) or not all(isinstance(v, bool) for v in data.values()):
        raise PublishError("invalid modes record")
    return data


def version_digest(version_dir: Path) -> str:
    """Digest of a published version, honouring its recorded intended modes."""
    return tree_digest(version_dir / "tree", exec_override=version_modes(version_dir))


def read_pointer(game_dir: Path) -> dict | None:
    try:
        data = json.loads((game_dir / "current.json").read_text())
    except FileNotFoundError:
        return None
    if (not isinstance(data, dict) or not SHA256.fullmatch(str(data.get("version", "")))
            or data.get("previous") not in (None,) and not SHA256.fullmatch(str(data.get("previous")))):
        raise PublishError("invalid version pointer")
    return data


def publish(library: Path, game: str, staged: Path, record: dict, approved_sha256: str, *,
            key: bytes | None = None, now=None) -> str:
    """Publish ``staged`` as an immutable version; return its digest.

    Only evidence schema 2 is publishable, and its owner-flow controller
    evidence is re-verified here with the verifier ``key`` (without it nothing
    is published). Older schemas stay readable (evidence.read_evidence) but
    can never be published again.
    """
    if not GAME.fullmatch(game):
        raise PublishError("invalid game id")
    if not isinstance(record, dict) or record.get("evidence_schema") != EVIDENCE_SCHEMA:
        raise PublishError(f"only evidence schema {EVIDENCE_SCHEMA} (with the owner's controller "
                           "evidence) can be published")
    reasons = evaluate(record)
    if reasons:
        raise PublishError("evidence does not qualify: " + "; ".join(reasons))
    if not key:
        raise PublishError("publication needs the verifier key to check the controller evidence")
    from datetime import datetime, timezone
    from . import verifier                      # imported here: verifier imports this module
    try:
        verifier.check_controller_evidence(
            record["controller"], key=key, game=game, artifact_sha256=record["artifact_sha256"],
            approver=record.get("approver"), now=now or datetime.now(timezone.utc))
    except verifier.VerifierError as exc:
        raise PublishError(f"controller evidence refused: {exc}") from exc
    # Revalidate everything immediately before the transaction.
    try:
        actual = tree_digest(staged)
    except EvidenceError as exc:
        raise PublishError(str(exc)) from exc
    if not (actual == approved_sha256 == record["artifact_sha256"]):
        raise PublishError("staged tree, approval and evidence digests differ")

    game_dir = library / game
    versions = game_dir / "versions"
    versions.mkdir(parents=True, exist_ok=True)
    final = versions / actual
    if not final.exists():
        # Stage on the destination filesystem so the final rename is atomic.
        scratch = Path(tempfile.mkdtemp(prefix=".incoming-", dir=versions))
        try:
            shutil.copytree(staged, scratch / "tree", symlinks=False)
            # The destination (an SMB mount) may not carry execute bits: record the
            # intended modes and verify the copy against them.
            modes = tree_modes(staged)
            _write_json_atomic(scratch / "modes.json", modes)
            _write_json_atomic(scratch / "evidence.json", {**record, "evidence_sha256": digest_record(record)})
            if tree_digest(scratch / "tree", exec_override=modes) != actual:
                raise PublishError("destination digest mismatch after copy")
            os.rename(scratch, final)
            _fsync_dir(versions)
        except BaseException:
            shutil.rmtree(scratch, ignore_errors=True)
            raise
    elif version_digest(final) != actual:
        raise PublishError("existing version is corrupt; refusing to replace it")

    pointer = read_pointer(game_dir)
    if pointer and pointer["version"] == actual:
        return actual
    _write_json_atomic(game_dir / "current.json",
                       {"version": actual, "previous": pointer["version"] if pointer else None})
    return actual


def rollback(library: Path, game: str) -> str:
    """Point back to the previous known-good version after verifying it."""
    game_dir = library / game
    pointer = read_pointer(game_dir)
    if not pointer or not pointer["previous"]:
        raise PublishError("no previous version to roll back to")
    previous = game_dir / "versions" / pointer["previous"]
    if not previous.is_dir() or version_digest(previous) != pointer["previous"]:
        raise PublishError("previous version missing or corrupt")
    _write_json_atomic(game_dir / "current.json",
                       {"version": pointer["previous"], "previous": pointer["version"]})
    return pointer["previous"]
