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

_CATEGORY_COL_HINTS = (
    "分类", "类别", "大类", "小类", "角色", "主体", "领域", "主题", "类型", "义务", "子项", "章节名称",
    "category", "role", "type", "subject", "obligation",
)
_OBLIGATION_SHEET_HINTS = ("义务", "评估", "obligation", "assessment", "compliance")
_TRIVIAL_BOOL_VALUES = {
    "是", "否", "有", "无", "y", "n", "yes", "no", "true", "false",
    "适用", "不适用", "待评估", "待确认", "无影响", "-", "/", "n/a", "na", "none",
}
_NUMERIC_OR_DATE_RE = re.compile(r"^[\d\-/.:\s%]+$")


def _detect_categorical_col_indices(headers: List[str], parsed_rows: List[List[str]]) -> Set[int]:
    """Identify classification/role columns via both general header hints and low-cardinality statistics."""
    cat_cols: Set[int] = set()
    for idx, h in enumerate(headers):
        hl = h.lower().strip()
        if idx == 0 and hl in ("行号", "row"):
            continue
        if any(hint in hl for hint in _CATEGORY_COL_HINTS):
            cat_cols.add(idx)

    if len(parsed_rows) < 4:
        return cat_cols

    for idx, h in enumerate(headers):
        if idx in cat_cols:
            continue
        hl = h.lower().strip()
        if idx == 0 and hl in ("行号", "row"):
            continue
        vals = [cells[idx].strip() for cells in parsed_rows if idx < len(cells) and cells[idx].strip()]
        if len(vals) < 4:
            continue
        distinct = set(vals)
        if not (2 <= len(distinct) <= 20):
            continue
        if (len(distinct) / len(vals)) > 0.45:
            continue
        if {v.lower() for v in distinct} <= _TRIVIAL_BOOL_VALUES:
            continue
        if all(_NUMERIC_OR_DATE_RE.match(v) for v in distinct):
            continue
        avg_len = sum(len(v) for v in distinct) / len(distinct)
        max_len = max(len(v) for v in distinct)
        if avg_len <= 24.0 and max_len <= 60:
            cat_cols.add(idx)
    return cat_cols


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


def _compile_term_pattern(term: str) -> re.Pattern:
    if re.search(r"[A-Za-z0-9]", term):
        return re.compile(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", re.IGNORECASE)
    return re.compile(re.escape(term))


def _parse_md_row_cells(row: str) -> List[str]:
    s = row.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.replace("\\|", "|").strip() for c in re.split(r"(?<!\\)\|", s)]


def _extract_terms_from_texts(texts: List[str], *, limit: int = 12) -> List[str]:
    """Extract clean English tokens + exact-mode jieba Chinese keywords (avoids noisy substring splits)."""
    terms: List[str] = []
    seen_lower: Set[str] = set()

    def _add(tok: str) -> None:
        t = tok.strip()
        tl = t.lower()
        if not t or tl in seen_lower:
            return
        seen_lower.add(tl)
        terms.append(t)

    for src_text in texts:
        if not src_text:
            continue
        for m in _EN_TERM_RE.finditer(src_text):
            w = m.group(1).strip("._-")
            if len(w) >= 2 and w.lower() not in _EN_STOPWORDS and not w.isdigit():
                _add(w)
        for tok in jieba.cut(src_text):
            t = tok.strip()
            if len(t) >= 2 and re.fullmatch(r"[\u4e00-\u9fff]+", t) and t not in _ZH_STOPWORDS:
                _add(t)
        if len(terms) >= limit:
            break

    return terms[:limit]


def _extract_tiered_keywords(question: str, rewrite_queries: List[str]) -> Tuple[List[str], List[str]]:
    """Split keywords into user-question core terms (high priority) vs LLM rewrite expansion terms (tie-breaker)."""
    core_terms = _extract_terms_from_texts([question], limit=8)
    core_lower = {t.lower() for t in core_terms}
    rewrite_only = [q for q in (rewrite_queries or []) if q and q.strip() != question.strip()][:3]
    raw_expand = _extract_terms_from_texts(rewrite_only, limit=12)
    expand_terms = [t for t in raw_expand if t.lower() not in core_lower][:8]
    return core_terms, expand_terms


def _extract_bilingual_fallback_terms(question: str, rewrite_queries: List[str]) -> List[str]:
    """Backward-compatible combined list of core + expansion terms."""
    core_terms, expand_terms = _extract_tiered_keywords(question, rewrite_queries)
    return (core_terms + expand_terms)[:12]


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
    core_patterns: List[Tuple[str, re.Pattern]],
    expand_patterns: List[Tuple[str, re.Pattern]] | None = None,
    max_passages: int = 3,
    max_chars_per_passage: int = 1200,
) -> List[Dict[str, Any]]:
    """Fallback keyword passage extraction for PDF/Word prose documents (e.g. ECHA enforcement reports)."""
    expand_patterns = expand_patterns or []
    if not core_patterns and not expand_patterns:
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
        score = sum(5 for _, pat in core_patterns if pat.search(txt)) + sum(
            1 for _, pat in expand_patterns if pat.search(txt)
        )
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


def _score_table_rows_by_keywords(
    tbl: Dict[str, Any],
    core_patterns: List[Tuple[str, re.Pattern]],
    expand_patterns: List[Tuple[str, re.Pattern]],
    rewrite_clause_patterns: List[Tuple[str, re.Pattern]],
    max_rows_per_table: int,
) -> Tuple[List[str], int, float]:
    """Score table rows with core-term gating, table-local IDF specificity, and category-column boosting."""
    rows = tbl.get("rows") or []
    if not rows:
        return [], 0, 0.0

    headers = _parse_md_row_cells(tbl.get("header") or "")
    parsed_rows = [_parse_md_row_cells(r) for r in rows]
    cat_col_indices = _detect_categorical_col_indices(headers, parsed_rows)

    n_rows = len(rows)
    if core_patterns:
        # Compute table-local document frequency for each core term so ubiquitous terms
        # (e.g. "PPWR" / "欧盟" appearing in 100% of rows) cannot drown out specific roles like "进口商".
        term_dfs: Dict[str, int] = {}
        for term, pat in core_patterns:
            term_dfs[term] = sum(1 for r in rows if pat.search(r))

        specific_core_terms: Set[str] = {
            term for term, df in term_dfs.items() if df > 0 and (n_rows <= 3 or (df / n_rows) < 0.7)
        }

        # When a multi-term query (e.g. "欧盟PPWR进口商...") hits 0 rows on the specific subject ("进口商")
        # and ONLY matches ubiquitous document-wide words ("PPWR"/"欧盟" in >=85% of rows), skip flooding
        # this table with generic rows so 1-hop cross-sheet joins from matched obligation sheets can fill it cleanly.
        if (
            len(core_patterns) >= 2
            and n_rows >= 8
            and not specific_core_terms
            and any(df == 0 for df in term_dfs.values())
            and all((df == 0 or (df / n_rows) >= 0.85) for df in term_dfs.values())
        ):
            return [], 0, 0.0

        scored_rows: List[Tuple[float, int, str]] = []
        for row_idx, row in enumerate(rows):
            hit_core_terms = [term for term, pat in core_patterns if pat.search(row)]
            if not hit_core_terms:
                continue
            # If the table has specific core-term hits (e.g. "进口商" in 4/31 rows),
            # drop rows that only matched ubiquitous terms (e.g. "PPWR" in 31/31 rows).
            if specific_core_terms and not any(t in specific_core_terms for t in hit_core_terms):
                continue

            cells = parsed_rows[row_idx]
            score = 0.0
            for term in hit_core_terms:
                df_ratio = term_dfs[term] / max(1, n_rows)
                # Specific core term scores up to ~30; ubiquitous term scores ~10.
                score += 10.0 + 20.0 * (1.0 - df_ratio)

            # Boost when core term matches directly inside a classification / role / category column
            for col_idx in cat_col_indices:
                if col_idx >= len(cells):
                    continue
                cell_val = cells[col_idx]
                if not cell_val:
                    continue
                cell_low = cell_val.lower()
                for term, pat in core_patterns:
                    if term not in hit_core_terms:
                        continue
                    if pat.search(cell_val):
                        score += 15.0
                        tl = term.lower()
                        if cell_low == tl or cell_low.startswith(tl):
                            score += 15.0

            # Low-weight tie-breakers from LLM rewrite expansion (only applied after core gate passed!)
            for _, pat in expand_patterns:
                if pat.search(row):
                    score += 1.0
            for _, pat in rewrite_clause_patterns:
                if pat.search(row):
                    score += 2.0

            scored_rows.append((score, row_idx, row))

        if scored_rows:
            scored_rows.sort(key=lambda x: (-x[0], x[1]))
            top_score = scored_rows[0][0]
            return [r for _, _, r in scored_rows[:max_rows_per_table]], len(scored_rows), top_score

        return [], 0, 0.0

    # No core_terms in user question (rare, e.g. all stopwords) -> fall back gently to expand_patterns
    if expand_patterns:
        scored_rows = []
        for row_idx, row in enumerate(rows):
            sc = float(sum(1 for _, pat in expand_patterns if pat.search(row)))
            if sc > 0:
                scored_rows.append((sc, row_idx, row))
        if scored_rows:
            scored_rows.sort(key=lambda x: (-x[0], x[1]))
            return [r for _, _, r in scored_rows[:max_rows_per_table]], len(scored_rows), scored_rows[0][0]

    return [], 0, 0.0


def drilldown_raw_sources(
    vault_root: Path,
    raw_paths: List[str],
    question: str,
    rewrite_queries: List[str],
    max_rows_per_table: int = 25,
    max_chars_per_article: int = 3600,
) -> Dict[str, Any]:
    """Dual-mode raw drill-down: Markdown tables (Excel/Word/PPTX) + Statutory PDF/prose Article extraction."""
    # Decouple explicit anchors in the user's original question from LLM-inferred rewrite anchors.
    # Rewrite-inferred clauses (e.g. "Article 18") or generic prefixes (e.g. "PPWR-OBL") must NEVER
    # disable keyword/category matching on structured tables when the user asked a topic/role question!
    user_clauses = extract_clause_numbers(question)
    user_code_ids = extract_code_ids(question)

    rewrite_only_text = " ".join(
        q for q in (rewrite_queries or []) if q and q.strip() != question.strip()
    )
    user_clause_low = {c.lower() for c in user_clauses}
    user_code_up = {cid.upper() for cid in user_code_ids}

    rewrite_clauses = [
        c for c in extract_clause_numbers(rewrite_only_text) if c.lower() not in user_clause_low
    ]
    # Only accept rewrite-inferred code IDs that contain at least one digit (e.g. PPWR-OBL-012),
    # preventing generic prefixes like "PPWR-OBL" or "EU-PPWR" from matching the entire table!
    rewrite_code_ids = [
        cid
        for cid in extract_code_ids(rewrite_only_text)
        if cid.upper() not in user_code_up and re.search(r"\d", cid)
    ]

    all_clauses = user_clauses + rewrite_clauses
    all_code_ids = user_code_ids + rewrite_code_ids

    user_clause_patterns = [(c, _clause_regex(c)) for c in user_clauses]
    user_code_patterns = [(cid, _code_regex(cid)) for cid in user_code_ids]
    rewrite_clause_patterns = [(c, _clause_regex(c)) for c in rewrite_clauses]
    rewrite_code_patterns = [(cid, _code_regex(cid)) for cid in rewrite_code_ids]

    has_user_explicit_anchor = bool(user_clause_patterns or user_code_patterns)

    core_terms: List[str] = []
    expand_terms: List[str] = []
    fallback_terms: List[str] = []
    core_patterns: List[Tuple[str, re.Pattern]] = []
    expand_patterns: List[Tuple[str, re.Pattern]] = []

    if not has_user_explicit_anchor:
        core_terms, expand_terms = _extract_tiered_keywords(question, rewrite_queries)
        fallback_terms = (core_terms + expand_terms)[:12]
        core_patterns = [(t, _compile_term_pattern(t)) for t in core_terms]
        expand_patterns = [(t, _compile_term_pattern(t)) for t in expand_terms]

    evidence_entries: List[Dict[str, Any]] = []
    hit_summary: List[Dict[str, Any]] = []
    seen_raw: Set[str] = set()
    seq_order = 0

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
            score_by_table: Dict[int, float] = {}
            joined_clauses: List[str] = []
            keyword_join_source_tables: Set[int] = set()

            for t_idx, tbl in enumerate(tables):
                if "填写说明" in tbl["section"]:
                    continue

                if has_user_explicit_anchor:
                    all_hits: List[str] = []
                    for row in tbl["rows"]:
                        is_hit = False
                        if user_clause_patterns and any(pat.search(row) for _, pat in user_clause_patterns):
                            is_hit = True
                        if user_code_patterns and any(pat.search(row) for _, pat in user_code_patterns):
                            is_hit = True
                            for c_num in extract_clause_numbers(row):
                                if c_num.lower() not in {x.lower() for x in user_clauses} and c_num.lower() not in {x.lower() for x in joined_clauses}:
                                    joined_clauses.append(c_num)
                        if is_hit:
                            all_hits.append(row)
                    if all_hits:
                        total_matched_by_table[t_idx] = len(all_hits)
                        matched_by_table[t_idx] = all_hits[:max_rows_per_table]
                        score_by_table[t_idx] = 100.0
                else:
                    kw_rows, kw_total, kw_score = _score_table_rows_by_keywords(
                        tbl=tbl,
                        core_patterns=core_patterns,
                        expand_patterns=expand_patterns,
                        rewrite_clause_patterns=rewrite_clause_patterns,
                        max_rows_per_table=max_rows_per_table,
                    )
                    if kw_rows:
                        total_matched_by_table[t_idx] = kw_total
                        matched_by_table[t_idx] = kw_rows
                        sec_low = tbl["section"].lower()
                        obl_bonus = 15.0 if any(h in sec_low for h in _OBLIGATION_SHEET_HINTS) else 0.0
                        score_by_table[t_idx] = kw_score + obl_bonus
                        # 1-hop cross-sheet join: if a focused set of rows in any structured sheet (>=4 rows) matched,
                        # pull referenced Art.N rows from sibling sheets automatically (without depending on sheet name).
                        if (obl_bonus > 0 or len(tbl["rows"]) >= 4) and 1 <= kw_total <= 15:
                            keyword_join_source_tables.add(t_idx)
                            for row in kw_rows:
                                for c_num in extract_clause_numbers(row):
                                    if c_num.lower() not in {x.lower() for x in joined_clauses}:
                                        joined_clauses.append(c_num)
                    elif rewrite_clause_patterns or rewrite_code_patterns:
                        # Gentle fallback for cross-lingual tables where Chinese core_terms had 0 hits
                        rw_hits: List[str] = []
                        for row in tbl["rows"]:
                            if any(pat.search(row) for _, pat in rewrite_clause_patterns) or any(
                                pat.search(row) for _, pat in rewrite_code_patterns
                            ):
                                rw_hits.append(row)
                        if rw_hits:
                            total_matched_by_table[t_idx] = len(rw_hits)
                            matched_by_table[t_idx] = rw_hits[:max_rows_per_table]
                            score_by_table[t_idx] = 5.0

            if joined_clauses:
                join_pats = [_clause_regex(c) for c in joined_clauses[:12]]
                for t_idx, tbl in enumerate(tables):
                    if "填写说明" in tbl["section"]:
                        continue
                    if not has_user_explicit_anchor and t_idx in keyword_join_source_tables:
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
                    if existing_rows and extra_found > 0:
                        prev_total = total_matched_by_table.get(t_idx, len(matched_by_table.get(t_idx, [])))
                        total_matched_by_table[t_idx] = prev_total + extra_found
                        matched_by_table[t_idx] = existing_rows
                        if t_idx not in score_by_table:
                            score_by_table[t_idx] = 12.0

            if matched_by_table:
                # Emit one focused evidence block per matched sheet, ranked highest-relevance first,
                # so high-confidence obligation sheets (e.g. Sheet: 合规义务评估) are never starved
                # by a giant sibling sheet or PDF block during context packing!
                ordered_t_indices = sorted(
                    matched_by_table.keys(),
                    key=lambda idx: (-score_by_table.get(idx, 0.0), idx),
                )
                for t_idx in ordered_t_indices:
                    rows = matched_by_table[t_idx]
                    tbl = tables[t_idx]
                    total_cnt = total_matched_by_table.get(t_idx, len(rows))
                    truncated = total_cnt > len(rows)

                    block_lines = [f"=== 原始台账精准匹配行（来源文件：{orig_name}） ==="]
                    if has_user_explicit_anchor and user_clauses:
                        block_lines.append(
                            f"- 归一化条款锚点：{', '.join(f'Art.{c} / 第{c}条' for c in user_clauses)}"
                        )
                    if has_user_explicit_anchor and user_code_ids:
                        block_lines.append(f"- 精确编号锚点：{', '.join(user_code_ids)}")
                    if not has_user_explicit_anchor and core_terms:
                        block_lines.append(f"- 核心主题词命中：{', '.join(core_terms)}")
                    if joined_clauses:
                        block_lines.append(
                            f"- 跨表 1 跳联动展开条款：{', '.join(f'Art.{c}' for c in joined_clauses[:12])}"
                        )
                    block_lines.append("")

                    if truncated:
                        block_lines.append(
                            f"#### {tbl['section']}（共命中 {total_cnt} 行，当前展示最相关的前 {len(rows)} 行，其余 {total_cnt - len(rows)} 行已截断省略）"
                        )
                    else:
                        block_lines.append(f"#### {tbl['section']}（命中 {len(rows)} 行）")
                    block_lines.append(tbl["header"])
                    block_lines.append(tbl["sep"])
                    block_lines.extend(rows)

                    block_text = "\n".join(block_lines).strip()
                    sheet_score = score_by_table.get(t_idx, 0.0)
                    evidence_entries.append(
                        {
                            "kind": "table",
                            "priority": 1000.0 + sheet_score,
                            "seq": seq_order,
                            "raw_path": raw_rel,
                            "original_filename": orig_name,
                            "section": tbl["section"],
                            "header": tbl["header"],
                            "sep": tbl["sep"],
                            "rows": rows,
                            "text": block_text,
                        }
                    )
                    seq_order += 1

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
                            "_priority": 1000.0 + sheet_score,
                        }
                    )

                continue

        # =====================================================================
        # MODE B: 官方法规 PDF / 纯文本文档条款段落按页精准抽取（Article N / 第N条）
        # =====================================================================
        prose_passages: List[Dict[str, Any]] = []
        if all_clauses:
            want_keys = {c.lower() for c in all_clauses}
            parsed_articles = _parse_prose_articles(body)
            by_key: Dict[str, List[Dict[str, Any]]] = {}
            for art in parsed_articles:
                if art["clause_key"] in want_keys:
                    by_key.setdefault(art["clause_key"], []).append(art)

            for c in all_clauses:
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
        elif core_patterns or expand_patterns:
            prose_passages = _search_prose_passages_by_keywords(
                body,
                core_patterns,
                expand_patterns,
                max_passages=3,
            )

        if prose_passages:
            block_lines = [f"=== 官方法规原文条款段落（来源文件：{orig_name}） ==="]
            if all_clauses:
                block_lines.append(f"- 命中法条锚点：{', '.join(f'Article {c} / 第{c}条' for c in all_clauses)}")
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
                        "_priority": 500.0 if user_clauses else 200.0,
                    }
                )
            evidence_entries.append(
                {
                    "kind": "passage",
                    "priority": 500.0 if user_clauses else 200.0,
                    "seq": seq_order,
                    "raw_path": raw_rel,
                    "original_filename": orig_name,
                    "section": prose_passages[0]["section"],
                    "text": "\n".join(block_lines).strip(),
                }
            )
            seq_order += 1

    # Order evidence entries so structured high-confidence tables come BEFORE long prose PDF passages
    evidence_entries.sort(key=lambda e: (-e["priority"], e["seq"]))
    hit_summary.sort(key=lambda h: -float(h.get("_priority", 0.0)))
    for h in hit_summary:
        h.pop("_priority", None)

    evidence_blocks = [e["text"] for e in evidence_entries]

    return {
        "anchors": {
            "clauses": all_clauses,
            "code_ids": all_code_ids,
            "fallback_terms": fallback_terms,
            "core_terms": core_terms,
        },
        "evidence_blocks": evidence_blocks,
        "evidence_items": evidence_entries,
        "hits": hit_summary,
    }
