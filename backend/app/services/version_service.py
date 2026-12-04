from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path
from typing import Any, Dict, List, Set

import openpyxl

from app.core.exceptions import BadRequestError, ResourceNotFoundError
from app.repositories.vault_repo import (
    append_daily_log,
    dump_frontmatter,
    list_raw_sources,
    list_wiki_pages,
    now_date,
    now_timestamp,
    parse_frontmatter,
    rebuild_index_md,
    resolve_vault_rel,
)
from app.services.indexer_service import refresh_lightweight_index

# Common date, quarter, and version markers stripped when comparing document stems.
# Note: use (?<![A-Za-z0-9]) instead of \b so underscore-delimited suffixes like `_v1`, `_v2`, `_2026Q1` match cleanly!
_VERSION_STRIP_PATTERNS = [
    re.compile(r"[\s_\-.]*(?<![A-Za-z0-9])20\d{2}[-_.]?(?:0?[1-9]|1[0-2])(?:[-_.]?(?:0?[1-9]|[12]\d|3[01]))?(?![A-Za-z0-9])", re.I),
    re.compile(r"[\s_\-.]*(?<![A-Za-z0-9])20\d{2}[-_.]?q[1-4](?![A-Za-z0-9])", re.I),
    re.compile(r"[\s_\-.]*(?<![A-Za-z0-9])q[1-4](?![A-Za-z0-9])", re.I),
    re.compile(r"[\s_\-.]*(?<![A-Za-z0-9])v\d+(?:\.\d+)*(?![A-Za-z0-9])", re.I),
    re.compile(r"[\s_\-.]*第?\s*\d+\s*版"),
    re.compile(r"[\s_\-.]*(?:修订版|更新版|最新版|新版|最终版|定稿|正式版|草稿|副本|copy)", re.I),
    re.compile(r"[\s_\-.]*[（(]\s*\d+\s*[）)]"),
]

_REG_CODE_RE = re.compile(
    r"\b(?:EU\s*20\d{2}/\d+|PPWR|ESPR|GPSR|REACH|RoHS|GDPR|CSRD|CBAM|WEEE|PFAS|EUDR)\b",
    re.I,
)


def normalize_doc_stem(filename: str) -> str:
    """Strip extension, date/quarter/version suffixes, and normalize separators for version matching."""
    stem = Path(filename).stem.strip()
    for pat in _VERSION_STRIP_PATTERNS:
        stem = pat.sub("", stem)
    stem = re.sub(r"[\s_\-./（）()【】\[\]]+", "", stem).lower()
    return stem


def _tokenize_title(filename: str) -> Set[str]:
    stem = Path(filename).stem
    for pat in _VERSION_STRIP_PATTERNS:
        stem = pat.sub(" ", stem)
    tokens: Set[str] = set()
    for m in re.findall(r"[A-Za-z0-9]{2,}|[\u4e00-\u9fff]{2,}", stem):
        tokens.add(m.lower())
    return tokens


def _extract_reg_codes(text: str) -> Set[str]:
    return {re.sub(r"\s+", " ", m.group(0).upper()) for m in _REG_CODE_RE.finditer(text or "")}


def _extract_xlsx_sheet_names(content_bytes: bytes) -> Set[str]:
    try:
        wb = openpyxl.load_workbook(io.BytesIO(content_bytes), read_only=True, data_only=True)
        names = {str(s).strip().lower() for s in wb.sheetnames if str(s).strip()}
        wb.close()
        return names
    except Exception:
        return set()


def detect_supersede_candidates(
    vault_root: Path,
    filename: str,
    content_bytes: bytes | None = None,
) -> Dict[str, Any]:
    """
    Zero-LLM deterministic detector that recommends an existing active document of the SAME format
    when a newly uploaded file appears to be an updated revision (e.g. Q1 -> Q2 Excel or v1 -> v2 Word).
    """
    ext = Path(filename).suffix.lower().lstrip(".")
    file_hash = hashlib.sha256(content_bytes).hexdigest() if content_bytes else ""
    active_raws = list_raw_sources(vault_root, include_superseded=False)

    # Check exact SHA256 duplicate first
    if file_hash:
        for r in active_raws:
            if (r.get("meta") or {}).get("sha256") == file_hash:
                return {
                    "filename": filename,
                    "file_type": ext,
                    "duplicate_of": {
                        "raw_path": r["raw_path"],
                        "original_filename": r["original_filename"],
                        "ingested_at": r["ingested_at"],
                    },
                    "recommended_replace": None,
                    "candidates": [],
                    "match_reason": "文件内容与库中已有文件完全一致（SHA256 相同），上传将自动去重。",
                }

    new_norm = normalize_doc_stem(filename)
    new_tokens = _tokenize_title(filename)
    new_codes = _extract_reg_codes(filename)
    new_sheets: Set[str] = (
        _extract_xlsx_sheet_names(content_bytes) if (ext == "xlsx" and content_bytes) else set()
    )

    scored: List[Dict[str, Any]] = []
    for r in active_raws:
        if r["file_type"] != ext:
            continue

        old_name = r["original_filename"]
        old_norm = normalize_doc_stem(old_name)
        old_tokens = _tokenize_title(old_name)
        old_codes = _extract_reg_codes(old_name)
        meta = r.get("meta") or {}

        score = 0.0
        reasons: List[str] = []

        # Rule 1: Exact same original filename (modified content) or exact normalized stem
        if old_name.strip().lower() == filename.strip().lower():
            score = 1.0
            reasons.append("同名文件新版更新")
        elif new_norm and len(new_norm) >= 2 and new_norm == old_norm:
            score = 0.95
            reasons.append("去除日期/版本号后文件名主干一致")

        # Rule 2: Excel Sheet structure fingerprint + regulation/title overlap
        if ext == "xlsx" and new_sheets:
            old_sheet_objs = meta.get("excel_sheets") or []
            old_sheets = {
                str(s.get("sheet") if isinstance(s, dict) else s).strip().lower()
                for s in old_sheet_objs
                if (s.get("sheet") if isinstance(s, dict) else s)
            }
            if old_sheets:
                union_s = new_sheets | old_sheets
                inter_s = new_sheets & old_sheets
                sheet_jaccard = len(inter_s) / len(union_s) if union_s else 0.0
                if sheet_jaccard >= 0.6:
                    # Check whether title/reg code also shares context (avoid conflating EU vs US sheets)
                    code_overlap = bool(new_codes & old_codes)
                    tok_overlap = (
                        len(new_tokens & old_tokens) / len(new_tokens | old_tokens)
                        if (new_tokens and old_tokens)
                        else 0.0
                    )
                    if code_overlap or tok_overlap >= 0.45:
                        cand_score = 0.88 if code_overlap else 0.80
                        if cand_score > score:
                            score = cand_score
                        reasons.append(f"Excel 工作表结构高度一致（{len(inter_s)}/{len(union_s)} 个同名 Sheet）")

        # Rule 3: Same format + shared regulation code & high title token overlap
        if score < 0.75 and new_tokens and old_tokens:
            jaccard = len(new_tokens & old_tokens) / len(new_tokens | old_tokens)
            shared_codes = new_codes & old_codes
            if shared_codes and jaccard >= 0.5:
                score = max(score, 0.82)
                reasons.append(f"同格式同法规（{', '.join(sorted(shared_codes))}）且标题高度相似")
            elif jaccard >= 0.7:
                score = max(score, 0.76)
                reasons.append("同格式且文档标题高度相似")

        if score >= 0.75:
            scored.append(
                {
                    "raw_path": r["raw_path"],
                    "original_filename": old_name,
                    "title": r["title"],
                    "file_type": r["file_type"],
                    "ingested_at": r["ingested_at"],
                    "version_no": r.get("version_no", 1),
                    "score": round(score, 2),
                    "reason": "；".join(reasons),
                }
            )

    scored.sort(key=lambda x: (-x["score"], x["ingested_at"]), reverse=False)
    scored.sort(key=lambda x: -x["score"])
    best = scored[0] if scored else None
    return {
        "filename": filename,
        "file_type": ext,
        "duplicate_of": None,
        "recommended_replace": best,
        "candidates": scored[:5],
        "match_reason": best["reason"] if best else "",
    }


def apply_raw_supersede(vault_root: Path, new_raw_path: str, old_raw_path: str) -> Dict[str, Any]:
    """
    Archive old_raw_path as historical ('superseded'), link new_raw_path -> old_raw_path,
    retire exclusive old summaries, and atomically swap sources on shared Wiki pages so
    retrieval & drilldown ONLY read the latest active version.
    """
    new_file, new_norm = resolve_vault_rel(vault_root, new_raw_path)
    old_file, old_norm = resolve_vault_rel(vault_root, old_raw_path)

    if new_norm == old_norm:
        raise BadRequestError("新旧文件路径相同，无法替代自身。")
    if not new_file.exists():
        raise ResourceNotFoundError(f"新版本文件不存在：{new_norm}")
    if not old_file.exists():
        raise ResourceNotFoundError(f"待替代的历史文件不存在：{old_norm}")

    old_meta, old_body = parse_frontmatter(old_file.read_text(encoding="utf-8"))
    new_meta, new_body = parse_frontmatter(new_file.read_text(encoding="utf-8"))

    try:
        old_ver = int(old_meta.get("version_no") or 1)
    except (TypeError, ValueError):
        old_ver = 1
    new_ver = old_ver + 1

    # 1) Mark old raw file as archived historical version
    old_meta["version_status"] = "superseded"
    old_meta["version_no"] = old_ver
    old_meta["superseded_by"] = new_norm
    old_meta["superseded_at"] = now_timestamp()
    old_file.write_text(dump_frontmatter(old_meta, old_body), encoding="utf-8")

    # 2) Mark new raw file as active successor
    new_meta["version_status"] = "active"
    new_meta["version_no"] = new_ver
    new_meta["supersedes"] = old_norm
    new_file.write_text(dump_frontmatter(new_meta, new_body), encoding="utf-8")

    # 3) Update Wiki pages referencing old_norm so retrieval/drilldown immediately stops using old version
    retired_summaries: List[str] = []
    swapped_wiki_pages: List[str] = []
    for p in list_wiki_pages(vault_root):
        if old_norm not in p["sources"]:
            continue
        page_file = vault_root / p["path"]
        if not page_file.exists():
            continue
        meta = dict(p["meta"])
        if p["category"] == "summaries" and len(p["sources"]) == 1:
            meta["status"] = "repealed"
            meta["superseded_by_raw"] = new_norm
            meta["updated"] = now_date()
            page_file.write_text(dump_frontmatter(meta, p["body"]), encoding="utf-8")
            retired_summaries.append(p["path"])
        else:
            new_sources: List[str] = []
            for s in p["sources"]:
                replaced = new_norm if s == old_norm else s
                if replaced not in new_sources:
                    new_sources.append(replaced)
            prev_sources = list(meta.get("previous_sources") or [])
            if old_norm not in prev_sources:
                prev_sources.append(old_norm)
            meta["sources"] = new_sources
            meta["previous_sources"] = prev_sources
            # P1-1: 标记为原件已更新待重编，防止重编空窗期问答把旧百科正文中的过期数值喂给模型
            meta["stale_source_updated"] = True
            meta["stale_replaced_by"] = new_norm
            meta["updated"] = now_date()
            page_file.write_text(dump_frontmatter(meta, p["body"]), encoding="utf-8")
            swapped_wiki_pages.append(p["path"])

    rebuild_index_md(vault_root)
    refresh_lightweight_index(vault_root, log_event=False)
    try:
        from app.services.query_service import clear_query_cache
        clear_query_cache()
    except Exception:
        pass
    append_daily_log(
        vault_root,
        action="supersede",
        title=f"版本迭代更新：{new_meta.get('original_filename', new_norm)} (v{new_ver})",
        details=[
            f"新版现行文件：`{new_norm}` (v{new_ver})",
            f"已归档历史版本：`{old_norm}` (v{old_ver}，仅留档审计，不参与日常检索与下钻)",
            f"自动切换引用来源的百科页：{len(swapped_wiki_pages)} 篇；标记历史摘要：{len(retired_summaries)} 篇",
        ],
    )

    return {
        "new_raw_path": new_norm,
        "old_raw_path": old_norm,
        "version_no": new_ver,
        "retired_summaries": retired_summaries,
        "swapped_wiki_pages": swapped_wiki_pages,
    }
