"""A short, non-interactive celebration on the recorded decision screen."""
import math
import os
import random

from PySide6.QtCore import QElapsedTimer, QEvent, QPointF, QTimer, Qt
from PySide6.QtGui import QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from . import art
from .theme import c


def intensity(card):
    evidence = card["qualification"]
    review = evidence.get("review") or {}
    fit = (review.get("verdict") or "").lower() == "fit"
    return 1 + int(fit) + int(fit and bool(evidence.get("ci")) and review.get("findings") == 0)


def reduced_motion(env=None):
    env = os.environ if env is None else env
    value = env.get("HAMBAY_REDUCED_MOTION")
    return isinstance(value, str) and value.strip().lower() in ("1", "true", "yes")


class Adoption(QWidget):
    def __init__(self, parent, card, reduced=None):
        super().__init__(parent)
        self._finished = False
        self._filtered = None
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.identity = card["identity_art"]
        self.reduced = reduced_motion() if reduced is None else bool(reduced)
        self.level = intensity(card)
        if self.reduced:
            self.level = min(self.level, 1)
            self.duration = 0.4
        else:
            self.duration = 1.0 + .42 * self.level
        rng = random.Random(card["id"])
        palette = ("ivory", "amber2", "amber", "crimson2", self.identity["accent"])
        self.sparks = []
        for i in range(0 if self.reduced else self.level * 85):
            angle = rng.random() * math.tau
            speed = rng.uniform(.32, 1.18)
            self.sparks.append((math.cos(angle)*speed, math.sin(angle)*speed,
                                .29*(i % self.level) + rng.random()*.09,
                                rng.choice(palette), rng.uniform(.002, .009)))
        self.clock = QElapsedTimer()
        self.clock.start()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.advance)
        if hasattr(parent, "installEventFilter"):
            parent.installEventFilter(self)
            self._filtered = parent
        self.setGeometry(parent.rect())
        self.show()
        self.raise_()
        self.timer.start(16)

    def _unfilter(self):
        parent, self._filtered = self._filtered, None
        if parent is not None:
            try:
                parent.removeEventFilter(self)
            except RuntimeError:
                pass

    def skip(self):
        """Cut the celebration short; safe to call repeatedly."""
        self._unfilter()
        if self._finished:
            return
        self._finished = True
        try:
            self.timer.stop()
            self.hide()
            self.deleteLater()
        except RuntimeError:  # underlying object already deleted
            pass

    def eventFilter(self, obj, event):
        if obj is self._filtered and event.type() in (QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress):
            self.skip()
        return False

    def advance(self):
        if self.clock.elapsed() >= self.duration * 1000 or not self.isVisible():
            self.skip()
            return
        self.setGeometry(self.parentWidget().rect())
        self.update()

    def paintEvent(self, event):
        t = self.clock.elapsed() / 1000
        p = QPainter(self)
        try:
            self.draw(p, t)
        finally:
            p.end()

    def draw(self, p, t):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(self.width() / 2, self.height() / 2)
        unit = min(self.width(), self.height())
        p.scale(unit, unit)
        p.setOpacity(max(0., min(1., t*12, (self.duration-t)*2.5)))
        glow = QRadialGradient(QPointF(), .49)
        glow.setColorAt(0, c("amber2", .78))
        glow.setColorAt(1, c("amber", 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(QPointF(), .49, .49)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(0 if self.reduced else self.level):
            age = t - i*.29
            if 0 < age < 1:
                r = .12 + .58*age**.65
                p.setPen(QPen(c("amber2", (1-age)**2), .009*(1-age)))
                p.drawEllipse(QPointF(), r, r)
        for vx, vy, delay, colour, width in self.sparks:
            age = t-delay
            if 0 < age < 1.58:
                def point(a):
                    d = .09 + a/(1+.82*a)
                    return QPointF(vx*d, vy*d + .28*a*a)
                p.setPen(QPen(c(colour, 1-age/1.58), width))
                p.drawLine(point(max(0., age-.055)), point(age))
        p.scale(.001, .001)
        p.rotate(-140 * math.exp(-7*t))
        radius = 176 * (1 - math.exp(-8*t)*math.cos(13*t))
        if radius > 1:
            art.emblem(p, QPointF(), radius, self.identity)
