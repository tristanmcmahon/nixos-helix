"""The gallery's painted views: product stage, arrival cards, collection cases, detail and state plates."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QLinearGradient, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QHBoxLayout, QScrollArea, QSizePolicy, QWidget

from .. import batchdesk, catalog
from . import art, paint
from .theme import TONE, Type, c

TYPE = None


def type_():
    global TYPE
    if TYPE is None:
        TYPE = Type()
    return TYPE


class Canvas(QWidget):
    scale = 1.0

    def f(self, role):
        return type_().font(role, self.scale)

    def u(self, v):
        return v * self.scale

    def set_scale(self, scale):
        self.scale = scale
        self.updateGeometry()
        self.update()


def ci_matches_head(card):
    """True/False when the CI head and the head acceptance merges agree/differ (prefix, case-insensitive); None when either is missing (pure; never raises)."""
    try:
        q = card.get("qualification") if isinstance(card, dict) else None
        ci = q.get("ci") if isinstance(q, dict) else None
        a = ci.get("head") if isinstance(ci, dict) else None
        ident = card.get("identity") if isinstance(card, dict) else None
        b = ident.get("head") if isinstance(ident, dict) else None
        if not isinstance(a, str) or not isinstance(b, str) or not a or not b:
            return None
        a, b = a.lower(), b.lower()
        return a.startswith(b) or b.startswith(a)
    except Exception:
        return None


def evidence_lines(card):
    """[(label, value, tone)] for the qualification plaques, in owner language."""
    q = card.get("qualification") or {}
    out = []
    r = q.get("review")
    if r and r.get("verdict"):
        findings = r.get("findings")
        f = "no findings" if findings == 0 else ("%d finding%s" % (findings, "" if findings == 1 else "s") if findings else "findings not recorded")
        out.append(("Independent review", "%s · %s" % (r["verdict"].capitalize(), f), "good" if r["verdict"] == "fit" else "warn"))
    else:
        out.append(("Independent review", "No review recorded", "warn"))
    ci = q.get("ci")
    if ci and ci_matches_head(card) is False:
        out.append(("Continuous integration", "Passed at %s, not the head you would merge (%s)" % (ci["head"][:7], card["identity"]["head"][:7]), "warn"))
    elif ci:
        out.append(("Continuous integration", "All checks passed at %s" % ci["head"][:7], "good"))
    else:
        out.append(("Continuous integration", "No CI result recorded", "warn"))
    ident = card.get("identity") or {}
    if ident.get("head") and ident.get("pr"):
        out.append(("Your acceptance", "Merges exactly %s of %s#%d" % (ident["head"][:7], (card.get("ham") or "?"), ident["pr"]), "info"))
    else:
        out.append(("Your acceptance", "Records your decision with hamLife", "info"))
    return out


EFFECT_RECORDS = "On acceptance: records your decision only, nothing is merged"


def _ascii(text):
    return text.encode("ascii", "replace").decode("ascii")


def acceptance_effect(card):
    """One plain ASCII line saying what accepting this card changes (pure; never raises on odd input)."""
    try:
        ident = card.get("identity") if isinstance(card, dict) else None
        if isinstance(ident, dict):
            head, pr = ident.get("head"), ident.get("pr")
            if isinstance(head, str) and isinstance(pr, int) and not isinstance(pr, bool):
                ham = card.get("ham")
                ham = ham if isinstance(ham, str) and ham else "?"
                return _ascii("On acceptance: merges %s of %s#%d" % (head[:7], ham, pr))
    except Exception:
        pass
    return EFFECT_RECORDS


def evidence_badge(card):
    """(text, tone) for the arrival card badge, naming whichever proof is missing (pure; never raises on odd input)."""
    q = card.get("qualification") if isinstance(card, dict) else None
    q = q if isinstance(q, dict) else {}
    r = q.get("review")
    verdict = r.get("verdict") if isinstance(r, dict) else None
    verdict = verdict if isinstance(verdict, str) and verdict else None
    ci = bool(q.get("ci"))
    if verdict == "fit" and ci:
        if ci_matches_head(card) is False:
            return ("Reviewed CI is for another head", "warn")
        return ("Reviewed CI passed", "good")
    if verdict is None:
        return ("No review recorded CI passed" if ci else "No review or CI recorded", "warn")
    if ci:
        return ("Review: %s CI passed" % verdict, "warn")
    return ("Review %s no CI recorded" % verdict, "warn")


NOTHING_SELECTED = "Nothing selected. A tick never signs."


def selection_summary(cards, ticked_ids):
    """One plain-ASCII line saying exactly what the ticked arrivals would put in front of the owner (pure; never raises).
    Unknown ids are ignored, duplicate ids count once, a missing Ham is 'Unknown', Hams are listed sorted by name.
    Evidence follows evidence_badge: no review verdict, or a falsy ci, is counted as missing."""
    try:
        ids = set()
        if isinstance(ticked_ids, (list, tuple, set, frozenset)):
            ids = {i for i in ticked_ids if isinstance(i, str)}
        seen, per_ham, no_review, no_ci = set(), {}, 0, 0
        for card in (cards if isinstance(cards, (list, tuple)) else []):
            if not isinstance(card, dict):
                continue
            cid = card.get("id")
            if not isinstance(cid, str) or cid not in ids or cid in seen:
                continue
            seen.add(cid)
            ham = card.get("ham")
            ham = ham.strip() if isinstance(ham, str) else ""
            ham = ham or "Unknown"
            per_ham[ham] = per_ham.get(ham, 0) + 1
            q = card.get("qualification")
            q = q if isinstance(q, dict) else {}
            r = q.get("review")
            verdict = r.get("verdict") if isinstance(r, dict) else None
            if not (isinstance(verdict, str) and verdict):
                no_review += 1
            if not q.get("ci"):
                no_ci += 1
        if not seen:
            return NOTHING_SELECTED
        hams = ", ".join("%s %d" % (h, per_ham[h]) for h in sorted(per_ham))
        text = "%d selected: %s. %d without review, %d without CI. Each still needs your signature." % (len(seen), hams, no_review, no_ci)
        return text.encode("ascii", "replace").decode("ascii")
    except Exception:
        return NOTHING_SELECTED


NO_MEDIA = "No screenshots or recorded demos are attached to this arrival"


def media_caption(card):
    """One plain line saying what visuals are attached (pure; nothing is loaded or decoded)."""
    media = (card or {}).get("media")
    media = [m for m in media if isinstance(m, dict)] if isinstance(media, list) else []
    shots = sum(1 for m in media if m.get("kind") == "screenshot")
    demos = sum(1 for m in media if m.get("kind") == "demo")
    if not shots and not demos:
        return NO_MEDIA
    parts = []
    if shots:
        parts.append("%d screenshot%s" % (shots, "" if shots == 1 else "s"))
    if demos:
        parts.append("%d recorded demo%s" % (demos, "" if demos == 1 else "s"))
    text = ", ".join(parts)
    roles = {m.get("role") for m in media}
    if "before" in roles and "after" in roles:
        text += " (before and after)"
    elif "before" in roles:
        text += " (before)"
    elif "after" in roles:
        text += " (after)"
    return text


_MEDIA_KIND_LABEL = {"screenshot": "Screenshot", "demo": "Recorded demo (recording, not live)"}
_MEDIA_ROLE_LABEL = {"before": "Before", "after": "After"}


def media_lines(card, limit=4):
    """One display line per attached media entry, in order, plus a final '+N more' when truncated (pure).
    '<Screenshot|Recorded demo (recording, not live)> - <Before|After|> - <caption or "no caption">'.
    Non-dict entries and unknown kinds are skipped; a ref is never read, opened or shown."""
    media = card.get("media") if isinstance(card, dict) else None
    if not isinstance(media, list):
        return []
    try:
        limit = max(0, int(limit))
    except (TypeError, ValueError):
        limit = 4
    out = []
    for m in media:
        if not isinstance(m, dict) or m.get("kind") not in _MEDIA_KIND_LABEL:
            continue
        cap = m.get("caption")
        cap = " ".join(cap.split()) if isinstance(cap, str) else ""
        role = m.get("role")
        role = _MEDIA_ROLE_LABEL.get(role, "") if isinstance(role, str) else ""
        line = "%s - %s - %s" % (_MEDIA_KIND_LABEL[m["kind"]], role, cap or "no caption")
        out.append(line.encode("ascii", "replace").decode("ascii"))
    if len(out) > limit:
        out = out[:limit] + ["+%d more" % (len(out) - limit)]
    return out


def card_media_line(card):
    """The one-line media caption an arrival card shows (pure; no media ref is ever opened)."""
    return media_caption(card)


def try_line(card):
    """The stage's 'Try it' sentence (pure). It never claims a live or qualified preview: a recorded demo is marked as a recording."""
    ident = card.get("identity_art") if isinstance(card, dict) else None
    name = (ident.get("display") if isinstance(ident, dict) else None) or "this Ham"
    media = card.get("media") if isinstance(card, dict) else None
    kinds = {m.get("kind") for m in media if isinstance(m, dict)} if isinstance(media, list) else set()
    if "demo" in kinds:
        return ("Try it: no isolated preview is qualified for %s yet. "
                "A recorded demonstration is attached (a recording, not the live product)." % name)
    text = "Try it: no isolated preview is qualified for %s yet. Inspect the reviewed change instead (O)." % name
    if "screenshot" in kinds:
        text += " Screenshots are attached."
    return text


NO_LIMITATIONS = "No known limitations recorded"


def limitation_lines(card, limit=3):
    """Up to ``limit`` cleaned limitation strings plus a final '+N more' when truncated; a truthful placeholder when none are recorded.
    Tolerates a missing card, a missing or non-list 'limitations', and non-string or blank entries (they are skipped)."""
    raw = card.get("limitations") if isinstance(card, dict) else None
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        raw = []
    items = [" ".join(s.split()) for s in raw if isinstance(s, str)]
    items = [s for s in items if s]
    try:
        limit = max(0, int(limit))
    except (TypeError, ValueError):
        limit = 3
    if not items:
        return [NO_LIMITATIONS]
    out = items[:limit]
    if len(items) > limit:
        out.append("+%d more" % (len(items) - limit))
    return out


# --------------------------------------------------------------------------------------------- stage
class ProductStage(Canvas):
    """The hero: one product presented large, on a plinth, with its case and its qualification plaques."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.card = None
        self.now = None
        self.compact = False
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_card(self, card, now=None):
        self.card, self.now = card, now
        self.update()

    def sizeHint(self):
        return QSize(int(self.u(1200)), int(self.u(520)))

    def minimumSizeHint(self):
        return QSize(int(self.u(520)), int(self.u(300)))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        r = QRectF(self.rect())
        self.paint_backdrop(p, r)
        if self.card is None:
            p.end()
            return
        card = self.card
        ident = card.get("identity_art") or {}
        accent = QColor(ident.get("accent") or "#8a8178")
        narrow = r.width() < self.u(900)
        zone = r.width() * (0.30 if not narrow else 0.0)
        pad = self.u(44)
        if not narrow:
            cx, cy = zone * 0.5 + self.u(14), r.height() * 0.42
            rad = min(zone * 0.34, r.height() * 0.25)
            glow = QRadialGradient(QPointF(cx, cy), rad * 2.6)
            glow.setColorAt(0, QColor(accent.red(), accent.green(), accent.blue(), 52))
            glow.setColorAt(1, QColor(0, 0, 0, 0))
            p.fillRect(QRectF(0, 0, zone + pad, r.height()), glow)
            art.plinth(p, QRectF(cx - rad * 1.3, cy + rad * 1.02, rad * 2.6, rad * 0.56), accent)
            art.emblem(p, QPointF(cx, cy), rad, ident)
            y = cy + rad * 1.78
            paint.line(p, cx - rad * 1.3, y, ident.get("display") or "", self.f("kicker"), c("ivory"), rad * 2.6)
            if ident.get("role") and y + self.u(46) < r.height():
                paint.line(p, cx - rad * 1.3, y + self.u(24), ident["role"], self.f("small"), c("dim"), rad * 2.6)
        x = zone + pad
        w = r.width() - x - pad
        y = self.u(48)
        kicker = "New arrival  ·  %s  ·  presented %s" % (ident.get("display") or "Unattributed", paint.ago(card.get("presented_at"), self.now))
        if card.get("lane") == "owner_decision":
            kicker = "Needs your decision  ·  %s" % (ident.get("display") or "")
        paint.line(p, x, y, kicker, self.f("kicker"), c("amber"), w)
        y += self.u(34)
        # fixed bottom band: plaques, then the key hints; the copy above shrinks to fit (never overlaps them)
        plaques_y = r.height() - self.u(170)
        hint_room = r.height() - self.u(40) >= plaques_y + self.u(100)
        if not hint_room:
            plaques_y = r.height() - self.u(110)
        hero = self.f("hero")
        hero_lh = QFontMetricsF(hero).lineSpacing() * 1.04
        title_lines = max(1, min(3, int((plaques_y - y - self.u(60)) / hero_lh)))
        y += paint.text(p, x, y, w, card.get("title"), hero, c("ivory"), max_lines=title_lines, leading=1.04)
        y += self.u(18)
        body_lh = QFontMetricsF(self.f("body")).lineSpacing() * 1.25
        why_lines = min(4, int((plaques_y - y - self.u(24)) / body_lh))
        if why_lines >= 1:
            y += paint.text(p, x, y, min(w, self.u(900)), card.get("why"), self.f("body"), c("ivory2"), max_lines=why_lines, leading=1.25)
        y += self.u(16)
        lim = limitation_lines(card)
        lim_lh = self.u(20)
        lim_y = plaques_y - self.u(12) - len(lim) * lim_lh
        if y + self.u(30) < plaques_y:
            # the commissioning viewport, stated truthfully: no isolated preview is qualified yet (charter #249 slice 3)
            p.setPen(QPen(c("line2"), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(x, y + self.u(10)), QPointF(x + self.u(18), y + self.u(10)))
            paint.line(p, x + self.u(28), y, try_line(card), self.f("small"), c("dim"), w - self.u(28))
            y += self.u(26)
            if y + self.u(30) < plaques_y:
                paint.line(p, x + self.u(28), y, media_caption(card), self.f("small"), c("dim"), w - self.u(28))
                # per-media lines hang below the caption without moving y: each is painted only while the
                # limitations block below still has the room it had before (same check as that block)
                for i, mtext in enumerate(media_lines(card)):
                    my = y + (i + 1) * self.u(20)
                    if my + self.u(40) >= lim_y:
                        break
                    paint.line(p, x + self.u(28), my, mtext, self.f("small"), c("dim"), w - self.u(28))
        if y + self.u(40) < lim_y:      # only when there is vertical room, like the 'Try it' line
            for i, text in enumerate(lim):
                paint.line(p, x, lim_y + i * lim_lh, ("Limitation: " if text != NO_LIMITATIONS and not text.startswith("+") else "") + text,
                           self.f("small"), c("dim"), w)
        self.paint_plaques(p, x, plaques_y, w, card)
        if hint_room:
            paint.line(p, x, r.height() - self.u(40), "Enter  inspect      A  accept      R  return for work      D  defer      ←  →  browse",
                       self.f("small"), c("faint"), w)
        p.end()

    def paint_backdrop(self, p, r):
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, c("rosewood"))
        g.setColorAt(0.45, c("graphite2"))
        g.setColorAt(1, c("graphite"))
        p.fillRect(r, g)
        art.survey_lines(p, QRectF(r.left(), r.top(), r.width(), r.height() - 1), c("line", 0.55), self.u(14))
        p.setPen(QPen(c("line"), 1))
        p.drawLine(r.bottomLeft(), r.bottomRight())

    def paint_plaques(self, p, x, y, w, card):
        items = evidence_lines(card)
        gap = self.u(18)
        pw = (w - gap * (len(items) - 1)) / len(items)
        for i, (label, value, tone) in enumerate(items):
            px = x + i * (pw + gap)
            rect = QRectF(px, y, pw, self.u(92))
            art.brushed(p, rect, base="panel", seed=i + 3, strength=0.035, radius=self.u(3))
            p.setPen(QPen(c("line2"), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect, self.u(3), self.u(3))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(TONE[tone]))
            p.drawEllipse(QPointF(px + self.u(20), y + self.u(26)), self.u(4), self.u(4))
            paint.line(p, px + self.u(34), y + self.u(17), label, self.f("label"), c("dim"), pw - self.u(44))
            paint.text(p, px + self.u(20), y + self.u(42), pw - self.u(36), value, self.f("card"), c("ivory"), max_lines=2)


# ---------------------------------------------------------------------------------------------- cards
class ArrivalCard(Canvas):
    activated = Signal(str)
    focused = Signal(str)

    def __init__(self, card, parent=None):
        super().__init__(parent)
        self.card = card
        self.selected = False
        self.ordinal = ""
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("%s: %s" % (card.get("ham") or "", card.get("title") or ""))

    def sizeHint(self):
        return QSize(int(self.u(300)), int(self.u(178)))

    def minimumSizeHint(self):
        return self.sizeHint()

    def set_selected(self, on):
        self.selected = on
        self.update()

    def mousePressEvent(self, e):
        self.setFocus()
        self.focused.emit(self.card["id"])

    def mouseDoubleClickEvent(self, e):
        self.activated.emit(self.card["id"])

    def focusInEvent(self, e):
        self.focused.emit(self.card["id"])
        super().focusInEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, self.u(6), -1, -1)
        if self.selected:
            r = r.translated(0, -self.u(5))
        art.brushed(p, r, base="panel2" if self.selected else "panel", seed=hash(self.card["id"]) % 50, strength=0.03, radius=self.u(4))
        ident = self.card.get("identity_art") or {}
        accent = QColor(ident.get("accent") or "#8a8178")
        p.setPen(QPen(c("amber") if self.selected else c("line2"), self.u(1.5) if self.selected else 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, self.u(4), self.u(4))
        p.setPen(QPen(accent, self.u(3)))
        p.drawLine(QPointF(r.left() + self.u(4), r.top() + 1), QPointF(r.left() + self.u(60), r.top() + 1))
        rad = self.u(24)
        art.emblem(p, QPointF(r.left() + self.u(18) + rad, r.top() + self.u(18) + rad), rad, ident, lit=self.selected)
        tx = r.left() + self.u(30) + rad * 2
        paint.line(p, tx, r.top() + self.u(22), ident.get("display") or "", self.f("label"), c("ivory2"), r.right() - tx - self.u(76))
        if self.ordinal:
            paint.line(p, r.right() - self.u(64), r.top() + self.u(20), self.ordinal, self.f("mono"), c("faint"), self.u(56))
        badge, tone = evidence_badge(self.card)
        paint.line(p, tx, r.top() + self.u(42), badge, self.f("small"),
                   c("good") if tone == "good" else c("warn"), r.right() - tx - self.u(12))
        paint.text(p, r.left() + self.u(18), r.top() + self.u(82), r.width() - self.u(36), self.card.get("title"), self.f("card"),
                   c("ivory") if self.selected else c("ivory2"), max_lines=2, leading=1.1)
        paint.line(p, r.left() + self.u(18), r.bottom() - self.u(26), card_media_line(self.card), self.f("small"), c("dim"),
                   r.width() - self.u(36))
        if self.hasFocus():
            p.setPen(QPen(c("amber", 0.5), 1, Qt.PenStyle.DashLine))
            p.drawRoundedRect(r.adjusted(3, 3, -3, -3), self.u(3), self.u(3))
        p.end()


class Shelf(QScrollArea):
    """A horizontal row of arrival cards."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.inner = QWidget()
        self.row = QHBoxLayout(self.inner)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.setWidget(self.inner)
        self.cards = []
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def set_cards(self, widgets, scale):
        """Lay out ``widgets``; only cards that are being REPLACED are deleted. A rescale passes the current cards back in, and deleting
        those (the original behaviour) left the shelf holding dead widgets: every later refresh then crashed and the bay stopped updating."""
        gone = [w for w in self.cards if not any(w is k for k in widgets)]
        for w in gone:          # silence them ALL first: hiding a focused card hands focus to the next old card, whose focusInEvent would
            w.blockSignals(True)    # re-select it, cascading the owner's selection onto the last card on every refresh
        for w in gone:
            w.setParent(None)
            w.deleteLater()
        while self.row.count():
            self.row.takeAt(0)
        self.cards = widgets
        self.row.setSpacing(int(18 * scale))
        for i, w in enumerate(widgets):
            w.ordinal = "%02d/%02d" % (i + 1, len(widgets))
            w.set_scale(scale)
            self.row.addWidget(w)
        self.row.addStretch(1)
        self.setFixedHeight(int(196 * scale) + 14)


# --------------------------------------------------------------------------------------------- states
def state_copy(mode):
    """(tone, head, body) for a state-plate mode; unknown modes fall back to the unreadable copy. Pure: no painting."""
    return StatePlate.COPY.get(mode, StatePlate.COPY["unreadable"])


CAUTION_TAIL = " The Observatory also lists items hamBay does not see: refresh before treating everything as decided."


def attention_body(attention, caution):
    """The empty plate's body when the session needs the owner; the Observatory disagreement is never dropped (review M1). Pure."""
    return (attention or {}).get("body", "") + (CAUTION_TAIL if caution else "")


class StatePlate(Canvas):
    """Full-bleed state: unreadable, unavailable, stale or empty. Never ambiguous."""

    COPY = {
        "unreadable": ("bad", "The inbox could not be read", "hamBay cannot tell what is waiting for you, so it shows nothing rather than "
                       "an empty bay. hamLife's inbox is the only source of truth."),
        "unavailable": ("bad", "hamLife is not reachable from here", "hamBay reads the owner inbox from the hamLife pilot checkout on this "
                        "machine. It was not found, so nothing can be shown."),
        "stale": ("warn", "The inbox read is out of date", "The last good read of hamLife's inbox is over an hour old. hamBay will not "
                  "show it as current. Press F5 to try again."),
        "loading": ("info", "Reading hamLife's inbox", "One moment."),
        "empty": ("good", "Nothing new in the bay", "Every finished capability has been decided. The factory is still at work; new arrivals "
                  "appear here once they are independently reviewed and pass CI."),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mode, self.detail, self.extra, self.caution, self.attention = "empty", None, None, False, None

    def set_state(self, mode, detail=None, extra=None, caution=False, attention=None):
        """``attention`` (``session.attention``) turns an empty bay into a warning that names what the session still asks of you."""
        self.mode, self.detail, self.extra, self.caution = mode, detail, extra, caution
        self.attention = attention if mode == "empty" else None
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, c("graphite2"))
        g.setColorAt(1, c("graphite"))
        p.fillRect(r, g)
        tone, head, body = state_copy(self.mode)
        if self.mode == "empty" and self.caution:
            tone, head, body = ("warn", "Nothing new in hamLife's inbox", "hamLife's inbox has nothing awaiting you, but the Observatory "
                                "lists items that hamBay does not see. Refresh before treating everything as decided.")
        if self.mode == "empty" and self.attention:
            tone, head = "warn", self.attention["head"]
            body = attention_body(self.attention, self.caution)
        rad = min(r.height() * (0.11 if self.attention else 0.16), self.u(90))
        cx = r.width() * 0.5
        cy = r.height() * (0.2 if self.attention else 0.32)
        art.insignia(p, QPointF(cx, cy), rad) if self.mode == "empty" else self.paint_fault(p, QPointF(cx, cy), rad)
        w = min(r.width() - self.u(80), self.u(760))
        x = cx - w / 2
        y = cy + rad * 1.5
        kicker = {"bad": "Inbox unavailable", "good": "All decided", "warn": "Check before relying on this"}.get(tone, "")
        if self.mode == "empty" and self.attention:
            kicker = "Needs you"
        if self.mode == "stale" and tone == "warn":
            kicker = "Out of date"
        paint.line(p, x, y, kicker, self.f("kicker"), QColor(TONE[tone]), w)
        y += self.u(30)
        y += paint.text(p, x, y, w, head, self.f("title"), c("ivory"), max_lines=2)
        y += self.u(12)
        y += paint.text(p, x, y, w, body, self.f("body"), c("ivory2"), leading=1.3)
        y += self.paint_rows(p, x, y, w, r.height())
        if self.detail:
            y += self.u(16)
            y += paint.text(p, x, y, w, "Reason: %s" % self.detail, self.f("mono"), c("dim"), max_lines=3, leading=1.3)
        if self.extra:
            y += self.u(16)
            paint.text(p, x, y, w, self.extra, self.f("small"), c("dim"), leading=1.3)
        p.end()

    def fit_rows(self, top, width, height):
        """The attention rows that fit between ``top`` and the bottom (leaving room for the extra line); a cut ends with "and N more"
        so it is visible, never painted off the widget (review M2)."""
        rows = list((self.attention or {}).get("rows") or ())
        if not rows:
            return []
        font, gap = self.f("small"), self.u(8)
        limit = height - self.u(16) - (self.u(16) + paint.measure(self.extra, font, width, leading=1.3) if self.extra else 0)
        n = len(rows) - (1 if rows[-1].startswith("and ") and rows[-1].endswith(" more") else 0)
        total = n + (int(rows[-1].split()[1]) if n < len(rows) else 0)
        step = lambda t: gap + paint.measure("\u2022 " + t, font, width, max_lines=2, leading=1.3)   # noqa: E731
        fitted, y = [], top
        for i, row in enumerate(rows[:n]):
            if y + step(row) > limit:
                break
            fitted.append(row)
            y += step(row)
        if len(fitted) < total:
            more = "and %d more" % (total - len(fitted))
            while fitted and y + step(more) > limit:
                y -= step(fitted.pop())
                more = "and %d more" % (total - len(fitted))
            if not fitted and top + step(more) > limit:
                return []                         # below the minimum window size: nothing rather than paint off the widget
            fitted.append(more)
        return fitted

    def paint_rows(self, p, x, y, w, height):
        used = 0.0
        for row in self.fit_rows(y, w, height):
            used += self.u(8)
            used += paint.text(p, x, y + used, w, "\u2022 " + row, self.f("small"), c("ivory2"), max_lines=2, leading=1.3)
        return used

    def paint_fault(self, p, center, rad):
        p.save()
        p.setPen(QPen(c("bad"), self.u(3)))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(art.toothed_ring(center.x(), center.y(), rad, rad * 0.8, 12, 0.08))
        p.drawLine(QPointF(center.x(), center.y() - rad * 0.35), QPointF(center.x(), center.y() + rad * 0.1))
        p.setBrush(c("bad"))
        p.drawEllipse(QPointF(center.x(), center.y() + rad * 0.3), self.u(4), self.u(4))
        p.restore()


# ----------------------------------------------------------------------------------------- collection
ACCEPT_WORD = {"signed": ("good", "Accepted · your signature"), "delegated": ("info", "Accepted · delegated routine policy"),
               "claimed": ("warn", "Accepted · claimed, signature not verified"), None: ("info", "Integrated by hamLife"),
               # owner-merged direct engineering: shown in the collection, never as an acceptance (charter X2)
               "direct": ("info", "Direct (owner-merged) · not a signed acceptance")}
IN_USE_TONE = {"in_use": "good", "merged_not_in_use": "warn", "unknown": "info"}


def merge_word(row):
    if row.get("kind") == "direct":
        return "good", "Merged by you"
    if row.get("merged") is True:
        return "good", "Merged" + (" · reviewed head" if row.get("head") else "")
    if row.get("merged") is False:
        return "warn", "Merge pending · hamLife merges at its next tick"
    return "info", "Merge · not recorded"


def in_use_word(row):
    use = row.get("in_use") or {"state": "unknown", "label": "In use · unknown"}
    return IN_USE_TONE.get(use.get("state"), "info"), use.get("label") or "In use · unknown"


def row_summary(row):
    """One truthful line from a collection row's recorded fields only: date - merge - in use. Never raises."""
    if not isinstance(row, dict):
        return "No record"
    try:
        at = row.get("at")
        date = paint.day(at) if at else "Date not recorded"
    except (TypeError, ValueError, OverflowError, OSError):
        date = "Date not recorded"
    parts = [date]
    if row.get("kind") == "direct" or row.get("accepted") == "direct":
        parts.append("Direct (owner-merged)")
    parts.append(merge_word(row)[1])
    parts.append(in_use_word(row)[1])
    return " - ".join(parts)


def collection_rows(cat):
    """Signed (and delegated) capabilities and owner-merged direct changes, newest first. Direct rows keep their own label."""
    cat = cat or {}
    return sorted(list(cat.get("collection") or []) + list(cat.get("direct") or []), key=lambda r: (-(r["at"] or 0), str(r["id"])))


BRIEFING_UNAVAILABLE = "Briefing unavailable: the inbox was not read"
BRIEFING_STALE = "Briefing may be out of date: the inbox read is over an hour old. Press F5 to refresh."


def _num(v):
    """A finite real number or None (bools and non-numbers are not epochs)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return v if v == v and v not in (float("inf"), float("-inf")) else None


_HELD_CATEGORIES = (
    ("verification not proven", ("verification unknown", "verification is for another head", "not verified")),
    ("mergeability not observed", ("mergeability not observed",)),
    ("not mergeable", ("GitHub reports it not mergeable", "not mergeable")),
)


def _no_candidate(card):
    """True for a card with no code candidate: a physical_qualification reason, or lane owner_decision with no int identity.pr
    (bool excluded). Same rule as summary.has_no_candidate, which views cannot import."""
    if not isinstance(card, dict):
        return False
    if card.get("reason") == "physical_qualification":
        return True
    ident = card.get("identity") if isinstance(card.get("identity"), dict) else {}
    pr = ident.get("pr")
    return card.get("lane") == "owner_decision" and (isinstance(pr, bool) or not isinstance(pr, int))


def _held_lines(arrivals):
    """Briefing lines for held arrivals: a total, then a count per reason category (fixed order). Empty when none are held."""
    total, held, evidence = 0, 0, 0
    counts = [0] * len(_HELD_CATEGORIES)
    for card in arrivals:
        if not isinstance(card, dict):
            continue
        total += 1
        if _no_candidate(card):
            evidence += 1
            continue
        reasons = [r for r in batchdesk.holds(card) if isinstance(r, str)]
        if not reasons:
            continue
        held += 1
        for i, (_, prefixes) in enumerate(_HELD_CATEGORIES):
            if any(r.startswith(p) for r in reasons for p in prefixes):
                counts[i] += 1
    if not held and not evidence:
        return []
    lines = ["%d arrival%s awaiting you, %d held" % (total, "" if total == 1 else "s", held)]
    for (name, _), n in zip(_HELD_CATEGORIES, counts):
        if n:
            lines.append("%s: %d" % (name, n))
    if evidence:
        lines.append("%d need your physical evidence, not a code review" % evidence)
    return lines


def _physical_qualification_count(arrivals):
    """Count dict arrival rows whose reason is 'physical_qualification' (non-dict rows are skipped)."""
    if not isinstance(arrivals, list):
        return 0
    return sum(1 for r in arrivals if isinstance(r, dict) and r.get("reason") == "physical_qualification")


def briefing_lines(cat, last_visit, now=None):
    """Plain-ASCII morning briefing lines (pure; never raises). ``now`` is accepted for symmetry and is not needed."""
    try:
        if not isinstance(cat, dict) or cat.get("state") == "unavailable":
            return [BRIEFING_UNAVAILABLE]
        if cat.get("state") == "stale":
            return [BRIEFING_STALE]

        def rows(key):
            v = cat.get(key)
            return [r for r in v if isinstance(r, dict)] if isinstance(v, list) else []

        last = _num(last_visit)
        out = []
        if last is None:
            out.append("First visit: nothing to compare against")
        else:
            new = sum(1 for r in rows("arrivals") if _num(r.get("presented_at")) is not None and r["presented_at"] > last)
            out.append("%d new since your last visit" % new)
        out.extend(_held_lines(rows("arrivals")))
        physical = _physical_qualification_count(rows("arrivals"))
        if physical > 0:
            out.append("%d awaiting your physical qualification" % physical)

        def state(r):
            use = r.get("in_use")
            return use.get("state") if isinstance(use, dict) else None

        coll = rows("collection") + rows("direct")
        in_use = sum(1 for r in coll if state(r) == "in_use")
        waiting = sum(1 for r in coll if state(r) == "merged_not_in_use")
        returned = len(rows("returned"))
        deferred = rows("deferred")
        if last is not None:
            added = sum(1 for r in coll if _num(r.get("at")) is not None and r["at"] > last)
            if added > 0:
                out.append("%d added to My Collection since your last visit" % added)
        if in_use:
            out.append("%d accepted capabilities in use now" % in_use)
        if waiting:
            out.append("%d merged, not yet in use" % waiting)
        ph = catalog.phases(coll)
        if ph["awaiting_integration"]:
            out.append("%d accepted, awaiting merge" % len(ph["awaiting_integration"]))
        if ph["delegated"]:
            out.append("%d delivered under delegated authority" % len(ph["delegated"]))
        if returned:
            out.append("%d returned for work" % returned)
        if deferred:
            line = "%d deferred" % len(deferred)
            untils = sorted(str(r["until"]) for r in deferred if r.get("until"))
            if untils:
                line += " (earliest until %s)" % untils[0]
            out.append(line)
        return [ln.encode("ascii", "replace").decode("ascii") for ln in out]
    except Exception:
        return [BRIEFING_UNAVAILABLE]


def phase_line(rows):
    """Pure phase-count sentence for the collection (implemented in catalog so it is testable without Qt)."""
    return catalog.phase_line(rows)


class CollectionCanvas(Canvas):
    """Accepted history: Ham display cases, newest first, each row saying accepted / merged / installed truthfully."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cat = None
        self.grouping = "ham"
        self.rows_at = []
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_catalogue(self, cat, grouping="ham"):
        self.cat, self.grouping = cat, grouping
        self.setFixedHeight(int(self.layout_height()))
        self.update()

    def groups(self):
        rows = collection_rows(self.cat)
        if self.grouping == "time":
            months = {}
            for r in rows:
                months.setdefault(paint.day(r["at"])[3:] if r["at"] else "Date not recorded", []).append(r)
            return [(k, v, None) for k, v in months.items()]
        return [(k, v, k) for k, v in catalog.by_ham(rows)]

    def waiting(self):
        cat = self.cat or {}
        return [(r, "Returned for work", r.get("feedback")) for r in cat.get("returned") or []] + \
               [(r, "Deferred until %s" % (r.get("until") or "?"), None) for r in cat.get("deferred") or []]

    def layout_height(self):
        h = self.u(150)
        if self.waiting():
            h += self.u(70) + len(self.waiting()) * self.u(64)
        for _, rows, _ in self.groups():
            h += self.u(110) + len(rows) * self.u(58)
        return h + self.u(60)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        p.fillRect(r, c("graphite"))
        pad = self.u(56)
        w = min(r.width() - pad * 2, self.u(1500))
        x = (r.width() - w) / 2
        y = self.u(44)
        cat = self.cat or {}
        caps, direct = cat.get("collection") or [], cat.get("direct") or []
        paint.line(p, x, y, "My collection", self.f("kicker"), c("amber"))
        y += self.u(30)
        signed = sum(1 for r_ in caps if r_["accepted"] == "signed")
        merged = sum(1 for r_ in caps if r_["merged"] is True)
        head = "%d capabilities accepted, %d merged" % (signed, merged)
        if direct:
            head += " · %d direct changes you merged" % len(direct)
        paint.line(p, x, y, head, self.f("title"), c("ivory"), w)
        y += self.u(46)
        paint.text(p, x, y, w, "%s. hamLife judges this from the Helix revision's "
                   "vendored pins and the dev checkouts; direct changes are labelled and are never signed acceptances."
                   % phase_line(list(caps) + list(direct)), self.f("small"), c("dim"), leading=1.3)
        y = self.u(150)
        self.rows_at = []
        waiting = self.waiting()
        if waiting:
            paint.line(p, x, y, "With the factory", self.f("label"), c("dim"))
            paint.rule(p, x, x + w, y + self.u(24))
            y += self.u(40)
            for row, status, note in waiting:
                ident = row.get("identity_art") or {}
                art.emblem(p, QPointF(x + self.u(18), y + self.u(20)), self.u(17), ident, lit=False)
                paint.line(p, x + self.u(50), y + self.u(4), row.get("title") or row["id"], self.f("card"), c("ivory"), w * 0.6)
                paint.line(p, x + self.u(50), y + self.u(30), status + (": “%s”" % note if note else ""), self.f("small"), c("warn"), w - self.u(60))
                y += self.u(64)
            y += self.u(30)
        for title, items, ham in self.groups():
            ident = items[0] and (catalog.hams.identity(ham) if ham else None)
            if ident:
                art.emblem(p, QPointF(x + self.u(26), y + self.u(30)), self.u(26), ident)
                paint.line(p, x + self.u(68), y + self.u(10), ident["display"], self.f("title"), c("ivory"), w * 0.5)
                if ident.get("role"):
                    paint.line(p, x + self.u(68), y + self.u(52), ident["role"], self.f("small"), c("dim"), w * 0.6)
            else:
                paint.line(p, x, y + self.u(18), title, self.f("title"), c("ivory"), w)
            y += self.u(84)
            paint.rule(p, x, x + w, y)
            y += self.u(14)
            for row in items:
                self.paint_row(p, x, y, w, row, show_ham=ham is None)
                self.rows_at.append((QRectF(x, y, w, self.u(52)), row))
                y += self.u(58)
            y += self.u(12)
        p.end()

    def paint_row(self, p, x, y, w, row, show_ham):
        date_w = self.u(120)
        paint.line(p, x, y + self.u(4), paint.day(row["at"]), self.f("mono"), c("dim"), date_w)
        tx = x + date_w
        title = row["title"] if not show_ham else "%s  ·  %s" % (row["ham"], row["title"])
        paint.line(p, tx, y + self.u(2), title, self.f("card"), c("ivory"), w * 0.62 - date_w - self.u(24))
        tone, label = in_use_word(row)       # the in-use line sits under the title: it carries the owner's next step when there is one
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(TONE[tone]))
        p.drawEllipse(QPointF(tx + self.u(3), y + self.u(35)), self.u(3), self.u(3))
        paint.line(p, tx + self.u(13), y + self.u(27), label, self.f("small"), c("ivory2"), w * 0.62 - date_w - self.u(37))
        sx = x + w * 0.62
        for tone, label in (ACCEPT_WORD.get(row["accepted"], ACCEPT_WORD[None]), merge_word(row)):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(TONE[tone]))
            p.drawEllipse(QPointF(sx, y + self.u(11)), self.u(3), self.u(3))
            sx += self.u(10) + paint.line(p, sx + self.u(10), y + self.u(3), label, self.f("small"), c("ivory2"), w * 0.3) + self.u(26)
            if sx > x + w - self.u(60):
                break
        paint.rule(p, tx, x + w, y + self.u(48), "graphite2")

    def row_text(self, row):
        """The row's one-line summary (no tooltip hook exists yet, so nothing else is wired to it)."""
        return row_summary(row)

    def row_at(self, pos):
        for rect, row in self.rows_at:
            if rect.contains(QPointF(pos)):
                return row
        return None


# ------------------------------------------------------------------------------------------- masthead
class Masthead(Canvas):
    """Insignia, wordmark and the truth line (where the data came from, when, and whether the Observatory agrees)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.status = []   # [(tone, text)]
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_status(self, status):
        self.status = status
        self.update()

    def sizeHint(self):
        return QSize(int(self.u(1200)), int(self.u(84)))

    def set_scale(self, scale):
        super().set_scale(scale)
        self.setFixedHeight(int(self.u(84)))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        p.fillRect(r, c("void"))
        pad = self.u(40)
        rad = self.u(29)
        art.insignia(p, QPointF(pad + rad, r.height() / 2), rad)
        x = pad + rad * 2 + self.u(18)
        x += paint.line(p, x, r.height() / 2 - self.u(20), "hamBay", self.f("wordmark"), c("ivory"))
        paint.line(p, pad + rad * 2 + self.u(18), r.height() / 2 + self.u(8), "The Acceptance Bay  ·  aboard Bagger 388", self.f("label"), c("dim"))
        sx = r.width() - pad
        for tone, label in reversed(self.status):
            fm_w = QFontMetricsF(self.f("small")).horizontalAdvance(label)
            sx -= fm_w
            paint.line(p, sx, r.height() / 2 - self.u(9), label, self.f("small"), c("ivory2"))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(TONE.get(tone, TONE["info"])))
            p.drawEllipse(QPointF(sx - self.u(10), r.height() / 2), self.u(3.5), self.u(3.5))
            sx -= self.u(34)
        art.slashes(p, QRectF(0, r.height() - self.u(3), self.u(60), self.u(3)))
        p.setPen(QPen(c("line"), 1))
        p.drawLine(r.bottomLeft(), r.bottomRight())
        p.end()
