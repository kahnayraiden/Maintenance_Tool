"""End-of-run summary with shortcuts to the output folder and the reports."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from maintenance_tool.core.models import RunSummary
from maintenance_tool.gui.style import STATUS_COLORS
from maintenance_tool.i18n import tr


def open_path(path: Path | None) -> None:
    if path is not None and path.exists():
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


class SummaryDialog(QDialog):
    def __init__(self, summary: RunSummary, parent: QWidget | None = None):
        super().__init__(parent)
        self.summary = summary
        title = tr("summary.stopped_title") if summary.stopped else tr("summary.title")
        self.setWindowTitle(title)
        self.setMinimumWidth(460)

        heading = QLabel(title)
        heading.setObjectName("progressTitle")
        grid = QGridLayout()
        rows = [
            ("summary.total", summary.total, None),
            ("summary.success", summary.success, "SUCCESS"),
            ("summary.failed", summary.failed, "FAILED"),
            ("summary.skipped", summary.skipped, "SKIPPED"),
        ]
        for i, (key, value, status) in enumerate(rows):
            label = QLabel(tr(key))
            number = QLabel(str(value))
            number.setAlignment(Qt.AlignmentFlag.AlignRight)
            if status and value:
                number.setStyleSheet(f"color: {STATUS_COLORS[status][1]}; font-weight: 700;")
            grid.addWidget(label, i, 0)
            grid.addWidget(number, i, 1)

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addLayout(grid)
        if summary.fatal_error:
            fatal = QLabel(tr("summary.fatal", error=summary.fatal_error))
            fatal.setWordWrap(True)
            fatal.setStyleSheet(f"color: {STATUS_COLORS['FAILED'][1]};")
            layout.addWidget(fatal)
        if any(r.unconfirmed_selectors for r in summary.results):
            note = QLabel(tr("summary.unconfirmed"))
            note.setWordWrap(True)
            note.setObjectName("hint")
            layout.addWidget(note)
        if summary.run_dir:
            output = QLabel(f"{tr('summary.output')}:\n{summary.run_dir}")
            output.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            output.setWordWrap(True)
            layout.addWidget(output)

        buttons = QHBoxLayout()
        self.folder_button = QPushButton(tr("summary.open_folder"))
        self.html_button = QPushButton(tr("summary.open_html"))
        self.xlsx_button = QPushButton(tr("summary.open_xlsx"))
        close_button = QPushButton(tr("summary.close"))
        self.folder_button.setEnabled(bool(summary.run_dir))
        self.html_button.setEnabled(bool(summary.html_path))
        self.xlsx_button.setEnabled(bool(summary.xlsx_path))
        self.folder_button.clicked.connect(lambda: open_path(summary.run_dir))
        self.html_button.clicked.connect(lambda: open_path(summary.html_path))
        self.xlsx_button.clicked.connect(lambda: open_path(summary.xlsx_path))
        close_button.clicked.connect(self.accept)
        for button in (self.folder_button, self.html_button, self.xlsx_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)
        self.folder_button.setDefault(True)
