"""Gaze Netdata graph presets (nixos-helix#225): offline guard rails only.

The presets themselves are NOT implemented here. Every file that could own
them (services/netdata.nix, config/, docs/) is outside this change's allowed
files, and the deployed parent's version, streamed nodes and contexts live on
Infernalnexus, which cannot be inventoried offline. These tests only pin the
constraints that can be checked from the allowed files, so that nothing
quietly pre-empts the owner's visual review or adds a competing stack.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
NETDATA_NIX = (ROOT / "services/netdata.nix").read_text()
GAZE_EXAMPLE = (ROOT / "config/workspace/gaze.example.json").read_text()
RECALL = (ROOT / "config/workspace/recall.js").read_text()
# Only the desktop files this change may touch; other desktop files (e.g.
# browsers.nix, which holds a public Firefox extension id) are out of scope.
DESKTOP = {n: (ROOT / "desktop" / n).read_text()
           for n in ("ghostty.nix", "plasma.nix", "theme.nix", "workspace.nix")}
SCOPED = {"recall.js": RECALL, **DESKTOP}


class NoNewMonitoringStackTests(unittest.TestCase):
    def test_no_competing_stack_in_scope(self):
        for name, text in {**SCOPED, "netdata.nix": NETDATA_NIX}.items():
            self.assertIsNone(
                re.search(r"(?i)grafana|prometheus|victoriametrics|influxdb", text), name)

    def test_helix_child_stays_loopback_only(self):
        self.assertIn('"bind to" = "127.0.0.1:19999"', NETDATA_NIX)
        self.assertNotIn("openFirewall", NETDATA_NIX)
        self.assertNotRegex(NETDATA_NIX, r'allow dashboard from" = "\*')


class NotLinkedBeforeOwnerReviewTests(unittest.TestCase):
    def test_gaze_netdata_slot_is_plain_parent_url(self):
        # Presets are linked into Gaze only after owner visual review: the
        # example slot must still point at the bare parent, with no preset
        # fragment, chart id or saved-view parameter.
        line = next(l for l in GAZE_EXAMPLE.splitlines() if "Netdata parent" in l)
        self.assertIn("https://netdata.home.alienrobot.org", line)
        self.assertNotRegex(line, r"https://netdata\.home\.alienrobot\.org[/#?]")

    def test_recall_controller_does_not_embed_dashboards_or_launch(self):
        self.assertNotRegex(RECALL, r"(?i)netdata")
        self.assertNotIn("callDBus(\"org.freedesktop", RECALL.split("function gazeRect")[1]
                         .split("// Shell loader checks")[0])

    def test_no_secret_material_in_scope(self):
        # Firefox web-app window classes (firefox.webapp-<uuid>) are public
        # window identifiers, not secrets; strip them before scanning.
        for name, text in SCOPED.items():
            text = re.sub(r"firefox\.webapp-[0-9A-Fa-f-]+", "", text)
            self.assertNotRegex(text, r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-"
                                      r"[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}", name)


if __name__ == "__main__":
    unittest.main()
