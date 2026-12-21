"""Desktop Prime: hamYak is the sole messaging slot (nixos-helix#223).

Offline tests on a mocked KWin surface under node's vm module. This is NOT
qualification on a real KWin JS engine and NOT physical evidence.

Attended verification (owner, on the live Helix session; nothing here
deploys, reboots or touches live state):
  1. Log in fresh. Expect hamYak (org.helix.hamYak) in the lower-right
     region and no standalone Signal or Google Chat window launched.
  2. Press Meta+Num+1 twice. Expect no second hamYak and unchanged geometry.
  3. Meta+Num+3 (Games), Meta+Num+2 (Gaze, if commissioned), then the Prime
     return key. Expect the panel inset and the left/right layout restored.
  4. Temporarily hide the hamYak desktop entry (do not uninstall anything).
     Recall should log "hamyak window did not appear; ... no standalone
     fallback launched" and still launch nothing else.
  5. Run scripts/workspace-capture.sh in real KWin and check the journal for
     "Expected token" compile errors (not fixed here; see accounting).
"""
import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "config/workspace/recall.js"
SRC = SCRIPT.read_text()

HARNESS = r"""
const vm = require("vm");
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");
const fx = JSON.parse(process.argv[3]);
const timers = [];
class QTimer {
  constructor() { this.timeout = {connect: cb => { this.cb = cb; }}; this.running = false; timers.push(this); }
  start() { this.running = true; } stop() { this.running = false; }
}
const output = {name: "DP-3", geometry: {x: 0, y: 0, width: 3840, height: 2160}};
const desktop = {name: "Desktop 1"};
const mk = o => Object.assign({normalWindow: true, output, desktops: [desktop],
  onAllDesktops: false, minimized: false, noBorder: false, fullScreen: false,
  moveable: true, resizeable: true, minimizeable: true, maximizeMode: 0, tile: null,
  caption: "", resourceName: "", frameGeometry: {x: 5, y: 6, width: 7, height: 8}}, o);
const wins = [];
const shortcuts = {};
const launches = [];
const warns = [];
const clock = {t: 1000000};
const workspace = {screens: [output], desktops: [desktop], currentDesktop: desktop,
  windowList: () => wins, raiseWindow: () => {}, activeWindow: null};
const globals = {QTimer, workspace, console: {warn: m => warns.push(String(m)), log() {}},
  registerShortcut: (n, t, k, f) => { shortcuts[n] = {key: k, f}; },
  callDBus: (...a) => { launches.push(a[4]); }, Date: {now: () => clock.t}};
if (fx.panelInset) globals.helixPanelInset = fx.panelInset;
if (fx.gaze) globals.helixGazeConfig = fx.gaze;
if (fx.games) globals.helixGamesConfig = fx.games;
if (fx.flag) globals.desktopPrimeHamYak = true;
const ctx = vm.createContext(globals);
const api = vm.runInContext(src + "\n;({layout})", ctx);
const skip = new Set(fx.omit || []);
if (fx.prime) for (const s of api.layout) if (!skip.has(s.name))
  wins.push(mk({resourceClass: s.app, minimized: s.minimized,
    frameGeometry: {x: s.x, y: s.y, width: s.width, height: s.height}}));
for (const w of fx.windows || []) wins.push(mk(w));
const strip = () => JSON.stringify(wins.map(w => Object.assign({}, w, {output: w.output.name})));
const flush = () => { for (let i = 0; i < 20; i++) { const t = timers.find(t => t.running); if (!t) return; t.running = false; t.cb(); } };
const states = [strip()];
for (const step of fx.steps) {
  if (step.advance !== undefined) { clock.t += step.advance; timers[0].cb(); }
  else shortcuts[step].f();
  flush();
  states.push(strip());
}
console.log(JSON.stringify({states, launches, warns, layout: api.layout.map(s => s.name)}));
"""

HAVE_NODE = shutil.which("node") is not None
RECALL = "HelixDesktopPrimeRecall"
GAMES = "HelixNamedPlaneGames"
GAZE = "HelixNamedPlaneGaze"
PRIME = "HelixNamedPlanePrime"
UNIT = "helix-prime-preview-%s.service"


def run(fixture):
    with tempfile.TemporaryDirectory() as d:
        h = pathlib.Path(d) / "h.js"
        h.write_text(HARNESS)
        out = subprocess.run(["node", str(h), str(SCRIPT), json.dumps(fixture)],
                             capture_output=True, text=True, check=True, cwd=d).stdout
    r = json.loads(out)
    r["states"] = [json.loads(s) for s in r["states"]]
    return r


def by_class(state):
    return {w["resourceClass"]: w for w in state}


HAMYAK = "org.helix.hamYak"
STANDALONE = [{"resourceClass": "signal"},
              {"resourceClass": "firefox.webapp-5c7fd9c2-aa82-4517-b09d-9267515e6561"}]


class StaticTests(unittest.TestCase):
    def test_hamyak_sole_messaging_identity(self):
        self.assertNotIn('"name": "signal"', SRC)
        self.assertNotIn('"name": "google-chat"', SRC)
        self.assertNotIn("5c7fd9c2", SRC)
        self.assertEqual(SRC.count('"app": "org.helix.hamYak"'), 1)

    def test_no_syntax_beyond_plain_engine_subset(self):
        # Spread syntax is what broke the capture script in real KWin; keep
        # the controller free of it too.
        self.assertNotIn("...", SRC)

    def test_shortcuts_preserved(self):
        for s in ('"Meta+Num+1", recall', '"Meta+Num+0", togglePlane',
                  '"Meta+Num+2", toggleGaze', '"Meta+Num+3", toggleGames'):
            self.assertIn(s, SRC)


@unittest.skipUnless(HAVE_NODE, "node unavailable")
class FixtureTests(unittest.TestCase):
    def test_layout_has_hamyak_only_messaging(self):
        for flag in (False, True):
            r = run({"flag": flag, "steps": []})
            self.assertIn("hamyak", r["layout"])
            self.assertNotIn("signal", r["layout"])
            self.assertNotIn("google-chat", r["layout"])

    def test_cold_login_launches_only_hamyak_for_messaging(self):
        for flag in (False, True):
            r = run({"flag": flag, "steps": [RECALL]})
            self.assertIn(UNIT % "hamyak", r["launches"])
            self.assertNotIn(UNIT % "signal", r["launches"])
            self.assertNotIn(UNIT % "google-chat", r["launches"])
            self.assertEqual(len(r["launches"]), 8)

    def test_standalone_windows_never_replace_hamyak_and_are_untouched(self):
        r = run({"prime": True, "omit": ["hamyak"], "windows": STANDALONE,
                 "steps": [RECALL]})
        self.assertEqual(r["launches"], [UNIT % "hamyak"])
        before = by_class(r["states"][0])
        after = by_class(r["states"][1])
        for w in STANDALONE:
            self.assertEqual(after[w["resourceClass"]], before[w["resourceClass"]])

    def test_missing_hamyak_launcher_reports_clear_failure(self):
        r = run({"prime": True, "omit": ["hamyak"], "windows": STANDALONE,
                 "steps": [RECALL, {"advance": 31000}]})
        self.assertEqual(r["launches"], [UNIT % "hamyak"])
        self.assertTrue(any("hamyak window did not appear" in w and
                            "no standalone fallback" in w for w in r["warns"]), r["warns"])

    def test_repeated_recall_is_idempotent_and_launch_free(self):
        r = run({"prime": True, "panelInset": 49, "steps": [RECALL, RECALL, RECALL]})
        self.assertEqual(r["states"][2], r["states"][1])
        self.assertEqual(r["states"][3], r["states"][1])
        self.assertEqual(r["launches"], [])
        s = by_class(r["states"][1])
        self.assertEqual(s[HAMYAK]["frameGeometry"],
                         {"x": 1919, "y": 1532, "width": 1921, "height": 628})
        self.assertEqual(s["com.mitchellh.ghostty"]["frameGeometry"]["y"], 49)

    def test_flagged_layout_keeps_exact_halves(self):
        r = run({"flag": True, "prime": True, "panelInset": 49, "steps": [RECALL]})
        s = by_class(r["states"][1])
        self.assertEqual(s[HAMYAK]["frameGeometry"],
                         {"x": 1920, "y": 1532, "width": 1920, "height": 628})
        self.assertEqual(s["firefox"]["frameGeometry"]["width"], 1920)

    def test_games_and_gaze_round_trip_preserve_layout(self):
        slots = [{"app": "firefox.webapp-obs", "resourceName": "obs", "cell": 0}]
        fx = {"prime": True, "panelInset": 49, "gaze": {"slots": slots},
              "windows": [{"resourceClass": "firefox.webapp-obs", "resourceName": "obs",
                           "minimized": True}],
              "steps": [RECALL, GAMES, PRIME, GAZE, PRIME]}
        r = run(fx)
        self.assertEqual(r["launches"], [])
        recalled = r["states"][1]
        games = by_class(r["states"][2])
        self.assertTrue(games["firefox"]["minimized"])
        self.assertEqual(games[HAMYAK], by_class(recalled)[HAMYAK])
        self.assertEqual(r["states"][3], recalled)
        gaze = by_class(r["states"][4])
        self.assertTrue(gaze[HAMYAK]["minimized"])
        self.assertTrue(gaze["com.mitchellh.ghostty"]["minimized"])
        self.assertEqual(r["states"][5], recalled)

    def test_absent_games_launchers_stay_absent(self):
        r = run({"prime": True, "omit": ["steam", "heroic"], "panelInset": 49,
                 "steps": [GAMES]})
        self.assertEqual(r["states"][1], r["states"][0])  # nothing to substitute
        self.assertEqual(r["launches"], [])

    def test_fullscreen_refusal_preserved(self):
        r = run({"prime": True, "windows": [{"resourceClass": "somegame",
                                             "fullScreen": True}],
                 "steps": [RECALL]})
        self.assertEqual(r["states"][1], r["states"][0])
        self.assertEqual(r["launches"], [])


if __name__ == "__main__":
    unittest.main()
