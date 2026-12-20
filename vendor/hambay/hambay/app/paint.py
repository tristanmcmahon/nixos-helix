"""Text and time helpers shared by the painted views."""
from __future__ import annotations

import time
from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFontMetricsF, QPen

from .theme import c


def wrap(text, font, width, max_lines=None):
    """Greedy word wrap with an elided last line."""
    fm = QFontMetricsF(font)
    words, lines, cur = (text or "").split(), [], ""
    for w in words:
        trial = (cur + " " + w) if cur else w
        if fm.horizontalAdvance(trial) <= width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if max_lines and len(lines) > max_lines:
        rest = " ".join(lines[max_lines - 1:])
        lines = lines[:max_lines - 1] + [fm.elidedText(rest, Qt.TextElideMode.ElideRight, width)]
    return lines


def text(p, x, y, width, value, font, color, max_lines=None, leading=1.0):
    """Draw wrapped text with its top at y; returns the height used."""
    if not value:
        return 0.0
    fm = QFontMetricsF(font)
    p.setFont(font)
    p.setPen(QPen(color))
    step = fm.lineSpacing() * leading
    lines = wrap(value, font, width, max_lines)
    for i, line in enumerate(lines):
        p.drawText(QPointF(x, y + fm.ascent() + i * step), line)
    return step * len(lines)


def measure(value, font, width, max_lines=None, leading=1.0):
    if not value:
        return 0.0
    return QFontMetricsF(font).lineSpacing() * leading * len(wrap(value, font, width, max_lines))


def line(p, x, y, value, font, color, max_width=None):
    """One line at baseline-top y (elided to max_width); returns its advance."""
    fm = QFontMetricsF(font)
    if max_width:
        value = fm.elidedText(value, Qt.TextElideMode.ElideRight, max_width)
    p.setFont(font)
    p.setPen(QPen(color))
    p.drawText(QPointF(x, y + fm.ascent()), value)
    return fm.horizontalAdvance(value)


def rule(p, x0, x1, y, color="line", width=1.0):
    p.setPen(QPen(c(color), width))
    p.drawLine(QPointF(x0, y), QPointF(x1, y))


def chip(p, x, y, label, font, fg, border=None, fill=None, pad=6.0):
    """A small engraved tag; returns its width."""
    fm = QFontMetricsF(font)
    w = fm.horizontalAdvance(label) + pad * 2
    h = fm.height() + pad * 0.9
    r = QRectF(x, y, w, h)
    p.setPen(QPen(border or fg, 1))
    p.setBrush(fill or Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(r, 2, 2)
    p.setFont(font)
    p.setPen(QPen(fg))
    p.drawText(r, Qt.AlignmentFlag.AlignCenter, label)
    return w


def ago(epoch, now=None):
    if epoch is None:
        return "time not recorded"
    s = max(0, int((time.time() if now is None else now) - epoch))
    if s < 90:
        return "just now"
    if s < 3600:
        return "%d min ago" % (s // 60)
    if s < 172800:
        return "%d h ago" % (s // 3600)
    return "%d days ago" % (s // 86400)


def when(epoch):
    """Local wall time (the desktop's zone, Pacific/Auckland on Helix)."""
    if epoch is None:
        return "not recorded"
    return datetime.fromtimestamp(epoch).astimezone().strftime("%a %d %b %Y, %H:%M %Z")


def day(epoch):
    if epoch is None:
        return "date not recorded"
    return datetime.fromtimestamp(epoch).astimezone().strftime("%d %b %Y")
