"""Resolve how to launch the current published version of a game.

Pure resolution: verifies the published tree against its content-addressed
digest and returns argv/env/cwd. It never starts a process, never writes, and
keeps mutable saves in a tree separate from immutable versions.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import re
import tomllib
from pathlib import Path

from .manifest import ControllerProfile, ManifestError, parse as parse_manifest
from .evidence import EvidenceError, tree_digest
from .publish import GAME, PublishError, read_pointer, version_digest, version_modes

# The game definitions that ship beside these modules (the reviewed release's
# manifests/). resolve() reads a game's [runtime] from here unless told otherwise.
PACKAGED_MANIFESTS = Path(__file__).resolve().parent.parent / "manifests"


class LaunchError(RuntimeError):
    pass


@dataclass(frozen=True)
class Launch:
    argv: tuple[str, ...]
    env: dict[str, str]
    cwd: Path
    version: str


@dataclass(frozen=True)
class RuntimeSpec:
    entrypoint: str
    args: tuple[str, ...]
    env: tuple[tuple[str, str], ...]
    rom_target: str | None
    controller: ControllerProfile | None = None


def manifest_for(game: str, manifests_dir: Path | None):
    """The parsed manifest for a game, or None when there is none."""
    if manifests_dir is None or not GAME.fullmatch(game):
        return None
    path = Path(manifests_dir) / f"{game}.toml"
    if not path.is_file():
        return None
    try:
        manifest = parse_manifest(tomllib.loads(path.read_text()), path.name)
    except (ManifestError, tomllib.TOMLDecodeError, OSError, UnicodeDecodeError) as exc:
        raise LaunchError(f"manifest unusable: {exc}") from exc
    if manifest.id != game:
        raise LaunchError("manifest id does not match game")
    return manifest


def spec_for(game: str, manifests_dir: Path | None) -> RuntimeSpec | None:
    """The manifest-declared runtime for a game, or None when it has no [runtime]."""
    manifest = manifest_for(game, manifests_dir)
    if manifest is None:
        return None
    if manifest.entrypoint is None:
        return None
    return RuntimeSpec(manifest.entrypoint, manifest.run_args, manifest.run_env,
                       manifest.rom_target, manifest.controller)


def _fill(text: str, values: dict[str, str]) -> str:
    # Single pass: substituted paths are never re-scanned for placeholders.
    return re.sub(r"\{(saves|data|tree|rom|romdir)\}", lambda m: values[m.group(1)], text)


def data_dir_for(saves: Path, game: str) -> Path:
    """The per-game data directory beside the saves root (created only if the root exists)."""
    data_root = saves.parent / "data"
    data_dir = data_root / game
    if data_root.is_symlink():
        raise LaunchError("data directory is a symlink; refusing")
    if data_root.is_dir():
        data_dir.mkdir(exist_ok=True)
    return data_dir


def build_command(spec: RuntimeSpec, tree: Path, save_dir: Path, data_dir: Path,
                  rom_dir: Path | None = None) -> tuple[tuple[str, ...], dict[str, str], Path]:
    """argv, env and cwd for a manifest runtime run from ``tree``; shared by resolve and play.

    With rom_target, {rom} is rom_dir/rom_target and {romdir} is rom_dir. A
    rom_target without rom_dir is a LaunchError when the spec uses {rom} or
    {romdir} (so pure resolution of a spec that never mentions them still works).
    """
    values = {"saves": str(save_dir.absolute()), "data": str(data_dir.absolute()),
              "tree": str(tree.absolute())}
    if spec.rom_target is not None:
        if rom_dir is None:
            used = " ".join((*spec.args, *(v for _, v in spec.env)))
            if re.search(r"\{(rom|romdir)\}", used):
                raise LaunchError("rom_target is set but no rom_dir was supplied")
        else:
            values["rom"] = str((rom_dir / spec.rom_target).absolute())
            values["romdir"] = str(rom_dir.absolute())
    env = {"HOME": values["saves"], "XDG_DATA_HOME": values["saves"]}
    if spec.controller is not None:
        env["SDL_JOYSTICK_HIDAPI_PS5"] = "1"
        env["SDL_JOYSTICK_HIDAPI_PS5_RUMBLE"] = "1" if spec.controller.rumble else "0"
        env["SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD"] = "0"
        env["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"
        env["SDL_JOYSTICK_HIDAPI_STEAM"] = "0"
        env["HAMCOMP_CONTROLLER_VERSION"] = str(int(spec.controller.version))
        env["HAMCOMP_CONTROLLER_DEADZONE"] = format(spec.controller.deadzone, "g")
        env["HAMCOMP_CONTROLLER_MODELS"] = ",".join(spec.controller.models)
        if spec.controller.trigger_deadzone is not None:
            env["HAMCOMP_CONTROLLER_TRIGGER_DEADZONE"] = format(
                spec.controller.trigger_deadzone, "g")
        env["HAMCOMP_CONTROLLER_PROMPTS"] = spec.controller.prompts
        env["SDL_GAMECONTROLLER_USE_BUTTON_LABELS"] = (
            "1" if spec.controller.prompts == "nintendo" else "0")
    env.update({k: _fill(v, values) for k, v in spec.env})
    exe = tree / spec.entrypoint
    argv = (str(exe.absolute()), *(_fill(a, values) for a in spec.args))
    return argv, env, tree.absolute()


def resolve(library: Path, saves: Path, game: str,
            manifests_dir: Path | None = None, rom_dir: Path | None = None) -> Launch:
    """Launch facts for the published version, from the game's [runtime] definition.

    ``manifests_dir`` defaults to PACKAGED_MANIFESTS; a definition there with
    no [runtime] falls back to the packaged one (so a bare manifest beside the
    packaged sm64ex definition never changes how it launches).
    """
    if not GAME.fullmatch(game):
        raise LaunchError("unknown game")
    spec = spec_for(game, PACKAGED_MANIFESTS if manifests_dir is None else manifests_dir)
    if spec is None and manifests_dir is not None:
        spec = spec_for(game, PACKAGED_MANIFESTS)
    if spec is None:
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
    exe = tree / spec.entrypoint
    if not exe.is_file():
        raise LaunchError("entrypoint missing")
    # Executability is not required here: the NAS cannot carry the bit. Running
    # goes through stage_for_run(), which restores it on a verified local copy.
    save_dir = saves / game
    if saves.is_symlink() or not saves.is_dir():
        raise LaunchError("saves directory unavailable; refusing to create or fall back")
    save_dir.mkdir(exist_ok=True)
    # Resolution creates the data directory only for a definition that uses it.
    uses_data = any("{data}" in text for text in (*spec.args, *(v for _, v in spec.env)))
    data_dir = data_dir_for(saves, game) if uses_data else saves.parent / "data" / game
    argv, env, cwd = build_command(spec, tree, save_dir, data_dir, rom_dir)
    return Launch(argv=argv, env=env, cwd=cwd, version=pointer["version"])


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
