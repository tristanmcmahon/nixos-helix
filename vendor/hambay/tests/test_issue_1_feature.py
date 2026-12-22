"""CONTRACT ACCOUNTING
R1: MET | hambay/model.py:queue | tests/test_issue_17_feature.py:Queue.test_queue_shelf_order_owner_lane_only
R2: MET | hambay/model.py:next_in_queue | tests/test_issue_17_feature.py:Next.test_after_then_before
R3: MET | hambay/model.py:advance | tests/test_issue_17_feature.py:Advance.test_recorded_and_deferred
R4: MET | hambay/model.py:advance | tests/test_issue_17_feature.py:Advance.test_failures_retry_current
R5: MET | hambay/model.py:queue, next_in_queue, advance | tests/test_issue_17_feature.py:Advance.test_no_raise_and_no_argv
"""
import unittest

from hambay.model import MAX_TEXT, STALE_AFTER_SECONDS, cards, summary

GOOD = {"id": "b", "title": "Thing", "repo": "owner/hamFoo.git",
        "head_sha": "0123456789abcdef0123", "evidence": ["e1", "e2"]}


class Cards(unittest.TestCase):
    def test_fields(self):
        (c,) = cards([GOOD])
        self.assertEqual(c, {"id": "b", "title": "Thing", "ham": "hamFoo",
                             "head": "0123456789ab", "evidence": 2, "limitations": []})

    def test_missing_fields_become_limitations(self):
        (c,) = cards([{"id": "x", "why": "because"}])
        self.assertEqual(c["title"], "because")
        self.assertEqual(c["evidence"], 0)
        self.assertIn("no pinned head", c["limitations"])
        self.assertIn("no evidence", c["limitations"])
        self.assertIn("no repo", c["limitations"])

    def test_malformed_skipped_and_counted(self):
        items = [GOOD, None, "s", 5, {}, {"id": ""}, {"id": ["x"]}, {"id": "ok", "evidence": 7}]
        s = summary(items, 1)
        self.assertEqual(s["skipped"], 5 + 1)
        self.assertEqual([c["id"] for c in s["cards"]], ["b", "ok"])
        self.assertEqual(cards(5), [])

    def test_control_chars_and_length(self):
        item = dict(GOOD, title="a\x00b\x1b[31m c‮\n" + "z" * 1000)
        (c,) = cards([item])
        self.assertNotIn("\x00", c["title"])
        self.assertNotIn("\x1b", c["title"])
        self.assertNotIn(" ", c["title"])
        self.assertNotIn("‮", c["title"])
        self.assertNotIn("\n", c["title"])
        self.assertLessEqual(len(c["title"]), MAX_TEXT)
        long_id = cards([dict(GOOD, id="i" * 1000)])[0]["id"]
        self.assertLessEqual(len(long_id), 100)

    def test_ordering_deterministic(self):
        a = [dict(GOOD, id="c"), dict(GOOD, id="a"), dict(GOOD, id="b")]
        self.assertEqual([c["id"] for c in cards(a)], ["a", "b", "c"])
        self.assertEqual(cards(a), cards(list(reversed(a))))


class Summary(unittest.TestCase):
    def test_states(self):
        self.assertEqual(summary(None, None), {"state": "unavailable", "cards": [], "skipped": 0})
        self.assertEqual(summary([GOOD], STALE_AFTER_SECONDS + 1)["cards"], [])
        self.assertEqual(summary([GOOD], STALE_AFTER_SECONDS + 1)["state"], "stale")
        self.assertEqual(summary([], 5), {"state": "empty", "cards": [], "skipped": 0})
        r = summary([GOOD], 5)
        self.assertEqual((r["state"], len(r["cards"]), r["skipped"]), ("ready", 1, 0))


if __name__ == "__main__":
    unittest.main()
