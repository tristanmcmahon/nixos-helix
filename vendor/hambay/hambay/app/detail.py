"""Product detail: everything the owner needs to decide, engineering identity behind progressive disclosure."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy

from . import art, paint
from .theme import TONE, c
from .views import Canvas, evidence_lines


def sections(card, show_identity):
    """[(heading, [(kind, text)])] in reading order. kind: body | mono | warn | note."""
    ident = card.get("identity") or {}
    q = card.get("qualification") or {}
    ham = (card.get("identity_art") or {}).get("display") or "this Ham"
    out = [("Why you would want it", [("body", card.get("why") or "hamLife recorded no reason.")]),
           ("What you receive", [("body", card.get("receives") or "Not recorded.")])]
    review = q.get("review") or {}
    qual = [("body", "Independent review: %s. %s" % ((review.get("verdict") or "not recorded").capitalize(), review.get("summary") or ""))]
    ci = q.get("ci")
    qual.append(("body", "Continuous integration: every check passed at head %s when hamLife presented it." % ci["head"] if ci
                 else "Continuous integration: no result recorded."))
    out.append(("Qualification", qual))
    out.append(("What your acceptance authorises", [("body", card.get("authorises") or "Not recorded.")]
                + [("warn", "Not covered: %s" % t) for t in card.get("limitations") or ()]))
    out.append(("Try it", [("note", "No isolated preview is qualified for %s yet, so none is offered. Inspect the reviewed change instead: "
                                    "press O to open %s in your browser." % (ham, ident.get("pr_url") or "the change"))]))
    if card.get("recommendation"):
        out.append(("hamLife's recommendation", [("body", card["recommendation"])]))
    if show_identity:
        rows = [("Inbox item", ident.get("item")), ("Bundle digest (what you sign)", ident.get("digest")),
                ("Commission", "hamLife#%s" % ident["commission"] if ident.get("commission") else None),
                ("Change", "%s#%s" % (ident["repo"], ident["pr"]) if ident.get("repo") and ident.get("pr") else None),
                ("Exact head", ident.get("head")), ("Issue", ident.get("issue")),
                ("Review record", review.get("ref")), ("CI record", (ci or {}).get("ref")), ("Ledger state", ident.get("ledger_state"))]
        out.append(("Exact identity", [("mono", "%s: %s" % (k, v if v else "not recorded")) for k, v in rows]))
    else:
        out.append(("Exact identity", [("note", "Press I to show the item id, bundle digest, exact head and evidence records.")]))
    return out


class DetailCanvas(Canvas):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.card, self.show_identity, self.now = None, False, None
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_card(self, card, now=None):
        self.card, self.now = card, now
        self.relayout()

    def toggle_identity(self):
        self.show_identity = not self.show_identity
        self.relayout()

    def set_scale(self, scale):
        super().set_scale(scale)
        self.relayout()

    def header(self):
        _, col, _ = self.geometry_for(max(self.width(), 600))
        tw = col - self.u(64) * 2.6
        return self.u(96) + paint.measure(self.card.get("title"), self.f("title"), tw, 3, 1.1) + self.u(16) + self.u(26) * 3 + self.u(48)

    def geometry_for(self, width):
        pad = self.u(64)
        col = min(width - pad * 2, self.u(1180))
        return pad, col, (width - col) / 2

    def relayout(self):
        if self.card is None:
            return
        _, col, _ = self.geometry_for(max(self.width(), 600))
        h = max(self.header(), self.u(60) + self.u(64) * 2.6)
        for head, parts in sections(self.card, self.show_identity):
            h += self.u(56)
            for kind, value in parts:
                h += paint.measure(value, self.f("mono" if kind == "mono" else "body"), col, leading=1.35) + self.u(10)
        self.setFixedHeight(int(h + self.u(60)))
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()

    def paintEvent(self, _):
        if self.card is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        top = max(self.header(), self.u(60) + self.u(64) * 2.6)
        g = QLinearGradient(r.topLeft(), QPointF(r.left(), top))
        g.setColorAt(0, c("rosewood"))
        g.setColorAt(1, c("graphite"))
        p.fillRect(r, c("graphite"))
        p.fillRect(QRectF(0, 0, r.width(), top), g)
        _, col, x = self.geometry_for(r.width())
        ident = self.card.get("identity_art") or {}
        rad = self.u(64)
        art.plinth(p, QRectF(x - self.u(4), self.u(60) + rad * 1.9, rad * 2.2, rad * 0.5), QColor(ident.get("accent") or "#888"))
        art.emblem(p, QPointF(x + rad * 1.06, self.u(60) + rad), rad, ident)
        tx = x + rad * 2.6
        tw = col - rad * 2.6
        paint.line(p, tx, self.u(64), "%s  ·  presented %s" % (ident.get("display") or "", paint.when(self.card.get("presented_at"))),
                   self.f("kicker"), c("amber"), tw)
        y = self.u(96) + paint.text(p, tx, self.u(96), tw, self.card.get("title"), self.f("title"), c("ivory"), max_lines=3, leading=1.1)
        y += self.u(16)
        for i, (label, value, tone) in enumerate(evidence_lines(self.card)):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(TONE[tone]))
            p.drawEllipse(QPointF(tx + self.u(4), y + self.u(10)), self.u(3.5), self.u(3.5))
            paint.line(p, tx + self.u(18), y, "%s:  %s" % (label, value), self.f("small"), c("ivory2"), tw)
            y += self.u(26)
        y = top
        for head, parts in sections(self.card, self.show_identity):
            y += self.u(22)
            paint.line(p, x, y, head, self.f("label"), c("dim"), col)
            paint.rule(p, x, x + col, y + self.u(22), "line")
            y += self.u(34)
            for kind, value in parts:
                font = self.f("mono" if kind == "mono" else "body")
                color = {"warn": c("warn"), "note": c("ivory2"), "mono": c("ivory2")}.get(kind, c("ivory"))
                y += paint.text(p, x, y, col, value, font, color, leading=1.35) + self.u(10)
        p.end()
