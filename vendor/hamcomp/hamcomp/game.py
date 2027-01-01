"""End-to-end game lifecycle: install (build, verify, stage, smoke), play, accept.

Deterministic orchestration over the reviewed pieces. Nothing here fetches a
ROM (it only locates one already in the read-only archive), and nothing is
published without a verifier-sealed attestation that includes the owner's
gameplay acceptance.

Every per-game fact (entrypoint, launch args, ROM identity, smoke checks) comes
from the game's definition, ``manifests/<id>.toml`` (see ``definition``).
``accept`` walks the owner through the controller checklist; the verifier,
not this module, decides whether that evidence came from the owner's flow.
"""
from __future__ import annotations

from datetime import datetime, timezone
import functools
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import tomllib

from . import (asset_roots, evidence, inputs, launch, manifest as manifest_mod, pipeline,
               publish, romscan, runtime, smoke, trust, verifier, worklock)
from .paths import NAS_STATE, ROM_MOUNT, Paths
from .recipes import SM64EX, Recipe, nix_recipe_digest, recipe_digest
from .storage import checked_state, storage_check

REPO = Path(__file__).resolve().parent.parent
# Source-route games: built by pipeline.build from a reviewed Recipe, with the
# ROM baked into the build. Their definitions ship beside the package
# (PACKAGED_MANIFESTS) next to their recipes (REPO/recipes).
RECIPES: dict[str, Recipe] = {"sm64ex": SM64EX}
PACKAGED_MANIFESTS = launch.PACKAGED_MANIFESTS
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


def _definition_dir(paths: Paths, game: str) -> Path:
    return PACKAGED_MANIFESTS if game in RECIPES else paths.manifests


def definition(paths: Paths, game: str, *, require_smoke: bool = True):
    """The game's parsed definition, or GameError: a definition is never half-used.

    Source-route games (RECIPES) read manifests/<id>.toml from the package;
    Nix-route games read it from ``paths.manifests`` beside recipes/<id>.nix.
    It must declare a [runtime] entrypoint and, for install and accept,
    usable [smoke] checks.
    """
    if not manifest_mod.ID.fullmatch(game):
        raise GameError("unknown game")
    path = _definition_dir(paths, game) / f"{game}.toml"
    recipe = REPO / "recipes" / f"{game}.nix" if game in RECIPES else recipe_file(paths, game)
    if not path.is_file() or not recipe.is_file():
        raise GameError("unknown game")
    try:
        m = manifest_mod.parse(tomllib.loads(path.read_text()), path.name)
    except (manifest_mod.ManifestError, tomllib.TOMLDecodeError, OSError, UnicodeDecodeError) as exc:
        raise GameError(f"game definition {path.name} is unusable: {exc}") from exc
    if m.id != game:
        raise GameError(f"game definition {path.name} names another game ({m.id})")
    if game not in RECIPES and m.route != "nix":
        raise GameError("unknown game")
    if not m.entrypoint:
        raise GameError("manifest has no [runtime] entrypoint")
    if require_smoke:
        try:
            smoke.plan_for(m)
        except smoke.SmokeError as exc:
            raise GameError(f"game definition cannot be smoke-tested: {exc}") from exc
    return m


def _needs(requirement) -> str:
    return f"needs {requirement.name} ({requirement.region}, sha1 {requirement.sha1[0]})"


def find_rom(game: str, roms: Path = ROM_MOUNT, manifest=None) -> Path:
    """Locate the user's own verified ROM in the read-only archive; never fetch.

    Where to look (``archive`` globs), the size and the SHA-1s come from the
    game definition's [[rom]] (default: the packaged definition).
    """
    if manifest is None:
        path = PACKAGED_MANIFESTS / f"{game}.toml"
        try:
            manifest = manifest_mod.parse(tomllib.loads(path.read_text()), path.name)
        except (manifest_mod.ManifestError, tomllib.TOMLDecodeError, OSError) as exc:
            raise GameError(f"game definition {path.name} is unusable: {exc}") from exc
    for requirement in manifest.roms:
        if requirement.size is None or not requirement.archive:
            raise GameError(f"game definition gives no archive location and size for "
                            f"{requirement.name}; nothing was searched")
        for pattern in requirement.archive:
            for candidate in sorted(roms.glob(pattern)):
                for sha1 in requirement.sha1:
                    try:
                        inputs.normalized_rom(candidate, expected_sha1=sha1, size=requirement.size)
                        return candidate
                    except inputs.InputError:
                        continue
    raise GameError(f"{_needs(manifest.roms[0])}; "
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


def _build(paths, recipe, *, source, rom, env, bwrap, python, prefix, stage_rom):
    scratch = _new_scratch(paths, prefix)
    result = pipeline.build(recipe, source=source, rom=rom, scratch=scratch, env=env, bwrap=bwrap,
                            python=python, mount_preflight=evidence.PASS, stage_rom=stage_rom)
    return scratch, result


def recipe_file(paths: Paths, game: str) -> Path:
    return paths.manifests.parent / "recipes" / f"{game}.nix"


def manifest_game(paths: Paths, game: str):
    """The manifest of a game that has manifests/ID.toml and recipes/ID.nix, else None."""
    if not manifest_mod.ID.fullmatch(game):
        return None
    path = paths.manifests / f"{game}.toml"
    if not path.is_file() or not recipe_file(paths, game).is_file():
        return None
    try:
        m = manifest_mod.parse(tomllib.loads(path.read_text()), path.name)
    except (manifest_mod.ManifestError, tomllib.TOMLDecodeError, OSError, UnicodeDecodeError):
        return None
    return m if m.id == game else None


def known_game(paths: Paths, game: str) -> bool:
    return game in RECIPES or manifest_game(paths, game) is not None


def policy_digests(paths: Paths) -> dict[str, str]:
    """Recipe digests of every installable game: sm64ex and each Nix-route manifest game."""
    digests = {g: recipe_digest(r) for g, r in RECIPES.items()}
    try:
        names = sorted(p.stem for p in paths.manifests.glob("*.toml"))
    except OSError:
        names = []
    for name in names:
        m = manifest_game(paths, name)
        if m is not None and m.route == "nix" and m.entrypoint and name not in RECIPES:
            try:
                digests[name] = nix_recipe_digest(recipe_file(paths, name), m.attr, m.entrypoint)
            except ValueError as exc:  # a shared-code reference the identity cannot cover: refuse, naming the recipe
                raise GameError(f"{name}: recipe identity refused: {exc}") from exc
    return digests


def _init_trust(paths: Paths):
    """trust.init over every installable game; a refusal names the games to review."""
    tdir, digests = trust.trust_dir(), policy_digests(paths)
    try:
        trust.init(tdir, digests)
    except verifier.VerifierError as exc:
        try:
            approved = json.loads((tdir / "policy.json").read_text()).get("recipes", {})
        except (OSError, ValueError, AttributeError):
            approved = {}
        names = sorted(g for g, d in digests.items()
                       if not isinstance(approved, dict) or approved.get(g) != d)
        raise GameError(f"trust policy does not cover: {', '.join(names) or 'unknown'} ({exc}); "
                        "the owner must review and replace it") from exc
    return trust.load(tdir)


# `nix config` is a nix-command subcommand: Helix (like stock Nix) leaves that experimental feature
# off, and the query then fails, which would read as "no sandbox". Enable it for this one call.
SANDBOX_QUERY = ("nix", "--extra-experimental-features", "nix-command", "config", "show", "sandbox")


def _sandbox_ok() -> bool:
    try:
        out = subprocess.run(list(SANDBOX_QUERY), capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0 and out.stdout.strip() == "true"


def named_present(roms: Path, manifest) -> bool:
    """A named-file definition's input is present: the exact file exists at its declared size (cheap; no hash)."""
    try:
        return all(r.size is None or asset_roots.named_file(roms, r.named).stat().st_size == r.size for r in manifest.roms)
    except OSError:
        return False


def _named_verified(roms: Path, manifest) -> bool:
    """Every named requirement's file exists, has its size and hashes to one of its SHA-1s (once per install)."""
    import hashlib
    for r in manifest.roms:
        try:
            p = asset_roots.named_file(roms, r.named)
            if r.size is not None and p.stat().st_size != r.size:
                return False
            h = hashlib.sha1()
            with open(p, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            if h.hexdigest() not in r.sha1:
                return False
        except OSError:
            return False
    return True


def _rom_ok(paths: Paths, manifest) -> bool:
    if any(r.named for r in manifest.roms):     # owner decision 7: the exact named file, hashed before PASS is recorded
        return _named_verified(paths.roms, manifest)
    index = romscan.sha1_index(romscan.load_inventory(paths.state / "inventory" / "inventory.json"))
    for requirement in manifest.roms:
        for sha1 in requirement.sha1:
            for rel in index.get(sha1, []):
                try:
                    if romscan.hash_file(paths.roms / rel) == sha1:
                        return True
                except OSError:
                    continue
    return False


def _copy_output(source: Path, dest: Path) -> None:
    """Copy a Nix output: regular files and directories only (a symlink is an error)."""
    for directory, dirs, files in os.walk(source, followlinks=False):
        target = dest / Path(directory).relative_to(source)
        target.mkdir(exist_ok=True)
        for name in sorted(dirs + files):
            info = Path(directory, name).lstat()
            if stat.S_ISLNK(info.st_mode):
                raise GameError(f"build output contains a symlink: "
                                f"{Path(directory, name).relative_to(source)}")
            if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                raise GameError(f"build output contains a special file: "
                                f"{Path(directory, name).relative_to(source)}")
        for name in sorted(files):
            copy = target / name
            shutil.copyfile(Path(directory, name), copy)
            copy.chmod(0o755 if Path(directory, name).lstat().st_mode & 0o100 else 0o644)


def _nix_build(paths, game, manifest, scratches, *, prefix, check):
    """One Nix attempt into its own scratch; returns a pipeline.Build with honest checks."""
    recipe = recipe_file(paths, game)
    scratch = _new_scratch(paths, prefix)
    scratches.append(scratch)
    install = scratch / "install"
    install.mkdir()
    checks = {name: evidence.UNKNOWN for name in evidence.REQUIRED_CHECKS}
    checks["mount_preflight"] = evidence.PASS
    checks["sandbox_preflight"] = evidence.PASS if _sandbox_ok() else evidence.FAIL
    checks["rom_verification"] = evidence.PASS if _rom_ok(paths, manifest) else evidence.FAIL
    tail = ""
    if checks["sandbox_preflight"] == evidence.PASS and checks["rom_verification"] == evidence.PASS:
        argv = ["nix-build", f"recipes/{game}.nix", "-A", manifest.attr, "--no-out-link"]
        if check:
            argv.append("--check")
        try:
            result = subprocess.run(argv, capture_output=True, text=True, timeout=3600,
                                    cwd=recipe.parent.parent)
        except (OSError, subprocess.SubprocessError) as exc:
            raise GameError(f"nix-build could not run: {exc}") from exc
        tail = (result.stderr or "")[-1500:]
        built = Path(result.stdout.strip().splitlines()[-1]) if result.stdout.strip() else None
        if result.returncode == 0 and built is not None and built.is_dir():
            _copy_output(built, install)
            entry = install / manifest.entrypoint
            if entry.is_file() and not entry.is_symlink():
                checks["build"] = evidence.PASS
                try:
                    evidence.tree_digest(install)
                    checks["install_tree_digest"] = evidence.PASS
                except evidence.EvidenceError:
                    checks["install_tree_digest"] = evidence.FAIL
            else:
                checks["build"] = evidence.FAIL
        else:
            checks["build"] = evidence.FAIL
    artifact = (evidence.tree_digest(install)
                if checks["install_tree_digest"] == evidence.PASS else "0" * 64)
    record = {
        "candidate_commit": "unbound",
        "recipe_digest": nix_recipe_digest(recipe, manifest.attr, manifest.entrypoint),
        "upstream_revision": f"nix:{game}#{manifest.attr}", "artifact_sha256": artifact,
        "toolchain": f"nix-build recipes/{game}.nix", "policy_version": "pilot-0",
        "evaluator": "builder-self-report-unverified", "checks": checks,
    }
    return pipeline.Build(install, record, tail)


def _existing_trust(paths: Paths):
    """The existing policy and key, never created or replaced; it must cover every installable game.

    The unattended path (compile-pending) uses this instead of ``_init_trust``:
    approving recipe digests stays the owner's attended act, so a missing,
    unreadable or different policy fails closed.
    """
    tdir = trust.trust_dir()
    try:
        policy, key = trust.load(tdir)
        current = json.loads((tdir / "policy.json").read_text())
    except (OSError, ValueError, verifier.VerifierError) as exc:
        raise GameError(f"no usable verifier trust policy in {tdir} ({exc}); "
                        "the owner creates it with an attended install") from exc
    if current != trust.wanted_policy(policy_digests(paths)):
        raise GameError("trust policy does not cover the current recipes; "
                        "the owner must review and replace it")
    return policy, key


def _trust(paths: Paths, attended: bool):
    return _init_trust(paths) if attended else _existing_trust(paths)


def _install_nix(paths: Paths, game: str, manifest, attended: bool = True) -> dict:
    if not manifest.entrypoint:
        raise GameError("manifest has no [runtime] entrypoint")
    bwrap = shutil.which("bwrap") or "bwrap"
    storage_check(paths)
    policy, key = _trust(paths, attended)
    scratches: list[Path] = []
    try:
        candidate = _nix_build(paths, game, manifest, scratches, prefix="build", check=False)
        bad = [k for k in ("sandbox_preflight", "rom_verification", "build", "install_tree_digest")
               if candidate.record["checks"][k] != evidence.PASS]
        if bad:
            raise GameError(f"candidate build failed ({', '.join(bad)}):\n" + candidate.log_tail)

        def rebuild():
            return _nix_build(paths, game, manifest, scratches, prefix="verify", check=True)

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
        stage.mkdir(parents=True)
        shutil.copytree(candidate.install, stage / "tree", symlinks=True)
        if evidence.tree_digest(stage / "tree") != digest:
            raise GameError("staged tree digest differs from the verified artifact")
        (stage / "record.json").write_text(json.dumps(candidate.record, sort_keys=True, indent=1))
        (stage / "machine.json").write_text(json.dumps(machine, sort_keys=True, indent=1))

        exe = stage / "tree" / manifest.entrypoint
        refs = runtime.pin(exe, gcroot_dir(game))
        try:
            result = smoke.headless_smoke(stage / "tree", stage, bwrap=bwrap,
                                          plan=smoke.plan_for(manifest),
                                          supply_rom=_smoke_rom_supplier(paths, manifest))
        except smoke.SmokeError as exc:
            raise GameError(f"headless smoke failed: {exc}") from exc
        (stage / "smoke.json").write_text(json.dumps(result.__dict__, indent=1))
        if result.status != "PASS":
            raise GameError(f"headless smoke failed: {result.detail}")
        return {"game": game, "artifact_sha256": digest, "staged": str(stage),
                "reproducible": True, "runtime_pins": len(refs), "smoke": result.detail,
                "machine_checks": {k: v for k, v in machine["checks"].items()}}
    except verifier.VerifierError as exc:
        raise GameError(f"verification refused: {exc}") from exc
    finally:
        for s in scratches:
            if s.parent == paths.workspace and (s.name.startswith("build-") or s.name.startswith("verify-")):
                shutil.rmtree(s, ignore_errors=True)


def _smoke_rom_supplier(paths: Paths, manifest):
    """For a definition with a runtime ROM: write a verified copy (or, for a multi-file set,
    every declared file) for the smoke to use."""
    multi = any(r.target is not None for r in manifest.roms)
    if not multi and manifest.rom_target is None:
        return None
    def supply(directory: Path, name: str) -> None:
        # smoke.py always calls with name=plan.rom_target (one file); for a multi-file set
        # that name is just one of the declared targets, so staging the whole declared set
        # into the same directory satisfies the caller without smoke.py knowing the
        # difference -- see provision_rom_set's own scoping and per-file error contract.
        if multi:
            provision_rom_set(paths, manifest, directory)
            return
        _provision_single(paths, manifest, directory, name)
    return supply


def install(paths: Paths, game: str, *, rom: Path | None = None, source: Path | None = None,
            attended: bool = True) -> dict:
    """Build, verify, stage and smoke. ``attended=False`` (compile-pending) never creates trust."""
    # The definition is read and judged first: a malformed one costs no build.
    manifest = definition(paths, game)
    recipe = RECIPES.get(game)
    if recipe is None:
        return _install_nix(paths, game, manifest, attended)
    bwrap, python = shutil.which("bwrap"), shutil.which("python3")
    if not bwrap or not python:
        raise GameError("bubblewrap and python3 are required")
    storage_check(paths)                        # workspace ceiling, NAS identities, headroom
    rom = rom or find_rom(game, manifest=manifest)
    requirement = manifest.roms[0]
    if requirement.size is None:
        raise GameError("game definition gives no ROM size for its source-route build")
    stage_rom = functools.partial(inputs.prepare_rom, name=recipe.rom_name,
                                  sha1s=requirement.sha1, size=requirement.size)
    source = source or fetch_source(REPO / "recipes" / f"{game}.nix")
    policy, key = _trust(paths, attended)
    env =pipeline.toolchain_env(REPO / "recipes" / f"{game}.nix")
    python = os.path.realpath(python)

    scratches = []
    try:
        scratch, candidate = _build(paths, recipe, source=source, rom=rom, env=env,
                                    bwrap=bwrap, python=python, prefix="build", stage_rom=stage_rom)
        scratches.append(scratch)
        if candidate.record["checks"]["build"] != evidence.PASS:
            raise GameError("candidate build failed:\n" + candidate.log_tail[-1500:])

        def rebuild():
            s, b = _build(paths, recipe, source=source, rom=rom, env=env, bwrap=bwrap,
                          python=python, prefix="verify", stage_rom=stage_rom)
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
        entry = manifest.entrypoint
        shutil.copy2(candidate.install / entry, stage / "tree" / entry)
        if evidence.tree_digest(stage / "tree") != digest:
            raise GameError("staged tree digest differs from the verified artifact")
        (stage / "record.json").write_text(json.dumps(candidate.record, sort_keys=True, indent=1))
        (stage / "machine.json").write_text(json.dumps(machine, sort_keys=True, indent=1))

        refs = runtime.pin(stage / "tree" / entry, gcroot_dir(game))
        try:
            result = smoke.headless_smoke(stage / "tree", stage, bwrap=bwrap,
                                          plan=smoke.plan_for(manifest))
        except smoke.SmokeError as exc:
            raise GameError(f"headless smoke failed: {exc}") from exc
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


STAGES = ("manifest", "recipe", "rom", "built", "verified", "playable")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _read_json(path: Path):
    """Parsed JSON, or None when missing, unreadable or invalid."""
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _hashed_sha1s(data) -> set[str]:
    """Every sha1 recorded with status "hashed" anywhere in an inventory document."""
    found: set[str] = set()
    stack = [data]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if item.get("status") == "hashed" and isinstance(item.get("sha1"), str):
                found.add(item["sha1"].lower())
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return found


def _candidate_checks(paths: Paths, game: str):
    """(candidate, verified) from the newest machine.json; None when unreadable."""
    try:
        files = sorted(candidates_dir(paths, game).glob("*/machine.json"),
                       key=lambda p: p.stat().st_mtime)
    except FileNotFoundError:
        return False, False
    except OSError:
        return None, None
    if not files:
        return False, False
    machine = _read_json(files[-1])
    checks = machine.get("checks") if isinstance(machine, dict) else None
    if not isinstance(checks, dict) or not checks:
        return True, None
    return True, all(v == evidence.PASS for k, v in checks.items()
                     if k not in ("runtime_smoke", "save_recovery"))


def _published(library: Path, game: str):
    """(version or None, pointer_unreadable)."""
    try:
        pointer = publish.read_pointer(library / game)
    except (publish.PublishError, ValueError, OSError):
        return None, True
    return (pointer["version"] if pointer else None), False


def _save_count(state: Path, game: str):
    try:
        return sum(1 for p in (state / "saves" / game).iterdir()
                   if not p.name.startswith(".") and p.is_file())
    except OSError:
        return None


def production_snapshot(paths: Paths, now: datetime | None = None, *, workspace_ok: bool = True) -> dict:
    """Read-only per-title production status. Never hashes, writes or fetches.

    Callers in production must pass paths from ``checked_state`` (and set
    ``workspace_ok`` from ``storage_check``) so unverified mounts are not read.
    """
    from . import manifest as manifest_mod
    now = now or _utcnow()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    stamp = now.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    inv_dir = paths.state / "inventory"
    progress = _read_json(inv_dir / "progress.json")
    inventory = _read_json(inv_dir / "inventory.json")
    hashed = _hashed_sha1s(inventory) if inventory is not None else None
    complete = isinstance(progress, dict) and (progress.get("complete") is True
                                               or progress.get("status") == "complete")

    manifests, errors = manifest_mod.load_dir(paths.manifests)
    library = paths.state / "library"
    games: dict[str, dict] = {}
    for m in sorted(manifests, key=lambda m: m.id):
        wanted = [h for r in m.roms for h in r.sha1]
        if any(r.named for r in m.roms):        # named file: present at its size (SHA-1 is checked at install/launch)
            rom = "matched" if named_present(paths.roms, m) else "missing"
        elif hashed is not None and any(h in hashed for h in wanted):
            rom = "matched"
        elif hashed is not None and complete:
            rom = "missing"
        else:
            rom = "unknown"
        recipe = (paths.manifests.parent / "recipes" / f"{m.id}.nix").is_file()
        candidate, verified = _candidate_checks(paths, m.id) if workspace_ok else (None, None)
        version, bad_pointer = _published(library, m.id)
        reached = {"manifest": True, "recipe": recipe, "rom": rom == "matched",
                   "built": candidate is True, "verified": verified is True,
                   "playable": version is not None}
        stage = [s for s in STAGES if reached[s]][-1]
        first = m.roms[0]
        if bad_pointer:
            blocker = "published pointer unreadable"
        elif not recipe:
            blocker = "no recipe yet"
        elif rom == "missing":
            blocker = f"needs {first.name} ({first.region}, sha1 {first.sha1[0]})"
        elif rom == "unknown":
            blocker = "rom status unknown (no usable inventory)"
        elif version is not None:
            blocker = None
        elif candidate is not True:
            blocker = "not built yet" if candidate is False else "candidate status unreadable"
        elif verified is not True:
            blocker = "not independently verified" if verified is False else "candidate evidence unreadable"
        else:
            blocker = "awaiting owner acceptance"
        profile = getattr(m, "controller", None)
        controller = (None if profile is None else
                      {"version": int(profile.version), "models": [str(x) for x in profile.models],
                       "deadzone": float(profile.deadzone), "rumble": bool(profile.rumble)})
        games[m.id] = {"name": m.name, "platform": m.platform,
                       "route": getattr(m, "route", "source"), "recipe": recipe, "rom": rom,
                       "candidate": candidate, "verified": verified, "published": version,
                       "saves": _save_count(paths.state, m.id), "stage": stage, "blocker": blocker,
                       "controller_profile": (m.controller.version
                                              if getattr(m, "controller", None) else None),
                       "controller": controller,
                       "controller_missing": bool(getattr(m, "entrypoint", None) and profile is None)}

    workspace = None
    if workspace_ok:
        try:
            usage = shutil.disk_usage(paths.workspace)
            workspace = {"total_bytes": usage.total, "used_bytes": usage.used}
        except OSError:
            pass
    try:
        ids = sorted(p.name for p in library.iterdir() if p.is_dir())
    except OSError:
        ids = []
    in_library = sorted(i for i in ids if (games[i]["published"] if i in games
                                           else _published(library, i)[0]))
    return {"schema": 1, "generated_at": stamp, "inventory": progress if isinstance(progress, dict) else None,
            "games": games, "workspace": workspace, "library": in_library,
            "manifest_errors": errors}


def write_production_status(paths: Paths, text: str) -> Path:
    """Atomically write state/production/status.json (temp file, then replace)."""
    directory = paths.state / "production"
    directory.mkdir(exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".status-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o644)               # readable by the Observatory's user
        target = directory / "status.json"
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


def _play_env() -> dict[str, str]:
    return {k: os.environ[k] for k in PLAY_ENV if k in os.environ}


_ROM_DIR = re.compile(r"hamcomp-rom-(.+)-(\d+)")


def _pid_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _remove_stale_rom_dirs(base: Path) -> None:
    """Delete hamcomp-rom-GAME-PID directories whose pid is no longer running."""
    try:
        entries = list(base.iterdir())
    except OSError:
        return
    for entry in entries:
        found = _ROM_DIR.fullmatch(entry.name)
        if (not found or entry.is_symlink() or not entry.is_dir()
                or _pid_running(int(found.group(2)))):
            continue
        shutil.rmtree(entry, ignore_errors=True)


def _provision_single(checked: Paths, manifest, directory: Path, name: str) -> Path:
    """One runtime input for a definition: a named exact file (owner decision 7), verified and optionally extracted,
    or a ROM found through the hashed inventory. Raises GameError naming what is missing."""
    req = manifest.roms[0]
    if req.named:
        try:
            source = asset_roots.named_file(checked.roms, req.named)
            return inputs.provision_named(source, req.sha1, req.size, directory, name)
        except (OSError, inputs.InputError) as exc:
            raise GameError(f"needs {req.name} ({req.named}): {exc}. Nothing was downloaded.") from exc
    sha1s = [h for r in manifest.roms for h in r.sha1]
    for source in _rom_sources(checked, manifest):
        try:
            return inputs.provision_rom(source, sha1s, directory, name)
        except inputs.InputError:
            continue
    raise GameError(f"{_needs(req)}; no archive file verified. Nothing was downloaded.")


def _rom_sources(checked: Paths, manifest) -> list[Path]:
    index = romscan.sha1_index(romscan.load_inventory(
        checked.state / "inventory" / "inventory.json"))
    sources: list[Path] = []
    for requirement in manifest.roms:
        for sha1 in requirement.sha1:
            sources.extend(checked.roms / rel for rel in index.get(sha1, []))
    return sources


def _rom_set_collection(manifest):
    """The one registered hash collection a multi-file [[rom]] set belongs to, or None for a
    manifest that doesn't use one (the original, unchanged single-target model below)."""
    targeted = [r for r in manifest.roms if r.target is not None]
    if not targeted:
        return None
    # manifest.py already requires every targeted entry to share one collection and that it
    # be registered (_archive_glob), so this lookup cannot fail.
    name = targeted[0].archive[0].split("/", 1)[0]
    return next(c for c in asset_roots.hashable() if c.directory == name)


def _rom_set_candidates(checked: Paths, collection) -> dict[str, Path]:
    """{sha1: path} for every regular file directly in this one registered collection.

    asset_roots.walk's own collections= filter: this never opens any other collection, and
    never MAME, which asset_roots never registers at all -- scoping is structural, not a
    convention this function has to get right on its own.
    """
    found: dict[str, Path] = {}
    for _collection, entry in asset_roots.walk(checked.roms, collections=(collection,)):
        path = Path(entry.path)
        digest = romscan.hash_file(path)
        if digest:
            found.setdefault(digest, path)
    return found


def provision_rom_set(checked: Paths, manifest, directory: Path) -> dict[str, Path]:
    """Provision every file of a multi-file [[rom]] set (e.g. an arcade board) into
    ``directory``, each under its own declared ``target`` name.

    A missing or wrong-hash file raises naming that specific requirement, never a generic
    failure. Unlike the single-target path, nothing here is matched against more than one
    collection, and nothing outside the declared targets is ever copied: nowhere does this
    read the collection's own directory listing except to look up a requirement's own sha1.
    """
    collection = _rom_set_collection(manifest)
    if collection is None:
        raise GameError(f"{manifest.id}: manifest has no multi-file [[rom]] set")
    candidates = _rom_set_candidates(checked, collection)
    staged: dict[str, Path] = {}
    for requirement in manifest.roms:
        if requirement.target is None:
            continue
        source = next((candidates[h] for h in requirement.sha1 if h in candidates), None)
        if source is None:
            raise GameError(
                f"{manifest.id}: {requirement.name} ({requirement.target}) not found in "
                f"{collection.directory}/ -- missing, or present with the wrong hash. "
                "Nothing was downloaded.")
        staged[requirement.target] = inputs.provision_rom(
            source, requirement.sha1, directory, requirement.target)
    return staged


def _run_child(argv, env, cwd) -> int:
    """Run the game as a child, forwarding SIGINT/SIGTERM; return its exit status."""
    state = {"child": None, "pending": []}

    def forward(signum, _frame):
        child = state["child"]
        if child is None:
            state["pending"].append(signum)
        elif child.poll() is None:
            child.send_signal(signum)

    previous = {s: signal.signal(s, forward) for s in (signal.SIGINT, signal.SIGTERM)}
    try:
        child = subprocess.Popen(list(argv), env=env, cwd=cwd)
        state["child"] = child
        for signum in state["pending"]:
            child.send_signal(signum)
        while True:
            try:
                return child.wait()
            except KeyboardInterrupt:     # handler already forwarded it
                continue
    finally:
        for s, handler in previous.items():
            signal.signal(s, handler)


def _smoke_passed(stage: Path) -> bool:
    try:
        return json.loads((stage / "smoke.json").read_text()).get("status") == "PASS"
    except (OSError, ValueError, AttributeError):
        return False


def _candidate_run_tree(paths: Paths, game: str, manifest, saves_root: Path, *, dry_run: bool) -> Path:
    """The newest staged candidate whose headless smoke passed, ready to play before acceptance. It runs from a verified disposable
    copy (runcache; launch.stage_for_run checks it against the candidate's digest), never in place, so nothing the game writes can
    change the candidate that accept attests. The same entrypoint and saves checks as a published version; a dry run pins nothing."""
    if saves_root.is_symlink() or not saves_root.is_dir():
        raise GameError("saves directory unavailable; refusing to create or fall back")
    base = candidates_dir(paths, game)
    staged = sorted((p for p in base.glob("*") if (p / "machine.json").is_file()),
                    key=lambda p: (p / "machine.json").stat().st_mtime) if base.is_dir() else []
    if not staged:
        raise GameError("not installed; run: hamcomp install " + game)
    passed = [p for p in staged if _smoke_passed(p)]
    if not passed:
        raise GameError(f"the staged candidate {staged[-1].name[:12]} has no passing headless smoke; run: hamcomp install " + game)
    stage = passed[-1]
    if not (stage / "tree" / manifest.entrypoint).is_file():
        raise GameError("entrypoint missing")
    try:
        tree = launch.stage_for_run(stage, paths.workspace / "runcache" / game)     # digest-verified copy (LaunchError if it differs)
    except (evidence.EvidenceError, publish.PublishError, OSError) as exc:
        raise GameError(f"staged candidate unreadable: {exc}") from exc
    exe = tree / manifest.entrypoint
    try:
        gone = runtime.missing(exe, gcroot_dir(game))
        if gone and not dry_run:
            runtime.pin(exe, gcroot_dir(game))
            gone = runtime.missing(exe, gcroot_dir(game))
    except (runtime.RuntimeError_, subprocess.SubprocessError, OSError) as exc:
        raise GameError(f"runtime libraries could not be pinned: {exc}") from exc
    if gone and not dry_run:
        raise GameError(f"runtime libraries are gone from the Nix store: {gone[:2]}")
    return tree


def select_profile(manifest, name: str | None):
    """The profile to run (None when the manifest declares none). No name means the default; an unknown name is refused."""
    profiles = getattr(manifest, "profiles", ()) or ()
    if not profiles:
        if name is not None:
            raise GameError(f"{manifest.id} declares no profiles")
        return None
    if name is None:
        return next(p for p in profiles if p.default)
    found = next((p for p in profiles if p.id == name), None)
    if found is None:
        raise GameError(f"unknown profile {name!r}; {manifest.id} offers: {', '.join(p.id for p in profiles)}")
    return found


def profile_save_name(game: str, profile) -> str:
    """The save directory name: the game's own for the default profile, a separate one for every other profile."""
    return game if profile is None or profile.default else f"{game}@{profile.id}"


def _play_manifest(paths: Paths, game: str, spec, manifest, *, dry_run: bool, profile=None):
    """Copy the ROM in, run the game as a child, remove the copy however it ends."""
    base = Path(os.environ.get("XDG_RUNTIME_DIR") or paths.workspace)
    rom_dir = base / f"hamcomp-rom-{game}-{os.getpid()}"
    if not dry_run:
        _remove_stale_rom_dirs(base)
    made = False
    try:
        with checked_state(paths, roms=True) as checked:
            library = checked.state / "library"
            saves_root = (NAS_STATE if paths.production else paths.state) / "saves"
            (checked.state / "saves" / game).mkdir(parents=True, exist_ok=True)
            try:
                pointer = publish.read_pointer(library / game) if (library / game).is_dir() else None
            except publish.PublishError as exc:
                raise GameError(str(exc)) from exc
            except (ValueError, OSError) as exc:
                raise GameError(f"invalid version pointer: {exc}") from exc
            try:
                if pointer:
                    resolved = launch.resolve(library, saves_root, game, paths.manifests,
                                              rom_dir=rom_dir)
                    version, origin = resolved.version, "published"
                    tree = launch.stage_for_run(library / game / "versions" / version,
                                                paths.workspace / "runcache" / game)
                else:
                    # Not published yet: play the latest staged candidate, as a source-route game does, so the owner
                    # can play it before accepting (accept requires saves from a real play).
                    tree = _candidate_run_tree(paths, game, manifest, saves_root, dry_run=dry_run)
                    version, origin = tree.name, "candidate (awaiting your acceptance)"
                save_name = profile_save_name(game, profile)
                if not dry_run:
                    (saves_root / save_name).mkdir(parents=True, exist_ok=True)
                argv, env, cwd = launch.build_command(
                    spec, tree, saves_root / save_name, launch.data_dir_for(saves_root, save_name), rom_dir)
                if profile is not None:
                    clash = sorted(set(dict(profile.env)) & set(env))
                    if clash:                             # parse-time checks make this unreachable; refuse, never override
                        raise GameError(f"profile {profile.id} would override {', '.join(clash)}")
                    env.update(dict(profile.env))
                    env["HAMCOMP_PROFILE"] = profile.id
            except launch.LaunchError as exc:
                raise GameError(str(exc)) from exc
            first = manifest.roms[0]
            multi = any(r.target is not None for r in manifest.roms)
            if multi:
                collection = _rom_set_collection(manifest)
                candidates = _rom_set_candidates(checked, collection)
                missing = next((r for r in manifest.roms
                               if r.target is not None and not any(h in candidates for h in r.sha1)),
                              None)
                if missing is not None:
                    raise GameError(
                        f"needs {missing.name} ({missing.target}); not found in "
                        f"{collection.directory}/. Nothing was downloaded.")
            elif first.named:
                if not named_present(checked.roms, manifest):
                    raise GameError(f"needs {first.name} ({first.named}) at its declared size. Nothing was downloaded.")
            else:
                sources = _rom_sources(checked, manifest)
                if not sources:
                    raise GameError(f"needs {first.name} ({first.region}, sha1 {first.sha1[0]}); "
                                    "no matching file in the ROM archive. Nothing was downloaded.")
            print(f"{game} {version[:12]} ({origin})" + (f" profile {profile.id}" if profile else "")
                  + f"\nsaves: {saves_root / profile_save_name(game, profile)}", file=sys.stderr)
            if dry_run:
                print(" ".join(argv), file=sys.stderr)
                return argv
            if rom_dir.exists() or rom_dir.is_symlink():   # our own pid: a leftover, not a live run
                shutil.rmtree(rom_dir, ignore_errors=True)
            base.mkdir(parents=True, exist_ok=True)
            rom_dir.mkdir(mode=0o700)
            made = True
            os.chmod(rom_dir, 0o700)
            if multi:
                provision_rom_set(checked, manifest, rom_dir)
            else:
                _provision_single(checked, manifest, rom_dir, spec.rom_target)
        return _run_child(argv, {**_play_env(), **env}, cwd)
    finally:
        if made:
            shutil.rmtree(rom_dir, ignore_errors=True)


_CONTROLLER_ENV = ("SDL_JOYSTICK_HIDAPI_PS5", "SDL_JOYSTICK_HIDAPI_PS5_RUMBLE",
                   "SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD",
                   "SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "SDL_JOYSTICK_HIDAPI_STEAM",
                   "HAMCOMP_CONTROLLER_VERSION", "HAMCOMP_CONTROLLER_DEADZONE",
                   "HAMCOMP_CONTROLLER_MODELS", "HAMCOMP_CONTROLLER_PROMPTS",
                   "HAMCOMP_CONTROLLER_TRIGGER_DEADZONE",
                   "SDL_GAMECONTROLLER_USE_BUTTON_LABELS")


def _direct_env(command_env: dict[str, str], manifest) -> dict[str, str]:
    """Exec env for the source-route direct path.

    The caller's play env, the definition's own run_env keys, and, when the
    definition has a [controller] profile, the SDL_* and HAMCOMP_CONTROLLER_*
    keys it produces (including prompts, button labels and, only when set, the
    trigger dead zone, since build_command omits that key otherwise). The
    direct path keeps the caller's HOME, so build_command's HOME and
    XDG_DATA_HOME are never forwarded (unless the definition sets them itself).
    A run_env value wins over a profile default because build_command applied it last.
    """
    keys = [k for k in _CONTROLLER_ENV if manifest.controller is not None and k in command_env]
    keys += [k for k, _ in manifest.run_env]
    return {**_play_env(), **{k: command_env[k] for k in keys}}


def play(paths: Paths, game: str, *, dry_run: bool = False, profile: str | None = None):
    """Verify, then run the game. Saves live on the NAS.

    A Nix-route game gets its ROM copied in per launch and runs as a child; a
    source-route game (ROM baked into the build) replaces this process.
    """
    if game not in RECIPES:
        try:
            manifest = launch.manifest_for(game, paths.manifests)
            spec = launch.spec_for(game, paths.manifests)
        except launch.LaunchError as exc:
            raise GameError(str(exc)) from exc
        if spec is None or manifest is None or spec.rom_target is None:
            if spec is None:
                raise GameError("unknown game")
            raise GameError("manifest game has no rom_target; nothing to supply at runtime")
        return _play_manifest(paths, game, spec, manifest, dry_run=dry_run, profile=select_profile(manifest, profile))
    if profile is not None:
        raise GameError(f"{game} declares no profiles")
    manifest = definition(paths, game, require_smoke=False)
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
    exe = tree / manifest.entrypoint
    pins = runtime.missing(exe, gcroot_dir(game))
    if pins:
        runtime.pin(exe, gcroot_dir(game))
        pins = runtime.missing(exe, gcroot_dir(game))
        if pins:
            raise GameError(f"runtime libraries are gone from the Nix store: {pins[:2]}")
    savepath = saves_root / game
    spec = launch.RuntimeSpec(manifest.entrypoint, manifest.run_args, manifest.run_env, None,
                              manifest.controller)
    try:
        argv, command_env, _ = launch.build_command(spec, tree, savepath,
                                                    saves_root.parent / "data" / game)
    except launch.LaunchError as exc:
        raise GameError(str(exc)) from exc
    env = _direct_env(command_env, manifest)
    print(f"{game} {version[:12]} ({origin})\nsaves: {savepath}", file=sys.stderr)
    if dry_run:
        return argv
    os.chdir(tree)
    os.execve(argv[0], list(argv), env)


# The owner's guided acceptance checklist, in evidence.CONTROLLER_ITEMS order.
CHECKLIST = (
    ("buttons", "Did every gameplay button, the menus and pause work in game"),
    ("sticks", "Did both sticks move and aim correctly, with no drift"),
    ("rumble", "Did rumble work"),
    ("audio", "Did the game's audio play correctly"),
    ("save_load", "Did you save, quit, relaunch and load that save"),
    ("clean_exit", "Did the game exit cleanly (no hang, crash or leftover process)"),
)
MAX_TRIES = 5


def _ask_terminal(prompt: str) -> str:
    """One answer from the owner's terminal (prompts go to stderr; stdout stays JSON)."""
    sys.stderr.write(prompt)
    sys.stderr.flush()
    line = sys.stdin.readline()
    if not line:
        raise GameError("checklist ended without an answer; nothing was published")
    return line.strip()


def _choose(ask, prompt: str, choices: dict):
    keys = "/".join(choices)
    for _ in range(MAX_TRIES):
        answer = ask(f"{prompt} [{keys}] ").strip().lower()
        if answer in choices:
            return choices[answer]
    raise GameError("no valid answer; nothing was published")


def _text(ask, prompt: str, minimum: int) -> str:
    for _ in range(MAX_TRIES):
        answer = ask(prompt).strip()
        if len(answer) >= minimum:
            return answer[:evidence.MAX_NOTE]
    raise GameError("no usable answer; nothing was published")


def controller_checklist(game: str, name: str, ask) -> dict:
    """Ask the owner the acceptance checklist; return its answers (no PASS is assumed)."""
    assert tuple(item for item, _ in CHECKLIST) == evidence.CONTROLLER_ITEMS
    sys.stderr.write(f"Acceptance checklist for {name} ({game}). "
                     "Answer from what you just did in the game.\n")
    suitable = _choose(ask, "Is this a controller game?", {"y": True, "n": False})
    controller, rationale = None, ""
    if suitable:
        controller = {
            "model": _choose(ask, "Controller: DualSense (d) or DualSense Edge (e)?",
                             {"d": "dualsense", "e": "dualsense-edge"}),
            "transport": _choose(ask, "Connected by USB (u) or Bluetooth (b)?",
                                 {"u": "usb", "b": "bluetooth"}),
        }
    else:
        rationale = _text(ask, "Why is it not a controller game? ", 10)
    results, notes = {}, {}
    for item, question in CHECKLIST:
        if not suitable and item in evidence.CONTROLLER_ONLY_ITEMS:
            results[item] = evidence.NOT_APPLICABLE
            continue
        choices = {"p": evidence.PASS, "f": evidence.FAIL}
        if item in evidence.OPTIONAL_ITEMS:
            choices["u"] = evidence.UNSUPPORTED
        status = _choose(ask, f"{question}? pass (p), fail (f)"
                         + (", or the engine has none (u)" if "u" in choices else ""), choices)
        results[item] = status
        if status == evidence.UNSUPPORTED:
            notes[item] = _text(ask, "What does the engine lack? ", 1)
        elif status == evidence.FAIL:
            notes[item] = _text(ask, "What went wrong? ", 0)
    return {"controller_suitable": suitable, "controller": controller, "rationale": rationale,
            "results": results, "notes": notes}


def _exec_probe(exe: Path, plan_probe, marks) -> bool:
    """Whether the verified local copy runs directly, by the definition's probe if it has one."""
    if not plan_probe:
        return exe.is_file() and os.access(exe, os.X_OK)
    if tuple(plan_probe) not in smoke.EXEC_PROBES:     # runs outside the sandbox: allow-listed only
        raise GameError(f"exec_probe {list(plan_probe)} is not an allowed probe")
    usage = subprocess.run([str(exe), *plan_probe], capture_output=True, timeout=30,
                           env={"PATH": os.environ.get("PATH", "")})
    out = usage.stdout.lower()
    return usage.returncode in (0, 1) and (any(m.lower().encode() in out for m in marks)
                                           or b"usage" in out + usage.stderr.lower())


def sweep_leftover_scratch(paths: Paths) -> bool:
    """Remove build-*/verify-* scratch, but only when no builder holds the work lock.

    A compile-pending run (or attended install) has live scratch with the same
    names; when one is building, nothing is removed (compile-pending sweeps its own
    leftovers at the start of its next run). Returns whether it swept.
    """
    with worklock.held(paths.workspace) as free:
        if free:
            for leftover in paths.workspace.glob("*-*"):
                if leftover.is_dir() and leftover.name.split("-")[0] in ("build", "verify") and leftover.name != "candidates":
                    shutil.rmtree(leftover, ignore_errors=True)
        return bool(free)


def accept(paths: Paths, game: str, *, approver: str, ask=None) -> dict:
    """After the owner has played: the guided checklist, then attest and publish.

    Nothing is published unless the verifier accepts the checklist's attended
    session and every required item passed. ``ask`` is for tests; the owner
    answers on the terminal.
    """
    ask = ask or _ask_terminal
    manifest = definition(paths, game)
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
    try:
        session = verifier.open_attended_session(machine, key=key, game=game, approver=approver)
    except verifier.VerifierError as exc:
        raise GameError(f"acceptance refused: {exc}") from exc
    answers = controller_checklist(game, manifest.name, ask)
    controller = {"schema": evidence.CONTROLLER_SCHEMA, "recorded_by": evidence.OWNER_FLOW,
                  "game": game, "artifact_sha256": digest, **answers,
                  "recorded_at": _utcnow().isoformat(), "session": session}
    (stage / "controller.json").write_text(json.dumps(controller, sort_keys=True, indent=1))
    invalid, failed = evidence.controller_problems(controller)
    if invalid or failed:
        raise GameError(f"not published: {'; '.join(invalid + failed)}. Your answers are in "
                        f"{stage / 'controller.json'}; fix the game and accept again.")
    if not _choose(ask, "Record this evidence and publish?", {"y": True, "n": False}):
        raise GameError("not published (you declined)")

    with checked_state(paths) as checked:
        saves = checked.state / "saves" / game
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
        # Both statuses are the owner's own answers: nothing here assumes a PASS.
        results = controller["results"]
        runtime_smoke = evidence.PASS if not failed else evidence.FAIL
        save_recovery = evidence.PASS if results["save_load"] == evidence.PASS else evidence.FAIL
        try:
            final = verifier.attest_human(machine, key=key, approver=approver, game=game,
                                          runtime_smoke=runtime_smoke, save_recovery=save_recovery,
                                          controller=controller,
                                          ledger=trust.trust_dir() / verifier.SESSION_LEDGER)
        except verifier.VerifierError as exc:
            raise GameError(f"acceptance refused: {exc}") from exc
        library = checked.state / "library"
        library.mkdir(exist_ok=True)
        version = verifier.publish_attested(library, game, stage / "tree", record, final,
                                            policy=policy, key=key)
        saves_before = sorted(p.name for p in saves.iterdir())
        # A nominal ROM directory: resolution only computes the launch, it never
        # creates or reads the ROM (play copies it in per launch).
        resolved = launch.resolve(library, checked.state / "saves", game,
                                  _definition_dir(paths, game),
                                  rom_dir=paths.workspace / f"hamcomp-rom-{game}-check")
    with checked_state(paths) as checked:
        run_tree = launch.stage_for_run(checked.state / "library" / game / "versions" / version,
                                        paths.workspace / "runcache" / game)
    plan = manifest.smoke
    direct_exec = _exec_probe(run_tree / manifest.entrypoint, plan.exec_probe, plan.exec_probe_marks)
    shutil.rmtree(stage, ignore_errors=True)    # the verified copy is now authoritative on the NAS
    sweep_leftover_scratch(paths)
    return {"published": version, "library": str(NAS_STATE / "library" / game / "versions" / version), "runs_from_verified_local_copy": direct_exec,
            "why_not_in_place": "NAS mount forces file_mode=0664 (no execute bit)",
            "saves_preserved": saves_before, "resolved": resolved.version == version,
            "controller": {k: controller[k] for k in ("controller_suitable", "controller", "results")}}
