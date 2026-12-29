#!/usr/bin/env python3
"""Helix CI submit: the only root step of a local run (increment 2).

Run through sudo by helix-ci-run and helix-ci-activation-check. Root never
runs git and never reads a file the job wrote (review B2, H6). It:

1. refuses unless the platform's scratch image is mounted at
   /var/lib/helix-ci (nothing is ever written to the root disk);
2. creates scratch/<id> (helix-ci, 0750) and scratch/<id>/spool
   (helix-ci-fetch:helix-ci, setgid 2750) on that image; the platform's
   recovery removes anything left in scratch/ after a reboot or resume;
3. for a job, copies at most the input bound of bytes from **standard
   input** (so the caller's own permissions decide what can be read) into
   spool/submitted.raw, and writes spool/request.json;
4. starts helix-ci-fetch@<id> (jobs only) and then helix-ci-dispatch@<id>,
   both with --job-mode=fail and --wait;
5. copies the dispatcher's record (scratch/<id>/record.json, written by
   the trusted dispatcher, never by a job) to results/<id>.json, prints it
   and removes scratch/<id>.

With --github --repo-id ID (increment 4, shadow mode; the shadow service
uses it), step 3 instead starts helix-ci-github-fetch@<id>, which downloads
the commit from the enrolled repository into spool/download/ (its own
directory), and root copies at most the input bound of those bytes, opened
without following links, into spool/submitted.raw. From there the run is
the same as a local one: the no-network verifier treats the bytes as hostile.

Usage:
  helix-ci-submit job --recipe NAME --sha SHA < framed-input
  helix-ci-submit job --recipe NAME --sha SHA --github --repo-id ID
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
import stat
import subprocess
import sys

CONFIG = "@config@"
OID = re.compile(r"[0-9a-f]{40}")
JOB_ID = re.compile(r"[0-9a-f]{32}")
MAX_INPUT = 16 + 512 * 1024 * 1024 + 4096


def copy_stdin(descriptor, limit=MAX_INPUT, source=0):
    total = 0
    while True:
        chunk = os.read(source, 1 << 20)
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
    parser.add_argument("--github", action="store_true")
    parser.add_argument("--repo-id", type=int)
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
    if args.github:
        if args.mode != "job" or not args.repo_id or recipes[args.recipe].get("repoId") != args.repo_id:
            raise SystemExit("helix-ci-submit: --github needs a job whose recipe is enrolled for --repo-id")
    elif args.mode == "job" and sys.stdin.isatty():
        raise SystemExit("helix-ci-submit job reads the framed input from standard input")

    scratch, results = config["scratch"], config["results"]
    if not os.path.ismount(os.path.dirname(scratch)):
        raise SystemExit("helix-ci-submit: the Helix CI scratch image is not mounted (see helix-cistore-image and the platform)")
    for directory, mode in ((scratch, 0o711), (results, 0o755)):
        try:
            os.mkdir(directory, mode)  # normally made by the platform's recovery
        except FileExistsError:
            pass
        info = os.lstat(directory)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0:
            raise SystemExit(f"helix-ci-submit: {directory} is not a root-owned directory")
    job_id = secrets.token_hex(16)
    job_root = os.path.join(scratch, job_id)
    spool = os.path.join(job_root, "spool")
    ci_uid = pwd.getpwnam("helix-ci").pw_uid
    fetch_uid = pwd.getpwnam("helix-ci-fetch").pw_uid
    ci_gid = grp.getgrnam("helix-ci").gr_gid
    os.mkdir(job_root, 0o700)
    os.mkdir(spool, 0o700)
    os.chown(spool, fetch_uid, ci_gid)
    # setgid: what helix-ci-fetch writes here is group helix-ci, so the
    # dispatcher can read it and nobody else can.
    os.chmod(spool, 0o2750)
    os.chown(job_root, ci_uid, ci_gid)
    os.chmod(job_root, 0o750)
    try:
        request = {"mode": args.mode, "recipe": args.recipe, "sha": args.sha, "instance": args.instance}
        if args.github:
            request["repo_id"] = args.repo_id
        descriptor = os.open(os.path.join(spool, "request.json"), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o444)
        with os.fdopen(descriptor, "w") as handle:
            json.dump(request, handle)
        systemctl = config["systemctl"]
        if args.mode == "job":
            source = 0
            if args.github:
                github_uid = pwd.getpwnam("helix-ci-github").pw_uid
                download = os.path.join(spool, "download")
                os.mkdir(download, 0o700)
                os.chown(download, github_uid, ci_gid)
                print(f"helix-ci-submit: job {job_id}: downloading {args.sha} from repository {args.repo_id}", file=sys.stderr, flush=True)
                subprocess.run([systemctl, "start", "--wait", "--job-mode=fail", f"helix-ci-github-fetch@{job_id}.service"], check=False)
                try:
                    source = os.open(os.path.join(download, "submitted.raw"), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                    if not stat.S_ISREG(os.fstat(source).st_mode):
                        raise FileNotFoundError("not a regular file")
                except OSError:
                    print(json.dumps({"id": job_id, "mode": args.mode, "conclusion": "neutral", "pass": False,
                                      "reason": "the download wrote no input (see journalctl -u helix-ci-github-fetch@" + job_id + ")"}))  # fmt: skip
                    return 1
            descriptor = os.open(os.path.join(spool, "submitted.raw"), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o440)
            try:
                size = copy_stdin(descriptor, source=source)
                os.fchown(descriptor, fetch_uid, ci_gid)
            finally:
                os.close(descriptor)
                if source:
                    os.close(source)
            print(f"helix-ci-submit: job {job_id}: {size} bytes; verifying the input", file=sys.stderr, flush=True)
            subprocess.run([systemctl, "start", "--wait", "--job-mode=fail", f"helix-ci-fetch@{job_id}.service"], check=False)
        print(f"helix-ci-submit: {args.mode} {job_id}: dispatching", file=sys.stderr, flush=True)
        subprocess.run([systemctl, "start", "--wait", "--job-mode=fail", f"helix-ci-dispatch@{job_id}.service"], check=False)
        record_path = os.path.join(job_root, "record.json")
        try:
            descriptor = os.open(record_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                os.close(descriptor)
                raise FileNotFoundError(record_path)
        except FileNotFoundError:
            print(json.dumps({"id": job_id, "mode": args.mode, "conclusion": "neutral", "pass": False,
                              "reason": "the dispatcher wrote no record (see journalctl -u helix-ci-dispatch@" + job_id + ")"}))  # fmt: skip
            return 1
        with os.fdopen(descriptor) as handle:
            text = handle.read(4 * 1024 * 1024)
        record = json.loads(text)
        out = os.open(os.path.join(results, f"{job_id}.json"), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        with os.fdopen(out, "w") as handle:
            handle.write(text)
        print(text)
        return 0 if record.get("conclusion") in ("success", "match") or record.get("pass") is True else 1
    finally:
        shutil.rmtree(job_root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
