from __future__ import annotations

from collections import OrderedDict
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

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


def now_date() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def now_timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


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
    text_norm = text.replace("\r\n", "\n")
    match = FRONTMATTER_RE.match(text_norm)
    if not match:
        return {}, text_norm
    raw_yaml, body = match.group(1), match.group(2)
    try:
        meta = yaml.safe_load(raw_yaml) or {}
        if not isinstance(meta, dict):
            meta = {}
    except yaml.YAMLError:
        meta = {}
    return meta, body.lstrip("\n")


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
_RAW_META_CACHE: "OrderedDict[Tuple[str, int, int], Dict[str, Any]]" = OrderedDict()


def _cache_put_bounded(cache: OrderedDict, key: Tuple[str, int, int], value: Dict[str, Any]) -> None:
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > _META_CACHE_MAX:
        cache.popitem(last=False)


def read_frontmatter_header_only(path: Path, max_header_lines: int = 120) -> Dict[str, Any]:
    """Stream-read ONLY the leading YAML frontmatter block without loading multi-MB bodies."""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as f:
            first = f.readline()
            if first.strip() != "---":
                return {}
            yaml_lines: List[str] = []
            for _ in range(max_header_lines):
                line = f.readline()
                if not line:
                    return {}
                if line.strip() == "---":
                    meta = yaml.safe_load("".join(yaml_lines)) or {}
                    return meta if isinstance(meta, dict) else {}
                yaml_lines.append(line)
    except Exception:
        return {}
    return {}


def list_wiki_pages(vault_root: Path) -> List[Dict[str, Any]]:
    wiki_root = vault_root.resolve() / "wiki"
    pages: List[Dict[str, Any]] = []
    if not wiki_root.exists():
        return pages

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
            cache_key = (entry.path, st.st_mtime_ns, st.st_size)
            cached = _WIKI_PAGE_CACHE.get(cache_key)
            if cached is None:
                md_file = Path(entry.path)
                raw_text = md_file.read_text(encoding="utf-8")
                meta, body = parse_frontmatter(raw_text)
                rel_path = f"wiki/{cat}/{entry.name}"
                title = str(meta.get("title") or md_file.stem)
                aliases = meta.get("aliases") or []
                if isinstance(aliases, str):
                    aliases = [aliases]
                sources = meta.get("sources") or []
                if isinstance(sources, str):
                    sources = [sources]

                cached = {
                    "path": rel_path,
                    "category": cat,
                    "filename": entry.name,
                    "title": title,
                    "type": str(meta.get("type") or CATEGORY_TO_TYPE[cat]),
                    "subtype": meta.get("subtype"),
                    "aliases": [str(a) for a in aliases if a],
                    "status": str(meta.get("status") or "active"),
                    "confidence": str(meta.get("confidence") or "medium"),
                    "contested": bool(meta.get("contested", False)),
                    "sources": [str(s) for s in sources if s],
                    "updated": str(meta.get("updated") or ""),
                    "summary": extract_one_line_summary(body),
                    "links": extract_wikilinks(body),
                    "meta": meta,
                    "body": body,
                    "raw_text": raw_text,
                }
                _cache_put_bounded(_WIKI_PAGE_CACHE, cache_key, cached)
            else:
                _WIKI_PAGE_CACHE.move_to_end(cache_key)

            # Return shallow copy with fresh lists so callers cannot mutate cached entries
            item = dict(cached)
            item["aliases"] = list(cached["aliases"])
            item["sources"] = list(cached["sources"])
            item["links"] = list(cached["links"])
            pages.append(item)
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

    items: List[Dict[str, Any]] = []
    for entry in entries:
        try:
            st = entry.stat()
        except OSError:
            continue
        cache_key = (entry.path, st.st_mtime_ns, st.st_size)
        cached = _RAW_META_CACHE.get(cache_key)
        if cached is None:
            md_file = Path(entry.path)
            meta = read_frontmatter_header_only(md_file)
            ver_status = str(meta.get("version_status") or "active")
            try:
                ver_no = int(meta.get("version_no") or 1)
            except (TypeError, ValueError):
                ver_no = 1
            cached = {
                "raw_path": f"raw/{entry.name}",
                "slug": str(meta.get("slug") or md_file.stem),
                "title": str(meta.get("title") or md_file.stem),
                "file_type": str(meta.get("file_type") or "md"),
                "original_filename": str(meta.get("original_filename") or entry.name),
                "external_path": str(meta.get("external_path") or ""),
                "ingested_at": str(meta.get("ingested_at") or ""),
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
        else:
            _RAW_META_CACHE.move_to_end(cache_key)

        if not include_superseded and cached.get("version_status") == "superseded":
            continue

        item = dict(cached)
        item["meta"] = dict(cached["meta"])
        items.append(item)
    return items


def rebuild_index_md(vault_root: Path) -> str:
    pages = list_wiki_pages(vault_root)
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
