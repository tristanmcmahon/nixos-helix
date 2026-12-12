"""Project manifests: one TOML file per decompilation project or port.

Validation is deliberately strict. A manifest that is not admissible is
reported, never half-loaded.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

SHA1 = re.compile(r"^[0-9a-f]{40}$")
ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
KINDS = {"port", "matching-decomp", "enhancement", "randomiser", "recomp"}
STABILITY = {"stable", "beta", "experimental", "weird"}


class ManifestError(ValueError):
    pass


@dataclass(frozen=True)
class RomRequirement:
    name: str
    region: str
    sha1: tuple[str, ...]  # any one match satisfies the requirement


@dataclass(frozen=True)
class Manifest:
    id: str
    name: str
    platform: str
    kind: str
    repo: str
    stability: str
    tags: tuple[str, ...]
    roms: tuple[RomRequirement, ...]
    asset_pattern: str | None = None
    launch: tuple[str, ...] = field(default_factory=tuple)


def _require(data: dict, key: str, kind: type, where: str):
    if key not in data:
        raise ManifestError(f"{where}: missing '{key}'")
    if not isinstance(data[key], kind):
        raise ManifestError(f"{where}: '{key}' must be {kind.__name__}")
    return data[key]


def parse(data: dict, source: str = "manifest") -> Manifest:
    pid = _require(data, "id", str, source)
    if not ID.match(pid):
        raise ManifestError(f"{source}: id '{pid}' must be lowercase letters, digits and hyphens")
    kind = _require(data, "kind", str, source)
    if kind not in KINDS:
        raise ManifestError(f"{source}: kind '{kind}' not in {sorted(KINDS)}")
    stability = data.get("stability", "stable")
    if stability not in STABILITY:
        raise ManifestError(f"{source}: stability '{stability}' not in {sorted(STABILITY)}")
    upstream = _require(data, "upstream", dict, source)
    repo = _require(upstream, "repo", str, f"{source}.upstream")
    if not REPO.match(repo):
        raise ManifestError(f"{source}: upstream.repo must look like owner/name")

    roms = []
    for i, entry in enumerate(_require(data, "rom", list, source)):
        where = f"{source}.rom[{i}]"
        hashes = tuple(h.lower() for h in _require(entry, "sha1", list, where))
        if not hashes or not all(isinstance(h, str) and SHA1.match(h) for h in hashes):
            raise ManifestError(f"{where}: sha1 must be a non-empty list of 40-hex digests")
        roms.append(
            RomRequirement(
                name=_require(entry, "name", str, where),
                region=_require(entry, "region", str, where),
                sha1=hashes,
            )
        )
    if not roms:
        raise ManifestError(f"{source}: at least one [[rom]] is required")

    launch = data.get("launch", {}).get("command", [])
    if not isinstance(launch, list) or not all(isinstance(a, str) for a in launch):
        raise ManifestError(f"{source}: launch.command must be a list of strings")
    release = data.get("release", {})
    return Manifest(
        id=pid,
        name=_require(data, "name", str, source),
        platform=_require(data, "platform", str, source),
        kind=kind,
        repo=repo,
        stability=stability,
        tags=tuple(data.get("tags", [])),
        roms=tuple(roms),
        asset_pattern=release.get("asset_pattern"),
        launch=tuple(launch),
    )


def load_dir(directory: Path) -> tuple[list[Manifest], list[str]]:
    """Return (valid manifests, error messages). Duplicate ids are errors."""
    manifests: dict[str, Manifest] = {}
    errors: list[str] = []
    for path in sorted(directory.glob("*.toml")):
        try:
            manifest = parse(tomllib.loads(path.read_text()), path.name)
        except (ManifestError, tomllib.TOMLDecodeError) as exc:
            errors.append(str(exc) if isinstance(exc, ManifestError) else f"{path.name}: {exc}")
            continue
        if manifest.id in manifests:
            errors.append(f"{path.name}: duplicate id '{manifest.id}'")
            continue
        manifests[manifest.id] = manifest
    return list(manifests.values()), errors
