#!/usr/bin/env python3
"""Helix CI shadow service (increment 4): run one queued GitHub head.

Root, no network, started by its timer. It reads the queue the poller
(helix-ci-poll, a network unit) writes and treats every entry as untrusted:
an entry is used only if it is a small regular file whose name, recipe,
repository id and commit id all agree and the recipe is enrolled for that
id. The oldest valid entry runs through `helix-ci-submit job --github`; the
result lands in results/ like any other run, and one line is appended to
shadow/index.jsonl. Mode is shadow: nothing is ever posted to GitHub.

A head is marked done (shadow/done/<recipe>-<sha>) once it has a verdict.
A neutral result (admission refused, a download that failed) is retried on
later ticks, at most ATTEMPTS times. An invalid entry is removed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
import sys
import time

OID = re.compile(r"[0-9a-f]{40}")
NAME = re.compile(r"([a-z0-9][a-z0-9-]{0,63})-([0-9a-f]{40})\.json")
MAX_ENTRY = 4096
ATTEMPTS = 3


def read_entry(queue_dir, name, recipes):
    """The validated entry, or None (the caller removes it)."""
    match = NAME.fullmatch(name)
    if not match:
        return None
    path = os.path.join(queue_dir, name)
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_ENTRY:
            return None
        entry = json.loads(os.read(descriptor, MAX_ENTRY))
    except (OSError, ValueError):
        return None
    finally:
        os.close(descriptor)
    recipe, sha = match.groups()
    if not isinstance(entry, dict) or entry.get("recipe") != recipe or entry.get("sha") != sha:
        return None
    if recipe not in recipes or type(entry.get("repo_id")) is not int or recipes[recipe].get("repoId") != entry["repo_id"]:
        return None
    if type(entry.get("queued")) is not int:
        return None
    return entry


def tick(config, recipes, run=subprocess.run, clock=time.time):
    queue_dir, shadow = config["queueDir"], config["shadowDir"]
    done_dir = os.path.join(shadow, "done")
    attempts_dir = os.path.join(shadow, "attempts")
    for directory in (shadow, done_dir, attempts_dir):
        os.makedirs(directory, mode=0o755, exist_ok=True)
    entries = []
    for name in sorted(os.listdir(queue_dir))[:1000]:
        if name.startswith("."):
            continue
        entry = read_entry(queue_dir, name, recipes)
        key = name[: -len(".json")] if name.endswith(".json") else name
        if entry is None or os.path.exists(os.path.join(done_dir, key)):
            try:
                os.unlink(os.path.join(queue_dir, name))  # root may remove from the poller's directory
            except OSError:
                pass
            continue
        entries.append((entry["queued"], key, name, entry))
    if not entries:
        return None
    _, key, name, entry = min(entries)
    proc = run(
        [config["submit"], "job", "--recipe", entry["recipe"], "--sha", entry["sha"], "--github", "--repo-id", str(entry["repo_id"])],
        capture_output=True, text=True, timeout=config["submitTimeoutSec"], check=False, stdin=subprocess.DEVNULL,
    )  # fmt: skip
    try:
        record = json.loads(proc.stdout)
    except ValueError:
        record = {"conclusion": "neutral", "reason": "no record from helix-ci-submit"}
    attempts_path = os.path.join(attempts_dir, key)
    try:
        with open(attempts_path) as handle:
            attempts = int(handle.read(16) or 0) + 1
    except (OSError, ValueError):
        attempts = 1
    finished = record.get("conclusion") != "neutral" or attempts >= ATTEMPTS
    line = {"recipe": entry["recipe"], "repo_id": entry["repo_id"], "sha": entry["sha"], "source": entry.get("source"),
            "id": record.get("id"), "conclusion": record.get("conclusion"), "reason": str(record.get("reason", ""))[:300],
            "attempt": attempts, "final": finished, "at": int(clock())}  # fmt: skip
    with open(os.path.join(shadow, "index.jsonl"), "a") as handle:
        handle.write(json.dumps(line) + "\n")
    if finished:
        with open(os.path.join(done_dir, key), "w"):
            pass
        for path in (attempts_path, os.path.join(queue_dir, name)):
            try:
                os.unlink(path)
            except OSError:
                pass
    else:
        with open(attempts_path, "w") as handle:
            handle.write(str(attempts))
    return line


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True)
    args = parser.parse_args(argv)
    if os.geteuid() != 0:
        raise SystemExit("helix-ci-shadow runs as root")
    with open(args.config) as handle:
        config = json.load(handle)
    with open(config["recipes"]) as handle:
        recipes = json.load(handle)
    line = tick(config, recipes)
    print(json.dumps(line) if line else "helix-ci-shadow: nothing queued", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
