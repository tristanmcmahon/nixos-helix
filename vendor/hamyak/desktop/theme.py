"""Read-only Helix Appearance Authority adapter; retain last good palette."""
import json
import os
from pathlib import Path
import re

DEFAULT = dict(background="#0B0D0C", text="#E4E8E5", textSecondary="#AEB8B1",
    textMuted="#7E8981", warning="#D6AD63", error="#D77A78", accent="#67B87A",
    accentBright="#81C995", accentDeep="#3E7650", selection="#315E3E",
    surface="#181C19", surfaceRaised="#232824", surfaceHover="#303832", border="#3A443C")

HEADER_HEIGHT = 44
HEADER_INSET = 16
HEADER_GAP = 8


def read_palette(path):
    value=json.loads(path.read_text())
    if not isinstance(value,dict) or value.get("schemaVersion") != 1:
        raise ValueError("Unsupported palette schema")
    colors=value.get("colors")
    if not isinstance(colors,dict) or any(not isinstance(colors.get(k),str) or not re.fullmatch(r"#[0-9a-fA-F]{6}",colors[k]) for k in DEFAULT):
        raise ValueError("Invalid palette roles")
    return {k:colors[k] for k in DEFAULT}

def palette_path():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config")/"helix/theme/current/palette.json"

def contrast_ink(color):
    def linear(v):
        v /= 255
        return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
    r,g,b = map(linear, bytes.fromhex(color[1:]))
    luminance = .2126*r + .7152*g + .0722*b
    return "#000000" if (luminance + .05) / .05 >= 1.05 / (luminance + .05) else "#FFFFFF"

def stylesheet(c):
    c = dict(c)
    c["selectionInk"] = contrast_ink(c["selection"])
    c["primaryHoverInk"] = contrast_ink(c["accentDeep"])
    c["primaryPressedInk"] = contrast_ink(c["accent"])
    # Keep native text readable for the intentionally bright diagnostic theme.
    if contrast_ink(c["surface"]) == "#000000":
        c["surface"] = c["background"]
        c["surfaceRaised"] = c["background"]
        c["surfaceHover"] = c["background"]
    return """
QWidget {background:%(background)s;color:%(text)s;font-size:16px}
QFrame#rail {background:%(surface)s;border-right:1px solid %(border)s}
QFrame#rail QLabel {background:transparent}
QLabel#sectionLabel {font-size:13px;color:%(textSecondary)s;font-weight:600}
QSplitter#messagingSplit::handle {background:%(textMuted)s}
QSplitter#messagingSplit::handle:hover {background:%(accent)s}
QSplitter#messagingSplit::handle:pressed {background:%(accentBright)s}
QFrame#conversationHeader {background:%(surfaceRaised)s;border-bottom:1px solid %(border)s}
QFrame#conversationHeader QLabel {background:transparent}
QFrame#conversationHeader QLabel#profileAvatar {background:%(selection)s}
QFrame#conversationHeader QLabel#muted {font-size:14px;color:%(textSecondary)s}
QLabel#profileAvatar {background:%(selection)s;color:%(selectionInk)s;border-radius:14px;font-size:11px;font-weight:600}
QFrame#conversationHeader QPushButton#quiet {font-size:14px;padding:3px 8px;min-height:22px}
QPushButton#quiet {background:transparent;border:1px solid transparent;color:%(textSecondary)s}
QPushButton#quiet:focus {border-color:%(accent)s}
QPushButton#quiet:hover {background:%(surfaceHover)s;color:%(text)s}
QPushButton#quiet:pressed {background:%(selection)s;color:%(selectionInk)s}
QPushButton#quiet:disabled {color:%(textMuted)s}
QPushButton#findChat {background:%(surfaceRaised)s;border:1px solid %(textMuted)s;color:%(textSecondary)s;text-align:left;padding:7px 10px}
QPushButton#findChat:hover {background:%(surfaceHover)s;color:%(text)s}
QPushButton#findChat:pressed {background:%(selection)s;color:%(selectionInk)s}
QPushButton#findChat:focus {border-color:%(accent)s}
QPushButton#findChat:disabled {background:%(background)s;color:%(textMuted)s;border:1px solid %(border)s}
QPushButton#manage {background:transparent;border:1px solid transparent;color:%(textSecondary)s;text-align:left;padding:5px 9px}
QPushButton#manage:hover {background:%(surfaceHover)s;color:%(text)s}
QPushButton#manage:pressed {background:%(selection)s;color:%(selectionInk)s}
QPushButton#manage:focus {border-color:%(accent)s}
QPushButton#manage:disabled {background:transparent;color:%(textMuted)s;border:1px solid transparent}
QMenu {background:%(surfaceRaised)s;border:1px solid %(border)s;padding:4px}
QMenu::item {padding:7px 22px 7px 10px}
QMenu::item:selected {background:%(selection)s;color:%(selectionInk)s}
QMenu::item:disabled {color:%(textMuted)s;background:transparent}
QMenu::separator {height:1px;background:%(border)s;margin:4px 6px}
QLabel#brand {font-size:18px;font-weight:600;color:%(accent)s}
QLabel#heading {font-size:16px;font-weight:600}
QLabel#muted {color:%(textSecondary)s;font-size:14px}
QLineEdit,QTextEdit {background:%(surface)s;border:1px solid %(textMuted)s;border-radius:2px;padding:8px;selection-background-color:%(selection)s;selection-color:%(selectionInk)s}
QLineEdit,QTextEdit {placeholder-text-color:%(textSecondary)s}
QLineEdit:disabled,QTextEdit#messageComposer:disabled {placeholder-text-color:%(textMuted)s}
QLineEdit:focus {border-color:%(accent)s}
QLineEdit:disabled {background:%(background)s;color:%(textMuted)s;border:1px solid %(border)s}
QListWidget {background:transparent;border:0;outline:0}
QListWidget::item {padding:8px 9px;border-radius:0px;border-left:2px solid transparent;color:%(textSecondary)s}
QListWidget::item:selected {background:%(selection)s;color:%(selectionInk)s;border-left:2px solid %(accent)s}
QListWidget::item:selected:!active {background:%(surfaceHover)s;color:%(text)s;border-left:2px solid %(accent)s}
QListWidget::item:focus {border-left:2px solid %(accentBright)s}
QListWidget::item:hover:!selected {background:%(surfaceHover)s}
QPushButton {background:%(surfaceRaised)s;border:1px solid %(textMuted)s;border-radius:0px;padding:5px 9px}
QPushButton:hover {background:%(surfaceHover)s}
QPushButton:pressed {background:%(selection)s;color:%(selectionInk)s}
QPushButton:disabled {color:%(textMuted)s}
QPushButton:focus {border-color:%(accent)s}
QPushButton#primary {background:%(selection)s;color:%(selectionInk)s;border:1px solid %(accentBright)s}
QPushButton#primary:focus {border-color:%(text)s}
QPushButton#primary:hover {background:%(accentDeep)s;color:%(primaryHoverInk)s}
QPushButton#primary:pressed {background:%(accent)s;color:%(primaryPressedInk)s}
QPushButton#primary:disabled {color:%(textMuted)s}
QPushButton#primary:disabled {background:%(background)s;color:%(textMuted)s;border:1px solid %(textMuted)s}
QTextBrowser {border:1px solid transparent;background:%(background)s;padding:8px;selection-background-color:%(selection)s;selection-color:%(selectionInk)s}
QTextBrowser:focus {border:1px solid %(accent)s}
QTextEdit#messageComposer {background:%(surface)s;border:1px solid %(textMuted)s;border-radius:2px;padding:8px;font-size:16px}
QTextEdit#messageComposer:focus {border-color:%(accent)s}
QTextEdit#messageComposer:disabled {background:%(background)s;color:%(textMuted)s}
QScrollBar:vertical {background:%(background)s;width:7px;margin:0}
QScrollBar::handle:vertical {background:%(textMuted)s;min-height:24px;border-radius:3px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:none}
QScrollBar:horizontal {background:%(background)s;height:7px;margin:0}
QScrollBar::handle:horizontal {background:%(textMuted)s;min-width:24px;border-radius:3px}
QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {width:0}
QScrollBar::add-page:horizontal,QScrollBar::sub-page:horizontal {background:none}
QScrollBar::handle:hover {background:%(textSecondary)s}
QScrollBar::handle:pressed {background:%(accent)s}
QToolTip {background:%(surfaceRaised)s;color:%(text)s;border:1px solid %(border)s;padding:4px}
""" % c
