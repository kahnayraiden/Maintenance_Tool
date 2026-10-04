"""Cisco Small Business switch driver (SG300 / SG350 and compatible Web UIs)."""

from __future__ import annotations

import re
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError

from maintenance_tool.core import locate
from maintenance_tool.core.errors import PageNotFound
from maintenance_tool.core.models import DASHBOARD, SYSTEM_INFO, BackupOption, DeviceIdentity, EvidencePage
from maintenance_tool.drivers.base import WebDriverBase
from maintenance_tool.drivers.cisco_sb.adapters import ADAPTERS, CiscoSBAdapter

_MODEL_RE = re.compile(r"\b(S[GFX]\d{3}[A-Z]?(?:-\d+[A-Z0-9]*)+(?:-K9)?)\b", re.I)
UNKNOWN_MODEL = "Unknown Cisco Small Business Switch"


class CiscoSBDriver(WebDriverBase):
    id = "cisco_sb"
    display_name = "Cisco SG300/SG350"
    vendor = "Cisco"
    category = "switch"
    default_port = 443
    aliases = ("cisco", "sg300", "sg350", "sg", "cisco sb", "cisco small business", "cisco_sg")
    evidence_pages = (
        EvidencePage(DASHBOARD, "Dashboard", "01_Dashboard"),
        EvidencePage(SYSTEM_INFO, "System Information", "02_System_Information"),
    )
    backup_options = (
        BackupOption("running", "Running Configuration", "03_Running-Config", ".cfg"),
        BackupOption("startup", "Startup Configuration", "04_Startup-Config", ".cfg"),
    )

    def __init__(self, ctx):
        super().__init__(ctx)
        self.identity: DeviceIdentity | None = None
        self.adapter: CiscoSBAdapter | None = None

    def _page_text(self) -> str:
        texts = []
        for frame in self.page.frames:
            try:
                texts.append(frame.evaluate("() => document.body ? document.body.innerText.slice(0, 4000) : ''"))
            except PlaywrightError:
                continue
        return "\n".join(texts)

    def identify(self) -> DeviceIdentity:
        identity = super().identify()
        # "SG350-28 28-Port Gigabit Managed Switch" -> model "SG350-28"; the full text stays in facts.
        found = _MODEL_RE.search(" ".join([identity.model, identity.facts.get("PID VID", ""), self._page_text()]))
        if found:
            identity.model = found.group(1).upper()
        if not identity.model:
            identity.model = UNKNOWN_MODEL
        if not identity.variant:
            identity.variant = self._variant_from_text(identity.model + "\n" + self._page_text())
        self.identity = identity
        if identity.variant:
            self.log.info("Detected device: Cisco %s (%s adapter)", identity.model, identity.variant.upper())
        return identity

    def _variant_from_text(self, text: str) -> str:
        for variant, patterns in (self.sel.raw("variants") or {}).items():
            if any(locate.matches_text(p, text) for p in patterns):
                return variant
        return ""

    def _adapters_to_try(self) -> list[CiscoSBAdapter]:
        if self.adapter is not None:
            return [self.adapter]
        variant = self.identity.variant if self.identity else self._variant_from_text(self._page_text())
        order = ["sg300", "sg350"] if variant == "sg300" else ["sg350", "sg300"]
        return [ADAPTERS[name](self) for name in order]

    def backup(self, option: BackupOption, dest_dir: Path) -> Path:
        errors = []
        for adapter in self._adapters_to_try():
            try:
                adapter.open_backup_page()
            except PageNotFound as exc:
                errors.append(f"{adapter.name}: {exc.detail}")
                continue
            self.adapter = adapter
            return adapter.backup(option, dest_dir)
        raise PageNotFound("configuration backup page not found - " + " | ".join(errors))
