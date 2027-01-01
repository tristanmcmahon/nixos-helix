"""hamBay's main window: New Arrivals, product detail and My Collection over hamLife's real inbox."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QObject, QRunnable, QSettings, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QMainWindow, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from .. import catalog, model, session, source
from . import theme, views
from .. import ceremony, decide
from .batch import BatchDialog
from .decision import DecisionDialog, has_pending
from .detail import DetailCanvas
from .summary import Summary

REFRESH_MS = 60_000
SAFE_URL = "https://github.com/tristanmcmahon/"
PAGES = ("arrivals", "detail", "collection", "state", "summary")


class _Signals(QObject):
    done = Signal(object)


class _Read(QRunnable):
    def __init__(self, reader):
        super().__init__()
        self.reader, self.signals = reader, _Signals()

    def run(self):
        try:
            snap = self.reader()
        except Exception as exc:  # the adapter never raises, but a reader bug must still not look like an empty bay
            snap = source.Snapshot("unreadable", reason="reader failed: %s" % type(exc).__name__)
        self.signals.done.emit(snap)


def settings():
    return QSettings("hamLife", "hamBay")


class Window(QMainWindow):
    def __init__(self, reader=None, feed_reader=None, clock=time.time, prefs=None, dialog=DecisionDialog, batch_dialog=BatchDialog):
        super().__init__()
        self.reader = reader or source.Reader(clock=clock)
        self.feed_reader = feed_reader or (lambda: source.read_feed(self.prefs.value("observatory/feed") or os.environ.get("HAMBAY_LIVE_FEED")))
        self.clock, self.dialog_cls, self.batch_dialog_cls = clock, dialog, batch_dialog
        self.prefs = prefs if prefs is not None else settings()
        self.snapshot, self.good, self.cat = None, None, None
        self.selected, self.page, self.busy, self.reading = None, "summary", False, False
        self.origin = "arrivals"
        self.queue_ids, self.queue_done = [], []
        self.queue_results, self.queue_wrapup = [], ""
        self.zoom = float(self.prefs.value("view/zoom", 1.0))
        self.grouping = self.prefs.value("collection/grouping", "ham")
        self.scale = 1.0
        self.last_visit = self._read_last_visit()
        self.setWindowTitle("hamBay — The Acceptance Bay")
        self.setMinimumSize(720, 480)
        self._build()
        self._keys()
        geo = self.prefs.value("window/geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        else:
            self.resize(1600, 960)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(REFRESH_MS)

    def _read_last_visit(self):
        """The stored last-visit epoch, read once; missing or non-numeric is None."""
        try:
            v = self.prefs.value("last_visit")
            if v is None or isinstance(v, bool):
                return None
            v = float(v)
            return v if v == v and v not in (float("inf"), float("-inf")) else None
        except Exception:
            return None

    # ------------------------------------------------------------------------------------------- build
    def _build(self):
        root = QWidget()
        root.setObjectName("root")
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.mast = views.Masthead()
        v.addWidget(self.mast)
        self.nav = QWidget()
        n = QHBoxLayout(self.nav)
        self.tab_summary = QPushButton("Summary")
        self.tab_summary.clicked.connect(lambda: self.show_page("summary"))
        self.tab_arrivals = QPushButton("New arrivals")
        self.tab_collection = QPushButton("My collection")
        for i, b in enumerate((self.tab_summary, self.tab_arrivals, self.tab_collection)):
            b.setProperty("role", "tab")
            b.setCheckable(True)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            n.addWidget(b)
        self.tab_arrivals.clicked.connect(lambda: self.show_page("arrivals"))
        self.tab_collection.clicked.connect(lambda: self.show_page("collection"))
        n.addStretch(1)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.setProperty("role", "quiet")
        self.refresh_button.setToolTip("Read hamLife's inbox again (F5)")
        self.refresh_button.clicked.connect(self.refresh)
        n.addWidget(self.refresh_button)
        v.addWidget(self.nav)
        self.stack = QStackedWidget()
        v.addWidget(self.stack, 1)
        # arrivals
        arrivals = QWidget()
        a = QVBoxLayout(arrivals)
        a.setContentsMargins(0, 0, 0, 0)
        a.setSpacing(0)
        self.stage = views.ProductStage()
        a.addWidget(self.stage, 1)
        self.shelf_holder = QWidget()
        sh = QVBoxLayout(self.shelf_holder)
        self.shelf = views.Shelf()
        sh.addWidget(self.shelf)
        a.addWidget(self.shelf_holder)
        self.stack.addWidget(arrivals)
        # detail
        detail = QWidget()
        d = QVBoxLayout(detail)
        d.setContentsMargins(0, 0, 0, 0)
        d.setSpacing(0)
        self.detail_scroll = QScrollArea()
        self.detail_scroll.setWidgetResizable(True)
        self.detail = DetailCanvas()
        self.detail_scroll.setWidget(self.detail)
        d.addWidget(self.detail_scroll, 1)
        self.bar = QWidget()
        b = QHBoxLayout(self.bar)
        self.back = QPushButton("Back")
        self.back.setProperty("role", "quiet")
        self.back.clicked.connect(self.go_back)
        self.open_change = QPushButton("Open the change")
        self.open_change.setProperty("role", "quiet")
        self.open_change.clicked.connect(self.open_selected)
        self.identity_button = QPushButton("Exact identity")
        self.identity_button.setProperty("role", "quiet")
        self.identity_button.clicked.connect(self.detail.toggle_identity)
        self.queue_label = QLabel("")
        self.queue_label.setStyleSheet("color: %s;" % theme.INK["faint"])
        self.queue_label.setVisible(False)
        self.hints = QLabel("A accept   R return   D defer   O open   I identity   Esc back")
        self.hints.setStyleSheet("color: %s;" % theme.INK["faint"])
        self.record_button = QPushButton("Review signed decision…")
        self.record_button.setToolTip("A decision you signed earlier was not recorded. Record it without signing again.")
        self.record_button.clicked.connect(self.record_pending)
        self.record_button.setVisible(False)
        self.accept_button = QPushButton("Accept…")
        self.accept_button.setProperty("role", "accept")
        self.return_button = QPushButton("Return for work…")
        self.defer_button = QPushButton("Defer…")
        self.accept_button.clicked.connect(lambda: self.decide("accept"))
        self.return_button.clicked.connect(lambda: self.decide("return"))
        self.defer_button.clicked.connect(lambda: self.decide("defer"))
        for w in (self.back, self.open_change, self.identity_button):
            b.addWidget(w)
        b.addStretch(1)
        b.addWidget(self.queue_label)
        b.addWidget(self.hints)
        b.addStretch(1)
        for w in (self.record_button, self.defer_button, self.return_button, self.accept_button):
            b.addWidget(w)
        d.addWidget(self.bar)
        self.stack.addWidget(detail)
        # collection
        self.collection_scroll = QScrollArea()
        self.collection_scroll.setWidgetResizable(True)
        self.collection = views.CollectionCanvas()
        self.collection.mouseReleaseEvent = self._collection_click
        self.collection_scroll.setWidget(self.collection)
        self.stack.addWidget(self.collection_scroll)
        # state
        self.state_plate = views.StatePlate()
        self.stack.addWidget(self.state_plate)
        self.summary = Summary()
        self.summary.inspect.connect(self.inspect_summary)
        self.summary.review_queue.connect(self.start_queue)
        self.summary.batch_review.connect(self.start_batch)
        self.stack.addWidget(self.summary)
        self.setCentralWidget(root)
        self.show_page("summary")

    def _keys(self):
        def key(seq, fn):
            s = QShortcut(QKeySequence(seq), self)
            s.setContext(Qt.ShortcutContext.WindowShortcut)
            s.activated.connect(fn)
        for seq, k in (("Right", "down"), ("L", "down"), ("Left", "up"), ("H", "up"), ("Home", "home"), ("End", "end"),
                       ("PgDown", "pagedown"), ("PgUp", "pageup")):
            key(seq, lambda k=k: self.move(k))
        key("Down", lambda: self.scroll(1))
        key("J", lambda: self.scroll(1))
        key("Up", lambda: self.scroll(-1))
        key("K", lambda: self.scroll(-1))
        key("Return", self.enter)
        key("Enter", self.enter)
        key("Escape", self.go_back)
        key("Backspace", self.go_back)
        key("0", lambda: self.show_page("summary"))
        key("A", lambda: self.decide("accept"))
        key("R", lambda: self.decide("return"))
        key("D", lambda: self.decide("defer"))
        key("O", self.open_selected)
        key("I", self.toggle_identity)
        key("1", lambda: self.show_page("arrivals"))
        key("2", lambda: self.show_page("collection"))
        key("G", self.toggle_grouping)
        key("F5", self.refresh)
        key("Ctrl+R", self.refresh)
        key("Ctrl+F", self.focus_search)
        key("Ctrl+Shift+A", self.tick_all_eligible)
        key("Ctrl+=", lambda: self.set_zoom(self.zoom * 1.1))
        key("Ctrl++", lambda: self.set_zoom(self.zoom * 1.1))
        key("Ctrl+-", lambda: self.set_zoom(self.zoom / 1.1))
        key("Ctrl+0", lambda: self.set_zoom(1.0))
        key("Ctrl+Q", self.close)

    # ------------------------------------------------------------------------------------------- data
    def refresh(self):
        if self.reading:
            return
        self.reading = True
        self.refresh_button.setEnabled(False)
        job = _Read(self.reader)
        job.signals.done.connect(self.apply)
        QThreadPool.globalInstance().start(job)

    def apply(self, snap):
        """Show a snapshot. A failed read after a good one keeps the good one visible and says so; until it is stale."""
        self.reading = False
        self.refresh_button.setEnabled(True)
        now = self.clock()
        self.snapshot = snap
        if snap.ok:
            self.good = snap
        shown = snap if snap.ok else self.good
        age = None if shown is None else max(0.0, now - shown.read_at)
        self.cat = catalog.catalogue(shown.export if shown else None, age, now)
        status = []
        if snap.ok:
            status.append(("good", "Inbox read %s" % time.strftime("%H:%M", time.localtime(snap.read_at))))
        elif shown is not None and self.cat["state"] in ("ready", "empty"):
            status.append(("warn", "Showing the read from %s; the latest read failed" % time.strftime("%H:%M", time.localtime(shown.read_at))))
        else:
            status.append(("bad", "Inbox unreadable"))
        self.disagree = False
        if self.cat["state"] in ("ready", "empty"):
            try:
                feed = self.feed_reader()
            except Exception:                     # a feed that cannot be read is an unavailable feed, never a broken window
                feed = None
            agree = catalog.agreement([c_["id"] for c_ in self.cat["arrivals"]], feed)
            if agree["state"] == "agree":
                status.append(("good", "Observatory agrees"))
            elif agree["state"] == "disagree":
                self.disagree = True
                status.append(("warn", "Observatory differs on %d item%s" % (len(agree["only_hambay"]) + len(agree["only_observatory"]),
                                                                              "" if len(agree["only_hambay"]) + len(agree["only_observatory"]) == 1 else "s")))
            else:
                status.append(("info", "Observatory not checked: feed unavailable"))
        # only the LATEST read speaks for the ledger (an unreadable inbox may still carry it); an older read could show a cleared fault or hide a new one
        alert = catalog.ledger_alert(snap.export if isinstance(snap.export, dict) else None)
        if alert is not None:
            status.insert(0, alert)               # a factory fault leads the mast: the bay is quiet because hamLife cannot advance work
        self.mast.set_status(status)
        self.render()

    def arrivals(self):
        return (self.cat or {}).get("arrivals") or []

    def current(self):
        for card in self.arrivals():
            if card["id"] == self.selected:
                return card
        return None

    def render(self):
        cat = self.cat or {"state": "unavailable"}
        n = len(self.arrivals())
        self.tab_arrivals.setText("New arrivals  %d" % n if cat["state"] in ("ready", "empty") else "New arrivals  ?")
        rows, direct = cat.get("collection") or [], cat.get("direct") or []
        count = "%d" % len(rows) + ("  +  %d direct" % len(direct) if direct else "")
        self.tab_collection.setText("My collection  %s" % count if cat["state"] in ("ready", "empty") else "My collection  ?")
        ids = [c_["id"] for c_ in self.arrivals()]
        self.summary.acceptance = cat.get("batch_acceptance")
        self.summary.populate(self.arrivals(), self.scale)
        self.summary.set_acceptance(cat.get("batch_acceptance"))
        self.summary.set_briefing(views.briefing_lines(self.cat, self.last_visit))
        shown = self.snapshot if (self.snapshot is not None and self.snapshot.ok) else self.good
        if cat["state"] in ("ready", "empty") and shown is not None:
            self.summary.set_session(session.build(shown.export, self.arrivals(), getattr(shown, "session", None), getattr(shown, "session_why", None)))
        else:
            self.summary.set_session(None)
        old = [w.card["id"] for w in self.shelf.cards]
        was = self.selected
        queued_next = None
        if self.queue_ids:
            # an item decided elsewhere (gone from the inbox) counts as done; never pick a vanished one
            for cid in self.queue_ids:
                if cid not in ids and cid not in self.queue_done:
                    self.queue_done.append(cid)
            queued_next = model.next_in_queue(self.queue_ids, self.queue_done, was)
            if all(cid in self.queue_done for cid in self.queue_ids):
                self.queue_ids, self.queue_done, self.queue_results = [], [], []
                self.update_queue_line()
        self.selected =model.reselect(old, ids, self.selected or self.prefs.value("view/selected"))
        if queued_next is not None and was is not None and was not in ids:
            self.selected = queued_next
        if self.page == "detail" and was is not None and self.selected != was:
            self.page = self.origin      # the item being read is gone: never swap another item in under the owner's Accept button
        cards = []
        for card in self.arrivals():
            w = views.ArrivalCard(card)
            w.focused.connect(self.select)
            w.activated.connect(lambda cid: (self.select(cid), self.show_page("detail")))
            cards.append(w)
        self.shelf.set_cards(cards, self.scale)
        self.collection.set_catalogue(cat, self.grouping)
        if self.page == "detail" and self.current() is None:
            self.page = "arrivals"
        self.select(self.selected)
        self.show_page(self.page)

    def select(self, cid):
        self.selected = cid
        for w in self.shelf.cards:
            w.set_selected(w.card["id"] == cid)
            if w.card["id"] == cid:
                self.shelf.ensureWidgetVisible(w, 40, 0)
        card = self.current()
        self.stage.set_card(card, self.clock())
        if card is not None:
            self.detail.set_card(card, self.clock())
            self.prefs.setValue("view/selected", cid)
            self.record_button.setVisible(has_pending(card))
        self.update_queue_line()

    def update_queue_line(self):
        """Queue progress is shown only on the detail page while a queue is running; cleared otherwise (and when it ends)."""
        line = ""
        if self.queue_ids and self.page == "detail":
            line = model.queue_progress(self.queue_ids, self.queue_done, self.selected)["line"]
        elif not self.queue_ids and self.queue_wrapup:
            line = self.queue_wrapup      # the finished queue's tally stays until the next page change or queue start
        self.queue_label.setText(line)
        self.queue_label.setVisible(bool(line))

    # ------------------------------------------------------------------------------------------- pages
    def inspect_summary(self, cid):
        if self.page == "summary" and not self.busy and any(c["id"] == cid for c in self.arrivals()):
            self.select(cid)
            self.show_page("detail")

    def start_queue(self, ids):
        """Ticked arrivals, in shelf order, decided one after another. Opens no dialog: the owner presses A/R/D each time."""
        if self.page != "summary" or self.busy:
            return
        queue = model.queue(ids, self.arrivals())
        if not queue:
            return
        self.queue_ids, self.queue_done = queue, []
        self.queue_results, self.queue_wrapup = [], ""
        self.select(queue[0])
        self.show_page("detail")

    def go_back(self):
        if self.page == "detail":
            self.queue_ids, self.queue_done = [], []     # leaving the item ends the queue
            self.queue_results, self.queue_wrapup = [], ""
            self.update_queue_line()
        self.show_page(self.origin if self.page == "detail" else "summary")

    def show_page(self, page):
        if self.queue_wrapup and page != self.page:
            self.queue_wrapup = ""
            self.update_queue_line()
        if page == "detail" and self.page in ("arrivals", "summary"):
            self.origin = self.page
        state = (self.cat or {}).get("state", "unavailable")
        if self.cat is None:
            state = "loading"
        self.page = page if page in ("summary", "arrivals", "detail", "collection") else "arrivals"
        if self.page == "detail" and self.current() is None:
            self.page = "arrivals"
        self.tab_summary.setChecked(self.page == "summary")
        self.tab_arrivals.setChecked(self.page in ("arrivals", "detail"))
        self.tab_collection.setChecked(self.page == "collection")
        if self.page == "summary" and state == "ready":
            self.stack.setCurrentWidget(self.summary)
        elif self.page == "collection" and state in ("ready", "empty"):
            self.stack.setCurrentIndex(2)
        elif state in ("ready", "empty") and self.page == "detail":
            self.stack.setCurrentIndex(1)
            self.accept_button.setFocus()
        elif state == "ready":
            self.stack.setCurrentIndex(0)
            for w in self.shelf.cards:
                if w.card["id"] == self.selected:
                    w.setFocus()
        else:
            detail = extra = None
            if state == "loading":
                mode = "loading"
            elif state == "empty":
                mode = "empty"
                counts = (self.cat or {}).get("counts") or {}
                extra = ("hamLife is handling %s item%s and has %s queued for engineering. Press 2 for your collection."
                         % (counts.get("hamlife", "?"), "" if counts.get("hamlife") == 1 else "s", counts.get("engineering", "?")))
            elif state == "stale":
                mode = "stale"
                detail = "the last good read is more than an hour old and the inbox cannot be read now (%s)" % (
                    (self.snapshot.reason if self.snapshot else None) or "no reason given")
            else:
                mode = "unavailable" if self.snapshot is not None and self.snapshot.state == "unavailable" else "unreadable"
                detail = self.snapshot.reason if self.snapshot else None
                extra = "Press F5 to try again. Nothing is shown as empty unless hamLife says it is empty."
            shown = self.snapshot if (self.snapshot is not None and self.snapshot.ok) else self.good
            need = session.attention(self.summary.session_view, shown.export if shown is not None else None) if mode == "empty" else None
            self.state_plate.set_state(mode, detail, extra, caution=mode == "empty" and getattr(self, "disagree", False), attention=need)
            self.stack.setCurrentIndex(3)
        self.update_queue_line()

    def move(self, k):
        if self.page != "arrivals":
            return
        ids = [c_["id"] for c_ in self.arrivals()]
        self.select(model.select(ids, self.selected, k))
        for w in self.shelf.cards:
            if w.card["id"] == self.selected:
                w.setFocus()

    def scroll(self, direction):
        area = {"summary": self.summary.area, "detail": self.detail_scroll, "collection": self.collection_scroll}.get(self.page)
        if area is not None:
            bar = area.verticalScrollBar()
            bar.setValue(bar.value() + direction * int(80 * self.scale))

    def enter(self):
        if self.page == "summary":
            button = self.focusWidget()
            if isinstance(button, QPushButton):
                button.click()
            else:
                self.summary.review_next()
            return
        if self.page == "arrivals" and self.current() is not None and not self.busy:
            self.show_page("detail")

    def focus_search(self):
        """Ctrl+F: focus the desk search, only while the summary page is current. Never decides, signs, ticks or refreshes."""
        if self.page != "summary" or self.stack.currentWidget() is not self.summary:
            return
        self.summary.focus_search()

    def tick_all_eligible(self):
        """Ctrl+Shift+A: tick every eligible arrival, only while the summary page is current. Holds are never ticked, existing
        ticks stay, nothing is signed or decided. Never acts while a text field has focus (Ctrl+A keeps its text-select meaning)."""
        if self.page != "summary" or self.stack.currentWidget() is not self.summary:
            return
        focus = self.focusWidget()
        if isinstance(focus, QLineEdit) or self.summary.search.hasFocus():
            return
        self.summary.select_all(True)

    def toggle_identity(self):
        if self.page == "detail":
            self.detail.toggle_identity()

    def toggle_grouping(self):
        if self.page == "collection":
            self.grouping = "time" if self.grouping == "ham" else "ham"
            self.prefs.setValue("collection/grouping", self.grouping)
            self.collection.set_catalogue(self.cat, self.grouping)

    def open_selected(self):
        card = self.current() if self.page in ("arrivals", "detail") else None
        url = ((card or {}).get("identity") or {}).get("pr_url")
        if isinstance(url, str) and url.startswith(SAFE_URL):
            QDesktopServices.openUrl(QUrl(url))

    def _collection_click(self, e):
        row = self.collection.row_at(e.position())
        if row and isinstance(row.get("pr_url"), str) and row["pr_url"].startswith(SAFE_URL):
            QDesktopServices.openUrl(QUrl(row["pr_url"]))

    # --------------------------------------------------------------------------------------- decisions
    def decide(self, choice):
        card = self.current()
        if card is None or self.busy or self.page not in ("arrivals", "detail") or (self.cat or {}).get("state") != "ready":
            return
        self._run_dialog(card, choice)

    def start_batch(self, ids):
        """The ticked batch members (item ids, desk order): open the batch review screen with exactly those cards. The screen collects
        each class C confirmation, and only then lets hamLife prepare the manifest (which signs nothing); only the owner's typed
        digest and click there lead to ONE signature."""
        cards = [c for c in self.arrivals() if c["id"] in set(ids)]
        if self.page != "summary" or self.busy or (self.cat or {}).get("state") != "ready" or not cards or len(cards) != len(set(ids)):
            return
        self.busy = True
        try:
            dlg = self.batch_dialog_cls(cards, self, scale=min(self.scale, 1.6))
            dlg.settled.connect(lambda _code: self.refresh())
            dlg.exec()
        finally:
            self.busy = False
        self.refresh()

    def record_pending(self):
        card = self.current()
        if card is None or self.busy:
            return
        try:
            found = ceremony.pending(card["id"])
        except Exception:  # noqa: BLE001
            found = None
        stored = ((found or {}).get("data") or {}).get("decision")
        self._run_dialog(card, decide.CHOICE_OF.get(stored, "accept"), record_only=True)

    def _run_dialog(self, card, choice, record_only=False):
        self.busy = True
        settled = []
        try:
            kw = {"record_only": True} if record_only else {}
            dlg = self.dialog_cls(card, choice, self, scale=min(self.scale, 1.6), **kw)
            dlg.settled.connect(lambda code: (settled.append(code), self.refresh()))
            if hasattr(dlg, "show_item"):
                dlg.show_item.connect(lambda page, _cid: setattr(self, "page", page))
            dlg.exec()
        finally:
            self.busy = False
        self._advance_queue(card, choice, settled)
        self.refresh()

    def _advance_queue(self, card, choice, settled):
        if not self.queue_ids or card.get("id") not in self.queue_ids:
            return
        done = bool(settled) and settled[-1] in (0, "0", "done")
        outcome = ("deferred" if choice == "defer" else "recorded") if done else "retry"
        step = model.advance(self.queue_ids, self.queue_done, card["id"], outcome)
        self.queue_done = step["done"]
        if done:
            self.queue_results.append((choice, done))     # retries are not tallied as decided
        if step["next"] is not None:
            self.select(step["next"])
            if self.page != "detail":
                self.show_page("detail")
        else:
            total = len(self.queue_ids)
            wrapup = model.queue_wrapup(self.queue_results, total)
            self.queue_ids, self.queue_done, self.queue_results = [], [], []
            self.update_queue_line()
            self.show_page(self.origin)
            self.queue_wrapup = wrapup
            self.update_queue_line()

    # ------------------------------------------------------------------------------------------- scale
    def set_zoom(self, zoom):
        self.zoom = max(0.6, min(2.0, zoom))
        self.prefs.setValue("view/zoom", self.zoom)
        self.rescale()

    def rescale(self):
        scale = theme.scale_for(self.width(), self.height(), self.zoom)
        if abs(scale - self.scale) < 0.02 and self.styleSheet():
            return
        self.scale = scale
        self.setStyleSheet(theme.qss(scale))
        self.summary.rescale(scale)
        for w in (self.mast, self.stage, self.detail, self.collection, self.state_plate, *self.shelf.cards):
            w.set_scale(scale)
        self.shelf.set_cards(self.shelf.cards, scale)
        m = int(40 * scale)
        self.nav.layout().setContentsMargins(m, int(10 * scale), m, 0)
        self.shelf_holder.layout().setContentsMargins(m, int(16 * scale), m, int(20 * scale))
        self.bar.layout().setContentsMargins(m, int(14 * scale), m, int(18 * scale))
        self.bar.layout().setSpacing(int(12 * scale))
        self.hints.setFont(views.type_().font("small", scale))
        if self.cat is not None:
            self.collection.set_catalogue(self.cat, self.grouping)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.rescale()

    def closeEvent(self, e):
        self.prefs.setValue("window/geometry", self.saveGeometry())
        try:
            self.prefs.setValue("last_visit", float(self.clock()))
        except Exception:
            pass
        super().closeEvent(e)
