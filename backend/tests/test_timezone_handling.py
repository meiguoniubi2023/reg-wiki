from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.repositories.vault_repo import (
    normalize_timestamp_iso,
    now_timestamp,
    parse_timestamp_epoch,
    parse_timestamp_utc,
)
from app.services.audit_service import (
    export_audit_csv,
    get_audit_summary,
    list_audit_events,
    reset_audit_runtime_state,
)
from app.services.changelog_service import (
    create_manual_entry,
    get_public_changelog,
)
from app.services.init_service import init_vault


def test_now_timestamp_and_normalization() -> None:
    ts = now_timestamp()
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", ts), f"Expected UTC ISO-8601, got {ts}"

    # Offset-aware CET (+01:00) converts cleanly to exact UTC
    assert normalize_timestamp_iso("2026-12-11T14:30:00+01:00") == "2026-12-11T13:30:00Z"
    assert normalize_timestamp_iso("2026-12-11T21:30:00+08:00") == "2026-12-11T13:30:00Z"
    assert normalize_timestamp_iso("2026-12-11T13:30:00Z") == "2026-12-11T13:30:00Z"

    # Milliseconds preserved in UTC ISO form
    assert normalize_timestamp_iso("2026-12-11T20:05:00.123+01:00") == "2026-12-11T19:05:00.123Z"

    # Pure calendar dates and empty strings are preserved without shifting
    assert normalize_timestamp_iso("2026-12-11") == "2026-12-11"
    assert normalize_timestamp_iso("") == ""

    # Legacy naive timestamp parses and normalizes to a valid UTC ISO-8601 string
    legacy_norm = normalize_timestamp_iso("2026-12-11 14:30:00")
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", legacy_norm)
    assert parse_timestamp_utc(legacy_norm) is not None


def test_parse_timestamp_epoch_sorts_mixed_timezones_chronologically() -> None:
    # 13:30 UTC (14:30 CET) is EARLIER than 13:45 UTC (14:45 CET / 21:45 CST)
    t_earlier_cet = "2026-12-11T14:30:00+01:00"
    t_later_utc = "2026-12-11T13:45:00Z"
    assert parse_timestamp_epoch(t_later_utc) > parse_timestamp_epoch(t_earlier_cet)


def test_changelog_sorts_mixed_offsets_and_normalizes_utc(tmp_path: Path) -> None:
    init_vault(tmp_path)
    create_manual_entry(
        tmp_path,
        title="Earlier CET Entry",
        timestamp="2026-12-11T14:30:00+01:00",  # 13:30 UTC
    )
    create_manual_entry(
        tmp_path,
        title="Later UTC Entry",
        timestamp="2026-12-11T13:45:00Z",  # 13:45 UTC
    )
    pub = get_public_changelog(tmp_path)
    titles = [e["title"] for e in pub["changelog"]]
    assert titles == ["Later UTC Entry", "Earlier CET Entry"]
    assert pub["last_updated_at"] == "2026-12-11T13:45:00Z"
    assert pub["changelog"][1]["timestamp"] == "2026-12-11T13:30:00Z"


def test_audit_cross_midnight_timezone_alignment_and_csv_export(tmp_path: Path) -> None:
    """
    Simulate an event recorded on a European CET (+01:00) host at 2026-12-11 20:05:00+01:00
    (stored inside events-2026-12-11.jsonl).
    In China (UTC+8, tz_offset=+480), that exact instant is 2026-12-12 03:05:00!
    """
    orig_vault = settings.vault_dir
    settings.vault_dir = str(tmp_path)
    reset_audit_runtime_state()
    init_vault(tmp_path)

    try:
        adir = tmp_path / ".audit"
        adir.mkdir(parents=True, exist_ok=True)
        eu_event = {
            "ts": "2026-12-11T20:05:00.123+01:00",
            "date": "2026-12-11",
            "req_id": "abc12345",
            "event_type": "query",
            "client_ip": "10.20.30.40",
            "remote_ip": "10.20.30.40",
            "source": "portal",
            "user_label": "cn-user",
            "client_agent": "Chrome",
            "question": "PPWR importer obligations",
            "bilingual": False,
            "include_repealed": False,
            "mode": "llm",
            "status": "ok",
            "cached": False,
            "cited_count": 1,
            "cited_titles": ["PPWR"],
            "raw_hit_count": 1,
            "total_ms": 120.5,
            "est_tokens": 500,
            "answer_preview": "Summary...",
            "error_msg": "",
        }
        (adir / "events-2026-12-11.jsonl").write_text(
            json.dumps(eu_event, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        # 1) China viewer (UTC+8, +480 min) querying 2026-12-12 MUST find the event and bucket it on 2026-12-12
        cn_summary = get_audit_summary(
            tmp_path, start_date="2026-12-12", end_date="2026-12-12", tz_offset=480
        )
        assert cn_summary["tz_label"] == "UTC+08:00"
        assert cn_summary["kpis"]["total_queries"] == 1
        assert len(cn_summary["daily_trend"]) == 1
        assert cn_summary["daily_trend"][0]["date"] == "2026-12-12"
        assert cn_summary["daily_trend"][0]["queries"] == 1

        cn_events = list_audit_events(
            tmp_path, start_date="2026-12-12", end_date="2026-12-12", tz_offset=480
        )
        assert cn_events["total"] == 1
        assert cn_events["items"][0]["req_id"] == "abc12345"

        # China viewer querying 2026-12-11 should NOT double-count it
        cn_prev = list_audit_events(
            tmp_path, start_date="2026-12-11", end_date="2026-12-11", tz_offset=480
        )
        assert cn_prev["total"] == 0

        # China CSV export renders Beijing time with explicit UTC+08:00 label
        cn_csv, _ = export_audit_csv(
            tmp_path, start_date="2026-12-12", end_date="2026-12-12", tz_offset=480
        )
        assert "2026-12-12 03:05:00 (UTC+08:00)" in cn_csv

        # 2) Europe viewer (CET, +60 min) sees the same event on 2026-12-11 at 20:05:00 (UTC+01:00)
        eu_summary = get_audit_summary(
            tmp_path, start_date="2026-12-11", end_date="2026-12-11", tz_offset=60
        )
        assert eu_summary["kpis"]["total_queries"] == 1
        eu_csv, _ = export_audit_csv(
            tmp_path, start_date="2026-12-11", end_date="2026-12-11", tz_offset=60
        )
        assert "2026-12-11 20:05:00 (UTC+01:00)" in eu_csv

        # 3) HTTP API end-to-end check with tz_offset query param
        client = TestClient(app)
        resp = client.get("/api/audit/summary", params={"start_date": "2026-12-12", "end_date": "2026-12-12", "tz_offset": 480})
        assert resp.status_code == 200
        assert resp.json()["kpis"]["total_queries"] == 1
    finally:
        settings.vault_dir = orig_vault
        reset_audit_runtime_state()
