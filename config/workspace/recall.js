// Desktop Prime — operator recapture 2026-12-13. No KDE source modifications.
const combined = typeof desktopPrimeHamYak !== "undefined" && desktopPrimeHamYak;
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
  ...(combined ? [{
    "name": "hamyak",
    "app": "org.helix.hamYak",
    "x": 1919,
    "y": 1532,
    "width": 1921,
    "height": 628,
    "minimized": false
  }] : [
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
  }
  ]),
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
].map(spec => {
    // Combined messaging layout: exact halves of the 3840px output.
    // Preserve the separately qualified legacy layout when not opted in.
    if (!combined) return spec;
    return Object.assign({}, spec, {
        x: spec.x === 0 ? 0 : 1920,
        width: 1920
    });
});

// One accepted panel reservation applies to both presentation modes.
const panelInset = typeof helixPanelInset === "undefined" ? 0 : helixPanelInset;
// An optional, locally commissioned named composition. No virtual desktops.
const gazeConfig = typeof helixGazeConfig === "undefined" ? null : helixGazeConfig;
const gazeSlots = gazeConfig ? gazeConfig.slots : [];
const gamesConfig = typeof helixGamesConfig === "undefined" ? null : helixGamesConfig;
let gamesSnapshot = null;
let activePlane = "Prime";
let gazeSnapshot = null;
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
function gazeIdentity(w, spec) {
    return w.normalWindow &&
        String(w.resourceClass).toLowerCase() === spec.app.toLowerCase() &&
        (!spec.resourceName || String(w.resourceName) === spec.resourceName) &&
        (!spec.caption || String(w.caption) === spec.caption);
}
function gazeOwns(w) {
    return gazeSlots.some(spec => gazeIdentity(w, spec));
}
function matches(spec) {
    const found = workspace.windowList().filter(w => w.normalWindow &&
        String(w.resourceClass).toLowerCase() === spec.app.toLowerCase() && !gazeOwns(w));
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
        cellSnapped(w.frameGeometry, expected));
    if (aligned.length === 1) return aligned;
    // One-time migration from the captured 1919/1921 split. This exact
    // previous frame identifies the primary Ghostty even when another
    // minimized terminal is present. No guessing if both/neither match.
    if (combined && aligned.length === 0) {
        const previous = Object.assign({}, expected, {
            x: ctx.output.geometry.x + 1919, width: 1921
        });
        const prior = found.filter(w => w.output === ctx.output &&
            (w.onAllDesktops || w.desktops.includes(ctx.desktop)) &&
            !w.minimized &&
            Object.keys(previous).every(k => Math.abs(w.frameGeometry[k] - previous[k]) < 0.51));
        if (prior.length === 1) return prior;
    }
    return found;
}
// A terminal that snaps to whole character cells (Ghostty) is never exactly the target rectangle: it sits inside it, a few
// pixels or up to one cell short of the far edges. Identify and verify it by containment and area, never by 0.51 px equality
// (which can never hold for it, so the canonical terminal was always skipped as ambiguous and never lost its decorations in
// Plane mode). Everything else stays exact. Two qualifying windows still refuse.
function cellSnapped(g, expected) {
    const slack = 1;
    return g.x >= expected.x - slack && g.y >= expected.y - slack &&
        g.x + g.width <= expected.x + expected.width + slack &&
        g.y + g.height <= expected.y + expected.height + slack &&
        g.width * g.height >= 0.8 * expected.width * expected.height;
}
function targetRect(spec, ctx) {
    const inset = spec.x === 1919 && spec.y === 0 ? panelInset : 0;
    return {
        x: ctx.output.geometry.x + spec.x,
        y: ctx.output.geometry.y + (plane && spec.name === "google-chat" ? 1532 : spec.y) + inset,
        width: spec.width,
        height: (plane && spec.name === "google-chat" ? 628 : spec.height) - inset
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
            const visible = found.some(w => !w.minimized && w.output === ctx.output &&
                (w.onAllDesktops || w.desktops.includes(ctx.desktop)));
            if (!verifyVisibleOnly || (combined && visible)) {
                failed++;
                console.warn("DESKTOP_PRIME: verification skipped " + spec.name + ": " + found.length + " matches");
            }
            continue;
        }
        const w = found[0];
        if (verifyVisibleOnly && (w.minimized || w.output !== ctx.output ||
            (!w.onAllDesktops && !w.desktops.includes(ctx.desktop)))) continue;
        const expected = targetRect(spec, ctx);
        const g = w.frameGeometry;
        const actual = {x: g.x, y: g.y, width: g.width, height: g.height};
        const aligned = spec.name === "ghostty" ? cellSnapped(actual, expected) :
            Object.keys(expected).every(k => Math.abs(expected[k] - actual[k]) < (combined ? 0.01 : 0.51));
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
    if (activePlane === "Gaze" && !leaveGaze()) return;
    if (activePlane === "Games" && !leaveGames()) return;
    settle.stop();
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
function togglePlane() {
    if (busy || !context() || activePlane !== "Prime") return;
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

// Gaze uses the same left/top-right/middle-right/bottom-right lattice.
// Explicit local identities are required. Never guess browser tabs or titles.
function gazeRect(index, ctx) {
    const source = [layout.find(s => s.name === "firefox"),
        layout.find(s => s.name === "ghostty"),
        layout.find(s => s.name === "hamtunes"),
        {x:1919,y:1532,width:1921,height:628}][index];
    const inset = index === 1 ? panelInset : 0;
    return {x:ctx.output.geometry.x+source.x,
        y:ctx.output.geometry.y+source.y+inset,
        width:source.width,height:source.height-inset};
}
function onCanonical(w, ctx) {
    return w.output === ctx.output && (w.onAllDesktops || w.desktops.includes(ctx.desktop));
}
function geometryOf(w) {
    const g=w.frameGeometry;
    return {x:g.x,y:g.y,width:g.width,height:g.height};
}
function enterGaze() {
    const ctx=context();
    if (!ctx || busy || activePlane !== "Prime" || !gazeConfig ||
        gazeSlots.length !== 4 || panelInset <= 0 || workspace.currentDesktop !== ctx.desktop) return false;
    // Do not disrupt fullscreen games or any other fullscreen window.
    if (workspace.windowList().some(w => onCanonical(w,ctx) && !w.minimized && w.fullScreen)) {
        console.warn("HELIX_PLANES: fullscreen window; Gaze refused");
        return false;
    }
    const gaze=[];
    for (const [index,spec] of gazeSlots.entries()) {
        const found=workspace.windowList().filter(w=>gazeIdentity(w,spec));
        if (found.length!==1 || gaze.some(s=>s.w===found[0])) {
            console.warn("HELIX_PLANES: missing or ambiguous Gaze slot "+index);
            return false;
        }
        const w=found[0];
        if (!onCanonical(w,ctx) || !w.moveable || !w.resizeable ||
            w.fullScreen || w.maximizeMode!==0 || w.tile || w.minimizeable===false) {
            console.warn("HELIX_PLANES: constrained Gaze slot "+index);
            return false;
        }
        gaze.push({w,rect:geometryOf(w),border:w.noBorder,minimized:w.minimized,index});
    }
    const prime=[];
    for (const spec of layout) {
        const found=matches(spec).filter(w=>onCanonical(w,ctx) && !w.minimized);
        if (found.length>1 || found.some(w=>w.minimizeable===false)) {
            console.warn("HELIX_PLANES: ambiguous or constrained Prime slot "+spec.name);
            return false;
        }
        if (found.length===1 && !prime.includes(found[0])) prime.push(found[0]);
    }
    settle.stop();
    verify.stop();
    const snap={prime,gaze,focus:workspace.activeWindow};
    try {
        for (const w of prime) w.minimized=true;
        for (const slot of gaze) {
            slot.w.noBorder=true;
            slot.w.frameGeometry=gazeRect(slot.index,ctx);
            slot.w.minimized=false;
            workspace.raiseWindow(slot.w);
        }
        workspace.activeWindow=gaze[0].w;
        gazeSnapshot=snap;
        activePlane="Gaze";
        gazeVerify.start();
        console.warn("HELIX_PLANES: Gaze");
        return true;
    } catch (e) {
        restoreGaze(snap,true);
        console.warn("HELIX_PLANES: Gaze transition failed: "+e);
        return false;
    }
}
function restoreGaze(snap, rollback) {
    const live=workspace.windowList();
    for (const s of snap.gaze) {
        if (!live.includes(s.w)) continue;
        s.w.noBorder=s.border;
        s.w.frameGeometry=s.rect;
        s.w.minimized=rollback ? s.minimized : true;
    }
    for (const w of snap.prime) {
        if (live.includes(w)) w.minimized=false;
    }
    if (snap.focus && live.includes(snap.focus) && !snap.focus.minimized)
        workspace.activeWindow=snap.focus;
}
function leaveGaze() {
    if (activePlane !== "Gaze" || !gazeSnapshot) return false;
    const ctx=context();
    if (!ctx || workspace.currentDesktop!==ctx.desktop) return false;
    gazeVerify.stop();
    try {
        restoreGaze(gazeSnapshot,false);
        gazeSnapshot=null;
        activePlane="Prime";
        console.warn("HELIX_PLANES: Prime");
        return true;
    } catch(e) {
        console.warn("HELIX_PLANES: return failed: "+e);
        return false;
    }
}
const gazeVerify=new QTimer();
gazeVerify.singleShot=true;
gazeVerify.interval=800;
gazeVerify.timeout.connect(function() {
    const ctx=context();
    if (activePlane!=="Gaze" || !gazeSnapshot || !ctx) return;
    const live=workspace.windowList();
    const ok=gazeSnapshot.gaze.every(s=>{
        if (!live.includes(s.w) || s.w.minimized || !s.w.noBorder) return false;
        const actual=geometryOf(s.w), expected=gazeRect(s.index,ctx);
        return Object.keys(expected).every(k=>Math.abs(actual[k]-expected[k])<0.51);
    });
    if (!ok) {
        console.warn("HELIX_PLANES: geometry failed; restoring Prime");
        leaveGaze();
    }
});
function toggleGaze() {
    if (activePlane==="Gaze") return;
    else {
        if (activePlane==="Games" && !leaveGames()) return;
        enterGaze();
    }
}

// Games substitutes the left stack only. Right-hand windows, panel and
// shell are not members of this transition, even if manually rearranged.
function enterGames() {
    const ctx=context();
    if (!ctx || busy || activePlane!=="Prime" || !gamesConfig ||
        workspace.currentDesktop!==ctx.desktop) return false;
    if (workspace.windowList().some(w=>onCanonical(w,ctx)&&!w.minimized&&w.fullScreen)) {
        console.warn("HELIX_PLANES: fullscreen window; Games refused");
        return false;
    }
    const left=layout.filter(s=>s.name==="steam"||s.name==="heroic"||s.name==="firefox");
    const chosen=[];
    for (const spec of left) {
        const found=matches(spec);
        if (found.length!==1 || !onCanonical(found[0],ctx)) {
            console.warn("HELIX_PLANES: Games requires unique "+spec.name);
            return false;
        }
        chosen.push({w:found[0],name:spec.name});
    }
    const arcade=workspace.windowList().filter(w=>gazeIdentity(w,gamesConfig.hamcade));
    if (arcade.length!==1 || !onCanonical(arcade[0],ctx) ||
        chosen.some(s=>s.w===arcade[0]) || gazeOwns(arcade[0])) {
        console.warn("HELIX_PLANES: Games requires unique windowed hamCade");
        return false;
    }
    chosen.push({w:arcade[0],name:"hamcade"});
    if (chosen.some(s=>s.w.minimizeable===false || s.w.fullScreen ||
        (s.name!=="firefox" && (!s.w.moveable || !s.w.resizeable ||
            s.w.maximizeMode!==0 || s.w.tile)))) {
        console.warn("HELIX_PLANES: constrained Games window");
        return false;
    }
    settle.stop();
    verify.stop();
    const snap={focus:workspace.activeWindow,windows:chosen.map(s=>({
        w:s.w,name:s.name,rect:geometryOf(s.w),border:s.w.noBorder,minimized:s.w.minimized}))};
    try {
        chosen.find(s=>s.name==="firefox").w.minimized=true;
        const rect=targetRect(layout.find(s=>s.name==="firefox"),ctx);
        for (const name of ["hamcade","heroic","steam"]) {
            const w=chosen.find(s=>s.name===name).w;
            w.noBorder=true;
            w.frameGeometry=Object.assign({},rect);
            w.minimized=false;
            workspace.raiseWindow(w);
        }
        workspace.activeWindow=chosen.find(s=>s.name==="steam").w;
        gamesSnapshot=snap;
        activePlane="Games";
        gamesVerify.start();
        console.warn("HELIX_PLANES: Games");
        return true;
    } catch(e) {
        restoreGames(snap);
        console.warn("HELIX_PLANES: Games transition failed: "+e);
        return false;
    }
}
function restoreGames(snap) {
    const live=workspace.windowList();
    for (const s of snap.windows) {
        if (!live.includes(s.w)) continue;
        // Firefox was only minimized, not geometrically changed.
        if (s.name!=="firefox") {
            s.w.noBorder=s.border;
            s.w.frameGeometry=s.rect;
        }
        s.w.minimized=s.minimized;
    }
    if (snap.focus && live.includes(snap.focus) && !snap.focus.minimized) {
        workspace.raiseWindow(snap.focus);
        workspace.activeWindow=snap.focus;
    }
}
function leaveGames() {
    const ctx=context();
    if (!ctx || !gamesSnapshot || activePlane!=="Games" ||
        workspace.currentDesktop!==ctx.desktop ||
        workspace.windowList().some(w=>onCanonical(w,ctx)&&!w.minimized&&w.fullScreen))
        return false;
    gamesVerify.stop();
    try {
        restoreGames(gamesSnapshot);
        gamesSnapshot=null;
        activePlane="Prime";
        console.warn("HELIX_PLANES: Prime");
        return true;
    } catch(e) {
        console.warn("HELIX_PLANES: Games return failed: "+e);
        return false;
    }
}
const gamesVerify=new QTimer();
gamesVerify.singleShot=true;
gamesVerify.interval=800;
gamesVerify.timeout.connect(function() {
    const ctx=context();
    if (!ctx || activePlane!=="Games" || !gamesSnapshot) return;
    const live=workspace.windowList();
    const expected=targetRect(layout.find(s=>s.name==="firefox"),ctx);
    const ok=gamesSnapshot.windows.every(s=>{
        if (!live.includes(s.w)) return false;
        if (s.name==="firefox") return s.w.minimized;
        if (s.w.minimized || !s.w.noBorder) return false;
        const actual=geometryOf(s.w);
        return Object.keys(expected).every(k=>Math.abs(actual[k]-expected[k])<0.51);
    });
    if (!ok) {
        console.warn("HELIX_PLANES: Games geometry failed; restoring Prime");
        leaveGames();
    }
});
function toggleGames() {
    if (activePlane==="Games") return;
    else {
        if (activePlane==="Gaze" && !leaveGaze()) return;
        enterGames();
    }
}

// Shell loader checks the actual global shortcut registry before loading.
registerShortcut("HelixDesktopPrimeRecall", "Helix Desktop Prime Recall", "Meta+Num+1", recall);
registerShortcut("HelixDesktopPrimePlane", "Helix Desktop Prime Plane Mode", "Meta+Num+0", togglePlane);
if (gazeConfig) registerShortcut("HelixNamedPlaneGaze", "Helix Named Plane: Gaze", "Meta+Num+2", toggleGaze);
if (gamesConfig) registerShortcut("HelixNamedPlaneGames", "Helix Named Plane: Games", "Meta+Num+3", toggleGames);

// The packaged login loader opts in to a single initial recall. Manual
// preview loads never launch anything until the operator presses the key.
if (typeof desktopPrimeLogin !== "undefined" && desktopPrimeLogin) {
    const loginTimer = new QTimer();
    loginTimer.singleShot = true;
    loginTimer.interval = 1000;
    loginTimer.timeout.connect(recall);
    loginTimer.start();
}
