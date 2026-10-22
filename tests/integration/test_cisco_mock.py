"""End-to-end: real Edge/Chrome (headless) against the mock SG350 / SG300 HTTPS UIs."""

from __future__ import annotations

import csv
import socket
from pathlib import Path

import pytest

from maintenance_tool.core.browser import installed_browsers
from maintenance_tool.core.models import Credentials, Device, DeviceStatus, RunRequest, StepStatus, TaskSelection
from maintenance_tool.core.runner import BatchRunner
from mock_devices.cisco_sb.server import MockSwitch

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not installed_browsers(), reason="Edge or Chrome is required"),
]

TEST_PASSWORD = "Mock-Pass-2468"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def sg350():
    with MockSwitch("sg350", password=TEST_PASSWORD) as switch:
        yield switch


@pytest.fixture(scope="module")
def sg300():
    with MockSwitch("sg300", password=TEST_PASSWORD) as switch:
        yield switch


def headless(settings):
    settings.headless = True
    settings.settle_ms = 200
    return settings


def test_full_batch_against_mock_switches(fast_settings, sg350, sg300):
    settings = headless(fast_settings)
    settings.debug = True  # DEBUG lines in run.log ("found by …")
    offline = free_port()
    devices = [
        Device("127.0.0.1", sg350.port, driver_id="cisco_sb", name="SG350 mock"),
        Device("127.0.0.1", sg300.port, driver_id="auto", name="SG300 mock"),  # type detected from the login page
        Device("localhost", sg350.port, driver_id="cisco_sb", credential="Wrong"),
        Device("127.0.0.1", offline, driver_id="cisco_sb"),
    ]
    creds = {
        "Default": Credentials("Default", "admin", TEST_PASSWORD),
        "Wrong": Credentials("Wrong", "admin", "not-the-password"),
    }
    request = RunRequest(devices=devices, credentials=creds,
                         tasks=TaskSelection(backup_sources=["running", "startup"]),
                         settings=settings, output_root=Path(settings.output_dir))
    summary = BatchRunner(request).run()
    r350, r300, wrong, off = summary.results

    assert r350.status == DeviceStatus.SUCCESS, [(s.id, s.status, s.message) for s in r350.steps]
    assert r300.status == DeviceStatus.SUCCESS, [(s.id, s.status, s.message) for s in r300.steps]
    assert wrong.status == DeviceStatus.FAILED and wrong.error_code == "LOGIN_FAILED"
    assert off.status == DeviceStatus.FAILED and off.error_code == "DEVICE_OFFLINE"

    run_dir = summary.run_dir
    for res in (r350, r300):
        names = {Path(f).name for f in res.files()}
        assert {"01_Dashboard.png", "02_System_Information.png", "03_Running-Config.cfg", "04_Startup-Config.cfg"} <= names
        for rel in res.files():
            assert (run_dir / rel).stat().st_size > 100
        assert "config-file-header" in (run_dir / res.output_dir / "03_Running-Config.cfg").read_text(encoding="utf-8")
        assert res.get_step("logout").status == StepStatus.SUCCESS

    assert r350.identity.model == "SG350-28" and r350.identity.firmware == "2.5.9.54"
    assert r350.identity.facts["System Description"].startswith("SG350-28 28-Port")
    assert r350.duration_s < 30 and r300.duration_s < 30  # no long waits for menus that do not exist
    assert r350.identity.hostname == "switch-mock-01" and r350.identity.serial == "DNI2233445X"
    assert r300.driver_id == "cisco_sb" and r300.identity.variant == "sg300"
    assert r300.identity.firmware == "1.4.11.5"
    assert "Getting Started" in r300.get_step("evidence:dashboard").found_by  # SG300 has no Dashboard page
    assert r350.unconfirmed_selectors  # the Cisco selectors are still unverified on real hardware

    # Safety: the dangerous default options were never submitted and every session was closed.
    for switch in (sg350, sg300):
        assert switch.state.danger_hits == []
        assert switch.state.logouts == switch.state.logins
    assert sorted(sg350.state.backups) == ["running", "startup"]

    rows = list(csv.DictReader(open(run_dir / "Maintenance_Log.csv", encoding="utf-8-sig")))
    assert [r["Overall Status"] for r in rows] == ["SUCCESS", "SUCCESS", "FAILED", "FAILED"]
    assert rows[0]["Configuration Backup"] == "SUCCESS (2/2)"
    assert (run_dir / "Report.html").is_file() and (run_dir / "Report.xlsx").is_file()
    log_text = (run_dir / "run.log").read_text(encoding="utf-8")
    assert TEST_PASSWORD not in log_text and "AUDIT POST" in log_text
    # The dashboard is only "ready" once the widget iframes have content, never from the previous page.
    ready_lines = [line for line in log_text.splitlines() if "ready.dashboard found by" in line]
    assert any("(frame iframe_" in line for line in ready_lines), ready_lines
    assert "Waiting 3200 ms" in log_text  # GUI delay (200 ms here) + settle.dashboard (3000 ms)
    # The real SG350 Apply control is an <a id="defaultButton"> inside a table.
    assert "Click 'Apply" in log_text


def test_test_mode_writes_debug_dumps(fast_settings, sg350):
    settings = headless(fast_settings)
    settings.slow_mo_ms = 0
    request = RunRequest(
        devices=[Device("127.0.0.1", sg350.port, driver_id="cisco_sb")],
        credentials={"Default": Credentials("Default", "admin", TEST_PASSWORD)},
        tasks=TaskSelection(extras=False, backup=False, collect_info=False, system_info=False),
        settings=settings, output_root=Path(settings.output_dir), mode="test",
    )
    # Test mode normally shows the browser window; keep the automated test headless.
    summary = BatchRunner(request, headless_override=True).run()
    res = summary.results[0]
    assert res.status == DeviceStatus.SUCCESS
    debug = summary.run_dir / res.output_dir / "debug"
    assert any(p.suffix == ".html" for p in debug.iterdir())
    for p in debug.glob("*.html"):
        assert TEST_PASSWORD not in p.read_text(encoding="utf-8")
