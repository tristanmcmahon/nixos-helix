"""Session-only shortlist and batch desk (charter C15). Ticking never signs: the actions here open a product, start the
one-at-a-time review queue, or open the batch review screen, where every selected item is inspected together, each class C item
is confirmed individually, and hamLife's exact manifest is shown before ONE signature.

Commissioning (owner direction, 2026-12-24): Select all takes only the eligible items (batchable, verified for their reviewed head,
mergeable). Holds are marked on their row and excluded by default; the owner may tick one deliberately. Every disabled action says
why, right beside its button. Items are named "hamTunes #49 — <title>"."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from .. import batchdesk
from .theme import INK, TONE, Type
from .views import limitation_lines, selection_summary

STALE_VERIFICATION = "contained verification"     # a brief's presentation-time verification sentence, superseded by item.verification


def key(card):
    identity = card["identity"]
    return card["id"], identity["digest"], identity["head"]


def current_limitations(card):
    """The brief's limitations, without its presentation-time verification sentence when hamLife publishes the current result."""
    if not isinstance(card.get("verification"), dict):
        return card
    lims = [ln for ln in card.get("limitations") or [] if STALE_VERIFICATION not in str(ln).lower()]
    return dict(card, limitations=lims)


class Summary(QWidget):
    inspect = Signal(str)
    review_queue = Signal(list)
    batch_review = Signal(list)    # item ids in desk order; the review screen, not the desk, leads to a signature

    def __init__(self):
        super().__init__()
        self.rows = {}
        self.acceptance = None   # inbox.batch_acceptance from hamLife, cleaned; None from an older hamLife
        # How each tick was placed: "eligible" (the item was eligible) or "hold" (ticked deliberately on a hold). A tick placed on an
        # eligible item never silently becomes a deliberate hold: a refresh that turns its item into a hold unticks it and says so.
        self.placed = {}
        self.unticked = []       # [(name, reason)] unticked by the last refresh
        self.last_reviewed = None
        self.cards = []
        self.limits = []
        self.layout_ = QVBoxLayout(self)
        top = QHBoxLayout()
        self.layout_.addLayout(top)
        self.heading = QLabel()
        top.addWidget(self.heading, 1)
        self.all = QCheckBox("Select all eligible")
        self.all.setToolTip("Ticks every item that can join a batch, is verified for its reviewed head and is mergeable. Holds stay unticked.")
        self.all.clicked.connect(self.select_all)
        top.addWidget(self.all)
        self.review = QPushButton()
        self.review.setProperty("role", "accept")
        self.review.clicked.connect(self.review_next)
        top.addWidget(self.review)
        self.batch = QPushButton()
        self.batch.setToolTip("Opens the batch review screen: every selected item together, your individual confirmation of each "
                              "class C item, then hamLife's exact manifest and ONE signature")
        self.batch.clicked.connect(self.review_batch)
        top.addWidget(self.batch)
        self.why_off = QLabel("")             # why a button is disabled, right under (beside) the buttons
        self.why_off.setObjectName("why_off")
        self.why_off.setTextFormat(Qt.TextFormat.PlainText)
        self.why_off.setWordWrap(True)
        self.why_off.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.layout_.addWidget(self.why_off)
        self.hint = QLabel("Tick items to review them one at a time, or to accept up to %d with one signature on the batch review "
                           "screen, where you confirm each class C item individually. Select all ticks only eligible items; a hold "
                           "(verification not proven now, or not mergeable) says why and can be ticked deliberately. Ticking never signs."
                           % batchdesk.MAX_BATCH)
        self.hint.setWordWrap(True)
        self.layout_.addWidget(self.hint)
        self.ticked = QLabel(selection_summary([], []))     # per-Ham counts and missing evidence of the ticked arrivals
        self.ticked.setObjectName("ticked_summary")
        self.ticked.setTextFormat(Qt.TextFormat.PlainText)
        self.ticked.setWordWrap(True)
        self.layout_.addWidget(self.ticked)
        self.selection = QLabel(batchdesk.NOTHING)
        self.selection.setObjectName("selection")
        self.selection.setTextFormat(Qt.TextFormat.PlainText)
        self.selection.setWordWrap(True)
        self.layout_.addWidget(self.selection)
        self.briefing = QLabel()
        self.briefing.setObjectName("briefing")
        self.briefing.setTextFormat(Qt.TextFormat.PlainText)
        self.briefing.setWordWrap(True)
        self.briefing.setVisible(False)
        self.layout_.addWidget(self.briefing)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.layout_.addWidget(self.area, 1)

    def set_briefing(self, lines):
        self.briefing.setText("\n".join(lines or []))
        self.briefing.setVisible(bool(lines))

    def populate(self, cards, scale):
        if cards == self.cards and self.area.widget() is not None:
            self.rescale(scale)
            return
        checked = self.checked()
        placed = dict(self.placed)
        pos = self.area.verticalScrollBar().value()
        self.cards, self.rows, self.limits = cards, {}, []
        self.placed, self.unticked = {}, []
        body = QWidget()
        rows = QVBoxLayout(body)
        rows.setContentsMargins(0, 0, 0, 0)
        for card in cards:
            held = batchdesk.holds(card)
            alone = batchdesk.not_batchable(card)
            row = QWidget()
            row.setObjectName("held" if held or alone else "arrival")
            line = QHBoxLayout(row)
            tick = QCheckBox()
            tick.setAccessibleName("Tick " + batchdesk.name(card))
            keep = key(card) in checked
            if keep and placed.get(key(card)) == "eligible" and not batchdesk.eligible(card):
                keep = False                 # it was eligible when ticked and is a hold now: never let it pass as deliberate
                self.unticked.append((batchdesk.name(card), "; ".join(held) or alone or "no longer eligible"))
            if keep:
                self.placed[key(card)] = placed.get(key(card)) or ("eligible" if batchdesk.eligible(card) else "hold")
            tick.setChecked(keep)
            tick.toggled.connect(lambda on, k=key(card): self._placed(k, on))
            tick.toggled.connect(self.count)
            line.addWidget(tick)
            words = QVBoxLayout()
            line.addLayout(words, 1)
            title = QLabel(batchdesk.name(card))
            why = QLabel(card["why"] or card["authorises"] or card["reason"] or "")
            for label in (title, why):
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setWordWrap(True)
                words.addWidget(label)
            q = card["qualification"]
            verdict = (q["review"] or {}).get("verdict")
            status = QLabel("   ·   ".join([verdict.upper() if verdict else "Review unknown", "CI passed" if q["ci"] else "CI unknown",
                                           batchdesk.class_text(card), batchdesk.verification_text(card), batchdesk.mergeable_text(card)]))
            status.setTextFormat(Qt.TextFormat.PlainText)
            status.setWordWrap(True)
            words.addWidget(status)
            flag = None              # created only when there is something to say: hiding labels disturbs the window's focus chain
            if alone or held:
                flag = QLabel(("Cannot join a batch: %s" % alone) if alone else "HOLD, excluded by default: %s" % "; ".join(held))
                flag.setObjectName("hold")
                flag.setTextFormat(Qt.TextFormat.PlainText)
                flag.setWordWrap(True)
                words.addWidget(flag)
            limits = QLabel("\n".join(limitation_lines(current_limitations(card))))
            limits.setTextFormat(Qt.TextFormat.PlainText)
            limits.setWordWrap(True)
            limits.setObjectName("limitations")
            words.addWidget(limits)
            self.limits.append(limits)
            button = QPushButton("Inspect")
            button.clicked.connect(lambda _, cid=card["id"]: self.inspect.emit(cid))
            line.addWidget(button)
            rows.addWidget(row)
            self.rows[key(card)] = tick, title, why, status, flag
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
        self.ticked.setFont(fonts.font("small", s))
        self.why_off.setFont(fonts.font("small", s))
        self.why_off.setStyleSheet("color: " + TONE["warn"])
        self.setStyleSheet("""
            #arrival { background: %s; border-left: 3px solid %s; }
            #held { background: %s; border-left: 3px solid %s; }
            QCheckBox::indicator { width: %dpx; height: %dpx; }
        """ % (INK["panel"], INK["rosewood2"], INK["panel"], TONE["warn"], round(21*s), round(21*s)))
        for tick, title, why, status, flag in self.rows.values():
            title.setFont(fonts.font("card", s))
            why.setFont(fonts.font("body", s))
            why.setStyleSheet("color: " + INK["ivory2"])
            status.setFont(fonts.font("small", s))
            status.setStyleSheet("color: " + INK["amber2"])
            if flag is not None:
                flag.setFont(fonts.font("small", s))
                flag.setStyleSheet("color: " + TONE["warn"])
        for limits in self.limits:
            limits.setFont(fonts.font("small", s))
            limits.setStyleSheet("color: " + INK["ivory2"])

    def checked(self):
        return [k for k, row in self.rows.items() if row[0].isChecked()]

    def _card(self, k):
        return next((c for c in self.cards if key(c) == k), None)

    def ticks(self):
        """The ticked item ids, in desk order. A tick is only window state."""
        return [k[0] for k in self.checked()]

    def eligible_keys(self):
        return [k for k in self.rows if batchdesk.eligible(self._card(k))]

    def count(self):
        n, total = len(self.checked()), len(self.rows)
        eligible = self.eligible_keys()
        held = sum(1 for k in self.rows if not batchdesk.eligible(self._card(k)))
        self.heading.setText("%d awaiting review  ·  %d eligible  ·  %d held" % (total, len(eligible), held))
        self.all.setText("Select all eligible (%d)" % len(eligible))
        self.all.setEnabled(bool(eligible))
        self.all.setChecked(bool(eligible) and all(self.rows[k][0].isChecked() for k in eligible))
        self.ticked.setText(selection_summary(self.cards, [k[0] for k in self.checked()]))
        self.review.setText("Review selected  ·  %d" % n)
        self.review.setEnabled(n > 0)
        sel = batchdesk.selection(self.cards, self.ticks(), self.acceptance)
        self.batch.setText("Review batch  ·  %d" % len(sel["members"]))
        self.batch.setEnabled(sel["error"] is None)
        off = []
        if not eligible:
            off.append("Select all eligible is off: no item is batchable, verified now and mergeable.")
        if n == 0:
            off.append("Review selected is off: tick at least one item.")
        if sel["error"]:
            off.append("Review batch is off: %s" % sel["error"])
        self.why_off.setText("  ".join(off))
        self.why_off.setVisible(bool(off))
        note = "".join("Unticked: %s (%s). " % u for u in self.unticked)
        self.selection.setText(note + batchdesk.summary_line(self.cards, self.ticks(), self.acceptance))
        self.selection.setStyleSheet("color: %s" % (TONE["warn"] if sel["blocked"] or sel["held"] or self.unticked else INK["ivory2"]))

    def _placed(self, k, on):
        """Record how a tick was placed, at the moment it is placed."""
        if on:
            self.placed[k] = "eligible" if batchdesk.eligible(self._card(k)) else "hold"
        else:
            self.placed.pop(k, None)
        self.unticked = []

    def select_all(self, checked):
        """Tick every eligible arrival, or untick everything. Holds are never ticked by Select all. Never a signature."""
        eligible = set(self.eligible_keys())
        for k, (tick, *_) in self.rows.items():
            if not checked:
                tick.setChecked(False)
            elif k in eligible:
                tick.setChecked(True)
        self.count()

    def set_acceptance(self, acceptance):
        self.acceptance = acceptance
        if self.rows:
            self.count()

    def review_batch(self):
        sel = batchdesk.selection(self.cards, self.ticks(), self.acceptance)
        if sel["error"] is None:
            self.batch_review.emit([m[0] for m in sel["members"]])

    def review_next(self):
        selected = self.checked()
        if len(selected) > 1:
            self.review_queue.emit([k[0] for k in selected])     # shelf order; the window runs them one signature at a time
        elif selected:
            index = selected.index(self.last_reviewed) + 1 if self.last_reviewed in selected else 0
            self.last_reviewed = selected[index % len(selected)]
            self.inspect.emit(self.last_reviewed[0])
