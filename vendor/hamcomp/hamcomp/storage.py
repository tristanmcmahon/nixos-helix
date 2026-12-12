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

from .paths import (NAS_MOUNT, ROM_MOUNT, NVME_MOUNT, NAS_STATE, WORKSPACE, WORKSPACE_IMAGE,
                    WORKSPACE_MIN, GIB, WORKSPACE_LIMIT, Paths)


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
            # The library lives in nas1/roms; the dedicated "roms" share is
            # an empty placeholder (see nixos-helix docs/emulation.md).
            with _nas_directory(paths.roms, ROM_MOUNT, "nas1/roms") as archive:
                yield replace(paths, state=state, roms=archive)
        else:
            yield replace(paths, state=state)


def verify_workspace(mounts: dict[int, Mount], backing_of, image_dev: int, image_size: int,
                     total_bytes: int, nvme_dev: int, workspace_dev: int) -> int:
    """Pure check that WORKSPACE is the fixed-size loop image. Returns its size.

    ``backing_of(device)`` maps a loop device path to its backing file. Every
    argument is read by the caller from the host, so fixtures can exercise
    each failure without privileges.
    """
    found = [m for m in mounts.values() if m.point == WORKSPACE]
    if len(found) != 1:
        raise StorageError("workspace is not a dedicated mount")
    mount = found[0]
    if mount.fs != "ext4" or "rw" not in mount.options or not mount.source.startswith("/dev/loop"):
        raise StorageError("workspace must be a read-write ext4 loop mount")
    if backing_of(mount.source) != WORKSPACE_IMAGE:
        raise StorageError("workspace is backed by an unexpected file")
    if image_dev != nvme_dev:
        raise StorageError("workspace image is not on Helix games_nvme")
    if not WORKSPACE_MIN <= image_size <= WORKSPACE_LIMIT:
        raise StorageError("workspace image size is outside the approved bounds")
    if total_bytes > image_size:
        raise StorageError("workspace filesystem exceeds its image")
    return image_size


def _loop_backing(device: str) -> Path | None:
    try:
        text = Path(f"/sys/block/{Path(device).name}/loop/backing_file").read_text().strip()
    except OSError:
        return None
    return Path(text)


def storage_check(paths: Paths) -> dict[str, int]:
    """Inspect actual mounts and available space; create nothing."""
    validate_layout(paths)
    with checked_state(replace(paths, production=True), roms=True):
        mounts = parse_mountinfo(Path("/proc/self/mountinfo").read_text())
        expected = Path("/dev/disk/by-uuid/d07ac88e-34f6-4d56-9941-5ceaf52fd6bb")
        device = expected.stat()
        if not stat.S_ISBLK(device.st_mode):
            raise StorageError("games_nvme UUID is not a block device")
        with _directory(paths.workspace, paths.workspace, {"ext4"}, writable=True) as workspace:
            image = WORKSPACE_IMAGE.lstat()
            if not stat.S_ISREG(image.st_mode):
                raise StorageError("workspace image is not a regular file")
            vfs = os.statvfs(workspace)
            size = verify_workspace(mounts, _loop_backing, image.st_dev, image.st_size,
                                    vfs.f_blocks * vfs.f_frsize, device.st_rdev,
                                    workspace.stat().st_dev)
            return {"workspace_bytes": size, "workspace_free_bytes": vfs.f_bavail * vfs.f_frsize,
                    "hard_ceiling_bytes": size}
