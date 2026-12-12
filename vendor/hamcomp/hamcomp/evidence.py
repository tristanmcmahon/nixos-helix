"""Digest-bound evidence for a candidate build (the immutable contract).

Pure deterministic code: no model output decides anything here. Any required
check that is not PASS blocks promotion; unknown statuses are not PASS.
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
    """Return the reasons the record blocks promotion; empty means qualified."""
    reasons = []
    for key in BINDINGS:
        if not isinstance(record.get(key), str) or not record[key]:
            reasons.append(f"missing binding: {key}")
    if not SHA256.fullmatch(str(record.get("artifact_sha256", ""))):
        reasons.append("artifact_sha256 is not a SHA-256")
    checks = record.get("checks")
    if not isinstance(checks, dict):
        return reasons + ["missing checks"]
    for name in REQUIRED_CHECKS:
        status = checks.get(name)
        if status not in STATUSES:
            reasons.append(f"{name}: missing or invalid status")
        elif status != PASS:
            reasons.append(f"{name}: {status}")
    for name in checks:
        if name not in REQUIRED_CHECKS:
            reasons.append(f"{name}: unexpected check")
    return reasons
