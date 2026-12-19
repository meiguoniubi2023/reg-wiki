from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, Request

from app.clients.ark_client import embedding_client, llm_client
from app.core.auth import (
    ADMIN_HANDOFF_TTL_SECONDS,
    ADMIN_TOKEN_TTL_SECONDS,
    consume_admin_handoff_code,
    get_configured_admin_password,
    is_admin_auth_enabled,
    is_admin_handoff_consumed,
    is_prod_password_missing,
    issue_admin_handoff_code,
    issue_admin_token,
    require_admin,
    revoke_admin_token,
    verify_admin_password,
    verify_admin_token,
)
from app.core.config import settings
from app.core.exceptions import UnauthorizedError
from app.schemas.api import (
    AdminHandoffExchangeRequest,
    AdminLoginRequest,
    ChangelogEntryCreateRequest,
    ChangelogEntryUpdateRequest,
    ChangelogScopeRequest,
    ConfigRollbackRequest,
    ConfigUpdateRequest,
    PortalTextsUpdateRequest,
    QueryOutputPreviewRequest,
    RecommendedQueriesUpdateRequest,
    WelcomeNoticeUpdateRequest,
)
from app.services.audit_service import extract_request_audit_context, record_admin_audit
from app.services.portal_config_service import (
    save_portal_texts,
    save_recommended_queries,
    save_welcome_notice,
)
from app.services.changelog_service import (
    create_manual_entry,
    delete_changelog_entry,
    get_admin_changelog,
    get_public_changelog,
    update_changelog_entry,
    update_scope_notice,
)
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
def api_auth_status(
    request: Request,
    record_enter: bool = False,
    x_admin_token: Optional[str] = Header(default=None, alias="X-Admin-Token"),
) -> Dict[str, Any]:
    enabled = is_admin_auth_enabled()
    pwd_missing = is_prod_password_missing()
    authenticated = (not enabled) or ((not pwd_missing) and verify_admin_token(x_admin_token))
    if record_enter and authenticated:
        ctx = extract_request_audit_context(request, default_source="admin")
        record_admin_audit(
            settings.vault_path,
            ctx,
            action="admin_login",
            status="ok",
            detail="免密进入管理后台（未开启口令锁）" if not enabled else "凭有效会话进入管理后台",
        )
    payload: Dict[str, Any] = {
        "auth_enabled": enabled,
        "authenticated": authenticated,
    }
    if pwd_missing:
        payload["password_unconfigured"] = True
    return payload


@router.post("/auth/login")
def api_auth_login(req: AdminLoginRequest, request: Request) -> Dict[str, Any]:
    ctx = extract_request_audit_context(request, default_source="admin")
    if is_prod_password_missing():
        record_admin_audit(
            settings.vault_path,
            ctx,
            action="admin_login",
            status="failed",
            detail="生产模式未配置管理员口令，拒绝登录",
        )
        raise UnauthorizedError("生产模式未配置管理员口令，请先在服务器运行 ops\\manage.bat [1] 设置管理员口令")
    if not is_admin_auth_enabled():
        record_admin_audit(
            settings.vault_path,
            ctx,
            action="admin_login",
            status="ok",
            detail="进入管理后台（未开启口令锁）",
        )
        return {
            "ok": True,
            "auth_enabled": False,
            "token": "",
            "expires_in": 0,
            "handoff_code": "",
            "handoff_expires_in": 0,
        }
    if not verify_admin_password(req.password):
        record_admin_audit(
            settings.vault_path,
            ctx,
            action="admin_login",
            status="failed",
            detail="管理员口令校验失败",
        )
        raise UnauthorizedError("管理员口令不正确，请重新输入")
    if req.issue_handoff:
        handoff_code = issue_admin_handoff_code(user_label=ctx.get("user_label", ""))
        record_admin_audit(
            settings.vault_path,
            ctx,
            action="admin_login",
            status="ok",
            detail="管理员登录成功（签发独立页签一次性凭证）",
        )
        return {
            "ok": True,
            "auth_enabled": True,
            "token": "",
            "expires_in": 0,
            "handoff_code": handoff_code,
            "handoff_expires_in": ADMIN_HANDOFF_TTL_SECONDS,
        }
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
        "handoff_code": "",
        "handoff_expires_in": 0,
    }


@router.post("/auth/handoff/exchange")
def api_auth_handoff_exchange(req: AdminHandoffExchangeRequest, request: Request) -> Dict[str, Any]:
    ctx = extract_request_audit_context(request, default_source="admin")
    ok, handoff_user_label = consume_admin_handoff_code(req.code)
    if not is_admin_auth_enabled():
        return {
            "ok": True,
            "auth_enabled": False,
            "token": "",
            "expires_in": 0,
            "user_label": handoff_user_label,
        }
    if not ok:
        record_admin_audit(
            settings.vault_path,
            ctx,
            action="admin_login",
            status="failed",
            detail="独立后台一次性凭证无效或已过期",
        )
        raise UnauthorizedError("独立后台登录凭证已失效或已被使用，请重新验证管理员口令")
    token = issue_admin_token(get_configured_admin_password())
    return {
        "ok": True,
        "auth_enabled": True,
        "token": token,
        "expires_in": ADMIN_TOKEN_TTL_SECONDS,
        "user_label": handoff_user_label,
    }


@router.post("/auth/handoff/status")
def api_auth_handoff_status(req: AdminHandoffExchangeRequest) -> Dict[str, Any]:
    return {"consumed": is_admin_handoff_consumed(req.code)}


@router.post("/auth/logout")
def api_auth_logout(
    request: Request,
    x_admin_token: Optional[str] = Header(default=None, alias="X-Admin-Token"),
) -> Dict[str, Any]:
    revoked = revoke_admin_token(x_admin_token)
    ctx = extract_request_audit_context(request, default_source="admin")
    record_admin_audit(
        settings.vault_path,
        ctx,
        action="admin_logout",
        status="ok",
        detail="管理员退出管理后台（会话令牌已注销）" if revoked else "管理员退出管理后台",
    )
    return {"ok": True, "revoked": revoked}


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


@router.get("/changelog")
def api_public_changelog(limit: int = 60) -> Dict[str, Any]:
    return get_public_changelog(settings.vault_path, limit=limit)


@router.get("/changelog/admin", dependencies=[Depends(require_admin)])
def api_admin_changelog() -> Dict[str, Any]:
    return get_admin_changelog(settings.vault_path)


@router.put("/changelog/scope", dependencies=[Depends(require_admin)])
def api_update_changelog_scope(req: ChangelogScopeRequest, request: Request) -> Dict[str, Any]:
    res = update_scope_notice(settings.vault_path, req.scope_notice)
    record_admin_audit(
        settings.vault_path,
        extract_request_audit_context(request, default_source="admin"),
        action="changelog_update",
        status="ok",
        target="scope_notice",
        detail=f"更新知识库收录范围说明（{len(req.scope_notice.strip())} 字）",
    )
    return res


@router.post("/changelog/entries", dependencies=[Depends(require_admin)])
def api_create_changelog_entry(req: ChangelogEntryCreateRequest, request: Request) -> Dict[str, Any]:
    ctx = extract_request_audit_context(request, default_source="admin")
    operator = req.operator.strip() or ctx.get("user_label") or "管理员"
    res = create_manual_entry(
        settings.vault_path,
        title=req.title,
        summary=req.summary,
        operator=operator,
        timestamp=req.timestamp,
        pinned=req.pinned,
        visible=req.visible,
        files=req.files,
    )
    record_admin_audit(
        settings.vault_path,
        ctx,
        action="changelog_update",
        status="ok",
        target=res["entry"]["id"],
        detail=f"发布前台更新公告：{req.title.strip()[:80]}",
    )
    return res


@router.put("/changelog/entries/{entry_id}", dependencies=[Depends(require_admin)])
def api_update_changelog_entry(
    entry_id: str,
    req: ChangelogEntryUpdateRequest,
    request: Request,
) -> Dict[str, Any]:
    res = update_changelog_entry(
        settings.vault_path,
        entry_id,
        title=req.title,
        summary=req.summary,
        operator=req.operator,
        timestamp=req.timestamp,
        pinned=req.pinned,
        visible=req.visible,
    )
    record_admin_audit(
        settings.vault_path,
        extract_request_audit_context(request, default_source="admin"),
        action="changelog_update",
        status="ok",
        target=entry_id,
        detail=f"编辑前台更新日志：{res['entry']['title'][:80]}",
    )
    return res


@router.delete("/changelog/entries/{entry_id}", dependencies=[Depends(require_admin)])
def api_delete_changelog_entry(entry_id: str, request: Request) -> Dict[str, Any]:
    res = delete_changelog_entry(settings.vault_path, entry_id)
    record_admin_audit(
        settings.vault_path,
        extract_request_audit_context(request, default_source="admin"),
        action="changelog_update",
        status="ok",
        target=entry_id,
        detail=f"删除前台更新日志条目：{entry_id}",
    )
    return res


@router.put("/config/recommended-queries", dependencies=[Depends(require_admin)])
def api_update_recommended_queries(
    req: RecommendedQueriesUpdateRequest,
    request: Request,
) -> Dict[str, Any]:
    saved = save_recommended_queries(
        settings.vault_path,
        [it.model_dump() for it in req.items],
    )
    record_admin_audit(
        settings.vault_path,
        extract_request_audit_context(request, default_source="admin"),
        action="config_update",
        status="ok",
        target="recommended_queries",
        detail=f"更新首页推荐搜索词（共 {len(saved)} 条）",
    )
    return {"saved": True, "recommended_queries": saved}


@router.put("/config/welcome-notice", dependencies=[Depends(require_admin)])
def api_update_welcome_notice(
    req: WelcomeNoticeUpdateRequest,
    request: Request,
) -> Dict[str, Any]:
    saved = save_welcome_notice(settings.vault_path, req.model_dump())
    record_admin_audit(
        settings.vault_path,
        extract_request_audit_context(request, default_source="admin"),
        action="config_update",
        status="ok",
        target="welcome_notice",
        detail=f"更新前台进入提示弹框（enabled={saved['enabled']}, frequency={saved['frequency']}）",
    )
    return {"saved": True, "welcome_notice": saved}


@router.put("/config/portal-texts", dependencies=[Depends(require_admin)])
def api_update_portal_texts(
    req: PortalTextsUpdateRequest,
    request: Request,
) -> Dict[str, Any]:
    saved = save_portal_texts(settings.vault_path, req.texts)
    record_admin_audit(
        settings.vault_path,
        extract_request_audit_context(request, default_source="admin"),
        action="config_update",
        status="ok",
        target="portal_texts",
        detail=f"更新前台搜索页文案配置（标题：{saved.get('hero_title', '')}{saved.get('hero_title_accent', '')}）",
    )
    return {"saved": True, "portal_texts": saved}
