"""Logging with secret redaction: registered secrets never reach any log output."""

from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path

LOGGER_NAME = "maintenance_tool"
MASK = "***"

_secrets: set[str] = set()
_lock = threading.Lock()


def register_secret(value: str | None) -> None:
    """Remember a secret (e.g. a password) so it is masked in every log line and dump."""
    if value and len(value) >= 3:
        with _lock:
            _secrets.add(value)


def clear_secrets() -> None:
    with _lock:
        _secrets.clear()


def redact(text: str) -> str:
    if not text:
        return text
    with _lock:
        secrets = sorted(_secrets, key=len, reverse=True)
    for secret in secrets:
        if secret in text:
            text = text.replace(secret, MASK)
    return text


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def get_logger() -> logging.Logger:
    return logging.getLogger(LOGGER_NAME)


class DeviceLogger(logging.LoggerAdapter):
    """Prefixes every message with the device address: ``[192.168.1.10] Login successful``."""

    def __init__(self, logger: logging.Logger, device_label: str):
        super().__init__(logger, {})
        self.device_label = device_label

    def process(self, msg, kwargs):
        return f"[{self.device_label}] {msg}", kwargs


def setup_logging(debug: bool = False) -> logging.Logger:
    logger = get_logger()
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    if not any(getattr(h, "_mt_console", False) for h in logger.handlers) and sys.stderr is not None:
        handler = logging.StreamHandler(sys.stderr)
        handler._mt_console = True  # type: ignore[attr-defined]
        handler.setLevel(logging.DEBUG if debug else logging.INFO)
        handler.setFormatter(RedactingFormatter("[%(asctime)s] %(levelname)-7s %(message)s", "%H:%M:%S"))
        logger.addHandler(handler)
    # Playwright/asyncio chatter is not useful for maintenance logs.
    logging.getLogger("asyncio").setLevel(logging.WARNING)
    return logger


def set_console_level(debug: bool) -> None:
    for handler in get_logger().handlers:
        if getattr(handler, "_mt_console", False):
            handler.setLevel(logging.DEBUG if debug else logging.INFO)


def add_file_handler(path: Path, debug: bool) -> logging.Handler:
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setLevel(logging.DEBUG if debug else logging.INFO)
    handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S"))
    get_logger().addHandler(handler)
    return handler


def remove_handler(handler: logging.Handler | None) -> None:
    if handler is None:
        return
    get_logger().removeHandler(handler)
    try:
        handler.close()
    except Exception:  # noqa: BLE001 - closing a log file must never break the run
        pass
