"""Issue 18: collection cards carry true merge and time facts, grouped by Ham."""
import unittest

from hambay.model import group_collection, shelves


def _item(iid, **kw):
    item = {"id": iid, "repo": "owner/hamFoo", "kind": "capability",
            "reason": "r", "digest": "ab" * 32,
            "brief": {"why": "because"},
            "qualification": [{"type": "t", "ref": "r"}], "members": ["m"]}
    item.update(kw)
    return item


def _done(*items):
    model = {"state": "ok", "lanes": {
        "ready_for_acceptance": [_item("arr", merged=True, at=5)],
        "deferred": [_item("def", merged=True, at=5)],
        "done": list(items)}}
    return shelves(model, 0)


class Issue18Feature(unittest.TestCase):
    def test_merged_true_at_100(self):
        card = _done(_item("c", verified=True, merged=True, at=100))["collection"][0]
        self.assertIs(card["merged"], True)
        self.assertEqual(card["at"], 100)
        self.assertNotIn("installed", card)

    def test_unknown_values_are_none(self):
        for kw in ({}, {"merged": "true"}, {"merged": 1}):
            card = _done(_item("c", verified=True, **kw))["collection"][0]
            self.assertIsNone(card["merged"])
        for bad in (True, "100"):
            card = _done(_item("c", verified=True, at=bad))["collection"][0]
            self.assertIsNone(card["at"])

    def test_grouping_order(self):
        out = _done(_item("a", verified=True, repo="o/hamB", at=10),
                    _item("b", verified=True, repo="o/hamB", at=50),
                    _item("c", verified=True, repo="o/hamB"),
                    _item("d", verified=True, repo="o/hamA", at=50),
                    _item("e", verified=True, repo="o/hamC", at=90))
        groups = group_collection(out["collection"])
        self.assertEqual([g["ham"] for g in groups], ["hamC", "hamA", "hamB"])
        self.assertEqual([c["id"] for c in groups[2]["cards"]], ["b", "a", "c"])

    def test_unknown_group(self):
        groups = group_collection([{"id": "z", "ham": ""}])
        self.assertEqual(groups[0]["ham"], "Unknown")

    def test_other_lanes_and_bad_input(self):
        out = _done(_item("c", verified=True))
        for card in out["arrivals"] + out["deferred"]:
            self.assertNotIn("merged", card)
            self.assertNotIn("at", card)
        self.assertEqual(group_collection(None), [])
        self.assertEqual(len(group_collection([5, {"id": "a", "ham": "h"}])), 1)


if __name__ == "__main__":
    unittest.main()
