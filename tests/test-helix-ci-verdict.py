#!/usr/bin/env python3
"""Fixtures for the Helix CI host verdict (scripts/helix-ci-verdict.py; review M4, H1, H7, M8, M11).

Pure functions only: no process, VM or root. The record encoder is the guest
supervisor's own (ci/supervisor.py), so the host parser is tested against
what the guest really writes.
"""
import copy
import importlib.util
import json
from pathlib import Path
import struct
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


v = load("helix_ci_verdict", "scripts/helix-ci-verdict.py")
s = load("supervisor", "ci/supervisor.py")

NONCE = "0123456789abcdef0123456789abcdef"
SHA = "a" * 40
TREE = "b" * 40
RECIPE = {
    "steps": [{"name": "collect", "count": "channel"}, {"name": "unittest", "count": "channel"}, {"name": "compileall", "count": None}],
    "minTests": 50,
    "cpuFloorUsec": 15_000_000,
    "timeoutSec": 300,
}


def record(**changes):
    base = {
        "fault": None,
        "log_tail": "ok",
        "refusal": None,
        "steps": [
            {"name": "collect", "exit": 0, "ms": 10, "timed_out": False},
            {"name": "unittest", "exit": 0, "ms": 900, "timed_out": False},
            {"name": "compileall", "exit": 0, "ms": 50, "timed_out": False},
        ],
        "tests_collected": 61,
        "tests_ran": 61,
        "tests_skipped": 0,
    }
    base.update(changes)
    return base


def raw(text):
    payload = text.encode() if isinstance(text, str) else text
    data = v.MAGIC + struct.pack(">II", v.VERSION, len(payload)) + payload
    return data + b"\0" * (-len(data) % v.BLOCK)


def serial(*lines, ending="\n"):
    return "".join(line + ending for line in lines).encode()


GOOD_SERIAL = serial(f"HELIX-CI-BOOT {NONCE}", f"HELIX-CI-INPUT {NONCE} {SHA} {TREE}")


def facts(**changes):
    base = {
        "refusals": [],
        "properties_ok": True,
        "input_hash_ok": True,
        "cancelled": False,
        "reset_stopped": False,
        "unit_result": "success",
        "exit_status": 0,
        "cpu_usage_usec": 30_000_000,
        "serial": GOOD_SERIAL,
        "result_head": s.encode_result(record()),
        "result_size": v.RESULT_SIZE,
        "nonce": NONCE,
        "sha": SHA,
        "tree": TREE,
        "recipe": copy.deepcopy(RECIPE),
        "floor": 0,
    }
    base.update(changes)
    return base


class ParserCorpus(unittest.TestCase):
    def rejects(self, data, why=None):
        with self.assertRaises(v.Malformed) as caught:
            v.decode_result(data)
        if why:
            self.assertIn(why, str(caught.exception))

    def test_round_trips_the_guest_encoder(self):
        for item in (record(), record(tests_skipped=None), record(steps=[], tests_ran=None, tests_collected=None, tests_skipped=None, fault="x")):
            self.assertEqual(v.decode_result(s.encode_result(item)), item)

    def test_constants_and_floats(self):
        good = json.dumps(record(), sort_keys=True, separators=(",", ":"))
        for bad in ("NaN", "Infinity", "-Infinity"):
            self.rejects(raw(good.replace('"tests_ran":61', f'"tests_ran":{bad}')), "non-finite")
        # Floats are refused while parsing, not only by the later type checks.
        for bad in ("61.0", "6.1e1"):
            self.rejects(raw(good.replace('"tests_ran":61', f'"tests_ran":{bad}')), "float")

    def test_duplicate_keys(self):
        good = json.dumps(record(), sort_keys=True, separators=(",", ":"))
        self.rejects(raw(good.replace('{"fault":null', '{"fault":null,"fault":null', 1)), "duplicate")

    def test_bool_is_not_an_int_and_int_is_not_a_bool(self):
        self.rejects(raw(json.dumps(record(tests_ran=True))))
        steps = record()["steps"]
        steps[0]["exit"] = False
        self.rejects(raw(json.dumps(record(steps=steps))))
        steps = record()["steps"]
        steps[0]["timed_out"] = 0
        self.rejects(raw(json.dumps(record(steps=steps))))

    def test_bounds_and_keys(self):
        self.rejects(raw(json.dumps(record(tests_ran=10**7))))
        self.rejects(raw(json.dumps(record(tests_ran=-1))))
        self.rejects(raw(json.dumps(dict(record(), extra=1))))
        missing = record()
        del missing["log_tail"]
        self.rejects(raw(json.dumps(missing)))
        self.rejects(raw(json.dumps(record(tests_skipped=62))))

    def test_framing(self):
        good = s.encode_result(record())
        self.rejects(good[:15], "short")
        self.rejects(b"HELIXRUN" + b"\0" * 4088, "unfinished")
        self.rejects(b"\0" * 4096, "magic")
        self.rejects(good[:8] + struct.pack(">II", 2, 10) + good[16:], "header")
        self.rejects(good[:8] + struct.pack(">II", 1, 70000) + good[16:], "header")
        self.rejects(good[:8] + struct.pack(">II", 1, 0) + good[16:], "header")
        length = struct.unpack(">I", good[12:16])[0]
        # A lying length field: longer than the payload runs into padding or
        # beyond the bytes given; shorter cuts the JSON.
        self.rejects(good[:12] + struct.pack(">I", length + 5000) + good[16:])
        self.rejects(good[:12] + struct.pack(">I", length - 1) + good[16:])
        self.rejects(good[: 16 + length - 3], "truncated")
        tainted = bytearray(good)
        tainted[16 + length + 1] = 1
        self.rejects(bytes(tainted), "padding")

    def test_non_ascii_and_non_utf8(self):
        self.rejects(raw(b'{"fault":"\xff"}'), "non-ASCII")
        self.rejects(raw('{"fault":"é"}'.encode()), "non-ASCII")

    def test_oversized(self):
        self.rejects(raw(json.dumps(record(log_tail="x" * (48 * 1024 + 1)))))


class MarkerRule(unittest.TestCase):
    def test_good_with_lf_and_crlf(self):
        self.assertTrue(v.parse_markers(GOOD_SERIAL, NONCE, SHA, TREE)[0])
        crlf = serial(f"HELIX-CI-BOOT {NONCE}", f"HELIX-CI-INPUT {NONCE} {SHA} {TREE}", ending="\r\n")
        self.assertTrue(v.parse_markers(crlf, NONCE, SHA, TREE)[0])

    def test_failures(self):
        cases = {
            "missing input": serial(f"HELIX-CI-BOOT {NONCE}"),
            "missing boot": serial(f"HELIX-CI-INPUT {NONCE} {SHA} {TREE}"),
            "wrong nonce": serial(f"HELIX-CI-BOOT {NONCE}", f"HELIX-CI-INPUT {'f' * 32} {SHA} {TREE}"),
            "wrong boot nonce": serial(f"HELIX-CI-BOOT {'f' * 32}", f"HELIX-CI-INPUT {NONCE} {SHA} {TREE}"),
            "wrong sha": serial(f"HELIX-CI-BOOT {NONCE}", f"HELIX-CI-INPUT {NONCE} {'c' * 40} {TREE}"),
            "wrong tree": serial(f"HELIX-CI-BOOT {NONCE}", f"HELIX-CI-INPUT {NONCE} {SHA} {'c' * 40}"),
            "two inputs": GOOD_SERIAL + serial(f"HELIX-CI-INPUT {NONCE} {SHA} {TREE}"),
            "second banner": GOOD_SERIAL + serial(f"HELIX-CI-BOOT {NONCE}"),
            "second boot marker": GOOD_SERIAL + serial("HELIX-CI-SECOND-BOOT"),
            "trailing garbage": serial(f"HELIX-CI-BOOT {NONCE}", f"HELIX-CI-INPUT {NONCE} {SHA} {TREE} x"),
            "oversize": GOOD_SERIAL + b"x" * v.MAX_SERIAL,
        }
        for name, data in cases.items():
            with self.subTest(name):
                self.assertFalse(v.parse_markers(data, NONCE, SHA, TREE)[0])

    def test_first_boot_counts(self):
        self.assertEqual(v.parse_markers(GOOD_SERIAL, NONCE, SHA, TREE)[2], 1)


class Decide(unittest.TestCase):
    def conclusion(self, **changes):
        return v.decide(facts(**changes))[0]

    def test_success(self):
        self.assertEqual(self.conclusion(), "success")

    def test_host_refusals_and_checks(self):
        self.assertEqual(self.conclusion(refusals=["workflows tree x is not reviewed"]), "action_required")
        self.assertEqual(self.conclusion(properties_ok=False), "neutral")
        self.assertEqual(self.conclusion(input_hash_ok=False), "neutral")
        self.assertEqual(self.conclusion(cancelled=True), "cancelled")
        self.assertEqual(self.conclusion(reset_stopped=True), "neutral")
        self.assertEqual(self.conclusion(main_started=False), "neutral")
        self.assertIn("not admitted", v.decide(facts(main_started=False))[1])
        # Unknown (not reported) changes nothing.
        self.assertEqual(self.conclusion(main_started=None), "success")

    def test_markers_gate_success(self):
        self.assertEqual(self.conclusion(serial=serial(f"HELIX-CI-BOOT {NONCE}")), "neutral")
        self.assertEqual(self.conclusion(serial=GOOD_SERIAL + serial(f"HELIX-CI-BOOT {NONCE}")), "neutral")
        self.assertEqual(self.conclusion(nonce="f" * 32), "neutral")

    def test_timeout_and_cpu_floor(self):
        self.assertEqual(self.conclusion(unit_result="timeout", cpu_usage_usec=20_000_000), "timed_out")
        self.assertEqual(self.conclusion(unit_result="timeout", cpu_usage_usec=1_000), "neutral")
        self.assertEqual(self.conclusion(unit_result="timeout", cpu_usage_usec=None), "neutral")

    def test_vmm_failures(self):
        self.assertEqual(self.conclusion(unit_result="exit-code", exit_status=1), "neutral")
        self.assertEqual(self.conclusion(unit_result="signal", exit_status=None), "neutral")
        self.assertEqual(self.conclusion(unit_result="oom-kill"), "neutral")

    def test_result_disk(self):
        self.assertEqual(self.conclusion(result_size=4096), "neutral")
        self.assertEqual(self.conclusion(result_head=b"HELIXRUN" + b"\0" * 4088), "neutral")
        self.assertEqual(self.conclusion(result_head=b"QFI\xfb" + b"\0" * 4092), "neutral")

    def test_record_outcomes(self):
        self.assertEqual(self.conclusion(result_head=s.encode_result(record(fault="boom"))), "neutral")
        self.assertEqual(self.conclusion(result_head=s.encode_result(record(refusal="pin"))), "action_required")
        failed = record()
        failed["steps"][1]["exit"] = 1
        self.assertEqual(self.conclusion(result_head=s.encode_result(failed)), "failure")
        self.assertEqual(self.conclusion(result_head=s.encode_result(record(steps=[]))), "failure")
        reordered = record()
        reordered["steps"].reverse()
        self.assertEqual(self.conclusion(result_head=s.encode_result(reordered)), "failure")
        self.assertEqual(self.conclusion(result_head=s.encode_result(record(tests_collected=62))), "failure")
        skipped = record(tests_skipped=61)
        self.assertEqual(self.conclusion(result_head=s.encode_result(skipped)), "failure")
        below = record(tests_collected=20, tests_ran=20)
        self.assertEqual(self.conclusion(result_head=s.encode_result(below)), "action_required")
        self.assertEqual(self.conclusion(floor=100), "action_required")

    def test_guest_claims_are_ignored(self):
        # A record cannot carry an identity; the host's own S and T decide.
        self.assertNotIn("sha", v.RECORD_KEYS)
        self.assertEqual(self.conclusion(sha="c" * 40), "neutral")


class Sanitise(unittest.TestCase):
    def test_escape_and_control_bytes(self):
        text = v.sanitise(b"ok\x1b[31mRED\x1b[0m\x07\x00 \x1b]0;title\x07done\r\n\x9b2J")
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\x07", text)
        self.assertNotIn("\r", text)
        self.assertNotIn("\x9b", text)
        self.assertIn("RED", text)
        self.assertTrue(text.startswith("ok"))

    def test_bounded(self):
        self.assertEqual(len(v.sanitise(b"x" * 100000, 10)), 10)


if __name__ == "__main__":
    unittest.main()
