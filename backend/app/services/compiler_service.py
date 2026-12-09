from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.clients.ark_client import llm_client
from app.core.exceptions import BadRequestError, ModelGatewayError, ResourceNotFoundError
from app.core.guard import check_daily_budget, record_llm_usage
from app.repositories.vault_repo import (
    CATEGORY_TO_TYPE,
    STANDARD_CATEGORIES,
    append_daily_log,
    dump_frontmatter,
    estimate_tokens,
    list_wiki_pages,
    now_date,
    parse_frontmatter,
    rebuild_index_md,
    resolve_vault_path,
    safe_filename,
)
from app.services.compile_audit_service import (
    build_compile_audit_report,
    build_focused_excerpt,
    build_relevant_existing_catalog,
    create_compile_snapshot,
    extract_document_outline,
    finalize_compile_snapshot,
    format_outline_for_prompt,
    match_existing_page,
)
from app.services.indexer_service import refresh_lightweight_index
from app.services.init_service import init_vault
from app.services.linter_service import run_structural_lint

PLAN_SYSTEM_PROMPT = """你是严格遵守标准 LLMWiki 规范的企业法规知识架构师。
请阅读 SCHEMA.md、最相关既有百科目录以及待编译的 raw 原始资料（含全景章节结构），为本次资料规划要新建或更新的 Wiki 页面清单（仅输出轻量元数据规划，不要输出正文！）。

规划原则：
1. 【强制中英双语规范】即便原始资料为纯英文欧盟公报/执法报告，**所有规划页面的 `title` 与 `focus` 必须使用规范、专业的简体中文**；同时在 `aliases` 中**必须同时包含英文官方文号/简称/高频英文术语**（如 `EU 2023/1542`、`Battery Regulation`、`ESPR`、`GPSR`、`PPWR`、`DPP`）以及**中文俗称**，确保中英文混合搜索均可精准命中。
2. 每次编译聚焦规划 4~6 篇最高价值的原子页面：
   - 必须包含 1 篇 `summaries`（来源摘要页，filename 使用英文/拼音 kebab-case，如 `summary-eu-battery-2023-1542.md`）
   - 1~2 篇 `entities`（核心法规实体页或具体机构/案例页，专有名词）
   - 1~2 篇 `concepts`（核心合规概念/义务主题页，务必在 aliases 中填入一线业务常用中英文别名！）
   - 0~1 篇 `comparisons` 或 `syntheses`（如有跨条款对比或业务实操综合指南价值）
3. 如果既有百科目录中已存在同主题页面，请复用完全一致的 `title` 以便增量合并，严禁换个括号或近义词重复建页。
4. 严禁编造 raw 资料中未出现的文号或数据；如管理员提供了「额外提取重点提示」，请务必优先体现到页面规划与 focus 要点中。

只输出严格合法的精简 JSON 对象：
{
  "compile_summary": "一句话中文总结本次编译规划",
  "planned_pages": [
    {
      "category": "summaries | entities | concepts | comparisons | syntheses",
      "filename": "文件名.md",
      "title": "页面标准中文标题",
      "subtype": "regulation | case | org | obligation | guide | null",
      "aliases": ["英文简称/文号", "中文口语别名"],
      "status": "active | upcoming | revised | repealed",
      "contested": false,
      "focus": "本页要提炼的核心中文内容要点（不超过100字）"
    }
  ]
}
"""

PAGE_WRITER_SYSTEM_PROMPT = """你是严格遵守标准 LLMWiki 规范的企业法规知识撰写员。
请根据原始资料（raw）和规划要点，直接输出该 Wiki 页面的**纯 Markdown 正文**（不要输出 YAML frontmatter，不要包在 ```markdown 代码块中，不要输出 JSON）。

严格纪律：
1. 【强制中文精炼 + 双语对照】即便原始资料为纯英文欧盟法规或英文报告，**全文必须使用规范、清晰的简体中文撰写**；首次提及关键法条术语或官方名称时可用「中文术语（English Term）」对照，并保留精确条款编号（如 `Art.7`、`Article 12`、`Annex II`）与原始页码 `[Page N]`，方便业务核对英文原件；
2. 仅依据提供的原始资料与既有页面内容撰写，严禁凭记忆编造未出现的法条序号、时间、年份或百分比数值；
3. 若为增量更新既有页面（非修订替代模式），必须保留既有页面中来自其他来源的有效内容，严禁无故删减已有细节；
4. 交叉引用必须使用精确的 [[Page Title]]（不要加反引号），且只能引用下方「允许链接的页面标题清单」中精确存在的标题；
5. 同一目标页面在单篇文章中最多出现 2 次 [[Page Title]]（其余提及写纯文本）；
6. 用清晰易懂的 `##` 分节结构呈现，关键合规义务、适用范围、时间节点与实操要求尽量用列表或 Markdown 表格清晰归纳，方便业务人员检索阅读。
"""


_STATUTE_CHAPTER_RE = re.compile(r"^(CHAPTER\s+[IVXLCDM0-9]+|第[一二三四五六七八九十百0-9]+章)\b.*", re.IGNORECASE)
_STATUTE_ARTICLE_RE = re.compile(r"^(Article\s+[0-9]+[A-Za-z]?)\s*$", re.IGNORECASE)
_STATUTE_ANNEX_RE = re.compile(r"^(ANNEX\s+[IVXLCDM0-9]+)\b.*", re.IGNORECASE)


_EXCEL_CAT_COL_HINTS = ("分类", "类别", "大类", "小类", "角色", "主体", "领域", "类型", "category", "role", "type")
_EXCEL_TRIVIAL_BOOL_VALUES = {
    "是", "否", "有", "无", "y", "n", "yes", "no", "true", "false",
    "适用", "不适用", "待评估", "待确认", "无影响", "-", "/", "n/a", "na", "none",
}
_EXCEL_NUM_DATE_RE = re.compile(r"^[\d\-/.:\s%]+$")


def _summarize_sheet_category_values(sheet_body: str) -> List[str]:
    """Extract distinct value counts for key classification/role columns via header hints + low-cardinality statistics."""
    lines = sheet_body.splitlines()
    header_cells: List[str] = []
    data_start = -1
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s.startswith("|") and i + 1 < len(lines) and re.match(r"^\|\s*:?-{2,}", lines[i + 1].strip()):
            raw = s.strip("|")
            header_cells = [c.replace("\\|", "|").strip() for c in re.split(r"(?<!\\)\|", raw)]
            data_start = i + 2
            break
    if not header_cells or data_start < 0:
        return []

    parsed_rows: List[List[str]] = []
    for ln in lines[data_start:]:
        s = ln.strip()
        if not s.startswith("|"):
            break
        parsed_rows.append([c.replace("\\|", "|").strip() for c in re.split(r"(?<!\\)\|", s.strip("|"))])
    if not parsed_rows:
        return []

    hint_cols: List[tuple[int, str]] = []
    hint_idx_set: set[int] = set()
    for idx, h in enumerate(header_cells):
        hl = h.lower().strip()
        if idx == 0 and hl in ("行号", "row"):
            continue
        if any(hint in hl for hint in _EXCEL_CAT_COL_HINTS):
            hint_cols.append((idx, h))
            hint_idx_set.add(idx)

    stat_cols: List[tuple[int, str]] = []
    if len(parsed_rows) >= 4:
        for idx, h in enumerate(header_cells):
            if idx in hint_idx_set:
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
            if {v.lower() for v in distinct} <= _EXCEL_TRIVIAL_BOOL_VALUES:
                continue
            if all(_EXCEL_NUM_DATE_RE.match(v) for v in distinct):
                continue
            avg_len = sum(len(v) for v in distinct) / len(distinct)
            max_len = max(len(v) for v in distinct)
            if avg_len <= 24.0 and max_len <= 60:
                stat_cols.append((idx, h))

    # Keep hint-matched columns first so existing sheet summaries stay 100% deterministic
    target_cols = hint_cols + stat_cols
    if not target_cols:
        return []

    col_counts: Dict[str, Dict[str, int]] = {h: {} for _, h in target_cols}
    for cells in parsed_rows:
        for col_idx, col_name in target_cols:
            if col_idx < len(cells):
                val = cells[col_idx].strip()
                if val and len(val) <= 60:
                    col_counts[col_name][val] = col_counts[col_name].get(val, 0) + 1

    summaries: List[str] = []
    for _, col_name in target_cols[:3]:
        counts = col_counts.get(col_name) or {}
        if not counts:
            continue
        items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        parts = [f"{k}({v}行)" for k, v in items[:25]]
        suffix = f" 等共 {len(counts)} 类" if len(counts) > 25 else ""
        summaries.append(f"- 【{col_name} 全量分类分布】：{'、'.join(parts)}{suffix}")
    return summaries


def _build_multisheet_excel_digest(raw_body: str, max_chars: int) -> str:
    """Build a sheet-balanced digest for large multi-sheet Excels so middle sheets (e.g. 合规义务评估) are never truncated away."""
    lines = raw_body.splitlines()
    sheets: List[Dict[str, str]] = []
    cur_name = ""
    cur_lines: List[str] = []
    preamble_lines: List[str] = []

    for ln in lines:
        s = ln.strip()
        if s.startswith("## Sheet:"):
            if cur_name:
                sheets.append({"name": cur_name, "text": "\n".join(cur_lines).strip()})
            cur_name = s[len("## Sheet:") :].strip()
            cur_lines = [ln]
        elif cur_name:
            cur_lines.append(ln)
        else:
            preamble_lines.append(ln)
    if cur_name:
        sheets.append({"name": cur_name, "text": "\n".join(cur_lines).strip()})

    if len(sheets) < 2:
        return ""

    toc_lines = [
        f"### [智能抽纲说明] 本文档为多工作表超长 Excel（共 {len(raw_body):,} 字符，{len(sheets)} 张工作表），已为每张业务工作表均衡分配摘录配额并保留关键分类分布。",
        "### 工作表全景大纲",
    ]
    substantive_sheets: List[Dict[str, Any]] = []
    for sh in sheets:
        cat_notes = _summarize_sheet_category_values(sh["text"])
        is_instruction = "填写说明" in sh["name"]
        toc_lines.append(f"- Sheet: {sh['name']}（约 {len(sh['text']):,} 字）" + (" [模板说明，摘录中已略过]" if is_instruction else ""))
        if not is_instruction:
            substantive_sheets.append(
                {
                    "name": sh["name"],
                    "text": sh["text"],
                    "cat_notes": cat_notes,
                    "weight": 1.5 if any(k in sh["name"] for k in ("义务", "评估", "基础")) else 1.0,
                }
            )

    if not substantive_sheets:
        return ""

    preamble = "\n".join(preamble_lines).strip()[:600]
    header_block = "\n".join(toc_lines)
    if preamble:
        header_block = f"{preamble}\n\n{header_block}"

    remaining_budget = max(4000, max_chars - len(header_block) - 400)

    # Water-filling allocation: sheets smaller than their weighted share get 100% full text,
    # and leftover budget is redistributed to larger sheets.
    allocations: Dict[int, int] = {}
    unassigned = list(range(len(substantive_sheets)))
    while unassigned:
        total_w = sum(substantive_sheets[i]["weight"] for i in unassigned)
        changed = False
        for i in list(unassigned):
            share = int(remaining_budget * (substantive_sheets[i]["weight"] / max(0.1, total_w)))
            need = len(substantive_sheets[i]["text"]) + sum(len(n) + 2 for n in substantive_sheets[i]["cat_notes"]) + 60
            if need <= share:
                allocations[i] = need
                remaining_budget = max(0, remaining_budget - need)
                unassigned.remove(i)
                changed = True
        if not changed:
            total_w = sum(substantive_sheets[i]["weight"] for i in unassigned)
            for i in unassigned:
                allocations[i] = max(1200, int(remaining_budget * (substantive_sheets[i]["weight"] / max(0.1, total_w))))
            break

    section_parts: List[str] = [header_block]
    for i, sh in enumerate(substantive_sheets):
        cap = allocations.get(i, 2000)
        notes_prefix = ("\n".join(sh["cat_notes"]) + "\n\n") if sh["cat_notes"] else ""
        text = sh["text"]
        if len(notes_prefix) + len(text) <= cap:
            section_parts.append(f"{notes_prefix}{text}".strip())
        else:
            avail = max(800, cap - len(notes_prefix) - 120)
            head_part = text[: int(avail * 0.65)].rstrip()
            tail_part = text[-int(avail * 0.35) :].lstrip()
            section_parts.append(
                f"{notes_prefix}{head_part}\n\n...（Sheet「{sh['name']}」中间行已省略，保留首尾与全量分类分布，问答阶段支持全量精准下钻）...\n\n{tail_part}"
            )

    return "\n\n".join(section_parts)[:max_chars]


def _build_smart_compile_excerpt(raw_body: str, max_chars: int = 28000) -> str:
    """Build a structure-aware digest for long EU official PDFs (60-150 pages) without losing operative articles."""
    if len(raw_body) <= max_chars:
        return raw_body

    lines = raw_body.splitlines()
    enacting_idx = -1
    article_headings: List[str] = []
    current_page = ""
    annex_start_idx = -1

    for idx, line in enumerate(lines):
        s = line.strip()
        if s.startswith("## [Page "):
            current_page = s.replace("## ", "").strip()
            continue
        if enacting_idx == -1 and re.search(r"HAVE\s+ADOPTED\s+THIS\s+(REGULATION|DIRECTIVE)", s, re.IGNORECASE):
            enacting_idx = idx
        if annex_start_idx == -1 and _STATUTE_ANNEX_RE.match(s) and idx > max(enacting_idx, 50):
            annex_start_idx = idx

        if _STATUTE_CHAPTER_RE.match(s):
            next_title = ""
            if idx + 1 < len(lines):
                nt = lines[idx + 1].strip()
                if nt and not nt.startswith("## ") and len(nt) <= 120:
                    next_title = f" — {nt}"
            article_headings.append(f"- **{s}{next_title}** {current_page}".strip())
        elif _STATUTE_ARTICLE_RE.match(s):
            next_title = ""
            if idx + 1 < len(lines):
                nt = lines[idx + 1].strip()
                if nt and not nt.startswith("## ") and not re.match(r"^\d+\.", nt) and len(nt) <= 140:
                    next_title = f": {nt}"
            article_headings.append(f"  - {s}{next_title} {current_page}".strip())
        elif _STATUTE_ANNEX_RE.match(s) and len(s) <= 80:
            article_headings.append(f"- **{s}** {current_page}".strip())

    # 场景 A：欧盟/长篇法条型 PDF（避免前 2.6 万字全耗在 Whereas 序言上！）
    if enacting_idx != -1 or len(article_headings) >= 6:
        parts: List[str] = []
        parts.append(
            "### [智能抽纲说明] 本文档为超长官方法规（共 "
            + f"{len(raw_body):,} 字符），已自动跳过冗长立法序言并提取全书目录、核心正文条款及末尾生效/罚则条款。\n"
        )
        parts.append("### 1. 法规标题与发布抬头\n" + raw_body[:2200].strip())
        if article_headings:
            toc_text = "\n".join(article_headings[:160])[:5500]
            parts.append("### 2. 全书完整条款与附录目录（含页码锚点）\n" + toc_text)
        body_start_line = enacting_idx if enacting_idx != -1 else 0
        operative_end_line = annex_start_idx if annex_start_idx != -1 else len(lines)
        operative_text = "\n".join(lines[body_start_line:operative_end_line]).strip()
        if operative_text:
            parts.append("### 3. 核心正文条款摘录\n" + operative_text[:15500])
        if len(operative_text) > 19000:
            parts.append("### 4. 末尾罚则、废止与生效日期条款\n" + operative_text[-3500:])
        return "\n\n".join(parts)[:max_chars]

    # 场景 B：多工作表超长 Excel（法规基础信息 + 章节解读 + 合规义务评估 + 里程碑）-> 分表均衡抽纲 + 保留全量分类分布
    excel_digest = _build_multisheet_excel_digest(raw_body, max_chars=max_chars)
    if excel_digest:
        return excel_digest

    # 场景 C：普通超长文档（如大型执法报告 PDF / Word）-> 目录大纲 + 头部 + 尾部
    sec_headings = [l.strip() for l in lines if l.strip().startswith("## ")]
    toc_block = ""
    if sec_headings:
        toc_block = "### 文档章节大纲\n" + "\n".join(f"- {h[3:].strip()}" for h in sec_headings[:80])[:2500] + "\n\n"
    head_len = max(12000, max_chars - len(toc_block) - 5500)
    tail_len = 5000
    return (
        f"{toc_block}"
        f"{raw_body[:head_len]}\n\n"
        f"...（中间部分因超长已省略，总长度 {len(raw_body):,} 字符；精准写页阶段将按主题定向抽文，问答阶段支持全文明细下钻）...\n\n"
        f"{raw_body[-tail_len:]}"
    )


def _strip_outer_fence(md: str) -> str:
    text = md.strip()
    m = re.match(r"^```(?:markdown|md)?\s*\n([\s\S]*?)\n```\s*$", text)
    if m:
        text = m.group(1).strip()
    _, body = parse_frontmatter(text)
    return body.strip() if body.strip() else text


def _load_supersedes_context(vault_root: Path, raw_meta: Dict[str, Any]) -> Dict[str, str]:
    supersedes_path = str(raw_meta.get("supersedes") or "").strip()
    old_filename = ""
    old_excerpt = ""
    if supersedes_path:
        try:
            old_file = resolve_vault_path(vault_root, supersedes_path)
            if old_file.exists():
                old_meta, old_body = parse_frontmatter(old_file.read_text(encoding="utf-8"))
                old_filename = str(old_meta.get("original_filename") or old_file.name)
                old_excerpt = _build_smart_compile_excerpt(old_body, max_chars=8000)
        except Exception:
            pass
    return {
        "supersedes_path": supersedes_path,
        "old_filename": old_filename,
        "old_excerpt": old_excerpt,
    }


def _normalize_planned_specs(
    raw_items: List[Dict[str, Any]],
    raw_file: Path,
    raw_meta: Dict[str, Any],
    existing_pages: List[Dict[str, Any]],
    auto_match_existing: bool = True,
) -> List[Dict[str, Any]]:
    """Normalize planned specs, enforce 1 mandatory summary page, and bind existing merge targets."""
    existing_by_path = {p["path"]: p for p in existing_pages}
    valid_specs: List[Dict[str, Any]] = []
    seen_titles: set[str] = set()

    for item in raw_items[:10]:
        cat = str(item.get("category") or "").strip().lower()
        if cat not in STANDARD_CATEGORIES:
            continue
        title = str(item.get("title") or Path(str(item.get("filename") or "untitled")).stem).strip()
        if not title or title in seen_titles:
            continue
        seen_titles.add(title)

        aliases = item.get("aliases") or []
        if isinstance(aliases, str):
            aliases = [a.strip() for a in re.split(r"[,，、;；]", aliases) if a.strip()]
        aliases_clean = [str(a).strip() for a in aliases if str(a).strip()]

        explicit_merge = item.get("merge_target_path")
        matched_page: Optional[Dict[str, Any]] = None
        match_mode = "none"

        if explicit_merge is not None:
            # 管理员在白盒规划弹窗中明确指定了合并目标（或显式留空表示强制新建）
            clean_mp = str(explicit_merge).strip().lstrip("/\\").replace("\\", "/")
            if clean_mp and clean_mp in existing_by_path:
                matched_page = existing_by_path[clean_mp]
                match_mode = "manual"
        elif auto_match_existing:
            matched_page, match_mode = match_existing_page(title, aliases_clean, cat, existing_pages)

        # 若自动/手动命中既有页，统一以既有页的真实标题、目录和路径为准，彻底防建重
        if matched_page:
            if match_mode in ("normalized", "alias") and title not in aliases_clean and title != matched_page["title"]:
                aliases_clean.append(title)
            title = matched_page["title"]
            cat = matched_page["category"]
            fname = matched_page["filename"]
        else:
            raw_fname = str(item.get("filename") or f"{title}.md").strip()
            if not raw_fname.endswith(".md"):
                raw_fname += ".md"
            fname = safe_filename(Path(raw_fname).stem, lowercase=(cat == "summaries")) + ".md"

        valid_specs.append(
            {
                "category": cat,
                "filename": fname,
                "title": title,
                "subtype": item.get("subtype"),
                "aliases": aliases_clean,
                "status": str(item.get("status") or "active"),
                "contested": bool(item.get("contested", False)),
                "focus": str(item.get("focus") or "准确提炼原始资料中与本主题相关的核心合规要点"),
                "merge_target_path": matched_page["path"] if matched_page else "",
                "planned_action": "update" if matched_page else "create",
                "match_mode": match_mode,
                "existing_chars": len(matched_page.get("body") or "") if matched_page else 0,
                "existing_source_count": len(matched_page.get("sources") or []) if matched_page else 0,
            }
        )

    # 确定性保底：每次编译至少包含 1 篇 summaries 来源摘要页（作为 Layer 1 溯源锚点）
    if valid_specs and not any(s["category"] == "summaries" for s in valid_specs):
        doc_title = str(raw_meta.get("title") or raw_file.stem).strip()
        sum_title = f"{doc_title} 来源摘要"
        sum_fname = safe_filename(f"summary-{raw_file.stem}", lowercase=True) + ".md"
        valid_specs.insert(
            0,
            {
                "category": "summaries",
                "filename": sum_fname,
                "title": sum_title,
                "subtype": None,
                "aliases": [doc_title],
                "status": "active",
                "contested": False,
                "focus": "系统自动补齐的来源摘要锚点：归纳本文档的适用范围、主要章节结构与核心合规结论",
                "merge_target_path": "",
                "planned_action": "create",
                "match_mode": "auto_guard",
                "existing_chars": 0,
                "existing_source_count": 0,
            },
        )

    return valid_specs


async def plan_raw_compile(
    vault_root: Path,
    raw_rel_path: str,
    custom_instruction: Optional[str] = None,
    record_usage: bool = True,
) -> Dict[str, Any]:
    """Stage 1 White-box Planner: inspect outline, select Top 35 existing pages, and propose an editable plan."""
    check_daily_budget(vault_root)
    init_vault(vault_root)

    raw_file = resolve_vault_path(vault_root, raw_rel_path)
    if not raw_file.exists():
        raise ResourceNotFoundError(f"未找到原始来源文件：{raw_rel_path}")

    raw_text = raw_file.read_text(encoding="utf-8")
    raw_meta, raw_body = parse_frontmatter(raw_text)
    schema_text = (vault_root / "SCHEMA.md").read_text(encoding="utf-8")

    existing_pages = list_wiki_pages(vault_root)
    outline_info = extract_document_outline(raw_body, excerpt_limit=28000)
    outline_prompt_block = format_outline_for_prompt(outline_info)
    relevant_catalog = build_relevant_existing_catalog(raw_body, existing_pages, top_k=35)
    raw_excerpt = _build_smart_compile_excerpt(raw_body, max_chars=28000)

    sup_ctx = _load_supersedes_context(vault_root, raw_meta)
    revision_plan_block = (
        f"""
## 3.5 【修订版本更新说明】
本文件是历史版本 `{sup_ctx['old_filename']}`（`{sup_ctx['supersedes_path']}`）的**最新修订替代版（v{raw_meta.get('version_no', 2)}）**。
请复用既有同名实体/概念/实操页面以便用新版彻底覆盖旧版过期评估，并规划 1 篇新版来源摘要页。
"""
        if sup_ctx["old_excerpt"]
        else ""
    )

    clean_instruction = (custom_instruction or "").strip()
    custom_block = (
        f"\n## 3.6 【管理员本次提取重点提示（高优先级）】\n{clean_instruction}\n"
        if clean_instruction
        else ""
    )

    plan_prompt = f"""## 1. 规范契约摘要 (SCHEMA.md)
{schema_text[:3500]}

## 2. 最相关既有百科目录（替代盲截断，避免重复建页）
{relevant_catalog}

## 3. 待编译原始资料
- 来源路径：`{raw_rel_path}`
- 原始文件名：`{raw_meta.get('original_filename', raw_file.name)}`
- 文件类型：`{raw_meta.get('file_type', 'md')}`
{outline_prompt_block}
{revision_plan_block}{custom_block}
```markdown
{raw_excerpt}
```

请规划 4~6 篇最高价值的标准 LLMWiki 页面，严格按精简 JSON 输出 `compile_summary` 与 `planned_pages`。"""

    plan_json = await llm_client.chat_json(
        system_prompt=PLAN_SYSTEM_PROMPT,
        user_prompt=plan_prompt,
        temperature=0.1,
        max_tokens=2048,
    )

    raw_planned = plan_json.get("planned_pages") or plan_json.get("operations") or []
    if not isinstance(raw_planned, list) or not raw_planned:
        raise ModelGatewayError("模型未返回有效的编译规划 (planned_pages 为空)。")

    valid_specs = _normalize_planned_specs(
        raw_planned,
        raw_file=raw_file,
        raw_meta=raw_meta,
        existing_pages=existing_pages,
        auto_match_existing=True,
    )
    if not valid_specs:
        raise ModelGatewayError("编译规划中没有合法的标准目录页面。")

    if record_usage:
        record_llm_usage(vault_root, estimate_tokens(plan_prompt) + 600, category="compile_plan")

    summary_note = str(plan_json.get("compile_summary") or f"规划完成：{raw_meta.get('original_filename', raw_file.name)}")
    existing_options = [
        {
            "path": p["path"],
            "title": p["title"],
            "category": p["category"],
            "status": p["status"],
            "char_count": len(p.get("body") or ""),
        }
        for p in existing_pages
    ]

    return {
        "raw_path": raw_rel_path,
        "original_filename": str(raw_meta.get("original_filename") or raw_file.name),
        "compile_summary": summary_note,
        "planned_pages": valid_specs,
        "outline_info": outline_info,
        "existing_wiki_options": existing_options,
        "supersedes": sup_ctx["supersedes_path"],
        "superseded_filename": sup_ctx["old_filename"],
        "version_no": int(raw_meta.get("version_no") or 1),
        "custom_instruction": clean_instruction,
        "_plan_prompt_tokens": estimate_tokens(plan_prompt),
    }


async def compile_raw_source(
    vault_root: Path,
    raw_rel_path: str,
    planned_pages: Optional[List[Dict[str, Any]]] = None,
    custom_instruction: Optional[str] = None,
    compile_summary: Optional[str] = None,
) -> Dict[str, Any]:
    """Step 3: Two-Stage Robust & Auditable LLMWiki Compiler with Snapshot Rollback & Grounding Check."""
    check_daily_budget(vault_root)
    init_vault(vault_root)

    raw_file = resolve_vault_path(vault_root, raw_rel_path)
    if not raw_file.exists():
        raise ResourceNotFoundError(f"未找到原始来源文件：{raw_rel_path}")

    raw_text = raw_file.read_text(encoding="utf-8")
    raw_meta, raw_body = parse_frontmatter(raw_text)
    existing_pages = list_wiki_pages(vault_root)
    existing_by_path = {p["path"]: p for p in existing_pages}

    outline_info = extract_document_outline(raw_body, excerpt_limit=28000)
    raw_excerpt = _build_smart_compile_excerpt(raw_body, max_chars=28000)
    sup_ctx = _load_supersedes_context(vault_root, raw_meta)
    supersedes_path = sup_ctx["supersedes_path"]
    old_filename = sup_ctx["old_filename"]
    old_excerpt = sup_ctx["old_excerpt"]

    clean_instruction = (custom_instruction or "").strip()
    plan_tokens_used = 0

    if planned_pages is not None:
        if not planned_pages:
            raise BadRequestError("确认生成的规划页面清单不能为空，请至少保留 1 篇页面。")
        valid_specs = _normalize_planned_specs(
            planned_pages,
            raw_file=raw_file,
            raw_meta=raw_meta,
            existing_pages=existing_pages,
            auto_match_existing=False,
        )
        if not valid_specs:
            raise BadRequestError("提交的规划清单中没有合法的标准五类目录页面。")
        summary_note = (compile_summary or "").strip() or f"按审阅确认规划编译 {raw_meta.get('original_filename', raw_file.name)}"
    else:
        plan_res = await plan_raw_compile(
            vault_root,
            raw_rel_path,
            custom_instruction=clean_instruction,
            record_usage=False,
        )
        valid_specs = plan_res["planned_pages"]
        summary_note = (compile_summary or "").strip() or plan_res["compile_summary"]
        plan_tokens_used = int(plan_res.get("_plan_prompt_tokens") or 0)

    # 1. 落盘前自动创建编译快照（备份所有将被覆盖的既有页面 + raw 原始状态）
    existing_targets_to_backup = [
        s["merge_target_path"] for s in valid_specs if s.get("merge_target_path")
    ]
    compile_id = create_compile_snapshot(
        vault_root=vault_root,
        raw_rel_path=raw_rel_path,
        raw_original_filename=str(raw_meta.get("original_filename") or raw_file.name),
        raw_text_before=raw_text,
        existing_target_paths=existing_targets_to_backup,
    )

    allowed_titles = sorted({p["title"] for p in existing_pages} | {s["title"] for s in valid_specs})
    sem = asyncio.Semaphore(4)

    async def _write_single_page(spec: Dict[str, Any]) -> Dict[str, Any]:
        merge_path = str(spec.get("merge_target_path") or "").strip()
        existing = existing_by_path.get(merge_path) if merge_path else None

        # 按本页主题从全量 raw_body 中定向抽取最相关 Sheet/章节（突破 28000 字头部盲截断）
        focused_excerpt = build_focused_excerpt(
            raw_body=raw_body,
            spec=spec,
            fallback_excerpt=raw_excerpt,
            max_chars=24000,
        )

        # 既有正文传参截断上限从 4000 提至 10000，避免增量合并悄悄吞掉长页后半段
        if old_excerpt:
            existing_block = (
                f"\n## 【重要：修订版本更新模式（替代历史旧版 {old_filename}）】\n"
                f"本次编译的是最新修订版（v{raw_meta.get('version_no', 2)}）。你必须严格以【新版原始资料】中的条款解读、合规义务评估、风险等级、责任分工与时间节点为准，**彻底覆盖并移除旧版中已取消或已过期的结论**（不要把新旧两版评估混写为口径矛盾）。\n"
                f"同时，请在页面正文末尾追加 `## 版本修订记录` 小节，简明列出本次新版（{now_date()}）相比上一版 `{old_filename}` 的核心变更点（新增/调整/移除项）。\n"
                + f"\n### 上一版本摘要参考（仅供对比提炼变更点，正文以新版为准）\n```markdown\n{old_excerpt[:5000]}\n```\n"
                + (f"\n### 既有百科正文（请以新版为权威基准进行修订更新）\n{existing['body'][:10000]}\n" if existing else "")
            )
        else:
            existing_block = (
                f"\n## 既有页面正文（增量融合：必须保留旧来源中仍有效的核心信息，严禁大幅删减既有内容；如有冲突注明来源）\n{existing['body'][:10000]}\n"
                if existing
                else ""
            )

        custom_hint_block = (
            f"\n## 管理员本次额外提取重点提示\n{clean_instruction}\n"
            if clean_instruction
            else ""
        )

        other_titles = [t for t in allowed_titles if t != spec["title"]]
        allowed_for_page = "\n".join(f"- [[{t}]]" for t in other_titles[:120]) or "_暂无其他页面_"

        writer_prompt = f"""## 目标页面信息
- 标题：{spec['title']}
- 标准目录：`wiki/{spec['category']}/` (type={CATEGORY_TO_TYPE[spec['category']]})
- 口语/简称别名：{'、'.join(spec['aliases']) or '无'}
- 撰写要点：{spec['focus']}
- 来源路径：`{raw_rel_path}`

## 允许使用 [[Page Title]] 引用的页面标题清单（禁止链接此清单之外的标题，且每个标题最多链接2次）
{allowed_for_page}
{existing_block}{custom_hint_block}
## 原始资料内容
```markdown
{focused_excerpt}
```

请直接输出本页面的纯 Markdown 正文（不含 YAML frontmatter）："""

        last_err = ""
        for attempt in range(2):
            try:
                async with sem:
                    body_raw = await llm_client.chat_text(
                        system_prompt=PAGE_WRITER_SYSTEM_PROMPT,
                        user_prompt=writer_prompt,
                        temperature=0.15,
                        max_tokens=3072,
                    )
                body_clean = _strip_outer_fence(body_raw)
                if not body_clean:
                    raise ModelGatewayError("模型返回正文为空")
                return {
                    "ok": True,
                    "spec": spec,
                    "existing": existing,
                    "body": body_clean,
                    "prompt_chars": len(writer_prompt),
                }
            except Exception as exc:
                last_err = str(exc)
                if attempt == 0:
                    await asyncio.sleep(0.5)

        return {
            "ok": False,
            "spec": spec,
            "existing": existing,
            "body": "",
            "error": last_err,
            "prompt_chars": len(writer_prompt),
        }

    generated_results = await asyncio.gather(*[_write_single_page(s) for s in valid_specs])

    failed_pages: List[Dict[str, Any]] = []
    written_pages: List[Dict[str, Any]] = []
    written_audit_records: List[Dict[str, Any]] = []
    created_paths: List[str] = []
    updated_paths: List[str] = []

    for res in generated_results:
        spec = res["spec"]
        if not res.get("ok") or not res.get("body"):
            failed_pages.append(
                {
                    "title": spec["title"],
                    "category": spec["category"],
                    "error": res.get("error") or "正文生成失败",
                }
            )
            continue

        body = res["body"]
        title = spec["title"]
        cat = spec["category"]
        existing = res.get("existing")
        old_body = existing["body"] if existing else ""

        merged_sources: List[str] = []
        if existing:
            for s in existing["sources"]:
                if supersedes_path and s == supersedes_path:
                    continue
                if s not in merged_sources:
                    merged_sources.append(s)
            target_path = vault_root / existing["path"]
        else:
            target_path = vault_root / "wiki" / cat / spec["filename"]

        if raw_rel_path not in merged_sources:
            merged_sources.append(raw_rel_path)

        merged_aliases = list(spec["aliases"])
        if existing:
            for a in existing["aliases"]:
                if a not in merged_aliases:
                    merged_aliases.append(a)

        confidence = "high" if len(merged_sources) >= 2 else "medium"
        normalized_fm: Dict[str, Any] = {
            "title": title,
            "type": CATEGORY_TO_TYPE[cat],
        }
        if spec.get("subtype") and str(spec["subtype"]).lower() != "null":
            normalized_fm["subtype"] = str(spec["subtype"])
        if merged_aliases:
            normalized_fm["aliases"] = merged_aliases
        normalized_fm["status"] = spec["status"]
        normalized_fm["sources"] = merged_sources
        normalized_fm["confidence"] = confidence
        normalized_fm["contested"] = spec["contested"]
        normalized_fm["updated"] = now_date()

        target_path.parent.mkdir(parents=True, exist_ok=True)
        action_verb = "updated" if target_path.exists() else "created"
        target_path.write_text(dump_frontmatter(normalized_fm, body), encoding="utf-8")

        rel_posix = target_path.relative_to(vault_root).as_posix()
        if action_verb == "created":
            created_paths.append(rel_posix)
        else:
            updated_paths.append(rel_posix)

        written_pages.append(
            {
                "path": rel_posix,
                "category": cat,
                "title": title,
                "action": action_verb,
                "confidence": confidence,
                "contested": normalized_fm["contested"],
            }
        )
        written_audit_records.append(
            {
                "path": rel_posix,
                "category": cat,
                "title": title,
                "action": action_verb,
                "sources": merged_sources,
                "old_body": old_body,
                "new_body": body,
            }
        )

    if not written_pages:
        first_err = failed_pages[0]["error"] if failed_pages else "模型未输出任何有效页面正文"
        raise ModelGatewayError(f"本次编译所有页面均写入失败：{first_err}")

    finalize_compile_snapshot(
        vault_root=vault_root,
        compile_id=compile_id,
        compile_summary=summary_note,
        created_paths=created_paths,
        updated_paths=updated_paths,
    )

    raw_meta["compiled"] = True
    raw_meta["last_compiled_at"] = now_date()
    raw_file.write_text(dump_frontmatter(raw_meta, raw_body), encoding="utf-8")

    rebuild_index_md(vault_root)
    refresh_lightweight_index(vault_root, log_event=False)
    try:
        from app.services.query_service import clear_query_cache
        clear_query_cache()
    except Exception:
        pass
    lint_report = run_structural_lint(vault_root)

    audit_report = build_compile_audit_report(
        vault_root=vault_root,
        raw_body=raw_body,
        outline_info=outline_info,
        written_page_records=written_audit_records,
        failed_pages=failed_pages,
        is_revision_mode=bool(old_excerpt),
    )

    log_details = [
        f"来源：`{raw_rel_path}` | 快照：`{compile_id}`",
        f"摘要：{summary_note}",
        f"写入页面（{len(written_pages)} 篇）："
        + "、".join(f"[{p['action']}] [[{p['title']}]]" for p in written_pages),
        f"章节覆盖率：{int(audit_report['coverage_ratio'] * 100)}%（{len(audit_report['covered_sections'])}/{audit_report['total_sections']}）"
        f" | 待核对事实锚点：{audit_report['unverified_anchor_total']} 项"
        f" | 缩水预警：{len(audit_report['shrink_warnings'])} 篇",
        f"自动结构校验：发现 {lint_report['issue_count']} 项问题（详见 `wiki/error_book.md`）",
    ]
    if failed_pages:
        log_details.append(f"单页失败跳过（{len(failed_pages)} 篇）：" + "、".join(fp["title"] for fp in failed_pages))

    log_file = append_daily_log(
        vault_root,
        action="compile",
        title=f"编译来源：{raw_meta.get('title', raw_file.stem)}",
        details=log_details,
    )

    est_compile_tokens = plan_tokens_used + sum(
        int(r.get("prompt_chars", 0) / 1.8) + estimate_tokens(r.get("body") or "")
        for r in generated_results
        if r.get("ok")
    )
    record_llm_usage(vault_root, est_compile_tokens, category="compile")

    return {
        "compile_id": compile_id,
        "raw_path": raw_rel_path,
        "compile_summary": summary_note,
        "written_pages": written_pages,
        "failed_pages": failed_pages,
        "lint_issue_count": lint_report["issue_count"],
        "log_file": log_file,
        "supersedes": supersedes_path,
        "superseded_filename": old_filename,
        "version_no": int(raw_meta.get("version_no") or 1),
        "audit_report": audit_report,
    }
