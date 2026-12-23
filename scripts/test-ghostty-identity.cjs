// Mock KWin surface (not live compositor qualification): how the controller identifies the canonical Ghostty when several
// Ghostty windows exist and the real one has snapped to whole character cells, and that Plane mode then removes and restores
// its decorations. Live qualification (Ghostty keeps running; its decorations return) is a separate, attended step.
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const path = require("node:path");
const output = {name: "DP-3", geometry: {x: 0, y: 0, width: 3840, height: 2160}};
const desktop = {name: "Desktop 1"};
const windows = [];
class QTimer { constructor() { this.timeout = {connect: cb => this.callback = cb}; } start() { this.running = true; } stop() { this.running = false; } }
const workspace = {screens: [output], desktops: [desktop], currentDesktop: desktop, windowList: () => windows, raiseWindow: () => {}, activeWindow: null};
const makeWindow = (app, rect, minimized = false) => ({normalWindow: true, resourceClass: app, resourceName: "", caption: "", output,
    desktops: [desktop], onAllDesktops: false, moveable: true, resizeable: true, minimizeable: true, maximizeMode: 0, tile: null,
    fullScreen: false, noBorder: false, frameGeometry: rect, minimized});
const code = fs.readFileSync(path.join(__dirname, "../config/workspace/recall.js"), "utf8");
const ctx = vm.createContext({workspace, QTimer, registerShortcut: () => {}, callDBus: () => {}, console: {warn() {}, log() {}},
    helixPanelInset: 40, helixGazeConfig: {slots: []}, helixGamesConfig: {}, makeWindow, windows, assert});
// KWin's script engine rejects syntax Node accepts, so these fixtures cannot see it by running. Object spread made the whole
// controller fail to load on the Helix host ("Unexpected token '...'"), silently registering no shortcuts. Refuse it here.
// (Array spread in calls and arrays, and rest parameters, are fine; only object spread/rest is the problem.)
const noComments = code.replace(/\/\/.*$/gm, "").replace(/\/\*[\s\S]*?\*\//g, "");
assert.ok(!/\{\s*\.\.\./.test(noComments), "object spread is not supported by KWin's script engine; use Object.assign");
assert.ok(!/\.\.\.\w+\s*\}/.test(noComments), "object rest is not supported by KWin's script engine");
assert.ok(!/\?\./.test(noComments.replace(/"[^"]*"|'[^']*'/g, "")), "optional chaining is not supported by KWin's script engine");
assert.ok(!/\?\?/.test(noComments.replace(/"[^"]*"|'[^']*'/g, "")), "nullish coalescing is not supported by KWin's script engine");
vm.runInContext(code, ctx);

// The live geometry from the Helix host: a cell-snapped terminal (1920x807 at x=1920) and a minimised second Ghostty.
const snapped = makeWindow("com.mitchellh.ghostty", {x: 1920, y: 40, width: 1920, height: 807});
const minimisedOther = makeWindow("com.mitchellh.ghostty", {x: 1195, y: 679, width: 1674, height: 887}, true);
windows.push(snapped, minimisedOther);
ctx.snapped = snapped; ctx.minimisedOther = minimisedOther;
let checks = 4;
const ok = (cond, msg) => { assert.ok(cond, msg); checks++; };
// The capture utility embeds KWin JavaScript in a shell heredoc. Exercise
// that exact body in both modes, without registering a script or using D-Bus.
const captureShell = fs.readFileSync(path.join(__dirname, "workspace-capture.sh"), "utf8");
const captureMatch = captureShell.match(/<<'JS'\n([\s\S]*?)\nJS\n/);
ok(captureMatch !== null, "capture has a KWin JavaScript body");
const captureCode = captureMatch[1];
ok(!/\.\.\./.test(captureCode), "capture must not use unsupported object spread");
const captureGhostty = makeWindow("com.mitchellh.ghostty", {x: 1920, y: 44, width: 1920, height: 812});
captureGhostty.caption = "fixture caption";
captureGhostty.resourceName = "fixture resource";
const captureOther = makeWindow("unrelated.fixture", {x: 0, y: 0, width: 100, height: 100});
for (const captureAll of [false, true]) {
    let logged = "";
    const mockWorkspace = {screens: [output], currentDesktop: desktop, windowList: () => [captureGhostty, captureOther]};
    vm.runInNewContext(captureCode, {workspace: mockWorkspace, captureAll, marker: "CAPTURE:", console: {warn: s => { logged = s; }}});
    ok(logged.startsWith("CAPTURE:"), "capture logs a result");
    const capture = JSON.parse(logged.slice("CAPTURE:".length));
    ok(capture.windows.length === (captureAll ? 2 : 1), "default capture filters unrelated windows");
    assert.deepEqual(capture.windows[0].geometry, captureGhostty.frameGeometry);
    ok(Object.hasOwn(capture.windows[0], "caption") === captureAll, "caption is opt-in");
    ok(Object.hasOwn(capture.windows[0], "resourceName") === captureAll, "resource name is opt-in");
    if (captureAll) {
        assert.equal(capture.windows[0].caption, "fixture caption");
        assert.equal(capture.windows[0].resourceName, "fixture resource");
    }
}


ok(vm.runInContext(`matches(layout.find(s => s.name === "ghostty")).length`, ctx) === 1, "the snapped terminal is the one canonical Ghostty");
ok(vm.runInContext(`matches(layout.find(s => s.name === "ghostty"))[0] === snapped`, ctx), "and it is the right window");

// A second window that also qualifies must still refuse (fail closed).
const twin = makeWindow("com.mitchellh.ghostty", {x: 1920, y: 40, width: 1914, height: 800});
windows.push(twin);
ok(vm.runInContext(`matches(layout.find(s => s.name === "ghostty")).length`, ctx) === 3, "two qualifying terminals stay ambiguous");
windows.pop();

// A terminal nowhere near the canonical slot never qualifies.
const stray = makeWindow("com.mitchellh.ghostty", {x: 100, y: 100, width: 600, height: 400});
windows.splice(0, windows.length, stray, minimisedOther);
ok(vm.runInContext(`matches(layout.find(s => s.name === "ghostty")).length`, ctx) === 2, "an off-slot terminal is not the canonical one");
windows.splice(0, windows.length, snapped, minimisedOther);

// Plane mode strips Ghostty's decorations; leaving it restores them (the stored prior state), and the other window is untouched.
vm.runInContext(`plane = true; applyLayout(false, false);`, ctx);
ok(snapped.noBorder === true, "Plane mode removes the canonical terminal's decorations");
ok(minimisedOther.noBorder === false, "the second Ghostty is left alone");
vm.runInContext(`restoreBorders(); plane = false;`, ctx);
ok(snapped.noBorder === false, "decorations return when Plane mode ends");

// Verification accepts the snapped terminal but still rejects a window that has drifted out of its slot.
ok(vm.runInContext(`cellSnapped({x: 1920, y: 40, width: 1920, height: 807}, targetRect(layout.find(s => s.name === "ghostty"), context()))`, ctx), "snapped terminal verifies");
ok(!vm.runInContext(`cellSnapped({x: 1700, y: 40, width: 1920, height: 807}, targetRect(layout.find(s => s.name === "ghostty"), context()))`, ctx), "a drifted terminal does not verify");
console.log(`ghostty identity fixtures: ${checks} checks passed`);
