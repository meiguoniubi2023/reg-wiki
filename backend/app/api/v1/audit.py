from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from app.core.auth import require_admin
from app.core.config import settings
from app.services.audit_service import (
    export_audit_csv,
    get_audit_summary,
    list_audit_events,
)

router = APIRouter(
    prefix="/audit",
    tags=["Usage Audit & Analytics"],
    dependencies=[Depends(require_admin)],
)


@router.get("/summary")
def api_audit_summary(
    days: int = Query(7, ge=1, le=365),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    tz_offset: Optional[int] = Query(default=None, ge=-720, le=840),
) -> Dict[str, Any]:
    return get_audit_summary(
        settings.vault_path,
        days=days,
        start_date=start_date,
        end_date=end_date,
        tz_offset=tz_offset,
    )


@router.get("/events")
def api_audit_events(
    days: int = Query(7, ge=1, le=365),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    event_type: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    source: Optional[str] = Query(default=None),
    client_ip: Optional[str] = Query(default=None),
    keyword: Optional[str] = Query(default=None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    tz_offset: Optional[int] = Query(default=None, ge=-720, le=840),
) -> Dict[str, Any]:
    return list_audit_events(
        settings.vault_path,
        days=days,
        start_date=start_date,
        end_date=end_date,
        event_type=event_type,
        status=status,
        source=source,
        client_ip=client_ip,
        keyword=keyword,
        page=page,
        page_size=page_size,
        tz_offset=tz_offset,
    )


@router.get("/export")
def api_audit_export(
    days: int = Query(7, ge=1, le=365),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    event_type: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    source: Optional[str] = Query(default=None),
    client_ip: Optional[str] = Query(default=None),
    keyword: Optional[str] = Query(default=None),
    tz_offset: Optional[int] = Query(default=None, ge=-720, le=840),
) -> Response:
    csv_text, filename = export_audit_csv(
        settings.vault_path,
        days=days,
        start_date=start_date,
        end_date=end_date,
        event_type=event_type,
        status=status,
        source=source,
        client_ip=client_ip,
        keyword=keyword,
        tz_offset=tz_offset,
    )
    return Response(
        content=csv_text.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
