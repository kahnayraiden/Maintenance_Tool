from __future__ import annotations

from maintenance_tool.core.inventory import devices_to_csv, load_device_file, parse_device_text, validate_host
from maintenance_tool.core.models import Device


def resolver(text: str):
    return {"cisco": "cisco_sb", "cisco_sb": "cisco_sb", "sg350": "cisco_sb", "auto": "auto"}.get(text.lower())


def test_plain_list_with_comments_ports_and_duplicates():
    text = """
    # core switches
    192.168.1.10
    192.168.1.11:8443
    https://10.0.0.1:10443/login
    192.168.1.10          # duplicate
    192.168.1.300
    nas01.local
    """
    result = parse_device_text(text, default_type="cisco_sb", resolve_type=resolver)
    assert [d.address for d in result.devices] == ["192.168.1.10", "192.168.1.11:8443", "10.0.0.1:10443", "nas01.local"]
    assert all(d.driver_id == "cisco_sb" for d in result.devices)
    reasons = {i.reason for i in result.issues}
    assert reasons == {"duplicate", "invalid_ip"}
    assert result.duplicates == 1


def test_csv_with_header_and_type_alias():
    text = "IP Address;Type;Name;Site\n10.1.1.1;SG350;SW-Core;Gunze\n10.1.1.2;unknownbox;X;Y\n"
    result = parse_device_text(text, resolve_type=resolver)
    assert len(result.devices) == 1
    dev = result.devices[0]
    assert (dev.host, dev.driver_id, dev.name, dev.site) == ("10.1.1.1", "cisco_sb", "SW-Core", "Gunze")
    assert result.issues[0].reason == "unknown_type"


def test_positional_fields_and_existing_duplicates():
    existing = [Device("10.0.0.5")]
    result = parse_device_text("10.0.0.5\n10.0.0.6, cisco, Floor-2, HQ, Switches", resolve_type=resolver, existing=existing)
    assert [d.host for d in result.devices] == ["10.0.0.6"]
    assert result.devices[0].credential == "Switches"


def test_invalid_port_and_hosts():
    result = parse_device_text("10.0.0.1:99999\n-bad-.host\n1.2.3")
    assert [i.reason for i in result.issues] == ["invalid_port", "invalid_host", "invalid_ip"]
    assert validate_host("192.168.001.010") == "invalid_ip"  # leading zeros are ambiguous (octal) and rejected
    assert validate_host("10.20.30.40") is None


def test_roundtrip_csv(tmp_path):
    devices = [Device("10.0.0.1", 8443, "cisco_sb", "SW 1", "Site A", "Default"), Device("10.0.0.2", scheme="http")]
    path = tmp_path / "list.csv"
    path.write_text(devices_to_csv(devices), encoding="utf-8-sig")
    loaded = load_device_file(path, resolve_type=resolver).devices
    assert [(d.host, d.port, d.driver_id, d.name, d.site, d.scheme) for d in loaded] == [
        ("10.0.0.1", 8443, "cisco_sb", "SW 1", "Site A", "https"),
        ("10.0.0.2", None, "auto", "", "", "http"),
    ]
