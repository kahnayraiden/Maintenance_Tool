"""Application settings persisted as JSON. Passwords are never part of the settings."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from maintenance_tool.core import paths

log = logging.getLogger("maintenance_tool")

SETTINGS_FILE = "settings.json"


@dataclass
class Timeouts:
    connect_s: float = 5.0  # TCP pre-check
    page_load_s: float = 30.0
    element_s: float = 15.0
    download_s: float = 60.0
    manual_login_s: float = 180.0  # time given to the user to finish MFA/OTP in the browser


@dataclass
class CredentialProfile:
    """Only the profile name and username are persisted, never the password."""

    name: str = "Default"
    username: str = ""


@dataclass
class AppSettings:
    language: str = "vi"
    output_dir: str = ""  # empty -> Documents\Maintenance
    browser: str = "auto"  # auto | msedge | chrome | custom
    browser_path: str = ""  # executable used when browser == "custom"
    headless: bool = False
    screenshot_mode: str = "screen"  # "screen" = whole monitor incl. taskbar/clock, "page" = web page only
    debug: bool = False
    viewport_width: int = 1600
    viewport_height: int = 1000
    settle_ms: int = 3000  # wait after a page is ready, before the screenshot (GUI: "delay before screenshot")
    retries: int = 1  # transient failures (page load, navigation, download)
    slow_mo_ms: int = 250  # used by "Test 1 device"
    remember_usernames: bool = True
    timeouts: Timeouts = field(default_factory=Timeouts)
    credential_profiles: list[CredentialProfile] = field(default_factory=lambda: [CredentialProfile()])
    tasks: dict[str, Any] = field(default_factory=dict)  # last task selection shown in the GUI

    def resolved_output_dir(self) -> Path:
        return Path(self.output_dir) if self.output_dir else paths.default_output_dir()

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if not self.remember_usernames:
            data["credential_profiles"] = [{"name": p.name, "username": ""} for p in self.credential_profiles]
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AppSettings":
        known = {f.name for f in fields(cls)}
        kwargs = {k: v for k, v in data.items() if k in known}
        if isinstance(kwargs.get("timeouts"), dict):
            t_known = {f.name for f in fields(Timeouts)}
            kwargs["timeouts"] = Timeouts(**{k: v for k, v in kwargs["timeouts"].items() if k in t_known})
        if isinstance(kwargs.get("credential_profiles"), list):
            profiles = []
            for item in kwargs["credential_profiles"]:
                if isinstance(item, dict) and item.get("name"):
                    profiles.append(CredentialProfile(name=str(item["name"]), username=str(item.get("username", ""))))
            kwargs["credential_profiles"] = profiles or [CredentialProfile()]
        settings = cls(**kwargs)
        if settings.language not in ("vi", "en"):
            settings.language = "vi"
        if settings.screenshot_mode not in ("screen", "page"):
            settings.screenshot_mode = "screen"
        return settings


def settings_path() -> Path:
    return paths.data_dir() / SETTINGS_FILE


def load_settings(path: Path | None = None) -> AppSettings:
    path = path or settings_path()
    if not path.exists():
        return AppSettings()
    try:
        return AppSettings.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError) as exc:
        log.warning("Settings file %s is unreadable (%s); using defaults", path, exc)
        return AppSettings()


def save_settings(settings: AppSettings, path: Path | None = None) -> None:
    path = path or settings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(settings.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        log.warning("Could not save settings to %s: %s", path, exc)
