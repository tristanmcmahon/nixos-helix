"""Session-only shortlist and batch desk (charter C15). Ticking never signs: the actions here open a product, start the
one-at-a-time review queue, or open the batch confirmation dialog, which shows hamLife's exact manifest before ONE signature."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from .. import batchdesk
from .theme import INK, TONE, Type
from .views import limitation_lines


def key(card):
    identity = card["identity"]
    return card["id"], identity["digest"], identity["head"]


class Summary(QWidget):
    inspect = Signal(str)
    review_queue = Signal(list)
    batch_review = Signal(list)    # [(item, digest, how)] in desk order; the dialog, not the desk, leads to a signature

    def __init__(self):
        super().__init__()
        self.rows = {}
        self.how = {}            # key -> 'individual' (its own checkbox) or 'bulk' (Select all)
        self.viewed = set()      # keys whose evidence (detail) view was opened this session; the window shares its set
        self.acceptance = None   # inbox.batch_acceptance from hamLife, cleaned; None from an older hamLife
        self.last_reviewed = None
        self.cards = []
        self.limits = []
        self.layout_ = QVBoxLayout(self)
        top = QHBoxLayout()
        self.layout_.addLayout(top)
        self.heading = QLabel()
        top.addWidget(self.heading, 1)
        self.all = QCheckBox("Select all")
        self.all.clicked.connect(self.select_all)
        top.addWidget(self.all)
        self.review = QPushButton()
        self.review.setProperty("role", "accept")
        self.review.clicked.connect(self.review_next)
        top.addWidget(self.review)
        self.batch = QPushButton()
        self.batch_tip = "Opens the confirmation: hamLife prepares the exact manifest, you read it and type its digest, then ONE signature"
        self.batch.setToolTip(self.batch_tip)
        self.batch.clicked.connect(self.review_batch)
        top.addWidget(self.batch)
        self.hint = QLabel("Tick items to review them one at a time, or to accept up to %d with one signature. A tick counts as "
                           "individual only if you opened that item's detail this session and ticked it on its own; a class C change "
                           "needs that. Select all ticks only what can join a batch. Ticking never signs." % batchdesk.MAX_BATCH)
        self.hint.setWordWrap(True)
        self.layout_.addWidget(self.hint)
        self.selection = QLabel(batchdesk.NOTHING)
        self.selection.setObjectName("selection")
        self.selection.setTextFormat(Qt.TextFormat.PlainText)
        self.selection.setWordWrap(True)
        self.layout_.addWidget(self.selection)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.layout_.addWidget(self.area, 1)

    def populate(self, cards, scale):
        if cards == self.cards and self.area.widget() is not None:
            self.rescale(scale)
            return
        checked = self.checked()
        pos = self.area.verticalScrollBar().value()
        self.cards, self.rows, self.limits = cards, {}, []
        self.how = {k: v for k, v in self.how.items() if k in checked}
        body = QWidget()
        rows = QVBoxLayout(body)
        rows.setContentsMargins(0, 0, 0, 0)
        for card in cards:
            row = QWidget()
            row.setObjectName("arrival")
            line = QHBoxLayout(row)
            tick = QCheckBox()
            tick.setAccessibleName("Review " + card["title"])
            tick.setChecked(key(card) in checked)
            tick.toggled.connect(self.count)
            tick.clicked.connect(lambda on, k=key(card): self._ticked(k, on))
            line.addWidget(tick)
            words = QVBoxLayout()
            line.addLayout(words, 1)
            name = card["identity_art"]["display"]
            pr = card["identity"]["pr"]
            title = QLabel(name + ("  #" + str(pr) if pr else "") + "    " + card["title"])
            why = QLabel(card["why"] or card["authorises"] or card["reason"] or "")
            for label in (title, why):
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setWordWrap(True)
                words.addWidget(label)
            q = card["qualification"]
            verdict = (q["review"] or {}).get("verdict")
            alone = batchdesk.not_batchable(card)
            status = QLabel((verdict.upper() if verdict else "Review unknown") +
                            ("   ·   CI passed" if q["ci"] else "   ·   CI unknown") +
                            "   ·   " + batchdesk.class_text(card) +
                            ("   ·   Decide on its own: %s" % alone if alone else ""))
            status.setTextFormat(Qt.TextFormat.PlainText)
            words.addWidget(status)
            limits = QLabel("\n".join(limitation_lines(card)))
            limits.setTextFormat(Qt.TextFormat.PlainText)
            limits.setWordWrap(True)
            limits.setObjectName("limitations")
            words.addWidget(limits)
            self.limits.append(limits)
            button = QPushButton("Inspect")
            button.clicked.connect(lambda _, cid=card["id"]: self.inspect.emit(cid))
            line.addWidget(button)
            rows.addWidget(row)
            self.rows[key(card)] = tick, title, why, status
        rows.addStretch()
        self.area.setWidget(body)
        self.rescale(scale)
        self.area.verticalScrollBar().setValue(pos)
        self.count()

    def rescale(self, scale):
        s = max(.85, scale)
        m = round(32 * scale)
        self.layout_.setContentsMargins(m, round(14*s), m, round(12*s))
        fonts = Type()
        self.heading.setFont(fonts.font("wordmark", s))
        self.hint.setFont(fonts.font("body", s))
        self.all.setFont(fonts.font("small", s))
        self.selection.setFont(fonts.font("small", s))
        self.setStyleSheet("""
            #arrival { background: %s; border-left: 3px solid %s; }
            QCheckBox::indicator { width: %dpx; height: %dpx; }
        """ % (INK["panel"], INK["rosewood2"], round(21*s), round(21*s)))
        for tick, title, why, status in self.rows.values():
            title.setFont(fonts.font("card", s))
            why.setFont(fonts.font("body", s))
            why.setStyleSheet("color: " + INK["ivory2"])
            status.setFont(fonts.font("small", s))
            status.setStyleSheet("color: " + INK["amber2"])
        for limits in self.limits:
            limits.setFont(fonts.font("small", s))
            limits.setStyleSheet("color: " + INK["ivory2"])

    def checked(self):
        return [k for k, row in self.rows.items() if row[0].isChecked()]

    def _card(self, k):
        return next((c for c in self.cards if key(c) == k), None)

    def _ticked(self, k, on):
        """The owner clicked this row's own checkbox: it is selected individually."""
        if on:
            self.how[k] = "individual"
        else:
            self.how.pop(k, None)
        self.count()

    def ticks(self):
        """{item id: 'individual' | 'bulk'} for the ticked rows. Individual needs both its own tick and its detail opened this
        session; anything else, an unknown provenance included, is the restrictive reading, bulk."""
        return {k[0]: "individual" if self.how.get(k) == "individual" and k in self.viewed else "bulk" for k in self.checked()}

    def count(self):
        n, total = len(self.checked()), len(self.rows)
        self.heading.setText("%d awaiting review" % total)
        batchable = [k for k in self.rows if batchdesk.not_batchable(self._card(k)) is None
                     and not batchdesk.needs_individual(self._card(k))]
        self.all.setChecked(bool(batchable) and all(self.rows[k][0].isChecked() for k in batchable))
        self.review.setText("Review selected  ·  %d" % n)
        self.review.setEnabled(n > 0)
        sel = batchdesk.selection(self.cards, self.ticks(), self.acceptance)
        self.batch.setText("Review and sign batch  ·  %d" % len(sel["members"]))
        inactive = batchdesk.inactive_text(self.acceptance)
        self.batch.setEnabled(bool(sel["members"]) and sel["error"] is None and inactive is None)
        self.batch.setToolTip(inactive or self.batch_tip)
        self.selection.setText(batchdesk.summary_line(self.cards, self.ticks(), self.acceptance))
        self.selection.setStyleSheet("color: %s" % (TONE["warn"] if sel["error"] else INK["ivory2"]))

    def select_all(self, checked):
        """Tick every arrival that can join a batch (each as 'bulk'), or untick everything. Never a signature."""
        for k, (tick, *_) in self.rows.items():
            if not checked:
                self.how.pop(k, None)
                tick.setChecked(False)
            elif (not tick.isChecked() and batchdesk.not_batchable(self._card(k)) is None
                  and not batchdesk.needs_individual(self._card(k))):          # class C is never ticked in bulk
                self.how[k] = "bulk"
                tick.setChecked(True)
        self.count()

    def set_acceptance(self, acceptance):
        self.acceptance = acceptance
        if self.rows:
            self.count()

    def review_batch(self):
        sel = batchdesk.selection(self.cards, self.ticks(), self.acceptance)
        if sel["members"] and sel["error"] is None and batchdesk.inactive_text(self.acceptance) is None:
            self.batch_review.emit([list(m) for m in sel["members"]])

    def review_next(self):
        selected = self.checked()
        if len(selected) > 1:
            self.review_queue.emit([k[0] for k in selected])     # shelf order; the window runs them one signature at a time
        elif selected:
            index = selected.index(self.last_reviewed) + 1 if self.last_reviewed in selected else 0
            self.last_reviewed = selected[index % len(selected)]
            self.inspect.emit(self.last_reviewed[0])
