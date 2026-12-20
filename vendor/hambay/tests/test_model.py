import unittest

from hambay.model import STALE_AFTER_SECONDS, decision_request, showroom_state, shelves


def _item(iid, **kw):
    item = {"id": iid, "repo": "owner/hamFoo", "kind": "capability",
            "reason": "r", "digest": "ab" * 32,
            "brief": {"receives": "x", "why": "because", "changed": "c",
                      "inspect": "i", "ask": "a", "recommendation": "accept",
                      "limitations": ["slow"]},
            "qualification": [{"type": "t", "ref": "r"}], "members": ["m1", "m2"]}
    item.update(kw)
    return item


def _model(**lanes):
    return {"state": "ok", "lanes": lanes}


class Shelves(unittest.TestCase):
    def test_one_card_per_shelf(self):
        m = _model(ready_for_acceptance=[_item("a")],
                   deferred=[_item("b", until="2027-01-01", signed=True)],
                   done=[_item("c", verified=True)])
        s = shelves(m, 5)
        self.assertEqual(s["state"], "ready")
        self.assertEqual(s["skipped"], 0)
        card = s["arrivals"][0]
        self.assertEqual(card["id"], "a")
        self.assertEqual(card["ham"], "hamFoo")
        self.assertEqual(card["identity"], "ab" * 6)
        self.assertEqual(card["headline"], "because")
        self.assertEqual(card["recommendation"], "accept")
        self.assertEqual(card["qualification"], 1)
        self.assertEqual(card["members"], 2)
        self.assertEqual(card["limitations"], ["slow"])
        self.assertNotIn("until", card)
        self.assertEqual(s["deferred"][0]["until"], "2027-01-01")
        self.assertEqual([c["id"] for c in s["collection"]], ["c"])

    def test_unavailable_and_stale(self):
        m = _model(ready_for_acceptance=[_item("a")])
        for bad in ({"state": "unreadable", "lanes": m["lanes"]}, None, []):
            s = shelves(bad, 5)
            self.assertEqual(s["state"], "unavailable")
            self.assertEqual(s["arrivals"], [])
        self.assertEqual(shelves(m, None)["state"], "unavailable")
        s = shelves(m, STALE_AFTER_SECONDS + 1)
        self.assertEqual(s["state"], "stale")
        self.assertEqual(s["arrivals"], [])

    def test_empty_still_shows_collection(self):
        s = shelves(_model(done=[_item("c", verified=True)]), 5)
        self.assertEqual(s["state"], "empty")
        self.assertEqual(len(s["collection"]), 1)

    def test_collection_excludes_unverified_and_non_capability(self):
        s = shelves(_model(done=[
            _item("u", verified=False),
            _item("n", kind="fix", verified=True),
            _item("v", verified=True)]), 5)
        self.assertEqual([c["id"] for c in s["collection"]], ["v"])
        self.assertEqual(s["skipped"], 0)

    def test_cleaning_bounds_and_skips(self):
        item = _item("a", brief={"why": "bad\x00\x1b text" + "x" * 500})
        s = shelves(_model(ready_for_acceptance=[item, "junk", _item("")]), 5)
        self.assertEqual(s["skipped"], 2)
        why = s["arrivals"][0]["headline"]
        self.assertNotIn("\x00", why)
        self.assertNotIn("\x1b", why)
        self.assertLessEqual(len(why), 200)

    def test_missing_digest_and_qualification(self):
        s = shelves(_model(ready_for_acceptance=[
            _item("a", digest=None, qualification=[])]), 5)
        card = s["arrivals"][0]
        self.assertEqual(card["identity"], "")
        self.assertIn("no artifact digest", card["limitations"])
        self.assertIn("no qualification evidence", card["limitations"])

    def test_ordering_and_bad_lanes(self):
        s = shelves(_model(ready_for_acceptance=[_item("b"), _item("a")],
                           deferred="oops"), 5)
        self.assertEqual([c["id"] for c in s["arrivals"]], ["a", "b"])
        self.assertEqual(s["deferred"], [])
        self.assertEqual(shelves({"state": "ok"}, 5)["state"], "empty")


class ShowroomState(unittest.TestCase):
    def test_states_are_truthful(self):
        self.assertEqual(showroom_state(None, None), "unavailable")
        self.assertEqual(showroom_state([], STALE_AFTER_SECONDS + 1), "stale")
        self.assertEqual(showroom_state([], 5), "empty")
        self.assertEqual(showroom_state([{"id": "x"}], 5), "ready")


class DecisionRequest(unittest.TestCase):
    NOW = 1798000000  # 2026-12-23T04:26:40Z
    CARD = {"id": "item-1", "lane": "ready_for_acceptance"}

    def test_accept(self):
        r = decision_request(self.CARD, "accept")
        self.assertTrue(r["ok"])
        self.assertEqual(r["argv"], ["hamlife", "decide-prepare", "item-1", "--decision", "accept"])
        self.assertEqual(r["identity"], "item-1")
        self.assertIsInstance(r["summary"], str)

    def test_return_needs_feedback_and_strips_controls(self):
        for bad in ("", "  ", "\x00\n", None, 5, "x" * 401):
            self.assertFalse(decision_request(self.CARD, "return", feedback=bad)["ok"])
        r = decision_request(self.CARD, "return", feedback="fix\nthis\x07 now")
        self.assertTrue(r["ok"])
        self.assertEqual(r["argv"][3:], ["--decision", "reject", "--feedback", "fix this now"])
        self.assertTrue(decision_request(self.CARD, "return", feedback="x" * 400)["ok"])

    def test_defer(self):
        good = "2026-12-24T00:00:00Z"
        r = decision_request(self.CARD, "defer", until=good, now=self.NOW)
        self.assertEqual(r["argv"][3:], ["--decision", "defer", "--until", good])
        for bad in ("2026-12-01T00:00:00Z", "2028-01-01T00:00:00Z", "2026-12-24", "2026-13-40T00:00:00Z",
                    "2026-12-24T00:00:00+00:00", "2026-12-24T00:00:00Z\n", "", None):
            self.assertFalse(decision_request(self.CARD, "defer", until=bad, now=self.NOW)["ok"], bad)
        self.assertFalse(decision_request(self.CARD, "defer", until=good)["ok"])
        self.assertFalse(decision_request(self.CARD, "defer", until=good, now="x")["ok"])
        edge = "2027-12-24T04:26:40Z"  # exactly 366 days after NOW
        self.assertTrue(decision_request(self.CARD, "defer", until=edge, now=self.NOW)["ok"])
        self.assertFalse(decision_request(self.CARD, "defer", until="2027-12-24T04:26:41Z", now=self.NOW)["ok"])

    def test_refusals_never_raise(self):
        self.assertFalse(decision_request(self.CARD, "approve")["ok"])
        self.assertFalse(decision_request({"id": "x", "lane": "deferred"}, "accept")["ok"])
        self.assertTrue(decision_request({"id": "x", "lane": "owner_decision"}, "accept")["ok"])
        self.assertEqual(decision_request(self.CARD, "return", feedback="two\n\nlines  here")["argv"][-1], "two lines here")
        self.assertFalse(decision_request({"id": "x", "lane": "collection"}, "defer", until="2026-12-24T00:00:00Z", now=self.NOW)["ok"])
        self.assertFalse(decision_request({"lane": "ready_for_acceptance"}, "accept")["ok"])
        for junk in (None, 5, "x", [], {}, object()):
            self.assertFalse(decision_request(junk, "accept")["ok"])
            self.assertFalse(decision_request(self.CARD, junk)["ok"])


if __name__ == "__main__":
    unittest.main()
