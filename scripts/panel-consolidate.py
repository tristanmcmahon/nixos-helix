#!/usr/bin/env python3
"""Attended Plasma panel consolidation: inventory, reversible move, retirement."""
import argparse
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
                launchers:w.readConfig("launchers", "")};
        })};
});
print(JSON.stringify({panels:report, screens:screenCount}));
"""
def evaluate(js):
    result = subprocess.run(["busctl", "--user", "call", "org.kde.plasmashell",
        "/PlasmaShell", "org.kde.PlasmaShell", "evaluateScript", "s", js],
        check=True, text=True, capture_output=True, timeout=20)
    print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="")

def backup():
    state = Path(os.environ.get("XDG_STATE_HOME", Path.home()/".local/state"))/"helix"/"panel-preview"
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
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

def preview(bottom, right, height, width, ids, drop):
    # Move existing applets, never clone them or discard settings. Explicit
    # IDs make choices reviewable against the inventory rather than guessing.
    plan = json.dumps(dict(bottom=bottom, right=right, height=height,
                           width=width, move=ids, drop=drop))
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
def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("inventory")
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
        evaluate(INVENTORY)
    elif args.command == "preview":
        backup()
        evaluate(preview(args.bottom,args.right,args.height,args.width,args.move,args.duplicate))
    else:
        backup()
        evaluate(retire(args.target,args.source,args.duplicate))
if __name__ == "__main__":
    main()
