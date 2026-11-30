"""Offscreen GUI smoke test: builds the main window in both languages and saves screenshots for review."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":  # the offscreen platform has no font database of its own
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

from PySide6.QtWidgets import QApplication  # noqa: E402

from fakes import FakeDriver, fake_registry  # noqa: E402
from maintenance_tool import i18n  # noqa: E402
from maintenance_tool.core.models import Device, DeviceIdentity, DeviceResult, DeviceStatus  # noqa: E402
from maintenance_tool.core.settings import AppSettings  # noqa: E402
from maintenance_tool.drivers.cisco_sb.driver import CiscoSBDriver  # noqa: E402
from maintenance_tool.gui.style import STYLESHEET  # noqa: E402

pytestmark = pytest.mark.gui


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    instance.setStyleSheet(STYLESHEET)
    yield instance


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    from maintenance_tool.core import paths
    from maintenance_tool.gui import main_window as mw

    monkeypatch.setattr(paths, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(mw, "save_settings", lambda settings: None)
    registry = fake_registry()
    registry.register(CiscoSBDriver)
    settings = AppSettings(language="vi", output_dir=str(tmp_path / "out"), screenshot_mode="page")
    i18n.set_language("vi")
    win = mw.MainWindow(settings, registry)
    win.devices.add_devices([
        Device("192.168.1.10", driver_id="cisco_sb", name="Core-SW-01", site="HQ"),
        Device("192.168.1.11", driver_id="cisco_sb", name="Access-SW-02", site="HQ"),
        Device("10.10.20.1", 8443, driver_id="auto", name="FW-01", site="Branch"),
    ])
    yield win
    win.close()


def _screens_dir() -> Path:
    folder = Path(os.environ.get("MT_SCREENSHOT_DIR", Path(__file__).resolve().parents[2] / "build" / "screens"))
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def test_main_window_builds_in_both_languages(window):
    window.devices.set_status(0, "SUCCESS", "SG350-28 · 2.5.9.54 · switch-01")
    window.devices.set_status(1, "FAILED", i18n.error_text("LOGIN_FAILED", "invalid password"))
    window.devices.set_status(2, "PROCESSING", i18n.step_title("backup", "running", "Running Configuration backup"))
    window.resize(1440, 900)
    window.show()
    assert window.start_button.text() == "BẮT ĐẦU BẢO TRÌ"
    window.grab().save(str(_screens_dir() / "main_vi.png"))
    window.set_language("en")
    assert window.start_button.text() == "START MAINTENANCE"
    assert window.devices.table.horizontalHeaderItem(1).text() == "Host[:port]"
    window.grab().save(str(_screens_dir() / "main_en.png"))
    window.set_language("vi")


def test_credentials_profiles_and_validation(window):
    panel = window.credentials
    assert panel.validate({"Default"}) == i18n.tr("msg.no_username", profile="Default")
    panel.user_edit.setText("admin")
    panel.pass_edit.setText("secret-value")
    assert panel.validate({"Default"}) is None
    creds = panel.credentials()
    assert creds["Default"].password == "secret-value"
    assert all(p.username == "admin" for p in panel.profiles_for_settings() if p.name == "Default")
    assert "secret-value" not in repr(panel.profiles_for_settings())


def test_device_table_roundtrip(window):
    devices = window.devices.devices()
    assert [d.address for d in devices] == ["192.168.1.10", "192.168.1.11", "10.10.20.1:8443"]
    assert FakeDriver.id in [cls.id for cls in window.registry.all()]
    window.devices.table.selectRow(0)
    window.devices.remove_selected()
    assert len(window.devices.devices()) == 2


@pytest.mark.integration
def test_gui_run_against_mock_switch(window, monkeypatch):
    """START button -> worker thread -> runner -> Qt signals -> table, with a real (headless) browser."""
    import time

    from maintenance_tool.core.browser import installed_browsers
    from maintenance_tool.gui import main_window as mw
    from mock_devices.cisco_sb.server import MockSwitch

    if not installed_browsers():
        pytest.skip("Edge or Chrome is required")
    summaries = []

    class NonBlockingSummary:
        def __init__(self, summary, parent=None):
            summaries.append(summary)

        def exec(self):
            return 0

    monkeypatch.setattr(mw, "SummaryDialog", NonBlockingSummary)
    password = "Gui-Test-Pass-135"
    with MockSwitch("sg350", password=password) as switch:
        window.devices.set_devices([Device("127.0.0.1", switch.port, driver_id="cisco_sb", name="mock")])
        window.credentials.user_edit.setText("admin")
        window.credentials.pass_edit.setText(password)
        window.headless_check.setChecked(True)
        window.task_backup.setChecked(True)
        window.backup_both.setChecked(True)
        window.start_run()
        assert window.worker is not None and not window.start_button.isEnabled()
        deadline = time.monotonic() + 120
        while window.worker is not None and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(0.05)
        QApplication.processEvents()
    assert window.worker is None and window.start_button.isEnabled()
    assert summaries and summaries[0].success == 1
    assert window.devices._rows[0].status == "SUCCESS"
    assert "SG350-28" in window.devices._rows[0].details
    assert "Maintenance finished" in window.log_view.toPlainText() or "Bảo trì" in window.log_view.toPlainText()
    assert password not in window.log_view.toPlainText()


def test_dialogs_build(window):
    from maintenance_tool.gui.device_table import AddDevicesDialog
    from maintenance_tool.gui.discovery_dialog import DiscoveryDialog
    from maintenance_tool.gui.settings_dialog import SettingsDialog

    settings_dialog = SettingsDialog(window.settings, window)
    settings_dialog.language.setCurrentIndex(settings_dialog.language.findData("en"))
    settings_dialog.retries.setValue(2)
    result = settings_dialog.result_settings()
    assert result.language == "en" and result.retries == 2 and window.settings.retries == 1  # edits a copy

    discovery = DiscoveryDialog(window.settings, window.registry, window.credentials.credentials(),
                                window.devices.devices()[0], window)
    assert discovery.host_edit.text() == "192.168.1.10" and discovery.type_combo.currentData() == "cisco_sb"
    discovery.show()
    discovery.grab().save(str(_screens_dir() / "discovery_vi.png"))
    discovery.close()

    add = AddDevicesDialog(window.registry, ["Default"], window.devices.devices(), parent=window)
    add.text.setPlainText("192.168.1.10\n192.168.1.50\n10.0.0.1:8443, sg350, New-SW, Lab")
    add.accept()
    assert [d.address for d in add.result.devices] == ["192.168.1.50", "10.0.0.1:8443"]
    assert add.result.devices[1].driver_id == "cisco_sb" and add.result.duplicates == 1


def test_summary_dialog(app, tmp_path):
    from maintenance_tool.core.models import RunSummary
    from maintenance_tool.gui.summary_dialog import SummaryDialog

    results = [DeviceResult(index=0, device=Device("192.168.1.10"), status=DeviceStatus.SUCCESS, identity=DeviceIdentity()),
               DeviceResult(index=1, device=Device("192.168.1.11"), status=DeviceStatus.FAILED)]
    dialog = SummaryDialog(RunSummary(run_dir=tmp_path, started="", results=results))
    dialog.show()
    dialog.grab().save(str(_screens_dir() / "summary_vi.png"))
    assert dialog.folder_button.isEnabled() and not dialog.html_button.isEnabled()
