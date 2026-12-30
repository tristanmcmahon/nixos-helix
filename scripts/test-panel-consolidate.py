#!/usr/bin/env python3
"""Offline planner fixtures; no Plasma calls."""
import importlib.util
from pathlib import Path
import io
import json
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock
spec = importlib.util.spec_from_file_location("panel", Path(__file__).with_name("panel-consolidate.py"))
panel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(panel)

def fixture():
    def w(i,t,pins=None):
        return {"id":i,"type":t,"launchers":pins or []}
    return {"screens":1,"panels":[
        {"id":1,"screen":0,"location":"bottom","widgets":[w(3,"org.kde.plasma.taskmanager",["a","b"]),w(4,"clock")]},
        {"id":2,"screen":0,"location":"right","widgets":[w(5,"org.kde.plasma.icontasks",["b","c"]),w(6,panel.HEALTH)]}
    ]}

class PlannerTests(unittest.TestCase):
    def test_merge(self):
        p=panel.make_plan(fixture(),40,{},META_D)
        self.assertEqual(p["merge"]["new"],["a","b","c"])
        self.assertEqual(p["drop"],[5])
        self.assertEqual(p["move"],[6])
        self.assertEqual(p["height"],40)
    def test_unknown_duplicate(self):
        f=fixture()
        f["panels"][1]["widgets"].append({"id":8,"type":"clock","launchers":[]})
        with self.assertRaises(ValueError):
            panel.make_plan(f,40,{})
    def test_wrong_topology(self):
        f=fixture()
        f["panels"][0]["location"]="top"
        with self.assertRaises(ValueError):
            panel.make_plan(f,40,{})
    def test_health_required(self):
        f=fixture()
        f["panels"][1]["widgets"].pop()
        with self.assertRaises(ValueError):
            panel.make_plan(f,40,{})

CAPTURE = {"output": {"name": "DP-3", "geometry": {"x": 0, "y": 0, "width": 3840, "height": 2160}},
           "windows": [{"app": "com.mitchellh.ghostty", "output": "DP-3", "minimized": False,
                        "geometry": {"x": 1920, "y": 49, "width": 1920, "height": 807}},
                       {"app": "com.mitchellh.ghostty", "output": "DP-3", "minimized": True,
                        "geometry": {"x": 1195.96, "y": 679.8, "width": 1674, "height": 887}},
                       {"app": "firefox", "output": "DP-3", "minimized": False,
                        "geometry": {"x": 0, "y": 0, "width": 1920, "height": 2160}}]}

def live_fixture():
    """The topology inventoried on the live Helix session, 2026-12-14."""
    G = {"favoritesPortedToKAstats": "true"}
    def w(i, t, index, pins=None, url="", general=None):
        return {"id": i, "type": t, "index": index, "launchers": pins or [], "url": url, "general": general or {}}
    ns = "file:///nix/store/x-system-path/share/applications/"
    bottom = [w(3, "org.kde.plasma.kickoff", 0, general=G), w(4, "org.kde.plasma.pager", 1),
              w(5, "org.kde.plasma.icontasks", 2, ["applications:systemsettings.desktop", "preferred://filemanager",
                                                   "preferred://browser", "applications:com.mitchellh.ghostty.desktop",
                                                   "applications:steam.desktop", "applications:com.heroicgameslauncher.hgl.desktop"]),
              w(6, "org.kde.plasma.marginsseparator", 3), w(7, "org.kde.plasma.systemtray", 4),
              w(19, "org.kde.plasma.digitalclock", 5), w(20, "org.kde.plasma.showdesktop", 6)]
    side = [w(49, "org.kde.plasma.kickoff", 0, general=G), w(52, "org.kde.plasma.marginsseparator", 1),
            w(78, "org.kde.plasma.icon", 2, url="file:///home/u/.local/share/applications/hamcade.desktop"),
            w(71, "org.kde.plasma.icon", 3, url=ns + "firefox.desktop"),
            w(72, "org.kde.plasma.icon", 4, url=ns + "com.mitchellh.ghostty.desktop"),
            w(73, "org.kde.plasma.icon", 5, url=ns + "steam.desktop"),
            w(74, "org.kde.plasma.icon", 6, url=ns + "obsidian.desktop"),
            w(75, "org.kde.plasma.icon", 7, url="file:///home/u/.local/share/applications/hamcade.desktop"),
            w(77, panel.HEALTH, 8)]
    return {"screens": 1, "panels": [
        {"id": 2, "screen": 0, "location": "bottom", "widgets": bottom},
        {"id": 48, "screen": 0, "location": "left", "widgets": side}]}

PREFS = {"browser": "firefox.desktop", "filemanager": "org.kde.dolphin.desktop"}

class LiveTopologyTests(unittest.TestCase):
    def test_gap_is_measured_from_the_cell_snapped_terminal(self):
        self.assertEqual(panel.gap_from_capture(CAPTURE), 49)

    def test_gap_refuses_an_ambiguous_or_minimized_only_terminal(self):
        data = dict(CAPTURE, windows=[CAPTURE["windows"][1], CAPTURE["windows"][2]])
        with self.assertRaises(ValueError):
            panel.gap_from_capture(data)
        twin = dict(CAPTURE, windows=CAPTURE["windows"] + [CAPTURE["windows"][0]])
        with self.assertRaises(ValueError):
            panel.gap_from_capture(twin)

    def test_the_real_topology_plans(self):
        p = panel.make_plan(live_fixture(), 49, PREFS, META_D)
        self.assertEqual((p["bottom"], p["right"], p["side"]), (2, 48, "left"))
        self.assertEqual(p["move"], [77])                       # only hamStatus is unique to the side panel
        self.assertEqual(sorted(p["drop"]), [49, 52, 71, 72, 73, 74, 75, 78])
        old = live_fixture()["panels"][0]["widgets"][2]["launchers"]
        # Firefox, Ghostty and Steam are already reachable; Obsidian and hamCade are the unique launchers,
        # and the duplicated hamCade icon contributes exactly one pin (in on-screen order).
        self.assertEqual(p["merge"]["new"], old + ["applications:hamcade.desktop", "applications:obsidian.desktop"])
        self.assertEqual({s["id"] for s in p["merge"]["sources"]}, {71, 72, 73, 74, 75, 78})

    def test_every_side_widget_is_accounted_for(self):
        p = panel.make_plan(live_fixture(), 49, PREFS, META_D)
        ids = {w["id"] for w in live_fixture()["panels"][1]["widgets"]}
        self.assertEqual(set(p["move"]) | set(p["drop"]), ids)
        self.assertFalse(set(p["move"]) & set(p["drop"]))

    def test_an_unresolvable_preferred_pin_refuses_instead_of_guessing(self):
        with self.assertRaises(ValueError):
            panel.make_plan(live_fixture(), 49, {})

    def test_kickoff_with_different_configuration_is_not_a_duplicate(self):
        f = live_fixture()
        f["panels"][1]["widgets"][0]["general"] = {"favoritesPortedToKAstats": "false", "icon": "other"}
        with self.assertRaises(ValueError):
            panel.make_plan(f, 49, PREFS)

    def test_an_icon_without_a_readable_target_refuses(self):
        f = live_fixture()
        f["panels"][1]["widgets"][3]["url"] = ""
        with self.assertRaises(ValueError):
            panel.make_plan(f, 49, PREFS)

    def test_a_second_unique_icon_and_a_second_hamstatus_are_never_dropped_silently(self):
        f = live_fixture()
        f["panels"][1]["widgets"].append({"id": 90, "type": panel.HEALTH, "index": 9, "launchers": [], "url": "", "general": {}})
        with self.assertRaises(ValueError):
            panel.make_plan(f, 49, PREFS)


def with_geometry(report):
    """Give the fixture the panel properties the live inventory reports (needed to verify a rollback readback)."""
    out = json.loads(json.dumps(report))
    for p in out["panels"]:
        p.update(length=1111, lengthMode="fit", height=44, alignment="left", offset=0, hiding="dodgewindows", minimumLength=1111, maximumLength=3840, floating=True)
    return out

OUTPUT = {"name": "DP-3", "geometry": {"x": 0, "y": 0, "width": 3840, "height": 2160}}
PLAN = {"width": 1921, "height": 49}
SIDE = {"app": "plasmashell", "caption": "", "output": "DP-3", "geometry": {"x": 0, "y": 1777, "width": 60, "height": 346}}

def dock(x, y, w, h):
    return {"app": "plasmashell", "caption": "", "output": "DP-3", "geometry": {"x": x, "y": y, "width": w, "height": h}}

def rendered(*docks):
    return {"output": OUTPUT, "docks": list(docks)}

class RenderedGeometryTests(unittest.TestCase):
    """The compositor's rectangle is the truth; Plasma's configuration readback is not."""
    def verify(self, *docks):
        with mock.patch.object(panel, "rendered_docks", return_value=rendered(*docks)):
            return panel.verify_rendered(PLAN, settle=0.0)

    def test_the_exact_right_half_strip_passes(self):
        self.verify(dock(1919, 0, 1921, 49), SIDE)

    def test_a_panel_spanning_the_whole_screen_is_rejected(self):
        # What the first live preview actually produced: configuration said one thing, KWin drew the full width.
        with self.assertRaises(ValueError) as caught:
            self.verify(dock(0, 0, 3840, 49), SIDE)
        self.assertIn("differs from the plan", str(caught.exception))

    def test_a_floating_panel_with_margins_is_rejected(self):
        with self.assertRaises(ValueError):
            self.verify(dock(1919, 0, 1921, 65), SIDE)

    def test_a_panel_that_leaks_into_the_left_half_is_rejected(self):
        with self.assertRaises(ValueError):
            self.verify(dock(1800, 0, 2040, 49), SIDE)

    def test_a_panel_not_on_the_top_edge_or_a_wrong_dock_count_is_rejected(self):
        with self.assertRaises(ValueError):
            self.verify(dock(1919, 2100, 1921, 49), SIDE)
        with self.assertRaises(ValueError):
            self.verify(dock(1919, 0, 1921, 49))                   # the side panel vanished

    def test_the_planned_rectangle_is_the_right_hand_slot_of_the_canonical_lattice(self):
        self.assertEqual(panel.expected_dock(PLAN, OUTPUT["geometry"]), {"x": 1919, "y": 0, "width": 1921, "height": 49})

    def test_rollback_comparison_tolerates_content_driven_width_only(self):
        before = rendered(dock(0, 2100, 1075, 60), SIDE)
        self.assertTrue(panel.docks_equal(before, rendered(dock(0, 2100, 1111, 60), SIDE)))
        self.assertFalse(panel.docks_equal(before, rendered(dock(0, 2100, 1075, 49), SIDE)))   # thickness changed
        self.assertFalse(panel.docks_equal(before, rendered(dock(1919, 0, 1921, 49), SIDE)))   # moved
        self.assertFalse(panel.docks_equal(before, rendered(dock(0, 2100, 1075, 60))))        # a panel is missing

class JustificationTests(unittest.TestCase):
    """Commission #9: K-menu and tasks left; jewels, clock and drawer right; tasks absorb the gap."""
    KICK, PAGER, TASKS, SEP = "org.kde.plasma.kickoff", "org.kde.plasma.pager", "org.kde.plasma.icontasks", "org.kde.plasma.marginsseparator"
    TRAY, CLOCK, SHOW = "org.kde.plasma.systemtray", "org.kde.plasma.digitalclock", "org.kde.plasma.showdesktop"

    def types(self, widgets):
        return [t for _, t in widgets]

    def test_group_is_right_justified_in_rank_order(self):
        # show-desktop and the pager are retired (owner decision), so they are not part of the final panel
        current = [(3, self.KICK), (5, self.TASKS), (6, self.SEP), (7, self.TRAY),
                   (19, self.CLOCK), (77, panel.HEALTH), (90, panel.ACTIVITY)]
        self.assertEqual(self.types(panel.panel_order(current)),
                         [self.KICK, self.TASKS, self.SEP, panel.HEALTH, panel.ACTIVITY,
                          self.CLOCK, self.TRAY])

    def test_left_widgets_keep_their_relative_order_and_ids(self):
        current = [(9, "x.b"), (3, self.KICK), (7, self.TRAY), (5, self.TASKS)]
        self.assertEqual(panel.panel_order(current), [(9, "x.b"), (3, self.KICK), (5, self.TASKS), (7, self.TRAY)])

    def test_ordering_is_idempotent_and_a_permutation(self):
        current = [(7, self.TRAY), (3, self.KICK), (19, self.CLOCK), (5, self.TASKS), (77, panel.HEALTH)]
        once = panel.panel_order(current)
        self.assertEqual(sorted(once), sorted(current))
        self.assertEqual(panel.panel_order(once), once)

    def test_preview_script_carries_the_same_rank_list(self):
        js = panel.preview(2, 48, 49, 1921, [77], [49], activity=True, side="left")
        self.assertIn(json.dumps(panel.RIGHT_GROUP), js)
        self.assertIn("plan.rightGroup.indexOf", js)
        self.assertNotIn("order.push(health)", js)           # the old 'before the tray' insertion is gone
        self.assertEqual(panel.RIGHT_GROUP[:2], [panel.HEALTH, panel.ACTIVITY])   # lamps stay adjacent to hamStatus

    def test_validate_preview_rejects_instrumentation_left_of_tasks(self):
        def report(kinds):
            ws = [{"id": 10 + i, "type": t, "index": i, "launchers": []} for i, t in enumerate(kinds)]
            return {"panels": [{"id": 2, "location": "top", "alignment": "right", "hiding": "none", "height": 49,
                                "minimumLength": 1921, "maximumLength": 1921, "floating": False, "widgets": ws},
                               {"id": 48, "location": "left", "widgets": []}]}
        plan = {"bottom": 2, "right": 48, "side": "left", "height": 49, "width": 1921, "drop": [], "merge": None,
                "move": [], "original": {"panels": [{"id": 2, "widgets": []}, {"id": 48, "widgets": []}]}}
        good = [self.KICK, self.TASKS, panel.HEALTH, panel.ACTIVITY, self.CLOCK, self.TRAY]
        bad = [self.KICK, panel.HEALTH, panel.ACTIVITY, self.TASKS, self.CLOCK, self.TRAY]
        plan["original"]["panels"][0]["widgets"] = [{"id": 10 + i, "type": t} for i, t in enumerate(good)
                                                     if t not in (panel.HEALTH, panel.ACTIVITY)]
        # Order failure must be the reason; identity checks are exercised elsewhere, so only assert the order message.
        with self.assertRaises(ValueError) as caught:
            panel.validate_preview(plan, report(bad))
        self.assertIn("right-justified", str(caught.exception))

    def test_tasks_widget_is_elastic_left_aligned_and_clipped(self):
        qml = (Path(__file__).parent.parent / "plasmoids/org.alienrobot.helixtasks/contents/ui/main.qml").read_text()
        for needle in ("Layout.fillWidth: true", "Layout.minimumWidth: cell", "clip: true", "anchors.left: parent.left"):
            self.assertIn(needle, qml)
        self.assertNotIn("Layout.minimumWidth: tasksModel.count", qml)   # minimum must not equal natural width

class KnobPlacementTests(unittest.TestCase):
    """hamLife #831: the preview-only power knob sits directly after the jewels; placing it moves nothing else."""
    KICK, TASKS = "org.kde.plasma.kickoff", "org.kde.plasma.icontasks"
    CLOCK, TRAY = "org.kde.plasma.digitalclock", "org.kde.plasma.systemtray"

    def report(self, kinds, extra=()):
        ws = [{"id": 10 + i, "type": k, "index": i, "launchers": [], "general": {}} for i, k in enumerate(kinds)]
        return {"panels": [{"id": 2, "location": "top", "alignment": "right", "widgets": ws}, *extra]}

    def base(self):
        return [self.KICK, self.TASKS, panel.HEALTH, panel.ACTIVITY, self.CLOCK, self.TRAY]

    def with_knob(self, at):
        before = self.report(self.base())
        after = json.loads(json.dumps(before))
        ws = after["panels"][0]["widgets"]
        for w in ws:
            if w["index"] >= at:
                w["index"] += 1
        ws.append({"id": 99, "type": panel.KNOB, "index": at, "launchers": [], "general": {}})
        return before, after

    def test_knob_ranks_after_the_jewels_and_before_the_clock(self):
        self.assertEqual(panel.RIGHT_GROUP[:3], [panel.HEALTH, panel.ACTIVITY, panel.KNOB])
        current = [(3, self.KICK), (5, self.TASKS), (99, panel.KNOB), (7, self.TRAY), (19, self.CLOCK),
                   (77, panel.HEALTH), (90, panel.ACTIVITY)]
        self.assertEqual([t for _, t in panel.panel_order(current)],
                         [self.KICK, self.TASKS, panel.HEALTH, panel.ACTIVITY, panel.KNOB, self.CLOCK, self.TRAY])
        self.assertIn(panel.KNOB, panel.PROTOTYPES)  # tolerated by validate_preview, removed by undo-preview
        self.assertIn('b.widgets("org.alienrobot.helixknob")) w.remove()', panel.undo({"bottom": 1, "right": 2}))

    def test_add_verifies_only_the_knob_moved_and_where(self):
        before, after = self.with_knob(4)
        panel.validate_knob(before, after, "add")
        for at in (2, 3, 5):   # before hamStatus, between hamStatus and lamps, after the clock
            b, a = self.with_knob(at)
            with self.assertRaises(ValueError):
                panel.validate_knob(b, a, "add")
        moved = json.loads(json.dumps(after))
        moved["panels"][0]["widgets"][1]["general"] = {"changed": "1"}
        with self.assertRaises(ValueError):
            panel.validate_knob(before, moved, "add")
        twice = json.loads(json.dumps(after))
        twice["panels"][0]["widgets"].append({"id": 98, "type": panel.KNOB, "index": 9, "launchers": [], "general": {}})
        with self.assertRaises(ValueError):
            panel.validate_knob(before, twice, "add")
        with self.assertRaises(ValueError):
            panel.validate_knob(before, after, "remove")
        panel.validate_knob(after, before, "remove")

    def test_two_hamstatus_panels_refuse(self):
        r = self.report(self.base(), extra=({"id": 3, "location": "left", "widgets": [
            {"id": 50, "type": panel.HEALTH, "index": 0, "launchers": [], "general": {}}]},))
        with self.assertRaises(ValueError):
            panel.knob_host(r)

    def test_script_is_layout_only_and_checks_its_preconditions(self):
        add, remove = panel.knob_script("add"), panel.knob_script("remove")
        self.assertIn("knownWidgetTypes.includes(plan.knob)", add)
        self.assertIn('b.location !== "top" || b.alignment !== "right"', add)
        self.assertIn("Knob placement requested.", add)
        self.assertIn("Knob removal requested.", remove)
        for js in (add, remove):
            for forbidden in ("--apply", "systemctl", "helix-gpu-power-limit", "polkit", "writeConfig"):
                self.assertNotIn(forbidden, js)
        with self.assertRaises(ValueError):
            panel.knob_script("apply")

    def test_a_failed_add_readback_removes_the_new_knob(self):
        before, _ = self.with_knob(4)
        _, wrong = self.with_knob(2)
        calls = []
        with mock.patch.object(panel, "inventory", side_effect=[before, wrong, before]), \
                mock.patch.object(panel, "backup"), \
                mock.patch.object(panel, "mutate", side_effect=lambda js, s: calls.append(s)), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            with self.assertRaises(ValueError):
                panel.knob_command("add")
        self.assertEqual(calls, ["Knob placement requested", "Knob removal requested"])

    def test_a_script_error_during_add_still_removes_and_verifies(self):
        before, _ = self.with_knob(4)
        calls = []

        def mutate(js, sentinel):
            calls.append(sentinel)
            if sentinel == "Knob placement requested":
                raise RuntimeError("Plasma did not confirm the change")

        with mock.patch.object(panel, "inventory", side_effect=[before, before]), \
                mock.patch.object(panel, "backup"), mock.patch.object(panel, "mutate", side_effect=mutate), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            with self.assertRaises(RuntimeError):
                panel.knob_command("add")
        self.assertEqual(calls, ["Knob placement requested", "Knob removal requested"])

    def test_a_knob_that_was_already_placed_is_not_removed_by_a_failed_add(self):
        _, placed = self.with_knob(4)
        calls = []
        with mock.patch.object(panel, "inventory", side_effect=[placed]), mock.patch.object(panel, "backup"), \
                mock.patch.object(panel, "mutate", side_effect=lambda js, s: (calls.append(s), (_ for _ in ()).throw(
                    RuntimeError("boom")))), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            with self.assertRaises(RuntimeError):
                panel.knob_command("add")
        self.assertEqual(calls, ["Knob placement requested"])


META_D = "Meta+D,Meta+D,Peek at Desktop"


class RetirementTests(unittest.TestCase):
    """Owner decision 15 Dec 2026: retire show-desktop and the pager; Meta+D must keep working; reversible."""

    def plan(self, binding=META_D):
        return panel.make_plan(with_geometry(live_fixture()), 49, PREFS, binding)

    def test_the_retired_widgets_are_declared_once_and_not_in_the_right_group(self):
        self.assertEqual(set(panel.RETIRED), {"org.kde.plasma.showdesktop", "org.kde.plasma.pager"})
        self.assertFalse(set(panel.RETIRED) & set(panel.RIGHT_GROUP))

    def test_the_plan_records_each_retired_widget_with_its_configuration_for_undo(self):
        fixture = with_geometry(live_fixture())
        for w in fixture["panels"][0]["widgets"]:
            if w["type"] == "org.kde.plasma.pager":
                w["general"] = {"displayedText": "None"}
        plan = panel.make_plan(fixture, 49, PREFS, META_D)
        got = {(r["id"], r["type"]): r for r in plan["retire"]}
        self.assertEqual(set(got), {(4, "org.kde.plasma.pager"), (20, "org.kde.plasma.showdesktop")})
        self.assertEqual(got[(4, "org.kde.plasma.pager")]["general"], {"displayedText": "None"})
        self.assertNotIn(4, plan["move"] + plan["drop"])   # nothing else is touched

    def test_retirement_is_refused_unless_meta_d_is_the_configured_shortcut(self):
        for binding in ("", "none,none,Peek at Desktop", "Meta+Ctrl+D,Meta+D,Show Desktop"):
            with self.assertRaises(ValueError) as caught:
                self.plan(binding)
            self.assertIn("Meta+D", str(caught.exception))
        self.plan("Meta+D,Meta+D,Peek at Desktop")  # does not raise

    def test_the_planner_never_touches_the_shortcut(self):
        src = (Path(__file__).parent / "panel-consolidate.py").read_text()
        for forbidden in ("writeConfig(\"Show Desktop", "kwriteconfig", "kglobalaccel"):
            self.assertNotIn(forbidden, src)

    def test_preview_removes_only_the_declared_widgets_after_checking_identity(self):
        plan = self.plan()
        js = panel.plan_preview(plan)
        self.assertIn('"retire": [', js)
        self.assertIn("Retired widget identity changed", js)
        self.assertIn(".remove()", js)
        self.assertNotIn("org.kde.plasma.showdesktop", json.dumps(panel.RIGHT_GROUP))

    def test_undo_recreates_each_retired_widget_with_its_configuration_and_maps_its_new_id(self):
        js = panel.undo(self.plan())
        self.assertIn("b.addWidget(item.type)", js)
        self.assertIn("writeConfig(k, item.general[k])", js)
        self.assertIn("idmap", js)

    def test_validate_preview_rejects_a_remaining_retired_widget(self):
        plan = self.plan()
        original = plan["original"]
        def readback(extra):
            bottom = [w for w in original["panels"][0]["widgets"] if w["type"] not in panel.RETIRED]
            return {"panels": [dict(original["panels"][0], location="top", alignment="right", hiding="none", height=49,
                                    minimumLength=1921, maximumLength=1921, floating=False,
                                    widgets=bottom + extra), original["panels"][1]]}
        with self.assertRaises(ValueError) as caught:
            panel.validate_preview(plan, readback([{"id": 4, "type": "org.kde.plasma.pager", "index": 99, "launchers": []}]))
        self.assertTrue("retired widget" in str(caught.exception) or "right-justified" in str(caught.exception)
                        or "activity" in str(caught.exception))

    def test_rollback_accepts_recreated_widgets_with_new_ids_but_nothing_else_changed(self):
        plan = self.plan()
        original = plan["original"]
        recreated = json.loads(json.dumps(original))
        for w in recreated["panels"][0]["widgets"]:
            if w["type"] in panel.RETIRED:
                w["id"] += 1000                                  # Plasma assigns a new id on recreation
        with tempfile.TemporaryDirectory() as tmp:
            active = Path(tmp) / "active.json"
            active.write_text("{}")
            with mock.patch.object(panel, "backup"), mock.patch.object(panel, "mutate"), \
                 mock.patch.object(panel, "inventory", return_value=recreated), redirect_stdout(io.StringIO()):
                panel.rollback(active, plan)
            self.assertFalse(active.exists())
        changed = json.loads(json.dumps(recreated))
        changed["panels"][0]["widgets"][0]["id"] += 1             # a non-retired widget changed identity
        with tempfile.TemporaryDirectory() as tmp:
            active = Path(tmp) / "active.json"
            active.write_text("{}")
            with mock.patch.object(panel, "backup"), mock.patch.object(panel, "mutate"), \
                 mock.patch.object(panel, "inventory", return_value=changed), redirect_stdout(io.StringIO()):
                with self.assertRaises(ValueError):
                    panel.rollback(active, plan)
            self.assertTrue(active.exists())


class MutationSafetyTests(unittest.TestCase):
    def test_a_script_error_is_not_success(self):
        with mock.patch.object(panel, "evaluate", return_value="file:///x.js:12: Error: Would lose hamStatus"):
            with redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError):
                panel.mutate("js", "Preview requested")
        with mock.patch.object(panel, "evaluate", return_value="Preview requested. Original right panel retained."):
            with redirect_stdout(io.StringIO()):
                panel.mutate("js", "Preview requested")

    def test_a_failed_preview_restores_the_original_layout_automatically(self):
        original = with_geometry(live_fixture())
        calls = []
        def evaluate(js):
            calls.append("undo" if "restoration requested" in js else "preview")
            return ("file:///x.js:178: Error: addWidget failed" if "Preview requested" in js and "restoration" not in js
                    else "Original two-panel layout restoration requested.")
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("plasma-org.kde.plasma.desktop-appletsrc", "plasmashellrc"):
                (__import__("pathlib").Path(tmp) / name).write_text("x")
            env = {"XDG_STATE_HOME": tmp, "XDG_CONFIG_HOME": tmp}
            with mock.patch.dict(os.environ, env), mock.patch.object(sys, "argv", ["panel-consolidate.py", "auto-preview"]), \
                 mock.patch.object(panel, "inventory", return_value=original), mock.patch.object(panel, "evaluate", side_effect=evaluate), \
                 mock.patch.object(panel, "measure_gap", return_value=49), mock.patch.object(panel, "preferred_apps", return_value=PREFS), \
                 mock.patch.object(panel, "shortcut_binding", return_value=META_D), \
                 mock.patch.object(panel, "rendered_docks", return_value=rendered(dock(0, 2100, 1075, 60), SIDE)), \
                 redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(RuntimeError):
                    panel.main()
            self.assertEqual(calls, ["preview", "undo"], "the preview must be followed by an automatic rollback")
            self.assertIn("restoring the original layout automatically", err.getvalue())
            self.assertIn("Original layout restored and verified", err.getvalue())
            self.assertFalse((__import__("pathlib").Path(tmp) / "helix" / "panel-preview" / "active.json").exists(),
                             "the active record is cleared only after a verified rollback")

    def test_a_rollback_that_does_not_match_keeps_the_record_and_says_so(self):
        original = with_geometry(live_fixture())
        changed = json.loads(json.dumps(original))
        changed["panels"][0]["height"] = 49                                   # the readback disagrees with the original
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("plasma-org.kde.plasma.desktop-appletsrc", "plasmashellrc"):
                (__import__("pathlib").Path(tmp) / name).write_text("x")
            env = {"XDG_STATE_HOME": tmp, "XDG_CONFIG_HOME": tmp}
            readbacks = iter([original, changed, changed])                    # plan, validate_preview, rollback readback
            with mock.patch.dict(os.environ, env), mock.patch.object(sys, "argv", ["panel-consolidate.py", "auto-preview"]), \
                 mock.patch.object(panel, "inventory", side_effect=lambda: next(readbacks)), \
                 mock.patch.object(panel, "evaluate", return_value="Preview requested. Original right panel retained."), \
                 mock.patch.object(panel, "measure_gap", return_value=49), mock.patch.object(panel, "preferred_apps", return_value=PREFS), \
                 mock.patch.object(panel, "shortcut_binding", return_value=META_D), \
                 mock.patch.object(panel, "rendered_docks", return_value=rendered(dock(0, 2100, 1075, 60), SIDE)), \
                 redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(Exception):
                    panel.main()
            self.assertIn("AUTOMATIC ROLLBACK FAILED", err.getvalue())
            self.assertTrue((__import__("pathlib").Path(tmp) / "helix" / "panel-preview" / "active.json").exists())


class ReservationWidthTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("jq"), "jq is required to exercise the live validator")
    def test_exact_and_legacy_panel_widths(self):
        source = (Path(__file__).parent / "workspace-recall.sh").read_text()
        match = re.search(r"panel_inset=\$\(jq -er '([^']+)' \"\$panel_file\"\)", source)
        self.assertIsNotNone(match)
        for record, expected in [
            ({"output": "DP-3", "width": 1920, "topInset": 44}, "44"),
            ({"output": "DP-3", "width": 1921, "topInset": 49}, "49"),
            ({"output": "DP-3", "width": 1919, "topInset": 44}, None),
            ({"output": "DP-3", "width": 3840, "topInset": 44}, None),
            ({"output": "DP-4", "width": 1920, "topInset": 44}, None),
            ({"output": "DP-3", "width": 1920, "topInset": 44.5}, None),
        ]:
            with self.subTest(record=record):
                result = subprocess.run(["jq", "-er", match.group(1)], input=json.dumps(record),
                                        text=True, capture_output=True)
                if expected is None:
                    self.assertNotEqual(result.returncode, 0)
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.strip(), expected)



class PanelEdgeArtworkTests(unittest.TestCase):
    def test_flat_artwork_matches_generator_and_preserves_solid_edge_extents(self):
        root = Path(__file__).parent.parent
        generator_spec = importlib.util.spec_from_file_location(
            "panel_style", root / "scripts/generate-helix-plasma-style.py")
        generator = importlib.util.module_from_spec(generator_spec)
        generator_spec.loader.exec_module(generator)
        source = (root / "config/plasma/desktoptheme/helix/widgets/panel-background.svg").read_text()
        self.assertEqual(generator.flat_panel_edges(source), source)
        solid = (root / "config/plasma/desktoptheme/helix/solid/widgets/panel-background.svg").read_text()
        self.assertEqual(solid, source, "opaque and ordinary panel modes must render the same flat frame")
        parts = {e.get("id"): e for e in ET.fromstring(source).iter() if e.get("id")}
        svg_ns = "{http://www.w3.org/2000/svg}"
        for edge, size in {"top": ("32", "6"), "bottom": ("32", "6"),
                           "left": ("6", "32"), "right": ("6", "32")}.items():
            with self.subTest(edge=edge):
                children = list(parts[edge])
                self.assertEqual(len(children), 1)
                self.assertEqual(children[0].tag, svg_ns + "rect")
                self.assertEqual((children[0].get("width"), children[0].get("height")), size)
                self.assertIn("opacity:1", children[0].get("style"))
        for corner, expected in generator.MASK_CORNERS.items():
            self.assertEqual(parts["mask-" + corner].get("d"), expected)
        for part in ("center", "top", "bottom", "left", "right", "topleft",
                     "topright", "bottomleft", "bottomright"):
            self.assertIn("opacity:0", parts["shadow-" + part].get("style"))


if __name__=="__main__":
    unittest.main()
