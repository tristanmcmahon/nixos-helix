"""The batch review screen: inspect every selected item together, confirm each class C item individually, then read hamLife's exact
manifest, type its digest and make ONE signature (owner direction after the first commissioning session, 2026-12-24).

1. **Review.** One row per selected item: "hamTunes #49 — <title>", its class, its current verification line and counts, its
   mergeable state, its benefit, any hold reason, and a link to the reviewed change. Each class C row (and any row whose class hamLife
   did not publish) has an "I confirm this item individually" checkbox, unticked. That checkbox is the class C individual consent
   (owner decision M3); it replaces the earlier open-the-detail rule. "Prepare the exact manifest" stays off, with the reason beside
   it, until every such row is confirmed. Only confirmed rows reach ``batch-prepare`` as ``ITEM=individual``; class A and B go as bulk.
2. **Manifest.** The fixed helper (``decide.batch_argv``, no shell) prepares and checks the manifest, and sends back the verifier's
   risk statement with hamBay's own member rows and the sha256. The confirmations are then locked: they are inside what is signed.
3. **Sign.** The sign button stays off, with the reason beside it, until the 8 characters are typed. The window never compares the
   digest: the helper does, against its private copy, before the ONE signature. Enter never confirms; Cancel before signing signs nothing.
"""
from __future__ import annotations

import html
import json
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QScrollArea, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import batchdesk, decide
from .decision import QProcessLauncher, button, label
from .theme import INK, TONE, qss

SAFE_URL = "https://github.com/tristanmcmahon/"
STEPS = (("check", "Check every member is unchanged and still yours"), ("prepare", "hamLife writes the exact batch manifest"),
         ("confirm", "You read it and type its digest back"), ("sign", "You approve ONE signature in 1Password"),
         ("record", "hamLife verifies it and records each member"), ("readback", "Read back where each member now sits"))
TYPED = re.compile(r"[0-9a-f]{8}")        # exactly as shown (lower case), as batch-sign.sh compares
CONSENT = "I confirm this item individually"
WARNING = ("ONE signature accepts every member listed below, each at exactly the head shown. The 1Password prompt will show "
           "neither the members nor their number: approve only the prompt that follows this confirmation.")
REVIEW, PROGRESS, OUTCOME = 0, 1, 2


class BatchLauncher(QProcessLauncher):
    """QProcessLauncher that can also answer the helper's single question on its stdin."""

    def send(self, doc):
        self.proc.write((json.dumps(doc, sort_keys=True) + "\n").encode())
        self.proc.closeWriteChannel()


class BatchDialog(QDialog):
    settled = Signal(str)        # result code, after the dialog shows the outcome

    def __init__(self, cards, parent=None, scale=1.0, launcher=BatchLauncher):
        super().__init__(parent)
        self.cards, self.scale = list(cards), scale
        self.members = [(c["id"], c["identity"]["digest"]) for c in self.cards]
        self.launcher_cls, self.launcher = launcher, None
        self.result, self.step_labels, self.sha, self.txn, self.answered = None, {}, None, None, False
        self.consent = {}            # item id -> its "I confirm this item individually" checkbox
        self.prepared_members = None
        self.setWindowTitle("Batch review · %d items · hamBay" % len(self.cards))
        self.setModal(True)
        self.resize(int(1180 * scale), int(900 * scale))
        self.setStyleSheet(qss(scale))      # the window's theme, so the screen reads the same opened from anywhere
        self.pages = QStackedWidget()
        lay = QVBoxLayout(self)
        m = int(24 * scale)
        lay.setContentsMargins(m, m, m, m)
        lay.addWidget(self.pages)
        self.pages.addWidget(self._review())
        self.pages.addWidget(self._progress())
        self.pages.addWidget(self._outcome())
        self.refresh_state()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            e.accept()   # Enter neither confirms nor dismisses; preparing and signing are explicit clicks
            return
        super().keyPressEvent(e)

    # -- page 0: review every item, confirm each class C, then the manifest and the digest -----------------
    def _row(self, card):
        s = self.scale
        box = QFrame()
        box.setObjectName("member")
        held = batchdesk.holds(card)
        box.setStyleSheet("#member { background: %s; border-left: 3px solid %s; }" % (INK["panel"], TONE["warn"] if held else INK["rosewood2"]))
        v = QVBoxLayout(box)
        v.addWidget(label(batchdesk.name(card), "card", "ivory", s))
        facts = "   ·   ".join([batchdesk.class_text(card), batchdesk.verification_text(card), batchdesk.mergeable_text(card)])
        v.addWidget(label(facts, "small", "amber2", s))
        benefit = card.get("why") or card.get("receives") or card.get("authorises") or ""
        if benefit:
            v.addWidget(label(benefit, "body", "ivory2", s))
        if held:
            v.addWidget(label("HOLD, ticked deliberately: %s" % "; ".join(held), "small", TONE["warn"], s))
        url = (card.get("identity") or {}).get("pr_url")
        if isinstance(url, str) and url.startswith(SAFE_URL):
            link = QLabel('<a style="color: %s;" href="%s">Evidence: the reviewed change and its CI (%s)</a>'
                          % (INK["amber"], html.escape(url, quote=True), html.escape(url)))
            link.setTextFormat(Qt.TextFormat.RichText)
            link.setOpenExternalLinks(True)
            v.addWidget(link)
        if batchdesk.needs_consent(card):
            tick = QCheckBox(CONSENT)
            tick.setStyleSheet("color: %s;" % INK["ivory"])
            tick.setAccessibleName("%s: %s" % (CONSENT, batchdesk.name(card)))
            tick.toggled.connect(self.refresh_state)
            self.consent[card["id"]] = tick
            v.addWidget(tick)
        return box

    def _review(self):
        s = self.scale
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(int(8 * s))
        n_c = sum(1 for c in self.cards if batchdesk.needs_consent(c))
        v.addWidget(label("Batch review  ·  %d items  ·  %d to confirm individually" % (len(self.cards), n_c), "kicker", "amber", s))
        v.addWidget(label(WARNING, "body", "ivory", s))
        rows = QWidget()
        rl = QVBoxLayout(rows)
        rl.setContentsMargins(0, 0, 0, 0)
        for card in self.cards:
            rl.addWidget(self._row(card))
        rl.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(rows)
        v.addWidget(area, 3)
        prep = QHBoxLayout()
        self.prepare_why = label("", "small", TONE["warn"], s)
        self.prepare_why.setObjectName("prepare_why")
        self.prepare_button = button("Prepare the exact manifest…", "accept")
        self.prepare_button.clicked.connect(self.prepare)
        prep.addWidget(self.prepare_why, 1)
        prep.addWidget(self.prepare_button)
        v.addLayout(prep)
        self.manifest_box = QWidget()
        mv = QVBoxLayout(self.manifest_box)
        mv.setContentsMargins(0, 0, 0, 0)
        self.confirm_head = label("", "kicker", "amber", s)
        mv.addWidget(self.confirm_head)
        self.render_view = QPlainTextEdit()
        self.render_view.setReadOnly(True)
        self.render_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.render_view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.render_view.setStyleSheet("color: %s; background: %s;" % (INK["ivory"], INK["panel"]))
        mv.addWidget(self.render_view, 1)
        self.sha_view = label("", "mono", "ivory", s)
        mv.addWidget(self.sha_view)
        self.window_view = label("", "small", "dim", s)
        mv.addWidget(self.window_view)
        row = QHBoxLayout()
        row.addWidget(label("Type the first 8 characters of the sha256:", "body", "ivory2", s, wrap=False))
        self.typed = QLineEdit()
        self.typed.setMaxLength(8)
        self.typed.setPlaceholderText("8 lower-case hex characters, exactly as shown")
        self.typed.setAccessibleName("First 8 characters of the manifest sha256")
        self.typed.textChanged.connect(self.refresh_state)
        row.addWidget(self.typed)
        row.addStretch(1)
        mv.addLayout(row)
        self.manifest_box.setVisible(False)
        v.addWidget(self.manifest_box, 2)
        buttons = QHBoxLayout()
        self.cancel_confirm = button("Cancel: sign nothing", "quiet")
        self.cancel_confirm.clicked.connect(self.cancel)
        self.sign_why = label("", "small", TONE["warn"], s)
        self.sign_why.setObjectName("sign_why")
        self.sign_why.setMinimumWidth(int(460 * s))
        self.sign_why.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.sign = button("Sign these %d items once…" % len(self.cards), "accept")
        self.sign.clicked.connect(self.confirm_sign)
        buttons.addWidget(self.cancel_confirm)
        buttons.addStretch(1)
        buttons.addWidget(self.sign_why)
        buttons.addWidget(self.sign)
        v.addLayout(buttons)
        return page

    def unconfirmed(self):
        return [cid for cid, tick in self.consent.items() if not tick.isChecked()]

    def refresh_state(self, *_):
        """Enable each action only when it may run, and say beside it why it may not."""
        if not hasattr(self, "sign"):
            return
        left = self.unconfirmed()
        by_id = {c["id"]: c for c in self.cards}
        busy = self.launcher is not None and self.result is None
        if self.prepared_members is None:
            prep_why = ("Confirm each class C item individually: %d of %d confirmed (%s still to confirm)."
                        % (len(self.consent) - len(left), len(self.consent), ", ".join(batchdesk.label(by_id[c]) for c in left))
                        if left else "")
            self.prepare_button.setEnabled(not left and not busy)
            self.prepare_why.setText(prep_why)
            sign_why = "Confirm every class C item, then prepare the manifest." if left else "Prepare the manifest first."
            self.sign.setEnabled(False)
        else:
            self.prepare_button.setEnabled(False)
            self.prepare_why.setText("Prepared. The confirmations above are locked: they are part of what you sign.")
            if self.answered:
                sign_why, ok = "Signing…", False
            elif not TYPED.fullmatch(self.typed.text() or ""):
                sign_why, ok = "Type the first 8 characters of the sha256 to enable signing.", False
            else:
                sign_why, ok = "", True
            self.sign.setEnabled(ok)
        self.sign_why.setText(sign_why)

    def prepare(self):
        if self.launcher is not None and self.result is None:
            return   # one ceremony at a time
        try:
            members = batchdesk.prepare_members(self.cards, self.members, {c for c, t in self.consent.items() if t.isChecked()})
        except ValueError as exc:
            self.prepare_why.setText(str(exc))
            return
        self.prepared_members = members
        for tick in self.consent.values():
            tick.setEnabled(False)          # locked: the manifest carries each confirmation as ITEM=individual
        self._launch(decide.batch_argv(members))

    def confirm_sign(self):
        text = self.typed.text()
        if self.answered or self.launcher is None or self.sha is None or not TYPED.fullmatch(text) or self.unconfirmed():
            return   # one answer only; the helper compares it with the sha256
        self.answered = True
        self.refresh_state()
        self.launcher.send({"typed": text})
        self.mark("confirm", "done")
        self.pages.setCurrentIndex(PROGRESS)

    # -- page 1: progress -----------------------------------------------------------------------------
    def _progress(self):
        s = self.scale
        page = QWidget()
        v = QVBoxLayout(page)
        v.setSpacing(int(12 * s))
        v.addWidget(label("Batch acceptance ceremony", "kicker", "amber", s))
        v.addWidget(label("%d items, one signature" % len(self.cards), "title", "ivory", s))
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
        self.pages.setCurrentIndex(PROGRESS)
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
            self.reject_now()
            return
        self.cancel_run.setEnabled(False)
        self.cancel_confirm.setEnabled(False)
        self.sign.setEnabled(False)
        self.live.setText("Cancelling: the helper stops before signing; if signing has begun it completes and records.")
        if self.sha is not None and not self.answered:
            self.answered = True
            self.launcher.send({"cancel": True})     # the helper removes its private copy; nothing is signed
            self.pages.setCurrentIndex(PROGRESS)
        else:
            self.launcher.cancel()

    def reject_now(self):
        super().reject()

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
        self.confirm_head.setText("hamLife's exact manifest  ·  %s members  ·  read every line" % doc.get("count", "?"))
        self.render_view.setPlainText("\n".join(str(x) for x in doc["render"]))
        self.sha_view.setText("manifest sha256 : %s" % self.sha)
        self.window_view.setText("%s minutes of the 30-minute signing window remain (expires %s). Recording needs 10 of them."
                                 % (doc.get("minutes_left", "?"), doc.get("expires_at", "?")))
        self.typed.clear()
        self.answered = False
        self.manifest_box.setVisible(True)
        self.cancel_confirm.setEnabled(True)
        self.pages.setCurrentIndex(REVIEW)
        self.refresh_state()
        self.typed.setFocus()

    def mark(self, key, state):
        text = dict(STEPS)[key]
        glyph, color = {"done": ("●", TONE["good"]), "now": ("◐", INK["amber"]), "fail": ("×", TONE["bad"])}[state]
        self.step_labels[key].setText("%s  %s" % (glyph, text))
        self.step_labels[key].setStyleSheet("color: %s;" % (INK["ivory"] if state == "now" else color))

    def named(self, text):
        """Replace ledger ids with "hamTunes #49 — <title>" in a line meant for the owner."""
        for card in self.cards:
            text = text.replace(card["id"], batchdesk.name(card))
        return text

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
        self.out_detail.setPlainText("\n".join(self.named(str(ln)) for ln in lines))
        waiting = bool(self.txn) and (word in ("record_failed", "pending_record") or (word == "partial" and bool(result.get("retry"))))
        self.resume_button.setVisible(waiting)
        self.discard_button.setVisible(bool(self.txn) and word in ("record_failed", "pending_record"))
        if self.prepared_members is not None and self.sha is None:
            # prepare ended before a manifest was shown (stale, refused, inactive, ...): say so beside the disabled Prepare button
            self.prepare_button.setEnabled(False)
            self.prepare_why.setText("%s: %s Close and reopen from the desk to retry." % (head, self.named(str(lines[0])) if lines else text))
            self.sign_why.setText("Nothing was prepared, so nothing can be signed.")
            self.pages.setCurrentIndex(REVIEW)
            self.cancel_confirm.setEnabled(True)
            self.cancel_confirm.setText("Close")
        else:
            self.pages.setCurrentIndex(OUTCOME)
            self.done_button.setFocus()
        self.settled.emit(str(word))

    def reject(self):
        if self.launcher is not None and self.result is None:
            self.cancel()   # closing mid-ceremony asks the helper to stop; the outcome page follows
            return
        super().reject()
