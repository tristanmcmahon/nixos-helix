"""Bagger 388 gallery palette, type and scale for hamBay."""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QFontDatabase

INK = {
    "void": "#0d0e10", "graphite": "#131417", "graphite2": "#191b1e", "panel": "#1f2226", "panel2": "#272b30",
    "line": "#34393f", "line2": "#454b52", "gunmetal": "#5d646c", "steel": "#8c939a",
    "rosewood": "#3d1d22", "rosewood2": "#5a2830", "crimson": "#b3262d", "crimson2": "#d23a40",
    "amber": "#e2a447", "amber2": "#f0c27a", "ivory": "#ece4d3", "ivory2": "#c3b9a6", "dim": "#8b8275", "faint": "#5f584f",
    "good": "#9cbf88", "warn": "#e2a447", "bad": "#de6a5f", "info": "#9fb3c8",
}
TONE = {"good": INK["good"], "warn": INK["warn"], "bad": INK["bad"], "info": INK["info"]}


def c(name, alpha=None):
    col = QColor(INK.get(name, name))
    if alpha is not None:
        col.setAlphaF(alpha)
    return col


def _family(candidates, fallback):
    have = set(QFontDatabase.families())
    for name in candidates:
        if name in have:
            return name
    return fallback


class Type:
    """Font roles; sizes are in device-independent pixels times the window scale."""

    def __init__(self):
        self.sans = _family(("Inter", "Noto Sans", "Source Sans 3", "DejaVu Sans"), "Sans Serif")
        self.mono = _family(("JetBrains Mono", "JetBrainsMono Nerd Font", "Noto Sans Mono", "DejaVu Sans Mono"), "Monospace")

    def font(self, role, scale=1.0):
        size, weight, spacing, family = {
            "hero": (46, QFont.Weight.Light, 0.0, self.sans),
            "title": (30, QFont.Weight.Light, 0.0, self.sans),
            "card": (17, QFont.Weight.Normal, 0.0, self.sans),
            "body": (15, QFont.Weight.Normal, 0.0, self.sans),
            "small": (13, QFont.Weight.Normal, 0.0, self.sans),
            "label": (11, QFont.Weight.DemiBold, 2.2, self.sans),
            "kicker": (12, QFont.Weight.DemiBold, 3.0, self.sans),
            "mono": (12, QFont.Weight.Normal, 0.0, self.mono),
            "wordmark": (22, QFont.Weight.DemiBold, 1.0, self.sans),
            "numeral": (64, QFont.Weight.ExtraLight, 0.0, self.sans),
        }[role]
        f = QFont(family)
        f.setPixelSize(max(8, round(size * scale)))
        f.setWeight(weight)
        if spacing:
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing * scale)
        if role in ("label", "kicker"):
            f.setCapitalization(QFont.Capitalization.AllUppercase)
        f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        return f


def scale_for(width, height, zoom=1.0):
    """Layout scale: 1.0 at 1600x900; grows for a 43-inch 4K panel, shrinks (bounded) for small windows."""
    s = min(width / 1600.0, height / 900.0)
    return max(0.72, min(2.4, s)) * max(0.6, min(2.0, zoom))


def qss(scale):
    """Stylesheet for the few standard widgets (buttons, text input, scroll bars, dialogs)."""
    s = lambda v: max(1, round(v * scale))  # noqa: E731
    return f"""
    QWidget {{ color: {INK['ivory']}; }}
    QMainWindow, #root {{ background: {INK['graphite']}; }}
    QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
    QScrollBar:vertical, QScrollBar:horizontal {{ background: transparent; width: {s(10)}px; height: {s(10)}px; margin: 0; }}
    QScrollBar::handle {{ background: {INK['line2']}; border-radius: {s(4)}px; min-height: {s(40)}px; min-width: {s(40)}px; }}
    QScrollBar::handle:hover {{ background: {INK['gunmetal']}; }}
    QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; border: none; width: 0; height: 0; }}
    QPushButton {{ background: {INK['panel2']}; color: {INK['ivory']}; border: 1px solid {INK['line2']}; border-radius: {s(3)}px;
                  padding: {s(10)}px {s(20)}px; font-size: {s(14)}px; letter-spacing: {0.5 * scale:.1f}px; }}
    QPushButton:hover {{ border-color: {INK['steel']}; background: #2f343a; }}
    QPushButton:focus {{ border-color: {INK['amber']}; }}
    QPushButton:disabled {{ color: {INK['faint']}; border-color: {INK['line']}; background: {INK['panel']}; }}
    QPushButton[role="accept"] {{ background: {INK['rosewood2']}; border-color: #7a3a43; }}
    QPushButton[role="accept"]:hover {{ background: #6a2f38; border-color: {INK['crimson2']}; }}
    QPushButton[role="accept"]:focus {{ border-color: {INK['amber']}; }}
    QPushButton[role="quiet"] {{ background: transparent; border-color: transparent; color: {INK['ivory2']}; }}
    QPushButton[role="quiet"]:hover, QPushButton[role="quiet"]:focus {{ color: {INK['ivory']}; border-color: {INK['line2']}; }}
    QPushButton[role="preset"] {{ background: transparent; color: {INK['ivory2']}; border-color: {INK['line2']}; }}
    QPushButton[role="preset"]:checked {{ color: {INK['amber']}; border-color: {INK['amber']}; background: {INK['rosewood']}; }}
    QPushButton[role="tab"] {{ background: transparent; border: none; border-bottom: {s(2)}px solid transparent; border-radius: 0;
                  color: {INK['ivory2']}; padding: {s(8)}px {s(4)}px; margin-right: {s(26)}px; font-size: {s(13)}px;
                  letter-spacing: {2.0 * scale:.1f}px; font-weight: 600; }}
    QPushButton[role="tab"]:checked {{ color: {INK['ivory']}; border-bottom-color: {INK['amber']}; }}
    QPushButton[role="tab"]:hover, QPushButton[role="tab"]:focus {{ color: {INK['ivory']}; }}
    QPlainTextEdit, QLineEdit, QDateTimeEdit {{ background: {INK['graphite']}; color: {INK['ivory']}; border: 1px solid {INK['line2']};
                  border-radius: {s(3)}px; padding: {s(8)}px; font-size: {s(15)}px; selection-background-color: {INK['rosewood2']}; }}
    QPlainTextEdit:focus, QLineEdit:focus, QDateTimeEdit:focus {{ border-color: {INK['amber']}; }}
    QDialog {{ background: {INK['graphite2']}; }}
    QLabel {{ background: transparent; }}
    QToolTip {{ background: {INK['panel2']}; color: {INK['ivory']}; border: 1px solid {INK['line2']}; padding: {s(6)}px; }}
    QCalendarWidget QWidget {{ alternate-background-color: {INK['panel']}; }}
    """
