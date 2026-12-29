#!/usr/bin/env python3
"""Fail when a recognised test is neither run by a Helix check nor accounted for.

A green check that never executes a test is no evidence (Operation Mass Adoption, owner decision M2, 2026-12-23). Before this guard,
tests/test-inference-lease.py and tests/test_issue_234_feature.py were in the repository but named by no check. A test is accounted for
when one of the following holds:

* a runner file names its path (scripts/checks/*.sh, or a workflow under .github/workflows);
* it matches a glob that static.sh runs as a glob (the factory's tests/test_issue_*_feature.py);
* tests/test-coverage-exclusions.txt lists it as ``path | where | reason``. ``where`` is either a file that must name the path or its directory
  (for example the release-only system build, or a workflow that discovers the directory), or ``-`` for a file that only looks like a test.

Vendored trees are tested in their own repositories. Reads tracked files only, with no network.
"""
from __future__ import annotations

import fnmatch
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
RECOGNISED = re.compile(r"(^|/)(test[-_][^/]*\.(py|sh|cjs|js)|[^/]*-guard\.sh)$")
RUNNERS = ("scripts/check.sh", "scripts/checks/*.sh", ".github/workflows/*.yml")
GLOBS = ("tests/test_issue_*_feature.py",)
EXCLUSIONS = "tests/test-coverage-exclusions.txt"


def tracked():
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], check=True, capture_output=True).stdout
    return [p for p in out.decode().split("\0") if p]


def main():
    files = tracked()
    runner_text = "\n".join((ROOT / f).read_text(encoding="utf-8") for f in files if any(fnmatch.fnmatch(f, r) for r in RUNNERS))
    excluded, problems = {}, []
    for n, line in enumerate((ROOT / EXCLUSIONS).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = [x.strip() for x in line.split("|")]
        if len(parts) != 3 or not all(parts):
            problems.append("%s:%d: expected 'path | where | reason'" % (EXCLUSIONS, n))
            continue
        path, where, _reason = parts
        text = (ROOT / where).read_text(encoding="utf-8") if where != "-" else ""
        if where != "-" and path not in text and str(pathlib.PurePosixPath(path).parent) not in text:   # a discover over its directory counts
            problems.append("%s:%d: %s does not name %s" % (EXCLUSIONS, n, where, path))
        excluded[path] = where
    for glob in GLOBS:
        if glob not in runner_text:
            problems.append("scripts/checks/static.sh no longer runs %s as a glob" % glob)
    for f in files:
        if f.startswith("vendor/") or not RECOGNISED.search(f):
            continue
        if f in runner_text or any(fnmatch.fnmatch(f, g) for g in GLOBS) or f in excluded:
            continue
        problems.append("%s is a test that no check runs; run it from scripts/checks/static.sh or list it in %s with its reason" % (f, EXCLUSIONS))
    for path in excluded:
        if path not in files:
            problems.append("%s lists %s, which is not a tracked file" % (EXCLUSIONS, path))
    for p in problems:
        print(p, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
