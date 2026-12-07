from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.guard import reset_runtime_guard_state
from app.main import app
from app.repositories.vault_repo import dump_frontmatter, rebuild_index_md
from app.services.indexer_service import build_index
from app.services.ingest_service import ingest_file_bytes
from app.services.init_service import init_vault
from app.services.query_service import clear_query_cache, is_query_cached, stream_answer_query


def _seed_ppwr_vault(tmp_path: Path) -> None:
    init_vault(tmp_path)
    raw_res = ingest_file_bytes(
        tmp_path,
        "PPWR_Art12_DualMode.md",
        "## Article 12\nEU 2025/40 Article 12 mandates harmonized sorting labels on packaging from 2028.\n".encode("utf-8"),
    )
    raw_path = raw_res["raw_path"]
    p1 = tmp_path / "wiki" / "entities" / "欧盟包装和包装废弃物法规（EU 2025-40）.md"
    p1.write_text(
        dump_frontmatter(
            {
                "title": "欧盟包装和包装废弃物法规（EU 2025/40）",
                "type": "entity",
                "aliases": ["PPWR", "EU 2025/40"],
                "status": "active",
                "sources": [raw_path],
                "confidence": "medium",
                "contested": False,
                "updated": "2026-12-07",
            },
            "EU 2025/40 第12条规定统一分类回收标签要求。",
        ),
        encoding="utf-8",
    )
    p2 = tmp_path / "wiki" / "concepts" / "包装分类标签义务.md"
    p2.write_text(
        dump_frontmatter(
            {
                "title": "包装分类标签义务",
                "type": "concept",
                "aliases": ["Packaging Labeling"],
                "status": "active",
                "sources": [raw_path],
                "confidence": "medium",
                "contested": False,
                "updated": "2026-12-07",
            },
            "2028 年起实施欧盟统一包装分类回收标签。",
        ),
        encoding="utf-8",
    )
    rebuild_index_md(tmp_path)
    asyncio.run(build_index(tmp_path, include_vectors=False))


def _parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw_text.strip().split("\n\n"):
        ev_name = ""
        data_str = ""
        for ln in block.splitlines():
            if ln.startswith("event:"):
                ev_name = ln[6:].strip()
            elif ln.startswith("data:"):
                data_str += ln[5:].strip()
        if ev_name and data_str:
            events.append((ev_name, json.loads(data_str)))
    return events


def test_bilingual_parallel_mode_sync_stream_and_error_isolation(tmp_path: Path):
    """Verify default `parallel` mode runs concurrent ZH + independent EN evidence generation in sync & SSE."""
    orig_vault = settings.vault_dir
    orig_bi_mode = settings.query_bilingual_mode
    settings.vault_dir = str(tmp_path)
    settings.query_bilingual_mode = "parallel"
    clear_query_cache()
    reset_runtime_guard_state()

    try:
        _seed_ppwr_vault(tmp_path)
        client = TestClient(app)

        async def fake_rewrite(**_kwargs):
            return {
                "normalized_intent": "PPWR 第12条标签要求",
                "search_queries": ["PPWR", "第12条", "包装分类标签"],
                "selected_titles": ["欧盟包装和包装废弃物法规（EU 2025/40）", "包装分类标签义务"],
            }

        sync_calls: list[dict] = []

        async def fake_chat_text(**kwargs):
            sys_p = kwargs.get("system_prompt", "")
            user_p = kwargs.get("user_prompt", "")
            sync_calls.append({"sys": sys_p, "user": user_p})
            # Must NOT invoke mirror translator prompt in parallel mode!
            assert "1-to-1" not in sys_p.lower() and "translator" not in sys_p.lower()
            if "ENGLISH OUTPUT DIRECTIVE" in user_p:
                assert "enterprise regulatory compliance advisor" in sys_p.lower()
                # EN cites page #2 independently to verify cross-language citation merging!
                return "## Executive Summary\nHarmonized sorting labels apply from 2028 [[包装分类标签义务]]."
            return "## 核心结论\n根据 [[欧盟包装和包装废弃物法规（EU 2025/40）]] 第12条，2028 年起实施统一分类标签。"

        with patch("app.services.query_service.llm_client.chat_json", side_effect=fake_rewrite), \
             patch("app.services.query_service.llm_client.chat_text", side_effect=fake_chat_text):
            r = client.post("/api/query", json={"question": "PPWR 第12条标签义务是什么？", "bilingual": True})
            assert r.status_code == 200, r.text
            d = r.json()
            assert d["bilingual"] is True
            assert d["bilingual_mode"] == "parallel"
            assert d["cached"] is False
            assert len(sync_calls) == 2
            assert "核心结论" in d["answer"]
            assert "Executive Summary" in d["answer_en"]
            cited_titles = {p["title"] for p in d["cited_pages"]}
            assert cited_titles == {"欧盟包装和包装废弃物法规（EU 2025/40）", "包装分类标签义务"}

            # Second identical query hits parallel cache cleanly
            r2 = client.post("/api/query", json={"question": "PPWR 第12条标签义务是什么？", "bilingual": True})
            assert r2.status_code == 200
            assert r2.json()["cached"] is True
            assert r2.json()["bilingual_mode"] == "parallel"
            assert len(sync_calls) == 2

        # SSE parallel stream: true concurrent ZH & EN deltas from evidence prompts
        clear_query_cache()

        async def fake_parallel_stream(**kwargs):
            sys_p = kwargs.get("system_prompt", "")
            user_p = kwargs.get("user_prompt", "")
            assert "translator" not in sys_p.lower()
            if "ENGLISH OUTPUT DIRECTIVE" in user_p:
                for tok in ["## Executive Summary\n", "Independent EN answer [[包装分类标签义务]]."]:
                    await asyncio.sleep(0.01)
                    yield tok
            else:
                for tok in ["## 核心结论\n", "独立中文解答 [[欧盟包装和包装废弃物法规（EU 2025/40）]]。"]:
                    await asyncio.sleep(0.015)
                    yield tok

        with patch("app.services.query_service.llm_client.chat_json", side_effect=fake_rewrite), \
             patch("app.services.query_service.llm_client.chat_text_stream", side_effect=fake_parallel_stream):
            r_sse = client.post("/api/query/stream", json={"question": "PPWR 第12条标签义务是什么？", "bilingual": True})
            assert r_sse.status_code == 200, r_sse.text
            events = _parse_sse(r_sse.text)
            meta_ev = next(p for name, p in events if name == "meta")
            done_ev = next(p for name, p in events if name == "done")
            assert meta_ev["bilingual_mode"] == "parallel"
            assert done_ev["bilingual_mode"] == "parallel"
            delta_langs = [p["lang"] for name, p in events if name == "delta"]
            assert "zh" in delta_langs and "en" in delta_langs
            # EN starts before ZH finishes (concurrent streaming!)
            assert delta_langs.index("en") < len(delta_langs) - 1 - delta_langs[::-1].index("zh")
            assert {p["title"] for p in done_ev["cited_pages"]} == {
                "欧盟包装和包装废弃物法规（EU 2025/40）",
                "包装分类标签义务",
            }
            assert is_query_cached(tmp_path, "PPWR 第12条标签义务是什么？", False, None, bilingual=True, bilingual_mode="parallel") is True
            # Cache key isolation: mirror_translate MUST NOT hit parallel cache!
            assert is_query_cached(tmp_path, "PPWR 第12条标签义务是什么？", False, None, bilingual=True, bilingual_mode="mirror_translate") is False

        # Parallel EN failure must NOT kill ZH stream and must NOT poison hot cache
        clear_query_cache()

        async def flaky_parallel_en(**kwargs):
            user_p = kwargs.get("user_prompt", "")
            if "ENGLISH OUTPUT DIRECTIVE" in user_p:
                raise RuntimeError("EN upstream timeout")
            yield "## 核心结论\n中文流完整输出 [[欧盟包装和包装废弃物法规（EU 2025/40）]]。"

        async def _collect():
            out = []
            async for ev, payload in stream_answer_query(
                tmp_path, "PPWR 第12条标签义务是什么？", include_repealed=False, bilingual=True
            ):
                out.append((ev, payload))
            return out

        with patch("app.services.query_service.llm_client.chat_json", side_effect=fake_rewrite), \
             patch("app.services.query_service.llm_client.chat_text_stream", side_effect=flaky_parallel_en):
            err_events = asyncio.run(_collect())
            done_err = next(p for ev, p in err_events if ev == "done")
            assert "中文流完整输出" in done_err["answer"]
            assert "English parallel generation failed" in done_err["answer_en"]
            assert is_query_cached(tmp_path, "PPWR 第12条标签义务是什么？", False, None, bilingual=True, bilingual_mode="parallel") is False
    finally:
        clear_query_cache()
        reset_runtime_guard_state()
        settings.vault_dir = orig_vault
        settings.query_bilingual_mode = orig_bi_mode


def test_bilingual_mode_admin_hot_switch_env_persistence_rollback_and_reset(tmp_path: Path, monkeypatch):
    """Verify POST /api/config hot-switch parallel <-> mirror_translate persists .env, clears cache, and supports rollback/reset."""
    orig_vault = settings.vault_dir
    orig_bi_mode = settings.query_bilingual_mode
    env_file = tmp_path / ".env"
    env_file.write_text("APP_MODE=dev\nQUERY_BILINGUAL_MODE=parallel\n", encoding="utf-8")

    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    settings.vault_dir = str(tmp_path)
    settings.query_bilingual_mode = "parallel"
    clear_query_cache()
    reset_runtime_guard_state()

    try:
        _seed_ppwr_vault(tmp_path)
        client = TestClient(app)

        with patch.object(type(settings), "env_file_path", property(lambda _self: env_file)):
            # 1) GET /api/config exposes default parallel + options metadata
            cfg0 = client.get("/api/config").json()
            assert cfg0["query_bilingual_mode"] == "parallel"
            opt_ids = [o["id"] for o in cfg0["bilingual_mode_options"]]
            assert opt_ids == ["parallel", "mirror_translate"]

            # 2) Invalid value rejected with 400
            r_bad = client.post("/api/config", json={"query_bilingual_mode": "invalid_mode"})
            assert r_bad.status_code == 400

            # 3) Populate parallel cache first
            async def fake_rewrite(**_kwargs):
                return {
                    "normalized_intent": "PPWR 第12条",
                    "search_queries": ["PPWR", "第12条"],
                    "selected_titles": ["欧盟包装和包装废弃物法规（EU 2025/40）"],
                }

            async def fake_chat_text(**kwargs):
                sys_p = kwargs.get("system_prompt", "")
                user_p = kwargs.get("user_prompt", "")
                if "translator" in sys_p.lower():
                    return "## Mirror EN\nTranslated from [[CITE_1]]."
                if "ENGLISH OUTPUT DIRECTIVE" in user_p:
                    return "## Parallel EN\nNative EN from [[欧盟包装和包装废弃物法规（EU 2025/40）]]."
                return "## 核心结论\n中文结论 [[欧盟包装和包装废弃物法规（EU 2025/40）]]。"

            with patch("app.services.query_service.llm_client.chat_json", side_effect=fake_rewrite), \
                 patch("app.services.query_service.llm_client.chat_text", side_effect=fake_chat_text):
                r_p = client.post("/api/query", json={"question": "PPWR 第12条", "bilingual": True})
                assert r_p.status_code == 200
                assert r_p.json()["bilingual_mode"] == "parallel"
                assert "Parallel EN" in r_p.json()["answer_en"]
                assert is_query_cached(tmp_path, "PPWR 第12条", False, None, bilingual=True, bilingual_mode="parallel") is True

                # 4) Hot-switch to mirror_translate via /api/config
                r_sw = client.post("/api/config", json={"query_bilingual_mode": "mirror_translate"})
                assert r_sw.status_code == 200, r_sw.text
                assert settings.query_bilingual_mode == "mirror_translate"
                assert "QUERY_BILINGUAL_MODE=mirror_translate" in env_file.read_text(encoding="utf-8")
                # Switching output config immediately invalidated query cache!
                assert is_query_cached(tmp_path, "PPWR 第12条", False, None, bilingual=True, bilingual_mode="parallel") is False

                # Snapshot recorded previous parallel mode
                hist = r_sw.json()["output_config_history"]
                assert len(hist) >= 1
                assert hist[0]["config"]["query_bilingual_mode"] == "parallel"
                assert "双语:同源直出" in hist[0]["summary"]

                # Re-running same question now runs mirror_translate
                r_m = client.post("/api/query", json={"question": "PPWR 第12条", "bilingual": True})
                assert r_m.status_code == 200
                assert r_m.json()["bilingual_mode"] == "mirror_translate"
                assert r_m.json()["cached"] is False
                assert "Mirror EN" in r_m.json()["answer_en"]

            # 5) Rollback restores parallel & writes .env
            r_rb = client.post("/api/config/rollback-query-output", json={})
            assert r_rb.status_code == 200, r_rb.text
            assert r_rb.json()["query_bilingual_mode"] == "parallel"
            assert settings.query_bilingual_mode == "parallel"
            assert "QUERY_BILINGUAL_MODE=parallel" in env_file.read_text(encoding="utf-8")

            # 6) Switch to mirror_translate again then Reset -> back to factory default parallel
            client.post("/api/config", json={"query_bilingual_mode": "mirror_translate"})
            assert settings.query_bilingual_mode == "mirror_translate"
            r_rst = client.post("/api/config/reset-query-output")
            assert r_rst.status_code == 200, r_rst.text
            assert r_rst.json()["query_bilingual_mode"] == "parallel"
            assert settings.query_bilingual_mode == "parallel"
            assert "QUERY_BILINGUAL_MODE=parallel" in env_file.read_text(encoding="utf-8")
    finally:
        clear_query_cache()
        reset_runtime_guard_state()
        settings.vault_dir = orig_vault
        settings.query_bilingual_mode = orig_bi_mode
