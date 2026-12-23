#!/usr/bin/env python3
"""Helix CI fetch, local-pack path (increment 2): verify a submitted input.

Runs as the helix-ci-fetch system user in a bounded unit (1G, 300 s,
LimitFSIZE=1G, no network), never as root and never as the owner. It treats
the submitted bytes as hostile (review B2, H1, H2):

- the framed bundle is unpacked into a fresh temporary bare repository with
  no system or global configuration, replace objects off, hooks and
  fsmonitor off and fsck on transfer; its refs land under a private
  namespace, so a bundled refs/replace/* is never honoured;
- the requested commit S must be present with its full history; T is the
  tree line of the raw commit object;
- W (the .github/workflows tree), the recipe's pinned runner blobs and its
  must-be-absent paths are read from the object database only; nothing is
  checked out and nothing from the candidate runs;
- sizes and entry counts are checked before the canonical bundle is written;
- the output is a canonical framed bundle of S's history alone, and facts
  the dispatcher records. Refusals here mean no VM: action_required.

The GitHub path (fetch by explicit refspec, credential helper on a pipe) is
increment 4. Repositories are identified by numeric id there, never by name.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import resource
import stat
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("helix_ci_pack", os.path.join(HERE, "helix-ci-pack.py"))
pack = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pack)

OID = re.compile(r"[0-9a-f]{40}")
RECIPE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
MAX_FRAMED = 16 + pack.MAX_BUNDLE + pack.BLOCK


def read_framed(path):
    """The bundle bytes inside a framed input, read without following links."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NOCTTY)
    with os.fdopen(descriptor, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FRAMED or info.st_size < 16:
            raise pack.Refused("the submitted input is not a regular file within its size bound")
        header = handle.read(16)
        if header[:8] != pack.INPUT_MAGIC:
            raise pack.Refused("the submitted input has no HXCIBNDL magic")
        (length,) = struct.unpack(">Q", header[8:16])
        if not 0 < length <= pack.MAX_BUNDLE or 16 + length > info.st_size:
            raise pack.Refused("the submitted input's length field is out of bounds")
        return handle.read(length)


def tree_entry(repo, sha, path, home):
    """(mode, type, oid) of one path in S's tree, or None when absent."""
    out = pack.git(["ls-tree", "-z", "--full-tree", sha, "--", path], repo, home)
    entries = [entry for entry in out.split(b"\0") if entry]
    for entry in entries:
        meta, name = entry.split(b"\t", 1)
        if name.decode("utf-8", "replace") == path:
            mode, kind, oid = meta.decode("ascii").split()
            return mode, kind, oid
    return None


def component_symlinks(repo, sha, path, home):
    """True when any leading component of `path` is a symlink in S's tree."""
    parts = path.split("/")
    for index in range(1, len(parts)):
        entry = tree_entry(repo, sha, "/".join(parts[:index]), home)
        if entry and entry[0] == "120000":
            return True
    return False


def check_recipe(repo, sha, recipe, home):
    """Host-side refusals before any VM: W, runner blobs, must-be-absent."""
    refusals = []
    workflows = tree_entry(repo, sha, ".github/workflows", home)
    workflows_tree = workflows[2] if workflows and workflows[1] == "tree" else None
    if workflows_tree not in recipe["reviewedWorkflowsTrees"]:
        refusals.append(f"workflows tree {workflows_tree} is not reviewed for this recipe")
    blobs = {}
    for path, pinned in sorted(recipe["reviewedRunnerBlobs"].items()):
        entry = tree_entry(repo, sha, path, home)
        blobs[path] = entry[2] if entry else None
        if (
            entry is None
            or entry[1] != "blob"
            or entry[0] not in ("100644", "100755")
            or entry[2] != pinned
            or component_symlinks(repo, sha, path, home)
        ):
            refusals.append(f"runner file {path} is not the reviewed blob")
    for path in recipe["mustBeAbsent"]:
        if tree_entry(repo, sha, path, home) is not None or component_symlinks(repo, sha, path, home):
            refusals.append(f"{path} must be absent")
    return workflows_tree, blobs, refusals


def verify(framed_path, sha, recipe, out_path, work):
    home = os.path.join(work, "home")
    os.mkdir(home)
    repo = os.path.join(work, "repo.git")
    bundle = os.path.join(work, "submitted.bundle")
    data = read_framed(framed_path)
    with open(bundle, "wb") as handle:
        handle.write(data)
    del data
    pack.git(["init", "--quiet", "--bare", repo], work, home, capture=False)
    pack.git(
        ["fetch", "--quiet", "--no-tags", "--no-write-fetch-head", bundle, "+refs/*:refs/helix-ci/bundle/*"],
        repo, home, capture=False, timeout=240,
    )  # fmt: skip
    os.unlink(bundle)
    if os.path.exists(os.path.join(repo, "shallow")):
        raise pack.Refused("the submitted history is shallow")
    try:
        kind = pack.git(["cat-file", "-t", sha], repo, home).decode().strip()
    except RuntimeError:
        kind = None
    if kind != "commit":
        raise pack.Refused("the submitted input does not contain the requested commit")
    tree = pack.raw_tree(repo, sha, home)
    pack.precheck(repo, sha, home)
    workflows_tree, blobs, refusals = check_recipe(repo, sha, recipe, home)
    facts = {
        "sha": sha,
        "tree": tree,
        "workflows_tree": workflows_tree,
        "runner_blobs": blobs,
        "refusals": refusals,
        "input_sha256": None,
        "input_bytes": 0,
    }
    if refusals:
        return facts
    pack.git(["update-ref", "refs/helix-ci/job", sha], repo, home)
    canonical = os.path.join(work, "canonical.bundle")
    pack.git(["bundle", "create", "--quiet", canonical, "refs/helix-ci/job"], repo, home, capture=False, timeout=240)
    facts["input_bytes"] = pack.frame(canonical, out_path, 0o640)
    digest = hashlib.sha256()
    with open(out_path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    facts["input_sha256"] = digest.hexdigest()
    return facts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--recipes", required=True, help="recipes.json from the image")
    parser.add_argument("--spool", required=True, help="the job's spool directory")
    args = parser.parse_args(argv)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with open(os.path.join(args.spool, "request.json"), "rb") as handle:
        request = json.loads(handle.read(4096))
    sha, name = request.get("sha"), request.get("recipe")
    if type(sha) is not str or not OID.fullmatch(sha) or type(name) is not str or not RECIPE.fullmatch(name):
        raise SystemExit("helix-ci-fetch: malformed request")
    with open(args.recipes) as handle:
        recipe = json.load(handle)[name]
    out_path = os.path.join(args.spool, "input.raw")
    facts_path = os.path.join(args.spool, "facts.json")
    with tempfile.TemporaryDirectory(prefix="helix-ci-fetch-") as work:
        try:
            facts = verify(os.path.join(args.spool, "submitted.raw"), sha, recipe, out_path, work)
        except pack.Refused as refusal:
            facts = {"sha": sha, "tree": None, "workflows_tree": None, "runner_blobs": {},
                     "refusals": [f"input refused: {refusal}"], "input_sha256": None, "input_bytes": 0}  # fmt: skip
    facts["recipe"] = name
    descriptor = os.open(facts_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o640)
    with os.fdopen(descriptor, "w") as handle:
        json.dump(facts, handle, sort_keys=True)
    print(json.dumps({"recipe": name, "sha": sha, "refusals": facts["refusals"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
