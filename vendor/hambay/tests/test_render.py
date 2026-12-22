"""Offscreen render smoke tests and UI flows (skipped where PySide6 is not installed). Nothing signs: the launcher is a fake."""
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
except ImportError:  # CI without Qt still runs every pure test
    QApplication = None

FIX = Path(__file__).with_name("fixtures")
EXPORT = json.loads((FIX / "export-2026-12-20.json").read_text())


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class Render(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from hambay import decide, source
        from hambay.app import decision, window
        cls.source, cls.decide, cls.decision, cls.window = source, decide, decision, window
        cls.app = QApplication.instance() or QApplication([])
        cls.tmp = tempfile.TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def make(self, snap, size=(1600, 900), page="arrivals"):
        prefs = QSettings(str(Path(self.tmp.name) / ("p%d.ini" % id(snap))), QSettings.Format.IniFormat)
        w = self.window.Window(reader=lambda: snap, feed_reader=lambda: self.source.read_feed(str(FIX / "observatory-live-sample.json")),
                               prefs=prefs, clock=lambda: EXPORT["observed_at"] + 60)
        w.timer.stop()
        w.resize(*size)
        w.show()
        w.apply(snap)
        if page:
            w.show_page(page)
        self.app.processEvents()
        return w

    def ok(self):
        return self.source.Snapshot("ok", export=copy.deepcopy(EXPORT), read_at=EXPORT["observed_at"])

    def test_summary_shortlist(self):
        w = self.make(self.ok(), page=None)
        self.assertIs(w.stack.currentWidget(), w.summary)
        s = w.summary
        self.assertFalse(s.review.isEnabled())
        s.all.click()
        self.assertEqual(len(s.checked()), 7)
        s.all.click()
        keys = list(s.rows)
        s.rows[keys[2]][0].click()
        w.apply(self.ok())
        self.assertEqual(s.checked(), [keys[2]])
        s.review.click()
        self.assertEqual(w.page, "detail")
        self.assertEqual(w.selected, keys[2][0])
        w.go_back()
        self.assertEqual(w.page, "summary")
        s.rows[keys[3]][0].click()
        s.review.click()
        self.assertEqual(w.selected, keys[3][0])
        w.go_back()
        s.rows[keys[3]][0].click()
        cards = copy.deepcopy(w.arrivals())
        cards[2]["identity"]["head"] = "a" * 40
        s.populate(cards, w.scale)
        self.assertEqual(s.checked(), [])
        w.close()

    def test_celebrate_only_recorded_adoption(self):
        from hambay.app.adoption import Adoption, intensity
        w = self.make(self.ok())
        card = copy.deepcopy(w.current())
        self.assertEqual(intensity(card), 3)
        card["qualification"]["review"]["findings"] = 1
        self.assertEqual(intensity(card), 2)
        card["qualification"]["review"] = None
        self.assertEqual(intensity(card), 1)
        for choice, outcome, pending, expected in (
                ("accept", "record_failed", None, False), ("return", "done", None, False),
                ("defer", "done", None, False), ("accept", "done", "reject", False),
                ("accept", "done", None, True)):
            d = self.decision.DecisionDialog(w.current(), choice, w, now=EXPORT["observed_at"])
            d.show()
            if pending:
                d.waiting_found = {"data": {"decision": pending}}
            d.result = {"result": outcome, "lane": "done"}
            d.on_done(0)
            self.assertEqual(bool(d.findChildren(Adoption)), expected)
            if expected:
                self.assertFalse(d.grab().isNull())
                d.celebration.duration = 0
                d.celebration.advance()
                self.assertFalse(d.celebration.timer.isActive())
            d.close()
        w.close()

    def test_arrivals_render_at_three_sizes(self):
        for size in ((900, 600), (1920, 1080), (3840, 2160)):
            w = self.make(self.ok(), size)
            self.assertEqual(w.stack.currentIndex(), 0)
            self.assertEqual(len(w.shelf.cards), 7)
            self.assertFalse(w.grab().isNull())
            self.assertIn("Observatory agrees", [t for _, t in w.mast.status])
            w.close()

    def test_resize_after_cards_exist_keeps_them_alive_and_refresh_still_works(self):
        # live defect 2026-12-20: the window maps (a resize) after the first inbox read; rescale handed the shelf its own cards, which
        # set_cards then deleted, so every later refresh raised "Internal C++ object (ArrivalCard) already deleted" and the bay froze.
        from shiboken6 import isValid
        w = self.make(self.ok())
        for size in ((1920, 1080), (900, 600)):
            w.resize(*size)
            self.app.processEvents()
            self.app.processEvents()
            self.assertEqual(len(w.shelf.cards), 7)
            self.assertTrue(all(isValid(c) for c in w.shelf.cards))
        w.apply(self.ok())          # the next inbox refresh rebuilds the shelf from the (live) old cards
        self.app.processEvents()
        self.assertEqual(len(w.shelf.cards), 7)
        self.assertTrue(all(isValid(c) for c in w.shelf.cards))
        self.assertIsNotNone(w.current())
        w.enter()
        self.assertEqual(w.page, "detail")
        w.close()

    def test_refresh_keeps_the_owners_selection_and_focus(self):
        # review of #14: removing the focused card moved focus along the old cards, each re-selecting itself, so a refresh landed on the
        # LAST card and A/D would decide an item the owner was not looking at.
        w = self.make(self.ok())
        w.activateWindow()
        w.move("down")
        w.move("down")
        chosen = w.selected
        ids = [c_.card["id"] for c_ in w.shelf.cards]
        self.assertEqual(ids.index(chosen), 2)
        for _ in range(2):
            w.apply(self.ok())
            self.app.processEvents()
            self.assertEqual(w.selected, chosen)
            self.assertEqual(w.current()["id"], chosen)
            self.assertEqual([c_.card["id"] for c_ in w.shelf.cards if c_.selected], [chosen])
            self.assertIs(self.app.focusWidget(), next(c_ for c_ in w.shelf.cards if c_.card["id"] == chosen))
        w.close()

    def test_detail_page_never_swaps_in_another_item_when_the_one_being_read_leaves(self):
        w = self.make(self.ok())
        w.move("down")
        w.move("down")
        gone = w.selected
        w.enter()
        self.assertEqual(w.page, "detail")
        snap = self.ok()
        inbox = snap.export["inbox"]
        for key in ("items",):
            inbox[key] = [i for i in inbox.get(key, []) if i.get("id") != gone]
        for lane, items in (inbox.get("lanes") or {}).items():
            inbox["lanes"][lane] = [i for i in items if i.get("id") != gone]
        w.apply(snap)
        self.app.processEvents()
        self.assertNotIn(gone, [c_.card["id"] for c_ in w.shelf.cards])
        self.assertEqual(w.page, "arrivals")
        self.assertEqual(w.stack.currentIndex(), 0)
        w.close()

    def test_keyboard_browse_detail_collection(self):
        w = self.make(self.ok())
        first = w.selected
        w.move("down")
        self.assertNotEqual(w.selected, first)
        w.move("home")
        self.assertEqual(w.selected, first)
        w.enter()
        self.assertEqual(w.page, "detail")
        w.toggle_identity()
        self.assertTrue(w.detail.show_identity)
        w.show_page("collection")
        self.assertEqual(w.stack.currentIndex(), 2)
        self.assertFalse(w.grab().isNull())
        w.close()

    def test_unreadable_is_never_empty(self):
        w = self.make(self.source.Snapshot("unreadable", reason="ledger unreadable"))
        self.assertEqual(w.stack.currentIndex(), 3)
        self.assertEqual(w.state_plate.mode, "unreadable")
        self.assertEqual(w.tab_arrivals.text(), "New arrivals  ?")
        w.close()

    def test_failed_refresh_keeps_last_good_and_says_so(self):
        w = self.make(self.ok())
        w.apply(self.source.Snapshot("unreadable", reason="timeout", read_at=EXPORT["observed_at"] + 60))
        self.assertEqual(w.stack.currentIndex(), 0)
        self.assertEqual(w.mast.status[0][0], "warn")
        w.close()

    def test_collection_from_the_hamlife_feed_shows_in_use_and_labelled_direct_merges(self):
        from tests.test_feed_collection import feed
        from hambay.app import views
        doc = feed()
        for size in ((900, 600), (1920, 1080), (3840, 2160)):
            w = self.make(self.source.Snapshot("ok", export=copy.deepcopy(doc), read_at=EXPORT["observed_at"]), size)
            w.show_page("collection")
            self.app.processEvents()
            self.assertFalse(w.collection.grab().isNull())
            rows = views.collection_rows(w.cat)
            self.assertIn("register:xe-hambay-pr15", [r["id"] for r in rows])
            direct = next(r for r in rows if r["id"] == "register:xe-hambay-pr15")
            self.assertEqual(views.ACCEPT_WORD[direct["accepted"]][1], "Direct (owner-merged) · not a signed acceptance")
            self.assertEqual(views.in_use_word(direct), ("good", "In use"))
            tunes = next(r for r in rows if r["id"].endswith("hamtunes-3-248"))
            self.assertEqual(views.in_use_word(tunes)[0], "warn")
            self.assertTrue(any(row["id"] == "register:xe-hambay-pr15" for _, row in w.collection.rows_at))
            self.assertEqual(w.tab_collection.text(), "My collection  %d  +  2 direct" % len(w.cat["collection"]))
            w.close()

    def test_empty_state(self):
        doc = copy.deepcopy(EXPORT)
        doc["inbox"]["lanes"]["ready_for_acceptance"] = []
        w = self.make(self.source.Snapshot("ok", export=doc, read_at=EXPORT["observed_at"]))
        self.assertEqual(w.state_plate.mode, "empty")
        w.show_page("collection")
        self.assertEqual(w.stack.currentIndex(), 2)
        w.close()

    def test_decision_dialog_hands_off_exact_argv_once(self):
        launched = []

        class Fake:
            def __init__(self, on_line, on_done):
                self.on_line, self.on_done = on_line, on_done

            def start(self, argv):
                launched.append(argv)

            def cancel(self):
                launched.append("cancel")

        w = self.make(self.ok())
        card = w.current()
        waiting = {"payload": "/p", "sig": "/p.sig", "meta": "/m",
                   "data": {"item": card["id"], "decision": "reject", "digest": card["identity"]["digest"], "feedback": "Keep the flag please",
                            "until": "", "sha256": "a" * 64, "signed_at": EXPORT["observed_at"]}}
        d = self.decision.DecisionDialog(card, "return", w, launcher=Fake, now=EXPORT["observed_at"], pending_reader=lambda cid: waiting)
        self.assertFalse(d.confirm.isEnabled())   # no feedback yet
        d.feedback.setPlainText("Keep the flag\nplease")
        self.assertTrue(d.confirm.isEnabled())
        d.start()
        d.start()                                  # duplicate click
        self.assertEqual(len(launched), 1)
        self.assertEqual(launched[0][6:], ["--item=" + card["id"], "--decision=reject", "--digest=" + card["identity"]["digest"],
                                           "--feedback=Keep the flag please"])
        d.on_line(json.dumps({"step": "prepare", "text": "x"}))
        d.cancel()
        self.assertEqual(launched[-1], "cancel")
        d.on_line(json.dumps({"result": "record_failed", "message": "m", "retry": ["python3", "-m", "hamlife", "decide-record"], "retry_cwd": "/p"}))
        d.on_done(9)
        self.assertEqual(d.pages.currentIndex(), 2)
        self.assertEqual(d.out_head.text(), "Signed but not recorded")
        self.assertIn("decide-record", d.out_detail.text())
        self.assertFalse(d.record_button.isHidden())
        self.assertFalse(d.copy_retry.isHidden())
        n = len(launched)
        d.record_now()                              # SHOWS the waiting decision; launches nothing yet
        self.assertEqual(len(launched), n)
        self.assertEqual(d.pages.currentIndex(), 3)
        self.assertIn("Return for work", d.wait_head.text())
        self.assertIn("Keep the flag please", d.wait_fields.text())
        self.assertIn("Return for work", d.windowTitle())
        d.confirm_record()                          # explicit click: the record-only command, never a re-sign
        self.assertEqual(launched[-1][-1], "--record-pending")
        self.assertEqual(launched[-1][6:8], ["--item=" + card["id"], "--digest=" + card["identity"]["digest"]])
        d.confirm_record()                          # duplicate click while running
        self.assertEqual(launched[-1][-1], "--record-pending")
        self.assertEqual(len(launched), n + 1)
        d.close()
        w.close()

    def test_enter_never_confirms_or_dismisses(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        launched = []

        class Fake:
            def __init__(self, a, b):
                pass

            def start(self, argv):
                launched.append(argv)

            def cancel(self):
                pass
        w = self.make(self.ok())
        for choice in ("accept", "defer", "return"):
            d = self.decision.DecisionDialog(w.current(), choice, w, launcher=Fake, now=EXPORT["observed_at"])
            d.show()
            if d.feedback is not None:
                d.feedback.setPlainText("fine")
            for target in (d, d.confirm):
                QTest.keyClick(target, Qt.Key.Key_Return)
            self.app.processEvents()
            self.assertEqual(launched, [], choice)
            self.assertTrue(d.isVisible(), choice)
            self.assertFalse(d.confirm.autoDefault())
            d.close()
        w.close()

    def test_defer_presets_toggle_and_picker_minimum(self):
        w = self.make(self.ok())
        d = self.decision.DecisionDialog(w.current(), "defer", w, launcher=None, now=EXPORT["observed_at"])
        checked = [b for b in d.presets.buttons() if b.isChecked()]
        self.assertEqual([d.presets.id(b) for b in checked], [30])
        d.presets.button(7).click()
        self.assertEqual([d.presets.id(b) for b in d.presets.buttons() if b.isChecked()], [7])
        d.until.setDateTime(d.until.dateTime().addDays(2))
        self.assertEqual([b for b in d.presets.buttons() if b.isChecked()], [])
        self.assertGreater(d.until.minimumDateTime().toSecsSinceEpoch(), EXPORT["observed_at"])
        d.close()
        w.close()

    def test_record_only_with_nothing_waiting_launches_nothing(self):
        launched = []

        class Fake:
            def __init__(self, a, b):
                pass

            def start(self, argv):
                launched.append(argv)

            def cancel(self):
                pass
        w = self.make(self.ok())
        d = self.decision.DecisionDialog(w.current(), "accept", w, launcher=Fake, record_only=True, pending_reader=lambda cid: None)
        self.assertEqual(d.pages.currentIndex(), 3)
        self.assertFalse(d.wait_record.isEnabled())
        d.confirm_record()
        d.discard_waiting()
        self.assertEqual(launched, [])
        d.close()
        w.close()

    def test_outcome_detail_is_plain_language(self):
        tone, head, text, detail = self.decide.outcome({"result": "done", "lane": "done",
                                                        "reason": "accepted by owner (signed; checked against the local allow-list, display only)"})
        self.assertNotIn("allow-list", detail)
        self.assertIn("decided by you", detail)
        self.assertIn("could not be confirmed", self.decide.outcome({"result": "done", "lane": None})[3])

    def test_defer_dialog_produces_a_valid_future_until(self):
        w = self.make(self.ok())
        d = self.decision.DecisionDialog(w.current(), "defer", w, launcher=None, now=EXPORT["observed_at"])
        self.assertTrue(d.req["ok"], d.req)
        self.assertGreater(self.decide.request(w.current(), "defer", until=d.req["until"], now=EXPORT["observed_at"])["ok"], 0)
        d.close()
        w.close()


if __name__ == "__main__":
    unittest.main()
