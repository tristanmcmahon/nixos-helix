"""Phase 0 source observation. Only use an independently provisioned bare object store.

No candidate checkout, evaluation, hooks, rename heuristics or activation.
Repository config/alternates and Git executable are trusted provisioning inputs.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

OID = re.compile(r"[0-9a-f]{40}", re.ASCII)
# Explicit independent allowlist, not a general docs glob.
DOCS = frozenset({b"docs/architecture.md", b"docs/roadmap.md",
                  b"docs/operations.md", b"README.md", b"CHANGELOG.md"})
PROTECTED = (b"tests/", b"scripts/", b".github/", b"system/",
             b"hardware/", b"services/", b"config/", b"docs/autonomy-",
             b"docs/golden-", b"docs/survivability-")
REGULAR = ("100644",)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def collect(repo, baseline, candidate, *, git="/usr/bin/git"):
    if not all(isinstance(x, str) and OID.fullmatch(x) for x in (baseline, candidate)):
        raise ValueError("exact lowercase SHA-1 commit identities required")
    repo = Path(repo).resolve(strict=True)
    if not Path(git).is_absolute():
        raise ValueError("trusted absolute Git path required")
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_NO_REPLACE_OBJECTS": "1",
           "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"}

    def run(*args):
        return subprocess.run([git, "--no-replace-objects", "--no-optional-locks",
                               "--git-dir=" + str(repo), "-c", "core.hooksPath=/dev/null",
                               "-c", "core.fsmonitor=false", "-c", "protocol.allow=never",
                               *args], env=env, cwd="/", check=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=30).stdout

    if run("rev-parse", "--is-bare-repository").strip() != b"true":
        raise ValueError("trusted bare object store required")

    def snapshot(sha):
        if run("cat-file", "-t", sha).strip() != b"commit":
            raise ValueError("not a commit")
        tree = run("rev-parse", sha + "^{tree}").strip().decode("ascii")
        if not OID.fullmatch(tree):
            raise ValueError("unexpected tree identity")
        raw = run("ls-tree", "-r", "-z", "--full-tree", tree)
        if raw and not raw.endswith(b"\0"):
            raise ValueError("truncated tree")
        entries = {}
        for row in raw.split(b"\0")[:-1]:
            header, path = row.split(b"\t", 1)
            mode, kind, oid = header.decode("ascii").split(" ")
            if path in entries or not path or not OID.fullmatch(oid):
                raise ValueError("invalid tree record")
            entries[path] = {"mode": mode, "type": kind, "oid": oid}
        return tree, entries

    bt, before = snapshot(baseline)
    ct, after = snapshot(candidate)
    changes = []
    for path in sorted(before.keys() | after.keys()):
        old, new = before.get(path), after.get(path)
        if old == new:
            continue
        safe = all(x is None or (x["mode"] in REGULAR and x["type"] == "blob") for x in (old, new))
        if not safe or any(c < 32 or c >= 127 for c in path):
            effect = "DENY_NONREGULAR_OR_PATH"
        elif path.startswith(PROTECTED):
            effect = "DENY_PROTECTED_PATH"
        elif path in DOCS and old is not None and new is not None:
            effect = "DOCS_PROVISIONAL"
        else:
            effect = "UNKNOWN"
        changes.append({"path_b64": base64.b64encode(path).decode("ascii"),
                        "before": old, "after": new,
                        "operation": "add" if old is None else "delete" if new is None else "modify",
                        "source_class": effect})
    # A rename is deliberately represented as delete + add; neither side disappears.
    payload = {"version": 1, "baseline_sha": baseline, "candidate_sha": candidate,
               "baseline_tree": bt, "candidate_tree": ct, "changes": changes,
               "source_decision": "PROVISIONAL" if changes and all(
                   x["source_class"] == "DOCS_PROVISIONAL" for x in changes) else "DENY",
               "qualification": "UNQUALIFIED"}
    return {"observation": payload, "sha256": hashlib.sha256(canonical(payload)).hexdigest()}
