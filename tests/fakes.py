"""Test doubles: a browser-less driver and browser manager for fast runner tests."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar

from maintenance_tool.core.errors import BrowserLaunchFailed, DeviceOffline, LoginFailed, PageNotFound
from maintenance_tool.core.models import BackupOption, DeviceIdentity, EvidencePage
from maintenance_tool.core.selectors import SelectorSet
from maintenance_tool.drivers.base import DeviceDriver
from maintenance_tool.drivers.registry import DriverRegistry

GOOD_PASSWORD = "S3cret-Test-Pass!"
PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)
OFFLINE_HOST = "10.0.0.99"


class FakePage:
    url = "https://fake.local/"
    frames: list = []

    def wait_for_timeout(self, ms: int) -> None:
        pass

    def title(self) -> str:
        return "Fake device"


class FakeSession:
    def __init__(self) -> None:
        self.page = FakePage()
        self.context = object()
        self.accept_dialogs = False
        self.closed = False

    def goto(self, url, timeout_s, retries, check=None) -> None:
        if check:
            check()

    def dump_debug(self, dest_dir: Path, label: str) -> None:
        dest_dir.mkdir(parents=True, exist_ok=True)
        (dest_dir / f"{label}_frames.txt").write_text("fake", encoding="utf-8")

    def close(self) -> None:
        self.closed = True


class FakeBrowserManager:
    fail_start = False

    def __init__(self, settings, headless=None, slow_mo_ms: int = 0):
        self.description = "fake-browser 1.0"
        self.started = False

    def start(self) -> None:
        if FakeBrowserManager.fail_start:
            raise BrowserLaunchFailed("msedge: not installed; chrome: not installed")
        self.started = True

    def is_connected(self) -> bool:
        return self.started

    def new_session(self, dlog) -> FakeSession:
        return FakeSession()

    def stop(self) -> None:
        self.started = False


class FakeDriver(DeviceDriver):
    id = "fake"
    display_name = "Fake device"
    vendor = "Fake"
    category = "switch"
    aliases = ("fk",)
    evidence_pages = (
        EvidencePage("dashboard", "Dashboard", "01_Dashboard"),
        EvidencePage("system_info", "System Information", "02_System_Information"),
        EvidencePage("ha", "HA status", "05_HA_Status"),
    )
    backup_options = (BackupOption("running", "Running Configuration", "03_Running-Config", ".cfg"),)

    # host -> {"evidence_fail": {page_id: remaining_failures}, "hook": callable(step_name)}
    behaviour: ClassVar[dict] = {}
    calls: ClassVar[list] = []

    @classmethod
    def load_selectors(cls) -> SelectorSet:
        return SelectorSet({})

    @property
    def host(self) -> str:
        return self.ctx.device.host

    def _hook(self, name: str) -> None:
        hook = self.behaviour.get(self.host, {}).get("hook")
        if hook:
            hook(name)

    def login(self, creds) -> None:
        FakeDriver.calls.append(("login", self.host))
        self._hook("login")
        self.log.info("Login attempt as %s with password %s", creds.username, creds.password)  # must be redacted
        if creds.password != GOOD_PASSWORD:
            raise LoginFailed("device reported: invalid password")

    def open_evidence(self, target) -> str:
        self._hook(f"open:{target.page_id}")
        fails = self.behaviour.get(self.host, {}).get("evidence_fail", {})
        if fails.get(target.page_id, 0) > 0:
            fails[target.page_id] -= 1
            raise PageNotFound(f"{target.page_id} menu missing")
        return f"fake menu {target.title}"

    def capture(self, target, path: Path) -> None:
        path.write_bytes(PNG_BYTES)

    def identify(self) -> DeviceIdentity:
        return DeviceIdentity(vendor="Fake", model="FK-100", firmware="1.2.3", hostname=f"fk-{self.host}", serial="SN123")

    def backup(self, option, dest_dir: Path) -> Path:
        self._hook(f"backup:{option.id}")
        path = dest_dir / f"{option.filename}{option.default_ext}"
        path.write_text("hostname fk\ninterface gi1\n", encoding="utf-8")
        return path

    def logout(self) -> None:
        FakeDriver.calls.append(("logout", self.host))


def fake_tcp_check(host: str, port: int, timeout_s: float) -> None:
    if host == OFFLINE_HOST:
        raise DeviceOffline(f"{host}:{port} refused the connection (port closed)")


def fake_registry() -> DriverRegistry:
    registry = DriverRegistry()
    registry.register(FakeDriver)
    return registry
