// Desktop Prime — operator recapture 2026-12-12. No KDE source modifications.
const layout = [
  {
    "name": "heroic",
    "app": "com.heroicgameslauncher.hgl",
    "x": 0,
    "y": 0,
    "width": 1919,
    "height": 2160,
    "minimized": false
  },
  {
    "name": "steam",
    "app": "steam",
    "x": 0,
    "y": 0,
    "width": 1919,
    "height": 2160,
    "minimized": false
  },
  {
    "name": "firefox",
    "app": "firefox",
    "x": 0,
    "y": 0,
    "width": 1919,
    "height": 2160,
    "minimized": false
  },
  {
    "name": "hamtunes",
    "app": "com.hamology.hamTunes",
    "x": 1919,
    "y": 856,
    "width": 1921,
    "height": 676,
    "minimized": false
  },
  {
    "name": "signal",
    "app": "signal",
    "x": 1919,
    "y": 1532,
    "width": 1023,
    "height": 628,
    "minimized": false
  },
  {
    "name": "google-chat",
    "app": "firefox.webapp-5c7fd9c2-aa82-4517-b09d-9267515e6561",
    "x": 2942,
    "y": 1529,
    "width": 898,
    "height": 631,
    "minimized": false
  },
  {
    "name": "zed",
    "app": "dev.zed.Zed",
    "x": 1919,
    "y": 0,
    "width": 1921,
    "height": 2160,
    "minimized": true
  },
  {
    "name": "dolphin",
    "app": "org.kde.dolphin",
    "x": 1919,
    "y": 0,
    "width": 1921,
    "height": 2160,
    "minimized": true
  },
  {
    "name": "ghostty",
    "app": "com.mitchellh.ghostty",
    "x": 1919,
    "y": 0,
    "width": 1921,
    "height": 856,
    "minimized": false
  }
];

let plane = false;
let busy = false;
let deadline = 0;
const savedBorders = new Map();
const poll = new QTimer();
poll.interval = 500;
const settle = new QTimer();
settle.singleShot = true;
settle.interval = 500;
let settlePlaneOnly = false;

function context() {
    const output = workspace.screens.find(s => String(s.name) === "DP-3");
    const desktop = workspace.desktops.find(d => String(d.name) === "Desktop 1");
    if (!output || !desktop || output.geometry.width !== 3840 ||
        output.geometry.height !== 2160) {
        console.warn("DESKTOP_PRIME: expected display/desktop unavailable; no changes");
        return null;
    }
    return {output, desktop};
}
function matches(spec) {
    const found = workspace.windowList().filter(w => w.normalWindow &&
        String(w.resourceClass).toLowerCase() === spec.app.toLowerCase());
    // The 12 Dec capture included two additional small Ghostty windows.
    // With duplicates, identify the canonical terminal only by its exact
    // captured frame on the canonical output/desktop. Otherwise fail closed:
    // return all candidates so recall skips ambiguity rather than launching.
    if (spec.name !== "ghostty" || found.length < 2) return found;
    const ctx = context();
    if (!ctx) return found;
    const expected = targetRect(spec, ctx);
    const aligned = found.filter(w => w.output === ctx.output &&
        (w.onAllDesktops || w.desktops.includes(ctx.desktop)) &&
        Object.keys(expected).every(k => Math.abs(w.frameGeometry[k] - expected[k]) < 0.51));
    return aligned.length === 1 ? aligned : found;
}
function targetRect(spec, ctx) {
    return {
        x: ctx.output.geometry.x + spec.x,
        y: ctx.output.geometry.y + (plane && spec.name === "google-chat" ? 1532 : spec.y),
        width: spec.width,
        height: plane && spec.name === "google-chat" ? 628 : spec.height
    };
}
const verify = new QTimer();
verify.singleShot = true;
verify.interval = 800;
let verifyVisibleOnly = false;
verify.timeout.connect(function () {
    const ctx = context();
    if (!ctx) return;
    let pass = 0;
    let failed = 0;
    for (const spec of layout) {
        const found = matches(spec);
        if (found.length !== 1) {
            if (!verifyVisibleOnly) failed++;
            continue;
        }
        const w = found[0];
        if (verifyVisibleOnly && (w.minimized || w.output !== ctx.output ||
            (!w.onAllDesktops && !w.desktops.includes(ctx.desktop)))) continue;
        const expected = targetRect(spec, ctx);
        const g = w.frameGeometry;
        const actual = {x: g.x, y: g.y, width: g.width, height: g.height};
        const aligned = Object.keys(expected).every(k =>
            Math.abs(expected[k] - actual[k]) < 0.51);
        const state = (verifyVisibleOnly || w.minimized === spec.minimized) &&
            (!plane || w.noBorder);
        if (aligned && state) pass++;
        else {
            failed++;
            console.warn("DESKTOP_PRIME: mismatch " + spec.name +
                " expected=" + JSON.stringify(expected) +
                " actual=" + JSON.stringify(actual) +
                " minimized=" + w.minimized + " noBorder=" + w.noBorder);
        }
    }
    console.warn("DESKTOP_PRIME: verified " + pass + " aligned, " + failed + " failed");
});
function scheduleVerify(visibleOnly) {
    verifyVisibleOnly = visibleOnly;
    verify.start();
}
function place(w, spec, ctx) {
    // QJSEngine may expose the returned native rectangle as a wrapped value.
    // Use KWin's registered JS-object-to-rectangle converter, not mutation
    // of that wrapper.
    const rect = targetRect(spec, ctx);
    w.frameGeometry = rect;
}
function restoreBorders() {
    const live = workspace.windowList();
    for (const [w, prior] of savedBorders) {
        if (live.includes(w)) w.noBorder = prior;
    }
    savedBorders.clear();
}
function applyLayout(visibleOnly, restack) {
    const ctx = context();
    if (!ctx) return;
    let focus = null;
    for (const spec of layout) {
        const found = matches(spec);
        if (found.length !== 1) {
            console.warn("DESKTOP_PRIME: skip " + spec.name + ": " + found.length + " matches");
            continue;
        }
        const w = found[0];
        if (visibleOnly && (w.minimized || w.output !== ctx.output ||
            (!w.onAllDesktops && !w.desktops.includes(ctx.desktop)))) continue;
        if (!w.moveable || !w.resizeable) {
            console.warn("DESKTOP_PRIME: skip constrained window " + spec.name);
            continue;
        }
        if (w.fullScreen) w.fullScreen = false;
        if (w.maximizeMode !== 0) w.setMaximize(false, false);
        if (w.tile) w.tile = null;
        if (!visibleOnly) w.desktops = [ctx.desktop];
        if (plane && !w.minimized) {
            if (!savedBorders.has(w)) savedBorders.set(w, w.noBorder);
            w.noBorder = true;
        }
        place(w, spec, ctx);
        if (!visibleOnly) w.minimized = spec.minimized;
        if (restack && !w.minimized) workspace.raiseWindow(w);
        if (spec.name === "ghostty" && !w.minimized) focus = w;
    }
    if (restack) {
        workspace.currentDesktop = ctx.desktop;
        if (focus) workspace.activeWindow = focus;
    }
}
function finishRecall() {
    poll.stop();
    try {
        applyLayout(false, true);
        scheduleVerify(false);
    } finally {
        busy = false;
    }
}
function recall() {
    if (busy || !context()) return;
    settle.stop();
    restorePlane();
    restoreBorders();
    plane = false;
    busy = true;
    try {
        applyLayout(false, true);
        const missing = layout.filter(spec => matches(spec).length === 0);
        if (!missing.length) {
            // Allow client-side geometry/decoration changes to settle once.
            settlePlaneOnly = false;
            settle.start();
            return;
        }
        deadline = Date.now() + 30000;
        for (const spec of missing) {
            console.warn("DESKTOP_PRIME: requesting " + spec.name);
            callDBus("org.freedesktop.systemd1", "/org/freedesktop/systemd1",
                "org.freedesktop.systemd1.Manager", "StartUnit",
                "helix-prime-preview-" + spec.name + ".service", "replace");
        }
        poll.start();
    } catch (e) {
        busy = false;
        console.warn("DESKTOP_PRIME: recall failed: " + e);
    }
}
poll.timeout.connect(function () {
    if (layout.every(spec => matches(spec).length !== 0) || Date.now() >= deadline) {
        poll.stop();
        settlePlaneOnly = false;
        settle.start();
    }
});
settle.timeout.connect(function () {
    if (busy) finishRecall();
    else {
        applyLayout(settlePlaneOnly, false);
        scheduleVerify(settlePlaneOnly);
    }
});
// ---- Named planes (Gaze, Games): window compositions on the same desktop ----
// A plane only minimizes/reveals/places uniquely identified managed windows.
// It never launches apps, changes desktop/activity, polls, or touches
// unrelated or fullscreen windows. Any ambiguity aborts before any change.
const primeSpec = name => layout.find(s => s.name === name);
const leftRect = {x: 0, y: 0, width: 1919, height: 2160};
const planes = {
  // Gaze: household observability (Infernalnexus Netdata parent, hamFence
  // health). Slots stay empty until the monitoring surfaces are inventoried
  // and the exact content is agreed in attended preview; empty = fail closed.
  // Slot shape: {name, app, caption (optional substring), x, y, width, height}
  gaze: {title: "Gaze", key: "Meta+F10", hide: [], slots: []},
  // Games: Prime's right-hand windows and panel stay; the left region is
  // substituted. hamCade identity (app) must be captured before promotion.
  games: {
    title: "Games", key: "Meta+F11", hide: ["firefox"],
    slots: [
      Object.assign({name: "heroic", app: primeSpec("heroic").app}, leftRect),
      Object.assign({name: "steam", app: primeSpec("steam").app}, leftRect),
      Object.assign({name: "hamcade", app: null}, leftRect)
    ]
  }
};
let activePlane = null;
const planeSaved = new Map();

function slotMatches(slot) {
    return workspace.windowList().filter(w => w.normalWindow &&
        String(w.resourceClass).toLowerCase() === slot.app.toLowerCase() &&
        (!slot.caption || String(w.caption).includes(slot.caption)));
}
function slotValid(slot, ctx) {
    const g = ctx.output.geometry;
    return typeof slot.app === "string" && slot.app.length > 0 &&
        ["x", "y", "width", "height"].every(k => Number.isFinite(slot[k])) &&
        slot.width > 0 && slot.height > 0 && slot.x >= 0 && slot.y >= 0 &&
        slot.x + slot.width <= g.width && slot.y + slot.height <= g.height;
}
function onCanonical(w, ctx) {
    return w.output === ctx.output && (w.onAllDesktops || w.desktops.includes(ctx.desktop));
}
// Returns {members, hidden} or null (fail closed, nothing modified).
function planPlane(plan, ctx) {
    const fail = why => {
        console.warn("DESKTOP_PRIME: plane " + plan.title + " refused: " + why);
        return null;
    };
    if (!plan.slots.length) return fail("incomplete configuration");
    if (workspace.windowList().some(w => w.fullScreen && w.output === ctx.output))
        return fail("fullscreen window present");
    const members = [];
    for (const slot of plan.slots) {
        if (!slotValid(slot, ctx)) return fail("incomplete slot " + slot.name);
        const found = slotMatches(slot);
        if (found.length !== 1) return fail(slot.name + " has " + found.length + " matches");
        if (!onCanonical(found[0], ctx)) return fail(slot.name + " on wrong display/desktop");
        if (!found[0].moveable || !found[0].resizeable) return fail(slot.name + " constrained");
        members.push({w: found[0], slot});
    }
    if (new Set(members.map(m => m.w)).size !== members.length)
        return fail("slots share a window");
    const hidden = [];
    for (const name of plan.hide) {
        const found = matches(primeSpec(name));
        if (found.length > 1) return fail(name + " ambiguous");
        if (found.length === 1 && onCanonical(found[0], ctx) &&
            !members.some(m => m.w === found[0])) hidden.push(found[0]);
    }
    return {members, hidden};
}
function saveState(w) {
    if (planeSaved.has(w)) return;
    const g = w.frameGeometry;
    planeSaved.set(w, {minimized: w.minimized, noBorder: w.noBorder,
        geometry: {x: g.x, y: g.y, width: g.width, height: g.height}});
}
function restorePlane() {
    const live = workspace.windowList();
    for (const [w, prior] of planeSaved) {
        if (!live.includes(w)) continue;
        if (!w.fullScreen) w.frameGeometry = prior.geometry;
        w.noBorder = prior.noBorder;
        w.minimized = prior.minimized;
    }
    planeSaved.clear();
    activePlane = null;
}
function switchPlane(name) {
    const plan = planes[name];
    if (busy || !plan || !context()) return;
    if (activePlane === name) {
        // Same key again returns to Prime: restore only, never launch.
        restorePlane();
        console.warn("DESKTOP_PRIME: plane " + plan.title + " off");
        return;
    }
    const ctx = context();
    const result = planPlane(plan, ctx);
    if (!result) return;
    restorePlane();
    for (const w of result.hidden) {
        saveState(w);
        w.minimized = true;
    }
    for (const {w, slot} of result.members) {
        saveState(w);
        w.minimized = false;
        w.frameGeometry = {x: ctx.output.geometry.x + slot.x,
            y: ctx.output.geometry.y + slot.y, width: slot.width, height: slot.height};
        workspace.raiseWindow(w);
    }
    activePlane = name;
    console.warn("DESKTOP_PRIME: plane " + plan.title + " on");
}
function returnToPrime() {
    if (busy || !activePlane) return;
    restorePlane();
}

function togglePlane() {
    if (busy || activePlane || !context()) return;
    settle.stop();
    if (plane) {
        restoreBorders();
        plane = false;
        applyLayout(false, true);
        settlePlaneOnly = false;
    } else {
        plane = true;
        applyLayout(true, false);
        settlePlaneOnly = true;
    }
    settle.start();
    console.warn("DESKTOP_PRIME: plane " + (plane ? "on" : "off"));
}
// Shell loader checks the actual global shortcut registry before loading.
registerShortcut("HelixDesktopPrimeRecall", "Helix Desktop Prime Recall", "Meta+Pause", recall);
registerShortcut("HelixDesktopPrimePlane", "Helix Desktop Prime Plane Mode", "Meta+ScrollLock", togglePlane);
registerShortcut("HelixPlaneGaze", "Helix Plane Gaze (toggle)", planes.gaze.key,
    function () { switchPlane("gaze"); });
registerShortcut("HelixPlaneGames", "Helix Plane Games (toggle)", planes.games.key,
    function () { switchPlane("games"); });
registerShortcut("HelixPlanePrime", "Helix Plane Prime (return, no launch)", "", returnToPrime);

// The packaged login loader opts in to a single initial recall. Manual
// preview loads never launch anything until the operator presses the key.
if (typeof desktopPrimeLogin !== "undefined" && desktopPrimeLogin) {
    const loginTimer = new QTimer();
    loginTimer.singleShot = true;
    loginTimer.interval = 1000;
    loginTimer.timeout.connect(recall);
    loginTimer.start();
}
