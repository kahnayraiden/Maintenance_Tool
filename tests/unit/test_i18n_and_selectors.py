from __future__ import annotations

import re
from pathlib import Path

import pytest

from maintenance_tool import i18n
from maintenance_tool.core.locate import Strategy, matches_text, to_matcher
from maintenance_tool.core.selectors import SelectorSet, deep_merge
from maintenance_tool.drivers.cisco_sb.driver import CiscoSBDriver

SRC = Path(__file__).resolve().parents[2] / "src" / "maintenance_tool"


def test_catalogs_have_the_same_keys():
    assert set(i18n.CATALOGS["en"]) == set(i18n.CATALOGS["vi"])


def test_every_literal_tr_key_exists():
    pattern = re.compile(r"""\btr(?:_lang)?\((?:[^,()]+,\s*)?["']([a-z_]+\.[A-Za-z0-9_.]+)["']""")
    missing = set()
    for path in SRC.rglob("*.py"):
        for key in pattern.findall(path.read_text(encoding="utf-8")):
            if key not in i18n.CATALOGS["en"]:
                missing.add(f"{path.name}: {key}")
    assert not missing, sorted(missing)


def test_error_codes_are_translated():
    from maintenance_tool.core import errors

    codes = {cls.code for cls in vars(errors).values() if isinstance(cls, type) and issubclass(cls, errors.MaintenanceError)}
    for code in codes | {"INTERNAL_ERROR"}:
        for lang in ("en", "vi"):
            assert f"error.{code}" in i18n.CATALOGS[lang], (lang, code)


def test_tr_fallbacks_and_format():
    assert i18n.tr_lang("vi", "progress.device", current=2, total=5) == "Thiết bị 2/5"
    assert i18n.tr_lang("en", "no.such.key") == "no.such.key"
    assert i18n.error_text("LOGIN_FAILED", "bad password", "en") == "Login failed: bad password"


def test_regex_literals():
    assert isinstance(to_matcher("/log ?in/i"), re.Pattern)
    assert to_matcher("Dashboard") == "Dashboard"
    assert matches_text("/^\\s*backup\\s*$/i", " Backup ")
    assert not matches_text("/^\\s*backup\\s*$/i", "Backup configuration")


def test_strategy_parsing():
    s = Strategy.from_obj({"by": "menu", "path": "Administration > File Management", "confirmed": False})
    assert s.path == ("Administration", "File Management") and not s.confirmed
    assert Strategy.from_obj("input[type=password]").by == "css"
    with pytest.raises(ValueError):
        Strategy.from_obj({"by": "magic", "value": "x"})


def test_selector_override_is_deep_merged(tmp_path):
    base = tmp_path / "base.yaml"
    base.write_text("login:\n  username: [{by: css, value: '#u'}]\n  password: [{by: css, value: '#p'}]\n", encoding="utf-8")
    override = tmp_path / "override.yaml"
    override.write_text("login:\n  username: [{by: css, value: '#user'}]\n", encoding="utf-8")
    sel = SelectorSet.load(base, override, tmp_path / "missing.yaml")
    assert sel.strategies("login.username")[0].value == "#user"
    assert sel.strategies("login.password")[0].value == "#p"
    assert deep_merge({"a": {"b": 1}}, {"a": {"c": 2}}) == {"a": {"b": 1, "c": 2}}


def test_cisco_selectors_parse():
    sel = CiscoSBDriver.load_selectors()
    keys = ["login.username", "login.password", "login.submit", "login.success", "login.failure",
            "nav.dashboard", "nav.system_info", "nav.backup_sg350", "nav.backup_sg300", "nav.logout",
            "ready.dashboard", "ready.system_info"]
    for variant in ("sg350", "sg300"):
        keys += [f"backup.{variant}.{k}" for k in ("ready", "source_running", "source_startup", "apply")]
    keys += ["backup.sg350.operation_backup", "backup.sg350.operation_update", "backup.sg350.method_http",
             "backup.sg300.transfer_http", "backup.sg300.action_backup", "backup.sg300.action_download"]
    for key in keys:
        assert sel.strategies(key), key
