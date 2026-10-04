"""Maintenance_Log.csv — one row per device, appended as soon as the device is finished."""

from __future__ import annotations

import csv
from pathlib import Path

from maintenance_tool.core.models import DeviceResult
from maintenance_tool.reports.common import column_steps, device_type_label, error_message, format_counts

COLUMNS = [
    "Timestamp",
    "IP Address",
    "Port",
    "Device Name",
    "Site",
    "Device Type",
    "Hostname",
    "Model",
    "Firmware",
    "Serial Number",
    "Login",
    "Dashboard Screenshot",
    "System Information Screenshot",
    "Extra Screenshots",
    "Configuration Backup",
    "Device Info",
    "Overall Status",
    "Error Message",
    "Output Folder",
]


def csv_row(res: DeviceResult) -> list[str]:
    cols = column_steps(res)
    ident = res.identity
    return [
        res.finished or res.started,
        res.device.host,
        str(res.device.port or ""),
        res.device.name,
        res.device.site,
        device_type_label(res),
        ident.hostname,
        ident.model,
        ident.firmware,
        ident.serial,
        format_counts(cols["login"]),
        format_counts(cols["dashboard"]),
        format_counts(cols["system_info"]),
        format_counts(cols["extras"]),
        format_counts(cols["backup"]),
        format_counts(cols["info"]),
        str(res.status),
        error_message(res, "en"),
        res.output_dir,
    ]


class CsvLog:
    """UTF-8 with BOM so Excel shows Vietnamese names correctly; flushed after every device."""

    def __init__(self, path: Path):
        self.path = path
        with open(path, "w", encoding="utf-8-sig", newline="") as fh:
            csv.writer(fh).writerow(COLUMNS)

    def append(self, res: DeviceResult) -> None:
        with open(self.path, "a", encoding="utf-8", newline="") as fh:
            csv.writer(fh).writerow(csv_row(res))
