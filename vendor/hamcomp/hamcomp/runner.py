"""Isolated build runner: bubblewrap sandbox with bounded time and workspace.

The runner executes only an argv chosen by a reviewed recipe. It never takes a
shell string. Workspace accounting is a polled, best-effort ceiling (overshoot is bounded by
write rate x 0.2 s); the independent hard limit is a filesystem quota, still
to be provisioned. The sandbox has no network, no home, no secrets, no ROM archive
and no writable store; the only writable paths are the scratch work tree and
the output directory. Qualify on the real host with ``preflight`` before use.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import threading
import time

GIB = 1024 ** 3
ALLOWED_ENV = ("PATH", "HOME", "LANG", "SOURCE_DATE_EPOCH", "TMPDIR")
# Toolchain variables a reviewed Nix shell may add (compiler wrappers etc.).
TOOL_ENV = frozenset({"PKG_CONFIG", "PKG_CONFIG_PATH", "CC", "CXX", "AR", "AS", "LD", "NM",
                      "OBJCOPY", "OBJDUMP", "RANLIB", "READELF", "SIZE", "STRINGS", "STRIP",
                      "SDL2_PATH", "CONFIG_SHELL", "LIBGL_ALWAYS_SOFTWARE",
                      "__GLX_VENDOR_LIBRARY_NAME", "SDL_AUDIODRIVER", "SDL_VIDEODRIVER"})


class RunnerError(RuntimeError):
    pass


@dataclass(frozen=True)
class Limits:
    wall_seconds: int = 45 * 60
    cpu_seconds: int = 4 * 45 * 60       # 4 threads for the wall budget
    address_space: int = 8 * GIB
    file_size: int = 4 * GIB
    workspace_bytes: int = 20 * GIB


@dataclass(frozen=True)
class Result:
    returncode: int
    timed_out: bool
    workspace_exceeded: bool
    tail: str


def sandbox_argv(bwrap: str, work: Path, out: Path, argv: tuple[str, ...],
                 path_env: str, *, store: str = "/nix/store",
                 extra_env: dict[str, str] | None = None,
                 symlinks: dict[str, str] | None = None,
                 ro_binds: tuple[str, ...] = ()) -> list[str]:
    """Build the bubblewrap command. Pure; unit-testable without running it."""
    if not argv or not all(isinstance(a, str) and "\0" not in a for a in argv):
        raise RunnerError("invalid argv")
    for directory in (work, out):
        if not directory.is_absolute() or directory.is_symlink() or not directory.is_dir():
            raise RunnerError("work and output must be real absolute directories")
    extra = []
    for key, value in sorted((extra_env or {}).items()):
        if (key in ALLOWED_ENV or "\0" in value
                or not (key in TOOL_ENV or key.startswith("NIX_"))):
            raise RunnerError(f"environment variable not allowed: {key}")
        extra += ["--setenv", key, value]
    binds = []
    for path in ro_binds:
        if path not in ("/run/opengl-driver",):
            raise RunnerError(f"read-only bind not allowed: {path}")
        binds += ["--ro-bind-try", path, path]
    links = []
    for dest, target in sorted((symlinks or {}).items()):
        # Only the conventional interpreter paths, pointing into the read-only store.
        if dest not in ("/usr/bin/env", "/bin/sh") or not target.startswith(store + "/") \
                or ".." in target or "\0" in target:
            raise RunnerError(f"symlink not allowed: {dest}")
        links += ["--symlink", target, dest]
    return [
        bwrap,
        "--unshare-all",            # user, ipc, pid, net, uts, cgroup: no network
        "--die-with-parent", "--new-session",
        "--cap-drop", "ALL",
        "--clearenv",
        "--ro-bind", store, store,
        "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
        "--bind", str(work), "/work",
        "--bind", str(out), "/out",
        "--chdir", "/work",
        "--setenv", "PATH", path_env,
        "--setenv", "HOME", "/tmp",
        "--setenv", "LANG", "C.UTF-8",
        "--setenv", "SOURCE_DATE_EPOCH", "1",
        "--setenv", "TMPDIR", "/tmp",
        *binds,
        *links,
        *extra,
        "--", *argv,
    ]


def _tree_size(path: Path) -> int:
    total = 0
    for directory, _dirs, files in os.walk(path, followlinks=False):
        for name in files:
            try:
                total += os.lstat(os.path.join(directory, name)).st_size
            except OSError:
                pass
    return total


def run(bwrap: str, work: Path, out: Path, argv: tuple[str, ...], path_env: str,
        limits: Limits = Limits(), *, log: Path | None = None,
        extra_env: dict[str, str] | None = None,
        symlinks: dict[str, str] | None = None,
        ro_binds: tuple[str, ...] = ()) -> Result:
    command = sandbox_argv(bwrap, work, out, argv, path_env, extra_env=extra_env,
                           symlinks=symlinks, ro_binds=ro_binds)

    def apply_limits():
        os.setsid()
        resource.setrlimit(resource.RLIMIT_CPU, (limits.cpu_seconds, limits.cpu_seconds))
        resource.setrlimit(resource.RLIMIT_AS, (limits.address_space, limits.address_space))
        size = min(limits.file_size, limits.workspace_bytes)
        resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    sink = open(log, "wb") if log else subprocess.DEVNULL
    proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=sink,
                            stderr=subprocess.STDOUT, env={}, preexec_fn=apply_limits)
    state = {"exceeded": False, "timed_out": False}
    stop = threading.Event()

    def kill():
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def watch():
        deadline = time.monotonic() + limits.wall_seconds
        while not stop.wait(0.2):
            if time.monotonic() > deadline:
                state["timed_out"] = True
                return kill()
            if _tree_size(work) + _tree_size(out) > limits.workspace_bytes:
                state["exceeded"] = True
                return kill()

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        returncode = proc.wait()
    finally:
        stop.set()
        watcher.join()
        kill()  # never leave stragglers from this build's session
        if log:
            sink.close()
    tail = ""
    if log and log.exists():
        tail = log.read_bytes()[-2000:].decode("utf-8", "replace")
    return Result(returncode, state["timed_out"], state["exceeded"], tail)


CANARY = r"""
import os, socket, sys
bad = []
def denied(name, fn):
    try:
        fn()
    except OSError:
        return
    bad.append(name)
s = socket.socket(); s.settimeout(2)
denied("network", lambda: s.connect(("1.1.1.1", 443)))
denied("home", lambda: os.listdir("/home/tristan"))
denied("store-write", lambda: open("/nix/store/canary", "w"))
denied("rom-archive", lambda: os.listdir("/mnt/infernalnexus"))
denied("etc-shadow", lambda: open("/etc/shadow"))
if set(os.environ) - {"PATH", "HOME", "LANG", "SOURCE_DATE_EPOCH", "TMPDIR", "PWD"}:
    bad.append("environment")
if os.getuid() == 0 and "CapEff:\t0000000000000000" not in open("/proc/self/status").read():
    bad.append("capabilities")
open("/out/canary", "w").write("ok")
print("FAIL " + ",".join(bad) if bad else "PASS")
sys.exit(1 if bad else 0)
"""


def preflight(bwrap: str, python: str, scratch: Path, path_env: str) -> bool:
    """Prove the sandbox boundaries on this host with real denied operations."""
    work, out = scratch / "preflight-work", scratch / "preflight-out"
    work.mkdir(); out.mkdir()
    result = run(bwrap, work, out, (python, "-c", CANARY), path_env,
                 Limits(wall_seconds=30), log=scratch / "preflight.log")
    return result.returncode == 0 and (out / "canary").read_text() == "ok" \
        and "PASS" in result.tail
