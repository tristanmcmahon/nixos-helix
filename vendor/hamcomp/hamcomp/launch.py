"""Resolve how to launch the current published version of a game.

Pure resolution: verifies the published tree against its content-addressed
digest and returns argv/env/cwd. It never starts a process, never writes, and
keeps mutable saves in a tree separate from immutable versions.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

from .evidence import EvidenceError, tree_digest
from .publish import GAME, PublishError, read_pointer, version_digest, version_modes

ENTRYPOINTS = {"sm64ex": "sm64.us.f3dex2e"}


class LaunchError(RuntimeError):
    pass


@dataclass(frozen=True)
class Launch:
    argv: tuple[str, ...]
    env: dict[str, str]
    cwd: Path
    version: str


def resolve(library: Path, saves: Path, game: str) -> Launch:
    if not GAME.fullmatch(game) or game not in ENTRYPOINTS:
        raise LaunchError("unknown game")
    try:
        pointer = read_pointer(library / game)
    except PublishError as exc:
        raise LaunchError(str(exc)) from exc
    if pointer is None:
        raise LaunchError("not installed")
    version_dir = library / game / "versions" / pointer["version"]
    tree = version_dir / "tree"
    try:
        if version_digest(version_dir) != pointer["version"]:
            raise LaunchError("installed version failed digest verification")
    except (EvidenceError, OSError) as exc:
        raise LaunchError(f"installed version unreadable: {exc}") from exc
    exe = tree / ENTRYPOINTS[game]
    if not exe.is_file():
        raise LaunchError("entrypoint missing")
    # Executability is not required here: the NAS cannot carry the bit. Running
    # goes through stage_for_run(), which restores it on a verified local copy.
    save_dir = saves / game
    if saves.is_symlink() or not saves.is_dir():
        raise LaunchError("saves directory unavailable; refusing to create or fall back")
    save_dir.mkdir(exist_ok=True)
    return Launch(argv=(str(exe), "--savepath", str(save_dir)),
                  env={"HOME": str(save_dir), "XDG_DATA_HOME": str(save_dir)},
                  cwd=tree, version=pointer["version"])


def stage_for_run(version_dir: Path, cache: Path) -> Path:
    """Verified, disposable local copy with the intended modes restored.

    Reason (recorded, not assumed): the NAS mount forces file_mode=0664, so a
    program cannot be executed in place. The copy is re-verified against the
    version digest and reused only while it still matches.
    """
    digest = version_dir.name
    modes = version_modes(version_dir)
    target = cache / digest
    if target.is_dir() and tree_digest(target) == digest:
        return target
    import shutil
    if target.exists():
        shutil.rmtree(target)
    cache.mkdir(parents=True, exist_ok=True)
    partial = cache / f".{digest}.partial"
    if partial.exists():
        shutil.rmtree(partial)
    shutil.copytree(version_dir / "tree", partial, symlinks=False)
    for rel, executable in (modes or {}).items():
        os.chmod(partial / rel, 0o755 if executable else 0o644)
    if tree_digest(partial) != digest:
        shutil.rmtree(partial, ignore_errors=True)
        raise LaunchError("local run copy failed digest verification")
    os.rename(partial, target)
    return target
