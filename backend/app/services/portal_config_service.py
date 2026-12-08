from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict, List

from app.core.exceptions import BadRequestError

_PORTAL_CFG_LOCK = threading.RLock()
VALID_TONES = ("blue", "emerald", "violet", "amber")
MAX_RECOMMENDED_QUERIES = 8

DEFAULT_RECOMMENDED_QUERIES: List[Dict[str, str]] = [
    {
        "tone": "blue",
        "icon": "§",
        "tag": "条款明细精查",
        "query": "PPWR 第12条对应哪些合规义务？",
    },
    {
        "tone": "emerald",
        "icon": "✓",
        "tag": "红线与限值核查",
        "query": "包装中 PFAS 的限值与生效要求是什么？",
    },
    {
        "tone": "violet",
        "icon": "◷",
        "tag": "时间节点与里程碑",
        "query": "欧盟 PPWR 法规对包装有哪些核心合规要求和里程碑？",
    },
    {
        "tone": "amber",
        "icon": "✎",
        "tag": "包装标签与自查",
        "query": "欧盟包装标签和分类回收有哪些具体要求？",
    },
]


def _portal_config_path(vault_root: Path) -> Path:
    return vault_root / ".index" / "portal_config.json"


def get_default_recommended_queries() -> List[Dict[str, str]]:
    return [dict(item) for item in DEFAULT_RECOMMENDED_QUERIES]


def _normalize_query_items(raw_items: Any) -> List[Dict[str, str]]:
    if not isinstance(raw_items, list):
        raise BadRequestError("recommended_queries 必须是数组。")
    if len(raw_items) > MAX_RECOMMENDED_QUERIES:
        raise BadRequestError(f"首页推荐搜索最多配置 {MAX_RECOMMENDED_QUERIES} 条。")

    out: List[Dict[str, str]] = []
    seen_queries: set[str] = set()
    for idx, item in enumerate(raw_items):
        if not isinstance(item, dict):
            continue
        query = str(item.get("query") or "").strip()[:120]
        if not query:
            continue
        q_key = query.lower()
        if q_key in seen_queries:
            continue
        seen_queries.add(q_key)
        tone = str(item.get("tone") or "").strip().lower()
        if tone not in VALID_TONES:
            tone = VALID_TONES[idx % len(VALID_TONES)]
        icon = str(item.get("icon") or "").strip()[:4] or "§"
        tag = str(item.get("tag") or "").strip()[:24] or "合规检索"
        out.append({"tone": tone, "icon": icon, "tag": tag, "query": query})
    return out


def get_recommended_queries(vault_root: Path) -> List[Dict[str, str]]:
    path = _portal_config_path(vault_root)
    with _PORTAL_CFG_LOCK:
        if not path.exists():
            return get_default_recommended_queries()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("recommended_queries"), list):
                return _normalize_query_items(data["recommended_queries"])
        except Exception:
            pass
    return get_default_recommended_queries()


def save_recommended_queries(vault_root: Path, raw_items: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    cleaned = _normalize_query_items(raw_items)
    path = _portal_config_path(vault_root)
    payload = {"version": 1, "recommended_queries": cleaned}
    with _PORTAL_CFG_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    return cleaned


def reset_recommended_queries(vault_root: Path) -> List[Dict[str, str]]:
    defaults = get_default_recommended_queries()
    return save_recommended_queries(vault_root, defaults)
