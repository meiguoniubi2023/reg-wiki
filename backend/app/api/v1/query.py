from __future__ import annotations

import json
import time
from typing import Any, AsyncIterator, Dict

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.core.config import settings
from app.core.exceptions import BadRequestError, RateLimitError
from app.core.guard import (
    acquire_llm_concurrency_slot,
    check_and_consume_query_rate_limit,
    check_daily_budget,
    extract_client_ip,
    release_llm_concurrency_slot,
    validate_question_length,
)
from app.repositories.vault_repo import estimate_tokens
from app.schemas.api import QueryRequest
from app.services.audit_service import extract_request_audit_context, record_query_audit
from app.services.query_service import answer_query, is_query_cached, stream_answer_query

router = APIRouter(tags=["Query & Retrieval"])


def _estimate_query_audit_tokens(payload: Dict[str, Any], bilingual: bool) -> int:
    if payload.get("cached"):
        return 0
    used = int(payload.get("used_tokens") or 0)
    ans = str(payload.get("answer") or "")
    ans_en = str(payload.get("answer_en") or "")
    if used == 0 and not (payload.get("retrieved_pages") or payload.get("cited_pages")):
        return 0
    return used + estimate_tokens(ans) + (estimate_tokens(ans) + estimate_tokens(ans_en) if bilingual else 0) + (900 if bilingual else 600)


def _record_done_query_audit(
    ctx: Dict[str, str],
    req: QueryRequest,
    q: str,
    mode: str,
    payload: Dict[str, Any],
    fallback_ms: float,
) -> None:
    cited_pages = payload.get("cited_pages") or []
    retrieved_pages = payload.get("retrieved_pages") or []
    raw_hits = (payload.get("raw_drilldown") or {}).get("hits") or []
    is_empty = (not cited_pages) and (not retrieved_pages) and (not raw_hits)
    timings = payload.get("timings") or {}
    total_ms = float(timings.get("total_ms") or fallback_ms)
    record_query_audit(
        settings.vault_path,
        ctx,
        question=q,
        bilingual=req.bilingual,
        include_repealed=req.include_repealed,
        mode=mode,
        status="empty_hit" if is_empty else "ok",
        cached=bool(payload.get("cached")),
        cited_titles=[str(p.get("title") or "") for p in cited_pages if p.get("title")],
        raw_hit_count=len(raw_hits),
        total_ms=total_ms,
        est_tokens=_estimate_query_audit_tokens(payload, req.bilingual),
        answer_preview=str(payload.get("answer") or ""),
    )


@router.post("/query")
async def api_query(req: QueryRequest, request: Request) -> Dict[str, Any]:
    q = req.question.strip()
    ctx = extract_request_audit_context(request)
    t0 = time.perf_counter()
    if not q:
        raise BadRequestError("提问不能为空")
    try:
        validate_question_length(q)
        res = await answer_query(
            vault_root=settings.vault_path,
            question=q,
            include_repealed=req.include_repealed,
            token_budget=req.token_budget,
            client_ip=extract_client_ip(request),
            bilingual=req.bilingual,
        )
    except BadRequestError as exc:
        record_query_audit(
            settings.vault_path,
            ctx,
            question=q,
            bilingual=req.bilingual,
            include_repealed=req.include_repealed,
            mode="sync",
            status="rejected",
            total_ms=(time.perf_counter() - t0) * 1000,
            error_msg=exc.message,
        )
        raise
    except RateLimitError as exc:
        record_query_audit(
            settings.vault_path,
            ctx,
            question=q,
            bilingual=req.bilingual,
            include_repealed=req.include_repealed,
            mode="sync",
            status="rate_limited",
            total_ms=(time.perf_counter() - t0) * 1000,
            error_msg=exc.message,
        )
        raise
    except Exception as exc:
        record_query_audit(
            settings.vault_path,
            ctx,
            question=q,
            bilingual=req.bilingual,
            include_repealed=req.include_repealed,
            mode="sync",
            status="error",
            total_ms=(time.perf_counter() - t0) * 1000,
            error_msg=str(exc),
        )
        raise

    _record_done_query_audit(ctx, req, q, "sync", res, (time.perf_counter() - t0) * 1000)
    return res


def _format_sse(event_name: str, payload: Dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post("/query/stream")
async def api_query_stream(req: QueryRequest, request: Request) -> StreamingResponse:
    q = req.question.strip()
    ctx = extract_request_audit_context(request)
    t0 = time.perf_counter()
    if not q:
        raise BadRequestError("提问不能为空")
    try:
        validate_question_length(q)
    except BadRequestError as exc:
        record_query_audit(
            settings.vault_path,
            ctx,
            question=q,
            bilingual=req.bilingual,
            include_repealed=req.include_repealed,
            mode="stream",
            status="rejected",
            total_ms=(time.perf_counter() - t0) * 1000,
            error_msg=exc.message,
        )
        raise

    # 命中 10 分钟热点缓存的提问 0 Token 消耗，不扣限流与每日额度；未命中则在流开启前校验以便返回标准 HTTP 429
    acquired_slot = False
    if not is_query_cached(settings.vault_path, q, req.include_repealed, req.token_budget, req.bilingual):
        try:
            check_daily_budget(settings.vault_path)
            check_and_consume_query_rate_limit(extract_client_ip(request))
            acquire_llm_concurrency_slot()
            acquired_slot = True
        except RateLimitError as exc:
            record_query_audit(
                settings.vault_path,
                ctx,
                question=q,
                bilingual=req.bilingual,
                include_repealed=req.include_repealed,
                mode="stream",
                status="rate_limited",
                total_ms=(time.perf_counter() - t0) * 1000,
                error_msg=exc.message,
            )
            raise

    async def _gen() -> AsyncIterator[str]:
        done_payload: Dict[str, Any] | None = None
        stream_err = ""
        try:
            async for evt_name, data in stream_answer_query(
                vault_root=settings.vault_path,
                question=q,
                include_repealed=req.include_repealed,
                token_budget=req.token_budget,
                bilingual=req.bilingual,
            ):
                if evt_name == "done" and isinstance(data, dict):
                    done_payload = data
                yield _format_sse(evt_name, data)
        except Exception as exc:
            stream_err = str(exc)
            yield _format_sse("error", {"detail": stream_err})
        finally:
            if acquired_slot:
                release_llm_concurrency_slot()
            elapsed_ms = (time.perf_counter() - t0) * 1000
            if done_payload is not None:
                _record_done_query_audit(ctx, req, q, "stream", done_payload, elapsed_ms)
            elif stream_err:
                record_query_audit(
                    settings.vault_path,
                    ctx,
                    question=q,
                    bilingual=req.bilingual,
                    include_repealed=req.include_repealed,
                    mode="stream",
                    status="error",
                    total_ms=elapsed_ms,
                    error_msg=stream_err,
                )
            else:
                record_query_audit(
                    settings.vault_path,
                    ctx,
                    question=q,
                    bilingual=req.bilingual,
                    include_repealed=req.include_repealed,
                    mode="stream",
                    status="aborted",
                    total_ms=elapsed_ms,
                )

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
