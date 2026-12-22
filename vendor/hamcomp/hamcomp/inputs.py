"""Prepare a verified SM64 US ROM in an isolated local build workspace.

No acquisition, network, subprocess, or publication. A cache match is only a
hint; the actual bytes are checked again immediately before build input use.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import tempfile
import zipfile

from .romscan import N64_Z64, N64_V64, N64_N64, _swap16, _swap32

SM64_US_SHA1 = "9bef1128717f958171a4afac3ed78ee2bb4e86ce"
SM64_US_SIZE = 8 * 1024 * 1024


class InputError(ValueError):
    pass


def _read_exact(stream, size: int) -> bytes:
    data = stream.read(size + 1)
    if len(data) != size:
        raise InputError("ROM length does not match reviewed recipe")
    return data


def normalized_rom(path: Path, *, expected_sha1: str, size: int) -> bytes:
    if size <= 0 or size > 64 * 1024 * 1024 or size % 4:
        raise InputError("unsupported ROM size")
    if path.is_symlink() or not path.is_file():
        raise InputError("ROM input must be a regular file")
    try:
        if path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path) as archive:
                members = [m for m in archive.infolist() if not m.is_dir()]
                if len(members) != 1 or members[0].file_size != size:
                    raise InputError("ZIP must contain one correctly sized ROM")
                with archive.open(members[0]) as stream:
                    data = _read_exact(stream, size)
        else:
            with path.open("rb") as stream:
                data = _read_exact(stream, size)
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise InputError("cannot read ROM input") from exc
    magic = data[:4]
    if magic == N64_V64:
        data = _swap16(data)
    elif magic == N64_N64:
        data = _swap32(data)
    elif magic != N64_Z64:
        raise InputError("unrecognized N64 byte order")
    if hashlib.sha1(data).hexdigest() != expected_sha1:
        raise InputError("ROM hash does not match reviewed recipe")
    return data


MAX_ROM_BYTES = 64 * 1024 * 1024


def provision_rom(source: Path, sha1s, directory: Path, name: str) -> Path:
    """Write a verified, big-endian copy of a ROM to ``directory/name`` (mode 0600).

    ``source`` is a plain ROM or a one-member zip, each at most 64 MiB. The
    SHA-1 of the big-endian bytes must be one of ``sha1s``. The write goes via a
    temporary file in ``directory`` and a rename, so no partial or unverified
    file ever appears under ``name``.
    """
    wanted = {str(h).lower() for h in sha1s}
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\0" in name:
        raise InputError("ROM target must be one path component")
    if directory.is_symlink() or not directory.is_dir():
        raise InputError("ROM directory must be a real, existing directory")
    if source.is_symlink() or not source.is_file():
        raise InputError("ROM input must be a regular file")
    try:
        if source.suffix.lower() == ".zip":
            with zipfile.ZipFile(source) as archive:
                members = [m for m in archive.infolist() if not m.is_dir()]
                if len(members) != 1 or members[0].file_size > MAX_ROM_BYTES:
                    raise InputError("ZIP must contain one ROM of at most 64 MiB")
                with archive.open(members[0]) as stream:
                    data = stream.read(MAX_ROM_BYTES + 1)
        else:
            with source.open("rb") as stream:
                data = stream.read(MAX_ROM_BYTES + 1)
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise InputError("cannot read ROM input") from exc
    if len(data) > MAX_ROM_BYTES:
        raise InputError("ROM larger than 64 MiB")
    if len(data) < 4 or len(data) % 4:
        raise InputError("unsupported ROM size")
    magic = data[:4]
    if magic == N64_V64:
        data = _swap16(data)
    elif magic == N64_N64:
        data = _swap32(data)
    elif magic != N64_Z64:
        raise InputError("unrecognized N64 byte order")
    if hashlib.sha1(data).hexdigest() not in wanted:
        raise InputError("ROM hash does not match the manifest")
    fd, tmp_name = tempfile.mkstemp(prefix=".rom-", dir=directory)
    tmp = Path(tmp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        target = directory / name
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return target


def prepare_rom(source: Path, workspace: Path, *, name: str, sha1s, size: int) -> str:
    """Stage the verified ROM a source-route recipe builds against, as ``workspace/name``.

    Write only to an existing isolated workspace, never overwrite a file. The
    name, SHA-1s and size come from the game definition and its recipe.
    Caller owns sandbox/mount and workspace admission. Return SHA-256 of the
    exact bytes staged; no ROM material belongs in Git or remote inference.
    """
    if workspace.is_symlink() or not workspace.is_dir():
        raise InputError("workspace must be a real, existing directory")
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\0" in name:
        raise InputError("ROM name must be one path component")
    target = workspace / name
    data, last = None, InputError("no ROM hash to check against")
    for sha1 in sha1s:
        try:
            data = normalized_rom(source, expected_sha1=str(sha1).lower(), size=size)
            break
        except InputError as exc:
            last = exc
    if data is None:
        raise last
    fd, tmp_name = tempfile.mkstemp(prefix=".rom-", dir=workspace)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        # Atomic no-clobber link on local POSIX workspace.
        os.link(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return hashlib.sha256(data).hexdigest()


def prepare_sm64_us(source: Path, workspace: Path) -> str:
    """The sm64ex recipe's ROM (the pipeline's historical default stage_rom)."""
    return prepare_rom(source, workspace, name="baserom.us.z64", sha1s=(SM64_US_SHA1,),
                       size=SM64_US_SIZE)
