#!/usr/bin/env python3
"""Helix CI dispatcher, local mode (increment 2).

Runs as the helix-ci system user in helix-ci-dispatch@<id>.service (512M,
bounded runtime, no network). It never runs git and never reads a file
through a path the job could have replaced (review H6):

- the job directory scratch/<id>/job on the platform's image is created
  here, mode 0700; the job sees only five files, bound one by one into its
  unit, and just before the start each path is re-opened with O_PATH and
  must name the very inode this process holds;
- the input is copied from the fetch spool and hashed; the copy is hashed
  again immediately before launch (H1);
- result.raw is created here at exactly 64 MiB and held open; the serial
  and console files likewise; after the VMM exits they are read through
  these descriptors, with fstat checks, never by path;
- before every launch the unit's effective properties (systemctl show) are
  compared with the values Nix generated; any difference refuses the job as
  neutral (M5); the start goes through the platform helper
  (`helix-ci-platform start`, --job-mode=fail), so it never cancels a
  pending sleep (M6);
- a second boot marker on the serial port stops the VMM (H7); a game
  starting stops the job (cancelled); a timeout below the recipe's CPU
  floor is host starvation, neutral (M8);
- the verdict is helix-ci-verdict.py, a pure function of these facts.

Modes (the request.json that helix-ci-submit wrote, as root, says which):
  job          run a recipe on the verified input from helix-ci-fetch
  posture      run the posture probe in the recipe's real template (M13)
  guest-probe  boot the guest-root probe image (B1, H7)
  properties   only compare a job instance's effective properties (M5)

The record goes to scratch/<id>/record.json; helix-ci-submit copies it into
the platform's results/ directory. Repositories are identified by numeric id
(the recipe's repoId), never by name.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("helix_ci_verdict", os.path.join(HERE, "helix-ci-verdict.py"))
verdict = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(verdict)

JOB_ID = re.compile(r"[0-9a-f]{32}")
RECIPE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
OID = verdict.OID
RESULT_SIZE = verdict.RESULT_SIZE
HEAD_BYTES = 16 + verdict.MAX_PAYLOAD + verdict.BLOCK
LOG_KEEP = 1024 * 1024
MAX_INPUT = 16 + 512 * 1024 * 1024 + 4096
# `systemctl show` keys that may differ between a job instance and its probe
# sibling: identity, the probe switch itself, and run-time state.
VOLATILE = {
    "Id", "Names", "Description", "FragmentPath", "SourcePath", "DropInPaths", "Environment",
    "InvocationID", "UnitFileState", "UnitFilePreset", "LoadState", "ActiveState", "SubState",
    "StateChangeTimestamp", "StateChangeTimestampMonotonic", "InactiveExitTimestamp",
    "InactiveExitTimestampMonotonic", "ActiveEnterTimestamp", "ActiveEnterTimestampMonotonic",
    "ActiveExitTimestamp", "ActiveExitTimestampMonotonic", "InactiveEnterTimestamp",
    "InactiveEnterTimestampMonotonic", "ConditionTimestamp", "ConditionTimestampMonotonic",
    "AssertTimestamp", "AssertTimestampMonotonic", "Requires", "After", "Before", "Conflicts",
    "Documentation", "NeedDaemonReload", "Following", "Triggers", "TriggeredBy", "Wants",
    "WantedBy", "RequiredBy", "ConsistsOf", "PartOf", "BoundBy", "Upholds", "UpheldBy",
    "RequiresMountsFor", "ExecMainStartTimestamp", "ExecMainStartTimestampMonotonic",
    "ExecMainExitTimestamp", "ExecMainExitTimestampMonotonic", "ExecMainHandoffTimestamp",
    "ExecMainHandoffTimestampMonotonic", "LoadError", "Transient", "Perpetual", "CanStart",
    "CanStop", "CanReload", "CanIsolate", "CanFreeze", "CanClean", "CanLiveMount", "InvocationIDNum",
    "ExecStartEx", "ExecStart", "ExecConditionEx", "ExecCondition", "StatusText", "ControlGroupId",
    "ControlGroup", "MainPID", "ExecMainPID", "MemoryCurrent", "MemoryPeak", "CPUUsageNSec",
    "TasksCurrent", "IOReadBytes", "IOWriteBytes", "IPIngressBytes", "IPEgressBytes",
    "IPIngressPackets", "IPEgressPackets", "NRestarts", "MemoryAvailable", "EffectiveCPUs",
    "EffectiveMemoryNodes", "ConditionResult", "AssertResult", "FreezerState", "Markers",
    "JobRunningTimeoutUSec", "Refs", "DebugInvocation", "ActivationDetails", "Result",
    "ReloadResult", "CleanResult", "LiveMountResult", "ExecMainCode", "ExecMainStatus",
    "MemorySwapCurrent", "MemorySwapPeak", "MemoryZSwapCurrent", "StartupMemoryMax",
}  # fmt: skip
# What PrivateDevices= itself may add to a unit's device list.
PSEUDO_DEVICES = {
    "/dev/null", "/dev/zero", "/dev/full", "/dev/random", "/dev/urandom", "/dev/tty",
    "/dev/ptmx", "char-pts", "/run/systemd/inaccessible/chr", "/run/systemd/inaccessible/blk",
}  # fmt: skip
# Entries systemd adds on its own, accepted only with exactly this access:
# ProtectClock=yes adds read-only access to the RTC class (systemd.exec(5)).
IMPLIED_DEVICE_ENTRIES = {"char-rtc r"}
TIMESPAN = re.compile(r"(\d+(?:\.\d+)?)(us|ms|s|min|h|d|w)")
TIMESPAN_USEC = {"us": 1, "ms": 1000, "s": 10**6, "min": 60 * 10**6, "h": 3600 * 10**6, "d": 86400 * 10**6, "w": 604800 * 10**6}


class Refusal(Exception):
    """The job cannot run safely; the record says neutral."""


# --- systemd ----------------------------------------------------------------


def parse_show(text):
    """`systemctl show` output; a repeated key (DeviceAllow) keeps every line."""
    values = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            values[key] = f"{values[key]}\n{value}" if key in values else value
    return values


def parse_timespan(text):
    """systemd's rendering ("20min", "1h 5min", "4s", "infinity") in usec."""
    text = text.strip()
    if text in ("", "infinity"):
        return None
    total, pos = 0, 0
    for match in TIMESPAN.finditer(text.replace(" ", "")):
        if match.start() != pos:
            raise ValueError(f"unparsable timespan {text!r}")
        total += round(float(match.group(1)) * TIMESPAN_USEC[match.group(2)])
        pos = match.end()
    if pos != len(text.replace(" ", "")) or pos == 0:
        raise ValueError(f"unparsable timespan {text!r}")
    return total


def instantiate(value, instance, prefix=""):
    """Expand %i (instance) and %p (the template's prefix) as systemd would."""
    if isinstance(value, str):
        return value.replace("%i", instance).replace("%p", prefix)
    if isinstance(value, list):
        return [instantiate(item, instance, prefix) for item in value]
    return value


def property_mismatches(shown, expected, instance="", prefix=""):
    """Every expected property that systemd does not report exactly (M5)."""
    problems = []
    for name, rule in sorted(expected.items()):
        kind, want = rule["kind"], instantiate(rule["value"], instance, prefix)
        have = shown.get(name)
        if have is None:
            problems.append(f"{name}: not reported")
            continue
        try:
            if kind == "eq":
                ok = have == want
            elif kind == "usec":
                ok = parse_timespan(have) == want
            elif kind == "words":
                ok = sorted(have.split()) == sorted(want)
            elif kind == "deny-all":
                words = set(have.split())
                ok = "any" in words or {"0.0.0.0/0", "::/0"} <= words
            elif kind == "device-allow":
                entries = [entry.strip() for entry in have.splitlines() if entry.strip()]
                ok = want in entries and all(
                    entry == want or entry in IMPLIED_DEVICE_ENTRIES or entry.split()[0] in PSEUDO_DEVICES
                    for entry in entries
                )
            elif kind == "syscall-allowlist":
                words = set(have.split())
                ok = bool(words) and not have.startswith("~") and not words & set(want)
            elif kind in ("binds", "binds-plus-store"):
                sources = {entry.split(":", 1)[0].lstrip("-") for entry in have.split()}
                extra = sources - set(want)
                ok = set(want) <= sources and (
                    not extra or (kind == "binds-plus-store" and all(path.startswith("/nix/store/") for path in extra))
                )
            elif kind == "includes":
                tokens = {entry.lstrip("-+") for entry in have.split()}
                ok = set(want) <= tokens
            elif kind == "contains":
                ok = want in have
            elif kind == "nonempty":
                ok = have != ""
            else:
                ok = False
        except ValueError:
            ok = False
        if not ok:
            problems.append(f"{name}: expected {want!r} ({kind}), systemd reports {have!r}")
    return problems


class Systemd:
    def __init__(self, systemctl, platform=None, admit_template=None):
        self.systemctl = systemctl
        self.platform = platform
        # `helix-ci-admit@`: the unconfined admission unit every job instance
        # Requires (services/helix-ci-platform.nix). None: not watched.
        self.admit_template = admit_template

    def run(self, *args, check=True):
        proc = subprocess.run([self.systemctl, *args], capture_output=True, text=True, timeout=60, check=False)
        if check and proc.returncode != 0:
            raise Refusal(f"systemctl {args[0]} failed: {proc.stderr.strip()[-300:]}")
        return proc

    def show(self, unit, props=None):
        args = ["show", unit] + (["-p", ",".join(props)] if props else [])
        return parse_show(self.run(*args).stdout)

    def start(self, unit):
        """Start through the platform helper: --job-mode=fail, never replace."""
        template, _, rest = unit.partition("@")
        instance = rest[: -len(".service")]
        proc = subprocess.run([self.platform, "start", instance, "--template", f"{template}@"],
                              capture_output=True, text=True, timeout=60, check=False)  # fmt: skip
        if proc.returncode != 0:
            raise Refusal(f"helix-ci-platform start failed: {proc.stderr.strip()[-300:]}")

    def stop(self, unit):
        self.run("stop", "--no-block", unit, check=False)

    def reset_failed(self, unit):
        self.run("reset-failed", unit, check=False)


def comparable(shown, unit, sibling):
    """A unit's show output, with its own name replaced by the sibling's.

    DynamicUser names the user and group after the template prefix (the part
    before "@"), so the prefix is replaced as well as the full unit name.
    """
    prefix, sibling_prefix = unit.split("@", 1)[0], sibling.split("@", 1)[0]

    def rename(value):
        return value.replace(unit, sibling).replace(prefix, sibling_prefix)

    return {key: rename(value) for key, value in shown.items() if key not in VOLATILE}


# --- job files (review H6) ------------------------------------------------------


def create_file(directory_fd, name, mode, size=0):
    """Create a new regular file in our own directory; return a descriptor."""
    descriptor = os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, mode, dir_fd=directory_fd)
    os.fchmod(descriptor, mode)  # the umask must not narrow what the job needs
    if size:
        os.ftruncate(descriptor, size)
    return descriptor


def checked_regular(descriptor, size=None):
    info = os.fstat(descriptor)
    if not stat.S_ISREG(info.st_mode):
        raise Refusal("a job file is not a regular file")
    if size is not None and info.st_size != size:
        raise Refusal(f"a job file is {info.st_size} bytes, not {size}")
    return info


def read_at(descriptor, offset, length):
    chunks, done = [], 0
    while done < length:
        chunk = os.pread(descriptor, min(1 << 20, length - done), offset + done)
        if not chunk:
            break
        chunks.append(chunk)
        done += len(chunk)
    return b"".join(chunks)


def head_and_tail(descriptor, keep=LOG_KEEP):
    size = os.fstat(descriptor).st_size
    if size <= 2 * keep:
        return read_at(descriptor, 0, size), b""
    return read_at(descriptor, 0, keep), read_at(descriptor, size - keep, keep)


def sha256_fd(descriptor):
    digest, offset = hashlib.sha256(), 0
    while True:
        chunk = os.pread(descriptor, 1 << 20, offset)
        if not chunk:
            return digest.hexdigest()
        digest.update(chunk)
        offset += len(chunk)


def open_spool_file(spool, name, limit):
    descriptor = os.open(os.path.join(spool, name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NOCTTY | os.O_CLOEXEC | os.O_NONBLOCK)
    info = os.fstat(descriptor)
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        os.close(descriptor)
        raise Refusal(f"spool file {name} is not a regular file within {limit} bytes")
    return descriptor


class JobFiles:
    """The dispatcher-owned job directory and the descriptors it holds."""

    def __init__(self, scratch, job_id):
        self.path = os.path.join(scratch, job_id, "job")
        os.mkdir(self.path, 0o700)
        self.dir_fd = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        self.fds = {}

    def create(self, name, mode, size=0):
        self.fds[name] = create_file(self.dir_fd, name, mode, size)
        return self.fds[name]

    def write_args(self, nonce, sha, tree):
        descriptor = self.create("args", 0o444)
        os.write(descriptor, f"{nonce} {sha} {tree}\n".encode("ascii"))

    def copy_input(self, source_fd):
        target = self.create("input.raw", 0o444)
        offset, digest = 0, hashlib.sha256()
        while True:
            chunk = os.pread(source_fd, 1 << 20, offset)
            if not chunk:
                break
            os.write(target, chunk)
            digest.update(chunk)
            offset += len(chunk)
            if offset > MAX_INPUT:
                raise Refusal("the input exceeds its bound")
        if offset == 0 or offset % 512:
            raise Refusal("the input is empty or not a whole number of sectors")
        return digest.hexdigest()

    def rehash_input(self):
        """A fresh no-follow open of our own copy, just before launch (H1)."""
        descriptor = os.open("input.raw", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=self.dir_fd)
        try:
            checked_regular(descriptor)
            return sha256_fd(descriptor)
        finally:
            os.close(descriptor)

    def verify_binds(self):
        """Each path systemd will bind must be the inode this process holds."""
        info = os.fstat(self.dir_fd)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise Refusal("the job directory is not ours alone")
        for name, descriptor in self.fds.items():
            probe = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=self.dir_fd)
            try:
                bound, held = os.fstat(probe), os.fstat(descriptor)
            finally:
                os.close(probe)
            if not stat.S_ISREG(bound.st_mode) or (bound.st_dev, bound.st_ino) != (held.st_dev, held.st_ino):
                raise Refusal(f"job file {name} was replaced before launch")

    def remove(self):
        for name, descriptor in self.fds.items():
            os.close(descriptor)
            try:
                os.unlink(name, dir_fd=self.dir_fd)
            except FileNotFoundError:
                pass
        os.close(self.dir_fd)
        os.rmdir(self.path)


# --- running a unit --------------------------------------------------------------


# The longest a job waits behind its admission before it is given up on: the
# admit unit's TimeoutStartSec (75 s) plus a margin.
ADMIT_WAIT_MAX = 105


def watch(systemd, unit, files, limit_sec, gaming_path, poll=0.5, clock=time.monotonic, sleep=None):
    """Start the unit and follow it to the end; return what the host saw."""
    # Looked up at call time, not bound at import, so a test's patch of time.sleep applies (it did not: 12 s of real waiting per test run).
    sleep = time.sleep if sleep is None else sleep
    files.verify_binds()
    started = clock()
    systemd.start(unit)
    seen = {"cancelled": False, "reset_stopped": False, "boot_at": None, "input_at": None, "deadline_stopped": False,
            "admission_refused": False}  # fmt: skip
    # The job's admission unit: a refusal fails it, and the job's start then
    # fails on the dependency, so the job unit itself never activates.
    template = getattr(systemd, "admit_template", None)
    prefix, _, instance = unit.partition("@")
    admit_unit = f"{template}{prefix}:{instance}" if template else None
    # Whether the main process (the VMM or probe) was ever seen started. A
    # skipped start (a refused admission, or a unit condition such as gaming)
    # leaves Result=success, so this is the only sign of it here. None: not
    # reported.
    main_started = None
    usage = peak = None
    active_seen = False
    while True:
        sleep(poll)
        state = systemd.show(
            unit,
            ["ActiveState", "SubState", "Result", "ExecMainStatus", "CPUUsageNSec", "MemoryPeak", "ExecMainStartTimestampMonotonic"],
        )
        started_at = state.get("ExecMainStartTimestampMonotonic", "")
        if started_at.isdigit():
            main_started = bool(main_started) or started_at != "0"
        if state.get("CPUUsageNSec", "").isdigit():
            usage = int(state["CPUUsageNSec"]) // 1000
        if state.get("MemoryPeak", "").isdigit():
            peak = int(state["MemoryPeak"])
        serial = read_at(files.fds["serial.log"], 0, verdict.MAX_SERIAL)
        if seen["boot_at"] is None and b"HELIX-CI-BOOT " in serial:
            seen["boot_at"] = round(clock() - started, 3)
        if seen["input_at"] is None and b"HELIX-CI-INPUT " in serial:
            seen["input_at"] = round(clock() - started, 3)
        active = state.get("ActiveState") in ("active", "activating", "reloading", "deactivating")
        active_seen = active_seen or active
        admitting = False
        if admit_unit and not active and not active_seen:
            gate = systemd.show(admit_unit, ["ActiveState", "Result"])
            if gate.get("ActiveState") == "failed":
                seen["admission_refused"] = True
            # Admission may wait out a pressure spike (--settle-sec, within
            # the admit unit's TimeoutStartSec); the job is queued behind it
            # and still inactive, so it is not given up on meanwhile. Once
            # admitted (active) the job's start follows; a poll can fall
            # between the two. ADMIT_WAIT_MAX bounds both.
            admitting = gate.get("ActiveState") in ("activating", "active")
        if active and (serial.count(b"HELIX-CI-BOOT ") > 1 or b"HELIX-CI-SECOND-BOOT" in serial):
            seen["reset_stopped"] = True
            systemd.stop(unit)
        elif active and os.path.exists(gaming_path):
            seen["cancelled"] = True
            systemd.stop(unit)
        elif active and clock() - started > limit_sec + 60:
            seen["deadline_stopped"] = True
            systemd.stop(unit)
        waited = clock() - started
        if not active and (active_seen or seen["admission_refused"] or (waited > 30 and not admitting) or waited > ADMIT_WAIT_MAX):
            seen.update(
                unit_result=state.get("Result"),
                exit_status=int(state["ExecMainStatus"]) if state.get("ExecMainStatus", "").isdigit() else None,
                cpu_usage_usec=usage,
                memory_peak=peak,
                seconds=round(clock() - started, 3),
                main_started=main_started,
            )
            if seen["deadline_stopped"]:
                seen["unit_result"] = "timeout"
            if seen["admission_refused"]:
                # The refusal stays in the admit unit's journal; the failed
                # unit itself is not kept loaded.
                systemd.reset_failed(admit_unit)
            elif not active_seen:
                # Given up on without the job ever seen active (review of
                # #262): cancel its queued start, so it can never start
                # unobserved after its files are removed. StopWhenUnneeded
                # then releases the admit unit. Polkit grants stop on job
                # units only: for a posture probe the stop is refused (and
                # ignored), as before this change.
                systemd.stop(unit)
            return seen


# --- modes ---------------------------------------------------------------------------


def template_for(config, kind, recipe=None):
    """The template a kind of unit uses: job, probe (per recipe) or guestprobe."""
    units = config["units"]
    return units["guestprobe"] if kind == "guestprobe" else units[kind][recipe]


def check_properties(systemd, config, kind, recipe, instance):
    template = template_for(config, kind, recipe)
    unit = f"{template}{instance}.service"
    expected = config["expected"][template]
    shown = systemd.show(unit, sorted(expected))
    return unit, property_mismatches(shown, expected, instance, template.rstrip("@"))


def problem_names(problems):
    return sorted({problem.split(":", 1)[0] for problem in problems})


def prepare(config, job_id, input_fd=None):
    files = JobFiles(config["scratch"], job_id)
    files.create("result.raw", 0o666, RESULT_SIZE)
    files.create("serial.log", 0o666)
    files.create("console.log", 0o666)
    if input_fd is None:
        descriptor = files.create("input.raw", 0o444, 4096)
        digest = sha256_fd(descriptor)
    else:
        digest = files.copy_input(input_fd)
    return files, digest


def run_job(systemd, config, job_id, request, recipes):
    name = request["recipe"]
    recipe = recipes[name]
    base = {
        "v": 1, "id": job_id, "mode": "job", "recipe": name, "recipe_digest": recipe["digest"],
        "image": config["images"]["job"], "repo_id": recipe["repoId"],
        # Written by root (helix-ci-submit): a GitHub download names the
        # enrolled repository it came from; anything else is a local tree.
        "source": "github" if request.get("repo_id") == recipe["repoId"] else "local-tree",
        "sha": request["sha"],
    }  # fmt: skip
    spool = os.path.join(config["scratch"], job_id, "spool")
    try:
        facts_fd = open_spool_file(spool, "facts.json", 64 * 1024)
        with os.fdopen(facts_fd, "rb") as handle:
            facts = json.loads(handle.read())
    except (OSError, ValueError, Refusal) as error:
        return dict(base, conclusion="neutral", reason=f"no verified input from helix-ci-fetch: {error}")
    if facts.get("sha") != request["sha"] or facts.get("recipe") != name:
        return dict(base, conclusion="neutral", reason="the fetch facts do not describe this request")
    base.update({key: facts.get(key) for key in ("tree", "workflows_tree", "runner_blobs", "input_sha256")})
    if facts.get("refusals"):
        conclusion, reason = verdict.decide({"refusals": facts["refusals"], "recipe": recipe})
        return dict(base, conclusion=conclusion, reason=reason)
    if not (isinstance(facts.get("tree"), str) and OID.fullmatch(facts["tree"])):
        return dict(base, conclusion="neutral", reason="the fetch facts carry no well-formed tree")
    input_fd = open_spool_file(spool, "input.raw", MAX_INPUT)
    try:
        files, digest = prepare(config, job_id, input_fd)
    finally:
        os.close(input_fd)
    try:
        nonce = secrets.token_hex(16)
        files.write_args(nonce, request["sha"], facts["tree"])
        unit, problems = check_properties(systemd, config, "job", name, job_id)
        hash_ok = digest == facts["input_sha256"] and files.rehash_input() == digest
        seen = {}
        if not problems and hash_ok:
            seen = watch(systemd, unit, files, recipe["timeoutSec"] + config["bootMarginSec"], config["gamingPath"])
        head, tail = head_and_tail(files.fds["console.log"])
        checked_regular(files.fds["result.raw"])
        conclusion, reason = verdict.decide(
            {
                "refusals": [],
                "properties_ok": not problems,
                "input_hash_ok": hash_ok,
                "cancelled": seen.get("cancelled"),
                "reset_stopped": seen.get("reset_stopped"),
                "unit_result": seen.get("unit_result"),
                "exit_status": seen.get("exit_status"),
                "main_started": seen.get("main_started"),
                "admission_refused": seen.get("admission_refused"),
                "cpu_usage_usec": seen.get("cpu_usage_usec"),
                "serial": read_at(files.fds["serial.log"], 0, verdict.MAX_SERIAL),
                "result_head": read_at(files.fds["result.raw"], 0, HEAD_BYTES),
                "result_size": os.fstat(files.fds["result.raw"]).st_size,
                "nonce": nonce,
                "sha": request["sha"],
                "tree": facts["tree"],
                "recipe": recipe,
                "floor": recipe["minTests"],
            }
        )
        record = dict(base, conclusion=conclusion, reason=reason, property_problems=problems)
        try:
            parsed = verdict.decode_result(read_at(files.fds["result.raw"], 0, HEAD_BYTES))
            record.update({key: parsed[key] for key in ("tests_ran", "tests_collected", "tests_skipped", "steps")})
        except verdict.Malformed:
            pass
        record.update(
            boot_seconds=seen.get("boot_at"), input_seconds=seen.get("input_at"), total_seconds=seen.get("seconds"),
            memory_peak=seen.get("memory_peak"), cpu_usage_usec=seen.get("cpu_usage_usec"),
            main_started=seen.get("main_started"), admission_refused=seen.get("admission_refused"),
            log_head=verdict.sanitise(head, 4096), log_tail=verdict.sanitise(head + tail if not tail else tail),
        )  # fmt: skip
        return record
    finally:
        files.remove()


def run_posture(systemd, config, job_id, request):
    name = request["recipe"]
    files, _ = prepare(config, job_id)
    try:
        files.write_args("0" * 32, "0" * 40, "0" * 40)
        probe, probe_problems = check_properties(systemd, config, "probe", name, job_id)
        job, job_problems = check_properties(systemd, config, "job", name, job_id)
        probe_show = comparable(systemd.show(probe), probe, job)
        job_show = comparable(systemd.show(job), job, job)
        differing = sorted(key for key in set(probe_show) | set(job_show) if probe_show.get(key) != job_show.get(key))
        report, seen = None, {}
        if not probe_problems:
            seen = watch(systemd, probe, files, 120, config["gamingPath"])
            head, _ = head_and_tail(files.fds["console.log"], 256 * 1024)
            try:
                report = json.loads(head.decode("utf-8"))
            except ValueError:
                report = None
        passed = bool(report and report.get("pass") is True) and not probe_problems and not job_problems and not differing
        return {
            "v": 1, "id": job_id, "mode": "posture", "recipe": name, "pass": passed,
            "property_problems": probe_problems + job_problems, "probe_vs_job_differences": differing,
            "problem_properties": problem_names(probe_problems + job_problems),
            "probe_report": report, "unit_result": seen.get("unit_result"), "main_started": seen.get("main_started"),
            "admission_refused": seen.get("admission_refused"),
        }  # fmt: skip
    finally:
        files.remove()


def run_guest_probe(systemd, config, job_id):
    files, _ = prepare(config, job_id)
    try:
        nonce = secrets.token_hex(16)
        files.write_args(nonce, "0" * 40, "0" * 40)
        unit, problems = check_properties(systemd, config, "guestprobe", None, job_id)
        seen = {}
        if not problems:
            seen = watch(systemd, unit, files, 120, config["gamingPath"])
        serial = read_at(files.fds["serial.log"], 0, verdict.MAX_SERIAL)
        lines = [line.rstrip(b"\r").decode("ascii", "replace") for line in serial.split(b"\n")]
        boots = [line for line in lines if line.startswith("HELIX-CI-BOOT ")]
        reports = [line[len("HELIX-CI-SVM-PROBE ") :] for line in lines if line.startswith("HELIX-CI-SVM-PROBE {")]
        try:
            report = json.loads(reports[0]) if len(reports) == 1 else None
        except ValueError:
            report = None
        result = read_at(files.fds["result.raw"], 0, 4096)
        info = checked_regular(files.fds["result.raw"])
        console, _ = head_and_tail(files.fds["console.log"], 64 * 1024)
        checks = {
            "properties": {"ok": not problems, "detail": problems},
            # False only when systemd reported that the VMM never started:
            # admission refused (reason in helix-ci-admit@<id>'s journal) or a
            # unit condition skipped the start.
            "admitted and started": {
                "ok": seen.get("main_started") is True and not seen.get("admission_refused"),
                "detail": {key: seen.get(key) for key in ("main_started", "admission_refused")},
            },
            "one boot with this nonce": {"ok": boots == [f"HELIX-CI-BOOT {nonce}"], "detail": len(boots)},
            "guest-root probe passed": {"ok": bool(report and report.get("pass") is True), "detail": report},
            "reset ended the VMM": {
                # exit-vmm: the reset ends the VMM cleanly (exit 0), with no
                # second boot and no stop by the dispatcher.
                "ok": "HELIX-CI-SVM-PROBE-RESETTING" in lines
                and seen.get("unit_result") == "success"
                and seen.get("exit_status") == 0
                and not seen.get("reset_stopped")
                and not seen.get("deadline_stopped")
                and not seen.get("cancelled"),
                "detail": {key: seen.get(key) for key in ("unit_result", "exit_status", "seconds")},
            },
            "result disk raw and 64 MiB": {
                "ok": result.startswith(b"QFI\xfb") and b"/etc/shadow\0" in result and info.st_size == RESULT_SIZE,
                "detail": info.st_size,
            },
            "console carries guest output": {"ok": len(console) > 0, "detail": len(console)},
        }
        return {
            "v": 1, "id": job_id, "mode": "guest-probe", "pass": all(item["ok"] for item in checks.values()),
            "checks": checks, "image": config["images"]["probe"], "boot_seconds": seen.get("boot_at"),
        }  # fmt: skip
    finally:
        files.remove()


def run_properties(systemd, config, job_id, request):
    instance = request.get("instance") or job_id
    unit, problems = check_properties(systemd, config, "job", request["recipe"], instance)
    shown = systemd.show(unit, sorted(config["expected"][template_for(config, "job", request["recipe"])]))
    return {
        "v": 1, "id": job_id, "mode": "properties", "recipe": request["recipe"], "unit": unit,
        "conclusion": "neutral" if problems else "match", "property_problems": problems,
        "problem_properties": problem_names(problems), "effective": shown,
    }  # fmt: skip


def write_record(scratch, job_id, record):
    """scratch/<id>/record.json; helix-ci-submit copies it into results/."""
    directory = os.open(os.path.join(scratch, job_id), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        descriptor = os.open("record.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o640, dir_fd=directory)
    finally:
        os.close(directory)
    with os.fdopen(descriptor, "w") as handle:
        json.dump(record, handle, sort_keys=True, indent=1)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True)
    parser.add_argument("job_id")
    args = parser.parse_args(argv)
    if not JOB_ID.fullmatch(args.job_id):
        raise SystemExit("helix-ci-dispatch: malformed job id")
    with open(args.config) as handle:
        config = json.load(handle)
    with open(config["recipes"]) as handle:
        recipes = json.load(handle)
    descriptor = open_spool_file(os.path.join(config["scratch"], args.job_id, "spool"), "request.json", 4096)
    with os.fdopen(descriptor, "rb") as handle:
        request = json.loads(handle.read())
    mode = request.get("mode")
    recipe_name = request.get("recipe")
    if mode in ("job", "posture", "properties") and (type(recipe_name) is not str or recipe_name not in recipes):
        raise SystemExit("helix-ci-dispatch: unknown recipe")
    if mode == "job" and not (type(request.get("sha")) is str and OID.fullmatch(request["sha"])):
        raise SystemExit("helix-ci-dispatch: malformed commit id")
    if request.get("instance") is not None and not JOB_ID.fullmatch(str(request["instance"])):
        raise SystemExit("helix-ci-dispatch: malformed instance id")
    systemd = Systemd(config["systemctl"], config["platform"], config.get("admitTemplate"))
    started = time.time()
    try:
        if mode == "job":
            record = run_job(systemd, config, args.job_id, request, recipes)
        elif mode == "posture":
            record = run_posture(systemd, config, args.job_id, request)
        elif mode == "guest-probe":
            record = run_guest_probe(systemd, config, args.job_id)
        elif mode == "properties":
            record = run_properties(systemd, config, args.job_id, request)
        else:
            raise SystemExit("helix-ci-dispatch: unknown mode")
    except Refusal as refusal:
        record = {"v": 1, "id": args.job_id, "mode": mode, "conclusion": "neutral", "pass": False, "reason": str(refusal)}
    record.update(started=round(started), finished=round(time.time()))
    write_record(config["scratch"], args.job_id, record)
    print(json.dumps({key: record.get(key) for key in ("id", "mode", "conclusion", "pass", "reason")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
