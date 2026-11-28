from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header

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
from app.schemas.api import AdminLoginRequest, ConfigUpdateRequest
from app.services.init_service import init_vault
from app.services.wiki_service import get_admin_config, get_system_status, update_non_secret_config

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
def api_auth_login(req: AdminLoginRequest) -> Dict[str, Any]:
    if not is_admin_auth_enabled():
        return {"ok": True, "auth_enabled": False, "token": "", "expires_in": 0}
    if not verify_admin_password(req.password):
        raise UnauthorizedError("管理员口令不正确，请重新输入")
    token = issue_admin_token(get_configured_admin_password())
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
def api_update_config(req: ConfigUpdateRequest) -> Dict[str, Any]:
    return update_non_secret_config(req)


@router.post("/test-models", dependencies=[Depends(require_admin)])
async def api_test_models() -> Dict[str, Any]:
    llm_res = await llm_client.test_connection()
    emb_res = await embedding_client.test_connection()
    return {"llm": llm_res, "embedding": emb_res}
