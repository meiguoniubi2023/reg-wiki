from __future__ import annotations

from pathlib import Path
import pytest

from app.core.config import settings
from app.core.secret_vault import clear_secret_vault_cache


@pytest.fixture(autouse=True)
def _isolate_admin_password_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate host OS env secrets, local .env proxy & local DPAPI vault so developer config never interferes with tests."""
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv("REGWIKI_SECRETS_FILE", str(tmp_path / "_no_vault.dpapi"))
    monkeypatch.setattr(settings, "app_mode", "dev")
    monkeypatch.setattr(settings, "outbound_proxy_url", "")
    clear_secret_vault_cache()
    yield
    clear_secret_vault_cache()
