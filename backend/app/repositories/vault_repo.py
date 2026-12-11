from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from app.core.exceptions import BadRequestError

STANDARD_CATEGORIES = [
    "summaries",
    "entities",
    "concepts",
    "comparisons",
    "syntheses",
]

CATEGORY_TO_TYPE = {
    "summaries": "summary",
    "entities": "entity",
    "concepts": "concept",
    "comparisons": "comparison",
    "syntheses": "synthesis",
}

TYPE_TO_CATEGORY = {v: k for k, v in CATEGORY_TO_TYPE.items()}

CATEGORY_LABELS = {
    "summaries": "来源摘要 (summaries/)",
    "entities": "实体页 (entities/)",
    "concepts": "概念页 (concepts/)",
    "comparisons": "对比页 (comparisons/)",
    "syntheses": "主题综合 (syntheses/)",
}

WIKILINK_RE = re.compile(r"\[\[([^\[\]|]+?)(?:\|([^\[\]]+?))?\]\]")
FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.DOTALL)
_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def _yaml_safe_load(raw_yaml: str) -> Any:
    return yaml.load(raw_yaml, Loader=_YAML_LOADER)


def _split_frontmatter_fast(text: str) -> Tuple[str, str]:
    """Fast O(n) frontmatter splitter avoiding full-string CRLF copy and DOTALL regex backtracking."""
    if not text.startswith("---"):
        return "", text
    nl = text.find("\n")
    if nl == -1 or text[:nl].strip() != "---":
        return "", text
    pos = nl + 1
    while True:
        end = text.find("\n---", pos)
        if end == -1:
            return "", text
        after = end + 4
        if after >= len(text) or text[after] in ("\n", "\r", " ", "\t"):
            line_end = text.find("\n", after)
            tail = text[after:] if line_end == -1 else text[after:line_end]
            if not tail.strip():
                raw_yaml = text[nl + 1 : end]
                body = "" if line_end == -1 else text[line_end + 1 :].lstrip("\r\n")
                return raw_yaml, body
        pos = end + 4


def now_date() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def now_timestamp() -> str:
    """Return canonical UTC ISO-8601 timestamp (YYYY-MM-DDTHH:MM:SSZ)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_timestamp_utc(value: Any) -> Optional[datetime]:
    """Parse ISO-8601 (with Z / ±HH:MM) or legacy server-local naive timestamps into UTC datetime."""
    s = str(value or "").strip()
    if not s:
        return None
    iso_candidate = s[:-1] + "+00:00" if s.endswith(("Z", "z")) else s
    dt: Optional[datetime] = None
    try:
        dt = datetime.fromisoformat(iso_candidate)
    except ValueError:
        for fmt in (
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%Y/%m/%d %H:%M:%S",
            "%Y/%m/%d %H:%M",
            "%Y-%m-%d",
        ):
            try:
                dt = datetime.strptime(s, fmt)
                break
            except ValueError:
                continue
    if dt is None:
        return None
    if dt.tzinfo is None:
        # Interpret legacy naive timestamps using the host OS local timezone for that exact date (DST-aware)
        dt = dt.astimezone()
    return dt.astimezone(timezone.utc)


def normalize_timestamp_iso(value: Any) -> str:
    """Normalize a timestamp to canonical UTC ISO-8601; keep pure YYYY-MM-DD dates and unparseable strings intact."""
    s = str(value or "").strip()
    if not s:
        return ""
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return s
    dt = parse_timestamp_utc(s)
    if dt is None:
        return s
    if dt.microsecond:
        return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_timestamp_epoch(value: Any) -> float:
    """Convert any timezone-aware or legacy naive timestamp string to POSIX epoch seconds for chronological sorting."""
    dt = parse_timestamp_utc(value)
    return dt.timestamp() if dt is not None else 0.0


def today_compact() -> str:
    return datetime.now().strftime("%Y%m%d")


def safe_filename(name: str, lowercase: bool = False) -> str:
    """Sanitize a filename while preserving Chinese/Unicode characters."""
    cleaned = name.strip()
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    if lowercase:
        cleaned = cleaned.lower().replace(" ", "-")
        cleaned = re.sub(r"-+", "-", cleaned)
    cleaned = cleaned.strip(".- ")
    return cleaned or "untitled"


def resolve_vault_rel(vault_root: Path, rel_path: str) -> Tuple[Path, str]:
    """Safely resolve a relative path inside the vault and return (abs_path, normalized_rel_posix)."""
    clean_rel = rel_path.lstrip("/\\").replace("\\", "/")
    root_resolved = vault_root.resolve()
    target = (root_resolved / clean_rel).resolve()
    if target != root_resolved and root_resolved not in target.parents:
        raise BadRequestError(f"非法路径访问：{rel_path}")
    norm_rel = "" if target == root_resolved else target.relative_to(root_resolved).as_posix()
    return target, norm_rel


def resolve_vault_path(vault_root: Path, rel_path: str) -> Path:
    """Safely resolve a relative path inside the vault directory (blocks traversal)."""
    target, _ = resolve_vault_rel(vault_root, rel_path)
    return target


def parse_frontmatter(text: str) -> Tuple[Dict[str, Any], str]:
    raw_yaml, body = _split_frontmatter_fast(text)
    if not raw_yaml:
        return {}, text.replace("\r\n", "\n") if "\r" in text else text
    try:
        meta = _yaml_safe_load(raw_yaml) or {}
        if not isinstance(meta, dict):
            meta = {}
    except yaml.YAMLError:
        meta = {}
    if "\r" in body:
        body = body.replace("\r\n", "\n")
    return meta, body


def dump_frontmatter(meta: Dict[str, Any], body: str) -> str:
    yaml_str = yaml.safe_dump(
        meta,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    ).strip()
    body_clean = body.strip()
    return f"---\n{yaml_str}\n---\n\n{body_clean}\n"


def extract_wikilinks(text: str) -> List[str]:
    return [m.group(1).strip() for m in WIKILINK_RE.finditer(text)]


def extract_one_line_summary(body: str, max_len: int = 90) -> str:
    for line in body.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#") or s.startswith(">") or s.startswith("|") or s.startswith("---"):
            continue
        s = re.sub(r"\[\[([^\[\]|]+?)(?:\|([^\[\]]+?))?\]\]", lambda m: m.group(2) or m.group(1), s)
        s = re.sub(r"[*_`]", "", s)
        s = re.sub(r"^\s*[-*•]\s+", "", s)
        if len(s) >= 6:
            return (s[:max_len] + "...") if len(s) > max_len else s
    return "暂无摘要"


def estimate_tokens(text: str) -> int:
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    other = max(0, len(text) - cjk)
    return int(cjk * 0.75 + other / 3.8) + 1


_META_CACHE_MAX = 4096
_WIKI_PAGE_CACHE: "OrderedDict[Tuple[str, int, int], Dict[str, Any]]" = OrderedDict()
_WIKI_META_ONLY_CACHE: "OrderedDict[Tuple[str, int, int], Dict[str, Any]]" = OrderedDict()
_RAW_META_CACHE: "OrderedDict[Tuple[str, int, int], Dict[str, Any]]" = OrderedDict()
_DISK_CACHE_LOCK = threading.Lock()
_DISK_META_SNAPSHOTS: Dict[str, Tuple[int, int, Dict[str, Any]]] = {}


def clear_vault_meta_caches() -> None:
    """Clear in-memory metadata caches (simulates a brand-new cold process in performance tests)."""
    with _DISK_CACHE_LOCK:
        _WIKI_PAGE_CACHE.clear()
        _WIKI_META_ONLY_CACHE.clear()
        _RAW_META_CACHE.clear()
        _DISK_META_SNAPSHOTS.clear()


def _meta_cache_file(vault_root: Path) -> Path:
    return vault_root.resolve() / ".index" / "meta_cache.json"


def _compute_embed_hash_fields(title: str, aliases: List[str], category: str, body: str) -> str:
    payload = f"{title}\n{'、'.join(aliases)}\n{category}\n{(body or '')[:3500]}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _load_disk_meta_cache(vault_root: Path) -> Dict[str, Dict[str, Any]]:
    cache_path = _meta_cache_file(vault_root)
    vkey = str(vault_root.resolve())
    try:
        st = cache_path.stat()
    except OSError:
        return {"wiki": {}, "raw": {}}

    with _DISK_CACHE_LOCK:
        prev = _DISK_META_SNAPSHOTS.get(vkey)
        if prev and prev[0] == st.st_mtime_ns and prev[1] == st.st_size:
            return prev[2]

    try:
        raw_obj = json.loads(cache_path.read_text(encoding="utf-8"))
        if isinstance(raw_obj, dict) and raw_obj.get("version") == 3:
            data = {
                "wiki": raw_obj.get("wiki") if isinstance(raw_obj.get("wiki"), dict) else {},
                "raw": raw_obj.get("raw") if isinstance(raw_obj.get("raw"), dict) else {},
            }
            with _DISK_CACHE_LOCK:
                _DISK_META_SNAPSHOTS[vkey] = (st.st_mtime_ns, st.st_size, data)
            return data
    except Exception:
        pass
    return {"wiki": {}, "raw": {}}


def _save_disk_meta_cache(vault_root: Path, bucket: str, entries: Dict[str, Any]) -> None:
    cache_path = _meta_cache_file(vault_root)
    vkey = str(vault_root.resolve())
    try:
        with _DISK_CACHE_LOCK:
            current: Dict[str, Any] = {"wiki": {}, "raw": {}}
            snap = _DISK_META_SNAPSHOTS.get(vkey)
            if snap and isinstance(snap[2], dict):
                current["wiki"] = dict(snap[2].get("wiki") or {})
                current["raw"] = dict(snap[2].get("raw") or {})
            elif cache_path.exists():
                try:
                    loaded = json.loads(cache_path.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict) and loaded.get("version") == 3:
                        if isinstance(loaded.get("wiki"), dict):
                            current["wiki"] = loaded["wiki"]
                        if isinstance(loaded.get("raw"), dict):
                            current["raw"] = loaded["raw"]
                except Exception:
                    pass
            current[bucket] = entries
            payload = {"version": 3, "wiki": current["wiki"], "raw": current["raw"]}
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache_path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            tmp.replace(cache_path)
            st = cache_path.stat()
            _DISK_META_SNAPSHOTS[vkey] = (st.st_mtime_ns, st.st_size, current)
    except Exception:
        pass


def _cache_put_bounded(cache: OrderedDict, key: Tuple[str, int, int], value: Dict[str, Any]) -> None:
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > _META_CACHE_MAX:
        cache.popitem(last=False)


def read_frontmatter_header_only(path: Path | str, max_header_lines: int = 120) -> Dict[str, Any]:
    """Read ONLY the leading YAML frontmatter block in a single 4KB read without loading multi-MB bodies."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            head = f.read(4096)
            if not head.startswith("---"):
                return {}
            raw_yaml, _ = _split_frontmatter_fast(head)
            if not raw_yaml and len(head) == 4096:
                # Rare oversized frontmatter (>4KB): read a bit more bounded by max_header_lines
                extra_lines = [head]
                for _ in range(max_header_lines):
                    line = f.readline()
                    if not line:
                        break
                    extra_lines.append(line)
                    if line.strip() == "---":
                        break
                raw_yaml, _ = _split_frontmatter_fast("".join(extra_lines))
            if not raw_yaml:
                return {}
            meta = _yaml_safe_load(raw_yaml) or {}
            return meta if isinstance(meta, dict) else {}
    except Exception:
        return {}


def _extract_light_wiki_record(full_rec: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "path": full_rec["path"],
        "category": full_rec["category"],
        "filename": full_rec["filename"],
        "title": full_rec["title"],
        "type": full_rec["type"],
        "subtype": full_rec["subtype"],
        "aliases": list(full_rec["aliases"]),
        "status": full_rec["status"],
        "stale_source_updated": bool(full_rec.get("stale_source_updated", False)),
        "stale_replaced_by": str(full_rec.get("stale_replaced_by") or ""),
        "confidence": full_rec["confidence"],
        "contested": full_rec["contested"],
        "sources": list(full_rec["sources"]),
        "updated": full_rec["updated"],
        "summary": full_rec["summary"],
        "links": list(full_rec["links"]),
        "embed_hash": full_rec.get("embed_hash") or _compute_embed_hash_fields(
            full_rec["title"], list(full_rec["aliases"]), full_rec["category"], full_rec.get("body") or ""
        ),
    }


def list_wiki_pages(vault_root: Path, include_body: bool = True) -> List[Dict[str, Any]]:
    wiki_root = vault_root.resolve() / "wiki"
    pages: List[Dict[str, Any]] = []
    if not wiki_root.exists():
        return pages

    disk_wiki = _load_disk_meta_cache(vault_root).get("wiki") or {} if not include_body else {}
    next_disk_wiki: Dict[str, Any] = {}
    disk_dirty = False

    for cat in STANDARD_CATEGORIES:
        cat_dir = wiki_root / cat
        if not cat_dir.exists():
            continue
        try:
            entries = sorted(
                (e for e in os.scandir(cat_dir) if e.name.endswith(".md") and e.is_file()),
                key=lambda e: e.name,
            )
        except OSError:
            continue
        for entry in entries:
            try:
                st = entry.stat()
            except OSError:
                continue
            rel_path = f"wiki/{cat}/{entry.name}"
            cache_key = (entry.path, st.st_mtime_ns, st.st_size)

            if not include_body:
                light = _WIKI_META_ONLY_CACHE.get(cache_key)
                if light is None:
                    full_hit = _WIKI_PAGE_CACHE.get(cache_key)
                    if full_hit is not None:
                        light = _extract_light_wiki_record(full_hit)
                        _cache_put_bounded(_WIKI_META_ONLY_CACHE, cache_key, light)
                    else:
                        disk_entry = disk_wiki.get(rel_path)
                        if (
                            isinstance(disk_entry, dict)
                            and disk_entry.get("mtime_ns") == st.st_mtime_ns
                            and disk_entry.get("size") == st.st_size
                            and isinstance(disk_entry.get("data"), dict)
                        ):
                            light = disk_entry["data"]
                            _cache_put_bounded(_WIKI_META_ONLY_CACHE, cache_key, light)
                        else:
                            with open(entry.path, "r", encoding="utf-8", errors="replace") as f:
                                raw_text = f.read()
                            meta, body = parse_frontmatter(raw_text)
                            stem = entry.name[:-3]
                            title = str(meta.get("title") or stem)
                            aliases = meta.get("aliases") or []
                            if isinstance(aliases, str):
                                aliases = [aliases]
                            sources = meta.get("sources") or []
                            if isinstance(sources, str):
                                sources = [sources]
                            clean_aliases = [str(a) for a in aliases if a]
                            light = {
                                "path": rel_path,
                                "category": cat,
                                "filename": entry.name,
                                "title": title,
                                "type": str(meta.get("type") or CATEGORY_TO_TYPE[cat]),
                                "subtype": meta.get("subtype"),
                                "aliases": clean_aliases,
                                "status": str(meta.get("status") or "active"),
                                "stale_source_updated": bool(meta.get("stale_source_updated", False)),
                                "stale_replaced_by": str(meta.get("stale_replaced_by") or ""),
                                "confidence": str(meta.get("confidence") or "medium"),
                                "contested": bool(meta.get("contested", False)),
                                "sources": [str(s) for s in sources if s],
                                "updated": str(meta.get("updated") or ""),
                                "summary": extract_one_line_summary(body),
                                "links": extract_wikilinks(body),
                                "embed_hash": _compute_embed_hash_fields(
                                    title, clean_aliases, cat, body
                                ),
                            }
                            _cache_put_bounded(_WIKI_META_ONLY_CACHE, cache_key, light)
                            disk_dirty = True
                else:
                    _WIKI_META_ONLY_CACHE.move_to_end(cache_key)

                next_disk_wiki[rel_path] = {
                    "mtime_ns": st.st_mtime_ns,
                    "size": st.st_size,
                    "data": light,
                }
                item = dict(light)
                item["aliases"] = list(light.get("aliases") or [])
                item["sources"] = list(light.get("sources") or [])
                item["links"] = list(light.get("links") or [])
                pages.append(item)
                continue

            cached = _WIKI_PAGE_CACHE.get(cache_key)
            if cached is None:
                with open(entry.path, "r", encoding="utf-8", errors="replace") as f:
                    raw_text = f.read()
                meta, body = parse_frontmatter(raw_text)
                stem = entry.name[:-3]
                title = str(meta.get("title") or stem)
                aliases = meta.get("aliases") or []
                if isinstance(aliases, str):
                    aliases = [aliases]
                sources = meta.get("sources") or []
                if isinstance(sources, str):
                    sources = [sources]
                clean_aliases = [str(a) for a in aliases if a]

                cached = {
                    "path": rel_path,
                    "category": cat,
                    "filename": entry.name,
                    "title": title,
                    "type": str(meta.get("type") or CATEGORY_TO_TYPE[cat]),
                    "subtype": meta.get("subtype"),
                    "aliases": clean_aliases,
                    "status": str(meta.get("status") or "active"),
                    "stale_source_updated": bool(meta.get("stale_source_updated", False)),
                    "stale_replaced_by": str(meta.get("stale_replaced_by") or ""),
                    "confidence": str(meta.get("confidence") or "medium"),
                    "contested": bool(meta.get("contested", False)),
                    "sources": [str(s) for s in sources if s],
                    "updated": str(meta.get("updated") or ""),
                    "summary": extract_one_line_summary(body),
                    "links": extract_wikilinks(body),
                    "embed_hash": _compute_embed_hash_fields(
                        title, clean_aliases, cat, body
                    ),
                    "meta": meta,
                    "body": body,
                    "raw_text": raw_text,
                }
                _cache_put_bounded(_WIKI_PAGE_CACHE, cache_key, cached)
                _cache_put_bounded(_WIKI_META_ONLY_CACHE, cache_key, _extract_light_wiki_record(cached))
            else:
                _WIKI_PAGE_CACHE.move_to_end(cache_key)

            # Return shallow copy with fresh lists so callers cannot mutate cached entries
            item = dict(cached)
            item["aliases"] = list(cached["aliases"])
            item["sources"] = list(cached["sources"])
            item["links"] = list(cached["links"])
            pages.append(item)

    if not include_body and (disk_dirty or len(next_disk_wiki) != len(disk_wiki)):
        _save_disk_meta_cache(vault_root, "wiki", next_disk_wiki)

    return pages


def list_raw_sources(vault_root: Path, include_superseded: bool = False) -> List[Dict[str, Any]]:
    raw_dir = vault_root.resolve() / "raw"
    if not raw_dir.exists():
        return []
    try:
        entries = sorted(
            (e for e in os.scandir(raw_dir) if e.name.endswith(".md") and e.is_file()),
            key=lambda e: e.name,
            reverse=True,
        )
    except OSError:
        return []

    disk_raw = _load_disk_meta_cache(vault_root).get("raw") or {}
    next_disk_raw: Dict[str, Any] = {}
    disk_dirty = False

    items: List[Dict[str, Any]] = []
    for entry in entries:
        try:
            st = entry.stat()
        except OSError:
            continue
        rel_path = f"raw/{entry.name}"
        cache_key = (entry.path, st.st_mtime_ns, st.st_size)
        cached = _RAW_META_CACHE.get(cache_key)
        if cached is None:
            disk_entry = disk_raw.get(rel_path)
            if (
                isinstance(disk_entry, dict)
                and disk_entry.get("mtime_ns") == st.st_mtime_ns
                and disk_entry.get("size") == st.st_size
                and isinstance(disk_entry.get("data"), dict)
            ):
                cached = disk_entry["data"]
                _cache_put_bounded(_RAW_META_CACHE, cache_key, cached)
            else:
                stem = entry.name[:-3]
                meta = read_frontmatter_header_only(entry.path)
                ver_status = str(meta.get("version_status") or "active")
                try:
                    ver_no = int(meta.get("version_no") or 1)
                except (TypeError, ValueError):
                    ver_no = 1
                cached = {
                    "raw_path": rel_path,
                    "slug": str(meta.get("slug") or stem),
                    "title": str(meta.get("title") or stem),
                    "file_type": str(meta.get("file_type") or "md"),
                    "original_filename": str(meta.get("original_filename") or entry.name),
                    "external_path": str(meta.get("external_path") or ""),
                    "ingested_at": str(meta.get("ingested_at") or ""),
                    "uploaded_by": str(meta.get("uploaded_by") or ""),
                    "compiled": bool(meta.get("compiled", False)),
                    "version_status": ver_status,
                    "version_no": ver_no,
                    "supersedes": str(meta.get("supersedes") or ""),
                    "superseded_by": str(meta.get("superseded_by") or ""),
                    "superseded_at": str(meta.get("superseded_at") or ""),
                    "char_count": int(st.st_size),
                    "meta": meta,
                }
                _cache_put_bounded(_RAW_META_CACHE, cache_key, cached)
                disk_dirty = True
        else:
            _RAW_META_CACHE.move_to_end(cache_key)

        next_disk_raw[rel_path] = {
            "mtime_ns": st.st_mtime_ns,
            "size": st.st_size,
            "data": cached,
        }

        if not include_superseded and cached.get("version_status") == "superseded":
            continue

        item = dict(cached)
        item["meta"] = dict(cached.get("meta") or {})
        item["ingested_at"] = normalize_timestamp_iso(item.get("ingested_at"))
        item["superseded_at"] = normalize_timestamp_iso(item.get("superseded_at"))
        if item["meta"].get("ingested_at"):
            item["meta"]["ingested_at"] = item["ingested_at"]
        if item["meta"].get("superseded_at"):
            item["meta"]["superseded_at"] = item["superseded_at"]
        item["uploaded_by"] = str(cached.get("uploaded_by") or item["meta"].get("uploaded_by") or "")
        items.append(item)

    if disk_dirty or len(next_disk_raw) != len(disk_raw):
        _save_disk_meta_cache(vault_root, "raw", next_disk_raw)

    return items


def rebuild_index_md(vault_root: Path) -> str:
    pages = list_wiki_pages(vault_root, include_body=False)
    grouped: Dict[str, List[Dict[str, Any]]] = {c: [] for c in STANDARD_CATEGORIES}
    for p in pages:
        grouped[p["category"]].append(p)

    lines = [
        "# 企业法规 LLMWiki 主索引 (index.md)",
        "",
        f"> 最后更新时间：{now_timestamp()} | 页面总数：{len(pages)}",
        "",
        "本索引由系统按标准 LLMWiki 五类目录自动维护。LLM Agent 每次执行编译（compile）与查询（query）前均须先通读本索引。",
        "",
    ]

    for cat in STANDARD_CATEGORIES:
        cat_pages = grouped[cat]
        lines.append(f"## {CATEGORY_LABELS[cat]} ({len(cat_pages)})")
        lines.append("")
        if not cat_pages:
            lines.append("_暂无页面_")
            lines.append("")
            continue
        for p in cat_pages:
            badges = []
            if p["status"] and p["status"] != "active":
                badges.append(f"status:{p['status']}")
            badges.append(f"confidence:{p['confidence']}")
            if p["contested"]:
                badges.append("⚠️contested")
            alias_str = f"（别名：{'、'.join(p['aliases'])}）" if p["aliases"] else ""
            badge_str = f"[{' | '.join(badges)}]"
            lines.append(f"- [[{p['title']}]]{alias_str} {badge_str} — {p['summary']} (`{p['path']}`)")
        lines.append("")

    content = "\n".join(lines).strip() + "\n"
    index_path = vault_root / "wiki" / "index.md"
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(content, encoding="utf-8")
    return content


def append_daily_log(vault_root: Path, action: str, title: str, details: List[str]) -> str:
    log_dir = vault_root / "wiki" / "log"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"{today_compact()}.md"

    if not log_file.exists():
        log_file.write_text(f"# LLMWiki 构建日志 ({now_date()})\n\n", encoding="utf-8")

    entry_lines = [
        f"## [{now_timestamp()}] {action} | {title}",
        "",
    ]
    for d in details:
        entry_lines.append(f"- {d}")
    entry_lines.append("")

    with log_file.open("a", encoding="utf-8") as f:
        f.write("\n".join(entry_lines))

    return log_file.relative_to(vault_root).as_posix()
