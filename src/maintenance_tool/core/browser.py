"""Browser management: installed Edge/Chrome driven by Playwright, one isolated context per device."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from playwright.sync_api import Browser, BrowserContext, Dialog, Page, Playwright, Request, sync_playwright
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from maintenance_tool.core import paths
from maintenance_tool.core.errors import BrowserLaunchFailed, ConnectionFailed, PageLoadTimeout
from maintenance_tool.core.logging_setup import redact
from maintenance_tool.core.output import sanitize_filename
from maintenance_tool.core.settings import AppSettings

log = logging.getLogger("maintenance_tool")

_BROWSER_EXES = {
    "msedge": [r"Microsoft\Edge\Application\msedge.exe"],
    "chrome": [r"Google\Chrome\Application\chrome.exe"],
}


def first_line(exc: BaseException) -> str:
    text = str(exc).strip().splitlines()
    return text[0] if text else exc.__class__.__name__


def installed_browsers() -> dict[str, Path]:
    """Edge/Chrome executables found in the standard per-machine and per-user locations."""
    roots = [os.environ.get(v) for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    found: dict[str, Path] = {}
    for name, rels in _BROWSER_EXES.items():
        for root in filter(None, roots):
            for rel in rels:
                candidate = Path(root) / rel
                if candidate.is_file():
                    found.setdefault(name, candidate)
    return found


def find_portable_chromium() -> Path | None:
    base = paths.portable_browser_dir()
    if not base.is_dir():
        return None
    for pattern in ("chrome.exe", "*/chrome.exe", "*/*/chrome.exe", "*/*/*/chrome.exe"):
        hits = sorted(base.glob(pattern))
        if hits:
            return hits[0]
    return None


def _short_url(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}{parts.path}" + ("?…" if parts.query else "")


class BrowserSession:
    """One device = one fresh BrowserContext (own cookies, own certificate exceptions)."""

    def __init__(self, context: BrowserContext, page: Page, dlog: logging.LoggerAdapter):
        self.context = context
        self.page = page
        self.log = dlog
        self.accept_dialogs = False
        context.on("request", self._on_request)
        page.on("dialog", self._on_dialog)
        page.on("popup", self._on_popup)

    def _on_request(self, request: Request) -> None:
        try:
            if request.method != "GET":
                self.log.info("AUDIT %s %s", request.method, _short_url(request.url))
        except Exception:  # noqa: BLE001 - event handlers must never raise
            pass

    def _on_dialog(self, dialog: Dialog) -> None:
        try:
            message = redact(dialog.message or "")
            if self.accept_dialogs:
                self.log.info("Dialog accepted: %s", message)
                dialog.accept()
            else:
                self.log.warning("Unexpected dialog dismissed: %s", message)
                dialog.dismiss()
        except Exception:  # noqa: BLE001
            pass

    def _on_popup(self, popup: Page) -> None:
        try:
            self.log.info("Popup window opened: %s", _short_url(popup.url))
        except Exception:  # noqa: BLE001
            pass

    def goto(self, url: str, timeout_s: float, retries: int, check=None) -> None:
        last: Exception | None = None
        for attempt in range(1, retries + 2):
            if check:
                check()
            try:
                self.page.goto(url, wait_until="domcontentloaded", timeout=timeout_s * 1000)
                return
            except PlaywrightTimeoutError:
                last = PageLoadTimeout(f"{url} did not load within {timeout_s:g}s")
            except PlaywrightError as exc:
                last = ConnectionFailed(f"{url}: {first_line(exc)}")
            self.log.warning("Page load failed (attempt %d/%d): %s", attempt, retries + 1, last)
        assert last is not None
        raise last

    def dump_debug(self, dest_dir: Path, label: str) -> None:
        """Screenshot + HTML of every frame (passwords redacted) to troubleshoot selectors."""
        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
            stem = sanitize_filename(label, max_len=60)
            try:
                self.page.screenshot(path=str(dest_dir / f"{stem}.png"))
            except PlaywrightError:
                pass
            index_lines = [f"page url: {self.page.url}"]
            for i, frame in enumerate(self.page.frames):
                index_lines.append(f"frame {i:02d}: name={frame.name!r} url={frame.url}")
                try:
                    html = frame.content()
                except PlaywrightError:
                    continue
                name = sanitize_filename(f"{stem}_frame{i:02d}_{frame.name or 'main'}.html", max_len=90)
                (dest_dir / name).write_text(redact(html), encoding="utf-8")
            (dest_dir / f"{stem}_frames.txt").write_text(redact("\n".join(index_lines)), encoding="utf-8")
        except OSError as exc:
            self.log.warning("Could not write debug dump: %s", exc)

    def close(self) -> None:
        try:
            self.context.close()
        except PlaywrightError:
            pass


class BrowserManager:
    def __init__(self, settings: AppSettings, headless: bool | None = None, slow_mo_ms: int = 0):
        self.settings = settings
        self.headless = settings.headless if headless is None else headless
        self.slow_mo_ms = slow_mo_ms
        self._pw_cm: Any = None
        self._pw: Playwright | None = None
        self.browser: Browser | None = None
        self.name = ""
        self.description = ""

    def _candidates(self) -> list[tuple[str, dict[str, Any]]]:
        pref = (self.settings.browser or "auto").lower()
        candidates: list[tuple[str, dict[str, Any]]] = []
        if pref == "custom" and self.settings.browser_path:
            candidates.append(("custom", {"executable_path": self.settings.browser_path}))
        if pref in ("auto", "msedge"):
            candidates.append(("msedge", {"channel": "msedge"}))
        if pref in ("auto", "chrome"):
            candidates.append(("chrome", {"channel": "chrome"}))
        if pref == "auto":
            portable = find_portable_chromium()
            if portable:
                candidates.append(("portable", {"executable_path": str(portable)}))
        return candidates

    def start(self) -> None:
        errors = []
        try:
            self._pw_cm = sync_playwright()
            self._pw = self._pw_cm.start()
        except Exception as exc:  # noqa: BLE001 - e.g. the Playwright driver was blocked by antivirus
            raise BrowserLaunchFailed(f"Playwright could not start: {first_line(exc)}") from exc
        for label, kwargs in self._candidates():
            try:
                self.browser = self._pw.chromium.launch(headless=self.headless, slow_mo=self.slow_mo_ms, **kwargs)
                self.name = label
                self.description = f"{label} {self.browser.version}"
                log.info("Browser: %s (%s)", self.description, "hidden" if self.headless else "visible")
                return
            except PlaywrightError as exc:
                errors.append(f"{label}: {first_line(exc)}")
                log.warning("Cannot start %s: %s", label, first_line(exc))
        self.stop()
        raise BrowserLaunchFailed("; ".join(errors) or "no supported browser configured")

    def is_connected(self) -> bool:
        try:
            return self.browser is not None and self.browser.is_connected()
        except PlaywrightError:
            return False

    def new_session(self, dlog: logging.LoggerAdapter) -> BrowserSession:
        assert self.browser is not None, "start() must be called first"
        t = self.settings.timeouts
        context = self.browser.new_context(
            ignore_https_errors=True,  # self-signed device certificates; applies to this context only
            accept_downloads=True,
            viewport={"width": self.settings.viewport_width, "height": self.settings.viewport_height},
            device_scale_factor=1,
            locale="en-US",
        )
        context.set_default_timeout(t.element_s * 1000)
        context.set_default_navigation_timeout(t.page_load_s * 1000)
        page = context.new_page()
        return BrowserSession(context, page, dlog)

    def stop(self) -> None:
        if self.browser is not None:
            try:
                self.browser.close()
            except PlaywrightError:
                pass
            self.browser = None
        if self._pw_cm is not None:
            try:
                self._pw_cm.__exit__(None, None, None)
            except Exception:  # noqa: BLE001
                pass
            self._pw_cm = None
            self._pw = None
