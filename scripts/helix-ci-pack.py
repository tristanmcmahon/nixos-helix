#!/usr/bin/env python3
"""Build a Helix CI input from a local repository, unprivileged (increment 2).

Run as the invoking user, inside a bounded scope (helix-ci-run does this:
MemoryMax=1G, MemorySwapMax=0, RuntimeMaxSec=120). Review B2 and H2:

- the source repository is never used as a working tree: git only runs
  upload-pack against it (`clone --no-local --bare`), which is the path git
  serves to untrusted clients, so the source's hooks, fsmonitor, filters,
  diff drivers and aliases never run;
- every git call has no system or global configuration, replace objects off,
  hooks and fsmonitor off, and fsck on transfer;
- nothing is checked out; T is read from the raw commit object;
- blob sizes and entry counts are checked from the tree listing before the
  bundle is written, and every file this process writes is size-limited by
  RLIMIT_FSIZE.

Output: the framed bundle of ci/result-format.md (magic HXCIBNDL, a u64
length, a git bundle of the commit's full history, zero padding to 4 KiB),
and one JSON line on stdout: {"sha", "tree", "bytes"}.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import resource
import shutil
import struct
import subprocess
import sys
import tempfile

INPUT_MAGIC = b"HXCIBNDL"
MAX_BUNDLE = 512 * 1024 * 1024
MAX_TREE_BYTES = 512 * 1024 * 1024
MAX_BLOB = 64 * 1024 * 1024
MAX_ENTRIES = 50_000
BLOCK = 4096
OID = re.compile(r"[0-9a-f]{40}")
HARDENED_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_NO_REPLACE_OBJECTS": "1",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_ATTR_NOSYSTEM": "1",
    "GIT_NO_LAZY_FETCH": "1",
    "LC_ALL": "C",
}
HARDENED = [
    "-c", "core.useReplaceRefs=false",
    "-c", "core.hooksPath=/dev/null",
    "-c", "core.fsmonitor=false",
    "-c", "core.attributesFile=/dev/null",
    "-c", "protocol.allow=never",
    "-c", "protocol.file.allow=always",
    "-c", "transfer.fsckObjects=true",
    "-c", "fetch.fsckObjects=true",
    "-c", "pack.windowMemory=256m",
    "-c", "core.bigFileThreshold=16m",
    "-c", "submodule.recurse=false",
]  # fmt: skip


class Refused(Exception):
    """The input is outside the bounds; nothing was written."""


def git(args, cwd, home, capture=True, timeout=90):
    env = dict(HARDENED_ENV, HOME=home, PATH=os.environ.get("PATH", "/usr/bin:/bin"))
    proc = subprocess.run(
        ["git", *HARDENED, *args],
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed: {proc.stderr.decode('utf-8', 'replace')[-500:]}")
    return proc.stdout if capture else b""


def raw_tree(repo, sha, home):
    """T from the first line of the raw commit object (never rev-parse)."""
    body = git(["cat-file", "commit", sha], repo, home)
    first = body.split(b"\n", 1)[0].decode("ascii", "replace")
    if not first.startswith("tree ") or not OID.fullmatch(first[5:]):
        raise RuntimeError("the commit object has no well-formed tree line")
    return first[5:]


def precheck(repo, sha, home):
    """Sizes and counts from the tree listing, before anything is written."""
    listing = git(["ls-tree", "-r", "-l", "-z", "--full-tree", sha], repo, home)
    total = entries = 0
    for entry in listing.split(b"\0"):
        if not entry:
            continue
        entries += 1
        meta = entry.split(b"\t", 1)[0].split()
        if len(meta) != 4:
            raise Refused("malformed tree listing")
        mode, kind, _oid, size = meta
        if kind == b"commit":
            raise Refused("the tree contains a submodule (gitlink)")
        if kind == b"blob":
            blob = int(size)
            if blob > MAX_BLOB:
                raise Refused(f"a blob is {blob} bytes (limit {MAX_BLOB})")
            total += blob
        if entries > MAX_ENTRIES:
            raise Refused(f"more than {MAX_ENTRIES} tree entries")
        if total > MAX_TREE_BYTES:
            raise Refused(f"the tree holds more than {MAX_TREE_BYTES} bytes")
        del mode
    if entries == 0:
        raise Refused("the tree is empty")
    return entries, total


def frame(bundle_path, out_path, mode=0o600):
    """Write magic, length and bundle, zero-padded to BLOCK; return its size."""
    length = os.path.getsize(bundle_path)
    if not 0 < length <= MAX_BUNDLE:
        raise Refused(f"the bundle is {length} bytes (limit {MAX_BUNDLE})")
    descriptor = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(descriptor, "wb") as out, open(bundle_path, "rb") as source:
        out.write(INPUT_MAGIC + struct.pack(">Q", length))
        shutil.copyfileobj(source, out, 1 << 20)
        written = 16 + length
        out.write(b"\0" * (-written % BLOCK))
        written += -written % BLOCK
    return written


def build(source, rev, out_path, work):
    home = os.path.join(work, "home")
    os.mkdir(home)
    repo = os.path.join(work, "repo.git")
    # --no-local: never hard-link or copy the source's object directory; the
    # objects arrive through pack transfer, checked by fsck.
    git(["clone", "--quiet", "--no-local", "--bare", "--no-tags", "--", os.path.abspath(source), repo], work, home, capture=False, timeout=110)
    if os.path.exists(os.path.join(repo, "shallow")):
        raise Refused("the source repository is shallow; the guest needs the full history")
    sha = git(["rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}"], repo, home).decode().strip()
    if not OID.fullmatch(sha):
        raise RuntimeError("rev-parse returned no commit id")
    tree = raw_tree(repo, sha, home)
    precheck(repo, sha, home)
    git(["update-ref", "refs/helix-ci/job", sha], repo, home)
    bundle = os.path.join(work, "input.bundle")
    git(["bundle", "create", "--quiet", bundle, "refs/helix-ci/job"], repo, home, capture=False, timeout=110)
    size = frame(bundle, out_path)
    return {"sha": sha, "tree": tree, "bytes": size}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tree", required=True, help="a local git repository")
    parser.add_argument("--rev", default="HEAD", help="the commit to pack (default HEAD)")
    parser.add_argument("--out", required=True, help="the framed input to create (must not exist)")
    args = parser.parse_args(argv)
    if args.rev.startswith("-"):
        parser.error("--rev must not start with '-'")
    # Every file written below, by this process or git, is bounded.
    limit = MAX_BUNDLE + 64 * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with tempfile.TemporaryDirectory(prefix="helix-ci-pack-") as work:
        try:
            facts = build(args.tree, args.rev, args.out, work)
        except Refused as refusal:
            print(f"helix-ci-pack: refused: {refusal}", file=sys.stderr)
            return 3
    print(json.dumps(facts, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
