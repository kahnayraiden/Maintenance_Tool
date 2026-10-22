"""Locator engine: resolve an element from a list of fallback strategies, searching every frame.

Strategies come from a driver's ``selectors.yaml``. A strategy is tried in every frame (main frame first);
the first *visible* match wins and the strategy that matched is reported for the log
(``found by text=Dashboard in frame content``).
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Frame, Locator, Page

from maintenance_tool.core.errors import ElementNotFound

_REGEX_LITERAL = re.compile(r"^/(.*)/([imsx]*)$", re.S)
_FLAGS = {"i": re.I, "m": re.M, "s": re.S, "x": re.X}

NAVIGATION_ONLY = ("menu", "url")
LOCATOR_KINDS = ("css", "xpath", "text", "label", "placeholder", "title", "alt", "role")


def to_matcher(value: str) -> str | re.Pattern[str]:
    """``"/log ?in/i"`` -> compiled regex; any other string is returned unchanged."""
    match = _REGEX_LITERAL.match(value or "")
    if not match:
        return value
    flags = 0
    for ch in match.group(2):
        flags |= _FLAGS[ch]
    return re.compile(match.group(1), flags)


def matches_text(pattern: str, text: str) -> bool:
    matcher = to_matcher(pattern)
    if isinstance(matcher, re.Pattern):
        return bool(matcher.search(text or ""))
    return matcher.strip().lower() in (text or "").lower()


@dataclass(frozen=True)
class Strategy:
    by: str
    value: str = ""
    role: str = ""
    name: str = ""
    path: tuple[str, ...] = ()
    exact: bool = False
    frame: str = ""  # restrict to frames whose name/url contains this text
    confirmed: bool = True  # False = best guess, not yet verified on a real device
    variant: str = ""  # optional tag used by drivers (e.g. "sg300" / "sg350")
    ready: str = ""  # nav strategies only: page id whose ready.<page_id> replaces the default ready key

    @classmethod
    def from_obj(cls, obj: Any) -> "Strategy":
        if isinstance(obj, str):
            return cls(by="css", value=obj)
        if not isinstance(obj, dict) or "by" not in obj:
            raise ValueError(f"invalid selector strategy: {obj!r}")
        by = str(obj["by"]).strip().lower()
        if by not in LOCATOR_KINDS + NAVIGATION_ONLY:
            raise ValueError(f"unknown selector kind {by!r}")
        path = obj.get("path") or ()
        if isinstance(path, str):
            path = [p.strip() for p in path.split(">") if p.strip()]
        return cls(
            by=by,
            value=str(obj.get("value", "")),
            role=str(obj.get("role", "")),
            name=str(obj.get("name", "")),
            path=tuple(str(p) for p in path),
            exact=bool(obj.get("exact", False)),
            frame=str(obj.get("frame", "")),
            confirmed=bool(obj.get("confirmed", True)),
            variant=str(obj.get("variant", "")),
            ready=str(obj.get("ready", "")),
        )

    def describe(self) -> str:
        if self.by == "role":
            return f"role={self.role}" + (f"[name={self.name}]" if self.name else "")
        if self.by == "menu":
            return "menu=" + " > ".join(self.path)
        return f"{self.by}={self.value}"


def frame_label(frame: Frame) -> str:
    if frame.parent_frame is None:
        return ""
    return frame.name or (frame.url or "")[:80]


@dataclass
class Match:
    locator: Locator
    frame: Frame
    strategy: Strategy
    key: str = ""

    def describe(self) -> str:
        where = frame_label(self.frame)
        return self.strategy.describe() + (f" (frame {where})" if where else "")


def build_locator(frame: Frame, s: Strategy) -> Locator | None:
    matcher: Any = to_matcher(s.value)
    exact = s.exact if isinstance(matcher, str) else None
    if s.by == "css":
        return frame.locator(s.value)
    if s.by == "xpath":
        return frame.locator(f"xpath={s.value}")
    if s.by == "text":
        return frame.get_by_text(matcher, exact=exact)
    if s.by == "label":
        return frame.get_by_label(matcher, exact=exact)
    if s.by == "placeholder":
        return frame.get_by_placeholder(matcher, exact=exact)
    if s.by == "title":
        return frame.get_by_title(matcher, exact=exact)
    if s.by == "alt":
        return frame.get_by_alt_text(matcher, exact=exact)
    if s.by == "role":
        name: Any = to_matcher(s.name) if s.name else None
        return frame.get_by_role(s.role, name=name, exact=s.exact if isinstance(name, str) else None)  # type: ignore[arg-type]
    return None


def iter_frames(page: Page, frame_filter: str = "") -> list[Frame]:
    frames = list(page.frames)  # main frame first
    if not frame_filter:
        return frames
    needle = frame_filter.lower()
    return [f for f in frames if needle in (f.name or "").lower() or needle in (f.url or "").lower()]


def first_visible(loc: Locator, visible: bool = True, max_check: int = 10) -> Locator | None:
    try:
        count = loc.count()
    except PlaywrightError:
        return None
    for i in range(min(count, max_check)):
        candidate = loc.nth(i)
        try:
            if not visible or candidate.is_visible():
                return candidate
        except PlaywrightError:
            continue
    return None


def probe(page: Page, strategies: list[Strategy], visible: bool = True, frames: list[Frame] | None = None) -> Match | None:
    """Single non-waiting pass over all strategies and frames (or only ``frames`` when given)."""
    for s in strategies:
        if s.by in NAVIGATION_ONLY:
            continue
        for frame in frames if frames is not None else iter_frames(page, s.frame):
            try:
                loc = build_locator(frame, s)
            except (PlaywrightError, ValueError):
                continue
            if loc is None:
                continue
            candidate = first_visible(loc, visible)
            if candidate is not None:
                return Match(candidate, frame, s)
    return None


def wait_for(
    page: Page,
    strategies: list[Strategy],
    timeout_s: float,
    check: Callable[[], None] | None = None,
    visible: bool = True,
    key: str = "",
    poll_ms: int = 250,
    frames: list[Frame] | None = None,
) -> Match:
    deadline = time.monotonic() + max(timeout_s, 0.0)
    while True:
        match = probe(page, strategies, visible, frames)
        if match is not None:
            match.key = key
            return match
        if time.monotonic() >= deadline:
            tried = ", ".join(s.describe() for s in strategies if s.by not in NAVIGATION_ONLY)
            raise ElementNotFound(f"'{key or 'element'}' not found after {timeout_s:g}s (tried: {tried})")
        if check is not None:
            check()
        page.wait_for_timeout(poll_ms)


def wait_any(
    page: Page,
    groups: dict[str, list[Strategy]],
    timeout_s: float,
    check: Callable[[], None] | None = None,
    visible: bool = True,
    poll_ms: int = 250,
) -> tuple[str, Match] | None:
    """Wait until any group matches; returns ``(group_name, match)`` or ``None`` on timeout."""
    deadline = time.monotonic() + max(timeout_s, 0.0)
    while True:
        for name, strategies in groups.items():
            match = probe(page, strategies, visible)
            if match is not None:
                match.key = name
                return name, match
        if time.monotonic() >= deadline:
            return None
        if check is not None:
            check()
        page.wait_for_timeout(poll_ms)


_LABEL_JS = """(el) => {
  const parts = [];
  const text = (el.innerText || el.textContent || '').trim();
  if (text) parts.push(text);
  if (el.tagName === 'INPUT' && el.type !== 'password' && el.value) parts.push(el.value);
  for (const attr of ['aria-label', 'title', 'alt']) {
    const v = el.getAttribute(attr);
    if (v) parts.push(v);
  }
  return parts.join(' | ').replace(/\\s+/g, ' ').slice(0, 200);
}"""


def element_label(loc: Locator) -> str:
    """Visible text / value / aria-label of an element (used by the safety guard and the logs)."""
    try:
        return str(loc.evaluate(_LABEL_JS) or "")
    except PlaywrightError:
        return ""
