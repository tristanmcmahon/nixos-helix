"""Offline tests for named planes (Gaze, Games) in the KWin recall controller."""
import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = (ROOT / "config/workspace/recall.js").read_text()

HARNESS = r"""
const vm = require("vm");
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const fixture = JSON.parse(process.argv[3]);
const shortcuts = {};
class QTimer { constructor(){ this.timeout = {connect(){}}; } start(){} stop(){} }
const output = {name: "DP-3", geometry: {x: 0, y: 0, width: 3840, height: 2160}};
const desktop = {name: "Desktop 1"};
const mk = o => Object.assign({normalWindow: true, output, desktops: [desktop],
  onAllDesktops: false, minimized: false, noBorder: false, fullScreen: false,
  moveable: true, resizeable: true, caption: "",
  frameGeometry: {x: 5, y: 6, width: 7, height: 8}}, o);
const wins = fixture.windows.map(mk);
const raised = [];
const workspace = {screens: [output], desktops: [desktop], currentDesktop: desktop,
  windowList: () => wins, raiseWindow: w => raised.push(w), activeWindow: null};
const ctx = vm.createContext({QTimer, workspace, console: {warn(){}},
  registerShortcut: (n, t, k, f) => { shortcuts[n] = {key: k, f}; },
  callDBus: () => { throw new Error("launch attempted"); }, Date});
const api = vm.runInContext(src + "\n;({planes, switchPlane, returnToPrime})", ctx);
for (const [i, s] of (fixture.slots || []).entries()) api.planes[fixture.plane].slots.push(s);
if (fixture.hamcade) api.planes.games.slots[2].app = fixture.hamcade;
const before = JSON.stringify(wins);
for (const step of fixture.steps) {
  if (step === "return") api.returnToPrime(); else api.switchPlane(step);
}
console.log(JSON.stringify({before, wins, shortcuts: Object.fromEntries(
  Object.entries(shortcuts).map(([k, v]) => [k, v.key])), raised: raised.length}));
"""

HAVE_NODE = shutil.which("node") is not None


def run(fixture):
    with tempfile.TemporaryDirectory() as d:
        h = pathlib.Path(d) / "h.js"
        h.write_text(HARNESS)
        out = subprocess.run(["node", str(h), str(ROOT / "config/workspace/recall.js"),
                              json.dumps(fixture)], capture_output=True, text=True,
                             check=True, cwd=d).stdout
    return json.loads(out)


def win(app, **kw):
    return dict(resourceClass=app, **kw)


BASE = [win("firefox"), win("steam"), win("com.heroicgameslauncher.hgl"),
        win("signal")]


class StaticTests(unittest.TestCase):
    def test_prime_geometry_and_shortcuts_preserved(self):
        for s in ("Meta+Pause", "Meta+ScrollLock", "HelixDesktopPrimeRecall",
                  "HelixDesktopPrimePlane", '"x": 1919', '"height": 2160'):
            self.assertIn(s, SRC)

    def test_plane_shortcuts(self):
        self.assertIn('key: "Meta+F10"', SRC)
        self.assertIn('key: "Meta+F11"', SRC)

    def test_no_polling_or_launch_in_plane_switch(self):
        body = SRC[SRC.index("function switchPlane"):SRC.index("function returnToPrime")]
        for bad in ("callDBus", "QTimer", "currentDesktop", "desktops ="):
            self.assertNotIn(bad, body)

    def test_gaze_fails_closed_until_configured(self):
        self.assertIn("gaze: {title: \"Gaze\", key: \"Meta+F10\", hide: [], slots: []}", SRC)


@unittest.skipUnless(HAVE_NODE, "node unavailable")
class FixtureTests(unittest.TestCase):
    def test_gaze_empty_is_noop(self):
        r = run({"windows": BASE, "plane": "gaze", "steps": ["gaze"]})
        self.assertEqual(json.dumps(r["wins"]), r["before"])

    def test_games_without_hamcade_identity_fails_closed(self):
        r = run({"windows": BASE, "plane": "games", "steps": ["games"]})
        self.assertEqual(json.dumps(r["wins"]), r["before"])

    def test_games_switch_and_return_restores(self):
        w = BASE + [win("hamcade")]
        r = run({"windows": w, "plane": "games", "hamcade": "hamcade",
                 "steps": ["games"]})
        by = {x["resourceClass"]: x for x in r["wins"]}
        self.assertTrue(by["firefox"]["minimized"])
        self.assertEqual(by["steam"]["frameGeometry"]["width"], 1919)
        self.assertFalse(by["signal"]["minimized"])
        self.assertEqual(by["signal"]["frameGeometry"], {"x": 5, "y": 6, "width": 7, "height": 8})
        r = run({"windows": w, "plane": "games", "hamcade": "hamcade",
                 "steps": ["games", "return"]})
        self.assertEqual(json.dumps(r["wins"]), r["before"])
        r = run({"windows": w, "plane": "games", "hamcade": "hamcade",
                 "steps": ["games", "games"]})
        self.assertEqual(json.dumps(r["wins"]), r["before"])

    def test_prior_minimized_state_preserved(self):
        w = [win("firefox", minimized=True, noBorder=True)] + BASE[1:] + [win("hamcade")]
        r = run({"windows": w, "plane": "games", "hamcade": "hamcade",
                 "steps": ["games", "return"]})
        self.assertEqual(json.dumps(r["wins"]), r["before"])

    def test_ambiguous_identity_fails_closed(self):
        w = BASE + [win("hamcade"), win("hamcade")]
        r = run({"windows": w, "plane": "games", "hamcade": "hamcade",
                 "steps": ["games"]})
        self.assertEqual(json.dumps(r["wins"]), r["before"])

    def test_fullscreen_game_blocks_switch(self):
        w = BASE + [win("hamcade"), win("somegame", fullScreen=True)]
        r = run({"windows": w, "plane": "games", "hamcade": "hamcade",
                 "steps": ["games"]})
        self.assertEqual(json.dumps(r["wins"]), r["before"])

    def test_gaze_configured_slot(self):
        w = BASE + [win("netdata-view", caption="Netdata")]
        slot = {"name": "netdata", "app": "netdata-view", "caption": "Netdata",
                "x": 1919, "y": 0, "width": 1921, "height": 856}
        r = run({"windows": w, "plane": "gaze", "slots": [slot], "steps": ["gaze"]})
        by = {x["resourceClass"]: x for x in r["wins"]}
        self.assertEqual(by["netdata-view"]["frameGeometry"]["x"], 1919)
        r = run({"windows": w, "plane": "gaze", "slots": [slot], "steps": ["gaze", "return"]})
        self.assertEqual(json.dumps(r["wins"]), r["before"])

    def test_wrong_display_fails_closed(self):
        w = BASE + [win("hamcade", output={"name": "HDMI-1"})]
        r = run({"windows": w, "plane": "games", "hamcade": "hamcade",
                 "steps": ["games"]})
        self.assertEqual(json.dumps(r["wins"]), r["before"])


if __name__ == "__main__":
    unittest.main()
