"""Unattended compile of reviewed definitions: build, verify, stage and smoke. Never publish.

``hamcomp compile-pending`` does, without the owner, what ``hamcomp install`` does
attended, for every installable definition that is not yet built, and stops there.
The result is a staged candidate "ready to test"; playing, ``accept`` (the owner's
controller evidence) and publication stay with the owner. Nothing here imports or
calls ``accept``, ``publish`` or the verifier's attestation.

It yields to the owner's games (charter hamComp/C11):

- the Helix gaming arbiter must be ``idle``, with its unit active, before the run,
  before each game and throughout each build (polled every few seconds); anything
  else, including an unreadable status or a stopped arbiter, stops the run. The
  arbiter also stops the hamcomp-compile unit itself when a game starts; that
  SIGTERM reaches the build at once;
- a running build is terminated as a process group (SIGTERM, then SIGKILL after a
  grace period) and whatever it had written (scratch builds, a half-built stage
  and any ROM copy inside it) is removed, so no half-built stage is ever left;
  each run also starts by sweeping what a hard-killed run left behind;
- an attempt is counted (with back-off) before the build starts, and refunded only
  when the arbiter itself reports the owner's game (gaming, draining, restoring):
  an out-of-memory stop, a manual stop, an unexplained death or a hard kill keeps
  the count, so a title that cannot build within the cap is not retried forever.

Nix-route builds run inside nix-daemon's cgroup, outside the unit's hard memory
cap, and the owner's condition for this timer is a hard cap. They are built only
while nix-daemon itself reports a hard MemoryMax (observed every run); otherwise
they are held ("awaiting memory cap") and only source-route builds (run by hamComp
itself, inside the cap) are compiled.

It is idempotent (built, staged or published definitions are skipped), resumable
(state/production/compile.json records each attempt), bounded (``--max-games`` per
run, ``--max-seconds`` of wall clock, at most MAX_ATTEMPTS failed attempts per
recipe digest, RETRY_AFTER between them, so one blocked title never starves the
others) and refuses to create or widen the verifier's trust policy, in this
process and in the build child (``install(attended=False)`` only loads it): that
stays an attended owner act. Memory and CPU priority are the scheduler's job (the
nixos-helix unit); this module only decides what to build and when to stop.

Exit status: 0 built or nothing pending, 1 an attempt failed, 2 deferred (arbiter
not idle, preempted, another run active, storage or trust not ready).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from typing import Callable

from . import evidence, game, publish, romscan, trust, worklock
from .paths import Paths
from .storage import StorageError, checked_state, storage_check

ARBITER = Path("/run/helix-resources")
ARBITER_UNIT = "helix-resource-arbiter.service"
# Arbiter states that mean the owner is (starting, playing or just finished) a game.
# Only these refund a stopped attempt.
OWNER_GAMING = frozenset({"gaming", "draining", "restoring"})
AWAITING_CAP = "awaiting_memory_cap"
AWAITING_CAP_REASON = ("awaiting memory cap: a Nix-route build runs in nix-daemon's cgroup, outside "
                       "this unit's hard memory cap, and nix-daemon reports no hard MemoryMax")
# A Nix-route build runs in nix-daemon's cgroup, outside this unit's cap, so it is
# built only while nix-daemon itself has a hard memory cap. Helix set one (MemoryMax
# 12G, services/maintenance.nix, owner decision 11 of 2026-12-22); it is OBSERVED at
# the start of every run, so removing it, or failing to read it, holds Nix-route
# definitions again by itself. None decides from that observation; True or False
# overrides it (tests, or an explicit hold).
HOLD_NIX_ROUTE: bool | None = None
NIX_DAEMON_UNIT = "nix-daemon.service"


def nix_daemon_capped(run=subprocess.run) -> bool:
    """True only when systemd reports a finite MemoryMax on nix-daemon ("infinity", empty or unreadable: False)."""
    try:
        out = run(["systemctl", "show", NIX_DAEMON_UNIT, "-p", "MemoryMax", "--value"],
                  capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    value = (out.stdout or "").strip()
    return out.returncode == 0 and value.isdigit() and int(value) > 0


def nix_route_held() -> bool:
    return HOLD_NIX_ROUTE if HOLD_NIX_ROUTE is not None else not nix_daemon_capped()
STARTED = "started"
STARTED_REASON = "started; no outcome recorded (hard kill, out of memory or power loss)"
MAX_ATTEMPTS = 2
RETRY_AFTER = timedelta(hours=6)
POLL_SECONDS = 5.0
GRACE_SECONDS = 30.0
MAX_SECONDS = 3 * 3600
LOCK_NAME = worklock.LOCK_NAME
SCHEMA = 1
BUILT, FAILED, PREEMPTED, TIMEOUT, STOPPED = "built", "failed", "preempted", "timeout", "stopped"
OK, ATTEMPT_FAILED, DEFERRED = 0, 1, 2
RESULT = "result: "


def log(message: str) -> None:
    print(f"compile-pending: {message}", flush=True)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_iso(text) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


# --- the gaming arbiter -------------------------------------------------------

def arbiter_unit_active() -> bool:
    """Whether systemd reports the arbiter unit active (no root needed)."""
    try:
        out = subprocess.run(["systemctl", "show", "--property=ActiveState", "--value", ARBITER_UNIT],
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0 and out.stdout.strip() == "active"


def arbiter_state(root: Path = ARBITER, unit_active: Callable[[], bool] | None = None) -> str:
    """The arbiter's published status; "gaming" while its inhibitor exists.

    Fails closed: an unreadable or empty status is "unavailable", and because the
    status file is written only on change, a stopped or failed arbiter unit (whose
    last word may be a stale "idle") is "arbiter-inactive". Never idle.
    """
    try:
        status = (root / "status").read_text().strip()
    except OSError:
        return "unavailable"
    if os.path.lexists(root / "gaming"):
        return "gaming"
    if not status:
        return "unavailable"
    if not (unit_active or arbiter_unit_active)():
        return "arbiter-inactive"
    return status.split()[0]


# --- what is pending ----------------------------------------------------------

def _rom_owned(state: Path, manifest, roms: Path | None = None) -> bool:
    """Whether the persisted inventory lists a file with one of the definition's SHA-1s, or, for a named-file definition
    (owner decision 7), whether that exact file is present at its declared size (its SHA-1 is checked at install)."""
    if any(r.named for r in manifest.roms):
        return roms is not None and game.named_present(roms, manifest)
    index = romscan.sha1_index(romscan.load_inventory(state / "inventory" / "inventory.json"))
    return any(index.get(sha1) for r in manifest.roms for sha1 in r.sha1)


def staged_complete(paths: Paths, game_id: str, digest: str) -> Path | None:
    """A stage of this recipe digest with a record, machine checks and a passing smoke."""
    base = game.candidates_dir(paths, game_id)
    try:
        stages = sorted(p for p in base.iterdir() if p.is_dir() and not p.is_symlink())
    except OSError:
        return None
    for stage in stages:
        if _complete(stage) and (game._read_json(stage / "record.json") or {}).get("recipe_digest") == digest:
            return stage
    return None


def _complete(stage: Path) -> bool:
    record = game._read_json(stage / "record.json")
    smoke_result = game._read_json(stage / "smoke.json")
    return (isinstance(record, dict) and (stage / "machine.json").is_file()
            and (stage / "tree").is_dir() and isinstance(smoke_result, dict)
            and smoke_result.get("status") == evidence.PASS)


def published_digest(state: Path, game_id: str) -> str | None:
    """The recipe digest of the published version, or None."""
    try:
        pointer = publish.read_pointer(state / "library" / game_id)
    except (publish.PublishError, ValueError, OSError):
        return None
    if not pointer:
        return None
    record = game._read_json(state / "library" / game_id / "versions" / pointer["version"] / "evidence.json")
    return record.get("recipe_digest") if isinstance(record, dict) else None


@dataclass(frozen=True)
class Survey:
    todo: list[tuple[str, str]]          # (game, recipe digest), in build order
    skipped: dict[str, str]              # game -> why it is not built this run
    awaiting_cap: dict[str, str]         # game -> recipe digest, held for a hard memory cap


def survey(paths: Paths, state: Path, record: dict, now: datetime) -> Survey:
    """Every installable definition, sorted into "build now" and "skip, because"."""
    entries = record.get("games", {})
    todo, skipped, held = [], {}, {}
    hold_nix = nix_route_held()                 # observed once per survey
    for game_id, digest in sorted(game.policy_digests(paths).items()):
        try:
            manifest = game.definition(paths, game_id)
        except game.GameError as exc:
            skipped[game_id] = f"definition unusable: {exc}"
            continue
        if not _rom_owned(state, manifest, paths.roms):
            first = manifest.roms[0]
            skipped[game_id] = f"needs {first.name} ({first.region}, sha1 {first.sha1[0]}) in the inventory"
            continue
        if published_digest(state, game_id) == digest:
            skipped[game_id] = "published for this recipe"
            continue
        if staged_complete(paths, game_id, digest) is not None:
            skipped[game_id] = "staged for this recipe; awaiting the owner's play and accept"
            continue
        if hold_nix and game_id not in game.RECIPES:   # built by nix-daemon, which reports no hard cap
            skipped[game_id] = AWAITING_CAP_REASON
            held[game_id] = digest
            continue
        entry = entries.get(game_id)
        attempts = 0
        if isinstance(entry, dict) and entry.get("recipe_digest") == digest:
            attempts = int(entry.get("attempts", 0))
            if attempts >= MAX_ATTEMPTS:
                skipped[game_id] = (f"{attempts} failed attempts for this recipe (last: "
                                    f"{entry.get('reason', 'unknown')}); needs the owner or a new recipe")
                continue
            eligible = _parse_iso(entry.get("next_eligible_at"))
            if eligible is not None and eligible > now:
                skipped[game_id] = f"retry after {_iso(eligible)} (last: {entry.get('reason', 'unknown')})"
                continue
        # Fewest failures first; within that a preempted build resumes first, then the
        # longest-waiting failure: a blocked title never holds up the others.
        current = isinstance(entry, dict) and entry.get("recipe_digest") == digest
        resumed = 0 if current and entry.get("outcome") == PREEMPTED else 1
        last = entry.get("failed_at", "") if current and attempts else ""
        todo.append((attempts, resumed, last, game_id, digest))
    todo.sort()
    return Survey([(g, d) for *_, g, d in todo], skipped, held)


def trust_problem(paths: Paths, directory: Path) -> str | None:
    """Why the existing trust policy would refuse these builds; None when it covers them.

    compile-pending never creates or replaces the policy or key (``trust.init`` would):
    approving recipe digests is the owner's attended act.
    """
    try:
        policy = json.loads((directory / "policy.json").read_text())
    except FileNotFoundError:
        return f"no verifier trust policy in {directory}; the owner creates it with an attended install"
    except (OSError, ValueError):
        return f"verifier trust policy in {directory} is unreadable"
    if not (directory / "verifier.key").is_file():
        return f"verifier key missing from {directory}"
    wanted = trust.wanted_policy(game.policy_digests(paths))
    if policy == wanted:
        return None
    have = policy.get("recipes") if isinstance(policy, dict) else None
    have = have if isinstance(have, dict) else {}
    names = sorted(g for g in set(wanted["recipes"]) | set(have) if have.get(g) != wanted["recipes"].get(g))
    return (f"trust policy does not cover: {', '.join(names) or 'policy fields'}; "
            "the owner must review and replace it")


# --- attempt record (state/production/compile.json) ----------------------------

def load_record(state: Path) -> dict:
    data = game._read_json(state / "production" / "compile.json")
    if isinstance(data, dict) and data.get("schema") == SCHEMA and isinstance(data.get("games"), dict):
        return data
    return {"schema": SCHEMA, "games": {}}


def write_record(state: Path, record: dict) -> None:
    """Atomic replace, as production/status.json is written."""
    directory = state / "production"
    directory.mkdir(exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".compile-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(json.dumps(record, indent=1, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, directory / "compile.json")
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _entry(record: dict, game_id: str, digest: str) -> dict:
    entry = record.setdefault("games", {}).get(game_id)
    if not isinstance(entry, dict) or entry.get("recipe_digest") != digest:
        entry = {"recipe_digest": digest, "attempts": 0}
    return dict(entry)


def note_started(record: dict, game_id: str, digest: str, now: datetime) -> dict:
    """Count the attempt and its back-off BEFORE the build starts.

    If this process is then hard-killed (oomd, SIGKILL, power loss) the record
    already holds a counted attempt, so a title that cannot build is never
    retried forever. The previous back-off is kept for a refund.
    """
    entry = _entry(record, game_id, digest)
    entry["before"] = {k: entry[k] for k in ("failed_at", "next_eligible_at", "outcome", "reason")
                       if k in entry}
    entry.update(attempts=int(entry.get("attempts", 0)) + 1, outcome=STARTED, reason=STARTED_REASON,
                 at=_iso(now), failed_at=_iso(now), next_eligible_at=_iso(now + RETRY_AFTER))
    record["games"][game_id] = entry
    record["updated_at"] = _iso(now)
    return record


def note_outcome(record: dict, game_id: str, digest: str, outcome: "Outcome", now: datetime) -> dict:
    """Settle the attempt ``note_started`` counted."""
    entry = _entry(record, game_id, digest)
    before = entry.pop("before", None)
    started = entry.get("outcome") == STARTED
    entry.update(outcome=outcome.status, reason=outcome.detail, at=_iso(now))
    if outcome.status == PREEMPTED:
        # The arbiter reported the owner's game: refund the attempt and its back-off.
        if started:
            entry["attempts"] = max(0, int(entry.get("attempts", 1)) - 1)
            for key in ("failed_at", "next_eligible_at"):
                entry.pop(key, None)
                if isinstance(before, dict) and key in before:
                    entry[key] = before[key]
    elif outcome.status == BUILT:
        # A success is not a failed attempt: a later rebuild of this digest still gets
        # its full MAX_ATTEMPTS.
        if started:
            entry["attempts"] = max(0, int(entry.get("attempts", 1)) - 1)
        entry["artifact_sha256"] = outcome.artifact
        entry.pop("next_eligible_at", None)
    elif not started:                            # FAILED, TIMEOUT, STOPPED settled without a start
        entry["attempts"] = int(entry.get("attempts", 0)) + 1
        entry["failed_at"] = _iso(now)
        entry["next_eligible_at"] = _iso(now + RETRY_AFTER)
    record["games"][game_id] = entry
    record["updated_at"] = _iso(now)
    return record


def note_awaiting_cap(record: dict, held: dict[str, str], now: datetime) -> dict:
    for game_id, digest in held.items():
        entry = _entry(record, game_id, digest)
        entry.update(outcome=AWAITING_CAP, reason=AWAITING_CAP_REASON, at=_iso(now))
        record["games"][game_id] = entry
    record["updated_at"] = _iso(now)
    return record


# --- one attempt: a supervised child process ----------------------------------

@dataclass(frozen=True)
class Outcome:
    status: str
    detail: str
    artifact: str | None = None


def _pump(stream, tail: deque, prefix: str) -> None:
    for line in stream:
        line = line.rstrip("\n")
        tail.append(line)
        print(f"{prefix}{line}", flush=True)


def _signal_group(pid: int, signum: int) -> None:
    try:
        os.killpg(pid, signum)
    except (ProcessLookupError, PermissionError):
        pass


ACTIVE: set[int] = set()          # process groups of running builds, for the stop handler


def terminate(proc: subprocess.Popen, grace: float) -> int:
    """SIGTERM the child's whole process group; SIGKILL whatever outlives the grace period."""
    _signal_group(proc.pid, signal.SIGTERM)
    try:
        code = proc.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        _signal_group(proc.pid, signal.SIGKILL)
        code = proc.wait()
    _signal_group(proc.pid, signal.SIGKILL)       # stragglers that ignored SIGTERM
    return code


def supervise(argv: list[str], *, env: dict[str, str] | None, should_stop: Callable[[], str | None],
              deadline: float, poll: float = POLL_SECONDS, grace: float = GRACE_SECONDS,
              prefix: str = "", clock: Callable[[], float] = time.monotonic) -> tuple[str, int, list[str], str]:
    """Run ``argv`` in its own session, polling ``should_stop`` and the deadline.

    Returns (status, exit code, output tail, why stopped). Status is "exited",
    "preempted" (``should_stop`` returned a reason) or "timeout".
    """
    tail: deque = deque(maxlen=40)
    proc = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, start_new_session=True, text=True,
                            errors="replace")
    ACTIVE.add(proc.pid)
    pump = threading.Thread(target=_pump, args=(proc.stdout, tail, prefix), daemon=True)
    pump.start()
    status, why = "exited", ""
    try:
        while True:
            # Checked before each wait as well, so a stop that landed while the child
            # was being started is acted on at once, not after a full poll.
            if proc.poll() is not None:
                code = proc.returncode
                break
            reason = should_stop()
            if reason:
                status, why = "preempted", reason
            elif clock() >= deadline:
                status, why = "timeout", "the run's time budget ran out"
            if status != "exited":
                code = terminate(proc, grace)
                break
            try:
                code = proc.wait(timeout=max(0.01, min(poll, deadline - clock())))
                break
            except subprocess.TimeoutExpired:
                pass
    except BaseException:
        terminate(proc, grace)
        raise
    finally:
        ACTIVE.discard(proc.pid)
        pump.join(timeout=5)
        if proc.stdout:
            proc.stdout.close()
    return status, code, list(tail), why


def _child_argv(game_id: str) -> tuple[list[str], dict[str, str]]:
    package_root = str(Path(__file__).resolve().parent.parent)
    env = dict(os.environ)
    env["PYTHONPATH"] = package_root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return [sys.executable, "-m", "hamcomp.compile_pending", "--install-child", game_id], env


def _last_error(tail: list[str]) -> str:
    for line in reversed(tail):
        if line.startswith("error:"):
            return line[len("error:"):].strip()[:500]
    return (tail[-1][:500] if tail else "no output")


def child_install(paths: Paths, game_id: str, *, should_stop, deadline: float,
                  poll: float = POLL_SECONDS, grace: float = GRACE_SECONDS) -> Outcome:
    """``game.install`` in a child process (the same code ``hamcomp install`` runs)."""
    argv, env = _child_argv(game_id)
    status, code, tail, why = supervise(argv, env=env, should_stop=should_stop, deadline=deadline,
                                        poll=poll, grace=grace, prefix=f"  [{game_id}] ")
    if status == "preempted":
        return Outcome(PREEMPTED, why)
    if status == "timeout":
        return Outcome(TIMEOUT, why)
    if code != 0 and (why := should_stop()):
        # The child ended first (the stop signal reached it directly); ``settle`` decides
        # whether that was the owner's game or a counted stop.
        return Outcome(PREEMPTED, why)
    if code != 0:
        return Outcome(FAILED, _last_error(tail))
    for line in reversed(tail):
        if line.startswith(RESULT):
            try:
                summary = json.loads(line[len(RESULT):])
                return Outcome(BUILT, f"smoke: {summary.get('smoke', '')}"[:500],
                               summary.get("artifact_sha256"))
            except (ValueError, AttributeError):
                break
    return Outcome(BUILT, "install exited 0")


def _install_child(game_id: str) -> int:
    """Entry of the child: SIGTERM unwinds ``install`` so its own cleanup runs first."""
    def stop(_signum, _frame):
        raise SystemExit(143)
    signal.signal(signal.SIGTERM, stop)
    from .paths import default_paths
    try:
        # attended=False: the trust policy is only loaded, never created (fails closed).
        result = game.install(default_paths(), game_id, attended=False)
    except (game.GameError, StorageError, OSError, subprocess.SubprocessError) as exc:
        print(f"error: {exc}", flush=True)
        return 1
    print(RESULT + json.dumps(result, sort_keys=True), flush=True)
    return 0


# --- leaving no half-built stage ----------------------------------------------

def _entries(directory: Path, wanted) -> dict[str, tuple[int, int]]:
    try:
        found = {}
        for entry in directory.iterdir():
            if wanted(entry.name):
                info = entry.lstat()
                found[entry.name] = (info.st_ino, info.st_mtime_ns)
        return found
    except OSError:
        return {}


def _scratch(name: str) -> bool:
    return name.startswith("build-") or name.startswith("verify-")


def snapshot(paths: Paths, game_id: str) -> dict:
    return {"workspace": _entries(paths.workspace, _scratch),
            "stages": _entries(game.candidates_dir(paths, game_id), lambda _n: True)}


def discard_partial(paths: Paths, game_id: str, before: dict) -> list[str]:
    """Remove what this attempt created or changed and did not finish.

    Scratch builds (build-*, verify-*) are always removed; a stage directory is
    removed unless it is complete (record, machine checks, tree and a passing
    smoke). A stage holds the smoke's ROM copy, so this also removes any ROM copy
    an interrupted smoke left behind. Entries that predate the attempt and are
    unchanged are not touched.
    """
    removed = []
    for kind, directory, keep in (("workspace", paths.workspace, lambda _p: False),
                                  ("stages", game.candidates_dir(paths, game_id), _complete)):
        now = _entries(directory, _scratch if kind == "workspace" else (lambda _n: True))
        for name, ident in now.items():
            if before[kind].get(name) == ident:
                continue
            path = directory / name
            if path.is_symlink() or not path.is_dir() or keep(path):
                continue
            _make_removable(path)
            shutil.rmtree(path, ignore_errors=True)
            removed.append(str(path))
    return removed


def _make_removable(path: Path) -> None:
    """Build trees can be read-only; restore owner write permission on directories."""
    for directory, dirs, _files in os.walk(path):
        for name in [directory, *[os.path.join(directory, d) for d in dirs]]:
            try:
                if not os.path.islink(name):
                    os.chmod(name, 0o700)
            except OSError:
                pass


# --- the run ------------------------------------------------------------------

run_lock = worklock.held


def sweep_unfinished(paths: Paths) -> list[str]:
    """Remove what any earlier, hard-killed run (or install) left: all build-*/verify-*
    scratch and every stage without a passing smoke, with any ROM copy inside it.

    Called only while holding the work lock, which attended ``hamcomp install`` also
    takes, so nothing removed here belongs to a live build.
    """
    removed = []
    for name in sorted(_entries(paths.workspace, _scratch)):
        path = paths.workspace / name
        if path.is_dir() and not path.is_symlink():
            _make_removable(path)
            shutil.rmtree(path, ignore_errors=True)
            removed.append(str(path))
    base = paths.workspace / "candidates"
    try:
        stages = sorted(s for g in base.iterdir() if g.is_dir() and not g.is_symlink()
                        for s in g.iterdir())
    except OSError:
        stages = []
    for stage in stages:
        if stage.is_dir() and not stage.is_symlink() and not _complete(stage):
            _make_removable(stage)
            shutil.rmtree(stage, ignore_errors=True)
            removed.append(str(stage))
    return removed


def published_state(root: Path = ARBITER) -> str:
    """The arbiter's state from its files alone (no subprocess): safe inside a signal handler."""
    if os.path.lexists(root / "gaming"):
        return "gaming"
    try:
        status = (root / "status").read_text().strip()
    except OSError:
        return "unavailable"
    return status.split()[0] if status else "unavailable"


class _Stop:
    """SIGTERM/SIGINT to this process (the arbiter's or systemd's stop, Ctrl-C).

    Forwarded to the running build's process group at once (the arbiter's stop on
    a game start must not wait for the next poll) and recorded as the reason,
    together with the arbiter's state at that moment (``seen``).
    """

    def __init__(self, peek: Callable[[], str] = published_state):
        self.reason = None
        self.seen = None
        self.peek = peek
        self.previous = {}

    def __enter__(self):
        for signum in (signal.SIGTERM, signal.SIGINT):
            try:
                self.previous[signum] = signal.signal(signum, self._handle)
            except ValueError:                  # not the main thread (tests)
                pass
        return self

    def _handle(self, signum, _frame):
        self.reason = f"stop requested ({signal.Signals(signum).name})"
        for pid in list(ACTIVE):
            _signal_group(pid, signal.SIGTERM)
        try:
            self.note(self.peek())
        except Exception:                       # never let the record keep the build running
            self.note("unavailable")

    def note(self, state: str) -> None:
        """Keep the first arbiter state that accompanied a stop."""
        if self.seen is None:
            self.seen = state

    def __exit__(self, *_exc):
        for signum, handler in self.previous.items():
            signal.signal(signum, handler)


def settle(outcome: Outcome, arbiter: Callable[[], str], seen: str | None = None) -> Outcome:
    """A stopped build is the owner's pre-emption only when the arbiter said a game was on.

    ``seen`` is the arbiter state recorded when the stop was first observed (a short
    game may be over, and the arbiter idle again, by the time this runs); either
    that or the current state counts. Anything else that stopped it (systemd-oomd
    or DefaultOOMPolicy=stop, a manual stop, the arbiter unit disappearing,
    shutdown) is a counted attempt.
    """
    if outcome.status != PREEMPTED:
        return outcome
    current = arbiter()
    for state in (seen, current):
        if state in OWNER_GAMING:
            return Outcome(PREEMPTED, f"{outcome.detail} (arbiter: {state})")
    return Outcome(STOPPED, f"{outcome.detail}; the arbiter was {current}, so this counts as an attempt")


def run(paths: Paths, *, max_games: int = 1, max_seconds: float = MAX_SECONDS,
        dry_run: bool = False, arbiter: Callable[[], str] | None = None,
        install=None, trust_directory: Path | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        clock: Callable[[], float] = time.monotonic) -> int:
    peek = arbiter                              # an injected arbiter is also what the handler reads
    arbiter = arbiter or arbiter_state
    install = install or child_install
    started = clock()
    state = arbiter()
    if state != "idle" and not dry_run:
        log(f"deferred: the gaming arbiter is {state}; nothing started")
        return DEFERRED
    with run_lock(paths.workspace) as held:
        if not held and not dry_run:
            log("deferred: another compile-pending run or attended install is active" if held is False
                else f"deferred: the workspace {paths.workspace} is unavailable; nothing started")
            return DEFERRED
        if paths.production and not dry_run:
            try:
                storage_check(paths)
            except (StorageError, OSError) as exc:
                log(f"deferred: storage is not ready ({exc}); nothing started")
                return DEFERRED
        if not dry_run:
            for path in sweep_unfinished(paths):
                log(f"removed unfinished {path} (left by an interrupted run)")
        problem = trust_problem(paths, trust_directory or trust.trust_dir())
        with checked_state(paths) as checked:
            record = load_record(checked.state)
            found = survey(paths, checked.state, record, now())
            if found.awaiting_cap and not dry_run:
                record = note_awaiting_cap(record, found.awaiting_cap, now())
                write_record(checked.state, record)
        for game_id, why in sorted(found.skipped.items()):
            log(f"skip {game_id}: {why}")
        if not found.todo:
            log("nothing pending")
            return OK
        log("pending, in order: " + ", ".join(g for g, _ in found.todo))
        if problem:
            log(f"deferred: {problem}")
            return DEFERRED
        if dry_run:
            log(f"dry run: would build {', '.join(g for g, _ in found.todo[:max_games])}; nothing changed")
            return OK

        deadline = started + max_seconds
        failed = False
        # Tests inject the arbiter; production peeks at the arbiter's files in the handler.
        with _Stop(peek if peek is not None else published_state) as stop:
            def should_stop() -> str | None:
                if stop.reason:
                    return stop.reason
                current = arbiter()
                if current == "idle":
                    return None
                stop.note(current)              # the state that stopped it, kept for settle
                return f"the gaming arbiter is {current}"

            for index, (game_id, digest) in enumerate(found.todo[:max_games]):
                if index and clock() - started > max_seconds / 2:
                    log("half the time budget is spent; the rest waits for the next run")
                    break
                why = should_stop()
                if why:
                    log(f"deferred before {game_id}: {why}")
                    return DEFERRED
                # Counted (with back-off) before anything runs: a hard kill keeps the count.
                with checked_state(paths) as checked:
                    record = note_started(load_record(checked.state), game_id, digest, now())
                    write_record(checked.state, record)
                attempt = record["games"][game_id]["attempts"]
                log(f"{game_id}: build, verify, stage and smoke recipe {digest[:12]} "
                    f"(attempt {attempt} of {MAX_ATTEMPTS}); never published")
                before = snapshot(paths, game_id)
                outcome = None
                try:
                    outcome = install(paths, game_id, should_stop=should_stop, deadline=deadline)
                    if outcome.status == BUILT and staged_complete(paths, game_id, digest) is None:
                        outcome = Outcome(FAILED, "install reported success but left no complete "
                                                  "stage for this recipe")
                finally:
                    # However the attempt ended (even by an exception here), nothing half-built stays.
                    removed = [] if outcome and outcome.status == BUILT else \
                        discard_partial(paths, game_id, before)
                outcome = settle(outcome, arbiter, stop.seen)
                stop.seen = None
                for path in removed:
                    log(f"{game_id}: removed unfinished {path}")
                with checked_state(paths) as checked:
                    record = note_outcome(load_record(checked.state), game_id, digest, outcome, now())
                    write_record(checked.state, record)
                from . import metrics
                if outcome.status == BUILT:
                    metrics.record(paths.state, game_id, "build-staged", "machine")
                elif outcome.status != PREEMPTED:
                    metrics.record(paths.state, game_id, "build-failed", "machine", note=f"{outcome.status}: {outcome.detail}")
                if outcome.status == BUILT:
                    log(f"{game_id}: staged {outcome.artifact or ''}; ready for the owner to play and "
                        f"accept ({outcome.detail})")
                elif outcome.status == PREEMPTED:
                    log(f"{game_id}: stopped because {outcome.detail}; attempt refunded, "
                        "it resumes first next run")
                    return DEFERRED
                else:
                    failed = True
                    log(f"{game_id}: {outcome.status}: {outcome.detail}")
                    if outcome.status == STOPPED:
                        break
        return ATTEMPT_FAILED if failed else OK


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--install-child":
        sys.exit(_install_child(sys.argv[2]))
    print("usage: hamcomp compile-pending (this module is not a command)", file=sys.stderr)
    sys.exit(2)
