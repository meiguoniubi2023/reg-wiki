from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

from app.clients.ark_client import llm_client
from app.repositories.vault_repo import (
    append_daily_log,
    list_wiki_pages,
    now_timestamp,
    read_frontmatter_header_only,
)

REQUIRED_FRONTMATTER_KEYS = ["title", "type", "sources", "updated", "confidence"]


def run_structural_lint(vault_root: Path) -> Dict[str, Any]:
    """Deterministic 6-item structural linter (zero tokens)."""
    pages = list_wiki_pages(vault_root)
    title_to_page = {p["title"]: p for p in pages}
    inbound_counts: Counter = Counter()
    issues: List[Dict[str, Any]] = []

    for p in pages:
        meta = p["meta"]
        missing = [k for k in REQUIRED_FRONTMATTER_KEYS if not meta.get(k)]
        if missing:
            issues.append(
                {
                    "kind": "frontmatter_missing",
                    "severity": "medium",
                    "page": p["path"],
                    "title": p["title"],
                    "detail": f"缺少必填 Frontmatter 字段：{', '.join(missing)}",
                }
            )

        link_counts = Counter(p["links"])
        for target, cnt in link_counts.items():
            if target not in title_to_page:
                issues.append(
                    {
                        "kind": "broken_link",
                        "severity": "high",
                        "page": p["path"],
                        "title": p["title"],
                        "detail": f"断链：[[{target}]] 指向的页面不存在",
                    }
                )
            else:
                inbound_counts[target] += cnt
                target_page = title_to_page[target]
                if p["status"] == "active" and target_page["status"] == "repealed":
                    issues.append(
                        {
                            "kind": "repealed_reference",
                            "severity": "high",
                            "page": p["path"],
                            "title": p["title"],
                            "detail": f"现行页面引用了已废止页面 [[{target}]]，请核查是否需要更新为替代法规",
                        }
                    )

            if cnt > 2:
                issues.append(
                    {
                        "kind": "over_linking",
                        "severity": "low",
                        "page": p["path"],
                        "title": p["title"],
                        "detail": f"违反链接纪律：[[{target}]] 在单页出现 {cnt} 次（规范要求 ≤ 2 次）",
                    }
                )

        if p["contested"]:
            issues.append(
                {
                    "kind": "contested_claim",
                    "severity": "high",
                    "page": p["path"],
                    "title": p["title"],
                    "detail": "页面标记为存在口径冲突（多份资料说法不一致，待人工核查解决）",
                }
            )

        is_writeback = str(meta.get("origin") or "").strip() == "query_writeback"
        page_updated = str(meta.get("updated") or "").strip()[:10]
        for src in p["sources"]:
            src_clean = src.lstrip("/\\").replace("\\", "/")
            src_path = vault_root / src_clean
            if not src_path.exists():
                issues.append(
                    {
                        "kind": "missing_raw_source",
                        "severity": "medium",
                        "page": p["path"],
                        "title": p["title"],
                        "detail": f"悬空原件引用：来源文件 `{src_clean}` 已不存在（可能原件已被删除）",
                    }
                )
            elif is_writeback:
                try:
                    raw_meta = read_frontmatter_header_only(src_path)
                    ver_status = str(raw_meta.get("version_status") or "active").strip()
                    superseded_by = str(raw_meta.get("superseded_by") or "").strip()
                    supersedes = str(raw_meta.get("supersedes") or "").strip()
                    ingested_date = str(raw_meta.get("ingested_at") or "").strip()[:10]
                    if ver_status == "superseded":
                        issues.append(
                            {
                                "kind": "stale_writeback_source",
                                "severity": "high",
                                "page": p["path"],
                                "title": p["title"],
                                "detail": (
                                    f"问答回补专题页依赖的原件 `{src_clean}` 已被新版替代"
                                    + (f"（新版：`{superseded_by}`）" if superseded_by else "")
                                    + "，请复核并更新本页结论"
                                ),
                            }
                        )
                    elif supersedes and page_updated and ingested_date and ingested_date > page_updated:
                        issues.append(
                            {
                                "kind": "stale_writeback_source",
                                "severity": "medium",
                                "page": p["path"],
                                "title": p["title"],
                                "detail": (
                                    f"问答回补专题页关联的原件 `{src_clean}` 已于 {ingested_date} 发生修订更新"
                                    f"（晚于专题页更新日期 {page_updated}），建议复核专题页结论"
                                ),
                            }
                        )
                except Exception:
                    pass

    for p in pages:
        if p["category"] != "summaries" and inbound_counts.get(p["title"], 0) == 0:
            issues.append(
                {
                    "kind": "orphan_page",
                    "severity": "medium",
                    "page": p["path"],
                    "title": p["title"],
                    "detail": "孤立页面：当前没有任何其他 Wiki 页面链接到本页",
                }
            )

    _write_error_book(vault_root, issues, semantic_notes=[])
    return {
        "total_pages": len(pages),
        "issue_count": len(issues),
        "issues": issues,
        "semantic_notes": [],
        "error_book_path": "wiki/error_book.md",
    }


async def run_full_lint(vault_root: Path, use_llm: bool = False) -> Dict[str, Any]:
    result = run_structural_lint(vault_root)
    semantic_notes: List[Dict[str, Any]] = []

    if use_llm:
        pages = list_wiki_pages(vault_root)
        if pages:
            corpus_brief = "\n\n".join(
                f"### [{p['category']}] {p['title']} (status={p['status']}, confidence={p['confidence']})\n{p['body'][:800]}"
                for p in pages[:30]
            )
            system_prompt = (
                "你是严格的 LLMWiki 法规质量巡检员。请审阅以下 Wiki 页面，找出：\n"
                "1) 跨页面存在的合规口径、数值、期限矛盾；\n"
                "2) 明显缺失的对比页或综合页缺口。\n"
                '请只返回 JSON 对象：{"findings": [{"severity": "high|medium|low", "pages": ["页面标题"], "detail": "具体问题与修复建议"}]}'
            )
            try:
                resp = await llm_client.chat_json(
                    system_prompt=system_prompt,
                    user_prompt=corpus_brief,
                    temperature=0.1,
                )
                for f in resp.get("findings") or []:
                    semantic_notes.append(
                        {
                            "kind": "semantic_lint",
                            "severity": str(f.get("severity") or "medium"),
                            "pages": f.get("pages") or [],
                            "detail": str(f.get("detail") or ""),
                        }
                    )
            except Exception as e:
                semantic_notes.append(
                    {
                        "kind": "semantic_lint_error",
                        "severity": "low",
                        "pages": [],
                        "detail": f"LLM 语义巡检跳过：{e}",
                    }
                )

    _write_error_book(vault_root, result["issues"], semantic_notes)
    append_daily_log(
        vault_root,
        action="lint",
        title=f"执行 Wiki 质量巡检（{'含 LLM 语义检查' if use_llm else '仅确定性结构检查'}）",
        details=[
            f"扫描页面数：{result['total_pages']}",
            f"结构问题：{len(result['issues'])} 项 | 语义发现：{len(semantic_notes)} 项",
            "结果已写入 `wiki/error_book.md`",
        ],
    )
    result["semantic_notes"] = semantic_notes
    return result


def _write_error_book(
    vault_root: Path,
    issues: List[Dict[str, Any]],
    semantic_notes: List[Dict[str, Any]],
) -> None:
    lines = [
        "# LLMWiki 校验错误本 (error_book.md)",
        "",
        f"> 最后检查时间：{now_timestamp()} | 结构问题：{len(issues)} 项 | LLM 语义发现：{len(semantic_notes)} 项",
        "",
    ]

    if not issues and not semantic_notes:
        lines.append("✅ 当前 Wiki 结构健康，未发现断链、孤立页、Frontmatter 缺失或口径冲突。")
    else:
        if issues:
            lines.append("## 一、确定性结构校验问题")
            lines.append("")
            for idx, it in enumerate(issues, start=1):
                lines.append(
                    f"{idx}. **[{it['severity'].upper()} / {it['kind']}]** [[{it['title']}]] (`{it['page']}`) — {it['detail']}"
                )
            lines.append("")
        if semantic_notes:
            lines.append("## 二、LLM 语义巡检发现（矛盾与覆盖缺口）")
            lines.append("")
            for idx, note in enumerate(semantic_notes, start=1):
                pages_str = "、".join(f"[[{t}]]" for t in note.get("pages", [])) or "全局"
                lines.append(
                    f"{idx}. **[{note['severity'].upper()}]** {pages_str} — {note['detail']}"
                )
            lines.append("")

    eb_path = vault_root / "wiki" / "error_book.md"
    eb_path.parent.mkdir(parents=True, exist_ok=True)
    eb_path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
