"""Partial evaluated-effect observations and identity checks; never authorization.

The caller must provision an isolated evaluator and immutable source itself.
Comparing strings and hashes does not establish evaluator or source provenance.
"""
import hashlib
import json
import re

from closure_manifest import path_ok, unique_pairs
from source_manifest import canonical, OID

DIGEST = re.compile(r"[0-9a-f]{64}", re.ASCII)
SECTIONS = frozenset(("system_units", "user_units", "etc", "activation", "packages",
                      "boot", "storage", "network", "recovery"))
FIXED = {"packages": {"ordered"}, "boot": {"loader", "kernel"},
         "storage": {"filesystems", "swap"}, "network": {"firewall", "ssh"},
         "recovery": {"golden", "state_version"}}
MAX_BYTES = 32 * 1024 * 1024


def envelope(observation):
    return {"observation": observation, "sha256": hashlib.sha256(canonical(observation)).hexdigest()}


def digest_ok(value):
    return isinstance(value, str) and DIGEST.fullmatch(value) is not None


def parse_projection(raw, *, expected_drv, expected_output):
    if not isinstance(raw, bytes) or len(raw) > MAX_BYTES:
        raise ValueError("invalid or oversized projection")
    def invalid_constant(_):
        raise ValueError("nonfinite JSON number")
    obj = json.loads(raw, object_pairs_hook=unique_pairs, parse_constant=invalid_constant)
    if (not isinstance(obj, dict) or set(obj) != {"version", "derivation", "output", "sections"}
            or type(obj["version"]) is not int or obj["version"] != 1):
        raise ValueError("invalid projection shape")
    if (not path_ok(expected_drv) or not expected_drv.endswith(".drv")
            or not path_ok(expected_output) or expected_output.endswith(".drv")
            or obj["derivation"] != expected_drv or obj["output"] != expected_output):
        raise ValueError("production derivation/output identity mismatch")
    sections = obj["sections"]
    if not isinstance(sections, dict) or set(sections) != SECTIONS:
        raise ValueError("missing or unknown projection section")
    for name, values in sections.items():
        if not isinstance(values, dict) or (name in FIXED and set(values) != FIXED[name]):
            raise ValueError("invalid projection section")
        if not values and name in ("system_units", "etc", "activation"):
            raise ValueError("empty required projection section")
        if any(not isinstance(k, str) or not k or any(ord(c) < 32 for c in k)
               or not digest_ok(v) for k, v in values.items()):
            raise ValueError("invalid projection entry")
    return envelope(obj)


def compare(before, after):
    # Inputs must be parsed locally, never taken as signed or authoritative.
    b, a = before["observation"], after["observation"]
    changed = {}
    for section in sorted(SECTIONS):
        old, new = b["sections"][section], a["sections"][section]
        changed[section] = {
            "added": sorted(new.keys() - old.keys()),
            "removed": sorted(old.keys() - new.keys()),
            "modified": sorted(k for k in old.keys() & new.keys() if old[k] != new[k]),
        }
    return envelope({
        "version": 1, "baseline_projection_sha256": before["sha256"],
        "candidate_projection_sha256": after["sha256"], "changes": changed,
        "projected_values_equal": not any(v for section in changed.values() for v in section.values()),
        "derivation_equal": b["derivation"] == a["derivation"],
        "output_equal": b["output"] == a["output"],
        "coverage": "PARTIAL", "qualification": "UNQUALIFIED",
    })


def bind_observations(source, before, after, baseline_closure, candidate_closure,
                      *, expected_baseline, expected_candidate):
    """Cross-check internally collected records; never verify provenance/signatures."""
    for record in (source, before, after, baseline_closure, candidate_closure):
        if record != envelope(record["observation"]):
            raise ValueError("observation digest mismatch")
    s = source["observation"]
    if (not all(isinstance(x, str) and OID.fullmatch(x)
                for x in (expected_baseline, expected_candidate))
            or s["baseline_sha"] != expected_baseline or s["candidate_sha"] != expected_candidate):
        raise ValueError("source identity mismatch")
    for projection, closure in ((before, baseline_closure), (after, candidate_closure)):
        if projection["observation"]["output"] != closure["observation"]["root"]:
            raise ValueError("projection/realized closure root mismatch")
    delta = compare(before, after)
    return envelope({
        "version": 1,
        "source_sha256": source["sha256"],
        "baseline_projection_sha256": before["sha256"],
        "candidate_projection_sha256": after["sha256"],
        "baseline_closure_sha256": baseline_closure["sha256"],
        "candidate_closure_sha256": candidate_closure["sha256"],
        "projected_diff_sha256": delta["sha256"],
        "source_evaluation_provenance": "UNVERIFIED",
        "qualification": "UNQUALIFIED",
    })
