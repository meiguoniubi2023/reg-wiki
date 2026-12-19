from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, patch

import numpy as np
from fastapi.testclient import TestClient

from app.core.auth import clear_revoked_admin_tokens, issue_admin_token
from app.core.config import settings
from app.main import app
from app.repositories.vault_repo import dump_frontmatter, list_raw_sources, list_wiki_pages, rebuild_index_md
from app.services.audit_service import list_audit_events
from app.services.indexer_service import build_index, get_index_sync_stats, hybrid_search
from app.services.ingest_service import ingest_file_bytes
from app.services.init_service import init_vault
from app.services.writeback_service import commit_query_writeback


def test_r01_isolated_new_page_not_crowded_out_by_dense_legacy_graph(tmp_path: Path):
    """R01: A triple-#1 isolated new page must stay at Rank #1 despite a densely connected legacy hub graph."""
    init_vault(tmp_path)

    # Create 14 densely interlinked legacy pages (simulating old PPWR/GPSR/Constitution clusters)
    legacy_titles = [f"旧法规枢纽页{i}" for i in range(1, 15)]
    for idx, title in enumerate(legacy_titles):
        links = [f"[[{t}]]" for t in legacy_titles if t != title]
        p = tmp_path / "wiki" / "concepts" / f"legacy_{idx + 1}.md"
        p.write_text(
            dump_frontmatter(
                {
                    "title": title,
                    "type": "concept",
                    "status": "active",
                    "sources": ["raw/legacy.md"],
                    "confidence": "high",
                    "updated": "2026-12-01",
                },
                f"{title} 讨论设备测试通用复核与合规流程。关联：{' '.join(links)}",
            ),
            encoding="utf-8",
        )

    # Create 1 brand-new isolated regulation page (QA report's exact "澄蓝桥QA77" scenario)
    target = tmp_path / "wiki" / "summaries" / "summary-qa77.md"
    target.write_text(
        dump_frontmatter(
            {
                "title": "澄蓝桥QA77测试设备复核规程",
                "type": "summary",
                "status": "active",
                "sources": ["raw/qa77.md"],
                "confidence": "high",
                "updated": "2026-12-19",
            },
            "澄蓝桥QA77测试设备每 37 天复核一次，复核记录应至少保留 83 天。",
        ),
        encoding="utf-8",
    )

    rebuild_index_md(tmp_path)

    # Fake embeddings: QA77 matches query vector [1, 0, 0, 0] tightly; legacy pages sit at moderate similarity
    async def fake_embed(text: str):
        if "澄蓝桥QA77" in text:
            return [0.99, 0.1, 0.0, 0.0]
        return [0.55, 0.8, 0.1, 0.0]

    with patch("app.services.indexer_service.embedding_client.is_configured", return_value=True), patch(
        "app.services.indexer_service.embedding_client.embed_text", new=AsyncMock(side_effect=fake_embed)
    ):
        asyncio.run(build_index(tmp_path, include_vectors=True))
        hits = asyncio.run(
            hybrid_search(
                tmp_path,
                queries=["澄蓝桥QA77测试设备多久复核一次，复核记录要保留多少天？"],
                index_routed_titles=["澄蓝桥QA77测试设备复核规程", "旧法规枢纽页1", "旧法规枢纽页2"],
                top_k=10,
                min_vector_sim=0.30,
            )
        )

    hit_paths = [h["path"] for h in hits]
    assert "wiki/summaries/summary-qa77.md" in hit_paths
    assert hit_paths[0] == "wiki/summaries/summary-qa77.md", f"Expected QA77 at Rank #1, got {hit_paths[:5]}"


def test_r02_wiki_save_rejects_missing_frontmatter_title(tmp_path: Path):
    """R02 backend guard: Saving a standard wiki page without YAML frontmatter/title must be rejected."""
    orig_vault = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    init_vault(tmp_path)
    p = tmp_path / "wiki" / "concepts" / "sample-rule.md"
    original_text = dump_frontmatter(
        {"title": "样例规则", "type": "concept", "status": "active", "sources": ["raw/a.md"]},
        "原始合规正文内容。",
    )
    p.write_text(original_text, encoding="utf-8")

    try:
        client = TestClient(app)
        r_bad = client.put("/api/file", json={"path": "wiki/concepts/sample-rule.md", "content": "只有草稿测试字样"})
        assert r_bad.status_code == 400
        # Original file must remain intact
        assert p.read_text(encoding="utf-8") == original_text

        valid_updated = dump_frontmatter(
            {"title": "样例规则", "type": "concept", "status": "active", "sources": ["raw/a.md"]},
            "修订后的合规正文内容。",
        )
        r_ok = client.put("/api/file", json={"path": "wiki/concepts/sample-rule.md", "content": valid_updated})
        assert r_ok.status_code == 200
        assert "修订后的合规正文内容" in p.read_text(encoding="utf-8")
    finally:
        settings.vault_dir = orig_vault


def test_r03_failed_supersede_rolls_back_newly_ingested_file(tmp_path: Path):
    """R03: If replace_target no longer exists during ingest, failed replace must leave zero orphan active raw files."""
    orig_vault = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    init_vault(tmp_path)

    try:
        before = list_raw_sources(tmp_path, include_superseded=False)
        client = TestClient(app)
        r = client.post(
            "/api/ingest",
            files=[("files", ("new_v2.md", "这是新版规范正文，包含合规要求。".encode("utf-8"), "text/markdown"))],
            data={"replace_map": '{"new_v2.md": "raw/20261201-deleted-old.md"}'},
        )
        assert r.status_code == 200
        res_list = r.json()["results"]
        assert len(res_list) == 1
        assert res_list[0]["ok"] is False

        after = list_raw_sources(tmp_path, include_superseded=True)
        assert len(after) == len(before)
        assert list((tmp_path / "raw" / "files").glob("*")) == []
    finally:
        settings.vault_dir = orig_vault


def test_r04_prod_mode_without_admin_password_fails_closed_on_writes(tmp_path: Path, monkeypatch):
    """R04: In APP_MODE=prod with no ADMIN_PASSWORD, admin writes fail closed (401) while public status stays open."""
    orig_vault = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    init_vault(tmp_path)
    monkeypatch.setattr(settings, "app_mode", "prod")

    try:
        client = TestClient(app)
        # Public read still works
        r_pub = client.get("/api/status")
        assert r_pub.status_code == 200

        # Auth status explicitly reports auth_enabled=True, authenticated=False, password_unconfigured=True
        r_st = client.get("/api/auth/status")
        assert r_st.status_code == 200
        st = r_st.json()
        assert st["auth_enabled"] is True
        assert st["authenticated"] is False
        assert st["password_unconfigured"] is True

        # Admin write & sensitive read strictly blocked with 401
        assert client.get("/api/config").status_code == 401
        assert client.post("/api/config", json={"max_question_chars": 300}).status_code == 401
        assert client.post("/api/auth/login", json={"password": "any"}).status_code == 401
    finally:
        settings.vault_dir = orig_vault


def test_r09_download_ticket_preserves_embed_source_and_user_without_pii_url(tmp_path: Path):
    """R09: Single-use download ticket binds X-RegWiki-Source & X-RegWiki-User and records accurate raw_download audit."""
    orig_vault = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    init_vault(tmp_path)
    ing = ingest_file_bytes(tmp_path, "embed_dl_sample.md", "合规下载测试文本内容。".encode("utf-8"))
    ext_path = ing["external_path"]

    try:
        client = TestClient(app)
        r_tk = client.post(
            "/api/raw-download/ticket",
            json={"path": ext_path},
            headers={"X-RegWiki-Source": "vue2_embed", "X-RegWiki-User": "%E7%8E%8B%E4%BA%94"},
        )
        assert r_tk.status_code == 200
        ticket = r_tk.json()["ticket"]
        assert ticket and "王五" not in ticket

        # Download using ONLY the opaque ticket (no user headers on browser GET, no PII in URL)
        r_dl = client.get(f"/api/raw-download?ticket={ticket}")
        assert r_dl.status_code == 200
        assert "合规下载测试文本内容".encode("utf-8") in r_dl.content

        # Single-use: replaying the ticket must return 401
        assert client.get(f"/api/raw-download?ticket={ticket}").status_code == 401

        # Audit log recorded vue2_embed + 王五 accurately
        ev = list_audit_events(tmp_path, event_type="raw_download", days=1)
        assert ev["items"]
        rec = ev["items"][0]
        assert rec["source"] == "vue2_embed"
        assert rec["user_label"] == "王五"
    finally:
        settings.vault_dir = orig_vault


def test_r11_single_page_writeback_vector_sync_leaves_other_pending_pages_untouched(tmp_path: Path):
    """R11: Writeback sync_vectors=True must embed ONLY the newly written target page, leaving other pending pages pending."""
    init_vault(tmp_path)
    ing = ingest_file_bytes(tmp_path, "wb_src.md", "产品包装标签义务说明原文。".encode("utf-8"))
    raw_path = ing["raw_path"]

    # Create 2 pre-existing un-vectorized wiki pages
    for i in (1, 2):
        (tmp_path / "wiki" / "concepts" / f"pending_{i}.md").write_text(
            dump_frontmatter(
                {"title": f"待同步页{i}", "type": "concept", "status": "active", "sources": [raw_path]},
                f"待同步正文内容 {i}",
            ),
            encoding="utf-8",
        )
    rebuild_index_md(tmp_path)

    before_stats = get_index_sync_stats(tmp_path, list_wiki_pages(tmp_path, include_body=False))
    assert before_stats["vector_pending_count"] == 2

    embed_calls: list[str] = []

    async def counting_embed(text: str):
        embed_calls.append(text)
        return [0.5, 0.5, 0.5, 0.5]

    with patch("app.services.writeback_service.embedding_client.is_configured", return_value=True), patch(
        "app.services.indexer_service.embedding_client.is_configured", return_value=True
    ), patch("app.services.indexer_service.embedding_client.embed_text", new=AsyncMock(side_effect=counting_embed)):
        res = asyncio.run(
            commit_query_writeback(
                tmp_path,
                title="单页沉淀专题",
                category="syntheses",
                body_md="这是单页沉淀正文，严格依据原件。",
                sources=[raw_path],
                sync_vectors=True,
            )
        )

    assert res["vector_synced"] is True
    assert len(embed_calls) == 1, f"Expected exactly 1 embedding call for target page, got {len(embed_calls)}"
    after_stats = get_index_sync_stats(tmp_path, list_wiki_pages(tmp_path, include_body=False))
    assert after_stats["vector_indexed_count"] == 1
    assert after_stats["vector_pending_count"] == 2  # the 2 pre-existing pending pages remain untouched!


def test_r12_reject_zero_byte_and_whitespace_only_text_upload(tmp_path: Path):
    """R12: Zero-byte and whitespace-only TXT/MD uploads must be rejected and not occupy active doc quota."""
    orig_vault = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    init_vault(tmp_path)

    try:
        client = TestClient(app)
        r = client.post(
            "/api/ingest",
            files=[
                ("files", ("empty.txt", b"", "text/plain")),
                ("files", ("spaces.txt", b"   \r\n\t  ", "text/plain")),
                ("files", ("valid.txt", "有效合规条款内容。".encode("utf-8"), "text/plain")),
            ],
        )
        assert r.status_code == 200
        by_name = {item.get("filename") or item.get("original_filename"): item for item in r.json()["results"]}
        assert by_name["empty.txt"]["ok"] is False
        assert by_name["spaces.txt"]["ok"] is False
        assert by_name["valid.txt"]["ok"] is True

        active = list_raw_sources(tmp_path, include_superseded=False)
        assert len(active) == 1
        assert active[0]["original_filename"] == "valid.txt"
    finally:
        settings.vault_dir = orig_vault


def test_r13_logout_revokes_only_caller_session_token(tmp_path: Path):
    """R13: POST /api/auth/logout revokes the caller's token server-side without affecting another admin session."""
    orig_vault = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    init_vault(tmp_path)
    clear_revoked_admin_tokens()

    try:
        with (
            patch("app.core.auth.get_configured_admin_password", return_value="admin-pass-xyz"),
            patch("app.api.v1.system.get_configured_admin_password", return_value="admin-pass-xyz"),
        ):
            client = TestClient(app)
            tok_a = issue_admin_token("admin-pass-xyz")
            tok_b = issue_admin_token("admin-pass-xyz")
            assert tok_a != tok_b

            # Both tokens valid initially
            assert client.get("/api/auth/status", headers={"X-Admin-Token": tok_a}).json()["authenticated"] is True
            assert client.get("/api/auth/status", headers={"X-Admin-Token": tok_b}).json()["authenticated"] is True

            # Session A logs out
            r_out = client.post("/api/auth/logout", headers={"X-Admin-Token": tok_a})
            assert r_out.status_code == 200
            assert r_out.json()["revoked"] is True

            # Session A is now rejected everywhere, while Session B stays authenticated
            assert client.get("/api/auth/status", headers={"X-Admin-Token": tok_a}).json()["authenticated"] is False
            assert client.get("/api/config", headers={"X-Admin-Token": tok_a}).status_code == 401
            assert client.get("/api/auth/status", headers={"X-Admin-Token": tok_b}).json()["authenticated"] is True
            assert client.get("/api/config", headers={"X-Admin-Token": tok_b}).status_code == 200
    finally:
        clear_revoked_admin_tokens()
        settings.vault_dir = orig_vault


def test_r2_extended_guards_vue2_r06_and_portal_r09_and_readme_r08():
    """Round 2 extended regression guards: R06 (X-STD/X-OFF/X-GUIDE), R09 (X-DL), R08 wording."""
    import re

    repo_root = Path(__file__).resolve().parents[2]
    vue_text = (repo_root / "integrations" / "vue2" / "RegWikiIframePage.vue").read_text(encoding="utf-8")
    script = vue_text.split("<script>")[1].split("</script>")[0]
    style = vue_text.split("<style")[1].split("</style>")[0]

    # ES5 purity for Vue2 low-code platforms
    assert not re.search(r"\b(const|let)\b", script)
    assert "=>" not in script
    assert "`" not in script
    assert not re.search(r"\bimport\b", script)
    assert ">>>" not in style
    assert "&user=" not in script and "?user=" not in script

    # X-STD: secure-by-default autoDowngradeToHttp = false
    auto_block = script.split("autoDowngradeToHttp: {")[1][:140]
    assert "default: false," in auto_block

    # X-OFF: startMixedProbe must not skip probing when allowHttpDowngrade=false
    assert "!(this.allowHttpDowngrade && this.autoDowngradeToHttp)" not in script
    assert "!this.allowHttpDowngrade" in script
    assert "!this.autoDowngradeToHttp" in script

    # X-GUIDE: accurate copy when canSwitchToHttp is false
    assert 'v-else-if="!canSwitchToHttp"' in vue_text

    # X-DL: SearchPortalView must not fall back to unauthenticated rawDownloadUrl on ticket failure
    portal_text = (repo_root / "frontend" / "src" / "views" / "SearchPortalView.vue").read_text(encoding="utf-8")
    dl_fn = portal_text.split("async function downloadRawWithAudit")[1].split("function handleDrawerProseClick")[0]
    assert "api.rawDownloadUrl(" not in dl_fn
    assert "下载凭证申请失败" in dl_fn

    # R08: build_portable.ps1 offline readme consistency
    portable_ps1 = (repo_root / "build_portable.ps1").read_text(encoding="utf-8")
    assert "强烈推荐多人内网开启" not in portable_ps1
    assert "生产模式 APP_MODE=prod 必须配置" in portable_ps1
