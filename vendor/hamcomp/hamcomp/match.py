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


def evaluate(manifest: Manifest, index: dict[str, list[str]], roms=None) -> Status:
    """``roms`` (the archive root) lets a named-file requirement be checked: the exact file exists at its declared size.
    Its SHA-1 is verified when it is provisioned for a launch or a smoke (hashing large archives on every status call
    would be slow). Without ``roms`` a named requirement is reported missing, never assumed."""
    from . import asset_roots
    found: dict[str, str] = {}
    missing: list[str] = []
    for req in manifest.roms:
        if getattr(req, "named", None):
            hit = None
            if roms is not None:
                try:
                    p = asset_roots.named_file(roms, req.named)
                    if req.size is None or p.stat().st_size == req.size:
                        hit = str(p)
                except OSError:
                    hit = None
            if hit:
                found[req.name] = hit
            else:
                missing.append(f"{req.name} ({req.region}): {req.named}")
            continue
        hit = next((index[h][0] for h in req.sha1 if h in index), None)
        if hit:
            found[req.name] = hit
        else:
            missing.append(f"{req.name} ({req.region}) sha1 {req.sha1[0]}")
    return Status(manifest, not missing, found, tuple(missing))
