from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional
import json

from app.clients.ark_client import embedding_client
from app.core.config import settings
from app.core.exceptions import BadRequestError, ForbiddenPathError, ResourceNotFoundError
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
from app.services.portal_config_service import (
    get_default_recommended_queries,
    get_default_welcome_notice,
    get_portal_text_presets,
    get_portal_texts,
    get_recommended_queries,
    get_welcome_notice,
)
from app.services.query_output_policy import (
    VALID_BILINGUAL_MODES,
    VALID_CITATION_DISPLAY_MODES,
    VALID_PRESET_IDS,
    find_output_config_snapshot,
    get_current_output_config,
    get_default_output_config,
    list_bilingual_mode_options,
    list_citation_display_options,
    list_output_config_history,
    list_public_presets,
    normalize_style_preset,
    record_output_config_snapshot,
)


def get_system_status(vault_root: Path) -> Dict[str, Any]:
    pages = list_wiki_pages(vault_root, include_body=False)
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
        "query_citation_display": get_current_output_config()["query_citation_display"],
        "recommended_queries": get_recommended_queries(vault_root),
        "welcome_notice": get_welcome_notice(vault_root),
        "portal_texts": get_portal_texts(vault_root),
    }


def get_admin_config() -> Dict[str, Any]:
    """运维配置页专属非敏感参数读取（仍严禁返回任何密钥明文）。"""
    out_cfg = get_current_output_config()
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
        **out_cfg,
        "query_style_presets": list_public_presets(),
        "bilingual_mode_options": list_bilingual_mode_options(),
        "citation_display_options": list_citation_display_options(),
        "default_output_config": get_default_output_config(),
        "output_config_history": list_output_config_history(settings.vault_path),
        "daily_usage": get_daily_usage_snapshot(settings.vault_path),
        "recommended_queries": get_recommended_queries(settings.vault_path),
        "default_recommended_queries": get_default_recommended_queries(),
        "welcome_notice": get_welcome_notice(settings.vault_path),
        "default_welcome_notice": get_default_welcome_notice(),
        "portal_texts": get_portal_texts(settings.vault_path),
        "portal_text_presets": get_portal_text_presets(),
    }


def _format_env_value(val: str) -> str:
    """Safely encode multiline, quoted, hash-containing, or whitespace-padded strings as single-line .env values."""
    if any(ch in val for ch in ("\n", "\r", '"', "#", " ", "\t")):
        return json.dumps(val, ensure_ascii=False)
    return val


def _persist_env_updates_in_place(env_path: Path, updates: Dict[str, str]) -> None:
    """P2-5: Update ONLY changed keys in backend/.env in place, preserving FRONTEND_DIST_DIR and all custom deployment vars."""
    if env_path.exists():
        existing_lines = env_path.read_text(encoding="utf-8").splitlines()
    else:
        existing_lines = [
            "# 仅存非敏感运行时参数；密钥统一从系统环境变量 ARK_API_KEY 动态读取，严禁明文写入文件",
            f"APP_MODE={settings.app_mode}",
            f"BIND_HOST={settings.bind_host}",
            f"BACKEND_PORT={settings.backend_port}",
            f"FRONTEND_PORT={settings.frontend_port}",
            f"PUBLIC_HOST={settings.public_host}",
            f"FRONTEND_DIST_DIR={settings.frontend_dist_dir}",
            f"VAULT_DIR={settings.vault_dir}",
        ]

    remaining = {k: _format_env_value(v) for k, v in updates.items()}
    out_lines: List[str] = []
    for line in existing_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            out_lines.append(line)
            continue
        key_part = line.split("=", 1)[0].strip()
        if key_part in remaining:
            out_lines.append(f"{key_part}={remaining.pop(key_part)}")
        else:
            out_lines.append(line)

    for k, v in remaining.items():
        out_lines.append(f"{k}={v}")

    env_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = env_path.with_suffix(".env.tmp")
    tmp.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    tmp.replace(env_path)


def update_non_secret_config(req: ConfigUpdateRequest) -> Dict[str, Any]:
    env_updates: Dict[str, str] = {}
    model_changed = False
    if req.llm_base_url is not None:
        new_val = req.llm_base_url.strip()
        if new_val != settings.llm_base_url:
            model_changed = True
        settings.llm_base_url = new_val
        env_updates["LLM_BASE_URL"] = settings.llm_base_url
    if req.llm_model is not None:
        new_val = req.llm_model.strip()
        if new_val != settings.llm_model:
            model_changed = True
        settings.llm_model = new_val
        env_updates["LLM_MODEL"] = settings.llm_model
    if req.embedding_base_url is not None:
        new_val = req.embedding_base_url.strip()
        if new_val != settings.embedding_base_url:
            model_changed = True
        settings.embedding_base_url = new_val
        env_updates["EMBEDDING_BASE_URL"] = settings.embedding_base_url
    if req.embedding_model is not None:
        new_val = req.embedding_model.strip()
        if new_val != settings.embedding_model:
            model_changed = True
        settings.embedding_model = new_val
        env_updates["EMBEDDING_MODEL"] = settings.embedding_model
    if req.token_budget is not None:
        settings.token_budget = req.token_budget
        env_updates["TOKEN_BUDGET"] = str(settings.token_budget)

    int_field_map = {
        "max_raw_docs": "MAX_RAW_DOCS",
        "max_upload_batch": "MAX_UPLOAD_BATCH",
        "max_upload_file_mb": "MAX_UPLOAD_FILE_MB",
        "max_question_chars": "MAX_QUESTION_CHARS",
        "rate_limit_query_per_min": "RATE_LIMIT_QUERY_PER_MIN",
        "rate_limit_query_per_hour": "RATE_LIMIT_QUERY_PER_HOUR",
        "max_concurrent_llm_queries": "MAX_CONCURRENT_LLM_QUERIES",
        "daily_llm_call_limit": "DAILY_LLM_CALL_LIMIT",
        "daily_token_budget": "DAILY_TOKEN_BUDGET",
        "audit_retention_days": "AUDIT_RETENTION_DAYS",
    }
    for field_name, env_key in int_field_map.items():
        val = getattr(req, field_name, None)
        if val is not None:
            setattr(settings, field_name, int(val))
            env_updates[env_key] = str(int(val))

    if req.audit_log_enabled is not None:
        settings.audit_log_enabled = bool(req.audit_log_enabled)
        env_updates["AUDIT_LOG_ENABLED"] = "true" if settings.audit_log_enabled else "false"

    # 回答输出风格与防乱答门禁：变更前先记录快照，支持一键回退上一版并清缓存
    prev_out_cfg = get_current_output_config()
    output_changed = False
    if req.query_style_preset is not None:
        preset_val = req.query_style_preset.strip()
        if preset_val not in VALID_PRESET_IDS:
            raise BadRequestError(f"不支持的回答风格预设：{preset_val}")
        if preset_val != prev_out_cfg["query_style_preset"]:
            output_changed = True
        settings.query_style_preset = preset_val
        env_updates["QUERY_STYLE_PRESET"] = preset_val
    if req.query_bilingual_mode is not None:
        bm_val = req.query_bilingual_mode.strip()
        if bm_val not in VALID_BILINGUAL_MODES:
            raise BadRequestError(f"不支持的双语英文生成模式：{bm_val}")
        if bm_val != prev_out_cfg["query_bilingual_mode"]:
            output_changed = True
        settings.query_bilingual_mode = bm_val
        env_updates["QUERY_BILINGUAL_MODE"] = bm_val
    if req.query_citation_display is not None:
        cd_val = req.query_citation_display.strip()
        if cd_val not in VALID_CITATION_DISPLAY_MODES:
            raise BadRequestError(f"不支持的正文引用展示模式：{cd_val}")
        if cd_val != prev_out_cfg["query_citation_display"]:
            output_changed = True
        settings.query_citation_display = cd_val
        env_updates["QUERY_CITATION_DISPLAY"] = cd_val
    if req.query_temperature is not None:
        temp_val = round(max(0.0, min(0.5, float(req.query_temperature))), 3)
        if temp_val != prev_out_cfg["query_temperature"]:
            output_changed = True
        settings.query_temperature = temp_val
        env_updates["QUERY_TEMPERATURE"] = str(temp_val)
    if req.query_max_output_tokens is not None:
        tok_val = max(1024, min(8192, int(req.query_max_output_tokens)))
        if tok_val != prev_out_cfg["query_max_output_tokens"]:
            output_changed = True
        settings.query_max_output_tokens = tok_val
        env_updates["QUERY_MAX_OUTPUT_TOKENS"] = str(tok_val)
    if req.query_nonsense_guard_enabled is not None:
        ng_val = bool(req.query_nonsense_guard_enabled)
        if ng_val != prev_out_cfg["query_nonsense_guard_enabled"]:
            output_changed = True
        settings.query_nonsense_guard_enabled = ng_val
        env_updates["QUERY_NONSENSE_GUARD_ENABLED"] = "true" if ng_val else "false"
    if req.query_min_vector_sim is not None:
        sim_val = round(max(0.25, min(0.65, float(req.query_min_vector_sim))), 3)
        if sim_val != prev_out_cfg["query_min_vector_sim"]:
            output_changed = True
        settings.query_min_vector_sim = sim_val
        env_updates["QUERY_MIN_VECTOR_SIM"] = str(sim_val)
    if req.query_refusal_message is not None:
        ref_val = req.query_refusal_message.strip()[:200]
        if ref_val != prev_out_cfg["query_refusal_message"]:
            output_changed = True
        settings.query_refusal_message = ref_val
        env_updates["QUERY_REFUSAL_MESSAGE"] = ref_val
    if req.query_custom_rules is not None:
        rule_val = req.query_custom_rules.strip()[:500]
        if rule_val != prev_out_cfg["query_custom_rules"]:
            output_changed = True
        settings.query_custom_rules = rule_val
        env_updates["QUERY_CUSTOM_RULES"] = rule_val

    if output_changed:
        record_output_config_snapshot(
            settings.vault_path,
            prev_out_cfg,
            note="保存回答输出配置前自动快照",
        )

    if env_updates:
        _persist_env_updates_in_place(settings.env_file_path, env_updates)
    if model_changed or output_changed:
        from app.services.query_service import clear_query_cache
        clear_query_cache()

    return {
        "saved": True,
        "llm_configured": bool(settings.resolved_llm_api_key),
        "llm_key_source": settings.llm_key_source,
        "embedding_configured": embedding_client.is_configured(),
        "embedding_key_source": settings.embedding_key_source,
        "output_config_history": list_output_config_history(settings.vault_path),
    }


def _apply_output_config_dict(cfg: Dict[str, Any], *, snapshot_note: str) -> Dict[str, Any]:
    prev_out_cfg = get_current_output_config()
    if prev_out_cfg != cfg:
        record_output_config_snapshot(settings.vault_path, prev_out_cfg, note=snapshot_note)

    settings.query_style_preset = normalize_style_preset(cfg.get("query_style_preset"))
    bm_val = str(cfg.get("query_bilingual_mode") or "parallel").strip()
    settings.query_bilingual_mode = bm_val if bm_val in VALID_BILINGUAL_MODES else "parallel"
    cd_val = str(cfg.get("query_citation_display") or "full").strip()
    settings.query_citation_display = cd_val if cd_val in VALID_CITATION_DISPLAY_MODES else "full"
    settings.query_temperature = round(max(0.0, min(0.5, float(cfg.get("query_temperature", 0.1)))), 3)
    settings.query_max_output_tokens = max(1024, min(8192, int(cfg.get("query_max_output_tokens", 2048))))
    settings.query_nonsense_guard_enabled = bool(cfg.get("query_nonsense_guard_enabled", True))
    settings.query_min_vector_sim = round(max(0.25, min(0.65, float(cfg.get("query_min_vector_sim", 0.32)))), 3)
    settings.query_refusal_message = str(cfg.get("query_refusal_message") or "").strip()[:200]
    settings.query_custom_rules = str(cfg.get("query_custom_rules") or "").strip()[:500]

    env_updates = {
        "QUERY_STYLE_PRESET": settings.query_style_preset,
        "QUERY_BILINGUAL_MODE": settings.query_bilingual_mode,
        "QUERY_CITATION_DISPLAY": settings.query_citation_display,
        "QUERY_TEMPERATURE": str(settings.query_temperature),
        "QUERY_MAX_OUTPUT_TOKENS": str(settings.query_max_output_tokens),
        "QUERY_NONSENSE_GUARD_ENABLED": "true" if settings.query_nonsense_guard_enabled else "false",
        "QUERY_MIN_VECTOR_SIM": str(settings.query_min_vector_sim),
        "QUERY_REFUSAL_MESSAGE": settings.query_refusal_message,
        "QUERY_CUSTOM_RULES": settings.query_custom_rules,
    }
    _persist_env_updates_in_place(settings.env_file_path, env_updates)
    from app.services.query_service import clear_query_cache
    clear_query_cache()
    return {
        "restored": True,
        **get_current_output_config(),
        "output_config_history": list_output_config_history(settings.vault_path),
    }


def rollback_query_output_config(snapshot_id: Optional[str] = None) -> Dict[str, Any]:
    snap = find_output_config_snapshot(settings.vault_path, snapshot_id=snapshot_id)
    res = _apply_output_config_dict(
        snap["config"],
        snapshot_note=f"回退至 {snap['saved_at']} 快照前自动备份",
    )
    res["rolled_back_to"] = snap["snapshot_id"]
    res["rolled_back_summary"] = snap.get("summary") or ""
    return res


def reset_query_output_config() -> Dict[str, Any]:
    res = _apply_output_config_dict(
        get_default_output_config(),
        snapshot_note="恢复系统默认回答配置前自动备份",
    )
    res["reset_to_default"] = True
    return res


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

    if is_standard_wiki:
        parsed_meta, parsed_body = parse_frontmatter(content)
        title_val = str((parsed_meta or {}).get("title") or "").strip() if isinstance(parsed_meta, dict) else ""
        if not title_val:
            raise BadRequestError("法规百科页面必须保留有效的 YAML 头部元数据（至少包含非空 title 字段），已阻止保存以防止元数据与来源丢失。")
        if not str(parsed_body or "").strip():
            raise BadRequestError("法规百科正文内容不能为空，已阻止保存。")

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
