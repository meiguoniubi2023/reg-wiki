from __future__ import annotations

import hashlib
import json
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.exceptions import BadRequestError, ResourceNotFoundError
from app.repositories.vault_repo import (
    list_raw_sources,
    list_wiki_pages,
    normalize_timestamp_iso,
    now_timestamp,
    parse_timestamp_epoch,
)

_CHANGELOG_LOCK = threading.RLock()
MAX_CHANGELOG_ENTRIES = 300
VALID_CHANGELOG_KINDS = ("manual", "ingest", "supersede", "delete")


def _changelog_path(vault_root: Path) -> Path:
    return vault_root / ".index" / "kb_changelog.json"


def _normalize_files(raw_files: Any) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    if not isinstance(raw_files, list):
        return out
    for item in raw_files[:50]:
        if isinstance(item, str):
            name = item.strip()[:200]
            if name:
                out.append({"name": name, "tag": ""})
        elif isinstance(item, dict):
            name = str(item.get("name") or "").strip()[:200]
            tag = str(item.get("tag") or "").strip()[:32]
            if name:
                out.append({"name": name, "tag": tag})
    return out


def _normalize_entry(raw: Dict[str, Any]) -> Dict[str, Any]:
    kind = str(raw.get("kind") or "manual").strip().lower()
    if kind not in VALID_CHANGELOG_KINDS:
        kind = "manual"
    return {
        "id": str(raw.get("id") or f"chg_{uuid.uuid4().hex[:10]}").strip(),
        "kind": kind,
        "pinned": bool(raw.get("pinned", False)),
        "visible": bool(raw.get("visible", True)),
        "timestamp": normalize_timestamp_iso(str(raw.get("timestamp") or now_timestamp()).strip()[:40]),
        "operator": (str(raw.get("operator") or "").strip() or "管理员")[:64],
        "title": str(raw.get("title") or "").strip()[:180],
        "summary": str(raw.get("summary") or "").strip()[:600],
        "files": _normalize_files(raw.get("files")),
        "raw_path": str(raw.get("raw_path") or "").strip()[:240],
    }


def _backfill_entries_from_raw(
    vault_root: Path,
    *,
    exclude_raw_paths: Optional[set[str]] = None,
) -> List[Dict[str, Any]]:
    """Synthesize deterministic initial changelog items from existing raw files on first use."""
    excluded = exclude_raw_paths or set()
    raws = list_raw_sources(vault_root, include_superseded=True)
    entries: List[Dict[str, Any]] = []
    for r in raws:
        raw_path = str(r.get("raw_path") or "")
        if not raw_path or raw_path in excluded:
            continue
        fname = str(r.get("original_filename") or r.get("title") or raw_path).strip()
        if not fname:
            continue
        hid = hashlib.sha1(raw_path.encode("utf-8", errors="ignore")).hexdigest()[:10]
        ver_no = int(r.get("version_no") or 1)
        is_sup = ver_no > 1 or bool(r.get("supersedes"))
        entries.append(
            _normalize_entry(
                {
                    "id": f"chg_init_{hid}",
                    "kind": "supersede" if is_sup else "ingest",
                    "pinned": False,
                    "visible": True,
                    "timestamp": str(r.get("ingested_at") or now_timestamp()),
                    "operator": str(r.get("uploaded_by") or "") or "管理员",
                    "title": fname,
                    "summary": f"版本更新（v{ver_no}）" if is_sup else "",
                    "files": [{"name": fname, "tag": f"v{ver_no}" if ver_no > 1 else "新增"}],
                    "raw_path": raw_path,
                }
            )
        )
    entries.sort(key=lambda x: parse_timestamp_epoch(x["timestamp"]), reverse=True)
    return entries[:MAX_CHANGELOG_ENTRIES]


def _load_store(
    vault_root: Path,
    *,
    exclude_raw_paths: Optional[set[str]] = None,
) -> Dict[str, Any]:
    path = _changelog_path(vault_root)
    with _CHANGELOG_LOCK:
        if path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    raw_entries = loaded.get("entries")
                    entries = [
                        _normalize_entry(e)
                        for e in (raw_entries if isinstance(raw_entries, list) else [])
                        if isinstance(e, dict) and str(e.get("title") or "").strip()
                    ]
                    return {
                        "version": 1,
                        "scope_notice": str(loaded.get("scope_notice") or "").strip()[:300],
                        "entries": entries,
                        "_persisted": True,
                    }
            except Exception:
                pass
        return {
            "version": 1,
            "scope_notice": "",
            "entries": _backfill_entries_from_raw(vault_root, exclude_raw_paths=exclude_raw_paths),
            "_persisted": False,
        }


def _save_store(vault_root: Path, data: Dict[str, Any]) -> None:
    path = _changelog_path(vault_root)
    entries = [_normalize_entry(e) for e in (data.get("entries") or []) if str(e.get("title") or "").strip()]
    # Preserve pinned items first when capping total history size
    pinned = [e for e in entries if e["pinned"]]
    regular = [e for e in entries if not e["pinned"]]
    pinned.sort(key=lambda x: parse_timestamp_epoch(x["timestamp"]), reverse=True)
    regular.sort(key=lambda x: parse_timestamp_epoch(x["timestamp"]), reverse=True)
    capped = (pinned + regular)[:MAX_CHANGELOG_ENTRIES]

    payload = {
        "version": 1,
        "scope_notice": str(data.get("scope_notice") or "").strip()[:300],
        "entries": capped,
    }
    with _CHANGELOG_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)


def _sort_entries(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted(
        entries,
        key=lambda x: (1 if x.get("pinned") else 0, parse_timestamp_epoch(x.get("timestamp"))),
        reverse=True,
    )


def _build_catalog(vault_root: Path) -> List[Dict[str, Any]]:
    raws = list_raw_sources(vault_root, include_superseded=False)
    catalog = [
        {
            "raw_path": str(r.get("raw_path") or ""),
            "title": str(r.get("title") or ""),
            "original_filename": str(r.get("original_filename") or r.get("title") or ""),
            "file_type": str(r.get("file_type") or "md").lower(),
            "version_no": int(r.get("version_no") or 1),
            "ingested_at": str(r.get("ingested_at") or ""),
            "uploaded_by": str(r.get("uploaded_by") or "") or "管理员",
            "compiled": bool(r.get("compiled", False)),
            "external_path": str(r.get("external_path") or ""),
        }
        for r in raws
    ]
    catalog.sort(key=lambda x: (parse_timestamp_epoch(x["ingested_at"]), x["original_filename"]), reverse=True)
    return catalog


def get_public_changelog(vault_root: Path, limit: int = 60) -> Dict[str, Any]:
    store = _load_store(vault_root)
    catalog = _build_catalog(vault_root)
    wiki_count = len(list_wiki_pages(vault_root, include_body=False))
    visible_entries = _sort_entries([e for e in store["entries"] if e.get("visible", True)])[: max(1, min(limit, 200))]

    timestamps: List[str] = []
    if visible_entries:
        timestamps.append(str(visible_entries[0].get("timestamp") or ""))
    if catalog:
        timestamps.append(str(catalog[0].get("ingested_at") or ""))
    valid_ts = [t for t in timestamps if t]
    last_updated_at = max(valid_ts, key=parse_timestamp_epoch) if valid_ts else ""

    return {
        "raw_count": len(catalog),
        "wiki_count": wiki_count,
        "last_updated_at": last_updated_at,
        "scope_notice": store.get("scope_notice") or "",
        "changelog": visible_entries,
        "catalog": catalog,
    }


def get_admin_changelog(vault_root: Path) -> Dict[str, Any]:
    store = _load_store(vault_root)
    catalog = _build_catalog(vault_root)
    entries = _sort_entries(store["entries"])
    return {
        "raw_count": len(catalog),
        "scope_notice": store.get("scope_notice") or "",
        "entries": entries,
        "catalog": catalog,
    }


def update_scope_notice(vault_root: Path, scope_notice: str) -> Dict[str, Any]:
    with _CHANGELOG_LOCK:
        store = _load_store(vault_root)
        store["scope_notice"] = (scope_notice or "").strip()[:300]
        _save_store(vault_root, store)
    return get_admin_changelog(vault_root)


def create_manual_entry(
    vault_root: Path,
    *,
    title: str,
    summary: str = "",
    operator: str = "",
    timestamp: str = "",
    pinned: bool = False,
    visible: bool = True,
    files: Optional[List[Any]] = None,
) -> Dict[str, Any]:
    clean_title = (title or "").strip()[:180]
    if not clean_title:
        raise BadRequestError("更新日志标题不能为空。")
    entry = _normalize_entry(
        {
            "id": f"chg_{uuid.uuid4().hex[:10]}",
            "kind": "manual",
            "pinned": bool(pinned),
            "visible": bool(visible),
            "timestamp": (timestamp or "").strip() or now_timestamp(),
            "operator": (operator or "").strip() or "管理员",
            "title": clean_title,
            "summary": (summary or "").strip()[:600],
            "files": files or [],
            "raw_path": "",
        }
    )
    with _CHANGELOG_LOCK:
        store = _load_store(vault_root)
        store["entries"].insert(0, entry)
        _save_store(vault_root, store)
    return {"entry": entry, **get_admin_changelog(vault_root)}


def update_changelog_entry(
    vault_root: Path,
    entry_id: str,
    *,
    title: Optional[str] = None,
    summary: Optional[str] = None,
    operator: Optional[str] = None,
    timestamp: Optional[str] = None,
    pinned: Optional[bool] = None,
    visible: Optional[bool] = None,
) -> Dict[str, Any]:
    with _CHANGELOG_LOCK:
        store = _load_store(vault_root)
        target = next((e for e in store["entries"] if e["id"] == entry_id), None)
        if target is None:
            raise ResourceNotFoundError(f"未找到指定的更新日志条目：{entry_id}")
        if title is not None:
            t = title.strip()[:180]
            if not t:
                raise BadRequestError("更新日志标题不能为空。")
            target["title"] = t
        if summary is not None:
            target["summary"] = summary.strip()[:600]
        if operator is not None:
            target["operator"] = (operator.strip() or "管理员")[:64]
        if timestamp is not None and timestamp.strip():
            target["timestamp"] = normalize_timestamp_iso(timestamp.strip()[:40])
        if pinned is not None:
            target["pinned"] = bool(pinned)
        if visible is not None:
            target["visible"] = bool(visible)
        _save_store(vault_root, store)
        updated_copy = dict(target)
    return {"entry": updated_copy, **get_admin_changelog(vault_root)}


def delete_changelog_entry(vault_root: Path, entry_id: str) -> Dict[str, Any]:
    with _CHANGELOG_LOCK:
        store = _load_store(vault_root)
        before = len(store["entries"])
        store["entries"] = [e for e in store["entries"] if e["id"] != entry_id]
        if len(store["entries"]) == before:
            raise ResourceNotFoundError(f"未找到指定的更新日志条目：{entry_id}")
        _save_store(vault_root, store)
    return {"deleted": True, "id": entry_id, **get_admin_changelog(vault_root)}


def record_ingest_batch_changelog(
    vault_root: Path,
    *,
    operator: str,
    items: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """
    Record an automatic changelog entry for an ingest batch:
    - 1 file: single clean entry titled with the filename.
    - >=2 files: automatically merged into 1 structured batch entry with per-file tags.
    """
    if not items:
        return None
    clean_op = (operator or "").strip() or "管理员"
    ts = now_timestamp()

    if len(items) == 1:
        it = items[0]
        fname = str(it.get("filename") or it.get("raw_path") or "").strip()
        old_fname = str(it.get("superseded_old_filename") or "").strip()
        ver_no = int(it.get("version_no") or 1)
        if old_fname:
            prev_v = max(1, ver_no - 1)
            entry = _normalize_entry(
                {
                    "id": f"chg_{uuid.uuid4().hex[:10]}",
                    "kind": "supersede",
                    "pinned": False,
                    "visible": True,
                    "timestamp": ts,
                    "operator": clean_op,
                    "title": fname,
                    "summary": f"版本更新（v{ver_no}，替代旧版 {old_fname}）",
                    "files": [{"name": fname, "tag": f"替代 v{prev_v}"}],
                    "raw_path": str(it.get("raw_path") or ""),
                }
            )
        else:
            entry = _normalize_entry(
                {
                    "id": f"chg_{uuid.uuid4().hex[:10]}",
                    "kind": "ingest",
                    "pinned": False,
                    "visible": True,
                    "timestamp": ts,
                    "operator": clean_op,
                    "title": fname,
                    "summary": "",
                    "files": [{"name": fname, "tag": "新增"}],
                    "raw_path": str(it.get("raw_path") or ""),
                }
            )
    else:
        file_rows: List[Dict[str, str]] = []
        sup_cnt = 0
        for it in items:
            fname = str(it.get("filename") or it.get("raw_path") or "").strip()
            old_fname = str(it.get("superseded_old_filename") or "").strip()
            ver_no = int(it.get("version_no") or 1)
            if old_fname:
                sup_cnt += 1
                file_rows.append({"name": fname, "tag": f"替代 v{max(1, ver_no - 1)}"})
            else:
                file_rows.append({"name": fname, "tag": "新增"})
        new_cnt = len(items) - sup_cnt
        if sup_cnt > 0 and new_cnt > 0:
            title = f"批量更新 {len(items)} 份法规资料（新增 {new_cnt} 份 · 版本替代 {sup_cnt} 份）"
            kind = "supersede"
        elif sup_cnt == len(items):
            title = f"批量版本更新 {len(items)} 份法规资料"
            kind = "supersede"
        else:
            title = f"批量导入 {len(items)} 份法规资料"
            kind = "ingest"
        entry = _normalize_entry(
            {
                "id": f"chg_{uuid.uuid4().hex[:10]}",
                "kind": kind,
                "pinned": False,
                "visible": True,
                "timestamp": ts,
                "operator": clean_op,
                "title": title,
                "summary": "",
                "files": file_rows,
                "raw_path": "",
            }
        )

    batch_paths = {str(it.get("raw_path") or "") for it in items if it.get("raw_path")}
    with _CHANGELOG_LOCK:
        store = _load_store(vault_root, exclude_raw_paths=batch_paths)
        store["entries"].insert(0, entry)
        _save_store(vault_root, store)
    return entry


def record_delete_raw_changelog(
    vault_root: Path,
    *,
    operator: str,
    filename: str,
    raw_path: str = "",
) -> Optional[Dict[str, Any]]:
    clean_name = (filename or raw_path or "").strip()
    if not clean_name:
        return None
    entry = _normalize_entry(
        {
            "id": f"chg_{uuid.uuid4().hex[:10]}",
            "kind": "delete",
            "pinned": False,
            "visible": True,
            "timestamp": now_timestamp(),
            "operator": (operator or "").strip() or "管理员",
            "title": f"下架移除：{clean_name}",
            "summary": "该资料已从现行法规库移除，不再参与后续检索。",
            "files": [{"name": clean_name, "tag": "移除"}],
            "raw_path": raw_path,
        }
    )
    with _CHANGELOG_LOCK:
        store = _load_store(vault_root)
        store["entries"].insert(0, entry)
        _save_store(vault_root, store)
    return entry
