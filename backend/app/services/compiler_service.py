from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any, Dict, List

from app.clients.ark_client import llm_client
from app.core.exceptions import ModelGatewayError, ResourceNotFoundError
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
from app.services.indexer_service import refresh_lightweight_index
from app.services.init_service import init_vault
from app.services.linter_service import run_structural_lint

PLAN_SYSTEM_PROMPT = """你是严格遵守标准 LLMWiki 规范的企业法规知识架构师。
请阅读 SCHEMA.md、当前 wiki/index.md 以及待编译的 raw 原始资料，为本次资料规划要新建或更新的 Wiki 页面清单（仅输出轻量元数据规划，不要输出正文！）。

规划原则：
1. 【强制中英双语规范】即便原始资料为纯英文欧盟公报/执法报告，**所有规划页面的 `title` 与 `focus` 必须使用规范、专业的简体中文**；同时在 `aliases` 中**必须同时包含英文官方文号/简称/高频英文术语**（如 `EU 2023/1542`、`Battery Regulation`、`ESPR`、`GPSR`、`PPWR`、`DPP`）以及**中文俗称**，确保中英文混合搜索均可精准命中。
2. 每次编译聚焦规划 4~6 篇最高价值的原子页面：
   - 必须包含 1 篇 `summaries`（来源摘要页，filename 使用英文/拼音 kebab-case，如 `summary-eu-battery-2023-1542.md`）
   - 1~2 篇 `entities`（核心法规实体页或具体机构/案例页，专有名词）
   - 1~2 篇 `concepts`（核心合规概念/义务主题页，务必在 aliases 中填入一线业务常用中英文别名！）
   - 0~1 篇 `comparisons` 或 `syntheses`（如有跨条款对比或业务实操综合指南价值）
3. 如果 index.md 中已存在同主题页面，请复用完全一致的 `title` 以便增量合并。
4. 严禁编造 raw 资料中未出现的文号或数据。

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
      "focus": "本页要提炼的核心中文内容要点（不超过80字）"
    }
  ]
}
"""

PAGE_WRITER_SYSTEM_PROMPT = """你是严格遵守标准 LLMWiki 规范的企业法规知识撰写员。
请根据原始资料（raw）和规划要点，直接输出该 Wiki 页面的**纯 Markdown 正文**（不要输出 YAML frontmatter，不要包在 ```markdown 代码块中，不要输出 JSON）。

严格纪律：
1. 【强制中文精炼 + 双语对照】即便原始资料为纯英文欧盟法规或英文报告，**全文必须使用规范、清晰的简体中文撰写**；首次提及关键法条术语或官方名称时可用「中文术语（English Term）」对照，并保留精确条款编号（如 `Art.7`、`Article 12`、`Annex II`）与原始页码 `[Page N]`，方便业务核对英文原件；
2. 仅依据提供的原始资料与既有页面内容撰写，严禁凭记忆编造未出现的法条序号、时间或处罚金额；
3. 交叉引用必须使用精确的 [[Page Title]]（不要加反引号），且只能引用下方「允许链接的页面标题清单」中精确存在的标题；
4. 同一目标页面在单篇文章中最多出现 2 次 [[Page Title]]（其余提及写纯文本）；
5. 用清晰易懂的 `##` 分节结构呈现，关键合规义务、适用范围、时间节点与实操要求尽量用列表或 Markdown 表格清晰归纳，方便业务人员检索阅读。
"""


_STATUTE_CHAPTER_RE = re.compile(r"^(CHAPTER\s+[IVXLCDM0-9]+|第[一二三四五六七八九十百0-9]+章)\b.*", re.IGNORECASE)
_STATUTE_ARTICLE_RE = re.compile(r"^(Article\s+[0-9]+[A-Za-z]?)\s*$", re.IGNORECASE)
_STATUTE_ANNEX_RE = re.compile(r"^(ANNEX\s+[IVXLCDM0-9]+)\b.*", re.IGNORECASE)


def _build_smart_compile_excerpt(raw_body: str, max_chars: int = 28000) -> str:
    """Build a structure-aware digest for long EU official PDFs (60-150 pages) without losing operative articles."""
    if len(raw_body) <= max_chars:
        return raw_body

    lines = raw_body.splitlines()
    # 检测是否为欧盟官方法规长文（含 HAVE ADOPTED THIS REGULATION 或大量独立 Article N 标题）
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
        parts.append("### [智能抽纲说明] 本文档为超长官方法规（共 " + f"{len(raw_body):,} 字符），已自动跳过冗长立法序言并提取全书目录、核心正文条款及末尾生效/罚则条款。\n")

        # 1) 文档抬头与正式文号（开头 2200 字符）
        parts.append("### 1. 法规标题与发布抬头\n" + raw_body[:2200].strip())

        # 2) 全书完整章节/条款/附录目录（零遗漏，最高 5500 字符）
        if article_headings:
            toc_text = "\n".join(article_headings[:160])[:5500]
            parts.append("### 2. 全书完整条款与附录目录（含页码锚点）\n" + toc_text)

        # 3) 正式正文条款区（从 HAVE ADOPTED THIS REGULATION / 首条 Article 起取约 15500 字符）
        body_start_line = enacting_idx if enacting_idx != -1 else 0
        operative_end_line = annex_start_idx if annex_start_idx != -1 else len(lines)
        operative_text = "\n".join(lines[body_start_line:operative_end_line]).strip()
        if operative_text:
            parts.append("### 3. 核心正文条款摘录\n" + operative_text[:15500])

        # 4) 正文末尾（通常为 Penalties / Repeal / Entry into force 关键日期条款，约 3500 字符）
        if len(operative_text) > 19000:
            parts.append("### 4. 末尾罚则、废止与生效日期条款\n" + operative_text[-3500:])

        return "\n\n".join(parts)[:max_chars]

    # 场景 B：普通超长文档（如大型执法报告 PDF / 超长 Excel）-> 目录大纲 + 头部 + 尾部（保留结论/里程碑）
    sec_headings = [l.strip() for l in lines if l.strip().startswith("## ")]
    toc_block = ""
    if sec_headings:
        toc_block = "### 文档章节大纲\n" + "\n".join(f"- {h[3:].strip()}" for h in sec_headings[:80])[:2500] + "\n\n"
    head_len = max(12000, max_chars - len(toc_block) - 5500)
    tail_len = 5000
    return (
        f"{toc_block}"
        f"{raw_body[:head_len]}\n\n"
        f"...（中间部分因超长已省略，总长度 {len(raw_body):,} 字符；精准查询时支持全文明细下钻）...\n\n"
        f"{raw_body[-tail_len:]}"
    )


def _strip_outer_fence(md: str) -> str:
    text = md.strip()
    m = re.match(r"^```(?:markdown|md)?\s*\n([\s\S]*?)\n```\s*$", text)
    if m:
        text = m.group(1).strip()
    _, body = parse_frontmatter(text)
    return body.strip() if body.strip() else text


async def compile_raw_source(vault_root: Path, raw_rel_path: str) -> Dict[str, Any]:
    """Step 3: Two-Stage Robust LLMWiki Compiler (Plan JSON -> Concurrent Pure Markdown)."""
    check_daily_budget(vault_root)
    init_vault(vault_root)

    raw_file = resolve_vault_path(vault_root, raw_rel_path)
    if not raw_file.exists():
        raise ResourceNotFoundError(f"未找到原始来源文件：{raw_rel_path}")

    raw_text = raw_file.read_text(encoding="utf-8")
    raw_meta, raw_body = parse_frontmatter(raw_text)
    schema_text = (vault_root / "SCHEMA.md").read_text(encoding="utf-8")
    index_text = (vault_root / "wiki" / "index.md").read_text(encoding="utf-8")

    existing_pages = list_wiki_pages(vault_root)
    existing_by_title = {p["title"]: p for p in existing_pages}

    raw_excerpt = _build_smart_compile_excerpt(raw_body, max_chars=28000)

    # 检测是否为“替代历史旧版”的修订更新版（若是，则启用覆盖修订模式 + 自动生成版本变更摘要）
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

    revision_plan_block = (
        f"""
## 3.5 【修订版本更新说明】
本文件是历史版本 `{old_filename}`（`{supersedes_path}`）的**最新修订替代版（v{raw_meta.get('version_no', 2)}）**。
请复用既有同名实体/概念/实操页面以便用新版彻底覆盖旧版过期评估，并规划 1 篇新版来源摘要页。
"""
        if old_excerpt
        else ""
    )

    plan_prompt = f"""## 1. 规范契约摘要 (SCHEMA.md)
{schema_text[:3500]}

## 2. 当前主索引 (wiki/index.md)
{index_text[:8000]}

## 3. 待编译原始资料
- 来源路径：`{raw_rel_path}`
- 原始文件名：`{raw_meta.get('original_filename', raw_file.name)}`
- 文件类型：`{raw_meta.get('file_type', 'md')}`
{revision_plan_block}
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

    planned_pages = plan_json.get("planned_pages") or plan_json.get("operations") or []
    if not isinstance(planned_pages, list) or not planned_pages:
        raise ModelGatewayError("模型未返回有效的编译规划 (planned_pages 为空)。")

    valid_specs: List[Dict[str, Any]] = []
    seen_titles: set[str] = set()
    for item in planned_pages[:8]:
        cat = str(item.get("category") or "").strip().lower()
        if cat not in STANDARD_CATEGORIES:
            continue
        title = str(item.get("title") or Path(str(item.get("filename") or "untitled")).stem).strip()
        if not title or title in seen_titles:
            continue
        seen_titles.add(title)
        raw_fname = str(item.get("filename") or f"{title}.md").strip()
        if not raw_fname.endswith(".md"):
            raw_fname += ".md"
        fname = safe_filename(Path(raw_fname).stem, lowercase=(cat == "summaries")) + ".md"
        aliases = item.get("aliases") or []
        if isinstance(aliases, str):
            aliases = [aliases]
        valid_specs.append(
            {
                "category": cat,
                "filename": fname,
                "title": title,
                "subtype": item.get("subtype"),
                "aliases": [str(a).strip() for a in aliases if str(a).strip()],
                "status": str(item.get("status") or "active"),
                "contested": bool(item.get("contested", False)),
                "focus": str(item.get("focus") or "准确提炼原始资料中与本主题相关的核心合规要点"),
            }
        )

    if not valid_specs:
        raise ModelGatewayError("编译规划中没有合法的标准目录页面。")

    allowed_titles = sorted(set(existing_by_title.keys()) | {s["title"] for s in valid_specs})
    sem = asyncio.Semaphore(4)

    async def _write_single_page(spec: Dict[str, Any]) -> Dict[str, Any]:
        existing = existing_by_title.get(spec["title"])
        if old_excerpt:
            existing_block = (
                f"\n## 【重要：修订版本更新模式（替代历史旧版 {old_filename}）】\n"
                f"本次编译的是最新修订版（v{raw_meta.get('version_no', 2)}）。你必须严格以【新版原始资料】中的条款解读、合规义务评估、风险等级、责任分工与时间节点为准，**彻底覆盖并移除旧版中已取消或已过期的结论**（不要把新旧两版评估混写为口径矛盾）。\n"
                f"同时，请在页面正文末尾追加 `## 版本修订记录` 小节，简明列出本次新版（{now_date()}）相比上一版 `{old_filename}` 的核心变更点（新增/调整/移除项）。\n"
                + (f"\n### 上一版本摘要参考（仅供对比提炼变更点，正文以新版为准）\n```markdown\n{old_excerpt[:5000]}\n```\n" if old_excerpt else "")
                + (f"\n### 既有百科正文（请以新版为权威基准进行修订更新）\n{existing['body'][:4000]}\n" if existing else "")
            )
        else:
            existing_block = (
                f"\n## 既有页面正文（请增量融合，保留旧来源有效信息；如有冲突注明来源）\n{existing['body'][:4000]}\n"
                if existing
                else ""
            )
        other_titles = [t for t in allowed_titles if t != spec["title"]]
        allowed_for_page = "\n".join(f"- [[{t}]]" for t in other_titles) or "_暂无其他页面_"

        writer_prompt = f"""## 目标页面信息
- 标题：{spec['title']}
- 标准目录：`wiki/{spec['category']}/` (type={CATEGORY_TO_TYPE[spec['category']]})
- 口语/简称别名：{'、'.join(spec['aliases']) or '无'}
- 撰写要点：{spec['focus']}
- 来源路径：`{raw_rel_path}`

## 允许使用 [[Page Title]] 引用的页面标题清单（禁止链接此清单之外的标题，且每个标题最多链接2次）
{allowed_for_page}
{existing_block}
## 原始资料内容
```markdown
{raw_excerpt}
```

请直接输出本页面的纯 Markdown 正文（不含 YAML frontmatter）："""

        async with sem:
            body_raw = await llm_client.chat_text(
                system_prompt=PAGE_WRITER_SYSTEM_PROMPT,
                user_prompt=writer_prompt,
                temperature=0.15,
                max_tokens=3072,
            )

        return {"spec": spec, "body": _strip_outer_fence(body_raw)}

    generated_results = await asyncio.gather(*[_write_single_page(s) for s in valid_specs])

    written_pages: List[Dict[str, Any]] = []
    for res in generated_results:
        spec = res["spec"]
        body = res["body"]
        if not body:
            continue

        title = spec["title"]
        cat = spec["category"]
        existing = existing_by_title.get(title)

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

        written_pages.append(
            {
                "path": target_path.relative_to(vault_root).as_posix(),
                "category": cat,
                "title": title,
                "action": action_verb,
                "confidence": confidence,
                "contested": normalized_fm["contested"],
            }
        )

    raw_meta["compiled"] = True
    raw_meta["last_compiled_at"] = now_date()
    raw_file.write_text(dump_frontmatter(raw_meta, raw_body), encoding="utf-8")

    rebuild_index_md(vault_root)
    refresh_lightweight_index(vault_root, log_event=False)
    lint_report = run_structural_lint(vault_root)

    summary_note = str(plan_json.get("compile_summary") or f"完成 {raw_rel_path} 编译")
    log_file = append_daily_log(
        vault_root,
        action="compile",
        title=f"编译来源：{raw_meta.get('title', raw_file.stem)}",
        details=[
            f"来源：`{raw_rel_path}`",
            f"摘要：{summary_note}",
            f"写入页面（{len(written_pages)} 篇）："
            + "、".join(f"[{p['action']}] [[{p['title']}]]" for p in written_pages),
            f"自动结构校验：发现 {lint_report['issue_count']} 项问题（详见 `wiki/error_book.md`）",
        ],
    )

    est_compile_tokens = estimate_tokens(plan_prompt) + sum(
        estimate_tokens(raw_excerpt) + estimate_tokens(r.get("body") or "") for r in generated_results
    )
    record_llm_usage(vault_root, est_compile_tokens, category="compile")

    return {
        "raw_path": raw_rel_path,
        "compile_summary": summary_note,
        "written_pages": written_pages,
        "lint_issue_count": lint_report["issue_count"],
        "log_file": log_file,
        "supersedes": supersedes_path,
        "superseded_filename": old_filename,
        "version_no": int(raw_meta.get("version_no") or 1),
    }
