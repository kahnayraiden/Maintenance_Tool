"""Fast reachability check so offline devices fail in seconds instead of a page-load timeout."""

from __future__ import annotations

import socket

from maintenance_tool.core.errors import DeviceOffline


def tcp_check(host: str, port: int, timeout_s: float) -> None:
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return
    except socket.gaierror as exc:
        raise DeviceOffline(f"cannot resolve {host}: {exc}") from exc
    except TimeoutError as exc:
        raise DeviceOffline(f"{host}:{port} did not answer within {timeout_s:g}s") from exc
    except ConnectionRefusedError as exc:
        raise DeviceOffline(f"{host}:{port} refused the connection (port closed)") from exc
    except OSError as exc:
        raise DeviceOffline(f"{host}:{port} unreachable: {exc}") from exc
