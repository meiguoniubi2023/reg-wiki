from __future__ import annotations

import hashlib
import json
import logging
import secrets
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse

from app.core.auth import require_admin
from app.core.config import settings
from app.core.exceptions import BadRequestError, UnauthorizedError
from app.schemas.api import RawDownloadTicketRequest
from app.repositories.vault_repo import list_raw_sources
from app.services.audit_service import (
    extract_request_audit_context,
    record_admin_audit,
    record_download_audit,
)
from app.services.changelog_service import (
    record_delete_raw_changelog,
    record_ingest_batch_changelog,
)
from app.services.ingest_service import ingest_file_bytes
from app.services.raw_service import (
    delete_raw_source,
    get_raw_detail,
    list_raw_catalog,
    resolve_raw_download_file,
    search_raw_verbatim,
)
from app.services.version_service import apply_raw_supersede, detect_supersede_candidates

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Layer 1 - Raw Sources"])


@router.get("/raw")
def api_list_raw(include_superseded: bool = Query(False)) -> Dict[str, Any]:
    return {"items": list_raw_catalog(settings.vault_path, include_superseded=include_superseded)}


@router.get("/raw/detail")
def api_raw_detail(path: str = Query(...)) -> Dict[str, Any]:
    return get_raw_detail(settings.vault_path, path)


@router.get("/raw/search")
def api_raw_search(
    q: str = Query(..., min_length=1),
    limit: int = Query(50, ge=1, le=200),
    include_superseded: bool = Query(False),
) -> Dict[str, Any]:
    return search_raw_verbatim(
        settings.vault_path,
        q,
        limit=limit,
        include_superseded=include_superseded,
    )


@router.post("/raw/detect-version", dependencies=[Depends(require_admin)])
async def api_detect_raw_version(files: List[UploadFile] = File(...)) -> Dict[str, Any]:
    """Pre-upload zero-LLM detector recommending older active versions to supersede."""
    detections: List[Dict[str, Any]] = []
    for f in files[:50]:
        fname = f.filename or "upload.txt"
        content = await f.read()
        detections.append(detect_supersede_candidates(settings.vault_path, fname, content))
    return {"detections": detections}


@router.delete("/raw", dependencies=[Depends(require_admin)])
def api_delete_raw(
    request: Request,
    path: str = Query(...),
    cleanup_exclusive_wiki: bool = Query(False),
) -> Dict[str, Any]:
    existing_raws = list_raw_sources(settings.vault_path, include_superseded=True)
    matched_raw = next((r for r in existing_raws if r.get("raw_path") == path), None)
    orig_fname = str((matched_raw or {}).get("original_filename") or path)

    res = delete_raw_source(settings.vault_path, path, cleanup_exclusive_wiki=cleanup_exclusive_wiki)
    ctx = extract_request_audit_context(request, default_source="admin")
    record_admin_audit(
        settings.vault_path,
        ctx,
        action="delete_raw",
        status="ok",
        target=path,
        detail=f"cleanup_exclusive_wiki={cleanup_exclusive_wiki}",
    )
    try:
        record_delete_raw_changelog(
            settings.vault_path,
            operator=ctx.get("user_label") or "管理员",
            filename=orig_fname,
            raw_path=path,
        )
    except Exception:
        pass
    return res


@router.post("/ingest", dependencies=[Depends(require_admin)])
async def api_ingest(
    request: Request,
    files: List[UploadFile] = File(...),
    replace_map: Optional[str] = Form(default=None),
) -> Dict[str, Any]:
    max_batch = int(settings.max_upload_batch or 0)
    if max_batch > 0 and len(files) > max_batch:
        raise BadRequestError(
            f"单次最多同时上传 {max_batch} 份文件，本次选择了 {len(files)} 份，请分批上传。"
        )

    parsed_replace_map: Dict[str, str] = {}
    if replace_map:
        try:
            raw_map = json.loads(replace_map)
            if isinstance(raw_map, dict):
                parsed_replace_map = {
                    str(k): str(v).strip()
                    for k, v in raw_map.items()
                    if str(k).strip() and str(v or "").strip()
                }
        except Exception:
            raise BadRequestError("replace_map 参数不是合法的 JSON 对象。")

    max_file_mb = int(settings.max_upload_file_mb or 0)
    max_file_bytes = max_file_mb * 1024 * 1024 if max_file_mb > 0 else 0

    all_raws = list_raw_sources(settings.vault_path, include_superseded=True)
    active_raws = [r for r in all_raws if r.get("version_status") != "superseded"]
    active_paths = {r["raw_path"] for r in active_raws}
    existing_hashes = {
        str((r.get("meta") or {}).get("sha256") or "")
        for r in all_raws
        if (r.get("meta") or {}).get("sha256")
    }
    current_active_count = len(active_raws)

    staged: List[tuple[str, bytes, str]] = []
    net_new_hashes: set[str] = set()
    for f in files:
        fname = f.filename or "upload.txt"
        content = await f.read()
        if max_file_bytes > 0 and len(content) > max_file_bytes:
            size_mb = round(len(content) / (1024 * 1024), 1)
            raise BadRequestError(
                f"文件「{fname}」体积为 {size_mb} MB，超出单文件上限（{max_file_mb} MB）。"
            )
        digest = hashlib.sha256(content).hexdigest()
        staged.append((fname, content, digest))
        replace_target = parsed_replace_map.get(fname, "")
        # 替换已有现行文件（净增量=0）或完全相同 SHA256 去重文件不占用新配额
        if digest not in existing_hashes and replace_target not in active_paths:
            net_new_hashes.add(digest)

    max_docs = int(settings.max_raw_docs or 0)
    if max_docs > 0 and (current_active_count + len(net_new_hashes)) > max_docs:
        remaining = max(0, max_docs - current_active_count)
        raise BadRequestError(
            f"原始文档总数量超出上限：当前现行文档 {current_active_count}/{max_docs} 份，剩余额度 {remaining} 份，"
            f"本次新增 {len(net_new_hashes)} 份（替代旧版或去重文件不占新配额）。请先清理旧文件或在「系统与模型配置」调整上限。"
        )

    audit_ctx = extract_request_audit_context(request, default_source="admin")
    uploader_name = audit_ctx.get("user_label") or ""
    active_by_path = {r["raw_path"]: r for r in active_raws}

    results = []
    changelog_batch_items: List[Dict[str, Any]] = []
    for fname, content, _digest in staged:
        created_raw_rel = ""
        created_ext_rel = ""
        try:
            replace_target = parsed_replace_map.get(fname, "")
            if replace_target:
                old_abs = settings.vault_path / replace_target
                if replace_target not in active_by_path or not old_abs.is_file():
                    raise BadRequestError(f"待替代的旧版文件不存在或已被移除：{replace_target}")
            res = ingest_file_bytes(settings.vault_path, fname, content, uploaded_by=uploader_name)
            if not res.get("duplicate"):
                created_raw_rel = str(res.get("raw_path") or "")
                created_ext_rel = str(res.get("external_path") or "")
            old_fname = ""
            if replace_target and not res.get("duplicate"):
                sup_info = apply_raw_supersede(settings.vault_path, res["raw_path"], replace_target)
                res["superseded_old_path"] = sup_info["old_raw_path"]
                res["version_no"] = sup_info["version_no"]
                res["swapped_wiki_count"] = len(sup_info["swapped_wiki_pages"])
                old_fname = str((active_by_path.get(replace_target) or {}).get("original_filename") or replace_target)
            if not res.get("duplicate"):
                changelog_batch_items.append(
                    {
                        "filename": str(res.get("original_filename") or fname),
                        "raw_path": str(res.get("raw_path") or ""),
                        "superseded_old_filename": old_fname,
                        "version_no": int(res.get("version_no") or 1),
                    }
                )
            results.append({"ok": True, **res})
        except Exception as e:
            # Atomic rollback of newly written raw file if a post-ingest step (e.g. supersede) fails
            if created_raw_rel:
                try:
                    (settings.vault_path / created_raw_rel).unlink(missing_ok=True)
                except OSError as cleanup_err:
                    logger.warning("Failed to rollback raw markdown %s: %s", created_raw_rel, cleanup_err)
            if created_ext_rel:
                try:
                    (settings.vault_path / created_ext_rel).unlink(missing_ok=True)
                except OSError as cleanup_err:
                    logger.warning("Failed to rollback raw external file %s: %s", created_ext_rel, cleanup_err)
            results.append({"ok": False, "filename": fname, "error": str(e)})

    if changelog_batch_items:
        try:
            record_ingest_batch_changelog(
                settings.vault_path,
                operator=uploader_name or "管理员",
                items=changelog_batch_items,
            )
        except Exception:
            pass

    ok_names = [str(r.get("original_filename") or r.get("raw_path") or "") for r in results if r.get("ok")]
    record_admin_audit(
        settings.vault_path,
        audit_ctx,
        action="ingest",
        status="ok" if ok_names else "failed",
        target=", ".join(ok_names[:5]),
        detail=f"共上传 {len(results)} 份，成功 {len(ok_names)} 份",
    )
    return {"results": results}


_DOWNLOAD_TICKET_TTL_SECONDS = 60
_DOWNLOAD_TICKET_MAX_PENDING = 256
_dl_ticket_lock = threading.Lock()
_dl_tickets: Dict[str, Tuple[float, str, Dict[str, str]]] = {}


def _prune_download_tickets_locked(now: float) -> None:
    expired = [k for k, (exp, _p, _ctx) in _dl_tickets.items() if exp < now]
    for k in expired:
        _dl_tickets.pop(k, None)


def _issue_download_ticket(path: str, ctx: Dict[str, str]) -> str:
    now = time.time()
    ticket = secrets.token_urlsafe(24)
    with _dl_ticket_lock:
        _prune_download_tickets_locked(now)
        while len(_dl_tickets) >= _DOWNLOAD_TICKET_MAX_PENDING:
            oldest = next(iter(_dl_tickets))
            _dl_tickets.pop(oldest, None)
        _dl_tickets[ticket] = (now + _DOWNLOAD_TICKET_TTL_SECONDS, path, dict(ctx))
    return ticket


def _consume_download_ticket(ticket: str) -> Optional[Tuple[str, Dict[str, str]]]:
    raw = (ticket or "").strip()
    if not raw:
        return None
    now = time.time()
    with _dl_ticket_lock:
        _prune_download_tickets_locked(now)
        entry = _dl_tickets.pop(raw, None)
    if entry is None:
        return None
    exp, path, ctx = entry
    if exp < now:
        return None
    return path, ctx


@router.post("/raw-download/ticket")
def api_raw_download_ticket(req: RawDownloadTicketRequest, request: Request) -> Dict[str, Any]:
    """Issue a short-lived single-use download ticket bound to request audit context (source + user_label)."""
    resolve_raw_download_file(settings.vault_path, req.path)
    ctx = extract_request_audit_context(request)
    ticket = _issue_download_ticket(req.path, ctx)
    return {"ticket": ticket, "expires_in": _DOWNLOAD_TICKET_TTL_SECONDS}


@router.get("/raw-download")
def api_raw_download(
    request: Request,
    path: Optional[str] = Query(default=None),
    ticket: Optional[str] = Query(default=None),
) -> FileResponse:
    if ticket:
        consumed = _consume_download_ticket(ticket)
        if consumed is None:
            raise UnauthorizedError("下载凭证已失效或已被使用，请重新点击下载")
        resolved_path, ctx = consumed
    elif path:
        resolved_path = path
        ctx = extract_request_audit_context(request)
    else:
        raise BadRequestError("缺少下载参数 path 或 ticket")

    try:
        target = resolve_raw_download_file(settings.vault_path, resolved_path)
    except Exception as exc:
        record_download_audit(
            settings.vault_path,
            ctx,
            raw_path=resolved_path,
            filename="",
            status="error",
            error_msg=str(exc),
        )
        raise
    record_download_audit(
        settings.vault_path,
        ctx,
        raw_path=resolved_path,
        filename=target.name,
        status="ok",
    )
    return FileResponse(path=str(target), filename=target.name)
