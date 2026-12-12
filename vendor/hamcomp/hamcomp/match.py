"""Decide whether each project can run with the ROMs on hand."""

from __future__ import annotations

from dataclasses import dataclass

from .manifest import Manifest


@dataclass(frozen=True)
class Status:
    manifest: Manifest
    ready: bool
    found: dict[str, str]  # requirement name -> path of the matching ROM
    missing: tuple[str, ...]  # human-readable "needs" lines


def evaluate(manifest: Manifest, index: dict[str, list[str]]) -> Status:
    found: dict[str, str] = {}
    missing: list[str] = []
    for req in manifest.roms:
        hit = next((index[h][0] for h in req.sha1 if h in index), None)
        if hit:
            found[req.name] = hit
        else:
            missing.append(f"{req.name} ({req.region}) sha1 {req.sha1[0]}")
    return Status(manifest, not missing, found, tuple(missing))
