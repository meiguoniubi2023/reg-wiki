from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Query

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
)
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
async def api_compile(req: CompileRequest) -> Dict[str, Any]:
    planned_dicts = [p.model_dump() for p in req.planned_pages] if req.planned_pages is not None else None
    return await compile_raw_source(
        settings.vault_path,
        req.raw_path,
        planned_pages=planned_dicts,
        custom_instruction=req.custom_instruction,
        compile_summary=req.compile_summary,
    )


@router.get("/compile/snapshots", dependencies=[Depends(require_admin)])
def api_compile_snapshots() -> Dict[str, Any]:
    return {"snapshots": list_compile_snapshots(settings.vault_path)}


@router.post("/compile/rollback", dependencies=[Depends(require_admin)])
def api_compile_rollback(req: CompileRollbackRequest) -> Dict[str, Any]:
    return rollback_compile_snapshot(settings.vault_path, req.compile_id)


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
    pages = list_wiki_pages(settings.vault_path)
    compact = [{k: v for k, v in p.items() if k not in ("body", "raw_text", "meta")} for p in pages]
    return {"pages": compact}


@router.delete("/wiki/page", dependencies=[Depends(require_admin)])
def api_delete_wiki_page(path: str = Query(...)) -> Dict[str, Any]:
    return delete_wiki_page(settings.vault_path, path)


@router.get("/wiki/logs")
def api_wiki_logs() -> Dict[str, Any]:
    return {"logs": list_wiki_logs(settings.vault_path)}


@router.get("/file")
def api_read_file(path: str = Query(...)) -> Dict[str, Any]:
    return read_vault_file(settings.vault_path, path)


@router.put("/file", dependencies=[Depends(require_admin)])
def api_save_file(req: SaveFileRequest) -> Dict[str, Any]:
    return save_vault_file(settings.vault_path, req.path, req.content)
