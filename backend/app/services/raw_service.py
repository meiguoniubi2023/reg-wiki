from __future__ import annotations

from pathlib import Path
import shutil
from typing import Any, Dict, List

from app.core.exceptions import BadRequestError, ForbiddenPathError, ResourceNotFoundError
from app.repositories.vault_repo import (
    append_daily_log,
    dump_frontmatter,
    list_raw_sources,
    list_wiki_pages,
    normalize_timestamp_iso,
    parse_frontmatter,
    rebuild_index_md,
    resolve_vault_rel,
)
from app.services.indexer_service import refresh_lightweight_index
from app.services.linter_service import run_structural_lint


def list_raw_catalog(vault_root: Path, include_superseded: bool = False) -> List[Dict[str, Any]]:
    items = list_raw_sources(vault_root, include_superseded=include_superseded)
    pages = list_wiki_pages(vault_root, include_body=False)
    derived_counts: Dict[str, int] = {}
    for p in pages:
        for s in p["sources"]:
            derived_counts[s] = derived_counts.get(s, 0) + 1
    for it in items:
        it["derived_wiki_count"] = derived_counts.get(it["raw_path"], 0)
    return items


def get_raw_detail(vault_root: Path, raw_path: str) -> Dict[str, Any]:
    target, norm_rel = resolve_vault_rel(vault_root, raw_path)
    if not norm_rel.startswith("raw/") or not norm_rel.endswith(".md") or "/" in norm_rel[4:]:
        raise BadRequestError("仅支持查询 raw/*.md 来源详情。")
    if not target.exists():
        raise ResourceNotFoundError(f"原始来源不存在：{norm_rel}")

    meta, body = parse_frontmatter(target.read_text(encoding="utf-8"))
    if meta.get("ingested_at"):
        meta["ingested_at"] = normalize_timestamp_iso(meta.get("ingested_at"))
    if meta.get("superseded_at"):
        meta["superseded_at"] = normalize_timestamp_iso(meta.get("superseded_at"))
    sections = [
        line.strip()[3:].strip()
        for line in body.splitlines()
        if line.strip().startswith("## ")
    ]

    derived_wiki: List[Dict[str, Any]] = []
    for p in list_wiki_pages(vault_root):
        if norm_rel in p["sources"]:
            derived_wiki.append(
                {
                    "path": p["path"],
                    "title": p["title"],
                    "category": p["category"],
                    "status": p["status"],
                    "confidence": p["confidence"],
                    "contested": p["contested"],
                    "summary": p["summary"],
                    "source_count": len(p["sources"]),
                    "exclusive": len(p["sources"]) == 1,
                }
            )

    return {
        "raw_path": norm_rel,
        "meta": meta,
        "body": body,
        "sections": sections,
        "derived_wiki_pages": derived_wiki,
    }


def search_raw_verbatim(
    vault_root: Path,
    query: str,
    limit: int = 50,
    include_superseded: bool = False,
) -> Dict[str, Any]:
    keyword = query.strip()
    if not keyword:
        return {"query": "", "matches": [], "total_matched_files": 0, "truncated": False}
    kw_lower = keyword.lower()

    matches: List[Dict[str, Any]] = []
    for item in list_raw_sources(vault_root, include_superseded=include_superseded):
        p = vault_root / item["raw_path"]
        if not p.exists():
            continue
        _, body = parse_frontmatter(p.read_text(encoding="utf-8"))
        hit_snippets: List[Dict[str, Any]] = []
        current_section = ""
        total_hits = 0
        for idx, line in enumerate(body.splitlines(), start=1):
            stripped = line.strip()
            if stripped.startswith("## "):
                current_section = stripped[3:].strip()
            if kw_lower in stripped.lower():
                total_hits += 1
                if len(hit_snippets) < 4:
                    hit_snippets.append(
                        {"line_no": idx, "section": current_section, "text": stripped[:240]}
                    )
        if total_hits > 0:
            matches.append(
                {
                    "raw_path": item["raw_path"],
                    "title": item["title"],
                    "original_filename": item["original_filename"],
                    "file_type": item["file_type"],
                    "external_path": item["external_path"],
                    "match_count": total_hits,
                    "snippets": hit_snippets,
                }
            )

    matches.sort(key=lambda x: -x["match_count"])
    total_matched_files = len(matches)
    capped = matches[:limit] if limit > 0 else matches
    return {
        "query": keyword,
        "matches": capped,
        "total_matched_files": total_matched_files,
        "truncated": total_matched_files > len(capped),
    }


def delete_raw_source(
    vault_root: Path, raw_path: str, cleanup_exclusive_wiki: bool = False
) -> Dict[str, Any]:
    target, norm_rel = resolve_vault_rel(vault_root, raw_path)
    if not norm_rel.startswith("raw/") or not norm_rel.endswith(".md") or "/" in norm_rel[4:]:
        raise ForbiddenPathError("仅允许删除 raw/ 根目录下的来源 Markdown 文件。")

    if not target.exists():
        raise ResourceNotFoundError(f"原始来源不存在：{norm_rel}")

    meta, _ = parse_frontmatter(target.read_text(encoding="utf-8"))
    external_path = str(meta.get("external_path") or "")
    removed_binary = False
    if external_path:
        try:
            bin_file, bin_norm = resolve_vault_rel(vault_root, external_path)
            if bin_norm.startswith("raw/files/") and bin_file.exists() and bin_file.is_file():
                bin_file.unlink()
                removed_binary = True
        except Exception:
            pass

    slug_name = str(meta.get("slug") or target.stem)
    img_dir = vault_root / "raw" / "files" / f"{slug_name}_images"
    if img_dir.exists() and img_dir.is_dir():
        shutil.rmtree(img_dir, ignore_errors=True)

    target.unlink()

    removed_wiki: List[str] = []
    updated_wiki: List[str] = []
    if cleanup_exclusive_wiki:
        for p in list_wiki_pages(vault_root):
            if norm_rel not in p["sources"]:
                continue
            remaining = [s for s in p["sources"] if s != norm_rel]
            page_file = vault_root / p["path"]
            if not remaining:
                if page_file.exists():
                    page_file.unlink()
                    removed_wiki.append(p["path"])
            else:
                new_meta = dict(p["meta"])
                new_meta["sources"] = remaining
                # 按剩余来源数量自动重新计算可信度（多源印证=high，单一来源=medium）
                new_meta["confidence"] = "high" if len(remaining) >= 2 else "medium"
                page_file.write_text(dump_frontmatter(new_meta, p["body"]), encoding="utf-8")
                updated_wiki.append(p["path"])

    rebuild_index_md(vault_root)
    refresh_lightweight_index(vault_root, log_event=False)
    lint_report = run_structural_lint(vault_root)
    append_daily_log(
        vault_root,
        action="delete",
        title=f"删除原始资料：{meta.get('original_filename') or norm_rel}",
        details=[
            f"已删除来源：`{norm_rel}`（原件清理：{'是' if removed_binary else '无'}）",
            f"联动清理独占百科：{len(removed_wiki)} 篇 | 移除引用并重算可信度：{len(updated_wiki)} 篇",
            f"已自动同步检索索引 | 当前结构校验告警：{lint_report['issue_count']} 项",
        ],
    )

    return {
        "deleted": True,
        "raw_path": norm_rel,
        "removed_binary": removed_binary,
        "removed_wiki": removed_wiki,
        "updated_wiki": updated_wiki,
        "lint_issue_count": lint_report["issue_count"],
    }


def resolve_raw_download_file(vault_root: Path, external_path: str) -> Path:
    target, norm_rel = resolve_vault_rel(vault_root, external_path)
    if not norm_rel.startswith("raw/files/") or "/" in norm_rel[10:]:
        raise ForbiddenPathError("仅允许下载 raw/files/ 下的原始文件。")
    if not target.exists() or not target.is_file():
        raise ResourceNotFoundError(f"原件不存在：{norm_rel}")
    return target
