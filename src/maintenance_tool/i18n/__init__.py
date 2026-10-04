"""Tiny translation layer (Vietnamese / English).

``tr("key", **params)`` looks the key up in the current language, falls back to English, then to the key
itself. CSV headers, result.json and run.log stay in English on purpose (stable for tools and debugging).
"""

from __future__ import annotations

from maintenance_tool.i18n import en, vi

CATALOGS: dict[str, dict[str, str]] = {"en": en.STRINGS, "vi": vi.STRINGS}
LANGUAGE_NAMES = {"vi": "Tiếng Việt", "en": "English"}

_current = "vi"


def set_language(lang: str) -> None:
    global _current
    if lang in CATALOGS:
        _current = lang


def get_language() -> str:
    return _current


def tr_lang(lang: str, key: str, **params) -> str:
    text = CATALOGS.get(lang, {}).get(key) or CATALOGS["en"].get(key) or key
    if params:
        try:
            text = text.format(**params)
        except (KeyError, IndexError, ValueError):
            pass
    return text


def tr(key: str, **params) -> str:
    return tr_lang(_current, key, **params)


def error_text(code: str, detail: str = "", lang: str | None = None) -> str:
    """Translated error summary followed by the technical detail (which stays in English)."""
    lang = lang or _current
    summary = tr_lang(lang, f"error.{code}") if code else ""
    if summary.startswith("error."):
        summary = code
    if detail:
        return f"{summary}: {detail}" if summary else detail
    return summary


def status_text(status: str, lang: str | None = None) -> str:
    return tr_lang(lang or _current, f"status.{status}")


def step_status_text(status: str, lang: str | None = None) -> str:
    return tr_lang(lang or _current, f"step_status.{status}")


def step_title(kind: str, ref: str, title: str, lang: str | None = None) -> str:
    lang = lang or _current
    if kind == "evidence":
        if ref in ("dashboard", "system_info"):
            return tr_lang(lang, f"step.{ref}")
        return tr_lang(lang, "step.evidence", title=title)
    if kind == "backup":
        return tr_lang(lang, "step.backup", title=title.replace(" backup", ""))
    return tr_lang(lang, f"step.{kind}")
