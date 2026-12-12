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


def prepare_sm64_us(source: Path, workspace: Path) -> str:
    """Write only to an existing isolated workspace, never overwrite a file.

    Caller owns sandbox/mount and workspace admission. Return SHA-256 of the
    exact bytes staged; no ROM material belongs in Git or remote inference.
    """
    if workspace.is_symlink() or not workspace.is_dir():
        raise InputError("workspace must be a real, existing directory")
    target = workspace / "baserom.us.z64"
    data = normalized_rom(source, expected_sha1=SM64_US_SHA1, size=SM64_US_SIZE)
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
