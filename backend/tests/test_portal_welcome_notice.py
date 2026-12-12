from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.auth import issue_admin_token
from app.core.config import settings
from app.main import app
from app.services.audit_service import reset_audit_runtime_state
from app.services.init_service import init_vault
from app.services.portal_config_service import (
    get_portal_text_presets,
    get_portal_texts,
    get_recommended_queries,
    get_welcome_notice,
    save_portal_texts,
    save_recommended_queries,
    save_welcome_notice,
)


def test_welcome_notice_and_recommended_queries_coexist_cleanly(tmp_path: Path) -> None:
    """Saving welcome_notice must not overwrite recommended_queries and vice versa."""
    init_vault(tmp_path)

    # Defaults work out of the box
    default_notice = get_welcome_notice(tmp_path)
    assert default_notice["enabled"] is True
    assert default_notice["frequency"] == "daily"
    assert default_notice["title"]
    assert default_notice["content"]

    # Save custom recommended queries first
    save_recommended_queries(tmp_path, [{"tone": "blue", "icon": "§", "tag": "测试", "query": "PPWR 进口商义务"}])
    # Save custom welcome notice next
    saved = save_welcome_notice(
        tmp_path,
        {
            "enabled": True,
            "frequency": "always",
            "badge": "试点声明",
            "title": "欢迎试用法规智搜",
            "content": "当前为内部试用版本，欢迎提建议。",
            "confirm_text": "进入系统",
        },
    )
    assert saved["frequency"] == "always"
    assert saved["badge"] == "试点声明"
    assert saved["updated_at"].endswith("Z")

    # Both sections remain intact in portal_config.json
    recs = get_recommended_queries(tmp_path)
    assert len(recs) == 1 and recs[0]["query"] == "PPWR 进口商义务"

    # Re-saving recommended queries preserves welcome_notice
    save_recommended_queries(tmp_path, [{"tone": "emerald", "icon": "✓", "tag": "新", "query": "PFAS 限值"}])
    reloaded_notice = get_welcome_notice(tmp_path)
    assert reloaded_notice["title"] == "欢迎试用法规智搜"
    assert reloaded_notice["frequency"] == "always"


def test_welcome_notice_api_auth_validation_and_status_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    orig_vault = settings.vault_dir
    orig_audit = settings.audit_log_enabled
    settings.vault_dir = str(tmp_path)
    settings.audit_log_enabled = True
    reset_audit_runtime_state()
    init_vault(tmp_path)
    monkeypatch.setenv("ADMIN_PASSWORD", "welcome-admin-2026")

    client = TestClient(app)
    admin_headers = {"X-Admin-Token": issue_admin_token("welcome-admin-2026")}

    try:
        # Public /api/status delivers default welcome_notice without admin auth
        r_status = client.get("/api/status")
        assert r_status.status_code == 200
        wn0 = r_status.json()["welcome_notice"]
        assert wn0["enabled"] is True
        assert wn0["frequency"] == "daily"

        # Unauthorized update is rejected
        r_unauth = client.put(
            "/api/config/welcome-notice",
            json={"enabled": False, "frequency": "daily", "title": "t", "content": "c"},
        )
        assert r_unauth.status_code == 401

        # Invalid frequency is rejected with 400
        r_bad = client.put(
            "/api/config/welcome-notice",
            json={"enabled": True, "frequency": "weekly", "title": "t", "content": "c"},
            headers=admin_headers,
        )
        assert r_bad.status_code == 400

        # Removed legacy 'once' frequency is rejected on write
        r_once = client.put(
            "/api/config/welcome-notice",
            json={"enabled": True, "frequency": "once", "title": "t", "content": "c"},
            headers=admin_headers,
        )
        assert r_once.status_code == 400

        # Valid admin update persists and appears in /api/status and /api/config
        r_ok = client.put(
            "/api/config/welcome-notice",
            json={
                "enabled": True,
                "frequency": "always",
                "badge": "试用提醒",
                "title": "内部试用须知",
                "content": "- 仅供内部参考\n- 欢迎点踩反馈",
                "confirm_text": "明白",
            },
            headers=admin_headers,
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["saved"] is True
        assert r_ok.json()["welcome_notice"]["frequency"] == "always"

        r_status2 = client.get("/api/status")
        assert r_status2.json()["welcome_notice"]["title"] == "内部试用须知"

        r_cfg = client.get("/api/config", headers=admin_headers)
        assert r_cfg.status_code == 200
        assert r_cfg.json()["welcome_notice"]["confirm_text"] == "明白"
        assert r_cfg.json()["default_welcome_notice"]["frequency"] == "daily"

        # Portal texts presets & admin update coexist cleanly with welcome_notice
        presets = get_portal_text_presets()
        assert {p["id"] for p in presets} == {"zh", "en", "bilingual"}
        en_texts = next(p["texts"] for p in presets if p["id"] == "en")

        assert client.put("/api/config/portal-texts", json={"texts": en_texts}).status_code == 401

        custom_en = {**en_texts, "hero_eyebrow": "", "trust_item_3": ""}
        r_pt = client.put("/api/config/portal-texts", json={"texts": custom_en}, headers=admin_headers)
        assert r_pt.status_code == 200
        saved_pt = r_pt.json()["portal_texts"]
        assert saved_pt["search_btn"] == "Search"
        # Optional keys stay blank when intentionally cleared
        assert saved_pt["hero_eyebrow"] == ""
        assert saved_pt["trust_item_3"] == ""

        # Status reflects updated portal_texts AND preserves welcome_notice
        r_status3 = client.get("/api/status").json()
        assert r_status3["portal_texts"]["search_btn"] == "Search"
        assert r_status3["welcome_notice"]["title"] == "内部试用须知"
        assert get_portal_texts(tmp_path)["corpus_badge_template"] == "{count} Sources Indexed"
    finally:
        settings.vault_dir = orig_vault
        settings.audit_log_enabled = orig_audit
        reset_audit_runtime_state()
