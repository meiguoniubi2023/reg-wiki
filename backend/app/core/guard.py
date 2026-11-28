from __future__ import annotations

from collections import deque
from datetime import datetime
import json
from pathlib import Path
import threading
import time
from typing import Any, Deque, Dict

from fastapi import Request

from app.core.config import settings
from app.core.exceptions import BadRequestError, RateLimitError

_STATE_LOCK = threading.Lock()
_IP_QUERY_TIMESTAMPS: Dict[str, Deque[float]] = {}
_ACTIVE_LLM_QUERIES = 0


def reset_runtime_guard_state() -> None:
    """Reset in-memory sliding windows & concurrency counter (for automated tests)."""
    global _ACTIVE_LLM_QUERIES
    with _STATE_LOCK:
        _IP_QUERY_TIMESTAMPS.clear()
        _ACTIVE_LLM_QUERIES = 0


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
    """Global concurrency guard to protect upstream LLM gateway during traffic spikes."""
    global _ACTIVE_LLM_QUERIES
    limit = int(settings.max_concurrent_llm_queries or 0)
    with _STATE_LOCK:
        if limit > 0 and _ACTIVE_LLM_QUERIES >= limit:
            raise RateLimitError(
                f"当前同时咨询人数较多（并发上限 {limit}），请稍候几秒后重试。"
            )
        _ACTIVE_LLM_QUERIES += 1


def release_llm_concurrency_slot() -> None:
    global _ACTIVE_LLM_QUERIES
    with _STATE_LOCK:
        _ACTIVE_LLM_QUERIES = max(0, _ACTIVE_LLM_QUERIES - 1)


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
        "concurrency_limit": int(settings.max_concurrent_llm_queries or 0),
        "circuit_open": circuit_open,
    }
