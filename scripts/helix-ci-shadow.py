#!/usr/bin/env python3
"""Helix CI shadow service (increment 4): run one queued GitHub head.

Root, no network, started by its timer. It reads the queue the poller
(helix-ci-poll, a network unit) writes and treats it as hostile:

- github/ is root's (made by --make-dirs, the helix-ci-github-dirs unit),
  so the poller cannot rename queue/ or replace it with a link; even so the
  queue is opened O_DIRECTORY|O_NOFOLLOW and every listing, open and unlink
  goes through that descriptor, so nothing outside it is ever touched
  (review of #265, B1);
- at most MAX_SCAN names are read, so a flooded directory costs bounded work
  (S4);
- an entry is used only if it is a small regular file whose name, recipe,
  repository id and commit id all agree and the recipe is enrolled for that
  id; anything else is unlinked from the queue directory itself.

The oldest valid entry runs through `helix-ci-submit job --github`; the
result lands in results/ like any other run, and one line is appended to
shadow/index.jsonl. Mode is shadow: nothing is ever posted to GitHub.

A head is marked done (shadow/done/<recipe>-<sha>) once it has a verdict. A
neutral result (admission refused, a skipped or failed download) is retried
with growing spacing (S5), at most ATTEMPTS times.
"""

from __future__ import annotations

import argparse
import json
import os
import pwd
import re
import stat
import subprocess
import sys
import time

NAME = re.compile(r"([a-z0-9][a-z0-9-]{0,63})-([0-9a-f]{40})\.json")
MAX_ENTRY = 4096
MAX_SCAN = 1000
ATTEMPTS = 6
BACKOFF_SEC = 300


def open_dir(path):
    return os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)


def scan(dir_fd, limit=MAX_SCAN):
    names = []
    with os.scandir(dir_fd) as entries:
        for entry in entries:
            names.append(entry.name)
            if len(names) >= limit:
                break
    return names


def exists(dir_fd, name):
    try:
        os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        return True
    except OSError:
        return False


def remove(dir_fd, name):
    try:
        os.unlink(name, dir_fd=dir_fd)
    except OSError:
        pass


def read_entry(dir_fd, name, recipes):
    """The validated entry, or None (the caller removes it)."""
    match = NAME.fullmatch(name)
    if not match:
        return None
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=dir_fd)
    except OSError:
        return None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_ENTRY or info.st_nlink != 1:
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
    source = entry.get("source")
    # Recorded, never interpreted: kept only if it is the poller's small shape.
    if not (isinstance(source, dict) and source.get("kind") in ("branch", "pull")):
        entry["source"] = None
    else:
        entry["source"] = {k: source[k] for k in ("kind", "number", "ref") if type(source.get(k)) in (int, str)}
    return entry


def make_dirs(config, chown=os.chown):
    """github/ root 0755; queue/ and state/ the poller's. Never follows links."""
    poll = pwd.getpwnam(config["pollUser"])
    root = config["githubState"]
    try:
        os.mkdir(root, 0o755)
    except FileExistsError:
        pass
    try:
        fd = open_dir(root)        # O_DIRECTORY | O_NOFOLLOW: refuses a symlink or a non-directory itself, with no lstat race
    except OSError as exc:
        raise SystemExit(f"helix-ci-shadow: {root} is not a directory: {exc.strerror}") from None
    try:
        os.fchown(fd, 0, 0)
        os.fchmod(fd, 0o755)
        for name in (os.path.basename(config["queueDir"]), os.path.basename(config["pollStateDir"])):
            try:
                os.mkdir(name, 0o755, dir_fd=fd)
            except FileExistsError:
                pass
            sub = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
            try:
                os.fchown(sub, poll.pw_uid, poll.pw_gid)
                os.fchmod(sub, 0o755)
            finally:
                os.close(sub)
    finally:
        os.close(fd)


def read_attempts(dir_fd, key):
    try:
        descriptor = os.open(key, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dir_fd)
    except OSError:
        return 0, 0
    try:
        count, last = os.read(descriptor, 64).decode().split()
        return int(count), int(last)
    except (OSError, ValueError):
        return 0, 0
    finally:
        os.close(descriptor)


def write_file(dir_fd, name, text):
    descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644, dir_fd=dir_fd)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(text)


def tick(config, recipes, run=subprocess.run, clock=time.time):
    shadow = config["shadowDir"]
    os.makedirs(shadow, mode=0o755, exist_ok=True)
    shadow_fd = open_dir(shadow)
    for name in ("done", "attempts"):
        try:
            os.mkdir(name, 0o755, dir_fd=shadow_fd)
        except FileExistsError:
            pass
    done_fd = os.open("done", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=shadow_fd)
    attempts_fd = os.open("attempts", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=shadow_fd)
    try:
        queue_fd = open_dir(config["queueDir"])
    except OSError:
        return None
    try:
        now = int(clock())
        entries = []
        for name in sorted(scan(queue_fd)):
            if name.startswith("."):
                continue
            entry = read_entry(queue_fd, name, recipes)
            key = name[: -len(".json")]
            if entry is None or exists(done_fd, key):
                remove(queue_fd, name)
                continue
            count, last = read_attempts(attempts_fd, key)
            if count and now - last < BACKOFF_SEC * count:
                continue
            entries.append((entry["queued"], key, name, entry, count))
        if not entries:
            return None
        _, key, name, entry, count = min(entries)
        proc = run(
            [config["submit"], "job", "--recipe", entry["recipe"], "--sha", entry["sha"], "--github", "--repo-id", str(entry["repo_id"])],
            capture_output=True, text=True, timeout=config["submitTimeoutSec"], check=False, stdin=subprocess.DEVNULL,
        )  # fmt: skip
        try:
            record = json.loads(proc.stdout)
            if not isinstance(record, dict):
                raise ValueError
        except ValueError:
            record = {"conclusion": "neutral", "reason": "no record from helix-ci-submit"}
        attempts = count + 1
        finished = record.get("conclusion") != "neutral" or attempts >= ATTEMPTS
        line = {"recipe": entry["recipe"], "repo_id": entry["repo_id"], "sha": entry["sha"], "source": entry["source"],
                "id": record.get("id"), "conclusion": record.get("conclusion"), "reason": str(record.get("reason", ""))[:300],
                "attempt": attempts, "final": finished, "at": now}  # fmt: skip
        descriptor = os.open("index.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644, dir_fd=shadow_fd)
        with os.fdopen(descriptor, "a") as handle:
            handle.write(json.dumps(line) + "\n")
        if finished:
            write_file(done_fd, key, "")
            remove(attempts_fd, key)
            remove(queue_fd, name)
        else:
            write_file(attempts_fd, key, f"{attempts} {now}")
        return line
    finally:
        for descriptor in (queue_fd, done_fd, attempts_fd, shadow_fd):
            os.close(descriptor)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True)
    parser.add_argument("--make-dirs", action="store_true")
    args = parser.parse_args(argv)
    if os.geteuid() != 0:
        raise SystemExit("helix-ci-shadow runs as root")
    with open(args.config) as handle:
        config = json.load(handle)
    if args.make_dirs:
        make_dirs(config)
        return 0
    with open(config["recipes"]) as handle:
        recipes = json.load(handle)
    line = tick(config, recipes)
    print(json.dumps(line) if line else "helix-ci-shadow: nothing queued", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
