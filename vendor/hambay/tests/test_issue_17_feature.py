import unittest

from hambay.model import advance, next_in_queue, queue


def card(i, lane="owner_decision"):
    return {"id": i, "lane": lane}


CARDS = [card("a"), card("b", "other"), card("c", "ready_for_acceptance"), card("d")]


class Queue(unittest.TestCase):
    def test_queue_shelf_order_owner_lane_only(self):
        self.assertEqual(queue(["d", "c", "b", "zz", 5, None, "d"], CARDS), ["c", "d"])

    def test_queue_bad_inputs(self):
        for t, c in ((None, None), ("abc", CARDS), ([], CARDS), (["a"], "a"), (["a"], [None, 3, {"id": 1}])):
            self.assertEqual(queue(t, c), [])


class Next(unittest.TestCase):
    def test_after_then_before(self):
        self.assertEqual(next_in_queue(["a", "b", "c"], ["b"], "a"), "c")
        self.assertEqual(next_in_queue(["a", "b", "c"], ["b", "c"], "c"), "a")

    def test_none_cases(self):
        self.assertIsNone(next_in_queue([], [], "a"))
        self.assertIsNone(next_in_queue(["a"], ["a"], "a"))
        self.assertIsNone(next_in_queue(None, None, None))

    def test_current_not_in_queue(self):
        self.assertEqual(next_in_queue(["a", "b"], ["a"], "x"), "b")

    def test_duplicates(self):
        self.assertEqual(next_in_queue(["a", "a", "b"], [], "a"), "b")


class Advance(unittest.TestCase):
    def test_recorded_and_deferred(self):
        for o in ("recorded", "deferred"):
            self.assertEqual(advance(["a", "b"], [], "a", o), {"next": "b", "done": ["a"]})
        self.assertEqual(advance(["a"], [], "a", "recorded"), {"next": None, "done": ["a"]})

    def test_failures_retry_current(self):
        for o in ("failed", "cancelled", "record_failed", "weird", None, 3):
            self.assertEqual(advance(["a", "b"], [], "a", o), {"next": "a", "done": []})

    def test_no_raise_and_no_argv(self):
        r = advance(None, "x", 5, [])
        self.assertEqual(set(r), {"next", "done"})
        self.assertNotIn("argv", r)
        self.assertEqual(advance("ab", None, None, "recorded")["next"], None)


if __name__ == "__main__":
    unittest.main()
