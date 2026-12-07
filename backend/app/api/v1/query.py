from __future__ import annotations

import asyncio
import json
import time
from typing import Any, AsyncIterator, Dict

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.core.config import settings
from app.core.exceptions import BadRequestError, RateLimitError
from app.core.guard import (
    check_and_consume_query_rate_limit,
    check_daily_budget,
    extract_client_ip,
    validate_question_length,
)
from app.repositories.vault_repo import estimate_tokens
from app.schemas.api import QueryFeedbackRequest, QueryRequest
from app.services.audit_service import (
    extract_request_audit_context,
    record_feedback_audit,
    record_query_audit,
)
from app.services.query_service import (
    answer_query,
    has_inflight_query,
    is_nonsense_query_blocked,
    is_query_cached,
    stream_answer_query,
)

router = APIRouter(tags=["Query & Retrieval"])


def _estimate_query_audit_tokens(payload: Dict[str, Any], bilingual: bool) -> int:
    if payload.get("cached"):
        return 0
    used = int(payload.get("used_tokens") or 0)
    ans = str(payload.get("answer") or "")
    ans_en = str(payload.get("answer_en") or "")
    if used == 0 and not (payload.get("retrieved_pages") or payload.get("cited_pages")):
        return 0
    if not bilingual:
        return used + estimate_tokens(ans) + 600
    if str(payload.get("bilingual_mode") or "") == "parallel":
        return 2 * used + estimate_tokens(ans) + estimate_tokens(ans_en) + 900
    return used + 2 * estimate_tokens(ans) + estimate_tokens(ans_en) + 900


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
        await asyncio.to_thread(
            record_query_audit,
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
        await asyncio.to_thread(
            record_query_audit,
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
        await asyncio.to_thread(
            record_query_audit,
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

    await asyncio.to_thread(_record_done_query_audit, ctx, req, q, "sync", res, (time.perf_counter() - t0) * 1000)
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
        await asyncio.to_thread(
            record_query_audit,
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

    # 命中热点缓存、0 Token 无意义拦截或 Single-Flight 同题合并均不扣每日预算与限流额度；
    # 并发槽位改为在流内柔和 FIFO 排队（排队期间实时下发 status 提示，取消即退队），不再动辄直接 429
    if (
        (not is_nonsense_query_blocked(q))
        and (not is_query_cached(settings.vault_path, q, req.include_repealed, req.token_budget, req.bilingual))
        and (not has_inflight_query(settings.vault_path, q, req.include_repealed, req.token_budget, req.bilingual))
    ):
        try:
            await asyncio.to_thread(check_daily_budget, settings.vault_path)
            check_and_consume_query_rate_limit(extract_client_ip(request))
        except RateLimitError as exc:
            await asyncio.to_thread(
                record_query_audit,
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
        rate_limited_err = ""
        try:
            async for evt_name, data in stream_answer_query(
                vault_root=settings.vault_path,
                question=q,
                include_repealed=req.include_repealed,
                token_budget=req.token_budget,
                bilingual=req.bilingual,
                manage_concurrency_slot=True,
            ):
                if evt_name == "done" and isinstance(data, dict):
                    done_payload = data
                yield _format_sse(evt_name, data)
        except RateLimitError as exc:
            rate_limited_err = exc.message
            yield _format_sse("error", {"detail": exc.message})
        except Exception as exc:
            stream_err = str(exc)
            yield _format_sse("error", {"detail": stream_err})
        finally:
            elapsed_ms = (time.perf_counter() - t0) * 1000
            if done_payload is not None:
                await asyncio.to_thread(_record_done_query_audit, ctx, req, q, "stream", done_payload, elapsed_ms)
            elif rate_limited_err:
                await asyncio.to_thread(
                    record_query_audit,
                    settings.vault_path,
                    ctx,
                    question=q,
                    bilingual=req.bilingual,
                    include_repealed=req.include_repealed,
                    mode="stream",
                    status="rate_limited",
                    total_ms=elapsed_ms,
                    error_msg=rate_limited_err,
                )
            elif stream_err:
                await asyncio.to_thread(
                    record_query_audit,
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
                await asyncio.to_thread(
                    record_query_audit,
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


@router.post("/query/feedback")
async def api_query_feedback(req: QueryFeedbackRequest, request: Request) -> Dict[str, Any]:
    """Public endpoint: record end-user 👍/👎 answer quality feedback & correction notes for admin gap board."""
    q = req.question.strip()
    if not q:
        raise BadRequestError("反馈对应的提问不能为空")
    ctx = extract_request_audit_context(request)
    rec = await asyncio.to_thread(
        record_feedback_audit,
        settings.vault_path,
        ctx,
        rating=req.rating,
        question=q,
        answer_preview=req.answer_preview,
        cited_titles=req.cited_titles,
        bilingual=req.bilingual,
        reason_tag=req.reason_tag,
        comment=req.comment,
    )
    return {
        "ok": True,
        "feedback_id": str(rec.get("req_id") or "") if rec else "",
        "rating": req.rating,
    }
