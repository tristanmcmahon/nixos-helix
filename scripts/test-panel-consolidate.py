#!/usr/bin/env python3
"""Offline planner fixtures; no Plasma calls."""
import importlib.util
from pathlib import Path
import unittest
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
        p=panel.make_plan(fixture(),40)
        self.assertEqual(p["merge"]["new"],["a","b","c"])
        self.assertEqual(p["drop"],[5])
        self.assertEqual(p["move"],[6])
        self.assertEqual(p["height"],40)
    def test_unknown_duplicate(self):
        f=fixture()
        f["panels"][1]["widgets"].append({"id":8,"type":"clock","launchers":[]})
        with self.assertRaises(ValueError):
            panel.make_plan(f,40)
    def test_wrong_topology(self):
        f=fixture()
        f["panels"][0]["location"]="top"
        with self.assertRaises(ValueError):
            panel.make_plan(f,40)
    def test_health_required(self):
        f=fixture()
        f["panels"][1]["widgets"].pop()
        with self.assertRaises(ValueError):
            panel.make_plan(f,40)
if __name__=="__main__":
    unittest.main()
