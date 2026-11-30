"""Driver API — the single extension point for new device families.

A driver describes how to log in, which evidence pages to screenshot, how to back up the configuration and
how to log out, for one family of devices. Most behaviour is data-driven from the driver's
``selectors.yaml`` (see ``drivers/_template``); a driver overrides methods only where the UI needs logic.

Selector keys understood by :class:`WebDriverBase`::

    detect.title / detect.text / detect.url   regex list used for Type = Auto
    login.username / login.password / login.submit
    login.success / login.failure / login.mfa / login.password_change
    nav.<page_id>        how to open an evidence page (menu path, url, css, …)
    ready.<page_id>      element that proves the page content is loaded
                         (a nav strategy may name another page with `ready: <page_id>`)
    settle.<page_id>     extra delay in ms before the screenshot (added to the user's delay)
    nav.logout           logout control
    popups.dismiss       buttons to close banners/popups after login (Later, Close, …)
    identity_fields.<field>  labels read from the system information page (model, firmware, serial…)
    backup.validate      regex list; a downloaded backup must match one of them
"""

from __future__ import annotations

import inspect
import logging
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urljoin

from playwright.sync_api import BrowserContext, Page
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from maintenance_tool.core import locate, paths, safety, screen
from maintenance_tool.core.browser import BrowserSession, first_line
from maintenance_tool.core.errors import (
    BackupInvalid,
    DownloadFailed,
    ElementNotFound,
    FileSaveError,
    LoginFailed,
    LoginPageNotFound,
    MfaRequired,
    NotSupported,
    PageNotFound,
    PasswordChangeRequired,
    UnsafeActionBlocked,
)
from maintenance_tool.core.locate import Match, Strategy
from maintenance_tool.core.models import (
    SYSTEM_INFO,
    BackupOption,
    Credentials,
    Device,
    DeviceIdentity,
    EvidencePage,
    EvidenceTarget,
    ManagedDevice,
)
from maintenance_tool.core.output import sanitize_filename, unique_path
from maintenance_tool.core.selectors import SelectorSet
from maintenance_tool.core.settings import AppSettings
from maintenance_tool.core.stop import StopToken

IDENTITY_FIELDS = ("model", "firmware", "hostname", "serial", "mac", "hardware", "uptime")

_KV_JS = """() => {
  const out = [];
  const clean = s => (s || '').replace(/\\s+/g, ' ').trim();
  const valueOf = cell => {
    let v = clean(cell.innerText);
    if (!v) {
      const el = cell.querySelector('input:not([type=password]):not([type=hidden]), select, textarea');
      if (el) v = clean(el.tagName === 'SELECT' && el.selectedIndex >= 0 ? el.options[el.selectedIndex].text : el.value);
    }
    return v;
  };
  document.querySelectorAll('tr').forEach(tr => {
    const cells = Array.from(tr.children).filter(c => c.tagName === 'TD' || c.tagName === 'TH');
    if (cells.length >= 2) {
      const key = clean(cells[0].innerText).replace(/:$/, '');
      if (key && key.length <= 80) out.push([key, valueOf(cells[1])]);
    }
  });
  document.querySelectorAll('dt').forEach(dt => {
    const dd = dt.nextElementSibling;
    if (dd && dd.tagName === 'DD') out.push([clean(dt.innerText).replace(/:$/, ''), clean(dd.innerText)]);
  });
  return out;
}"""

_MENU_ROLES = ("treeitem", "menuitem", "link", "tab")


@dataclass
class DriverContext:
    page: Page
    context: BrowserContext
    session: BrowserSession
    device: Device
    base_url: str
    settings: AppSettings
    log: logging.LoggerAdapter
    stop: StopToken
    selectors: SelectorSet
    on_unconfirmed: Callable[[str, Strategy], None] = field(default=lambda key, strategy: None)


class DeviceDriver:
    """Minimal driver contract used by the runner. Subclass :class:`WebDriverBase` instead of this."""

    id: ClassVar[str] = ""
    display_name: ClassVar[str] = ""
    vendor: ClassVar[str] = ""
    category: ClassVar[str] = "switch"  # switch | firewall | nas | controller
    default_port: ClassVar[int] = 443
    aliases: ClassVar[tuple[str, ...]] = ()
    evidence_pages: ClassVar[tuple[EvidencePage, ...]] = ()
    backup_options: ClassVar[tuple[BackupOption, ...]] = ()
    supports_inventory: ClassVar[bool] = False
    selectors_file: ClassVar[str] = "selectors.yaml"

    def __init__(self, ctx: DriverContext):
        self.ctx = ctx
        self.page = ctx.page
        self.log = ctx.log
        self.sel = ctx.selectors

    # ---- class helpers -------------------------------------------------------------------------
    @classmethod
    def selector_files(cls) -> list[Path]:
        """Built-in selectors.yaml, then overrides from the ``drivers`` folder next to the exe."""
        builtin = Path(inspect.getfile(cls)).with_name(cls.selectors_file)
        ext = paths.external_drivers_dir()
        return [builtin, ext / cls.id / "selectors.yaml", ext / f"{cls.id}.selectors.yaml"]

    @classmethod
    def load_selectors(cls) -> SelectorSet:
        return SelectorSet.load(*cls.selector_files())

    @classmethod
    def backup_option(cls, option_id: str) -> BackupOption | None:
        return next((o for o in cls.backup_options if o.id == option_id), None)

    @classmethod
    def evidence_page(cls, page_id: str) -> EvidencePage | None:
        return next((p for p in cls.evidence_pages if p.id == page_id), None)

    @classmethod
    def detect(cls, page: Page, selectors: SelectorSet) -> float:
        """Score 0..1: how sure we are that ``page`` (the login page) belongs to this driver."""
        checks: list[tuple[list[str], str]] = []
        try:
            title = page.title()
        except PlaywrightError:
            title = ""
        texts = []
        for frame in page.frames:
            try:
                texts.append(frame.evaluate("() => document.body ? document.body.innerText.slice(0, 5000) : ''"))
            except PlaywrightError:
                continue
        body = "\n".join(texts)
        for key, haystack in (("detect.title", title), ("detect.text", body), ("detect.url", page.url)):
            patterns = selectors.raw(key) or []
            if patterns:
                checks.append((list(patterns), haystack))
        if not checks:
            return 0.0
        hits = sum(1 for patterns, haystack in checks if any(locate.matches_text(p, haystack) for p in patterns))
        return hits / len(checks)

    # ---- lifecycle, overridden by drivers ------------------------------------------------------
    def login(self, creds: Credentials) -> None:
        raise NotImplementedError

    def is_logged_in(self) -> bool:
        return False

    def wait_for_manual_login(self, timeout_s: float) -> None:
        raise MfaRequired("manual login is not supported by this driver")

    def dismiss_popups(self) -> None:
        pass

    def plan_evidence(self, selected: set[str], include_extras: bool) -> list[EvidenceTarget]:
        targets = []
        for page in self.evidence_pages:
            if (page.standard and page.id in selected) or (not page.standard and include_extras):
                targets.append(EvidenceTarget(page.id, page.title, page.filename, page.full_page))
        return targets

    def open_evidence(self, target: EvidenceTarget) -> str:
        raise NotImplementedError

    def capture(self, target: EvidenceTarget, path: Path) -> None:
        if self.ctx.settings.screenshot_mode == screen.SCREEN:
            self.ctx.session.capture_screen(path)  # browser + Windows taskbar with the clock
        else:
            self.page.screenshot(path=str(path), full_page=target.full_page)

    def identify(self) -> DeviceIdentity:
        return DeviceIdentity(vendor=self.vendor)

    def collect_inventory(self) -> list[ManagedDevice]:
        raise NotSupported("this device type has no inventory")

    def backup(self, option: BackupOption, dest_dir: Path) -> Path:
        raise NotSupported("configuration backup is not implemented for this device type")

    def logout(self) -> None:
        pass


class WebDriverBase(DeviceDriver):
    """Generic Web-UI driver: login, navigation, screenshots and identity driven by selectors.yaml."""

    login_submit_allow: ClassVar[tuple[str, ...]] = ("/log ?in|sign ?in|submit|continue|next|ok/i",)
    popup_allow: ClassVar[tuple[str, ...]] = ("/later|close|not now|skip|cancel|no thanks|dismiss|ok|accept/i",)

    def __init__(self, ctx: DriverContext):
        super().__init__(ctx)
        self.current_page = ""
        self.last_found = ""

    # ---- small helpers -------------------------------------------------------------------------
    @property
    def timeouts(self):
        return self.ctx.settings.timeouts

    def check(self) -> None:
        self.ctx.stop.check_force()

    def strategies(self, key: str) -> list[Strategy]:
        return self.sel.strategies(key)

    def _note(self, match: Match) -> None:
        self.last_found = match.describe()
        self.log.debug("%s found by %s", match.key, match.describe())
        if not match.strategy.confirmed:
            self.ctx.on_unconfirmed(match.key, match.strategy)

    def find(self, key: str, timeout_s: float | None = None, visible: bool = True) -> Match:
        timeout = self.timeouts.element_s if timeout_s is None else timeout_s
        match = locate.wait_for(self.page, self.strategies(key), timeout, check=self.check, visible=visible, key=key)
        self._note(match)
        return match

    def try_find(self, key: str, timeout_s: float = 0.0, visible: bool = True) -> Match | None:
        if not self.sel.has(key):
            return None
        try:
            return self.find(key, timeout_s, visible)
        except ElementNotFound:
            return None

    def fill(self, key: str, value: str, secret: bool = False) -> Match:
        match = self.find(key)
        match.locator.fill(value)
        self.log.debug("Filled %s%s", key, " (value hidden)" if secret else "")
        return match

    def click(self, target: str | Match, *, allow: Iterable[str] = (), purpose: str = "") -> Match:
        """Click an action control after the safety guard approved its label."""
        match = target if isinstance(target, Match) else self.find(target)
        label = locate.element_label(match.locator)
        safety.check_click(label, allow, purpose or match.key)
        self.log.debug("Click '%s' (%s) via %s", label, purpose or match.key, match.describe())
        match.locator.click()
        return match

    def settle(self, ms: int | None = None, page_id: str = "") -> None:
        """Wait for the page to finish drawing before a screenshot.

        Default: let network activity calm down (best effort, max 5 s), then wait the user's delay
        (Settings → delay before screenshot) plus the driver's ``settle.<page_id>`` extra (YAML, ms)."""
        if ms is None:
            ms = self.ctx.settings.settle_ms + int(self.sel.raw(f"settle.{page_id}", 0) or 0) if page_id else self.ctx.settings.settle_ms
            try:
                self.page.wait_for_load_state("networkidle", timeout=5000)
            except PlaywrightError:
                pass  # pages that poll the device never become idle; the fixed delay still applies
        if ms > 0:
            self.log.debug("Waiting %d ms for the page to finish drawing", ms)
            self.page.wait_for_timeout(ms)

    def _frames_signature(self) -> tuple[tuple[str, str], ...]:
        try:
            return tuple((f.name, f.url) for f in self.page.frames)
        except PlaywrightError:
            return ()

    def _wait_frames_changed(self, before: tuple[tuple[str, str], ...], timeout_s: float) -> None:
        """After a navigation click, wait until a frame actually loads something new, so that the
        ready check cannot be satisfied by the page that was displayed before the click."""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if self._frames_signature() != before:
                try:
                    self.page.wait_for_load_state("domcontentloaded", timeout=5000)
                except PlaywrightError:
                    pass
                return
            self.check()
            self.page.wait_for_timeout(200)

    def _wait_ready(self, ready_key: str | None) -> None:
        if ready_key and self.sel.has(ready_key):
            self.find(ready_key)

    # ---- navigation ----------------------------------------------------------------------------
    @staticmethod
    def _menu_item_strategies(text: str, frame: str, clickable_only: bool = False) -> list[Strategy]:
        strategies = [Strategy(by="role", role=role, name=text, exact=True, frame=frame) for role in _MENU_ROLES]
        if not clickable_only:
            strategies.append(Strategy(by="text", value=text, exact=True, frame=frame))
        return strategies

    def _entry_visible(self, s: Strategy) -> bool:
        """Quick check that a navigation strategy can start right now (first menu item / element present)."""
        if s.by == "url":
            return True
        strategies = self._menu_item_strategies(s.path[0], s.frame) if s.by == "menu" and s.path else [s]
        return locate.probe(self.page, strategies) is not None

    def _navigate_menu(self, s: Strategy, short_timeout: float) -> str:
        """Click through a menu path. Items after the first are searched only in the frame of the first
        (the menu frame), so identical text in the content frame is never clicked by mistake."""
        path = list(s.path)
        anchor = None
        for i, item in enumerate(path):
            self.check()
            frames = [anchor] if anchor is not None else None
            match = locate.wait_for(self.page, self._menu_item_strategies(item, s.frame), short_timeout,
                                    check=self.check, key=item, frames=frames)
            anchor = match.frame
            label = locate.element_label(match.locator) or item
            safety.check_navigation(label, " > ".join(path))
            if i == len(path) - 1:
                match.locator.click()
                break
            child = self._menu_item_strategies(path[i + 1], s.frame, clickable_only=True)
            if locate.probe(self.page, child, frames=[anchor]) is not None:
                continue  # parent already expanded
            match.locator.click()
            child_any = self._menu_item_strategies(path[i + 1], s.frame)
            try:
                locate.wait_for(self.page, child_any, min(short_timeout, 3.0), check=self.check, key=path[i + 1], frames=[anchor])
            except ElementNotFound:
                match.locator.click()  # it was expanded and the click collapsed it: open it again
        return "menu " + " > ".join(path)

    def navigate(self, nav_key: str, ready_key: str | None = None) -> str:
        """Open a page using the first strategy of ``nav_key`` that works (and whose ``ready_key`` appears).

        Strategies whose entry point (first menu item / element) is visible are tried first, so a menu
        that does not exist on this firmware costs no waiting."""
        if not self.sel.has(nav_key):
            raise PageNotFound(f"no navigation defined for '{nav_key}'")
        per_strategy = min(self.timeouts.element_s, 8.0)
        strategies = self.strategies(nav_key)
        deadline = time.monotonic() + per_strategy
        while not any(self._entry_visible(s) for s in strategies) and time.monotonic() < deadline:
            self.check()
            self.page.wait_for_timeout(250)
        strategies = sorted(strategies, key=lambda s: not self._entry_visible(s))  # stable: keeps YAML order
        errors = []
        for s in strategies:
            self.check()
            before = self._frames_signature()
            try:
                if s.by == "menu":
                    description = self._navigate_menu(s, per_strategy)
                elif s.by == "url":
                    url = urljoin(self.ctx.base_url, s.value)
                    self.page.goto(url, wait_until="domcontentloaded")
                    description = f"url {s.value}"
                else:
                    match = locate.wait_for(self.page, [s], per_strategy, check=self.check, key=nav_key)
                    safety.check_navigation(locate.element_label(match.locator), nav_key)
                    match.locator.click()
                    description = match.describe()
                self._wait_frames_changed(before, min(per_strategy, 3.0))
                self._wait_ready(f"ready.{s.ready}" if s.ready else ready_key)
            except UnsafeActionBlocked:
                raise
            except (ElementNotFound, PlaywrightError) as exc:
                errors.append(f"{s.describe()}: {first_line(exc)}")
                continue
            if not s.confirmed:
                self.ctx.on_unconfirmed(nav_key, s)
            self.last_found = description
            self.log.info("%s: found via %s", nav_key.split(".")[-1], description)
            return description
        raise PageNotFound(f"{nav_key}: " + " | ".join(errors))

    # ---- login / logout ------------------------------------------------------------------------
    def login(self, creds: Credentials) -> None:
        try:
            self.find("login.password", timeout_s=self.timeouts.page_load_s)
        except ElementNotFound as exc:
            raise LoginPageNotFound("login form not found") from exc
        self.log.info("Login page detected")
        self.fill("login.username", creds.username)
        self.fill("login.password", creds.password, secret=True)
        submit = self.try_find("login.submit", timeout_s=2.0)
        if submit is not None:
            self.click(submit, allow=self.login_submit_allow, purpose="submit login")
        else:
            self.find("login.password").locator.press("Enter")
        self.log.info("Login submitted")
        self._wait_login_outcome()

    def _login_outcomes(self) -> dict[str, list[Strategy]]:
        groups = {}
        for name in ("success", "failure", "mfa", "password_change"):
            strategies = self.sel.strategies_or_empty(f"login.{name}")
            if strategies:
                groups[name] = strategies
        return groups

    def _wait_login_outcome(self) -> None:
        outcome = locate.wait_any(self.page, self._login_outcomes(), self.timeouts.page_load_s, check=self.check)
        if outcome is None:
            raise LoginFailed("no confirmation of a successful login (unexpected page after submit)")
        name, match = outcome
        match.key = f"login.{name}"
        self._note(match)
        if name == "failure":
            raise LoginFailed(f"device reported: {locate.element_label(match.locator)[:120]}")
        if name == "mfa":
            raise MfaRequired("the device asks for a one-time code")
        if name == "password_change":
            raise PasswordChangeRequired("the device requires a password change before login")
        self.log.info("Login successful")

    def is_logged_in(self) -> bool:
        strategies = self.sel.strategies_or_empty("login.success")
        return bool(strategies) and locate.probe(self.page, strategies) is not None

    def wait_for_manual_login(self, timeout_s: float) -> None:
        self.log.warning("Waiting up to %gs for the user to finish login in the browser window…", timeout_s)
        try:
            locate.wait_for(self.page, self.strategies("login.success"), timeout_s, check=self.check, key="login.success")
        except ElementNotFound as exc:
            raise MfaRequired("login was not completed in time") from exc
        self.log.info("Login completed by the user")

    def dismiss_popups(self) -> None:
        strategies = self.sel.strategies_or_empty("popups.dismiss")
        for _ in range(3):
            match = locate.probe(self.page, strategies) if strategies else None
            if match is None:
                return
            try:
                self.click(match, allow=self.popup_allow, purpose="dismiss popup")
                self.settle(500)
            except (UnsafeActionBlocked, PlaywrightError) as exc:
                self.log.warning("Popup not dismissed: %s", first_line(exc))
                return

    def logout(self) -> None:
        if not self.sel.has("nav.logout"):
            return
        self.ctx.session.accept_dialogs = True
        try:
            match = self.find("nav.logout", timeout_s=5.0)
            match.locator.click()
            if self.sel.has("login.password"):
                try:
                    self.find("login.password", timeout_s=10.0)
                except ElementNotFound:
                    self.log.warning("Logout clicked but the login page did not come back")
                    return
            self.log.info("Logged out")
        finally:
            self.ctx.session.accept_dialogs = False

    # ---- evidence ------------------------------------------------------------------------------
    def open_evidence(self, target: EvidenceTarget) -> str:
        description = self.navigate(f"nav.{target.page_id}", f"ready.{target.page_id}")
        self.current_page = target.page_id
        self.settle(page_id=target.page_id)
        return description

    # ---- identity ------------------------------------------------------------------------------
    def read_kv_table(self) -> dict[str, str]:
        result: dict[str, str] = {}
        for frame in self.page.frames:
            try:
                pairs = frame.evaluate(_KV_JS)
            except PlaywrightError:
                continue
            for key, value in pairs:
                if key not in result and len(result) < 150:
                    result[key] = (value or "")[:300]
        return result

    def identity_from_kv(self, kv: dict[str, str]) -> DeviceIdentity:
        identity = DeviceIdentity(vendor=self.vendor)
        lowered = {k.strip().lower(): v for k, v in kv.items()}
        for field_name in IDENTITY_FIELDS:
            for label in self.sel.raw(f"identity_fields.{field_name}") or []:
                value = lowered.get(str(label).strip().lower())
                if value:
                    setattr(identity, field_name, value)
                    break
        identity.facts = {k: v for k, v in kv.items() if v}
        return identity

    def identify(self) -> DeviceIdentity:
        if self.current_page != SYSTEM_INFO and self.sel.has(f"nav.{SYSTEM_INFO}"):
            self.navigate(f"nav.{SYSTEM_INFO}", f"ready.{SYSTEM_INFO}")
            self.current_page = SYSTEM_INFO
            self.settle(500)
        identity = self.identity_from_kv(self.read_kv_table())
        for variant, patterns in (self.sel.raw("variants") or {}).items():
            haystack = " ".join([identity.model, identity.facts.get("PID VID", ""), self.page.title()])
            if any(locate.matches_text(p, haystack) for p in patterns):
                identity.variant = variant
                break
        return identity

    # ---- downloads / backup --------------------------------------------------------------------
    def download(
        self, trigger: Callable[[], None], dest_dir: Path, stem: str, default_ext: str, keep_device_ext: bool = False
    ) -> tuple[Path, str]:
        """Run ``trigger`` and save the file the browser downloads. Returns (saved path, device's filename)."""
        timeout_ms = self.timeouts.download_s * 1000
        try:
            with self.page.expect_download(timeout=timeout_ms) as info:
                trigger()
            download = info.value
        except PlaywrightTimeoutError as exc:
            raise DownloadFailed(f"no download started within {self.timeouts.download_s:g}s") from exc
        failure = download.failure()
        if failure:
            raise DownloadFailed(f"browser reported: {failure}")
        suggested = download.suggested_filename or ""
        ext = Path(suggested).suffix if keep_device_ext and Path(suggested).suffix else default_ext
        dest = unique_path(dest_dir / sanitize_filename(f"{stem}{ext}"))
        try:
            download.save_as(dest)
        except (PlaywrightError, OSError) as exc:
            raise FileSaveError(f"cannot save {dest.name}: {first_line(exc)}") from exc
        self.log.info("Download saved: %s (device name: %s, %d bytes)", dest.name, suggested or "-", dest.stat().st_size)
        return dest, suggested

    def validate_backup(self, option: BackupOption, path: Path) -> None:
        """Reject empty files and HTML error pages; optional ``backup.validate`` regex list must match."""
        problem = ""
        try:
            data = path.read_bytes()[:65536]
        except OSError as exc:
            raise FileSaveError(str(exc)) from exc
        head = data[:2048].decode("utf-8", "ignore").lstrip().lower()
        if not data:
            problem = "downloaded file is empty"
        elif head.startswith("<!doctype html") or head.startswith("<html"):
            problem = "received an HTML page instead of a configuration file"
        else:
            patterns = self.sel.raw("backup.validate") or []
            text = data.decode("utf-8", "ignore")
            if patterns and not any(locate.matches_text(p, text) for p in patterns):
                problem = "file content does not look like a configuration backup"
        if problem:
            invalid = path.with_name(path.name + ".invalid")
            try:
                path.replace(invalid)
            except OSError:
                pass
            raise BackupInvalid(problem)

    # ---- controller helpers (Omada/UniFi/FortiGate API) -----------------------------------------
    def api_get(self, path: str, headers: dict[str, str] | None = None) -> Any:
        """GET a JSON API endpoint with the browser session's cookies."""
        url = urljoin(self.ctx.base_url, path)
        response = self.ctx.context.request.get(url, headers=headers or {}, timeout=self.timeouts.page_load_s * 1000)
        if not response.ok:
            raise PageNotFound(f"GET {path} returned HTTP {response.status}")
        return response.json()
