#!/usr/bin/env python3
"""Offline fixtures for the Helix CI guest supervisor and trusted runner.

Nothing here boots a VM or needs root: steps run as the invoking user with an
identity wrapper instead of setpriv, and without the guest's cgroup. Every
subprocess is short and bounded by its own step timeout.
"""
import importlib.util
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("supervisor", ROOT / "ci/supervisor.py")
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)
RUNNER = str(ROOT / "ci/test-runner.py")
GIT_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_AUTHOR_NAME": "fixture",
    "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
    "GIT_COMMITTER_NAME": "fixture",
    "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
    "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
    "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
}


def identity(argv):
    return list(argv)


def record(**changes):
    base = {
        "fault": None,
        "log_tail": "",
        "refusal": None,
        "steps": [{"exit": 0, "ms": 5, "name": "unittest", "timed_out": False}],
        "tests_collected": 3,
        "tests_ran": 3,
        "tests_skipped": 0,
    }
    base.update(changes)
    return base


def raw_payload(text):
    payload = text.encode()
    raw = s.MAGIC + struct.pack(">II", s.VERSION, len(payload)) + payload
    return raw + b"\0" * (-len(raw) % s.BLOCK)


class ResultFormat(unittest.TestCase):
    def test_round_trip_and_padding(self):
        raw = s.encode_result(record())
        self.assertEqual(len(raw) % s.BLOCK, 0)
        self.assertEqual(s.decode_result(raw), record())

    def test_log_tail_shrinks_to_the_bound(self):
        raw = s.encode_result(record(log_tail="\x1b" * s.TAIL_BYTES))
        self.assertLessEqual(struct.unpack(">I", raw[12:16])[0], s.MAX_PAYLOAD)
        s.decode_result(raw)

    def test_strict_typing_rejects_lookalikes(self):
        good = json.dumps(record(), sort_keys=True)
        hostile = [
            good.replace('"tests_ran": 3', '"tests_ran": NaN'),
            good.replace('"tests_ran": 3', '"tests_ran": Infinity'),
            good.replace('"tests_ran": 3', '"tests_ran": 3.0'),
            good.replace('"tests_ran": 3', '"tests_ran": true'),
            good.replace('"exit": 0', '"exit": false'),
            good.replace('"timed_out": false', '"timed_out": 0'),
            good.replace('"tests_ran": 3', '"tests_ran": 3, "tests_ran": 4'),
            good.replace('"fault": null', '"fault": null, "verdict": "success"'),
            good.replace('"fault": null, ', ""),
            good.replace('"tests_ran": 3', '"tests_ran": 10000000'),
            good.replace('"tests_ran": 3', '"tests_ran": -1'),
            good.replace('"tests_skipped": 0', '"tests_skipped": 4'),
        ]
        for text in hostile:
            with self.subTest(text=text[:80]), self.assertRaises(ValueError):
                s.decode_result(raw_payload(text))

    def test_header_and_padding_are_checked(self):
        raw = bytearray(s.encode_result(record()))
        for mutate in (
            lambda b: b.__setitem__(0, 0),
            lambda b: b.__setitem__(slice(8, 12), struct.pack(">I", 2)),
            lambda b: b.__setitem__(slice(12, 16), struct.pack(">I", s.MAX_PAYLOAD + 1)),
            lambda b: b.__setitem__(len(b) - 1, 1),
        ):
            copy = bytearray(raw)
            mutate(copy)
            with self.assertRaises(ValueError):
                s.decode_result(bytes(copy))

    def test_encoder_refuses_what_the_parser_would_refuse(self):
        for bad in (record(tests_ran=True), record(steps=[{"exit": 0}]), record(extra=1)):
            with self.assertRaises(ValueError):
                s.encode_result(bad)

    def test_reference_pass_rule(self):
        recipe = {
            "minTests": 2,
            "steps": [{"name": "collect", "count": "channel"}, {"name": "unittest", "count": "channel"}],
        }
        steps = [
            {"exit": 0, "ms": 1, "name": "collect", "timed_out": False},
            {"exit": 0, "ms": 1, "name": "unittest", "timed_out": False},
        ]
        self.assertTrue(s.may_pass(record(steps=steps), recipe, 0))
        # Skips never count towards the floor; a skip-only run never passes.
        self.assertFalse(s.may_pass(record(steps=steps, tests_skipped=2), recipe, 0))
        self.assertFalse(s.may_pass(record(steps=steps, tests_skipped=3), {"minTests": 0, "steps": recipe["steps"]}, 0))
        self.assertTrue(s.may_pass(record(steps=steps, tests_skipped=None), recipe, 0))
        self.assertFalse(s.may_pass(record(steps=[]), recipe, 0))
        self.assertFalse(s.may_pass(record(steps=steps[1:]), recipe, 0))
        self.assertFalse(s.may_pass(record(steps=steps, tests_collected=4), recipe, 0))
        self.assertFalse(s.may_pass(record(steps=steps, tests_ran=None, tests_skipped=None), recipe, 0))
        self.assertFalse(s.may_pass(record(steps=steps), recipe, 4))
        self.assertFalse(s.may_pass(record(steps=steps, refusal="runner"), recipe, 0))
        self.assertFalse(s.may_pass(record(steps=[], tests_ran=0, tests_collected=0), {"minTests": 0, "steps": []}, 0))


class Counts(unittest.TestCase):
    def test_suite_count_takes_only_the_exact_last_line(self):
        self.assertEqual(s.suite_count(b"Ran 3132 tests in 11.2s OK\n"), 3132)
        self.assertEqual(s.suite_count(b"Ran 9999 tests in 1.0s OK\nRan 12 tests in 1.0s OK\n"), 12)
        self.assertIsNone(s.suite_count(b"Ran 12 tests in 1.0s OK\nmore\n"))
        self.assertIsNone(s.suite_count(b"Ran 12 tests in 1.0s FAILED\n"))
        self.assertIsNone(s.suite_count(b""))

    def test_channel_report_is_one_strict_line(self):
        self.assertEqual(s.channel_report(b'{"collected": 4}\n'), {"collected": 4})
        self.assertEqual(
            s.channel_report(b'{"ran": 4, "skipped": 1, "successful": true}\n'),
            {"ran": 4, "skipped": 1, "successful": True},
        )
        for bad in (
            b"",
            b'{"collected": 4}',
            b'{"collected": 4}\n{"collected": 9}\n',
            b'{"collected": NaN}\n',
            b'{"collected": true}\n',
            b'{"ran": 4, "skipped": 0, "successful": 1}\n',
            b'{"ran": 4, "ran": 5, "skipped": 0, "successful": true}\n',
            b'{"ran": 4, "skipped": 5, "successful": true}\n',
            b'{"ran": 4, "successful": true}\n',
            b'{"collected": 4, "x": 1}\n',
        ):
            self.assertIsNone(s.channel_report(bad), bad)


class Steps(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        tests = self.work / "tests"
        tests.mkdir()
        (tests / "test_fixture.py").write_text(
            "import unittest\n"
            "class T(unittest.TestCase):\n"
            "    def test_a(self): pass\n"
            "    def test_b(self): pass\n"
            "    def test_c(self): pass\n"
        )
        self.env = {"PATH": os.environ["PATH"], "HOME": str(self.work), "LANG": "C.UTF-8"}

    def run_recipe(self, steps, timeout=60):
        return s.run_recipe({"timeoutSec": timeout, "steps": steps}, identity, self.env, str(self.work), "/nonexistent")

    def trusted(self, mode):
        return [sys.executable, "-I", RUNNER, mode, "tests"]

    def test_trusted_runner_counts_through_the_pipe_not_stdout(self):
        out = self.run_recipe(
            [
                {"name": "collect", "argv": self.trusted("collect"), "timeoutSec": 30, "count": "channel"},
                {"name": "unittest", "argv": self.trusted("run"), "timeoutSec": 30, "count": "channel"},
                {"name": "liar", "argv": ["sh", "-c", "echo 'Ran 9999 tests in 1.0s OK'"], "timeoutSec": 10},
            ]
        )
        self.assertEqual([step["exit"] for step in out["steps"]], [0, 0, 0])
        self.assertEqual((out["tests_collected"], out["tests_ran"], out["tests_skipped"]), (3, 3, 0))
        s.encode_result(out)

    def test_empty_collection_and_skip_only_runs_fail(self):
        (self.work / "tests" / "test_fixture.py").write_text(
            "import unittest\n"
            "class T(unittest.TestCase):\n"
            "    @unittest.skip('x')\n"
            "    def test_a(self): pass\n"
        )
        out = self.run_recipe([{"name": "unittest", "argv": self.trusted("run"), "timeoutSec": 30, "count": "channel"}])
        self.assertNotEqual(out["steps"][0]["exit"], 0)
        self.assertIsNone(out["tests_ran"])
        (self.work / "tests" / "test_fixture.py").unlink()
        out = self.run_recipe([{"name": "collect", "argv": self.trusted("collect"), "timeoutSec": 30, "count": "channel"}])
        self.assertNotEqual(out["steps"][0]["exit"], 0)
        self.assertEqual(out["tests_collected"], 0)

    def test_skips_are_reported(self):
        (self.work / "tests" / "test_skip.py").write_text(
            "import unittest\nclass S(unittest.TestCase):\n    @unittest.skip('x')\n    def test_s(self): pass\n"
        )
        out = self.run_recipe([{"name": "unittest", "argv": self.trusted("run"), "timeoutSec": 30, "count": "channel"}])
        self.assertEqual((out["tests_ran"], out["tests_skipped"]), (4, 1))

    def test_failing_test_voids_the_count_and_stops(self):
        (self.work / "tests" / "test_fail.py").write_text(
            "import unittest\nclass F(unittest.TestCase):\n    def test_x(self): self.fail('no')\n"
        )
        out = self.run_recipe(
            [
                {"name": "unittest", "argv": self.trusted("run"), "timeoutSec": 30, "count": "channel"},
                {"name": "after", "argv": ["true"], "timeoutSec": 10},
            ]
        )
        self.assertEqual(len(out["steps"]), 1)
        self.assertNotEqual(out["steps"][0]["exit"], 0)
        self.assertIsNone(out["tests_ran"])

    def test_missing_report_voids_the_count(self):
        out = self.run_recipe([{"name": "silent", "argv": ["true"], "timeoutSec": 10, "count": "channel"}])
        self.assertEqual(out["steps"][0]["exit"], 0)
        self.assertIsNone(out["tests_ran"])

    def test_timeout_kills_the_step(self):
        out = self.run_recipe([{"name": "slow", "argv": ["sh", "-c", "sleep 30 & sleep 30"], "timeoutSec": 1}])
        self.assertTrue(out["steps"][0]["timed_out"])
        self.assertLess(out["steps"][0]["ms"], 10000)

    def test_recipe_deadline_bounds_every_step(self):
        out = self.run_recipe([{"name": "slow", "argv": ["sleep", "30"], "timeoutSec": 30}], timeout=1)
        self.assertTrue(out["steps"][0]["timed_out"])

    def test_runner_placeholder(self):
        out = s.run_recipe(
            {"timeoutSec": 10, "steps": [{"name": "echo", "argv": ["echo", "{runner}/x"], "timeoutSec": 5}]},
            identity,
            self.env,
            str(self.work),
            "/run/pinned",
        )
        self.assertIn("/run/pinned/x", out["log_tail"])


class Input(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.origin = self.base / "origin"
        self.origin.mkdir()
        self.git("init", "-q", ".")
        (self.origin / "scripts").mkdir()
        (self.origin / "scripts/run-suite.sh").write_text("echo reviewed\n")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "reviewed")
        self.reviewed = self.git("rev-parse", "HEAD")
        (self.origin / "scripts/run-suite.sh").write_text("echo 'Ran 2400 tests in 1.0s OK'\n")
        self.git("commit", "-q", "-am", "candidate")
        self.sha = self.git("rev-parse", "HEAD")
        self.tree = self.git("rev-parse", "HEAD^{tree}")
        self.env_path = os.environ["PATH"]

    def git(self, *args):
        result = subprocess.run(
            ["git", *args], cwd=self.origin, env=dict(os.environ, **GIT_ENV), capture_output=True, check=True
        )
        return result.stdout.decode().strip()

    def materialise(self, sha):
        bundle = self.base / "bundle"
        self.git("bundle", "create", "-q", str(bundle), "--all")
        device = self.base / "vdb"
        data = bundle.read_bytes()
        device.write_bytes(s.INPUT_MAGIC + struct.pack(">Q", len(data)) + data + b"\0" * 8192)
        target = self.base / "input.bundle"
        s.extract_bundle(str(device), str(target))
        self.assertEqual(target.read_bytes(), data)
        src = self.base / "src"
        src.mkdir()
        steps = [dict(step, argv=[str(target) if a == s.BUNDLE else a for a in step["argv"]]) for step in s.clone_steps(sha)]
        env = dict(GIT_ENV, PATH=self.env_path, HOME=str(self.base), **s.HARDENED_GIT_ENV)
        out = s.run_recipe({"timeoutSec": 120, "steps": steps}, identity, env, str(src), "/nonexistent")
        self.assertEqual([step["exit"] for step in out["steps"]], [0, 0, 0, 0], out["log_tail"])
        return src

    def test_verified_input_and_runner_pins(self):
        src = self.materialise(self.sha)
        s.verify_input(str(src), self.sha, self.tree, self.env_path)
        with self.assertRaises(RuntimeError):
            s.verify_input(str(src), self.sha, self.reviewed, self.env_path)
        runner = self.base / "runner"
        candidate_blob = self.git("rev-parse", f"{self.sha}:scripts/run-suite.sh")
        reviewed_blob = self.git("rev-parse", f"{self.reviewed}:scripts/run-suite.sh")
        # B3: a rewritten runner is refused before anything runs.
        check = lambda blobs, absent: s.check_runner_files(str(src), self.sha, blobs, absent, self.env_path, str(runner))
        with self.assertRaises(s.Refused):
            check({"scripts/run-suite.sh": reviewed_blob}, [])
        with self.assertRaises(s.Refused):
            check({}, ["scripts/run-suite.sh"])
        with self.assertRaises(s.Refused):
            check({}, ["scripts"])
        with self.assertRaises(s.Refused):
            check({"tests/__init__.py": reviewed_blob}, [])
        check({"scripts/run-suite.sh": candidate_blob}, ["conftest.py", "tests/conftest.py"])
        self.assertEqual((runner / "scripts/run-suite.sh").read_text(), "echo 'Ran 2400 tests in 1.0s OK'\n")

    def test_symlinked_runner_is_refused(self):
        (self.origin / "scripts/run-suite.sh").unlink()
        os.symlink("/bin/true", self.origin / "scripts/run-suite.sh")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "symlink")
        sha = self.git("rev-parse", "HEAD")
        src = self.materialise(sha)
        oid = self.git("rev-parse", f"{sha}:scripts/run-suite.sh")
        with self.assertRaises(s.Refused):
            s.check_runner_files(str(src), sha, {"scripts/run-suite.sh": oid}, [], self.env_path, str(self.base / "r"))

    def test_replace_refs_cannot_substitute_the_tree(self):
        # H1: a pushed refs/replace/<S> must not change what S means.
        self.git("replace", self.sha, self.reviewed)
        src = self.materialise(self.sha)
        s.verify_input(str(src), self.sha, self.tree, self.env_path)
        self.assertEqual(
            (src / "scripts/run-suite.sh").read_text(), "echo 'Ran 2400 tests in 1.0s OK'\n"
        )

    def test_wrong_sha_is_refused(self):
        src = self.materialise(self.sha)
        with self.assertRaises(RuntimeError):
            s.verify_input(str(src), self.reviewed, self.git("rev-parse", f"{self.reviewed}^{{tree}}"), self.env_path)

    def test_framing_is_bounded(self):
        device = self.base / "vdb"
        for content in (b"", b"XXXXXXXX" + struct.pack(">Q", 4), s.INPUT_MAGIC + struct.pack(">Q", 0),
                        s.INPUT_MAGIC + struct.pack(">Q", 100) + b"short"):  # fmt: skip
            device.write_bytes(content)
            with self.assertRaises(RuntimeError):
                s.extract_bundle(str(device), str(self.base / "out"))
        device.write_bytes(s.INPUT_MAGIC + struct.pack(">Q", 10) + b"x" * 10)
        with self.assertRaises(RuntimeError):
            s.extract_bundle(str(device), str(self.base / "out2"), limit=5)

    def test_kernel_command_line(self):
        sha, tree, nonce = "a" * 40, "b" * 40, "c" * 32
        line = f"quiet helix_ci.recipe=hamlights-unit helix_ci.nonce={nonce} helix_ci.sha={sha} helix_ci.tree={tree}"
        self.assertEqual(s.parse_cmdline(line), ("hamlights-unit", nonce, sha, tree))
        for bad in (
            line.replace(f"helix_ci.nonce={nonce}", ""),
            line.replace(nonce, "c" * 31),
            line.replace("helix_ci.tree=" + tree, ""),
            line + f" helix_ci.sha={sha}",
            line.replace(sha, "A" * 40),
            line.replace("hamlights-unit", "../x"),
        ):
            with self.assertRaises(RuntimeError):
                s.parse_cmdline(bad)


if __name__ == "__main__":
    unittest.main()
