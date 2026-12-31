"""Offline safety tests for named Planes (Prime, Gaze, Games) in the KWin
recall controller (nixos-helix#203).

Ported from #216's tests onto the #208 controller that Helix runs: the same
safety properties (fail closed on empty configuration, ambiguity, fullscreen
windows and the wrong display; exact restoration of minimized, border and
geometry state; no polling and no launching during Plane transitions) plus
partial application availability and idempotent repeated keys. Mocked KWin
surface only; this is not live compositor qualification.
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
let clock = 1700000000000;
class QTimer {
  constructor() { this.timeout = {connect: cb => { this.cb = cb; }}; this.running = false; timers.push(this); }
  start() { this.running = true; } stop() { this.running = false; }
}
const output = {name: "DP-3", geometry: {x: 0, y: 0, width: 3840, height: 2160}};
const other = {name: "HDMI-1", geometry: {x: 3840, y: 0, width: 1920, height: 1080}};
const desktop = {name: "Desktop 1"};
const mk = o => Object.assign({normalWindow: true, output, desktops: [desktop],
  onAllDesktops: false, minimized: false, noBorder: false, fullScreen: false,
  moveable: true, resizeable: true, minimizeable: true, maximizeMode: 0, tile: null,
  caption: "", resourceName: "", frameGeometry: {x: 5, y: 6, width: 7, height: 8}}, o,
  o.output === "other" ? {output: other} : {});
const wins = [];
const shortcuts = {};
const launches = [];
const workspace = {screens: [output, other], desktops: [desktop], currentDesktop: desktop,
  windowList: () => wins, raiseWindow: () => {}, activeWindow: null};
const globals = {QTimer, workspace, console: {warn() {}, log() {}},
  registerShortcut: (n, t, k, f) => { shortcuts[n] = {key: k, f}; },
  // A started unit maps fx.launchOpens (the launcher's windows) at once, like a real launch.
  callDBus: (...a) => { launches.push(a[4]); for (const w of fx.launchOpens || []) wins.push(mk(w)); }, Date: {now: () => clock}};
if (fx.panelInset) globals.helixPanelInset = fx.panelInset;
if (fx.gaze) globals.helixGazeConfig = fx.gaze;
if (fx.games) globals.helixGamesConfig = fx.games;
const ctx = vm.createContext(globals);
const api = vm.runInContext(src + "\n;({layout})", ctx);
if (fx.prime) for (const s of api.layout)
  wins.push(mk({resourceClass: s.app, minimized: s.minimized,
    frameGeometry: {x: s.x, y: s.y, width: s.width, height: s.height}}));
for (const w of fx.windows || []) wins.push(mk(w));
const strip = () => JSON.stringify(wins.map(w => Object.assign({}, w, {output: w.output.name})));
// QTimer semantics: a singleShot timer stops when it fires; a repeating one runs until stopped. Each tick is 500 ms.
const flush = () => { for (let i = 0; i < 400; i++) { const t = timers.find(t => t.running); if (!t) return; clock += 500; if (t.singleShot) t.running = false; t.cb(); } };
const states = [strip()];
for (const step of fx.steps) {
  if (step.fullscreen !== undefined) Object.assign(wins[step.fullscreen], {fullScreen: true, minimized: false});
  else if (step.open) wins.push(mk(step.open));
  else shortcuts[step].f();
  flush();
  states.push(strip());
}
console.log(JSON.stringify({states, launches,
  shortcuts: Object.fromEntries(Object.entries(shortcuts).map(([k, v]) => [k, v.key]))}));
"""

HAVE_NODE = shutil.which("node") is not None
GAZE = "HelixNamedPlaneGaze"
GAMES = "HelixNamedPlaneGames"
PRIME = "HelixNamedPlanePrime"
RECALL = "HelixDesktopPrimeRecall"
PLANE = "HelixDesktopPrimePlane"


def run(fixture):
    with tempfile.TemporaryDirectory() as d:
        h = pathlib.Path(d) / "h.js"
        h.write_text(HARNESS)
        out = subprocess.run(["node", str(h), str(SCRIPT), json.dumps(fixture)],
                             capture_output=True, text=True, check=True, cwd=d).stdout
    r = json.loads(out)
    r["states"] = [json.loads(s) for s in r["states"]]
    return r


def win(app, **kw):
    return dict(resourceClass=app, **kw)


def by_class(state):
    return {w["resourceClass"]: w for w in state}


STEAM, HEROIC = "steam", "com.heroicgameslauncher.hgl"
BASE = [win("firefox"), win(STEAM), win(HEROIC), win("signal")]
ARCADE = {"hamcade": {"app": "es-de", "resourceName": "es-de"}}
LEFT = {"x": 0, "y": 0, "width": 1919, "height": 2160}


class StaticTests(unittest.TestCase):
    def test_prime_geometry_and_live_shortcuts_preserved(self):
        for s in ('"Meta+Num+1", recall', '"Meta+Num+0", togglePlane',
                  '"Meta+Num+2", toggleGaze', '"Meta+Num+3", toggleGames',
                  '"x": 1919', '"height": 2160'):
            self.assertIn(s, SRC)

    def test_meta_f10_not_claimed(self):
        # Meta+F10 is in KWin's default binding set for Present Windows (all
        # desktops); the live keys are the numeric keypad.
        self.assertNotIn('"Meta+F10"', SRC)

    def test_no_polling_or_launch_in_plane_transitions(self):
        start = SRC.index("function gazeRect")
        end = SRC.index("// Shell loader checks")
        # requestGaze is the single, owner-requested exception (2026-12-25): it launches a missing Gaze window's
        # unit when Gaze is selected. No transition itself (enter/leave Gaze or Games) launches or polls.
        launch_start = SRC.index("// A slot whose window is not open is launched")
        launch_end = SRC.index("function toggleGaze")
        body = SRC[start:launch_start] + SRC[launch_end:end]
        for bad in ("callDBus", "poll.start", "currentDesktop=", "currentDesktop =",
                    "desktops=", "desktops ="):
            self.assertNotIn(bad, body)
        # The only timers are the one-shot post-transition verifications.
        self.assertEqual(body.count("new QTimer()"), 2)
        launcher = SRC[launch_start:launch_end]
        self.assertEqual(launcher.count("callDBus("), 1)
        self.assertIn('fullscreenPresent(ctx, "Gaze")', launcher)
        self.assertEqual(launcher.count("new QTimer()"), 1)


@unittest.skipUnless(HAVE_NODE, "node unavailable")
class FixtureTests(unittest.TestCase):
    def unchanged(self, r, i=-1):
        self.assertEqual(r["states"][i], r["states"][0])

    def test_shortcut_registration(self):
        r = run({"windows": BASE, "steps": []})
        self.assertEqual(r["shortcuts"][RECALL], "Meta+Num+1")
        self.assertEqual(r["shortcuts"][PLANE], "Meta+Num+0")
        self.assertEqual(r["shortcuts"][GAMES], "Meta+Num+3")
        self.assertNotIn(GAZE, r["shortcuts"])  # Gaze only once commissioned
        self.assertEqual(r["shortcuts"][PRIME], "")

    def test_gaze_unconfigured_is_noop(self):
        r = run({"windows": BASE, "panelInset": 49, "steps": [PRIME]})
        self.unchanged(r)

    def test_games_with_no_gaming_window_fails_closed(self):
        r = run({"windows": [win("firefox"), win("signal")], "steps": [GAMES]})
        self.unchanged(r)

    def test_games_partial_availability(self):
        # Heroic and hamCade absent: Steam alone takes the left region.
        r = run({"windows": [win("firefox"), win(STEAM), win("signal")],
                 "games": ARCADE, "steps": [GAMES, PRIME]})
        s = by_class(r["states"][1])
        self.assertTrue(s["firefox"]["minimized"])
        self.assertEqual(s[STEAM]["frameGeometry"], LEFT)
        self.assertTrue(s[STEAM]["noBorder"])
        self.unchanged(r)

    def test_games_switch_repeat_and_return_restores(self):
        w = BASE + [win("es-de", resourceName="es-de")]
        r = run({"windows": w, "games": ARCADE, "steps": [GAMES, GAMES, PRIME]})
        s = by_class(r["states"][1])
        self.assertTrue(s["firefox"]["minimized"])
        for app in (STEAM, HEROIC, "es-de"):
            self.assertEqual(s[app]["frameGeometry"], LEFT)
        self.assertEqual(s["signal"], by_class(r["states"][0])["signal"])
        self.assertEqual(r["states"][2], r["states"][1])  # repeated key: idempotent
        self.unchanged(r)
        self.assertEqual(r["launches"], [])

    def test_prior_minimized_and_border_state_preserved(self):
        w = [win("firefox", minimized=True, noBorder=True), win(STEAM, minimized=True),
             win(HEROIC, noBorder=True), win("signal")]
        r = run({"windows": w, "steps": [GAMES, PRIME]})
        self.unchanged(r)

    def test_ambiguous_identity_fails_closed(self):
        r = run({"windows": BASE + [win("es-de", resourceName="es-de")] * 2,
                 "games": ARCADE, "steps": [GAMES]})
        self.unchanged(r)
        r = run({"windows": BASE + [win(STEAM)], "steps": [GAMES]})
        self.unchanged(r)

    def test_fullscreen_game_never_moved(self):
        w = BASE + [win("somegame", fullScreen=True)]
        for step in (GAMES, RECALL, PLANE):
            r = run({"windows": w, "steps": [step]})
            self.unchanged(r)
            self.assertEqual(r["launches"], [])

    def assert_untouched_by_everything(self, windows, prime=False):
        for step in (RECALL, PLANE, GAMES):
            r = run({"windows": windows, "prime": prime, "panelInset": 49, "steps": [step]})
            self.unchanged(r)
            self.assertEqual(r["launches"], [])

    def test_steam_big_picture_alone(self):
        # Big Picture is class "steam": managed, yet it must never be
        # un-fullscreened, moved or covered.
        w = [win("firefox"), win(STEAM, fullScreen=True), win(HEROIC), win("signal")]
        self.assert_untouched_by_everything(w)

    def test_steam_big_picture_with_steam_main_window(self):
        w = BASE + [win(STEAM, fullScreen=True, caption="Steam Big Picture Mode")]
        self.assert_untouched_by_everything(w)

    def test_firefox_fullscreen_video(self):
        w = [win("firefox", fullScreen=True), win(STEAM), win(HEROIC), win("signal")]
        self.assert_untouched_by_everything(w)

    def test_fullscreen_prime_window_with_full_layout(self):
        # Every Prime window present; one of them (Firefox) is fullscreen.
        fx = {"prime": True, "panelInset": 49, "steps": [{"fullscreen": 2}, RECALL, PLANE]}
        r = run(fx)
        self.assertEqual(r["states"][2], r["states"][1])
        self.assertEqual(r["states"][3], r["states"][1])

    def test_left_open_spectacle_capture_does_not_block(self):
        # 2026-12-23 and 2026-12-25: an "Unsaved*" Spectacle capture left
        # fullscreen on DP-3 refused every Plane shortcut. A screenshot tool
        # is never a game or video: recall proceeds and leaves Spectacle alone.
        snap = win("org.kde.spectacle", fullScreen=True, caption="Unsaved* \u2014 Spectacle")
        plain = run({"windows": BASE, "steps": [RECALL]})
        r = run({"windows": BASE + [snap], "steps": [RECALL]})
        self.assertNotEqual(r["states"][1][:4], r["states"][0][:4])
        self.assertEqual(r["states"][1][:4], plain["states"][1])
        self.assertEqual(r["states"][1][4], r["states"][0][4])

    def test_game_still_blocks_beside_spectacle(self):
        snap = win("org.kde.spectacle", fullScreen=True)
        w = BASE + [snap, win("somegame", fullScreen=True)]
        for step in (GAMES, RECALL, PLANE):
            r = run({"windows": w, "steps": [step]})
            self.unchanged(r)

    def test_fullscreen_game_blocks_return(self):
        w = BASE + [win("somegame", minimized=True)]
        r = run({"windows": w, "steps": [GAMES, {"fullscreen": 4}, PRIME, RECALL]})
        self.assertEqual(r["states"][3], r["states"][2])
        self.assertEqual(r["states"][4], r["states"][2])

    def test_wrong_display_fails_closed(self):
        r = run({"windows": BASE + [win("es-de", resourceName="es-de", output="other")],
                 "games": ARCADE, "steps": [GAMES]})
        self.unchanged(r)

    def gaze_fixture(self, slots, extra):
        return {"prime": True, "panelInset": 49, "gaze": {"slots": slots},
                "windows": extra}

    def test_gaze_partial_optional_slot(self):
        slots = [{"app": "firefox.webapp-obs", "resourceName": "obs", "cell": 0},
                 {"app": "firefox.webapp-net", "resourceName": "net", "cell": 1,
                  "optional": True}]
        fx = self.gaze_fixture(slots, [win("firefox.webapp-obs", resourceName="obs",
                                           minimized=True)])
        fx["steps"] = [GAZE, GAZE, PRIME]
        r = run(fx)
        self.assertEqual(r["shortcuts"][GAZE], "Meta+Num+2")
        s = by_class(r["states"][1])
        self.assertFalse(s["firefox.webapp-obs"]["minimized"])
        self.assertEqual(s["firefox.webapp-obs"]["frameGeometry"]["width"], 1919)
        self.assertTrue(s["com.mitchellh.ghostty"]["minimized"])
        self.assertEqual(r["states"][2], r["states"][1])
        self.unchanged(r)
        self.assertEqual(r["launches"], [])

    LAUNCHED = [{"app": "org.helix.estate", "caption": "Estate · Hosts", "cell": 0,
                 "launchUnit": "helix-gaze-launch-0.service"},
                {"app": "org.helix.estate", "caption": "Estate · Bagger", "cell": 1,
                 "launchUnit": "helix-gaze-launch-0.service"}]

    def test_gaze_launches_missing_windows_once_then_enters(self):
        fx = self.gaze_fixture(self.LAUNCHED, [])
        fx["launchOpens"] = [{"resourceClass": "org.helix.estate", "caption": "Estate · Hosts"},
                             {"resourceClass": "org.helix.estate", "caption": "Estate · Bagger"}]
        fx["steps"] = [GAZE]
        r = run(fx)
        # Two slots share one launcher: one unit start, not two.
        self.assertEqual(r["launches"], ["helix-gaze-launch-0.service"])
        s = by_class(r["states"][-1])
        self.assertTrue(s["com.mitchellh.ghostty"]["minimized"])
        hosts = [w for w in r["states"][-1] if w["caption"] == "Estate · Hosts"][0]
        self.assertEqual(hosts["frameGeometry"]["width"], 1919)
        self.assertFalse(hosts["minimized"])

    def test_gaze_launch_timeout_fails_closed(self):
        fx = self.gaze_fixture(self.LAUNCHED, [])
        fx["steps"] = [GAZE]
        r = run(fx)
        self.assertEqual(r["launches"], ["helix-gaze-launch-0.service"])
        self.unchanged(r)

    def test_gaze_present_windows_launch_nothing(self):
        fx = self.gaze_fixture(self.LAUNCHED, [win("org.helix.estate", caption="Estate · Hosts"),
                                               win("org.helix.estate", caption="Estate · Bagger")])
        fx["steps"] = [GAZE]
        r = run(fx)
        self.assertEqual(r["launches"], [])
        self.assertTrue(by_class(r["states"][1])["com.mitchellh.ghostty"]["minimized"])

    def test_gaze_never_launches_over_fullscreen(self):
        fx = self.gaze_fixture(self.LAUNCHED, [win("somegame", fullScreen=True)])
        fx["steps"] = [GAZE]
        r = run(fx)
        self.assertEqual(r["launches"], [])
        self.unchanged(r)

    def test_gaze_required_slot_absent_fails_closed(self):
        slots = [{"app": "firefox.webapp-obs", "resourceName": "obs", "cell": 0},
                 {"app": "firefox.webapp-net", "resourceName": "net", "cell": 1}]
        fx = self.gaze_fixture(slots, [win("firefox.webapp-obs", resourceName="obs")])
        fx["steps"] = [GAZE]
        self.unchanged(run(fx))

    def test_recall_idempotent_and_launch_free_when_complete(self):
        r = run({"prime": True, "panelInset": 49, "steps": [RECALL, RECALL]})
        self.assertEqual(r["states"][2], r["states"][1])
        self.assertEqual(r["launches"], [])
        ghostty = by_class(r["states"][1])["com.mitchellh.ghostty"]
        self.assertEqual(ghostty["frameGeometry"]["y"], 49)  # panel reservation


if __name__ == "__main__":
    unittest.main()
