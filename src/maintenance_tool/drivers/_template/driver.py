"""TEMPLATE driver - copy this folder to  drivers\\<your_driver>\\  next to MaintenanceTool.exe and edit it.

Steps (details in docs/ADDING_A_DEVICE.md):
  1. Run Tools > Discovery on one real device (choose "No driver yet - I will log in myself") and
     keep the ZIP: it contains the HTML, menus and forms you need for the selectors.
  2. Copy this folder, rename it (e.g. drivers\\fortigate\\), change `id`, names and pages below.
  3. Fill selectors.yaml from the Discovery pack. Mark guesses with `confirmed: false`.
  4. Tools > Reload drivers, then "Test 1 device" with Debug mode on. Fix, repeat.

Everything below is optional except `id`, `display_name` and the selectors for login and navigation.
Only libraries bundled in MaintenanceTool.exe can be imported (Playwright, PyYAML, standard library).
"""

from __future__ import annotations

from pathlib import Path

from maintenance_tool.core.models import (
    DASHBOARD,
    SYSTEM_INFO,
    BackupOption,
    DeviceIdentity,
    EvidencePage,
    ManagedDevice,
)
from maintenance_tool.drivers.base import WebDriverBase


class ExampleFirewallDriver(WebDriverBase):
    id = "example_firewall"                 # unique, lowercase; used in device lists (type column)
    display_name = "Example Firewall"       # shown in the GUI
    vendor = "Example"
    category = "firewall"                   # switch | firewall | nas | controller
    default_port = 443                      # used when the device list has no :port
    aliases = ("example", "examplefw")      # other names accepted in imported lists

    # Screenshots. "dashboard" and "system_info" fill the standard report columns; any other id is an
    # "extra screenshot". Each page needs nav.<id> (and ideally ready.<id>) in selectors.yaml.
    evidence_pages = (
        EvidencePage(DASHBOARD, "Dashboard", "01_Dashboard"),
        EvidencePage(SYSTEM_INFO, "System Information", "02_System_Information"),
        EvidencePage("ha_status", "HA Status", "05_HA_Status"),
    )
    # Backup sources the GUI can request ("running"/"startup" map to the Backup radio buttons).
    backup_options = (
        BackupOption("running", "Configuration", "03_Configuration", ".conf"),
    )
    supports_inventory = False  # True for controllers that list managed devices (see collect_inventory)

    # login(), logout(), open_evidence(), identify() and dismiss_popups() already work from selectors.yaml
    # (WebDriverBase). Override them only when the device needs extra logic, e.g. a two-step login:
    #
    # def login(self, creds):
    #     self.fill("login.username", creds.username)
    #     self.click("login.next", purpose="next")
    #     self.fill("login.password", creds.password, secret=True)
    #     self.click("login.submit", allow=self.login_submit_allow, purpose="submit login")
    #     self._wait_login_outcome()

    def identify(self) -> DeviceIdentity:
        identity = super().identify()  # reads identity_fields.* from the system information page
        if not identity.model:
            identity.model = "Unknown Example Firewall"
        return identity

    def backup(self, option: BackupOption, dest_dir: Path) -> Path:
        # 1. open the backup page (menu path from selectors.yaml, must show backup.ready)
        self.navigate("nav.backup", "backup.ready")
        # 2. prepare the form: only choose options that do NOT change the device
        destination = self.find("backup.destination_local")
        destination.locator.check()
        # 3. the single allowed click that starts the download. The safety guard refuses any label
        #    containing Apply/Save/Restore/... unless it matches `allow` exactly.
        button = self.find("backup.start")
        path, _device_name = self.download(
            lambda: self.click(button, allow=("/^\\s*(back ?up|download|ok)\\s*$/i",), purpose="start backup"),
            dest_dir, option.filename, option.default_ext,
        )
        # 4. reject empty files / HTML error pages (and check backup.validate patterns)
        self.validate_backup(option, path)
        return path

    def collect_inventory(self) -> list[ManagedDevice]:
        # Controllers only: read managed devices through the device's own API with the browser session.
        # data = self.api_get("/api/devices")
        # return [ManagedDevice(name=d["name"], model=d["model"], ip=d["ip"], firmware=d["version"]) for d in data]
        return []
