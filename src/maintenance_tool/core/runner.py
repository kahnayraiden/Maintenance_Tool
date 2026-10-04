"""Batch runner: processes devices one after another in the automation thread (no Qt dependency)."""

from __future__ import annotations

import logging
import platform
import time
import traceback
from collections.abc import Callable
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from maintenance_tool import __version__
from maintenance_tool.core import net
from maintenance_tool.core.browser import BrowserManager, BrowserSession, first_line
from maintenance_tool.core.errors import (
    BrowserLaunchFailed,
    ElementNotFound,
    InternalError,
    LoginFailed,
    MaintenanceError,
    MfaRequired,
    NotSupported,
    StoppedByUser,
    UnexpectedUI,
    UnknownDeviceType,
)
from maintenance_tool.core.locate import Strategy
from maintenance_tool.core.logging_setup import DeviceLogger, add_file_handler, clear_secrets, register_secret, remove_handler
from maintenance_tool.core.models import (
    AUTO,
    BACKUP,
    DEFAULT_CREDENTIAL,
    EVIDENCE,
    IDENTIFY,
    INVENTORY,
    LOGIN,
    LOGOUT,
    STANDARD_PAGES,
    Credentials,
    DeviceResult,
    DeviceStatus,
    EvidenceTarget,
    RunRequest,
    RunSummary,
    StepResult,
    StepStatus,
    now_str,
)
from maintenance_tool.core.output import create_run_dir, device_dir_name, relative_to, sanitize_filename, write_json
from maintenance_tool.core.stop import StopToken
from maintenance_tool.drivers.base import DeviceDriver, DriverContext
from maintenance_tool.drivers.registry import DriverRegistry, default_registry

log = logging.getLogger("maintenance_tool")


class RunnerEvents:
    """Progress callbacks, invoked from the automation thread. The GUI turns them into Qt signals."""

    def run_started(self, run_dir: Path, total: int) -> None: ...

    def device_started(self, index: int, result: DeviceResult) -> None: ...

    def step_started(self, index: int, step: StepResult) -> None: ...

    def device_finished(self, index: int, result: DeviceResult) -> None: ...

    def manual_action(self, index: int, code: str) -> None: ...

    def run_finished(self, summary: RunSummary) -> None: ...


def _wrap_playwright_error(exc: Exception) -> MaintenanceError:
    if isinstance(exc, PlaywrightTimeoutError):
        return ElementNotFound(f"timeout: {first_line(exc)}")
    return UnexpectedUI(first_line(exc))


class BatchRunner:
    def __init__(
        self,
        request: RunRequest,
        events: RunnerEvents | None = None,
        stop: StopToken | None = None,
        registry: DriverRegistry | None = None,
        browser_factory: Callable[..., BrowserManager] = BrowserManager,
        tcp_check: Callable[[str, int, float], None] = net.tcp_check,
        headless_override: bool | None = None,
    ):
        self.request = request
        self.headless_override = headless_override
        self.settings = request.settings
        self.tasks = request.tasks
        self.events = events or RunnerEvents()
        self.stop = stop or StopToken()
        self.registry = registry or default_registry()
        self.browser_factory = browser_factory
        self.tcp_check = tcp_check
        self.test_mode = request.mode == "test"
        self.debug = self.settings.debug or self.test_mode
        self.browser: BrowserManager | None = None
        self.run_dir: Path = Path()
        self.summary = RunSummary(run_dir=None, started=now_str())

    # ==== run ===================================================================================
    def run(self) -> RunSummary:
        from maintenance_tool.reports import write_reports
        from maintenance_tool.reports.csv_log import CsvLog

        summary = self.summary
        summary.results = [DeviceResult(index=i, device=d) for i, d in enumerate(self.request.devices)]
        for creds in self.request.credentials.values():
            register_secret(creds.password)
        try:
            self.run_dir = create_run_dir(self.request.output_root)
        except OSError as exc:
            summary.fatal_error = f"FILE_SAVE_ERROR: {exc}"
            log.error("Cannot create the output folder in %s: %s", self.request.output_root, exc)
            for res in summary.results:
                res.status, res.error_code, res.error_detail = DeviceStatus.FAILED, "FILE_SAVE_ERROR", str(exc)
            summary.finished = now_str()
            clear_secrets()
            self.events.run_finished(summary)
            return summary

        summary.run_dir = self.run_dir
        handler = add_file_handler(self.run_dir / "run.log", self.debug)
        csv_log = CsvLog(self.run_dir / "Maintenance_Log.csv")
        summary.csv_path = csv_log.path
        self._log_header()
        self.events.run_started(self.run_dir, len(summary.results))
        fatal: MaintenanceError | None = None
        try:
            for res in summary.results:
                if fatal is not None:
                    self._fail_without_start(res, fatal)
                elif self.stop.stop_requested:
                    self._skip_device(res)
                else:
                    self.events.device_started(res.index, res)
                    try:
                        self._process_device(res)
                    except BrowserLaunchFailed as exc:
                        fatal = exc
                        self._fail_without_start(res, exc)
                    except Exception as exc:  # noqa: BLE001 - a bug must not stop the batch
                        log.error("Internal error on %s: %s\n%s", res.device.address, exc, traceback.format_exc())
                        res.status, res.error_code, res.error_detail = DeviceStatus.FAILED, "INTERNAL_ERROR", str(exc)
                self._save_device(res, csv_log)
        finally:
            if self.browser is not None:
                self.browser.stop()
            summary.finished = now_str()
            summary.stopped = self.stop.stop_requested
            if fatal is not None:
                summary.fatal_error = f"{fatal.code}: {fatal.detail}"
            try:
                write_reports(summary, self.settings.language)
            except Exception as exc:  # noqa: BLE001
                log.error("Report generation failed: %s\n%s", exc, traceback.format_exc())
            log.info(
                "Maintenance finished: total %d, success %d, failed %d, skipped %d%s",
                summary.total, summary.success, summary.failed, summary.skipped,
                " (stopped by user)" if summary.stopped else "",
            )
            log.info("Output: %s", self.run_dir)
            remove_handler(handler)
            clear_secrets()
            self.events.run_finished(summary)
        return summary

    def _log_header(self) -> None:
        t = self.settings.timeouts
        log.info("%s %s on %s (Python %s)", "MaintenanceTool", __version__, platform.platform(), platform.python_version())
        log.info("Mode: %s | devices: %d | output: %s", self.request.mode, len(self.request.devices), self.run_dir)
        log.info(
            "Tasks: dashboard=%s system_info=%s extras=%s info=%s backup=%s %s",
            self.tasks.dashboard, self.tasks.system_info, self.tasks.extras, self.tasks.collect_info,
            self.tasks.backup, ",".join(self.tasks.backup_sources) if self.tasks.backup else "",
        )
        log.info(
            "Timeouts: connect %gs, page %gs, element %gs, download %gs | retries %d",
            t.connect_s, t.page_load_s, t.element_s, t.download_s, self.settings.retries,
        )

    def _save_device(self, res: DeviceResult, csv_log) -> None:
        if res.output_dir:
            try:
                write_json(self.run_dir / res.output_dir / "result.json", res.to_dict())
            except OSError as exc:
                log.error("Cannot write result.json for %s: %s", res.device.address, exc)
        try:
            csv_log.append(res)
        except OSError as exc:
            log.error("Cannot append to Maintenance_Log.csv: %s", exc)
        self.events.device_finished(res.index, res)

    def _skip_device(self, res: DeviceResult) -> None:
        res.status = DeviceStatus.SKIPPED
        res.error_code, res.error_detail = "STOPPED_BY_USER", "not started"
        res.finished = now_str()

    def _fail_without_start(self, res: DeviceResult, exc: MaintenanceError) -> None:
        res.status = DeviceStatus.FAILED
        res.error_code, res.error_detail = exc.code, exc.detail
        res.finished = now_str()

    # ==== one device ============================================================================
    def _ensure_browser(self) -> BrowserManager:
        if self.browser is None or not self.browser.is_connected():
            if self.browser is not None:
                log.warning("Browser connection lost - restarting the browser")
                self.browser.stop()
            headless = False if self.test_mode else self.settings.headless
            if self.headless_override is not None:
                headless = self.headless_override
            slow_mo = self.settings.slow_mo_ms if self.test_mode else 0
            self.browser = self.browser_factory(self.settings, headless=headless, slow_mo_ms=slow_mo)
            self.browser.start()
            self.summary.browser = self.browser.description
        return self.browser

    def _credentials_for(self, credential: str) -> Credentials | None:
        creds = self.request.credentials
        return creds.get(credential) or creds.get(DEFAULT_CREDENTIAL)

    def _plan_steps(self, res: DeviceResult, driver_cls: type[DeviceDriver] | None) -> None:
        steps = [StepResult(id=LOGIN, kind=LOGIN, title="Login")]
        steps += self._evidence_placeholders(driver_cls)
        if self.tasks.collect_info:
            steps.append(StepResult(id=IDENTIFY, kind=IDENTIFY, title="Device information"))
            if driver_cls is not None and driver_cls.supports_inventory:
                steps.append(StepResult(id=INVENTORY, kind=INVENTORY, title="Managed devices"))
        if self.tasks.backup:
            for source in self.tasks.backup_sources:
                option = driver_cls.backup_option(source) if driver_cls else None
                step = StepResult(id=f"{BACKUP}:{source}", kind=BACKUP, ref=source,
                                  title=f"{option.title if option else source.capitalize()} backup")
                if driver_cls is not None and option is None:
                    step.status, step.message = StepStatus.NOT_SUPPORTED, "not available on this device type"
                steps.append(step)
        steps.append(StepResult(id=LOGOUT, kind=LOGOUT, title="Logout"))
        res.steps = steps

    def _evidence_placeholders(self, driver_cls: type[DeviceDriver] | None) -> list[StepResult]:
        steps = []
        titles = {"dashboard": "Dashboard", "system_info": "System Information"}
        for page_id in STANDARD_PAGES:
            if page_id not in self.tasks.selected_pages():
                continue
            page = driver_cls.evidence_page(page_id) if driver_cls else None
            step = StepResult(id=f"{EVIDENCE}:{page_id}", kind=EVIDENCE, ref=page_id,
                              title=page.title if page else titles[page_id])
            if driver_cls is not None and page is None:
                step.status, step.message = StepStatus.NOT_SUPPORTED, "no such page on this device type"
            steps.append(step)
        if self.tasks.extras and driver_cls is not None:
            for page in driver_cls.evidence_pages:
                if not page.standard:
                    steps.append(StepResult(id=f"{EVIDENCE}:{page.id}", kind=EVIDENCE, ref=page.id, title=page.title))
        return steps

    def _replace_evidence_steps(self, res: DeviceResult, targets: list[EvidenceTarget]) -> None:
        planned = {t.page_id for t in targets}
        new_steps = []
        for target in targets:
            new_steps.append(StepResult(id=f"{EVIDENCE}:{target.key}", kind=EVIDENCE, ref=target.page_id, title=target.title))
        kept_unsupported = [s for s in res.steps if s.kind == EVIDENCE and s.status == StepStatus.NOT_SUPPORTED
                            and s.ref not in planned]
        others = [s for s in res.steps if s.kind != EVIDENCE]
        res.steps = others[:1] + new_steps + kept_unsupported + others[1:]

    def _process_device(self, res: DeviceResult) -> None:
        dev = res.device
        dlog = DeviceLogger(log, dev.address)
        res.status, res.started = DeviceStatus.PROCESSING, now_str()
        t0 = time.monotonic()
        device_dir = self.run_dir / device_dir_name(dev)
        device_dir.mkdir(parents=True, exist_ok=True)
        res.output_dir = relative_to(device_dir, self.run_dir)

        driver_cls: type[DeviceDriver] | None = None
        if dev.driver_id and dev.driver_id != AUTO:
            driver_cls = self.registry.get(dev.driver_id)
        if driver_cls is not None:
            res.driver_id, res.driver_name = driver_cls.id, driver_cls.display_name
        self._plan_steps(res, driver_cls)
        if dev.driver_id not in ("", AUTO) and driver_cls is None:
            self._fail_login_and_skip(res, UnknownDeviceType(f"driver '{dev.driver_id}' is not installed"), dlog)
            self._finalize(res, t0, dlog)
            return

        session: BrowserSession | None = None
        driver: DeviceDriver | None = None
        logged_in = False
        stopped = False
        dlog.info("==== Device %d/%d: %s ====", res.index + 1, len(self.summary.results), dev.address)
        try:
            login_step = res.get_step(LOGIN)
            assert login_step is not None
            self._begin(res, login_step)
            try:
                creds = self._credentials_for(dev.credential)
                if creds is None:
                    raise LoginFailed(f"no credentials for profile '{dev.credential}'")
                port = dev.effective_port(driver_cls.default_port if driver_cls else 443)
                url = dev.url(driver_cls.default_port if driver_cls else 443)
                self.tcp_check(dev.host, port, self.settings.timeouts.connect_s)
                dlog.info("Port %d is reachable", port)
                session = self._ensure_browser().new_session(dlog)
                res.browser = self.browser.description if self.browser else ""
                dlog.info("Navigating to %s", url)
                session.goto(url, self.settings.timeouts.page_load_s, self.settings.retries, self.stop.check_force)
                dlog.info("Page loaded (certificate checks are relaxed for this automation session only)")
                if driver_cls is None:
                    detected = self.registry.detect(session.page)
                    if detected is None:
                        raise UnknownDeviceType("the login page does not match any installed driver")
                    driver_cls = detected[0]
                    dlog.info("Detected device type: %s (score %.2f)", driver_cls.display_name, detected[1])
                    self._plan_steps(res, driver_cls)
                    login_step = res.get_step(LOGIN)
                    assert login_step is not None
                    self._begin(res, login_step)
                res.driver_id, res.driver_name = driver_cls.id, driver_cls.display_name
                driver = driver_cls(self._driver_context(res, session, dlog, driver_cls, url))
                try:
                    driver.login(creds)
                except MfaRequired:
                    if self.settings.headless and not self.test_mode:
                        raise
                    self.events.manual_action(res.index, "MFA_REQUIRED")
                    driver.wait_for_manual_login(self.settings.timeouts.manual_login_s)
                logged_in = True
                driver.dismiss_popups()
                self._succeed(res, login_step, found_by=getattr(driver, "last_found", ""))
                self._debug_dump(session, device_dir, login_step, ok=True)
            except Exception as exc:  # noqa: BLE001 - any failure here ends this device only
                if isinstance(exc, MaintenanceError):
                    error = exc
                elif isinstance(exc, PlaywrightError):
                    error = _wrap_playwright_error(exc)
                else:
                    dlog.error("Internal error during login: %s\n%s", exc, traceback.format_exc())
                    error = InternalError(str(exc))
                if isinstance(error, StoppedByUser):
                    stopped = True
                self._fail(res, login_step, error, dlog)
                if session is not None:
                    self._debug_dump(session, device_dir, login_step, ok=False)
                self._skip_remaining(res, "login failed" if not stopped else "stopped by user")
                if isinstance(error, BrowserLaunchFailed):
                    raise error
                return

            assert driver is not None and session is not None
            try:
                self._run_tasks(res, driver, session, device_dir, dlog)
            except StoppedByUser:
                stopped = True
                self._skip_remaining(res, "stopped by user", include_logout=False)
        finally:
            logout_step = res.get_step(LOGOUT)
            if logout_step is not None:
                if logged_in and driver is not None and session is not None and not self.stop.force_requested:
                    self._run_step(res, logout_step, driver.logout, session, device_dir, dlog, retries=0, final=True)
                elif logout_step.status == StepStatus.PENDING:
                    logout_step.status, logout_step.message = StepStatus.SKIPPED, "not logged in" if not logged_in else "force stop"
            if session is not None:
                session.close()
            self._finalize(res, t0, dlog, stopped)

    def _driver_context(self, res, session, dlog, driver_cls, url) -> DriverContext:
        def on_unconfirmed(key: str, strategy: Strategy) -> None:
            entry = f"{key}: {strategy.describe()}"
            if entry not in res.unconfirmed_selectors:
                res.unconfirmed_selectors.append(entry)
                dlog.warning("Selector '%s' matched an UNCONFIRMED strategy (%s) - verify on a real device", key, strategy.describe())

        return DriverContext(
            page=session.page,
            context=session.context,
            session=session,
            device=res.device,
            base_url=url,
            settings=self.settings,
            log=dlog,
            stop=self.stop,
            selectors=driver_cls.load_selectors(),
            on_unconfirmed=on_unconfirmed,
        )

    def _run_tasks(self, res, driver: DeviceDriver, session, device_dir: Path, dlog) -> None:
        if self.tasks.dashboard or self.tasks.system_info or self.tasks.extras:
            targets = driver.plan_evidence(self.tasks.selected_pages(), self.tasks.extras)
            self._replace_evidence_steps(res, targets)
            for target in targets:
                step = res.get_step(f"{EVIDENCE}:{target.key}")
                assert step is not None
                self._run_step(res, step, lambda t=target, s=step: self._capture(driver, t, s, device_dir, dlog),
                               session, device_dir, dlog)
        if self.tasks.collect_info:
            step = res.get_step(IDENTIFY)
            if step is not None:
                self._run_step(res, step, lambda: self._identify(driver, res, step, dlog), session, device_dir, dlog)
            step_inv = res.get_step(INVENTORY)
            if step_inv is not None:
                self._run_step(res, step_inv, lambda: self._inventory(driver, res, step_inv), session, device_dir, dlog)
        if self.tasks.backup:
            for step in res.steps_of(BACKUP):
                if step.status == StepStatus.NOT_SUPPORTED:
                    continue
                option = type(driver).backup_option(step.ref)
                assert option is not None
                self._run_step(res, step, lambda o=option, s=step: self._backup(driver, o, s, device_dir, dlog),
                               session, device_dir, dlog)

    # ==== step actions ==========================================================================
    def _capture(self, driver: DeviceDriver, target: EvidenceTarget, step: StepResult, device_dir: Path, dlog) -> None:
        step.found_by = driver.open_evidence(target)
        path = device_dir / f"{sanitize_filename(target.filename)}.png"
        driver.capture(target, path)
        step.files = [relative_to(path, self.run_dir)]
        dlog.info("%s screenshot saved: %s", target.title, path.name)

    def _identify(self, driver: DeviceDriver, res: DeviceResult, step: StepResult, dlog) -> None:
        identity = driver.identify()
        res.identity = identity
        step.message = " / ".join(x for x in (identity.model, identity.firmware, identity.hostname) if x)
        dlog.info(
            "Device: model=%s firmware=%s hostname=%s serial=%s",
            identity.model or "-", identity.firmware or "-", identity.hostname or "-", identity.serial or "-",
        )

    def _inventory(self, driver: DeviceDriver, res: DeviceResult, step: StepResult) -> None:
        res.inventory = driver.collect_inventory()
        step.message = f"{len(res.inventory)} devices"

    def _backup(self, driver: DeviceDriver, option, step: StepResult, device_dir: Path, dlog) -> None:
        dlog.info("Starting %s backup", option.title)
        path = driver.backup(option, device_dir)
        step.files = [relative_to(path, self.run_dir)]
        step.message = f"{path.name} ({path.stat().st_size} bytes)"
        dlog.info("Configuration saved: %s", path.name)

    # ==== step bookkeeping ======================================================================
    def _begin(self, res: DeviceResult, step: StepResult) -> None:
        step.status, step.started = StepStatus.RUNNING, now_str()
        step.attempts = max(step.attempts, 1)
        self.events.step_started(res.index, step)

    def _succeed(self, res: DeviceResult, step: StepResult, found_by: str = "") -> None:
        step.status, step.finished = StepStatus.SUCCESS, now_str()
        if found_by and not step.found_by:
            step.found_by = found_by

    def _fail(self, res: DeviceResult, step: StepResult, exc: MaintenanceError, dlog) -> None:
        step.finished = now_str()
        if isinstance(exc, StoppedByUser):
            step.status, step.message, step.error_code = StepStatus.SKIPPED, "stopped by user", exc.code
            return
        step.status, step.error_code, step.message = StepStatus.FAILED, exc.code, exc.detail
        dlog.error("%s failed: %s", step.title, exc)

    def _run_step(self, res, step: StepResult, action: Callable[[], None], session, device_dir, dlog,
                  retries: int | None = None, final: bool = False) -> None:
        """Run one step with limited retries. Raises StoppedByUser (unless ``final``) when a stop is requested."""
        if step.status in (StepStatus.NOT_SUPPORTED, StepStatus.SKIPPED):
            return
        if not final:
            self.stop.check()
        retries = self.settings.retries if retries is None else retries
        self._begin(res, step)
        started = time.monotonic()
        try:
            for attempt in range(1, retries + 2):
                step.attempts = attempt
                try:
                    if not final:
                        self.stop.check_force()
                    action()
                    self._succeed(res, step)
                    self._debug_dump(session, device_dir, step, ok=True)
                    return
                except StoppedByUser as exc:
                    self._fail(res, step, exc, dlog)
                    if final:
                        return
                    raise
                except NotSupported as exc:
                    step.status, step.message, step.finished = StepStatus.NOT_SUPPORTED, exc.detail, now_str()
                    return
                except (MaintenanceError, PlaywrightError) as exc:
                    error = exc if isinstance(exc, MaintenanceError) else _wrap_playwright_error(exc)
                    if self.stop.force_requested and not final:
                        self._fail(res, step, StoppedByUser("force stop"), dlog)
                        raise StoppedByUser("force stop") from exc
                    if error.retryable and attempt <= retries:
                        dlog.warning("%s failed (attempt %d/%d): %s - retrying", step.title, attempt, retries + 1, error)
                        continue
                    self._fail(res, step, error, dlog)
                    self._debug_dump(session, device_dir, step, ok=False)
                    return
                except Exception as exc:  # noqa: BLE001 - unexpected bug in a driver
                    dlog.error("%s: internal error %s\n%s", step.title, exc, traceback.format_exc())
                    step.status, step.error_code, step.message, step.finished = StepStatus.FAILED, "INTERNAL_ERROR", str(exc), now_str()
                    self._debug_dump(session, device_dir, step, ok=False)
                    return
        finally:
            step.duration_s = round(time.monotonic() - started, 1)

    def _debug_dump(self, session: BrowserSession | None, device_dir: Path, step: StepResult, ok: bool) -> None:
        if session is None or not self.debug or (ok and not self.test_mode):
            return
        index = sum(1 for _ in (device_dir / "debug").glob("*_frames.txt")) + 1 if (device_dir / "debug").exists() else 1
        label = f"{index:02d}_{step.id.replace(':', '_')}_{'ok' if ok else 'failed'}"
        session.dump_debug(device_dir / "debug", label)

    def _fail_login_and_skip(self, res: DeviceResult, exc: MaintenanceError, dlog) -> None:
        step = res.get_step(LOGIN)
        if step is not None:
            self._fail(res, step, exc, dlog)
        self._skip_remaining(res, "login failed")

    def _skip_remaining(self, res: DeviceResult, reason: str, include_logout: bool = True) -> None:
        for step in res.steps:
            if step.kind == LOGOUT and not include_logout:
                continue
            if step.status in (StepStatus.PENDING, StepStatus.RUNNING):
                step.status, step.message = StepStatus.SKIPPED, reason

    def _finalize(self, res: DeviceResult, t0: float, dlog, stopped: bool = False) -> None:
        res.finished = now_str()
        res.duration_s = time.monotonic() - t0
        relevant = [s for s in res.steps if s.kind != LOGOUT]
        failed = [s for s in relevant if s.status == StepStatus.FAILED]
        if failed:
            res.status = DeviceStatus.FAILED
            res.error_code, res.error_detail = failed[0].error_code, failed[0].message
            if len(failed) > 1:
                res.error_detail += f" (+{len(failed) - 1} more failed step(s))"
        elif stopped or any(s.error_code == "STOPPED_BY_USER" for s in relevant):
            res.status = DeviceStatus.STOPPED
            res.error_code, res.error_detail = "STOPPED_BY_USER", "stopped during this device"
        else:
            res.status = DeviceStatus.SUCCESS
        logout = res.get_step(LOGOUT)
        if logout is not None and logout.status == StepStatus.FAILED:
            res.warnings.append(f"logout failed: {logout.message}")
        dlog.info("Device finished: %s in %.0fs", res.status, res.duration_s)
