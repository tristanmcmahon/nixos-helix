"""The decision dialog: compose, confirm the exact request, hand off to the fixed ceremony helper, show what happened.

The window never signs. After the owner confirms (an explicit click or Space on the confirm button; Enter never
confirms), this dialog launches exactly ``decide.helper_argv(request)`` (no shell) and only reads its JSON-line
progress. Cancel is honoured by the helper until signing starts.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QDateTime, QProcess, Qt, QTimeZone, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QButtonGroup, QDateTimeEdit, QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import ceremony, decide, model
from .adoption import Adoption
from .theme import INK, TONE, Type

STEPS = (("check", "Check it is unchanged and still yours to decide"), ("prepare", "hamLife writes the exact decision"),
         ("sign", "You approve the signature in 1Password"), ("record", "hamLife verifies and records it"),
         ("confirm", "Read back where it now sits"))
DECISION_WORD = {"accept": "accept", "reject": "return for work (hamLife records it as reject)", "defer": "defer"}
SIGN_NOTE = ("Confirming starts hamLife's signing ceremony. 1Password should ask you to approve this signature "
             "(if it doesn't, check its approval setting before going on). Nothing is decided until the signature is made and recorded.")


def label(text, role="body", color="ivory", scale=1.0, wrap=True):
    w = QLabel(text)
    w.setFont(Type().font(role, scale))
    w.setStyleSheet("color: %s;" % INK.get(color, color))
    w.setWordWrap(wrap)
    w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return w


def button(text, role=None):
    b = QPushButton(text)
    b.setAutoDefault(False)   # Enter must never press a button implicitly
    b.setDefault(False)
    if role:
        b.setProperty("role", role)
    return b


class QProcessLauncher:
    """Runs the helper with QProcess (argv list, no shell) and forwards stdout lines."""

    def __init__(self, on_line, on_done):
        self.proc = QProcess()
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        self.buf = b""
        self.on_line, self.on_done = on_line, on_done
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(lambda code, status: (self._read(), on_done(code)))
        self.proc.errorOccurred.connect(lambda err: on_done(-1) if err == QProcess.ProcessError.FailedToStart else None)

    def start(self, argv):
        self.proc.start(argv[0], argv[1:])

    def cancel(self):
        self.proc.terminate()   # SIGTERM: the helper stops before signing, or finishes signing/recording

    def _read(self):
        self.buf += bytes(self.proc.readAllStandardOutput())
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            self.on_line(line.decode("utf-8", "replace"))


class DecisionDialog(QDialog):
    settled = Signal(str)        # result code, after the dialog shows the outcome
    show_item = Signal(str, str)  # (page, item id) the owner asked to see next

    def __init__(self, card, choice, parent=None, scale=1.0, launcher=QProcessLauncher, now=None, record_only=False,
                 pending_reader=None):
        super().__init__(parent)
        self.pending_reader = pending_reader or (lambda cid: ceremony.pending(cid))
        self.card, self.choice, self.scale = card, choice, scale
        self.launcher_cls, self.launcher, self.now = launcher, None, now
        self.req, self.result, self.step_labels = None, None, {}
        self.setWindowTitle("%s · hamBay" % decide.CHOICE_WORD[choice])
        self.setModal(True)
        self.resize(int(780 * scale), int(660 * scale))
        self.pages = QStackedWidget()
        lay = QVBoxLayout(self)
        m = int(32 * scale)
        lay.setContentsMargins(m, m, m, m)
        lay.addWidget(self.pages)
        self.pages.addWidget(self._compose())
        self.pages.addWidget(self._progress())
        self.pages.addWidget(self._outcome())
        self.pages.addWidget(self._waiting())
        self.revalidate()
        if record_only:
            self.record_now()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            e.accept()   # Enter neither confirms nor dismisses; confirming is an explicit act
            return
        super().keyPressEvent(e)

    # -- page 1: compose and confirm ------------------------------------------------------------------
    def _compose(self):
        s = self.scale
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(int(12 * s))
        ham = (self.card.get("identity_art") or {}).get("display") or ""
        v.addWidget(label("%s  ·  %s" % (decide.CHOICE_WORD[self.choice], ham), "kicker", "amber", s))
        v.addWidget(label(self.card.get("title") or self.card["id"], "title", "ivory", s))
        self.consequence = label("", "body", "ivory2", s)
        v.addWidget(self.consequence)
        self.feedback = self.until = self.counter = None
        if self.choice == "return":
            v.addWidget(label("What should hamLife change? One line; line breaks become spaces.", "small", "dim", s))
            self.feedback = QPlainTextEdit()
            self.feedback.setPlaceholderText("For example: keep the old flag working until the next release")
            self.feedback.setTabChangesFocus(True)
            self.feedback.setFixedHeight(int(110 * s))
            self.feedback.textChanged.connect(self.revalidate)
            v.addWidget(self.feedback)
            self.counter = label("0 / %d" % model.MAX_FEEDBACK, "small", "dim", s)
            self.counter.setAlignment(Qt.AlignmentFlag.AlignRight)
            v.addWidget(self.counter)
        if self.choice == "defer":
            row = QHBoxLayout()
            self.presets = QButtonGroup(self)
            self.presets.setExclusive(True)
            for i, (text, days) in enumerate(decide.DEFER_PRESETS):
                b = button(text, "preset")
                b.setCheckable(True)
                b.clicked.connect(lambda _=False, d=days: self.set_until(decide.preset_until(d, self.now)))
                self.presets.addButton(b, days)
                row.addWidget(b)
            row.addStretch(1)
            v.addLayout(row)
            self.until = QDateTimeEdit()
            self.until.setCalendarPopup(True)
            self.until.setDisplayFormat("dddd d MMMM yyyy  HH:mm")
            base = datetime.fromtimestamp(self.now if self.now is not None else time.time()).astimezone()
            tomorrow = (base + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            self.until.setMinimumDateTime(QDateTime.fromSecsSinceEpoch(int(tomorrow.timestamp()), QTimeZone.systemTimeZone()))
            self.until.setMaximumDateTime(QDateTime.fromSecsSinceEpoch(int((base + timedelta(days=365)).timestamp()), QTimeZone.systemTimeZone()))
            self.until.dateTimeChanged.connect(self._picked)
            v.addWidget(self.until)
            self.set_until(decide.preset_until(30, self.now))
        self.request_view = label("", "mono", "dim", s)
        v.addWidget(self.request_view)
        self.problem = label("", "small", TONE["warn"], s)
        v.addWidget(self.problem)
        v.addStretch(1)
        v.addWidget(label(SIGN_NOTE, "small", "dim", s))
        buttons = QHBoxLayout()
        cancel = button("Cancel", "quiet")
        cancel.clicked.connect(self.reject)
        self.confirm = button("%s and sign…" % decide.CHOICE_WORD[self.choice], "accept")
        self.confirm.clicked.connect(self.start)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(self.confirm)
        v.addLayout(buttons)
        return page

    def _picked(self, *_):
        """Keep the preset toggles truthful: one is shown selected only while the picker holds exactly its date."""
        stamp = self.until_stamp()
        self.presets.setExclusive(False)
        for b in self.presets.buttons():
            b.setChecked(decide.preset_until(self.presets.id(b), self.now) == stamp)
        self.presets.setExclusive(True)
        self.revalidate()

    def set_until(self, stamp):
        when = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        self.until.setDateTime(QDateTime.fromSecsSinceEpoch(int(when.timestamp()), QTimeZone.systemTimeZone()))

    def until_stamp(self):
        if self.until is None:
            return ""
        secs = self.until.dateTime().toSecsSinceEpoch()
        return decide.until_stamp(datetime.fromtimestamp(secs, timezone.utc))

    def revalidate(self, *_):
        if not hasattr(self, "confirm"):
            return  # still composing the page
        feedback = self.feedback.toPlainText() if self.feedback is not None else ""
        if self.counter is not None:
            n = len(" ".join(feedback.split()))
            self.counter.setText("%d / %d" % (n, model.MAX_FEEDBACK))
            self.counter.setStyleSheet("color: %s;" % (TONE["bad"] if n > model.MAX_FEEDBACK else INK["dim"]))
        self.req = decide.request(self.card, self.choice, feedback=feedback, until=self.until_stamp(),
                                  now=self.now if self.now is not None else time.time())
        if self.req["ok"]:
            self.consequence.setText(self.req["consequence"])
            lines = ["item      %s" % self.req["item"], "decision  %s" % DECISION_WORD[self.req["decision"]],
                     "digest    %s" % self.req["digest"]]
            if self.req["feedback"]:
                lines.append("feedback  %s" % self.req["feedback"])
            if self.req["until"]:
                lines.append("until     %s  (%s)" % (decide._local(self.req["until"]), self.req["until"]))  # noqa: SLF001
            self.request_view.setText("\n".join(lines))
            self.problem.setText("")
        else:
            self.consequence.setText(decide.consequence(self.card, self.choice))
            self.request_view.setText("")
            empty_return = self.choice == "return" and not feedback.strip()
            self.problem.setText("" if empty_return else self.req["error"].capitalize())
        self.confirm.setEnabled(bool(self.req["ok"]))

    # -- page 2: progress -----------------------------------------------------------------------------
    def _progress(self):
        s = self.scale
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(int(14 * s))
        v.addWidget(label("Signing ceremony", "kicker", "amber", s))
        v.addWidget(label(self.card.get("title") or "", "title", "ivory", s))
        for key, text in STEPS:
            w = label("○  " + text, "body", "dim", s)
            self.step_labels[key] = w
            v.addWidget(w)
        self.live = label("", "small", "ivory2", s)
        v.addWidget(self.live)
        v.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_run = button("Cancel before signing", "quiet")
        self.cancel_run.clicked.connect(self.cancel)
        row.addWidget(self.cancel_run)
        v.addLayout(row)
        return page

    def _launch(self, argv):
        self.result = None
        for k, text in STEPS:
            self.step_labels[k].setText("○  " + text)
            self.step_labels[k].setStyleSheet("color: %s;" % INK["dim"])
        self.cancel_run.setEnabled(True)
        self.pages.setCurrentIndex(1)
        self.launcher = self.launcher_cls(self.on_line, self.on_done)
        self.launcher.start(argv)

    def start(self):
        if not (self.req and self.req["ok"]) or self.launcher is not None:
            return  # duplicate clicks never start a second ceremony
        self.confirm.setEnabled(False)
        self._launch(decide.helper_argv(self.req))

    def record_now(self):
        """Show the waiting signed decision; nothing is launched until the owner clicks Record (or Discard)."""
        found = None
        try:
            found = self.pending_reader(self.card["id"])
        except Exception:  # noqa: BLE001
            found = None
        self.waiting_found = found
        if found is None:
            self.wait_head.setText("No signed decision is waiting")
            self.wait_body.setText("hamBay found no earlier signed, unrecorded decision for this item. Refresh to see where it stands.")
            self.wait_fields.setText("")
        else:
            d = found["data"]
            word = decide.CHOICE_WORD[decide.CHOICE_OF.get(d.get("decision"), "accept")]
            self.setWindowTitle("Record signed decision: %s · hamBay" % word)
            self.wait_head.setText("A signed decision is waiting: %s" % word)
            self.wait_body.setText("You signed this earlier, but hamLife did not record it. Recording it now uses that signature; "
                                   "nothing new is signed. It is checked again against what you confirmed then. If it differs, it is set aside, not recorded.")
            lines = ["item      %s" % d.get("item"), "decision  %s" % DECISION_WORD.get(d.get("decision"), d.get("decision")),
                     "digest    %s" % d.get("digest")]
            if d.get("feedback"):
                lines.append("feedback  %s" % d["feedback"])
            if d.get("until"):
                lines.append("until     %s  (%s)" % (decide._local(d["until"]), d["until"]))  # noqa: SLF001
            if d.get("signed_at"):
                lines.append("signed    %s" % datetime.fromtimestamp(d["signed_at"]).astimezone().strftime("%a %d %b %Y %H:%M %Z"))
            self.wait_fields.setText("\n".join(lines))
        self.wait_record.setEnabled(found is not None)
        self.wait_discard.setEnabled(found is not None)
        self.pages.setCurrentIndex(3)

    def confirm_record(self):
        found = getattr(self, "waiting_found", None)
        if found is None or (self.launcher is not None and self.result is None):
            return
        self.wait_record.setEnabled(False)
        self._launch(decide.record_argv(self.card["id"], found["data"]["digest"]))

    def discard_waiting(self):
        found = getattr(self, "waiting_found", None)
        if found is None or (self.launcher is not None and self.result is None):
            return
        self.wait_discard.setEnabled(False)
        self._launch(decide.discard_argv(self.card["id"], found["data"]["digest"]))

    def _waiting(self):
        s = self.scale
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(int(14 * s))
        v.addWidget(label("Signed, not yet recorded", "kicker", "amber", s))
        self.wait_head = label("", "title", "ivory", s)
        self.wait_body = label("", "body", "ivory2", s)
        self.wait_fields = label("", "mono", "dim", s)
        for w in (self.wait_head, self.wait_body, self.wait_fields):
            v.addWidget(w)
        v.addStretch(1)
        row = QHBoxLayout()
        back = button("Cancel", "quiet")
        back.clicked.connect(super().reject)
        self.wait_discard = button("Discard old signature", "quiet")
        self.wait_discard.clicked.connect(self.discard_waiting)
        self.wait_record = button("Record this signed decision", "accept")
        self.wait_record.clicked.connect(self.confirm_record)
        row.addWidget(back)
        row.addStretch(1)
        row.addWidget(self.wait_discard)
        row.addWidget(self.wait_record)
        v.addLayout(row)
        return page

    def cancel(self):
        if self.launcher is not None:
            self.cancel_run.setEnabled(False)
            self.live.setText("Cancelling: the helper stops before signing; if signing has begun it completes and records.")
            self.launcher.cancel()

    def on_line(self, line):
        try:
            doc = json.loads(line)
        except ValueError:
            return
        if not isinstance(doc, dict):
            return
        if "result" in doc:
            self.result = doc
            return
        step = doc.get("step")
        keys = [k for k, _ in STEPS]
        if step in keys:
            for k in keys[:keys.index(step)]:
                self.mark(k, "done")
            self.mark(step, "now")
            self.live.setText(str(doc.get("text") or ""))
            if step in ("sign", "record", "confirm"):
                self.cancel_run.setEnabled(False)

    def mark(self, key, state):
        text = dict(STEPS)[key]
        glyph, color = {"done": ("●", TONE["good"]), "now": ("◐", INK["amber"]), "fail": ("×", TONE["bad"])}[state]
        self.step_labels[key].setText("%s  %s" % (glyph, text))
        self.step_labels[key].setStyleSheet("color: %s;" % (INK["ivory"] if state == "now" else color))

    def on_done(self, code):
        result = self.result or {"result": None}
        code_word = result.get("result")
        tone, head, text, detail = decide.outcome(result)
        if code_word == "done":
            for k, _ in STEPS:
                self.mark(k, "done")
        decision = (self.req or {}).get("decision") or {"accept": "accept", "return": "reject", "defer": "defer"}[self.choice]
        if getattr(self, "waiting_found", None):
            decision = self.waiting_found["data"]["decision"]
        nxt = decide.next_step(self.card, decision, code_word)
        self.out_head.setText(head)
        self.out_head.setStyleSheet("color: %s;" % TONE[tone])
        self.out_text.setText(text + ("\n\n" + nxt if nxt else ""))
        extra = [detail] if detail else []
        self.retry_text = ""
        if result.get("retry"):
            self.retry_text = " ".join(result["retry"])
            extra.append("Or from a terminal:\n%s" % self.retry_text)
        self.out_detail.setText("\n\n".join(extra))
        self.copy_retry.setVisible(bool(self.retry_text))
        self.record_button.setVisible(code_word in ("record_failed", "pending_record"))
        self.record_button.setText("Review the waiting signature…")
        page, label_ = ("collection", "See it in My collection") if code_word == "done" and decision == "accept" else ("arrivals", "Back to the bay")
        self.jump = page
        self.done_button.setText(label_)
        self.pages.setCurrentIndex(2)
        self.launcher = None if code_word in ("record_failed", "pending_record") else self.launcher
        self.done_button.setFocus()
        self.settled.emit(str(code_word))
        if code_word == "done" and decision == "accept":
            self.celebration = Adoption(self, self.card)

    # -- page 3: outcome ------------------------------------------------------------------------------
    def _outcome(self):
        s = self.scale
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(int(14 * s))
        v.addWidget(label("What happened", "kicker", "amber", s))
        self.out_head = label("", "title", "ivory", s)
        self.out_text = label("", "body", "ivory2", s)
        self.out_detail = label("", "mono", "dim", s)
        for w in (self.out_head, self.out_text, self.out_detail):
            v.addWidget(w)
        v.addStretch(1)
        row = QHBoxLayout()
        self.copy_retry = button("Copy command", "quiet")
        self.copy_retry.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.retry_text))
        self.copy_retry.setVisible(False)
        self.record_button = button("Record now (no new signature)")
        self.record_button.clicked.connect(self.record_now)
        self.record_button.setVisible(False)
        row.addWidget(self.copy_retry)
        row.addStretch(1)
        row.addWidget(self.record_button)
        self.jump = "arrivals"
        self.done_button = button("Back to the bay")
        self.done_button.clicked.connect(self._finish)
        row.addWidget(self.done_button)
        v.addLayout(row)
        return page

    def _finish(self):
        self.show_item.emit(self.jump, self.card["id"])
        self.accept()

    def reject(self):
        if self.launcher is not None and self.result is None and self.pages.currentIndex() == 1:
            self.cancel()   # closing mid-ceremony asks the helper to stop; the outcome page follows
            return
        super().reject()


def has_pending(card):
    """True when an earlier signed decision for this card is waiting to be recorded (reads hamBay's own state only)."""
    try:
        return ceremony.pending(card["id"]) is not None
    except Exception:  # noqa: BLE001
        return False
