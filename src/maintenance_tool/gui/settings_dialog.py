"""Settings dialog: language, timeouts, retries, browser window size, custom browser path."""

from __future__ import annotations

import copy

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from maintenance_tool.core import paths
from maintenance_tool.core.browser import installed_browsers
from maintenance_tool.core.settings import AppSettings
from maintenance_tool.i18n import LANGUAGE_NAMES, tr


def _seconds(value: float, maximum: float = 600.0) -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setRange(1.0, maximum)
    box.setDecimals(0)
    box.setValue(value)
    return box


def _integer(value: int, minimum: int, maximum: int, step: int = 1) -> QSpinBox:
    box = QSpinBox()
    box.setRange(minimum, maximum)
    box.setSingleStep(step)
    box.setValue(value)
    return box


class SettingsDialog(QDialog):
    def __init__(self, settings: AppSettings, parent: QWidget | None = None):
        super().__init__(parent)
        self.settings = copy.deepcopy(settings)
        t = self.settings.timeouts
        self.setWindowTitle(tr("settings.title"))
        self.setMinimumWidth(520)

        self.language = QComboBox()
        for code, name in LANGUAGE_NAMES.items():
            self.language.addItem(name, code)
        self.language.setCurrentIndex(max(0, self.language.findData(self.settings.language)))
        self.remember = QCheckBox(tr("settings.remember_usernames"))
        self.remember.setChecked(self.settings.remember_usernames)
        general = QGroupBox(tr("settings.general"))
        general_form = QFormLayout(general)
        general_form.addRow(tr("settings.language"), self.language)
        general_form.addRow(self.remember)

        self.connect_s = _seconds(t.connect_s, 60)
        self.page_s = _seconds(t.page_load_s)
        self.element_s = _seconds(t.element_s)
        self.download_s = _seconds(t.download_s)
        self.manual_s = _seconds(t.manual_login_s, 1800)
        self.retries = _integer(self.settings.retries, 0, 3)
        timeouts = QGroupBox(tr("settings.timeouts"))
        timeout_form = QFormLayout(timeouts)
        timeout_form.addRow(tr("settings.connect"), self.connect_s)
        timeout_form.addRow(tr("settings.page_load"), self.page_s)
        timeout_form.addRow(tr("settings.element"), self.element_s)
        timeout_form.addRow(tr("settings.download"), self.download_s)
        timeout_form.addRow(tr("settings.manual_login"), self.manual_s)
        timeout_form.addRow(tr("settings.retries"), self.retries)

        self.width_px = _integer(self.settings.viewport_width, 1024, 3840, 10)
        self.height_px = _integer(self.settings.viewport_height, 700, 2400, 10)
        size_row = QHBoxLayout()
        size_row.addWidget(self.width_px)
        size_row.addWidget(QLabel("×"))
        size_row.addWidget(self.height_px)
        self.settle = _integer(self.settings.settle_ms, 0, 10000, 100)
        self.slow_mo = _integer(self.settings.slow_mo_ms, 0, 2000, 50)
        self.browser_path = QLineEdit(self.settings.browser_path)
        browse = QPushButton(tr("output.browse"))
        browse.clicked.connect(self._browse)
        path_row = QHBoxLayout()
        path_row.addWidget(self.browser_path, 1)
        path_row.addWidget(browse)
        found = installed_browsers()
        detected = ", ".join(f"{name} ({path.parent.parent.name})" for name, path in found.items()) or tr("settings.none")
        browser = QGroupBox(tr("settings.browser"))
        browser_form = QFormLayout(browser)
        browser_form.addRow(tr("settings.viewport"), size_row)
        browser_form.addRow(tr("settings.settle"), self.settle)
        browser_form.addRow(tr("settings.slow_mo"), self.slow_mo)
        browser_form.addRow(tr("settings.browser_path"), path_row)
        info = QLabel("\n".join([
            tr("settings.detected_browsers", list=detected),
            tr("settings.data_folder", path=paths.data_dir()),
            tr("settings.drivers_folder", path=paths.external_drivers_dir()),
        ]))
        info.setObjectName("hint")
        info.setWordWrap(True)
        browser_form.addRow(info)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        for widget in (general, timeouts, browser):
            layout.addWidget(widget)
        layout.addWidget(buttons)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("settings.browser_path"), "", "chrome.exe / msedge.exe (*.exe)")
        if path:
            self.browser_path.setText(path)

    def result_settings(self) -> AppSettings:
        s = self.settings
        s.language = self.language.currentData()
        s.remember_usernames = self.remember.isChecked()
        s.timeouts.connect_s = self.connect_s.value()
        s.timeouts.page_load_s = self.page_s.value()
        s.timeouts.element_s = self.element_s.value()
        s.timeouts.download_s = self.download_s.value()
        s.timeouts.manual_login_s = self.manual_s.value()
        s.retries = self.retries.value()
        s.viewport_width = self.width_px.value()
        s.viewport_height = self.height_px.value()
        s.settle_ms = self.settle.value()
        s.slow_mo_ms = self.slow_mo.value()
        s.browser_path = self.browser_path.text().strip()
        return s
