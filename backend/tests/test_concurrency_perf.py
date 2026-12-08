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


def test_ark_client_proxy_407_retry_pool_reset_and_friendly_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """Transient proxy 407 / ProxyError retires & rebuilds HTTP pool, retries safely before first token, and emits friendly Chinese errors."""
    import httpx
    from app.clients import ark_client as ark_mod
    from app.core.exceptions import ModelGatewayError

    monkeypatch.setattr(ark_mod, "_PROXY_RETRY_DELAYS", (0.0, 0.0))
    refresh_calls: List[str] = []

    async def _fake_refresh_proxy_auth(target_url: str, **kwargs: Any) -> dict:
        refresh_calls.append(target_url)
        return {"ok": True, "skipped": False, "status_code": 200, "proxy_mode": "mock", "detail": "ok"}

    monkeypatch.setattr(ark_mod, "refresh_windows_proxy_auth", _fake_refresh_proxy_auth)
    monkeypatch.setenv("ARK_API_KEY", "test-proxy-key")
    monkeypatch.setenv("HTTPS_PROXY", "http://alice:TopSecretProxyPass@proxy.corp.local:8080")
    monkeypatch.setattr(settings, "llm_base_url", "https://example.invalid/v1/responses")
    monkeypatch.setattr(settings, "llm_model", "demo-model")
    monkeypatch.setattr(settings, "embedding_base_url", "https://example.invalid/v1/embeddings")
    monkeypatch.setattr(settings, "embedding_model", "demo-embed")

    # 0) Redacted proxy summary must NEVER leak credentials
    summary = ark_mod._redacted_proxy_summary()
    assert "proxy.corp.local:8080" in summary
    assert "TopSecretProxyPass" not in summary
    assert "alice" not in summary

    class _FakeResp:
        def __init__(self, status_code: int, payload: Any = None, lines: Optional[List[str]] = None, fail_after: int = -1):
            self.status_code = status_code
            self._payload = payload or {}
            self._lines = lines or []
            self._fail_after = fail_after
            self.text = str(payload or "")

        def json(self) -> Any:
            return self._payload

        async def aread(self) -> bytes:
            return self.text.encode("utf-8")

        async def aiter_lines(self) -> AsyncIterator[str]:
            for idx, ln in enumerate(self._lines):
                yield ln
                if self._fail_after >= 0 and idx >= self._fail_after:
                    raise httpx.RemoteProtocolError("peer closed connection mid-stream")

        async def __aenter__(self) -> "_FakeResp":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

    class _FakeHttpClient:
        def __init__(self, post_fn=None, stream_fn=None):
            self.is_closed = False
            self._post_fn = post_fn
            self._stream_fn = stream_fn

        async def post(self, *args: Any, **kwargs: Any):
            return self._post_fn(*args, **kwargs)

        def stream(self, *args: Any, **kwargs: Any):
            return self._stream_fn(*args, **kwargs)

        async def aclose(self) -> None:
            self.is_closed = True

    async def _run() -> None:
        # 1) chat_text recovers from transient ProxyError(407) by retiring & rebuilding HTTP pool
        client_a = ark_mod.LLMClient()
        created_a: List[_FakeHttpClient] = []
        calls_a = 0

        def _post_a(*args: Any, **kwargs: Any):
            nonlocal calls_a
            calls_a += 1
            if calls_a == 1:
                raise httpx.ProxyError("407 Proxy Authentication Required")
            return _FakeResp(200, {"output_text": "代理重连成功"})

        def _get_a() -> _FakeHttpClient:
            if client_a._http_client is not None and not client_a._http_client.is_closed:
                return client_a._http_client  # type: ignore[return-value]
            fc = _FakeHttpClient(post_fn=_post_a)
            created_a.append(fc)
            client_a._http_client = fc  # type: ignore[assignment]
            return fc

        monkeypatch.setattr(client_a, "_get_http_client", _get_a)
        reply = await client_a.chat_text("sys", "user")
        assert reply == "代理重连成功"
        assert calls_a == 2
        assert len(created_a) == 2 and created_a[0].is_closed and not created_a[1].is_closed

        # 2) chat_text_stream recovers from HTTP 407 before first token
        client_b = ark_mod.LLMClient()
        created_b: List[_FakeHttpClient] = []
        calls_b = 0

        def _stream_b(*args: Any, **kwargs: Any):
            nonlocal calls_b
            calls_b += 1
            if calls_b == 1:
                return _FakeResp(407, "Proxy Authentication Required")
            return _FakeResp(
                200,
                lines=[
                    'data: {"type":"response.output_text.delta","delta":"重连后"}',
                    'data: {"type":"response.output_text.delta","delta":"正常流式"}',
                    "data: [DONE]",
                ],
            )

        def _get_b() -> _FakeHttpClient:
            if client_b._http_client is not None and not client_b._http_client.is_closed:
                return client_b._http_client  # type: ignore[return-value]
            fc = _FakeHttpClient(stream_fn=_stream_b)
            created_b.append(fc)
            client_b._http_client = fc  # type: ignore[assignment]
            return fc

        monkeypatch.setattr(client_b, "_get_http_client", _get_b)
        chunks = [c async for c in client_b.chat_text_stream("sys", "user")]
        assert "".join(chunks) == "重连后正常流式"
        assert calls_b == 2 and len(created_b) == 2 and created_b[0].is_closed

        # 3) chat_text_stream MUST NOT retry after emitting visible text (prevents duplicated output)
        client_c = ark_mod.LLMClient()
        calls_c = 0

        def _stream_c(*args: Any, **kwargs: Any):
            nonlocal calls_c
            calls_c += 1
            return _FakeResp(
                200,
                lines=['data: {"type":"response.output_text.delta","delta":"前半段"}'],
                fail_after=0,
            )

        fc_c = _FakeHttpClient(stream_fn=_stream_c)
        monkeypatch.setattr(client_c, "_get_http_client", lambda: fc_c)
        emitted_c: List[str] = []
        with pytest.raises(ModelGatewayError, match="网络连接异常"):
            async for ch in client_c.chat_text_stream("sys", "user"):
                emitted_c.append(ch)
        assert emitted_c == ["前半段"]
        assert calls_c == 1

        # 4) Persistent 407 exhausts retries and raises friendly Chinese ModelGatewayError
        client_d = ark_mod.LLMClient()
        calls_d = 0

        def _post_d(*args: Any, **kwargs: Any):
            nonlocal calls_d
            calls_d += 1
            raise httpx.ProxyError("407 Proxy Authentication Required")

        def _get_d() -> _FakeHttpClient:
            if client_d._http_client is not None and not client_d._http_client.is_closed:
                return client_d._http_client  # type: ignore[return-value]
            fc = _FakeHttpClient(post_fn=_post_d)
            client_d._http_client = fc  # type: ignore[assignment]
            return fc

        monkeypatch.setattr(client_d, "_get_http_client", _get_d)
        with pytest.raises(ModelGatewayError, match="服务端出网代理认证暂时失效"):
            await client_d.chat_text("sys", "user")
        assert calls_d == 3  # 1 initial + 2 retries

        # 5) EmbeddingClient recovers from transient ProxyError(407)
        emb = ark_mod.EmbeddingClient()
        calls_e = 0

        def _post_e(*args: Any, **kwargs: Any):
            nonlocal calls_e
            calls_e += 1
            if calls_e == 1:
                raise httpx.ProxyError("407 Proxy Authentication Required")
            return _FakeResp(200, {"data": [{"embedding": [0.1, 0.2, 0.3]}]})

        def _get_e() -> _FakeHttpClient:
            if emb._http_client is not None and not emb._http_client.is_closed:
                return emb._http_client  # type: ignore[return-value]
            fc = _FakeHttpClient(post_fn=_post_e)
            emb._http_client = fc  # type: ignore[assignment]
            return fc

        monkeypatch.setattr(emb, "_get_http_client", _get_e)
        vec = await emb.embed_text("测试向量代理恢复")
        assert vec == [0.1, 0.2, 0.3]
        assert calls_e == 2
        # Verify WinHTTP proxy auth refresh was triggered on 407/ProxyError retries (chat_text + stream + persistent 407 x2 + embed)
        assert len(refresh_calls) == 5

    asyncio.run(_run())


def test_proxy_auth_winhttp_single_flight_and_target_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    """WinHTTP proxy auth helper parses targets safely, deduplicates concurrent 407 bursts, and honors cooldown/force."""
    from app.clients import proxy_auth as pa

    pa.reset_proxy_auth_runtime_state()

    assert pa._parse_probe_target("https://ark.cn-beijing.volces.com/api/v3/responses") == (
        "ark.cn-beijing.volces.com",
        443,
        True,
    )
    assert pa._parse_probe_target("http://proxy-test.local:8080/v1") == ("proxy-test.local", 8080, False)
    assert pa._parse_probe_target("") is None

    monkeypatch.setenv("HTTPS_PROXY", "http://corp-proxy.local:8080")
    assert pa._resolve_env_proxy_hostport(True) == "corp-proxy.local:8080"
    monkeypatch.setenv("HTTPS_PROXY", "http://user:secret@corp-proxy.local:8080")
    assert pa._resolve_env_proxy_hostport(True) == ""

    sync_calls = 0

    def _fake_sync(url: str, timeout_ms: int = 5000) -> dict:
        nonlocal sync_calls
        sync_calls += 1
        time.sleep(0.03)
        return {"ok": True, "skipped": False, "status_code": 405, "proxy_mode": "automatic_proxy", "detail": "ok"}

    monkeypatch.setattr(pa, "refresh_windows_proxy_auth_sync", _fake_sync)

    async def _run() -> None:
        # 10 concurrent 407 triggers coalesce into 1 single WinHTTP probe
        results = await asyncio.gather(
            *[pa.refresh_windows_proxy_auth("https://api.example.com/v1/responses", cooldown_seconds=5.0) for _ in range(10)]
        )
        assert all(r["ok"] for r in results)
        assert sync_calls == 1

        # Immediate follow-up within cooldown reuses result without probing again
        res_cool = await pa.refresh_windows_proxy_auth("https://api.example.com/v1/responses", cooldown_seconds=5.0)
        assert res_cool["ok"] is True and res_cool["proxy_mode"] == "cooldown_reuse"
        assert sync_calls == 1

        # force=True (used by periodic keep-alive) bypasses cooldown
        res_force = await pa.refresh_windows_proxy_auth("https://api.example.com/v1/responses", force=True)
        assert res_force["ok"] is True and res_force["status_code"] == 405
        assert sync_calls == 2

    try:
        asyncio.run(_run())
    finally:
        pa.reset_proxy_auth_runtime_state()
