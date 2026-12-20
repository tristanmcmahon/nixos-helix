"""The programme-ledger factory fault and capacity warnings reach the mast (hamLife 2026-12-21: a full ledger stalled the factory silently)."""
import copy
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

from hambay import catalog, export_probe

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None

FIX = Path(__file__).with_name("fixtures")
EXPORT = json.loads((FIX / "export-2026-12-20.json").read_text())


def led(level, used=0.5, fault=None, days=40.0):
    return {"ledger": {"level": level, "used": used, "bytes": 1, "limit": 2, "remaining": 1, "growth_bytes_per_day": 10, "days_to_full": days,
                       "fault": fault}}


class Alert(unittest.TestCase):
    def test_levels(self):
        self.assertIsNone(catalog.ledger_alert(led("ok", 0.06)))
        self.assertEqual(catalog.ledger_alert(led("warn", 0.81)), ("warn", "Programme ledger 81% full, about 40 days to full"))
        self.assertEqual(catalog.ledger_alert(led("critical", 0.96, days=1.5)), ("bad", "Programme ledger 96% full, under two days to full"))
        self.assertEqual(catalog.ledger_alert(led("critical", 0.96, days=None)), ("bad", "Programme ledger 96% full"))
        self.assertEqual(catalog.ledger_alert(led("full", 1.0, fault={"kind": "capacity"})),
                         ("bad", "Factory fault: programme ledger full; nothing can advance"))
        self.assertEqual(catalog.ledger_alert(led("ok", 0.1, fault={"kind": "write"})),
                         ("bad", "Factory fault: programme ledger write refused; nothing can advance"))
        self.assertEqual(catalog.ledger_alert(led("ok", 0.1, fault={"kind": "transient"})),
                         ("bad", "Factory fault: programme ledger writes keep being refused; nothing can advance"))
        real_unreadable = led("unknown", None, fault={"kind": "unreadable", "reason": "ledger unreadable"})   # what programme.capacity returns
        self.assertEqual(catalog.ledger_alert(real_unreadable), ("bad", "Factory fault: programme ledger unreadable"))
        self.assertEqual(catalog.ledger_alert(led("unknown", None)), ("bad", "Factory fault: programme ledger unreadable"))

    def test_absent_or_hostile_input_is_silent(self):
        for bad in (None, {}, {"ledger": None}, {"ledger": []}, {"ledger": {"level": "warn", "used": "x"}}, {"ledger": {"level": "warn", "used": True}},
                    {"ledger": {"level": "warn", "used": float("nan")}}, "x", 5):
            with self.subTest(bad=repr(bad)[:40]):
                self.assertIsNone(catalog.ledger_alert(bad))


class Probe(unittest.TestCase):
    def test_older_pilot_without_capacity_exports_none(self):
        self.assertIsNone(export_probe._ledger(types.SimpleNamespace(), Path("/")))

    def test_capacity_is_copied_with_only_known_keys(self):
        cap = {"level": "full", "used": 1.0, "bytes": 9, "limit": 9, "remaining": 0, "growth_bytes_per_day": 1, "days_to_full": 0.0,
               "entries": 3, "secret": "x", "fault": {"at": 1, "kind": "capacity", "reason": "r", "count": 1, "entry_id": "hamLife#1", "extra": 1}}
        out = export_probe._ledger(types.SimpleNamespace(capacity=lambda root: cap), Path("/"))
        self.assertNotIn("secret", out)
        self.assertEqual(set(out["fault"]), {"at", "kind", "reason", "count"})
        self.assertEqual(out["level"], "full")

    def test_a_failing_capacity_never_fails_the_export(self):
        def boom(root):
            raise RuntimeError("x")
        self.assertIsNone(export_probe._ledger(types.SimpleNamespace(capacity=boom), Path("/")))


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class Mast(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from hambay import source
        from hambay.app import window
        cls.source, cls.window = source, window
        cls.app = QApplication.instance() or QApplication([])
        cls.tmp = tempfile.TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def make(self, snap):
        prefs = QSettings(str(Path(self.tmp.name) / ("p%d.ini" % id(snap))), QSettings.Format.IniFormat)
        w = self.window.Window(reader=lambda: snap, feed_reader=lambda: None, prefs=prefs, clock=lambda: EXPORT["observed_at"] + 60)
        w.timer.stop()
        w.apply(snap)
        return w

    def test_fault_leads_the_mast(self):
        doc = copy.deepcopy(EXPORT)
        doc.update(led("full", 1.0, fault={"kind": "capacity"}))
        w = self.make(self.source.Snapshot("ok", export=doc, read_at=EXPORT["observed_at"]))
        self.assertEqual(w.mast.status[0], ("bad", "Factory fault: programme ledger full; nothing can advance"))
        w.close()

    def test_fault_shows_even_when_the_inbox_is_unreadable(self):
        good = self.source.Snapshot("ok", export=copy.deepcopy(EXPORT), read_at=EXPORT["observed_at"])
        w = self.make(good)
        self.assertNotIn("bad", [s for s, _ in w.mast.status])
        doc = {"schema": "hambay-export/1", "inbox": {"state": "unreadable"}}
        doc.update(led("unknown", None, fault={"kind": "unreadable", "reason": "ledger unreadable"}))
        w.apply(self.source.Snapshot("unreadable", export=doc, reason="x", read_at=EXPORT["observed_at"] + 30))
        self.assertEqual(w.mast.status[0], ("bad", "Factory fault: programme ledger unreadable"))
        w.close()

    def test_a_failed_read_never_replays_an_older_reads_fault(self):
        doc = copy.deepcopy(EXPORT)
        doc.update(led("full", 1.0, fault={"kind": "capacity"}))
        w = self.make(self.source.Snapshot("ok", export=doc, read_at=EXPORT["observed_at"]))
        self.assertEqual(w.mast.status[0][0], "bad")
        w.apply(self.source.Snapshot("unreadable", reason="timeout", read_at=EXPORT["observed_at"] + 30))   # no export at all
        self.assertNotIn("Factory fault: programme ledger full; nothing can advance", [t for _, t in w.mast.status])
        w.close()

    def test_healthy_ledger_adds_nothing(self):
        doc = copy.deepcopy(EXPORT)
        doc.update(led("ok", 0.06))
        w = self.make(self.source.Snapshot("ok", export=doc, read_at=EXPORT["observed_at"]))
        self.assertEqual(w.mast.status[0][0], "good")
        w.close()


if __name__ == "__main__":
    unittest.main()
