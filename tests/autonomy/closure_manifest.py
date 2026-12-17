"""P0.3a: read-only observations of realized Nix store closure metadata.

Trusted executable, store/daemon and collector environment are prerequisites.
This is not a byte-integrity check, proof of build provenance or authorization.
No candidate activation, Nix expression evaluation, builds or substitutions.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess

from source_manifest import canonical

STORE = re.compile(r"/nix/store/[0-9abcdfghijklmnpqrsvwxyz]{32}-[A-Za-z0-9+._?=-]+", re.ASCII)
BASE32 = re.compile(r"sha256:[0-9abcdfghijklmnpqrsvwxyz]{52}", re.ASCII)
MAX_BYTES = 64 * 1024 * 1024


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def path_ok(value):
    return isinstance(value, str) and STORE.fullmatch(value) is not None


def nar_hash_ok(value):
    if not isinstance(value, str):
        return False
    if BASE32.fullmatch(value):
        return value[7] in "01"
    if value.startswith("sha256-"):
        try:
            raw = base64.b64decode(value[7:], validate=True)
            return len(raw) == 32 and base64.b64encode(raw).decode("ascii") == value[7:]
        except ValueError:
            return False
    return False


def parse_manifest(raw, root):
    if not path_ok(root) or not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
        raise ValueError("invalid root or oversized observation")
    def invalid_constant(_):
        raise ValueError("nonfinite JSON number")
    data = json.loads(raw, object_pairs_hook=unique_pairs, parse_constant=invalid_constant)
    # Nix releases emit either a list of records or a map keyed by store path.
    if isinstance(data, list):
        rows = [(r.get("path"), r) for r in data if isinstance(r, dict)]
        if len(rows) != len(data):
            raise ValueError("non-object closure record")
    elif isinstance(data, dict):
        rows = list(data.items())
    else:
        raise ValueError("invalid closure observation")
    entries = {}
    for path, info in rows:
        if not path_ok(path) or path in entries or not isinstance(info, dict):
            raise ValueError("invalid or duplicate store path")
        if "path" in info and info["path"] != path:
            raise ValueError("path identity mismatch")
        refs = info.get("references")
        size = info.get("narSize")
        digest = info.get("narHash")
        if (not nar_hash_ok(digest) or type(size) is not int or size <= 0
                or not isinstance(refs, list) or any(not path_ok(r) for r in refs)
                or len(set(refs)) != len(refs)):
            raise ValueError("incomplete or invalid NAR metadata")
        entries[path] = {"nar_hash": digest, "nar_size": size, "references": sorted(refs)}
    # Require an exact, closed reachable graph. Self references are legitimate.
    seen, pending = set(), [root]
    while pending:
        path = pending.pop()
        if path in seen:
            continue
        if path not in entries:
            raise ValueError("missing root or transitive reference")
        seen.add(path)
        pending.extend(entries[path]["references"])
    if seen != set(entries):
        raise ValueError("unreachable entries in recursive closure")
    observation = {"version": 1, "root": root, "entries": entries,
                   "nar_size_sum": sum(r["nar_size"] for r in entries.values())}
    return {"observation": observation, "sha256": hashlib.sha256(canonical(observation)).hexdigest()}


def collect(root, *, nix, store="daemon"):
    if not path_ok(root) or not Path(nix).is_absolute() or store not in ("daemon", "local"):
        raise ValueError("exact store root, trusted absolute Nix path and local store required")
    # The executable, its runtime and daemon are provided by the trusted side.
    # Do not inherit NIX_CONFIG, NIX_PATH, NIX_REMOTE, HOME or candidate PATH.
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": "/nonexistent",
           "XDG_CONFIG_HOME": "/nonexistent"}
    args = [nix, "--extra-experimental-features", "nix-command",
            "--offline", "--store", store, "path-info", "--json", "--recursive", root]
    result = subprocess.run(args, env=env, cwd="/", check=True, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=120)
    return parse_manifest(result.stdout, root)


def compare(before, after):
    # Input must come from this collector; digest alone authenticates nothing.
    b, a = before["observation"], after["observation"]
    bp, ap = b["entries"], a["entries"]
    inconsistent = sorted(p for p in bp.keys() & ap.keys() if bp[p] != ap[p])
    observation = {"version": 1, "baseline_root": b["root"], "candidate_root": a["root"],
                   "baseline_manifest_sha256": before["sha256"],
                   "candidate_manifest_sha256": after["sha256"],
                   "added": sorted(ap.keys() - bp.keys()), "removed": sorted(bp.keys() - ap.keys()),
                   "inconsistent_shared_paths": inconsistent,
                   "nar_size_delta": a["nar_size_sum"] - b["nar_size_sum"],
                   "closure_metadata_equal": b == a and not inconsistent,
                   "qualification": "UNQUALIFIED"}
    return {"observation": observation, "sha256": hashlib.sha256(canonical(observation)).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nix", required=True, help="trusted absolute executable")
    parser.add_argument("--store", choices=("daemon", "local"), default="daemon")
    parser.add_argument("baseline")
    parser.add_argument("candidate")
    args = parser.parse_args()
    b = collect(args.baseline, nix=args.nix, store=args.store)
    a = collect(args.candidate, nix=args.nix, store=args.store)
    print(canonical({"baseline": b, "candidate": a, "comparison": compare(b, a)}).decode("ascii"))


if __name__ == "__main__":
    main()
