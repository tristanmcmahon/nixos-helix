import unittest

from hambay.model import STALE_AFTER_SECONDS, shelves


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


if __name__ == "__main__":
    unittest.main()
