"""Headless runtime smoke: start the game under a virtual display, no desktop.

Runs the binary inside the same bubblewrap sandbox as the build (no network,
no home, read-only store), against Xvfb and Mesa software rendering, with a
disposable save path. It proves the binary starts, links, renders and stays up;
it does not prove the game is playable. That is the owner's acceptance.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import tempfile

from . import runner

SMOKE_SECONDS = 20


@dataclass(frozen=True)
class Smoke:
    status: str          # PASS / FAIL
    detail: str


def _tool_env() -> dict[str, str]:
    out = subprocess.run(["nix-shell", "-p", "xvfb-run", "xorg-server", "xauth", "--run", "env -0"],
                         capture_output=True, check=True, timeout=300).stdout
    env = dict(item.split("=", 1) for item in out.decode().split("\0") if "=" in item)
    return {"PATH": env["PATH"]}


def headless_smoke(executable: Path, scratch: Path, *, bwrap: str, seconds: int = SMOKE_SECONDS) -> Smoke:
    """Run ``executable`` for ``seconds`` virtual seconds; PASS if it is still alive."""
    work = Path(tempfile.mkdtemp(prefix="smoke-", dir=scratch))
    out = Path(tempfile.mkdtemp(prefix="smoke-out-", dir=scratch))
    (work / "save").mkdir()
    env = _tool_env()
    # The executable is copied in so the smoke never touches the install tree.
    (work / "game").write_bytes(executable.read_bytes())
    os.chmod(work / "game", 0o755)
    argv = ("sh", "-c",
            f"timeout {seconds} xvfb-run -a -s '-screen 0 1280x720x24' /work/game --savepath /work/save; "
            "echo exit=$?")
    result = runner.run(
        bwrap, work, out, argv, env["PATH"], runner.Limits(wall_seconds=seconds + 60),
        log=scratch / "smoke.log", ro_binds=("/run/opengl-driver",),
        extra_env={"LIBGL_ALWAYS_SOFTWARE": "1", "__GLX_VENDOR_LIBRARY_NAME": "mesa",
                   "SDL_AUDIODRIVER": "dummy"},
        symlinks=_links(env["PATH"]))
    # `timeout` exits 124 when it had to kill a still-running game: that is the pass.
    text = result.tail
    survived = "exit=124" in text
    saved = (work / "save" / "sm64config.txt").exists() or (work / "save" / "sm64_save_file.bin").exists()
    if survived and saved:
        return Smoke("PASS", f"ran {seconds}s under Xvfb/Mesa and wrote its save files")
    return Smoke("FAIL", f"survived={survived} saved={saved}; tail: {text[-300:]!r}")


def _links(path_env: str) -> dict[str, str]:
    from .pipeline import interpreter_links
    return interpreter_links(path_env)
