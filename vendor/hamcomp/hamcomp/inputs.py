"""Prepare a verified SM64 US ROM in an isolated local build workspace.

No acquisition, network, subprocess, or publication. A cache match is only a
hint; the actual bytes are checked again immediately before build input use.
"""
from __future__ import annotations

import hashlib
import os
import stat as stat_mod
from pathlib import Path
import tempfile
import lzma
import zipfile
import zlib

from pathlib import PurePosixPath

from .romscan import N64_V64, N64_N64, ZIP_MEMBER_SUFFIXES, _swap16, _swap32

SM64_US_SHA1 = "9bef1128717f958171a4afac3ed78ee2bb4e86ce"
SM64_US_SIZE = 8 * 1024 * 1024


class InputError(ValueError):
    pass


def _read_exact(stream, size: int) -> bytes:
    data = stream.read(size + 1)
    if len(data) != size:
        raise InputError("ROM length does not match reviewed recipe")
    return data


def _normalise(data: bytes) -> bytes:
    """romscan.sha1_stream's rule, byte for byte: an N64 dump in a swapped byte order has its whole 4-byte
    groups swapped to big-endian (a ragged tail passes through unchanged); any other cartridge (SNES,
    Genesis, a big-endian N64 dump, ...) is returned unchanged. Lengths are bounded by the manifest
    (a [[rom]] size is a multiple of 4)."""
    magic = data[:4]
    if magic in (N64_V64, N64_N64):
        aligned = len(data) - len(data) % 4
        swap = _swap16 if magic == N64_V64 else _swap32
        return swap(data[:aligned]) + data[aligned:]
    return data


def _rom_members(archive: zipfile.ZipFile) -> list:
    """The zip members to consider: files with a ROM suffix, as romscan.hash_file picks them (a readme or a
    picture beside the ROM is ignored). A zip holding exactly one file with some other suffix (or none)
    still offers that file, as before (find_rom reads archive globs directly); the inventory does
    not index such a zip, so play and smoke never reach it through the inventory. Its hash decides."""
    files = [m for m in archive.infolist() if not m.is_dir()]
    roms = [m for m in files if PurePosixPath(m.filename).suffix.lower() in ZIP_MEMBER_SUFFIXES]
    return roms if roms or len(files) != 1 else files


def normalized_rom(path: Path, *, expected_sha1: str, size: int) -> bytes:
    if size <= 0 or size > 64 * 1024 * 1024:
        raise InputError("unsupported ROM size")
    if path.is_symlink() or not path.is_file():
        raise InputError("ROM input must be a regular file")
    try:
        if path.suffix.lower() == ".zip":
            with zipfile.ZipFile(path) as archive:
                members = _rom_members(archive)
                if len(members) != 1 or members[0].file_size != size:
                    raise InputError("ZIP must contain one correctly sized ROM")
                with archive.open(members[0]) as stream:
                    data = _read_exact(stream, size)
        else:
            with path.open("rb") as stream:
                data = _read_exact(stream, size)
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error, lzma.LZMAError, UnicodeDecodeError) as exc:
        raise InputError("cannot read ROM input") from exc
    data = _normalise(data)
    if hashlib.sha1(data).hexdigest() != expected_sha1:
        raise InputError("ROM hash does not match reviewed recipe")
    return data


MAX_ROM_BYTES = 64 * 1024 * 1024


def provision_rom(source: Path, sha1s, directory: Path, name: str) -> Path:
    """Write a verified copy of a ROM to ``directory/name`` (mode 0600).

    ``source`` is a plain ROM or a zip holding one ROM member (see _rom_members), at most 64 MiB. An N64
    dump in either swapped byte order is normalised to big-endian; any other
    cartridge (SNES, Genesis, ...) is copied unchanged. This is exactly how
    ``romscan.sha1_stream`` hashes the inventory, so the SHA-1 of the written
    bytes must be one of ``sha1s`` (the verification is the same for every
    platform). The write goes via a temporary file in ``directory`` and a
    rename, so no partial or unverified file ever appears under ``name``.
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
                members = _rom_members(archive)
                if len(members) != 1 or members[0].file_size > MAX_ROM_BYTES:
                    raise InputError("ZIP must contain one ROM of at most 64 MiB")
                with archive.open(members[0]) as stream:
                    data = stream.read(MAX_ROM_BYTES + 1)
        else:
            with source.open("rb") as stream:
                data = stream.read(MAX_ROM_BYTES + 1)
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error, lzma.LZMAError, UnicodeDecodeError) as exc:
        raise InputError("cannot read ROM input") from exc
    if len(data) > MAX_ROM_BYTES:
        raise InputError("ROM larger than 64 MiB")
    if len(data) < 4:
        raise InputError("unsupported ROM size")
    data = _normalise(data)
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


def provision_named(source: Path, sha1s, size, directory: Path, name: str) -> Path:
    """A verified per-launch copy of one exact named file (owner decision 7): exact ``size`` (when given) and a SHA-1 in
    ``sha1s``, written to ``directory/name`` (0600) via an exclusive temporary file and a rename, so no unverified copy
    ever appears. The source is opened without following a final symbolic link and must be a regular file; reading
    stops one byte past the declared size, so a file growing during the copy cannot fill the runtime folder."""
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\0" in name:
        raise InputError("the runtime target must be one safe path component")
    final = Path(directory) / name
    tmp = Path(directory) / f".{name}.partial"
    try:
        src = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as exc:
        raise InputError(f"{Path(source).name}: {exc}") from exc
    try:
        st = os.fstat(src)
        if not stat_mod.S_ISREG(st.st_mode):
            raise InputError(f"{Path(source).name}: not a regular file")
        if size is not None and st.st_size != size:
            raise InputError(f"{Path(source).name}: {st.st_size} bytes, the recipe declares {size}")
        limit = (size if size is not None else st.st_size) + 1
        h, total = hashlib.sha1(), 0
        dst = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            while total < limit:
                chunk = os.read(src, min(1 << 20, limit - total))
                if not chunk:
                    break
                total += len(chunk)
                h.update(chunk)
                os.write(dst, chunk)
        finally:
            os.close(dst)
        if size is not None and total != size:
            raise InputError(f"{Path(source).name}: changed size while being copied")
        if h.hexdigest() not in {str(x).lower() for x in sha1s}:
            raise InputError(f"{Path(source).name}: SHA-1 does not match the recipe")
        os.replace(tmp, final)
    finally:
        os.close(src)
        if tmp.exists() or tmp.is_symlink():
            tmp.unlink()
    return final
