"""Offline guards for issue #201 (consolidated top-right Plane panel).

Scope note: the panel itself lives in the user's live
~/.config/plasma-org.kde.plasma.desktop-appletsrc, and the hamStatus activity
lamps live in plasmoids/org.alienrobot.hamstatus, which is outside this
change's allowed files. These tests therefore only guard what this change can
verify headlessly: the Desktop Prime lattice that the panel work must not
disturb, and that no raw personal panel configuration is committed into the
Nix modules. They do not claim the panel or lamps exist.
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECALL = ROOT / "config" / "workspace" / "recall.js"
DESKTOP = ROOT / "desktop"

SCREEN_W = 3840
SCREEN_H = 2160


def load_layout():
    text = RECALL.read_text(encoding="utf-8")
    match = re.search(r"const layout = (\[.*?\n\]);", text, re.S)
    if not match:
        raise AssertionError("layout array not found in recall.js")
    return {item["name"]: item for item in json.loads(match.group(1))}


class LatticeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.layout = load_layout()

    def test_expected_windows_present(self):
        self.assertEqual(
            set(self.layout),
            {"heroic", "steam", "firefox", "hamtunes", "signal",
             "google-chat", "zed", "dolphin", "ghostty"},
        )

    def test_firefox_fills_left_half(self):
        ff = self.layout["firefox"]
        self.assertEqual((ff["x"], ff["y"], ff["height"]), (0, 0, SCREEN_H))
        self.assertEqual(ff["x"] + ff["width"], self.layout["ghostty"]["x"])

    def test_right_column_is_contiguous_and_reaches_bottom(self):
        g = self.layout["ghostty"]
        t = self.layout["hamtunes"]
        s = self.layout["signal"]
        c = self.layout["google-chat"]
        self.assertEqual(g["y"] + g["height"], t["y"])
        self.assertEqual(t["y"] + t["height"], s["y"])
        self.assertEqual(s["y"] + s["height"], SCREEN_H)
        self.assertEqual(s["x"] + s["width"], c["x"])
        self.assertEqual(c["x"] + c["width"], SCREEN_W)
        self.assertEqual(c["y"] + c["height"], SCREEN_H)

    def test_lower_slots_share_left_edge_with_terminal(self):
        left = self.layout["ghostty"]["x"]
        for name in ("hamtunes", "signal"):
            self.assertEqual(self.layout[name]["x"], left)

    def test_canonical_shortcuts_retained(self):
        text = RECALL.read_text(encoding="utf-8")
        self.assertIn('"Meta+Pause"', text)
        self.assertIn('"Meta+ScrollLock"', text)

    def test_terminal_stays_visible_and_unminimised(self):
        self.assertFalse(self.layout["ghostty"]["minimized"])
        self.assertFalse(self.layout["firefox"]["minimized"])


class NoPersonalPanelConfigTest(unittest.TestCase):
    def test_nix_modules_do_not_embed_raw_appletsrc(self):
        for name in ("plasma.nix", "workspace.nix", "theme.nix", "ghostty.nix"):
            text = (DESKTOP / name).read_text(encoding="utf-8")
            self.assertNotIn("plasma-org.kde.plasma.desktop-appletsrc", text, name)
            self.assertNotIn("[Containments]", text, name)


if __name__ == "__main__":
    unittest.main()
