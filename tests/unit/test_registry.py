from __future__ import annotations

import shutil
from pathlib import Path

from maintenance_tool.drivers.registry import DriverRegistry

TEMPLATE = Path(__file__).resolve().parents[2] / "src" / "maintenance_tool" / "drivers" / "_template"

DROP_IN = '''
from maintenance_tool.core.models import DASHBOARD, SYSTEM_INFO, EvidencePage
from maintenance_tool.drivers.base import WebDriverBase


class DemoFirewallDriver(WebDriverBase):
    id = "demo_fw"
    display_name = "Demo Firewall"
    vendor = "Demo"
    category = "firewall"
    default_port = 8443
    aliases = ("demo",)
    evidence_pages = (EvidencePage(DASHBOARD, "Dashboard", "01_Dashboard"),)
'''


def test_builtin_and_drop_in_drivers(tmp_path):
    folder = tmp_path / "drivers"
    (folder / "demo_fw").mkdir(parents=True)
    (folder / "demo_fw" / "driver.py").write_text(DROP_IN, encoding="utf-8")
    (folder / "demo_fw" / "selectors.yaml").write_text("login:\n  password: [{by: css, value: '#pw'}]\n", encoding="utf-8")
    (folder / "broken.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")
    (folder / "_ignored.py").write_text("raise RuntimeError('must not load')\n", encoding="utf-8")

    registry = DriverRegistry()
    registry.load_builtin()
    registry.load_external(folder)

    assert registry.get("cisco_sb") is not None
    demo = registry.get("demo_fw")
    assert demo is not None and demo.default_port == 8443
    assert demo.load_selectors().strategies("login.password")[0].value == "#pw"
    assert registry.resolve("DEMO") == "demo_fw"
    assert registry.resolve("sg350") == "cisco_sb"
    assert registry.resolve("Auto") == "auto"
    assert registry.resolve("unknown") is None
    assert len(registry.load_errors) == 1 and "broken.py" in registry.load_errors[0]
    assert [c.category for c in registry.all()] == ["switch", "firewall"]


def test_template_folder_works_as_a_drop_in_driver(tmp_path):
    folder = tmp_path / "drivers"
    shutil.copytree(TEMPLATE, folder / "example_fw", ignore=shutil.ignore_patterns("__pycache__"))
    registry = DriverRegistry()
    registry.load_external(folder)
    assert registry.load_errors == []
    cls = registry.get("example_firewall")
    assert cls is not None and cls.category == "firewall"
    selectors = cls.load_selectors()
    for page in cls.evidence_pages:
        assert selectors.strategies(f"nav.{page.id}")
    assert selectors.strategies("login.password") and selectors.strategies("backup.start")
