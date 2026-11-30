"""Main window: credentials, tasks, output, device list, progress and live log."""

from __future__ import annotations

import html
import logging
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QActionGroup, QCloseEvent, QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from maintenance_tool import APP_TITLE, __version__, i18n
from maintenance_tool.core import paths
from maintenance_tool.core.inventory import load_device_file, save_device_file
from maintenance_tool.core.logging_setup import get_logger
from maintenance_tool.core.models import DeviceResult, RunRequest, RunSummary, TaskSelection
from maintenance_tool.core.settings import AppSettings, save_settings
from maintenance_tool.core.stop import StopToken
from maintenance_tool.drivers.registry import DriverRegistry, default_registry
from maintenance_tool.gui.bridge import QtLogHandler, RunnerSignals, RunWorker
from maintenance_tool.gui.credentials_panel import CredentialsPanel
from maintenance_tool.gui.device_table import DeviceTable
from maintenance_tool.gui.discovery_dialog import DiscoveryDialog
from maintenance_tool.gui.settings_dialog import SettingsDialog
from maintenance_tool.gui.style import LOG_COLORS, app_icon
from maintenance_tool.gui.summary_dialog import SummaryDialog, open_path
from maintenance_tool.i18n import tr

LAST_DEVICES_FILE = "devices_last.csv"
BROWSERS = ("auto", "msedge", "chrome", "custom")
SHOT_MODES = ("screen", "page")


class MainWindow(QMainWindow):
    def __init__(self, settings: AppSettings, registry: DriverRegistry | None = None):
        super().__init__()
        self.settings = settings
        self.registry = registry or default_registry()
        self.worker: RunWorker | None = None
        self.stop_token: StopToken | None = None
        self.total = 0
        self.done = 0
        self.run_indexes: list[int] = []
        self.minimized_for_run = False
        self.last_run_dir: Path | None = None
        self.signals = RunnerSignals()
        self.log_handler = QtLogHandler(self.signals)
        get_logger().addHandler(self.log_handler)

        self.setWindowIcon(app_icon())
        self._build_ui()
        self._build_menu()
        self._connect()
        self._load_state()
        self.retranslate()
        if self.registry.load_errors:
            self._append_log("ERROR", tr("msg.driver_errors", errors="\n".join(self.registry.load_errors)))

    # ==== construction ==========================================================================
    def _build_ui(self) -> None:
        self.credentials = CredentialsPanel(self.settings.credential_profiles)

        self.tasks_box = QGroupBox()
        self.task_login = QCheckBox()
        self.task_login.setChecked(True)
        self.task_login.setEnabled(False)
        self.task_dashboard = QCheckBox()
        self.task_system = QCheckBox()
        self.task_extras = QCheckBox()
        self.task_info = QCheckBox()
        self.task_backup = QCheckBox()
        self.backup_running = QRadioButton()
        self.backup_startup = QRadioButton()
        self.backup_both = QRadioButton()
        self.backup_group = QButtonGroup(self)
        for button in (self.backup_running, self.backup_startup, self.backup_both):
            self.backup_group.addButton(button)
        backup_row = QHBoxLayout()
        backup_row.setContentsMargins(22, 0, 0, 0)
        for button in (self.backup_running, self.backup_startup, self.backup_both):
            backup_row.addWidget(button)
        backup_row.addStretch(1)
        self.delay_label = QLabel()
        self.delay_spin = QDoubleSpinBox()
        self.delay_spin.setRange(0.0, 60.0)
        self.delay_spin.setSingleStep(0.5)
        self.delay_spin.setDecimals(1)
        self.delay_spin.setValue(self.settings.settle_ms / 1000)
        delay_row = QHBoxLayout()
        delay_row.addWidget(self.delay_label)
        delay_row.addWidget(self.delay_spin)
        delay_row.addStretch(1)
        tasks_layout = QVBoxLayout(self.tasks_box)
        for widget in (self.task_login, self.task_dashboard, self.task_system, self.task_extras, self.task_info,
                       self.task_backup):
            tasks_layout.addWidget(widget)
        tasks_layout.addLayout(backup_row)
        tasks_layout.addLayout(delay_row)

        self.output_box = QGroupBox()
        self.output_label = QLabel()
        self.output_edit = QLineEdit()
        self.output_browse = QPushButton()
        self.browser_label = QLabel()
        self.browser_combo = QComboBox()
        self.shot_label = QLabel()
        self.shot_combo = QComboBox()
        self.headless_check = QCheckBox()
        self.debug_check = QCheckBox()
        output_grid = QGridLayout(self.output_box)
        output_grid.addWidget(self.output_label, 0, 0)
        output_grid.addWidget(self.output_edit, 0, 1)
        output_grid.addWidget(self.output_browse, 0, 2)
        output_grid.addWidget(self.browser_label, 1, 0)
        output_grid.addWidget(self.browser_combo, 1, 1, 1, 2)
        output_grid.addWidget(self.shot_label, 2, 0)
        output_grid.addWidget(self.shot_combo, 2, 1, 1, 2)
        output_grid.addWidget(self.headless_check, 3, 0, 1, 3)
        output_grid.addWidget(self.debug_check, 4, 0, 1, 3)

        self.start_button = QPushButton()
        self.start_button.setObjectName("startButton")
        self.stop_button = QPushButton()
        self.stop_button.setObjectName("stopButton")
        self.stop_button.setEnabled(False)
        self.test_button = QPushButton()
        self.discovery_button = QPushButton()
        small_buttons = QHBoxLayout()
        small_buttons.addWidget(self.stop_button)
        small_buttons.addWidget(self.test_button)
        small_buttons.addWidget(self.discovery_button)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(self.credentials)
        left_layout.addWidget(self.tasks_box)
        left_layout.addWidget(self.output_box)
        left_layout.addStretch(1)
        left_layout.addWidget(self.start_button)
        left_layout.addLayout(small_buttons)
        left.setMinimumWidth(380)
        left.setMaximumWidth(430)

        self.devices = DeviceTable(self.registry, self.credentials.profile_names())

        self.progress_box = QGroupBox()
        self.progress_title = QLabel()
        self.progress_title.setObjectName("progressTitle")
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("")
        self.current_label = QLabel()
        self.step_label = QLabel()
        progress_layout = QVBoxLayout(self.progress_box)
        progress_layout.addWidget(self.progress_title)
        progress_layout.addWidget(self.progress_bar)
        progress_layout.addWidget(self.current_label)
        progress_layout.addWidget(self.step_label)

        self.log_box = QGroupBox()
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("logView")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)
        self.log_clear = QPushButton()
        log_layout = QVBoxLayout(self.log_box)
        log_layout.addWidget(self.log_view)
        clear_row = QHBoxLayout()
        clear_row.addStretch(1)
        clear_row.addWidget(self.log_clear)
        log_layout.addLayout(clear_row)

        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(self.devices)
        right.addWidget(self.progress_box)
        right.addWidget(self.log_box)
        right.setStretchFactor(0, 5)
        right.setStretchFactor(1, 0)
        right.setStretchFactor(2, 3)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.addWidget(left)
        layout.addWidget(right, 1)
        self.setCentralWidget(central)
        self.resize(1440, 900)

    def _build_menu(self) -> None:
        bar = self.menuBar()
        self.menu_file = bar.addMenu("")
        self.act_import = QAction(self, triggered=self.devices.import_file)
        self.act_save = QAction(self, triggered=self.devices.save_file)
        self.act_open_output = QAction(self, triggered=self._open_output)
        self.act_exit = QAction(self, triggered=self.close)
        self.menu_file.addActions([self.act_import, self.act_save])
        self.menu_file.addSeparator()
        self.menu_file.addAction(self.act_open_output)
        self.menu_file.addSeparator()
        self.menu_file.addAction(self.act_exit)

        self.menu_tools = bar.addMenu("")
        self.act_discovery = QAction(self, triggered=self._open_discovery)
        self.act_settings = QAction(self, triggered=self._open_settings)
        self.act_drivers = QAction(self, triggered=self._open_drivers_folder)
        self.act_reload = QAction(self, triggered=self._reload_drivers)
        self.act_data = QAction(self, triggered=lambda: open_path(paths.data_dir()))
        self.menu_tools.addActions([self.act_discovery, self.act_settings])
        self.menu_tools.addSeparator()
        self.menu_tools.addActions([self.act_drivers, self.act_reload, self.act_data])

        self.menu_language = bar.addMenu("")
        self.language_group = QActionGroup(self)
        self.language_actions: dict[str, QAction] = {}
        for code, name in i18n.LANGUAGE_NAMES.items():
            action = QAction(name, self, checkable=True)
            action.setData(code)
            action.setChecked(code == self.settings.language)
            action.triggered.connect(lambda _=False, c=code: self.set_language(c))
            self.language_group.addAction(action)
            self.menu_language.addAction(action)
            self.language_actions[code] = action

        self.menu_help = bar.addMenu("")
        self.act_guide = QAction(self, triggered=lambda: self._open_doc("README.md"))
        self.act_adding = QAction(self, triggered=lambda: self._open_doc("docs/ADDING_A_DEVICE.md"))
        self.act_about = QAction(self, triggered=self._about)
        self.menu_help.addActions([self.act_guide, self.act_adding, self.act_about])

    def _connect(self) -> None:
        self.start_button.clicked.connect(lambda: self.start_run(test=False))
        self.stop_button.clicked.connect(self.stop_run)
        self.test_button.clicked.connect(lambda: self.start_run(test=True))
        self.discovery_button.clicked.connect(self._open_discovery)
        self.output_browse.clicked.connect(self._browse_output)
        self.log_clear.clicked.connect(self.log_view.clear)
        self.task_backup.toggled.connect(self._update_backup_radios)
        self.shot_combo.currentIndexChanged.connect(self._update_headless)
        self.credentials.profiles_changed.connect(self.devices.set_profiles)
        self.devices.test_requested.connect(lambda row: self.start_run(test=True, row=row))
        self.devices.status_message.connect(lambda text: self.statusBar().showMessage(text, 8000))
        s = self.signals
        s.run_started.connect(self._on_run_started)
        s.device_started.connect(self._on_device_started)
        s.step_started.connect(self._on_step_started)
        s.device_finished.connect(self._on_device_finished)
        s.manual_action.connect(self._on_manual_action)
        s.run_finished.connect(self._on_run_finished)
        s.log_line.connect(self._append_log)

    # ==== persistence ===========================================================================
    def _load_state(self) -> None:
        tasks = self.settings.tasks or {}
        self.task_dashboard.setChecked(tasks.get("dashboard", True))
        self.task_system.setChecked(tasks.get("system_info", True))
        self.task_extras.setChecked(tasks.get("extras", True))
        self.task_info.setChecked(tasks.get("collect_info", True))
        self.task_backup.setChecked(tasks.get("backup", True))
        sources = tuple(tasks.get("backup_sources", ["running"]))
        by_sources = {("running",): self.backup_running, ("startup",): self.backup_startup}
        by_sources.get(sources, self.backup_both).setChecked(True)
        self._update_backup_radios()
        self.output_edit.setText(str(self.settings.resolved_output_dir()))
        self.headless_check.setChecked(self.settings.headless)
        self.debug_check.setChecked(self.settings.debug)
        last = paths.data_dir() / LAST_DEVICES_FILE
        if last.exists():
            try:
                self.devices.set_devices(load_device_file(last, resolve_type=self.registry.resolve).devices)
            except OSError:
                pass

    def _save_state(self) -> None:
        self.settings.tasks = {
            "dashboard": self.task_dashboard.isChecked(),
            "system_info": self.task_system.isChecked(),
            "extras": self.task_extras.isChecked(),
            "collect_info": self.task_info.isChecked(),
            "backup": self.task_backup.isChecked(),
            "backup_sources": self._backup_sources(),
        }
        output = self.output_edit.text().strip()
        # Keep "" for the default so a copied portable folder follows each user's own Documents folder.
        self.settings.output_dir = "" if not output or Path(output) == paths.default_output_dir() else output
        self.settings.browser = BROWSERS[max(0, self.browser_combo.currentIndex())]
        self.settings.settle_ms = int(round(self.delay_spin.value() * 1000))
        self.settings.screenshot_mode = SHOT_MODES[max(0, self.shot_combo.currentIndex())]
        self.settings.headless = self.headless_check.isChecked()
        self.settings.debug = self.debug_check.isChecked()
        self.settings.credential_profiles = self.credentials.profiles_for_settings()
        save_settings(self.settings)
        try:
            save_device_file(paths.data_dir() / LAST_DEVICES_FILE, self.devices.devices())
        except OSError:
            pass

    # ==== translation ===========================================================================
    def set_language(self, code: str) -> None:
        self.settings.language = code
        i18n.set_language(code)
        self.language_actions[code].setChecked(True)
        self.retranslate()
        save_settings(self.settings)

    def retranslate(self) -> None:
        self.setWindowTitle(f"{tr('app.title')} {__version__}")
        self.menu_file.setTitle(tr("menu.file"))
        self.menu_tools.setTitle(tr("menu.tools"))
        self.menu_language.setTitle(tr("menu.language"))
        self.menu_help.setTitle(tr("menu.help"))
        for action, key in ((self.act_import, "action.import_devices"), (self.act_save, "action.save_devices"),
                            (self.act_open_output, "action.open_output"), (self.act_exit, "action.exit"),
                            (self.act_discovery, "action.discovery"), (self.act_settings, "action.settings"),
                            (self.act_drivers, "action.open_drivers_folder"), (self.act_reload, "action.reload_drivers"),
                            (self.act_data, "action.open_data_folder"), (self.act_guide, "action.user_guide"),
                            (self.act_adding, "action.adding_device"), (self.act_about, "action.about")):
            action.setText(tr(key))
        self.credentials.retranslate()
        self.tasks_box.setTitle(tr("group.tasks"))
        self.task_login.setText(tr("task.login"))
        self.task_dashboard.setText(tr("task.dashboard"))
        self.task_system.setText(tr("task.system_info"))
        self.task_extras.setText(tr("task.extras"))
        self.task_info.setText(tr("task.collect_info"))
        self.task_backup.setText(tr("task.backup"))
        self.backup_running.setText(tr("task.backup_running"))
        self.backup_startup.setText(tr("task.backup_startup"))
        self.backup_both.setText(tr("task.backup_both"))
        self.delay_label.setText(tr("task.delay"))
        self.delay_spin.setSuffix(" " + tr("task.delay_unit"))
        self.delay_spin.setToolTip(tr("task.delay_tip"))
        self.delay_label.setToolTip(tr("task.delay_tip"))
        self.output_box.setTitle(tr("group.output"))
        self.output_label.setText(tr("output.folder"))
        self.output_browse.setText(tr("output.browse"))
        self.browser_label.setText(tr("output.browser"))
        current = BROWSERS.index(self.settings.browser) if self.settings.browser in BROWSERS else 0
        if self.browser_combo.count():
            current = self.browser_combo.currentIndex()
        self.browser_combo.clear()
        self.browser_combo.addItems([tr(f"browser.{b}") for b in BROWSERS])
        self.browser_combo.setCurrentIndex(current)
        self.shot_label.setText(tr("output.screenshot"))
        shot = self.shot_combo.currentIndex() if self.shot_combo.count() else (
            SHOT_MODES.index(self.settings.screenshot_mode) if self.settings.screenshot_mode in SHOT_MODES else 0)
        self.shot_combo.blockSignals(True)
        self.shot_combo.clear()
        self.shot_combo.addItems([tr(f"shot.{m}") for m in SHOT_MODES])
        self.shot_combo.setCurrentIndex(shot)
        self.shot_combo.blockSignals(False)
        self.shot_combo.setToolTip(tr("shot.tip"))
        self.headless_check.setText(tr("output.headless"))
        self._update_headless()
        self.debug_check.setText(tr("output.debug"))
        self.start_button.setText(tr("btn.start"))
        self._set_stop_text()
        self.test_button.setText(tr("btn.test_one"))
        self.discovery_button.setText(tr("btn.discovery"))
        self.devices.retranslate()
        self.progress_box.setTitle(tr("group.progress"))
        self.log_box.setTitle(tr("group.log"))
        self.log_clear.setText(tr("log.clear"))
        if self.worker is None:
            self.progress_title.setText(tr("progress.idle"))

    def _set_stop_text(self) -> None:
        forced = self.stop_token is not None and self.stop_token.stop_requested
        self.stop_button.setText(tr("btn.force_stop") if forced else tr("btn.stop"))

    # ==== run control ===========================================================================
    def _backup_sources(self) -> list[str]:
        if self.backup_startup.isChecked():
            return ["startup"]
        if self.backup_both.isChecked():
            return ["running", "startup"]
        return ["running"]

    def _screen_mode(self) -> bool:
        return SHOT_MODES[max(0, self.shot_combo.currentIndex())] == "screen"

    def _update_headless(self) -> None:
        """A hidden browser cannot appear on a full-screen capture."""
        screen_mode = self._screen_mode()
        self.headless_check.setEnabled(not screen_mode and self.worker is None)
        self.headless_check.setToolTip(tr("shot.headless_disabled") if screen_mode else "")

    def _update_backup_radios(self) -> None:
        for button in (self.backup_running, self.backup_startup, self.backup_both):
            button.setEnabled(self.task_backup.isChecked() and self.worker is None)

    def _tasks(self) -> TaskSelection:
        return TaskSelection(
            dashboard=self.task_dashboard.isChecked(),
            system_info=self.task_system.isChecked(),
            extras=self.task_extras.isChecked(),
            collect_info=self.task_info.isChecked(),
            backup=self.task_backup.isChecked(),
            backup_sources=self._backup_sources(),
        )

    def start_run(self, test: bool = False, row: int | None = None) -> None:
        if self.worker is not None:
            return
        all_devices = self.devices.devices()
        if not all_devices:
            QMessageBox.warning(self, tr("app.title"), tr("msg.no_devices"))
            return
        if test:
            row = self.devices.current_row() if row is None else row
            if row is None:
                QMessageBox.warning(self, tr("app.title"), tr("msg.select_device"))
                return
            indexes = [row]
        else:
            indexes = list(range(len(all_devices)))
        devices = [all_devices[i] for i in indexes]
        problem = self.credentials.validate({d.credential for d in devices})
        if problem:
            QMessageBox.warning(self, tr("app.title"), problem)
            return
        output_root = Path(self.output_edit.text().strip() or str(paths.default_output_dir()))
        if not paths.is_writable_dir(output_root):
            QMessageBox.critical(self, tr("app.title"), tr("msg.output_not_writable", path=output_root))
            return

        self._save_state()
        self.run_indexes = indexes
        request = RunRequest(devices=devices, credentials=self.credentials.credentials(), tasks=self._tasks(),
                             settings=self.settings, output_root=output_root, mode="test" if test else "batch")
        self.log_handler.setLevel(logging.DEBUG if (test or self.settings.debug) else logging.INFO)
        if test and self.settings.headless and not self._screen_mode():
            self._append_log("INFO", tr("msg.headless_test"))
        if self._screen_mode():
            self.settings.headless = False
            self._append_log("WARNING", tr("shot.running_note"))
        self.devices.reset_statuses(indexes)
        self.stop_token = StopToken()
        self.worker = RunWorker(request, self.stop_token, self.signals, self.registry)
        self.worker.finished.connect(self._on_worker_finished)
        self.total, self.done = len(devices), 0
        self.progress_bar.setRange(0, self.total)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("%v / %m")
        self.progress_title.setText(tr("progress.starting"))
        self._set_running(True)
        self.minimized_for_run = self._screen_mode()
        if self.minimized_for_run:
            self.showMinimized()  # keep the tool out of the screenshots
        self.worker.start()

    def stop_run(self) -> None:
        if self.stop_token is None:
            return
        if self.stop_token.stop_requested:
            self.stop_token.request_force_stop()
            self.step_label.setText(tr("progress.force_stopping"))
            self.stop_button.setEnabled(False)
        else:
            self.stop_token.request_stop()
            self.step_label.setText(tr("progress.stopping"))
        self._set_stop_text()

    def _set_running(self, running: bool) -> None:
        for widget in (self.start_button, self.test_button, self.discovery_button, self.tasks_box, self.output_box,
                       self.act_import, self.act_discovery, self.act_settings, self.act_reload):
            widget.setEnabled(not running)
        self.stop_button.setEnabled(running)
        self.credentials.set_running(running)
        self.devices.set_running(running)
        self._update_backup_radios()
        self._update_headless()
        self._set_stop_text()

    # ==== runner signals ========================================================================
    def _row(self, index: int) -> int:
        return self.run_indexes[index] if 0 <= index < len(self.run_indexes) else -1

    def _on_run_started(self, run_dir: str, total: int) -> None:
        self.last_run_dir = Path(run_dir)
        self.devices.run_dir = self.last_run_dir
        self.progress_title.setText(tr("progress.device", current=0, total=total))

    def _on_device_started(self, index: int) -> None:
        row = self._row(index)
        device = self.devices.devices()[row]
        self.devices.set_status(row, "PROCESSING")
        self.progress_title.setText(tr("progress.device", current=index + 1, total=self.total))
        self.current_label.setText(tr("progress.current", host=device.address))
        self.step_label.setText("")

    def _on_step_started(self, index: int, kind: str, ref: str, title: str) -> None:
        text = i18n.step_title(kind, ref, title)
        if not (self.stop_token and self.stop_token.stop_requested):
            self.step_label.setText(tr("progress.step", step=text))
        self.devices.set_details(self._row(index), text + "…")

    def _on_device_finished(self, index: int, result: DeviceResult) -> None:
        self.done += 1
        self.progress_bar.setValue(self.done)
        if result.error_code:
            details = i18n.error_text(result.error_code, result.error_detail)
        else:
            details = " · ".join(x for x in (result.identity.model, result.identity.firmware, result.identity.hostname) if x)
        self.devices.set_status(self._row(index), str(result.status), details, result.output_dir)

    def _on_manual_action(self, index: int, code: str) -> None:
        device = self.devices.devices()[self._row(index)]
        box = QMessageBox(QMessageBox.Icon.Information, tr("app.title"),
                          tr("msg.mfa", host=device.address, seconds=int(self.settings.timeouts.manual_login_s)),
                          parent=self)
        box.setModal(False)
        box.show()

    def _on_run_finished(self, summary: RunSummary) -> None:
        if self.minimized_for_run:
            self.minimized_for_run = False
            self.showNormal()
            self.raise_()
            self.activateWindow()
        self.progress_title.setText(tr("progress.finished"))
        self.step_label.setText("")
        self.current_label.setText("")
        if summary.run_dir:
            self.last_run_dir = summary.run_dir
        SummaryDialog(summary, self).exec()

    def _on_worker_finished(self) -> None:
        self.worker = None
        self.stop_token = None
        self._set_running(False)

    def _append_log(self, level: str, line: str) -> None:
        color = LOG_COLORS.get(level, "")
        text = html.escape(line)
        self.log_view.appendHtml(f'<span style="color:{color}">{text}</span>' if color else text)

    # ==== menu actions ==========================================================================
    def _browse_output(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("output.folder"), self.output_edit.text())
        if folder:
            self.output_edit.setText(folder)

    def _open_output(self) -> None:
        open_path(self.last_run_dir or Path(self.output_edit.text()))

    def _open_settings(self) -> None:
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec():
            new = dialog.result_settings()
            language_changed = new.language != self.settings.language
            self.settings = new
            if language_changed:
                self.set_language(new.language)
            save_settings(self.settings)

    def _open_discovery(self) -> None:
        row = self.devices.current_row()
        device = self.devices.devices()[row] if row is not None else None
        settings = self.settings
        settings.browser = BROWSERS[max(0, self.browser_combo.currentIndex())]
        DiscoveryDialog(settings, self.registry, self.credentials.credentials(), device, self).exec()

    def _open_drivers_folder(self) -> None:
        folder = paths.external_drivers_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        open_path(folder)

    def _reload_drivers(self) -> None:
        self.registry = default_registry(reload=True)
        self.devices.set_registry(self.registry)
        message = tr("msg.drivers_reloaded", n=len(self.registry.all()))
        if self.registry.load_errors:
            message += "\n\n" + tr("msg.driver_errors", errors="\n".join(self.registry.load_errors))
        QMessageBox.information(self, tr("app.title"), message)

    def _open_doc(self, relative: str) -> None:
        path = paths.app_dir() / relative
        if path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        else:
            QMessageBox.information(self, tr("app.title"), tr("msg.file_missing", path=path))

    def _about(self) -> None:
        QMessageBox.about(self, tr("action.about"), tr("msg.about", app=APP_TITLE, version=__version__))

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.worker is not None:
            if QMessageBox.question(self, tr("app.title"), tr("msg.running_exit")) != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            if self.stop_token is not None:
                self.stop_token.request_force_stop()
            self.worker.wait(60000)
        self._save_state()
        get_logger().removeHandler(self.log_handler)
        super().closeEvent(event)
