"""Report.html — a self-contained page (no external resources) that opens in any browser."""

from __future__ import annotations

from datetime import datetime
from html import escape
from pathlib import Path
from urllib.parse import quote

from maintenance_tool import APP_TITLE, __version__, i18n
from maintenance_tool.core.models import DeviceResult, RunSummary
from maintenance_tool.reports.common import (
    NO_STEPS_TEXT,
    STATUS_COLUMNS,
    column_steps,
    device_type_label,
    error_message,
    step_counts,
)

_CSS = """
:root { --bg:#f6f7f9; --card:#fff; --text:#1d2433; --muted:#5b6475; --line:#dde1e8;
        --ok:#1f7a3d; --ok-bg:#e3f4e8; --bad:#b42318; --bad-bg:#fde8e7; --warn:#8a5a00; --warn-bg:#fff3d6;
        --info:#1f5fa8; --info-bg:#e5eefb; --na:#5b6475; --na-bg:#eceef2; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#14171c; --card:#1c2027; --text:#e6e9ef; --muted:#9aa3b2; --line:#2e3440;
          --ok:#7ad69a; --ok-bg:#16361f; --bad:#ff9b92; --bad-bg:#3d1714; --warn:#ffcf70; --warn-bg:#3a2c0c;
          --info:#8fbaf3; --info-bg:#15263d; --na:#9aa3b2; --na-bg:#262b33; }
}
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--text); font:14px/1.45 "Segoe UI", Arial, sans-serif; }
main { max-width: 1400px; margin: 0 auto; padding: 24px 16px 48px; }
h1 { font-size: 24px; margin: 0 0 4px; }
h2 { font-size: 18px; margin: 32px 0 12px; }
h3 { font-size: 15px; margin: 16px 0 8px; }
.meta { color: var(--muted); margin-bottom: 16px; }
.tiles { display:flex; flex-wrap:wrap; gap:12px; margin: 16px 0; }
.tile { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:12px 16px; min-width:140px; }
.tile .n { font-size:26px; font-weight:600; }
.tile .l { color:var(--muted); }
.note { border-radius:8px; padding:10px 14px; margin:8px 0; }
.note.warn { background:var(--warn-bg); color:var(--warn); }
.note.bad { background:var(--bad-bg); color:var(--bad); }
.table-wrap { overflow-x:auto; background:var(--card); border:1px solid var(--line); border-radius:8px; }
table { border-collapse: collapse; width:100%; }
th, td { text-align:left; padding:7px 10px; border-bottom:1px solid var(--line); vertical-align:top; }
th { background:var(--na-bg); font-weight:600; white-space:nowrap; position:sticky; top:0; }
tr:last-child td { border-bottom:none; }
.badge { display:inline-block; padding:1px 8px; border-radius:10px; font-size:12px; font-weight:600; white-space:nowrap; }
.s-SUCCESS { background:var(--ok-bg); color:var(--ok); }
.s-FAILED { background:var(--bad-bg); color:var(--bad); }
.s-SKIPPED, .s-STOPPED, .s-PENDING, .s-RUNNING { background:var(--warn-bg); color:var(--warn); }
.s-NOT_SELECTED, .s-NOT_SUPPORTED, .s-WAITING { background:var(--na-bg); color:var(--na); }
.s-PROCESSING { background:var(--info-bg); color:var(--info); }
.small { color:var(--muted); font-size:12px; }
details.device { background:var(--card); border:1px solid var(--line); border-radius:8px; margin:10px 0; padding:0 14px; }
details.device > summary { cursor:pointer; padding:12px 0; font-weight:600; }
.shots { display:flex; flex-wrap:wrap; gap:12px; }
.shot { width: 320px; max-width:100%; }
.shot img { width:100%; border:1px solid var(--line); border-radius:6px; display:block; }
.shot .cap { font-size:12px; color:var(--muted); margin-top:4px; }
a { color: var(--info); }
footer { color:var(--muted); font-size:12px; margin-top:32px; }
@media print { details.device { break-inside: avoid; } details.device[open] > summary ~ * { display:block; } }
"""


def _href(path: str) -> str:
    return escape(quote(path, safe="/"))


def _badge(status: str, text: str) -> str:
    return f'<span class="badge s-{escape(status)}">{escape(text)}</span>'


def _step_badge(steps, lang: str) -> str:
    if not steps:
        return _badge("NOT_SELECTED", NO_STEPS_TEXT)
    status, ok, total = step_counts(steps)
    text = i18n.step_status_text(str(status), lang) + (f" {ok}/{total}" if total > 1 else "")
    return _badge(str(status), text)


def _device_label(res: DeviceResult) -> str:
    dev = res.device
    parts = [f"<strong>{escape(dev.address)}</strong>"]
    extra = " · ".join(x for x in (dev.name, dev.site) if x)
    if extra:
        parts.append(f'<div class="small">{escape(extra)}</div>')
    return "".join(parts)


def _summary_table(summary: RunSummary, t) -> str:
    head = ["report.col.index", "report.col.device", "report.col.type", "report.col.model", "report.col.firmware",
            "report.col.serial", "report.col.login", "report.col.dashboard", "report.col.system_info",
            "report.col.extras", "report.col.backup", "report.col.info", "report.col.status", "report.col.error"]
    rows = []
    for res in summary.results:
        cols = column_steps(res)
        cells = [
            str(res.index + 1),
            _device_label(res),
            escape(device_type_label(res)),
            escape(res.identity.model),
            escape(res.identity.firmware),
            escape(res.identity.serial),
            *[_step_badge(cols[c], t.lang) for c in STATUS_COLUMNS],
            _badge(str(res.status), i18n.status_text(str(res.status), t.lang)),
            escape(error_message(res, t.lang)),
        ]
        rows.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    header = "".join(f"<th>{escape(t(k))}</th>" for k in head)
    return f'<div class="table-wrap"><table><thead><tr>{header}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'


def _device_details(res: DeviceResult, t) -> str:
    title = f"{res.index + 1}. {res.device.address}"
    if res.identity.hostname:
        title += f" — {res.identity.hostname}"
    parts = [f'<details class="device"><summary>{escape(title)} '
             f'{_badge(str(res.status), i18n.status_text(str(res.status), t.lang))}</summary>']

    shots = [(s, f) for s in res.steps for f in s.files if f.lower().endswith(".png")]
    others = [(s, f) for s in res.steps for f in s.files if not f.lower().endswith(".png")]
    if shots:
        parts.append(f"<h3>{escape(t('report.screenshots'))}</h3><div class='shots'>")
        for step, f in shots:
            caption = i18n.step_title(step.kind, step.ref, step.title, t.lang)
            parts.append(f'<div class="shot"><a href="{_href(f)}" target="_blank"><img loading="lazy" '
                         f'src="{_href(f)}" alt="{escape(caption)}"></a><div class="cap">{escape(caption)}</div></div>')
        parts.append("</div>")
    parts.append(f"<h3>{escape(t('report.files'))}</h3>")
    if others or res.output_dir:
        items = [f'<li><a href="{_href(f)}">{escape(Path(f).name)}</a></li>' for _, f in others]
        if res.output_dir:
            items.append(f'<li><a href="{_href(res.output_dir + "/result.json")}">result.json</a></li>')
        parts.append("<ul>" + "".join(items) + "</ul>")
    else:
        parts.append(f"<p class='small'>{escape(t('report.no_files'))}</p>")

    step_rows = []
    for s in res.steps:
        step_rows.append(
            "<tr>"
            f"<td>{escape(i18n.step_title(s.kind, s.ref, s.title, t.lang))}</td>"
            f"<td>{_badge(str(s.status), i18n.step_status_text(str(s.status), t.lang))}</td>"
            f"<td class='small'>{escape(s.found_by)}</td>"
            f"<td>{escape(i18n.error_text(s.error_code, s.message, t.lang) if s.error_code else s.message)}</td>"
            f"<td>{s.duration_s:g}</td>"
            "</tr>"
        )
    head = "".join(f"<th>{escape(t(k))}</th>" for k in ("report.col.step", "report.col.status", "report.col.found_by",
                                                        "report.col.message", "report.col.duration"))
    parts.append(f"<h3>{escape(t('report.steps'))}</h3><div class='table-wrap'><table><thead><tr>{head}</tr></thead>"
                 f"<tbody>{''.join(step_rows)}</tbody></table></div>")

    warnings = list(res.warnings) + [f"unconfirmed selector — {u}" for u in res.unconfirmed_selectors]
    if warnings:
        parts.append(f"<h3>{escape(t('report.warnings'))}</h3><ul>"
                     + "".join(f"<li class='small'>{escape(w)}</li>" for w in warnings) + "</ul>")
    if res.inventory:
        head = "".join(f"<th>{escape(t(k))}</th>" for k in ("report.col.site", "report.col.name", "report.col.model",
                                                            "report.col.device_type", "report.col.ip", "report.col.mac",
                                                            "report.col.firmware", "report.col.device_status"))
        rows = "".join(
            "<tr>" + "".join(f"<td>{escape(v)}</td>" for v in (m.site, m.name, m.model, m.type, m.ip, m.mac, m.firmware, m.status)) + "</tr>"
            for m in res.inventory
        )
        parts.append(f"<h3>{escape(t('report.inventory'))}</h3><div class='table-wrap'><table><thead><tr>{head}</tr>"
                     f"</thead><tbody>{rows}</tbody></table></div>")
    parts.append("</details>")
    return "".join(parts)


class _Translator:
    def __init__(self, lang: str):
        self.lang = lang

    def __call__(self, key: str, **params) -> str:
        return i18n.tr_lang(self.lang, key, **params)


def render_html(summary: RunSummary, language: str) -> str:
    t = _Translator(language)
    tiles = [
        ("report.total", summary.total), ("report.success", summary.success),
        ("report.failed", summary.failed), ("report.skipped", summary.skipped),
    ]
    tiles_html = "".join(f'<div class="tile"><div class="n">{n}</div><div class="l">{escape(t(k))}</div></div>'
                         for k, n in tiles)
    notes = []
    if summary.fatal_error:
        notes.append(f'<div class="note bad">{escape(t("report.fatal_note", error=summary.fatal_error))}</div>')
    if summary.stopped:
        notes.append(f'<div class="note warn">{escape(t("report.stopped_note"))}</div>')
    if any(r.unconfirmed_selectors for r in summary.results):
        notes.append(f'<div class="note warn">{escape(t("report.unconfirmed_note"))}</div>')
    meta = " · ".join(
        f"{escape(t(k))}: {escape(v)}"
        for k, v in (("report.started", summary.started), ("report.finished", summary.finished),
                     ("report.browser", summary.browser or "-"), ("report.output", str(summary.run_dir or "")))
    )
    generated = t("report.generated_by", app=APP_TITLE, version=__version__, date=datetime.now().strftime("%Y-%m-%d %H:%M"))
    details = "".join(_device_details(r, t) for r in summary.results)
    title = t("report.title")
    return (
        f'<!DOCTYPE html><html lang="{language}"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(title)}</title><style>{_CSS}</style></head><body><main>"
        f"<h1>{escape(title)}</h1><div class='meta'>{meta}</div>"
        f"<div class='tiles'>{tiles_html}</div>{''.join(notes)}"
        f"<h2>{escape(t('report.devices'))}</h2>{_summary_table(summary, t)}"
        f"<h2>{escape(t('report.details'))}</h2>{details}"
        f"<footer>{escape(generated)}</footer></main></body></html>"
    )


def write_html_report(summary: RunSummary, language: str) -> Path:
    assert summary.run_dir is not None
    path = summary.run_dir / "Report.html"
    path.write_text(render_html(summary, language), encoding="utf-8")
    return path
