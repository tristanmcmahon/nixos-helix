"""CONTRACT ACCOUNTING
R1: MET | hambay/model.py:_shelf_card | Issue18Merge.test_merged_and_at_carried
R2: MET | hambay/model.py:_shelf_card | Issue18Merge.test_unknown_merged_and_at
R3: MET | hambay/model.py:group_collection | Issue18Merge.test_group_order
R4: MET | hambay/model.py:group_collection | Issue18Merge.test_empty_ham_unknown
R5: MET | hambay/model.py:_shelf_card, group_collection | Issue18Merge.test_other_lanes_and_bad_input
"""
import unittest

from hambay.model import STALE_AFTER_SECONDS, group_collection, shelves


def _item(iid, **kw):
    item = {"id": iid, "repo": "owner/hamFoo", "kind": "capability",
            "reason": "r", "digest": "ab" * 32,
            "brief": {"why": "because", "recommendation": "accept"},
            "qualification": [{"type": "t", "ref": "r"}], "members": ["m"]}
    item.update(kw)
    return item


class Issue5Shelves(unittest.TestCase):
    def test_one_card_per_shelf(self):
        model = {"state": "ok", "lanes": {
            "ready_for_acceptance": [_item("a")],
            "deferred": [_item("b", until="2027-01-01", signed=True)],
            "done": [_item("c", verified=True)]}}
        out = shelves(model, 0)
        self.assertEqual(out["state"], "ready")
        self.assertEqual(len(out["arrivals"]), 1)
        self.assertEqual(len(out["deferred"]), 1)
        self.assertEqual(len(out["collection"]), 1)

    def test_unreadable_and_stale(self):
        lanes = {"ready_for_acceptance": [_item("a")]}
        out = shelves({"state": "unreadable", "lanes": lanes}, 0)
        self.assertEqual(out["state"], "unavailable")
        self.assertEqual(out["arrivals"], [])
        out = shelves({"state": "ok", "lanes": lanes}, STALE_AFTER_SECONDS + 1)
        self.assertEqual(out["state"], "stale")

    def test_missing_digest_and_non_dict_item(self):
        model = {"state": "ok", "lanes": {
            "ready_for_acceptance": [_item("a", digest=""), 5]}}
        out = shelves(model, 0)
        self.assertEqual(out["skipped"], 1)
        self.assertIn("no artifact digest", out["arrivals"][0]["limitations"])


def _coll(*items):
    model = {"state": "ok", "lanes": {
        "ready_for_acceptance": [_item("arr", merged=True, at=5)],
        "deferred": [_item("def", merged=True, at=5)],
        "done": [_item(i, verified=True, **kw) for i, kw in items]}}
    return shelves(model, 0)


class Issue18Merge(unittest.TestCase):
    def test_merged_and_at_carried(self):
        card = _coll(("c", {"merged": True, "at": 100}))["collection"][0]
        self.assertIs(card["merged"], True)
        self.assertEqual(card["at"], 100)
        card = _coll(("c", {"merged": False, "decided_at": 7.5}))["collection"][0]
        self.assertIs(card["merged"], False)
        self.assertEqual(card["at"], 7.5)
        self.assertNotIn("installed", card)

    def test_unknown_merged_and_at(self):
        for kw in ({}, {"merged": "true"}, {"merged": 1}):
            self.assertIsNone(_coll(("c", kw))["collection"][0]["merged"])
        for bad in (True, "100", None):
            self.assertIsNone(_coll(("c", {"at": bad}))["collection"][0]["at"])

    def test_group_order(self):
        out = _coll(("a", {"repo": "o/hamB", "at": 10}),
                    ("b", {"repo": "o/hamB", "at": 50}),
                    ("c", {"repo": "o/hamB"}),
                    ("d", {"repo": "o/hamA", "at": 50}),
                    ("e", {"repo": "o/hamC", "at": 90}))
        groups = group_collection(out["collection"])
        self.assertEqual([g["ham"] for g in groups], ["hamC", "hamA", "hamB"])
        self.assertEqual([c["id"] for c in groups[2]["cards"]], ["b", "a", "c"])

    def test_empty_ham_unknown(self):
        out = _coll(("a", {"repo": ""}), ("b", {"repo": "o/hamX", "at": 1}))
        groups = group_collection(out["collection"])
        self.assertEqual([g["ham"] for g in groups], ["hamX", "Unknown"])
        self.assertEqual(group_collection([{"id": "z", "ham": ""}])[0]["ham"], "Unknown")

    def test_other_lanes_and_bad_input(self):
        out = _coll(("c", {"merged": True, "at": 1}))
        for card in out["arrivals"] + out["deferred"]:
            self.assertNotIn("merged", card)
            self.assertNotIn("at", card)
        self.assertEqual(group_collection(None), [])
        self.assertEqual(group_collection("x"), [])
        self.assertEqual(len(group_collection([5, None, {"id": "a", "ham": "h"}])), 1)


if __name__ == "__main__":
    unittest.main()
