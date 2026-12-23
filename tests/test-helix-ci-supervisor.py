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
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("supervisor", ROOT / "ci/supervisor.py")
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)
RUNNER = str(ROOT / "ci/test-runner.py")
audit_spec = importlib.util.spec_from_file_location("audit", ROOT / "ci/audit.py")
audit = importlib.util.module_from_spec(audit_spec)
audit_spec.loader.exec_module(audit)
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


class GuestHelpers(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)

    def test_shadow_names(self):
        for name in ("json.py", "json", "tempfile.pyc", "unittest", "site.py", "ssl.cpython-312-x86_64-linux-gnu.so"):
            self.assertTrue(s.shadows_stdlib(name), name)
        for name in ("mypackage", "tests", "server.py", "README.md", "test_json.py", "jsonx.py"):
            self.assertFalse(s.shadows_stdlib(name), name)

    def test_result_device_claim_refuses_a_second_boot(self):
        device = self.base / "vdc"
        device.write_bytes(b"\0" * 65536)
        self.assertTrue(s.claim_result_device(str(device)))
        self.assertEqual(device.read_bytes()[:8], s.RUN_MAGIC)
        self.assertEqual(len(device.read_bytes()), 65536)
        self.assertFalse(s.claim_result_device(str(device)))
        device.write_bytes(s.encode_result(record()) + b"\0" * 4096)
        self.assertFalse(s.claim_result_device(str(device)))
        with self.assertRaises(ValueError):
            s.decode_result(s.RUN_MAGIC + b"\0" * 4088)

    def test_markers_go_only_to_the_marker_port(self):
        port = self.base / "ttyS0"
        port.write_text("")
        marker = s.marker_writer(str(port))
        marker("HELIX-CI-BOOT " + "c" * 32)
        marker("HELIX-CI-INPUT x y z")
        self.assertEqual(port.read_text().splitlines(), ["HELIX-CI-BOOT " + "c" * 32, "HELIX-CI-INPUT x y z"])

    def test_lock_down_order_and_user_namespaces(self):
        for userns, expected in ((False, 0), (True, None)):
            calls = []
            s.lock_down({"userNamespaces": userns}, sysctl=lambda name, value: calls.append((name, value)))
            self.assertEqual(calls[-1], ("kernel.modules_disabled", 1))
            self.assertIn(("kernel.io_uring_disabled", 2), calls)
            self.assertIn(("kernel.unprivileged_bpf_disabled", 1), calls)
            self.assertEqual(dict(calls).get("user.max_user_namespaces"), expected)
        calls = []
        s.lock_down({"userNamespaces": 1}, sysctl=lambda name, value: calls.append((name, value)))
        self.assertIn(("user.max_user_namespaces", 0), calls)  # only the boolean true enables them

    def test_toolchain_is_linked_in_path_order_and_only_from_the_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            usr_bin = Path(tmp) / "usr-bin"
            usr_bin.mkdir()
            (usr_bin / "env").symlink_to("/nix/store/guest-coreutils/bin/env")
            store = Path("/nix/store")
            dirs = sorted(d for d in store.glob("*-python3-*/bin") if (d / "python3").exists())[:1]
            dirs += sorted(d for d in store.glob("*-coreutils-*/bin") if (d / "env").exists())[:1]
            if len(dirs) < 2:
                self.skipTest("no python3 and coreutils in /nix/store here")
            writable = Path(tmp) / "bin"
            writable.mkdir()
            (writable / "git").write_text("#!/bin/sh\n")
            (writable / "git").chmod(0o755)
            path = os.pathsep.join([str(writable), str(dirs[0]), str(dirs[1]), "/nonexistent"])
            linked = s.expose_toolchain(path, usr_bin=str(usr_bin))
            self.assertIn("python3", linked)
            self.assertNotIn("git", linked)  # never from outside the store
            self.assertNotIn("env", linked)  # the guest's own entry is kept
            self.assertEqual(os.readlink(usr_bin / "env"), "/nix/store/guest-coreutils/bin/env")
            self.assertTrue(os.readlink(usr_bin / "python3").startswith("/nix/store/"))
            self.assertEqual(os.path.realpath(usr_bin / "cat"), os.path.realpath(dirs[1] / "cat"))
            empty = Path(tmp) / "empty"
            empty.mkdir()
            with self.assertRaises(RuntimeError):
                s.expose_toolchain(str(dirs[1]), usr_bin=str(empty), limit=3)

    def test_toolchain_skips_escapes_dot_names_and_non_store_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = sorted(d for d in Path("/nix/store").glob("*-coreutils-*/bin") if (d / "cat").exists())[:1]
            if not store:
                self.skipTest("no coreutils in /nix/store here")
            outside = Path(tmp) / "outside"
            outside.write_text("#!/bin/sh\n")
            outside.chmod(0o755)
            fake = Path(tmp) / "bin"
            fake.mkdir()
            (fake / "escape").symlink_to(outside)
            (fake / ".hidden").symlink_to(store[0] / "cat")
            usr_bin = Path(tmp) / "usr-bin"
            usr_bin.mkdir()
            listing = {str(fake): ["escape", ".hidden"]}
            real_listdir, real_realpath = os.listdir, os.path.realpath

            def realpath(p):  # `fake` stands in for a store directory
                return "/nix/store/x-fake/bin" if str(p) == str(fake) else real_realpath(p)

            with mock.patch.object(s.os.path, "realpath", realpath), \
                    mock.patch.object(s.os, "listdir", lambda d: listing.get(str(d)) or real_listdir(d)):
                linked = s.expose_toolchain(os.pathsep.join([str(fake), "/nix/store/../" + str(Path(tmp).relative_to("/"))]),
                                            usr_bin=str(usr_bin))
            self.assertEqual(linked, [])
            self.assertEqual(sorted(os.listdir(usr_bin)), [])

    def test_prepare_work_binds_home_from_work(self):
        calls = []
        with mock.patch.object(s.os, "makedirs", lambda p, mode=0o777, exist_ok=False: calls.append(("makedirs", p, mode))), \
                mock.patch.object(s.os, "mkdir", lambda p, mode=0o777: calls.append(("mkdir", p, mode))), \
                mock.patch.object(s.os, "chown", lambda p, u, g: calls.append(("chown", p, u, g))), \
                mock.patch.object(s.subprocess, "run", lambda argv, **kw: calls.append(("run", tuple(argv), kw.get("check")))):
            s.prepare_work(mock.Mock(pw_uid=1000, pw_gid=100), "1G")
        runs = [c for c in calls if c[0] == "run"]
        self.assertEqual(runs[0][1][:3], ("mount", "-t", "tmpfs"))
        self.assertEqual(runs[1], ("run", ("mount", "--bind", s.WORK + "/home", s.HOME), True))
        self.assertIn(("chown", s.WORK + "/home", 1000, 100), calls)
        self.assertIn(("mkdir", s.HOME, 0o700), calls)
        self.assertIn(("makedirs", "/home", 0o755), calls)
        # The bind comes after its source exists and is owned by ci.
        self.assertLess(calls.index(("chown", s.WORK + "/home", 1000, 100)), calls.index(runs[1]))
        self.assertLess(calls.index(("mkdir", s.HOME, 0o700)), calls.index(runs[1]))

    def test_home_is_outside_work(self):
        self.assertFalse(s.HOME.startswith(s.WORK + "/"))
        self.assertNotEqual(os.path.dirname(s.HOME), s.WORK)

    def test_step_cgroup_is_bounded(self):
        own = self.base / "cg"
        own.mkdir()
        meminfo = self.base / "meminfo"
        meminfo.write_text("MemTotal:        4028572 kB\nMemFree: 1 kB\n")
        step = Path(s.step_cgroup(str(own), str(meminfo)))
        self.assertEqual((own / "supervisor/cgroup.procs").read_text(), "0")
        self.assertEqual((own / "cgroup.subtree_control").read_text(), "+memory +pids")
        self.assertEqual(int((step / "memory.max").read_text()), 4028572 * 1024 - s.RESERVE_BYTES)
        self.assertEqual((step / "memory.swap.max").read_text(), "0")
        self.assertEqual((step / "pids.max").read_text(), str(s.STEP_PIDS))


def newc(members):
    out = b""
    for name, mode, data in members + [("TRAILER!!!", 0, b"")]:
        encoded = name.encode() + b"\0"
        header = b"070701" + b"".join(b"%08X" % value for value in (0, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(encoded), 0))
        out += header + encoded
        out += b"\0" * (-len(out) % 4) + data
        out += b"\0" * (-len(out) % 4)
    return out


class MainWiring(unittest.TestCase):
    """main() runs every pre-execution check, in order, before lock-down and steps."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.cmdline = base / "cmdline"
        self.cmdline.write_text(f"quiet helix_ci.recipe=r helix_ci.nonce={'c' * 32} helix_ci.sha={'a' * 40} helix_ci.tree={'b' * 40}\n")
        self.recipes = base / "recipes.json"
        self.recipes.write_text(json.dumps({"r": {
            "reviewedRunnerBlobs": {}, "mustBeAbsent": [], "stdlibShadowFree": ["."], "userNamespaces": False,
            "path": "/nonexistent", "timeoutSec": 10, "steps": [{"name": "unittest", "argv": ["true"], "timeoutSec": 5}],
        }}))  # fmt: skip
        self.vdc = base / "vdc"
        self.vdc.write_bytes(b"\0" * 65536)
        self.port = base / "ttyS0"
        self.port.write_text("")
        self.calls = []

    def run_main(self, refuse_at=None):
        def record(name):
            def call(*args, **kwargs):
                self.calls.append(name)
                if name == refuse_at:
                    raise s.Refused("fixture")
                if name == "run_recipe":
                    steps = args[0]["steps"]
                    return record_dict([step["name"] for step in steps])
                if name == "step_cgroup":
                    return None
            return call

        patches = [mock.patch.object(s, "CMDLINE", str(self.cmdline)),
                   mock.patch.object(sys, "argv", ["supervisor", str(self.recipes), "/dev/null", str(self.vdc), str(self.port)]),
                   mock.patch("pwd.getpwnam", return_value=mock.Mock(pw_uid=1000, pw_gid=1000)),
                   mock.patch.object(s, "_which", return_value="/bin/setpriv")]  # fmt: skip
        for name in ("prepare_work", "step_cgroup", "extract_bundle", "run_recipe", "verify_input",
                     "check_runner_files", "check_stdlib_shadows", "expose_toolchain", "lock_down"):  # fmt: skip
            patches.append(mock.patch.object(s, name, record(name)))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return s.main()

    def test_order(self):
        self.assertEqual(self.run_main(), 0)
        self.assertEqual(self.calls, ["prepare_work", "step_cgroup", "extract_bundle", "run_recipe", "verify_input",
                                      "check_runner_files", "check_stdlib_shadows", "expose_toolchain", "lock_down",
                                      "run_recipe"])  # fmt: skip
        markers = self.port.read_text().splitlines()
        self.assertEqual([line.split()[0] for line in markers], ["HELIX-CI-BOOT", "HELIX-CI-INPUT"])
        self.assertEqual(s.decode_result(self.vdc.read_bytes()[:4096])["steps"][0]["name"], "unittest")

    def test_each_refusal_stops_before_lock_down_and_steps(self):
        for check in ("check_runner_files", "check_stdlib_shadows"):
            with self.subTest(check=check):
                self.calls = []
                self.vdc.write_bytes(b"\0" * 65536)
                self.run_main(refuse_at=check)
                self.assertEqual(self.calls[-1], check)
                self.assertNotIn("lock_down", self.calls)
                result = s.decode_result(self.vdc.read_bytes()[:4096])
                self.assertEqual((result["refusal"], result["steps"]), ("fixture", []))

    def test_second_boot_runs_nothing(self):
        self.vdc.write_bytes(s.RUN_MAGIC + b"\0" * 65528)
        self.assertEqual(self.run_main(), 1)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.port.read_text(), "HELIX-CI-SECOND-BOOT\n")


def record_dict(names):
    return {
        "fault": None, "log_tail": "", "refusal": None, "tests_collected": None, "tests_ran": None, "tests_skipped": None,
        "steps": [{"exit": 0, "ms": 1, "name": name, "timed_out": False} for name in names],
    }  # fmt: skip


class InitrdAudit(unittest.TestCase):
    def findings(self, data):
        with tempfile.NamedTemporaryFile() as handle:
            handle.write(data)
            handle.flush()
            found = []
            count = audit.audit_initrd(handle.name, found)
        return count, found

    def test_concatenated_archives_are_all_read(self):
        first = newc([("etc/fstab", 0o100644, b"ok")])
        second = newc([("lib/modules/kvm.ko.xz", 0o100644, b"\0"), ("bin/su", 0o104755, b"x")])
        count, found = self.findings(first + b"\0" * 512 + second)
        self.assertEqual(count, 3)
        self.assertTrue(any("kernel module" in f for f in found))
        self.assertTrue(any("setuid/setgid" in f for f in found))

    def test_secret_content_and_clean_archive(self):
        key = b"-----BEGIN OPENSSH " + b"PRIVATE KEY-----\n" + b"A" * 70  # split: the tracked-secret check
        self.assertTrue(any("secret-shaped content" in f for f in self.findings(newc([("etc/k", 0o100600, key)]))[1]))
        self.assertTrue(any("owner path" in f for f in self.findings(newc([("etc/x", 0o100644, b"/home/tristan/x")]))[1]))
        self.assertEqual(self.findings(newc([("lib/modules/erofs.ko.xz", 0o100644, b"\0")]))[1], [])

    def test_garbage_is_not_silently_accepted(self):
        good = newc([("etc/fstab", 0o100644, b"0123456789")])
        bad = [
            b"not a cpio archive",
            good[:60],  # truncated header
            good[: len(good) - 130],  # truncated member content
            good.replace(b"070701", b"070701 0000000", 1)[: len(good)],  # non-hex field
            good[:6] + b"-0000001" + good[14:],  # a signed field int() would accept
        ]
        for data in bad:
            with self.subTest(data=data[:20]), self.assertRaises(ValueError):
                self.findings(data)

    def test_name_overrun_is_refused(self):
        data = bytearray(newc([("a", 0o100644, b"")]))
        data[6 + 8 * 11 : 6 + 8 * 12] = b"%08X" % 4096
        with self.assertRaisesRegex(ValueError, "name overruns"):
            list(audit.cpio_members(bytes(data)))

    def test_truncated_header_is_named(self):
        with self.assertRaisesRegex(ValueError, "truncated cpio header"):
            list(audit.cpio_members(newc([("a", 0o100644, b"")])[:60]))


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

    def test_bundled_replace_refs_are_not_imported(self):
        self.git("replace", self.sha, self.reviewed)
        src = self.materialise(self.sha)
        refs = subprocess.run(["git", "for-each-ref", "refs/replace"], cwd=src, capture_output=True, text=True,
                              env=dict(os.environ, **GIT_ENV), check=True).stdout  # fmt: skip
        self.assertEqual(refs, "")

    def test_each_replace_defence_alone_is_enough_and_both_matter(self):
        # A replace ref inside the clone itself (as a git exploit might leave).
        src = self.materialise(self.sha)
        subprocess.run(["git", "replace", self.sha, self.reviewed], cwd=src, env=dict(os.environ, **GIT_ENV), check=True)
        s.verify_input(str(src), self.sha, self.tree, self.env_path)
        without_config = [a for i, a in enumerate(s.HARDENED_GIT)
                          if a != "core.useReplaceRefs=false" and not (a == "-c" and s.HARDENED_GIT[i + 1] == "core.useReplaceRefs=false")]  # fmt: skip
        no_env = {k: v for k, v in s.HARDENED_GIT_ENV.items() if k != "GIT_NO_REPLACE_OBJECTS"}
        # Either defence alone keeps S's real tree, so removing either one from
        # the module makes the other branch here fail ...
        with mock.patch.object(s, "HARDENED_GIT", without_config):
            s.verify_input(str(src), self.sha, self.tree, self.env_path)
        with mock.patch.object(s, "HARDENED_GIT_ENV", no_env):
            s.verify_input(str(src), self.sha, self.tree, self.env_path)
        # ... and with neither, git follows the replacement and verification refuses.
        with mock.patch.object(s, "HARDENED_GIT", without_config), mock.patch.object(s, "HARDENED_GIT_ENV", no_env):
            with self.assertRaises(RuntimeError):
                s.verify_input(str(src), self.sha, self.tree, self.env_path)

    def test_shallow_and_grafted_inputs_are_refused(self):
        for marker in (".git/shallow", ".git/info/grafts"):
            src = self.materialise(self.sha)
            path = src / marker
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.sha + "\n")
            with self.assertRaises(RuntimeError):
                s.verify_input(str(src), self.sha, self.tree, self.env_path)
            subprocess.run(["rm", "-rf", str(src), str(self.base / "input.bundle"), str(self.base / "bundle")], check=True)

    def test_stdlib_shadows_are_refused(self):
        for path in ("json.py", "tempfile.pyc", "unittest/__init__.py", "subprocess.cpython-312-x86_64-linux-gnu.so",
                     "tests/__init__.pyc", "tests/__init__.abi3.so", "tests/site.py"):  # fmt: skip
            with self.subTest(path=path):
                target = self.origin / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("x = 1\n")
                self.git("add", "-A")
                self.git("commit", "-q", "-m", path)
                sha = self.git("rev-parse", "HEAD")
                src = self.materialise(sha)
                with self.assertRaises(s.Refused):
                    s.check_stdlib_shadows(str(src), sha, [".", "tests"], self.env_path)
                self.git("rm", "-q", "-r", path.split("/")[0] if path.startswith("unittest") else path)
                self.git("commit", "-q", "-m", "undo")
                subprocess.run(["rm", "-rf", str(src), str(self.base / "input.bundle"), str(self.base / "bundle")], check=True)
        sha = self.git("rev-parse", "HEAD")
        src = self.materialise(sha)
        s.check_stdlib_shadows(str(src), sha, [".", "tests"], self.env_path)

    def test_symlinked_directories_are_refused(self):
        # tests -> lib, with lib/json.py and lib/__init__.py: git ls-tree on
        # tests/ sees nothing, but Python would follow the link.
        (self.origin / "lib").mkdir()
        (self.origin / "lib/json.py").write_text("x = 1\n")
        (self.origin / "lib/__init__.py").write_text("")
        os.symlink("lib", self.origin / "tests")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "symlinked tests")
        sha = self.git("rev-parse", "HEAD")
        src = self.materialise(sha)
        with self.assertRaises(s.Refused):
            s.check_stdlib_shadows(str(src), sha, ["tests"], self.env_path)
        with self.assertRaises(s.Refused):
            s.check_runner_files(str(src), sha, {}, ["tests/__init__.py"], self.env_path, str(self.base / "r"))
        with self.assertRaises(s.Refused):
            s.check_runner_files(str(src), sha, {"tests/__init__.py": "0" * 40}, [], self.env_path, str(self.base / "r"))
        s.check_stdlib_shadows(str(src), sha, ["lib/missing"], self.env_path)  # a real directory is fine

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
        line = f"quiet helix_ci.recipe=unit-b helix_ci.nonce={nonce} helix_ci.sha={sha} helix_ci.tree={tree}"
        self.assertEqual(s.parse_cmdline(line), ("unit-b", nonce, sha, tree))
        for bad in (
            line.replace(f"helix_ci.nonce={nonce}", ""),
            line.replace(nonce, "c" * 31),
            line.replace("helix_ci.tree=" + tree, ""),
            line + f" helix_ci.sha={sha}",
            line.replace(sha, "A" * 40),
            line.replace("unit-b", "../x"),
        ):
            with self.assertRaises(RuntimeError):
                s.parse_cmdline(bad)


if __name__ == "__main__":
    unittest.main()
