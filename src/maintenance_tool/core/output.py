"""Output folder layout and Windows-safe file naming."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from maintenance_tool.core.models import Device

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}

RUN_PREFIX = "Maintenance_"


def sanitize_filename(name: str, max_len: int = 120, fallback: str = "_") -> str:
    """Make ``name`` safe as a Windows file/folder name (keeps the extension when truncating)."""
    name = _ILLEGAL.sub("_", name or "")
    name = re.sub(r"\s+", " ", name).strip().rstrip(". ")
    if not name:
        return fallback
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    if stem.split(".")[0].upper() in _RESERVED:
        name = f"_{name}"
    if len(name) > max_len:
        ext_part = f".{ext}" if dot and len(ext) <= 10 else ""
        name = name[: max_len - len(ext_part)].rstrip(". ") + ext_part
    return name


def create_run_dir(output_root: Path, now: datetime | None = None) -> Path:
    """``<root>\\Maintenance_YYYY-MM-DD_HH-MM`` (suffixed ``_2``, ``_3``… if it already exists)."""
    now = now or datetime.now()
    output_root.mkdir(parents=True, exist_ok=True)
    base = f"{RUN_PREFIX}{now:%Y-%m-%d_%H-%M}"
    candidate = output_root / base
    counter = 2
    while candidate.exists():
        candidate = output_root / f"{base}_{counter}"
        counter += 1
    candidate.mkdir(parents=True)
    return candidate


def device_dir_name(device: Device) -> str:
    """IP (and port) always stay in the folder name; the user-given name is appended when present."""
    parts = [device.host]
    if device.port is not None:
        parts.append(str(device.port))
    if device.name:
        parts.append(device.name)
    return sanitize_filename("_".join(parts), max_len=80)


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    counter = 2
    while True:
        candidate = path.with_name(f"{path.stem}_{counter}{path.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def relative_to(path: Path, base: Path) -> str:
    try:
        return path.relative_to(base).as_posix()
    except ValueError:
        return path.as_posix()
