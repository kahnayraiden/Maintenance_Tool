"""Device list: host, type, name, site, credential profile, and live status per device."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from maintenance_tool.core.inventory import ParseResult, load_device_file, parse_device_text, save_device_file
from maintenance_tool.core.models import AUTO, DEFAULT_CREDENTIAL, Device
from maintenance_tool.drivers.registry import DriverRegistry
from maintenance_tool.gui.style import STATUS_COLORS
from maintenance_tool.i18n import status_text, tr

COLUMN_KEYS = ["col.index", "col.host", "col.type", "col.name", "col.site", "col.credential", "col.status", "col.details"]
C_INDEX, C_HOST, C_TYPE, C_NAME, C_SITE, C_CRED, C_STATUS, C_DETAILS = range(len(COLUMN_KEYS))


def fill_type_combo(combo: QComboBox, registry: DriverRegistry, selected: str = AUTO) -> None:
    combo.blockSignals(True)
    combo.clear()
    combo.addItem(tr("type.auto"), AUTO)
    for cls in registry.all():
        combo.addItem(cls.display_name, cls.id)
        combo.setItemData(combo.count() - 1, tr("cat." + cls.category), Qt.ItemDataRole.ToolTipRole)
    index = combo.findData(selected)
    if index < 0:
        combo.addItem(f"{selected} (?)", selected)
        index = combo.count() - 1
    combo.setCurrentIndex(index)
    combo.blockSignals(False)


def fill_credential_combo(combo: QComboBox, profiles: list[str], selected: str = DEFAULT_CREDENTIAL) -> None:
    combo.blockSignals(True)
    combo.clear()
    combo.addItems(profiles)
    if selected not in profiles:
        combo.addItem(selected)
    combo.setCurrentText(selected)
    combo.blockSignals(False)


def describe_issues(result: ParseResult, limit: int = 25) -> str:
    lines = [
        tr("issue.line", line=i.line_no, text=i.text, reason=tr(f"issue.{i.reason}"))
        for i in result.issues[:limit]
    ]
    if len(result.issues) > limit:
        lines.append(f"… (+{len(result.issues) - limit})")
    return "\n".join(lines)


@dataclass
class _Row:
    device: Device
    status: str = "WAITING"
    details: str = ""
    output_dir: str = ""


class AddDevicesDialog(QDialog):
    def __init__(self, registry: DriverRegistry, profiles: list[str], existing: list[Device],
                 default_type: str = AUTO, parent: QWidget | None = None):
        super().__init__(parent)
        self.registry = registry
        self.existing = existing
        self.result = ParseResult()
        self.setWindowTitle(tr("adddlg.title"))
        self.resize(560, 480)
        self.help = QLabel(tr("adddlg.help"))
        self.help.setWordWrap(True)
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("192.168.1.10\n192.168.1.11\n10.10.20.1:8443\n10.10.20.2, cisco_sb, Core-SW-01, HQ")
        self.type_combo = QComboBox()
        fill_type_combo(self.type_combo, registry, default_type)
        self.site_edit = QLineEdit()
        self.cred_combo = QComboBox()
        fill_credential_combo(self.cred_combo, profiles)
        form = QFormLayout()
        form.addRow(tr("adddlg.type"), self.type_combo)
        form.addRow(tr("adddlg.site"), self.site_edit)
        form.addRow(tr("adddlg.credential"), self.cred_combo)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("adddlg.add"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.help)
        layout.addWidget(self.text, 1)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def accept(self) -> None:
        self.result = parse_device_text(
            self.text.toPlainText(),
            default_type=self.type_combo.currentData(),
            default_site=self.site_edit.text().strip(),
            default_credential=self.cred_combo.currentText(),
            resolve_type=self.registry.resolve,
            existing=self.existing,
        )
        invalid = [i for i in self.result.issues if i.reason != "duplicate"]
        if invalid:
            QMessageBox.warning(self, tr("adddlg.invalid_title"), describe_issues(self.result))
        super().accept()


class DeviceTable(QGroupBox):
    changed = Signal()
    test_requested = Signal(int)
    status_message = Signal(str)

    def __init__(self, registry: DriverRegistry, profiles: list[str], parent: QWidget | None = None):
        super().__init__(parent)
        self.registry = registry
        self.profiles = list(profiles)
        self.default_type = AUTO
        self.run_dir: Path | None = None
        self._rows: list[_Row] = []
        self._running = False

        self.add_button = QPushButton()
        self.import_button = QPushButton()
        self.remove_button = QPushButton()
        self.clear_button = QPushButton()
        self.save_button = QPushButton()
        bar = QHBoxLayout()
        for button in (self.add_button, self.import_button, self.remove_button, self.clear_button, self.save_button):
            bar.addWidget(button)
        bar.addStretch(1)

        self.table = QTableWidget(0, len(COLUMN_KEYS))
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(C_INDEX, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(C_DETAILS, QHeaderView.ResizeMode.Stretch)
        for column, width in ((C_HOST, 140), (C_TYPE, 175), (C_NAME, 120), (C_SITE, 80), (C_CRED, 95), (C_STATUS, 95)):
            self.table.setColumnWidth(column, width)

        layout = QVBoxLayout(self)
        layout.addLayout(bar)
        layout.addWidget(self.table)

        self.add_button.clicked.connect(self.add_dialog)
        self.import_button.clicked.connect(self.import_file)
        self.remove_button.clicked.connect(self.remove_selected)
        self.clear_button.clicked.connect(self.clear)
        self.save_button.clicked.connect(self.save_file)
        self.table.itemChanged.connect(self._item_changed)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.cellDoubleClicked.connect(self._double_clicked)
        self.retranslate()

    # ---- rows -----------------------------------------------------------------------------------
    def _append_row(self, row: _Row) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.blockSignals(True)
        index_item = QTableWidgetItem(str(r + 1))
        index_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        host_item = QTableWidgetItem(row.device.address if row.device.scheme == "https" else f"http://{row.device.address}")
        host_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        self.table.setItem(r, C_INDEX, index_item)
        self.table.setItem(r, C_HOST, host_item)
        self.table.setItem(r, C_NAME, QTableWidgetItem(row.device.name))
        self.table.setItem(r, C_SITE, QTableWidgetItem(row.device.site))
        for column in (C_STATUS, C_DETAILS):
            item = QTableWidgetItem("")
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.table.setItem(r, column, item)
        self.table.blockSignals(False)
        type_combo = QComboBox()
        fill_type_combo(type_combo, self.registry, row.device.driver_id)
        type_combo.currentIndexChanged.connect(lambda _=0, c=type_combo: self._combo_changed(c, "type"))
        cred_combo = QComboBox()
        fill_credential_combo(cred_combo, self.profiles, row.device.credential)
        cred_combo.currentIndexChanged.connect(lambda _=0, c=cred_combo: self._combo_changed(c, "cred"))
        self.table.setCellWidget(r, C_TYPE, type_combo)
        self.table.setCellWidget(r, C_CRED, cred_combo)
        self._paint_status(r)

    def _row_of_widget(self, widget: QWidget, column: int) -> int:
        for r in range(self.table.rowCount()):
            if self.table.cellWidget(r, column) is widget:
                return r
        return -1

    def _combo_changed(self, combo: QComboBox, which: str) -> None:
        r = self._row_of_widget(combo, C_TYPE if which == "type" else C_CRED)
        if r < 0:
            return
        if which == "type":
            self._rows[r].device.driver_id = combo.currentData()
        else:
            self._rows[r].device.credential = combo.currentText()
        self.changed.emit()

    def _item_changed(self, item: QTableWidgetItem) -> None:
        r = item.row()
        if r >= len(self._rows):
            return
        if item.column() == C_NAME:
            self._rows[r].device.name = item.text().strip()
        elif item.column() == C_SITE:
            self._rows[r].device.site = item.text().strip()
        self.changed.emit()

    def _paint_status(self, r: int) -> None:
        row = self._rows[r] if r < len(self._rows) else None
        if row is None:
            return
        self.table.blockSignals(True)
        status_item = self.table.item(r, C_STATUS)
        details_item = self.table.item(r, C_DETAILS)
        if status_item is not None:
            status_item.setText(status_text(row.status))
            bg, fg = STATUS_COLORS.get(row.status, STATUS_COLORS["WAITING"])
            status_item.setBackground(QBrush(QColor(bg)))
            status_item.setForeground(QBrush(QColor(fg)))
        if details_item is not None:
            details_item.setText(row.details)
            details_item.setToolTip(row.details)
        self.table.blockSignals(False)

    def _renumber(self) -> None:
        for r in range(self.table.rowCount()):
            item = self.table.item(r, C_INDEX)
            if item is not None:
                item.setText(str(r + 1))
        self.setTitle(f"{tr('group.devices')} ({len(self._rows)})")

    # ---- public API -----------------------------------------------------------------------------
    def devices(self) -> list[Device]:
        return [row.device for row in self._rows]

    def add_devices(self, devices: list[Device]) -> None:
        for device in devices:
            row = _Row(device)
            self._rows.append(row)
            self._append_row(row)
        self._renumber()
        self.changed.emit()

    def set_devices(self, devices: list[Device]) -> None:
        self._rows.clear()
        self.table.setRowCount(0)
        self.add_devices(devices)

    def selected_rows(self) -> list[int]:
        return sorted({index.row() for index in self.table.selectionModel().selectedRows()})

    def current_row(self) -> int | None:
        rows = self.selected_rows()
        if rows:
            return rows[0]
        return 0 if self._rows else None

    def remove_selected(self) -> None:
        for r in reversed(self.selected_rows()):
            self.table.removeRow(r)
            del self._rows[r]
        self._renumber()
        self.changed.emit()

    def clear(self) -> None:
        if self._rows and QMessageBox.question(self, tr("group.devices"), tr("msg.confirm_clear")) != QMessageBox.StandardButton.Yes:
            return
        self.set_devices([])

    def reset_statuses(self, indexes: list[int] | None = None) -> None:
        for r, row in enumerate(self._rows):
            if indexes is None or r in indexes:
                row.status, row.details, row.output_dir = "WAITING", "", ""
                self._paint_status(r)

    def set_status(self, r: int, status: str, details: str = "", output_dir: str | None = None) -> None:
        if not 0 <= r < len(self._rows):
            return
        row = self._rows[r]
        row.status, row.details = status, details
        if output_dir is not None:
            row.output_dir = output_dir
        self._paint_status(r)
        if status == "PROCESSING":
            self.table.scrollToItem(self.table.item(r, C_HOST))

    def set_details(self, r: int, details: str) -> None:
        if 0 <= r < len(self._rows):
            self._rows[r].details = details
            self._paint_status(r)

    def set_profiles(self, profiles: list[str]) -> None:
        self.profiles = list(profiles)
        for r, row in enumerate(self._rows):
            if row.device.credential not in self.profiles:
                row.device.credential = DEFAULT_CREDENTIAL
            combo = self.table.cellWidget(r, C_CRED)
            if isinstance(combo, QComboBox):
                fill_credential_combo(combo, self.profiles, row.device.credential)

    def set_registry(self, registry: DriverRegistry) -> None:
        self.registry = registry
        for r, row in enumerate(self._rows):
            combo = self.table.cellWidget(r, C_TYPE)
            if isinstance(combo, QComboBox):
                fill_type_combo(combo, registry, row.device.driver_id)

    def set_running(self, running: bool) -> None:
        self._running = running
        for button in (self.add_button, self.import_button, self.remove_button, self.clear_button):
            button.setEnabled(not running)
        for r in range(self.table.rowCount()):
            for column in (C_TYPE, C_CRED):
                widget = self.table.cellWidget(r, column)
                if widget is not None:
                    widget.setEnabled(not running)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers if running
            else QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
        )

    # ---- dialogs --------------------------------------------------------------------------------
    def add_dialog(self) -> None:
        dialog = AddDevicesDialog(self.registry, self.profiles, self.devices(), self.default_type, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._report(dialog.result)

    def import_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("action.import_devices"), "",
                                              "Device list (*.txt *.csv);;All files (*)")
        if not path:
            return
        result = load_device_file(Path(path), default_type=self.default_type, resolve_type=self.registry.resolve,
                                  existing=self.devices())
        if [i for i in result.issues if i.reason != "duplicate"]:
            QMessageBox.warning(self, tr("adddlg.invalid_title"), describe_issues(result))
        self._report(result)

    def _report(self, result: ParseResult) -> None:
        self.add_devices(result.devices)
        invalid = len(result.issues) - result.duplicates
        self.status_message.emit(tr("adddlg.result", added=len(result.devices), dups=result.duplicates, invalid=invalid))

    def save_file(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("action.save_devices"), "devices.csv", "CSV (*.csv)")
        if path:
            save_device_file(Path(path), self.devices())
            self.status_message.emit(tr("msg.saved", path=path))

    # ---- context menu ---------------------------------------------------------------------------
    def _double_clicked(self, r: int, column: int) -> None:
        if column in (C_STATUS, C_DETAILS, C_INDEX, C_HOST):
            self._open_folder(r)

    def _open_folder(self, r: int) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        if 0 <= r < len(self._rows) and self._rows[r].output_dir and self.run_dir:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.run_dir / self._rows[r].output_dir)))

    def _context_menu(self, pos) -> None:
        r = self.table.rowAt(pos.y())
        if r < 0:
            return
        menu = QMenu(self)
        open_action = menu.addAction(tr("dev.open_folder"))
        open_action.setEnabled(bool(self._rows[r].output_dir and self.run_dir))
        test_action = menu.addAction(tr("dev.test"))
        test_action.setEnabled(not self._running)
        type_menu = menu.addMenu(tr("dev.set_type"))
        cred_menu = menu.addMenu(tr("dev.set_credential"))
        type_menu.setEnabled(not self._running)
        cred_menu.setEnabled(not self._running)
        type_actions = {type_menu.addAction(tr("type.auto")): AUTO}
        for cls in self.registry.all():
            type_actions[type_menu.addAction(cls.display_name)] = cls.id
        cred_actions = {cred_menu.addAction(name): name for name in self.profiles}
        menu.addSeparator()
        remove_action = menu.addAction(tr("dev.remove"))
        remove_action.setEnabled(not self._running)
        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        rows = self.selected_rows() or [r]
        if chosen is open_action:
            self._open_folder(r)
        elif chosen is test_action:
            self.test_requested.emit(r)
        elif chosen is remove_action:
            self.remove_selected()
        elif chosen in type_actions:
            for row in rows:
                combo = self.table.cellWidget(row, C_TYPE)
                if isinstance(combo, QComboBox):
                    combo.setCurrentIndex(max(0, combo.findData(type_actions[chosen])))
        elif chosen in cred_actions:
            for row in rows:
                combo = self.table.cellWidget(row, C_CRED)
                if isinstance(combo, QComboBox):
                    combo.setCurrentText(cred_actions[chosen])

    def retranslate(self) -> None:
        self.add_button.setText(tr("dev.add"))
        self.import_button.setText(tr("dev.import"))
        self.remove_button.setText(tr("dev.remove"))
        self.clear_button.setText(tr("dev.clear"))
        self.save_button.setText(tr("dev.save"))
        self.table.setHorizontalHeaderLabels([tr(k) for k in COLUMN_KEYS])
        for r, row in enumerate(self._rows):
            combo = self.table.cellWidget(r, C_TYPE)
            if isinstance(combo, QComboBox):
                fill_type_combo(combo, self.registry, row.device.driver_id)
            self._paint_status(r)
        self._renumber()
