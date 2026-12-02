from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import audit, query, raw, system, wiki

api_router = APIRouter(prefix="/api")
api_router.include_router(system.router)
api_router.include_router(raw.router)
api_router.include_router(wiki.router)
api_router.include_router(query.router)
api_router.include_router(audit.router)
