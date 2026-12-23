#!/usr/bin/env python3
"""Helix CI guest supervisor (runs as guest root; Python stdlib only).

Contract (ci/result-format.md, docs/helix-ci.md):
  1. The host names the recipe, a per-job nonce N, the commit S and its tree
     T on the kernel command line (helix_ci.recipe=, helix_ci.nonce=,
     helix_ci.sha=, helix_ci.tree=) and hands
     over a git bundle as framed raw bytes on the input disk. The host never
     checks out or runs git inside a candidate tree (review B2).
  2. Before any candidate code runs, uid `ci` clones the bundle with a
     hardened git (no system or global config, no replace objects, fsck on),
     then guest root verifies HEAD == S and the raw commit object's tree == T,
     ignoring replace refs (H1), and writes "HELIX-CI-INPUT N S T" to the
     marker port ("HELIX-CI-BOOT N" comes first). The marker port is a
     separate serial line that step output is never echoed to.
  3. Runner files are checked against the recipe's pinned blob ids, its
     must-be-absent list and its stdlib-shadow-free directories; a mismatch
     refuses the job. Pinned runners are written from their blobs into a
     root-owned directory and executed from there (B3).
  4. The kernel is locked down (module loading off, io_uring off, user
     namespaces off unless the recipe needs them; M3), then each step runs as
     `ci` under setpriv --no-new-privs, in its own cgroup that is killed
     afterwards. Test counts come from the trusted runner's report pipe or a
     pinned runner's last stdout line; neither is proof against dishonest
     in-process test code.
  5. An in-progress marker is on the result disk from the start, so a reset
     that re-runs the boot finds it and refuses (H7). A strictly typed,
     length-prefixed record replaces it at the end (M4) and the unit powers
     the guest off.
"""

from __future__ import annotations

import json
import os
import re
import selectors
import signal
import struct
import subprocess
import sys
import time

MAGIC = b"HELIXCI\x00"
RUN_MAGIC = b"HELIXRUN"
VERSION = 1
MAX_PAYLOAD = 64 * 1024
BLOCK = 4096
INPUT_MAGIC = b"HXCIBNDL"
MAX_BUNDLE = 512 * 1024 * 1024
TAIL_BYTES = 48 * 1024
STREAM_TAIL = 64 * 1024
MAX_COUNT = 10**7
OID = re.compile(r"[0-9a-f]{40}")
RECIPE_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
NONCE = re.compile(r"[0-9a-f]{32}")
PY_FILE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)(\.[A-Za-z0-9_-]+)*\.(py|pyc|pyw|pyi|so|pyd)$")
RESERVE_BYTES = 384 * 1024 * 1024
STEP_PIDS = 4096
SUITE_LINE = re.compile(rb"Ran (\d+) tests? in [0-9]+\.[0-9]+s OK")
WORK = "/work"
SRC = WORK + "/src"
BUNDLE = WORK + "/input.bundle"
RUNNER = "/run/helix-ci/runner"
# HOME for every step, outside /work (activation check 4, 2026-12-23): a test
# whose own sandbox mounts its workspace at /work could see $HOME's parent.
# It is a bind of WORK/home, so it stays inside the work tmpfs's size cap.
HOME = "/home/ci"
# The recipe's tools are also linked here, as on a hosted runner: code that
# resolves tools only from fixed system locations (/usr/bin, never PATH)
# finds the same toolchain the steps' PATH names.
USR_BIN = "/usr/bin"
USR_BIN_MAX = 4096
CMDLINE = "/proc/cmdline"
RECORD_KEYS = {"fault", "log_tail", "refusal", "steps", "tests_collected", "tests_ran", "tests_skipped"}
STEP_KEYS = {"exit", "ms", "name", "timed_out"}
HARDENED_GIT_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_NO_REPLACE_OBJECTS": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_PROTOCOL_FROM_USER": "0",
}
HARDENED_GIT = [
    "-c", "core.useReplaceRefs=false",
    "-c", "core.hooksPath=/dev/null",
    "-c", "core.fsmonitor=false",
    "-c", "protocol.allow=never",
    "-c", "protocol.file.allow=always",
    "-c", "transfer.fsckObjects=true",
    "-c", "fetch.fsckObjects=true",
    "-c", "core.protectNTFS=true",
    "-c", "core.protectHFS=true",
]  # fmt: skip


class Refused(Exception):
    """The candidate does not match what the recipe reviewed (action_required)."""


# --- the result record (strict typing, review M4) -------------------------


def _is_int(value, low, high):
    return type(value) is int and low <= value <= high


def validate_record(record):
    """Raise ValueError unless the record has exactly the specified shape."""
    if type(record) is not dict or set(record) != RECORD_KEYS:
        raise ValueError("record keys")
    for key in ("fault", "refusal"):
        if record[key] is not None and (type(record[key]) is not str or len(record[key]) > 1000):
            raise ValueError(key)
    for key in ("tests_ran", "tests_collected", "tests_skipped"):
        if record[key] is not None and not _is_int(record[key], 0, MAX_COUNT - 1):
            raise ValueError(key)
    if record["tests_skipped"] is not None and (
        record["tests_ran"] is None or record["tests_skipped"] > record["tests_ran"]
    ):
        raise ValueError("tests_skipped")
    if type(record["log_tail"]) is not str or len(record["log_tail"]) > TAIL_BYTES:
        raise ValueError("log_tail")
    if type(record["steps"]) is not list or len(record["steps"]) > 64:
        raise ValueError("steps")
    for step in record["steps"]:
        if type(step) is not dict or set(step) != STEP_KEYS:
            raise ValueError("step keys")
        if type(step["name"]) is not str or not RECIPE_NAME.fullmatch(step["name"]):
            raise ValueError("step name")
        if not _is_int(step["exit"], -64, 255) or not _is_int(step["ms"], 0, 10**9):
            raise ValueError("step exit or ms")
        if type(step["timed_out"]) is not bool:
            raise ValueError("step timed_out")


def encode_result(record):
    """The padded record; the log tail shrinks until the payload fits."""
    record = dict(record)
    while True:
        validate_record(record)
        payload = json.dumps(record, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
        payload = payload.encode("ascii")
        if len(payload) <= MAX_PAYLOAD:
            break
        if not record["log_tail"]:
            raise ValueError("record exceeds the payload bound")
        record["log_tail"] = record["log_tail"][len(record["log_tail"]) // 2 :]
    raw = MAGIC + struct.pack(">II", VERSION, len(payload)) + payload
    return raw + b"\x00" * (-len(raw) % BLOCK)


def _reject_constant(name):
    raise ValueError(f"non-finite constant {name}")


def _unique_object(pairs):
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate key")
    return dict(pairs)


def decode_result(raw):
    """Reference strict parser (the host's own lands in increment 2)."""
    if len(raw) < 16 or raw[:8] != MAGIC:
        raise ValueError("magic")
    version, length = struct.unpack(">II", raw[8:16])
    if version != VERSION or length > MAX_PAYLOAD or len(raw) < 16 + length:
        raise ValueError("header")
    end = 16 + length
    if any(raw[end : end + (-end % BLOCK)]):
        raise ValueError("padding")
    record = json.loads(
        raw[16:end].decode("ascii"),
        parse_constant=_reject_constant,
        parse_float=lambda text: _reject_constant(text),
        object_pairs_hook=_unique_object,
    )
    validate_record(record)
    return record


def may_pass(record, recipe, floor):
    """Reference rule for the host's verdict (increment 2); the guest never uses it.

    Necessary, not sufficient: the host also needs its own facts (verified
    fetch, the HELIX-CI-INPUT console line, clean poweroff before the deadline,
    a reviewed workflows tree). An empty step list never passes, and skipped
    tests never count towards the floor.
    """
    validate_record(record)
    names = [step["name"] for step in recipe["steps"]]
    collects = any(step.get("count") == "channel" and step["name"] == "collect" for step in recipe["steps"])
    return (
        record["fault"] is None
        and record["refusal"] is None
        and len(names) > 0
        and [step["name"] for step in record["steps"]] == names
        and all(step["exit"] == 0 and step["timed_out"] is False for step in record["steps"])
        and type(record["tests_ran"]) is int
        and record["tests_ran"] - (record["tests_skipped"] or 0) >= max(floor, recipe["minTests"], 1)
        and (not collects or record["tests_ran"] == record["tests_collected"])
    )


# --- counts -----------------------------------------------------------------


def suite_count(stdout_tail):
    """The pinned runner's verdict: its last stdout line, exactly."""
    lines = [line for line in stdout_tail.splitlines() if line.strip()]
    match = SUITE_LINE.fullmatch(lines[-1].strip()) if lines else None
    return int(match.group(1)) if match and int(match.group(1)) < MAX_COUNT else None


def channel_report(data):
    """One JSON line from the trusted runner, or None if anything is off."""
    try:
        text = data.decode("ascii")
        if text.count("\n") != 1 or not text.endswith("\n"):
            return None
        report = json.loads(text, parse_constant=_reject_constant, object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, ValueError):
        return None
    if type(report) is not dict:
        return None
    if set(report) == {"collected"} and _is_int(report["collected"], 0, MAX_COUNT - 1):
        return report
    if (
        set(report) == {"ran", "skipped", "successful"}
        and _is_int(report["ran"], 0, MAX_COUNT - 1)
        and _is_int(report["skipped"], 0, report["ran"])
        and type(report["successful"]) is bool
    ):
        return report
    return None


# --- running steps ------------------------------------------------------------


def _kill_tree(proc, cgroup):
    if cgroup:
        try:
            with open(os.path.join(cgroup, "cgroup.kill"), "w") as handle:
                handle.write("1")
            for _ in range(100):
                with open(os.path.join(cgroup, "cgroup.events")) as handle:
                    if "populated 0" in handle.read():
                        break
                time.sleep(0.05)
        except OSError:
            pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def run_step(step, wrap, base_env, cwd, deadline, cgroup, echo, runner_dir):
    """Run one step; returns (record, stdout_tail, channel_bytes, combined_tail)."""
    env = dict(base_env)
    env.update(step.get("env") or {})
    argv = [part.replace("{runner}", runner_dir) for part in step["argv"]]
    read_end = write_end = None
    pass_fds = ()
    if step.get("count") == "channel":
        read_end, write_end = os.pipe()
        env["HELIX_CI_REPORT_FD"] = str(write_end)
        pass_fds = (write_end,)

    def enter():
        if cgroup:
            with open(os.path.join(cgroup, "cgroup.procs"), "w") as handle:
                handle.write("0")

    started = time.monotonic()
    proc = subprocess.Popen(
        wrap(argv),
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        pass_fds=pass_fds,
        start_new_session=True,
        preexec_fn=enter if cgroup else None,
    )
    buffers = {"stdout": bytearray(), "stderr": bytearray(), "channel": bytearray()}
    bounds = {"stdout": STREAM_TAIL, "stderr": STREAM_TAIL, "channel": 4096}
    combined = bytearray()
    selector = selectors.DefaultSelector()
    selector.register(proc.stdout, selectors.EVENT_READ, "stdout")
    selector.register(proc.stderr, selectors.EVENT_READ, "stderr")
    if read_end is not None:
        os.close(write_end)
        selector.register(read_end, selectors.EVENT_READ, "channel")
    limit = min(deadline, started + step["timeoutSec"])
    timed_out, exited_at, overflow = False, None, False
    while selector.get_map():
        now = time.monotonic()
        if exited_at is None and proc.poll() is not None:
            exited_at = now
        if exited_at is not None and now - exited_at > 1.0:
            break  # a leftover process still holds a pipe; it is killed below
        if now >= limit:
            timed_out = True
            break
        for key, _ in selector.select(min(limit - now, 0.2)):
            descriptor = key.fileobj if isinstance(key.fileobj, int) else key.fileobj.fileno()
            chunk = os.read(descriptor, 65536)
            if not chunk:
                selector.unregister(key.fileobj)
                continue
            buffer = buffers[key.data]
            if key.data == "channel":
                overflow = overflow or len(buffer) + len(chunk) > bounds["channel"]
                buffer += chunk[: max(0, bounds["channel"] - len(buffer))]
                continue
            buffer += chunk
            del buffer[: -bounds[key.data]]
            combined += chunk
            del combined[:-TAIL_BYTES]
            echo(chunk)
    selector.close()
    if not timed_out and exited_at is None:
        try:
            proc.wait(max(0.0, limit - time.monotonic()))
        except subprocess.TimeoutExpired:
            timed_out = True
    _kill_tree(proc, cgroup)  # daemons and setsid children die here too
    proc.wait()
    proc.stdout.close()
    proc.stderr.close()
    if read_end is not None:
        os.close(read_end)
    record = {
        "exit": max(-64, min(255, proc.returncode)),
        "ms": int((time.monotonic() - started) * 1000),
        "name": step["name"],
        "timed_out": timed_out,
    }
    channel = b"" if overflow else bytes(buffers["channel"])
    return record, bytes(buffers["stdout"]), channel, bytes(combined)


def run_recipe(recipe, wrap, base_env, cwd, runner_dir, cgroup=None, echo=lambda chunk: None):
    """Run steps in order, stopping at the first failure or timeout.

    tests_collected and tests_ran stay None unless every counting step gave a
    well-formed count; a 'ran' report that says unsuccessful also voids the
    count, so it can never support a pass. tests_skipped is known only when
    every run count came from the trusted runner (a pinned suite runner's
    summary line does not report skips).
    """
    deadline = time.monotonic() + recipe["timeoutSec"]
    steps, tail = [], bytearray()
    collected = ran = skipped = None
    void = skips_unknown = False
    for step in recipe["steps"]:
        record, out, channel, combined = run_step(
            step, wrap, base_env, cwd, deadline, cgroup, echo, runner_dir
        )
        steps.append(record)
        tail += combined
        del tail[:-TAIL_BYTES]
        if step.get("count") == "stdout":
            count = suite_count(bytes(out))
            skips_unknown = True
            if count is None:
                void = True
            else:
                ran = (ran or 0) + count
        elif step.get("count") == "channel":
            report = channel_report(channel)
            if report is None:
                void = True
            elif "collected" in report:
                collected = (collected or 0) + report["collected"]
            elif report["successful"]:
                ran = (ran or 0) + report["ran"]
                skipped = (skipped or 0) + report["skipped"]
            else:
                void = True
        if record["exit"] != 0 or record["timed_out"]:
            break
    if void:
        ran = None
    if ran is None or skips_unknown:
        skipped = None
    return {
        "fault": None,
        "log_tail": tail.decode("utf-8", "replace"),
        "refusal": None,
        "steps": steps,
        "tests_collected": collected,
        "tests_ran": ran,
        "tests_skipped": skipped,
    }


# --- input: bundle, verification, runner pins --------------------------------


def parse_cmdline(cmdline):
    values = {}
    for argument in cmdline.split():
        key, _, value = argument.partition("=")
        if key in ("helix_ci.recipe", "helix_ci.nonce", "helix_ci.sha", "helix_ci.tree"):
            if key in values:
                raise RuntimeError(f"{key} given twice")
            values[key] = value
    if set(values) != {"helix_ci.recipe", "helix_ci.nonce", "helix_ci.sha", "helix_ci.tree"}:
        raise RuntimeError("helix_ci.recipe, .nonce, .sha and .tree are all required")
    if not RECIPE_NAME.fullmatch(values["helix_ci.recipe"]):
        raise RuntimeError("malformed recipe name")
    if not NONCE.fullmatch(values["helix_ci.nonce"]):
        raise RuntimeError("malformed nonce")
    for key in ("helix_ci.sha", "helix_ci.tree"):
        if not OID.fullmatch(values[key]):
            raise RuntimeError(f"malformed {key}")
    return (
        values["helix_ci.recipe"],
        values["helix_ci.nonce"],
        values["helix_ci.sha"],
        values["helix_ci.tree"],
    )


def extract_bundle(device, destination, limit=MAX_BUNDLE):
    """Copy the framed bundle (magic, u64 length, bytes) off the raw disk."""
    with open(device, "rb", buffering=0) as source:
        header = source.read(16)
        if len(header) != 16 or header[:8] != INPUT_MAGIC:
            raise RuntimeError("input disk does not hold a framed bundle")
        (length,) = struct.unpack(">Q", header[8:])
        if not 0 < length <= limit:
            raise RuntimeError("bundle length out of bounds")
        with open(destination, "wb") as target:
            remaining = length
            while remaining:
                chunk = source.read(min(remaining, 1 << 20))
                if not chunk:
                    raise RuntimeError("input disk shorter than its bundle")
                target.write(chunk)
                remaining -= len(chunk)
    os.chmod(destination, 0o444)


def git(args, cwd, env_path, capture=True):
    env = dict(HARDENED_GIT_ENV, PATH=env_path, HOME="/var/empty", LANG="C.UTF-8")
    return subprocess.run(
        ["git", *HARDENED_GIT, "-c", f"safe.directory={cwd}", *args],
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=capture,
        check=True,
        timeout=300,
    ).stdout


def clone_steps(sha):
    """Steps uid `ci` runs to materialise the commit; no candidate code runs."""
    fetch = [
        "git", *HARDENED_GIT, "fetch", "--quiet", "--no-tags", "--no-write-fetch-head",
        BUNDLE, "+refs/*:refs/helix-ci/bundle/*",
    ]  # fmt: skip
    return [
        {"name": "input-init", "argv": ["git", "init", "--quiet", "."], "timeoutSec": 30},
        {"name": "input-fetch", "argv": fetch, "timeoutSec": 300},
        {"name": "input-fsck", "argv": ["git", *HARDENED_GIT, "fsck", "--strict", "--no-dangling", "--no-progress"], "timeoutSec": 300},
        {"name": "input-checkout", "argv": ["git", *HARDENED_GIT, "checkout", "--quiet", "--detach", sha], "timeoutSec": 300},
    ]  # fmt: skip


def verify_input(src, sha, tree, env_path):
    """Guest root's own check of S and T, from the raw commit object (H1)."""
    if os.path.lexists(os.path.join(src, ".git", "shallow")) or os.path.lexists(
        os.path.join(src, ".git", "info", "grafts")
    ):
        raise RuntimeError("shallow or grafted input")
    resolved = git(["rev-parse", "--verify", "--end-of-options", sha + "^{commit}"], src, env_path)
    head = git(["rev-parse", "--verify", "HEAD"], src, env_path)
    if resolved.decode().strip() != sha or head.decode().strip() != sha:
        raise RuntimeError("checked-out commit is not the requested SHA")
    commit = git(["cat-file", "commit", sha], src, env_path)
    first = commit.split(b"\n", 1)[0]
    if first != b"tree " + tree.encode():
        raise RuntimeError("commit tree does not match the host's tree id")


def _tree_entries(src, sha, path, env_path):
    listing = git(["ls-tree", "-z", "--full-tree", sha, "--", path], src, env_path)
    return [entry for entry in listing.split(b"\x00") if entry]


def refuse_symlinked_components(src, sha, path, env_path):
    """Refuse when any component of path is a symlink in commit S.

    `git ls-tree S -- tests/__init__.py` sees nothing when `tests` is a
    symlink, so without this a symlinked directory would slip past the
    absence, pin and shadow checks while Python follows it (re-review).
    """
    parts = [part for part in path.split("/") if part not in ("", ".")]
    for depth in range(1, len(parts) + 1):
        prefix = "/".join(parts[:depth])
        for entry in _tree_entries(src, sha, prefix, env_path):
            meta, _, name = entry.partition(b"\t")
            if name.decode("utf-8", "replace") == prefix and meta.split()[0] == b"120000":
                raise Refused(f"symlink in a checked path: {prefix}")


def check_runner_files(src, sha, blobs, absent, env_path, runner_dir):
    """Refuse unless every pin matches; write pinned runners from their blobs."""
    for path in sorted(set(absent) | set(blobs)):
        refuse_symlinked_components(src, sha, path, env_path)
    for path in sorted(absent):
        if _tree_entries(src, sha, path, env_path):
            raise Refused(f"file must be absent: {path}")
    for path, expected in sorted(blobs.items()):
        entries = _tree_entries(src, sha, path, env_path)
        if len(entries) != 1:
            raise Refused(f"runner file missing: {path}")
        meta, _, name = entries[0].partition(b"\t")
        mode, kind, oid = meta.decode().split()
        if name.decode() != path or kind != "blob" or mode not in ("100644", "100755") or oid != expected:
            raise Refused(f"runner file differs from the reviewed blob: {path}")
        target = os.path.join(runner_dir, path)
        os.makedirs(os.path.dirname(target), mode=0o755, exist_ok=True)
        with open(target, "wb") as handle:
            handle.write(git(["cat-file", "blob", oid], src, env_path))
        os.chmod(target, 0o755 if mode == "100755" else 0o644)


def shadows_stdlib(name, stdlib=sys.stdlib_module_names):
    """True when an entry of that name would be imported instead of a stdlib module."""
    if name in stdlib:  # a package directory, or a symlink or file of that name
        return True
    match = PY_FILE.match(name)
    return bool(match and match.group(1) in stdlib)


def check_stdlib_shadows(src, sha, directories, env_path):
    """Refuse a module or package that shadows the stdlib where tests import from.

    Discovery puts the top-level directory first on sys.path, so a json.py,
    tempfile.pyc or unittest/ there would replace the stdlib module inside
    the trusted runner's own process (review H-B).
    """
    for directory in directories:
        refuse_symlinked_components(src, sha, directory, env_path)
        listing = git(
            ["ls-tree", "-z", "--name-only", sha, *([] if directory == "." else ["--", directory + "/"])],
            src,
            env_path,
        )
        for entry in filter(None, listing.split(b"\x00")):
            name = os.path.basename(entry.decode("utf-8", "replace"))
            if shadows_stdlib(name):
                raise Refused(f"shadows a standard-library module: {entry.decode('utf-8', 'replace')}")
            if name.startswith("__init__.") and name != "__init__.py":
                # __init__.pyc or an extension module would be imported instead of the pinned source.
                raise Refused(f"package initialiser that is not source: {entry.decode('utf-8', 'replace')}")


def admit(src, nonce, sha, tree, recipe, env_path, runner_dir, marker):
    """Every pre-execution check, in order; raises before any candidate code runs."""
    verify_input(src, sha, tree, env_path)
    marker(f"HELIX-CI-INPUT {nonce} {sha} {tree}")
    check_runner_files(src, sha, recipe["reviewedRunnerBlobs"], recipe["mustBeAbsent"], env_path, runner_dir)
    check_stdlib_shadows(src, sha, recipe["stdlibShadowFree"], env_path)


# --- guest preparation and the main flow -------------------------------------


def _sysctl(name, value):
    with open("/proc/sys/" + name.replace(".", "/"), "w") as handle:
        handle.write(str(value))


def prepare_work(entry, tmpfs_size):
    os.makedirs(WORK, mode=0o755, exist_ok=True)
    subprocess.run(
        ["mount", "-t", "tmpfs", "-o", f"size={tmpfs_size},mode=0755,nodev,nosuid", "tmpfs", WORK],
        check=True,
        stdin=subprocess.DEVNULL,
    )
    for name in ("src", "home", "tmp"):
        path = os.path.join(WORK, name)
        os.mkdir(path, 0o700 if name != "src" else 0o755)
        os.chown(path, entry.pw_uid, entry.pw_gid)
    os.makedirs(os.path.dirname(HOME), mode=0o755, exist_ok=True)
    os.mkdir(HOME, 0o700)
    subprocess.run(["mount", "--bind", os.path.join(WORK, "home"), HOME], check=True, stdin=subprocess.DEVNULL)
    os.makedirs(RUNNER, mode=0o755, exist_ok=True)


def expose_toolchain(path, usr_bin=USR_BIN, limit=USR_BIN_MAX):
    """Link each executable on the recipe's PATH into `usr_bin`, root-owned.

    PATH order wins, as it does for a lookup; an existing entry (the guest's
    own `env`) is kept. Only /nix/store targets are linked, so nothing a step
    can write is ever exposed. Returns the names linked.
    """
    linked = []
    for directory in path.split(os.pathsep):
        if not os.path.realpath(directory).startswith("/nix/store/") or not os.path.isdir(directory):
            continue
        for name in sorted(os.listdir(directory)):
            target = os.path.realpath(os.path.join(directory, name))
            dest = os.path.join(usr_bin, name)
            if (
                "/" in name
                or name.startswith(".")
                or os.path.lexists(dest)
                or not target.startswith("/nix/store/")
                or not os.path.isfile(target)
                or not os.access(target, os.X_OK)
            ):
                continue
            if len(linked) >= limit:
                raise RuntimeError(f"recipe toolchain exposes over {limit} tools")
            os.symlink(target, dest)
            linked.append(name)
    return linked


def lock_down(recipe, sysctl=_sysctl):
    """Kernel surface for uid `ci` (review M3): set once, before any step."""
    sysctl("kernel.io_uring_disabled", 2)
    sysctl("kernel.unprivileged_bpf_disabled", 1)
    sysctl("kernel.kptr_restrict", 2)
    sysctl("kernel.dmesg_restrict", 1)
    if recipe["userNamespaces"] is not True:
        sysctl("user.max_user_namespaces", 0)
    sysctl("kernel.modules_disabled", 1)  # last: irreversible until reboot


def _write(path, value):
    with open(path, "w") as handle:
        handle.write(value)


def step_cgroup(own=None, meminfo="/proc/meminfo"):
    """Move this process into a leaf of its delegated cgroup; return a bounded step leaf.

    The step leaf gets memory.max (guest RAM minus a reserve for the
    supervisor and kernel), no swap and pids.max, so a step cannot starve the
    supervisor of the memory it needs to write the result.
    """
    if own is None:
        with open("/proc/self/cgroup") as handle:
            own = "/sys/fs/cgroup" + handle.read().strip().split("::", 1)[1]
    for leaf in ("supervisor", "step"):
        os.makedirs(os.path.join(own, leaf), exist_ok=True)
    _write(os.path.join(own, "supervisor", "cgroup.procs"), "0")
    _write(os.path.join(own, "cgroup.subtree_control"), "+memory +pids")
    with open(meminfo) as handle:
        total_kib = int(re.search(r"^MemTotal:\s+(\d+) kB", handle.read(), re.M).group(1))
    step = os.path.join(own, "step")
    _write(os.path.join(step, "memory.max"), str(max(256 << 20, total_kib * 1024 - RESERVE_BYTES)))
    _write(os.path.join(step, "memory.swap.max"), "0")
    _write(os.path.join(step, "pids.max"), str(STEP_PIDS))
    return step


def claim_result_device(path):
    """Refuse a second boot; otherwise mark the job as in progress (review H-C)."""
    with open(path, "rb") as handle:
        if handle.read(8) in (MAGIC, RUN_MAGIC):
            return False
    descriptor = os.open(path, os.O_WRONLY)
    try:
        os.write(descriptor, RUN_MAGIC + b"\x00" * (BLOCK - len(RUN_MAGIC)))
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return True


def marker_writer(path):
    """Trusted markers go only to the marker port, never mixed with step output."""
    descriptor = os.open(path, os.O_WRONLY | os.O_NOCTTY | os.O_APPEND)

    def write(line):
        os.write(descriptor, (line + "\n").encode("ascii"))

    return write


def _which(command):
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        candidate = os.path.join(directory, command)
        if os.access(candidate, os.X_OK):
            return candidate
    raise RuntimeError(f"{command} is not on the supervisor PATH")


def main():
    import pwd

    recipes_file, input_device, result_device, marker_port = sys.argv[1:5]
    user, tmpfs_size = "ci", os.environ.get("HELIX_CI_WORK_SIZE", "1536m")
    marker = marker_writer(marker_port)
    if not claim_result_device(result_device):
        # A reset re-ran the boot (review H7, H-C): never run or write twice.
        marker("HELIX-CI-SECOND-BOOT")
        return 1
    record = {
        "fault": None,
        "log_tail": "",
        "refusal": None,
        "steps": [],
        "tests_collected": None,
        "tests_ran": None,
        "tests_skipped": None,
    }
    out = sys.stdout.buffer
    try:
        with open(CMDLINE) as handle:
            name, nonce, sha, tree = parse_cmdline(handle.read())
        marker(f"HELIX-CI-BOOT {nonce}")
        with open(recipes_file) as handle:
            recipe = json.load(handle)[name]
        entry = pwd.getpwnam(user)
        prepare_work(entry, tmpfs_size)
        cgroup = step_cgroup()
        setpriv = _which("setpriv")
        supervisor_path = os.environ["PATH"]
        base_env = {
            "HOME": HOME,
            "TMPDIR": f"{WORK}/tmp",
            "USER": user,
            "LOGNAME": user,
            "LANG": "C.UTF-8",
        }
        drop = [
            setpriv,
            f"--reuid={entry.pw_uid}",
            f"--regid={entry.pw_gid}",
            "--clear-groups",
            "--no-new-privs",
            "--inh-caps=-all",
            "--bounding-set=-all",
            "--",
        ]

        def wrap(argv):
            return drop + list(argv)

        def echo(chunk):
            out.write(chunk)
            out.flush()

        extract_bundle(input_device, BUNDLE)
        clone = {"timeoutSec": 900, "steps": clone_steps(sha)}
        clone_env = dict(base_env, PATH=supervisor_path, **HARDENED_GIT_ENV)
        cloned = run_recipe(clone, wrap, clone_env, SRC, RUNNER, cgroup, echo)
        if any(step["exit"] != 0 or step["timed_out"] for step in cloned["steps"]):
            raise RuntimeError("the input bundle could not be cloned and checked out")
        admit(SRC, nonce, sha, tree, recipe, supervisor_path, RUNNER, marker)
        os.makedirs(USR_BIN, mode=0o755, exist_ok=True)
        expose_toolchain(recipe["path"])
        lock_down(recipe)
        record = run_recipe(recipe, wrap, dict(base_env, PATH=recipe["path"]), SRC, RUNNER, cgroup, echo)
    except Refused as refusal:
        record["refusal"] = str(refusal)[:1000]
        print(f"helix-ci refused: {refusal}", file=sys.stderr, flush=True)
    except Exception as error:  # an infrastructure fault is reported, never a pass
        record["fault"] = f"{type(error).__name__}: {error}"[:1000]
        print(f"helix-ci supervisor fault: {record['fault']}", file=sys.stderr, flush=True)
    raw = encode_result(record)
    descriptor = os.open(result_device, os.O_WRONLY)
    try:
        os.write(descriptor, raw)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return 0 if record["fault"] is None else 1


if __name__ == "__main__":
    sys.exit(main())
