#!/usr/bin/env python3
"""The shared inference lease is one file, created once, probed by the discovery gate and taken around every hamComp Ollama call.
Static consistency check (the lock itself is exercised by hamLife's tests/test_inferlease.py); no nix evaluation needed."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEASE = "/run/helix-resources/inference"


class InferenceLease(unittest.TestCase):
    def test_one_lock_file_everywhere(self):
        res = (ROOT / "system/resources.nix").read_text()
        disc = (ROOT / "services/hamcomp-discovery.nix").read_text()
        self.assertIn('"f %s 0644 root root -"' % LEASE, res)
        self.assertIn('inferenceLease = "%s";' % LEASE, disc)
        self.assertEqual(sorted(set(re.findall(r"/run/helix-resources/[a-z]+", disc))), ["/run/helix-resources/gaming", LEASE])

    def test_gaming_lease_is_untouched(self):
        res = (ROOT / "system/resources.nix").read_text()
        self.assertIn('"f /run/helix-resources/lease 0640 root ${helix.group} -"', res)
        arbiter = (ROOT / "scripts/helix-resources.py").read_text()
        self.assertNotIn("helix-resources/inference", arbiter)
        self.assertNotIn('root / "inference"', arbiter)

    def test_gate_and_both_commands_use_the_lease(self):
        disc = (ROOT / "services/hamcomp-discovery.nix").read_text()
        self.assertIn("flock --nonblock ${inferenceLease} true", disc)       # gate probe (root)
        self.assertIn("leased\n                ++ lib.optionals cfg.bloodborne.enable", disc)   # ExecStart
        # ExecStartPost: the command is joined WITH the lease prefix as one list, so an empty prefix leaves no stray space ("- /bin/..."
        # is an "Empty path" that systemd silently drops)
        self.assertIn("leased\n                  ++ [", disc)
        self.assertNotIn('"-${lib.concatStringsSep " " leased} ', disc)
        self.assertIn("--conflict-exit-code", disc)

    def test_only_when_resources_and_inference_are_enabled(self):
        disc = (ROOT / "services/hamcomp-discovery.nix").read_text()
        self.assertEqual(disc.count("config.helix.resources.enable && cfg.inference.enable"), 2)


if __name__ == "__main__":
    unittest.main()
