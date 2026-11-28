from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Query

from app.core.auth import require_admin
from app.core.config import settings
from app.repositories.vault_repo import list_wiki_pages
from app.schemas.api import CompileRequest, IndexRequest, LintRequest, SaveFileRequest
from app.services.compiler_service import compile_raw_source
from app.services.indexer_service import build_index, load_graph
from app.services.linter_service import run_full_lint
from app.services.wiki_service import (
    delete_wiki_page,
    list_wiki_logs,
    read_vault_file,
    save_vault_file,
)

router = APIRouter(tags=["Layer 2 - Wiki & Governance"])


@router.post("/compile", dependencies=[Depends(require_admin)])
async def api_compile(req: CompileRequest) -> Dict[str, Any]:
    return await compile_raw_source(settings.vault_path, req.raw_path)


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
