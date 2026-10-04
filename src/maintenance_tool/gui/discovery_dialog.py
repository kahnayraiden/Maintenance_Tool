"""Discovery dialog: capture one device's Web UI structure into a ZIP (see core/discovery.py)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from maintenance_tool.core.discovery import DiscoveryRequest, DiscoverySession
from maintenance_tool.core.inventory import parse_fields
from maintenance_tool.core.models import Credentials, Device
from maintenance_tool.core.settings import AppSettings
from maintenance_tool.drivers.registry import DriverRegistry
from maintenance_tool.gui.bridge import DiscoveryWorker, QtDiscoveryEvents, RunnerSignals
from maintenance_tool.gui.device_table import fill_credential_combo
from maintenance_tool.gui.summary_dialog import open_path
from maintenance_tool.i18n import tr

MANUAL = ""


class DiscoveryDialog(QDialog):
    def __init__(self, settings: AppSettings, registry: DriverRegistry, credentials: dict[str, Credentials],
                 device: Device | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.settings = settings
        self.registry = registry
        self.credentials = credentials
        self.session: DiscoverySession | None = None
        self.worker: DiscoveryWorker | None = None
        self.zip_path: Path | None = None
        self.signals = RunnerSignals()
        self.signals.discovery_status.connect(self._on_status)
        self.signals.discovery_snapshots.connect(self._on_snapshots)

        self.setWindowTitle(tr("disc.title"))
        self.setMinimumWidth(680)
        intro = QLabel(tr("disc.intro"))
        intro.setWordWrap(True)
        self.host_edit = QLineEdit(device.address if device else "")
        self.type_combo = QComboBox()
        self.type_combo.addItem(tr("disc.type_manual"), MANUAL)
        for cls in registry.all():
            self.type_combo.addItem(cls.display_name, cls.id)
        if device is not None and device.driver_id:
            self.type_combo.setCurrentIndex(max(0, self.type_combo.findData(device.driver_id)))
        self.cred_combo = QComboBox()
        fill_credential_combo(self.cred_combo, list(credentials), device.credential if device else "Default")
        self.visit_pages = QCheckBox(tr("disc.visit_pages"))
        self.visit_pages.setChecked(True)
        self.api_samples = QCheckBox(tr("disc.api_samples"))
        form = QFormLayout()
        form.addRow(tr("disc.host"), self.host_edit)
        form.addRow(tr("disc.type"), self.type_combo)
        form.addRow(tr("disc.credential"), self.cred_combo)
        form.addRow(self.visit_pages)
        form.addRow(self.api_samples)

        self.status_label = QLabel(tr("disc.status_idle"))
        self.status_label.setWordWrap(True)
        self.count_label = QLabel("")
        self.count_label.setObjectName("hint")

        self.start_button = QPushButton(tr("disc.start"))
        self.continue_button = QPushButton(tr("disc.continue"))
        self.snapshot_button = QPushButton(tr("disc.snapshot"))
        self.finish_button = QPushButton(tr("disc.finish"))
        self.folder_button = QPushButton(tr("disc.open_folder"))
        self.close_button = QPushButton(tr("disc.close"))
        for button in (self.continue_button, self.snapshot_button, self.finish_button, self.folder_button):
            button.setEnabled(False)
        actions = QHBoxLayout()
        for button in (self.start_button, self.continue_button, self.snapshot_button, self.finish_button):
            actions.addWidget(button)
        closing = QHBoxLayout()
        closing.addStretch(1)
        closing.addWidget(self.folder_button)
        closing.addWidget(self.close_button)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(form)
        layout.addWidget(self.status_label)
        layout.addWidget(self.count_label)
        layout.addLayout(actions)
        layout.addLayout(closing)

        self.start_button.clicked.connect(self.start)
        self.continue_button.clicked.connect(lambda: self._post("continue"))
        self.snapshot_button.clicked.connect(lambda: self._post("snapshot"))
        self.finish_button.clicked.connect(lambda: self._post("finish"))
        self.folder_button.clicked.connect(lambda: open_path(self.zip_path.parent if self.zip_path else None))
        self.close_button.clicked.connect(self.close)

    def _post(self, command: str) -> None:
        if self.session is not None:
            self.session.post(command)
            if command == "finish":
                self.finish_button.setEnabled(False)
                self.snapshot_button.setEnabled(False)
                self.status_label.setText(tr("disc.status_running"))

    def start(self) -> None:
        try:
            device = parse_fields({"host": self.host_edit.text()}, resolve_type=self.registry.resolve)
        except ValueError as exc:
            QMessageBox.warning(self, tr("disc.title"), tr(f"issue.{exc}"))
            return
        driver_id = self.type_combo.currentData()
        creds = self.credentials.get(self.cred_combo.currentText())
        if driver_id and (creds is None or not creds.username or not creds.password):
            QMessageBox.warning(self, tr("disc.title"), tr("msg.no_password", profile=self.cred_combo.currentText()))
            return
        device.driver_id = driver_id or "auto"
        request = DiscoveryRequest(
            device=device, driver_id=driver_id, credentials=creds if driver_id else None, settings=self.settings,
            output_root=self.settings.resolved_output_dir(), include_api_samples=self.api_samples.isChecked(),
            visit_known_pages=self.visit_pages.isChecked(),
        )
        self.session = DiscoverySession(request, QtDiscoveryEvents(self.signals), registry=self.registry)
        self.worker = DiscoveryWorker(self.session)
        for widget in (self.start_button, self.host_edit, self.type_combo, self.cred_combo, self.visit_pages, self.api_samples):
            widget.setEnabled(False)
        self.status_label.setText(tr("disc.status_running"))
        self.worker.start()

    def _on_status(self, code: str, detail: str) -> None:
        self.continue_button.setEnabled(code == "waiting_login" and self.type_combo.currentData() == MANUAL)
        self.snapshot_button.setEnabled(code == "ready")
        self.finish_button.setEnabled(code in ("waiting_login", "ready"))
        messages = {
            "running": tr("disc.status_running"),
            "waiting_login": tr("disc.status_waiting_login"),
            "ready": tr("disc.status_ready"),
            "done": tr("disc.status_done", path=detail),
            "failed": tr("disc.status_failed", error=detail),
        }
        self.status_label.setText(messages.get(code, code))
        if code == "done":
            self.zip_path = Path(detail)
            self.folder_button.setEnabled(True)
        if code in ("done", "failed"):
            self.start_button.setEnabled(False)

    def _on_snapshots(self, count: int) -> None:
        self.count_label.setText(tr("disc.snapshots", n=count))

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.worker is not None and self.worker.isRunning():
            if self.session is not None:
                self.session.stop.request_stop()
                self.session.post("finish")
            self.worker.wait(30000)
        super().closeEvent(event)
