import unittest

from hambay.model import reselect, select

IDS = list("abcdefghij")


class Select(unittest.TestCase):
    def test_movement_and_clamp(self):
        self.assertEqual(select(IDS, "c", "down"), "d")
        self.assertEqual(select(IDS, "c", "j"), "d")
        self.assertEqual(select(IDS, "c", "up"), "b")
        self.assertEqual(select(IDS, "c", "k"), "b")
        self.assertEqual(select(IDS, "c", "home"), "a")
        self.assertEqual(select(IDS, "c", "g"), "a")
        self.assertEqual(select(IDS, "c", "end"), "j")
        self.assertEqual(select(IDS, "c", "G"), "j")
        self.assertEqual(select(IDS, "a", "up"), "a")
        self.assertEqual(select(IDS, "j", "down"), "j")

    def test_paging(self):
        self.assertEqual(select(IDS, "a", "pagedown"), "f")
        self.assertEqual(select(IDS, "f", "pagedown"), "j")
        self.assertEqual(select(IDS, "f", "pageup"), "a")
        self.assertEqual(select(IDS, "c", "pageup"), "a")
        self.assertEqual(select(IDS, "a", "pagedown", page=2), "c")

    def test_empty_missing_unknown(self):
        self.assertIsNone(select([], "a", "down"))
        self.assertIsNone(select([], None, "down"))
        self.assertEqual(select(IDS, None, "down"), "a")
        self.assertEqual(select(IDS, "zz", "end"), "a")
        self.assertEqual(select(IDS, "zz", "bogus"), "a")
        self.assertEqual(select(IDS, "c", "bogus"), "c")

    def test_bad_inputs_do_not_raise(self):
        self.assertEqual(select(["a", "a", 3, None, "b"], "a", "down"), "b")
        self.assertEqual(select(["a", "a", "b"], "b", "down"), "b")
        self.assertIsNone(select(None, "a", "down"))
        self.assertIsNone(select([1, 2], None, "down"))
        self.assertEqual(select(IDS, ["x"], "down"), "a")
        self.assertEqual(select(IDS, "a", None), "a")


class Reselect(unittest.TestCase):
    def test_keeps_survivor(self):
        self.assertEqual(reselect(["a", "b", "c"], ["c", "b", "x"], "b"), "b")

    def test_next_survivor(self):
        self.assertEqual(reselect(["a", "b", "c", "d"], ["a", "d"], "b"), "d")

    def test_previous_survivor_at_end(self):
        self.assertEqual(reselect(["a", "b", "c"], ["a", "b"], "c"), "b")
        self.assertEqual(reselect(["a", "b", "c", "d"], ["a"], "d"), "a")

    def test_fallbacks(self):
        self.assertIsNone(reselect(["a"], [], "a"))
        self.assertEqual(reselect(["a", "b"], ["x", "y"], "a"), "x")
        self.assertEqual(reselect(["a"], ["x"], None), "x")
        self.assertEqual(reselect([], ["x"], "q"), "x")

    def test_bad_inputs_do_not_raise(self):
        self.assertEqual(reselect(["a", "a", 1, "b"], ["b", "b", None], "a"), "b")
        self.assertIsNone(reselect(None, None, "a"))
        self.assertEqual(reselect(["a"], ["x"], 5), "x")


if __name__ == "__main__":
    unittest.main()
