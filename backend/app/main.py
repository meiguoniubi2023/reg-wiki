from __future__ import annotations

from contextlib import asynccontextmanager, suppress
import asyncio
import inspect
from urllib.parse import urlsplit

import jieba
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1.router import api_router
from app.clients.ark_client import close_shared_http_clients
from app.clients.proxy_auth import is_winhttp_available, refresh_windows_proxy_auth
from app.core.config import settings
from app.core.exceptions import RegWikiError
from app.core.logging import logger
from app.core.secret_vault import resolve_outbound_proxy_config
from app.repositories.vault_repo import list_raw_sources, list_wiki_pages
from app.services.indexer_service import warm_index_cache
from app.services.init_service import init_vault


async def _proxy_keepalive_loop() -> None:
    """
    Keep Windows corporate proxy NTLM/Kerberos IP-session warm when the host PC is
    unattended or screen-locked (0 Token HEAD probe via native WinHTTP).
    """
    # Small initial delay keeps startup instant and avoids network probes during short TestClient runs
    await asyncio.sleep(5.0)
    while True:
        interval_min = int(settings.proxy_keepalive_interval_minutes or 0)
        if interval_min <= 0:
            return
        target_url = (settings.llm_base_url or settings.embedding_base_url or "").strip()
        if target_url:
            host = (urlsplit(target_url if "://" in target_url else f"https://{target_url}").hostname or "").lower()
            if host and host not in ("localhost", "127.0.0.1", "::1") and not host.endswith(".invalid"):
                try:
                    await refresh_windows_proxy_auth(target_url, force=True)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.debug("Proxy keep-alive probe skipped/error: %s", exc)
        await asyncio.sleep(max(1, interval_min) * 60)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_vault(settings.vault_path)
    # 启动预热 jieba 分词词典、轻量元数据缓存与内存检索索引，避免首个用户/管理请求承担冷启动扫描延迟
    jieba.initialize()
    try:
        list_raw_sources(settings.vault_path, include_superseded=True)
        list_wiki_pages(settings.vault_path, include_body=False)
        warm_index_cache(settings.vault_path)
    except Exception:
        pass
    keepalive_task: asyncio.Task | None = None
    proxy_cfg = resolve_outbound_proxy_config(settings.outbound_proxy_url)
    if (
        is_winhttp_available()
        and int(settings.proxy_keepalive_interval_minutes or 0) > 0
        and not proxy_cfg.get("has_explicit_auth")
    ):
        keepalive_task = asyncio.create_task(_proxy_keepalive_loop())
    logger.info(
        "RegWiki started | mode=%s | bind=%s:%s | vault=%s | outbound_proxy=%s | proxy_keepalive=%smin",
        settings.app_mode,
        settings.bind_host,
        settings.backend_port,
        settings.vault_path,
        proxy_cfg.get("redacted_summary") or "system/direct",
        settings.proxy_keepalive_interval_minutes if keepalive_task else 0,
    )
    try:
        yield
    finally:
        if keepalive_task is not None:
            keepalive_task.cancel()
            with suppress(asyncio.CancelledError):
                await keepalive_task
        await close_shared_http_clients()


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="企业级标准分层架构 · Karpathy LLMWiki 三层分离与双层精准检索后端引擎",
    lifespan=lifespan,
)

_cors_kwargs = {
    "allow_origins": ["*"],
    "allow_credentials": False,
    "allow_methods": ["*"],
    "allow_headers": ["*"],
    "expose_headers": ["Content-Disposition"],
}
if "allow_private_network" in inspect.signature(CORSMiddleware.__init__).parameters:
    _cors_kwargs["allow_private_network"] = True

app.add_middleware(CORSMiddleware, **_cors_kwargs)


@app.exception_handler(RegWikiError)
async def handle_domain_error(_request: Request, exc: RegWikiError) -> JSONResponse:
    logger.warning("Domain error (%s): %s", exc.status_code, exc.message)
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


@app.exception_handler(Exception)
async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error: %s", exc)
    return JSONResponse(status_code=500, content={"detail": str(exc)})


app.include_router(api_router)


def _mount_prod_frontend(fastapi_app: FastAPI) -> None:
    """In APP_MODE=prod, serve compiled frontend/dist directly from FastAPI (single-port LAN deployment)."""
    if settings.app_mode.strip().lower() != "prod":
        return
    dist_dir = settings.frontend_dist_path
    index_html = dist_dir / "index.html"
    if not index_html.exists():
        logger.warning("APP_MODE=prod 但未找到前端构建产物 %s，请先执行 npm run build。", index_html)
        return

    assets_dir = dist_dir / "assets"
    if assets_dir.exists():
        fastapi_app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    dist_resolved = dist_dir.resolve()
    no_cache_headers = {
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0",
    }

    @fastapi_app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        if full_path.startswith("api/") or full_path == "api":
            raise HTTPException(status_code=404, detail="API endpoint not found")
        if full_path:
            candidate = (dist_resolved / full_path.lstrip("/")).resolve()
            if dist_resolved in candidate.parents and candidate.is_file():
                if candidate.name == "index.html":
                    return FileResponse(str(candidate), headers=no_cache_headers)
                return FileResponse(str(candidate))
        return FileResponse(str(index_html), headers=no_cache_headers)


_mount_prod_frontend(app)
