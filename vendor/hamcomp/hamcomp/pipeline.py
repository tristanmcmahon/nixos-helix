"""Supervised build pipeline: verified source + verified ROM -> install tree.

Deterministic orchestration only. The pipeline stages the pinned public source
and the user's own verified ROM into scratch, runs the reviewed recipe inside
the sandbox, collects exactly the declared outputs, and emits an evidence
record. Checks it cannot establish itself (mount, runtime smoke, save recovery,
tests, independent evaluation) are recorded as non-PASS, so the record cannot
qualify for publication until the trusted verifier and a human supply them.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import stat
import subprocess

from . import evidence, inputs, runner
from .recipes import Recipe, recipe_digest

TOOL_KEYS = runner.TOOL_ENV | {"PATH"}


class PipelineError(RuntimeError):
    pass


@dataclass(frozen=True)
class Build:
    install: Path
    record: dict
    log_tail: str


def toolchain_env(nix_file: Path, attr: str = "shell") -> dict[str, str]:
    """Read the reviewed Nix shell's compiler environment (no ambient env)."""
    out = subprocess.run(["nix-shell", "--pure", str(nix_file), "-A", attr, "--run", "env -0"],
                         capture_output=True, check=True, timeout=300).stdout
    env = dict(item.split("=", 1) for item in out.decode().split("\0") if "=" in item)
    return {k: v for k, v in env.items() if k in TOOL_KEYS or k.startswith("NIX_")}


def interpreter_links(path_env: str) -> dict[str, str]:
    """/usr/bin/env and /bin/sh for shebang scripts, from the toolchain's own PATH."""
    links = {}
    for dest, name in (("/usr/bin/env", "env"), ("/bin/sh", "sh")):
        for directory in path_env.split(":"):
            candidate = Path(directory, name)
            if candidate.is_file():
                real = os.path.realpath(candidate)
                if real.startswith("/nix/store/"):
                    links[dest] = real
                break
    return links


def _copy_source(source: Path, destination: Path) -> None:
    if destination.exists():
        raise PipelineError("work tree already exists")
    shutil.copytree(source, destination, symlinks=False)
    for path in [destination, *destination.rglob("*")]:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            raise PipelineError("symlink in source tree")
        path.chmod((info.st_mode | 0o200) if not stat.S_ISDIR(info.st_mode) else (info.st_mode | 0o700))


def build(recipe: Recipe, *, source: Path, rom: Path | None, scratch: Path, env: dict[str, str],
          bwrap: str, python: str, stage_rom=inputs.prepare_sm64_us,
          limits: runner.Limits = runner.Limits(), mount_preflight: str = evidence.SKIPPED,
          candidate_commit: str = "unbound") -> Build:
    """Run one supervised attempt in ``scratch`` (a fresh, owned directory)."""
    if scratch.is_symlink() or not scratch.is_dir() or any(scratch.iterdir()):
        raise PipelineError("scratch must be a fresh empty directory")
    checks = {name: evidence.UNKNOWN for name in evidence.REQUIRED_CHECKS}
    checks["mount_preflight"] = mount_preflight
    work, out, install = scratch / "work", scratch / "out", scratch / "install"
    out.mkdir(); install.mkdir()
    path_env = env.get("PATH", "")
    extra = {k: v for k, v in env.items() if k != "PATH"}

    checks["sandbox_preflight"] = evidence.PASS if runner.preflight(
        bwrap, python, scratch, path_env) else evidence.FAIL
    if checks["sandbox_preflight"] != evidence.PASS:
        return _finish(recipe, checks, install, candidate_commit, "", "sandbox preflight failed")

    source_digest = evidence.tree_digest(source, allow_links=True)
    if source_digest != recipe.source_tree_sha256:
        raise PipelineError("source tree does not match the reviewed pin")
    _copy_source(source, work)

    rom_sha256 = ""
    try:
        if rom is None:
            raise inputs.InputError("ROM not available")
        rom_sha256 = stage_rom(rom, work)
        checks["rom_verification"] = evidence.PASS
    except inputs.InputError as exc:
        # A missing or wrong ROM is a report, never a download task.
        checks["rom_verification"] = evidence.FAIL
        return _finish(recipe, checks, install, candidate_commit, "", f"needs ROM: {exc}",
                       source_digest=source_digest)

    result = runner.run(bwrap, work, out, recipe.argv, path_env, limits,
                        log=scratch / "build.log", extra_env=extra,
                        symlinks=interpreter_links(path_env))
    built = [work / rel for rel in recipe.output]
    ok = (result.returncode == 0 and not result.timed_out and not result.workspace_exceeded
          and all(p.is_file() and not p.is_symlink() for p in built))
    checks["build"] = evidence.PASS if ok else evidence.FAIL
    if ok:
        for rel in recipe.output:
            target = install / Path(rel).name
            shutil.copy2(work / rel, target)
        checks["install_tree_digest"] = evidence.PASS
    return _finish(recipe, checks, install, candidate_commit, rom_sha256,
                   result.tail, source_digest=source_digest)


def _finish(recipe, checks, install, commit, rom_sha256, tail, *, source_digest="") -> Build:
    artifact = evidence.tree_digest(install) if checks.get("install_tree_digest") == evidence.PASS else "0" * 64
    record = {
        "candidate_commit": commit, "recipe_digest": recipe_digest(recipe),
        "upstream_revision": recipe.upstream_revision, "artifact_sha256": artifact,
        "toolchain": "reviewed nix shell (recipes/sm64ex.nix)", "policy_version": "pilot-0",
        # Not an independent identity: the trusted verifier must replace this.
        "evaluator": "builder-self-report-unverified",
        "source_tree_sha256": source_digest, "rom_staged_sha256": rom_sha256,
        "checks": checks,
    }
    return Build(install, record, tail)
