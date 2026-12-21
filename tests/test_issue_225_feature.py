"""Offline tests for the Netdata preset collection (nixos-helix#225).

The collection is the JSON document embedded in desktop/workspace.nix and
installed read-only as /etc/helix/netdata-presets.json. These tests read only
files this change owns (workspace.nix, recall.js) and parse the document
headless. They do not evaluate Nix, query a Netdata parent or open Gaze.
"""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
NIX = (ROOT / "desktop/workspace.nix").read_text()
RECALL = (ROOT / "config/workspace/recall.js").read_text()

MATCH = re.search(r"presetsJson = ''\n(.*?)\n  '';\nin\n", NIX, re.S)
RAW = MATCH.group(1) if MATCH else ""
DOC = json.loads(RAW) if RAW else {}
VIEWS = {v["id"]: v for v in DOC.get("views", [])}


def all_series():
    return [s for v in DOC["views"] for s in v.get("series", [])]


class DocumentTests(unittest.TestCase):
    def test_embedded_and_installed_read_only(self):
        self.assertTrue(RAW, "presetsJson block not found")
        self.assertIn('environment.etc."helix/netdata-presets.json".text = presetsJson;', NIX)
        self.assertEqual(DOC["schema"], 1)
        self.assertEqual(DOC["issue"], "nixos-helix#225")

    def test_nix_string_has_no_interpolation(self):
        self.assertNotIn("${", RAW)
        self.assertNotIn("''", RAW)

    def test_five_views_in_navigation_order(self):
        order = DOC["navigation"]["order"]
        self.assertEqual(order, ["estate", "network", "storage-services", "factory", "history"])
        self.assertEqual(list(VIEWS), order)
        self.assertTrue(DOC["navigation"]["wraps"])

    def test_proposed_not_linked_and_has_rollback(self):
        self.assertEqual(DOC["status"], "proposed")
        self.assertIs(DOC["linked_into_gaze"], False)
        self.assertEqual(DOC["owner_review"], "pending")
        self.assertIn("environment.etc", DOC["rollback"])
        self.assertIn("workspace.nix", DOC["rollback"])

    def test_unverified_inventory_is_stated_not_invented(self):
        inv = DOC["inventory"]
        self.assertEqual(inv["streamed_nodes"], ["infernalnexus", "helix"])
        for key in ("deployed_version", "native_preset_mechanism"):
            self.assertTrue(inv[key].startswith("unverified"), key)
        self.assertIn("owner approval", inv["if_native_unavailable"])

    def test_no_new_stack_secrets_or_exposure(self):
        for key, value in DOC["constraints"].items():
            self.assertIs(value, False, key)
        low = RAW.lower()
        for bad in ("grafana", "prometheus", "http://", "https://", "password", "token", "api key"):
            self.assertNotIn(bad, low)
        self.assertIsNone(re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", low))
        self.assertIsNone(re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", RAW))

    def test_workspace_nix_adds_no_services_ports_or_mounts(self):
        for bad in ("services.", "systemd.services", "systemd.tmpfiles", "firewall",
                    "fileSystems", "mount ", "virtualisation"):
            self.assertNotIn(bad, NIX)


class SeriesTests(unittest.TestCase):
    def test_every_series_has_scope_unit_and_coverage(self):
        ids = set()
        for s in all_series():
            self.assertIn("context" if "context" in s else "source", s)
            for key in ("id", "title", "unit", "scope", "coverage"):
                self.assertTrue(s.get(key), (s.get("id"), key))
            self.assertIn(s["coverage"], DOC["coverage_profiles"])
            self.assertNotIn(s["id"], ids)
            ids.add(s["id"])

    def test_panel_budget_fits_the_right_hand_slot(self):
        lay = DOC["layout"]
        self.assertLessEqual(lay["max_panels"], lay["columns"] * lay["rows"])
        self.assertGreaterEqual(lay["width_px"] / lay["columns"], 600)
        self.assertGreaterEqual(lay["height_px"] / lay["rows"], 380)
        for v in DOC["views"]:
            count = len(v.get("series", v.get("series_refs", [])))
            self.assertLessEqual(count, lay["max_panels"], v["id"])

    def test_coverage_profiles_never_claim_infernalnexus_is_measured(self):
        for name, p in DOC["coverage_profiles"].items():
            self.assertFalse(p["infernalnexus"].startswith("configured"), name)
        self.assertTrue(DOC["coverage_profiles"]["helix-gpu"]["helix"].startswith("configured"))

    def test_estate_is_per_node_and_never_summed(self):
        ids = {s["id"] for s in VIEWS["estate"]["series"]}
        for want in ("estate.cpu", "estate.ram", "estate.io", "estate.net", "estate.nodes",
                     "estate.gpu-temp"):
            self.assertIn(want, ids)
        by = {s["id"]: s for s in VIEWS["estate"]["series"]}
        for key in ("estate.cpu", "estate.ram"):
            self.assertIn("never summed across nodes", by[key]["scope"])
        self.assertIn("no cross-node sum", by["estate.net"]["scope"])
        self.assertIn("per node", by["estate.io"]["scope"])
        self.assertIn("per streamed node", by["estate.nodes"]["scope"])

    def test_network_separates_physical_from_virtual_and_keeps_both_ends_apart(self):
        by = {s["id"]: s for s in VIEWS["network"]["series"]}
        self.assertIn("real only", by["network.phys"]["scope"])
        self.assertIn("virtual only", by["network.virt"]["scope"])
        self.assertIn("never added", by["network.phys"]["scope"])
        self.assertIn("unknown", by["network.speed"]["scope"])
        self.assertIn("not inferred", by["network.speed"]["scope"])
        for want in ("network.errors", "network.drops", "network.retrans"):
            self.assertIn(want, by)
        for s in by.values():
            self.assertRegex(s["unit"], r"kilobits/s|/s")

    def test_storage_leaves_service_health_to_hamfence(self):
        v = VIEWS["storage-services"]
        self.assertEqual([l["to"] for l in v["links"]], ["hamfence"])
        self.assertIn("authority", v["links"][0]["purpose"])
        self.assertFalse([s for s in v["series"] if "service" in s["context"]])
        nas = [s for s in v["series"] if s["id"] == "storage.nas-net"][0]
        self.assertEqual(nas["state_until_named"], "unknown")

    def test_factory_links_to_observatory_and_does_not_attribute(self):
        v = VIEWS["factory"]
        self.assertEqual([l["to"] for l in v["links"]], ["observatory"])
        self.assertIn("not recreated", v["links"][0]["purpose"])
        self.assertTrue(v["attribution"].startswith("none"))
        contexts = {s["context"] for s in v["series"]}
        self.assertTrue({"system.cpu", "nvidia_smi.gpu_utilization", "system.io",
                         "system.net"} <= contexts)
        for s in v["series"]:
            if s["context"].startswith("nvidia_smi."):
                self.assertIn("not per process", s["scope"])

    def test_history_reuses_estate_series_with_comparable_windows(self):
        v = VIEWS["history"]
        ids = {s["id"] for s in all_series()}
        self.assertTrue(set(v["series_refs"]) <= ids)
        wins = {w["id"]: w for w in DOC["windows"]}
        self.assertTrue(set(v["windows"]) <= set(wins))
        kinds = {wins[w]["kind"] for w in v["windows"]}
        self.assertEqual(kinds, {"short", "long"})
        secs = [wins[w]["seconds"] for w in v["windows"]]
        self.assertEqual(secs, sorted(secs))
        for w in wins.values():
            if w["kind"] == "long":
                self.assertIn("unverified", w["requires"])

    def test_missing_data_states_are_distinct(self):
        st = DOC["states"]
        self.assertEqual(set(st), {"live", "idle", "stale", "unknown", "uninstrumented"})
        self.assertIn("never zero", st["stale"])
        self.assertIn("never healthy", st["unknown"])
        self.assertIn("never as idle or healthy", st["uninstrumented"])


class GapTests(unittest.TestCase):
    def test_visibility_gaps_are_listed_without_metrics(self):
        gaps = {g["id"]: g for g in DOC["gaps"]}
        for want in ("router", "switches", "remote-nodes", "wan", "overlay", "nas",
                     "infernalnexus-collectors", "inference"):
            self.assertIn(want, gaps)
            self.assertEqual(gaps[want]["decision"], "owner")
        # A gap is not a series: no context or view is named after one.
        contexts = " ".join(s.get("context", "") for s in all_series())
        for word in ("wan", "router", "switch", "snmp", "vpn", "wireguard", "tailscale"):
            self.assertNotIn(word, contexts)


class ControllerUntouchedTests(unittest.TestCase):
    def test_recall_controller_neither_embeds_dashboards_nor_launches_them(self):
        low = RECALL.lower()
        for bad in ("netdata", "grafana", "prometheus", "http://", "https://", "xdg-open"):
            self.assertNotIn(bad, low)
        self.assertIn('registerShortcut("HelixNamedPlaneGaze"', RECALL)
        self.assertIn('"Meta+Num+2", toggleGaze', RECALL)


if __name__ == "__main__":
    unittest.main()
