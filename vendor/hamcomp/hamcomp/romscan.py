"""Hash the ROM archive, read-only, with a cache keyed on file identity.

N64 dumps exist in three byte orders; decomps expect big-endian (.z64), so N64
images are normalised before hashing. Plain files and single-member zips are
supported; anything else is skipped rather than guessed at.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
import zlib
from pathlib import Path, PurePosixPath

CHUNK = 1 << 20
ROM_SUFFIXES = {".z64", ".v64", ".n64", ".sfc", ".smc", ".gba", ".gb", ".gbc", ".nds",
                ".nes", ".iso", ".bin", ".md", ".gen", ".zip"}
ZIP_MEMBER_SUFFIXES = ROM_SUFFIXES - {".zip"}
# First four bytes of the three N64 byte orders.
N64_Z64 = bytes.fromhex("80371240")
N64_V64 = bytes.fromhex("37804012")
N64_N64 = bytes.fromhex("40123780")


def _swap16(block: bytes) -> bytes:
    out = bytearray(block)
    out[0::2], out[1::2] = block[1::2], block[0::2]
    return bytes(out)


def _swap32(block: bytes) -> bytes:
    out = bytearray(block)
    out[0::4], out[1::4], out[2::4], out[3::4] = block[3::4], block[2::4], block[1::4], block[0::4]
    return bytes(out)


def sha1_stream(stream) -> str:
    """SHA-1 of a stream, normalising N64 byte order to big-endian."""
    head = stream.read(4)
    fix = {N64_V64: _swap16, N64_N64: _swap32}.get(head)
    digest = hashlib.sha1()
    buffer = head
    while True:
        data = stream.read(CHUNK)
        buffer += data
        # Swaps work on whole 4-byte groups, so carry any remainder forward.
        keep = len(buffer) % 4 if data else 0
        body, buffer = buffer[: len(buffer) - keep], buffer[len(buffer) - keep :]
        if fix:
            aligned = len(body) - len(body) % 4  # only the final chunk can be ragged
            body = fix(body[:aligned]) + body[aligned:]
        digest.update(body)
        if not data:
            return digest.hexdigest()


def hash_file(path: Path) -> str | None:
    """Hash a ROM file or the sole member of a zip; None when unsupported."""
    if path.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(path) as archive:
                members = [
                    m for m in archive.infolist()
                    if not m.is_dir()
                    and PurePosixPath(m.filename).suffix.lower() in ZIP_MEMBER_SUFFIXES
                ]
                if len(members) != 1:
                    return None
                with archive.open(members[0]) as stream:
                    return sha1_stream(stream)
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, zlib.error):
            return None
    with path.open("rb") as stream:
        return sha1_stream(stream)


def scan(roms: Path, cache_path: Path, *, logical_root: Path | None = None) -> dict[str, list[str]]:
    """Return {sha1: [paths]} for the archive, hashing only new or changed files."""
    try:
        cache = json.loads(cache_path.read_text())
    except (OSError, json.JSONDecodeError):
        cache = {}
    if not isinstance(cache, dict):
        cache = {}
    fresh: dict[str, dict] = {}
    for path in sorted(roms.rglob("*")):
        if path.is_symlink() or not path.is_file() or path.suffix.lower() not in ROM_SUFFIXES:
            continue
        stat = path.stat()
        key = str(logical_root / path.relative_to(roms)) if logical_root else str(path)
        entry = cache.get(key)
        if (
            isinstance(entry, dict)
            and type(entry.get("size")) is int
            and type(entry.get("mtime_ns")) is int
            and "sha1" in entry
            and entry["size"] == stat.st_size
            and entry["mtime_ns"] == stat.st_mtime_ns
        ):
            fresh[key] = entry
            continue
        # Unsupported files are cached with a null digest so they are not retried.
        fresh[key] = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns, "sha1": hash_file(path)}
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(fresh, indent=1, sort_keys=True))
    tmp.replace(cache_path)  # publish only a complete cache
    index: dict[str, list[str]] = {}
    for path, entry in fresh.items():
        if entry["sha1"]:
            index.setdefault(entry["sha1"], []).append(path)
    return index
