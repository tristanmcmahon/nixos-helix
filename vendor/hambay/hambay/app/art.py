"""Vector identity art for hamBay: Ham emblems, brushed-metal plates and the Cog-and-Hog mark.

Everything is drawn with QPainter paths from code, so it is original, resolution-independent and
consistent at any window size. Emblems depict a Ham's identity; they are never screenshots of
functionality.
"""
from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QLinearGradient, QPainter, QPainterPath, QPen,
                           QRadialGradient)

from .theme import c


def _pen(color, width, cap=Qt.PenCapStyle.RoundCap):
    p = QPen(color, width)
    p.setCapStyle(cap)
    p.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return p


def toothed_ring(cx, cy, r_out, r_in, teeth, skew=0.0):
    """Saw-cog outline: ``teeth`` raked teeth between r_in and r_out (raked by ``skew`` of a pitch)."""
    path = QPainterPath()
    pitch = 2 * math.pi / teeth
    for i in range(teeth):
        a0 = i * pitch
        pts = [(r_in, a0), (r_out, a0 + pitch * (0.32 + skew)), (r_out * 0.97, a0 + pitch * (0.55 + skew)), (r_in, a0 + pitch * 0.78)]
        for j, (r, a) in enumerate(pts):
            pt = QPointF(cx + r * math.cos(a), cy + r * math.sin(a))
            if i == 0 and j == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
    path.closeSubpath()
    return path


def brushed(p, rect, base="panel", seed=7, strength=0.05, radius=0.0):
    """A brushed gunmetal surface: vertical gradient plus fine horizontal grain."""
    p.save()
    if radius:
        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        p.setClipPath(clip)
    g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    g.setColorAt(0, c(base).lighter(118))
    g.setColorAt(0.55, c(base))
    g.setColorAt(1, c(base).darker(125))
    p.fillRect(rect, g)
    rnd = random.Random(seed)
    y = rect.top()
    while y < rect.bottom():
        a = rnd.random() * strength
        p.setPen(QPen(QColor(255, 255, 255, int(255 * a)) if rnd.random() > 0.5 else QColor(0, 0, 0, int(255 * a * 1.4)), 1))
        x0 = rect.left() + rnd.random() * rect.width() * 0.3
        p.drawLine(QPointF(x0, y), QPointF(x0 + rect.width() * (0.4 + rnd.random() * 0.6), y))
        y += 1.0 + rnd.random() * 2.2
    p.restore()


def rivet(p, x, y, r):
    g = QRadialGradient(QPointF(x - r * 0.35, y - r * 0.35), r * 1.4)
    g.setColorAt(0, c("ivory"))
    g.setColorAt(0.6, c("ivory2"))
    g.setColorAt(1, c("gunmetal"))
    p.setPen(QPen(c("void"), max(1.0, r * 0.25)))
    p.setBrush(g)
    p.drawEllipse(QPointF(x, y), r, r)


def slashes(p, rect, color=None, count=3):
    """The three raked crimson bars of the Bagger 388 mark."""
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color or c("crimson"))
    w = rect.width() / (count * 1.55)
    for i in range(count):
        x = rect.left() + i * w * 1.55
        path = QPainterPath()
        path.moveTo(x + w * 0.9, rect.top())
        path.lineTo(x + w * 1.9, rect.top())
        path.lineTo(x + w, rect.bottom())
        path.lineTo(x, rect.bottom())
        path.closeSubpath()
        p.drawPath(path)
    p.restore()


# ---------------------------------------------------------------------------------------------- glyphs
# Each glyph draws in a unit box (-1..1) scaled by ``s`` around (0, 0) with the current pen/brush.

def _glyph(p, kind, s, ink, accent):
    stroke = _pen(ink, max(1.2, s * 0.085))
    thin = _pen(ink, max(1.0, s * 0.05))
    p.setPen(stroke)
    p.setBrush(Qt.BrushStyle.NoBrush)
    P = lambda x, y: QPointF(x * s, y * s)  # noqa: E731
    if kind == "cog":
        p.drawPath(toothed_ring(0, 0, s * 0.78, s * 0.6, 10))
        p.drawEllipse(P(0, 0), s * 0.26, s * 0.26)
    elif kind == "bay":
        p.drawRoundedRect(QRectF(P(-0.78, -0.62), P(0.78, 0.66)), s * 0.06, s * 0.06)
        p.drawLine(P(-0.78, -0.36), P(0.78, -0.36))
        p.setPen(thin)
        for i in range(4):
            y = -0.2 + i * 0.2
            p.drawLine(P(-0.62, y), P(-0.06, y))
            p.drawLine(P(0.06, y), P(0.62, y))
        p.setPen(_pen(accent, max(1.2, s * 0.09)))
        p.drawLine(P(-0.3, -0.5), P(0, -0.62 + 0.04))
        p.drawLine(P(0, -0.58), P(0.3, -0.5))
    elif kind == "cartridge":
        path = QPainterPath()
        path.moveTo(P(-0.6, -0.78)); path.lineTo(P(0.6, -0.78)); path.lineTo(P(0.6, 0.5)); path.lineTo(P(0.45, 0.78))  # noqa: E702
        path.lineTo(P(-0.45, 0.78)); path.lineTo(P(-0.6, 0.5)); path.closeSubpath()  # noqa: E702
        p.drawPath(path)
        p.setPen(thin)
        p.drawRect(QRectF(P(-0.4, -0.56), P(0.4, 0.12)))
        for i in range(6):
            x = -0.36 + i * 0.144
            p.drawLine(P(x, 0.5), P(x, 0.66))
        p.setPen(_pen(accent, max(1.2, s * 0.07)))
        p.drawLine(P(-0.26, -0.3), P(0.26, -0.3))
        p.drawLine(P(-0.26, -0.12), P(0.1, -0.12))
    elif kind == "joystick":
        p.drawRoundedRect(QRectF(P(-0.7, 0.36), P(0.7, 0.7)), s * 0.08, s * 0.08)
        p.drawLine(P(0, 0.36), P(0, -0.3))
        p.setBrush(accent)
        p.drawEllipse(P(0, -0.48), s * 0.24, s * 0.24)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(P(0.42, 0.18), s * 0.1, s * 0.1)
    elif kind == "disc":
        p.drawEllipse(P(0, 0), s * 0.78, s * 0.78)
        p.setPen(thin)
        for r in (0.62, 0.5, 0.4):
            p.drawEllipse(P(0, 0), s * r, s * r)
        p.setBrush(accent)
        p.setPen(stroke)
        p.drawEllipse(P(0, 0), s * 0.2, s * 0.2)
        p.setBrush(ink)
        p.drawEllipse(P(0, 0), s * 0.05, s * 0.05)
    elif kind == "valve":
        p.drawEllipse(P(0, 0), s * 0.7, s * 0.7)
        for i in range(5):
            a = i * 2 * math.pi / 5 - math.pi / 2
            p.drawLine(P(0.14 * math.cos(a), 0.14 * math.sin(a)), P(0.7 * math.cos(a), 0.7 * math.sin(a)))
        p.setBrush(accent)
        p.drawEllipse(P(0, 0), s * 0.15, s * 0.15)
    elif kind == "terminal":
        p.drawRoundedRect(QRectF(P(-0.8, -0.6), P(0.8, 0.6)), s * 0.1, s * 0.1)
        p.drawLine(P(-0.8, -0.36), P(0.8, -0.36))
        p.setPen(_pen(accent, max(1.2, s * 0.09)))
        p.drawPolyline([P(-0.5, -0.12), P(-0.24, 0.08), P(-0.5, 0.28)])
        p.drawLine(P(-0.12, 0.3), P(0.3, 0.3))
    elif kind == "fence":
        for i in range(5):
            x = -0.64 + i * 0.32
            path = QPainterPath()
            path.moveTo(P(x - 0.1, 0.7)); path.lineTo(P(x - 0.1, -0.42)); path.lineTo(P(x, -0.66))  # noqa: E702
            path.lineTo(P(x + 0.1, -0.42)); path.lineTo(P(x + 0.1, 0.7))  # noqa: E702
            p.drawPath(path)
        p.setPen(_pen(accent, max(1.2, s * 0.09)))
        p.drawLine(P(-0.82, -0.12), P(0.82, -0.12))
        p.drawLine(P(-0.82, 0.36), P(0.82, 0.36))
    elif kind == "key":
        p.drawEllipse(P(-0.42, 0), s * 0.3, s * 0.3)
        p.drawLine(P(-0.12, 0), P(0.78, 0))
        p.drawLine(P(0.5, 0), P(0.5, 0.26))
        p.drawLine(P(0.7, 0), P(0.7, 0.2))
        p.setBrush(accent)
        p.drawEllipse(P(-0.42, 0), s * 0.1, s * 0.1)
    elif kind == "lens":
        p.drawEllipse(P(-0.12, -0.12), s * 0.5, s * 0.5)
        p.drawLine(P(0.24, 0.24), P(0.7, 0.7))
        p.setPen(_pen(accent, max(1.0, s * 0.06)))
        p.drawArc(QRectF(P(-0.46, -0.46), P(0.22, 0.22)), 100 * 16, 70 * 16)
    elif kind == "lattice":
        pts = [(-0.6, -0.5), (0.6, -0.5), (0, -0.05), (-0.6, 0.45), (0.6, 0.45), (0, 0.75)]
        p.setPen(thin)
        for a, b in ((0, 2), (1, 2), (2, 3), (2, 4), (3, 5), (4, 5), (0, 1), (3, 4)):
            p.drawLine(P(*pts[a]), P(*pts[b]))
        p.setPen(stroke)
        for i, (x, y) in enumerate(pts):
            p.setBrush(accent if i == 2 else c("graphite"))
            p.drawEllipse(P(x, y), s * 0.13, s * 0.13)
    elif kind == "crystal":
        path = QPainterPath()
        path.moveTo(P(0, -0.8)); path.lineTo(P(0.55, -0.3)); path.lineTo(P(0.36, 0.7)); path.lineTo(P(-0.36, 0.7))  # noqa: E702
        path.lineTo(P(-0.55, -0.3)); path.closeSubpath()  # noqa: E702
        p.drawPath(path)
        p.setPen(thin)
        p.drawPolyline([P(-0.55, -0.3), P(0, -0.1), P(0.55, -0.3)])
        p.drawLine(P(0, -0.1), P(0, 0.7))
        p.setPen(_pen(accent, max(1.0, s * 0.07)))
        p.drawLine(P(0, -0.8), P(0, -0.1))
    elif kind == "speech":
        path = QPainterPath()
        path.addRoundedRect(QRectF(P(-0.8, -0.6), P(0.8, 0.34)), s * 0.2, s * 0.2)
        tail = QPainterPath()
        tail.moveTo(P(-0.36, 0.3)); tail.lineTo(P(-0.5, 0.72)); tail.lineTo(P(-0.04, 0.3))  # noqa: E702
        p.drawPath(path.united(tail))
        p.setBrush(accent)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(3):
            p.drawEllipse(P(-0.36 + i * 0.36, -0.13), s * 0.08, s * 0.08)
    elif kind == "lamp":
        p.drawEllipse(P(0, -0.22), s * 0.46, s * 0.46)
        p.drawLine(P(-0.2, 0.3), P(-0.2, 0.5))
        p.drawLine(P(0.2, 0.3), P(0.2, 0.5))
        p.drawLine(P(-0.24, 0.52), P(0.24, 0.52))
        p.drawLine(P(-0.18, 0.68), P(0.18, 0.68))
        p.setPen(_pen(accent, max(1.0, s * 0.07)))
        p.drawPolyline([P(-0.16, -0.06), P(-0.06, -0.28), P(0.06, -0.06), P(0.16, -0.28)])
    elif kind == "globe":
        p.drawEllipse(P(0, 0), s * 0.72, s * 0.72)
        p.setPen(thin)
        p.drawEllipse(P(0, 0), s * 0.32, s * 0.72)
        p.drawLine(P(-0.72, 0), P(0.72, 0))
        p.drawLine(P(-0.62, -0.36), P(0.62, -0.36))
        p.drawLine(P(-0.62, 0.36), P(0.62, 0.36))
        p.setPen(_pen(accent, max(1.0, s * 0.07)))
        p.drawLine(P(0, -0.72), P(0, 0.72))
    elif kind == "helix":
        a_path, b_path = QPainterPath(), QPainterPath()
        steps = 40
        for i in range(steps + 1):
            y = -0.78 + 1.56 * i / steps
            x = 0.45 * math.sin(i / steps * 2.2 * math.pi)
            (a_path.moveTo if i == 0 else a_path.lineTo)(P(x, y))
            (b_path.moveTo if i == 0 else b_path.lineTo)(P(-x, y))
        p.setPen(thin)
        for i in range(1, 9):
            y = -0.78 + 1.56 * i / 9
            x = 0.45 * math.sin(i / 9 * 2.2 * math.pi)
            p.drawLine(P(-x, y), P(x, y))
        p.setPen(stroke)
        p.drawPath(a_path)
        p.setPen(_pen(accent, max(1.2, s * 0.085)))
        p.drawPath(b_path)
    else:
        p.drawEllipse(P(0, 0), s * 0.5, s * 0.5)


def emblem(p, center, radius, identity, lit=True):
    """A Ham medallion: raked steel cog, crimson ring with ivory rivets, graphite field and the Ham's glyph."""
    cx, cy = center.x(), center.y()
    accent = QColor(identity.get("accent") or "#8a8178")
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    # soft floor shadow
    shadow = QRadialGradient(QPointF(cx, cy + radius * 0.1), radius * 1.25)
    shadow.setColorAt(0.6, QColor(0, 0, 0, 120))
    shadow.setColorAt(1, QColor(0, 0, 0, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(shadow)
    p.drawEllipse(QPointF(cx, cy + radius * 0.1), radius * 1.25, radius * 1.25)
    # cog
    cog = QConicalGradient(QPointF(cx, cy), 135)
    for t, name, f in ((0, "steel", 100), (0.25, "gunmetal", 100), (0.5, "steel", 115), (0.75, "gunmetal", 90), (1, "steel", 100)):
        cog.setColorAt(t, c(name).lighter(f))
    p.setBrush(cog)
    p.setPen(QPen(c("void"), max(1.0, radius * 0.02)))
    p.drawPath(toothed_ring(cx, cy, radius, radius * 0.8, 12, skew=0.08))
    # crimson ring
    p.setBrush(c("crimson") if lit else c("rosewood2"))
    p.drawEllipse(QPointF(cx, cy), radius * 0.8, radius * 0.8)
    field = QRadialGradient(QPointF(cx - radius * 0.2, cy - radius * 0.25), radius * 0.9)
    field.setColorAt(0, c("panel2"))
    field.setColorAt(1, c("void"))
    p.setBrush(field)
    p.drawEllipse(QPointF(cx, cy), radius * 0.68, radius * 0.68)
    for i in range(6):
        a = i * math.pi / 3 + math.pi / 6
        rivet(p, cx + radius * 0.74 * math.cos(a), cy + radius * 0.74 * math.sin(a), radius * 0.035)
    # accent hairline
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(accent, max(1.0, radius * 0.012)))
    p.drawEllipse(QPointF(cx, cy), radius * 0.62, radius * 0.62)
    p.translate(cx, cy)
    _glyph(p, identity.get("glyph") or "cog", radius * 0.47, c("ivory"), accent)
    p.restore()


def hog(p, rect, color):
    """An original, geometric boar's head in profile (facing right) inside ``rect``: raked mane, ear, long snout, tusk."""
    w, h, x0, y0 = rect.width(), rect.height(), rect.left(), rect.top()
    P = lambda x, y: QPointF(x0 + x * w, y0 + y * h)  # noqa: E731
    pts = [(0.06, 0.98), (0.0, 0.78), (0.13, 0.72), (0.01, 0.56), (0.18, 0.52), (0.08, 0.36), (0.27, 0.36), (0.22, 0.18),
           (0.40, 0.26), (0.47, 0.02), (0.57, 0.25), (0.70, 0.29), (0.88, 0.40), (0.97, 0.42), (1.0, 0.58), (0.91, 0.61),
           (0.80, 0.60), (0.83, 0.70), (0.68, 0.75), (0.55, 0.87), (0.36, 0.99)]
    path = QPainterPath()
    path.moveTo(P(*pts[0]))
    for pt in pts[1:]:
        path.lineTo(P(*pt))
    path.closeSubpath()
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawPath(path)
    cut = _pen(c("void"), max(1.0, w * 0.022))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(c("void"))
    eye = QPainterPath()
    eye.moveTo(P(0.60, 0.38)); eye.lineTo(P(0.73, 0.41)); eye.lineTo(P(0.62, 0.45))  # noqa: E702
    eye.closeSubpath()
    p.drawPath(eye)
    p.drawEllipse(P(0.955, 0.48), w * 0.012, w * 0.012)
    p.setPen(cut)
    for (a, b) in (((0.30, 0.50), (0.48, 0.44)), ((0.26, 0.66), (0.50, 0.58)), ((0.36, 0.80), (0.58, 0.70)), ((0.62, 0.62), (0.76, 0.56))):
        p.drawLine(P(*a), P(*b))
    tusk = QPainterPath()
    tusk.moveTo(P(0.78, 0.64)); tusk.quadTo(P(0.88, 0.62), P(0.90, 0.44)); tusk.quadTo(P(0.86, 0.58), P(0.74, 0.60))  # noqa: E702
    tusk.closeSubpath()
    p.setPen(_pen(c("void"), max(1.0, w * 0.014)))
    p.setBrush(c("ivory"))
    p.drawPath(tusk)
    p.restore()


def insignia(p, center, radius):
    """hamBay's own mark, after the Cog and Hog: raked cog, crimson ring, rivets, boar and three bars."""
    cx, cy = center.x(), center.y()
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(c("void"), max(1.0, radius * 0.03)))
    g = QLinearGradient(QPointF(cx - radius, cy - radius), QPointF(cx + radius, cy + radius))
    g.setColorAt(0, c("steel").lighter(120))
    g.setColorAt(1, c("gunmetal"))
    p.setBrush(g)
    p.drawPath(toothed_ring(cx, cy, radius, radius * 0.78, 11, skew=0.12))
    p.setBrush(c("crimson"))
    p.drawEllipse(QPointF(cx, cy), radius * 0.78, radius * 0.78)
    p.setBrush(c("void"))
    p.drawEllipse(QPointF(cx, cy), radius * 0.66, radius * 0.66)
    for i in range(6):
        a = i * math.pi / 3 + math.pi / 2
        rivet(p, cx + radius * 0.72 * math.cos(a), cy + radius * 0.72 * math.sin(a), radius * 0.045)
    hog(p, QRectF(cx - radius * 0.5, cy - radius * 0.5, radius * 0.96, radius * 0.78), c("ivory"))
    slashes(p, QRectF(cx + radius * 0.1, cy + radius * 0.26, radius * 0.32, radius * 0.24))
    p.restore()


def plinth(p, rect, accent=None):
    """A display plinth: bevelled top face, front face with grain, and a hairline of the Ham accent."""
    top_h = rect.height() * 0.22
    top = QPainterPath()
    inset = rect.width() * 0.06
    top.moveTo(rect.left() + inset, rect.top())
    top.lineTo(rect.right() - inset, rect.top())
    top.lineTo(rect.right(), rect.top() + top_h)
    top.lineTo(rect.left(), rect.top() + top_h)
    top.closeSubpath()
    p.save()
    g = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + top_h))
    g.setColorAt(0, c("line2"))
    g.setColorAt(1, c("panel2"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawPath(top)
    front = QRectF(rect.left(), rect.top() + top_h, rect.width(), rect.height() - top_h)
    brushed(p, front, base="rosewood", seed=int(rect.width()) % 97, strength=0.06)
    if accent is not None:
        p.setPen(QPen(accent, max(1.0, rect.height() * 0.02)))
        p.drawLine(QPointF(front.left(), front.top()), QPointF(front.right(), front.top()))
    p.restore()


def vignette(p, rect, strength=0.55):
    g = QRadialGradient(rect.center(), max(rect.width(), rect.height()) * 0.75)
    g.setColorAt(0.45, QColor(0, 0, 0, 0))
    g.setColorAt(1, QColor(0, 0, 0, int(255 * strength)))
    p.fillRect(rect, QBrush(g))


def survey_lines(p, rect, color, spacing):
    """Faint engineering survey marks: a ruled baseline grid with tick labels absent (decorative only)."""
    p.save()
    p.setPen(QPen(color, 1))
    x = rect.left()
    i = 0
    while x < rect.right():
        h = spacing * (0.5 if i % 5 else 1.2)
        p.drawLine(QPointF(x, rect.bottom()), QPointF(x, rect.bottom() - h))
        x += spacing
        i += 1
    p.restore()
