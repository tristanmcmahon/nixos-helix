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
from .publish import GAME, PublishError, read_pointer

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
    tree = library / game / "versions" / pointer["version"] / "tree"
    try:
        if tree_digest(tree) != pointer["version"]:
            raise LaunchError("installed version failed digest verification")
    except (EvidenceError, OSError) as exc:
        raise LaunchError(f"installed version unreadable: {exc}") from exc
    exe = tree / ENTRYPOINTS[game]
    if not exe.is_file() or not os.access(exe, os.X_OK):
        raise LaunchError("entrypoint missing or not executable")
    save_dir = saves / game
    if saves.is_symlink() or not saves.is_dir():
        raise LaunchError("saves directory unavailable; refusing to create or fall back")
    save_dir.mkdir(exist_ok=True)
    return Launch(argv=(str(exe), "--savepath", str(save_dir)),
                  env={"HOME": str(save_dir), "XDG_DATA_HOME": str(save_dir)},
                  cwd=tree, version=pointer["version"])
