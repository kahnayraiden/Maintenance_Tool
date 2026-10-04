"""Data model shared by the runner, drivers, GUI and reports."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

from maintenance_tool import __version__

if TYPE_CHECKING:
    from maintenance_tool.core.settings import AppSettings

AUTO = "auto"
DEFAULT_CREDENTIAL = "Default"

# Step kinds
LOGIN = "login"
EVIDENCE = "evidence"
IDENTIFY = "identify"
INVENTORY = "inventory"
BACKUP = "backup"
LOGOUT = "logout"

# Evidence pages every driver should provide (they map to dedicated CSV columns).
DASHBOARD = "dashboard"
SYSTEM_INFO = "system_info"
STANDARD_PAGES = (DASHBOARD, SYSTEM_INFO)


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class DeviceStatus(StrEnum):
    WAITING = "WAITING"
    PROCESSING = "PROCESSING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    STOPPED = "STOPPED"


class StepStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    NOT_SELECTED = "NOT_SELECTED"
    NOT_SUPPORTED = "NOT_SUPPORTED"


@dataclass
class Device:
    host: str
    port: int | None = None
    driver_id: str = AUTO
    name: str = ""
    site: str = ""
    credential: str = DEFAULT_CREDENTIAL
    scheme: str = "https"

    @property
    def address(self) -> str:
        return self.host if self.port is None else f"{self.host}:{self.port}"

    def key(self) -> tuple[str, int | None]:
        return (self.host.lower(), self.port)

    def effective_port(self, driver_default: int = 443) -> int:
        if self.port is not None:
            return self.port
        return driver_default if self.scheme == "https" else 80

    def url(self, driver_default: int = 443) -> str:
        port = self.effective_port(driver_default)
        if port == (443 if self.scheme == "https" else 80):
            return f"{self.scheme}://{self.host}/"
        return f"{self.scheme}://{self.host}:{port}/"


class Credentials:
    """Username/password held in memory only. ``repr`` never shows the password."""

    __slots__ = ("name", "username", "_password")

    def __init__(self, name: str, username: str, password: str):
        self.name = name
        self.username = username
        self._password = password

    @property
    def password(self) -> str:
        return self._password

    def __repr__(self) -> str:
        return f"Credentials(name={self.name!r}, username={self.username!r}, password='***')"

    __str__ = __repr__


@dataclass
class TaskSelection:
    dashboard: bool = True
    system_info: bool = True
    extras: bool = True
    collect_info: bool = True  # identity (model/firmware/serial…) + controller inventory
    backup: bool = True
    backup_sources: list[str] = field(default_factory=lambda: ["running"])

    def selected_pages(self) -> set[str]:
        pages = set()
        if self.dashboard:
            pages.add(DASHBOARD)
        if self.system_info:
            pages.add(SYSTEM_INFO)
        return pages


@dataclass(frozen=True)
class EvidencePage:
    """A page a driver can screenshot. ``title`` is English; the GUI may translate standard ids."""

    id: str
    title: str
    filename: str  # without extension, e.g. "01_Dashboard"
    full_page: bool = False

    @property
    def standard(self) -> bool:
        return self.id in STANDARD_PAGES


@dataclass
class EvidenceTarget:
    """One concrete screenshot to take (a controller may expand one page into one target per site)."""

    page_id: str
    title: str
    filename: str
    full_page: bool = False
    params: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        suffix = self.params.get("site")
        return f"{self.page_id}@{suffix}" if suffix else self.page_id


@dataclass(frozen=True)
class BackupParam:
    """Extra input a backup needs (e.g. an encryption password). Values stay in memory only."""

    id: str
    title: str
    secret: bool = False


@dataclass(frozen=True)
class BackupOption:
    id: str  # "running", "startup", "system", …
    title: str  # "Running Configuration"
    filename: str  # "03_Running-Config"
    default_ext: str = ".cfg"
    params: tuple[BackupParam, ...] = ()


@dataclass
class DeviceIdentity:
    vendor: str = ""
    model: str = ""
    firmware: str = ""
    hostname: str = ""
    serial: str = ""
    mac: str = ""
    hardware: str = ""
    uptime: str = ""
    variant: str = ""
    facts: dict[str, str] = field(default_factory=dict)


@dataclass
class ManagedDevice:
    """A device reported by a controller (Omada/UniFi) or a stack."""

    site: str = ""
    name: str = ""
    model: str = ""
    type: str = ""
    ip: str = ""
    mac: str = ""
    firmware: str = ""
    status: str = ""
    uptime: str = ""
    extra: dict[str, str] = field(default_factory=dict)


@dataclass
class StepResult:
    id: str
    kind: str
    title: str
    ref: str = ""  # evidence page id / backup option id
    status: StepStatus = StepStatus.PENDING
    message: str = ""
    error_code: str = ""
    found_by: str = ""
    files: list[str] = field(default_factory=list)  # relative to the run folder
    started: str = ""
    finished: str = ""
    duration_s: float = 0.0
    attempts: int = 0

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["status"] = str(self.status)
        return data


def combined_status(steps: list[StepResult]) -> StepStatus:
    """Collapse several steps (e.g. running + startup backup) into one status for CSV/report columns."""
    if not steps:
        return StepStatus.NOT_SELECTED
    statuses = {s.status for s in steps}
    if StepStatus.FAILED in statuses:
        return StepStatus.FAILED
    if statuses == {StepStatus.NOT_SELECTED}:
        return StepStatus.NOT_SELECTED
    statuses.discard(StepStatus.NOT_SELECTED)
    if statuses == {StepStatus.NOT_SUPPORTED}:
        return StepStatus.NOT_SUPPORTED
    if StepStatus.SKIPPED in statuses:
        return StepStatus.SKIPPED
    if statuses & {StepStatus.PENDING, StepStatus.RUNNING}:
        return StepStatus.PENDING
    return StepStatus.SUCCESS


def status_with_count(steps: list[StepResult]) -> str:
    status = combined_status(steps)
    counted = [s for s in steps if s.status not in (StepStatus.NOT_SELECTED, StepStatus.NOT_SUPPORTED)]
    if len(counted) > 1:
        ok = sum(1 for s in counted if s.status == StepStatus.SUCCESS)
        return f"{status} ({ok}/{len(counted)})"
    return str(status)


@dataclass
class DeviceResult:
    index: int
    device: Device
    status: DeviceStatus = DeviceStatus.WAITING
    driver_id: str = ""
    driver_name: str = ""
    identity: DeviceIdentity = field(default_factory=DeviceIdentity)
    steps: list[StepResult] = field(default_factory=list)
    inventory: list[ManagedDevice] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    unconfirmed_selectors: list[str] = field(default_factory=list)
    error_code: str = ""
    error_detail: str = ""
    started: str = ""
    finished: str = ""
    duration_s: float = 0.0
    output_dir: str = ""  # relative to the run folder
    browser: str = ""

    def get_step(self, step_id: str) -> StepResult | None:
        return next((s for s in self.steps if s.id == step_id), None)

    def steps_of(self, kind: str, ref: str | None = None) -> list[StepResult]:
        return [s for s in self.steps if s.kind == kind and (ref is None or s.ref == ref)]

    def extra_evidence_steps(self) -> list[StepResult]:
        return [s for s in self.steps if s.kind == EVIDENCE and s.ref not in STANDARD_PAGES]

    def files(self) -> list[str]:
        return [f for s in self.steps for f in s.files]

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool_version": __version__,
            "index": self.index + 1,
            "device": asdict(self.device),
            "status": str(self.status),
            "driver_id": self.driver_id,
            "driver_name": self.driver_name,
            "browser": self.browser,
            "identity": asdict(self.identity),
            "steps": [s.to_dict() for s in self.steps],
            "inventory": [asdict(m) for m in self.inventory],
            "warnings": list(self.warnings),
            "unconfirmed_selectors": list(self.unconfirmed_selectors),
            "error_code": self.error_code,
            "error_detail": self.error_detail,
            "started": self.started,
            "finished": self.finished,
            "duration_s": round(self.duration_s, 1),
            "output_dir": self.output_dir,
        }


@dataclass
class RunRequest:
    devices: list[Device]
    credentials: dict[str, Credentials]
    tasks: TaskSelection
    settings: "AppSettings"
    output_root: Path
    mode: str = "batch"  # "batch" | "test" (single device, visible browser, debug dumps after every step)


@dataclass
class RunSummary:
    run_dir: Path | None
    started: str
    results: list[DeviceResult] = field(default_factory=list)
    finished: str = ""
    stopped: bool = False
    fatal_error: str = ""
    csv_path: Path | None = None
    html_path: Path | None = None
    xlsx_path: Path | None = None
    browser: str = ""

    def count(self, status: DeviceStatus) -> int:
        return sum(1 for r in self.results if r.status == status)

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def success(self) -> int:
        return self.count(DeviceStatus.SUCCESS)

    @property
    def failed(self) -> int:
        return self.count(DeviceStatus.FAILED)

    @property
    def skipped(self) -> int:
        return self.count(DeviceStatus.SKIPPED) + self.count(DeviceStatus.STOPPED)
