"""Offline guards for issue #201 (consolidated top-right Plane panel).

These pin the Desktop Prime composition that the panel work must preserve.
They read repository files only: no Plasma, KWin, Ollama or hardware.
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECALL = ROOT / "config" / "workspace" / "recall.js"


def load_layout():
    text = RECALL.read_text()
    match = re.search(r"const layout = (\[.*?\n\]);", text, re.S)
    assert match, "layout table not found in recall.js"
    return {spec["name"]: spec for spec in json.loads(match.group(1))}, text


class DesktopPrimeCompositionTest(unittest.TestCase):
    def setUp(self):
        self.layout, self.source = load_layout()

    def rect(self, name):
        s = self.layout[name]
        return (s["x"], s["y"], s["width"], s["height"])

    def test_left_firefox_is_preserved(self):
        self.assertEqual(self.rect("firefox"), (0, 0, 1919, 2160))

    def test_lower_right_slots_are_preserved(self):
        self.assertEqual(self.rect("signal"), (1919, 1532, 1023, 628))
        self.assertEqual(self.rect("google-chat")[0:3:2], (2942, 898))
        self.assertEqual(self.rect("hamtunes")[0:3:2], (1919, 1921))

    def test_right_column_tiles_without_overlap(self):
        ghostty = self.layout["ghostty"]
        tunes = self.layout["hamtunes"]
        signal = self.layout["signal"]
        self.assertEqual(ghostty["y"] + ghostty["height"], tunes["y"])
        self.assertEqual(tunes["y"] + tunes["height"], signal["y"])
        self.assertEqual(signal["y"] + signal["height"], 2160)
        self.assertEqual(ghostty["x"] + ghostty["width"], 3840)

    def test_ghostty_geometry_is_a_deliberate_change_only(self):
        # The strip above the terminal has NOT been measured against live
        # Plasma. Until it is, the terminal must stay at the recorded frame;
        # whoever measures the strip updates y/height here and in recall.js
        # together, keeping the bottom edge (y + height) fixed.
        g = self.layout["ghostty"]
        self.assertEqual(g["y"] + g["height"], 856)

    def test_canonical_shortcuts_and_display_guard_survive(self):
        self.assertIn('"HelixDesktopPrimeRecall"', self.source)
        self.assertIn('"Meta+Pause"', self.source)
        self.assertIn('"HelixDesktopPrimePlane"', self.source)
        self.assertIn('"Meta+ScrollLock"', self.source)
        self.assertIn('"DP-3"', self.source)
        self.assertIn("3840", self.source)
        self.assertIn("2160", self.source)


if __name__ == "__main__":
    unittest.main()
