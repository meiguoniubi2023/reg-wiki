from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

import jieba

from app.repositories.vault_repo import parse_frontmatter, resolve_vault_path

_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}

_ZH_STOPWORDS = {
    "哪些", "什么", "东西", "对应", "合规义务", "合规", "义务", "要求", "规定", "条款",
    "请问", "怎么", "如何", "是否", "相关", "一下", "多少", "有没有", "需要", "应该",
    "以及", "关于", "具体", "详细", "说明", "介绍", "内容", "主要", "包括", "属于",
    "这个", "那个", "我们", "公司", "企业", "法规", "法律", "标准", "条例", "解读",
    "评估", "关联", "引用", "涉及", "里面", "其中", "如果", "可以", "必须", "应当",
}

_EN_STOPWORDS = {
    "what", "which", "where", "when", "why", "how", "does", "do", "is", "are", "was",
    "were", "the", "and", "for", "with", "from", "that", "this", "these", "those",
    "about", "into", "under", "article", "art", "row", "sheet", "regulation", "directive",
}


def _cn_to_int(cn: str) -> int | None:
    cn = cn.strip()
    if not cn:
        return None
    if cn.isdigit():
        return int(cn)
    total = 0
    current = 0
    has_unit = False
    for ch in cn:
        if ch in _CN_DIGITS:
            current = _CN_DIGITS[ch]
        elif ch == "十":
            has_unit = True
            total += (current if current > 0 else 1) * 10
            current = 0
        elif ch == "百":
            has_unit = True
            total += (current if current > 0 else 1) * 100
            current = 0
        else:
            return None
    total += current
    return total if (total > 0 or has_unit) else None


_CLAUSE_CN_RE = re.compile(r"第\s*([0-9]+|[零一二两三四五六七八九十百]+)\s*([A-Za-z])?\s*[条章节款]")
_CLAUSE_EN_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:Art\.?|Article)\s*([0-9]+(?:\.[0-9]+)?[A-Za-z]?)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_CODE_ID_RE = re.compile(
    r"(?<![A-Za-z0-9])([A-Za-z]{2,12}-[A-Za-z0-9]{1,10}(?:-[A-Za-z0-9]{1,10})?)(?![A-Za-z0-9])"
)
_EN_TERM_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9/._-]{1,20})(?![A-Za-z0-9])")

# 独立成行的欧盟英文条款标题或中文条款标题（用于 PDF/Word 纯文本法条段落抽取）
_PROSE_EN_ART_HEAD_RE = re.compile(
    r"^(?:#{1,4}\s*)?Article\s+([0-9]+(?:\.[0-9]+)?[A-Za-z]?)(?:\s*[:.\-–—]\s*(.*))?$",
    re.IGNORECASE,
)
_PROSE_CN_ART_HEAD_RE = re.compile(
    r"^(?:#{1,4}\s*)?第\s*([0-9]+|[零一二两三四五六七八九十百]+)\s*([A-Za-z])?\s*条(?:\s*(.*))?$"
)
_PROSE_STRUCT_STOP_RE = re.compile(
    r"^(?:#{1,4}\s*)?(?:CHAPTER\s+[IVXLCDM0-9]+|SECTION\s+[0-9]+|ANNEX\s+[IVXLCDM0-9]+|第[一二三四五六七八九十百0-9]+[章编节])\b",
    re.IGNORECASE,
)


def extract_clause_numbers(text: str) -> List[str]:
    found: List[str] = []
    seen_lower: Set[str] = set()
    for m in _CLAUSE_CN_RE.finditer(text):
        num = _cn_to_int(m.group(1))
        suffix = (m.group(2) or "").lower()
        if num is not None:
            val = f"{num}{suffix}"
            if val.lower() not in seen_lower:
                seen_lower.add(val.lower())
                found.append(val)
    for m in _CLAUSE_EN_RE.finditer(text):
        val = m.group(1).strip()
        if val and val.lower() not in seen_lower:
            seen_lower.add(val.lower())
            found.append(val)
    return found


def extract_code_ids(text: str) -> List[str]:
    ids: List[str] = []
    for m in _CODE_ID_RE.finditer(text):
        code = m.group(1).strip()
        if code.upper() not in {x.upper() for x in ids}:
            ids.append(code)
    return ids


def _extract_bilingual_fallback_terms(question: str, rewrite_queries: List[str]) -> List[str]:
    """Extract clean English acronyms (PFAS/DPP/QR/RoHS/REACH) + jieba Chinese keywords."""
    terms: List[str] = []
    seen_lower: Set[str] = set()

    def _add(tok: str) -> None:
        t = tok.strip()
        tl = t.lower()
        if not t or tl in seen_lower:
            return
        seen_lower.add(tl)
        terms.append(t)

    for src_text in [question] + (rewrite_queries or [])[:3]:
        for m in _EN_TERM_RE.finditer(src_text):
            w = m.group(1).strip("._-")
            if len(w) >= 2 and w.lower() not in _EN_STOPWORDS and not w.isdigit():
                _add(w)

    for src_text in [question] + (rewrite_queries or [])[:2]:
        for tok in jieba.cut_for_search(src_text):
            t = tok.strip()
            if len(t) >= 2 and re.fullmatch(r"[\u4e00-\u9fff]+", t) and t not in _ZH_STOPWORDS:
                _add(t)

    return terms[:12]


def _clause_regex(num: str) -> re.Pattern:
    escaped = re.escape(num)
    return re.compile(
        rf"(?<![A-Za-z0-9])(?:Art\.?\s*|Article\s*|第\s*){escaped}(?:\s*[条章节款])?(?![A-Za-z0-9])",
        re.IGNORECASE,
    )


def _code_regex(code: str) -> re.Pattern:
    return re.compile(rf"(?<![A-Za-z0-9]){re.escape(code)}(?![A-Za-z0-9])", re.IGNORECASE)


def _parse_markdown_tables(body: str) -> List[Dict[str, Any]]:
    lines = body.splitlines()
    tables: List[Dict[str, Any]] = []
    current_section = "正文"
    i = 0
    n = len(lines)

    while i < n:
        stripped = lines[i].strip()
        if stripped.startswith("## "):
            current_section = stripped[3:].strip()
            i += 1
            continue
        if stripped.startswith("|") and i + 1 < n and re.match(r"^\|\s*:?-{2,}", lines[i + 1].strip()):
            header_line = stripped
            sep_line = lines[i + 1].strip()
            rows: List[str] = []
            j = i + 2
            while j < n and lines[j].strip().startswith("|"):
                rows.append(lines[j].strip())
                j += 1
            tables.append({"section": current_section, "header": header_line, "sep": sep_line, "rows": rows})
            i = j
            continue
        i += 1

    return tables


def _match_prose_article_heading(line: str) -> Tuple[str, str] | None:
    """Return (normalized_clause_id, heading_label) if line starts a standalone Article heading."""
    s = line.strip()
    if not s or len(s) > 140:
        return None
    m_en = _PROSE_EN_ART_HEAD_RE.match(s)
    if m_en:
        cid = m_en.group(1).strip()
        return cid.lower(), f"Article {cid}"
    m_cn = _PROSE_CN_ART_HEAD_RE.match(s)
    if m_cn:
        num = _cn_to_int(m_cn.group(1))
        suffix = (m_cn.group(2) or "").lower()
        if num is not None:
            cid = f"{num}{suffix}"
            return cid.lower(), f"第{cid}条"
    return None


def _parse_prose_articles(body: str) -> List[Dict[str, Any]]:
    """Parse standalone Article N / 第N条 blocks with exact [Page N] tracking for EU/CN statutory PDFs."""
    lines = body.splitlines()
    articles: List[Dict[str, Any]] = []
    current_page = ""
    active: Dict[str, Any] | None = None

    def _flush() -> None:
        nonlocal active
        if active is not None:
            text = "\n".join(active["lines"]).strip()
            if text:
                active["text"] = text
                articles.append(active)
            active = None

    for line in lines:
        s = line.strip()
        if s.startswith("## [Page "):
            current_page = s.replace("## ", "").strip("[] ")
            if active is not None:
                active["end_page"] = current_page
                active["lines"].append(f"\n> — {current_page} —\n")
            continue

        head = _match_prose_article_heading(s)
        if head:
            _flush()
            cid_lower, label = head
            active = {
                "clause_key": cid_lower,
                "label": label,
                "start_page": current_page,
                "end_page": current_page,
                "lines": [s],
            }
            continue

        if active is not None:
            if _PROSE_STRUCT_STOP_RE.match(s) and len(active["lines"]) > 1:
                _flush()
                continue
            active["lines"].append(line)

    _flush()
    return articles


def _search_prose_passages_by_keywords(
    body: str,
    fallback_patterns: List[Tuple[str, re.Pattern]],
    max_passages: int = 3,
    max_chars_per_passage: int = 1200,
) -> List[Dict[str, Any]]:
    """Fallback keyword passage extraction for PDF/Word prose documents (e.g. ECHA enforcement reports)."""
    if not fallback_patterns:
        return []
    lines = body.splitlines()
    sections: List[Tuple[str, str]] = []
    current_sec = "正文"
    buf: List[str] = []

    for line in lines:
        s = line.strip()
        if s.startswith("## "):
            if buf:
                sections.append((current_sec, "\n".join(buf).strip()))
                buf = []
            current_sec = s[3:].strip()
        elif not s.startswith("|"):
            buf.append(line)
    if buf:
        sections.append((current_sec, "\n".join(buf).strip()))

    scored: List[Tuple[int, int, str, str]] = []
    for idx, (sec, txt) in enumerate(sections):
        if len(txt) < 30:
            continue
        score = sum(1 for _, pat in fallback_patterns if pat.search(txt))
        if score > 0:
            scored.append((score, idx, sec, txt))

    if not scored:
        return []
    scored.sort(key=lambda x: (-x[0], x[1]))

    passages: List[Dict[str, Any]] = []
    for _, _, sec, txt in scored[:max_passages]:
        truncated = len(txt) > max_chars_per_passage
        snippet = txt[:max_chars_per_passage] + ("\n\n...（段落较长，已截断）" if truncated else "")
        passages.append({"section": sec, "content": snippet, "truncated": truncated})
    return passages


def drilldown_raw_sources(
    vault_root: Path,
    raw_paths: List[str],
    question: str,
    rewrite_queries: List[str],
    max_rows_per_table: int = 25,
    max_chars_per_article: int = 3600,
) -> Dict[str, Any]:
    """Dual-mode raw drill-down: Markdown tables (Excel/Word/PPTX) + Statutory PDF/prose Article extraction."""
    combined_query = " ".join([question] + (rewrite_queries or []))
    clauses = extract_clause_numbers(combined_query)
    code_ids = extract_code_ids(combined_query)

    clause_patterns = [(c, _clause_regex(c)) for c in clauses]
    code_patterns = [(cid, _code_regex(cid)) for cid in code_ids]

    fallback_terms: List[str] = []
    fallback_patterns: List[Tuple[str, re.Pattern]] = []
    if not clause_patterns and not code_patterns:
        fallback_terms = _extract_bilingual_fallback_terms(question, rewrite_queries)
        for ft in fallback_terms:
            if re.search(r"[A-Za-z0-9]", ft):
                fallback_patterns.append(
                    (ft, re.compile(rf"(?<![A-Za-z0-9]){re.escape(ft)}(?![A-Za-z0-9])", re.IGNORECASE))
                )
            else:
                fallback_patterns.append((ft, re.compile(re.escape(ft))))

    evidence_blocks: List[str] = []
    hit_summary: List[Dict[str, Any]] = []
    seen_raw: Set[str] = set()

    for raw_rel in raw_paths:
        if not raw_rel or raw_rel in seen_raw:
            continue
        seen_raw.add(raw_rel)

        try:
            raw_file = resolve_vault_path(vault_root, raw_rel)
        except Exception:
            continue
        if not raw_file.exists():
            continue

        meta, body = parse_frontmatter(raw_file.read_text(encoding="utf-8"))
        orig_name = str(meta.get("original_filename") or raw_file.name)
        ext_path = str(meta.get("external_path") or "")
        tables = _parse_markdown_tables(body)

        # =====================================================================
        # MODE A: 结构化 Markdown 表格精准下钻（Excel / Word 表 / PPTX 表）
        # =====================================================================
        if tables:
            matched_by_table: Dict[int, List[str]] = {}
            total_matched_by_table: Dict[int, int] = {}
            joined_clauses: List[str] = []

            for t_idx, tbl in enumerate(tables):
                if "填写说明" in tbl["section"]:
                    continue

                if clause_patterns or code_patterns:
                    all_hits: List[str] = []
                    for row in tbl["rows"]:
                        is_hit = False
                        if clause_patterns and any(pat.search(row) for _, pat in clause_patterns):
                            is_hit = True
                        if code_patterns and any(pat.search(row) for _, pat in code_patterns):
                            is_hit = True
                            for c_num in extract_clause_numbers(row):
                                if c_num.lower() not in {x.lower() for x in clauses} and c_num.lower() not in {x.lower() for x in joined_clauses}:
                                    joined_clauses.append(c_num)
                        if is_hit:
                            all_hits.append(row)
                    if all_hits:
                        total_matched_by_table[t_idx] = len(all_hits)
                        matched_by_table[t_idx] = all_hits[:max_rows_per_table]
                elif fallback_patterns:
                    scored_rows: List[Tuple[int, int, str]] = []
                    for row_idx, row in enumerate(tbl["rows"]):
                        score = sum(1 for _, pat in fallback_patterns if pat.search(row))
                        if score > 0:
                            scored_rows.append((score, row_idx, row))
                    if scored_rows:
                        scored_rows.sort(key=lambda x: (-x[0], x[1]))
                        total_matched_by_table[t_idx] = len(scored_rows)
                        matched_by_table[t_idx] = [r for _, _, r in scored_rows[:max_rows_per_table]]

            if joined_clauses:
                join_pats = [_clause_regex(c) for c in joined_clauses[:12]]
                for t_idx, tbl in enumerate(tables):
                    if "填写说明" in tbl["section"]:
                        continue
                    existing_rows = list(matched_by_table.get(t_idx, []))
                    existing_set = set(existing_rows)
                    extra_found = 0
                    for row in tbl["rows"]:
                        if row in existing_set:
                            continue
                        if any(pat.search(row) for pat in join_pats):
                            extra_found += 1
                            if len(existing_rows) < max_rows_per_table:
                                existing_rows.append(row)
                                existing_set.add(row)
                    if existing_rows:
                        prev_total = total_matched_by_table.get(t_idx, len(matched_by_table.get(t_idx, [])))
                        total_matched_by_table[t_idx] = prev_total + extra_found
                        matched_by_table[t_idx] = existing_rows

            if matched_by_table:
                block_lines = [f"=== 原始台账精准匹配行（来源文件：{orig_name}） ==="]
                if clauses:
                    block_lines.append(f"- 归一化条款锚点：{', '.join(f'Art.{c} / 第{c}条' for c in clauses)}")
                if code_ids:
                    block_lines.append(f"- 精确编号锚点：{', '.join(code_ids)}")
                if joined_clauses:
                    block_lines.append(f"- 跨表 1 跳联动展开条款：{', '.join(f'Art.{c}' for c in joined_clauses)}")
                block_lines.append("")

                for t_idx, rows in matched_by_table.items():
                    tbl = tables[t_idx]
                    total_cnt = total_matched_by_table.get(t_idx, len(rows))
                    truncated = total_cnt > len(rows)
                    if truncated:
                        block_lines.append(
                            f"#### {tbl['section']}（共命中 {total_cnt} 行，当前展示最相关的前 {len(rows)} 行，其余 {total_cnt - len(rows)} 行已截断省略）"
                        )
                    else:
                        block_lines.append(f"#### {tbl['section']}（命中 {len(rows)} 行）")
                    block_lines.append(tbl["header"])
                    block_lines.append(tbl["sep"])
                    block_lines.extend(rows)
                    block_lines.append("")

                    hit_summary.append(
                        {
                            "kind": "table",
                            "raw_path": raw_rel,
                            "original_filename": orig_name,
                            "external_path": ext_path,
                            "section": tbl["section"],
                            "row_count": len(rows),
                            "total_matched": total_cnt,
                            "truncated": truncated,
                            "header": tbl["header"],
                            "rows": rows,
                            "content": "",
                        }
                    )

                evidence_blocks.append("\n".join(block_lines).strip())
                continue

        # =====================================================================
        # MODE B: 官方法规 PDF / 纯文本文档条款段落按页精准抽取（Article N / 第N条）
        # =====================================================================
        prose_passages: List[Dict[str, Any]] = []
        if clauses:
            want_keys = {c.lower() for c in clauses}
            parsed_articles = _parse_prose_articles(body)
            by_key: Dict[str, List[Dict[str, Any]]] = {}
            for art in parsed_articles:
                if art["clause_key"] in want_keys:
                    by_key.setdefault(art["clause_key"], []).append(art)

            for c in clauses:
                candidates_art = by_key.get(c.lower()) or []
                if not candidates_art:
                    continue
                # 若同时命中目录行（极短）与正文条文（较长），优先保留实质条文
                substantive = [a for a in candidates_art if len(a["text"]) >= 160]
                chosen = substantive if substantive else candidates_art
                for a in chosen[:2]:
                    sp = a.get("start_page") or ""
                    ep = a.get("end_page") or ""
                    page_tag = sp if (sp == ep or not ep) else f"{sp}–{ep.replace('Page ', '')}"
                    sec_label = f"{a['label']} ({page_tag})" if page_tag else a["label"]
                    raw_txt = a["text"]
                    truncated = len(raw_txt) > max_chars_per_article
                    content_md = raw_txt[:max_chars_per_article] + ("\n\n...（条文较长，已截断尾部）" if truncated else "")
                    prose_passages.append({"section": sec_label, "content": content_md, "truncated": truncated})
        elif fallback_patterns:
            prose_passages = _search_prose_passages_by_keywords(body, fallback_patterns, max_passages=3)

        if prose_passages:
            block_lines = [f"=== 官方法规原文条款段落（来源文件：{orig_name}） ==="]
            if clauses:
                block_lines.append(f"- 命中法条锚点：{', '.join(f'Article {c} / 第{c}条' for c in clauses)}")
            block_lines.append("")
            for psg in prose_passages:
                block_lines.append(f"#### {psg['section']}")
                block_lines.append(psg["content"])
                block_lines.append("")
                hit_summary.append(
                    {
                        "kind": "passage",
                        "raw_path": raw_rel,
                        "original_filename": orig_name,
                        "external_path": ext_path,
                        "section": psg["section"],
                        "row_count": 1,
                        "total_matched": 1,
                        "truncated": psg["truncated"],
                        "header": "",
                        "rows": [],
                        "content": psg["content"],
                    }
                )
            evidence_blocks.append("\n".join(block_lines).strip())

    return {
        "anchors": {"clauses": clauses, "code_ids": code_ids, "fallback_terms": fallback_terms},
        "evidence_blocks": evidence_blocks,
        "hits": hit_summary,
    }
