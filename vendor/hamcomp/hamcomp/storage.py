"""Read-only mount preflight and pinned state directory for supervised CLI use.

This is not the autonomous quota, sandbox or publication authority.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, replace
import os
from pathlib import Path
import re
import stat

from .paths import NAS_MOUNT, ROM_MOUNT, NVME_MOUNT, NAS_STATE, WORKSPACE, GIB, WORKSPACE_LIMIT, Paths


class StorageError(RuntimeError):
    pass


@dataclass(frozen=True)
class Mount:
    id: int
    point: Path
    fs: str
    source: str
    options: tuple[str, ...]


def _unescape(value: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), value)


def parse_mountinfo(text: str) -> dict[int, Mount]:
    mounts = {}
    for line in text.splitlines():
        left, right = line.split(" - ", 1)
        a, b = left.split(), right.split()
        m = Mount(int(a[0]), Path(_unescape(a[4])), b[0],
                  _unescape(b[1]), tuple(a[5].split(",")))
        mounts[m.id] = m
    return mounts


def _mount_for_fd(fd: int) -> Mount:
    info = Path(f"/proc/self/fdinfo/{fd}").read_text()
    match = re.search(r"^mnt_id:\s*(\d+)$", info, re.MULTILINE)
    if not match:
        raise StorageError("cannot establish directory mount identity")
    mounts = parse_mountinfo(Path("/proc/self/mountinfo").read_text())
    mount = mounts.get(int(match.group(1)))
    if mount is None:
        raise StorageError("directory mount no longer present")
    return mount


def require_mount(mount: Mount, point: Path, fs: set[str],
                  source: str | None = None, writable: bool = False) -> None:
    if mount.point != point or mount.fs not in fs or (source is not None and mount.source != source):
        raise StorageError(f"wrong mount for {point}: {mount.point} {mount.fs} {mount.source}")
    if writable and "rw" not in mount.options:
        raise StorageError(f"mount is read-only: {point}")


def validate_layout(paths: Paths) -> None:
    if (paths.roms, paths.state, paths.workspace) != (ROM_MOUNT, NAS_STATE, WORKSPACE):
        raise StorageError("production paths must match the approved Helix storage layout")


@contextmanager
def _directory(path: Path, point: Path, fs: set[str],
               source: str | None = None, writable: bool = False):
    # Opening pins the underlying mount and directory. Do not create missing
    # directories: provisioning is a separate attended operation.
    if path.resolve(strict=True) != path:
        raise StorageError(f"symlink or noncanonical storage path: {path}")
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        require_mount(_mount_for_fd(fd), point, fs, source, writable)
        pinned = Path(f"/proc/self/fd/{fd}")
        if writable and not os.access(pinned, os.W_OK | os.X_OK):
            raise StorageError(f"directory is not writable: {path}")
        yield pinned
    finally:
        os.close(fd)


@contextmanager
def _nas_directory(path: Path, point: Path, share: str, writable: bool = False):
    with _directory(path, point, {"cifs", "smb3"}, f"//192.168.1.8/{share}", writable) as pinned:
        yield pinned


def _metadata_guard(state: Path) -> None:
    # The current metadata format uses these fixed filenames. Reject links and
    # unexpected objects before passing them to legacy readers/writers.
    for name in ("rom-hashes.json", "rom-hashes.tmp", "candidates.json", "candidates.tmp"):
        try:
            info = (state / name).lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise StorageError(f"unsafe metadata entry: {name}")


@contextmanager
def checked_state(paths: Paths, *, roms: bool = False):
    if not paths.production:
        yield paths
        return
    validate_layout(paths)
    with _nas_directory(paths.state, NAS_MOUNT, "nas1", True) as state:
        _metadata_guard(state)
        if roms:
            # Pin the archive as well; keep logical ROM paths in the index.
            with _nas_directory(paths.roms, ROM_MOUNT, "roms") as archive:
                yield replace(paths, state=state, roms=archive)
        else:
            yield replace(paths, state=state)


def storage_check(paths: Paths) -> dict[str, int]:
    """Inspect actual mounts and available space; create nothing."""
    validate_layout(paths)
    with checked_state(replace(paths, production=True), roms=True):
        with _directory(paths.workspace, NVME_MOUNT, {"ext4"}, writable=True) as workspace:
            expected = Path("/dev/disk/by-uuid/d07ac88e-34f6-4d56-9941-5ceaf52fd6bb")
            device = expected.stat()
            if not stat.S_ISBLK(device.st_mode) or workspace.stat().st_dev != device.st_rdev:
                raise StorageError("workspace is not on Helix games_nvme UUID")
            vfs = os.statvfs(workspace)
            total = vfs.f_blocks * vfs.f_frsize
            free = vfs.f_bavail * vfs.f_frsize
            reserve = max(50 * GIB, (total + 9) // 10)
            return {"free_bytes": free, "headroom_bytes": reserve,
                    "headroom_limited_ceiling_bytes": min(WORKSPACE_LIMIT, max(0, free - reserve))}
