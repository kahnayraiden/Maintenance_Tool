"""Column values shared by the CSV log, the HTML report and the Excel report."""

from __future__ import annotations

from maintenance_tool import i18n
from maintenance_tool.core.models import (
    BACKUP,
    DASHBOARD,
    EVIDENCE,
    IDENTIFY,
    INVENTORY,
    LOGIN,
    SYSTEM_INFO,
    DeviceResult,
    StepResult,
    StepStatus,
    combined_status,
)

STATUS_COLUMNS = ("login", "dashboard", "system_info", "extras", "backup", "info")


def column_steps(res: DeviceResult) -> dict[str, list[StepResult]]:
    return {
        "login": res.steps_of(LOGIN),
        "dashboard": res.steps_of(EVIDENCE, DASHBOARD),
        "system_info": res.steps_of(EVIDENCE, SYSTEM_INFO),
        "extras": res.extra_evidence_steps(),
        "backup": res.steps_of(BACKUP),
        "info": res.steps_of(IDENTIFY) + res.steps_of(INVENTORY),
    }


def step_counts(steps: list[StepResult]) -> tuple[StepStatus, int, int]:
    counted = [s for s in steps if s.status not in (StepStatus.NOT_SELECTED, StepStatus.NOT_SUPPORTED)]
    ok = sum(1 for s in counted if s.status == StepStatus.SUCCESS)
    return combined_status(steps), ok, len(counted)


NO_STEPS_CODE = "N/A"
NO_STEPS_TEXT = "—"


def format_counts(steps: list[StepResult], lang: str | None = None) -> str:
    """``SUCCESS`` / ``FAILED (1/2)`` in English codes when ``lang`` is None, translated otherwise.

    No step at all (task not selected, or nothing to do for this device type) gives ``N/A`` / ``—``."""
    if not steps:
        return NO_STEPS_CODE if lang is None else NO_STEPS_TEXT
    status, ok, total = step_counts(steps)
    text = str(status) if lang is None else i18n.step_status_text(str(status), lang)
    return f"{text} ({ok}/{total})" if total > 1 else text


def device_type_label(res: DeviceResult) -> str:
    return res.driver_name or res.device.driver_id


def error_message(res: DeviceResult, lang: str) -> str:
    if not res.error_code and not res.error_detail:
        return ""
    return i18n.error_text(res.error_code, res.error_detail, lang)
