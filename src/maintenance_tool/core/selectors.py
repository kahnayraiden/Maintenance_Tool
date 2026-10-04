"""Driver selector files (YAML): built-in defaults deep-merged with optional overrides next to the exe."""

from __future__ import annotations

import copy
import logging
from pathlib import Path
from typing import Any

import yaml

from maintenance_tool.core.locate import Strategy

log = logging.getLogger("maintenance_tool")


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Dicts merge recursively; any other value (lists included) in ``override`` replaces the base value."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


class SelectorSet:
    def __init__(self, data: dict[str, Any] | None = None, sources: list[str] | None = None):
        self.data: dict[str, Any] = data or {}
        self.sources: list[str] = sources or []

    @classmethod
    def load(cls, *files: Path) -> "SelectorSet":
        data: dict[str, Any] = {}
        sources = []
        for path in files:
            if not path or not path.exists():
                continue
            try:
                loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            except (OSError, yaml.YAMLError) as exc:
                log.error("Cannot read selector file %s: %s", path, exc)
                continue
            if not isinstance(loaded, dict):
                log.error("Selector file %s must contain a mapping at top level", path)
                continue
            data = deep_merge(data, loaded)
            sources.append(str(path))
        return cls(data, sources)

    def raw(self, key: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def has(self, key: str) -> bool:
        return self.raw(key) is not None

    def strategies(self, key: str) -> list[Strategy]:
        value = self.raw(key)
        if value is None:
            raise KeyError(f"selector '{key}' is not defined")
        items = value if isinstance(value, list) else [value]
        return [Strategy.from_obj(item) for item in items]

    def strategies_or_empty(self, key: str) -> list[Strategy]:
        return self.strategies(key) if self.has(key) else []
