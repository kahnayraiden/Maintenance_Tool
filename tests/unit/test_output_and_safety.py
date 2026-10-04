from __future__ import annotations

import logging
from datetime import datetime

import pytest

from maintenance_tool.core.errors import UnsafeActionBlocked
from maintenance_tool.core.logging_setup import MASK, RedactingFormatter, register_secret
from maintenance_tool.core.models import Credentials, Device
from maintenance_tool.core.output import create_run_dir, device_dir_name, sanitize_filename
from maintenance_tool.core.safety import check_click, check_navigation


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('a<b>c:"d"/e\\f|g?h*i', "a_b_c__d__e_f_g_h_i"),
        ("CON", "_CON"),
        ("com1.txt", "_com1.txt"),
        ("name. ", "name"),
        ("", "_"),
    ],
)
def test_sanitize_filename(raw, expected):
    assert sanitize_filename(raw) == expected


def test_sanitize_keeps_extension_when_truncating():
    name = sanitize_filename("x" * 300 + ".cfg", max_len=50)
    assert len(name) == 50 and name.endswith(".cfg")


def test_run_dir_is_unique(tmp_path):
    now = datetime(2026, 9, 28, 21, 30)
    first = create_run_dir(tmp_path, now)
    second = create_run_dir(tmp_path, now)
    assert first.name == "Maintenance_2026-09-28_21-30"
    assert second.name == "Maintenance_2026-09-28_21-30_2"


def test_device_dir_name_keeps_ip():
    assert device_dir_name(Device("192.168.1.10")) == "192.168.1.10"
    assert device_dir_name(Device("10.0.0.1", 8443, name="SW/Core 01")) == "10.0.0.1_8443_SW_Core 01"


def test_credentials_repr_hides_password():
    creds = Credentials("Default", "admin", "TopSecret99")
    assert "TopSecret99" not in repr(creds) and "TopSecret99" not in str(creds)


def test_redacting_formatter():
    register_secret("P@ssw0rd-xyz")
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "login with %s", ("P@ssw0rd-xyz",), None)
    assert RedactingFormatter("%(message)s").format(record) == f"login with {MASK}"


@pytest.mark.parametrize("label", ["Apply", "Save", "Reboot", "Restore Defaults", "Delete", "Upgrade Firmware", "Copy/Save"])
def test_guard_blocks_config_changing_buttons(label):
    with pytest.raises(UnsafeActionBlocked):
        check_click(label, purpose="test")


@pytest.mark.parametrize("label", ["Log In", "Login", "OK", "Next", "Logout", "Download", "Backup", "Export", "Close"])
def test_guard_allows_harmless_buttons(label):
    check_click(label, purpose="test")


def test_guard_allows_only_explicit_apply():
    check_click("Apply", allow=("/^[\\s|]*(apply[\\s|]*)+$/i",))
    with pytest.raises(UnsafeActionBlocked):
        check_click("Apply and Reboot", allow=("/^[\\s|]*(apply[\\s|]*)+$/i",))


def test_navigation_guard():
    check_navigation("File Operations")
    check_navigation("Download/Backup Configuration/Log")
    with pytest.raises(UnsafeActionBlocked):
        check_navigation("Reboot")
