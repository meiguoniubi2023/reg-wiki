from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from app.clients.ark_client import embedding_client
from app.core.config import settings
from app.core.exceptions import ForbiddenPathError, ResourceNotFoundError
from app.core.guard import get_daily_usage_snapshot
from app.repositories.vault_repo import (
    STANDARD_CATEGORIES,
    append_daily_log,
    list_raw_sources,
    list_wiki_pages,
    parse_frontmatter,
    rebuild_index_md,
    resolve_vault_path,
    resolve_vault_rel,
)
from app.schemas.api import ConfigUpdateRequest
from app.services.indexer_service import get_index_sync_stats, load_graph, refresh_lightweight_index
from app.services.linter_service import run_structural_lint


def get_system_status(vault_root: Path) -> Dict[str, Any]:
    pages = list_wiki_pages(vault_root)
    all_raws = list_raw_sources(vault_root, include_superseded=True)
    raws = [r for r in all_raws if r.get("version_status") != "superseded"]
    superseded_raw_count = len(all_raws) - len(raws)
    graph = load_graph(vault_root)
    sync_stats = get_index_sync_stats(vault_root, pages)
    by_cat = {c: 0 for c in STANDARD_CATEGORIES}
    contested_count = 0
    for p in pages:
        by_cat[p["category"]] = by_cat.get(p["category"], 0) + 1
        if p["contested"]:
            contested_count += 1

    # 公开业务与健康状态（已脱敏：严禁在前台/常规状态接口暴露底层模型商、具体模型ID与服务器磁盘路径）
    return {
        "raw_count": len(raws),
        "superseded_raw_count": superseded_raw_count,
        "uncompiled_count": sum(1 for r in raws if not r["compiled"]),
        "wiki_count": len(pages),
        "wiki_by_category": by_cat,
        "contested_count": contested_count,
        "graph_edges": len(graph.get("edges", [])),
        "bm25_indexed_count": sync_stats["bm25_indexed_count"],
        "vector_indexed_count": sync_stats["vector_indexed_count"],
        "vector_pending_count": sync_stats["vector_pending_count"],
        "vector_built_at": sync_stats["vector_built_at"],
        "llm_configured": bool(settings.resolved_llm_api_key),
        "embedding_configured": embedding_client.is_configured(),
        "token_budget": settings.token_budget,
        "max_raw_docs": settings.max_raw_docs,
        "max_upload_batch": settings.max_upload_batch,
        "max_upload_file_mb": settings.max_upload_file_mb,
        "max_question_chars": settings.max_question_chars,
    }


def get_admin_config() -> Dict[str, Any]:
    """运维配置页专属非敏感参数读取（仍严禁返回任何密钥明文）。"""
    return {
        "llm_configured": bool(settings.resolved_llm_api_key),
        "llm_key_source": settings.llm_key_source,
        "llm_model": settings.llm_model,
        "llm_base_url": settings.llm_base_url,
        "embedding_configured": embedding_client.is_configured(),
        "embedding_key_source": settings.embedding_key_source,
        "embedding_model": settings.embedding_model,
        "embedding_base_url": settings.embedding_base_url,
        "token_budget": settings.token_budget,
        "max_raw_docs": settings.max_raw_docs,
        "max_upload_batch": settings.max_upload_batch,
        "max_upload_file_mb": settings.max_upload_file_mb,
        "max_question_chars": settings.max_question_chars,
        "rate_limit_query_per_min": settings.rate_limit_query_per_min,
        "rate_limit_query_per_hour": settings.rate_limit_query_per_hour,
        "max_concurrent_llm_queries": settings.max_concurrent_llm_queries,
        "daily_llm_call_limit": settings.daily_llm_call_limit,
        "daily_token_budget": settings.daily_token_budget,
        "audit_log_enabled": bool(settings.audit_log_enabled),
        "audit_retention_days": int(settings.audit_retention_days or 0),
        "daily_usage": get_daily_usage_snapshot(settings.vault_path),
    }


def update_non_secret_config(req: ConfigUpdateRequest) -> Dict[str, Any]:
    if req.llm_base_url is not None:
        settings.llm_base_url = req.llm_base_url.strip()
    if req.llm_model is not None:
        settings.llm_model = req.llm_model.strip()
    if req.embedding_base_url is not None:
        settings.embedding_base_url = req.embedding_base_url.strip()
    if req.embedding_model is not None:
        settings.embedding_model = req.embedding_model.strip()
    if req.token_budget is not None:
        settings.token_budget = req.token_budget
    for field_name in (
        "max_raw_docs",
        "max_upload_batch",
        "max_upload_file_mb",
        "max_question_chars",
        "rate_limit_query_per_min",
        "rate_limit_query_per_hour",
        "max_concurrent_llm_queries",
        "daily_llm_call_limit",
        "daily_token_budget",
    ):
        val = getattr(req, field_name, None)
        if val is not None:
            setattr(settings, field_name, int(val))
    if req.audit_log_enabled is not None:
        settings.audit_log_enabled = bool(req.audit_log_enabled)
    if req.audit_retention_days is not None:
        settings.audit_retention_days = int(req.audit_retention_days)

    env_lines = [
        "# 仅存非敏感运行时参数；密钥统一从系统环境变量 ARK_API_KEY 动态读取，严禁明文写入文件",
        f"APP_MODE={settings.app_mode}",
        f"BIND_HOST={settings.bind_host}",
        f"BACKEND_PORT={settings.backend_port}",
        f"FRONTEND_PORT={settings.frontend_port}",
        f"PUBLIC_HOST={settings.public_host}",
        f"LLM_BASE_URL={settings.llm_base_url}",
        f"LLM_MODEL={settings.llm_model}",
        f"EMBEDDING_BASE_URL={settings.embedding_base_url}",
        f"EMBEDDING_MODEL={settings.embedding_model}",
        f"VAULT_DIR={settings.vault_dir}",
        f"TOKEN_BUDGET={settings.token_budget}",
        f"MAX_RAW_DOCS={settings.max_raw_docs}",
        f"MAX_UPLOAD_BATCH={settings.max_upload_batch}",
        f"MAX_UPLOAD_FILE_MB={settings.max_upload_file_mb}",
        f"MAX_QUESTION_CHARS={settings.max_question_chars}",
        f"RATE_LIMIT_QUERY_PER_MIN={settings.rate_limit_query_per_min}",
        f"RATE_LIMIT_QUERY_PER_HOUR={settings.rate_limit_query_per_hour}",
        f"MAX_CONCURRENT_LLM_QUERIES={settings.max_concurrent_llm_queries}",
        f"DAILY_LLM_CALL_LIMIT={settings.daily_llm_call_limit}",
        f"DAILY_TOKEN_BUDGET={settings.daily_token_budget}",
        f"AUDIT_LOG_ENABLED={'true' if settings.audit_log_enabled else 'false'}",
        f"AUDIT_RETENTION_DAYS={settings.audit_retention_days}",
    ]
    settings.env_file_path.write_text("\n".join(env_lines) + "\n", encoding="utf-8")
    return {
        "saved": True,
        "llm_configured": bool(settings.resolved_llm_api_key),
        "llm_key_source": settings.llm_key_source,
        "embedding_configured": embedding_client.is_configured(),
        "embedding_key_source": settings.embedding_key_source,
    }


def read_vault_file(vault_root: Path, rel_path: str) -> Dict[str, Any]:
    target, norm_rel = resolve_vault_rel(vault_root, rel_path)
    if norm_rel == ".snapshots" or norm_rel.startswith(".snapshots/"):
        raise ForbiddenPathError("系统内部编译快照目录 (.snapshots/) 禁止直接访问。")
    if norm_rel == ".audit" or norm_rel.startswith(".audit/"):
        raise ForbiddenPathError("系统使用审计日志目录 (.audit/) 禁止直接访问。")
    if norm_rel == ".index" or norm_rel.startswith(".index/"):
        raise ForbiddenPathError("系统内部索引与账本目录 (.index/) 禁止直接访问。")
    if not target.exists() or not target.is_file():
        raise ResourceNotFoundError(f"文件不存在：{rel_path}")
    text = target.read_text(encoding="utf-8")
    meta, body = parse_frontmatter(text)
    return {"path": norm_rel, "content": text, "meta": meta, "body": body}


def save_vault_file(vault_root: Path, rel_path: str, content: str) -> Dict[str, Any]:
    target, norm_rel = resolve_vault_rel(vault_root, rel_path)
    allowed_wiki_prefixes = tuple(f"wiki/{c}/" for c in STANDARD_CATEGORIES)

    if norm_rel == "raw" or norm_rel.startswith("raw/"):
        raise ForbiddenPathError("原始文件库 (raw/) 为只读事实基准层，禁止编辑修改。")

    is_schema = norm_rel == "SCHEMA.md"
    is_standard_wiki = (
        norm_rel.startswith(allowed_wiki_prefixes)
        and norm_rel.endswith(".md")
        and len(norm_rel.split("/")) == 3
    )
    if not (is_schema or is_standard_wiki):
        raise ForbiddenPathError("仅允许编辑 AI 整理规范 (SCHEMA.md) 或五类标准目录下的法规百科页面。")

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")

    if is_standard_wiki:
        rebuild_index_md(vault_root)
        refresh_lightweight_index(vault_root, log_event=False)
        append_daily_log(
            vault_root,
            action="edit",
            title=f"人工微调页面：{norm_rel}",
            details=["已保存修改并自动刷新目录与轻量检索索引"],
        )

    return {"saved": True, "path": norm_rel}


def delete_wiki_page(vault_root: Path, rel_path: str) -> Dict[str, Any]:
    target, norm_rel = resolve_vault_rel(vault_root, rel_path)
    allowed_prefixes = tuple(f"wiki/{c}/" for c in STANDARD_CATEGORIES)
    if (
        not norm_rel.startswith(allowed_prefixes)
        or not norm_rel.endswith(".md")
        or len(norm_rel.split("/")) != 3
    ):
        raise ForbiddenPathError(
            "仅允许删除五类标准目录下的法规百科页面（整理规范、总目录、质检清单与日志受保护不可删除）。"
        )

    if not target.exists():
        raise ResourceNotFoundError(f"百科页面不存在：{norm_rel}")

    meta, _ = parse_frontmatter(target.read_text(encoding="utf-8"))
    title = str(meta.get("title") or target.stem)
    target.unlink()

    rebuild_index_md(vault_root)
    refresh_lightweight_index(vault_root, log_event=False)
    lint_report = run_structural_lint(vault_root)
    append_daily_log(
        vault_root,
        action="delete",
        title=f"删除百科页面：[[{title}]]",
        details=[
            f"已删除文件：`{norm_rel}`，并自动同步目录与检索索引",
            f"结构校验告警：{lint_report['issue_count']} 项（若存在断链已记录至 `wiki/error_book.md`）",
        ],
    )

    return {"deleted": True, "path": norm_rel, "title": title, "lint_issue_count": lint_report["issue_count"]}


def list_wiki_logs(vault_root: Path, limit: int = 14) -> List[Dict[str, Any]]:
    log_dir = vault_root / "wiki" / "log"
    if not log_dir.exists():
        return []
    files = sorted(log_dir.glob("*.md"), reverse=True)
    return [
        {
            "name": f.name,
            "path": f.relative_to(vault_root).as_posix(),
            "content": f.read_text(encoding="utf-8"),
        }
        for f in files[:limit]
    ]
