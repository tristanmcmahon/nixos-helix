#!/usr/bin/env python3
"""Offline fixtures for the gaming-first controller."""
import importlib.util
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

    def ctl(self, verb, unit):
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

    def test_no_ready_if_stop_fails(self):
        self.c.ctl = lambda *_: None
        with self.assertRaises(RuntimeError):
            self.c.gaming()
        self.assertNotEqual(r.status(self.root), "gaming")
        self.assertTrue(self.c.hold.exists())


if __name__ == "__main__":
    unittest.main()
