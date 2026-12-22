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

    def test_no_ready_if_stop_fails(self):
        self.c.ctl = lambda *_: None
        with self.assertRaises(RuntimeError):
            self.c.gaming()
        self.assertNotEqual(r.status(self.root), "gaming")
        self.assertTrue(self.c.hold.exists())


if __name__ == "__main__":
    unittest.main()
