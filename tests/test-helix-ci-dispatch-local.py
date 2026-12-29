#!/usr/bin/env python3
"""Offline fixtures for the Helix CI local path (increment 2).

Covers the unprivileged pack builder (B2, H1, H2), the fetch verifier and
the dispatcher (H6, M5, M8, H7) without root, units or VMs: systemd is a
fake that plays the part of a VMM by writing the job's files. Every git
call is short and bounded; size limits are exercised by lowering the module
constants, never by writing large files.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pack = load("helix_ci_pack", "scripts/helix-ci-pack.py")
fetch = load("helix_ci_fetch", "scripts/helix-ci-fetch.py")
dispatch = load("helix_ci_dispatch", "scripts/helix-ci-dispatch.py")
supervisor = load("supervisor", "ci/supervisor.py")

GIT_ENV = dict(
    os.environ,
    GIT_CONFIG_NOSYSTEM="1",
    GIT_CONFIG_GLOBAL="/dev/null",
    GIT_AUTHOR_NAME="fixture",
    GIT_AUTHOR_EMAIL="fixture@example.invalid",
    GIT_COMMITTER_NAME="fixture",
    GIT_COMMITTER_EMAIL="fixture@example.invalid",
    GIT_AUTHOR_DATE="2026-01-01T00:00:00Z",
    GIT_COMMITTER_DATE="2026-01-01T00:00:00Z",
)


def sh(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, env=GIT_ENV, check=True, capture_output=True, timeout=60).stdout.decode().strip()


def make_repo(root, files):
    repo = os.path.join(root, "src")
    os.makedirs(repo)
    sh("init", "--quiet", "-b", "main", ".", cwd=repo)
    for path, content in files.items():
        full = os.path.join(repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as handle:
            handle.write(content)
    sh("add", "-A", cwd=repo)
    sh("commit", "--quiet", "-m", "fixture", cwd=repo)
    return repo


FILES = {
    ".github/workflows/test.yml": "on: push\n",
    "tests/test_x.py": "import unittest\n",
    "README.md": "fixture\n",
}


class PackBuilder(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = self.dir.name

    def tearDown(self):
        self.dir.cleanup()

    def pack(self, repo, rev="HEAD"):
        out = os.path.join(self.root, f"input-{secrets.token_hex(4)}.raw")
        with tempfile.TemporaryDirectory() as work:
            return pack.build(repo, rev, out, work), out

    def test_frame_and_raw_tree(self):
        repo = make_repo(self.root, FILES)
        facts, out = self.pack(repo)
        self.assertEqual(facts["sha"], sh("rev-parse", "HEAD", cwd=repo))
        self.assertEqual(facts["tree"], sh("rev-parse", "HEAD^{tree}", cwd=repo))
        data = Path(out).read_bytes()
        self.assertEqual(data[:8], b"HXCIBNDL")
        self.assertEqual(len(data) % 4096, 0)
        length = int.from_bytes(data[8:16], "big")
        self.assertTrue(data[16 : 16 + length].startswith(b"# v2 git bundle") or data[16 : 16 + length].startswith(b"# v3 git bundle"))
        self.assertFalse(any(data[16 + length :]))
        self.assertEqual(os.stat(out).st_mode & 0o777, 0o600)

    def test_hostile_source_configuration_never_runs(self):
        repo = make_repo(self.root, dict(FILES, **{".gitattributes": "* filter=evil diff=evil\n"}))
        marker = os.path.join(self.root, "PWNED")
        hook = f"#!/bin/sh\ntouch {marker}\n"
        for name in ("post-checkout", "pre-push", "post-merge", "reference-transaction", "pre-auto-gc"):
            path = os.path.join(repo, ".git", "hooks", name)
            with open(path, "w") as handle:
                handle.write(hook)
            os.chmod(path, 0o755)
        for key, value in (
            ("core.fsmonitor", f"touch {marker}; echo"),
            ("core.hooksPath", os.path.join(repo, ".git", "hooks")),
            ("filter.evil.smudge", f"touch {marker}; cat"),
            ("filter.evil.clean", f"touch {marker}; cat"),
            ("filter.evil.process", f"touch {marker}"),
            ("diff.evil.textconv", f"touch {marker}; cat"),
            ("diff.external", f"touch {marker}"),
            ("core.sshCommand", f"touch {marker}"),
            ("core.pager", f"touch {marker}"),
            ("uploadpack.packObjectsHook", f"touch {marker};"),
            ("alias.cat-file", f"!touch {marker}"),
        ):
            sh("config", key, value, cwd=repo)
        facts, _ = self.pack(repo)
        self.assertFalse(os.path.exists(marker), "the source's git configuration ran a command")
        self.assertEqual(facts["sha"], sh("rev-parse", "HEAD", cwd=repo))

    def test_replace_refs_do_not_change_the_tree(self):
        repo = make_repo(self.root, FILES)
        real = sh("rev-parse", "HEAD", cwd=repo)
        real_tree = sh("rev-parse", "HEAD^{tree}", cwd=repo)
        with open(os.path.join(repo, "README.md"), "w") as handle:
            handle.write("substituted\n")
        sh("add", "-A", cwd=repo)
        sh("commit", "--quiet", "-m", "other", cwd=repo)
        other = sh("rev-parse", "HEAD", cwd=repo)
        sh("reset", "--quiet", "--hard", real, cwd=repo)
        sh("replace", real, other, cwd=repo)
        self.assertNotEqual(sh("rev-parse", "HEAD^{tree}", cwd=repo), real_tree)  # git honours it by default
        facts, _ = self.pack(repo)
        self.assertEqual((facts["sha"], facts["tree"]), (real, real_tree))

    def test_hardened_git_ignores_replace_refs_in_place(self):
        # Clone and fetch never import refs/replace (a bare clone copies
        # branches and tags; fetch uses a private namespace). This checks
        # the second line of defence on its own: the hardened git reads the
        # real commit even in a repository that carries a replace ref.
        repo = make_repo(self.root, FILES)
        real, real_tree = sh("rev-parse", "HEAD", cwd=repo), sh("rev-parse", "HEAD^{tree}", cwd=repo)
        with open(os.path.join(repo, "README.md"), "w") as handle:
            handle.write("substituted\n")
        sh("commit", "--quiet", "-am", "other", cwd=repo)
        other = sh("rev-parse", "HEAD", cwd=repo)
        sh("replace", real, other, cwd=repo)
        with tempfile.TemporaryDirectory() as home:
            self.assertEqual(pack.raw_tree(repo, real, home), real_tree)

    def test_bounds_refuse_before_writing(self):
        repo = make_repo(self.root, dict(FILES, **{"big.bin": "x" * 5000}))
        out = os.path.join(self.root, "never.raw")
        for constant, value, why in (("MAX_BLOB", 4096, "blob"), ("MAX_TREE_BYTES", 1000, "bytes"), ("MAX_ENTRIES", 2, "entries")):
            with self.subTest(constant), mock.patch.object(pack, constant, value), tempfile.TemporaryDirectory() as work:
                with self.assertRaises(pack.Refused) as caught:
                    pack.build(repo, "HEAD", out, work)
                self.assertIn(why, str(caught.exception))
                self.assertFalse(os.path.exists(out))

    def test_submodules_and_shallow_sources_are_refused(self):
        repo = make_repo(self.root, FILES)
        sh("update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},vendored", cwd=repo)
        sh("commit", "--quiet", "-m", "gitlink", cwd=repo)
        with self.assertRaises(pack.Refused):
            self.pack(repo)
        shallow = os.path.join(self.root, "shallow")
        sh("clone", "--quiet", "--depth", "1", f"file://{repo}", shallow, cwd=self.root)
        with self.assertRaises(pack.Refused):
            self.pack(shallow, "HEAD~0")

    def test_rev_cannot_be_an_option(self):
        with self.assertRaises(SystemExit):
            pack.main(["--tree", self.root, "--rev", "--upload-pack=touch x", "--out", os.path.join(self.root, "o")])


class FetchVerifier(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = self.dir.name
        self.repo = make_repo(self.root, FILES)
        self.sha = sh("rev-parse", "HEAD", cwd=self.repo)
        self.workflows = sh("rev-parse", "HEAD:.github/workflows", cwd=self.repo)
        self.recipe = {
            "reviewedWorkflowsTrees": [self.workflows],
            "reviewedRunnerBlobs": {"tests/test_x.py": sh("rev-parse", "HEAD:tests/test_x.py", cwd=self.repo)},
            "mustBeAbsent": ["conftest.py", "tests/conftest.py"],
        }
        _, self.framed = PackBuilder.pack(self, self.repo)

    def tearDown(self):
        self.dir.cleanup()

    def verify(self, recipe=None, framed=None, sha=None):
        out = os.path.join(self.root, f"canonical-{secrets.token_hex(4)}.raw")
        with tempfile.TemporaryDirectory() as work:
            return fetch.verify(framed or self.framed, sha or self.sha, recipe or self.recipe, out, work), out

    def test_accepts_and_rewrites_canonically(self):
        facts, out = self.verify()
        self.assertEqual(facts["refusals"], [])
        self.assertEqual(facts["tree"], sh("rev-parse", "HEAD^{tree}", cwd=self.repo))
        self.assertEqual(facts["workflows_tree"], self.workflows)
        self.assertEqual(facts["input_sha256"], hashlib.sha256(Path(out).read_bytes()).hexdigest())
        self.assertEqual(os.stat(out).st_mode & 0o777, 0o640)

    def test_unreviewed_workflows_runner_and_present_files_refuse(self):
        for change, needle in (
            ({"reviewedWorkflowsTrees": ["0" * 40]}, "workflows tree"),
            ({"reviewedRunnerBlobs": {"tests/test_x.py": "0" * 40}}, "runner file"),
            ({"reviewedRunnerBlobs": {"tests/absent.py": "0" * 40}}, "runner file"),
            ({"mustBeAbsent": ["README.md"]}, "must be absent"),
        ):
            with self.subTest(needle):
                facts, out = self.verify(dict(self.recipe, **change))
                self.assertTrue(any(needle in item for item in facts["refusals"]), facts["refusals"])
                self.assertFalse(os.path.exists(out))

    def test_symlinked_runner_component_refuses(self):
        os.symlink("tests", os.path.join(self.repo, "lib"))
        sh("add", "-A", cwd=self.repo)
        sh("commit", "--quiet", "-m", "link", cwd=self.repo)
        sha = sh("rev-parse", "HEAD", cwd=self.repo)
        _, framed = PackBuilder.pack(self, self.repo)
        recipe = dict(self.recipe, mustBeAbsent=["lib/conftest.py"], reviewedRunnerBlobs={})
        facts, _ = self.verify(recipe, framed, sha)
        self.assertTrue(any("must be absent" in item for item in facts["refusals"]))

    def test_framing_and_missing_commit(self):
        bad = os.path.join(self.root, "bad.raw")
        Path(bad).write_bytes(b"NOTMAGIC" + b"\0" * 4088)
        with self.assertRaises(fetch.pack.Refused):
            self.verify(framed=bad)
        lying = os.path.join(self.root, "lying.raw")
        data = Path(self.framed).read_bytes()
        Path(lying).write_bytes(data[:8] + (10**12).to_bytes(8, "big") + data[16:])
        with self.assertRaises(fetch.pack.Refused):
            self.verify(framed=lying)
        link = os.path.join(self.root, "link.raw")
        os.symlink(self.framed, link)
        with self.assertRaises(OSError):
            self.verify(framed=link)
        with self.assertRaises(fetch.pack.Refused):
            self.verify(sha="1" * 40)

    def test_bundled_replace_ref_is_ignored(self):
        real_tree = sh("rev-parse", "HEAD^{tree}", cwd=self.repo)
        with open(os.path.join(self.repo, "README.md"), "w") as handle:
            handle.write("substituted\n")
        sh("add", "-A", cwd=self.repo)
        sh("commit", "--quiet", "-m", "other", cwd=self.repo)
        other = sh("rev-parse", "HEAD", cwd=self.repo)
        sh("reset", "--quiet", "--hard", self.sha, cwd=self.repo)
        sh("replace", self.sha, other, cwd=self.repo)
        sh("update-ref", "refs/heads/other", other, cwd=self.repo)
        bundle = os.path.join(self.root, "hostile.bundle")
        sh("bundle", "create", "--quiet", bundle, "--all", cwd=self.repo)
        framed = os.path.join(self.root, "hostile.raw")
        pack.frame(bundle, framed)
        facts, _ = self.verify(framed=framed)
        self.assertEqual(facts["tree"], real_tree)


class FakeVMM:
    """Fake systemd: `start` plays a VMM against the job's bound files."""

    def __init__(self, files_ref, behaviour, shown=None):
        self.files_ref = files_ref
        self.behaviour = behaviour
        self.state = "inactive"
        self.result = "success"
        self.status = 0
        self.stopped = False
        self.shown = shown or {}
        self.polls = 0
        self.main_start = "0"
        self.admit_template = "helix-ci-admit@"
        self.admit_state = "inactive"
        self.admit_shows = 0
        self.reset = []

    def reset_failed(self, unit):
        self.reset.append(unit)

    def show(self, unit, props=None):
        if unit.startswith(self.admit_template):
            self.admit_shows += 1
            return {"ActiveState": self.admit_state, "Result": "exit-code" if self.admit_state == "failed" else "success"}
        if props and "ActiveState" in props:
            self.polls += 1
            if self.state == "active" and self.polls >= 2 and not self.behaviour.get("hang"):
                self.state = "failed" if self.result != "success" else "inactive"
            return {"ActiveState": self.state, "Result": self.result, "ExecMainStatus": str(self.status),
                    "CPUUsageNSec": str(self.behaviour.get("cpu_nsec", 60 * 10**9)), "MemoryPeak": "1000",
                    "ExecMainStartTimestampMonotonic": self.main_start}  # fmt: skip
        return dict(self.shown)

    def start(self, unit):
        if self.behaviour.get("admission_refused"):
            # helix-ci-admit@ failed: the job's start fails on the dependency,
            # so the job unit never activates.
            self.admit_state = "failed"
            return
        if self.behaviour.get("not_admitted"):
            # A unit condition skipped the start: activating, then inactive
            # with Result=success, and the main process never ran.
            self.state = "active"
            return
        self.main_start = "123456789"
        files = self.files_ref[0]
        nonce, sha, tree = os.pread(files.fds["args"], 200, 0).decode().split()
        markers = self.behaviour.get("serial", [f"HELIX-CI-BOOT {nonce}", f"HELIX-CI-INPUT {nonce} {sha} {tree}"])
        os.pwrite(files.fds["serial.log"], "".join(line.replace("{nonce}", nonce) + "\n" for line in markers).encode(), 0)
        os.pwrite(files.fds["console.log"], b"\x1b[31mguest output\x1b[0m\n", 0)
        os.pwrite(files.fds["result.raw"], self.behaviour.get("result", supervisor.encode_result(GOOD_RECORD)), 0)
        self.result = self.behaviour.get("unit_result", "success")
        self.status = self.behaviour.get("status", 0)
        self.state = "active"

    def stop(self, unit):
        self.stopped = True
        self.state = "failed"
        self.result = "signal"


GOOD_RECORD = {
    "fault": None, "log_tail": "", "refusal": None,
    "steps": [{"name": "collect", "exit": 0, "ms": 1, "timed_out": False}, {"name": "unittest", "exit": 0, "ms": 1, "timed_out": False}],
    "tests_collected": 60, "tests_ran": 60, "tests_skipped": 0,
}  # fmt: skip
RECIPES = {
    "unit-b": {
        "digest": "d" * 64, "repoId": 1, "minTests": 50, "cpuFloorUsec": 15_000_000, "timeoutSec": 30,
        "steps": [{"name": "collect", "count": "channel"}, {"name": "unittest", "count": "channel"}],
    }
}  # fmt: skip
EXPECTED = {"MemoryMax": {"kind": "eq", "value": "4831838208"}, "RuntimeMaxUSec": {"kind": "usec", "value": 330 * 10**6}}
GOOD_SHOW = {"MemoryMax": "4831838208", "RuntimeMaxUSec": "5min 30s"}


class Dispatcher(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        root = self.dir.name
        self.config = {
            "scratch": os.path.join(root, "scratch"), "results": os.path.join(root, "results"),
            "gamingPath": os.path.join(root, "gaming"), "bootMarginSec": 300, "images": {"job": "/img", "probe": "/probe"},
            "units": {"job": {"unit-b": "helix-ci-job-unit-b@"}, "probe": {"unit-b": "helix-ci-job-probe-unit-b@"},
                      "guestprobe": "helix-ci-job-guestprobe@"},
            "expected": {"helix-ci-job-unit-b@": EXPECTED, "helix-ci-job-probe-unit-b@": EXPECTED},
        }  # fmt: skip
        for key in ("scratch", "results"):
            os.mkdir(self.config[key])
        self.job_id = secrets.token_hex(16)
        self.make_job_root()

    def make_job_root(self):
        """What helix-ci-submit creates: scratch/<id> and scratch/<id>/spool."""
        self.job_root = os.path.join(self.config["scratch"], self.job_id)
        os.mkdir(self.job_root, 0o750)
        self.spool = os.path.join(self.job_root, "spool")
        os.mkdir(self.spool)
        self.sha, self.tree = "a" * 40, "b" * 40
        data = b"HXCIBNDL" + b"\0" * 4088
        Path(self.spool, "input.raw").write_bytes(data)
        self.facts = {"sha": self.sha, "tree": self.tree, "recipe": "unit-b", "refusals": [], "workflows_tree": "c" * 40,
                      "runner_blobs": {}, "input_sha256": hashlib.sha256(data).hexdigest(), "input_bytes": len(data)}  # fmt: skip
        self.write_facts()
        self.files_ref = [None]
        original = dispatch.JobFiles.__init__
        ref = self.files_ref

        def capture(instance, *args):
            original(instance, *args)
            ref[0] = instance

        patcher = mock.patch.object(dispatch.JobFiles, "__init__", capture)
        patcher.start()
        self.addCleanup(patcher.stop)
        sleeper = mock.patch.object(dispatch.time, "sleep", lambda seconds: None)
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def tearDown(self):
        self.dir.cleanup()

    def write_facts(self):
        Path(self.spool, "facts.json").write_text(json.dumps(self.facts))

    def run_job(self, behaviour=None, shown=GOOD_SHOW):
        fake = FakeVMM(self.files_ref, behaviour or {}, shown)
        request = {"mode": "job", "recipe": "unit-b", "sha": self.sha}
        record = dispatch.run_job(fake, self.config, self.job_id, request, RECIPES)
        self.assertFalse(os.path.exists(os.path.join(self.job_root, "job")), "job files must be removed")
        return record, fake

    def test_success_and_sanitised_log(self):
        record, _ = self.run_job()
        self.assertEqual(record["conclusion"], "success", record)
        self.assertEqual(record["tests_ran"], 60)
        self.assertNotIn("\x1b", record["log_tail"])
        self.assertEqual(record["repo_id"], 1)

    def test_job_files_are_dispatcher_owned_and_exact(self):
        seen = {}

        class Recorder(FakeVMM):
            def start(inner, unit):
                files = self.files_ref[0]
                seen["dir_mode"] = os.stat(files.path).st_mode & 0o777
                seen["modes"] = {name: os.fstat(fd).st_mode & 0o777 for name, fd in files.fds.items()}
                seen["result_size"] = os.fstat(files.fds["result.raw"]).st_size
                FakeVMM.start(inner, unit)

        fake = Recorder(self.files_ref, {}, GOOD_SHOW)
        dispatch.run_job(fake, self.config, self.job_id, {"mode": "job", "recipe": "unit-b", "sha": self.sha}, RECIPES)
        self.assertEqual(seen["dir_mode"], 0o700)
        self.assertEqual(seen["result_size"], 64 * 1024 * 1024)
        self.assertEqual(seen["modes"]["input.raw"], 0o444)
        self.assertEqual(seen["modes"]["args"], 0o444)
        self.assertEqual(seen["modes"]["result.raw"], 0o666)

    def test_existing_or_symlinked_job_files_are_refused(self):
        os.mkdir(os.path.join(self.job_root, "job"))
        with self.assertRaises(FileExistsError):
            dispatch.run_job(FakeVMM(self.files_ref, {}, GOOD_SHOW), self.config, self.job_id,
                             {"mode": "job", "recipe": "unit-b", "sha": self.sha}, RECIPES)  # fmt: skip
        os.rmdir(os.path.join(self.job_root, "job"))
        files = dispatch.JobFiles(self.config["scratch"], self.job_id)
        os.symlink("/etc/passwd", os.path.join(files.path, "result.raw"))
        with self.assertRaises(FileExistsError):
            files.create("result.raw", 0o666, 10)
        os.unlink(os.path.join(files.path, "result.raw"))
        files.remove()

    def test_result_disk_replaced_or_resized(self):
        class Swap(FakeVMM):
            def start(inner, unit):
                FakeVMM.start(inner, unit)
                files = self.files_ref[0]
                os.ftruncate(files.fds["result.raw"], 4096)

        fake = Swap(self.files_ref, {}, GOOD_SHOW)
        record = dispatch.run_job(fake, self.config, self.job_id, {"mode": "job", "recipe": "unit-b", "sha": self.sha}, RECIPES)
        self.assertEqual(record["conclusion"], "neutral")
        self.assertIn("64 MiB", record["reason"])
        with self.assertRaises(dispatch.Refusal):
            with tempfile.TemporaryDirectory() as other:
                os.mkfifo(os.path.join(other, "fifo"))
                descriptor = os.open(os.path.join(other, "fifo"), os.O_RDONLY | os.O_NONBLOCK)
                try:
                    dispatch.checked_regular(descriptor)
                finally:
                    os.close(descriptor)

    def test_bound_file_swapped_before_launch_is_refused(self):
        original = dispatch.JobFiles.verify_binds

        def swap_then_verify(files):
            os.unlink("result.raw", dir_fd=files.dir_fd)
            descriptor = os.open("result.raw", os.O_WRONLY | os.O_CREAT, 0o666, dir_fd=files.dir_fd)
            os.close(descriptor)
            original(files)

        with mock.patch.object(dispatch.JobFiles, "verify_binds", swap_then_verify):
            with self.assertRaises(dispatch.Refusal):
                self.run_job()

    def test_input_changed_between_record_and_launch(self):
        original = dispatch.JobFiles.rehash_input
        with mock.patch.object(dispatch.JobFiles, "rehash_input", lambda inner: "0" * 64):
            record, fake = self.run_job()
        self.assertEqual(record["conclusion"], "neutral")
        self.assertEqual(fake.polls, 0, "the VMM must not start")
        del original
        self.facts["input_sha256"] = "1" * 64
        self.write_facts()
        record, _ = self.run_job()
        self.assertEqual(record["conclusion"], "neutral")

    def test_skipped_start_is_named(self):
        record, _ = self.run_job({"not_admitted": True})
        self.assertEqual(record["conclusion"], "neutral")
        self.assertIn("not admitted", record["reason"])
        self.assertIs(record["main_started"], False)
        self.assertIs(record["admission_refused"], False)

    def test_admission_refusal_is_named_promptly(self):
        record, fake = self.run_job({"admission_refused": True})
        self.assertEqual(record["conclusion"], "neutral")
        self.assertIn("helix-ci-admit refused", record["reason"])
        self.assertIs(record["admission_refused"], True)
        # Seen on the first poll, not after the 30 s no-start fallback.
        self.assertEqual(fake.admit_shows, 1)
        self.assertEqual(len(fake.reset), 1)
        # One admission per job unit: `<template prefix>:<instance>`.
        self.assertRegex(fake.reset[0], r"^helix-ci-admit@helix-ci-job-unit-b:[^:@]+\.service$")

    def test_admitted_job_never_resets_its_admission(self):
        record, fake = self.run_job()
        self.assertEqual(fake.reset, [])
        self.assertIs(record["admission_refused"], False)

    def test_started_job_is_marked_started(self):
        record, _ = self.run_job()
        self.assertIs(record["main_started"], True)

    def test_property_mismatch_refuses_without_starting(self):
        record, fake = self.run_job(shown={"MemoryMax": "8589934592", "RuntimeMaxUSec": "5min 30s"})
        self.assertEqual(record["conclusion"], "neutral")
        self.assertEqual(fake.polls, 0)
        self.assertTrue(record["property_problems"])

    def test_second_boot_stops_the_vmm(self):
        record, fake = self.run_job({"serial": ["HELIX-CI-BOOT {nonce}", "HELIX-CI-BOOT {nonce}"], "hang": True})
        self.assertTrue(fake.stopped)
        self.assertEqual(record["conclusion"], "neutral")

    def test_gaming_cancels(self):
        Path(self.config["gamingPath"]).touch()
        record, fake = self.run_job({"hang": True})
        self.assertTrue(fake.stopped)
        self.assertEqual(record["conclusion"], "cancelled")

    def test_timeout_and_cpu_floor(self):
        record, _ = self.run_job({"unit_result": "timeout", "status": 0, "cpu_nsec": 60 * 10**9})
        self.assertEqual(record["conclusion"], "timed_out")
        record_low, _ = self.run_job_fresh({"unit_result": "timeout", "status": 0, "cpu_nsec": 10**6})
        self.assertEqual(record_low["conclusion"], "neutral")

    def run_job_fresh(self, behaviour):
        old = self.job_root
        self.job_id = secrets.token_hex(16)
        self.job_root = os.path.join(self.config["scratch"], self.job_id)
        os.rename(old, self.job_root)
        self.spool = os.path.join(self.job_root, "spool")
        return self.run_job(behaviour)

    def test_host_refusals_never_launch(self):
        self.facts["refusals"] = ["workflows tree x is not reviewed for this recipe"]
        self.write_facts()
        record, fake = self.run_job()
        self.assertEqual(record["conclusion"], "action_required")
        self.assertEqual(fake.polls, 0)

    def test_missing_or_mismatched_facts(self):
        self.facts["sha"] = "f" * 40
        self.write_facts()
        record, _ = self.run_job()
        self.assertEqual(record["conclusion"], "neutral")
        os.unlink(os.path.join(self.spool, "facts.json"))
        os.symlink("/etc/passwd", os.path.join(self.spool, "facts.json"))
        record, _ = self.run_job()
        self.assertEqual(record["conclusion"], "neutral")

    def test_forged_record_cannot_name_another_commit(self):
        record, _ = self.run_job({"serial": ["HELIX-CI-BOOT {nonce}", f"HELIX-CI-INPUT {{nonce}} {'e' * 40} {self.tree}"]})
        self.assertEqual(record["conclusion"], "neutral")
        self.assertEqual(record["sha"], self.sha)


class Properties(unittest.TestCase):
    def test_timespans(self):
        for text, usec in (("20min", 1200 * 10**6), ("5min 30s", 330 * 10**6), ("4s", 4 * 10**6), ("1h 5min", 3900 * 10**6), ("500ms", 500000)):
            self.assertEqual(dispatch.parse_timespan(text), usec)
        self.assertIsNone(dispatch.parse_timespan("infinity"))
        with self.assertRaises(ValueError):
            dispatch.parse_timespan("20 parsecs")

    def test_kinds(self):
        expected = {
            "MemoryMax": {"kind": "eq", "value": "1"},
            "DeviceAllow": {"kind": "device-allow", "value": "/dev/kvm rw"},
            "IPAddressDeny": {"kind": "deny-all", "value": "any"},
            "RootDirectory": {"kind": "nonempty", "value": ""},
            "RuntimeMaxUSec": {"kind": "usec", "value": 10**6},
        }
        good = {"MemoryMax": "1", "DeviceAllow": "/dev/kvm rw\n/dev/null rw", "IPAddressDeny": "0.0.0.0/0 ::/0", "RootDirectory": "/r", "RuntimeMaxUSec": "1s"}
        self.assertEqual(dispatch.property_mismatches(good, expected), [])
        for key, bad in (("MemoryMax", "2"), ("DeviceAllow", "/dev/kvm rw\n/dev/vhost-net rw"), ("DeviceAllow", "/dev/null rw"),
                         ("IPAddressDeny", ""), ("RootDirectory", ""), ("RuntimeMaxUSec", "infinity")):  # fmt: skip
            with self.subTest(key=key, bad=bad):
                self.assertTrue(dispatch.property_mismatches(dict(good, **{key: bad}), expected))
        missing = dict(good)
        del missing["MemoryMax"]
        self.assertTrue(dispatch.property_mismatches(missing, expected))

    def test_systemd_262_reports(self):
        # Copied from `systemctl show` on Helix (systemd 262.2), 2026-12-23: the
        # activation check failed on these three before the rules matched them.
        rules = {
            "DeviceAllow": {"kind": "device-allow", "value": "/dev/kvm rw"},
            "PrivateTmp": {"kind": "eq", "value": "yes"},
            "PrivateTmpEx": {"kind": "eq", "value": "disconnected"},
        }
        shown = dispatch.parse_show("DeviceAllow=char-rtc r\nDeviceAllow=/dev/kvm rw\nPrivateTmp=yes\nPrivateTmpEx=disconnected\n")
        self.assertEqual(dispatch.property_mismatches(shown, rules), [])
        # The RTC entry is accepted read-only and nothing wider.
        for bad in ("char-rtc rw\n/dev/kvm rw", "char-rtc rwm\n/dev/kvm rw", "char-rtc r\nchar-input r\n/dev/kvm rw", "char-rtc r"):
            with self.subTest(bad=bad):
                self.assertTrue(dispatch.property_mismatches(dict(shown, DeviceAllow=bad), rules))
        for bad in ("yes", "no", "true"):
            with self.subTest(PrivateTmpEx=bad):
                self.assertTrue(dispatch.property_mismatches(dict(shown, PrivateTmpEx=bad), rules))

    def test_shape_kinds(self):
        expected = {
            "SystemCallFilter": {"kind": "syscall-allowlist", "value": ["mount", "ptrace"]},
            "BindPaths": {"kind": "binds", "value": ["/dev/kvm", "/s/%i/job/result.raw"]},
            "BindReadOnlyPaths": {"kind": "binds-plus-store", "value": ["/s/%i/job/args"]},
            "InaccessiblePaths": {"kind": "includes", "value": ["/mnt", "/run/user"]},
            "ExecStart": {"kind": "contains", "value": "/nix/store/x-helix-ci-vmm-unit-b"},
        }
        good = {
            "SystemCallFilter": "read write ioctl",
            "BindPaths": "/dev/kvm:/dev/kvm:rbind /s/ID/job/result.raw:/job/result.raw:rbind",
            "BindReadOnlyPaths": "/s/ID/job/args:/job/args:rbind /nix/store/abc:/nix/store/abc:rbind",
            "InaccessiblePaths": "-+/run/confinement/x -/mnt -/run/user",
            "ExecStart": "{ path=/nix/store/x-helix-ci-vmm-unit-b ; argv[]=/nix/store/x-helix-ci-vmm-unit-b ; }",
        }
        self.assertEqual(dispatch.property_mismatches(good, expected, "ID"), [])
        for key, bad in (
            ("SystemCallFilter", "read mount"), ("SystemCallFilter", "~read"), ("SystemCallFilter", ""),
            ("BindPaths", "/dev/kvm:/dev/kvm /s/ID/job/result.raw:/x /home:/home"),
            ("BindPaths", "/dev/kvm:/dev/kvm"),
            ("BindReadOnlyPaths", "/s/ID/job/args:/a /etc:/etc"),
            ("BindReadOnlyPaths", "/s/OTHER/job/args:/a"),
            ("InaccessiblePaths", "-/mnt"),
            ("ExecStart", "{ path=/bin/sh ; }"),
        ):
            with self.subTest(key=key, bad=bad):
                self.assertTrue(dispatch.property_mismatches(dict(good, **{key: bad}), expected, "ID"))

    def test_start_goes_through_the_platform_helper(self):
        calls = []

        def fake_run(argv, **kwargs):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, "", "")

        with mock.patch.object(dispatch.subprocess, "run", fake_run):
            dispatch.Systemd("/bin/systemctl", "/run/platform").start(f"helix-ci-job-unit-b@{'a' * 32}.service")
        self.assertEqual(calls, [["/run/platform", "start", "a" * 32, "--template", "helix-ci-job-unit-b@"]])

    def test_admission_wiring_expands_prefix_and_instance(self):
        rules = {"Requires": {"kind": "includes", "value": ["helix-ci-admit@%p:%i.service"]}}
        shown = {"Requires": "sysinit.target helix-ci-admit@helix-ci-job-unit-b:ID.service -.mount"}
        self.assertEqual(dispatch.property_mismatches(shown, rules, "ID", "helix-ci-job-unit-b"), [])
        # A sibling template's admission, or another instance's, does not count.
        self.assertTrue(dispatch.property_mismatches(shown, rules, "ID", "helix-ci-job-probe-unit-b"))
        self.assertTrue(dispatch.property_mismatches(shown, rules, "OTHER", "helix-ci-job-unit-b"))

    def test_problem_names(self):
        problems = dispatch.property_mismatches({"MemoryMax": "8"}, {"MemoryMax": {"kind": "eq", "value": "1"}})
        self.assertEqual(dispatch.problem_names(problems), ["MemoryMax"])

    def test_repeated_show_keys_are_kept(self):
        self.assertEqual(dispatch.parse_show("DeviceAllow=a r\nDeviceAllow=b rw\nX=1")["DeviceAllow"], "a r\nb rw")

    def test_probe_comparison_maps_the_dynamic_user(self):
        # DynamicUser names the user after the template prefix, not the instance.
        job_unit, probe_unit = "helix-ci-job-unit-b@1.service", "helix-ci-job-probe-unit-b@1.service"
        job = {"User": "helix-ci-job-unit-b", "Group": "helix-ci-job-unit-b", "MemoryMax": "1"}
        probe = {"User": "helix-ci-job-probe-unit-b", "Group": "helix-ci-job-probe-unit-b", "MemoryMax": "1"}
        b = dispatch.comparable(job, job_unit, job_unit)
        self.assertEqual(dispatch.comparable(probe, probe_unit, job_unit), b)
        for key, bad in (("User", "root"), ("Group", "kvm"), ("User", "helix-ci-job-suite-a")):
            with self.subTest(key=key, bad=bad):
                self.assertNotEqual(dispatch.comparable(dict(probe, **{key: bad}), probe_unit, job_unit), b)

    def test_probe_comparison_ignores_only_identity(self):
        job = {"Id": "helix-ci-job-x@1.service", "MemoryMax": "1", "RootDirectory": "/run/confinement/helix-ci-job-x@1.service", "Environment": ""}
        probe = {"Id": "helix-ci-probe-x@1.service", "MemoryMax": "1", "RootDirectory": "/run/confinement/helix-ci-probe-x@1.service", "Environment": "HELIX_CI_PROBE=1"}
        a = dispatch.comparable(probe, "helix-ci-probe-x@1.service", "helix-ci-job-x@1.service")
        b = dispatch.comparable(job, "helix-ci-job-x@1.service", "helix-ci-job-x@1.service")
        self.assertEqual(a, b)
        probe["MemoryMax"] = "2"
        self.assertNotEqual(dispatch.comparable(probe, "helix-ci-probe-x@1.service", "helix-ci-job-x@1.service"), b)


class AdmissionWaitTest(unittest.TestCase):
    """watch() follows a job queued behind an admission that is still waiting."""

    class Files:
        def __init__(self, fd):
            self.fds = {"serial.log": fd}

        def verify_binds(self):
            pass

    class Systemd:
        admit_template = "helix-ci-admit@"

        def __init__(self, admit_states, clock):
            self.admit_states, self.clock = admit_states, clock
            self.job = "inactive"
            self.ran = False
            self.reset = []
            self.stopped = []
            self.skip = False

        def start(self, unit):
            pass

        def stop(self, unit):
            self.stopped.append(unit)

        def reset_failed(self, unit):
            self.reset.append(unit)

        def show(self, unit, props=None):
            if unit.startswith(self.admit_template):
                state = self.admit_states(self.clock())
                if state == "active" and not self.ran and not self.skip:
                    self.ran, self.job = True, "active"
                return {"ActiveState": state}
            state = {"ActiveState": self.job, "Result": "success", "ExecMainStatus": "0",
                     "ExecMainStartTimestampMonotonic": "123" if self.ran else "0"}
            if self.job == "active":
                self.job = "inactive"  # one poll active, then finished
            return state

    def watch(self, admit_states, skip=False):
        with tempfile.TemporaryFile() as serial:
            now = [0.0]

            def sleep(seconds):
                now[0] += seconds

            systemd = self.Systemd(admit_states, lambda: now[0])
            systemd.skip = skip
            seen = dispatch.watch(systemd, "helix-ci-job-unit-b@x.service", self.Files(serial.fileno()), 600,
                                  "/nonexistent/gaming", poll=1.0, clock=lambda: now[0], sleep=sleep)
            return seen, systemd, now[0]

    def test_a_job_admitted_after_a_long_wait_is_followed(self):
        seen, systemd, _ = self.watch(lambda t: "activating" if t < 45 else "active")
        self.assertTrue(systemd.ran)
        self.assertIs(seen["main_started"], True)
        self.assertIs(seen["admission_refused"], False)

    def test_a_refusal_after_waiting_is_named(self):
        seen, systemd, _ = self.watch(lambda t: "activating" if t < 41 else "failed")
        self.assertIs(seen["admission_refused"], True)
        self.assertEqual(len(systemd.reset), 1)

    def test_an_admission_that_never_ends_is_given_up_on(self):
        seen, systemd, waited = self.watch(lambda t: "activating")
        self.assertFalse(systemd.ran)
        self.assertLessEqual(waited, dispatch.ADMIT_WAIT_MAX + 1)
        self.assertGreater(waited, 60)
        # Its queued start is cancelled: it can never start unobserved.
        self.assertEqual(systemd.stopped, ["helix-ci-job-unit-b@x.service"])

    def test_the_wait_bound_exceeds_the_admit_timeout(self):
        # services/helix-ci-platform.nix: helix-ci-admit@ TimeoutStartSec = 75
        # (pinned by tests/invariants/helix-ci-platform.nix).
        self.assertGreater(dispatch.ADMIT_WAIT_MAX, 75 + 10)

    def test_without_an_admission_the_30s_fallback_stays(self):
        _, systemd, waited = self.watch(lambda t: "inactive")
        self.assertLessEqual(waited, 32)
        self.assertEqual(systemd.stopped, ["helix-ci-job-unit-b@x.service"])

    def test_a_followed_job_is_not_stopped_at_the_end(self):
        _, systemd, _ = self.watch(lambda t: "activating" if t < 5 else "active")
        self.assertTrue(systemd.ran)
        self.assertEqual(systemd.stopped, [])

    def test_admitted_but_skipped_job_is_given_up_on_within_the_bound(self):
        # The admit unit stays active but the job never activates (its own
        # condition skipped it between polls): bounded by ADMIT_WAIT_MAX, and
        # its start is cancelled.
        seen, systemd, waited = self.watch(lambda t: "activating" if t < 3 else "active", skip=True)
        self.assertFalse(systemd.ran)
        self.assertLessEqual(waited, dispatch.ADMIT_WAIT_MAX + 1)
        self.assertEqual(systemd.stopped, ["helix-ci-job-unit-b@x.service"])


if __name__ == "__main__":
    unittest.main()
