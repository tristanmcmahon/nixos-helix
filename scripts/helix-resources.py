#!/usr/bin/env python3
"""Helix-owned gaming lease and local-inference arbitration (Linux/systemd)."""
from __future__ import annotations

import argparse
import fcntl
from pathlib import Path
import pwd
import re
import subprocess
import sys
import time

ROOT = Path("/run/helix-resources")
OLLAMA = "ollama.service"
WORKER = "hamcomp-discovery.service"
# hamComp's unattended compile (helix.hamcomp.compile). Stopped, without
# waiting, the moment gaming is detected; its processes (including the headless
# smoke of a game it built) are never mistaken for the owner's game.
COMPILE = "hamcomp-compile.service"
# Preemptible slices (--preempt-slice, from helix.resources.preemptibleSlices):
# everything in them is stopped, without waiting, the moment gaming is
# detected, before the Ollama drain. Helix CI runs in helix-ci.slice.
SLICE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\.slice")
RUNNING = {"active", "activating", "reloading"}
BUSY = {"gamescope", "retroarch", "pcsx2-qt", "rpcs3", "shadps4",
        "dolphin-emu", "gzdoom", "uzdoom", "ppsspp", "PPSSPPSDL"}


def acquire_exclusive(lock, attempts: int = 6, delay: float = 0.05) -> bool:
    """Try to take the lease exclusively, riding out momentary contention.

    A running game holds the lease shared for as long as it runs, so it blocks
    every attempt. A probe (``admit``) or the daemon itself holds it for
    milliseconds, so a single failed attempt must not be read as "gaming".
    """
    for attempt in range(attempts):
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if attempt + 1 < attempts:
                time.sleep(delay)
    return False


def publish(root: Path, value: str) -> None:
    if status(root) == value:
        return
    tmp = root / ".status"
    tmp.write_text(value + "\n")
    tmp.chmod(0o644)
    tmp.replace(root / "status")


def status(root: Path) -> str:
    try:
        return (root / "status").read_text().strip()
    except OSError:
        return "unavailable"


def systemctl(*args: str) -> str:
    return subprocess.run(["systemctl", *args], check=True, text=True,
                          stdout=subprocess.PIPE, timeout=45).stdout.strip()


def active(unit: str) -> str:
    return systemctl("show", "--property=ActiveState", "--value", unit)


COMPILE_CGROUP = "/system.slice/" + COMPILE


def in_compile_unit(entry: Path) -> bool:
    """Whether the process is in the system hamcomp-compile.service's cgroup (or below it).

    An exact path match: a user-manager unit, or anything else, with the same
    name is still checked for games.
    """
    try:
        for line in (entry / "cgroup").read_text().splitlines():
            path = line.split(":", 2)[-1].rstrip()
            if path == COMPILE_CGROUP or path.startswith(COMPILE_CGROUP + "/"):
                return True
    except OSError:
        pass
    return False


def detected_game(uid: int, proc: Path = Path("/proc")) -> bool:
    """Best-effort fallback; explicit leases provide pre-launch protection."""
    for entry in proc.iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
            if in_compile_unit(entry):
                # The compile unit's own headless smoke runs a game binary as the
                # owner; it must not pre-empt the compile that started it.
                continue
            if (entry / "comm").read_text().strip() in BUSY:
                return True
            env = (entry / "environ").read_bytes().split(b"\0")
            if any(x.startswith(b"SteamAppId=") and x[11:].isdigit()
                   and int(x[11:]) > 0 for x in env):
                return True
        except (OSError, ValueError):
            continue
    return False


class Controller:
    def __init__(self, root: Path, worker: bool, ctl=systemctl, state=active, compile_unit: bool = False,
                 preempt_slices: tuple[str, ...] = ()):
        self.root = root
        self.worker = worker
        self.compile_unit = compile_unit
        self.preempt_slices = tuple(preempt_slices)
        self.ctl = ctl
        self.state = state
        self.hold = root / "gaming"
        self.resume = root / "resume-ollama"

    def gaming(self) -> None:
        # Record restoration intent before publishing the start inhibitor.
        if not self.hold.exists():
            if self.state(OLLAMA) in {"active", "activating", "reloading"}:
                self.resume.touch()
            publish(self.root, "draining")
            self.hold.touch()
        # Preemptible slices (Helix CI) are stopped first and never waited for:
        # gaming is published without waiting on them, and the inhibitor above
        # already blocks their restart. A slice that is not loaded reads
        # inactive, so a missing slice is never stopped. Gaming never loses to
        # CI: a failed or timed-out query or stop is logged and the compile
        # stop and Ollama drain still run; the next tick asks again.
        for name in self.preempt_slices:
            try:
                if self.state(name) in RUNNING:
                    self.ctl("stop", "--no-block", name)
            except (OSError, subprocess.SubprocessError) as exc:
                print(f"resource arbitration: could not stop {name}: {exc}", file=sys.stderr, flush=True)
        # The compile only uses idle CPU, so the GPU handoff does not wait for it:
        # the stop is queued (its SIGTERM is immediate) and the unit cleans up its
        # half-built stage within its own stop timeout.
        if self.compile_unit and self.state(COMPILE) in {"active", "activating", "reloading"}:
            self.ctl("stop", "--no-block", COMPILE)
        units = [unit for unit in ([WORKER] if self.worker else []) + [OLLAMA]
                 if self.state(unit) != "inactive"]
        if units:
            self.ctl("stop", *units)
        if self.state(OLLAMA) != "inactive":
            raise RuntimeError("Ollama did not stop cleanly")
        if self.worker and self.state(WORKER) != "inactive":
            raise RuntimeError("discovery worker did not stop cleanly")
        publish(self.root, "gaming")

    def idle(self) -> None:
        if self.hold.exists() or self.resume.exists():
            publish(self.root, "restoring")
            self.hold.unlink(missing_ok=True)
            if self.resume.exists():
                self.ctl("start", OLLAMA)
                if self.state(OLLAMA) != "active":
                    raise RuntimeError("Ollama restoration failed")
                self.resume.unlink()
        publish(self.root, "idle")


def daemon(root: Path, owner: str, worker: bool, compile_unit: bool = False,
           preempt_slices: tuple[str, ...] = ()) -> None:
    uid = pwd.getpwnam(owner).pw_uid
    controller = Controller(root, worker, compile_unit=compile_unit, preempt_slices=preempt_slices)
    with (root / "lease").open("rb") as lock:
        while True:
            exclusive = False
            try:
                exclusive = acquire_exclusive(lock)
                if not exclusive or detected_game(uid):
                    controller.gaming()
                else:
                    # Hold exclusive lock across restoration and publication.
                    controller.idle()
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                publish(root, "error")
                print(f"resource arbitration: {exc}", file=sys.stderr, flush=True)
            finally:
                if exclusive:
                    fcntl.flock(lock, fcntl.LOCK_UN)
            time.sleep(1)


def launch(root: Path, command: list[str]) -> int:
    if not command:
        raise ValueError("helix-game requires a command")
    with (root / "lease").open("rb") as lock:
        # The shared lock covers the entire foreground command. It also
        # survives wrapper death if the child retains the inherited descriptor.
        fcntl.flock(lock, fcntl.LOCK_SH)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if (status(root) == "gaming" and (root / "gaming").exists()
                    and active("helix-resource-arbiter.service") == "active"
                    and active(OLLAMA) == "inactive"):
                return subprocess.call(command, pass_fds=(lock.fileno(),))
            time.sleep(0.2)
        print("helix-game: GPU handoff not confirmed; game not launched", file=sys.stderr)
        return 75


def admit(root: Path, state=active) -> bool:
    # A missing or transitional authority never grants background access.
    try:
        # Everything that can be slow happens before the lease is touched, so a
        # probe holds it only for the instant needed to look for a shared holder.
        if (status(root) != "idle" or (root / "gaming").exists()
                or state("helix-resource-arbiter.service") != "active"):
            return False
        with (root / "lease").open("rb") as lock:
            if not acquire_exclusive(lock):
                return False
            fcntl.flock(lock, fcntl.LOCK_UN)
            return True
    except (OSError, subprocess.SubprocessError):
        return False


def slice_name(value: str) -> str:
    if not SLICE_NAME.fullmatch(value):
        raise argparse.ArgumentTypeError(f"not a slice unit name: {value!r}")
    return value


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="mode", required=True)
    serve = sub.add_parser("daemon")
    serve.add_argument("--owner", required=True)
    serve.add_argument("--worker", action="store_true")
    serve.add_argument("--compile", action="store_true", help="stop hamcomp-compile.service when gaming")
    serve.add_argument("--preempt-slice", action="append", default=[], type=slice_name, metavar="NAME",
                       help="stop this slice (without waiting) when gaming; repeatable")
    sub.add_parser("status")
    sub.add_parser("admit")
    game = sub.add_parser("game")
    game.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.mode == "daemon":
        daemon(ROOT, args.owner, args.worker, args.compile, tuple(args.preempt_slice))
    elif args.mode == "status":
        print(status(ROOT))
    elif args.mode == "admit":
        return int(not admit(ROOT))
    else:
        return launch(ROOT, args.command)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"helix-resources: {exc}", file=sys.stderr)
        sys.exit(1)
