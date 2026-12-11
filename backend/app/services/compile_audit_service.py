from __future__ import annotations

from datetime import datetime
import difflib
import json
from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Optional, Tuple
import uuid

import jieba

from app.core.exceptions import BadRequestError, ResourceNotFoundError
from app.repositories.vault_repo import (
    append_daily_log,
    list_wiki_pages,
    now_date,
    normalize_timestamp_iso,
    now_timestamp,
    parse_frontmatter,
    rebuild_index_md,
    resolve_vault_path,
)
from app.services.indexer_service import refresh_lightweight_index
from app.services.linter_service import run_structural_lint

SNAPSHOT_DIR_NAME = ".snapshots"
MAX_KEEP_SNAPSHOTS = 20
_SAFE_COMPILE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")

_CN_DIGIT_MAP = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}

_REG_CODE_RE = re.compile(
    r"\b(?:(?:EU|EC|EEC)\s*(?:No\.?\s*)?\d{2,4}/\d{1,4}(?:/[A-Z]+)?|"
    r"GB(?:/T)?\s*\d+(?:\.\d+)?-\d{4}|ISO\s*\d+(?:-\d+)?)\b",
    re.IGNORECASE,
)
_EN_ARTICLE_RE = re.compile(r"\b(?:Article|Art\.?)\s*(\d+[A-Za-z]?)\b", re.IGNORECASE)
_CN_ARTICLE_RE = re.compile(r"第([一二三四五六七八九十百零〇0-9]+)条")
_YEAR_RE = re.compile(r"(?<!\d)(20[2-3]\d)(?!\d)")
_PERCENT_RE = re.compile(r"(?<!\d)(\d+(?:\.\d+)?%)")

_PAGE_SLIDE_HEADING_RE = re.compile(r"^\[(?:Page|Slide)\s+\d+\]$", re.IGNORECASE)
_STATUTE_CHAPTER_RE = re.compile(r"^(CHAPTER\s+[IVXLCDM0-9]+|ANNEX\s+[IVXLCDM0-9]+|第[一二三四五六七八九十百0-9]+章)\b.*", re.IGNORECASE)


def normalize_title_key(text: str) -> str:
    """Normalize a page title or alias for fuzzy dedup matching (ignores spaces & bracket variants)."""
    s = (text or "").strip().lower()
    s = re.sub(r"[\s\-_—–·•:：,，.。/\\()（）\[\]【】《》\"'‘’“”]+", "", s)
    return s


def _tokenize_keywords(text: str) -> set[str]:
    tokens: set[str] = set()
    for t in jieba.cut_for_search(text or ""):
        clean = t.strip().lower()
        if len(clean) >= 2 and not clean.isdigit():
            tokens.add(clean)
    for m in re.findall(r"[A-Za-z][A-Za-z0-9_-]{1,24}|\d{4}/\d{1,4}", text or ""):
        tokens.add(m.lower())
    return tokens


def _cn_num_to_int(raw: str) -> Optional[int]:
    s = raw.strip()
    if s.isdigit():
        return int(s)
    total = 0
    current = 0
    for ch in s:
        if ch in _CN_DIGIT_MAP:
            current = _CN_DIGIT_MAP[ch]
        elif ch == "十":
            total += (current if current else 1) * 10
            current = 0
        elif ch == "百":
            total += (current if current else 1) * 100
            current = 0
        else:
            return None
    return total + current if (total + current) > 0 else None


def extract_document_outline(raw_body: str, excerpt_limit: int = 28000) -> Dict[str, Any]:
    """Extract a complete structural outline (sheets/chapters/tables) of a Layer 1 raw document."""
    lines = raw_body.splitlines()
    sections: List[Dict[str, Any]] = []
    cur_title = ""
    cur_lines: List[str] = []

    def _flush() -> None:
        if not cur_title:
            return
        block = "\n".join(cur_lines)
        columns: List[str] = []
        for ln in cur_lines[:20]:
            s = ln.strip()
            if s.startswith("|") and s.endswith("|") and "---" not in s:
                cols = [c.strip() for c in s.strip("|").split("|") if c.strip() and c.strip() != "Row"]
                if cols:
                    columns = cols[:12]
                    break
        sections.append(
            {
                "title": cur_title,
                "char_count": len(block),
                "columns": columns,
            }
        )

    for ln in lines:
        s = ln.strip()
        if s.startswith("## "):
            _flush()
            cur_title = s[3:].strip()
            cur_lines = []
        else:
            cur_lines.append(ln)
    _flush()

    # 若主要是 [Page N] / [Slide N] 页码锚点，额外提炼逻辑章节 (CHAPTER / ANNEX / 第X章) 便于审计展示
    page_like_count = sum(1 for sec in sections if _PAGE_SLIDE_HEADING_RE.match(sec["title"]))
    logical_sections: List[Dict[str, Any]] = []
    if sections and page_like_count >= max(3, int(len(sections) * 0.6)):
        seen_logical: set[str] = set()
        for idx, ln in enumerate(lines):
            s = ln.strip()
            if _STATUTE_CHAPTER_RE.match(s) and len(s) <= 100:
                label = s
                if idx + 1 < len(lines):
                    nxt = lines[idx + 1].strip()
                    if nxt and not nxt.startswith("## ") and len(nxt) <= 80 and not _STATUTE_CHAPTER_RE.match(nxt):
                        label = f"{s} — {nxt}"
                if label not in seen_logical:
                    seen_logical.add(label)
                    logical_sections.append({"title": label, "char_count": 0, "columns": []})
        if not logical_sections:
            # 普通长 PDF / PPT 没有 CHAPTER 标题，展示页数范围分组
            logical_sections = sections[:30]
    else:
        logical_sections = sections

    total_chars = len(raw_body)
    return {
        "total_chars": total_chars,
        "excerpt_limit": excerpt_limit,
        "truncated": total_chars > excerpt_limit,
        "total_sections": len(logical_sections),
        "sections": logical_sections[:40],
        "raw_heading_count": len(sections),
    }


def format_outline_for_prompt(outline_info: Dict[str, Any]) -> str:
    sections = outline_info.get("sections") or []
    if not sections:
        return ""
    lines = [
        f"### 文档全景结构清单（总长度 {outline_info['total_chars']:,} 字符，共 {outline_info['total_sections']} 个主要板块）"
    ]
    for sec in sections[:30]:
        col_hint = f" | 表头列：{', '.join(sec['columns'][:8])}" if sec.get("columns") else ""
        size_hint = f"（约 {sec['char_count']:,} 字）" if sec.get("char_count") else ""
        lines.append(f"- {sec['title']}{size_hint}{col_hint}")
    return "\n".join(lines)


def build_relevant_existing_catalog(
    raw_body: str,
    existing_pages: List[Dict[str, Any]],
    top_k: int = 35,
) -> str:
    """Select the most relevant existing wiki pages for Stage 1 planning to prevent index[:8000] blind truncation."""
    if not existing_pages:
        return "_当前知识库尚无既有百科页面_"

    if len(existing_pages) <= top_k:
        chosen = existing_pages
        header = f"当前知识库共有 {len(existing_pages)} 篇既有百科（全量展示，规划同主题时请复用完全一致的 title）："
    else:
        doc_tokens = _tokenize_keywords(raw_body[:24000])
        scored: List[Tuple[float, Dict[str, Any]]] = []
        for p in existing_pages:
            t_tokens = _tokenize_keywords(p["title"] + " " + " ".join(p.get("aliases") or []))
            s_tokens = _tokenize_keywords(p.get("summary") or "")
            overlap = len(doc_tokens & t_tokens) * 3.0 + len(doc_tokens & s_tokens) * 1.0
            # 非 summary 页优先给规划参考，避免全是历史来源摘要占满名额
            cat_bonus = 0.5 if p.get("category") != "summaries" else 0.0
            scored.append((overlap + cat_bonus, p))
        scored.sort(key=lambda x: x[0], reverse=True)
        chosen = [p for _, p in scored[:top_k]]
        header = (
            f"当前知识库共有 {len(existing_pages)} 篇既有百科，已按相关度初筛出 Top {len(chosen)} 篇最相关既有页面"
            "（同主题请务必复用完全一致的 title 避免重复建页）："
        )

    lines = [header]
    for p in chosen:
        alias_str = f" | 别名: {', '.join(p['aliases'][:5])}" if p.get("aliases") else ""
        sum_str = f" — {p['summary'][:70]}" if p.get("summary") else ""
        lines.append(f"- [{p['category']}] [[{p['title']}]] (status={p['status']}{alias_str}){sum_str}")
    return "\n".join(lines)


def match_existing_page(
    title: str,
    aliases: List[str],
    category: str,
    existing_pages: List[Dict[str, Any]],
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Match a planned page to an existing wiki page using exact -> normalized title -> alias rules."""
    clean_title = (title or "").strip()
    if not clean_title:
        return None, "none"

    is_summary = category == "summaries"
    pool = [p for p in existing_pages if (p.get("category") == "summaries") == is_summary]

    # 1. 精确标题匹配
    for p in pool:
        if p["title"] == clean_title:
            return p, "exact"

    # 2. 归一化标题匹配（消除括号/空格/大小写微小差异）
    norm_target = normalize_title_key(clean_title)
    if norm_target:
        for p in pool:
            if normalize_title_key(p["title"]) == norm_target:
                return p, "normalized"

    # 3. 别名互查匹配（仅对非 summary 主题页启用，避免把来源摘要错误并入实体页）
    if not is_summary and norm_target:
        planned_alias_keys = {normalize_title_key(a) for a in aliases if len(normalize_title_key(a)) >= 3}
        for p in pool:
            existing_alias_keys = {
                normalize_title_key(a) for a in (p.get("aliases") or []) if len(normalize_title_key(a)) >= 3
            }
            existing_title_key = normalize_title_key(p["title"])
            if norm_target in existing_alias_keys or (existing_title_key and existing_title_key in planned_alias_keys):
                return p, "alias"

    return None, "none"


def build_focused_excerpt(
    raw_body: str,
    spec: Dict[str, Any],
    fallback_excerpt: str,
    max_chars: int = 24000,
) -> str:
    """Select the most relevant raw sections/sheets for a specific wiki page instead of sharing one truncated head."""
    if len(raw_body) <= max_chars:
        return raw_body

    # summaries 摘要页需要全局视角，直接复用结构化全书抽纲
    if spec.get("category") == "summaries":
        return fallback_excerpt[:max_chars]

    # 按 "## " 拆块；若块数太少则按固定窗口分块
    raw_blocks: List[Tuple[int, str, str]] = []
    lines = raw_body.splitlines()
    cur_heading = "文档开头"
    cur_lines: List[str] = []
    block_idx = 0

    for ln in lines:
        if ln.strip().startswith("## "):
            if cur_lines:
                raw_blocks.append((block_idx, cur_heading, "\n".join(cur_lines)))
                block_idx += 1
            cur_heading = ln.strip()[3:].strip()
            cur_lines = [ln]
        else:
            cur_lines.append(ln)
    if cur_lines:
        raw_blocks.append((block_idx, cur_heading, "\n".join(cur_lines)))

    # 块太少（无二级标题）时回退至全局抽纲
    if len(raw_blocks) <= 2:
        return fallback_excerpt[:max_chars]

    # 若单个块过大（例如单 Sheet 40000 字），对大块按约 4000 字再细分，保留标题前缀
    chunks: List[Tuple[int, str, str]] = []
    seq = 0
    for _, heading, content in raw_blocks:
        if len(content) <= 5000:
            chunks.append((seq, heading, content))
            seq += 1
        else:
            sub_lines = content.splitlines()
            buf: List[str] = []
            buf_len = 0
            part_no = 1
            for sl in sub_lines:
                buf.append(sl)
                buf_len += len(sl) + 1
                if buf_len >= 4000:
                    prefix = f"## {heading} (片段 {part_no})\n" if part_no > 1 else ""
                    chunks.append((seq, heading, prefix + "\n".join(buf)))
                    seq += 1
                    part_no += 1
                    buf = []
                    buf_len = 0
            if buf:
                prefix = f"## {heading} (片段 {part_no})\n" if part_no > 1 else ""
                chunks.append((seq, heading, prefix + "\n".join(buf)))
                seq += 1

    query_text = " ".join(
        [
            str(spec.get("title") or ""),
            " ".join(spec.get("aliases") or []),
            str(spec.get("focus") or ""),
        ]
    )
    q_tokens = _tokenize_keywords(query_text)
    if not q_tokens:
        return fallback_excerpt[:max_chars]

    head_intro = raw_body[:1800].strip()
    budget = max_chars - len(head_intro) - 400

    scored_chunks: List[Tuple[float, int, str]] = []
    for idx, heading, content in chunks:
        h_tokens = _tokenize_keywords(heading)
        c_tokens = _tokenize_keywords(content[:3500])
        score = len(q_tokens & h_tokens) * 5.0 + len(q_tokens & c_tokens) * 1.2
        # 精确子串命中增强（如英文缩写 DPP / PFAS / Art.12）
        low_content = content.lower()
        for a in (spec.get("aliases") or [])[:6]:
            a_clean = str(a).strip().lower()
            if len(a_clean) >= 3 and a_clean in low_content:
                score += 4.0
        scored_chunks.append((score, idx, content))

    # 若全部得分为 0，回退至全局抽纲
    if not scored_chunks or max(s for s, _, _ in scored_chunks) <= 0:
        return fallback_excerpt[:max_chars]

    scored_chunks.sort(key=lambda x: (-x[0], x[1]))
    picked: List[Tuple[int, str]] = []
    used = 0
    for score, idx, content in scored_chunks:
        if score <= 0 and used > budget * 0.5:
            break
        piece = content[:6000]
        if used + len(piece) > budget and picked:
            continue
        picked.append((idx, piece))
        used += len(piece) + 4
        if used >= budget * 0.92:
            break

    # 按原文档先后顺序还原，保持阅读连贯性
    picked.sort(key=lambda x: x[0])
    body_joined = "\n\n".join(c for _, c in picked)
    return (
        f"### [按本页主题定向抽取原文] 已按「{spec.get('title')}」从全量 {len(raw_body):,} 字符中优先抽取最相关板块：\n\n"
        f"{head_intro}\n\n---\n\n{body_joined}"
    )[:max_chars]


def _extract_fact_anchors(text: str) -> List[Dict[str, str]]:
    """Extract verifiable high-risk factual anchors (regulation codes, articles, years, percentages)."""
    anchors: List[Dict[str, str]] = []
    seen: set[str] = set()

    def _add(kind: str, raw_val: str, norm_key: str) -> None:
        key = f"{kind}:{norm_key}"
        if key not in seen:
            seen.add(key)
            anchors.append({"kind": kind, "value": raw_val.strip(), "norm": norm_key})

    for m in _REG_CODE_RE.finditer(text):
        v = m.group(0).strip()
        _add("reg_code", v, re.sub(r"\s+", "", v).lower())

    for m in _EN_ARTICLE_RE.finditer(text):
        num = m.group(1).lower()
        _add("article", m.group(0).strip(), f"art:{num}")

    for m in _CN_ARTICLE_RE.finditer(text):
        n = _cn_num_to_int(m.group(1))
        if n is not None:
            _add("article", m.group(0).strip(), f"art:{n}")

    today_year = now_date()[:4]
    for m in _YEAR_RE.finditer(text):
        y = m.group(1)
        if y == today_year:
            # 当年年份常出现在“版本修订记录 (2026-11-29)”中，不误报为幻觉
            continue
        _add("year", y, y)

    for m in _PERCENT_RE.finditer(text):
        pct = m.group(1)
        _add("percent", pct, pct)

    return anchors


def _build_source_anchor_keys(source_corpus: str) -> set[str]:
    keys: set[str] = set()
    for a in _extract_fact_anchors(source_corpus):
        keys.add(f"{a['kind']}:{a['norm']}")
    # 补充原文中所有年份（含当年）避免遗漏
    for m in _YEAR_RE.finditer(source_corpus):
        keys.add(f"year:{m.group(1)}")
    return keys


def build_unified_diff_lines(old_body: str, new_body: str, max_lines: int = 240) -> Dict[str, Any]:
    """Generate structured unified diff lines (zero external frontend diff lib required)."""
    old_lines = (old_body or "").splitlines()
    new_lines = (new_body or "").splitlines()
    diff_iter = difflib.unified_diff(
        old_lines,
        new_lines,
        fromfile="修改前",
        tofile="修改后",
        n=2,
        lineterm="",
    )
    items: List[Dict[str, str]] = []
    added = 0
    removed = 0
    truncated = False

    for line in diff_iter:
        if line.startswith("---") or line.startswith("+++"):
            continue
        if line.startswith("@@"):
            kind = "hunk"
        elif line.startswith("+"):
            kind = "add"
            added += 1
        elif line.startswith("-"):
            kind = "del"
            removed += 1
        else:
            kind = "ctx"

        if len(items) < max_lines:
            items.append({"kind": kind, "text": line})
        else:
            truncated = True

    return {
        "added_lines": added,
        "removed_lines": removed,
        "truncated": truncated,
        "lines": items,
    }


def build_compile_audit_report(
    vault_root: Path,
    raw_body: str,
    outline_info: Dict[str, Any],
    written_page_records: List[Dict[str, Any]],
    failed_pages: List[Dict[str, Any]],
    is_revision_mode: bool = False,
) -> Dict[str, Any]:
    """Deterministic zero-token post-compile audit: coverage, factual grounding, shrink guard, and unified diff."""
    combined_wiki_text = "\n\n".join(r.get("new_body") or "" for r in written_page_records)
    combined_wiki_low = combined_wiki_text.lower()

    # 1. 章节 / Sheet 覆盖率检测
    sections = outline_info.get("sections") or []
    covered_sections: List[str] = []
    uncovered_sections: List[str] = []
    for sec in sections:
        sec_title = str(sec.get("title") or "").strip()
        if not sec_title:
            continue
        # 去掉前缀 "Sheet:" / "CHAPTER X —" 后提取核心词判断覆盖
        clean_title = re.sub(r"^(?:Sheet|Worksheet)\s*[:：]\s*", "", sec_title, flags=re.IGNORECASE).strip()
        sec_tokens = _tokenize_keywords(clean_title)
        if clean_title.lower() in combined_wiki_low:
            covered_sections.append(sec_title)
        elif sec_tokens and any(tok in combined_wiki_low for tok in sec_tokens):
            covered_sections.append(sec_title)
        else:
            uncovered_sections.append(sec_title)

    total_sec = len(covered_sections) + len(uncovered_sections)
    coverage_ratio = round(len(covered_sections) / total_sec, 3) if total_sec > 0 else 1.0

    # 2. 事实锚点回验 (Grounding Check) & 3. 防正文缩水 & 4. 行级 Diff
    base_source_keys = _build_source_anchor_keys(raw_body)
    unverified_anchors: List[Dict[str, Any]] = []
    shrink_warnings: List[Dict[str, Any]] = []
    page_audits: List[Dict[str, Any]] = []

    for rec in written_page_records:
        title = rec["title"]
        path = rec["path"]
        action = rec["action"]
        old_body = rec.get("old_body") or ""
        new_body = rec.get("new_body") or ""
        old_chars = len(old_body)
        new_chars = len(new_body)

        # 如果是合并旧页，把旧正文与该页其他既有来源也纳入可信锚点池，避免误报老来源中的历史事实
        allowed_keys = set(base_source_keys)
        if old_body:
            allowed_keys |= _build_source_anchor_keys(old_body)
        for src in rec.get("sources") or []:
            try:
                sp = resolve_vault_path(vault_root, src)
                if sp.exists() and sp.is_file():
                    allowed_keys |= _build_source_anchor_keys(sp.read_text(encoding="utf-8")[:60000])
            except Exception:
                pass

        # 剥离文末「版本修订记录」中的日期误报影响后核验正文锚点
        anchors = _extract_fact_anchors(new_body)
        missing_for_page: List[Dict[str, str]] = []
        for a in anchors:
            key = f"{a['kind']}:{a['norm']}"
            if key not in allowed_keys:
                missing_for_page.append({"kind": a["kind"], "value": a["value"]})
                if len(missing_for_page) >= 8:
                    break

        if missing_for_page:
            unverified_anchors.append(
                {
                    "title": title,
                    "path": path,
                    "items": missing_for_page,
                }
            )

        shrink_ratio = round(new_chars / old_chars, 2) if old_chars > 0 else 1.0
        is_shrink_warn = (
            action == "updated"
            and not is_revision_mode
            and old_chars >= 300
            and shrink_ratio < 0.6
        )
        if is_shrink_warn:
            shrink_warnings.append(
                {
                    "title": title,
                    "path": path,
                    "old_chars": old_chars,
                    "new_chars": new_chars,
                    "ratio": shrink_ratio,
                    "message": f"页面正文由 {old_chars} 字缩减至 {new_chars} 字（保留 {int(shrink_ratio * 100)}%），建议查看 Diff 核对是否丢失原有内容。",
                }
            )

        diff_info = build_unified_diff_lines(old_body, new_body) if action == "updated" else None
        page_audits.append(
            {
                "title": title,
                "path": path,
                "category": rec["category"],
                "action": action,
                "old_chars": old_chars,
                "new_chars": new_chars,
                "shrink_warning": is_shrink_warn,
                "unverified_count": len(missing_for_page),
                "diff": diff_info,
            }
        )

    return {
        "total_raw_chars": outline_info["total_chars"],
        "truncated": outline_info["truncated"],
        "total_sections": total_sec,
        "covered_sections": covered_sections,
        "uncovered_sections": uncovered_sections,
        "coverage_ratio": coverage_ratio,
        "unverified_anchors": unverified_anchors,
        "unverified_anchor_total": sum(len(x["items"]) for x in unverified_anchors),
        "shrink_warnings": shrink_warnings,
        "failed_pages": failed_pages,
        "page_audits": page_audits,
    }


def _snapshots_root(vault_root: Path) -> Path:
    return vault_root / SNAPSHOT_DIR_NAME


def _validate_compile_id(compile_id: str) -> str:
    cid = (compile_id or "").strip()
    if not _SAFE_COMPILE_ID_RE.match(cid):
        raise BadRequestError(f"非法的编译快照编号：{compile_id}")
    return cid


def create_compile_snapshot(
    vault_root: Path,
    raw_rel_path: str,
    raw_original_filename: str,
    raw_text_before: str,
    existing_target_paths: List[str],
) -> str:
    """Create a pre-compile snapshot of raw metadata and all wiki pages that may be overwritten."""
    compile_id = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    snap_dir = _snapshots_root(vault_root) / compile_id
    files_dir = snap_dir / "files"
    files_dir.mkdir(parents=True, exist_ok=True)

    (snap_dir / "raw_before.md").write_text(raw_text_before, encoding="utf-8")

    backed_up: List[Dict[str, str]] = []
    seen: set[str] = set()
    for idx, rel in enumerate(existing_target_paths):
        norm = rel.lstrip("/\\").replace("\\", "/")
        if not norm or norm in seen:
            continue
        seen.add(norm)
        abs_p = resolve_vault_path(vault_root, norm)
        if abs_p.exists() and abs_p.is_file():
            backup_name = f"page_{idx}.md"
            (files_dir / backup_name).write_text(abs_p.read_text(encoding="utf-8"), encoding="utf-8")
            backed_up.append({"path": norm, "backup_file": f"files/{backup_name}"})

    manifest = {
        "compile_id": compile_id,
        "created_at": now_timestamp(),
        "raw_path": raw_rel_path,
        "original_filename": raw_original_filename,
        "compile_summary": "",
        "backed_up_pages": backed_up,
        "created_pages": [],
        "updated_pages": [],
        "rolled_back": False,
        "rolled_back_at": "",
    }
    (snap_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    _prune_old_snapshots(vault_root)
    return compile_id


def finalize_compile_snapshot(
    vault_root: Path,
    compile_id: str,
    compile_summary: str,
    created_paths: List[str],
    updated_paths: List[str],
) -> None:
    snap_dir = _snapshots_root(vault_root) / _validate_compile_id(compile_id)
    manifest_path = snap_dir / "manifest.json"
    if not manifest_path.exists():
        return
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["compile_summary"] = compile_summary
    manifest["created_pages"] = created_paths
    manifest["updated_pages"] = updated_paths
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def _prune_old_snapshots(vault_root: Path, keep: int = MAX_KEEP_SNAPSHOTS) -> None:
    root = _snapshots_root(vault_root)
    if not root.exists():
        return
    dirs = sorted([d for d in root.iterdir() if d.is_dir()], key=lambda d: d.name, reverse=True)
    for old_dir in dirs[keep:]:
        try:
            shutil.rmtree(old_dir, ignore_errors=True)
        except Exception:
            pass


def list_compile_snapshots(vault_root: Path, limit: int = 20) -> List[Dict[str, Any]]:
    root = _snapshots_root(vault_root)
    if not root.exists():
        return []
    items: List[Dict[str, Any]] = []
    dirs = sorted([d for d in root.iterdir() if d.is_dir()], key=lambda d: d.name, reverse=True)
    for d in dirs[:limit]:
        mp = d / "manifest.json"
        if not mp.exists():
            continue
        try:
            m = json.loads(mp.read_text(encoding="utf-8"))
            items.append(
                {
                    "compile_id": m.get("compile_id", d.name),
                    "created_at": normalize_timestamp_iso(m.get("created_at", "")),
                    "raw_path": m.get("raw_path", ""),
                    "original_filename": m.get("original_filename", ""),
                    "compile_summary": m.get("compile_summary", ""),
                    "created_count": len(m.get("created_pages") or []),
                    "updated_count": len(m.get("updated_pages") or []),
                    "rolled_back": bool(m.get("rolled_back", False)),
                    "rolled_back_at": normalize_timestamp_iso(m.get("rolled_back_at", "")),
                }
            )
        except Exception:
            continue
    return items


def rollback_compile_snapshot(vault_root: Path, compile_id: str) -> Dict[str, Any]:
    """Atomically revert a previous compile run: restore overwritten wiki pages, remove newly created ones, rebuild index."""
    cid = _validate_compile_id(compile_id)
    snap_dir = _snapshots_root(vault_root) / cid
    manifest_path = snap_dir / "manifest.json"
    if not manifest_path.exists():
        raise ResourceNotFoundError(f"未找到编译快照：{cid}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("rolled_back"):
        raise BadRequestError(f"编译快照 {cid} 已执行过回滚，无需重复操作。")

    restored_pages: List[str] = []
    deleted_created_pages: List[str] = []

    # 1. 还原所有被覆盖更新的既有页面
    for item in manifest.get("backed_up_pages") or []:
        rel = str(item.get("path") or "")
        bk_rel = str(item.get("backup_file") or "")
        if not rel or not bk_rel:
            continue
        bk_path = snap_dir / bk_rel
        if bk_path.exists():
            target = resolve_vault_path(vault_root, rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(bk_path.read_text(encoding="utf-8"), encoding="utf-8")
            restored_pages.append(rel)

    # 2. 删除本次编译新建的页面
    for rel in manifest.get("created_pages") or []:
        target = resolve_vault_path(vault_root, str(rel))
        if target.exists() and target.is_file():
            target.unlink()
            deleted_created_pages.append(str(rel))

    # 3. 还原 raw/*.md 编译前状态（如之前未编译则回到待生成态）
    raw_rel = str(manifest.get("raw_path") or "")
    raw_before = snap_dir / "raw_before.md"
    if raw_rel and raw_before.exists():
        raw_target = resolve_vault_path(vault_root, raw_rel)
        if raw_target.exists():
            raw_target.write_text(raw_before.read_text(encoding="utf-8"), encoding="utf-8")

    # 4. 标记快照已回滚并同步重建目录、轻量索引与结构校验
    manifest["rolled_back"] = True
    manifest["rolled_back_at"] = now_timestamp()
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    rebuild_index_md(vault_root)
    refresh_lightweight_index(vault_root, log_event=False)
    lint_report = run_structural_lint(vault_root)

    append_daily_log(
        vault_root,
        action="rollback",
        title=f"回滚编译快照：{manifest.get('original_filename') or cid}",
        details=[
            f"快照编号：`{cid}`（来源：`{raw_rel}`）",
            f"已还原既有页面：{len(restored_pages)} 篇 | 已移除新建页面：{len(deleted_created_pages)} 篇",
            f"结构校验：{lint_report['issue_count']} 项问题",
        ],
    )

    return {
        "rolled_back": True,
        "compile_id": cid,
        "raw_path": raw_rel,
        "restored_pages": restored_pages,
        "deleted_created_pages": deleted_created_pages,
        "lint_issue_count": lint_report["issue_count"],
    }
