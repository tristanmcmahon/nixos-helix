"""Launch hamBay: ``hambay`` (or ``python3 -m hambay``)."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import QApplication

from . import theme
from .window import Window

ICON = Path(__file__).resolve().parent.parent / "data" / "hambay.svg"


def main(argv=None):
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv if argv is None else argv)
    app.setApplicationName("hamBay")
    app.setOrganizationName("hamLife")
    app.setDesktopFileName("hambay")
    if ICON.is_file():
        app.setWindowIcon(QIcon(str(ICON)))
    app.setStyleSheet(theme.qss(1.0))
    win = Window()
    page = win.prefs.value("view/page", "arrivals")
    win.page = page if page in ("arrivals", "collection") else "arrivals"
    win.show()
    win.refresh()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
