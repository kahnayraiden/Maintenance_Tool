"""Normalised error types. ``code`` is translated by the GUI/reports (i18n key ``error.<CODE>``)."""

from __future__ import annotations


class MaintenanceError(Exception):
    code = "UNKNOWN_ERROR"
    retryable = False

    def __init__(self, detail: str = ""):
        self.detail = detail
        super().__init__(f"{self.code}: {detail}" if detail else self.code)


class BrowserLaunchFailed(MaintenanceError):
    code = "BROWSER_LAUNCH_FAILED"


class DeviceOffline(MaintenanceError):
    code = "DEVICE_OFFLINE"


class ConnectionFailed(MaintenanceError):
    code = "CONNECTION_FAILED"
    retryable = True


class PageLoadTimeout(MaintenanceError):
    code = "PAGE_LOAD_TIMEOUT"
    retryable = True


class UnknownDeviceType(MaintenanceError):
    code = "UNKNOWN_DEVICE_TYPE"


class LoginPageNotFound(MaintenanceError):
    code = "LOGIN_PAGE_NOT_FOUND"
    retryable = True


class LoginFailed(MaintenanceError):
    """Wrong credentials or account locked: never retried automatically."""

    code = "LOGIN_FAILED"


class MfaRequired(MaintenanceError):
    code = "MFA_REQUIRED"


class PasswordChangeRequired(MaintenanceError):
    code = "PASSWORD_CHANGE_REQUIRED"


class PageNotFound(MaintenanceError):
    code = "PAGE_NOT_FOUND"
    retryable = True


class ElementNotFound(MaintenanceError):
    code = "ELEMENT_NOT_FOUND"
    retryable = True


class UnexpectedUI(MaintenanceError):
    code = "UNEXPECTED_UI"


class DownloadFailed(MaintenanceError):
    code = "DOWNLOAD_FAILED"
    retryable = True


class BackupInvalid(MaintenanceError):
    code = "BACKUP_INVALID"
    retryable = True


class FileSaveError(MaintenanceError):
    code = "FILE_SAVE_ERROR"


class UnsafeActionBlocked(MaintenanceError):
    code = "UNSAFE_ACTION_BLOCKED"


class NotSupported(MaintenanceError):
    code = "NOT_SUPPORTED"


class StoppedByUser(MaintenanceError):
    code = "STOPPED_BY_USER"


class InternalError(MaintenanceError):
    """A bug (e.g. in a drop-in driver); details are in run.log."""

    code = "INTERNAL_ERROR"
