from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, Request

from app.clients.ark_client import embedding_client, llm_client
from app.core.auth import (
    ADMIN_TOKEN_TTL_SECONDS,
    get_configured_admin_password,
    is_admin_auth_enabled,
    issue_admin_token,
    require_admin,
    verify_admin_password,
    verify_admin_token,
)
from app.core.config import settings
from app.core.exceptions import UnauthorizedError
from app.schemas.api import (
    AdminLoginRequest,
    ConfigRollbackRequest,
    ConfigUpdateRequest,
    QueryOutputPreviewRequest,
)
from app.services.audit_service import extract_request_audit_context, record_admin_audit
from app.services.init_service import init_vault
from app.services.query_service import preview_query_with_output_override
from app.services.wiki_service import (
    get_admin_config,
    get_system_status,
    reset_query_output_config,
    rollback_query_output_config,
    update_non_secret_config,
)

router = APIRouter(tags=["System"])


@router.get("/status")
def api_status() -> Dict[str, Any]:
    return get_system_status(settings.vault_path)


@router.get("/auth/status")
def api_auth_status(x_admin_token: Optional[str] = Header(default=None, alias="X-Admin-Token")) -> Dict[str, Any]:
    enabled = is_admin_auth_enabled()
    return {
        "auth_enabled": enabled,
        "authenticated": (not enabled) or verify_admin_token(x_admin_token),
    }


@router.post("/auth/login")
def api_auth_login(req: AdminLoginRequest, request: Request) -> Dict[str, Any]:
    ctx = extract_request_audit_context(request, default_source="admin")
    if not is_admin_auth_enabled():
        return {"ok": True, "auth_enabled": False, "token": "", "expires_in": 0}
    if not verify_admin_password(req.password):
        record_admin_audit(
            settings.vault_path,
            ctx,
            action="admin_login",
            status="failed",
            detail="管理员口令校验失败",
        )
        raise UnauthorizedError("管理员口令不正确，请重新输入")
    token = issue_admin_token(get_configured_admin_password())
    record_admin_audit(
        settings.vault_path,
        ctx,
        action="admin_login",
        status="ok",
        detail="管理员登录成功",
    )
    return {
        "ok": True,
        "auth_enabled": True,
        "token": token,
        "expires_in": ADMIN_TOKEN_TTL_SECONDS,
    }


@router.post("/auth/logout")
def api_auth_logout() -> Dict[str, Any]:
    return {"ok": True}


@router.post("/init", dependencies=[Depends(require_admin)])
def api_init(force_schema: bool = False) -> Dict[str, Any]:
    return init_vault(settings.vault_path, force_schema=force_schema)


@router.get("/config", dependencies=[Depends(require_admin)])
def api_get_config() -> Dict[str, Any]:
    return get_admin_config()


@router.post("/config", dependencies=[Depends(require_admin)])
def api_update_config(req: ConfigUpdateRequest, request: Request) -> Dict[str, Any]:
    res = update_non_secret_config(req)
    changed_fields = [k for k, v in req.model_dump(exclude_none=True).items()]
    record_admin_audit(
        settings.vault_path,
        extract_request_audit_context(request, default_source="admin"),
        action="config_update",
        status="ok",
        target="backend/.env",
        detail="修改配置项：" + (", ".join(changed_fields) if changed_fields else "无变更"),
    )
    return res


@router.post("/test-models", dependencies=[Depends(require_admin)])
async def api_test_models() -> Dict[str, Any]:
    llm_res = await llm_client.test_connection()
    emb_res = await embedding_client.test_connection()
    return {"llm": llm_res, "embedding": emb_res}


@router.post("/config/preview-query", dependencies=[Depends(require_admin)])
async def api_preview_query_output(req: QueryOutputPreviewRequest) -> Dict[str, Any]:
    override = req.model_dump(exclude={"question", "include_repealed"}, exclude_none=True)
    return await preview_query_with_output_override(
        settings.vault_path,
        req.question.strip(),
        override,
        include_repealed=req.include_repealed,
    )


@router.post("/config/rollback-query-output", dependencies=[Depends(require_admin)])
def api_rollback_query_output(req: ConfigRollbackRequest, request: Request) -> Dict[str, Any]:
    res = rollback_query_output_config(snapshot_id=req.snapshot_id)
    record_admin_audit(
        settings.vault_path,
        extract_request_audit_context(request, default_source="admin"),
        action="config_rollback",
        status="ok",
        target="backend/.env",
        detail=f"回退回答输出配置至快照 {res.get('rolled_back_to')} ({res.get('rolled_back_summary')})",
    )
    return res


@router.post("/config/reset-query-output", dependencies=[Depends(require_admin)])
def api_reset_query_output(request: Request) -> Dict[str, Any]:
    res = reset_query_output_config()
    record_admin_audit(
        settings.vault_path,
        extract_request_audit_context(request, default_source="admin"),
        action="config_reset",
        status="ok",
        target="backend/.env",
        detail="恢复回答输出配置为系统出厂默认基线",
    )
    return res
