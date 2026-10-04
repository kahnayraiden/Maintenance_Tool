"""Credential profiles (Default, Firewall, NAS…). Passwords live only in this widget's memory."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QToolButton,
    QWidget,
)

from maintenance_tool.core.models import DEFAULT_CREDENTIAL, Credentials
from maintenance_tool.core.settings import CredentialProfile
from maintenance_tool.i18n import tr


class CredentialsPanel(QGroupBox):
    profiles_changed = Signal(list)

    def __init__(self, profiles: list[CredentialProfile], parent: QWidget | None = None):
        super().__init__(parent)
        self._data: dict[str, dict[str, str]] = {}
        for profile in profiles:
            self._data[profile.name] = {"username": profile.username, "password": ""}
        self._data.setdefault(DEFAULT_CREDENTIAL, {"username": "", "password": ""})
        self._current = DEFAULT_CREDENTIAL

        self.profile_label = QLabel()
        self.profile_combo = QComboBox()
        self.profile_combo.addItems(list(self._data))
        self.add_button = QToolButton(text="+")
        self.remove_button = QToolButton(text="−")
        self.user_label = QLabel()
        self.user_edit = QLineEdit()
        self.user_edit.setText(self._data[DEFAULT_CREDENTIAL]["username"])
        self.pass_label = QLabel()
        self.pass_edit = QLineEdit()
        self.pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.show_button = QToolButton()
        self.show_button.setCheckable(True)
        self.note = QLabel()
        self.note.setObjectName("hint")
        self.note.setWordWrap(True)

        profile_row = QHBoxLayout()
        profile_row.addWidget(self.profile_combo, 1)
        profile_row.addWidget(self.add_button)
        profile_row.addWidget(self.remove_button)
        pass_row = QHBoxLayout()
        pass_row.addWidget(self.pass_edit, 1)
        pass_row.addWidget(self.show_button)

        grid = QGridLayout(self)
        grid.addWidget(self.profile_label, 0, 0)
        grid.addLayout(profile_row, 0, 1)
        grid.addWidget(self.user_label, 1, 0)
        grid.addWidget(self.user_edit, 1, 1)
        grid.addWidget(self.pass_label, 2, 0)
        grid.addLayout(pass_row, 2, 1)
        grid.addWidget(self.note, 3, 0, 1, 2)

        self.profile_combo.currentTextChanged.connect(self._switch_profile)
        self.add_button.clicked.connect(self.add_profile)
        self.remove_button.clicked.connect(self.remove_profile)
        self.show_button.toggled.connect(
            lambda on: self.pass_edit.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password)
        )
        self.retranslate()

    # ---- profile switching ------------------------------------------------------------------
    def _store_current(self) -> None:
        if self._current in self._data:
            self._data[self._current] = {"username": self.user_edit.text().strip(), "password": self.pass_edit.text()}

    def _switch_profile(self, name: str) -> None:
        if not name or name not in self._data:
            return
        self._store_current()
        self._current = name
        self.user_edit.setText(self._data[name]["username"])
        self.pass_edit.setText(self._data[name]["password"])
        self.remove_button.setEnabled(name != DEFAULT_CREDENTIAL)

    def add_profile(self) -> None:
        name, ok = QInputDialog.getText(self, tr("cred.new_title"), tr("cred.new_prompt"))
        name = name.strip()
        if not ok or not name:
            return
        if name in self._data:
            QMessageBox.warning(self, tr("cred.new_title"), tr("cred.exists"))
            return
        self._store_current()
        self._data[name] = {"username": "", "password": ""}
        self.profile_combo.addItem(name)
        self.profile_combo.setCurrentText(name)
        self.profiles_changed.emit(self.profile_names())

    def remove_profile(self) -> None:
        name = self.profile_combo.currentText()
        if name == DEFAULT_CREDENTIAL:
            QMessageBox.information(self, tr("group.credentials"), tr("cred.cannot_remove_default"))
            return
        self._data.pop(name, None)
        self._current = DEFAULT_CREDENTIAL
        self.profile_combo.removeItem(self.profile_combo.currentIndex())
        self.profile_combo.setCurrentText(DEFAULT_CREDENTIAL)
        self.profiles_changed.emit(self.profile_names())

    # ---- data access ----------------------------------------------------------------------------
    def profile_names(self) -> list[str]:
        return list(self._data)

    def credentials(self) -> dict[str, Credentials]:
        self._store_current()
        return {name: Credentials(name, d["username"], d["password"]) for name, d in self._data.items()}

    def profiles_for_settings(self) -> list[CredentialProfile]:
        self._store_current()
        return [CredentialProfile(name=n, username=d["username"]) for n, d in self._data.items()]

    def validate(self, used: set[str]) -> str | None:
        """Return a translated error message when a profile used by the device list is incomplete."""
        creds = self.credentials()
        for name in sorted(used):
            if name not in creds:
                return tr("msg.missing_profile", host="?", profile=name)
            if not creds[name].username:
                self.profile_combo.setCurrentText(name)
                return tr("msg.no_username", profile=name)
            if not creds[name].password:
                self.profile_combo.setCurrentText(name)
                return tr("msg.no_password", profile=name)
        return None

    def set_running(self, running: bool) -> None:
        for widget in (self.profile_combo, self.add_button, self.remove_button, self.user_edit, self.pass_edit):
            widget.setEnabled(not running)
        if not running:
            self.remove_button.setEnabled(self.profile_combo.currentText() != DEFAULT_CREDENTIAL)

    def retranslate(self) -> None:
        self.setTitle(tr("group.credentials"))
        self.profile_label.setText(tr("cred.profile"))
        self.user_label.setText(tr("cred.username"))
        self.pass_label.setText(tr("cred.password"))
        self.add_button.setToolTip(tr("cred.add_tip"))
        self.remove_button.setToolTip(tr("cred.remove_tip"))
        self.show_button.setText(tr("cred.show"))
        self.show_button.setToolTip(tr("cred.show_tip"))
        self.note.setText(tr("cred.note"))
        self.remove_button.setEnabled(self.profile_combo.currentText() != DEFAULT_CREDENTIAL)
