from __future__ import annotations

import csv
import json
import zipfile
from pathlib import Path

import pytest

from fakes import GOOD_PASSWORD, OFFLINE_HOST, FakeBrowserManager, FakeDriver, fake_registry, fake_tcp_check
from maintenance_tool.core.models import Credentials, Device, DeviceStatus, RunRequest, StepStatus, TaskSelection
from maintenance_tool.core.runner import BatchRunner, RunnerEvents
from maintenance_tool.core.stop import StopToken


@pytest.fixture(autouse=True)
def _reset_fakes():
    FakeDriver.behaviour = {}
    FakeDriver.calls = []
    FakeBrowserManager.fail_start = False
    yield


def make_request(settings, devices, tasks=None, bad_password="wrong-pass-123"):
    creds = {
        "Default": Credentials("Default", "admin", GOOD_PASSWORD),
        "Bad": Credentials("Bad", "admin", bad_password),
    }
    return RunRequest(devices=devices, credentials=creds, tasks=tasks or TaskSelection(),
                      settings=settings, output_root=Path(settings.output_dir))


def run(request, events=None, stop=None):
    runner = BatchRunner(request, events=events, stop=stop, registry=fake_registry(),
                         browser_factory=FakeBrowserManager, tcp_check=fake_tcp_check)
    return runner.run()


def test_batch_continues_after_failures(fast_settings):
    devices = [
        Device("192.168.1.10", driver_id="fake"),
        Device("192.168.1.11", driver_id="fake", credential="Bad"),
        Device(OFFLINE_HOST, driver_id="fake"),
        Device("192.168.1.12", driver_id="fake"),
    ]
    summary = run(make_request(fast_settings, devices))
    statuses = [r.status for r in summary.results]
    assert statuses == [DeviceStatus.SUCCESS, DeviceStatus.FAILED, DeviceStatus.FAILED, DeviceStatus.SUCCESS]
    assert summary.results[1].error_code == "LOGIN_FAILED"
    assert summary.results[2].error_code == "DEVICE_OFFLINE"
    # wrong credentials are never retried
    assert FakeDriver.calls.count(("login", "192.168.1.11")) == 1
    # every successful device logs out
    assert ("logout", "192.168.1.10") in FakeDriver.calls and ("logout", "192.168.1.12") in FakeDriver.calls

    run_dir = summary.run_dir
    ok = summary.results[0]
    for rel in ok.files():
        assert (run_dir / rel).is_file()
    assert {Path(f).name for f in ok.files()} == {"01_Dashboard.png", "02_System_Information.png", "05_HA_Status.png", "03_Running-Config.cfg"}
    assert ok.identity.model == "FK-100"

    rows = list(csv.reader(open(run_dir / "Maintenance_Log.csv", encoding="utf-8-sig")))
    assert rows[0][:2] == ["Timestamp", "IP Address"]
    assert len(rows) == 5
    assert rows[2][-3] == "FAILED" and "Login failed" in rows[2][-2]
    assert rows[3][rows[0].index("Login")] == "FAILED"
    assert rows[3][rows[0].index("Configuration Backup")] == "SKIPPED"

    result = json.loads((run_dir / ok.output_dir / "result.json").read_text(encoding="utf-8"))
    assert result["status"] == "SUCCESS" and result["identity"]["serial"] == "SN123"
    assert (run_dir / "Report.html").is_file() and (run_dir / "Report.xlsx").is_file()
    assert (run_dir / "run.log").is_file()


def test_transient_failure_is_retried_once(fast_settings):
    FakeDriver.behaviour = {"192.168.1.10": {"evidence_fail": {"dashboard": 1, "system_info": 5}}}
    summary = run(make_request(fast_settings, [Device("192.168.1.10", driver_id="fake")]))
    res = summary.results[0]
    dash = res.get_step("evidence:dashboard")
    sysinfo = res.get_step("evidence:system_info")
    assert dash.status == StepStatus.SUCCESS and dash.attempts == 2
    assert sysinfo.status == StepStatus.FAILED and sysinfo.attempts == 2 and sysinfo.error_code == "PAGE_NOT_FOUND"
    # one failed evidence page does not block the backup
    assert res.get_step("backup:running").status == StepStatus.SUCCESS
    assert res.status == DeviceStatus.FAILED


def test_stop_between_devices_skips_the_rest(fast_settings):
    stop = StopToken()

    class Events(RunnerEvents):
        def device_finished(self, index, result):
            if index == 0:
                stop.request_stop()

    devices = [Device(f"192.168.1.{i}", driver_id="fake") for i in range(10, 13)]
    summary = run(make_request(fast_settings, devices), events=Events(), stop=stop)
    assert [r.status for r in summary.results] == [DeviceStatus.SUCCESS, DeviceStatus.SKIPPED, DeviceStatus.SKIPPED]
    assert summary.stopped


def test_stop_during_device_finishes_step_then_logs_out(fast_settings):
    stop = StopToken()
    FakeDriver.behaviour = {"192.168.1.10": {"hook": lambda name: stop.request_stop() if name == "open:system_info" else None}}
    summary = run(make_request(fast_settings, [Device("192.168.1.10", driver_id="fake"), Device("192.168.1.11", driver_id="fake")]), stop=stop)
    res = summary.results[0]
    assert res.get_step("evidence:system_info").status == StepStatus.SUCCESS  # current step completes
    assert res.get_step("evidence:ha").status == StepStatus.SKIPPED
    assert res.get_step("backup:running").status == StepStatus.SKIPPED
    assert res.get_step("logout").status == StepStatus.SUCCESS
    assert res.status == DeviceStatus.STOPPED
    assert summary.results[1].status == DeviceStatus.SKIPPED


def test_unknown_driver_and_unsupported_backup_source(fast_settings):
    tasks = TaskSelection(backup_sources=["running", "startup"])
    summary = run(make_request(fast_settings, [Device("192.168.1.10", driver_id="fake"),
                                               Device("192.168.1.20", driver_id="no_such_driver")], tasks))
    ok, unknown = summary.results
    assert ok.status == DeviceStatus.SUCCESS
    assert ok.get_step("backup:startup").status == StepStatus.NOT_SUPPORTED
    assert unknown.status == DeviceStatus.FAILED and unknown.error_code == "UNKNOWN_DEVICE_TYPE"


def test_browser_launch_failure_fails_everything_once(fast_settings):
    FakeBrowserManager.fail_start = True
    devices = [Device(f"192.168.1.{i}", driver_id="fake") for i in range(10, 13)]
    summary = run(make_request(fast_settings, devices))
    assert all(r.status == DeviceStatus.FAILED and r.error_code == "BROWSER_LAUNCH_FAILED" for r in summary.results)
    assert summary.fatal_error.startswith("BROWSER_LAUNCH_FAILED")


def test_passwords_never_reach_any_output(fast_settings):
    bad = "Another-Secret-777"
    devices = [Device("192.168.1.10", driver_id="fake"), Device("192.168.1.11", driver_id="fake", credential="Bad")]
    summary = run(make_request(fast_settings, devices, bad_password=bad))
    for path in summary.run_dir.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix == ".xlsx":
            with zipfile.ZipFile(path) as zf:
                blob = b"".join(zf.read(n) for n in zf.namelist())
        else:
            blob = path.read_bytes()
        assert GOOD_PASSWORD.encode() not in blob, path
        assert bad.encode() not in blob, path
    log_text = (summary.run_dir / "run.log").read_text(encoding="utf-8")
    assert "with password ***" in log_text


def test_driver_bug_fails_only_that_device(fast_settings):
    def boom(name):
        if name == "login":
            raise RuntimeError("bug in a drop-in driver")

    FakeDriver.behaviour = {"192.168.1.10": {"hook": boom}}
    summary = run(make_request(fast_settings, [Device("192.168.1.10", driver_id="fake"), Device("192.168.1.11", driver_id="fake")]))
    broken, fine = summary.results
    assert broken.status == DeviceStatus.FAILED and broken.error_code == "INTERNAL_ERROR"
    assert broken.get_step("login").status == StepStatus.FAILED
    assert fine.status == DeviceStatus.SUCCESS


def test_auto_type_without_match_is_unknown(fast_settings):
    summary = run(make_request(fast_settings, [Device("192.168.1.10")]))
    res = summary.results[0]
    assert res.status == DeviceStatus.FAILED and res.error_code == "UNKNOWN_DEVICE_TYPE"
