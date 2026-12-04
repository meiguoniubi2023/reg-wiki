from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, AsyncIterator, List, Tuple

import pytest

from app.clients.ark_client import close_shared_http_clients, embedding_client, llm_client
from app.core.config import settings
from app.core.exceptions import RateLimitError
from app.core.guard import (
    acquire_llm_concurrency_slot_async,
    get_daily_usage_snapshot,
    release_llm_concurrency_slot,
    reset_runtime_guard_state,
)
from app.repositories.vault_repo import dump_frontmatter
from app.services.indexer_service import (
    _INDEX_MEM_CACHE,
    hybrid_search,
    invalidate_index_cache,
    refresh_lightweight_index,
)
from app.services.init_service import init_vault
from app.services.query_service import (
    answer_query,
    clear_query_cache,
    stream_answer_query,
)


def _seed_wiki_vault(tmp_path: Path, page_count: int = 12) -> Path:
    init_vault(tmp_path)
    for i in range(1, page_count + 1):
        p = tmp_path / "wiki" / "entities" / f"合规法规页面{i}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            dump_frontmatter(
                {
                    "title": f"合规法规页面{i}",
                    "type": "entity",
                    "subtype": "regulation",
                    "aliases": [f"REG-{i}", f"PPWR-TEST-{i}"],
                    "status": "active",
                    "confidence": "high",
                    "contested": False,
                    "sources": [],
                    "summary": f"第 {i} 号企业包装合规义务与第12条执行要求",
                },
                f"# 合规法规页面{i}\n\n本页面说明 PPWR 第12条 包装标签与可回收义务细则，编号 REG-{i}。\n",
            ),
            encoding="utf-8",
        )
    idx_lines = ["# Index", ""] + [f"- [[合规法规页面{i}]] — 包装合规义务" for i in range(1, page_count + 1)]
    (tmp_path / "wiki" / "index.md").write_text("\n".join(idx_lines), encoding="utf-8")
    refresh_lightweight_index(tmp_path, log_event=False)
    return tmp_path


def test_in_memory_index_cache_and_mtime_hot_reload(tmp_path: Path) -> None:
    """In-memory BM25Plus/graph bundle is reused across searches and hot-reloads on index update."""
    vault = _seed_wiki_vault(tmp_path, page_count=15)
    invalidate_index_cache(vault)
    vkey = str(vault.resolve())

    async def _run() -> None:
        hits1 = await hybrid_search(vault, ["PPWR 第12条 REG-3"], top_k=5)
        assert hits1 and any(h["title"] == "合规法规页面3" for h in hits1)
        bm25_obj_1 = _INDEX_MEM_CACHE[vkey]["bm25_obj"]
        assert bm25_obj_1 is not None

        # Second search must reuse the exact same in-memory BM25Plus instance (0 disk reload)
        hits2 = await hybrid_search(vault, ["REG-5 包装"], top_k=5)
        assert hits2 and any(h["title"] == "合规法规页面5" for h in hits2)
        assert _INDEX_MEM_CACHE[vkey]["bm25_obj"] is bm25_obj_1

        # Add a brand-new wiki page and refresh index -> memory cache must hot-reload immediately
        new_p = vault / "wiki" / "entities" / "新增电池法规.md"
        new_p.write_text(
            dump_frontmatter(
                {
                    "title": "新增电池法规",
                    "type": "entity",
                    "aliases": ["EU-BAT-2026"],
                    "status": "active",
                    "confidence": "high",
                    "contested": False,
                    "sources": [],
                    "summary": "欧盟电池护照与碳足迹强制要求",
                },
                "# 新增电池法规\n\n欧盟电池护照 EU-BAT-2026 碳足迹合规细则。\n",
            ),
            encoding="utf-8",
        )
        refresh_lightweight_index(vault, log_event=False)

        hits3 = await hybrid_search(vault, ["EU-BAT-2026 电池护照"], top_k=5)
        assert hits3 and hits3[0]["title"] == "新增电池法规"
        assert _INDEX_MEM_CACHE[vkey]["bm25_obj"] is not bm25_obj_1

    asyncio.run(_run())


def test_single_flight_dedup_20_concurrent_stream_and_sync(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """20 concurrent identical uncached queries trigger only 1 LLM call; followers coalesce cleanly."""
    vault = _seed_wiki_vault(tmp_path, page_count=8)
    clear_query_cache()
    reset_runtime_guard_state()

    rewrite_calls = 0
    stream_calls = 0
    sync_calls = 0

    async def _fake_chat_json(*args: Any, **kwargs: Any) -> dict:
        nonlocal rewrite_calls
        rewrite_calls += 1
        await asyncio.sleep(0.05)
        return {
            "normalized_intent": "PPWR 第12条包装合规义务",
            "search_queries": ["PPWR 第12条", "REG-1"],
            "selected_titles": ["合规法规页面1"],
        }

    async def _fake_chat_stream(*args: Any, **kwargs: Any) -> AsyncIterator[str]:
        nonlocal stream_calls
        stream_calls += 1
        for tok in ["根据内部资料 ", "[[合规法规页面1]]，", "包装需满足第12条要求。"]:
            await asyncio.sleep(0.04)
            yield tok

    async def _fake_chat_text(*args: Any, **kwargs: Any) -> str:
        nonlocal sync_calls
        sync_calls += 1
        await asyncio.sleep(0.12)
        return "同步结论：依据 [[合规法规页面2]] 执行。"

    monkeypatch.setattr(llm_client, "chat_json", _fake_chat_json)
    monkeypatch.setattr(llm_client, "chat_text_stream", _fake_chat_stream)
    monkeypatch.setattr(llm_client, "chat_text", _fake_chat_text)
    monkeypatch.setattr(embedding_client, "is_configured", lambda: False)

    async def _run_stream_20() -> None:
        async def _consume(idx: int) -> Tuple[List[str], dict]:
            stages: List[str] = []
            done_payload: dict = {}
            async for evt_name, data in stream_answer_query(
                vault, "PPWR 第12条包装合规义务是什么？", manage_concurrency_slot=True
            ):
                if evt_name == "status":
                    stages.append(str(data.get("stage") or ""))
                elif evt_name == "done":
                    done_payload = data
            return stages, done_payload

        results = await asyncio.gather(*[_consume(i) for i in range(20)])
        assert rewrite_calls == 1, f"Expected 1 rewrite call, got {rewrite_calls}"
        assert stream_calls == 1, f"Expected 1 stream LLM call, got {stream_calls}"
        coalesced_count = sum(1 for stages, _ in results if "coalescing" in stages)
        assert coalesced_count == 19, f"Expected 19 coalesced followers, got {coalesced_count}"
        for _stages, payload in results:
            assert "包装需满足第12条要求" in payload.get("answer", "")
            assert payload.get("cited_pages")
        snap = get_daily_usage_snapshot(vault)
        assert snap["active_concurrency"] == 0
        assert snap["queued_concurrency"] == 0

    async def _run_sync_10() -> None:
        clear_query_cache()
        res_list = await asyncio.gather(
            *[answer_query(vault, "REG-2 包装标签义务查询", client_ip=f"10.0.0.{i}") for i in range(10)]
        )
        assert sync_calls == 1, f"Expected 1 sync LLM call, got {sync_calls}"
        assert all("合规法规页面2" in r["answer"] for r in res_list)
        assert sum(1 for r in res_list if r.get("cached")) == 9
        snap = get_daily_usage_snapshot(vault)
        assert snap["active_concurrency"] == 0

    asyncio.run(_run_stream_20())
    asyncio.run(_run_sync_10())


def test_single_flight_leader_abort_follower_takeover(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """If the Single-Flight leader disconnects mid-stream, waiting followers take over and succeed."""
    vault = _seed_wiki_vault(tmp_path, page_count=4)
    clear_query_cache()
    reset_runtime_guard_state()

    stream_starts = 0
    leader_started = asyncio.Event()

    async def _fake_chat_json(*args: Any, **kwargs: Any) -> dict:
        return {
            "normalized_intent": "REG-1 义务",
            "search_queries": ["REG-1"],
            "selected_titles": ["合规法规页面1"],
        }

    async def _fake_chat_stream(*args: Any, **kwargs: Any) -> AsyncIterator[str]:
        nonlocal stream_starts
        stream_starts += 1
        my_id = stream_starts
        leader_started.set()
        yield f"首段({my_id}) "
        await asyncio.sleep(0.08)
        yield "依据 [[合规法规页面1]] 完整作答。"

    monkeypatch.setattr(llm_client, "chat_json", _fake_chat_json)
    monkeypatch.setattr(llm_client, "chat_text_stream", _fake_chat_stream)
    monkeypatch.setattr(embedding_client, "is_configured", lambda: False)

    async def _run() -> None:
        async def _leader_abort() -> None:
            gen = stream_answer_query(vault, "REG-1 详细义务", manage_concurrency_slot=True)
            try:
                async for evt_name, _data in gen:
                    if evt_name == "delta":
                        # Simulate client clicking Stop mid-stream!
                        break
            finally:
                await gen.aclose()

        async def _follower_complete() -> dict:
            await leader_started.wait()
            done_payload: dict = {}
            async for evt_name, data in stream_answer_query(
                vault, "REG-1 详细义务", manage_concurrency_slot=True
            ):
                if evt_name == "done":
                    done_payload = data
            return done_payload

        leader_task = asyncio.create_task(_leader_abort())
        follower_task = asyncio.create_task(_follower_complete())
        await leader_task
        payload = await follower_task

        assert stream_starts == 2
        assert "完整作答" in payload.get("answer", "")
        snap = get_daily_usage_snapshot(vault)
        assert snap["active_concurrency"] == 0
        assert snap["queued_concurrency"] == 0

    asyncio.run(_run())


def test_graceful_async_concurrency_queue_fifo_cancel_and_timeout(tmp_path: Path) -> None:
    """Concurrency guard queues excess requests in FIFO order, cleans up cancelled waiters, and enforces timeout."""
    orig_limit = settings.max_concurrent_llm_queries
    settings.max_concurrent_llm_queries = 1
    reset_runtime_guard_state()

    async def _run() -> None:
        order: List[str] = []
        queued_positions: List[int] = []

        # Hold the single slot
        waited_0 = await acquire_llm_concurrency_slot_async(timeout_sec=1.0)
        assert waited_0 is False
        assert get_daily_usage_snapshot(tmp_path)["active_concurrency"] == 1

        async def _queued_worker(name: str, timeout: float = 2.0) -> None:
            async def _on_q(pos: int) -> None:
                queued_positions.append(pos)

            waited = await acquire_llm_concurrency_slot_async(timeout_sec=timeout, on_queued=_on_q)
            assert waited is True
            order.append(name)
            await asyncio.sleep(0.03)
            release_llm_concurrency_slot()

        t1 = asyncio.create_task(_queued_worker("first"))
        t_cancel = asyncio.create_task(_queued_worker("cancelled"))
        t2 = asyncio.create_task(_queued_worker("second"))
        await asyncio.sleep(0.03)

        assert queued_positions == [1, 2, 3]
        assert get_daily_usage_snapshot(tmp_path)["queued_concurrency"] == 3

        # Cancel the middle waiter before slot is released
        t_cancel.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t_cancel

        # Timeout test while slot is still held
        with pytest.raises(RateLimitError, match="排队等待已超过"):
            await acquire_llm_concurrency_slot_async(timeout_sec=0.08)

        # Release initial slot -> first then second must complete in strict FIFO order
        release_llm_concurrency_slot()
        await asyncio.gather(t1, t2)
        assert order == ["first", "second"]

        snap = get_daily_usage_snapshot(tmp_path)
        assert snap["active_concurrency"] == 0
        assert snap["queued_concurrency"] == 0

    try:
        asyncio.run(_run())
    finally:
        settings.max_concurrent_llm_queries = orig_limit
        reset_runtime_guard_state()


def test_shared_http_client_pool_reuse_and_close() -> None:
    """LLMClient and EmbeddingClient reuse persistent httpx.AsyncClient per event loop and close cleanly."""

    async def _run() -> None:
        c1 = llm_client._get_http_client()
        c2 = llm_client._get_http_client()
        assert c1 is c2 and not c1.is_closed

        e1 = embedding_client._get_http_client()
        e2 = embedding_client._get_http_client()
        assert e1 is e2 and not e1.is_closed

        await close_shared_http_clients()
        assert c1.is_closed and e1.is_closed

    asyncio.run(_run())


def test_event_loop_responsiveness_during_concurrent_searches(tmp_path: Path) -> None:
    """20 concurrent hybrid_search calls on 50 pages run off-thread with low event-loop jitter."""
    vault = _seed_wiki_vault(tmp_path, page_count=50)
    invalidate_index_cache(vault)

    async def _run() -> None:
        # Warm in-memory index
        await hybrid_search(vault, ["PPWR 第12条"], top_k=8)

        max_jitter_ms = 0.0
        stop_heartbeat = False

        async def _heartbeat() -> None:
            nonlocal max_jitter_ms
            while not stop_heartbeat:
                t_s = time.perf_counter()
                await asyncio.sleep(0.015)
                jitter = (time.perf_counter() - t_s - 0.015) * 1000.0
                if jitter > max_jitter_ms:
                    max_jitter_ms = jitter

        hb = asyncio.create_task(_heartbeat())
        t0 = time.perf_counter()
        results = await asyncio.gather(
            *[hybrid_search(vault, [f"PPWR 第12条 REG-{(i % 50) + 1}"], top_k=8) for i in range(30)]
        )
        total_ms = (time.perf_counter() - t0) * 1000.0
        stop_heartbeat = True
        await hb

        assert all(len(r) > 0 for r in results)
        assert max_jitter_ms < 120.0, f"Event loop blocked too long: jitter={max_jitter_ms:.1f}ms"
        assert total_ms < 2000.0, f"30 concurrent searches too slow: {total_ms:.1f}ms"

    asyncio.run(_run())
