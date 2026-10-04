from __future__ import annotations

import json

from maintenance_tool.core.settings import AppSettings, CredentialProfile, load_settings, save_settings


def test_roundtrip_never_contains_passwords(tmp_path):
    path = tmp_path / "settings.json"
    settings = AppSettings(language="en", retries=2, credential_profiles=[CredentialProfile("Default", "admin"),
                                                                           CredentialProfile("NAS", "nasadmin")])
    settings.timeouts.page_load_s = 45
    save_settings(settings, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert "password" not in json.dumps(data).lower()
    loaded = load_settings(path)
    assert loaded.language == "en" and loaded.retries == 2 and loaded.timeouts.page_load_s == 45
    assert [(p.name, p.username) for p in loaded.credential_profiles] == [("Default", "admin"), ("NAS", "nasadmin")]


def test_usernames_are_dropped_when_not_remembered(tmp_path):
    path = tmp_path / "settings.json"
    save_settings(AppSettings(remember_usernames=False, credential_profiles=[CredentialProfile("Default", "admin")]), path)
    assert load_settings(path).credential_profiles[0].username == ""


def test_corrupt_or_unknown_settings_fall_back_to_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    assert load_settings(path).language == "vi"
    path.write_text(json.dumps({"language": "fr", "unknown_key": 1, "timeouts": {"connect_s": 9, "bogus": 2}}), encoding="utf-8")
    loaded = load_settings(path)
    assert loaded.language == "vi" and loaded.timeouts.connect_s == 9


def test_empty_output_dir_means_documents_maintenance():
    assert AppSettings().resolved_output_dir().name == "Maintenance"
