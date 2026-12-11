from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.guard import reset_runtime_guard_state
from app.main import app
from app.repositories.vault_repo import dump_frontmatter, rebuild_index_md
from app.services.indexer_service import build_index
from app.services.init_service import init_vault
from app.services.query_output_policy import (
    build_answer_system_prompt,
    build_answer_system_prompt_en,
    get_current_output_config,
    list_public_presets,
    normalize_style_preset,
    record_output_config_snapshot,
    resolve_output_config,
)
from app.services.query_service import _drilldown_and_pack_context_sync, clear_query_cache


def test_conclusion_first_prompt_and_user_prompt_branching(tmp_path: Path):
    """Verify conclusion_first preset preserves core guardrails and branches user_prompt cleanly."""
    zh_prompt = build_answer_system_prompt({"query_style_preset": "conclusion_first"})
    en_prompt = build_answer_system_prompt_en({"query_style_preset": "conclusion_first"})
    assert "不可违反的核心合规铁律" in zh_prompt
    assert "结论先行" in zh_prompt
    assert "参考依据" in zh_prompt
    assert "Conclusion-First Logical Overview" in en_prompt
    assert "Basis" in en_prompt

    # Balanced preset remains untouched
    bal_prompt = build_answer_system_prompt({"query_style_preset": "balanced"})
    assert "标准合规解答" in bal_prompt

    # Prepare minimal vault to test user_prompt branching
    (tmp_path / "raw").mkdir(parents=True, exist_ok=True)
    (tmp_path / "wiki" / "concepts").mkdir(parents=True, exist_ok=True)
    w_rel = "wiki/concepts/importers.md"
    (tmp_path / w_rel).write_text(
        "---\ntitle: 进口商合规要求\nsources: []\nstatus: active\n---\n# 进口商合规要求\n需核验技术文档并标示联系信息。\n",
        encoding="utf-8",
    )
    cands = [{"path": w_rel, "title": "进口商合规要求", "sources": [], "status": "active"}]
    rw = {"normalized_intent": "进口商义务", "search_queries": ["进口商合规义务有哪些？"], "selected_titles": ["进口商合规要求"]}

    prep_cf = _drilldown_and_pack_context_sync(
        tmp_path, "进口商合规义务有哪些？", rw, cands, 12000, 0.0, 1.0, 1.0, style_preset="conclusion_first"
    )
    assert "结论先行、逻辑清朗" in prep_cf["user_prompt"]
    assert "文末「参考依据」" in prep_cf["user_prompt"]

    # Explicit obligation ID lookup under conclusion_first still lists full details
    prep_explicit = _drilldown_and_pack_context_sync(
        tmp_path, "PPWR-OBL-012 具体要求是什么？", rw, cands, 12000, 0.0, 1.0, 1.0, style_preset="conclusion_first"
    )
    assert "逐条完整列出（含编号、分类、要求与行号）" in prep_explicit["user_prompt"]

    # Standard balanced preset keeps original closing instruction
    prep_bal = _drilldown_and_pack_context_sync(
        tmp_path, "进口商合规义务有哪些？", rw, cands, 12000, 0.0, 1.0, 1.0, style_preset="balanced"
    )
    assert "逐条完整列出（含编号、分类、要求与行号）" in prep_bal["user_prompt"]


def test_conclusion_first_and_citation_display_hot_switch_preview_rollback_reset(tmp_path: Path, monkeypatch):
    """Full reversible workflow: default full -> sandbox preview -> hot-switch compact -> status -> rollback -> reset."""
    orig_vault = settings.vault_dir
    orig_preset = settings.query_style_preset
    orig_cd = settings.query_citation_display
    orig_bm = settings.query_bilingual_mode

    vault_dir = tmp_path / "cf_vault"
    init_vault(vault_dir)
    settings.vault_dir = str(vault_dir)
    settings.query_style_preset = "balanced"
    settings.query_citation_display = "full"
    clear_query_cache()
    reset_runtime_guard_state()

    fake_env = tmp_path / "cf.env"
    fake_env.write_text("APP_MODE=prod\n", encoding="utf-8")
    monkeypatch.setattr(type(settings), "env_file_path", property(lambda self: fake_env))
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)

    try:
        (vault_dir / "wiki" / "concepts" / "importers.md").write_text(
            dump_frontmatter(
                {
                    "title": "PPWR进口商合规义务",
                    "type": "concept",
                    "aliases": ["进口商义务", "PPWR"],
                    "status": "active",
                    "sources": [],
                    "confidence": "high",
                    "contested": False,
                    "updated": "2026-12-09",
                },
                "进口商投放包装前须核验制造商合格评定并在包装上标注联系信息。",
            ),
            encoding="utf-8",
        )
        rebuild_index_md(vault_dir)
        asyncio.run(build_index(vault_dir, include_vectors=False))

        client = TestClient(app)

        # 1) Default status exposes query_citation_display='full'
        st0 = client.get("/api/status").json()
        assert st0["query_citation_display"] == "full"

        cfg0 = client.get("/api/config").json()
        preset_ids = [p["id"] for p in cfg0["query_style_presets"]]
        assert preset_ids == ["balanced", "conclusion_first", "strict_table"]
        strict_item = next(p for p in cfg0["query_style_presets"] if p["id"] == "strict_table")
        assert strict_item["recommended_temperature"] == 0.05
        cd_ids = [o["id"] for o in cfg0["citation_display_options"]]
        assert cd_ids == ["full", "compact"]

        # 2) Sandbox preview tests conclusion_first + compact WITHOUT mutating live config
        async def mock_rw(**kwargs):
            return {
                "normalized_intent": "进口商合规义务",
                "search_queries": ["进口商合规义务有哪些？", "PPWR 进口商"],
                "selected_titles": ["PPWR进口商合规义务"],
            }

        async def mock_ans(**kwargs):
            return "结论：进口商须完成上市前核查与信息标示 [[PPWR进口商合规义务]]。\n\n---\n**参考依据**：PPWR 第18条。"

        with patch("app.services.query_service.llm_client.chat_json", side_effect=mock_rw), patch(
            "app.services.query_service.llm_client.chat_text", side_effect=mock_ans
        ):
            r_prev = client.post(
                "/api/config/preview-query",
                json={
                    "question": "进口商合规义务有哪些？",
                    "query_style_preset": "conclusion_first",
                    "query_citation_display": "compact",
                },
            )
            assert r_prev.status_code == 200
            prev_body = r_prev.json()
            assert prev_body["effective_output_config"]["query_style_preset"] == "conclusion_first"
            assert prev_body["effective_output_config"]["query_citation_display"] == "compact"

        # Live settings must still be untouched after sandbox preview
        assert client.get("/api/status").json()["query_citation_display"] == "full"
        assert settings.query_style_preset == "balanced"

        # 3) Hot-switch to conclusion_first + compact -> persisted to .env and reflected in /api/status
        r_upd = client.post(
            "/api/config",
            json={
                "query_style_preset": "conclusion_first",
                "query_citation_display": "compact",
            },
        )
        assert r_upd.status_code == 200
        env_txt = fake_env.read_text(encoding="utf-8")
        assert "QUERY_STYLE_PRESET=conclusion_first" in env_txt
        assert "QUERY_CITATION_DISPLAY=compact" in env_txt
        assert client.get("/api/status").json()["query_citation_display"] == "compact"
        hist = r_upd.json()["output_config_history"]
        assert len(hist) >= 1
        assert "引用:完整标题" in hist[0]["summary"]

        # 4) Invalid citation display & deprecated preset IDs are cleanly rejected (400)
        r_bad = client.post("/api/config", json={"query_citation_display": "invalid_mode"})
        assert r_bad.status_code == 400
        r_old_preset = client.post("/api/config", json={"query_style_preset": "concise"})
        assert r_old_preset.status_code == 400

        # 5) 1-click rollback restores balanced + full instantly
        r_rb = client.post("/api/config/rollback-query-output", json={})
        assert r_rb.status_code == 200
        assert r_rb.json()["query_style_preset"] == "balanced"
        assert r_rb.json()["query_citation_display"] == "full"
        assert client.get("/api/status").json()["query_citation_display"] == "full"

        # 6) Rolling back a legacy snapshot (e.g. concise) transparently maps to conclusion_first
        legacy_snap = record_output_config_snapshot(
            vault_dir,
            {
                "query_style_preset": "concise",
                "query_bilingual_mode": "parallel",
                "query_citation_display": "full",
                "query_temperature": 0.1,
                "query_max_output_tokens": 2048,
                "query_nonsense_guard_enabled": True,
                "query_min_vector_sim": 0.32,
                "query_refusal_message": "",
                "query_custom_rules": "",
            },
            note="legacy concise snapshot",
        )
        r_rb_legacy = client.post(
            "/api/config/rollback-query-output",
            json={"snapshot_id": legacy_snap["snapshot_id"]},
        )
        assert r_rb_legacy.status_code == 200
        assert r_rb_legacy.json()["query_style_preset"] == "conclusion_first"

        # 7) Switch again then 1-click reset to factory defaults
        client.post("/api/config", json={"query_style_preset": "conclusion_first", "query_citation_display": "compact"})
        r_rst = client.post("/api/config/reset-query-output")
        assert r_rst.status_code == 200
        assert r_rst.json()["query_style_preset"] == "balanced"
        assert r_rst.json()["query_citation_display"] == "full"
    finally:
        settings.vault_dir = orig_vault
        settings.query_style_preset = orig_preset
        settings.query_citation_display = orig_cd
        settings.query_bilingual_mode = orig_bm
        clear_query_cache()
        reset_runtime_guard_state()


def test_simplified_three_presets_and_legacy_fallback():
    """Verify exactly 3 curated presets exist and deprecated IDs map smoothly on read/override."""
    orig_preset = settings.query_style_preset
    try:
        presets = list_public_presets()
        assert [p["id"] for p in presets] == ["balanced", "conclusion_first", "strict_table"]
        assert normalize_style_preset("concise") == "conclusion_first"
        assert normalize_style_preset("detailed") == "balanced"
        assert normalize_style_preset("executive") == "balanced"
        assert normalize_style_preset("unknown_xyz") == "balanced"

        settings.query_style_preset = "concise"
        assert get_current_output_config()["query_style_preset"] == "conclusion_first"

        settings.query_style_preset = "executive"
        assert get_current_output_config()["query_style_preset"] == "balanced"

        assert resolve_output_config({"query_style_preset": "concise"})["query_style_preset"] == "conclusion_first"
        assert resolve_output_config({"query_style_preset": "detailed"})["query_style_preset"] == "balanced"
        assert resolve_output_config({"query_style_preset": "strict_table"})["query_style_preset"] == "strict_table"
    finally:
        settings.query_style_preset = orig_preset
