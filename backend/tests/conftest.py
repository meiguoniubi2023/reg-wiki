from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_admin_password_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clear host OS ADMIN_PASSWORD by default so local env secrets do not interfere with non-auth tests."""
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
