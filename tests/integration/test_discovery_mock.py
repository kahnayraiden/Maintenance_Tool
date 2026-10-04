from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from maintenance_tool.core.browser import installed_browsers
from maintenance_tool.core.discovery import DiscoveryRequest, DiscoverySession, hide_query_values
from maintenance_tool.core.models import Credentials, Device
from mock_devices.cisco_sb.server import MockSwitch

pytestmark = [pytest.mark.integration, pytest.mark.skipif(not installed_browsers(), reason="Edge or Chrome is required")]

PASSWORD = "Disc0very-Test-Pass"


def test_hide_query_values():
    assert hide_query_values("https://h/api?token=abc&x=1") == "https://h/api?token=%E2%80%A6&x=%E2%80%A6"
    assert hide_query_values("https://h/a") == "https://h/a"


def test_discovery_pack_with_driver(fast_settings, tmp_path):
    with MockSwitch("sg350", password=PASSWORD) as switch:
        request = DiscoveryRequest(
            device=Device("127.0.0.1", switch.port, "cisco_sb"),
            driver_id="cisco_sb",
            credentials=Credentials("Default", "admin", PASSWORD),
            settings=fast_settings,
            output_root=tmp_path,
            include_api_samples=True,
        )
        session = DiscoverySession(request, headless=True)
        session.post("snapshot")
        session.post("finish")
        zip_path = session.run()
        assert switch.state.danger_hits == [] and switch.state.logouts == 1

    assert zip_path is not None and zip_path.is_file()
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        blob = b"".join(zf.read(n) for n in names)
        manifest = json.loads(zf.read(next(n for n in names if n.endswith("manifest.json"))))
    assert PASSWORD.encode() not in blob
    assert any(n.endswith("network.jsonl") for n in names)
    assert any("login_page" in n and n.endswith("screenshot.png") for n in names)
    assert any("backup_sg350" in n and n.endswith(".html") for n in names)
    assert set(manifest["visited"]) >= {"dashboard", "system_info", "backup_sg350"}
    assert manifest["snapshots"] >= 5
    page_json = json.loads(zf_read(zip_path, "after_login", "page.json"))
    menu_texts = {link["text"] for frame in page_json["frames"] for link in frame.get("links", [])}
    assert {"Administration", "Status and Statistics"} <= menu_texts


def zf_read(zip_path: Path, folder_part: str, filename: str) -> bytes:
    with zipfile.ZipFile(zip_path) as zf:
        name = next(n for n in zf.namelist() if folder_part in n and n.endswith(filename))
        return zf.read(name)
