"""End-to-end game lifecycle: install (build, verify, stage, smoke), play, accept.

Deterministic orchestration over the reviewed pieces. Nothing here fetches a
ROM (it only locates one already in the read-only archive), and nothing is
published without a verifier-sealed attestation that includes the owner's
gameplay acceptance.
"""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from . import evidence, inputs, launch, pipeline, publish, runtime, smoke, trust, verifier
from .paths import NAS_STATE, ROM_MOUNT, Paths
from .recipes import SM64EX, Recipe, recipe_digest
from .storage import checked_state, storage_check

REPO = Path(__file__).resolve().parent.parent
RECIPES: dict[str, Recipe] = {"sm64ex": SM64EX}
ROM_DIRS = {"sm64ex": ("N64", ("Super_Mario_64_(U)*", "Super Mario 64 (U)*"))}
PLAY_ENV = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE",
            "DBUS_SESSION_BUS_ADDRESS", "PULSE_SERVER", "PIPEWIRE_RUNTIME_DIR", "LANG", "HOME",
            "PATH", "XDG_DATA_DIRS", "SDL_VIDEODRIVER", "SDL_AUDIODRIVER")


class GameError(RuntimeError):
    pass


def gcroot_dir(game: str, env=None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get("HOME", "~")).expanduser() / ".local/share/hamcomp/gcroots" / game


def candidates_dir(paths: Paths, game: str) -> Path:
    return paths.workspace / "candidates" / game


def find_rom(game: str, roms: Path = ROM_MOUNT) -> Path:
    """Locate the user's own verified ROM in the read-only archive; never fetch."""
    directory, patterns = ROM_DIRS[game]
    for pattern in patterns:
        for candidate in sorted((roms / directory).glob(pattern)):
            try:
                inputs.normalized_rom(candidate, expected_sha1=inputs.SM64_US_SHA1,
                                      size=inputs.SM64_US_SIZE)
                return candidate
            except inputs.InputError:
                continue
    raise GameError("needs Super Mario 64 (US, sha1 9bef1128717f958171a4afac3ed78ee2bb4e86ce); "
                    "no matching file in the ROM archive. Nothing was downloaded.")


def fetch_source(nix_file: Path) -> Path:
    """Explicit, hash-pinned fetch of the public source (the one network step)."""
    out = subprocess.run(["nix-build", str(nix_file), "-A", "source", "--no-out-link"],
                         capture_output=True, text=True, check=True, timeout=900).stdout.strip()
    return Path(out.splitlines()[-1])


def _new_scratch(paths: Paths, prefix: str) -> Path:
    scratch = paths.workspace / f"{prefix}-{datetime.now().strftime('%H%M%S%f')}"
    scratch.mkdir()
    return scratch


def _build(paths, recipe, *, source, rom, env, bwrap, python, prefix):
    scratch = _new_scratch(paths, prefix)
    result = pipeline.build(recipe, source=source, rom=rom, scratch=scratch, env=env, bwrap=bwrap,
                            python=python, mount_preflight=evidence.PASS)
    return scratch, result


def install(paths: Paths, game: str, *, rom: Path | None = None, source: Path | None = None) -> dict:
    recipe = RECIPES.get(game)
    if recipe is None:
        raise GameError("unknown game")
    bwrap, python = shutil.which("bwrap"), shutil.which("python3")
    if not bwrap or not python:
        raise GameError("bubblewrap and python3 are required")
    storage_check(paths)                        # workspace ceiling, NAS identities, headroom
    rom = rom or find_rom(game)
    source = source or fetch_source(REPO / "recipes" / f"{game}.nix")
    tdir = trust.trust_dir()
    trust.init(tdir, {game: recipe_digest(recipe)})
    policy, key = trust.load(tdir)
    env = pipeline.toolchain_env(REPO / "recipes" / f"{game}.nix")
    python = os.path.realpath(python)

    scratches = []
    try:
        scratch, candidate = _build(paths, recipe, source=source, rom=rom, env=env,
                                    bwrap=bwrap, python=python, prefix="build")
        scratches.append(scratch)
        if candidate.record["checks"]["build"] != evidence.PASS:
            raise GameError("candidate build failed:\n" + candidate.log_tail[-1500:])

        def rebuild():
            s, b = _build(paths, recipe, source=source, rom=rom, env=env, bwrap=bwrap,
                          python=python, prefix="verify")
            scratches.append(s)
            return b

        machine = verifier.verify_candidate(
            candidate.record, candidate.install, recipe_id=game, policy=policy, key=key,
            rebuild=rebuild, mount_check=lambda: storage_check(paths) is not None)
        failed = [k for k, v in machine["checks"].items()
                  if k not in ("runtime_smoke", "save_recovery") and v != evidence.PASS]
        if failed:
            raise GameError(f"independent verification did not pass: {failed}")

        digest = candidate.record["artifact_sha256"]
        stage = candidates_dir(paths, game) / digest
        if stage.exists():
            shutil.rmtree(stage)
        (stage / "tree").mkdir(parents=True)
        entry = launch.ENTRYPOINTS[game]
        shutil.copy2(candidate.install / entry, stage / "tree" / entry)
        if evidence.tree_digest(stage / "tree") != digest:
            raise GameError("staged tree digest differs from the verified artifact")
        (stage / "record.json").write_text(json.dumps(candidate.record, sort_keys=True, indent=1))
        (stage / "machine.json").write_text(json.dumps(machine, sort_keys=True, indent=1))

        refs = runtime.pin(stage / "tree" / entry, gcroot_dir(game))
        result = smoke.headless_smoke(stage / "tree" / entry, stage, bwrap=bwrap)
        (stage / "smoke.json").write_text(json.dumps(result.__dict__, indent=1))
        if result.status != "PASS":
            raise GameError(f"headless smoke failed: {result.detail}")
        summary = {"game": game, "artifact_sha256": digest, "staged": str(stage),
                   "reproducible": True, "runtime_pins": len(refs), "smoke": result.detail,
                   "machine_checks": {k: v for k, v in machine["checks"].items()}}
    finally:
        for s in scratches:                      # only directories this run created
            if s.parent == paths.workspace and (s.name.startswith("build-") or s.name.startswith("verify-")):
                shutil.rmtree(s, ignore_errors=True)
    return summary


def latest_candidate(paths: Paths, game: str) -> Path | None:
    base = candidates_dir(paths, game)
    found = sorted((p for p in base.glob("*") if (p / "machine.json").is_file()),
                   key=lambda p: (p / "machine.json").stat().st_mtime) if base.is_dir() else []
    return found[-1] if found else None


def _play_env() -> dict[str, str]:
    return {k: os.environ[k] for k in PLAY_ENV if k in os.environ}


def play(paths: Paths, game: str, *, dry_run: bool = False):
    """Verify, then replace this process with the game. Saves live on the NAS."""
    entry = launch.ENTRYPOINTS.get(game)
    if entry is None:
        raise GameError("unknown game")
    with checked_state(paths) as checked:       # NAS identity is verified before use
        library = checked.state / "library"
        saves_root = NAS_STATE / "saves"
        (checked.state / "saves" / game).mkdir(parents=True, exist_ok=True)
        pointer = publish.read_pointer(library / game) if (library / game).is_dir() else None
        if pointer:
            resolved = launch.resolve(library, saves_root, game)
            version, origin = resolved.version, "published"
            # The NAS cannot carry the execute bit, so run a verified local copy.
            tree = launch.stage_for_run(library / game / "versions" / version,
                                        paths.workspace / "runcache" / game)
        else:
            stage = latest_candidate(paths, game)
            if stage is None:
                raise GameError("not installed; run: hamcomp install " + game)
            if evidence.tree_digest(stage / "tree") != stage.name:
                raise GameError("candidate failed digest verification")
            tree, version, origin = stage / "tree", stage.name, "candidate (awaiting your acceptance)"
    exe = tree / entry
    pins = runtime.missing(exe, gcroot_dir(game))
    if pins:
        runtime.pin(exe, gcroot_dir(game))
        pins = runtime.missing(exe, gcroot_dir(game))
        if pins:
            raise GameError(f"runtime libraries are gone from the Nix store: {pins[:2]}")
    savepath = saves_root / game
    argv = (str(exe), "--savepath", str(savepath))
    print(f"sm64ex {version[:12]} ({origin})\nsaves: {savepath}", file=sys.stderr)
    if dry_run:
        return argv
    os.chdir(tree)
    os.execve(argv[0], list(argv), _play_env())


def accept(paths: Paths, game: str, *, approver: str) -> dict:
    stage = latest_candidate(paths, game)
    if stage is None:
        raise GameError("nothing staged to accept")
    digest = stage.name
    if evidence.tree_digest(stage / "tree") != digest:
        raise GameError("staged tree changed since verification")
    smoke_result = json.loads((stage / "smoke.json").read_text())
    if smoke_result["status"] != "PASS":
        raise GameError("headless smoke did not pass")
    policy, key = trust.load(trust.trust_dir())
    record = json.loads((stage / "record.json").read_text())
    machine = json.loads((stage / "machine.json").read_text())

    with checked_state(paths) as checked:
        saves = checked.state / "saves" / game
        if not saves.is_dir() or not any(saves.iterdir()):
            raise GameError("no save files yet: play the game first (hamcomp play " + game + ")")
        # Save persistence: the authoritative saves live on the NAS, outside
        # every version, and survive create/atomic-replace/delete on that share.
        probe = saves / ".persistence-probe"
        probe.write_text("one")
        tmp = saves / ".persistence-probe.new"
        tmp.write_text("two")
        os.replace(tmp, probe)
        ok = probe.read_text() == "two"
        probe.unlink()
        if not ok:
            raise GameError("save directory failed the atomic-replace check")
        final = verifier.attest_human(machine, key=key, approver=approver, game=game,
                                      runtime_smoke=evidence.PASS, save_recovery=evidence.PASS)
        library = checked.state / "library"
        library.mkdir(exist_ok=True)
        version = verifier.publish_attested(library, game, stage / "tree", record, final,
                                            policy=policy, key=key)
        saves_before = sorted(p.name for p in saves.iterdir())
        resolved = launch.resolve(library, checked.state / "saves", game)
    with checked_state(paths) as checked:
        run_tree = launch.stage_for_run(checked.state / "library" / game / "versions" / version,
                                        paths.workspace / "runcache" / game)
    exe = run_tree / launch.ENTRYPOINTS[game]
    usage = subprocess.run([str(exe), "--help"], capture_output=True, timeout=30,
                           env={"PATH": os.environ.get("PATH", "")})
    direct_exec = usage.returncode in (0, 1) and (b"sm64" in usage.stdout.lower()
                                                  or b"usage" in usage.stdout.lower() + usage.stderr.lower())
    shutil.rmtree(stage, ignore_errors=True)    # the verified copy is now authoritative on the NAS
    for leftover in paths.workspace.glob("*-*"):
        if leftover.is_dir() and leftover.name.split("-")[0] in ("build", "verify") and leftover.name != "candidates":
            shutil.rmtree(leftover, ignore_errors=True)
    return {"published": version, "library": str(NAS_STATE / "library" / game / "versions" / version), "runs_from_verified_local_copy": direct_exec,
            "why_not_in_place": "NAS mount forces file_mode=0664 (no execute bit)",
            "saves_preserved": saves_before, "resolved": resolved.version == version}
