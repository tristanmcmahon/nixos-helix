"""Minimal native Qt desktop client for hamComp (PySide6)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import html
import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMainWindow, QPushButton, QTabWidget,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .desktop_model import enqueue, snapshot, sorted_entries
from .paths import default_paths


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.paths = default_paths()
        self.setWindowTitle("hamComp")
        self.resize(1060, 690)
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.future = None
        self.rows = ()
        self.selected = set()
        self.rendering = False
        self.games = {}
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(12)
        heading = QHBoxLayout()
        title = QLabel("hamComp")
        title.setStyleSheet("font-size: 26px; font-weight: 700;")
        heading.addWidget(title)
        heading.addStretch()
        self.refresh = QPushButton("Refresh")
        self.refresh.clicked.connect(self.reload)
        heading.addWidget(self.refresh)
        layout.addLayout(heading)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        library = QWidget()
        self.library_layout = QVBoxLayout(library)
        self.library_layout.setContentsMargins(14, 16, 14, 12)
        self.tabs.addTab(library, "Library")
        discovery = QWidget()
        dl = QVBoxLayout(discovery)
        dl.setContentsMargins(14, 16, 14, 12)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a game or project")
        self.search.textChanged.connect(self.render)
        filters.addWidget(self.search, 1)
        self.ready = QCheckBox("Ready to compile")
        self.ready.toggled.connect(self.render)
        filters.addWidget(self.ready)
        self.sort = QComboBox()
        self.sort.addItems(["Popularity", "Recency", "Metacritic"])
        self.sort.currentTextChanged.connect(self.render)
        filters.addWidget(self.sort)
        dl.addLayout(filters)
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["", "Game", "Assets", "Maturity", "GitHub stars",
                                              "Updated", "Metascore", "Status"])
        self.table.verticalHeader().hide()
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self.changed)
        dl.addWidget(self.table, 1)
        foot = QHBoxLayout()
        self.count = QLabel("0 selected")
        foot.addWidget(self.count)
        foot.addStretch()
        self.submit = QPushButton("Queue selected")
        self.submit.setMinimumHeight(36)
        self.submit.setEnabled(False)
        self.submit.clicked.connect(self.submit_batch)
        foot.addWidget(self.submit)
        dl.addLayout(foot)
        self.tabs.addTab(discovery, "Discovery")
        self.status = QLabel("Reading library and catalogue…")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.poller = QTimer(self)
        self.poller.timeout.connect(self.poll)
        self.poller.start(200)
        # Successful installs appear without restarting the frontend or
        # requesting another owner action. Reads remain off the GUI thread.
        self.auto_refresh = QTimer(self)
        self.auto_refresh.setInterval(60000)
        self.auto_refresh.timeout.connect(self.refresh_if_idle)
        self.auto_refresh.start()
        self.reload()

    def refresh_if_idle(self):
        if any(process.poll() is None for process in self.games.values()):
            return
        self.reload()

    def reload(self, *_):
        if self.future is not None:
            return
        self.refresh.setEnabled(False)
        self.submit.setEnabled(False)
        self.future = self.pool.submit(snapshot, self.paths)
        self.mode = "refresh"
        self.status.setText("Reading verified library and discovery catalogue…")

    def poll(self):
        if not self.future or not self.future.done():
            return
        future, self.future = self.future, None
        self.refresh.setEnabled(True)
        try:
            result = future.result()
            if self.mode == "queue":
                self.selected.clear()
                self.status.setText(f"{result} new request(s) saved to NAS. Waiting for the installer.")
                self.reload()
                return
            self.rows = result.discovery
            self.selected.intersection_update(r.repo for r in self.rows if r.status != "Requested")
            self.render_library(result.library)
            self.render()
            self.status.setText(" · ".join(result.warnings[:2]) if result.warnings
                                else f"{len(result.library)} playable · {len(result.discovery)} discoveries")
        except Exception as exc:
            if self.mode == "refresh":
                self.rows = ()
                self.render_library(())
                self.render()
            self.status.setText("Unavailable: " + str(exc))
        self.update_count()

    def render_library(self, entries):
        while self.library_layout.count():
            item = self.library_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for entry in entries:
            row = QWidget()
            r = QHBoxLayout(row)
            r.setContentsMargins(12, 14, 12, 14)
            label = QLabel(entry.name + "\n" + entry.status)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setStyleSheet("font-size: 17px;")
            r.addWidget(label, 1)
            play = QPushButton("Play")
            play.setMinimumWidth(90)
            play.clicked.connect(lambda _=False, g=entry.game_id: self.play(g))
            r.addWidget(play)
            self.library_layout.addWidget(row)
        if not entries:
            self.library_layout.addWidget(QLabel("No verified playable games available."))
        self.library_layout.addStretch()

    def play(self, game_id):
        existing = self.games.get(game_id)
        if existing is not None and existing.poll() is None:
            self.status.setText("Game is already running.")
            return
        try:
            self.games[game_id] = subprocess.Popen(
                [sys.executable, "-m", "hamcomp", "play", game_id],
                cwd=Path(__file__).resolve().parent.parent,
                start_new_session=True)
            self.status.setText("Launch requested.")
        except OSError as exc:
            self.status.setText("Launch failed: " + str(exc))

    def render(self, *_):
        self.rendering = True
        try:
            rows = sorted_entries(self.rows, self.sort.currentText(),
                                  self.ready.isChecked(), self.search.text())
            self.table.setRowCount(len(rows))
            for i, row in enumerate(rows):
                check = QTableWidgetItem()
                check.setData(Qt.ItemDataRole.UserRole, row.repo)
                check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
                               if row.status != "Requested" else Qt.ItemFlag.NoItemFlags)
                check.setCheckState(Qt.CheckState.Checked if row.repo in self.selected
                                    else Qt.CheckState.Unchecked)
                self.table.setItem(i, 0, check)
                values = [row.name + (" · " + row.platform if row.platform else ""), row.assets, row.maturity, str(row.stars) if row.stars is not None else "—",
                          row.updated[:10] or "—", str(row.score) if row.score is not None else "—",
                          row.status]
                for j, value in enumerate(values, 1):
                    item = QTableWidgetItem(value)
                    if j == 1:
                        item.setToolTip("<pre>" + html.escape(row.repo + "\n" + row.note) + "</pre>")
                    if j == 5 and row.review_source:
                        item.setToolTip(html.escape(row.review_source))
                    self.table.setItem(i, j, item)
        finally:
            self.rendering = False
        self.update_count()

    def changed(self, item):
        if self.rendering or item.column() != 0:
            return
        repo = item.data(Qt.ItemDataRole.UserRole)
        if item.checkState() == Qt.CheckState.Checked:
            self.selected.add(repo)
        else:
            self.selected.discard(repo)
        self.update_count()

    def update_count(self):
        self.count.setText(f"{len(self.selected)} selected")
        self.submit.setEnabled(0 < len(self.selected) <= 100 and self.future is None)

    def submit_batch(self):
        if self.future is not None or not self.selected:
            return
        self.future = self.pool.submit(enqueue, self.paths, sorted(self.selected))
        self.mode = "queue"
        self.refresh.setEnabled(False)
        self.submit.setEnabled(False)
        self.status.setText("Saving installation requests…")

    def closeEvent(self, event):
        self.pool.shutdown(wait=False, cancel_futures=True)
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("hamComp")
    window = Window()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
