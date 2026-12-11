from __future__ import annotations

import csv
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import io
import json
from pathlib import Path
import re
import threading
import urllib.parse
import uuid
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import Request

from app.core.config import settings
from app.core.guard import extract_client_ip
from app.repositories.vault_repo import parse_timestamp_epoch, parse_timestamp_utc

_AUDIT_LOCK = threading.Lock()
_LAST_PRUNE_DATE: Dict[str, str] = {}

_EVENT_FILE_RE = re.compile(r"^events-(\d{4}-\d{2}-\d{2})\.jsonl$")
_FORBIDDEN_FIELDS = {"password", "token", "api_key", "authorization", "x-admin-token", "cookie"}
_VALID_SOURCES = {"portal", "vue2_embed", "admin_debug", "admin", "api"}


def reset_audit_runtime_state() -> None:
    """Reset in-memory prune cache (used by automated tests)."""
    with _AUDIT_LOCK:
        _LAST_PRUNE_DATE.clear()


def _audit_dir(vault_root: Path) -> Path:
    return vault_root / ".audit"


def _parse_user_agent_summary(ua: str) -> str:
    raw = (ua or "").strip()
    if not raw:
        return "Unknown"
    low = raw.lower()

    if "edg/" in low or "edge/" in low:
        browser = "Edge"
    elif "chrome/" in low and "safari/" in low:
        browser = "Chrome"
    elif "firefox/" in low:
        browser = "Firefox"
    elif "safari/" in low and "chrome/" not in low:
        browser = "Safari"
    elif "python" in low or "httpx" in low or "curl" in low:
        browser = "CLI/SDK"
    else:
        browser = "Browser"

    if "windows" in low:
        os_name = "Windows"
    elif "mac os" in low or "macintosh" in low:
        os_name = "macOS"
    elif "android" in low:
        os_name = "Android"
    elif "iphone" in low or "ipad" in low:
        os_name = "iOS"
    elif "linux" in low:
        os_name = "Linux"
    else:
        os_name = "Other"

    return f"{browser} / {os_name}"


def _normalize_source(raw_source: str, referer: str = "") -> str:
    s = (raw_source or "").strip().lower()
    if s in _VALID_SOURCES:
        return s
    if s:
        cleaned = re.sub(r"[^a-z0-9_-]", "", s)[:24]
        if cleaned:
            return cleaned
    if referer:
        return "portal"
    return "api"


def _decode_user_label(raw_val: str) -> str:
    s = (raw_val or "").strip()
    if not s:
        return ""
    try:
        s = urllib.parse.unquote(s)
    except Exception:
        pass
    s = re.sub(r"[\r\n\t]+", " ", s).strip()
    return s[:64]


def extract_request_audit_context(request: Request, default_source: str = "api") -> Dict[str, str]:
    client_ip = extract_client_ip(request)
    remote_ip = request.client.host if (request.client and request.client.host) else "unknown"
    raw_src = request.headers.get("x-regwiki-source") or ""
    referer = request.headers.get("referer") or ""
    source = _normalize_source(raw_src, referer=referer) if raw_src else (default_source if default_source != "api" else _normalize_source("", referer=referer))
    user_label = _decode_user_label(request.headers.get("x-regwiki-user") or "")
    client_agent = _parse_user_agent_summary(request.headers.get("user-agent") or "")
    return {
        "client_ip": client_ip,
        "remote_ip": remote_ip,
        "source": source,
        "user_label": user_label,
        "client_agent": client_agent,
    }


def prune_expired_audit_logs(vault_root: Path, retention_days: Optional[int] = None) -> int:
    """Remove daily JSONL files older than retention_days (0 = keep forever)."""
    days = int(settings.audit_retention_days if retention_days is None else retention_days)
    if days <= 0:
        return 0
    adir = _audit_dir(vault_root)
    if not adir.exists():
        return 0
    cutoff = date.today() - timedelta(days=days)
    removed = 0
    for f in adir.iterdir():
        if not f.is_file():
            continue
        m = _EVENT_FILE_RE.match(f.name)
        if not m:
            continue
        try:
            f_date = date.fromisoformat(m.group(1))
            if f_date < cutoff:
                f.unlink(missing_ok=True)
                removed += 1
        except Exception:
            continue
    return removed


def record_audit_event(
    vault_root: Path,
    event_type: str,
    ctx: Optional[Dict[str, str]] = None,
    **fields: Any,
) -> Optional[Dict[str, Any]]:
    """Append a single audit event line to vault/.audit/events-YYYY-MM-DD.jsonl.

    Guaranteed non-blocking and failure-isolated: any disk/IO error is swallowed so
    normal user queries and file downloads are never disrupted.
    """
    if not getattr(settings, "audit_log_enabled", True):
        return None

    now = datetime.now().astimezone()
    day_str = now.strftime("%Y-%m-%d")
    c = ctx or {}

    record: Dict[str, Any] = {
        "ts": now.isoformat(timespec="milliseconds"),
        "date": day_str,
        "req_id": uuid.uuid4().hex[:8],
        "event_type": event_type,
        "client_ip": str(c.get("client_ip") or "unknown"),
        "remote_ip": str(c.get("remote_ip") or c.get("client_ip") or "unknown"),
        "source": str(c.get("source") or "api"),
        "user_label": str(c.get("user_label") or ""),
        "client_agent": str(c.get("client_agent") or ""),
    }

    for k, v in fields.items():
        if k.lower() in _FORBIDDEN_FIELDS:
            continue
        record[k] = v

    line = json.dumps(record, ensure_ascii=False) + "\n"
    vault_key = str(vault_root.resolve())

    try:
        with _AUDIT_LOCK:
            adir = _audit_dir(vault_root)
            adir.mkdir(parents=True, exist_ok=True)
            log_file = adir / f"events-{day_str}.jsonl"
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write(line)
            if _LAST_PRUNE_DATE.get(vault_key) != day_str:
                _LAST_PRUNE_DATE[vault_key] = day_str
                prune_expired_audit_logs(vault_root)
    except Exception:
        return None
    return record


def _clean_answer_preview(text: str, max_chars: int = 120) -> str:
    s = re.sub(r"\s+", " ", (text or "")).strip()
    if len(s) <= max_chars:
        return s
    return s[:max_chars].rstrip() + "..."


def record_query_audit(
    vault_root: Path,
    ctx: Dict[str, str],
    *,
    question: str,
    bilingual: bool,
    include_repealed: bool,
    mode: str,
    status: str,
    cached: bool = False,
    cited_titles: Optional[List[str]] = None,
    raw_hit_count: int = 0,
    total_ms: float = 0.0,
    est_tokens: int = 0,
    answer_preview: str = "",
    error_msg: str = "",
) -> Optional[Dict[str, Any]]:
    titles = [str(t) for t in (cited_titles or []) if t][:8]
    return record_audit_event(
        vault_root,
        "query",
        ctx,
        question=(question or "")[:1000],
        bilingual=bool(bilingual),
        include_repealed=bool(include_repealed),
        mode=mode,
        status=status,
        cached=bool(cached),
        cited_count=len(titles),
        cited_titles=titles,
        raw_hit_count=int(raw_hit_count or 0),
        total_ms=round(float(total_ms or 0.0), 1),
        est_tokens=max(0, int(est_tokens or 0)),
        answer_preview=_clean_answer_preview(answer_preview, 120),
        error_msg=(error_msg or "")[:300],
    )


def record_download_audit(
    vault_root: Path,
    ctx: Dict[str, str],
    *,
    raw_path: str,
    filename: str,
    status: str = "ok",
    error_msg: str = "",
) -> Optional[Dict[str, Any]]:
    return record_audit_event(
        vault_root,
        "raw_download",
        ctx,
        raw_path=(raw_path or "")[:300],
        filename=(filename or "")[:200],
        status=status,
        error_msg=(error_msg or "")[:300],
    )


FEEDBACK_REASON_LABELS: Dict[str, str] = {
    "missing_clause": "遗漏条款/义务",
    "inaccurate": "解读有偏差",
    "outdated": "法规已过时",
    "irrelevant": "答非所问",
    "other": "其他问题",
}


def record_feedback_audit(
    vault_root: Path,
    ctx: Dict[str, str],
    *,
    rating: str,
    question: str,
    answer_preview: str = "",
    cited_titles: Optional[List[str]] = None,
    bilingual: bool = False,
    reason_tag: str = "",
    comment: str = "",
) -> Optional[Dict[str, Any]]:
    norm_rating = "up" if str(rating).strip().lower() == "up" else "down"
    norm_reason = str(reason_tag or "").strip().lower()
    if norm_reason and norm_reason not in FEEDBACK_REASON_LABELS:
        norm_reason = "other"
    titles = [str(t).strip() for t in (cited_titles or []) if str(t).strip()][:8]
    clean_comment = re.sub(r"[\r\n]+", " ", (comment or "")).strip()[:500]
    return record_audit_event(
        vault_root,
        "feedback",
        ctx,
        rating=norm_rating,
        status="helpful" if norm_rating == "up" else "needs_fix",
        question=(question or "").strip()[:1000],
        bilingual=bool(bilingual),
        cited_count=len(titles),
        cited_titles=titles,
        reason_tag=norm_reason if norm_rating == "down" else "",
        comment=clean_comment if norm_rating == "down" else "",
        answer_preview=_clean_answer_preview(answer_preview, 220),
    )


def record_admin_audit(
    vault_root: Path,
    ctx: Dict[str, str],
    *,
    action: str,
    status: str = "ok",
    target: str = "",
    detail: str = "",
) -> Optional[Dict[str, Any]]:
    return record_audit_event(
        vault_root,
        "admin_action",
        ctx,
        action=action,
        status=status,
        target=(target or "")[:300],
        detail=(detail or "")[:400],
    )


def _resolve_viewer_tz(tz_offset: Optional[int]) -> Optional[timezone]:
    """Convert JS/HTTP east-of-UTC offset minutes (e.g. +480 for UTC+8) to fixed timezone."""
    if tz_offset is None:
        return None
    clamped = max(-720, min(840, int(tz_offset)))
    return timezone(timedelta(minutes=clamped))


def _format_tz_offset_label(tz_offset: Optional[int]) -> str:
    if tz_offset is None:
        return ""
    clamped = max(-720, min(840, int(tz_offset)))
    sign = "+" if clamped >= 0 else "-"
    hh, mm = divmod(abs(clamped), 60)
    return f"UTC{sign}{hh:02d}:{mm:02d}"


def _event_local_date(ev: Dict[str, Any], viewer_tz: Optional[timezone]) -> Optional[date]:
    if viewer_tz is not None:
        dt_utc = parse_timestamp_utc(ev.get("ts"))
        if dt_utc is not None:
            return dt_utc.astimezone(viewer_tz).date()
    raw_d = str(ev.get("date") or "")[:10]
    if raw_d:
        try:
            return date.fromisoformat(raw_d)
        except ValueError:
            pass
    return None


def _resolve_date_bounds(
    days: Optional[int] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    tz_offset: Optional[int] = None,
) -> Tuple[date, date]:
    viewer_tz = _resolve_viewer_tz(tz_offset)
    today = datetime.now(viewer_tz).date() if viewer_tz is not None else date.today()
    end_d = today
    if end_date:
        try:
            end_d = date.fromisoformat(end_date.strip())
        except ValueError:
            end_d = today

    if start_date:
        try:
            start_d = date.fromisoformat(start_date.strip())
        except ValueError:
            start_d = end_d - timedelta(days=max(0, (days or 7) - 1))
    else:
        span = max(1, min(365, int(days or 7)))
        start_d = end_d - timedelta(days=span - 1)

    if start_d > end_d:
        start_d, end_d = end_d, start_d
    return start_d, end_d


def _iter_audit_events(
    vault_root: Path,
    start_d: date,
    end_d: date,
    tz_offset: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Read audit JSONL events within [start_d, end_d] (viewer timezone if tz_offset given), newest-first."""
    adir = _audit_dir(vault_root)
    if not adir.exists():
        return []

    viewer_tz = _resolve_viewer_tz(tz_offset)
    # Pad ±1 day on disk scan when converting to caller's timezone so cross-midnight events are never missed
    file_start = start_d - timedelta(days=1) if viewer_tz is not None else start_d
    file_end = end_d + timedelta(days=1) if viewer_tz is not None else end_d

    matched_files: List[Tuple[date, Path]] = []
    for f in adir.iterdir():
        if not f.is_file():
            continue
        m = _EVENT_FILE_RE.match(f.name)
        if not m:
            continue
        try:
            f_date = date.fromisoformat(m.group(1))
        except ValueError:
            continue
        if file_start <= f_date <= file_end:
            matched_files.append((f_date, f))

    matched_files.sort(key=lambda x: x[0], reverse=True)
    events: List[Dict[str, Any]] = []
    for _d, fpath in matched_files:
        try:
            lines = fpath.read_text(encoding="utf-8").splitlines()
        except Exception:
            continue
        for raw_line in reversed(lines):
            s = raw_line.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    if viewer_tz is not None:
                        ev_d = _event_local_date(obj, viewer_tz)
                        if ev_d is None or not (start_d <= ev_d <= end_d):
                            continue
                    events.append(obj)
            except Exception:
                continue
    if viewer_tz is not None and len(events) > 1:
        events.sort(key=lambda ev: parse_timestamp_epoch(ev.get("ts")), reverse=True)
    return events


def _matches_filters(
    ev: Dict[str, Any],
    *,
    event_type: Optional[str] = None,
    status: Optional[str] = None,
    source: Optional[str] = None,
    client_ip: Optional[str] = None,
    keyword: Optional[str] = None,
) -> bool:
    if event_type and event_type != "all" and ev.get("event_type") != event_type:
        return False
    if status and status != "all":
        ev_status = ev.get("status")
        if status == "error":
            if ev_status not in ("error", "failed"):
                return False
        elif ev_status != status:
            return False
    if source and source != "all" and ev.get("source") != source:
        return False
    if client_ip:
        ip_q = client_ip.strip().lower()
        if ip_q and ip_q not in str(ev.get("client_ip") or "").lower() and ip_q not in str(ev.get("user_label") or "").lower():
            return False
    if keyword:
        kw = keyword.strip().lower()
        if kw:
            hay = " ".join(
                [
                    str(ev.get("question") or ""),
                    str(ev.get("filename") or ""),
                    str(ev.get("raw_path") or ""),
                    str(ev.get("action") or ""),
                    str(ev.get("target") or ""),
                    str(ev.get("detail") or ""),
                    str(ev.get("comment") or ""),
                    str(ev.get("reason_tag") or ""),
                    str(ev.get("error_msg") or ""),
                    str(ev.get("user_label") or ""),
                    " ".join(ev.get("cited_titles") or []),
                ]
            ).lower()
            if kw not in hay:
                return False
    return True


def get_audit_summary(
    vault_root: Path,
    *,
    days: int = 7,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    tz_offset: Optional[int] = None,
) -> Dict[str, Any]:
    viewer_tz = _resolve_viewer_tz(tz_offset)
    start_d, end_d = _resolve_date_bounds(
        days=days, start_date=start_date, end_date=end_date, tz_offset=tz_offset
    )
    events = _iter_audit_events(vault_root, start_d, end_d, tz_offset=tz_offset)

    total_queries = 0
    ok_queries = 0
    empty_hit_queries = 0
    rate_limited_queries = 0
    rejected_queries = 0
    error_queries = 0
    aborted_queries = 0
    cached_queries = 0
    bilingual_queries = 0
    total_ms_sum = 0.0
    total_ms_cnt = 0
    total_est_tokens = 0
    total_downloads = 0
    admin_actions = 0
    admin_login_fails = 0
    feedback_up = 0
    feedback_down = 0
    feedback_reason_counts: Counter[str] = Counter()
    feedback_issues: List[Dict[str, Any]] = []

    unique_ips: set[str] = set()
    by_source: Counter[str] = Counter()

    # Daily trend buckets initialized across full range for clean charts/tables
    daily_map: Dict[str, Dict[str, Any]] = {}
    daily_ips: Dict[str, set[str]] = defaultdict(set)
    cur = start_d
    while cur <= end_d:
        ds = cur.isoformat()
        daily_map[ds] = {
            "date": ds,
            "queries": 0,
            "empty_hits": 0,
            "downloads": 0,
            "est_tokens": 0,
            "unique_ips": 0,
        }
        cur += timedelta(days=1)

    q_agg: Dict[str, Dict[str, Any]] = {}
    empty_agg: Dict[str, Dict[str, Any]] = {}
    ip_agg: Dict[str, Dict[str, Any]] = {}

    for ev in events:
        etype = ev.get("event_type") or ""
        ip = str(ev.get("client_ip") or "unknown")
        ulabel = str(ev.get("user_label") or "")
        ev_local_d = _event_local_date(ev, viewer_tz)
        day_s = ev_local_d.isoformat() if ev_local_d is not None else str(ev.get("date") or "")[:10]
        ts = str(ev.get("ts") or "")
        ts_epoch = parse_timestamp_epoch(ts)
        st = str(ev.get("status") or "")
        src = str(ev.get("source") or "api")

        if ip not in ip_agg:
            ip_agg[ip] = {
                "client_ip": ip,
                "user_labels": set(),
                "queries": 0,
                "bilingual_queries": 0,
                "empty_hits": 0,
                "rate_limited": 0,
                "downloads": 0,
                "est_tokens": 0,
                "last_ts": ts,
            }
        if ulabel:
            ip_agg[ip]["user_labels"].add(ulabel)
        if ts_epoch > parse_timestamp_epoch(ip_agg[ip]["last_ts"]):
            ip_agg[ip]["last_ts"] = ts

        if etype == "query":
            total_queries += 1
            unique_ips.add(ip)
            by_source[src] += 1
            ip_agg[ip]["queries"] += 1

            is_bi = bool(ev.get("bilingual"))
            is_cached = bool(ev.get("cached"))
            est_tok = int(ev.get("est_tokens") or 0)
            ms = float(ev.get("total_ms") or 0.0)

            if is_bi:
                bilingual_queries += 1
                ip_agg[ip]["bilingual_queries"] += 1
            if is_cached:
                cached_queries += 1
            if ms > 0:
                total_ms_sum += ms
                total_ms_cnt += 1
            total_est_tokens += est_tok
            ip_agg[ip]["est_tokens"] += est_tok

            if st == "ok":
                ok_queries += 1
            elif st == "empty_hit":
                empty_hit_queries += 1
                ip_agg[ip]["empty_hits"] += 1
            elif st == "rate_limited":
                rate_limited_queries += 1
                ip_agg[ip]["rate_limited"] += 1
            elif st == "rejected":
                rejected_queries += 1
            elif st == "aborted":
                aborted_queries += 1
            else:
                error_queries += 1

            if day_s in daily_map:
                daily_map[day_s]["queries"] += 1
                daily_map[day_s]["est_tokens"] += est_tok
                if st == "empty_hit":
                    daily_map[day_s]["empty_hits"] += 1
                daily_ips[day_s].add(ip)

            q_raw = str(ev.get("question") or "").strip()
            q_key = re.sub(r"\s+", " ", q_raw).lower()
            if q_key:
                if q_key not in q_agg:
                    q_agg[q_key] = {
                        "question": q_raw,
                        "count": 0,
                        "empty_hits": 0,
                        "bilingual_count": 0,
                        "last_ts": ts,
                    }
                q_agg[q_key]["count"] += 1
                if st == "empty_hit":
                    q_agg[q_key]["empty_hits"] += 1
                if is_bi:
                    q_agg[q_key]["bilingual_count"] += 1
                if ts_epoch > parse_timestamp_epoch(q_agg[q_key]["last_ts"]):
                    q_agg[q_key]["last_ts"] = ts

                if st == "empty_hit":
                    if q_key not in empty_agg:
                        empty_agg[q_key] = {
                            "question": q_raw,
                            "count": 0,
                            "ips": set(),
                            "last_ts": ts,
                        }
                    empty_agg[q_key]["count"] += 1
                    empty_agg[q_key]["ips"].add(ip)
                    if ts_epoch > parse_timestamp_epoch(empty_agg[q_key]["last_ts"]):
                        empty_agg[q_key]["last_ts"] = ts

        elif etype == "raw_download":
            total_downloads += 1
            unique_ips.add(ip)
            ip_agg[ip]["downloads"] += 1
            if day_s in daily_map:
                daily_map[day_s]["downloads"] += 1
                daily_ips[day_s].add(ip)

        elif etype == "admin_action":
            admin_actions += 1
            if ev.get("action") == "admin_login" and st != "ok":
                admin_login_fails += 1

        elif etype == "feedback":
            rating = str(ev.get("rating") or "").lower()
            if rating == "up":
                feedback_up += 1
            else:
                feedback_down += 1
                rtag = str(ev.get("reason_tag") or "").strip().lower()
                if rtag:
                    feedback_reason_counts[rtag] += 1
                if len(feedback_issues) < 50:
                    feedback_issues.append(
                        {
                            "id": str(ev.get("req_id") or ev.get("id") or ""),
                            "ts": ts,
                            "question": str(ev.get("question") or ""),
                            "reason_tag": rtag,
                            "reason_label": FEEDBACK_REASON_LABELS.get(rtag, "待核查") if rtag else "未分类",
                            "comment": str(ev.get("comment") or ""),
                            "cited_titles": list(ev.get("cited_titles") or [])[:8],
                            "answer_preview": str(ev.get("answer_preview") or ""),
                            "bilingual": bool(ev.get("bilingual")),
                            "client_ip": ip,
                            "user_label": ulabel,
                            "source": src,
                        }
                    )

    for ds, bucket in daily_map.items():
        bucket["unique_ips"] = len(daily_ips.get(ds, set()))

    top_questions = sorted(
        sorted(q_agg.values(), key=lambda x: parse_timestamp_epoch(x["last_ts"]), reverse=True),
        key=lambda x: x["count"],
        reverse=True,
    )[:10]
    empty_hit_questions = [
        {
            "question": item["question"],
            "count": item["count"],
            "unique_ips": len(item["ips"]),
            "last_ts": item["last_ts"],
        }
        for item in sorted(
            sorted(empty_agg.values(), key=lambda x: parse_timestamp_epoch(x["last_ts"]), reverse=True),
            key=lambda x: x["count"],
            reverse=True,
        )[:10]
    ]
    top_ips = [
        {
            "client_ip": item["client_ip"],
            "user_labels": sorted(item["user_labels"])[:5],
            "queries": item["queries"],
            "bilingual_queries": item["bilingual_queries"],
            "empty_hits": item["empty_hits"],
            "rate_limited": item["rate_limited"],
            "downloads": item["downloads"],
            "est_tokens": item["est_tokens"],
            "last_ts": item["last_ts"],
        }
        for item in sorted(
            ip_agg.values(),
            key=lambda x: (-(x["queries"] + x["downloads"]), -x["est_tokens"], x["client_ip"]),
        )
        if (item["queries"] > 0 or item["downloads"] > 0)
    ][:10]

    feedback_total = feedback_up + feedback_down
    feedback_satisfaction_rate = (
        round(feedback_up / feedback_total * 100, 1) if feedback_total > 0 else None
    )

    return {
        "date_range": {"start_date": start_d.isoformat(), "end_date": end_d.isoformat()},
        "tz_label": _format_tz_offset_label(tz_offset),
        "audit_enabled": bool(settings.audit_log_enabled),
        "retention_days": int(settings.audit_retention_days or 0),
        "kpis": {
            "total_events": len(events),
            "total_queries": total_queries,
            "ok_queries": ok_queries,
            "empty_hit_queries": empty_hit_queries,
            "rate_limited_queries": rate_limited_queries,
            "rejected_queries": rejected_queries,
            "error_queries": error_queries,
            "aborted_queries": aborted_queries,
            "cached_queries": cached_queries,
            "cache_hit_rate": round(cached_queries / total_queries * 100, 1) if total_queries else 0.0,
            "bilingual_queries": bilingual_queries,
            "bilingual_rate": round(bilingual_queries / total_queries * 100, 1) if total_queries else 0.0,
            "unique_ips": len(unique_ips),
            "avg_total_ms": round(total_ms_sum / total_ms_cnt, 1) if total_ms_cnt else 0.0,
            "total_est_tokens": total_est_tokens,
            "total_downloads": total_downloads,
            "admin_actions": admin_actions,
            "admin_login_fails": admin_login_fails,
            "feedback_up": feedback_up,
            "feedback_down": feedback_down,
            "feedback_satisfaction_rate": feedback_satisfaction_rate,
        },
        "by_source": dict(by_source),
        "daily_trend": [daily_map[k] for k in sorted(daily_map.keys())],
        "top_questions": top_questions,
        "empty_hit_questions": empty_hit_questions,
        "top_ips": top_ips,
        "feedback_reason_counts": dict(feedback_reason_counts),
        "feedback_issues": feedback_issues,
    }


def list_audit_events(
    vault_root: Path,
    *,
    days: int = 7,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    event_type: Optional[str] = None,
    status: Optional[str] = None,
    source: Optional[str] = None,
    client_ip: Optional[str] = None,
    keyword: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
    tz_offset: Optional[int] = None,
) -> Dict[str, Any]:
    start_d, end_d = _resolve_date_bounds(
        days=days, start_date=start_date, end_date=end_date, tz_offset=tz_offset
    )
    all_events = _iter_audit_events(vault_root, start_d, end_d, tz_offset=tz_offset)
    filtered = [
        ev
        for ev in all_events
        if _matches_filters(
            ev,
            event_type=event_type,
            status=status,
            source=source,
            client_ip=client_ip,
            keyword=keyword,
        )
    ]
    total = len(filtered)
    p = max(1, int(page or 1))
    ps = max(1, min(200, int(page_size or 50)))
    start_idx = (p - 1) * ps
    items = filtered[start_idx : start_idx + ps]
    return {
        "date_range": {"start_date": start_d.isoformat(), "end_date": end_d.isoformat()},
        "total": total,
        "page": p,
        "page_size": ps,
        "items": items,
    }


def _csv_safe_cell(val: Any) -> str:
    """Neutralize Excel formula injection (=, +, -, @, tab, CR) on exported cells."""
    s = "" if val is None else str(val)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def export_audit_csv(
    vault_root: Path,
    *,
    days: int = 7,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    event_type: Optional[str] = None,
    status: Optional[str] = None,
    source: Optional[str] = None,
    client_ip: Optional[str] = None,
    keyword: Optional[str] = None,
    tz_offset: Optional[int] = None,
) -> Tuple[str, str]:
    """Export filtered audit events as UTF-8 BOM CSV for direct Excel viewing."""
    viewer_tz = _resolve_viewer_tz(tz_offset)
    tz_label = _format_tz_offset_label(tz_offset)
    start_d, end_d = _resolve_date_bounds(
        days=days, start_date=start_date, end_date=end_date, tz_offset=tz_offset
    )
    all_events = _iter_audit_events(vault_root, start_d, end_d, tz_offset=tz_offset)
    filtered = [
        ev
        for ev in all_events
        if _matches_filters(
            ev,
            event_type=event_type,
            status=status,
            source=source,
            client_ip=client_ip,
            keyword=keyword,
        )
    ]

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "时间",
            "事件类型",
            "状态",
            "客户端IP",
            "用户标识",
            "访问入口",
            "终端环境",
            "搜索提问 / 操作内容",
            "双语模式",
            "缓存命中",
            "命中法规数",
            "命中法规标题",
            "原件下钻数",
            "耗时(ms)",
            "预估Token",
            "回答摘要 / 详情",
            "错误信息",
        ]
    )

    for ev in filtered:
        etype = ev.get("event_type") or ""
        if etype == "query":
            main_text = ev.get("question") or ""
            detail_text = ev.get("answer_preview") or ""
        elif etype == "feedback":
            main_text = ev.get("question") or ""
            rtag = str(ev.get("reason_tag") or "")
            rlabel = FEEDBACK_REASON_LABELS.get(rtag, rtag) if rtag else ""
            rating_txt = "有帮助(👍)" if ev.get("rating") == "up" else "需纠错(👎)"
            parts = [rating_txt]
            if rlabel:
                parts.append(f"原因:{rlabel}")
            if ev.get("comment"):
                parts.append(f"说明:{ev.get('comment')}")
            detail_text = " | ".join(parts)
        elif etype == "raw_download":
            main_text = ev.get("filename") or ev.get("raw_path") or ""
            detail_text = ev.get("raw_path") or ""
        else:
            main_text = f"{ev.get('action') or ''} {ev.get('target') or ''}".strip()
            detail_text = ev.get("detail") or ""

        ts_display = ev.get("ts")
        if viewer_tz is not None:
            dt_utc = parse_timestamp_utc(ts_display)
            if dt_utc is not None:
                ts_display = f"{dt_utc.astimezone(viewer_tz).strftime('%Y-%m-%d %H:%M:%S')} ({tz_label})"

        writer.writerow(
            [
                _csv_safe_cell(ts_display),
                _csv_safe_cell(etype),
                _csv_safe_cell(ev.get("status")),
                _csv_safe_cell(ev.get("client_ip")),
                _csv_safe_cell(ev.get("user_label")),
                _csv_safe_cell(ev.get("source")),
                _csv_safe_cell(ev.get("client_agent")),
                _csv_safe_cell(main_text),
                _csv_safe_cell("是" if ev.get("bilingual") else ("否" if etype == "query" else "")),
                _csv_safe_cell("是" if ev.get("cached") else ("否" if etype == "query" else "")),
                _csv_safe_cell(ev.get("cited_count") if etype == "query" else ""),
                _csv_safe_cell(" | ".join(ev.get("cited_titles") or [])),
                _csv_safe_cell(ev.get("raw_hit_count") if etype == "query" else ""),
                _csv_safe_cell(ev.get("total_ms") if etype == "query" else ""),
                _csv_safe_cell(ev.get("est_tokens") if etype == "query" else ""),
                _csv_safe_cell(detail_text),
                _csv_safe_cell(ev.get("error_msg")),
            ]
        )

    filename = f"regwiki-audit-{start_d.isoformat()}_to_{end_d.isoformat()}.csv"
    return "\ufeff" + buf.getvalue(), filename
