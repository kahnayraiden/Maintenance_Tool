"""Run reports: Maintenance_Log.csv (English, written live), Report.html and Report.xlsx (translated)."""

from __future__ import annotations

import logging

from maintenance_tool.core.models import RunSummary

log = logging.getLogger("maintenance_tool")


def write_reports(summary: RunSummary, language: str) -> None:
    from maintenance_tool.reports.excel_report import write_excel_report
    from maintenance_tool.reports.html_report import write_html_report

    if summary.run_dir is None:
        return
    try:
        summary.html_path = write_html_report(summary, language)
        log.info("Report written: %s", summary.html_path.name)
    except Exception as exc:  # noqa: BLE001 - one report failing must not block the other
        log.error("Report.html failed: %s", exc)
    try:
        summary.xlsx_path = write_excel_report(summary, language)
        log.info("Report written: %s", summary.xlsx_path.name)
    except Exception as exc:  # noqa: BLE001
        log.error("Report.xlsx failed: %s", exc)
