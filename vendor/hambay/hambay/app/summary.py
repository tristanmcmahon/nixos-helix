"""Session-only shortlist. The only action here is opening a product."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from .theme import INK, Type


def key(card):
    identity = card["identity"]
    return card["id"], identity["digest"], identity["head"]


class Summary(QWidget):
    inspect = Signal(str)

    def __init__(self):
        super().__init__()
        self.rows = {}
        self.last_reviewed = None
        self.cards = []
        self.layout_ = QVBoxLayout(self)
        top = QHBoxLayout()
        self.layout_.addLayout(top)
        self.heading = QLabel()
        top.addWidget(self.heading, 1)
        self.all = QCheckBox("Select all")
        self.all.clicked.connect(self.select_all)
        top.addWidget(self.all)
        self.review = QPushButton()
        self.review.setProperty("role", "accept")
        self.review.clicked.connect(self.review_next)
        top.addWidget(self.review)
        self.hint = QLabel("Tick items to review them one at a time. Each decision still needs your signature.")
        self.hint.setWordWrap(True)
        self.layout_.addWidget(self.hint)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.layout_.addWidget(self.area, 1)

    def populate(self, cards, scale):
        if cards == self.cards and self.area.widget() is not None:
            self.rescale(scale)
            return
        checked = self.checked()
        pos = self.area.verticalScrollBar().value()
        self.cards, self.rows = cards, {}
        body = QWidget()
        rows = QVBoxLayout(body)
        rows.setContentsMargins(0, 0, 0, 0)
        for card in cards:
            row = QWidget()
            row.setObjectName("arrival")
            line = QHBoxLayout(row)
            tick = QCheckBox()
            tick.setAccessibleName("Review " + card["title"])
            tick.setChecked(key(card) in checked)
            tick.toggled.connect(self.count)
            line.addWidget(tick)
            words = QVBoxLayout()
            line.addLayout(words, 1)
            name = card["identity_art"]["display"]
            pr = card["identity"]["pr"]
            title = QLabel(name + ("  #" + str(pr) if pr else "") + "    " + card["title"])
            why = QLabel(card["why"] or card["authorises"] or card["reason"] or "")
            for label in (title, why):
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setWordWrap(True)
                words.addWidget(label)
            q = card["qualification"]
            verdict = (q["review"] or {}).get("verdict")
            status = QLabel((verdict.upper() if verdict else "Review unknown") +
                            ("   ·   CI passed" if q["ci"] else "   ·   CI unknown"))
            status.setTextFormat(Qt.TextFormat.PlainText)
            words.addWidget(status)
            button = QPushButton("Inspect")
            button.clicked.connect(lambda _, cid=card["id"]: self.inspect.emit(cid))
            line.addWidget(button)
            rows.addWidget(row)
            self.rows[key(card)] = tick, title, why, status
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
        self.setStyleSheet("""
            #arrival { background: %s; border-left: 3px solid %s; }
            QCheckBox::indicator { width: %dpx; height: %dpx; }
        """ % (INK["panel"], INK["rosewood2"], round(21*s), round(21*s)))
        for tick, title, why, status in self.rows.values():
            title.setFont(fonts.font("card", s))
            why.setFont(fonts.font("body", s))
            why.setStyleSheet("color: " + INK["ivory2"])
            status.setFont(fonts.font("small", s))
            status.setStyleSheet("color: " + INK["amber2"])

    def checked(self):
        return [k for k, row in self.rows.items() if row[0].isChecked()]

    def count(self):
        n, total = len(self.checked()), len(self.rows)
        self.heading.setText("%d awaiting review" % total)
        self.all.setChecked(bool(n) and n == total)
        self.review.setText("Review selected  ·  %d" % n)
        self.review.setEnabled(n > 0)

    def select_all(self, checked):
        for tick, *_ in self.rows.values():
            tick.setChecked(checked)

    def review_next(self):
        selected = self.checked()
        if selected:
            index = selected.index(self.last_reviewed) + 1 if self.last_reviewed in selected else 0
            self.last_reviewed = selected[index % len(selected)]
            self.inspect.emit(self.last_reviewed[0])
