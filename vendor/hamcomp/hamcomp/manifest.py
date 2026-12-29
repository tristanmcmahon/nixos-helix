"""Project manifests: one TOML file per decompilation project or port.

Validation is deliberately strict. A manifest that is not admissible is
reported, never half-loaded.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import asset_roots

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
    size: int | None = None            # exact normalised byte size, when the recipe needs it
    archive: tuple[str, ...] = ()      # globs under the ROM archive root that may hold it


@dataclass(frozen=True)
class SmokeSpec:
    """The game definition's headless smoke facts (``[smoke]``); see smoke.py.

    ``stage`` "executable" runs a copy of the entrypoint alone (a single-binary
    port); "tree" runs a copy of the whole install tree. ``args`` default to the
    runtime args. A smoke must prove more than survival: at least one of
    ``window`` (an X window title substring) or ``saves_any`` (a file the game
    writes under its save directory) is required.
    """
    seconds: int = 20
    stage: str = "tree"
    args: tuple[str, ...] | None = None
    window: str | None = None
    assets: tuple[str, ...] = ()
    saves_any: tuple[str, ...] = ()
    exec_probe: tuple[str, ...] = ()
    exec_probe_marks: tuple[str, ...] = ()


@dataclass(frozen=True)
class ControllerProfile:
    """The game definition's versioned DualSense profile (``[controller]``)."""
    version: int
    models: tuple[str, ...]
    deadzone: float
    rumble: bool


CONTROLLER_MODELS = ("dualsense", "dualsense-edge")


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
    route: str = "source"
    attr: str = "package"
    entrypoint: str | None = None
    run_args: tuple[str, ...] = ()
    run_env: tuple[tuple[str, str], ...] = ()
    rom_target: str | None = None
    smoke: SmokeSpec | None = None
    controller: ControllerProfile | None = None


ROUTES = {"source", "nix"}
ATTR = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
ENV_KEY = re.compile(r"^[A-Z_][A-Z0-9_]*$")
ENV_FORBIDDEN = {"PATH", "LD_PRELOAD", "LD_LIBRARY_PATH"}
ROM_TARGET = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
PLACEHOLDERS = {"saves", "data", "tree", "rom", "romdir"}
ROM_PLACEHOLDERS = {"rom", "romdir"}   # only valid when [runtime].rom_target is set
_BRACED = re.compile(r"\{([^{}]*)\}")


def _check_placeholders(value: str, where: str, has_rom: bool = True) -> None:
    for name in _BRACED.findall(value):
        if name not in PLACEHOLDERS:
            raise ManifestError(f"{where}: unknown placeholder '{{{name}}}'")
        if name in ROM_PLACEHOLDERS and not has_rom:
            raise ManifestError(f"{where}: placeholder '{{{name}}}' needs runtime.rom_target")


def _table(data: dict, key: str, allowed: set[str], source: str) -> dict | None:
    if key not in data:
        return None
    table = data[key]
    if not isinstance(table, dict):
        raise ManifestError(f"{source}: [{key}] must be a table")
    extra = sorted(set(table) - allowed)
    if extra:
        raise ManifestError(f"{source}: [{key}] unknown keys {extra}")
    return table


def _parse_recipe(data: dict, source: str) -> tuple[str, str]:
    table = _table(data, "recipe", {"route", "attr"}, source) or {}
    route = table.get("route", "source")
    if not isinstance(route, str) or route not in ROUTES:
        raise ManifestError(f"{source}: recipe.route must be one of {sorted(ROUTES)}")
    attr = table.get("attr", "package")
    if not isinstance(attr, str) or not ATTR.match(attr):
        raise ManifestError(f"{source}: recipe.attr is not a valid attribute name")
    return route, attr


def _parse_runtime(data: dict, source: str):
    table = _table(data, "runtime", {"entrypoint", "args", "env", "rom_target"}, source)
    if table is None:
        return None, (), (), None
    where = f"{source}.runtime"
    entry = _require(table, "entrypoint", str, where)
    parts = entry.split("/")
    if (not entry or entry.startswith("/") or "\\" in entry or "\0" in entry
            or any(p in ("", ".", "..") for p in parts)):
        raise ManifestError(f"{where}: entrypoint must be a relative POSIX path without '..'")
    args = table.get("args", [])
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        raise ManifestError(f"{where}: args must be a list of strings")
    rom_target = table.get("rom_target")
    if rom_target is not None and (
            not isinstance(rom_target, str) or not ROM_TARGET.match(rom_target)
            or rom_target in (".", "..")):
        raise ManifestError(f"{where}: rom_target must be one safe path component")
    has_rom = rom_target is not None
    for a in args:
        _check_placeholders(a, f"{where}.args", has_rom)
    env = table.get("env", {})
    if not isinstance(env, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in env.items()):
        raise ManifestError(f"{where}: env must be a table of strings")
    for k, v in env.items():
        if not ENV_KEY.match(k) or k in ENV_FORBIDDEN:
            raise ManifestError(f"{where}: env key '{k}' is not allowed")
        _check_placeholders(v, f"{where}.env.{k}", has_rom)
    return entry, tuple(args), tuple(env.items()), rom_target


SMOKE_STAGES = {"executable", "tree"}
SMOKE_SECONDS = (5, 300)
EXECUTABLE_PLACEHOLDERS = {"saves", "data"}
# accept runs the built binary with these outside the sandbox: a fixed allow-list (smoke.EXEC_PROBES).
EXEC_PROBES = {("--help",), ("-h",), ("--version",)}
_PRINTABLE = re.compile(r"^[ -~]{1,128}$")


def _relative_path(value, where: str, *, glob: bool = False) -> str:
    """A relative POSIX path inside its root: no absolute path, '..', '.' or empty part."""
    if not isinstance(value, str) or not value or len(value) > 256:
        raise ManifestError(f"{where}: must be a non-empty relative path")
    parts = value.split("/")
    if (value.startswith("/") or "\\" in value or "\0" in value
            or any(p in ("", ".", "..") for p in parts)
            or (not glob and any(c in value for c in "*?["))):
        raise ManifestError(f"{where}: '{value}' must be a relative POSIX path without '..'")
    return value


def _archive_glob(value, where: str) -> str:
    """A ROM archive glob confined to ONE registered hash collection (asset_roots): its first part is that folder's
    exact name, with no wildcard, and it never recurses ('**'). So locating a ROM never opens another collection."""
    value = _relative_path(value, where, glob=True)
    folders = {c.directory for c in asset_roots.hashable()}
    if value.split("/")[0] not in folders or "**" in value:
        raise ManifestError(f"{where}: '{value}' must start with a registered hash collection "
                            f"({', '.join(sorted(folders))}) and must not use '**'")
    return value


def _string_list(table: dict, key: str, where: str) -> tuple[str, ...]:
    value = table.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ManifestError(f"{where}: {key} must be a list of strings")
    return tuple(value)


def _parse_smoke(data: dict, source: str, entrypoint: str | None, rom_target: str | None,
                 run_args: tuple[str, ...] = ()):
    table = _table(data, "smoke", {"seconds", "stage", "args", "window", "assets", "saves_any",
                                   "exec_probe", "exec_probe_marks"}, source)
    if table is None:
        return None
    where = f"{source}.smoke"
    if entrypoint is None:
        raise ManifestError(f"{where}: [smoke] needs [runtime] entrypoint")
    seconds = table.get("seconds", 20)
    if (not isinstance(seconds, int) or isinstance(seconds, bool)
            or not SMOKE_SECONDS[0] <= seconds <= SMOKE_SECONDS[1]):
        raise ManifestError(f"{where}: seconds must be an integer from {SMOKE_SECONDS[0]} to "
                            f"{SMOKE_SECONDS[1]}")
    stage = table.get("stage", "tree")
    if stage not in SMOKE_STAGES:
        raise ManifestError(f"{where}: stage must be one of {sorted(SMOKE_STAGES)}")
    args = _string_list(table, "args", where) if "args" in table else None
    for a in args or ():
        _check_placeholders(a, f"{where}.args", rom_target is not None)
    window = table.get("window")
    if window is not None and (not isinstance(window, str) or not _PRINTABLE.match(window)):
        raise ManifestError(f"{where}: window must be 1-128 printable ASCII characters")
    assets = tuple(_relative_path(a, f"{where}.assets") for a in _string_list(table, "assets", where))
    saves_any = tuple(_relative_path(a, f"{where}.saves_any")
                      for a in _string_list(table, "saves_any", where))
    probe = _string_list(table, "exec_probe", where)
    marks = _string_list(table, "exec_probe_marks", where)
    if probe and tuple(probe) not in EXEC_PROBES:
        raise ManifestError(f"{where}: exec_probe must be one of {sorted(EXEC_PROBES)}")
    if marks and not probe:
        raise ManifestError(f"{where}: exec_probe_marks needs exec_probe")
    if any(not m for m in marks):
        raise ManifestError(f"{where}: exec_probe_marks must be non-empty strings")
    if window is None and not saves_any:
        raise ManifestError(f"{where}: declare window or saves_any; survival alone is not a smoke")
    if stage == "executable":
        if window is not None or assets or rom_target is not None:
            raise ManifestError(f"{where}: stage 'executable' runs the entrypoint alone: no window, "
                                "assets or runtime ROM")
        for a in args if args is not None else run_args:
            for name in _BRACED.findall(a):
                if name not in EXECUTABLE_PLACEHOLDERS:
                    raise ManifestError(f"{where}.args: placeholder '{{{name}}}' is not available "
                                        "to stage 'executable'")
    return SmokeSpec(seconds=seconds, stage=stage, args=args, window=window, assets=assets,
                     saves_any=saves_any, exec_probe=probe, exec_probe_marks=marks)


def _parse_controller(data: dict, source: str) -> ControllerProfile | None:
    table = _table(data, "controller", {"version", "models", "deadzone", "rumble"}, source)
    if table is None:
        return None
    where = f"{source}: [controller]"
    if "version" not in table:
        raise ManifestError(f"{where} missing 'version'")
    version = table["version"]
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ManifestError(f"{where} version must be an integer >= 1")
    models = table.get("models", list(CONTROLLER_MODELS))
    if (not isinstance(models, list) or not models
            or not all(isinstance(m, str) and m in CONTROLLER_MODELS for m in models)
            or len(set(models)) != len(models)):
        raise ManifestError(f"{where} models must be a non-empty list of unique values from "
                            f"{list(CONTROLLER_MODELS)}")
    deadzone = table.get("deadzone", 0.1)
    if (not isinstance(deadzone, (int, float)) or isinstance(deadzone, bool)
            or not 0.0 <= deadzone <= 0.5):
        raise ManifestError(f"{where} deadzone must be a number from 0.0 to 0.5")
    rumble = table.get("rumble", True)
    if not isinstance(rumble, bool):
        raise ManifestError(f"{where} rumble must be a boolean")
    return ControllerProfile(version=version, models=tuple(models),
                             deadzone=float(deadzone), rumble=rumble)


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
        if not isinstance(entry, dict):
            raise ManifestError(f"{where}: must be a table")
        raw_hashes = _require(entry, "sha1", list, where)
        if not all(isinstance(h, str) for h in raw_hashes):
            raise ManifestError(f"{where}: sha1 must be a non-empty list of 40-hex digests")
        hashes = tuple(h.lower() for h in raw_hashes)
        if not hashes or not all(SHA1.match(h) for h in hashes):
            raise ManifestError(f"{where}: sha1 must be a non-empty list of 40-hex digests")
        size = entry.get("size")
        if size is not None and (not isinstance(size, int) or isinstance(size, bool)
                                 or not 4 <= size <= 64 * 1024 * 1024 or size % 4):
            raise ManifestError(f"{where}: size must be a positive multiple of 4, at most 64 MiB")
        archive = tuple(_archive_glob(g, f"{where}.archive")
                        for g in _string_list(entry, "archive", where))
        roms.append(
            RomRequirement(
                name=_require(entry, "name", str, where),
                region=_require(entry, "region", str, where),
                sha1=hashes,
                size=size,
                archive=archive,
            )
        )
    if not roms:
        raise ManifestError(f"{source}: at least one [[rom]] is required")

    launch_table = data.get("launch", {})
    if not isinstance(launch_table, dict):
        raise ManifestError(f"{source}: [launch] must be a table")
    launch = launch_table.get("command", [])
    if not isinstance(launch, list) or not all(isinstance(a, str) for a in launch):
        raise ManifestError(f"{source}: launch.command must be a list of strings")
    release = data.get("release", {})
    if not isinstance(release, dict):
        raise ManifestError(f"{source}: [release] must be a table")
    tags = data.get("tags", [])
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise ManifestError(f"{source}: tags must be a list of strings")
    route, attr = _parse_recipe(data, source)
    entrypoint, run_args, run_env, rom_target = _parse_runtime(data, source)
    smoke = _parse_smoke(data, source, entrypoint, rom_target, run_args)
    controller = _parse_controller(data, source)
    if controller is not None and entrypoint is None:
        raise ManifestError(f"{source}: [controller] needs [runtime] entrypoint")
    return Manifest(
        id=pid,
        name=_require(data, "name", str, source),
        platform=_require(data, "platform", str, source),
        kind=kind,
        repo=repo,
        stability=stability,
        tags=tuple(tags),
        roms=tuple(roms),
        asset_pattern=release.get("asset_pattern"),
        launch=tuple(launch),
        route=route,
        attr=attr,
        entrypoint=entrypoint,
        run_args=run_args,
        run_env=run_env,
        rom_target=rom_target,
        smoke=smoke,
        controller=controller,
    )


def load_dir(directory: Path) -> tuple[list[Manifest], list[str]]:
    """Return (valid manifests, error messages). Duplicate ids are errors."""
    manifests: dict[str, Manifest] = {}
    errors: list[str] = []
    for path in sorted(directory.glob("*.toml")):
        try:
            manifest = parse(tomllib.loads(path.read_text()), path.name)
        except (ManifestError, tomllib.TOMLDecodeError, OSError, UnicodeDecodeError) as exc:
            errors.append(str(exc) if isinstance(exc, ManifestError) else f"{path.name}: {exc}")
            continue
        if manifest.id in manifests:
            errors.append(f"{path.name}: duplicate id '{manifest.id}'")
            continue
        manifests[manifest.id] = manifest
    return list(manifests.values()), errors
