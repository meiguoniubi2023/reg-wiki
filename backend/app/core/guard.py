from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime
import json
from pathlib import Path
import threading
import time
from typing import Any, Awaitable, Callable, Deque, Dict, Optional, Tuple

from fastapi import Request

from app.core.config import settings
from app.core.exceptions import BadRequestError, RateLimitError

_STATE_LOCK = threading.Lock()
_IP_QUERY_TIMESTAMPS: Dict[str, Deque[float]] = {}
_ACTIVE_LLM_QUERIES = 0
_CONCURRENCY_WAITERS: Deque[Tuple[asyncio.AbstractEventLoop, asyncio.Future]] = deque()
DEFAULT_CONCURRENCY_QUEUE_TIMEOUT_SEC = 15.0


def reset_runtime_guard_state() -> None:
    """Reset in-memory sliding windows, queue waiters & concurrency counter (for automated tests)."""
    global _ACTIVE_LLM_QUERIES
    with _STATE_LOCK:
        _IP_QUERY_TIMESTAMPS.clear()
        _ACTIVE_LLM_QUERIES = 0
        while _CONCURRENCY_WAITERS:
            _loop, fut = _CONCURRENCY_WAITERS.popleft()
            try:
                if not fut.done() and not _loop.is_closed():
                    _loop.call_soon_threadsafe(fut.cancel)
            except Exception:
                pass


def extract_client_ip(request: Request) -> str:
    xff = (request.headers.get("x-forwarded-for") or "").strip()
    if xff:
        first = xff.split(",")[0].strip()
        if first:
            return first
    xri = (request.headers.get("x-real-ip") or "").strip()
    if xri:
        return xri
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def validate_question_length(question: str) -> None:
    limit = int(settings.max_question_chars or 0)
    if limit > 0 and len(question) > limit:
        raise BadRequestError(
            f"提问内容过长（当前 {len(question)} 字，上限 {limit} 字），请精简问题后再试。"
        )


def check_and_consume_query_rate_limit(client_ip: str) -> None:
    """Per-IP sliding window rate limiter (minute + hour). Only called on non-cached LLM queries."""
    per_min = int(settings.rate_limit_query_per_min or 0)
    per_hour = int(settings.rate_limit_query_per_hour or 0)
    if per_min <= 0 and per_hour <= 0:
        return

    now = time.monotonic()
    with _STATE_LOCK:
        dq = _IP_QUERY_TIMESTAMPS.get(client_ip)
        if dq is None:
            dq = deque()
            _IP_QUERY_TIMESTAMPS[client_ip] = dq

        # Evict entries older than 1 hour
        while dq and (now - dq[0]) >= 3600.0:
            dq.popleft()

        if per_min > 0:
            recent_min = [t for t in dq if (now - t) < 60.0]
            if len(recent_min) >= per_min:
                wait_sec = max(1, int(60.0 - (now - recent_min[0])) + 1)
                raise RateLimitError(
                    f"提问过于频繁（每分钟上限 {per_min} 次），请 {wait_sec} 秒后再试。"
                )

        if per_hour > 0 and len(dq) >= per_hour:
            wait_min = max(1, int((3600.0 - (now - dq[0])) / 60.0) + 1)
            raise RateLimitError(
                f"当前小时提问次数已达上限（每小时上限 {per_hour} 次），请约 {wait_min} 分钟后再试。"
            )

        dq.append(now)

        # Prevent unbounded IP dict growth under random spoofed headers
        if len(_IP_QUERY_TIMESTAMPS) > 2048:
            stale_ips = [ip for ip, q in _IP_QUERY_TIMESTAMPS.items() if not q or (now - q[-1]) >= 3600.0]
            for ip in stale_ips[:512]:
                _IP_QUERY_TIMESTAMPS.pop(ip, None)


def acquire_llm_concurrency_slot() -> None:
    """Immediate global concurrency guard (non-blocking; used by sync endpoints & direct tests)."""
    global _ACTIVE_LLM_QUERIES
    limit = int(settings.max_concurrent_llm_queries or 0)
    with _STATE_LOCK:
        if limit > 0 and _ACTIVE_LLM_QUERIES >= limit:
            raise RateLimitError(
                f"当前同时咨询人数较多（并发上限 {limit}），请稍候几秒后重试。"
            )
        _ACTIVE_LLM_QUERIES += 1


def reserve_llm_concurrency_slot() -> Optional[Tuple[Tuple[asyncio.AbstractEventLoop, asyncio.Future], int]]:
    """Try to acquire an LLM slot immediately; if full, enqueue a FIFO waiter and return (waiter, queue_pos).

    Must be called from an active asyncio event loop. Returns None when a slot was acquired immediately.
    """
    global _ACTIVE_LLM_QUERIES
    loop = asyncio.get_running_loop()

    with _STATE_LOCK:
        limit = int(settings.max_concurrent_llm_queries or 0)
        if limit <= 0 or (_ACTIVE_LLM_QUERIES < limit and not _CONCURRENCY_WAITERS):
            _ACTIVE_LLM_QUERIES += 1
            return None

        while _CONCURRENCY_WAITERS and (
            _CONCURRENCY_WAITERS[0][0].is_closed() or _CONCURRENCY_WAITERS[0][1].done()
        ):
            _CONCURRENCY_WAITERS.popleft()

        if _ACTIVE_LLM_QUERIES < limit and not _CONCURRENCY_WAITERS:
            _ACTIVE_LLM_QUERIES += 1
            return None

        max_queue = max(limit * 4, 24)
        if len(_CONCURRENCY_WAITERS) >= max_queue:
            raise RateLimitError(
                f"当前同时咨询人数较多（并发上限 {limit}，排队已满），请稍候几秒后重试。"
            )

        fut: asyncio.Future = loop.create_future()
        waiter = (loop, fut)
        _CONCURRENCY_WAITERS.append(waiter)
        return waiter, len(_CONCURRENCY_WAITERS)


async def wait_for_llm_concurrency_slot(
    waiter: Tuple[asyncio.AbstractEventLoop, asyncio.Future],
    timeout_sec: float = DEFAULT_CONCURRENCY_QUEUE_TIMEOUT_SEC,
) -> None:
    """Await a previously reserved FIFO queue waiter, cleaning up safely on timeout or client cancellation."""
    _loop, fut = waiter
    limit = int(settings.max_concurrent_llm_queries or 0)
    try:
        await asyncio.wait_for(fut, timeout=max(0.05, float(timeout_sec)))
    except BaseException as exc:
        transfer_back = False
        with _STATE_LOCK:
            try:
                _CONCURRENCY_WAITERS.remove(waiter)
            except ValueError:
                pass
            if fut.done() and not fut.cancelled() and fut.exception() is None and fut.result() is True:
                transfer_back = True
        if transfer_back:
            release_llm_concurrency_slot()
        if isinstance(exc, asyncio.TimeoutError):
            raise RateLimitError(
                f"当前同时咨询人数较多（并发上限 {limit}，排队等待已超过 {int(max(1, round(timeout_sec)))} 秒），请稍候几秒后重试。"
            )
        raise


async def acquire_llm_concurrency_slot_async(
    timeout_sec: float = DEFAULT_CONCURRENCY_QUEUE_TIMEOUT_SEC,
    on_queued: Optional[Callable[[int], Awaitable[None]]] = None,
) -> bool:
    """Graceful FIFO queued concurrency slot for high-concurrency front-end search.

    Returns True if the request had to wait in queue, False if acquired immediately.
    Honors live runtime updates to settings.max_concurrent_llm_queries without restart.
    """
    reserved = reserve_llm_concurrency_slot()
    if reserved is None:
        return False
    waiter, queue_pos = reserved
    if on_queued is not None:
        try:
            await on_queued(queue_pos)
        except BaseException:
            _loop, fut = waiter
            transfer_back = False
            with _STATE_LOCK:
                try:
                    _CONCURRENCY_WAITERS.remove(waiter)
                except ValueError:
                    pass
                if fut.done() and not fut.cancelled() and fut.exception() is None and fut.result() is True:
                    transfer_back = True
            if transfer_back:
                release_llm_concurrency_slot()
            raise
    await wait_for_llm_concurrency_slot(waiter, timeout_sec=timeout_sec)
    return True


def release_llm_concurrency_slot() -> None:
    global _ACTIVE_LLM_QUERIES
    wake_target: Optional[Tuple[asyncio.AbstractEventLoop, asyncio.Future]] = None
    with _STATE_LOCK:
        limit = int(settings.max_concurrent_llm_queries or 0)
        while _CONCURRENCY_WAITERS:
            w_loop, w_fut = _CONCURRENCY_WAITERS[0]
            if w_loop.is_closed() or w_fut.done():
                _CONCURRENCY_WAITERS.popleft()
                continue
            if limit <= 0 or _ACTIVE_LLM_QUERIES <= limit:
                _CONCURRENCY_WAITERS.popleft()
                wake_target = (w_loop, w_fut)
                break
            break
        if wake_target is None:
            _ACTIVE_LLM_QUERIES = max(0, _ACTIVE_LLM_QUERIES - 1)

    if wake_target is not None:
        w_loop, w_fut = wake_target

        def _resolve() -> None:
            if not w_fut.done():
                w_fut.set_result(True)
            else:
                release_llm_concurrency_slot()

        try:
            w_loop.call_soon_threadsafe(_resolve)
        except RuntimeError:
            release_llm_concurrency_slot()


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _usage_file(vault_root: Path) -> Path:
    return vault_root / ".index" / "usage_daily.json"


def _load_daily_ledger_unlocked(vault_root: Path) -> Dict[str, Any]:
    today = _today_str()
    p = _usage_file(vault_root)
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("date") == today:
                data.setdefault("calls", 0)
                data.setdefault("estimated_tokens", 0)
                data.setdefault("by_category", {})
                return data
        except Exception:
            pass
    return {
        "date": today,
        "calls": 0,
        "estimated_tokens": 0,
        "by_category": {},
    }


def _save_daily_ledger_unlocked(vault_root: Path, ledger: Dict[str, Any]) -> None:
    p = _usage_file(vault_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def check_daily_budget(vault_root: Path) -> None:
    """Site-wide daily LLM call count & token budget circuit breaker."""
    call_limit = int(settings.daily_llm_call_limit or 0)
    token_limit = int(settings.daily_token_budget or 0)
    if call_limit <= 0 and token_limit <= 0:
        return

    with _STATE_LOCK:
        ledger = _load_daily_ledger_unlocked(vault_root)
        calls = int(ledger.get("calls", 0))
        tokens = int(ledger.get("estimated_tokens", 0))

    if call_limit > 0 and calls >= call_limit:
        raise RateLimitError(
            f"今日全站模型调用次数已达上限（{calls}/{call_limit} 次），已触发成本保护熔断；"
            "已缓存热点问题与原文浏览不受影响，如需扩容请联系管理员在「系统与模型配置」调整。"
        )
    if token_limit > 0 and tokens >= token_limit:
        raise RateLimitError(
            f"今日全站模型 Token 预算已达上限（{tokens:,}/{token_limit:,}），已触发成本保护熔断；"
            "已缓存热点问题与原文浏览不受影响，如需扩容请联系管理员在「系统与模型配置」调整。"
        )


def record_llm_usage(vault_root: Path, estimated_tokens: int, category: str = "query") -> None:
    tokens_add = max(0, int(estimated_tokens))
    with _STATE_LOCK:
        ledger = _load_daily_ledger_unlocked(vault_root)
        ledger["calls"] = int(ledger.get("calls", 0)) + 1
        ledger["estimated_tokens"] = int(ledger.get("estimated_tokens", 0)) + tokens_add
        by_cat = ledger.get("by_category") or {}
        by_cat[category] = int(by_cat.get(category, 0)) + 1
        ledger["by_category"] = by_cat
        try:
            _save_daily_ledger_unlocked(vault_root, ledger)
        except Exception:
            pass


def get_daily_usage_snapshot(vault_root: Path) -> Dict[str, Any]:
    with _STATE_LOCK:
        ledger = _load_daily_ledger_unlocked(vault_root)
        active = _ACTIVE_LLM_QUERIES
        queued = sum(1 for lp, ft in _CONCURRENCY_WAITERS if not lp.is_closed() and not ft.done())

    calls = int(ledger.get("calls", 0))
    tokens = int(ledger.get("estimated_tokens", 0))
    call_limit = int(settings.daily_llm_call_limit or 0)
    token_limit = int(settings.daily_token_budget or 0)
    circuit_open = (
        (call_limit > 0 and calls >= call_limit)
        or (token_limit > 0 and tokens >= token_limit)
    )
    return {
        "date": ledger.get("date", _today_str()),
        "calls": calls,
        "call_limit": call_limit,
        "estimated_tokens": tokens,
        "token_limit": token_limit,
        "by_category": dict(ledger.get("by_category") or {}),
        "active_concurrency": active,
        "queued_concurrency": queued,
        "concurrency_limit": int(settings.max_concurrent_llm_queries or 0),
        "circuit_open": circuit_open,
    }
