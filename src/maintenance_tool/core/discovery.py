"""Discovery mode: capture the structure of a device Web UI so selectors can be written or corrected.

The pack contains, per snapshot: a screenshot, the HTML of every frame, ARIA snapshots, the list of links /
menu items and form fields; plus a network log (method, URL without query values, status, content type — no
bodies, no cookies, no headers except Content-Type/Disposition). Discovery only navigates; it never clicks
action buttons. Registered secrets (the password) are removed from every text file before writing.
"""

from __future__ import annotations

import json
import logging
import queue
import shutil
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Response

from maintenance_tool import __version__
from maintenance_tool.core import net
from maintenance_tool.core.browser import BrowserManager, BrowserSession, first_line
from maintenance_tool.core.errors import MaintenanceError, MfaRequired, StoppedByUser
from maintenance_tool.core.logging_setup import DeviceLogger, clear_secrets, redact, register_secret
from maintenance_tool.core.models import Credentials, Device
from maintenance_tool.core.output import sanitize_filename, write_json
from maintenance_tool.core.settings import AppSettings
from maintenance_tool.core.stop import StopToken
from maintenance_tool.drivers.base import DriverContext, WebDriverBase
from maintenance_tool.drivers.registry import DriverRegistry, default_registry

log = logging.getLogger("maintenance_tool")

_LINKS_JS = """() => {
  const sel = 'a, button, [role=menuitem], [role=treeitem], [role=tab], [role=link], [role=button], '
            + 'input[type=button], input[type=submit], [onclick]';
  return Array.from(document.querySelectorAll(sel)).slice(0, 3000).map(e => ({
    tag: e.tagName.toLowerCase(),
    text: (e.innerText || e.value || e.getAttribute('aria-label') || e.title || '').replace(/\\s+/g, ' ').trim().slice(0, 120),
    href: e.getAttribute('href') || '',
    id: e.id || '',
    cls: (e.getAttribute('class') || '').slice(0, 80),
    role: e.getAttribute('role') || '',
    onclick: e.hasAttribute('onclick'),
    target: e.getAttribute('target') || '',
    visible: !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length)
  }));
}"""

_FORMS_JS = """() => {
  const labelOf = e => {
    if (e.labels && e.labels.length) return Array.from(e.labels).map(l => l.innerText.trim()).join(' / ');
    return e.getAttribute('aria-label') || e.getAttribute('placeholder') || '';
  };
  return Array.from(document.querySelectorAll('input, select, textarea')).slice(0, 1000).map(e => ({
    tag: e.tagName.toLowerCase(),
    type: e.type || '',
    name: e.name || '',
    id: e.id || '',
    label: labelOf(e).slice(0, 120),
    value: (e.type === 'radio' || e.type === 'checkbox' || e.type === 'submit' || e.type === 'button') ? (e.value || '') : '',
    checked: !!e.checked,
    options: e.tagName === 'SELECT' ? Array.from(e.options).map(o => o.text).slice(0, 50) : undefined,
    visible: !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length)
  }));
}"""

_README = """Discovery pack created by MaintenanceTool {version}
Device: {device}   Driver: {driver}   Created: {created}

pages/NN_<label>/
    screenshot.png       what the page looked like
    page.json            URL, title, frames, links/menu items and form fields per frame
    frames/*.html        HTML of every frame (passwords removed)
    aria_*.yaml          accessibility snapshots
network.jsonl            requests: method, URL (query values hidden), status, content type - no bodies/cookies
api_samples/             only when "Include JSON samples" was selected
manifest.json            summary of the session

Review the files before sharing them: they may contain device names, IP addresses and configuration details.
"""


def hide_query_values(url: str) -> str:
    parts = urlsplit(url)
    if not parts.query:
        return url
    query = urlencode([(k, "…") for k, _ in parse_qsl(parts.query, keep_blank_values=True)])
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


class DiscoveryCollector:
    def __init__(self, session: BrowserSession, pack_dir: Path, include_api_samples: bool, dlog):
        self.session = session
        self.page = session.page
        self.pack_dir = pack_dir
        self.include_api_samples = include_api_samples
        self.log = dlog
        self.network: list[dict[str, Any]] = []
        self.snapshot_count = 0
        self._pending_samples: list[Response] = []
        self._sample_count = 0
        self._t0 = time.monotonic()

    def attach(self) -> None:
        self.session.context.on("response", self._on_response)

    def _on_response(self, response: Response) -> None:
        try:
            request = response.request
            headers = response.headers
            entry = {
                "t": round(time.monotonic() - self._t0, 2),
                "method": request.method,
                "url": hide_query_values(response.url),
                "status": response.status,
                "resource": request.resource_type,
                "content_type": headers.get("content-type", ""),
                "content_disposition": headers.get("content-disposition", ""),
            }
            self.network.append(entry)
            if (self.include_api_samples and request.method == "GET" and "json" in entry["content_type"]
                    and len(self._pending_samples) + self._sample_count < 60):
                self._pending_samples.append(response)
        except Exception:  # noqa: BLE001 - event handlers must never raise
            pass

    def _flush_samples(self) -> None:
        folder = self.pack_dir / "api_samples"
        while self._pending_samples:
            response = self._pending_samples.pop(0)
            try:
                body = response.text()
            except PlaywrightError:
                continue
            if len(body) > 300_000:
                continue
            self._sample_count += 1
            folder.mkdir(parents=True, exist_ok=True)
            name = sanitize_filename(f"{self._sample_count:03d}_{urlsplit(response.url).path.strip('/').replace('/', '_')}.json", 100)
            (folder / name).write_text(redact(body), encoding="utf-8")

    def snapshot(self, label: str) -> Path:
        self.snapshot_count += 1
        folder = self.pack_dir / "pages" / sanitize_filename(f"{self.snapshot_count:02d}_{label}", 60)
        (folder / "frames").mkdir(parents=True, exist_ok=True)
        page_info: dict[str, Any] = {"label": label, "url": hide_query_values(self.page.url), "frames": []}
        try:
            page_info["title"] = self.page.title()
        except PlaywrightError:
            page_info["title"] = ""
        try:
            self.page.screenshot(path=str(folder / "screenshot.png"))
        except PlaywrightError as exc:
            self.log.warning("Discovery screenshot failed: %s", first_line(exc))
        try:
            (folder / "aria_page.yaml").write_text(redact(self.page.aria_snapshot(mode="ai")), encoding="utf-8")
        except (PlaywrightError, TypeError) as exc:
            self.log.debug("Page ARIA snapshot unavailable: %s", exc)
        for index, frame in enumerate(self.page.frames):
            info: dict[str, Any] = {"index": index, "name": frame.name, "url": hide_query_values(frame.url)}
            stem = sanitize_filename(f"{index:02d}_{frame.name or ('main' if index == 0 else 'frame')}", 50)
            try:
                (folder / "frames" / f"{stem}.html").write_text(redact(frame.content()), encoding="utf-8")
                info["links"] = frame.evaluate(_LINKS_JS)
                info["forms"] = frame.evaluate(_FORMS_JS)
            except PlaywrightError as exc:
                info["error"] = first_line(exc)
            try:
                aria = frame.locator("body").aria_snapshot(timeout=5000)
                (folder / f"aria_{stem}.yaml").write_text(redact(aria), encoding="utf-8")
            except PlaywrightError:
                pass
            page_info["frames"].append(info)
        (folder / "page.json").write_text(redact(json.dumps(page_info, indent=2, ensure_ascii=False)), encoding="utf-8")
        self._flush_samples()
        self.log.info("Discovery snapshot %d saved: %s", self.snapshot_count, label)
        return folder

    def finalize(self, manifest: dict[str, Any]) -> Path:
        self._flush_samples()
        lines = "\n".join(json.dumps(e, ensure_ascii=False) for e in self.network)
        (self.pack_dir / "network.jsonl").write_text(redact(lines), encoding="utf-8")
        manifest["snapshots"] = self.snapshot_count
        manifest["network_entries"] = len(self.network)
        write_json(self.pack_dir / "manifest.json", manifest)
        (self.pack_dir / "README.txt").write_text(
            _README.format(version=__version__, device=manifest.get("device"), driver=manifest.get("driver") or "-",
                           created=manifest.get("created")),
            encoding="utf-8",
        )
        zip_path = self.pack_dir.with_suffix(".zip")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in sorted(self.pack_dir.rglob("*")):
                if path.is_file():
                    zf.write(path, path.relative_to(self.pack_dir.parent))
        return zip_path


@dataclass
class DiscoveryRequest:
    device: Device
    driver_id: str  # "" = no driver: the user logs in manually
    credentials: Credentials | None
    settings: AppSettings
    output_root: Path
    include_api_samples: bool = False
    visit_known_pages: bool = True


class DiscoveryEvents:
    def status(self, code: str, detail: str = "") -> None: ...  # running | waiting_login | ready | done | failed

    def snapshots(self, count: int) -> None: ...


class DiscoverySession:
    """Runs in the automation thread; the GUI sends ``snapshot`` / ``continue`` / ``finish`` via :meth:`post`."""

    def __init__(self, request: DiscoveryRequest, events: DiscoveryEvents | None = None,
                 stop: StopToken | None = None, registry: DriverRegistry | None = None,
                 headless: bool = False):
        self.request = request
        self.events = events or DiscoveryEvents()
        self.stop = stop or StopToken()
        self.registry = registry or default_registry()
        self.headless = headless
        self.commands: queue.Queue[str] = queue.Queue()
        self.zip_path: Path | None = None

    def post(self, command: str) -> None:
        self.commands.put(command)

    def _wait_command(self, page, accepted: set[str]) -> str:
        while True:
            if self.stop.stop_requested:
                return "finish"
            try:
                command = self.commands.get_nowait()
            except queue.Empty:
                page.wait_for_timeout(200)  # keeps Playwright events flowing while we wait
                continue
            if command in accepted:
                return command

    def run(self) -> Path | None:
        req = self.request
        dev = req.device
        dlog = DeviceLogger(log, dev.address)
        driver_cls = self.registry.get(req.driver_id) if req.driver_id else None
        if req.credentials:
            register_secret(req.credentials.password)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        pack_dir = req.output_root / sanitize_filename(f"Discovery_{dev.host}_{dev.port or ''}_{stamp}".replace("__", "_"))
        browser: BrowserManager | None = None
        manifest: dict[str, Any] = {
            "tool_version": __version__, "device": dev.address, "driver": driver_cls.id if driver_cls else "",
            "created": datetime.now().isoformat(timespec="seconds"), "visited": [], "errors": [],
        }
        self.events.status("running")
        try:
            pack_dir.mkdir(parents=True, exist_ok=True)
            port = dev.effective_port(driver_cls.default_port if driver_cls else 443)
            url = dev.url(driver_cls.default_port if driver_cls else 443)
            net.tcp_check(dev.host, port, req.settings.timeouts.connect_s)
            browser = BrowserManager(req.settings, headless=self.headless)
            browser.start()
            manifest["browser"] = browser.description
            session = browser.new_session(dlog)
            collector = DiscoveryCollector(session, pack_dir, req.include_api_samples, dlog)
            collector.attach()
            session.goto(url, req.settings.timeouts.page_load_s, req.settings.retries, self.stop.check_force)
            collector.snapshot("login_page")
            self.events.snapshots(collector.snapshot_count)

            driver: WebDriverBase | None = None
            if driver_cls is not None and req.credentials is not None and issubclass(driver_cls, WebDriverBase):
                ctx = DriverContext(page=session.page, context=session.context, session=session, device=dev,
                                    base_url=url, settings=req.settings, log=dlog, stop=self.stop,
                                    selectors=driver_cls.load_selectors())
                driver = driver_cls(ctx)
                try:
                    driver.login(req.credentials)
                except MfaRequired:
                    self.events.status("waiting_login")
                    driver.wait_for_manual_login(req.settings.timeouts.manual_login_s)
                collector.snapshot("after_login")
                if req.visit_known_pages:
                    for key in [k for k in (driver.sel.raw("nav") or {}) if k != "logout"]:
                        try:
                            driver.navigate(f"nav.{key}")
                            driver.settle(800)
                            collector.snapshot(key)
                            manifest["visited"].append(key)
                        except (MaintenanceError, PlaywrightError) as exc:
                            manifest["errors"].append(f"nav.{key}: {first_line(exc)}")
                            dlog.warning("Discovery could not open %s: %s", key, first_line(exc))
            else:
                self.events.status("waiting_login")
                if self._wait_command(session.page, {"continue", "finish"}) == "continue":
                    collector.snapshot("after_login")
            self.events.snapshots(collector.snapshot_count)

            self.events.status("ready")
            while self._wait_command(session.page, {"snapshot", "finish"}) == "snapshot":
                collector.snapshot(f"manual_{collector.snapshot_count + 1}")
                self.events.snapshots(collector.snapshot_count)

            if driver is not None:
                try:
                    driver.logout()
                except (MaintenanceError, PlaywrightError) as exc:
                    manifest["errors"].append(f"logout: {first_line(exc)}")
            self.zip_path = collector.finalize(manifest)
            self.events.status("done", str(self.zip_path))
            return self.zip_path
        except StoppedByUser:
            self.events.status("failed", "stopped by user")
        except (MaintenanceError, PlaywrightError, OSError) as exc:
            detail = f"{exc.code}: {exc.detail}" if isinstance(exc, MaintenanceError) else first_line(exc)
            dlog.error("Discovery failed: %s", detail)
            self.events.status("failed", detail)
        finally:
            if browser is not None:
                browser.stop()
            clear_secrets()
        if pack_dir.exists() and not any(pack_dir.rglob("*.html")):
            shutil.rmtree(pack_dir, ignore_errors=True)
        return None
