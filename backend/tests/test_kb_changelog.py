from __future__ import annotations

import json
import urllib.parse
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.services.audit_service import reset_audit_runtime_state
from app.services.ingest_service import ingest_file_bytes
from app.services.init_service import init_vault


def test_kb_changelog_backfill_batch_merge_supersede_delete_and_admin_curation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    End-to-end test for Knowledge Base Scope & Changelog:
    1) Cold-start backfill from pre-existing active raw files (zero blank state).
    2) Single & multi-file batch upload auto-merge with decoded Chinese uploaded_by & supersede tracking.
    3) Delete raw auto-records delete entry.
    4) Admin auth protection (401 without token), scope notice update, manual pinned announcement,
       editing & hiding auto entries, and deleting changelog entries without touching underlying raw files.
    """
    orig_vault = settings.vault_dir
    orig_audit = settings.audit_log_enabled
    settings.vault_dir = str(tmp_path)
    settings.audit_log_enabled = True
    reset_audit_runtime_state()
    init_vault(tmp_path)
    client = TestClient(app)

    try:
        # 1) Pre-existing legacy raw file (ingested before kb_changelog.json exists) is auto-backfilled
        legacy = ingest_file_bytes(tmp_path, "legacy_ppwr_v1.txt", b"PPWR legacy v1 requirements")
        r_init = client.get("/api/changelog")
        assert r_init.status_code == 200
        pub0 = r_init.json()
        assert pub0["raw_count"] == 1
        assert len(pub0["catalog"]) == 1
        assert pub0["catalog"][0]["original_filename"] == "legacy_ppwr_v1.txt"
        assert len(pub0["changelog"]) == 1
        assert pub0["changelog"][0]["title"] == "legacy_ppwr_v1.txt"
        legacy_chg_id = pub0["changelog"][0]["id"]

        # Enable admin auth for subsequent admin write checks
        monkeypatch.setenv("ADMIN_PASSWORD", "ChgAdmin#2026")
        assert client.get("/api/changelog/admin").status_code == 401
        assert client.put("/api/changelog/scope", json={"scope_notice": "unauth"}).status_code == 401

        user_header = urllib.parse.quote("张三(合规部)", safe="")
        login_res = client.post(
            "/api/auth/login",
            json={"password": "ChgAdmin#2026"},
            headers={"X-RegWiki-User": user_header},
        )
        assert login_res.status_code == 200
        admin_headers = {
            "X-Admin-Token": login_res.json()["token"],
            "X-RegWiki-User": user_header,
            "X-RegWiki-Source": "vue2_embed",
        }

        # 2) Multi-file batch upload (1 supersede + 2 new files) merges into 1 single structured changelog card!
        replace_map = json.dumps({"legacy_ppwr_v2.txt": legacy["raw_path"]}, ensure_ascii=False)
        r_batch = client.post(
            "/api/ingest",
            data={"replace_map": replace_map},
            files=[
                ("files", ("legacy_ppwr_v2.txt", b"PPWR updated v2 requirements", "text/plain")),
                ("files", ("pfas_limits_2026.txt", b"PFAS limits 2026", "text/plain")),
                ("files", ("battery_passport.txt", b"EU Battery passport guide", "text/plain")),
            ],
            headers=admin_headers,
        )
        assert r_batch.status_code == 200
        batch_results = r_batch.json()["results"]
        assert all(item["ok"] for item in batch_results)

        pub1 = client.get("/api/changelog").json()
        # 3 active files in catalog (legacy v1 superseded), all recording uploaded_by == "张三(合规部)"
        assert pub1["raw_count"] == 3
        assert len(pub1["catalog"]) == 3
        assert all(c["uploaded_by"] == "张三(合规部)" for c in pub1["catalog"])
        # Latest changelog item is the merged 3-file batch entry
        latest = pub1["changelog"][0]
        assert latest["operator"] == "张三(合规部)"
        assert "批量更新 3 份法规资料" in latest["title"]
        assert len(latest["files"]) == 3
        assert any("替代" in f["tag"] for f in latest["files"])

        # 3) Admin sets scope notice + publishes a pinned manual announcement
        r_scope = client.put(
            "/api/changelog/scope",
            json={"scope_notice": "覆盖欧盟包装法 PPWR、PFAS 及电池法现行资料（暂不含北美法规）。"},
            headers=admin_headers,
        )
        assert r_scope.status_code == 200
        assert "暂不含北美法规" in r_scope.json()["scope_notice"]

        r_add = client.post(
            "/api/changelog/entries",
            json={
                "title": "2026年12月法规库集中更新公告",
                "summary": "已完成 Q4 欧盟重点法规更新，请搜索核对最新条款。",
                "pinned": True,
            },
            headers=admin_headers,
        )
        assert r_add.status_code == 200
        manual_id = r_add.json()["entry"]["id"]
        assert r_add.json()["entry"]["operator"] == "张三(合规部)"

        # 4) Admin hides the legacy backfilled entry -> public hides it, admin still sees it
        r_hide = client.put(
            f"/api/changelog/entries/{legacy_chg_id}",
            json={"visible": False},
            headers=admin_headers,
        )
        assert r_hide.status_code == 200

        pub2 = client.get("/api/changelog").json()
        assert pub2["scope_notice"].startswith("覆盖欧盟包装法")
        assert pub2["changelog"][0]["id"] == manual_id  # pinned announcement comes first
        assert pub2["changelog"][0]["pinned"] is True
        assert all(e["id"] != legacy_chg_id for e in pub2["changelog"])

        adm2 = client.get("/api/changelog/admin", headers=admin_headers).json()
        assert any(e["id"] == legacy_chg_id and e["visible"] is False for e in adm2["entries"])

        # 5) Delete a raw file -> auto-appends delete entry
        pfas_path = next(c["raw_path"] for c in pub2["catalog"] if c["original_filename"] == "pfas_limits_2026.txt")
        r_del_raw = client.delete("/api/raw", params={"path": pfas_path}, headers=admin_headers)
        assert r_del_raw.status_code == 200

        pub3 = client.get("/api/changelog").json()
        assert pub3["raw_count"] == 2
        assert any(e["kind"] == "delete" and "pfas_limits_2026.txt" in e["title"] for e in pub3["changelog"])

        # 6) Deleting a changelog entry removes ONLY the display log, leaving raw_count untouched
        r_del_chg = client.delete(f"/api/changelog/entries/{manual_id}", headers=admin_headers)
        assert r_del_chg.status_code == 200
        pub4 = client.get("/api/changelog").json()
        assert pub4["raw_count"] == 2
        assert all(e["id"] != manual_id for e in pub4["changelog"])
    finally:
        settings.vault_dir = orig_vault
        settings.audit_log_enabled = orig_audit
        reset_audit_runtime_state()


def test_portal_recommended_queries_config_and_status_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Admin can configure 0~8 homepage recommended search cards, persisted in vault/.index/portal_config.json and served via /api/status."""
    orig_vault = settings.vault_dir
    orig_audit = settings.audit_log_enabled
    settings.vault_dir = str(tmp_path)
    settings.audit_log_enabled = True
    reset_audit_runtime_state()
    init_vault(tmp_path)
    client = TestClient(app)

    try:
        # 1) Default /api/status serves 4 curated default recommended queries
        st0 = client.get("/api/status").json()
        assert len(st0["recommended_queries"]) == 4

        # 2) Admin auth protects PUT /api/config/recommended-queries
        monkeypatch.setenv("ADMIN_PASSWORD", "RecAdmin#2026")
        assert client.put("/api/config/recommended-queries", json={"items": []}).status_code == 401

        token = client.post("/api/auth/login", json={"password": "RecAdmin#2026"}).json()["token"]
        headers = {"X-Admin-Token": token}

        # 3) Save custom queries (normalizes invalid tone, deduplicates, persists to vault/.index/portal_config.json)
        r_save = client.put(
            "/api/config/recommended-queries",
            json={
                "items": [
                    {"tone": "emerald", "icon": "★", "tag": "电池法", "query": "欧盟新电池法对碳足迹声明的时间要求？"},
                    {"tone": "invalid-color", "icon": "⚖", "tag": "CBAM", "query": "CBAM 过渡期申报有哪些义务？"},
                ]
            },
            headers=headers,
        )
        assert r_save.status_code == 200
        saved = r_save.json()["recommended_queries"]
        assert len(saved) == 2
        assert saved[0]["tag"] == "电池法"
        assert saved[1]["tone"] in ("blue", "emerald", "violet", "amber")

        st1 = client.get("/api/status").json()
        assert len(st1["recommended_queries"]) == 2
        assert st1["recommended_queries"][0]["query"] == "欧盟新电池法对碳足迹声明的时间要求？"

        # 4) Explicit empty list hides homepage cards cleanly
        r_empty = client.put("/api/config/recommended-queries", json={"items": []}, headers=headers)
        assert r_empty.status_code == 200
        assert client.get("/api/status").json()["recommended_queries"] == []

        # 5) > 8 items rejected (422)
        too_many = [{"tone": "blue", "icon": "§", "tag": f"t{i}", "query": f"问题 {i}"} for i in range(9)]
        assert client.put("/api/config/recommended-queries", json={"items": too_many}, headers=headers).status_code == 422
    finally:
        settings.vault_dir = orig_vault
        settings.audit_log_enabled = orig_audit
        reset_audit_runtime_state()
