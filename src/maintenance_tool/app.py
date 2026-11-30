"""Entry point: GUI by default, ``--cli`` for an unattended batch (used to verify the built exe)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from maintenance_tool import APP_NAME, __version__, i18n


def _ensure_console() -> None:
    """The exe is a windowed app: attach to the calling console so ``--cli`` output is visible."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        if kernel32.AttachConsole(-1) or kernel32.AllocConsole():
            sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)  # noqa: SIM115
            sys.stderr = sys.stdout


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=APP_NAME, description="Network device maintenance tool")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    parser.add_argument("--lang", choices=["vi", "en"], help="interface / report language")
    parser.add_argument("--cli", action="store_true", help="run a batch without the GUI")
    parser.add_argument("--devices", help="[cli] device list file (.txt/.csv) or comma-separated hosts")
    parser.add_argument("--type", default="auto", help="[cli] device type for hosts without one (default: auto)")
    parser.add_argument("--username", help="[cli] login username")
    parser.add_argument("--password-env", default="MT_PASSWORD",
                        help="[cli] environment variable that holds the password (never pass it on the command line)")
    parser.add_argument("--output", help="[cli] output folder (default: Documents\\Maintenance)")
    parser.add_argument("--browser", choices=["auto", "msedge", "chrome"], help="[cli] browser to use")
    parser.add_argument("--headless", action="store_true",
                        help="[cli] hide the browser window (implies --screenshot page)")
    parser.add_argument("--screenshot", choices=["screen", "page"],
                        help="[cli] screen = whole screen incl. taskbar and clock, page = web page only")
    parser.add_argument("--sources", default="running", help="[cli] backup sources: running,startup")
    parser.add_argument("--no-backup", action="store_true", help="[cli] skip the configuration backup")
    parser.add_argument("--debug", action="store_true", help="verbose log and page dumps on errors")
    return parser


def run_cli(args: argparse.Namespace) -> int:
    _ensure_console()
    from maintenance_tool.core.inventory import load_device_file, parse_device_text
    from maintenance_tool.core.logging_setup import setup_logging
    from maintenance_tool.core.models import Credentials, RunRequest, TaskSelection
    from maintenance_tool.core.runner import BatchRunner
    from maintenance_tool.core.settings import load_settings
    from maintenance_tool.drivers.registry import default_registry

    settings = load_settings()
    if args.lang:
        settings.language = args.lang
    settings.debug = settings.debug or args.debug
    if args.screenshot:
        settings.screenshot_mode = args.screenshot
    if args.headless:
        settings.headless = True
        settings.screenshot_mode = "page"  # a hidden browser cannot appear on a screen capture
    if args.browser:
        settings.browser = args.browser
    setup_logging(debug=settings.debug)
    registry = default_registry()

    password = os.environ.get(args.password_env, "")
    if not args.devices or not args.username or not password:
        print(f"--cli needs --devices, --username and the password in the {args.password_env} environment variable",
              file=sys.stderr)
        return 2
    default_type = registry.resolve(args.type) or "auto"
    source = Path(args.devices)
    kwargs = {"default_type": default_type, "resolve_type": registry.resolve}
    parsed = load_device_file(source, **kwargs) if source.is_file() else parse_device_text(
        args.devices.replace(",", "\n"), **kwargs)
    for issue in parsed.issues:
        print(f"skipped line {issue.line_no} ({issue.reason}): {issue.text}", file=sys.stderr)
    if not parsed.devices:
        print("no valid device", file=sys.stderr)
        return 2
    request = RunRequest(
        devices=parsed.devices,
        credentials={"Default": Credentials("Default", args.username, password)},
        tasks=TaskSelection(backup=not args.no_backup, backup_sources=[s.strip() for s in args.sources.split(",") if s.strip()]),
        settings=settings,
        output_root=Path(args.output) if args.output else settings.resolved_output_dir(),
    )
    summary = BatchRunner(request, registry=registry).run()
    print(f"Total {summary.total}  Success {summary.success}  Failed {summary.failed}  Skipped {summary.skipped}")
    print(f"Output: {summary.run_dir}")
    return 0 if summary.failed == 0 and not summary.fatal_error else 1


def run_gui(args: argparse.Namespace) -> int:
    from PySide6.QtWidgets import QApplication

    from maintenance_tool.core.logging_setup import setup_logging
    from maintenance_tool.core.settings import load_settings
    from maintenance_tool.drivers.registry import default_registry
    from maintenance_tool.gui.main_window import MainWindow
    from maintenance_tool.gui.style import STYLESHEET, app_icon

    if sys.platform == "win32":
        try:  # own taskbar icon instead of the Python one
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"{APP_NAME}.{__version__}")
        except (AttributeError, OSError):
            pass
    settings = load_settings()
    if args.lang:
        settings.language = args.lang
    i18n.set_language(settings.language)
    setup_logging(debug=settings.debug or args.debug)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setStyleSheet(STYLESHEET)
    app.setWindowIcon(app_icon())
    window = MainWindow(settings, default_registry())
    window.show()
    return app.exec()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cli:
        return run_cli(args)
    return run_gui(args)


if __name__ == "__main__":
    sys.exit(main())
