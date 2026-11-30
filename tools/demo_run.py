"""Run a complete maintenance batch against the mock switches (no real hardware needed).

    .venv\\Scripts\\python tools\\demo_run.py --output <folder> [--lang vi|en] [--visible]

Produces the same output folder as a real run: screenshots, backups, result.json, CSV, Report.html/xlsx.
"""

from __future__ import annotations

import argparse
import secrets
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

from maintenance_tool.core.logging_setup import setup_logging  # noqa: E402
from maintenance_tool.core.models import Credentials, Device, RunRequest, TaskSelection  # noqa: E402
from maintenance_tool.core.runner import BatchRunner  # noqa: E402
from maintenance_tool.core.settings import AppSettings  # noqa: E402
from mock_devices.cisco_sb.server import MockSwitch  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--lang", default="vi", choices=["vi", "en"])
    parser.add_argument("--visible", action="store_true", help="show the browser window")
    parser.add_argument("--screen", action="store_true",
                        help="full-screen screenshots incl. taskbar (takes over the desktop while running)")
    args = parser.parse_args()
    setup_logging()
    password = secrets.token_urlsafe(12)  # throw-away test password for the local mocks
    with MockSwitch("sg350", password=password) as sg350, MockSwitch("sg300", password=password) as sg300:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            closed_port = s.getsockname()[1]
        devices = [
            Device("127.0.0.1", sg350.port, "cisco_sb", "Core-SW-01", "HQ"),
            Device("127.0.0.1", sg300.port, "auto", "Access-SW-02", "HQ"),
            Device("localhost", sg350.port, "cisco_sb", "Wrong-Password", "Branch", credential="Wrong"),
            Device("127.0.0.1", closed_port, "cisco_sb", "Offline-SW", "Branch"),
        ]
        settings = AppSettings(language=args.lang, headless=not args.visible, settle_ms=300,
                               screenshot_mode="screen" if args.screen else "page")
        request = RunRequest(
            devices=devices,
            credentials={"Default": Credentials("Default", "admin", password),
                         "Wrong": Credentials("Wrong", "admin", "wrong-" + password)},
            tasks=TaskSelection(backup_sources=["running", "startup"]),
            settings=settings,
            output_root=Path(args.output),
        )
        summary = BatchRunner(request).run()
    print(f"Output: {summary.run_dir}")
    return 0 if summary.failed == 2 else 1


if __name__ == "__main__":
    sys.exit(main())
