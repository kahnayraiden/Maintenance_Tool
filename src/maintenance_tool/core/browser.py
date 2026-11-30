"""Browser management: installed Edge/Chrome driven by Playwright, one isolated context per device."""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from playwright.sync_api import Browser, BrowserContext, Dialog, Page, Playwright, Request, sync_playwright
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from maintenance_tool.core import paths, screen
from maintenance_tool.core.errors import BrowserLaunchFailed, ConnectionFailed, PageLoadTimeout, UnexpectedUI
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

    def __init__(self, context: BrowserContext, page: Page, dlog: logging.LoggerAdapter, browser_pid: int | None = None):
        self.context = context
        self.page = page
        self.log = dlog
        self.browser_pid = browser_pid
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

    def _maximize(self) -> None:
        try:
            cdp = self.context.new_cdp_session(self.page)
            window_id = cdp.send("Browser.getWindowForTarget")["windowId"]
            cdp.send("Browser.setWindowBounds", {"windowId": window_id, "bounds": {"windowState": "maximized"}})
            cdp.detach()
        except PlaywrightError as exc:
            self.log.debug("Could not maximize the browser window via CDP: %s", first_line(exc))

    def _browser_window(self, timeout_s: float = 5.0) -> int:
        title = ""
        try:
            title = (self.page.title() or "")[:80]
        except PlaywrightError:
            pass
        deadline = time.monotonic() + timeout_s
        while True:
            windows = screen.browser_windows(self.browser_pid, title) if title else []
            if not windows and self.browser_pid is not None:
                windows = screen.browser_windows(self.browser_pid)
            if len(windows) >= 1:
                return windows[0]
            if time.monotonic() >= deadline:
                raise UnexpectedUI(f"browser window not found on the desktop (title '{title}')")
            self.page.wait_for_timeout(250)

    def _clear_hover(self) -> None:
        """After clicking a menu link the automation pointer still hovers it (link URL shown in the
        browser's status bubble). Move it to an empty corner and drop the keyboard focus (view only)."""
        try:
            width, height = self.page.evaluate("() => [window.innerWidth, window.innerHeight]")
            self.page.mouse.move(max(width - 3, 0), max(height - 3, 0))
        except (PlaywrightError, TypeError, ValueError):
            pass
        for frame in self.page.frames:
            try:
                frame.evaluate("() => { const e = document.activeElement; if (e && e !== document.body && e.blur) e.blur(); }")
            except PlaywrightError:
                continue

    def capture_screen(self, path: Path) -> None:
        """Whole monitor (browser maximized in front + Windows taskbar with the clock)."""
        if not screen.available():
            raise UnexpectedUI("full-screen capture is only available on Windows")
        self._maximize()
        try:
            self.page.bring_to_front()
        except PlaywrightError:
            pass
        self._clear_hover()
        hwnd = self._browser_window()
        screen.capture_window_screen(hwnd, path)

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
        self.pid: int | None = None
        self.screen_mode = settings.screenshot_mode == screen.SCREEN
        if self.screen_mode:
            self.headless = False  # the browser window must be on screen to be captured

    def _find_pid(self) -> None:
        """PID of the browser process, used to find its window for full-screen captures."""
        try:
            cdp = self.browser.new_browser_cdp_session()
            processes = cdp.send("SystemInfo.getProcessInfo").get("processInfo", [])
            cdp.detach()
            self.pid = next((int(p["id"]) for p in processes if p.get("type") == "browser"), None)
        except (PlaywrightError, KeyError, ValueError) as exc:
            log.debug("Browser PID unavailable: %s", first_line(exc))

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
        extra: dict[str, Any] = {}
        if self.screen_mode:
            # Maximized window, and no "controlled by automated test software" bar in the evidence.
            extra = {"args": ["--start-maximized"], "ignore_default_args": ["--enable-automation"]}
        for label, kwargs in self._candidates():
            try:
                self.browser = self._pw.chromium.launch(headless=self.headless, slow_mo=self.slow_mo_ms,
                                                        **kwargs, **extra)
                self.name = label
                self.description = f"{label} {self.browser.version}"
                log.info("Browser: %s (%s)", self.description, "hidden" if self.headless else "visible")
                if self.screen_mode:
                    self._find_pid()
                    log.info("Screenshots: whole screen incl. taskbar and clock - do not use the PC during the run")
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
        size: dict[str, Any] = (
            {"no_viewport": True}  # the page fills the real (maximized) window
            if self.screen_mode
            else {"viewport": {"width": self.settings.viewport_width, "height": self.settings.viewport_height},
                  "device_scale_factor": 1}
        )
        context = self.browser.new_context(
            ignore_https_errors=True,  # self-signed device certificates; applies to this context only
            accept_downloads=True,
            locale="en-US",
            **size,
        )
        context.set_default_timeout(t.element_s * 1000)
        context.set_default_navigation_timeout(t.page_load_s * 1000)
        page = context.new_page()
        return BrowserSession(context, page, dlog, self.pid)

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
