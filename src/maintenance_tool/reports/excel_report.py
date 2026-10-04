"""Report.xlsx — Summary, Steps and Managed Devices sheets with links to screenshots and backups."""

from __future__ import annotations

import re
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from maintenance_tool import i18n
from maintenance_tool.core.models import RunSummary
from maintenance_tool.reports.common import STATUS_COLUMNS, column_steps, device_type_label, error_message, format_counts, step_counts

_COLORS = {
    "SUCCESS": ("E3F4E8", "1F7A3D"),
    "FAILED": ("FDE8E7", "B42318"),
    "SKIPPED": ("FFF3D6", "8A5A00"),
    "STOPPED": ("FFF3D6", "8A5A00"),
    "PENDING": ("FFF3D6", "8A5A00"),
    "RUNNING": ("FFF3D6", "8A5A00"),
    "PROCESSING": ("E5EEFB", "1F5FA8"),
    "WAITING": ("ECEEF2", "5B6475"),
    "NOT_SELECTED": ("ECEEF2", "5B6475"),
    "NOT_SUPPORTED": ("ECEEF2", "5B6475"),
}
_HEADER_FILL = PatternFill("solid", fgColor="1F3A5F")
_HEADER_FONT = Font(bold=True, color="FFFFFF")
_LINK_FONT = Font(color="1F5FA8", underline="single")


def _sheet_title(text: str) -> str:
    return re.sub(r"[\[\]:*?/\\]", "-", text)[:31] or "Sheet"


def _paint(cell, status: str) -> None:
    colors = _COLORS.get(status)
    if colors:
        cell.fill = PatternFill("solid", fgColor=colors[0])
        cell.font = Font(bold=True, color=colors[1])


def _link(cell, target: str, text: str | None = None) -> None:
    if not target:
        return
    cell.value = text if text is not None else target
    cell.hyperlink = target
    cell.font = _LINK_FONT


def _finish(ws: Worksheet, headers: list[str]) -> None:
    for idx, _ in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=idx)
        cell.fill, cell.font = _HEADER_FILL, _HEADER_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"
    if ws.max_row >= 1 and headers:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(ws.max_row, 1)}"
    for idx in range(1, len(headers) + 1):
        letter = get_column_letter(idx)
        longest = max((len(str(c.value)) for c in ws[letter] if c.value is not None), default=8)
        ws.column_dimensions[letter].width = min(max(longest + 2, 8), 60)


def write_excel_report(summary: RunSummary, language: str) -> Path:
    assert summary.run_dir is not None

    def t(key: str) -> str:
        return i18n.tr_lang(language, key)

    wb = Workbook()

    # ---- Summary ---------------------------------------------------------------------------------
    ws = wb.active
    ws.title = _sheet_title(t("report.sheet.summary"))
    headers = [t(k) for k in (
        "report.col.index", "report.col.site", "report.col.name", "report.col.host", "report.col.port",
        "report.col.type", "report.col.hostname", "report.col.model", "report.col.firmware", "report.col.serial",
        "report.col.uptime", "report.col.login", "report.col.dashboard", "report.col.system_info",
        "report.col.extras", "report.col.backup", "report.col.info", "report.col.status", "report.col.error",
        "report.col.duration", "report.col.folder",
    )]
    ws.append(headers)
    first_status_col = 12
    for res in summary.results:
        cols = column_steps(res)
        ident = res.identity
        ws.append([
            res.index + 1, res.device.site, res.device.name, res.device.host, res.device.port or "",
            device_type_label(res), ident.hostname, ident.model, ident.firmware, ident.serial, ident.uptime,
            *[format_counts(cols[c], language) for c in STATUS_COLUMNS],
            i18n.status_text(str(res.status), language), error_message(res, language),
            round(res.duration_s, 1), res.output_dir,
        ])
        row = ws.max_row
        for offset, column in enumerate(STATUS_COLUMNS):
            if cols[column]:
                _paint(ws.cell(row=row, column=first_status_col + offset), str(step_counts(cols[column])[0]))
        _paint(ws.cell(row=row, column=first_status_col + len(STATUS_COLUMNS)), str(res.status))
        if res.output_dir:
            _link(ws.cell(row=row, column=len(headers)), res.output_dir + "/", res.output_dir)
    _finish(ws, headers)

    # ---- Steps -----------------------------------------------------------------------------------
    ws2 = wb.create_sheet(_sheet_title(t("report.sheet.steps")))
    headers2 = [t(k) for k in (
        "report.col.index", "report.col.host", "report.col.step", "report.col.status", "report.col.found_by",
        "report.col.message", "report.col.file", "report.col.started", "report.col.duration", "report.col.attempts",
    )]
    ws2.append(headers2)
    for res in summary.results:
        for step in res.steps:
            message = i18n.error_text(step.error_code, step.message, language) if step.error_code else step.message
            ws2.append([
                res.index + 1, res.device.address, i18n.step_title(step.kind, step.ref, step.title, language),
                i18n.step_status_text(str(step.status), language), step.found_by, message, "",
                step.started, step.duration_s, step.attempts,
            ])
            row = ws2.max_row
            _paint(ws2.cell(row=row, column=4), str(step.status))
            if step.files:
                _link(ws2.cell(row=row, column=7), step.files[0], Path(step.files[0]).name)
    _finish(ws2, headers2)

    # ---- Managed devices (controllers) -----------------------------------------------------------
    ws3 = wb.create_sheet(_sheet_title(t("report.sheet.inventory")))
    headers3 = [t(k) for k in (
        "report.col.controller", "report.col.site", "report.col.name", "report.col.model", "report.col.device_type",
        "report.col.ip", "report.col.mac", "report.col.firmware", "report.col.device_status", "report.col.uptime",
    )]
    ws3.append(headers3)
    for res in summary.results:
        for m in res.inventory:
            ws3.append([res.device.address, m.site, m.name, m.model, m.type, m.ip, m.mac, m.firmware, m.status, m.uptime])
    _finish(ws3, headers3)

    path = summary.run_dir / "Report.xlsx"
    wb.save(path)
    return path
