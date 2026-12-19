from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.auth import issue_admin_token
from app.core.config import settings
from app.core.guard import reset_runtime_guard_state
from app.main import app
from app.repositories.vault_repo import dump_frontmatter
from app.services.audit_service import reset_audit_runtime_state
from app.services.indexer_service import refresh_lightweight_index
from app.services.init_service import init_vault


def _seed_feedback_vault(tmp_path: Path) -> Path:
    init_vault(tmp_path)
    raw_file = tmp_path / "raw" / "ppwr_art12.md"
    raw_file.write_text(
        dump_frontmatter(
            {
                "title": "PPWR 合规台账",
                "original_filename": "PPWR_台账.xlsx",
                "file_type": "xlsx",
                "version_status": "active",
            },
            "## Sheet: 合规义务评估\n\n"
            "| 行号 | 条款 | 编号 | 合规要求与豁免 |\n"
            "| --- | --- | --- | --- |\n"
            "| Row 12 | Art.12 | PPWR-OBL-012 | 包装标签要求；小型纸盒在特定条件下适用微型包装豁免 |\n",
        ),
        encoding="utf-8",
    )
    wp = tmp_path / "wiki" / "entities" / "PPWR包装法规.md"
    wp.parent.mkdir(parents=True, exist_ok=True)
    wp.write_text(
        dump_frontmatter(
            {
                "title": "PPWR包装法规",
                "type": "entity",
                "subtype": "regulation",
                "aliases": ["PPWR", "EU 2025/40"],
                "status": "active",
                "confidence": "high",
                "contested": False,
                "sources": ["raw/ppwr_art12.md"],
                "summary": "欧盟包装和包装废弃物法规 PPWR 第12条标签与豁免要求",
            },
            "# PPWR包装法规\n\nPPWR 第12条规定包装分类标签义务，并对微型纸盒设定了豁免条款。\n",
        ),
        encoding="utf-8",
    )
    (tmp_path / "wiki" / "index.md").write_text(
        "# Index\n\n- [[PPWR包装法规]] — 欧盟包装法规第12条标签与豁免\n",
        encoding="utf-8",
    )
    refresh_lightweight_index(tmp_path, log_event=False)
    return tmp_path


def test_public_query_feedback_and_admin_gap_board(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Public 👍/👎 feedback works without admin auth and aggregates into admin gap board & CSV export."""
    vault = _seed_feedback_vault(tmp_path)
    orig_vault = settings.vault_dir
    orig_audit = settings.audit_log_enabled
    settings.vault_dir = str(vault)
    settings.audit_log_enabled = True
    monkeypatch.setenv("ADMIN_PASSWORD", "test-secret-admin-2026")
    reset_audit_runtime_state()
    reset_runtime_guard_state()

    client = TestClient(app)
    admin_headers = {"X-Admin-Token": issue_admin_token("test-secret-admin-2026")}

    try:
        # 1) Public end-users can submit 👍/👎 feedback WITHOUT admin token
        r_up = client.post(
            "/api/query/feedback",
            json={
                "rating": "up",
                "question": "PPWR 第12条合规义务是什么？",
                "answer_preview": "PPWR 第12条规定包装标签要求...",
                "cited_titles": ["PPWR包装法规"],
                "bilingual": False,
            },
            headers={"X-RegWiki-Source": "portal"},
        )
        assert r_up.status_code == 200
        assert r_up.json()["ok"] is True and r_up.json()["rating"] == "up"

        import urllib.parse

        r_down1 = client.post(
            "/api/query/feedback",
            json={
                "rating": "down",
                "question": "PPWR 第12条对纸盒有哪些豁免？",
                "answer_preview": "未提及微型纸盒豁免...",
                "cited_titles": ["PPWR包装法规"],
                "bilingual": True,
                "reason_tag": "missing_clause",
                "comment": "=遗漏了微型纸盒第12条豁免细则",
            },
            headers={
                "X-RegWiki-Source": "vue2_embed",
                "X-RegWiki-User": urllib.parse.quote("李四(法规组)", safe=""),
            },
        )
        assert r_down1.status_code == 200

        r_down2 = client.post(
            "/api/query/feedback",
            json={
                "rating": "down",
                "question": "PFAS 包装限值生效时间？",
                "reason_tag": "outdated",
                "comment": "请核对最新 2026 年修订生效日期",
            },
        )
        assert r_down2.status_code == 200

        # 2) Admin summary aggregates satisfaction rate, reason counts & ordered correction issues
        r_sum = client.get("/api/audit/summary?days=7", headers=admin_headers)
        assert r_sum.status_code == 200
        data = r_sum.json()
        assert data["kpis"]["feedback_up"] == 1
        assert data["kpis"]["feedback_down"] == 2
        assert data["kpis"]["feedback_satisfaction_rate"] == 33.3
        assert data["feedback_reason_counts"]["missing_clause"] == 1
        assert data["feedback_reason_counts"]["outdated"] == 1
        assert len(data["feedback_issues"]) == 2
        assert data["feedback_issues"][0]["question"] == "PFAS 包装限值生效时间？"
        assert data["feedback_issues"][0]["user_label"] == ""
        assert data["feedback_issues"][1]["reason_label"] == "遗漏条款/义务"
        assert data["feedback_issues"][1]["user_label"] == "李四(法规组)"

        # 3) Audit events filter supports event_type=feedback & status=needs_fix
        r_ev = client.get("/api/audit/events?days=7&event_type=feedback&status=needs_fix", headers=admin_headers)
        assert r_ev.status_code == 200
        assert r_ev.json()["total"] == 2

        # 4) CSV export includes feedback reason & formula-neutralized comment
        r_csv = client.get("/api/audit/export?days=7&event_type=feedback", headers=admin_headers)
        assert r_csv.status_code == 200
        csv_text = r_csv.text
        assert "需纠错(👎)" in csv_text
        assert "遗漏条款/义务" in csv_text
        assert "有帮助(👍)" in csv_text
    finally:
        settings.vault_dir = orig_vault
        settings.audit_log_enabled = orig_audit
        reset_audit_runtime_state()


def test_admin_enter_login_and_logout_audit_records_chinese_user_label(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Admin entry (passwordless, cached token, password login, and logout) records user_label and source in audit logs."""
    import urllib.parse

    orig_vault = settings.vault_dir
    orig_audit = settings.audit_log_enabled
    settings.vault_dir = str(tmp_path)
    settings.audit_log_enabled = True
    reset_audit_runtime_state()
    init_vault(tmp_path)
    client = TestClient(app)

    encoded_user = urllib.parse.quote("张三(合规部)", safe="")
    embed_headers = {
        "X-RegWiki-Source": "vue2_embed",
        "X-RegWiki-User": encoded_user,
    }

    try:
        # 1) Passwordless mode: entering admin via /auth/status?record_enter=true logs admin_login with decoded Chinese user_label
        monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
        r_enter = client.get("/api/auth/status?record_enter=true", headers=embed_headers)
        assert r_enter.status_code == 200
        assert r_enter.json() == {"auth_enabled": False, "authenticated": True}

        # 2) Password-protected mode: login & session reuse & logout all record user_label
        monkeypatch.setenv("ADMIN_PASSWORD", "AuditPass#2026")
        r_login = client.post(
            "/api/auth/login",
            json={"password": "AuditPass#2026"},
            headers=embed_headers,
        )
        assert r_login.status_code == 200
        token = r_login.json()["token"]

        auth_headers = {**embed_headers, "X-Admin-Token": token}
        r_reuse = client.get("/api/auth/status?record_enter=true", headers=auth_headers)
        assert r_reuse.status_code == 200 and r_reuse.json()["authenticated"] is True

        r_out = client.post("/api/auth/logout", headers=auth_headers)
        assert r_out.status_code == 200

        # After logout, the revoked token must no longer be accepted (R13)
        assert client.get("/api/audit/events?days=7&event_type=admin_action", headers=auth_headers).status_code == 401

        from app.core.auth import issue_admin_token

        fresh_headers = {**embed_headers, "X-Admin-Token": issue_admin_token("AuditPass#2026")}
        r_ev = client.get("/api/audit/events?days=7&event_type=admin_action", headers=fresh_headers)
        assert r_ev.status_code == 200
        items = r_ev.json()["items"]
        assert len(items) == 4
        assert all(it["user_label"] == "张三(合规部)" for it in items)
        assert all(it["source"] == "vue2_embed" for it in items)
        actions = [it["action"] for it in items]
        assert actions.count("admin_login") == 3
        assert actions.count("admin_logout") == 1
    finally:
        settings.vault_dir = orig_vault
        settings.audit_log_enabled = orig_audit
        reset_audit_runtime_state()
