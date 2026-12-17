from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.auth import clear_admin_handoff_codes, issue_admin_handoff_code
from app.core.config import settings
from app.main import app
from app.services.init_service import init_vault


def test_admin_login_handoff_single_use_and_token_isolation(tmp_path: Path):
    """Embedded login with issue_handoff=True returns a single-use code (no 24h token) that exchanges once."""
    orig_vault = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    init_vault(tmp_path)
    clear_admin_handoff_codes()

    try:
        with (
            patch("app.core.auth.get_configured_admin_password", return_value="secret-pass-123"),
            patch("app.api.v1.system.get_configured_admin_password", return_value="secret-pass-123"),
        ):
            client = TestClient(app)

            # 1) Wrong password must fail and never issue a handoff code
            r_bad = client.post(
                "/api/auth/login",
                json={"password": "wrong-password", "issue_handoff": True},
            )
            assert r_bad.status_code == 401

            # 2) Correct password with issue_handoff=True returns a handoff_code and omits 24h token
            r_ok = client.post(
                "/api/auth/login",
                json={"password": "secret-pass-123", "issue_handoff": True},
                headers={"X-RegWiki-Source": "vue2_embed", "X-RegWiki-User": "%E5%BC%A0%E4%B8%89"},
            )
            assert r_ok.status_code == 200
            data = r_ok.json()
            assert data["ok"] is True
            assert data["auth_enabled"] is True
            assert data["token"] == ""
            assert data["expires_in"] == 0
            code = data["handoff_code"]
            assert isinstance(code, str) and len(code) >= 16
            assert data["handoff_expires_in"] == 60

            # Before exchange, handoff status reports not yet consumed
            r_hs0 = client.post("/api/auth/handoff/status", json={"code": code})
            assert r_hs0.status_code == 200
            assert r_hs0.json()["consumed"] is False

            # 3) Standalone new tab exchanges code once for a valid 24h admin token + server-bound user_label
            r_ex = client.post("/api/auth/handoff/exchange", json={"code": code})
            assert r_ex.status_code == 200
            ex_data = r_ex.json()
            assert ex_data["ok"] is True
            assert ex_data["auth_enabled"] is True
            assert ex_data["token"]
            assert ex_data["expires_in"] > 0
            assert ex_data["user_label"] == "张三"

            # After exchange, handoff status confirms consumed (allows cross-origin iframe to auto-close dialog)
            r_hs1 = client.post("/api/auth/handoff/status", json={"code": code})
            assert r_hs1.status_code == 200
            assert r_hs1.json()["consumed"] is True

            # Token works on protected status check
            r_st = client.get("/api/auth/status", headers={"X-Admin-Token": ex_data["token"]})
            assert r_st.status_code == 200
            assert r_st.json()["authenticated"] is True

            # 4) Replaying the same code must be rejected (strictly single-use)
            r_replay = client.post("/api/auth/handoff/exchange", json={"code": code})
            assert r_replay.status_code == 401
    finally:
        clear_admin_handoff_codes()
        settings.vault_dir = orig_vault


def test_admin_handoff_invalidated_on_password_rotation_and_expiry(tmp_path: Path):
    """Pending handoff codes become invalid immediately if ADMIN_PASSWORD rotates or TTL expires."""
    orig_vault = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    init_vault(tmp_path)
    clear_admin_handoff_codes()

    try:
        client = TestClient(app)

        # Password rotation invalidates previously issued handoff code
        with patch("app.core.auth.get_configured_admin_password", return_value="old-pass"):
            code = issue_admin_handoff_code(ttl_seconds=60)
        with patch("app.core.auth.get_configured_admin_password", return_value="new-pass"):
            r_rot = client.post("/api/auth/handoff/exchange", json={"code": code})
            assert r_rot.status_code == 401

        # Expired code is rejected
        with patch("app.core.auth.get_configured_admin_password", return_value="same-pass"):
            with patch("app.core.auth.time.time", return_value=1000.0):
                expired_code = issue_admin_handoff_code(ttl_seconds=10)
            with patch("app.core.auth.time.time", return_value=1015.0):
                r_exp = client.post("/api/auth/handoff/exchange", json={"code": expired_code})
                assert r_exp.status_code == 401
    finally:
        clear_admin_handoff_codes()
        settings.vault_dir = orig_vault
