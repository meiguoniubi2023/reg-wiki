from __future__ import annotations

import asyncio
import copy
import re
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

from app.clients.ark_client import llm_client
from app.core.config import settings
from app.core.guard import (
    acquire_llm_concurrency_slot,
    check_and_consume_query_rate_limit,
    check_daily_budget,
    record_llm_usage,
    release_llm_concurrency_slot,
)
from app.repositories.vault_repo import (
    WIKILINK_RE,
    estimate_tokens,
    list_raw_sources,
    list_wiki_pages,
    parse_frontmatter,
    read_frontmatter_header_only,
    resolve_vault_path,
)
from app.services.drilldown_service import (
    drilldown_raw_sources,
    extract_clause_numbers,
    extract_code_ids,
)
from app.services.indexer_service import hybrid_search

REWRITE_SYSTEM_PROMPT = """你是企业法规知识库的口语化检索路由助手。
你会看到用户的口语化/业务场景提问，以及当前知识库的主索引 `wiki/index.md`（含页面标题与别名）。
请完成两件事：
1. 将用户的口语化表达转化为 2~3 条规范合规检索子句（含法律术语与核心关键词；若涉及具体条款号如“第12条”，请同时保留中文和 `Art.12` 格式）；
2. 从 `wiki/index.md` 中挑选出最可能包含答案的 0~6 个精确页面标题（必须与 index.md 中 `[[Page Title]]` 完全一致）。

只输出合法 JSON：
{
  "normalized_intent": "规范化后的合规问题描述",
  "search_queries": ["检索词1", "检索词2"],
  "selected_titles": ["精确页面标题1", "精确页面标题2"]
}
"""

ANSWER_SYSTEM_PROMPT = """你是严谨、专业的企业内部法规合规顾问，严格基于已检索到的企业内部法规资料与原始台账明细作答。
必须遵守以下规则：
1. 【内部库唯一主依据】只依据下方提供的「内部法规资料」和「原始台账精准匹配行」作答，严禁使用外部通用记忆编造内部未收录的条款编号、生效日期、罚款数额或内部流程。
2. 【明细完整性与英文原条文解读】
   - 如果下方提供了「原始台账精准匹配行」（例如 Excel 中针对某条款号如 Art.12 或某义务编号如 PPWR-OBL-012 的跨表精确命中行），必须**逐条完整列出所有命中的合规义务与章节解读**（含系统编号、分类/领域、行号及要求要点），不可遗漏任何一条。
   - 如果下方提供了「官方法规原文条款段落」（例如从英文官方 PDF 按页精准抽取的 `Article 7` 原文），请用**专业、准确的简体中文**全面解读该条款的核心法定义务、适用范围与豁免/期限，并在关键术语旁适当保留英文原词与原始条款号/页码（如 `Article 7, Page 34`）。
3. 【诚实拒答边界】如果检索到的资料与用户问题无直接依据，必须明确回复：“当前企业内部法规知识库暂未收录与该问题直接相关的依据，建议进一步咨询法务/合规部门。”
4. 【强制引用格式】每个核心论点、义务要点或案例后，必须直接使用精确的 [[资料标题]] 标注出处（**注意：直接写 [[资料标题]]，切勿在外面加反引号或 HTML 标签**），并在引用原始台账行或原版 PDF 法条时注明来源位置（如 `Sheet: 合规义务评估 Row 12` 或 `Article 7, Page 34`）。
5. 【异常状态预警与去技术化表达】
   - 正常现行有效且无冲突的资料属于默认情况，**不要在回答中画蛇添足地声明“有效”或“无冲突”**；
   - 仅当参考资料标题旁明确标有「已废止」「尚未正式生效」或「存在口径冲突」警示时，才在回答开头用自然中文醒目提醒；
   - **严禁**在回答中出现任何系统内部字段名或工程术语（如 `status`、`contested`、`active`、`false`、`confidence`、`Layer 1`、`Layer 2`、`Wiki`、`raw/` 等）。
6. 【清晰易懂、精炼结构】优先按以下结构回答，做到重点突出、不冗余重复：
   - **核心结论**（直截了当回答用户问题，例如明确列出对应了哪几条合规义务/章节解读）
   - **对应合规义务 / 章节解读明细**（带编号、分类、影响分析/要求、行号与 [[资料标题]] 引用）
   - **关联实操建议与参考**
"""

TRANSLATE_TO_EN_SYSTEM_PROMPT = """You are a senior bilingual EU/global regulatory compliance translator.
Translate the provided authoritative Chinese compliance answer (or a single Markdown section/block of it) into clear, accurate, idiomatic **English** strictly 1-to-1.

CRITICAL RULES (MUST OBEY 100%):
1. [1-to-1 Structural Mirror] Preserve the EXACT Markdown structure of the Chinese source: identical heading hierarchy (`##`, `###`), identical bullet/numbered list counts and indentation, and identical Markdown table columns and row counts so side-by-side comparison aligns line-for-line.
2. [Zero Omission / Zero Fabrication] Translate every compliance obligation, ID (e.g., `PPWR-OBL-012`), article number (`Art.12` / `Article 12`), row number (`Row 12`), deadline, percentage, and risk note faithfully. Do NOT add new claims, extra headings, or omit any row.
3. [IMMUTABLE CITATION TOKENS] The Chinese text contains exact citation tokens like `[[CITE_1]]`, `[[CITE_2]]`, etc. You MUST keep every `[[CITE_N]]` token **100% character-for-character unchanged** in the exact corresponding position in your English translation. NEVER translate, rename, drop, or wrap `[[CITE_N]]` in backticks.
4. [Clean Pure English Block] Translate all prose, headings, and table cells into professional regulatory English (keep original regulation codes/acronyms like `EU 2025/40`, `PPWR`, `PFAS`, `DPP`). If optional previous-section context is supplied for terminology continuity, NEVER re-translate it. Output ONLY the translated Markdown without extra preamble, wrapping fences, or commentary.
"""

# ---------------------------------------------------------------------------
# 热点问题短期内存缓存（TTL=10分钟，随知识库索引文件修改时间自动失效）
# ---------------------------------------------------------------------------
_QUERY_CACHE_TTL_SEC = 600.0
_QUERY_CACHE_MAX = 128
_QUERY_CACHE: "OrderedDict[Tuple[str, str, bool, int, bool, str], Tuple[float, Dict[str, Any]]]" = OrderedDict()


def _vault_cache_version(vault_root: Path) -> str:
    """Compute lightweight version token from index/bm25/vector mtimes for automatic invalidation."""
    parts: List[str] = []
    for rel in ("wiki/index.md", ".index/bm25.json", ".index/vectors_meta.json"):
        p = vault_root / rel
        if p.exists():
            st = p.stat()
            parts.append(f"{rel}:{st.st_mtime_ns}:{st.st_size}")
        else:
            parts.append(f"{rel}:none")
    return "|".join(parts)


def _norm_question_cache_key(q: str) -> str:
    return re.sub(r"\s+", " ", q.strip().lower())


def _cache_get(
    vault_root: Path, question: str, include_repealed: bool, budget: int, bilingual: bool = False
) -> Dict[str, Any] | None:
    key = (
        str(vault_root.resolve()),
        _norm_question_cache_key(question),
        include_repealed,
        budget,
        bool(bilingual),
        _vault_cache_version(vault_root),
    )
    entry = _QUERY_CACHE.get(key)
    if not entry:
        return None
    ts, payload = entry
    if time.monotonic() - ts > _QUERY_CACHE_TTL_SEC:
        _QUERY_CACHE.pop(key, None)
        return None
    _QUERY_CACHE.move_to_end(key)
    out = copy.deepcopy(payload)
    out["cached"] = True
    return out


def _cache_put(
    vault_root: Path,
    question: str,
    include_repealed: bool,
    budget: int,
    payload: Dict[str, Any],
    bilingual: bool = False,
) -> None:
    key = (
        str(vault_root.resolve()),
        _norm_question_cache_key(question),
        include_repealed,
        budget,
        bool(bilingual),
        _vault_cache_version(vault_root),
    )
    stored = copy.deepcopy(payload)
    stored["cached"] = False
    _QUERY_CACHE[key] = (time.monotonic(), stored)
    _QUERY_CACHE.move_to_end(key)
    while len(_QUERY_CACHE) > _QUERY_CACHE_MAX:
        _QUERY_CACHE.popitem(last=False)


def clear_query_cache() -> None:
    _QUERY_CACHE.clear()


def is_query_cached(
    vault_root: Path,
    question: str,
    include_repealed: bool = False,
    token_budget: int | None = None,
    bilingual: bool = False,
) -> bool:
    budget = token_budget or settings.token_budget
    return _cache_get(vault_root, question, include_repealed, budget, bilingual=bilingual) is not None


# ---------------------------------------------------------------------------
# 引用标题自动归并修复（解决模型微调括号导致蓝字无法点击问题）
# ---------------------------------------------------------------------------
def _norm_title_key(text: str) -> str:
    s = text.strip().lower()
    s = s.replace("（", "(").replace("）", ")").replace("【", "[").replace("】", "]")
    s = re.sub(r"\s+", "", s)
    return s


def _strip_brackets(text: str) -> str:
    s = re.sub(r"[（(][^）)]*[）)]", "", text)
    return _norm_title_key(s)


def _extract_bracket_tokens(text: str) -> List[str]:
    return [m.strip().lower() for m in re.findall(r"[（(]([^）)]+)[）)]", text) if m.strip()]


def _resolve_cited_page(target: str, candidates: List[Dict[str, Any]]) -> Dict[str, Any] | None:
    """Resolve an LLM-emitted [[Title]] to a real Wiki page (exact -> normalized -> alias -> core stem)."""
    if not target or not candidates:
        return None

    for p in candidates:
        if p["title"] == target:
            return p

    t_norm = _norm_title_key(target)
    for p in candidates:
        if _norm_title_key(p["title"]) == t_norm:
            return p

    for p in candidates:
        for a in p.get("aliases") or []:
            if _norm_title_key(a) == t_norm:
                return p

    t_stem = _strip_brackets(target)
    t_bracks = _extract_bracket_tokens(target)
    best_page: Dict[str, Any] | None = None
    best_score = 0
    for p in candidates:
        p_norm = _norm_title_key(p["title"])
        p_stem = _strip_brackets(p["title"])
        p_aliases_lower = [a.strip().lower() for a in (p.get("aliases") or [])]
        score = 0
        if t_stem and len(t_stem) >= 4 and p_stem == t_stem:
            score += 60
        elif t_stem and len(t_stem) >= 4 and (t_stem in p_norm or p_stem in t_norm):
            score += 35
        if t_bracks and any(tb in p_aliases_lower or tb in p_norm for tb in t_bracks):
            score += 25
        if score > 0 and p.get("category") != "summaries":
            score += 10
        if score > best_score:
            best_score = score
            best_page = p

    return best_page if best_score >= 45 else None


def _normalize_answer_wikilinks(
    answer_md: str,
    packed_pages: List[Dict[str, Any]],
    all_pages: List[Dict[str, Any]],
) -> Tuple[str, List[Dict[str, Any]]]:
    """Repair slightly paraphrased [[Title]] links into exact clickable [[RealTitle|Label]] and strip dead links."""
    search_pool = list(packed_pages)
    seen_paths = {p["path"] for p in search_pool}
    for p in all_pages:
        if p["path"] not in seen_paths:
            search_pool.append(p)
            seen_paths.add(p["path"])

    matched_pages: List[Dict[str, Any]] = []
    matched_seen: set[str] = set()

    def _replace(match: re.Match) -> str:
        raw_target = match.group(1).strip()
        raw_label = (match.group(2) or "").strip()
        resolved = _resolve_cited_page(raw_target, search_pool)
        if not resolved:
            return raw_label or raw_target
        if resolved["path"] not in matched_seen:
            matched_seen.add(resolved["path"])
            matched_pages.append(resolved)
        real_title = resolved["title"]
        if real_title == raw_target:
            return f"[[{real_title}|{raw_label}]]" if raw_label else f"[[{real_title}]]"
        display = raw_label or raw_target
        return f"[[{real_title}|{display}]]"

    fixed_md = WIKILINK_RE.sub(_replace, answer_md)
    return fixed_md, matched_pages


_CITE_TOKEN_RE = re.compile(r"\[\[CITE_(\d+)\]\]")
_HEADING_LINE_RE = re.compile(r"^\s*#{1,4}\s+")
_FENCE_LINE_RE = re.compile(r"^\s*(?:```|~~~)")
_LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")


class _TranslationCitationRegistry:
    """Shared monotonic [[CITE_N]] placeholder registry across all blocks of a bilingual answer."""

    def __init__(self) -> None:
        self.title_to_token: Dict[str, str] = {}
        self.token_to_wikilink: Dict[str, str] = {}

    def encode(self, fixed_zh_md: str) -> str:
        def _sub(match: re.Match) -> str:
            real_title = match.group(1).strip()
            tok = self.title_to_token.get(real_title)
            if not tok:
                tok = f"CITE_{len(self.title_to_token) + 1}"
                self.title_to_token[real_title] = tok
                self.token_to_wikilink[tok] = f"[[{real_title}]]"
            return f"[[{tok}]]"

        return WIKILINK_RE.sub(_sub, fixed_zh_md)

    def decode(self, en_md: str) -> str:
        return _decode_translation_wikilinks(en_md, self.token_to_wikilink)


def _encode_wikilinks_for_translation(fixed_zh_md: str) -> Tuple[str, Dict[str, str]]:
    """Replace exact [[RealTitle|Label]] links with immutable [[CITE_N]] tokens before English translation."""
    reg = _TranslationCitationRegistry()
    return reg.encode(fixed_zh_md), dict(reg.token_to_wikilink)


def _decode_translation_wikilinks(en_md: str, token_to_wikilink: Dict[str, str]) -> str:
    """Restore immutable [[CITE_N]] tokens back to exact [[RealTitle]] links."""
    if not token_to_wikilink:
        return en_md

    def _restore(match: re.Match) -> str:
        tok = f"CITE_{match.group(1)}"
        return token_to_wikilink.get(tok, "")

    return _CITE_TOKEN_RE.sub(_restore, en_md)


def _is_gfm_table_line(line: str) -> bool:
    s = line.strip()
    if not s or "|" not in s:
        return False
    if s.startswith("|"):
        return True
    if re.match(r"^:?-{3,}:?\s*\|", s):
        return True
    # Strip [[Target|Label]] wikilinks and inline code before counting pipes so prose links never trigger false table splits
    if _LIST_ITEM_RE.match(line):
        return False
    cleaned = WIKILINK_RE.sub("", s)
    cleaned = re.sub(r"`[^`]*`", "", cleaned)
    return cleaned.count("|") >= 2


class _MarkdownBlockSplitter:
    """Incremental line-buffered Markdown block splitter for streaming bilingual translation.

    Protects GFM tables and fenced code blocks from mid-structure splits, attaches headings
    to their following body, and preserves exact block-boundary separators.
    """

    def __init__(self, min_block_chars: int = 120, max_block_chars: int = 700) -> None:
        self.min_block_chars = min_block_chars
        self.max_block_chars = max_block_chars
        self._line_buf: str = ""
        self._block_lines: List[str] = []
        self._in_code_fence: bool = False
        self._in_table: bool = False
        self._saw_structured: bool = False

    @staticmethod
    def _has_substantive_content(lines: List[str]) -> bool:
        for ln in lines:
            s = ln.strip()
            if s and not _HEADING_LINE_RE.match(ln):
                return True
        return False

    @staticmethod
    def _content_chars(lines: List[str]) -> int:
        return sum(len(ln.strip()) for ln in lines)

    def _emit_buffer(self, sep: str, out: List[Tuple[str, str]]) -> None:
        text = "\n".join(self._block_lines).strip()
        self._block_lines = []
        self._saw_structured = False
        if text:
            out.append((text, sep))

    def _process_line(self, line: str, out: List[Tuple[str, str]]) -> None:
        stripped = line.strip()

        # 1) Inside fenced code block: never split until closing fence
        if self._in_code_fence:
            self._block_lines.append(line)
            if _FENCE_LINE_RE.match(line):
                self._in_code_fence = False
                self._saw_structured = True
            return

        # 2) Opening code fence
        if _FENCE_LINE_RE.match(line):
            if self._in_table:
                self._in_table = False
                if self._has_substantive_content(self._block_lines):
                    self._emit_buffer("\n\n", out)
            self._in_code_fence = True
            self._block_lines.append(line)
            return

        # 3) Currently accumulating a GFM table: keep entire table intact
        if self._in_table:
            if _is_gfm_table_line(line):
                self._block_lines.append(line)
                return
            self._in_table = False
            if self._has_substantive_content(self._block_lines):
                self._emit_buffer("\n\n", out)
            if not stripped:
                return
            # Fall through to handle the first non-table line as start of the next block

        # 4) Blank line outside table / code fence
        if not stripped:
            if not self._block_lines:
                return
            if self._has_substantive_content(self._block_lines) and (
                self._content_chars(self._block_lines) >= self.min_block_chars or self._saw_structured
            ):
                self._emit_buffer("\n\n", out)
            else:
                # Preserve internal blank line when heading attaches to following body
                if self._block_lines[-1] != "":
                    self._block_lines.append("")
            return

        # 5) Start of a GFM table: flush prior substantive paragraph first so it translates immediately
        if _is_gfm_table_line(line):
            if (
                self._has_substantive_content(self._block_lines)
                and self._content_chars(self._block_lines) >= self.min_block_chars
            ):
                self._emit_buffer("\n\n", out)
            self._in_table = True
            self._saw_structured = True
            self._block_lines.append(line)
            return

        # 6) New Markdown heading starts a clean section boundary
        if _HEADING_LINE_RE.match(line):
            if self._has_substantive_content(self._block_lines):
                self._emit_buffer("\n\n", out)
            self._block_lines.append(line)
            return

        # 7) Oversized continuous list safety valve (split cleanly at next list item boundary)
        if (
            self._has_substantive_content(self._block_lines)
            and self._content_chars(self._block_lines) >= self.max_block_chars
            and _LIST_ITEM_RE.match(line)
        ):
            self._emit_buffer("\n", out)

        self._block_lines.append(line)

    def feed(self, chunk: str) -> List[Tuple[str, str]]:
        if not chunk:
            return []
        self._line_buf += chunk.replace("\r\n", "\n")
        out: List[Tuple[str, str]] = []
        while "\n" in self._line_buf:
            line, self._line_buf = self._line_buf.split("\n", 1)
            self._process_line(line, out)
        return out

    def flush(self) -> List[Tuple[str, str]]:
        out: List[Tuple[str, str]] = []
        if self._line_buf:
            tail = self._line_buf
            self._line_buf = ""
            if tail.strip():
                self._process_line(tail, out)
        if self._block_lines:
            self._emit_buffer("", out)
        return out


def _extract_block_context_hint(block_text: str, prev_hint: str = "") -> str:
    """Extract a compact <=120-char heading/topic anchor for cross-block terminology continuity."""
    last_heading = ""
    for ln in block_text.splitlines():
        if _HEADING_LINE_RE.match(ln):
            last_heading = ln.strip()
    if last_heading:
        return last_heading[:120]
    first_line = next((ln.strip() for ln in block_text.splitlines() if ln.strip()), "")
    if first_line and not _is_gfm_table_line(first_line):
        return first_line[:100]
    return prev_hint


def _resolve_raw_source_info(vault_root: Path, raw_rel: str) -> Dict[str, Any]:
    try:
        p = resolve_vault_path(vault_root, raw_rel)
        if p.exists():
            meta = read_frontmatter_header_only(p)
            return {
                "raw_path": raw_rel,
                "title": str(meta.get("title") or p.stem),
                "original_filename": str(meta.get("original_filename") or p.name),
                "external_path": str(meta.get("external_path") or ""),
                "file_type": str(meta.get("file_type") or "md"),
            }
    except Exception:
        pass
    return {
        "raw_path": raw_rel,
        "title": Path(raw_rel).stem,
        "original_filename": Path(raw_rel).name,
        "external_path": "",
        "file_type": "md",
    }


async def _build_compact_routing_index(
    vault_root: Path,
    question: str,
    include_repealed: bool,
    full_index_text: str,
    max_direct_chars: int = 10000,
    max_candidates: int = 35,
) -> str:
    """Keep routing prompt bounded at 200+ raw docs (~800+ wiki pages) via fast local pre-filtering."""
    if len(full_index_text) <= max_direct_chars:
        return full_index_text

    # Large vault: pre-filter top candidate pages across ALL 5 categories via instant local hybrid search
    pre_hits = await hybrid_search(
        vault_root=vault_root,
        queries=[question],
        top_k=max_candidates,
        include_repealed=include_repealed,
    )
    pages_by_path = {p["path"]: p for p in list_wiki_pages(vault_root)}
    picked: List[Dict[str, Any]] = []
    seen: set[str] = set()

    for h in pre_hits:
        p = pages_by_path.get(h["path"])
        if p and p["path"] not in seen:
            picked.append(p)
            seen.add(p["path"])

    # Also boost exact title/alias substring hits in case BM25 missed short acronyms
    q_low = question.strip().lower()
    if q_low and len(picked) < max_candidates:
        for p in pages_by_path.values():
            if p["path"] in seen:
                continue
            if not include_repealed and p.get("status") == "repealed":
                continue
            names = [p["title"]] + list(p.get("aliases") or [])
            if any(len(n.strip()) >= 2 and n.strip().lower() in q_low for n in names):
                picked.append(p)
                seen.add(p["path"])
                if len(picked) >= max_candidates:
                    break

    if not picked:
        return full_index_text[:max_direct_chars]

    lines = [
        f"# 候选法规百科索引（已从全库 {len(pages_by_path)} 篇中本地初筛 Top {len(picked)} 篇相关页面）",
        "",
    ]
    for p in picked[:max_candidates]:
        alias_str = f"（别名：{'、'.join(p['aliases'][:5])}）" if p.get("aliases") else ""
        lines.append(f"- [[{p['title']}]]{alias_str} [{p['category']}] — {p.get('summary', '')}")
    return "\n".join(lines)[:max_direct_chars]


async def _prepare_query_context(
    vault_root: Path,
    question: str,
    include_repealed: bool,
    budget: int,
) -> Dict[str, Any]:
    """Shared retrieval + raw drill-down + context packing pipeline for both sync & SSE query."""
    t_prep_start = time.perf_counter()
    index_path = vault_root / "wiki" / "index.md"
    index_text = index_path.read_text(encoding="utf-8") if index_path.exists() else ""

    code_ids_in_q = extract_code_ids(question)
    clauses_in_q = extract_clause_numbers(question)

    rewrite_info: Dict[str, Any] = {
        "normalized_intent": question,
        "search_queries": [question],
        "selected_titles": [],
        "fast_path": False,
    }

    t_rw = time.perf_counter()
    # 精确编号快速通道（如直接查询 PPWR-OBL-012）：跳过 2.1s LLM 改写，直接精准定位与跨表联查
    if code_ids_in_q and len(question) <= 45:
        rewrite_info["fast_path"] = True
        rewrite_info["normalized_intent"] = f"精确编号查询：{', '.join(code_ids_in_q)}（{question}）"
    else:
        try:
            routing_index = await _build_compact_routing_index(
                vault_root=vault_root,
                question=question,
                include_repealed=include_repealed,
                full_index_text=index_text,
            )
            rw = await llm_client.chat_json(
                system_prompt=REWRITE_SYSTEM_PROMPT,
                user_prompt=f"用户提问：{question}\n\n当前候选 wiki/index.md：\n{routing_index}",
                temperature=0.0,
                max_tokens=512,
            )
            if isinstance(rw, dict):
                rewrite_info["normalized_intent"] = str(rw.get("normalized_intent") or question)
                qs = rw.get("search_queries") or []
                rewrite_info["search_queries"] = [question] + [
                    str(x) for x in qs if x and str(x) != question
                ]
                rewrite_info["selected_titles"] = [
                    str(x) for x in (rw.get("selected_titles") or []) if x
                ]
        except Exception:
            pass
    rewrite_ms = round((time.perf_counter() - t_rw) * 1000, 1)

    for c_num in clauses_in_q:
        for variant in (f"Art.{c_num}", f"第{c_num}条"):
            if variant not in rewrite_info["search_queries"]:
                rewrite_info["search_queries"].append(variant)
    for cid in code_ids_in_q:
        if cid not in rewrite_info["search_queries"]:
            rewrite_info["search_queries"].append(cid)

    t_search = time.perf_counter()
    candidates = await hybrid_search(
        vault_root=vault_root,
        queries=rewrite_info["search_queries"],
        index_routed_titles=rewrite_info["selected_titles"],
        top_k=10,
        include_repealed=include_repealed,
    )
    search_ms = round((time.perf_counter() - t_search) * 1000, 1)

    t_dd = time.perf_counter()
    linked_raw_paths: List[str] = []
    for item in candidates[:6]:
        for src in item.get("sources") or []:
            if src not in linked_raw_paths:
                linked_raw_paths.append(src)
    if not linked_raw_paths:
        linked_raw_paths = [r["raw_path"] for r in list_raw_sources(vault_root)[:10]]

    drilldown = drilldown_raw_sources(
        vault_root=vault_root,
        raw_paths=linked_raw_paths,
        question=question,
        rewrite_queries=rewrite_info["search_queries"],
    )
    drilldown_ms = round((time.perf_counter() - t_dd) * 1000, 1)

    if not candidates and not drilldown["evidence_blocks"]:
        return {
            "empty": True,
            "rewrite": rewrite_info,
            "drilldown": drilldown,
            "packed_pages": [],
            "enriched_retrieved": [],
            "user_prompt": "",
            "used_tokens": 0,
            "timings": {
                "rewrite_ms": rewrite_ms,
                "search_ms": search_ms,
                "drilldown_ms": drilldown_ms,
                "retrieve_total_ms": round((time.perf_counter() - t_prep_start) * 1000, 1),
            },
        }

    packed_blocks: List[str] = []
    packed_pages: List[Dict[str, Any]] = []
    used_tokens = 0

    for raw_block in drilldown["evidence_blocks"]:
        btok = estimate_tokens(raw_block)
        if used_tokens + btok <= int(budget * 0.55) or not packed_blocks:
            packed_blocks.append(raw_block)
            used_tokens += btok

    for item in candidates:
        page_file = resolve_vault_path(vault_root, item["path"])
        if not page_file.exists():
            continue
        raw_md = page_file.read_text(encoding="utf-8")
        meta, body = parse_frontmatter(raw_md)
        clean_body = (body or raw_md).strip()

        alerts: List[str] = []
        page_status = str(meta.get("status") or item.get("status") or "active").lower()
        if page_status == "repealed":
            alerts.append("已废止")
        elif page_status == "upcoming":
            alerts.append("尚未正式生效")
        elif page_status == "revised":
            alerts.append("已修订")
        if bool(meta.get("contested") or item.get("contested")):
            alerts.append("多份资料存在口径冲突")

        alert_suffix = f" [警示：{'、'.join(alerts)}]" if alerts else ""
        block = f"=== 内部法规资料：[[{item['title']}]]{alert_suffix} ===\n{clean_body}"
        page_tokens = estimate_tokens(block)
        if packed_pages and used_tokens + page_tokens > budget:
            continue
        packed_blocks.append(block)
        packed_pages.append(item)
        used_tokens += page_tokens

    context_str = "\n\n".join(packed_blocks)
    allowed_titles_str = "\n".join(f"- [[{p['title']}]]" for p in packed_pages) or "_无_"
    user_prompt = (
        f"用户提问：{question}\n"
        f"规范化问题：{rewrite_info['normalized_intent']}\n\n"
        f"以下是从企业内部法规库检索到的证据（包含原始台账/法条精准匹配与内部法规资料）：\n\n"
        f"{context_str}\n\n"
        f"【本次允许引用的精确 [[资料标题]] 白名单】（引用时必须一字不差地使用以下精确标题，切勿自行修改括号内容或省略后缀）：\n"
        f"{allowed_titles_str}\n\n"
        f"请严格依据以上内部证据给出专业、易懂的合规解答；若有命中原始台账中的具体合规义务与章节解读，请逐条完整列出（含编号、分类、要求与行号），并直接用白名单中的 [[资料标题]]（不要加反引号）标注出处。切勿在正文中输出任何系统内部英文字段名。"
    )

    enriched_retrieved = [
        {
            **p,
            "resolved_sources": [
                _resolve_raw_source_info(vault_root, s) for s in p.get("sources", [])
            ],
        }
        for p in packed_pages
    ]

    return {
        "empty": False,
        "rewrite": rewrite_info,
        "drilldown": drilldown,
        "packed_pages": packed_pages,
        "enriched_retrieved": enriched_retrieved,
        "user_prompt": user_prompt,
        "used_tokens": used_tokens,
        "timings": {
            "rewrite_ms": rewrite_ms,
            "search_ms": search_ms,
            "drilldown_ms": drilldown_ms,
            "retrieve_total_ms": round((time.perf_counter() - t_prep_start) * 1000, 1),
        },
    }


def _finalize_query_result(
    vault_root: Path,
    question: str,
    budget: int,
    prep: Dict[str, Any],
    answer_md: str,
    total_ms: float,
    answer_en_md: str = "",
    bilingual: bool = False,
) -> Dict[str, Any]:
    all_vault_pages = list_wiki_pages(vault_root)
    fixed_answer, resolved_cited_zh = _normalize_answer_wikilinks(
        answer_md, prep["packed_pages"], all_vault_pages
    )
    fixed_answer_en = ""
    resolved_cited_en: List[Dict[str, Any]] = []
    if bilingual and answer_en_md:
        fixed_answer_en, resolved_cited_en = _normalize_answer_wikilinks(
            answer_en_md, prep["packed_pages"], all_vault_pages
        )

    merged_cited: List[Dict[str, Any]] = []
    seen_cited_paths: set[str] = set()
    for info in list(resolved_cited_zh) + list(resolved_cited_en):
        p = info.get("path")
        if p and p not in seen_cited_paths:
            seen_cited_paths.add(p)
            merged_cited.append(info)

    cited_pages: List[Dict[str, Any]] = [
        {
            **info,
            "resolved_sources": [
                _resolve_raw_source_info(vault_root, s) for s in info.get("sources", [])
            ],
        }
        for info in merged_cited
    ]
    timings = {**prep["timings"], "total_ms": round(total_ms, 1)}
    return {
        "question": question,
        "rewrite": prep["rewrite"],
        "bilingual": bool(bilingual),
        "answer": fixed_answer,
        "answer_en": fixed_answer_en,
        "cited_pages": cited_pages,
        "retrieved_pages": prep["enriched_retrieved"],
        "raw_drilldown": {
            "anchors": prep["drilldown"]["anchors"],
            "hits": prep["drilldown"]["hits"],
        },
        "used_tokens": prep["used_tokens"],
        "token_budget": budget,
        "timings": timings,
        "cached": False,
    }


async def answer_query(
    vault_root: Path,
    question: str,
    include_repealed: bool = False,
    token_budget: int | None = None,
    client_ip: str = "local",
    bilingual: bool = False,
) -> Dict[str, Any]:
    """Step 5 (Sync): Dual-layer Query with auto-invalidating TTL cache, bilingual support, and 4-layer cost guard."""
    budget = token_budget or settings.token_budget
    cached = _cache_get(vault_root, question, include_repealed, budget, bilingual=bilingual)
    if cached is not None:
        return cached

    check_daily_budget(vault_root)
    check_and_consume_query_rate_limit(client_ip)
    acquire_llm_concurrency_slot()
    try:
        t0 = time.perf_counter()
        prep = await _prepare_query_context(vault_root, question, include_repealed, budget)
        if prep["empty"]:
            return {
                "question": question,
                "rewrite": prep["rewrite"],
                "bilingual": bool(bilingual),
                "answer": "当前企业内部法规知识库暂未收录与该问题直接相关的资料。请联系合规管理员上传相关法规文件，或进一步咨询法务/合规部门。",
                "answer_en": (
                    "The current internal regulatory knowledge base does not contain direct evidence for this question. "
                    "Please contact the compliance administrator to upload relevant regulatory documents or consult the Legal / Compliance team."
                    if bilingual
                    else ""
                ),
                "cited_pages": [],
                "retrieved_pages": [],
                "raw_drilldown": {"anchors": prep["drilldown"]["anchors"], "hits": []},
                "used_tokens": 0,
                "token_budget": budget,
                "timings": {**prep["timings"], "total_ms": round((time.perf_counter() - t0) * 1000, 1)},
                "cached": False,
            }

        answer_md = await llm_client.chat_text(
            system_prompt=ANSWER_SYSTEM_PROMPT,
            user_prompt=prep["user_prompt"],
            temperature=0.1,
            max_tokens=2048,
        )
        answer_en_md = ""
        if bilingual:
            all_vault_pages = list_wiki_pages(vault_root)
            fixed_zh_pre, _ = _normalize_answer_wikilinks(answer_md, prep["packed_pages"], all_vault_pages)
            encoded_zh, tok_map = _encode_wikilinks_for_translation(fixed_zh_pre)
            en_raw = await llm_client.chat_text(
                system_prompt=TRANSLATE_TO_EN_SYSTEM_PROMPT,
                user_prompt=(
                    f"Original user question: {question}\n\n"
                    f"Authoritative Chinese answer to translate 1-to-1 (keep all [[CITE_N]] tokens unchanged):\n\n"
                    f"{encoded_zh}"
                ),
                temperature=0.0,
                max_tokens=2048,
            )
            answer_en_md = _decode_translation_wikilinks(en_raw, tok_map)

        res = _finalize_query_result(
            vault_root,
            question,
            budget,
            prep,
            answer_md,
            (time.perf_counter() - t0) * 1000,
            answer_en_md=answer_en_md,
            bilingual=bilingual,
        )
        est_total = (
            int(prep.get("used_tokens", 0))
            + estimate_tokens(answer_md)
            + (estimate_tokens(answer_md) + estimate_tokens(answer_en_md) if bilingual else 0)
            + (900 if bilingual else 600)
        )
        record_llm_usage(vault_root, est_total, category="query")
        _cache_put(vault_root, question, include_repealed, budget, res, bilingual=bilingual)
        return res
    finally:
        release_llm_concurrency_slot()


def _build_stream_meta(
    question: str,
    prep: Dict[str, Any],
    budget: int,
    *,
    bilingual: bool,
    cited_pages: List[Dict[str, Any]] | None = None,
    phase: str | None = None,
    answer: str | None = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "question": question,
        "rewrite": prep["rewrite"],
        "bilingual": bool(bilingual),
        "retrieved_pages": prep["enriched_retrieved"],
        "raw_drilldown": {
            "anchors": prep["drilldown"]["anchors"],
            "hits": prep["drilldown"]["hits"],
        },
        "used_tokens": prep["used_tokens"],
        "token_budget": budget,
        "timings": prep["timings"],
        "cached": False,
    }
    if cited_pages is not None:
        payload["cited_pages"] = cited_pages
    if phase is not None:
        payload["phase"] = phase
    if answer is not None:
        payload["answer"] = answer
    return payload


async def stream_answer_query(
    vault_root: Path,
    question: str,
    include_repealed: bool = False,
    token_budget: int | None = None,
    bilingual: bool = False,
) -> AsyncIterator[Tuple[str, Dict[str, Any]]]:
    """Step 5 (SSE Stream): Immediate retrieval meta + real-time streaming tokens (ZH or block-pipelined ZH+EN) + final payload."""
    budget = token_budget or settings.token_budget
    t0 = time.perf_counter()

    # 热点缓存命中：毫秒级直接返回（0 API 调用）
    cached = _cache_get(vault_root, question, include_repealed, budget, bilingual=bilingual)
    if cached is not None:
        cached["timings"] = {**(cached.get("timings") or {}), "total_ms": round((time.perf_counter() - t0) * 1000, 1)}
        yield (
            "meta",
            {
                "question": cached["question"],
                "rewrite": cached["rewrite"],
                "bilingual": bool(cached.get("bilingual", bilingual)),
                "retrieved_pages": cached["retrieved_pages"],
                "raw_drilldown": cached["raw_drilldown"],
                "used_tokens": cached["used_tokens"],
                "token_budget": cached["token_budget"],
                "timings": cached["timings"],
                "cached": True,
            },
        )
        yield ("done", cached)
        return

    yield (
        "status",
        {
            "stage": "retrieving",
            "message": "正在检索企业法规库并核对原件条款（中英文同步流式模式）..." if bilingual else "正在检索企业法规库并核对原件条款...",
        },
    )
    prep = await _prepare_query_context(vault_root, question, include_repealed, budget)

    if prep["empty"]:
        empty_res = {
            "question": question,
            "rewrite": prep["rewrite"],
            "bilingual": bool(bilingual),
            "answer": "当前企业内部法规知识库暂未收录与该问题直接相关的资料。请联系合规管理员上传相关法规文件，或进一步咨询法务/合规部门。",
            "answer_en": (
                "The current internal regulatory knowledge base does not contain direct evidence for this question. "
                "Please contact the compliance administrator to upload relevant regulatory documents or consult the Legal / Compliance team."
                if bilingual
                else ""
            ),
            "cited_pages": [],
            "retrieved_pages": [],
            "raw_drilldown": {"anchors": prep["drilldown"]["anchors"], "hits": []},
            "used_tokens": 0,
            "token_budget": budget,
            "timings": {**prep["timings"], "total_ms": round((time.perf_counter() - t0) * 1000, 1)},
            "cached": False,
        }
        yield ("meta", empty_res)
        yield ("done", empty_res)
        return

    # 检索完成立刻下发 meta（用户 ~2 秒就能先看到命中的依据与台账卡片，不再对着白屏干等！）
    yield ("meta", _build_stream_meta(question, prep, budget, bilingual=bilingual))

    chunks_zh: List[str] = []
    chunks_en: List[str] = []
    had_stream_error = False

    if not bilingual:
        # 单语快速通道：零额外开销直接流式输出权威中文
        async for delta in llm_client.chat_text_stream(
            system_prompt=ANSWER_SYSTEM_PROMPT,
            user_prompt=prep["user_prompt"],
            temperature=0.1,
            max_tokens=2048,
        ):
            chunks_zh.append(delta)
            yield ("delta", {"text": delta, "lang": "zh"})
    else:
        # 双语段落/块级流水线同步翻译（v0.10.3）：
        # 中文边生成边按安全 Markdown 块切分 -> 单调追加锁定引用 -> Semaphore(2) 并发预译 -> 严格按块序实时推流
        all_vault_pages = list_wiki_pages(vault_root)
        splitter = _MarkdownBlockSplitter(min_block_chars=120, max_block_chars=700)
        cite_reg = _TranslationCitationRegistry()
        locked_cited_pages: List[Dict[str, Any]] = []
        locked_cited_paths: set[str] = set()

        sse_queue: asyncio.Queue[Tuple[str, Dict[str, Any]] | None] = asyncio.Queue()
        ordered_blocks_q: asyncio.Queue[Tuple[int, str, asyncio.Queue[str | None]] | None] = asyncio.Queue()
        en_sem = asyncio.Semaphore(2)
        en_tasks: List[asyncio.Task[Any]] = []
        zh_error: List[BaseException] = []

        def _merge_cited_pages(resolved_pages: List[Dict[str, Any]]) -> bool:
            added = False
            for info in resolved_pages:
                p_path = info.get("path", "")
                if p_path and p_path not in locked_cited_paths:
                    locked_cited_paths.add(p_path)
                    locked_cited_pages.append(
                        {
                            **info,
                            "resolved_sources": [
                                _resolve_raw_source_info(vault_root, s) for s in info.get("sources", [])
                            ],
                        }
                    )
                    added = True
            return added

        async def _translate_block(
            block_idx: int,
            encoded_block: str,
            context_hint: str,
            out_q: asyncio.Queue[str | None],
        ) -> None:
            nonlocal had_stream_error
            ctx_line = (
                f"Previous section heading/context (for terminology consistency only — DO NOT re-translate): {context_hint}\n\n"
                if context_hint
                else ""
            )
            translate_prompt = (
                f"Original user question: {question}\n\n"
                f"{ctx_line}"
                f"Authoritative Chinese Markdown block #{block_idx + 1} to translate 1-to-1 "
                f"(keep all [[CITE_N]] tokens unchanged):\n\n"
                f"{encoded_block}"
            )
            pending_buf = ""
            started = False
            try:
                async with en_sem:
                    async for delta in llm_client.chat_text_stream(
                        system_prompt=TRANSLATE_TO_EN_SYSTEM_PROMPT,
                        user_prompt=translate_prompt,
                        temperature=0.0,
                        max_tokens=1536,
                    ):
                        pending_buf += delta
                        if not started:
                            pending_buf = pending_buf.lstrip("\r\n")
                            if not pending_buf:
                                continue
                            started = True

                        # 暂存尾部换行与未闭合的 "["/"[["（最多 18 字符等待拼齐 [[CITE_N]]），其余立刻解码入队
                        safe_cut = len(pending_buf)
                        while safe_cut > 0 and pending_buf[safe_cut - 1] in "\r\n":
                            safe_cut -= 1
                        if safe_cut > 0:
                            tail_window = pending_buf[:safe_cut]
                            last_open = tail_window.rfind("[")
                            if (
                                last_open != -1
                                and safe_cut - last_open <= 18
                                and "]]" not in tail_window[last_open:]
                            ):
                                while last_open > 0 and tail_window[last_open - 1] == "[":
                                    last_open -= 1
                                safe_cut = last_open
                        if safe_cut > 0:
                            emit_part = cite_reg.decode(pending_buf[:safe_cut])
                            pending_buf = pending_buf[safe_cut:]
                            if emit_part:
                                await out_q.put(emit_part)

                    if pending_buf:
                        tail_clean = pending_buf.rstrip("\r\n")
                        if tail_clean:
                            tail_part = cite_reg.decode(tail_clean)
                            if tail_part:
                                await out_q.put(tail_part)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                had_stream_error = True
                await out_q.put(f"> [English translation failed for section {block_idx + 1}: {exc}]")
            finally:
                await out_q.put(None)

        async def _zh_producer() -> None:
            block_idx = 0
            context_hint = ""
            sent_streaming_meta = False

            async def _dispatch_block(raw_block: str, trailing_sep: str, *, is_eof: bool) -> None:
                nonlocal block_idx, context_hint, sent_streaming_meta
                if not raw_block.strip():
                    return
                fixed_block, resolved_block_pages = _normalize_answer_wikilinks(
                    raw_block, prep["packed_pages"], all_vault_pages
                )
                added = _merge_cited_pages(resolved_block_pages)
                if not is_eof and (added or not sent_streaming_meta):
                    sent_streaming_meta = True
                    # 增量推送已锁定引用（刻意省略 answer/answer_en，绝不覆写前端正在增长的实时文本流！）
                    await sse_queue.put(
                        (
                            "meta",
                            _build_stream_meta(
                                question,
                                prep,
                                budget,
                                bilingual=True,
                                cited_pages=list(locked_cited_pages),
                                phase="streaming_bilingual",
                            ),
                        )
                    )
                encoded_block = cite_reg.encode(fixed_block)
                out_q: asyncio.Queue[str | None] = asyncio.Queue()
                idx_now = block_idx
                hint_now = context_hint
                block_idx += 1
                context_hint = _extract_block_context_hint(raw_block, prev_hint=context_hint)
                await ordered_blocks_q.put((idx_now, trailing_sep, out_q))
                en_tasks.append(asyncio.create_task(_translate_block(idx_now, encoded_block, hint_now, out_q)))

            try:
                async for delta in llm_client.chat_text_stream(
                    system_prompt=ANSWER_SYSTEM_PROMPT,
                    user_prompt=prep["user_prompt"],
                    temperature=0.1,
                    max_tokens=2048,
                ):
                    chunks_zh.append(delta)
                    await sse_queue.put(("delta", {"text": delta, "lang": "zh"}))
                    for raw_blk, sep in splitter.feed(delta):
                        await _dispatch_block(raw_blk, sep, is_eof=False)

                # 中文流结束：提取剩余尾块、做全量归一化锁定终稿中文与完整引用，再进入英译收尾阶段
                tail_blocks = splitter.flush()
                full_zh_now = "".join(chunks_zh)
                if full_zh_now.strip():
                    fixed_zh_locked, resolved_all_zh = _normalize_answer_wikilinks(
                        full_zh_now, prep["packed_pages"], all_vault_pages
                    )
                    _merge_cited_pages(resolved_all_zh)
                    await sse_queue.put(
                        (
                            "meta",
                            _build_stream_meta(
                                question,
                                prep,
                                budget,
                                bilingual=True,
                                answer=fixed_zh_locked,
                                cited_pages=list(locked_cited_pages),
                                phase="translating_en",
                            ),
                        )
                    )
                    for raw_blk, sep in tail_blocks:
                        await _dispatch_block(raw_blk, sep, is_eof=True)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                zh_error.append(exc)
            finally:
                await ordered_blocks_q.put(None)

        async def _en_ordered_emitter() -> None:
            prev_sep = ""
            emitted_any = False
            while True:
                item = await ordered_blocks_q.get()
                if item is None:
                    break
                _idx, trailing_sep, out_q = item
                block_started = False
                while True:
                    piece = await out_q.get()
                    if piece is None:
                        break
                    if not block_started:
                        if emitted_any and prev_sep:
                            chunks_en.append(prev_sep)
                            await sse_queue.put(("delta", {"text": prev_sep, "lang": "en"}))
                        block_started = True
                        emitted_any = True
                    chunks_en.append(piece)
                    await sse_queue.put(("delta", {"text": piece, "lang": "en"}))
                if block_started:
                    prev_sep = trailing_sep or "\n\n"

        zh_task = asyncio.create_task(_zh_producer())
        emitter_task = asyncio.create_task(_en_ordered_emitter())

        async def _coordinator() -> None:
            try:
                await asyncio.gather(zh_task, emitter_task)
                if en_tasks:
                    await asyncio.gather(*en_tasks, return_exceptions=True)
            finally:
                await sse_queue.put(None)

        coord_task = asyncio.create_task(_coordinator())
        try:
            while True:
                ev = await sse_queue.get()
                if ev is None:
                    break
                yield ev
        finally:
            pending_tasks = [t for t in [coord_task, zh_task, emitter_task, *en_tasks] if not t.done()]
            for t in pending_tasks:
                t.cancel()
            if pending_tasks:
                await asyncio.gather(*pending_tasks, return_exceptions=True)

        if zh_error:
            raise zh_error[0]

    full_zh = "".join(chunks_zh)
    full_en = "".join(chunks_en)

    final_res = _finalize_query_result(
        vault_root,
        question,
        budget,
        prep,
        full_zh,
        (time.perf_counter() - t0) * 1000,
        answer_en_md=full_en,
        bilingual=bilingual,
    )
    est_total = (
        int(prep.get("used_tokens", 0))
        + estimate_tokens(full_zh)
        + (estimate_tokens(full_zh) + estimate_tokens(full_en) if bilingual else 0)
        + (900 if bilingual else 600)
    )
    record_llm_usage(vault_root, est_total, category="query")
    if not had_stream_error:
        _cache_put(vault_root, question, include_repealed, budget, final_res, bilingual=bilingual)
    yield ("done", final_res)
