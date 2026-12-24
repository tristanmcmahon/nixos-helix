"""The batch confirmation dialog: hand the ticked members to the fixed batch ceremony helper, show hamLife's exact manifest as
its verifier renders it, take the typed digest, and show what happened.

The window never signs and never compares the digest itself: it launches exactly ``decide.batch_argv(members)`` (no shell),
shows the ``render`` lines the helper sends, and passes the owner's typed characters back as one JSON line. The helper checks
them against the sha256 of its private copy before the ONE signature. Enter never confirms; Cancel before signing signs nothing.
"""
from __future__ import annotations

import json
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLineEdit, QPlainTextEdit, QStackedWidget, QVBoxLayout, QWidget

from .. import decide
from .decision import QProcessLauncher, button, label
from .theme import INK, TONE

STEPS = (("check", "Check every member is unchanged and still yours"), ("prepare", "hamLife writes the exact batch manifest"),
         ("confirm", "You read it and type its digest back"), ("sign", "You approve ONE signature in 1Password"),
         ("record", "hamLife verifies it and records each member"), ("readback", "Read back where each member now sits"))
TYPED = re.compile(r"[0-9a-f]{8}")        # exactly as shown (lower case), as batch-sign.sh compares
WARNING = ("ONE signature accepts every member listed below, each at exactly the head shown. The 1Password prompt will show "
           "neither the members nor their number: approve only the prompt that follows this confirmation.")


class BatchLauncher(QProcessLauncher):
    """QProcessLauncher that can also answer the helper's single question on its stdin."""

    def send(self, doc):
        self.proc.write((json.dumps(doc, sort_keys=True) + "\n").encode())
        self.proc.closeWriteChannel()


class BatchDialog(QDialog):
    settled = Signal(str)        # result code, after the dialog shows the outcome

    def __init__(self, members, parent=None, scale=1.0, launcher=BatchLauncher, start=True):
        super().__init__(parent)
        self.members, self.scale = list(members), scale
        self.launcher_cls, self.launcher = launcher, None
        self.result, self.step_labels, self.sha, self.txn, self.answered = None, {}, None, None, False
        self.setWindowTitle("Batch acceptance · %d members · hamBay" % len(self.members))
        self.setModal(True)
        self.resize(int(980 * scale), int(760 * scale))
        self.pages = QStackedWidget()
        lay = QVBoxLayout(self)
        m = int(28 * scale)
        lay.setContentsMargins(m, m, m, m)
        lay.addWidget(self.pages)
        self.pages.addWidget(self._progress())
        self.pages.addWidget(self._confirm())
        self.pages.addWidget(self._outcome())
        if start:
            self._launch(decide.batch_argv(self.members))

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            e.accept()   # Enter neither confirms nor dismisses; signing is an explicit click
            return
        super().keyPressEvent(e)

    # -- page 0: progress -----------------------------------------------------------------------------
    def _progress(self):
        s = self.scale
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(int(12 * s))
        v.addWidget(label("Batch acceptance ceremony", "kicker", "amber", s))
        v.addWidget(label("%d members, one signature" % len(self.members), "title", "ivory", s))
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

    # -- page 1: the manifest, as hamLife's verifier renders it, and the typed digest ---------------
    def _confirm(self):
        s = self.scale
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(int(10 * s))
        self.confirm_head = label("", "kicker", "amber", s)
        v.addWidget(self.confirm_head)
        v.addWidget(label(WARNING, "body", "ivory", s))
        self.render_view = QPlainTextEdit()
        self.render_view.setReadOnly(True)
        self.render_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.render_view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.render_view.setStyleSheet("color: %s; background: %s;" % (INK["ivory"], INK["panel"]))
        v.addWidget(self.render_view, 1)
        self.sha_view = label("", "mono", "ivory", s)
        v.addWidget(self.sha_view)
        self.window_view = label("", "small", "dim", s)
        v.addWidget(self.window_view)
        row = QHBoxLayout()
        row.addWidget(label("Type the first 8 characters of the sha256:", "body", "ivory2", s, wrap=False))
        self.typed = QLineEdit()
        self.typed.setMaxLength(8)
        self.typed.setPlaceholderText("8 lower-case hex characters, exactly as shown")
        self.typed.setAccessibleName("First 8 characters of the manifest sha256")
        self.typed.textChanged.connect(self._typed_changed)
        row.addWidget(self.typed)
        row.addStretch(1)
        v.addLayout(row)
        buttons = QHBoxLayout()
        self.cancel_confirm = button("Cancel: sign nothing", "quiet")
        self.cancel_confirm.clicked.connect(self.cancel)
        self.sign = button("Sign these %d members once…" % len(self.members), "accept")
        self.sign.setEnabled(False)
        self.sign.clicked.connect(self.confirm_sign)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_confirm)
        buttons.addWidget(self.sign)
        v.addLayout(buttons)
        return page

    def _typed_changed(self, text):
        self.sign.setEnabled(bool(TYPED.fullmatch(text or "")) and not self.answered)

    def confirm_sign(self):
        text = self.typed.text()
        if self.answered or self.launcher is None or not TYPED.fullmatch(text):
            return   # one answer only; the helper compares it with the sha256
        self.answered = True
        self.sign.setEnabled(False)
        self.launcher.send({"typed": text})
        self.mark("confirm", "done")
        self.pages.setCurrentIndex(0)

    # -- page 2: outcome ------------------------------------------------------------------------------
    def _outcome(self):
        s = self.scale
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(int(12 * s))
        v.addWidget(label("What happened", "kicker", "amber", s))
        self.out_head = label("", "title", "ivory", s)
        self.out_text = label("", "body", "ivory2", s)
        self.out_detail = QPlainTextEdit()
        self.out_detail.setReadOnly(True)
        self.out_detail.setStyleSheet("color: %s; background: %s;" % (INK["dim"], INK["panel"]))
        for w in (self.out_head, self.out_text):
            v.addWidget(w)
        v.addWidget(self.out_detail, 1)
        row = QHBoxLayout()
        self.discard_button = button("Destroy the waiting signature", "quiet")
        self.discard_button.clicked.connect(self.discard_waiting)
        self.discard_button.setVisible(False)
        self.resume_button = button("Resume recording (no new signature)")
        self.resume_button.clicked.connect(self.resume)
        self.resume_button.setVisible(False)
        self.done_button = button("Back to the desk")
        self.done_button.clicked.connect(self.accept)
        row.addWidget(self.discard_button)
        row.addStretch(1)
        row.addWidget(self.resume_button)
        row.addWidget(self.done_button)
        v.addLayout(row)
        return page

    # -- the helper -----------------------------------------------------------------------------------
    def _launch(self, argv):
        self.result, self.answered = None, False
        for k, text in STEPS:
            self.step_labels[k].setText("○  " + text)
            self.step_labels[k].setStyleSheet("color: %s;" % INK["dim"])
        self.cancel_run.setEnabled(True)
        self.pages.setCurrentIndex(0)
        self.launcher = self.launcher_cls(self.on_line, self.on_done)
        self.launcher.start(argv)

    def resume(self):
        if self.txn and (self.launcher is None or self.result is not None):
            self._launch(decide.batch_record_argv(self.txn))

    def discard_waiting(self):
        if self.txn and (self.launcher is None or self.result is not None):
            self._launch(decide.batch_discard_argv(self.txn))

    def cancel(self):
        if self.launcher is None or self.result is not None:
            return
        self.cancel_run.setEnabled(False)
        self.cancel_confirm.setEnabled(False)
        self.sign.setEnabled(False)
        self.live.setText("Cancelling: the helper stops before signing; if signing has begun it completes and records.")
        if self.pages.currentIndex() == 1 and not self.answered:
            self.answered = True
            self.launcher.send({"cancel": True})     # the helper removes its private copy; nothing is signed
            self.pages.setCurrentIndex(0)
        else:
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
        if step not in keys:
            if step == "archive":
                self.live.setText(str(doc.get("text") or ""))
            return
        for k in keys[:keys.index(step)]:
            self.mark(k, "done")
        self.mark(step, "now")
        self.live.setText(str(doc.get("text") or ""))
        if step == "confirm" and isinstance(doc.get("render"), list) and isinstance(doc.get("sha256"), str):
            self.show_manifest(doc)
        if step in ("sign", "record", "readback"):
            self.cancel_run.setEnabled(False)

    def show_manifest(self, doc):
        self.sha, self.txn = doc["sha256"], doc.get("txn")
        self.confirm_head.setText("Batch acceptance  ·  %s members  ·  read every line" % doc.get("count", "?"))
        self.render_view.setPlainText("\n".join(str(x) for x in doc["render"]))
        self.sha_view.setText("manifest sha256 : %s" % self.sha)
        self.window_view.setText("%s minutes of the 30-minute signing window remain (expires %s). Recording needs 10 of them."
                                 % (doc.get("minutes_left", "?"), doc.get("expires_at", "?")))
        self.typed.clear()
        self.answered = False
        self.cancel_confirm.setEnabled(True)
        self.pages.setCurrentIndex(1)
        self.typed.setFocus()

    def mark(self, key, state):
        text = dict(STEPS)[key]
        glyph, color = {"done": ("●", TONE["good"]), "now": ("◐", INK["amber"]), "fail": ("×", TONE["bad"])}[state]
        self.step_labels[key].setText("%s  %s" % (glyph, text))
        self.step_labels[key].setStyleSheet("color: %s;" % (INK["ivory"] if state == "now" else color))

    def on_done(self, code):
        result = self.result or {"result": None}
        word = result.get("result")
        if result.get("txn"):
            self.txn = result["txn"]
        tone, head, text, lines = decide.batch_outcome(result)
        if word == "done":
            for k, _ in STEPS:
                self.mark(k, "done")
        self.out_head.setText(head)
        self.out_head.setStyleSheet("color: %s;" % TONE[tone])
        self.out_text.setText(text)
        if result.get("retry"):
            lines.append("Or from a terminal: %s" % " ".join(map(str, result["retry"])))
        self.out_detail.setPlainText("\n".join(lines))
        waiting = bool(self.txn) and (word in ("record_failed", "pending_record") or (word == "partial" and result.get("retry")))
        self.resume_button.setVisible(waiting)
        self.discard_button.setVisible(bool(self.txn) and word in ("record_failed", "pending_record"))
        self.pages.setCurrentIndex(2)
        self.done_button.setFocus()
        self.settled.emit(str(word))

    def reject(self):
        if self.launcher is not None and self.result is None and self.pages.currentIndex() in (0, 1):
            self.cancel()   # closing mid-ceremony asks the helper to stop; the outcome page follows
            return
        super().reject()
