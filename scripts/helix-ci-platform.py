#!/usr/bin/env python3
"""Helix CI host platform: admission, suspend-safe starts, recovery and scratch storage.

The Helix CI launcher (the `helix-ci-job@.service` template) and the dispatcher
own what a job does. This helper owns only when a job may run and what is left
after one stops:

- `admit` is the ExecStart of `helix-ci-admit@<instance>`, an unconfined root
  oneshot (`helix-ci-admit@<job prefix>:<instance>`, one per job unit) that
  every job unit Requires and is ordered after: arbiter idle, no
  hamComp compile, one worker, the scratch image mounted, and memory, pressure
  and disk headroom. Any doubt refuses (exit 1: the admit unit fails, so the
  job's start fails on its dependency). While admitted the unit stays active
  (RemainAfterExit) and holds the instance's worker slot; StopWhenUnneeded
  releases it when the job stops. It is not an ExecCondition of the job: on
  systemd 262 even a `+` ExecCondition is spawned inside the job's mount
  namespace and confinement chroot, where this helper does not exist, and a
  spawn failure there silently skips the start.
- `compile-gate` is the matching ExecCondition of hamcomp-compile: it refuses
  while any CI job runs or holds an admission slot, so the two are mutually exclusive in both directions.
- `start` is the only supported way to start a job: `--job-mode=fail`, so a
  start that lands during a suspend fails instead of cancelling the suspend.
- `recover` runs at boot and after every resume: it cancels interrupted jobs
  (records them, removes their scratch) and rotates results. It never reads a
  file a job wrote; it only lists names, reads metadata and unlinks.
- `create-image` creates the fixed-size scratch image once, only if the host
  volume keeps hamComp's headroom reserve afterwards.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import time

GIB = 1024 ** 3
MIB = 1024 ** 2
ARBITER_ROOT = Path("/run/helix-resources")
COMPILE = "hamcomp-compile.service"
RECOVER = "helix-cistore-recover.service"
RESUME = "helix-cistore-resume.service"
# Every job template: `helix-ci-job@` and any per-recipe `helix-ci-job-<recipe>@`.
JOB_PATTERN = "helix-ci-job*@*.service"
# The admission unit of each job instance (services/helix-ci-platform.nix).
ADMIT_PATTERN = "helix-ci-admit@*.service"
CI_PATTERN = "helix-ci-*.service"
JOB_UNIT = re.compile(r"helix-ci-job(?:-[a-z0-9-]+)?@[^\s/]+\.service")
# A systemd instance name the launcher may use; also the scratch directory name.
INSTANCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
RUNNING = {"active", "activating", "deactivating", "reloading"}
SCRATCH = "scratch"
RESULTS = "results"
RECOVERY = "recovery"


class Refused(Exception):
    """Admission refused; the message names the reason.

    `transient`: the reason is a pressure average (PSI avg10) that decays on
    its own within seconds, such as the spike a finished job's VM leaves.
    Admission may wait for it to settle (--settle-sec); nothing else waits.
    """

    def __init__(self, message: str, transient: bool = False):
        super().__init__(message)
        self.transient = transient


def run(*argv: str, timeout: float = 30) -> subprocess.CompletedProcess:
    return subprocess.run(list(argv), text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=timeout, check=False)


def systemctl(*args: str) -> str:
    result = run("systemctl", *args)
    if result.returncode != 0:
        raise OSError(f"systemctl {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def unit_state(unit: str) -> str:
    return systemctl("show", "--property=ActiveState", "--value", unit).strip()


def running_units(pattern: str = JOB_PATTERN) -> list[str]:
    """Units matching pattern that are running, starting or stopping.

    A unit that only has a queued start job is still inactive: it has not run
    and owns nothing yet.
    """
    out = systemctl("list-units", "--all", "--plain", "--no-legend", "--full",
                    "--state=" + ",".join(sorted(RUNNING)), pattern)
    return [line.split()[0] for line in out.splitlines() if line.split()]


def running_jobs() -> list[str]:
    """Job instances (every job template) that are running, starting or stopping."""
    return running_units(JOB_PATTERN)


JOB_PREFIX = re.compile(r"helix-ci-job(?:-[a-z0-9-]+)?")


def admitted_job(job: str) -> str:
    """The job unit an admission instance names: `<prefix>:<instance>` (the
    admit unit is `helix-ci-admit@%p:%i`, one per job unit, so two job
    templates on one instance never share an admission)."""
    prefix, sep, instance = job.partition(":")
    if not (sep and JOB_PREFIX.fullmatch(prefix) and INSTANCE.fullmatch(instance) and ":" not in instance):
        raise ValueError(f"not a job admission name: {job!r}")
    return f"{prefix}@{instance}.service"


def slot_of(unit: str) -> str:
    """The job unit a slot-holding unit stands for: a job unit itself, or the
    job an admission unit admits. Anything unparsable is its own slot."""
    if unit.startswith("helix-ci-admit@"):
        try:
            return admitted_job(unit.partition("@")[2].removesuffix(".service"))
        except ValueError:
            return unit
    return unit


def held_slots() -> list[str]:
    """Units holding a worker slot: running job units and admission units that
    are admitting or admitted (an active admission is a slot reserved for a job
    whose start is queued behind it)."""
    return running_units(JOB_PATTERN) + running_units(ADMIT_PATTERN)


def queued_jobs() -> list[str]:
    """Job instances with a queued systemd job: a launcher prepared their scratch."""
    out = systemctl("list-jobs", "--plain", "--no-legend", "--full")
    names = []
    for line in out.splitlines():
        fields = line.split()
        if len(fields) >= 2 and JOB_UNIT.fullmatch(fields[1]):
            names.append(fields[1])
    return names


# ---------------------------------------------------------------- host facts

def meminfo_kib(text: str, key: str) -> int:
    for line in text.splitlines():
        name, _, rest = line.partition(":")
        if name == key:
            return int(rest.split()[0])
    raise ValueError(f"{key} missing from /proc/meminfo")


def psi_avg10(text: str, kind: str) -> float:
    for line in text.splitlines():
        fields = line.split()
        if fields and fields[0] == kind:
            for field in fields[1:]:
                name, _, value = field.partition("=")
                if name == "avg10":
                    return float(value)
    raise ValueError(f"no {kind} avg10 in pressure data")


def mount_entry(mountinfo: str, point: str) -> tuple[str, str, str] | None:
    """(fstype, source, options) of the topmost mount at point, from /proc/self/mountinfo."""
    found = None
    for line in mountinfo.splitlines():
        left, sep, right = line.partition(" - ")
        if not sep:
            continue
        fields, tail = left.split(), right.split()
        if len(fields) < 6 or len(tail) < 2:
            continue
        where = fields[4].encode().decode("unicode_escape")
        if where == point:
            found = (tail[0], tail[1], fields[5])
    return found


def loop_backing(source: str, sys_block: Path = Path("/sys/block")) -> str | None:
    if not re.fullmatch(r"/dev/loop[0-9]+", source):
        return None
    try:
        return (sys_block / Path(source).name / "loop/backing_file").read_text().strip()
    except OSError:
        return None


def storage_problem(point: str, image: str, mountinfo: str, backing=loop_backing) -> str | None:
    """Why the scratch storage is unusable, or None. Only the expected image counts."""
    entry = mount_entry(mountinfo, point)
    if entry is None:
        return f"{point} is not mounted (the scratch image never falls back to the root disk)"
    fstype, source, options = entry
    if fstype != "ext4":
        return f"{point} is {fstype}, not the ext4 scratch image"
    if "rw" not in options.split(","):
        return f"{point} is not mounted read-write"
    if backing(source) != image:
        return f"{point} is not backed by {image}"
    return None


def root_chain_problem(path: str, lstat=os.lstat, leaf_file: bool = False) -> str | None:
    """Why path (and every directory above it) could be replaced by a non-root user, or None.

    Every component must be a real directory (no symlink) owned by uid 0 and
    not group- or other-writable; with leaf_file the last component is a
    regular file under the same rule. The image is mounted by root, so a
    swapped image would hand the kernel a filesystem a user crafted.
    """
    parts = Path(path).parts
    for index in range(1, len(parts) + 1):
        component = str(Path(*parts[:index]))
        try:
            info = lstat(component)
        except FileNotFoundError:
            return f"{component} does not exist"
        last = index == len(parts)
        if last and leaf_file:
            if not stat.S_ISREG(info.st_mode):
                return f"{component} is not a regular file"
        elif not stat.S_ISDIR(info.st_mode):
            return f"{component} is not a directory (symlinks are refused)"
        if info.st_uid != 0:
            return f"{component} is not owned by root"
        if info.st_mode & 0o022:
            return f"{component} is group- or other-writable"
    return None


def cgroup_bytes(path: Path) -> int | None:
    """A cgroup memory value in bytes; None when absent or unlimited ("max")."""
    try:
        text = path.read_text().strip()
    except OSError:
        return None
    return None if text == "max" else int(text)


# ----------------------------------------------------------------- admission

class Admission:
    """Every check reads one host fact; tests replace the readers."""

    def __init__(self, args, read=lambda p: Path(p).read_text(), state=unit_state,
                 jobs=held_slots, statvfs=os.statvfs, arbiter=None, backing=loop_backing,
                 lstat=os.lstat):
        self.args = args
        self.read = read
        self.state = state
        self.jobs = jobs
        self.statvfs = statvfs
        self.arbiter = arbiter or (lambda: run(args.arbiter, "admit").returncode == 0)
        self.backing = backing
        self.lstat = lstat

    def free_bytes(self, path: str) -> int:
        vfs = self.statvfs(path)
        return vfs.f_bavail * vfs.f_frsize

    def check(self, unit: str | None = None) -> None:
        """`unit` is the job unit being admitted (`<prefix>@<instance>.service`)."""
        a = self.args
        # Gaming always wins; the arbiter's own admission also requires it to be
        # active, idle and the game lease free.
        if (ARBITER_ROOT / "gaming").exists():
            raise Refused("gaming")
        if not self.arbiter():
            raise Refused("arbiter not idle (gaming, draining, restoring, error or lease held)")
        if self.state(COMPILE) in RUNNING:
            raise Refused("a hamComp compile is running")
        if self.state(RECOVER) != "active":
            raise Refused(f"{RECOVER} is not active; scratch was not recovered this boot")
        if self.state(RESUME) == "failed":
            raise Refused(f"{RESUME} failed; scratch was not recovered after the last resume")
        # Slots are counted per job unit: a job and its own admission unit are
        # one worker, and the job being admitted never counts against itself.
        # A sibling template on the same instance is another worker.
        others = {}
        for name in self.jobs():
            if slot_of(name) != unit:
                others.setdefault(slot_of(name), name)
        if len(others) >= a.workers:
            raise Refused(f"worker limit {a.workers} reached: {' '.join(sorted(others.values()))}")
        problem = storage_problem(a.mount, a.image, self.read("/proc/self/mountinfo"), self.backing)
        if problem:
            raise Refused(problem)
        problem = root_chain_problem(a.image, self.lstat, leaf_file=True)
        if problem:
            raise Refused(f"scratch image path is not root-controlled: {problem}")
        if self.free_bytes(a.mount) < a.scratch_free_gib * GIB:
            raise Refused(f"scratch image has under {a.scratch_free_gib} GiB free")
        if self.free_bytes("/") < a.root_free_gib * GIB:
            raise Refused(f"root filesystem has under {a.root_free_gib} GiB free")
        available = meminfo_kib(self.read("/proc/meminfo"), "MemAvailable") * 1024
        if available < a.mem_available_mib * MIB:
            raise Refused(f"MemAvailable {available // MIB} MiB is under {a.mem_available_mib} MiB")
        memory = self.read("/proc/pressure/memory")
        if psi_avg10(memory, "full") >= a.psi_memory_full:
            raise Refused("memory pressure (full avg10) is high", transient=True)
        if psi_avg10(self.read("/proc/pressure/cpu"), "some") >= a.psi_cpu_some:
            raise Refused("CPU pressure (some avg10) is high", transient=True)
        # nix-daemon (system builds, image builds) is capped by its own
        # MemoryHigh/MemoryMax. Above its high mark it is already being
        # throttled for memory: a job would compete with it, so wait.
        daemon = Path(a.cgroup_root) / "system.slice/nix-daemon.service"
        current, high = cgroup_bytes(daemon / "memory.current"), cgroup_bytes(daemon / "memory.high")
        if current is not None and high is not None and current >= high:
            raise Refused("nix-daemon is above its MemoryHigh")


def refusal_line(text: str) -> str:
    """The refusal for stderr. Under journald it is tagged <5> (notice) so the
    job units' LogLevelMax=notice keeps it; plain text on a terminal."""
    return f"<5>{text}" if os.environ.get("JOURNAL_STREAM") else text


def admit(args, admission=None, clock=time.monotonic, sleep=time.sleep) -> int:
    try:
        job = admitted_job(args.job or "")
    except ValueError as exc:
        print(refusal_line(f"helix-ci admission refused: {exc}"), file=sys.stderr)
        return 1
    admission = admission or Admission(args)
    deadline = clock() + max(0.0, args.settle_sec)
    waiting = None
    try:
        while True:
            began = clock()
            try:
                # Every attempt re-runs the whole check: whatever else changed
                # while waiting (gaming, another job admitted) still refuses.
                # A worker-limit refusal is final even when the holder is a
                # contender's brief admission: the dispatcher starts jobs one
                # at a time, so it does not arise there.
                admission.check(job)
                break
            except Refused as refusal:
                # Another attempt must also finish by the deadline (review of
                # #262): one attempt can be slow (the arbiter query has a 30 s
                # timeout), and running past the unit's TimeoutStartSec= would
                # kill it before the refusal is logged. A sudden slow attempt
                # is covered by the timeout itself: 75 s = 40 s + 30 s + margin.
                took = clock() - began
                if not refusal.transient or clock() + args.settle_poll + took > deadline:
                    raise
                if waiting != str(refusal):
                    waiting = str(refusal)
                    print(refusal_line(f"helix-ci admission waiting (up to {args.settle_sec:g}s): {refusal}"),
                          file=sys.stderr)
                sleep(args.settle_poll)
    except Refused as refusal:
        print(refusal_line(f"helix-ci admission refused: {refusal}"), file=sys.stderr)
        return 1
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        # Unknown state never admits. Exit 1 fails the admit unit, and with it
        # the job's start.
        print(refusal_line(f"helix-ci admission refused (could not read host state): {exc}"), file=sys.stderr)
        return 1
    return 0


def compile_gate(args, jobs=held_slots) -> int:
    try:
        busy = jobs()
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"hamcomp-compile deferred: CI state unreadable: {exc}", file=sys.stderr)
        return 1
    if busy:
        print(f"hamcomp-compile deferred: Helix CI is running {' '.join(busy)}", file=sys.stderr)
        return 1
    return 0


# --------------------------------------------------------------------- start

def start(args, ctl=systemctl) -> int:
    """Queue a job start that can never cancel a pending suspend (M6).

    `systemctl start` defaults to --job-mode=replace: a start that conflicts
    with a queued sleep.target start would replace (cancel) it. With
    --job-mode=fail the start itself fails and the suspend proceeds.
    """
    if not INSTANCE.fullmatch(args.instance):
        raise ValueError(f"not a job instance name: {args.instance!r}")
    if not re.fullmatch(r"helix-ci-job(?:-[a-z0-9-]+)?@", args.template):
        raise ValueError(f"not a Helix CI job template: {args.template!r}")
    ctl("start", "--job-mode=fail", "--no-block", f"{args.template}{args.instance}.service")
    return 0


# ------------------------------------------------------------------ recovery

def safe_dir(parent_fd: int, name: str, mode: int) -> int:
    """Open (creating if missing) a real directory under parent_fd, never through a symlink."""
    try:
        os.mkdir(name, mode, dir_fd=parent_fd)
    except FileExistsError:
        pass
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    info = os.fstat(fd)
    if not stat.S_ISDIR(info.st_mode):
        os.close(fd)
        raise OSError(f"{name} is not a directory")
    return fd


def remove_entry(parent_fd: int, name: str) -> None:
    info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    if stat.S_ISDIR(info.st_mode):
        # Linux rmtree is fd-based and never follows a symlink planted inside.
        assert shutil.rmtree.avoids_symlink_attacks
        shutil.rmtree(name, dir_fd=parent_fd)
    else:
        os.unlink(name, dir_fd=parent_fd)


def append_record(dir_fd: int, name: str, record: dict, cap: int = MIB) -> None:
    """Append one JSON line to a root-owned log; keep one rotated generation."""
    try:
        if os.stat(name, dir_fd=dir_fd, follow_symlinks=False).st_size >= cap:
            os.replace(name, name + ".1", src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except FileNotFoundError:
        pass
    fd = os.open(name, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
                 0o644, dir_fd=dir_fd)
    try:
        os.write(fd, (json.dumps(record, sort_keys=True) + "\n").encode())
    finally:
        os.close(fd)


def rotate_results(results_fd: int, now: float, max_age_days: int, max_bytes: int) -> int:
    """Remove result files older than max_age_days, then oldest first above max_bytes.

    Both passes work only through the descriptors os.fwalk opens (it never
    follows a symlink), so a directory swapped for a symlink cannot redirect a
    deletion. Reads metadata only.
    """
    def entries():
        for _dirpath, _dirs, names, dir_fd in os.fwalk(".", dir_fd=results_fd, follow_symlinks=False):
            for name in names:
                info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
                if stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
                    yield info, name, dir_fd

    files = sorted((info.st_mtime, info.st_size, info.st_dev, info.st_ino) for info, _, _ in entries())
    total = sum(size for _, size, _, _ in files)
    victims = set()
    for mtime, size, dev, ino in files:
        if now - mtime <= max_age_days * 86400 and total <= max_bytes:
            break
        victims.add((dev, ino))
        total -= size
    removed = 0
    if victims:
        for info, name, dir_fd in entries():
            if (info.st_dev, info.st_ino) in victims:
                try:
                    os.unlink(name, dir_fd=dir_fd)
                    removed += 1
                except FileNotFoundError:
                    pass
    return removed


def recover(args, busy=None, ctl=systemctl, mountinfo=None, backing=loop_backing, now=time.time) -> int:
    """Cancel interrupted jobs and clean scratch, at boot and after every resume.

    Safe against a concurrent launcher or dispatcher: if any CI service is
    running, or a job instance is queued (its launcher prepared its scratch),
    scratch is left alone; its owner is alive and will collect it. A CI service
    merely queued behind recovery (at boot) has not run and owns nothing.
    """
    text = Path("/proc/self/mountinfo").read_text() if mountinfo is None else mountinfo
    problem = storage_problem(args.mount, args.image, text, backing)
    if problem:
        print(f"helix-ci recovery: {problem}", file=sys.stderr)
        return 1
    if busy is None:
        def busy():
            return running_units(CI_PATTERN) + queued_jobs()
    root_fd = os.open(args.mount, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        scratch_fd = safe_dir(root_fd, SCRATCH, 0o711)
        results_fd = safe_dir(root_fd, RESULTS, 0o755)
        recovery_fd = safe_dir(root_fd, RECOVERY, 0o755)
        try:
            active = busy()
            if active:
                print("helix-ci recovery: CI is active (" + " ".join(sorted(set(active)))
                      + "); scratch left to its owner", file=sys.stderr)
            else:
                for name in sorted(os.listdir(scratch_fd)):
                    record = {"time": int(now()), "conclusion": "cancelled", "cause": args.cause,
                              "instance": name if INSTANCE.fullmatch(name) else None}
                    if record["instance"] is None:
                        record["entry"] = name.encode("utf-8", "backslashreplace").hex()
                    append_record(recovery_fd, "cancelled.jsonl", record)
                    remove_entry(scratch_fd, name)
                    print(f"helix-ci recovery: cancelled interrupted job {name!r} ({args.cause})")
                # Clear failed job units so a SIGKILLed stop leaves no residue.
                try:
                    ctl("reset-failed", JOB_PATTERN)
                except OSError as exc:
                    print(f"helix-ci recovery: reset-failed: {exc}", file=sys.stderr)
            removed = rotate_results(results_fd, now(), args.results_days, args.results_max_gib * GIB)
            if removed:
                print(f"helix-ci recovery: rotated {removed} result file(s)")
        finally:
            for fd in (scratch_fd, results_fd, recovery_fd):
                os.close(fd)
    finally:
        os.close(root_fd)
    return 0


# ----------------------------------------------------------- image creation

def host_reserve(total_bytes: int) -> int:
    """hamComp's headroom reserve for a host volume: max(10%, 50 GiB).

    The same formula as hamComp's storage check (`host_reserve` in its
    storage module), so creating this image can never be what pushes
    hamComp's compile into deferral.
    """
    return max(50 * GIB, (total_bytes + 9) // 10)


def mkfs_fd(fd: int) -> None:
    """Format the open image through its descriptor, never by a path that could be swapped."""
    subprocess.run(["mkfs.ext4", "-q", "-F", "-m", "0", "-L", "HELIX_CI", "-E", "root_owner=0:0",
                    f"/proc/self/fd/{fd}"], check=True, timeout=600, pass_fds=(fd,))


def create_image(args, statvfs=os.statvfs, ismount=os.path.ismount, mkfs=mkfs_fd, lstat=os.lstat) -> int:
    image = Path(args.image)
    size = args.size_gib * GIB
    # Checked first, also for an existing image: this unit gates the mount once
    # per boot, and a directory a user could write would let them swap the
    # filesystem root mounts.
    problem = root_chain_problem(str(image.parent), lstat)
    if problem:
        print(f"helix-ci storage: refusing: {problem}", file=sys.stderr)
        return 1
    try:
        info = image.lstat()
    except FileNotFoundError:
        info = None
    if info is not None:
        # Created once; never resized, reformatted or deleted unattended.
        if not stat.S_ISREG(info.st_mode):
            print(f"helix-ci storage: {image} exists and is not a regular file", file=sys.stderr)
            return 1
        if info.st_size != size:
            print(f"helix-ci storage: {image} is {info.st_size} bytes, not {size}; leaving it untouched",
                  file=sys.stderr)
            return 1
        return 0
    if not ismount(args.host_mount):
        print(f"helix-ci storage: {args.host_mount} is not mounted; refusing to write to the root disk",
              file=sys.stderr)
        return 1
    vfs = statvfs(args.host_mount)
    total, free = vfs.f_blocks * vfs.f_frsize, vfs.f_bavail * vfs.f_frsize
    # Space still owed to hamComp's workspace image on this volume, when it is
    # enabled there but not created yet, is kept too.
    pending = args.pending_gib * GIB if args.pending_image and not os.path.lexists(args.pending_image) else 0
    keep = host_reserve(total) + args.margin_gib * GIB + pending
    if free - size < keep:
        print(f"helix-ci storage: BLOCKED. {args.host_mount} has {free / GIB:.1f} GiB free; a "
              f"{args.size_gib} GiB image would leave {(free - size) / GIB:.1f} GiB, under the "
              f"{keep / GIB:.1f} GiB kept for hamComp's reserve and margin. Nothing was written.",
              file=sys.stderr)
        return 1
    temporary = image.with_name(image.name + ".new")
    temporary.unlink(missing_ok=True)
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            # Allocated for real, not sparse: the space is committed up front.
            os.posix_fallocate(fd, 0, size)
            mkfs(fd)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(temporary, image)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    print(f"helix-ci storage: created {args.size_gib} GiB image at {image}")
    return 0


# ---------------------------------------------------------------------- main

def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--mount", default="/var/lib/helix-ci")
    p.add_argument("--image", required=True)
    sub = p.add_subparsers(dest="mode", required=True)

    a = sub.add_parser("admit")
    a.add_argument("--job", required=True,
                   help="the job being admitted, `<prefix>:<instance>` (the admit unit's %%i); it does not count against the limit")
    a.add_argument("--arbiter", required=True)
    a.add_argument("--workers", type=int, default=1)
    a.add_argument("--mem-available-mib", type=int, default=12800)
    a.add_argument("--psi-memory-full", type=float, default=1.0)
    a.add_argument("--psi-cpu-some", type=float, default=40.0)
    a.add_argument("--scratch-free-gib", type=int, default=2)
    a.add_argument("--root-free-gib", type=int, default=16)
    a.add_argument("--cgroup-root", default="/sys/fs/cgroup")
    a.add_argument("--settle-sec", type=float, default=0.0,
                   help="wait up to this long for a pressure refusal to clear (0: refuse at once)")
    a.add_argument("--settle-poll", type=float, default=2.0)

    sub.add_parser("compile-gate")

    s = sub.add_parser("start")
    s.add_argument("instance")
    s.add_argument("--template", default="helix-ci-job@")

    r = sub.add_parser("recover")
    r.add_argument("--cause", choices=("boot", "resume"), default="boot")
    r.add_argument("--results-days", type=int, default=30)
    r.add_argument("--results-max-gib", type=int, default=4)

    c = sub.add_parser("create-image")
    c.add_argument("--host-mount", required=True)
    c.add_argument("--size-gib", type=int, required=True)
    c.add_argument("--margin-gib", type=int, default=2)
    c.add_argument("--pending-image", help="another image on this volume that may not exist yet")
    c.add_argument("--pending-gib", type=int, default=0, help="space kept for --pending-image while it is absent")
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.mode == "admit":
        return admit(args)
    if args.mode == "compile-gate":
        return compile_gate(args)
    if args.mode == "start":
        return start(args)
    if args.mode == "recover":
        return recover(args)
    return create_image(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"helix-ci-platform: {exc}", file=sys.stderr)
        sys.exit(1)
