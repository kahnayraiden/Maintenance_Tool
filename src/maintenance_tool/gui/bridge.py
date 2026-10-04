"""Glue between the automation thread (BatchRunner / DiscoverySession) and the Qt GUI thread."""

from __future__ import annotations

import logging
import traceback

from PySide6.QtCore import QObject, QThread, Signal

from maintenance_tool.core.discovery import DiscoveryEvents, DiscoverySession
from maintenance_tool.core.logging_setup import RedactingFormatter
from maintenance_tool.core.models import DeviceResult, RunRequest, RunSummary, StepResult, now_str
from maintenance_tool.core.runner import BatchRunner, RunnerEvents
from maintenance_tool.core.stop import StopToken
from maintenance_tool.drivers.registry import DriverRegistry

log = logging.getLogger("maintenance_tool")


class RunnerSignals(QObject):
    run_started = Signal(str, int)
    device_started = Signal(int)
    step_started = Signal(int, str, str, str)  # index, kind, ref, title
    device_finished = Signal(int, object)  # DeviceResult
    manual_action = Signal(int, str)
    run_finished = Signal(object)  # RunSummary
    log_line = Signal(str, str)  # level name, formatted line
    discovery_status = Signal(str, str)  # code, detail
    discovery_snapshots = Signal(int)


class QtRunnerEvents(RunnerEvents):
    def __init__(self, signals: RunnerSignals):
        self.signals = signals
        self.finished = False

    def run_started(self, run_dir, total: int) -> None:
        self.signals.run_started.emit(str(run_dir), total)

    def device_started(self, index: int, result: DeviceResult) -> None:
        self.signals.device_started.emit(index)

    def step_started(self, index: int, step: StepResult) -> None:
        self.signals.step_started.emit(index, step.kind, step.ref, step.title)

    def device_finished(self, index: int, result: DeviceResult) -> None:
        self.signals.device_finished.emit(index, result)

    def manual_action(self, index: int, code: str) -> None:
        self.signals.manual_action.emit(index, code)

    def run_finished(self, summary: RunSummary) -> None:
        self.finished = True
        self.signals.run_finished.emit(summary)


class QtLogHandler(logging.Handler):
    """Forwards (already redacted) log lines to the GUI log view."""

    def __init__(self, signals: RunnerSignals):
        super().__init__(logging.INFO)
        self.signals = signals
        self.setFormatter(RedactingFormatter("[%(asctime)s] %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.signals.log_line.emit(record.levelname, self.format(record))
        except RuntimeError:  # the window is being destroyed
            pass


class RunWorker(QThread):
    def __init__(self, request: RunRequest, stop: StopToken, signals: RunnerSignals, registry: DriverRegistry):
        super().__init__()
        self.request = request
        self.stop = stop
        self.signals = signals
        self.registry = registry

    def run(self) -> None:
        events = QtRunnerEvents(self.signals)
        try:
            BatchRunner(self.request, events=events, stop=self.stop, registry=self.registry).run()
        except Exception as exc:  # noqa: BLE001 - never leave the GUI in "running" state
            log.error("Maintenance run crashed: %s\n%s", exc, traceback.format_exc())
            if not events.finished:
                self.signals.run_finished.emit(RunSummary(run_dir=None, started=now_str(), fatal_error=str(exc)))


class QtDiscoveryEvents(DiscoveryEvents):
    def __init__(self, signals: RunnerSignals):
        self.signals = signals

    def status(self, code: str, detail: str = "") -> None:
        self.signals.discovery_status.emit(code, detail)

    def snapshots(self, count: int) -> None:
        self.signals.discovery_snapshots.emit(count)


class DiscoveryWorker(QThread):
    def __init__(self, session: DiscoverySession):
        super().__init__()
        self.session = session

    def run(self) -> None:
        try:
            self.session.run()
        except Exception as exc:  # noqa: BLE001
            log.error("Discovery crashed: %s\n%s", exc, traceback.format_exc())
            self.session.events.status("failed", str(exc))
