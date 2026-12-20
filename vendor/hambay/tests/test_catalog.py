"""Catalogue from a real export (hamLife inbox, 2026-12-20) and agreement with the Observatory's live feed."""
import copy
import json
import unittest
from pathlib import Path

from hambay import catalog, hams

FIX = Path(__file__).with_name("fixtures")
EXPORT = json.loads((FIX / "export-2026-12-20.json").read_text())
FEED = json.loads((FIX / "observatory-live-sample.json").read_text())
READY = sorted(i["id"] for i in EXPORT["inbox"]["lanes"]["ready_for_acceptance"])


class Catalogue(unittest.TestCase):
    def setUp(self):
        self.cat = catalog.catalogue(copy.deepcopy(EXPORT), 5)

    def test_arrivals_are_exactly_hamlifes_owner_lanes(self):
        self.assertEqual(self.cat["state"], "ready")
        self.assertEqual(sorted(c["id"] for c in self.cat["arrivals"]), READY)
        self.assertEqual(len(READY), 7)
        self.assertEqual(self.cat["skipped"], 0)

    def test_product_language_and_identity(self):
        c = next(c for c in self.cat["arrivals"] if c["id"].endswith("hamcomp-26-332"))
        self.assertEqual(c["ham"], "hamComp")  # from the merge-on-accept marker, not the capability's ledger repo (hamLife)
        self.assertEqual(c["title"], "Stop one odd ZIP in the ROM archive from aborting status and progress")
        self.assertTrue(c["why"].startswith("hamcomp status and hamcomp progress decide whether a game is playable."))
        self.assertLessEqual(len(c["why"]), 300)
        q = c["qualification"]
        self.assertEqual(q["review"]["verdict"], "fit")
        self.assertEqual(q["review"]["findings"], 0)
        self.assertEqual((q["ci"]["repo"], q["ci"]["pr"], q["ci"]["passed"]), ("tristanmcmahon/hamComp", 29, True))
        ident = c["identity"]
        self.assertEqual(len(ident["digest"]), 64)
        self.assertEqual((ident["repo"], ident["pr"], ident["commission"]), ("tristanmcmahon/hamComp", 29, 332))
        self.assertEqual(ident["head"], "b5bbe51898aa6cdc5e47303ece3c6ffbff4846f9")
        self.assertEqual(ident["pr_url"], "https://github.com/tristanmcmahon/hamComp/pull/29")
        self.assertIn("merges exactly head b5bbe5189", c["authorises"])
        self.assertIsNone(c["preview"])  # no isolated preview is qualified yet; never invented

    def test_collection_distinguishes_accepted_merged_installed(self):
        rows = {r["id"]: r for r in self.cat["collection"]}
        r = rows["hamLife#81/cap-product-hamtunes-3-248"]
        self.assertEqual((r["ham"], r["accepted"], r["merged"], r["installed"]), ("hamTunes", "signed", True, None))
        tk = rows["hamLife#81/selection-toolkit"]
        self.assertEqual((tk["accepted"], tk["merged"]), ("signed", None))  # no marker: merge state unknown, not assumed
        self.assertTrue(all(r["installed"] is None for r in self.cat["collection"]))
        ats = [r["at"] or 0 for r in self.cat["collection"]]
        self.assertEqual(ats, sorted(ats, reverse=True))
        groups = dict(catalog.by_ham(self.cat["collection"]))
        self.assertIn("hamCade", groups)

    def test_signed_but_not_yet_merged(self):
        ex = copy.deepcopy(EXPORT)
        cid = "hamLife#81/cap-product-hamtunes-3-248"
        ex["nodes"][cid]["state"] = "candidate_ready"   # signature verified, ledger not advanced: merge pending
        row = next(r for r in catalog.catalogue(ex, 5)["collection"] if r["id"] == cid)
        self.assertEqual((row["accepted"], row["merged"]), ("signed", False))

    def test_states_never_show_unreadable_as_empty(self):
        self.assertEqual(catalog.catalogue(None, 5)["state"], "unavailable")
        bad = copy.deepcopy(EXPORT)
        bad["inbox"] = {"state": "unreadable"}
        self.assertEqual(catalog.catalogue(bad, 5)["state"], "unavailable")
        self.assertEqual(catalog.catalogue(copy.deepcopy(EXPORT), None)["state"], "unavailable")
        self.assertEqual(catalog.catalogue(copy.deepcopy(EXPORT), 10 ** 6)["state"], "stale")
        empty = copy.deepcopy(EXPORT)
        empty["inbox"]["lanes"]["ready_for_acceptance"] = []
        out = catalog.catalogue(empty, 5)
        self.assertEqual(out["state"], "empty")
        self.assertTrue(out["collection"])  # the collection still shows when nothing is new

    def test_malformed_items_are_counted_not_raised(self):
        ex = copy.deepcopy(EXPORT)
        ex["inbox"]["lanes"]["ready_for_acceptance"] += [None, {"id": ""}, {"id": "x", "brief": "junk", "qualification": 5}]
        out = catalog.catalogue(ex, 5)
        self.assertEqual(len(out["arrivals"]), 8)
        self.assertGreaterEqual(out["skipped"], 2)

    def test_returned_and_deferred(self):
        ex = copy.deepcopy(EXPORT)
        item = dict(ex["inbox"]["lanes"]["ready_for_acceptance"][0])
        ex["inbox"]["lanes"]["ready_for_acceptance"] = ex["inbox"]["lanes"]["ready_for_acceptance"][1:]
        item.update(lane="hamlife", reason="returned by owner for rework", feedback="Make the shelf scroll")
        ex["inbox"]["lanes"]["hamlife"].append(item)
        out = catalog.catalogue(ex, 5)
        self.assertEqual([r["feedback"] for r in out["returned"]], ["Make the shelf scroll"])
        self.assertNotIn(item["id"], [c["id"] for c in out["arrivals"]])


class Agreement(unittest.TestCase):
    def test_agrees_with_observatory_sample(self):
        # both fixtures were taken a minute apart on 2026-12-20 from the live pilot: same seven items
        self.assertEqual(catalog.agreement(READY, FEED), {"state": "agree", "only_hambay": [], "only_observatory": []})

    def test_reports_difference(self):
        out = catalog.agreement(READY[1:] + ["hamLife#81/new"], FEED)
        self.assertEqual(out["state"], "disagree")
        self.assertEqual((out["only_hambay"], out["only_observatory"]), (["hamLife#81/new"], READY[:1]))

    def test_unavailable_or_truncated_feed_proves_nothing(self):
        self.assertEqual(catalog.agreement(READY, None)["state"], "unavailable")
        self.assertEqual(catalog.agreement(READY, {"schema": 2})["state"], "unavailable")
        cut = copy.deepcopy(FEED)
        cut["decisions"]["count"] = 9
        self.assertEqual(catalog.agreement(READY, cut)["state"], "unavailable")


class HamIdentity(unittest.TestCase):
    def test_known_and_unknown(self):
        self.assertEqual(hams.identity("hamComp")["group"], "gaming")
        self.assertEqual(hams.identity("nixos-helix")["display"], "Helix")
        u = hams.identity("hamNew")
        self.assertIn(u["glyph"], hams.GLYPHS)
        self.assertIsNone(u["role"])
        self.assertEqual(hams.identity(None)["display"], "Unattributed")

    def test_groups_match_observatory(self):
        for name, h in FEED["hams"].items():
            if name in hams.HAMS:
                self.assertEqual(hams.identity(name)["group"], h["group"], name)


if __name__ == "__main__":
    unittest.main()
