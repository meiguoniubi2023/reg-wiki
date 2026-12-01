from __future__ import annotations

import json
from typing import Any, AsyncIterator, Dict

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.core.config import settings
from app.core.exceptions import BadRequestError
from app.core.guard import (
    acquire_llm_concurrency_slot,
    check_and_consume_query_rate_limit,
    check_daily_budget,
    extract_client_ip,
    release_llm_concurrency_slot,
    validate_question_length,
)
from app.schemas.api import QueryRequest
from app.services.query_service import answer_query, is_query_cached, stream_answer_query

router = APIRouter(tags=["Query & Retrieval"])


@router.post("/query")
async def api_query(req: QueryRequest, request: Request) -> Dict[str, Any]:
    q = req.question.strip()
    if not q:
        raise BadRequestError("提问不能为空")
    validate_question_length(q)
    return await answer_query(
        vault_root=settings.vault_path,
        question=q,
        include_repealed=req.include_repealed,
        token_budget=req.token_budget,
        client_ip=extract_client_ip(request),
        bilingual=req.bilingual,
    )


def _format_sse(event_name: str, payload: Dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post("/query/stream")
async def api_query_stream(req: QueryRequest, request: Request) -> StreamingResponse:
    q = req.question.strip()
    if not q:
        raise BadRequestError("提问不能为空")
    validate_question_length(q)

    # 命中 10 分钟热点缓存的提问 0 Token 消耗，不扣限流与每日额度；未命中则在流开启前校验以便返回标准 HTTP 429
    acquired_slot = False
    if not is_query_cached(settings.vault_path, q, req.include_repealed, req.token_budget, req.bilingual):
        check_daily_budget(settings.vault_path)
        check_and_consume_query_rate_limit(extract_client_ip(request))
        acquire_llm_concurrency_slot()
        acquired_slot = True

    async def _gen() -> AsyncIterator[str]:
        try:
            async for evt_name, data in stream_answer_query(
                vault_root=settings.vault_path,
                question=q,
                include_repealed=req.include_repealed,
                token_budget=req.token_budget,
                bilingual=req.bilingual,
            ):
                yield _format_sse(evt_name, data)
        except Exception as exc:
            yield _format_sse("error", {"detail": str(exc)})
        finally:
            if acquired_slot:
                release_llm_concurrency_slot()

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
