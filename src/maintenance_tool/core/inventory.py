"""Parsing and saving device lists (pasted text, TXT or CSV)."""

from __future__ import annotations

import csv
import io
import ipaddress
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from maintenance_tool.core.models import AUTO, DEFAULT_CREDENTIAL, Device

_HOSTNAME_RE = re.compile(r"^(?=.{1,253}$)(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))*$")
_DIGITS_AND_DOTS = re.compile(r"^[0-9.]+$")

CSV_HEADER = ["host", "port", "type", "name", "site", "credential"]
_HEADER_ALIASES = {
    "host": "host", "ip": "host", "ip address": "host", "address": "host", "hostname": "host",
    "port": "port",
    "type": "type", "device type": "type", "driver": "type",
    "name": "name", "device name": "name",
    "site": "site", "location": "site",
    "credential": "credential", "credentials": "credential", "profile": "credential",
}

TypeResolver = Callable[[str], "str | None"]


@dataclass
class ParseIssue:
    line_no: int
    text: str
    reason: str  # i18n key suffix: invalid_ip | invalid_host | invalid_port | unknown_type | duplicate


@dataclass
class ParseResult:
    devices: list[Device] = field(default_factory=list)
    issues: list[ParseIssue] = field(default_factory=list)

    @property
    def duplicates(self) -> int:
        return sum(1 for i in self.issues if i.reason == "duplicate")


def validate_host(host: str, allow_hostnames: bool = True) -> str | None:
    """Return an error reason for ``host`` or ``None`` when it is valid."""
    if not host:
        return "invalid_host"
    if _DIGITS_AND_DOTS.match(host):
        try:
            ipaddress.IPv4Address(host)
        except ValueError:
            return "invalid_ip"
        return None
    if not allow_hostnames or not _HOSTNAME_RE.match(host):
        return "invalid_host"
    return None


def split_address(text: str) -> tuple[str, str, int | None]:
    """``"https://10.0.0.1:8443/x"`` -> ``("https", "10.0.0.1", 8443)``. Raises ValueError on a bad port."""
    text = text.strip()
    scheme = "https"
    if "://" in text:
        parts = urlsplit(text)
        scheme = (parts.scheme or "https").lower()
        if scheme not in ("http", "https"):
            raise ValueError("invalid_host")
        netloc = parts.netloc
    else:
        netloc = text.split("/", 1)[0]
    host, port = netloc, None
    if netloc.count(":") == 1:
        host, port_text = netloc.split(":")
        if not port_text.isdigit() or not 1 <= int(port_text) <= 65535:
            raise ValueError("invalid_port")
        port = int(port_text)
    elif netloc.count(":") > 1:
        raise ValueError("invalid_host")  # IPv6 is not supported
    return scheme, host.strip().rstrip("."), port


def parse_fields(
    fields: dict[str, str],
    default_type: str = AUTO,
    default_site: str = "",
    default_credential: str = DEFAULT_CREDENTIAL,
    resolve_type: TypeResolver | None = None,
    allow_hostnames: bool = True,
) -> Device:
    """Build a Device from named fields; raises ValueError(reason) when invalid."""
    scheme, host, port = split_address(fields.get("host", ""))
    reason = validate_host(host, allow_hostnames)
    if reason:
        raise ValueError(reason)
    port_text = (fields.get("port") or "").strip()
    if port_text:
        if not port_text.isdigit() or not 1 <= int(port_text) <= 65535:
            raise ValueError("invalid_port")
        port = int(port_text)
    type_text = (fields.get("type") or "").strip()
    driver_id = default_type
    if type_text:
        resolved = resolve_type(type_text) if resolve_type else type_text.lower()
        if not resolved:
            raise ValueError("unknown_type")
        driver_id = resolved
    return Device(
        host=host,
        port=port,
        driver_id=driver_id,
        name=(fields.get("name") or "").strip(),
        site=(fields.get("site") or "").strip() or default_site,
        credential=(fields.get("credential") or "").strip() or default_credential,
        scheme=scheme,
    )


def _split_cells(line: str) -> list[str]:
    if any(ch in line for ch in ",;\t"):
        normalized = line.replace(";", ",").replace("\t", ",")
        return [c.strip() for c in next(csv.reader([normalized], skipinitialspace=True))]
    parts = line.split()
    return parts if len(parts) <= 2 else parts[:2] + [" ".join(parts[2:])]


def _header_map(row: list[str]) -> dict[int, str] | None:
    mapping = {}
    for idx, cell in enumerate(row):
        key = _HEADER_ALIASES.get(cell.strip().lower())
        if key:
            mapping[idx] = key
    return mapping if "host" in mapping.values() else None


def parse_device_text(
    text: str,
    default_type: str = AUTO,
    default_site: str = "",
    default_credential: str = DEFAULT_CREDENTIAL,
    resolve_type: TypeResolver | None = None,
    allow_hostnames: bool = True,
    existing: list[Device] | None = None,
) -> ParseResult:
    """Parse one device per line: ``host[:port]`` or ``host, type, name, site, credential``.

    Blank lines and ``#`` comments are ignored; a CSV header line (host,type,…) is honoured.
    Duplicates (same host and port, also against ``existing``) are reported and dropped.
    """
    result = ParseResult()
    seen = {d.key() for d in (existing or [])}
    columns: dict[int, str] | None = None
    positional = ["host", "type", "name", "site", "credential"]
    first_line = True
    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        cells = _split_cells(line)
        if first_line:
            first_line = False
            columns = _header_map(cells)
            if columns:
                continue
        if columns:
            fields = {name: cells[idx] for idx, name in columns.items() if idx < len(cells)}
        else:
            fields = {name: cells[idx] for idx, name in enumerate(positional) if idx < len(cells)}
        try:
            device = parse_fields(fields, default_type, default_site, default_credential, resolve_type, allow_hostnames)
        except ValueError as exc:
            result.issues.append(ParseIssue(line_no, raw.strip(), str(exc)))
            continue
        if device.key() in seen:
            result.issues.append(ParseIssue(line_no, raw.strip(), "duplicate"))
            continue
        seen.add(device.key())
        result.devices.append(device)
    return result


def load_device_file(path: Path, **kwargs) -> ParseResult:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-16", "cp1258", "latin-1"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    return parse_device_text(text, **kwargs)


def devices_to_csv(devices: list[Device]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(CSV_HEADER)
    for d in devices:
        host = d.host if d.scheme == "https" else f"{d.scheme}://{d.host}"
        writer.writerow([host, d.port or "", d.driver_id, d.name, d.site, d.credential])
    return buf.getvalue()


def save_device_file(path: Path, devices: list[Device]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(devices_to_csv(devices), encoding="utf-8-sig")
