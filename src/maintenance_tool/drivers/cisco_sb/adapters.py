"""SG350 / SG300 differences, kept out of the driver as adapters (spec §26).

Both firmwares back up the configuration with an "Apply" button on a File Management page, but the forms
differ — and on SG300 the word "Download" means *load a file into the switch*. Each adapter selects the
backup options, re-verifies the form, and only then allows the single "Apply" click that starts the download.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from maintenance_tool.core.errors import UnexpectedUI, UnsafeActionBlocked
from maintenance_tool.core.models import BackupOption

if TYPE_CHECKING:
    from maintenance_tool.drivers.cisco_sb.driver import CiscoSBDriver

APPLY_ONLY = ("/^[\\s|]*(apply[\\s|]*)+$/i",)


class CiscoSBAdapter:
    name = ""
    nav_key = ""

    def __init__(self, driver: "CiscoSBDriver"):
        self.d = driver

    def key(self, suffix: str) -> str:
        return f"backup.{self.name}.{suffix}"

    def open_backup_page(self) -> str:
        return self.d.navigate(self.nav_key, self.key("ready"))

    def select_radio(self, suffix: str, what: str) -> None:
        match = self.d.find(self.key(suffix))
        if not match.locator.is_checked():
            match.locator.check()
        if not match.locator.is_checked():
            raise UnexpectedUI(f"could not select {what}")
        self.d.log.info("Selected %s", what)

    def require_checked(self, suffix: str, what: str) -> None:
        if not self.d.find(self.key(suffix), timeout_s=2.0).locator.is_checked():
            raise UnsafeActionBlocked(f"{what} is no longer selected - backup aborted")

    def require_not_checked(self, suffix: str, what: str) -> None:
        match = self.d.try_find(self.key(suffix), timeout_s=1.0)
        if match is not None and match.locator.is_checked():
            raise UnsafeActionBlocked(f"{what} is selected - backup aborted to protect the switch")

    def start_download(self, option: BackupOption, dest_dir: Path) -> Path:
        apply = self.d.find(self.key("apply"))
        session = self.d.ctx.session
        # The form was just verified to be in backup mode, so a confirmation dialog raised by this
        # click belongs to the backup itself and may be accepted (it is logged). Only for this click.
        session.accept_dialogs = True
        try:
            path, _ = self.d.download(
                lambda: self.d.click(apply, allow=APPLY_ONLY, purpose=f"start {option.title} backup"),
                dest_dir,
                option.filename,
                option.default_ext,
            )
        finally:
            session.accept_dialogs = False
        self.d.validate_backup(option, path)
        return path

    def backup(self, option: BackupOption, dest_dir: Path) -> Path:
        raise NotImplementedError


class SG350Adapter(CiscoSBAdapter):
    """Administration > File Management > File Operations."""

    name = "sg350"
    nav_key = "nav.backup_sg350"

    def backup(self, option: BackupOption, dest_dir: Path) -> Path:
        self.select_radio("operation_backup", "Operation Type = Backup File")
        self.d.settle(500)  # the form is re-rendered after the operation type changes
        self.require_not_checked("operation_update", "Operation Type = Update File")
        self.select_radio(f"source_{option.id}", f"Source File Type = {option.title}")
        self.select_radio("method_http", "Copy Method = HTTP/HTTPS")
        # Final check immediately before the only allowed "Apply" click.
        self.require_checked("operation_backup", "Operation Type = Backup File")
        self.require_not_checked("operation_update", "Operation Type = Update File")
        self.require_checked(f"source_{option.id}", f"Source File Type = {option.title}")
        return self.start_download(option, dest_dir)


class SG300Adapter(CiscoSBAdapter):
    """Administration > File Management > Download/Backup Configuration/Log."""

    name = "sg300"
    nav_key = "nav.backup_sg300"

    def backup(self, option: BackupOption, dest_dir: Path) -> Path:
        self.select_radio("transfer_http", "Transfer Method = via HTTP/HTTPS")
        self.d.settle(500)
        self.select_radio("action_backup", "Save Action = Backup")
        self.require_not_checked("action_download", "Save Action = Download (would load a file INTO the switch)")
        self.select_radio(f"source_{option.id}", f"Source File Type = {option.title}")
        self.require_checked("action_backup", "Save Action = Backup")
        self.require_not_checked("action_download", "Save Action = Download")
        self.require_checked(f"source_{option.id}", f"Source File Type = {option.title}")
        return self.start_download(option, dest_dir)


ADAPTERS: dict[str, type[CiscoSBAdapter]] = {"sg350": SG350Adapter, "sg300": SG300Adapter}
