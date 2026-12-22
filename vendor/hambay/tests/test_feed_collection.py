"""hamBay D4, D5, D7 (owner decisions 2026-12-22): from ``hamlife inbox --json`` the collection says merged and in use truthfully, including
capabilities without the merge-on-accept marker, and shows owner-merged direct engineering labelled and never as an acceptance."""
import copy
import json
import unittest
from pathlib import Path

from hambay import catalog

FIX = Path(__file__).with_name("fixtures")
EXPORT = json.loads((FIX / "export-2026-12-20.json").read_text())
H = "1" * 40
TOOLKIT = "hamLife#81/selection-toolkit"
TUNES = "hamLife#81/cap-product-hamtunes-3-248"
CADE = "hamLife#81/cap-harvest-hamcade-15-280"
DATA = "hamLife#51/data-model"


def feed():
    """The 2026-12-20 export as hamLife's feed would carry it: same inbox and display facts, plus the new records."""
    ex = copy.deepcopy(EXPORT)
    ex["schema"] = "hamlife-inbox/1"
    ex["collection"] = [
        {"id": TOOLKIT, "kind": "capability", "accepted": "signed",
         "merge": {"state": "merged", "repo": "tristanmcmahon/hamLife", "pr": 186, "head": None, "commit": H, "source": "merge commit of PR #186"},
         "in_use": {"state": "in_use", "label": "in use", "how": None, "reason": None, "source": "checkout"}},
        {"id": TUNES, "kind": "capability", "accepted": "signed",
         "merge": {"state": "merged", "repo": "tristanmcmahon/hamTunes", "pr": 8, "head": "c" * 40, "commit": None, "source": "marker"},
         "in_use": {"state": "merged_not_in_use", "label": "merged, not yet in use: update the hamTunes checkout",
                    "how": "update the hamTunes checkout (git -C ~/Projects/hamTunes pull --ff-only)", "reason": None, "source": "checkout"}},
        {"id": CADE, "kind": "capability", "accepted": "signed",
         "merge": {"state": "merged", "repo": "tristanmcmahon/hamCade", "pr": 15, "head": "d" * 40, "commit": None, "source": "marker"},
         "in_use": {"state": "unknown", "label": "unknown", "how": None, "reason": "the hamCade checkout has not fetched the merge", "source": None}},
        {"id": DATA, "kind": "capability", "accepted": None,
         "merge": {"state": "retired", "repo": "tristanmcmahon/hamLife", "pr": None, "head": None, "commit": None, "source": "retired"},
         "in_use": {"state": "unknown", "label": "unknown", "how": None, "reason": "retired; never adopted", "source": None}},
    ]
    ex["direct"] = [
        {"id": "register:xe-hambay-pr15", "label": "direct (owner-merged)", "repo": "tristanmcmahon/hamBay", "pr": 15, "commit": H,
         "commit_short": "6aaa11cabe51", "merged_at": "2026-12-20T17:56:23Z", "title": None, "why": "Mast shows ledger faults.", "sources": ["github", "register"],
         "register": "xe-hambay-pr15", "in_use": {"state": "in_use", "label": "in use", "how": None, "reason": None, "source": "vendor"}},
        {"id": "github:hamBay#13", "label": "direct (owner-merged)", "repo": "tristanmcmahon/hamBay", "pr": 13, "commit": None, "commit_short": None,
         "merged_at": "2026-12-19T00:00:00Z", "title": "hamBay 0.1", "sources": ["github"], "register": None,
         "in_use": {"state": "unknown", "label": "unknown", "reason": "no local hamBay clone holds both commits"}},
        {"id": "bad", "label": "something else", "repo": "tristanmcmahon/hamBay", "pr": 1},
    ]
    ex["sources"] = {"direct": ["register", "github"]}
    return ex


class FeedCollection(unittest.TestCase):
    def setUp(self):
        self.cat = catalog.catalogue(feed(), 5)
        self.rows = {r["id"]: r for r in self.cat["collection"]}

    def test_non_marker_capability_has_its_merge_recorded(self):
        tk = self.rows[TOOLKIT]
        self.assertIs(tk["merged"], True)                                     # D5: no longer "merge not recorded"
        self.assertEqual(tk["pr_url"], "https://github.com/tristanmcmahon/hamLife/pull/186")
        self.assertEqual(tk["commit"], H)

    def test_in_use_states_come_from_hamlife(self):
        self.assertEqual((self.rows[TOOLKIT]["in_use"]["state"], self.rows[TOOLKIT]["in_use"]["label"], self.rows[TOOLKIT]["installed"]),
                         ("in_use", "In use", True))
        t = self.rows[TUNES]["in_use"]
        self.assertEqual(t["label"], "Merged, not yet in use: update the hamTunes checkout (git -C ~/Projects/hamTunes pull --ff-only)")
        self.assertIs(self.rows[TUNES]["installed"], False)
        c = self.rows[CADE]["in_use"]
        self.assertEqual((c["state"], c["reason"]), ("unknown", "the hamCade checkout has not fetched the merge"))
        self.assertIsNone(self.rows[CADE]["installed"])

    def test_retired_capabilities_are_not_in_the_collection(self):
        self.assertNotIn(DATA, self.rows)

    def test_direct_merges_are_labelled_and_never_acceptances(self):
        d = {r["id"]: r for r in self.cat["direct"]}
        self.assertEqual(set(d), {"register:xe-hambay-pr15", "github:hamBay#13"})
        r = d["register:xe-hambay-pr15"]
        self.assertEqual((r["kind"], r["label"], r["accepted"], r["ham"]), ("direct", "direct (owner-merged)", "direct", "hamBay"))
        self.assertEqual(r["pr_url"], "https://github.com/tristanmcmahon/hamBay/pull/15")
        self.assertEqual((r["title"], r["why"]), ("hamBay pull request #15", "Mast shows ledger faults."))
        self.assertEqual(d["github:hamBay#13"]["title"], "hamBay 0.1")
        self.assertEqual(r["in_use"]["state"], "in_use")
        self.assertNotIn("register:xe-hambay-pr15", self.rows)               # kept apart from signed capabilities (charter X2)
        self.assertEqual(self.cat["skipped"], 1)                              # the malformed row is counted, never shown
        self.assertEqual([x["id"] for x in self.cat["direct"]], ["register:xe-hambay-pr15", "github:hamBay#13"])     # newest first

    def test_unknown_shows_its_reason_and_local_changes_are_labelled(self):
        self.assertEqual(self.rows[CADE]["in_use"]["label"], "In use · unknown: the hamCade checkout has not fetched the merge")
        rec = catalog.in_use({"state": "in_use", "label": "in use, running with local changes", "local_changes": True})
        self.assertEqual((rec["label"], rec["local_changes"]), ("In use · running with local changes", True))
        self.assertEqual(catalog.in_use({"state": "unknown", "local_changes": True})["local_changes"], False)

    def test_malformed_in_use_is_unknown_never_in_use(self):
        ex = feed()
        ex["collection"][0]["in_use"] = {"state": "installed!", "label": "in use"}
        row = next(r for r in catalog.catalogue(ex, 5)["collection"] if r["id"] == TOOLKIT)
        self.assertEqual(row["in_use"]["state"], "unknown")

    def test_legacy_export_still_reads_with_unknown_in_use(self):
        cat = catalog.catalogue(copy.deepcopy(EXPORT), 5)
        self.assertEqual(cat["direct"], [])
        self.assertTrue(all(r["in_use"]["state"] == "unknown" and r["installed"] is None for r in cat["collection"]))


if __name__ == "__main__":
    unittest.main()
