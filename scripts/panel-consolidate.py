#!/usr/bin/env python3
"""Attended Plasma panel consolidation: inventory, reversible move, retirement."""
import argparse
import sys
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

INVENTORY = r"""
function general(w) {
    w.currentConfigGroup = ["General"];
    var g = {};
    w.configKeys.forEach(function(k) { g[k] = String(w.readConfig(k, "")); });
    return g;
}
var report = panels().map(function(p) {
    return {id:p.id, screen:p.screen, location:p.location, length:p.length,
        lengthMode:p.lengthMode, height:p.height, alignment:p.alignment,
        offset:p.offset, hiding:p.hiding, minimumLength:p.minimumLength,
        maximumLength:p.maximumLength,
        floating:(typeof p.floating === "undefined" ? null : p.floating),
        widgets:p.widgets().map(function(w) {
            var g = general(w);
            w.currentConfigGroup = ["General"];
            var launchers = w.readConfig("launchers", []);
            // Single-launcher icons keep their target in the applet's root group, not in General.
            w.currentConfigGroup = [];
            var url = w.type === "org.kde.plasma.icon" ? String(w.readConfig("url", "")) : "";
            w.currentConfigGroup = ["General"];
            return {id:w.id, type:w.type, index:w.index, launchers:launchers,
                url:url, general:g};
        })};
});
print(JSON.stringify({panels:report, screens:screenCount}));
"""
def evaluate(js):
    result = subprocess.run(["busctl", "--user", "--json=short", "call",
        "org.kde.plasmashell", "/PlasmaShell", "org.kde.PlasmaShell",
        "evaluateScript", "s", js], check=True, text=True, capture_output=True,
        timeout=20)
    reply = json.loads(result.stdout)
    if reply.get("type") != "s" or len(reply.get("data", [])) != 1:
        raise RuntimeError("Unexpected Plasma scripting response")
    output = reply["data"][0]
    if result.stderr:
        print(result.stderr, file=sys.stderr)
    return output

def inventory():
    return json.loads(evaluate(INVENTORY))

def mutate(js, sentinel):
    """Run a mutating Plasma script. evaluateScript reports a thrown error as ordinary text, so success is only
    the script's own final message; anything else is a failure and the caller must verify or roll back."""
    out = evaluate(js)
    print(out)
    if sentinel not in out:
        raise RuntimeError(f"Plasma did not confirm the change (expected '{sentinel}'): {out[:300]}")
    return out

TASKS = {"org.kde.plasma.icontasks", "org.kde.plasma.taskmanager"}
ACTIVITY = "org.alienrobot.helixactivity"
# The Helix power knob (hamLife #831): preview-only applet, placed after the jewels by `add-knob` (attended).
KNOB = "org.alienrobot.helixknob"
# Helix prototypes that may sit in the preview panel alongside the stock widgets; undo removes them.
PROTOTYPES = {"org.alienrobot.helixtasks", KNOB}
HEALTH = "org.alienrobot.hamstatus"

# Right-justified group, in left-to-right rank order: the seven jewels (hamStatus pips + three activity lamps), the
# power knob (when placed), the clock and the utility drawer (system tray chevron).
RIGHT_GROUP = [HEALTH, ACTIVITY, KNOB, "org.kde.plasma.digitalclock", "org.kde.plasma.systemtray"]

# Retired panel widgets (owner decision, 15 Dec 2026: redundant clutter). This tuple is the single declaration. The
# plan records each retired widget with its General configuration so undo can recreate it; nothing else is removed.
# The show-desktop widget's function stays available as the KWin global shortcut below, which is not a panel widget.
RETIRED = ("org.kde.plasma.showdesktop", "org.kde.plasma.pager")
SHOW_DESKTOP_SHORTCUT = ("kglobalshortcutsrc", "kwin", "Show Desktop")  # "Peek at Desktop", default Meta+D

def panel_order(widgets):
    """Final left-to-right order for (id, type) pairs given in their current order: non-group widgets keep their
    relative order on the left; group members follow in RIGHT_GROUP rank order (stable within a rank)."""
    head = [w for w in widgets if w[1] not in RIGHT_GROUP]
    tail = sorted((w for w in widgets if w[1] in RIGHT_GROUP), key=lambda w: RIGHT_GROUP.index(w[1]))
    return head + tail

ICON = "org.kde.plasma.icon"
# Plugins whose duplicate is provably redundant when their entire General configuration is identical.
STATELESS = {"org.kde.plasma.kickoff", "org.kde.plasma.marginsseparator"}
EDGES = {"left", "right"}

def preferred_apps():
    """The desktop files behind preferred:// pins, resolved as KDE does: the explicit kdeglobals key, otherwise the
    MIME default. Empty entries are left out, so an unresolvable pin makes the planner refuse rather than guess."""
    sources = {"browser": ("BrowserApplication", "x-scheme-handler/https"),
               "filemanager": ("FileManagerApplication", "inode/directory"),
               "terminal": ("TerminalApplication", None)}
    out = {}
    for pin, (key, mime) in sources.items():
        value = ""
        try:
            value = subprocess.run(["kreadconfig6", "--file", "kdeglobals", "--group", "General", "--key", key],
                                   check=True, text=True, capture_output=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
        if not value and mime:
            try:
                value = subprocess.run(["xdg-mime", "query", "default", mime],
                                       check=True, text=True, capture_output=True, timeout=5).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                pass
        if value:
            out[pin] = value.removeprefix("!")
    return out

def desktop_id(url_or_pin):
    name = url_or_pin.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1]
    return name if name.endswith(".desktop") else ""

def shortcut_binding():
    """The KWin 'Show Desktop' (Peek at Desktop) binding as configured, or '' if unreadable."""
    file, group, key = SHOW_DESKTOP_SHORTCUT
    try:
        return subprocess.run(["kreadconfig6", "--file", file, "--group", group, "--key", key],
                              check=True, text=True, capture_output=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""

def require_meta_d(binding=None):
    """Retirement is refused unless Meta+D is the configured binding: the widget's job must stay possible."""
    binding = shortcut_binding() if binding is None else binding
    if not binding.split(",")[0].strip() == "Meta+D":
        raise ValueError("Meta+D is not the configured Show Desktop shortcut; refusing to retire the widget")

def make_plan(report, height, prefs=None, binding=None):
    if not 20 <= height <= 100:
        raise ValueError("Panel height outside qualified range")
    prefs = preferred_apps() if prefs is None else prefs
    panels = report["panels"]
    if len(panels) != 2 or report["screens"] != 1:
        raise ValueError("Expected precisely two panels and one screen")
    by_location = {p["location"]: p for p in panels}
    side = next((loc for loc in by_location if loc in EDGES), None)
    if set(by_location) != {"bottom", side} or side is None:
        raise ValueError("Expected a bottom panel and one vertical side panel")
    bottom, right = by_location["bottom"], by_location[side]
    if bottom["screen"] != right["screen"]:
        raise ValueError("Panels are on different screens")
    require_meta_d(binding)
    left = bottom["widgets"]
    other = right["widgets"]
    retire = [{"id": w["id"], "type": w["type"], "index": w.get("index", 0), "general": w.get("general", {})}
              for w in sorted(left, key=lambda x: x.get("index", 0)) if w["type"] in RETIRED]
    all_widgets = left + other
    if sum(w["type"] == HEALTH for w in all_widgets) != 1:
        raise ValueError("Expected exactly one existing hamStatus")
    if any(w["type"] == ACTIVITY for w in all_widgets):
        raise ValueError("Activity widget already present; use manual review")
    drop, move, merge = [], [], None
    task_left = [w for w in left if w["type"] in TASKS]
    task_right = [w for w in other if w["type"] in TASKS]
    if len(task_left) != 1 or len(task_right) > 1:
        raise ValueError("Ambiguous task manager responsibilities")
    for w in task_left + task_right:
        if not (isinstance(w["launchers"], list) and all(isinstance(x, str) for x in w["launchers"])):
            raise ValueError("Cannot safely decode launcher lists")
    survivor = task_left[0]
    pins = list(survivor["launchers"])
    sources = []
    if task_right:
        b = task_right[0]
        pins = list(dict.fromkeys(pins + b["launchers"]))
        sources.append({"id": b["id"], "kind": "tasks", "pins": b["launchers"]})
        drop.append(b["id"])
    # Single-launcher icons fold into the surviving task manager's pins; an icon is a duplicate only when
    # its desktop file is demonstrably already pinned (directly, or through a resolved preferred:// pin).
    resolved = set()
    unresolved_preferred = False
    for pin in pins:
        if pin.startswith("preferred://"):
            target = prefs.get(pin.removeprefix("preferred://"))
            if target:
                resolved.add(desktop_id(target) or target)
            else:
                unresolved_preferred = True
        elif desktop_id(pin):
            resolved.add(desktop_id(pin))
    for w in sorted(other, key=lambda x: x.get("index", 0)):       # on-screen order, so the result is deterministic
        if w["type"] != ICON:
            continue
        ident = desktop_id(w.get("url", ""))
        if not ident:
            raise ValueError(f"Icon widget {w['id']} has no readable launcher target; manual review")
        sources.append({"id": w["id"], "kind": "icon", "url": w["url"]})
        drop.append(w["id"])
        if ident in resolved:
            continue                                   # already reachable from an existing pin
        if unresolved_preferred and ident in ("firefox.desktop",):
            raise ValueError(f"Cannot tell whether {ident} duplicates an unresolved preferred:// pin")
        pins.append("applications:" + ident)
        resolved.add(ident)
    for w in other:
        if w["id"] in drop or w["type"] == ICON:
            continue
        if w["type"] in RETIRED:
            drop.append(w["id"])                         # leaves with the side panel; not moved into the survivor
            continue
        twins = [x for x in left if x["type"] == w["type"]]
        if twins:
            # Only plugins that hold no state of their own may be retired as duplicates, and only if identical.
            if w["type"] in STATELESS and all(x.get("general") == w.get("general") for x in twins) and "general" in w:
                drop.append(w["id"])
                continue
            raise ValueError(f"Duplicate {w['type']} requires explicit review")
        # No implicit disposal of arbitrary plugins or their settings.
        move.append(w["id"])
    if sources or pins != survivor["launchers"]:
        merge = {"id": survivor["id"], "old": survivor["launchers"], "new": pins, "sources": sources}
    return {"bottom":bottom["id"],"right":right["id"],"side":side,"height":height,
            "width":1921,"move":move,"drop":drop,"merge":merge,"retire":retire,
            "original":report}

def gap_from_capture(data):
    """Top gap above the canonical Prime terminal, from a workspace-capture document (pure; testable offline)."""
    output = data["output"]
    if not output or output["name"] != "DP-3":
        raise ValueError("Canonical output unavailable")
    origin = output["geometry"]
    if (origin["width"],origin["height"]) != (3840,2160):
        raise ValueError("Canonical output size unavailable")
    # Ghostty snaps to whole character cells, so the slot it occupies is 1920 or 1921 wide; it stays anchored
    # to the output's right edge, and any shortfall in height appears as slack above it.
    windows = [w for w in data["windows"] if w["app"].lower() ==
               "com.mitchellh.ghostty" and w["output"] == "DP-3" and
               not w["minimized"] and w["geometry"]["width"] in (1920, 1921)
               and w["geometry"]["x"] + w["geometry"]["width"] == origin["x"] + origin["width"]]
    if len(windows) != 1:
        raise ValueError("Cannot identify the canonical visible terminal")
    gap = windows[0]["geometry"]["y"]-origin["y"]
    if not 20 <= gap <= 100:
        raise ValueError(f"Measured top-right gap is {gap}px; geometry needs qualification")
    return gap

def measure_gap():
    capture = subprocess.run(["bash", str(Path(__file__).with_name("workspace-capture.sh"))],
                             check=True, text=True, capture_output=True, timeout=30)
    return gap_from_capture(json.loads(capture.stdout))

def plan_preview(plan):
    return preview(plan["bottom"], plan["right"], plan["height"], plan["width"],
                   plan["move"], plan["drop"], plan.get("merge"), True, plan["side"], plan.get("retire", ()))

def state_dir():
    state = Path(os.environ.get("XDG_STATE_HOME", Path.home()/".local/state"))/"helix"/"panel-preview"
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    return state

def backup():
    state = state_dir()
    target = state / str(time.time_ns())
    target.mkdir(mode=0o700)
    cfg = Path(os.environ.get("XDG_CONFIG_HOME", Path.home()/".config"))
    for name in ("plasma-org.kde.plasma.desktop-appletsrc", "plasmashellrc"):
        source = cfg/name
        if not source.is_file():
            raise SystemExit(f"Missing {source}; no mutation.")
        shutil.copy2(source, target/name)
    print(f"Pre-change on-disk backup: {target}", flush=True)
    return target

def preview(bottom, right, height, width, ids, drop, merge=None, activity=False, side="right", retire=()):
    # Move existing applets, never clone them or discard settings. Explicit
    # IDs make choices reviewable against the inventory rather than guessing.
    plan = json.dumps(dict(bottom=bottom, right=right, side=side, height=height,
                           width=width, move=ids, drop=drop, merge=merge, activity=activity,
                           retire=list(retire), rightGroup=RIGHT_GROUP))
    return "var plan = "+plan+";\n"+r"""
var ps = panels();
function arrange(p, wanted) {
    // `index` is not a plain position write, so fix one position at a time and re-read the real order each time.
    function current() {
        return p.widgets().sort(function(a, c){return a.index - c.index;}).map(function(w){return w.id;});
    }
    for (var pass = 0; pass < 3; pass++) {
        for (var i = 0; i < wanted.length; i++) {
            if (current()[i] !== wanted[i]) p.widgetById(wanted[i]).index = i;
        }
        if (JSON.stringify(current()) === JSON.stringify(wanted)) return;
    }
}
var b = panelById(plan.bottom), r = panelById(plan.right);
if (ps.length !== 2 || !b || !r || b.id === r.id ||
    b.location !== "bottom" || r.location !== plan.side || b.screen !== r.screen)
    throw Error("Expected exactly the inventoried bottom and right panels on one screen");
var all = b.widgets().concat(r.widgets());
var rightIds = r.widgets().map(function(w){return w.id;});
var chosen = plan.move.concat(plan.drop);
if (new Set(chosen).size !== chosen.length ||
    chosen.length !== rightIds.length ||
    !rightIds.every(function(id){return chosen.includes(id);}))
    throw Error("Every right-panel widget must be explicitly moved or retained for retirement");
if (!all.some(function(w){return w.type === "org.alienrobot.hamstatus" &&
    (b.widgetIds.includes(w.id) || plan.move.includes(w.id));}))
    throw Error("Would lose hamStatus");
var g = screenGeometry(b.screen);
if (g.width !== 3840 || g.height !== 2160 ||
    plan.width > Math.ceil(g.width/2) + 1 || plan.height < 20 || plan.height > 100)
    throw Error("Unexpected screen geometry or panel dimensions");
if (plan.activity && !knownWidgetTypes.includes("org.alienrobot.helixactivity"))
    throw Error("Install the activity applet before preview");
if (plan.merge) {
    var target = b.widgetById(plan.merge.id);
    if (!target) throw Error("Task manager identity changed");
    target.currentConfigGroup = ["General"];
    if (JSON.stringify(target.readConfig("launchers", [])) !== JSON.stringify(plan.merge.old))
        throw Error("Launcher list changed since inventory");
    plan.merge.sources.forEach(function(src) {
        var w = r.widgetById(src.id);
        if (!w) throw Error("Source widget identity changed");
        if (src.kind === "tasks") {
            w.currentConfigGroup = ["General"];
            if (JSON.stringify(w.readConfig("launchers", [])) !== JSON.stringify(src.pins))
                throw Error("Launcher list changed since inventory");
        } else {
            w.currentConfigGroup = [];
            if (String(w.readConfig("url", "")) !== src.url)
                throw Error("Icon launcher target changed since inventory");
        }
    });
}
b.location = "top";
b.alignment = "right";
b.offset = 0;
b.height = plan.height;
// A custom-length panel is constrained by its minimum and maximum, not by `length`: both were the full screen width.
// Narrow the minimum first so the range never inverts. A floating panel renders with margins and would overlap
// the terminal below the strip, so it must not float.
b.lengthMode = "custom";
b.minimumLength = plan.width;
b.maximumLength = plan.width;
b.length = plan.width;
if (typeof b.floating !== "undefined") b.floating = false;
b.hiding = "none";
// Retire the declared widgets (their General configuration is recorded in the plan for undo). Verify identity first.
(plan.retire || []).forEach(function(item) {
    var w = b.widgetById(item.id);
    if (!w || w.type !== item.type) throw Error("Retired widget identity changed since inventory");
});
(plan.retire || []).forEach(function(item) { b.widgetById(item.id).remove(); });
plan.move.forEach(function(id){
    var w = r.widgetById(id);
    b.addWidget(w);
});
if (plan.merge) {
    target.writeConfig("launchers", plan.merge.new);
    target.reloadConfig();
}
if (plan.activity) {
    var activity = b.addWidget("org.alienrobot.helixactivity");
    if (!activity) throw Error("Activity widget creation failed");
}
// Final order: everything that is not instrumentation keeps its existing relative order on the left (K-menu, tasks...);
// the right group (plan.rightGroup: hamStatus, activity lamps, clock, tray drawer, show-desktop) follows in that rank
// order. The task manager fills the width between them, so the group is right-justified. Mirrors panel_order() in Python.
// Indices shift as others are assigned, so arrange() repeats until it reads back.
var health = b.widgets("org.alienrobot.hamstatus")[0];
var lamps = b.widgets("org.alienrobot.helixactivity")[0];
var existing = b.widgets().filter(function(w){return w !== health && w !== lamps;})
    .sort(function(a, c){return a.index - c.index;});
var head = existing.filter(function(w){return plan.rightGroup.indexOf(w.type) < 0;});
var tail = existing.filter(function(w){return plan.rightGroup.indexOf(w.type) >= 0;});
tail.push(health);
if (lamps) tail.push(lamps);
tail = tail.map(function(w, i){return {w: w, i: i};}).sort(function(a, c){
    return (plan.rightGroup.indexOf(a.w.type) - plan.rightGroup.indexOf(c.w.type)) || (a.i - c.i);
}).map(function(x){return x.w;});
var order = head.concat(tail);
arrange(b, order.map(function(w){return w.id;}));
print("Preview requested. Original right panel and its remaining widgets retained.");
"""
def retire(target, source, ids, side="right"):
    return "var plan = "+json.dumps(dict(target=target, source=source, ids=ids, side=side))+";\n"+r"""
var b = panelById(plan.target), r = panelById(plan.source);
if (panels().length !== 2 || !b || !r || b.id === r.id ||
    b.location !== "top" || b.alignment !== "right" || b.hiding !== "none" ||
    r.location !== plan.side || b.screen !== r.screen ||
    !b.widgets().some(function(w){return w.type === "org.alienrobot.hamstatus";}))
    throw Error("Preview not in expected state; refusing retirement");
var actual = r.widgetIds.slice().sort(function(a,b){return a-b;});
var expected = plan.ids.slice().sort(function(a,b){return a-b;});
if (JSON.stringify(actual) !== JSON.stringify(expected))
    throw Error("Remaining widgets differ from explicitly approved duplicates");
r.remove();
print("Retirement requested; run inventory again to verify.");
"""
def write_reservation(plan):
    cfg = Path(os.environ.get("XDG_CONFIG_HOME", Path.home()/".config"))/"helix"
    cfg.mkdir(parents=True, exist_ok=True)
    path = cfg/"panel.json"
    if path.exists():
        raise ValueError("An accepted panel reservation already exists")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"output":"DP-3","width":plan["width"],"topInset":plan["height"]},f)
        f.write("\n")
    print(f"Accepted panel reservation: {path}")

def active_plan():
    path = state_dir()/"active.json"
    if not path.is_file():
        raise ValueError("No automatic preview plan found")
    return path, json.loads(path.read_text())

def rendered_docks():
    """The compositor's own placement of every dock window (Plasma panels), as KWin reports it."""
    out = subprocess.run(["bash", str(Path(__file__).with_name("panel-geometry.sh"))],
                         check=True, text=True, capture_output=True, timeout=30).stdout
    data = json.loads(out)
    data["docks"] = [d for d in data["docks"] if d["app"] == "plasmashell"]
    return data

def expected_dock(plan, origin):
    """Where the permanent panel must be drawn: flush to the top of the canonical right-hand half."""
    return {"x": origin["x"] + origin["width"] - plan["width"], "y": origin["y"],
            "width": plan["width"], "height": plan["height"]}

def verify_rendered(plan, settle=10.0, interval=0.5):
    """Verify what is actually drawn, not what Plasma's configuration says. Polls until the layout settles.

    Exactly one panel window must sit on the top edge, and it must be precisely the planned rectangle: contained in
    the right-hand half, as tall as the measured strip (so it cannot overlap the terminal), not floating with margins.
    """
    deadline = time.time() + settle
    while True:
        data = rendered_docks()
        origin = data["output"]["geometry"]
        want = expected_dock(plan, origin)
        top = [d for d in data["docks"] if d["geometry"]["y"] == origin["y"] and
               d["geometry"]["width"] > d["geometry"]["height"]]
        if len(top) == 1 and top[0]["geometry"] == want:
            right_half = origin["x"] + origin["width"] - plan["width"]
            if len(data["docks"]) == 2 and top[0]["geometry"]["x"] >= right_half:
                return data
        if time.time() >= deadline:
            raise ValueError("Rendered panel geometry differs from the plan: expected %s on the top edge, KWin reports %s"
                             % (want, [d["geometry"] for d in data["docks"]]))
        time.sleep(interval)

def docks_equal(before, after, tolerance=70):
    """Whether two compositor views match. A 'fit' panel's long side follows its content, so allow that slack there."""
    if len(before["docks"]) != len(after["docks"]):
        return False
    key = lambda d: (d["geometry"]["x"], d["geometry"]["y"])
    for a, b in zip(sorted(before["docks"], key=key), sorted(after["docks"], key=key)):
        ga, gb = a["geometry"], b["geometry"]
        horizontal = ga["width"] > ga["height"]
        short, long_ = ("height", "width") if horizontal else ("width", "height")
        if (ga["x"], ga["y"], ga[short]) != (gb["x"], gb["y"], gb[short]) or abs(ga[long_] - gb[long_]) > tolerance:
            return False
    return True

def validate_preview(plan, report):
    panels = {p["id"]:p for p in report["panels"]}
    if set(panels) != {plan["bottom"],plan["right"]}:
        raise ValueError("Panel topology changed; use manual review")
    target, source = panels[plan["bottom"]], panels[plan["right"]]
    if (target["location"], target["alignment"], target["hiding"]) != ("top","right","none"):
        raise ValueError("Target is not permanent top-right")
    # `length` follows the content in Plasma's report; the constraint is the minimum and maximum.
    if target["height"] != plan["height"] or target.get("minimumLength") != plan["width"] \
            or target.get("maximumLength") != plan["width"]:
        raise ValueError("Actual panel dimensions differ from plan")
    if target.get("floating"):
        raise ValueError("Panel is floating: it would render with margins and overlap the terminal")
    order = sorted(target["widgets"], key=lambda w: w["index"])
    kinds = [w["type"] for w in order]
    if ACTIVITY not in kinds or HEALTH not in kinds or kinds.index(ACTIVITY) != kinds.index(HEALTH) + 1:
        raise ValueError("The activity lamps are not adjacent to hamStatus")
    if [w["id"] for w in order] != [i for i, _ in panel_order([(w["id"], w["type"]) for w in order])]:
        raise ValueError("Panel is not left-justified tasks with a right-justified instrumentation group")
    if source["location"] != plan["side"]:
        raise ValueError("Original side panel moved")
    if {w["id"] for w in source["widgets"]} != set(plan["drop"]):
        raise ValueError("Unexpected right-panel applets")
    old = {p["id"]:p for p in plan["original"]["panels"]}
    retired_ids = {item["id"] for item in plan.get("retire", [])}
    if any(w["type"] in RETIRED for w in target["widgets"]):
        raise ValueError("A retired widget is still on the panel")
    expected = ({w["id"] for w in old[plan["bottom"]]["widgets"]} - retired_ids) | set(plan["move"])
    actual = {w["id"] for w in target["widgets"] if w["type"] != ACTIVITY and w["type"] not in PROTOTYPES}
    if expected != actual or sum(w["type"] == ACTIVITY for w in target["widgets"]) != 1:
        raise ValueError("Retained applets or activity widget differ from plan")
    if plan["merge"]:
        task = next(w for w in target["widgets"] if w["id"] == plan["merge"]["id"])
        if task["launchers"] != plan["merge"]["new"]:
            raise ValueError("Merged launcher pins did not persist")

def undo(plan):
    return "var plan = "+json.dumps(plan)+";\n"+r"""
function arrange(p, wanted) {
    // `index` is not a plain position write, so fix one position at a time and re-read the real order each time.
    function current() {
        return p.widgets().sort(function(a, c){return a.index - c.index;}).map(function(w){return w.id;});
    }
    for (var pass = 0; pass < 3; pass++) {
        for (var i = 0; i < wanted.length; i++) {
            if (current()[i] !== wanted[i]) p.widgetById(wanted[i]).index = i;
        }
        if (JSON.stringify(current()) === JSON.stringify(wanted)) return;
    }
}
var b = panelById(plan.bottom), r = panelById(plan.right);
if (panels().length !== 2 || !b || !r || b.id === r.id)
    throw Error("Original panels no longer exist; use offline backup");
var originals = plan.original.panels;
var oldB = originals.find(function(p){return p.id===b.id;});
var oldR = originals.find(function(p){return p.id===r.id;});
var retired = plan.retire || [];
var retiredIds = retired.map(function(x){return x.id;});
var oldIds = oldB.widgets.concat(oldR.widgets).map(function(w){return w.id;})
    .filter(function(id){return !retiredIds.includes(id);});
var all = b.widgets().concat(r.widgets());
if (!oldIds.every(function(id){return all.some(function(w){return w.id===id;});}) ||
    all.some(function(w){return !oldIds.includes(w.id) && w.type!=="org.alienrobot.helixactivity" && w.type!=="org.alienrobot.helixtasks" && w.type!=="org.alienrobot.helixknob";}))
    throw Error("Applet identity changed; use offline backup");
for (var w of b.widgets("org.alienrobot.helixactivity")) w.remove();
for (var w of b.widgets("org.alienrobot.helixtasks")) w.remove();
for (var w of b.widgets("org.alienrobot.helixknob")) w.remove();
// Recreate each retired widget with its recorded General configuration. Plasma assigns a new id, so keep a map.
var idmap = {};
retired.forEach(function(item) {
    var nw = b.addWidget(item.type);
    if (!nw) throw Error("Could not recreate retired widget " + item.type);
    nw.currentConfigGroup = ["General"];
    Object.keys(item.general || {}).forEach(function(k) { nw.writeConfig(k, item.general[k]); });
    nw.reloadConfig();
    idmap[item.id] = nw.id;
});
for (var id of plan.move) {
    if (b.widgetIds.includes(id)) r.addWidget(b.widgetById(id));
}
if (plan.merge) {
    var task = b.widgetById(plan.merge.id);
    task.currentConfigGroup = ["General"];
    task.writeConfig("launchers",plan.merge.old);
    task.reloadConfig();
}
function restore(p, o) {
    p.location = o.location;
    p.height = o.height;
    if (o.floating !== null && o.floating !== undefined && typeof p.floating !== "undefined") p.floating = o.floating;
    p.lengthMode = o.lengthMode;
    p.alignment = o.alignment;
    p.offset = o.offset;
    p.hiding = o.hiding;
    if (o.minimumLength !== undefined && o.maximumLength !== undefined) {
        // Widen before narrowing so the range never inverts.
        p.maximumLength = Math.max(o.maximumLength, p.maximumLength);
        p.minimumLength = o.minimumLength;
        p.maximumLength = o.maximumLength;
    }
    if (o.lengthMode === "custom") p.length = o.length;
}
restore(b, oldB);
restore(r, oldR);
for (var p of [b,r]) {
    var original = originals.find(function(o){return o.id===p.id;});
    arrange(p, original.widgets.slice().sort(function(a,b){return a.index-b.index;}).map(function(w){
        return idmap[w.id] !== undefined ? idmap[w.id] : w.id;}));
}
print("Original two-panel layout restoration requested.");
"""

def knob_script(action):
    """Plasma script that adds (once) or removes the power knob on the one panel holding hamStatus.

    Only the knob moves: every other widget keeps its id, configuration and relative order. The knob goes directly
    after the activity lamps (or hamStatus without them), which is its RIGHT_GROUP rank. Layout only: the applet is
    preview-only and nothing here touches a service, polkit or the GPU."""
    if action not in ("add", "remove"):
        raise ValueError(action)
    plan = json.dumps(dict(action=action, knob=KNOB, health=HEALTH, activity=ACTIVITY))
    return "var plan = "+plan+";\n"+r"""
function arrange(p, wanted) {
    function current() {
        return p.widgets().sort(function(a, c){return a.index - c.index;}).map(function(w){return w.id;});
    }
    for (var pass = 0; pass < 3; pass++) {
        for (var i = 0; i < wanted.length; i++) {
            if (current()[i] !== wanted[i]) p.widgetById(wanted[i]).index = i;
        }
        if (JSON.stringify(current()) === JSON.stringify(wanted)) return;
    }
}
var hosts = panels().filter(function(p){return p.widgets(plan.health).length > 0;});
if (hosts.length !== 1) throw Error("Expected exactly one panel holding hamStatus");
var b = hosts[0];
if (b.location !== "top" || b.alignment !== "right") throw Error("The hamStatus panel is not the accepted top-right Helix panel");
if (plan.action === "remove") {
    b.widgets(plan.knob).forEach(function(w){w.remove();});
    print("Knob removal requested.");
} else {
    if (!knownWidgetTypes.includes(plan.knob)) throw Error("The knob applet is not installed; rebuild first");
    if (b.widgets(plan.knob).length > 1) throw Error("More than one knob on the panel; remove-knob first");
    var knob = b.widgets(plan.knob)[0] || b.addWidget(plan.knob);
    if (!knob) throw Error("Knob widget creation failed");
    var order = b.widgets().filter(function(w){return w.id !== knob.id;})
        .sort(function(a, c){return a.index - c.index;});
    var anchor = -1;
    order.forEach(function(w, i){ if (w.type === plan.health || w.type === plan.activity) anchor = i; });
    var ids = order.map(function(w){return w.id;});
    ids.splice(anchor + 1, 0, knob.id);
    arrange(b, ids);
    print("Knob placement requested.");
}
"""

def knob_host(report):
    hosts = [p for p in report["panels"] if any(w["type"] == HEALTH for w in p["widgets"])]
    if len(hosts) != 1:
        raise ValueError("Expected exactly one panel holding hamStatus")
    return hosts[0]

def validate_knob(before, after, action):
    """Readback check: only the knob changed, and it sits directly after the jewels (or is gone)."""
    old, new = knob_host(before), knob_host(after)
    if old["id"] != new["id"] or {p["id"] for p in before["panels"]} != {p["id"] for p in after["panels"]}:
        raise ValueError("Panel topology changed")
    strip = lambda ws: [(w["id"], w["type"], w["launchers"], w.get("general")) for w in sorted(ws, key=lambda w: w["index"])
                        if w["type"] != KNOB]
    if strip(old["widgets"]) != strip(new["widgets"]):
        raise ValueError("Widgets other than the knob changed")
    for p in after["panels"]:
        if p["id"] != new["id"] and any(w["type"] == KNOB for w in p["widgets"]):
            raise ValueError("A knob is on another panel")
    order = [w["type"] for w in sorted(new["widgets"], key=lambda w: w["index"])]
    knobs = [i for i, kind in enumerate(order) if kind == KNOB]
    if action == "remove":
        if knobs:
            raise ValueError("The knob is still on the panel")
        return
    if len(knobs) != 1:
        raise ValueError("Expected exactly one knob on the panel")
    jewels = [i for i, kind in enumerate(order) if kind in (HEALTH, ACTIVITY)]
    if knobs[0] != max(jewels) + 1:
        raise ValueError("The knob is not directly after the jewels")

def knob_command(action):
    """Attended add/remove. A failed add (script error or readback mismatch) removes a knob it created and verifies
    the removal. A knob that was already on the panel is moved to its rank by `add` and is left where `add` put it
    if the add then fails: its earlier index is not restored (move it by hand, or run remove-knob)."""
    before = inventory()
    knob_host(before)
    had_knob = any(w["type"] == KNOB for p in before["panels"] for w in p["widgets"])
    backup()
    try:
        mutate(knob_script(action), "Knob placement requested" if action == "add" else "Knob removal requested")
        after = inventory()
        validate_knob(before, after, action)
    except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        if action == "add" and not had_knob:
            print(f"Knob add failed ({exc}); removing it again.", file=sys.stderr, flush=True)
            try:
                mutate(knob_script("remove"), "Knob removal requested")
                validate_knob(before, inventory(), "remove")
            except (ValueError, RuntimeError, subprocess.SubprocessError) as failure:
                raise RuntimeError(f"Knob add failed and its removal did not verify ({failure}); run remove-knob "
                                   "--accept or restore the on-disk backup") from exc
        raise
    print(f"Knob {action} verified on panel {knob_host(after)['id']}.")

def rollback(active, plan):
    """Restore the original two-panel layout and clear the active record only after the readback matches."""
    backup()
    mutate(undo(plan), "restoration requested")
    report = inventory()
    print(json.dumps(report, indent=2))
    old = {p["id"]:p for p in plan["original"]["panels"]}
    new = {p["id"]:p for p in report["panels"]}
    if set(old) != set(new):
        raise ValueError("Rollback topology mismatch; retain backup")
    for key,panel in old.items():
        actual = new[key]
        for prop in ("location","alignment","height","hiding","offset","lengthMode") + (("length",) if panel["lengthMode"] == "custom" else ()):
            if panel[prop] != actual[prop]:
                raise ValueError(f"Rollback panel mismatch on {prop}: {panel[prop]!r} != {actual[prop]!r}")
        gone = {item["id"] for item in plan.get("retire", [])}
        # A recreated widget gets a new id: compare retired widgets by type, everything else by id.
        strip = lambda ws: [("retired" if w["id"] in gone or w["type"] in RETIRED else w["id"], w["type"], w["launchers"])
                            for w in sorted(ws, key=lambda w: w["index"])]
        if strip(panel["widgets"]) != strip(actual["widgets"]):
            raise ValueError("Rollback applet settings/order mismatch")
    if plan.get("rendered_before"):
        deadline = time.time() + 10
        while not docks_equal(plan["rendered_before"], rendered_docks()):
            if time.time() >= deadline:
                raise ValueError("Rollback rendered geometry differs from the original compositor view")
            time.sleep(0.5)
    active.unlink()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("inventory")
    commands.add_parser("undo-preview")
    a = commands.add_parser("accept-preview")
    a.add_argument("--accept", action="store_true", required=True)
    for name in ("plan", "auto-preview"):
        a = commands.add_parser(name)
        a.add_argument("--height", type=int, help="Explicit measured gap override")
    a = commands.add_parser("preview")
    a.add_argument("--bottom", type=int, required=True)
    a.add_argument("--right", type=int, required=True)
    a.add_argument("--height", type=int, required=True)
    a.add_argument("--width", type=int, default=1921)
    a.add_argument("--move", type=int, nargs="*", default=[])
    a.add_argument("--duplicate", type=int, nargs="*", default=[])
    a.add_argument("--side", choices=("left", "right"), default="right")
    b = commands.add_parser("retire")
    b.add_argument("--target", type=int, required=True)
    b.add_argument("--source", type=int, required=True)
    b.add_argument("--duplicate", type=int, nargs="*", default=[])
    b.add_argument("--side", choices=("left", "right"), default="right")
    b.add_argument("--accept", action="store_true", required=True)
    for name in ("add-knob", "remove-knob"):
        k = commands.add_parser(name, help="Attended: place or remove the preview-only power knob after the jewels")
        k.add_argument("--accept", action="store_true", required=True)
    args = p.parse_args()
    if args.command == "inventory":
        print(json.dumps(inventory(), indent=2))
    elif args.command in ("plan", "auto-preview"):
        plan = make_plan(inventory(), args.height if args.height is not None else measure_gap())
        print(json.dumps(plan, indent=2), flush=True)
        if args.command == "auto-preview":
            active = state_dir()/"active.json"
            if active.exists():
                raise ValueError("An earlier preview is unresolved")
            plan["backup"] = str(backup())
            plan["rendered_before"] = rendered_docks()
            fd = os.open(active, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(plan, f)
            try:
                mutate(plan_preview(plan), "Preview requested")
                report = inventory()
                print(json.dumps(report, indent=2))
                validate_preview(plan, report)
                verify_rendered(plan)
            except BaseException as exc:
                print(f"Preview failed ({exc}); restoring the original layout automatically.", file=sys.stderr, flush=True)
                try:
                    rollback(active, plan)
                    print("Original layout restored and verified.", file=sys.stderr)
                except BaseException as failure:
                    print(f"AUTOMATIC ROLLBACK FAILED ({failure}). Run undo-preview, or restore the on-disk backup "
                          f"{plan['backup']} with plasmashell stopped.", file=sys.stderr)
                raise
    elif args.command == "undo-preview":
        active, plan = active_plan()
        rollback(active, plan)
    elif args.command == "accept-preview":
        active, plan = active_plan()
        reservation = Path(os.environ.get("XDG_CONFIG_HOME", Path.home()/".config"))/"helix"/"panel.json"
        if reservation.exists():
            raise ValueError("An accepted panel reservation already exists")
        validate_preview(plan, inventory())
        backup()
        mutate(retire(plan["bottom"],plan["right"],plan["drop"],plan["side"]), "Retirement requested")
        report = inventory()
        print(json.dumps(report, indent=2))
        if len(report["panels"]) != 1 or report["panels"][0]["id"] != plan["bottom"]:
            raise ValueError("Retirement readback failed; retain backup")
        write_reservation(plan)
        active.unlink()
    elif args.command in ("add-knob", "remove-knob"):
        knob_command(args.command.split("-")[0])
    elif args.command == "preview":
        backup()
        mutate(preview(args.bottom,args.right,args.height,args.width,args.move,args.duplicate,side=args.side), "Preview requested")
    else:
        backup()
        mutate(retire(args.target,args.source,args.duplicate,args.side), "Retirement requested")
if __name__ == "__main__":
    main()
