from __future__ import annotations

import pytest

from maintenance_tool.core.logging_setup import clear_secrets, setup_logging
from maintenance_tool.core.settings import AppSettings, Timeouts


@pytest.fixture(autouse=True)
def _logging():
    setup_logging(debug=True)
    yield
    clear_secrets()


@pytest.fixture
def fast_settings(tmp_path) -> AppSettings:
    # "page" screenshots: automated tests must not take over the desktop.
    settings = AppSettings(language="en", output_dir=str(tmp_path / "out"), settle_ms=0, retries=1,
                           screenshot_mode="page")
    settings.timeouts = Timeouts(connect_s=2, page_load_s=15, element_s=5, download_s=15, manual_login_s=5)
    return settings
