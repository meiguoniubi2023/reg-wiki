from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Query, Request

from app.core.auth import require_admin
from app.core.config import settings
from app.repositories.vault_repo import list_wiki_pages
from app.schemas.api import (
    CompilePlanRequest,
    CompileRequest,
    CompileRollbackRequest,
    IndexRequest,
    LintRequest,
    SaveFileRequest,
    WritebackAliasRequest,
    WritebackCommitRequest,
    WritebackDraftRequest,
)
from app.services.audit_service import extract_request_audit_context, record_admin_audit
from app.services.compile_audit_service import (
    list_compile_snapshots,
    rollback_compile_snapshot,
)
from app.services.compiler_service import compile_raw_source, plan_raw_compile
from app.services.indexer_service import build_index, load_graph
from app.services.linter_service import run_full_lint
from app.services.wiki_service import (
    delete_wiki_page,
    list_wiki_logs,
    read_vault_file,
    save_vault_file,
)
from app.services.writeback_service import (
    append_page_aliases,
    commit_query_writeback,
    draft_query_writeback,
)

router = APIRouter(tags=["Layer 2 - Wiki & Governance"])


@router.post("/compile/plan", dependencies=[Depends(require_admin)])
async def api_compile_plan(req: CompilePlanRequest) -> Dict[str, Any]:
    res = await plan_raw_compile(
        settings.vault_path,
        req.raw_path,
        custom_instruction=req.custom_instruction,
    )
    res.pop("_plan_prompt_tokens", None)
    return res


@router.post("/compile", dependencies=[Depends(require_admin)])
async def api_compile(req: CompileRequest, request: Request) -> Dict[str, Any]:
    planned_dicts = [p.model_dump() for p in req.planned_pages] if req.planned_pages is not None else None
    res = await compile_raw_source(
        settings.vault_path,
        req.raw_path,
        planned_pages=planned_dicts,
        custom_instruction=req.custom_instruction,
        compile_summary=req.compile_summary,
    )
    record_admin_audit(
        settings.vault_path,
        extract_request_audit_context(request, default_source="admin"),
        action="compile",
        status="ok",
        target=req.raw_path,
        detail=f"产出 {len(res.get('written_pages') or [])} 篇百科，失败 {len(res.get('failed_pages') or [])} 篇",
    )
    return res


@router.get("/compile/snapshots", dependencies=[Depends(require_admin)])
def api_compile_snapshots() -> Dict[str, Any]:
    return {"snapshots": list_compile_snapshots(settings.vault_path)}


@router.post("/compile/rollback", dependencies=[Depends(require_admin)])
def api_compile_rollback(req: CompileRollbackRequest, request: Request) -> Dict[str, Any]:
    res = rollback_compile_snapshot(settings.vault_path, req.compile_id)
    record_admin_audit(
        settings.vault_path,
        extract_request_audit_context(request, default_source="admin"),
        action="rollback",
        status="ok",
        target=req.compile_id,
        detail=f"回滚编译快照 {req.compile_id}",
    )
    return res


@router.post("/index", dependencies=[Depends(require_admin)])
async def api_index(req: IndexRequest) -> Dict[str, Any]:
    return await build_index(settings.vault_path, include_vectors=req.include_vectors)


@router.get("/graph")
def api_graph() -> Dict[str, Any]:
    return load_graph(settings.vault_path)


@router.post("/lint", dependencies=[Depends(require_admin)])
async def api_lint(req: LintRequest) -> Dict[str, Any]:
    return await run_full_lint(settings.vault_path, use_llm=req.use_llm)


@router.get("/wiki/pages")
def api_wiki_pages() -> Dict[str, Any]:
    pages = list_wiki_pages(settings.vault_path, include_body=False)
    compact = [{k: v for k, v in p.items() if k not in ("body", "raw_text", "meta")} for p in pages]
    return {"pages": compact}


@router.delete("/wiki/page", dependencies=[Depends(require_admin)])
def api_delete_wiki_page(request: Request, path: str = Query(...)) -> Dict[str, Any]:
    res = delete_wiki_page(settings.vault_path, path)
    record_admin_audit(
        settings.vault_path,
        extract_request_audit_context(request, default_source="admin"),
        action="delete_wiki",
        status="ok",
        target=path,
        detail="删除百科页面",
    )
    return res


@router.post("/wiki/writeback/draft", dependencies=[Depends(require_admin)])
async def api_writeback_draft(req: WritebackDraftRequest) -> Dict[str, Any]:
    return await draft_query_writeback(
        settings.vault_path,
        question=req.question,
        answer_md=req.answer_md,
        cited_paths=req.cited_paths,
        target_category=req.target_category,
        merge_target_path=req.merge_target_path,
    )


@router.post("/wiki/writeback/commit", dependencies=[Depends(require_admin)])
async def api_writeback_commit(req: WritebackCommitRequest, request: Request) -> Dict[str, Any]:
    res = await commit_query_writeback(
        settings.vault_path,
        title=req.title,
        category=req.category,
        body_md=req.body_md,
        sources=req.sources,
        aliases=req.aliases,
        subtype=req.subtype,
        merge_target_path=req.merge_target_path,
        derived_from_pages=req.derived_from_pages,
        question=req.question,
        sync_vectors=req.sync_vectors,
    )
    record_admin_audit(
        settings.vault_path,
        extract_request_audit_context(request, default_source="admin"),
        action="writeback",
        status="ok",
        target=res["path"],
        detail=f"{res['action']}：{res['title']}（快照 {res['snapshot_id']}，来源 {len(res['sources'])} 份）",
    )
    return res


@router.post("/wiki/writeback/alias", dependencies=[Depends(require_admin)])
def api_writeback_alias(req: WritebackAliasRequest, request: Request) -> Dict[str, Any]:
    res = append_page_aliases(
        settings.vault_path,
        page_path=req.page_path,
        new_aliases=req.aliases,
    )
    if res.get("saved"):
        record_admin_audit(
            settings.vault_path,
            extract_request_audit_context(request, default_source="admin"),
            action="writeback_alias",
            status="ok",
            target=res["path"],
            detail=f"补充口语别名：{', '.join(res.get('added_aliases') or [])}",
        )
    return res


@router.get("/wiki/logs")
def api_wiki_logs() -> Dict[str, Any]:
    return {"logs": list_wiki_logs(settings.vault_path)}


@router.get("/file")
def api_read_file(path: str = Query(...)) -> Dict[str, Any]:
    return read_vault_file(settings.vault_path, path)


@router.put("/file", dependencies=[Depends(require_admin)])
def api_save_file(req: SaveFileRequest) -> Dict[str, Any]:
    return save_vault_file(settings.vault_path, req.path, req.content)
