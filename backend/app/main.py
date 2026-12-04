from __future__ import annotations

from contextlib import asynccontextmanager
import inspect

import jieba
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1.router import api_router
from app.clients.ark_client import close_shared_http_clients
from app.core.config import settings
from app.core.exceptions import RegWikiError
from app.core.logging import logger
from app.repositories.vault_repo import list_raw_sources, list_wiki_pages
from app.services.indexer_service import warm_index_cache
from app.services.init_service import init_vault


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
    logger.info(
        "RegWiki started | mode=%s | bind=%s:%s | vault=%s",
        settings.app_mode,
        settings.bind_host,
        settings.backend_port,
        settings.vault_path,
    )
    try:
        yield
    finally:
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

    @fastapi_app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        if full_path.startswith("api/") or full_path == "api":
            raise HTTPException(status_code=404, detail="API endpoint not found")
        if full_path:
            candidate = (dist_resolved / full_path.lstrip("/")).resolve()
            if dist_resolved in candidate.parents and candidate.is_file():
                return FileResponse(str(candidate))
        return FileResponse(str(index_html))


_mount_prod_frontend(app)
