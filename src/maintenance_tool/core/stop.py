"""Cooperative stop signal shared by the GUI thread and the automation thread."""

from __future__ import annotations

import threading

from maintenance_tool.core.errors import StoppedByUser


class StopToken:
    """First STOP: finish the current step, log out, skip the rest. Second STOP (force): abort as soon as possible."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._force = threading.Event()

    def request_stop(self) -> None:
        self._stop.set()

    def request_force_stop(self) -> None:
        self._stop.set()
        self._force.set()

    @property
    def stop_requested(self) -> bool:
        return self._stop.is_set()

    @property
    def force_requested(self) -> bool:
        return self._force.is_set()

    def check_force(self) -> None:
        """Called inside long waits: aborts only on a force stop."""
        if self._force.is_set():
            raise StoppedByUser("force stop requested")

    def check(self) -> None:
        """Called between steps: aborts on any stop request."""
        if self._stop.is_set():
            raise StoppedByUser("stop requested")
