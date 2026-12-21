"""Offline tests for nixos-helix#223: hamYak is the sole Prime messaging slot.

Mocked KWin surface under node only. This is NOT real-KWin qualification and
the real KWin JS engine (QJSEngine) was not exercised.

Not covered here (outside the allowed files): scripts/workspace-capture.sh
(object-spread fix) and the scripts/workspace-recall.sh login fallback.

Attended verification (owner, on the live session; nothing here deploys):
 1. Deploy through the normal isolated path; do not reboot automatically.
 2. Confirm org.helix.hamYak.desktop exists; check
    ~/.config/helix/desktop-prime-hamyak and ~/.config/autostart for Signal or
    Google Chat entries (inspect only).
 3. Log in cold. journalctl --user -b | grep DESKTOP_PRIME must show
    "requesting hamyak" and never "requesting signal" or "google-chat".
 4. Press Meta+Num+1 twice; the layout must not change. Meta+Num+0 toggles
    Plane mode, Meta+Num+3 Games, Meta+Num+2 Gaze if commissioned.
 5. Run scripts/workspace-capture.sh; hamYak must read (1920,1532,1920,628)
    on DP-3 and the capture must succeed without any workaround.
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
const workspace = {screens: [output], desktops: [desktop], currentDesktop: desktop,
  windowList: () => wins, raiseWindow: () => {}, activeWindow: null};
const globals = {QTimer, workspace,
  console: {warn: m => warns.push(String(m)), log() {}},
  registerShortcut: (n, t, k, f) => { shortcuts[n] = {key: k, f}; },
  callDBus: (...a) => { if (fx.dbusThrows) throw new Error("no such unit"); launches.push(a[4]); }, Date};
for (const k of Object.keys(fx.globals || {})) globals[k] = fx.globals[k];
const ctx = vm.createContext(globals);
const api = vm.runInContext(src + "\n;({layout})", ctx);
if (fx.prime) for (const s of api.layout)
  wins.push(mk({resourceClass: s.app, minimized: s.minimized,
    frameGeometry: {x: s.x, y: s.y, width: s.width, height: s.height}}));
for (const w of fx.windows || []) wins.push(mk(w));
const flush = () => { for (let i = 0; i < 20; i++) { const t = timers.find(t => t.running); if (!t) return; t.running = false; t.cb(); } };
const states = [JSON.stringify(wins.map(w => Object.assign({}, w, {output: w.output.name})))];
for (const step of fx.steps) {
  shortcuts[step].f(); flush();
  states.push(JSON.stringify(wins.map(w => Object.assign({}, w, {output: w.output.name}))));
}
console.log(JSON.stringify({states, launches, warns, layout: api.layout}));
"""

HAVE_NODE = shutil.which("node") is not None
RECALL = "HelixDesktopPrimeRecall"
PLANE = "HelixDesktopPrimePlane"
GAMES = "HelixNamedPlaneGames"
SIGNAL = "signal"
GCHAT = "firefox.webapp-5c7fd9c2-aa82-4517-b09d-9267515e6561"
HAMYAK = "org.helix.hamYak"


def run(fixture):
    with tempfile.TemporaryDirectory() as d:
        h = pathlib.Path(d) / "h.js"
        h.write_text(HARNESS)
        out = subprocess.run(["node", str(h), str(SCRIPT), json.dumps(fixture)],
                             capture_output=True, text=True, check=True, cwd=d).stdout
    r = json.loads(out)
    r["states"] = [json.loads(s) for s in r["states"]]
    return r


class StaticTests(unittest.TestCase):
    def test_no_standalone_messaging_in_controller(self):
        self.assertNotIn("5c7fd9c2", SRC)
        self.assertNotIn('"app": "signal"', SRC)
        self.assertNotIn("google-chat", SRC)

    def test_no_object_spread_in_controller(self):
        # The KWin JS engine rejected object spread in the capture script; keep
        # the controller free of it too (array spread was removed with legacy).
        self.assertNotIn("...(", SRC)
        self.assertNotIn("{...", SRC)

    def test_preserved_keys_and_games_launchers(self):
        for s in ('"Meta+Num+1", recall', '"Meta+Num+0", togglePlane',
                  '"Meta+Num+3", toggleGames', '"Meta+Num+2", toggleGaze'):
            self.assertIn(s, SRC)
        # Prime launches only layout members; Games/Gaze never launch.
        self.assertEqual(SRC.count("callDBus("), 1)


@unittest.skipUnless(HAVE_NODE, "node unavailable")
class HamYakOnlyTests(unittest.TestCase):
    def layout(self, globals_=None):
        return run({"steps": [], "globals": globals_ or {}})["layout"]

    def test_layout_identical_with_or_without_loader_flag(self):
        # Missing marker / stale loader / --preview must not revive legacy slots.
        a = self.layout()
        b = self.layout({"desktopPrimeHamYak": True})
        self.assertEqual(a, b)
        apps = [s["app"] for s in a]
        self.assertIn(HAMYAK, apps)
        self.assertNotIn(SIGNAL, apps)
        self.assertNotIn(GCHAT, apps)
        self.assertEqual(len(a), 8)

    def test_exact_halves_geometry(self):
        g = {s["name"]: s for s in self.layout()}
        for n in ("heroic", "steam", "firefox"):
            self.assertEqual((g[n]["x"], g[n]["width"]), (0, 1920))
        self.assertEqual((g["hamyak"]["x"], g["hamyak"]["y"], g["hamyak"]["width"],
                          g["hamyak"]["height"]), (1920, 1532, 1920, 628))
        self.assertEqual((g["ghostty"]["y"], g["ghostty"]["height"]), (0, 856))
        self.assertEqual((g["hamtunes"]["y"], g["hamtunes"]["height"]), (856, 676))
        self.assertTrue(g["zed"]["minimized"] and g["dolphin"]["minimized"])

    def test_missing_hamyak_requests_only_hamyak(self):
        # Standalone messengers are running; hamYak is absent.
        r = run({"windows": [{"resourceClass": a} for a in
                             ("firefox", "steam", "com.heroicgameslauncher.hgl",
                              "com.hamology.hamTunes", "dev.zed.Zed", "org.kde.dolphin",
                              "com.mitchellh.ghostty", SIGNAL, GCHAT)],
                 "steps": [RECALL]})
        self.assertEqual(r["launches"], ["helix-prime-preview-hamyak.service"])
        # Standalone windows are neither launched, moved nor closed.
        for before, after in zip(r["states"][0], r["states"][1]):
            if before["resourceClass"] in (SIGNAL, GCHAT):
                self.assertEqual(before["frameGeometry"], after["frameGeometry"])

    def test_missing_hamyak_launcher_reports_clear_failure(self):
        r = run({"dbusThrows": True, "windows": [{"resourceClass": SIGNAL}],
                 "steps": [RECALL]})
        self.assertEqual(r["launches"], [])
        self.assertTrue(any("launcher unavailable for" in m and "hamyak" in m
                            for m in r["warns"]), r["warns"])
        self.assertFalse(any("signal" in m.lower() and "request" in m for m in r["warns"]))

    def test_repeated_recall_idempotent_and_launch_free(self):
        r = run({"prime": True, "globals": {"helixPanelInset": 49},
                 "steps": [RECALL, RECALL, RECALL]})
        self.assertEqual(r["states"][2], r["states"][1])
        self.assertEqual(r["states"][3], r["states"][1])
        self.assertEqual(r["launches"], [])


@unittest.skipUnless(HAVE_NODE, "node unavailable")
class PreservedBehaviourTests(unittest.TestCase):
    def by(self, state):
        return {w["resourceClass"]: w for w in state}

    def test_panel_inset_and_geometry_after_recall(self):
        r = run({"prime": True, "globals": {"helixPanelInset": 49}, "steps": [RECALL]})
        s = self.by(r["states"][1])
        self.assertEqual(s["com.mitchellh.ghostty"]["frameGeometry"],
                         {"x": 1920, "y": 49, "width": 1920, "height": 807})
        self.assertEqual(s[HAMYAK]["frameGeometry"],
                         {"x": 1920, "y": 1532, "width": 1920, "height": 628})
        self.assertEqual(s["firefox"]["frameGeometry"],
                         {"x": 0, "y": 0, "width": 1920, "height": 2160})

    def test_games_and_plane_do_not_launch_or_touch_hamyak(self):
        r = run({"prime": True, "globals": {"helixPanelInset": 49},
                 "steps": [RECALL, GAMES, GAMES]})
        self.assertEqual(r["launches"], [])
        self.assertEqual(self.by(r["states"][3])[HAMYAK],
                         self.by(r["states"][1])[HAMYAK])
        self.assertTrue(self.by(r["states"][2])["firefox"]["minimized"])

    def test_plane_mode_keeps_hamyak_region(self):
        r = run({"prime": True, "globals": {"helixPanelInset": 49},
                 "steps": [RECALL, PLANE]})
        self.assertEqual(self.by(r["states"][2])[HAMYAK]["frameGeometry"],
                         self.by(r["states"][1])[HAMYAK]["frameGeometry"])
        self.assertTrue(self.by(r["states"][2])[HAMYAK]["noBorder"])

    def test_fullscreen_refusal(self):
        w = [{"resourceClass": "somegame", "fullScreen": True},
             {"resourceClass": "firefox"}]
        for step in (RECALL, PLANE, GAMES):
            r = run({"windows": w, "steps": [step]})
            self.assertEqual(r["states"][1], r["states"][0])
            self.assertEqual(r["launches"], [])


if __name__ == "__main__":
    unittest.main()
