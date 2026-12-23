#!/usr/bin/env python3
"""Offline fixtures for the gaming-first controller."""
import fcntl
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location(
    "resources", Path(__file__).resolve().parents[1] / "scripts/helix-resources.py"
)
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)


class ResourceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.states = {r.OLLAMA: "active", r.WORKER: "activating"}
        self.actions = []
        self.c = r.Controller(self.root, True, self.ctl, self.states.__getitem__)

    def ctl(self, verb, *units):
        for unit in units:
            if unit.startswith("--"):
                continue
            self.actions.append((verb, unit))
            if verb == "stop":
                self.assertTrue(self.c.hold.exists())
            if verb == "start":
                self.assertFalse(self.c.hold.exists())
            self.states[unit] = "inactive" if verb == "stop" else "active"

    def test_preempt_then_restore(self):
        self.c.gaming()
        self.assertEqual(self.actions, [("stop", r.WORKER), ("stop", r.OLLAMA)])
        self.assertEqual(r.status(self.root), "gaming")
        self.c.gaming()
        self.assertEqual(len(self.actions), 2)
        self.c.idle()
        self.assertEqual(self.actions[-1], ("start", r.OLLAMA))
        self.assertEqual(r.status(self.root), "idle")

    def test_preserve_intent_after_restart(self):
        self.c.gaming()
        r.Controller(self.root, True, self.ctl, self.states.__getitem__).idle()
        self.assertEqual(self.states[r.OLLAMA], "active")

    def test_do_not_start_previously_stopped_server(self):
        self.states = {r.OLLAMA: "inactive", r.WORKER: "inactive"}
        self.c.state = self.states.__getitem__
        self.c.gaming()
        self.c.idle()
        self.assertEqual(self.actions, [])

    def test_admission_fails_closed_and_honours_shared_lease(self):
        (self.root / "lease").touch()
        running = lambda _: "active"
        self.assertFalse(r.admit(self.root, running))
        r.publish(self.root, "idle")
        self.assertTrue(r.admit(self.root, running))
        with (self.root / "lease").open("rb") as lease:
            fcntl.flock(lease, fcntl.LOCK_SH)
            self.assertFalse(r.admit(self.root, running))
        self.assertTrue(r.admit(self.root, running))
        self.c.hold.touch()
        self.assertFalse(r.admit(self.root, running))

    def test_momentary_contention_is_not_a_game_lease(self):
        import threading
        (self.root / "lease").touch()
        r.publish(self.root, "idle")
        running = lambda _: "active"
        held, release = threading.Event(), threading.Event()

        def probe():
            with (self.root / "lease").open("rb") as other:
                fcntl.flock(other, fcntl.LOCK_EX)
                held.set()
                release.wait(5)

        worker = threading.Thread(target=probe)
        worker.start()
        held.wait()
        threading.Timer(0.08, release.set).start()   # released well inside the retry window
        self.assertTrue(r.admit(self.root, running))
        with (self.root / "lease").open("rb") as mine:
            worker.join()
            self.assertTrue(r.acquire_exclusive(mine))

    def test_persistent_shared_lease_is_still_gaming(self):
        (self.root / "lease").touch()
        with (self.root / "lease").open("rb") as game, (self.root / "lease").open("rb") as mine:
            fcntl.flock(game, fcntl.LOCK_SH)
            self.assertFalse(r.acquire_exclusive(mine))

    def test_admit_leaves_the_lease_free_for_the_daemon(self):
        (self.root / "lease").touch()
        r.publish(self.root, "idle")
        self.assertTrue(r.admit(self.root, lambda _: "active"))
        with (self.root / "lease").open("rb") as mine:
            fcntl.flock(mine, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_detect_steam_game_but_not_steam_client(self):
        proc = self.root / "123"
        proc.mkdir()
        (proc / "comm").write_text("steam")
        (proc / "environ").write_bytes(b"SteamAppId=0\0")
        self.assertFalse(r.detected_game(os.getuid(), self.root))
        (proc / "environ").write_bytes(b"SteamAppId=12345\0")
        self.assertTrue(r.detected_game(os.getuid(), self.root))

    def test_gaming_stops_the_compile_unit_without_waiting(self):
        self.states[r.COMPILE] = "active"
        self.c.compile_unit = True
        calls = []
        ctl = self.c.ctl
        self.c.ctl = lambda *args: (calls.append(args), ctl(*args))
        self.c.gaming()
        self.assertEqual(calls[0], ("stop", "--no-block", r.COMPILE))
        self.assertEqual(r.status(self.root), "gaming")
        calls.clear()
        self.c.gaming()                       # already stopped: not asked again
        self.assertNotIn(("stop", "--no-block", r.COMPILE), calls)

    def test_compile_unit_left_alone_unless_enabled(self):
        self.states[r.COMPILE] = "active"
        self.c.gaming()
        self.assertNotIn(("stop", r.COMPILE), self.actions)
        self.assertEqual(self.states[r.COMPILE], "active")

    def test_compile_units_own_smoke_is_not_a_game(self):
        proc = self.root / "321"
        proc.mkdir()
        (proc / "comm").write_text("retroarch")
        (proc / "environ").write_bytes(b"")
        (proc / "cgroup").write_text("0::/system.slice/hamcomp-compile.service\n")
        self.assertFalse(r.detected_game(os.getuid(), self.root))
        (proc / "cgroup").write_text("0::/system.slice/hamcomp-compile.service/payload\n")
        self.assertFalse(r.detected_game(os.getuid(), self.root))
        (proc / "cgroup").write_text("0::/user.slice/user-1000.slice/app.slice/game.scope\n")
        self.assertTrue(r.detected_game(os.getuid(), self.root))
        (proc / "cgroup").write_text("0::/user.slice/not-hamcomp-compile.service.scope\n")
        self.assertTrue(r.detected_game(os.getuid(), self.root))
        # The owner's own user manager could run a unit with the same name: not excluded.
        (proc / "cgroup").write_text(
            "0::/user.slice/user-1000.slice/user@1000.service/app.slice/hamcomp-compile.service\n")
        self.assertTrue(r.detected_game(os.getuid(), self.root))
        (proc / "cgroup").write_text("0::/system.slice/hamcomp-compile.service.d/x\n")
        self.assertTrue(r.detected_game(os.getuid(), self.root))
        (proc / "cgroup").write_text("0::/elsewhere/system.slice/hamcomp-compile.service\n")
        self.assertTrue(r.detected_game(os.getuid(), self.root))

    def trace(self, controller_kwargs, states):
        """Every systemctl call and state query of one gaming tick then one idle tick."""
        log = []
        states = dict(states)

        def state(unit):
            log.append(("state", unit))
            return states.get(unit, "inactive")

        def ctl(*args):
            log.append(("ctl",) + args)
            for unit in args[1:]:
                if not unit.startswith("--"):
                    states[unit] = "inactive" if args[0] == "stop" else "active"

        c = r.Controller(self.root, controller_kwargs.pop("worker"), ctl, state, **controller_kwargs)
        c.gaming()
        log.append(("status", r.status(self.root)))
        c.gaming()
        c.idle()
        log.append(("status", r.status(self.root)))
        return log

    def test_worker_and_compile_are_byte_compatible(self):
        # The exact call sequence of the shipped flags (--worker --compile) before
        # preemptible slices existed, recorded from the previous controller.
        busy = {r.OLLAMA: "active", r.WORKER: "active", r.COMPILE: "active", "helix-ci.slice": "active"}
        expected = [
            ("state", r.OLLAMA),
            ("state", r.COMPILE), ("ctl", "stop", "--no-block", r.COMPILE),
            ("state", r.WORKER), ("state", r.OLLAMA), ("ctl", "stop", r.WORKER, r.OLLAMA),
            ("state", r.OLLAMA), ("state", r.WORKER),
            ("status", "gaming"),
            ("state", r.COMPILE),
            ("state", r.WORKER), ("state", r.OLLAMA),
            ("state", r.OLLAMA), ("state", r.WORKER),
            ("ctl", "start", r.OLLAMA), ("state", r.OLLAMA),
            ("status", "idle"),
        ]
        self.assertEqual(self.trace({"worker": True, "compile_unit": True}, busy), expected)
        # No slice named: an active helix-ci.slice is never queried or touched.
        self.assertEqual(self.trace({"worker": True, "compile_unit": True, "preempt_slices": ()}, busy), expected)

    def test_flags_parse_as_before(self):
        parser_calls = []
        original = r.daemon
        r.daemon = lambda *args: parser_calls.append(args)
        self.addCleanup(setattr, r, "daemon", original)
        import sys
        argv = sys.argv
        self.addCleanup(setattr, sys, "argv", argv)
        sys.argv = ["helix-resources", "daemon", "--owner", "owner", "--worker", "--compile"]
        r.main()
        sys.argv = ["helix-resources", "daemon", "--owner", "owner", "--worker", "--compile",
                    "--preempt-slice", "helix-ci.slice", "--preempt-slice", "other.slice"]
        r.main()
        self.assertEqual(parser_calls, [(r.ROOT, "owner", True, True, ()),
                                        (r.ROOT, "owner", True, True, ("helix-ci.slice", "other.slice"))])
        for bad in ("helix-ci.service", "-x.slice", "../a.slice", "a b.slice", ".slice"):
            sys.argv = ["helix-resources", "daemon", "--owner", "owner", "--preempt-slice", bad]
            with self.assertRaises(SystemExit):
                r.main()

    def test_gaming_stops_preemptible_slices_first_without_waiting(self):
        busy = {r.OLLAMA: "active", r.WORKER: "active", r.COMPILE: "active", "helix-ci.slice": "active"}
        log = self.trace({"worker": True, "compile_unit": True, "preempt_slices": ("helix-ci.slice",)}, busy)
        stops = [entry for entry in log if entry[:2] == ("ctl", "stop")]
        self.assertEqual(stops, [("ctl", "stop", "--no-block", "helix-ci.slice"),
                                 ("ctl", "stop", "--no-block", r.COMPILE),
                                 ("ctl", "stop", r.WORKER, r.OLLAMA)])
        self.assertIn(("status", "gaming"), log)
        # Asked once; the second gaming tick sees it stopped. Restore never starts CI.
        self.assertEqual(sum(1 for e in log if e[-1] == "helix-ci.slice" and e[0] == "ctl"), 1)

    def test_gaming_is_published_while_the_slice_is_still_stopping(self):
        # --no-block: the slice may still be deactivating when gaming is published.
        self.states["helix-ci.slice"] = "active"
        self.c.preempt_slices = ("helix-ci.slice",)
        calls = []
        ctl = self.c.ctl
        self.c.ctl = lambda *args: (calls.append(args), None if "--no-block" in args else ctl(*args))
        self.c.gaming()
        self.assertEqual(calls[0], ("stop", "--no-block", "helix-ci.slice"))
        self.assertEqual(self.states["helix-ci.slice"], "active")
        self.assertEqual(r.status(self.root), "gaming")
        calls.clear()
        self.states["helix-ci.slice"] = "deactivating"
        self.c.gaming()                       # a stop already in progress is not re-queued
        self.assertNotIn(("stop", "--no-block", "helix-ci.slice"), calls)

    def slice_failure(self, exc):
        """A slice query or stop that raises: gaming still drains Ollama and stops the compile."""
        import contextlib, io
        self.states.update({"helix-ci.slice": "active", r.COMPILE: "active"})
        self.c.preempt_slices = ("helix-ci.slice",)
        self.c.compile_unit = True
        ctl = self.c.ctl

        def failing(*args):
            if "helix-ci.slice" in args:
                raise exc
            return ctl(*args)
        self.c.ctl = failing
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.c.gaming()
        self.assertEqual(self.actions, [("stop", r.COMPILE), ("stop", r.WORKER), ("stop", r.OLLAMA)])
        self.assertEqual(r.status(self.root), "gaming")
        self.assertIn("could not stop helix-ci.slice", err.getvalue())

    def test_slice_stop_error_never_blocks_gaming(self):
        import subprocess
        self.slice_failure(subprocess.CalledProcessError(1, ["systemctl", "stop"]))

    def test_slice_stop_timeout_never_blocks_gaming(self):
        import subprocess
        self.slice_failure(subprocess.TimeoutExpired(["systemctl", "stop"], 45))

    def test_slice_state_query_error_never_blocks_gaming(self):
        import contextlib, io, subprocess
        self.c.preempt_slices = ("helix-ci.slice",)
        state = self.c.state

        def failing(unit):
            if unit == "helix-ci.slice":
                raise subprocess.TimeoutExpired(["systemctl", "show"], 45)
            return state(unit)
        self.c.state = failing
        with contextlib.redirect_stderr(io.StringIO()):
            self.c.gaming()
        self.assertEqual(self.actions, [("stop", r.WORKER), ("stop", r.OLLAMA)])
        self.assertEqual(r.status(self.root), "gaming")

    def test_missing_slice_is_harmless(self):
        # `systemctl show` reports a slice that is not loaded as inactive.
        self.states.update({"helix-ci.slice": "inactive", "absent.slice": "inactive"})
        self.c.preempt_slices = ("helix-ci.slice", "absent.slice")
        self.c.gaming()
        self.assertEqual(self.actions, [("stop", r.WORKER), ("stop", r.OLLAMA)])
        self.assertEqual(r.status(self.root), "gaming")

    def test_ci_uids_are_never_a_game(self):
        # CI runs as DynamicUser or system uids, never the owner's: detection
        # only looks at the owner's processes, wherever they run.
        proc = self.root / "4242"
        proc.mkdir()
        (proc / "comm").write_text("retroarch")
        (proc / "environ").write_bytes(b"SteamAppId=12345\0")
        (proc / "cgroup").write_text("0::/helix.slice/helix-ci.slice/helix-ci-job@a.service\n")
        self.assertFalse(r.detected_game(os.getuid() + 1, self.root))
        # The owner's own process is still detected, even inside the CI slice.
        self.assertTrue(r.detected_game(os.getuid(), self.root))

    def test_no_ready_if_stop_fails(self):
        self.c.ctl = lambda *_: None
        with self.assertRaises(RuntimeError):
            self.c.gaming()
        self.assertNotEqual(r.status(self.root), "gaming")
        self.assertTrue(self.c.hold.exists())


if __name__ == "__main__":
    unittest.main()
