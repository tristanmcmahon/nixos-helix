import unittest

from hambay.model import decision_request


class DecisionRequestIssue6(unittest.TestCase):
    CARD = {"id": "item-1", "lane": "ready_for_acceptance"}

    def test_accept_argv(self):
        r = decision_request(self.CARD, "accept")
        self.assertTrue(r["ok"])
        self.assertEqual(r["argv"], ["hamlife", "decide-prepare", "item-1", "--decision", "accept"])

    def test_return_needs_feedback(self):
        self.assertFalse(decision_request(self.CARD, "return")["ok"])
        r = decision_request(self.CARD, "return", feedback="a\x07b")
        self.assertEqual(r["argv"][-3:], ["reject", "--feedback", "ab"])

    def test_defer_without_now_refused(self):
        self.assertFalse(decision_request(self.CARD, "defer", until="2030-01-01T00:00:00Z")["ok"])

    def test_refusals_do_not_raise(self):
        self.assertFalse(decision_request({"id": "x", "lane": "deferred"}, "accept")["ok"])
        self.assertFalse(decision_request(None, "accept")["ok"])
        self.assertFalse(decision_request(self.CARD, "nope")["ok"])


if __name__ == "__main__":
    unittest.main()
