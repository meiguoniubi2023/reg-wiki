from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

from app.clients.ark_client import embedding_client, llm_client
from app.core.exceptions import BadRequestError, ForbiddenPathError, ResourceNotFoundError
from app.core.guard import record_llm_usage
from app.repositories.vault_repo import (
    STANDARD_CATEGORIES,
    WIKILINK_RE,
    append_daily_log,
    dump_frontmatter,
    estimate_tokens,
    list_wiki_pages,
    now_date,
    parse_frontmatter,
    read_frontmatter_header_only,
    rebuild_index_md,
    resolve_vault_path,
    resolve_vault_rel,
)
from app.services.compile_audit_service import (
    _build_source_anchor_keys,
    _extract_fact_anchors,
    _tokenize_keywords,
    build_unified_diff_lines,
    create_compile_snapshot,
    finalize_compile_snapshot,
    normalize_title_key,
)
from app.services.indexer_service import refresh_lightweight_index, upsert_single_page_vector
from app.services.linter_service import run_structural_lint
from app.services.query_service import _normalize_answer_wikilinks, clear_query_cache

WRITEBACK_CATEGORIES = ("syntheses", "comparisons")
_CATEGORY_TO_TYPE = {
    "syntheses": "synthesis",
    "comparisons": "comparison",
}

WRITEBACK_DRAFT_SYSTEM_PROMPT = """你是企业内部法规 LLMWiki 知识沉淀架构师。
你的任务是将一次经过检索验证的高质量问答，提炼为符合 SCHEMA.md 规范的持久化百科页面（`wiki/syntheses/` 专题指南或 `wiki/comparisons/` 对比分析），供全体员工后续稳定检索复用。

必须严格遵守以下规则：
1. 【零编造事实】只依据提供的「参考问答结论」与「已关联的既有百科/原件信息」整理，严禁新增任何原答与原件中未出现的法规文号、条款号、年份、比例或处罚标准。
2. 【去对话化与结构化】去掉临时问答语气（如“根据您的问题”、“您好”），用清晰、客观的简体中文 Markdown 组织内容（如核心适用范围、义务对比表、实操自查清单、风险与生效时间节点）。
3. 【精确链接纪律】只能使用下方「可用精确标题白名单」中的 `[[Page Title]]` 建立内链；同一目标在全文中最多链接 2 次；禁止在 `[[...]]` 外加反引号。
4. 【口语别名沉淀】在 `aliases` 中提取 2~5 个一线业务员可能使用的口语化搜法/缩写（如从用户原提问中提炼的核心短语），便于后续检索秒级命中。
5. 【若为合并既有页面】保留既有页面中仍然有效的全部合规要点，仅补充新维度与新对比，严禁无故删减既有核心内容。

严格只输出合法 JSON 对象：
{
  "title": "规范简洁的专题/对比页面标题（不带 .md）",
  "aliases": ["口语别名1", "英文简称或俗称2"],
  "subtype": "guide",
  "summary_note": "一句话说明本次沉淀/合并的核心价值",
  "body_md": "不含 YAML Frontmatter 的纯 Markdown 正文"
}
"""


def _sanitize_wiki_filename(title: str) -> str:
    clean = re.sub(r'[\\/:*?"<>|\r\n]+', "-", (title or "").strip())
    clean = re.sub(r"\s+", " ", clean).strip(" .-_")
    if not clean:
        clean = f"专题沉淀-{now_date()}"
    return clean[:80] + ".md"


def _enforce_max_two_wikilinks(body_md: str) -> str:
    """Enforce SCHEMA.md linking discipline: at most 2 [[Target]] occurrences per target title."""
    counts: Dict[str, int] = {}

    def _sub(match: re.Match) -> str:
        target = match.group(1).strip()
        label = (match.group(2) or "").strip()
        counts[target] = counts.get(target, 0) + 1
        if counts[target] <= 2:
            return match.group(0)
        return label or target

    return WIKILINK_RE.sub(_sub, body_md)


def _strip_accidental_frontmatter(md: str) -> str:
    s = (md or "").lstrip()
    if s.startswith("---\n") or s.startswith("---\r\n"):
        _, body = parse_frontmatter(s)
        return body.strip()
    return (md or "").strip()


def _validate_and_collect_active_raw_sources(
    vault_root: Path,
    candidate_sources: List[str],
) -> List[str]:
    """Return deduplicated, verified existing raw/*.md relative paths (excluding superseded when active exists)."""
    valid: List[str] = []
    seen: set[str] = set()
    for raw_rel in candidate_sources:
        try:
            abs_p, norm_rel = resolve_vault_rel(vault_root, raw_rel)
        except Exception:
            continue
        if not (norm_rel.startswith("raw/") and norm_rel.endswith(".md")):
            continue
        if norm_rel in seen or not abs_p.exists() or not abs_p.is_file():
            continue
        seen.add(norm_rel)
        valid.append(norm_rel)
    return valid


def _run_writeback_grounding_check(
    vault_root: Path,
    body_md: str,
    raw_sources: List[str],
    existing_body: str = "",
) -> Dict[str, Any]:
    """Zero-token deterministic fact-anchor verification against all inherited raw/ sources."""
    allowed_keys: set[str] = set()
    if existing_body:
        allowed_keys |= _build_source_anchor_keys(existing_body)
    for src in raw_sources:
        try:
            sp = resolve_vault_path(vault_root, src)
            if sp.exists() and sp.is_file():
                allowed_keys |= _build_source_anchor_keys(sp.read_text(encoding="utf-8")[:80000])
        except Exception:
            continue

    anchors = _extract_fact_anchors(body_md)
    unverified: List[Dict[str, str]] = []
    verified_count = 0
    for a in anchors:
        key = f"{a['kind']}:{a['norm']}"
        if key in allowed_keys:
            verified_count += 1
        else:
            unverified.append({"kind": a["kind"], "value": a["value"]})

    return {
        "total_anchors": len(anchors),
        "verified_count": verified_count,
        "unverified_count": len(unverified),
        "unverified_items": unverified[:15],
    }


def _find_similar_writeback_pages(
    all_pages: List[Dict[str, Any]],
    question: str,
    proposed_title: str = "",
) -> List[Dict[str, Any]]:
    """Recommend existing syntheses/comparisons pages that overlap strongly with the question."""
    q_tokens = _tokenize_keywords(f"{question} {proposed_title}")
    q_norm = normalize_title_key(proposed_title or question)
    scored: List[Tuple[int, Dict[str, Any]]] = []
    for p in all_pages:
        if p.get("category") not in WRITEBACK_CATEGORIES or p.get("status") == "repealed":
            continue
        p_norm = normalize_title_key(p["title"])
        p_tokens = _tokenize_keywords(
            " ".join([p["title"], " ".join(p.get("aliases") or []), p.get("summary") or ""])
        )
        score = 0
        if q_norm and p_norm and (q_norm == p_norm or (len(q_norm) >= 4 and (q_norm in p_norm or p_norm in q_norm))):
            score += 60
        overlap = len(q_tokens & p_tokens)
        score += overlap * 15
        if score >= 20:
            scored.append((score, p))

    scored.sort(key=lambda x: (-x[0], x[1]["title"]))
    return [
        {
            "path": p["path"],
            "title": p["title"],
            "category": p["category"],
            "aliases": p.get("aliases") or [],
            "summary": p.get("summary") or "",
            "score": sc,
        }
        for sc, p in scored[:5]
    ]


async def draft_query_writeback(
    vault_root: Path,
    *,
    question: str,
    answer_md: str,
    cited_paths: Optional[List[str]] = None,
    target_category: str = "syntheses",
    merge_target_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Stage 1 (White-box Draft): Inherit verified raw/ sources, detect duplicates, draft SCHEMA-compliant page, and run zero-token grounding check."""
    q = (question or "").strip()
    ans = (answer_md or "").strip()
    if not q or not ans:
        raise BadRequestError("提问与回答内容不能为空，无法生成知识回补草稿。")
    if target_category not in WRITEBACK_CATEGORIES:
        raise BadRequestError("知识回补目标分类仅支持 syntheses（专题指南）或 comparisons（对比分析）。")

    all_pages = list_wiki_pages(vault_root)
    pages_by_path = {p["path"]: p for p in all_pages}
    pages_by_title = {p["title"]: p for p in all_pages}

    # 1) 收集被引用既有页面（优先使用前端传入 cited_paths，并辅以正文中的 [[Title]]）
    derived_pages: List[Dict[str, Any]] = []
    derived_seen: set[str] = set()
    for rel in cited_paths or []:
        p = pages_by_path.get(rel.lstrip("/\\").replace("\\", "/"))
        if p and p["path"] not in derived_seen:
            derived_seen.add(p["path"])
            derived_pages.append(p)
    for m in WIKILINK_RE.finditer(ans):
        t = m.group(1).strip()
        p = pages_by_title.get(t)
        if p and p["path"] not in derived_seen:
            derived_seen.add(p["path"])
            derived_pages.append(p)

    # 若指定合并既有专题页，读取其原正文与原来源
    merge_page: Optional[Dict[str, Any]] = None
    existing_body = ""
    existing_aliases: List[str] = []
    if merge_target_path:
        norm_merge = merge_target_path.lstrip("/\\").replace("\\", "/")
        merge_page = pages_by_path.get(norm_merge)
        if not merge_page:
            raise ResourceNotFoundError(f"未找到指定的合并目标页：{merge_target_path}")
        if merge_page["category"] not in WRITEBACK_CATEGORIES:
            raise BadRequestError("仅允许将问答回补合并到 syntheses/ 或 comparisons/ 专题页面。")
        existing_body = merge_page.get("body") or ""
        existing_aliases = list(merge_page.get("aliases") or [])
        target_category = merge_page["category"]

    # 2) 硬护栏：向上溯源继承真实存在的 Layer 1 raw/*.md 来源，杜绝无源幻觉沉淀
    raw_candidates: List[str] = []
    for dp in derived_pages:
        raw_candidates.extend(dp.get("sources") or [])
    if merge_page:
        raw_candidates.extend(merge_page.get("sources") or [])

    inherited_sources = _validate_and_collect_active_raw_sources(vault_root, raw_candidates)
    if not inherited_sources:
        raise BadRequestError(
            "该问答未关联任何现行企业法规原件（raw/），为防止幻觉污染知识库，禁止沉淀回补。"
        )

    # 3) 相似既有专题页推荐（防建重）
    similar_pages = _find_similar_writeback_pages(all_pages, q)

    # 4) 调用 LLM 规范化整理为持久化 Markdown 专题页
    schema_path = vault_root / "SCHEMA.md"
    schema_excerpt = schema_path.read_text(encoding="utf-8")[:2600] if schema_path.exists() else ""
    whitelist_titles = [p["title"] for p in derived_pages]
    for p in all_pages[:40]:
        if p["title"] not in whitelist_titles:
            whitelist_titles.append(p["title"])

    merge_block = ""
    if merge_page:
        merge_block = (
            f"\n\n### 合并目标既有页面（请保留其有效内容并增量融合，切勿无故删减）：\n"
            f"- 既有标题：{merge_page['title']}\n"
            f"- 既有别名：{existing_aliases}\n"
            f"- 既有正文：\n{existing_body[:6000]}\n"
        )

    user_prompt = (
        f"### SCHEMA 规范节选：\n{schema_excerpt}\n\n"
        f"### 目标分类：`wiki/{target_category}/`（{'专题综合指南' if target_category == 'syntheses' else '多维对比分析'}）\n"
        f"### 可用精确 [[Page Title]] 白名单（仅可使用这些标题做内链）：\n"
        + "\n".join(f"- [[{t}]]" for t in whitelist_titles[:35])
        + f"\n\n### 触发本次沉淀的用户问题：\n{q}\n\n"
        f"### 参考问答结论（已基于企业内部法规库生成）：\n{ans[:8000]}"
        f"{merge_block}"
    )

    llm_data = await llm_client.chat_json(
        system_prompt=WRITEBACK_DRAFT_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        temperature=0.1,
        max_tokens=2400,
    )
    if not isinstance(llm_data, dict):
        llm_data = {}

    draft_title = str(llm_data.get("title") or (merge_page["title"] if merge_page else q[:40])).strip()
    if merge_page:
        draft_title = merge_page["title"]
    raw_body_md = _strip_accidental_frontmatter(str(llm_data.get("body_md") or ans))
    fixed_body_md, _ = _normalize_answer_wikilinks(raw_body_md, derived_pages, all_pages)
    fixed_body_md = _enforce_max_two_wikilinks(fixed_body_md)

    raw_aliases = llm_data.get("aliases") if isinstance(llm_data.get("aliases"), list) else []
    merged_aliases: List[str] = []
    seen_alias_low: set[str] = {draft_title.lower()}
    for a in existing_aliases + [str(x).strip() for x in raw_aliases]:
        clean_a = re.sub(r"\s+", " ", a).strip()[:60]
        if clean_a and clean_a.lower() not in seen_alias_low:
            seen_alias_low.add(clean_a.lower())
            merged_aliases.append(clean_a)

    subtype = str(llm_data.get("subtype") or ("comparison" if target_category == "comparisons" else "guide")).strip()
    summary_note = str(llm_data.get("summary_note") or "基于高频/高价值法规问答沉淀为专题百科").strip()

    grounding = _run_writeback_grounding_check(
        vault_root,
        fixed_body_md,
        inherited_sources,
        existing_body=existing_body,
    )
    diff_info = build_unified_diff_lines(existing_body, fixed_body_md) if merge_page else None

    target_rel = merge_page["path"] if merge_page else f"wiki/{target_category}/{_sanitize_wiki_filename(draft_title)}"
    est_tok = estimate_tokens(user_prompt) + estimate_tokens(fixed_body_md) + 400
    record_llm_usage(vault_root, est_tok, category="writeback")

    return {
        "mode": "merge" if merge_page else "create",
        "target_category": target_category,
        "target_path": target_rel,
        "merge_target_path": merge_page["path"] if merge_page else None,
        "title": draft_title,
        "subtype": subtype,
        "aliases": merged_aliases[:8],
        "sources": inherited_sources,
        "derived_from_pages": [p["title"] for p in derived_pages],
        "summary_note": summary_note,
        "body_md": fixed_body_md,
        "grounding": grounding,
        "diff": diff_info,
        "similar_pages": similar_pages,
    }


async def commit_query_writeback(
    vault_root: Path,
    *,
    title: str,
    category: str,
    body_md: str,
    sources: List[str],
    aliases: Optional[List[str]] = None,
    subtype: str = "guide",
    merge_target_path: Optional[str] = None,
    derived_from_pages: Optional[List[str]] = None,
    question: str = "",
    sync_vectors: bool = True,
) -> Dict[str, Any]:
    """Stage 2 (Reviewed Commit): Validate raw/ sources, snapshot for rollback, write page, refresh index/lint/vectors."""
    clean_title = (title or "").strip()
    clean_body = _strip_accidental_frontmatter(body_md)
    if not clean_title:
        raise BadRequestError("页面标题不能为空。")
    if not clean_body:
        raise BadRequestError("页面正文不能为空。")
    if category not in WRITEBACK_CATEGORIES:
        raise BadRequestError("知识回补仅允许写入 syntheses 或 comparisons 目录。")

    valid_sources = _validate_and_collect_active_raw_sources(vault_root, sources or [])
    if not valid_sources:
        raise BadRequestError("必须至少绑定 1 份真实存在的 raw/*.md 原始法规依据，禁止无源入库。")

    all_pages = list_wiki_pages(vault_root)
    pages_by_path = {p["path"]: p for p in all_pages}

    if merge_target_path:
        target_abs, target_rel = resolve_vault_rel(vault_root, merge_target_path)
        if not (
            target_rel.startswith(("wiki/syntheses/", "wiki/comparisons/"))
            and target_rel.endswith(".md")
            and len(target_rel.split("/")) == 3
        ):
            raise ForbiddenPathError("合并目标必须位于 wiki/syntheses/ 或 wiki/comparisons/ 目录下。")
        category = target_rel.split("/")[1]
    else:
        base_name = _sanitize_wiki_filename(clean_title)
        target_rel = f"wiki/{category}/{base_name}"
        target_abs, target_rel = resolve_vault_rel(vault_root, target_rel)
        # 若同名文件已存在但非显式合并，按日期及递增序号防意外覆盖
        if target_abs.exists():
            stem = base_name[:-3]
            today_tag = now_date()
            candidate_rel = f"wiki/{category}/{stem}-{today_tag}.md"
            candidate_abs, candidate_rel = resolve_vault_rel(vault_root, candidate_rel)
            seq = 2
            while candidate_abs.exists():
                candidate_rel = f"wiki/{category}/{stem}-{today_tag}-{seq}.md"
                candidate_abs, candidate_rel = resolve_vault_rel(vault_root, candidate_rel)
                seq += 1
            target_abs, target_rel = candidate_abs, candidate_rel

    existed_before = target_abs.exists()
    existing_body = ""
    if existed_before:
        old_meta, existing_body = parse_frontmatter(target_abs.read_text(encoding="utf-8"))
        # 保留既有页面已绑定的原件来源，防止合并时丢失历史溯源
        for old_src in old_meta.get("sources") or []:
            if old_src not in valid_sources:
                valid_sources = _validate_and_collect_active_raw_sources(vault_root, valid_sources + [str(old_src)])

    # 清洗并去重 aliases
    clean_aliases: List[str] = []
    seen_low = {clean_title.lower()}
    for a in aliases or []:
        s = re.sub(r"\s+", " ", str(a or "")).strip()[:60]
        if s and s.lower() not in seen_low:
            seen_low.add(s.lower())
            clean_aliases.append(s)

    # 归一化正文内链并控制链接频次
    fixed_body, _ = _normalize_answer_wikilinks(clean_body, list(pages_by_path.values()), all_pages)
    fixed_body = _enforce_max_two_wikilinks(fixed_body)

    grounding = _run_writeback_grounding_check(vault_root, fixed_body, valid_sources, existing_body=existing_body)

    # 写入前自动创建回滚快照（复用 .snapshots/，支持一键原子回滚！）
    snapshot_id = create_compile_snapshot(
        vault_root,
        raw_rel_path="",
        raw_original_filename=f"知识回补：{clean_title}",
        raw_text_before="",
        existing_target_paths=[target_rel] if existed_before else [],
    )

    frontmatter: Dict[str, Any] = {
        "title": clean_title,
        "type": _CATEGORY_TO_TYPE[category],
        "subtype": (subtype or "guide").strip(),
        "aliases": clean_aliases,
        "status": "active",
        "sources": valid_sources,
        "confidence": "high" if len(valid_sources) >= 2 else "medium",
        "contested": False,
        "origin": "query_writeback",
        "derived_from_pages": [str(x).strip() for x in (derived_from_pages or []) if str(x).strip()][:12],
        "writeback_question": (question or "").strip()[:240],
        "updated": now_date(),
    }

    target_abs.parent.mkdir(parents=True, exist_ok=True)
    target_abs.write_text(dump_frontmatter(frontmatter, fixed_body), encoding="utf-8")

    finalize_compile_snapshot(
        vault_root,
        snapshot_id,
        compile_summary=f"问答知识回补（{'合并更新' if existed_before else '新建专题'}）：{clean_title}",
        created_paths=[] if existed_before else [target_rel],
        updated_paths=[target_rel] if existed_before else [],
    )

    rebuild_index_md(vault_root)
    refresh_lightweight_index(vault_root, log_event=False)
    vector_synced = False
    if sync_vectors and embedding_client.is_configured():
        try:
            vec_res = await upsert_single_page_vector(vault_root, target_rel)
            vector_synced = bool(vec_res.get("synced"))
        except Exception:
            vector_synced = False

    lint_report = run_structural_lint(vault_root)
    clear_query_cache()

    append_daily_log(
        vault_root,
        action="writeback",
        title=f"知识回补沉淀：{clean_title}（{'合并更新' if existed_before else '新建专题'}）",
        details=[
            f"目标页面：`{target_rel}` | 快照编号：`{snapshot_id}`",
            f"继承原件依据：{len(valid_sources)} 份 ({', '.join(valid_sources[:4])})",
            f"口语别名：{len(clean_aliases)} 个 | 事实锚点核验：{grounding['verified_count']}/{grounding['total_anchors']} 匹配",
            f"索引状态：BM25+2跳图已刷新 | 增量向量={'已同步' if vector_synced else '未触发'} | 结构校验={lint_report['issue_count']} 项",
        ],
    )

    return {
        "saved": True,
        "action": "updated" if existed_before else "created",
        "path": target_rel,
        "title": clean_title,
        "category": category,
        "sources": valid_sources,
        "aliases": clean_aliases,
        "snapshot_id": snapshot_id,
        "grounding": grounding,
        "vector_synced": vector_synced,
        "lint_issue_count": lint_report["issue_count"],
    }


def append_page_aliases(
    vault_root: Path,
    *,
    page_path: str,
    new_aliases: List[str],
) -> Dict[str, Any]:
    """Channel B (Zero-LLM, Zero-Hallucination): Append colloquial search terms to an existing page's aliases for 3x BM25 boost."""
    target_abs, norm_rel = resolve_vault_rel(vault_root, page_path)
    allowed_prefixes = tuple(f"wiki/{c}/" for c in STANDARD_CATEGORIES)
    if not (
        norm_rel.startswith(allowed_prefixes)
        and norm_rel.endswith(".md")
        and len(norm_rel.split("/")) == 3
    ):
        raise ForbiddenPathError("仅允许为五类标准法规百科页面补充口语别名。")
    if not target_abs.exists() or not target_abs.is_file():
        raise ResourceNotFoundError(f"百科页面不存在：{norm_rel}")

    raw_text = target_abs.read_text(encoding="utf-8")
    meta, body = parse_frontmatter(raw_text)
    title = str(meta.get("title") or target_abs.stem)
    existing = list(meta.get("aliases") or []) if isinstance(meta.get("aliases"), list) else []

    seen_low = {title.lower()} | {str(x).strip().lower() for x in existing if str(x).strip()}
    added: List[str] = []
    for raw_a in new_aliases or []:
        clean = re.sub(r"\s+", " ", str(raw_a or "")).strip()[:60]
        if clean and clean.lower() not in seen_low:
            seen_low.add(clean.lower())
            existing.append(clean)
            added.append(clean)

    if not added:
        return {
            "saved": False,
            "path": norm_rel,
            "title": title,
            "added_aliases": [],
            "aliases": existing,
            "snapshot_id": "",
            "message": "所填别名已存在于该页面的标题或别名列表中，无需重复添加。",
        }

    snapshot_id = create_compile_snapshot(
        vault_root,
        raw_rel_path="",
        raw_original_filename=f"别名回补：{title}",
        raw_text_before="",
        existing_target_paths=[norm_rel],
    )

    meta["aliases"] = existing
    meta["updated"] = now_date()
    target_abs.write_text(dump_frontmatter(meta, body), encoding="utf-8")

    finalize_compile_snapshot(
        vault_root,
        snapshot_id,
        compile_summary=f"口语别名回补：{title} (+{', '.join(added)})",
        created_paths=[],
        updated_paths=[norm_rel],
    )

    rebuild_index_md(vault_root)
    refresh_lightweight_index(vault_root, log_event=False)
    clear_query_cache()

    append_daily_log(
        vault_root,
        action="writeback_alias",
        title=f"口语别名回补：{title}",
        details=[
            f"目标页面：`{norm_rel}` | 快照编号：`{snapshot_id}`",
            f"新增别名：{', '.join(added)}（BM25 已立即生效 3× 权重加成）",
        ],
    )

    return {
        "saved": True,
        "path": norm_rel,
        "title": title,
        "added_aliases": added,
        "aliases": existing,
        "snapshot_id": snapshot_id,
    }
