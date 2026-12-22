#!/usr/bin/env python3
"""Trusted unittest runner baked into the Helix CI guest image.

Usage (run by the supervisor as uid `ci`, with the image's interpreter and -I):
  test-runner.py collect START [TOP]   count discoverable tests, run nothing
  test-runner.py run START [TOP]       discover and run them (verbosity 2)

The runner is image code, so a candidate cannot replace it. It reports through
the pipe whose descriptor number is in HELIX_CI_REPORT_FD (the supervisor owns
the read end) with exactly one JSON line: {"collected": N} or
{"ran": N, "skipped": K, "successful": bool}. Collecting nothing, or a run in
which every test was skipped, exits 1. Test output goes to stderr as usual.

Honest limit: discovery imports candidate modules into this process, so a
hostile test can still patch the runner, write its own line to the report
pipe or exit early. The supervisor rejects a missing, malformed or duplicated report and
the host requires ran == collected, which catches accidents and naive
fixtures; it is not a defence against deliberately dishonest tests.
"""

import json
import os
import sys
import unittest

# Taken before any candidate module is imported, and kept out of the tests' environment.
REPORT_FD = int(os.environ.pop("HELIX_CI_REPORT_FD", "-1"))


def tests_in(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from tests_in(item)
        else:
            yield item


def report(record):
    channel = REPORT_FD
    os.write(channel, (json.dumps(record, sort_keys=True) + "\n").encode("ascii"))
    os.close(channel)


def main(argv):
    if len(argv) not in (3, 4) or argv[1] not in ("collect", "run"):
        print(__doc__, file=sys.stderr)
        return 2
    mode, start = argv[1], argv[2]
    top = argv[3] if len(argv) == 4 else None
    # The runner's own stdlib imports are done above. The checkout is appended
    # so its modules are importable; discovery then puts the top-level
    # directory first, which is why the supervisor refuses stdlib-shadowing
    # names there (stdlibShadowFree) before this process starts.
    sys.path.append(os.getcwd())
    suite = unittest.defaultTestLoader.discover(start, top_level_dir=top)
    if mode == "collect":
        tests = list(tests_in(suite))
        broken = [test for test in tests if test.id().startswith("unittest.loader.")]
        collected = len(tests) - len(broken)
        report({"collected": collected})
        return 1 if broken or collected == 0 else 0
    result = unittest.TextTestRunner(stream=sys.stderr, verbosity=2).run(suite)
    skipped = len(result.skipped)
    successful = result.wasSuccessful() and result.testsRun - skipped > 0
    report({"ran": result.testsRun, "skipped": skipped, "successful": successful})
    return 0 if successful else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
