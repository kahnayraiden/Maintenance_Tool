"""Driver registry: built-in drivers plus drop-in drivers from the ``drivers`` folder next to the exe."""

from __future__ import annotations

import importlib
import importlib.util
import inspect
import logging
import sys
from pathlib import Path

from playwright.sync_api import Page

from maintenance_tool.core import paths
from maintenance_tool.drivers.base import DeviceDriver

log = logging.getLogger("maintenance_tool")

BUILTIN_MODULES = ("maintenance_tool.drivers.cisco_sb.driver",)
DETECT_THRESHOLD = 0.5
CATEGORY_ORDER = {"switch": 0, "firewall": 1, "nas": 2, "controller": 3}


def _driver_classes(module) -> list[type[DeviceDriver]]:
    return [
        obj
        for _, obj in inspect.getmembers(module, inspect.isclass)
        if issubclass(obj, DeviceDriver) and obj.__module__ == module.__name__ and getattr(obj, "id", "")
    ]


class DriverRegistry:
    def __init__(self) -> None:
        self._drivers: dict[str, type[DeviceDriver]] = {}
        self.sources: dict[str, str] = {}
        self.load_errors: list[str] = []

    def register(self, cls: type[DeviceDriver], source: str = "builtin") -> None:
        if not cls.id:
            raise ValueError(f"{cls.__name__} has no id")
        if cls.id in self._drivers:
            log.info("Driver '%s' replaced by %s", cls.id, source)
        self._drivers[cls.id] = cls
        self.sources[cls.id] = source

    def get(self, driver_id: str) -> type[DeviceDriver] | None:
        return self._drivers.get(driver_id)

    def all(self) -> list[type[DeviceDriver]]:
        return sorted(self._drivers.values(), key=lambda c: (CATEGORY_ORDER.get(c.category, 9), c.display_name))

    def resolve(self, text: str) -> str | None:
        """Map user input ("SG350", "cisco", "cisco_sb", "Auto"…) to a driver id (or "auto")."""
        needle = (text or "").strip().lower()
        if needle in ("", "auto", "tự động", "tu dong"):
            return "auto"
        for cls in self._drivers.values():
            names = {cls.id.lower(), cls.display_name.lower(), *(a.lower() for a in cls.aliases)}
            if needle in names:
                return cls.id
        return None

    def detect(self, page: Page) -> tuple[type[DeviceDriver], float] | None:
        best: tuple[type[DeviceDriver], float] | None = None
        for cls in self.all():
            try:
                score = cls.detect(page, cls.load_selectors())
            except Exception as exc:  # noqa: BLE001 - a broken driver must not break detection
                log.debug("Detection by %s failed: %s", cls.id, exc)
                continue
            log.debug("Detection score %s = %.2f", cls.id, score)
            if best is None or score > best[1]:
                best = (cls, score)
        if best and best[1] >= DETECT_THRESHOLD:
            return best
        return None

    def load_builtin(self) -> None:
        for module_name in BUILTIN_MODULES:
            try:
                module = importlib.import_module(module_name)
            except Exception as exc:  # noqa: BLE001
                self.load_errors.append(f"{module_name}: {exc}")
                log.error("Cannot load built-in driver %s: %s", module_name, exc)
                continue
            for cls in _driver_classes(module):
                self.register(cls, "builtin")

    def load_external(self, folder: Path) -> None:
        """Load ``<folder>/*.py`` and ``<folder>/<name>/driver.py`` (names starting with ``_`` are ignored)."""
        if not folder.is_dir():
            return
        candidates = sorted(p for p in folder.glob("*.py") if not p.name.startswith("_"))
        candidates += sorted(
            p / "driver.py" for p in folder.iterdir()
            if p.is_dir() and not p.name.startswith("_") and (p / "driver.py").is_file()
        )
        for path in candidates:
            stem = path.parent.name if path.name == "driver.py" else path.stem
            module_name = f"mt_external_driver_{stem}"
            try:
                spec = importlib.util.spec_from_file_location(module_name, path)
                if spec is None or spec.loader is None:
                    raise ImportError("cannot create module spec")
                module = importlib.util.module_from_spec(spec)
                sys.modules[module_name] = module
                spec.loader.exec_module(module)
            except Exception as exc:  # noqa: BLE001 - a broken drop-in file must not stop the tool
                self.load_errors.append(f"{path}: {exc}")
                log.error("Cannot load external driver %s: %s", path, exc)
                continue
            found = _driver_classes(module)
            if not found:
                self.load_errors.append(f"{path}: no driver class (subclass of WebDriverBase with an id)")
            for cls in found:
                self.register(cls, str(path))
                log.info("External driver loaded: %s (%s)", cls.id, path)


_default: DriverRegistry | None = None


def default_registry(reload: bool = False) -> DriverRegistry:
    global _default
    if _default is None or reload:
        registry = DriverRegistry()
        registry.load_builtin()
        registry.load_external(paths.external_drivers_dir())
        _default = registry
    return _default
