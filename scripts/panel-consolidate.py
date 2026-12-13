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
var report = panels().map(function(p) {
    return {id:p.id, screen:p.screen, location:p.location, length:p.length,
        lengthMode:p.lengthMode, height:p.height, alignment:p.alignment,
        offset:p.offset, hiding:p.hiding,
        widgets:p.widgets().map(function(w) {
            w.currentConfigGroup = ["General"];
            return {id:w.id, type:w.type, index:w.index,
                launchers:w.readConfig("launchers", [])};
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

TASKS = {"org.kde.plasma.icontasks", "org.kde.plasma.taskmanager"}
ACTIVITY = "org.alienrobot.helixactivity"
HEALTH = "org.alienrobot.hamstatus"

def make_plan(report, height):
    if not 20 <= height <= 100:
        raise ValueError("Panel height outside qualified range")
    panels = report["panels"]
    if len(panels) != 2 or report["screens"] != 1:
        raise ValueError("Expected precisely two panels and one screen")
    by_location = {p["location"]: p for p in panels}
    if set(by_location) != {"bottom", "right"}:
        raise ValueError("Expected bottom and right panels")
    bottom, right = by_location["bottom"], by_location["right"]
    if bottom["screen"] != right["screen"]:
        raise ValueError("Panels are on different screens")
    left = bottom["widgets"]
    other = right["widgets"]
    all_widgets = left + other
    if sum(w["type"] == HEALTH for w in all_widgets) != 1:
        raise ValueError("Expected exactly one existing hamStatus")
    if any(w["type"] == ACTIVITY for w in all_widgets):
        raise ValueError("Activity widget already present; use manual review")
    drop, move, merge = [], [], None
    task_left = [w for w in left if w["type"] in TASKS]
    task_right = [w for w in other if w["type"] in TASKS]
    if len(task_left) > 1 or len(task_right) > 1:
        raise ValueError("Ambiguous task manager responsibilities")
    if task_left and task_right:
        a, b = task_left[0], task_right[0]
        if not all(isinstance(w["launchers"], list) and
                   all(isinstance(x, str) for x in w["launchers"])
                   for w in (a,b)):
            raise ValueError("Cannot safely decode launcher lists")
        # Prefer the bottom's established general-purpose task manager.
        pins = list(dict.fromkeys(a["launchers"] + b["launchers"]))
        merge = {"id": a["id"], "old": a["launchers"], "new": pins,
                 "source": b["id"], "sourcePins": b["launchers"]}
        drop.append(b["id"])
    for w in other:
        if w["id"] in drop:
            continue
        # No implicit disposal of arbitrary plugins or their settings.
        if any(x["type"] == w["type"] for x in left):
            raise ValueError(f"Duplicate {w['type']} requires explicit review")
        move.append(w["id"])
    return {"bottom":bottom["id"],"right":right["id"],"height":height,
            "width":1921,"move":move,"drop":drop,"merge":merge,
            "original":report}

def measure_gap():
    capture = subprocess.run(["bash", str(Path(__file__).with_name("workspace-capture.sh"))],
                             check=True, text=True, capture_output=True, timeout=30)
    data = json.loads(capture.stdout)
    output = data["output"]
    if not output or output["name"] != "DP-3":
        raise ValueError("Canonical output unavailable")
    origin = output["geometry"]
    if (origin["width"],origin["height"]) != (3840,2160):
        raise ValueError("Canonical output size unavailable")
    windows = [w for w in data["windows"] if w["app"].lower() ==
               "com.mitchellh.ghostty" and w["output"] == "DP-3" and
               not w["minimized"] and w["geometry"]["x"] == origin["x"]+1919
               and w["geometry"]["width"] == 1921]
    if len(windows) != 1:
        raise ValueError("Cannot identify the canonical visible terminal")
    gap = windows[0]["geometry"]["y"]-origin["y"]
    if not 20 <= gap <= 100:
        raise ValueError(f"Measured top-right gap is {gap}px; geometry needs qualification")
    return gap

def plan_preview(plan):
    return preview(plan["bottom"], plan["right"], plan["height"], plan["width"],
                   plan["move"], plan["drop"], plan.get("merge"), True)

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

def preview(bottom, right, height, width, ids, drop, merge=None, activity=False):
    # Move existing applets, never clone them or discard settings. Explicit
    # IDs make choices reviewable against the inventory rather than guessing.
    plan = json.dumps(dict(bottom=bottom, right=right, height=height,
                           width=width, move=ids, drop=drop, merge=merge, activity=activity))
    return "var plan = "+plan+";\n"+r"""
var ps = panels();
var b = panelById(plan.bottom), r = panelById(plan.right);
if (ps.length !== 2 || !b || !r || b.id === r.id ||
    b.location !== "bottom" || r.location !== "right" || b.screen !== r.screen)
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
    var target = b.widgetById(plan.merge.id), source = r.widgetById(plan.merge.source);
    if (!target || !source) throw Error("Task manager identity changed");
    target.currentConfigGroup = ["General"];
    source.currentConfigGroup = ["General"];
    if (JSON.stringify(target.readConfig("launchers", [])) !== JSON.stringify(plan.merge.old) ||
        JSON.stringify(source.readConfig("launchers", [])) !== JSON.stringify(plan.merge.sourcePins))
        throw Error("Launcher list changed since inventory");
}
b.location = "top";
b.alignment = "right";
b.offset = 0;
b.height = plan.height;
b.lengthMode = "custom";
b.length = plan.width;
b.hiding = "none";
plan.move.forEach(function(id){
    var w = r.widgetById(id);
    b.addWidget(w);
});
if (plan.merge) {
    target.writeConfig("launchers", plan.merge.new);
    target.reloadConfig();
}
if (plan.activity) {
    var status = b.widgets("org.alienrobot.hamstatus")[0];
    var activity = b.addWidget("org.alienrobot.helixactivity");
    if (!activity) throw Error("Activity widget creation failed");
    activity.index = status.index + 1;
}
print("Preview requested. Original right panel and its remaining widgets retained.");
"""
def retire(target, source, ids):
    return "var plan = "+json.dumps(dict(target=target, source=source, ids=ids))+";\n"+r"""
var b = panelById(plan.target), r = panelById(plan.source);
if (panels().length !== 2 || !b || !r || b.id === r.id ||
    b.location !== "top" || b.alignment !== "right" || b.hiding !== "none" ||
    r.location !== "right" || b.screen !== r.screen ||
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

def validate_preview(plan, report):
    panels = {p["id"]:p for p in report["panels"]}
    if set(panels) != {plan["bottom"],plan["right"]}:
        raise ValueError("Panel topology changed; use manual review")
    target, source = panels[plan["bottom"]], panels[plan["right"]]
    if (target["location"], target["alignment"], target["hiding"]) != ("top","right","none"):
        raise ValueError("Target is not permanent top-right")
    if target["height"] != plan["height"] or target["length"] != plan["width"]:
        raise ValueError("Actual panel dimensions differ from plan")
    if source["location"] != "right":
        raise ValueError("Original right panel moved")
    if {w["id"] for w in source["widgets"]} != set(plan["drop"]):
        raise ValueError("Unexpected right-panel applets")
    old = {p["id"]:p for p in plan["original"]["panels"]}
    expected = {w["id"] for w in old[plan["bottom"]]["widgets"]} | set(plan["move"])
    actual = {w["id"] for w in target["widgets"] if w["type"] != ACTIVITY}
    if expected != actual or sum(w["type"] == ACTIVITY for w in target["widgets"]) != 1:
        raise ValueError("Retained applets or activity widget differ from plan")
    if plan["merge"]:
        task = next(w for w in target["widgets"] if w["id"] == plan["merge"]["id"])
        if task["launchers"] != plan["merge"]["new"]:
            raise ValueError("Merged launcher pins did not persist")

def undo(plan):
    return "var plan = "+json.dumps(plan)+";\n"+r"""
var b = panelById(plan.bottom), r = panelById(plan.right);
if (panels().length !== 2 || !b || !r || b.id === r.id)
    throw Error("Original panels no longer exist; use offline backup");
var originals = plan.original.panels;
var oldB = originals.find(function(p){return p.id===b.id;});
var oldR = originals.find(function(p){return p.id===r.id;});
var oldIds = oldB.widgets.concat(oldR.widgets).map(function(w){return w.id;});
var all = b.widgets().concat(r.widgets());
if (!oldIds.every(function(id){return all.some(function(w){return w.id===id;});}) ||
    all.some(function(w){return !oldIds.includes(w.id) && w.type!=="org.alienrobot.helixactivity";}))
    throw Error("Applet identity changed; use offline backup");
for (var w of b.widgets("org.alienrobot.helixactivity")) w.remove();
for (var id of plan.move) {
    if (b.widgetIds.includes(id)) r.addWidget(b.widgetById(id));
}
if (plan.merge) {
    var task = b.widgetById(plan.merge.id);
    task.currentConfigGroup = ["General"];
    task.writeConfig("launchers",plan.merge.old);
    task.reloadConfig();
}
for (var prop of ["location","alignment","offset","height","lengthMode","length","hiding"])
    b[prop]=oldB[prop];
for (var p of [b,r]) {
    var original = originals.find(function(o){return o.id===p.id;});
    original.widgets.slice().sort(function(a,b){return a.index-b.index;}).forEach(function(w){
        p.widgetById(w.id).index=w.index;
    });
}
print("Original two-panel layout restoration requested.");
"""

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
    b = commands.add_parser("retire")
    b.add_argument("--target", type=int, required=True)
    b.add_argument("--source", type=int, required=True)
    b.add_argument("--duplicate", type=int, nargs="*", default=[])
    b.add_argument("--accept", action="store_true", required=True)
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
            fd = os.open(active, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(plan, f)
            print(evaluate(plan_preview(plan)))
            report = inventory()
            print(json.dumps(report, indent=2))
            validate_preview(plan, report)
    elif args.command == "undo-preview":
        active, plan = active_plan()
        backup()
        print(evaluate(undo(plan)))
        report = inventory()
        print(json.dumps(report, indent=2))
        # Only clear the active record after original IDs, positions and pins return.
        old = {p["id"]:p for p in plan["original"]["panels"]}
        new = {p["id"]:p for p in report["panels"]}
        if set(old) != set(new):
            raise ValueError("Rollback topology mismatch; retain backup")
        for key,panel in old.items():
            actual = new[key]
            for prop in ("location","alignment","height","length","hiding","offset","lengthMode"):
                if panel[prop] != actual[prop]:
                    raise ValueError("Rollback panel geometry mismatch")
            if sorted(panel["widgets"],key=lambda w:w["index"]) != sorted(actual["widgets"],key=lambda w:w["index"]):
                raise ValueError("Rollback applet settings/order mismatch")
        active.unlink()
    elif args.command == "accept-preview":
        active, plan = active_plan()
        reservation = Path(os.environ.get("XDG_CONFIG_HOME", Path.home()/".config"))/"helix"/"panel.json"
        if reservation.exists():
            raise ValueError("An accepted panel reservation already exists")
        validate_preview(plan, inventory())
        backup()
        print(evaluate(retire(plan["bottom"],plan["right"],plan["drop"])))
        report = inventory()
        print(json.dumps(report, indent=2))
        if len(report["panels"]) != 1 or report["panels"][0]["id"] != plan["bottom"]:
            raise ValueError("Retirement readback failed; retain backup")
        write_reservation(plan)
        active.unlink()
    elif args.command == "preview":
        backup()
        print(evaluate(preview(args.bottom,args.right,args.height,args.width,args.move,args.duplicate)))
    else:
        backup()
        print(evaluate(retire(args.target,args.source,args.duplicate)))
if __name__ == "__main__":
    main()
