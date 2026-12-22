#!/usr/bin/env python3
"""Helix CI submit: the only root step of a local run (increment 2).

Run through sudo by helix-ci-run and helix-ci-activation-check. Root never
runs git and never reads a file the job wrote (review B2, H6). It:

1. creates a fresh spool directory /var/lib/helix-ci/spool/<id>, owned by
   helix-ci-fetch with group helix-ci;
2. for a job, copies at most the input bound of bytes from **standard
   input** (so the caller's own permissions decide what can be read) into
   submitted.raw, and writes request.json;
3. starts helix-ci-fetch@<id> (jobs only) and then helix-ci-dispatch@<id>,
   both with --job-mode=fail and --wait;
4. prints the dispatcher's record and removes the spool directory.

Usage:
  helix-ci-submit job --recipe NAME --sha SHA < framed-input
  helix-ci-submit posture --recipe NAME
  helix-ci-submit guest-probe
  helix-ci-submit properties --recipe NAME [--instance ID]
"""

from __future__ import annotations

import argparse
import grp
import json
import os
import pwd
import re
import secrets
import shutil
import subprocess
import sys

CONFIG = "@config@"
OID = re.compile(r"[0-9a-f]{40}")
JOB_ID = re.compile(r"[0-9a-f]{32}")
MAX_INPUT = 16 + 512 * 1024 * 1024 + 4096


def copy_stdin(descriptor, limit=MAX_INPUT):
    total = 0
    while True:
        chunk = os.read(0, 1 << 20)
        if not chunk:
            return total
        total += len(chunk)
        if total > limit:
            raise SystemExit("helix-ci-submit: the input exceeds its bound")
        os.write(descriptor, chunk)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Submit a local Helix CI run (root).")
    parser.add_argument("mode", choices=["job", "posture", "guest-probe", "properties"])
    parser.add_argument("--recipe")
    parser.add_argument("--sha")
    parser.add_argument("--instance")
    args = parser.parse_args(argv)
    if os.geteuid() != 0:
        raise SystemExit("helix-ci-submit must run as root (sudo)")
    with open(CONFIG) as handle:
        config = json.load(handle)
    with open(config["recipes"]) as handle:
        recipes = json.load(handle)
    if args.mode != "guest-probe" and args.recipe not in recipes:
        raise SystemExit(f"helix-ci-submit: unknown recipe; known: {', '.join(sorted(recipes))}")
    if args.mode == "job" and not (args.sha and OID.fullmatch(args.sha)):
        raise SystemExit("helix-ci-submit: --sha must be a full commit id")
    if args.instance is not None and not JOB_ID.fullmatch(args.instance):
        raise SystemExit("helix-ci-submit: --instance must be 32 lowercase hex")
    if args.mode == "job" and sys.stdin.isatty():
        raise SystemExit("helix-ci-submit job reads the framed input from standard input")

    job_id = secrets.token_hex(16)
    spool = os.path.join(config["spool"], job_id)
    fetch_uid = pwd.getpwnam("helix-ci-fetch").pw_uid
    ci_gid = grp.getgrnam("helix-ci").gr_gid
    os.mkdir(spool, 0o750)
    os.chown(spool, fetch_uid, ci_gid)
    # setgid: what helix-ci-fetch writes here is group helix-ci, so the
    # dispatcher can read it and nobody else can.
    os.chmod(spool, 0o2750)
    try:
        request = {"mode": args.mode, "recipe": args.recipe, "sha": args.sha, "instance": args.instance}
        descriptor = os.open(os.path.join(spool, "request.json"), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o444)
        with os.fdopen(descriptor, "w") as handle:
            json.dump(request, handle)
        systemctl = config["systemctl"]
        if args.mode == "job":
            descriptor = os.open(os.path.join(spool, "submitted.raw"), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o440)
            try:
                size = copy_stdin(descriptor)
                os.fchown(descriptor, fetch_uid, ci_gid)
            finally:
                os.close(descriptor)
            print(f"helix-ci-submit: job {job_id}: {size} bytes; verifying the input", file=sys.stderr, flush=True)
            subprocess.run([systemctl, "start", "--wait", "--job-mode=fail", f"helix-ci-fetch@{job_id}.service"], check=False)
        print(f"helix-ci-submit: {args.mode} {job_id}: dispatching", file=sys.stderr, flush=True)
        subprocess.run([systemctl, "start", "--wait", "--job-mode=fail", f"helix-ci-dispatch@{job_id}.service"], check=False)
        record_path = os.path.join(config["results"], f"{job_id}.json")
        try:
            descriptor = os.open(record_path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            print(json.dumps({"id": job_id, "mode": args.mode, "conclusion": "neutral", "pass": False,
                              "reason": "the dispatcher wrote no record (see journalctl -u helix-ci-dispatch@" + job_id + ")"}))  # fmt: skip
            return 1
        with os.fdopen(descriptor) as handle:
            text = handle.read(4 * 1024 * 1024)
        print(text)
        record = json.loads(text)
        return 0 if record.get("conclusion") in ("success", "match") or record.get("pass") is True else 1
    finally:
        shutil.rmtree(spool, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
