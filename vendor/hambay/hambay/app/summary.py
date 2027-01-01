"""Session-only shortlist and batch desk (charter C15). Ticking never signs: the actions here open a product, start the
one-at-a-time review queue, or open the batch review screen, where every selected item is inspected together, each class C item
is confirmed individually, and hamLife's exact manifest is shown before ONE signature.

Commissioning (owner direction, 2026-12-24): Select all takes only the eligible items (batchable, verified for their reviewed head,
mergeable). Holds are marked on their row and excluded by default; the owner may tick one deliberately. Every disabled action says
why, right beside its button. Items are named "hamTunes #49 — <title>"."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from .. import batchdesk, model
from .. import session as session_mod
from .theme import INK, TONE, Type
from .views import acceptance_effect, limitation_lines, media_caption, selection_summary

NO_MATCH = "No arrival matches the search."
NO_FILTER_MATCH = "No arrival matches the filter."
STALE_VERIFICATION ="contained verification"     # a brief's presentation-time verification sentence, superseded by item.verification


NO_CANDIDATE_REASON = "needs your physical evidence; cannot be batch-accepted"


def has_no_candidate(card):
    """True for a card with no code candidate to verify or merge: a physical-qualification sitting, or an owner-decision card that
    carries no pull request. Pure: the headless tests read this definition without importing Qt."""
    if not isinstance(card, dict):
        return False
    if card.get("reason") == "physical_qualification":
        return True
    ident = card.get("identity") if isinstance(card.get("identity"), dict) else {}
    return card.get("lane") == "owner_decision" and not isinstance(ident.get("pr"), int)


def hold_reasons(card):
    """batchdesk.holds(card), except that a card with no candidate gets the one honest reason and nothing about verification
    or mergeability. Code-candidate cards keep batchdesk.holds exactly."""
    return [NO_CANDIDATE_REASON] if has_no_candidate(card) else batchdesk.holds(card)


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
        self.cards = []          # the displayed order
        self.feed = []           # the cards as last given to populate, in feed order
        self.scale = 1.0
        self.limits = []
        self.media_labels = []
        self.effects = []
        self.layout_ = QVBoxLayout(self)
        # The owner's session (Operation Sovereign W4): how many minutes, and the five sections, before anything else. Read-only.
        self.session_view = None
        srow = QHBoxLayout()
        self.session_panel = QLabel("")
        self.session_panel.setObjectName("session")
        self.session_panel.setTextFormat(Qt.TextFormat.PlainText)
        self.session_panel.setWordWrap(True)
        self.session_panel.setAccessibleName("Owner session")
        srow.addWidget(self.session_panel, 1)
        self.session_tick = QPushButton("Tick the session batch")
        self.session_tick.setToolTip("Ticks the eligible items the session puts in front of ONE signature (bulk, then the ones to examine). "
                                     "Holds are never ticked. Each class C item is still confirmed individually on the batch review screen. "
                                     "Ticking never signs.")
        self.session_tick.setEnabled(False)
        self.session_tick.clicked.connect(lambda _=False: self.tick_session())
        srow.addWidget(self.session_tick, 0, Qt.AlignmentFlag.AlignTop)
        self.layout_.addLayout(srow)
        top = QHBoxLayout()
        self.layout_.addLayout(top)
        self.heading = QLabel()
        top.addWidget(self.heading, 1)
        self.all = QCheckBox("Select all eligible")
        self.all.setToolTip("Ticks every item that can join a batch, is verified for its reviewed head and is mergeable. Holds stay unticked.")
        self.all.clicked.connect(self.select_all)
        top.addWidget(self.all)
        self.group_note = ""     # why the last group tick ticked nothing
        tip = "Ticks the matching eligible items only; holds are never ticked by a group action and existing ticks stay. Ticking never signs."
        self.by_ham = QComboBox()
        self.by_ham.setAccessibleName("Tick by Ham")
        self.by_ham.setToolTip(tip)
        self.by_ham.activated.connect(lambda i: self.tick_group(ham=self.by_ham.itemData(i), combo=self.by_ham))
        top.addWidget(self.by_ham)
        self.by_risk = QComboBox()
        self.by_risk.setAccessibleName("Tick by risk class")
        self.by_risk.setToolTip(tip)
        self.by_risk.activated.connect(lambda i: self.tick_group(risk=self.by_risk.itemData(i), combo=self.by_risk))
        top.addWidget(self.by_risk)
        self.sort = QComboBox()
        self.sort.setAccessibleName("Sort arrivals")
        self.sort.setToolTip("Orders the arrivals on the desk. Ticks are kept. Sorting never signs.")
        for text, mode in (("Feed order", None), ("Newest first", "newest"), ("By Ham", "ham"),
                           ("By risk class (A, B, C)", "risk"), ("Eligible first", "eligible")):
            self.sort.addItem(text, mode)
        self.sort.currentIndexChanged.connect(self.resort)
        top.addWidget(self.sort)
        self.risk_filter = QComboBox()
        self.risk_filter.setAccessibleName("Filter by risk class")
        self.risk_filter.setToolTip("Shows only the arrivals of one risk class, together with the search. Hidden rows keep their ticks. "
                                    "Filtering never signs.")
        for text, mode in (("All classes", None), ("Class A", "A"), ("Class B", "B"), ("Class C", "C"),
                           ("Class not published", "unknown")):
            self.risk_filter.addItem(text, mode)
        self.risk_filter.currentIndexChanged.connect(self.apply_search)
        top.addWidget(self.risk_filter)
        self.recommended = QPushButton("Tick recommended")
        self.recommended.setToolTip("Ticks the eligible items whose independent review is FIT and whose CI passed; existing ticks "
                                    "stay and holds are never ticked. Ticking never signs.")
        self.recommended.setEnabled(False)
        self.recommended.clicked.connect(lambda _=False: self.tick_recommended())
        top.addWidget(self.recommended)
        self.fill_groups()
        self.review =QPushButton()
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
                           "(verification not proven now, or not mergeable) says why and can be ticked deliberately. Ticking never signs. "
                           "Ctrl+F searches. Ctrl+Shift+A ticks all eligible."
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
        self.widgets = {}        # row key -> the row widget, shown or hidden by the search; rows are never rebuilt by it
        self.search = QLineEdit()
        self.search.setAccessibleName("Search arrivals")
        self.search.setPlaceholderText("Search arrivals by Ham, title or id")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.apply_search)
        self.hold_filter = QComboBox()
        self.hold_filter.setAccessibleName("Filter by hold status")
        self.hold_filter.setToolTip("Shows all arrivals, only the eligible ones, or only the held ones. Ticks are kept. Filtering never signs.")
        for text, data in (("All", "all"), ("Eligible", "eligible"), ("Held", "held")):
            self.hold_filter.addItem(text, data)
        self.hold_filter.currentIndexChanged.connect(self.apply_search)
        bar = QHBoxLayout()
        bar.addWidget(self.search, 1)
        bar.addWidget(self.hold_filter)
        self.layout_.addLayout(bar)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.layout_.addWidget(self.area, 1)

    def focus_search(self):
        """Give the search box focus and select its text. Changes no tick and decides nothing."""
        self.search.setFocus()
        self.search.selectAll()

    def set_session(self, view):
        """Show the owner's session (``hambay.session.build``). Never signs; the button only ticks."""
        self.session_view = view
        self.session_panel.setText("\n".join(session_mod.lines(view)) if view else "")
        self.session_tick.setEnabled(bool(view and session_mod.session_ids(view)))

    def tick_session(self):
        """Tick the eligible rows the session puts in front of one signature, keeping existing ticks. Holds are never ticked."""
        ids = set(session_mod.session_ids(self.session_view)) if self.session_view else set()
        eligible = set(self.eligible_keys())
        todo = [k for k in self.rows if k[0] in ids and k in eligible]
        for k in todo:
            self.rows[k][0].setChecked(True)
        self.group_note = "" if todo else "Nothing ticked: no item of the session batch is eligible now (holds are never ticked). "
        self.count()

    def set_briefing(self, lines):
        self.briefing.setText("\n".join(lines or []))
        self.briefing.setVisible(bool(lines))

    def populate(self, cards, scale):
        self.scale = scale           # always current, so a later re-sort never rebuilds the rows at a stale scale
        if cards == self.feed and self.area.widget() is not None:
            self.rescale(scale)
            return
        self.feed = cards
        self.lay_out(scale)

    def ordered(self):
        """The feed in the displayed order. Feed order, and any non-list feed, pass through untouched."""
        mode = self.sort.currentData()
        if mode is None or not isinstance(self.feed, list):
            return self.feed
        return model.sort_cards(self.feed, mode)

    def resort(self, *_):
        """Re-lay out the rows in the chosen order. Ticks, placement and scroll position are preserved; no signal is emitted."""
        self.lay_out(self.scale)

    def lay_out(self, scale):
        cards = self.ordered()
        checked = self.checked()
        placed = dict(self.placed)
        pos = self.area.verticalScrollBar().value()
        self.cards, self.rows, self.limits, self.widgets = cards, {}, [], {}
        self.media_labels = []
        self.effects = []
        self.placed, self.unticked = {}, []
        self.fill_groups()
        body = QWidget()
        rows = QVBoxLayout(body)
        rows.setContentsMargins(0, 0, 0, 0)
        for card in cards:
            held = hold_reasons(card)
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
            media = QLabel(media_caption(card))      # text only: no media ref is ever read or opened
            media.setObjectName("media")
            media.setTextFormat(Qt.TextFormat.PlainText)
            media.setWordWrap(True)
            words.addWidget(media)
            self.media_labels.append(media)
            effect =QLabel(acceptance_effect(card))
            effect.setObjectName("effect")
            effect.setTextFormat(Qt.TextFormat.PlainText)
            effect.setWordWrap(True)
            words.addWidget(effect)
            self.effects.append(effect)
            flag = None              # created only when there is something to say: hiding labels disturbs the window's focus chain
            if alone or held:
                flag = QLabel(("Cannot join a batch: %s" % alone) if alone and not has_no_candidate(card)
                              else "HOLD, excluded by default: %s" % "; ".join(held))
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
            self.widgets[key(card)] = row
            row.setVisible(self._visible(card))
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
        for effect in self.effects:
            effect.setFont(fonts.font("small", s))
            effect.setStyleSheet("color: " + INK["ivory2"])
        for media in self.media_labels:
            media.setFont(fonts.font("small", s))
            media.setStyleSheet("color: " + INK["ivory2"])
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
        head = "%d awaiting review  ·  %d eligible  ·  %d held" % (total, len(eligible), held)
        if self.filtering():
            head += "  ·  %d shown" % len(self.shown())
        self.heading.setText(head)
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
        self.recommended.setEnabled(total > 0)
        if total == 0:
            off.append("Tick recommended is off: there are no arrivals.")
        if not eligible:
            off.append("Select all eligible is off: no item is batchable, verified now and mergeable.")
        if n == 0:
            off.append("Review selected is off: tick at least one item.")
        if sel["error"]:
            off.append("Review batch is off: %s" % sel["error"])
        self.why_off.setText("  ".join(off))
        self.why_off.setVisible(bool(off))
        note = "".join("Unticked: %s (%s). " % u for u in self.unticked)
        note += self.group_note
        if self.rows and not self.shown():
            # Each note is true on its own: the search note only when the search alone matches no row.
            if self.searching() and not any(model.matches(self._card(k), self.search.text()) for k in self.rows):
                note += NO_MATCH + " "
            if self.risk_mode() is not None and not any(self.risk_ok(self._card(k)) for k in self.rows):
                note += NO_FILTER_MATCH + " "
            if not note.endswith((NO_MATCH + " ", NO_FILTER_MATCH + " ")):
                note += NO_FILTER_MATCH + " "
        self.selection.setText(note + batchdesk.summary_line(self.cards, self.ticks(), self.acceptance))
        self.selection.setStyleSheet("color: %s" % (TONE["warn"] if sel["blocked"] or sel["held"] or self.unticked else INK["ivory2"]))

    def searching(self):
        return bool(self.search.text().strip())

    def hold_mode(self):
        return self.hold_filter.currentData() or "all"

    def filtering(self):
        """True while the search text is non-empty or the hold filter is not All."""
        return self.searching() or self.hold_mode() != "all" or self.risk_mode() is not None

    def risk_mode(self):
        return self.risk_filter.currentData()

    def risk_ok(self, card):
        mode = self.risk_mode()
        return mode is None or model.risk_of(card) == mode

    def _visible(self, card):
        return (model.matches(card, self.search.text()) and model.matches_hold(card, self.hold_mode())
                and self.risk_ok(card))

    def shown(self):
        """The keys of the rows the search and the hold filter leave visible (all of them when neither is active)."""
        return [k for k in self.rows if self._visible(self._card(k))]

    def apply_search(self, _text=None):
        """Show or hide the existing row widgets; ticks live on the rows, so hidden ticked rows stay ticked and counted."""
        for k, row in self.widgets.items():
            row.setVisible(self._visible(self._card(k)))
        self.count()

    def _placed(self, k, on):
        """Record how a tick was placed, at the moment it is placed."""
        if on:
            self.placed[k] = "eligible" if batchdesk.eligible(self._card(k)) else "hold"
        else:
            self.placed.pop(k, None)
        self.unticked = []
        self.group_note = ""

    def fill_groups(self):
        """Rebuild the group entries from the current cards. Ticks live on the rows, so they are untouched."""
        cards = [c for c in self.cards if isinstance(c, dict)]
        hams = []
        for c in cards:
            if isinstance(c.get("ham"), str) and c["ham"] not in hams:
                hams.append(c["ham"])
        classes = [r for r in ("A", "B", "C", "unknown") if model.ids_where(cards, risk=r)]
        for combo, title, entries in ((self.by_ham, "Tick by Ham", [(h, h) for h in hams]),
                                      (self.by_risk, "Tick by risk class",
                                       [("Class " + r if r != "unknown" else "Class not published", r) for r in classes])):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(title, None)
            for text, data in entries:
                combo.addItem(text, data)
            combo.setCurrentIndex(0)
            combo.setEnabled(bool(cards) and bool(entries))
            combo.blockSignals(False)

    def tick_group(self, ham=None, risk=None, combo=None):
        """Tick the eligible rows matching a Ham and/or risk class, keeping existing ticks. Held rows are never ticked. Never a signature."""
        if combo is not None:
            combo.setCurrentIndex(0)
        if ham is None and risk is None:
            return
        ids = set(model.ids_where(self.cards, ham=ham, risk=risk))
        eligible = set(self.eligible_keys())
        matched = [k for k in self.rows if k[0] in ids]
        todo = [k for k in matched if k in eligible]
        for k in todo:
            self.rows[k][0].setChecked(True)
        what = ham if ham is not None else "class " + risk
        self.group_note = ""
        if matched and not todo:
            self.group_note = "Nothing ticked: every %s item is held, and a group tick never ticks a hold. " % what
        elif not matched:
            self.group_note = "Nothing ticked: no %s items. " % what
        self.count()

    def tick_recommended(self):
        """Tick the recommended rows (eligible, review fit, CI passed), keeping existing ticks. Holds are never ticked. Never a signature."""
        ids = set(model.recommended_ids(self.cards))
        eligible = set(self.eligible_keys())
        todo = [k for k in self.rows if k[0] in ids and k in eligible and model.recommended_ids([self._card(k)])]
        for k in todo:
            self.rows[k][0].setChecked(True)
        self.group_note = "" if todo else "Nothing ticked: no arrival is recommended (eligible, review fit, CI passed). "
        self.count()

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
