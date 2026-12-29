#!/usr/bin/env python3
"""Helix CI host verdict: a pure, strict function of host facts (increment 2).

Nothing here reads a file, runs a process or trusts the guest's own claims
about which commit, tree, recipe or repository it ran. The dispatcher hands
over bytes it read through its own descriptors and facts it established
itself; this module decides one of the six conclusions in docs/helix-ci.md:

  success, failure, timed_out, cancelled, neutral, action_required

Formats are those of ci/result-format.md. The marker rule is the one stated
there: markers come from the serial port only, a trailing CR is stripped, the
first occurrence of each marker is the one that counts, and more than one
HELIX-CI-INPUT line, or one whose N, S or T differs from the host's, gives
neutral. A second boot (a second HELIX-CI-BOOT, or HELIX-CI-SECOND-BOOT)
also gives neutral (review H7). The result record parser rejects NaN,
Infinity, every float, duplicate keys, bool-for-int, missing or extra keys,
oversize lengths and non-zero padding (review M4).
"""

from __future__ import annotations

import json
import re
import struct

MAGIC = b"HELIXCI\x00"
RUN_MAGIC = b"HELIXRUN"
VERSION = 1
MAX_PAYLOAD = 64 * 1024
BLOCK = 4096
RESULT_SIZE = 64 * 1024 * 1024
MAX_COUNT = 10**7
TAIL_CHARS = 48 * 1024
MAX_SERIAL = 1024 * 1024
OID = re.compile(r"[0-9a-f]{40}")
NONCE = re.compile(r"[0-9a-f]{32}")
STEP_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
RECORD_KEYS = {"fault", "log_tail", "refusal", "steps", "tests_collected", "tests_ran", "tests_skipped"}
STEP_KEYS = {"exit", "ms", "name", "timed_out"}
CONCLUSIONS = ("success", "failure", "timed_out", "cancelled", "neutral", "action_required")
# ESC, other C0 controls (except tab and newline) and C1 controls; DEL too.
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
ANSI = re.compile(r"\x1b(\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(\x07|\x1b\\)|[@-Z\\-_])")


class Malformed(ValueError):
    """Bytes that do not follow the format exactly."""


# --- the result record ----------------------------------------------------


def _is_int(value, low, high):
    return type(value) is int and low <= value <= high


def _reject_constant(name):
    raise Malformed(f"non-finite constant {name}")


def _reject_float(text):
    raise Malformed(f"float {text[:20]}")


def _unique(pairs):
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise Malformed("duplicate key")
    return dict(pairs)


def validate_record(record):
    if type(record) is not dict or set(record) != RECORD_KEYS:
        raise Malformed("record keys")
    for key in ("fault", "refusal"):
        value = record[key]
        if value is not None and (type(value) is not str or len(value) > 1000):
            raise Malformed(key)
    for key in ("tests_ran", "tests_collected", "tests_skipped"):
        if record[key] is not None and not _is_int(record[key], 0, MAX_COUNT - 1):
            raise Malformed(key)
    if record["tests_skipped"] is not None and (
        record["tests_ran"] is None or record["tests_skipped"] > record["tests_ran"]
    ):
        raise Malformed("tests_skipped")
    if type(record["log_tail"]) is not str or len(record["log_tail"]) > TAIL_CHARS:
        raise Malformed("log_tail")
    if type(record["steps"]) is not list or len(record["steps"]) > 64:
        raise Malformed("steps")
    for step in record["steps"]:
        if type(step) is not dict or set(step) != STEP_KEYS:
            raise Malformed("step keys")
        if type(step["name"]) is not str or not STEP_NAME.fullmatch(step["name"]):
            raise Malformed("step name")
        if not _is_int(step["exit"], -64, 255) or not _is_int(step["ms"], 0, 10**9):
            raise Malformed("step exit or ms")
        if type(step["timed_out"]) is not bool:
            raise Malformed("step timed_out")


def decode_result(head):
    """Parse the first bytes of the result disk; Malformed unless exact.

    `head` must start at offset 0 of the disk and be long enough to hold the
    header, the payload and its padding (MAX_PAYLOAD + 16 + BLOCK suffices).
    """
    if type(head) is not bytes or len(head) < 16:
        raise Malformed("short")
    if head[:8] == RUN_MAGIC:
        raise Malformed("unfinished: the in-progress block is still in place")
    if head[:8] != MAGIC:
        raise Malformed("magic")
    version, length = struct.unpack(">II", head[8:16])
    if version != VERSION or length > MAX_PAYLOAD or length == 0:
        raise Malformed("header")
    end = 16 + length
    pad = -end % BLOCK
    if len(head) < end + pad:
        raise Malformed("truncated")
    if any(head[end : end + pad]):
        raise Malformed("padding")
    try:
        text = head[16:end].decode("ascii")
    except UnicodeDecodeError as error:
        raise Malformed("non-ASCII payload") from error
    try:
        record = json.loads(
            text,
            parse_constant=_reject_constant,
            parse_float=_reject_float,
            object_pairs_hook=_unique,
        )
    except Malformed:
        raise
    except ValueError as error:
        raise Malformed(f"json: {error}") from error
    validate_record(record)
    return record


# --- serial markers -----------------------------------------------------------


def parse_markers(serial, nonce, sha, tree):
    """Apply the marker rule; return (ok, reason, boots)."""
    if not (NONCE.fullmatch(nonce) and OID.fullmatch(sha) and OID.fullmatch(tree)):
        raise ValueError("host facts are malformed")
    if type(serial) is not bytes or len(serial) > MAX_SERIAL:
        return False, "serial output missing or over its bound", 0
    boots, inputs, second = [], [], False
    for raw_line in serial.split(b"\n"):
        line = raw_line[:-1] if raw_line.endswith(b"\r") else raw_line
        try:
            text = line.decode("ascii")
        except UnicodeDecodeError:
            continue  # only exact ASCII lines can be markers
        if text.startswith("HELIX-CI-BOOT "):
            boots.append(text)
        elif text.startswith("HELIX-CI-INPUT "):
            inputs.append(text)
        elif text == "HELIX-CI-SECOND-BOOT":
            second = True
    if second or len(boots) > 1:
        return False, "a second boot was seen (guest reset)", len(boots)
    if not boots or boots[0] != f"HELIX-CI-BOOT {nonce}":
        return False, "no boot marker with this job's nonce", len(boots)
    if len(inputs) != 1:
        return False, f"{len(inputs)} HELIX-CI-INPUT lines (exactly one is required)", len(boots)
    if inputs[0] != f"HELIX-CI-INPUT {nonce} {sha} {tree}":
        return False, "HELIX-CI-INPUT does not match the host's nonce, commit and tree", len(boots)
    return True, "", len(boots)


# --- text for displays (review M12) ---------------------------------------


def sanitise(data, limit=TAIL_CHARS):
    """Guest bytes as display-safe text: no ESC, no control bytes, bounded."""
    if isinstance(data, bytes):
        data = data.decode("utf-8", "replace")
    data = ANSI.sub("", data)
    data = CONTROL.sub("", data)
    return data[-limit:]


# --- the verdict ---------------------------------------------------------------


def may_pass(record, recipe, floor):
    """The record's half of a pass; mirrors ci/supervisor.py may_pass."""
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


def _steps_all_passed(record, recipe):
    names = [step["name"] for step in recipe["steps"]]
    return (
        len(names) > 0
        and [step["name"] for step in record["steps"]] == names
        and all(step["exit"] == 0 and step["timed_out"] is False for step in record["steps"])
    )


def decide(facts):
    """(conclusion, reason) from the host's facts; never raises on guest bytes.

    facts keys:
      refusals         list of strings: pre-launch host refusals (W, runner
                       blobs, must-be-absent, input size): action_required
      input_hash_ok    sha256 of the input matched at record and at launch
      properties_ok    the unit's effective properties matched (M5)
      cancelled        the dispatcher stopped the job (gaming, operator)
      reset_stopped    the dispatcher stopped the job on a second boot
      unit_result      systemd's Result= for the job unit
      exit_status      the VMM's exit status (int or None)
      admission_refused  the job's helix-ci-admit@ unit failed (admission refused)
      main_started     False when systemd reported the VMM never started (a
                       refused admission or a skipped start); None if unknown
      cpu_usage_usec   the job cgroup's CPU use at the end (int or None)
      serial           bytes from the marker port (first MiB)
      result_head      bytes from offset 0 of the result disk
      result_size      fstat size of the result disk
      nonce, sha, tree the host's own values
      recipe           the recipe from recipes.json
      floor            the effective test floor (int)
    """
    recipe = facts["recipe"]
    if facts.get("refusals"):
        return "action_required", "; ".join(facts["refusals"])[:1000]
    if not facts.get("properties_ok"):
        return "neutral", "the job unit's effective properties did not match (M5)"
    if not facts.get("input_hash_ok"):
        return "neutral", "the input changed between record and launch (H1)"
    if facts.get("cancelled"):
        return "cancelled", "stopped before it finished (preempted or stopped by the operator)"
    if facts.get("reset_stopped"):
        return "neutral", "the guest reset; the VMM was stopped (H7)"
    if facts.get("admission_refused"):
        return "neutral", "the job was not admitted: helix-ci-admit refused it (its journal names the reason)"
    if facts.get("main_started") is False:
        return "neutral", "the job was not admitted: the VMM never started (a unit condition, such as gaming, skipped it)"
    ok, reason, _ = parse_markers(facts["serial"], facts["nonce"], facts["sha"], facts["tree"])
    result = facts.get("unit_result")
    if result == "timeout":
        usage = facts.get("cpu_usage_usec")
        if type(usage) is int and usage >= recipe["cpuFloorUsec"]:
            return "timed_out", "the recipe's RuntimeMaxSec expired"
        return "neutral", "timed out below the CPU floor: host starvation, not the candidate (M8)"
    if not ok:
        return "neutral", reason
    if result != "success" or facts.get("exit_status") != 0:
        return "neutral", f"the VMM did not exit cleanly (Result={result}, status={facts.get('exit_status')})"
    if facts.get("result_size") != RESULT_SIZE:
        return "neutral", "the result disk is not exactly 64 MiB"
    try:
        record = decode_result(facts["result_head"])
    except Malformed as error:
        return "neutral", f"result record rejected: {error}"
    if record["fault"] is not None:
        return "neutral", f"supervisor fault: {record['fault'][:200]}"
    if record["refusal"] is not None:
        return "action_required", f"guest refusal: {record['refusal'][:200]}"
    if may_pass(record, recipe, facts["floor"]):
        return "success", f"{record['tests_ran'] - (record['tests_skipped'] or 0)} tests counted"
    if _steps_all_passed(record, recipe) and type(record["tests_ran"]) is int:
        counted = record["tests_ran"] - (record["tests_skipped"] or 0)
        collected = record["tests_collected"]
        if collected is not None and record["tests_ran"] != collected:
            return "failure", f"ran {record['tests_ran']} tests but collected {collected}"
        if counted == 0:
            return "failure", "no test counted (empty or skip-only run)"
        return "action_required", f"{counted} tests is below the floor of {max(facts['floor'], recipe['minTests'])} (no deletion credit; M11)"
    return "failure", "a step failed or no well-formed count was reported"


if __name__ == "__main__":
    raise SystemExit("helix-ci-verdict is a library; the dispatcher imports it")
