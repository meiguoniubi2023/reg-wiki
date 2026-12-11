from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict, List

from app.core.exceptions import BadRequestError
from app.repositories.vault_repo import normalize_timestamp_iso, now_timestamp

_PORTAL_CFG_LOCK = threading.RLock()
VALID_TONES = ("blue", "emerald", "violet", "amber")
VALID_NOTICE_FREQUENCIES = ("daily", "always", "once")
MAX_RECOMMENDED_QUERIES = 8

DEFAULT_WELCOME_NOTICE: Dict[str, Any] = {
    "enabled": True,
    "frequency": "daily",
    "badge": "内部试用版说明",
    "title": "欢迎试用企业法规智能搜索（试点版）",
    "content": (
        "当前系统处于**内部试用与持续打磨阶段**，旨在辅助大家更高效地检索法规条文与内部台账，并非完美无缺的 AI 知识库系统。\n\n"
        "使用前请了解：\n"
        "- 当前仅覆盖已收录的内部资料（可在搜索框上方「已收录 N 份资料」查看范围与更新动态）；\n"
        "- 回答结论仅供辅助参考，涉及正式对外答复或重大合规决策时，请点击正文蓝色引用核对原件表格与法条；\n"
        "- 如发现遗漏条款、解读偏差或任何体验不便，欢迎点击回答下方的 **👎 需纠错** 随时提意见，帮助我们不断完善！"
    ),
    "confirm_text": "我知道了，开始试用",
    "updated_at": "",
}

# Keys that may legitimately be cleared to empty string to hide the UI element
_OPTIONAL_PORTAL_TEXT_KEYS = {
    "hero_eyebrow",
    "hero_subtitle",
    "trust_item_1",
    "trust_item_2",
    "trust_item_3",
    "disclaimer",
}

_PORTAL_TEXT_MAX_LEN: Dict[str, int] = {
    "hero_eyebrow": 120,
    "hero_title": 60,
    "hero_title_accent": 60,
    "hero_subtitle": 120,
    "corpus_badge_template": 60,
    "search_placeholder": 200,
    "search_btn": 32,
    "bilingual_btn": 32,
    "stop_btn": 24,
    "scenarios_label": 80,
    "trust_item_1": 120,
    "trust_item_2": 120,
    "trust_item_3": 120,
    "back_home_short": 32,
    "back_home_float": 40,
    "welcome_btn": 32,
    "admin_btn": 32,
    "loading_status": 160,
    "feedback_prompt": 60,
    "feedback_up": 32,
    "feedback_down": 32,
    "disclaimer": 200,
    "copy_btn": 32,
    "copy_bilingual_btn": 40,
    "clear_btn": 32,
    "side_sources_title": 40,
    "side_toc_title": 40,
    "side_followups_title": 40,
    "source_kind_raw": 24,
    "source_kind_wiki": 24,
    "feedback_panel_title": 120,
    "feedback_comment_placeholder": 180,
    "feedback_submit_btn": 32,
}

DEFAULT_PORTAL_TEXTS: Dict[str, str] = {
    "hero_eyebrow": "企业内部合规智能检索 · 严格依据法规原文溯源",
    "hero_title": "企业法规",
    "hero_title_accent": "智能搜索",
    "hero_subtitle": "查法规 · 问条款 · 溯原文",
    "corpus_badge_template": "已收录 {count} 份资料",
    "search_placeholder": "输入业务问题、法规简称或条款号，例如：PPWR 第12条对应哪些合规义务？",
    "search_btn": "智能搜索",
    "bilingual_btn": "双语搜索",
    "stop_btn": "停止",
    "scenarios_label": "常见合规检索场景 · 点击直接体验",
    "trust_item_1": "仅依据企业内部法规库作答，杜绝外部臆测",
    "trust_item_2": "每条结论绑定可点击来源，一键穿透原文",
    "trust_item_3": "支持合规台账与官方法条精准定位",
    "back_home_short": "返回主页",
    "back_home_float": "返回搜索主页",
    "welcome_btn": "试用说明",
    "admin_btn": "管理后台",
    "loading_status": "正在检索企业内部法规库并核对原件条款...",
    "feedback_prompt": "回答有帮助吗？",
    "feedback_up": "有帮助",
    "feedback_down": "需纠错",
    "disclaimer": "严格基于企业内部法规库生成，重大决策请复核法务意见",
    "copy_btn": "复制结论",
    "copy_bilingual_btn": "复制双语全文",
    "clear_btn": "清空结果",
    "side_sources_title": "引用依据",
    "side_toc_title": "回答目录",
    "side_followups_title": "相关追问",
    "source_kind_raw": "原件",
    "source_kind_wiki": "百科",
    "feedback_panel_title": "反馈这条回答的问题（将同步至管理员纠错看板）",
    "feedback_comment_placeholder": "可选：补充说明遗漏的条款号、法规名称或具体偏差（最多 300 字）",
    "feedback_submit_btn": "提交纠错",
}

PORTAL_TEXT_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "zh",
        "name": "简体中文（默认）",
        "texts": dict(DEFAULT_PORTAL_TEXTS),
    },
    {
        "id": "en",
        "name": "English",
        "texts": {
            "hero_eyebrow": "Internal Regulatory AI Search · Grounded in Source Documents",
            "hero_title": "Regulatory ",
            "hero_title_accent": "AI Search",
            "hero_subtitle": "Search Rules · Verify Clauses · Trace Sources",
            "corpus_badge_template": "{count} Sources Indexed",
            "search_placeholder": "Ask a compliance question, regulation name or clause (e.g., PPWR Art. 12 obligations)...",
            "search_btn": "Search",
            "bilingual_btn": "Bilingual",
            "stop_btn": "Stop",
            "scenarios_label": "Common Compliance Questions · Click to Try",
            "trust_item_1": "Answers strictly grounded in internal regulatory library",
            "trust_item_2": "Clickable citations linking directly to original documents",
            "trust_item_3": "Exact table row & official clause drill-down",
            "back_home_short": "Home",
            "back_home_float": "Back to Search",
            "welcome_btn": "Notice",
            "admin_btn": "Admin",
            "loading_status": "Searching internal regulatory library and verifying source clauses...",
            "feedback_prompt": "Was this helpful?",
            "feedback_up": "Helpful",
            "feedback_down": "Report Issue",
            "disclaimer": "Generated from internal library for reference. Please verify with Legal for critical decisions.",
            "copy_btn": "Copy Answer",
            "copy_bilingual_btn": "Copy Bilingual",
            "clear_btn": "Clear",
            "side_sources_title": "Sources",
            "side_toc_title": "Outline",
            "side_followups_title": "Follow-ups",
            "source_kind_raw": "Source",
            "source_kind_wiki": "Wiki",
            "feedback_panel_title": "Report an issue with this answer (sent to admin review board)",
            "feedback_comment_placeholder": "Optional: note missing clauses, regulation name, or discrepancy (max 300 chars)",
            "feedback_submit_btn": "Submit",
        },
    },
    {
        "id": "bilingual",
        "name": "中英双语（ZH / EN）",
        "texts": {
            "hero_eyebrow": "企业法规智搜 · Internal Regulatory AI Search",
            "hero_title": "企业法规 ",
            "hero_title_accent": "AI Search",
            "hero_subtitle": "查法规 · 问条款 · 溯原文  |  Traceable Compliance Answers",
            "corpus_badge_template": "已收录 {count} 份资料 · {count} Docs",
            "search_placeholder": "输入中英文合规问题或条款号 / Ask in Chinese or English (e.g., PPWR Art.12)...",
            "search_btn": "搜索 / Search",
            "bilingual_btn": "双语 / Bilingual",
            "stop_btn": "停止 / Stop",
            "scenarios_label": "常见合规检索场景 · Common Compliance Questions",
            "trust_item_1": "仅据内部法规库作答 · Strictly internal sources",
            "trust_item_2": "每条结论可一键溯源 · Clickable citations",
            "trust_item_3": "支持原表与法条精准定位 · Exact row & clause lookup",
            "back_home_short": "主页 / Home",
            "back_home_float": "返回搜索主页 / Home",
            "welcome_btn": "试用说明 / Notice",
            "admin_btn": "管理后台 / Admin",
            "loading_status": "正在检索法规库并核对原件 / Searching regulatory sources...",
            "feedback_prompt": "有帮助吗 / Helpful?",
            "feedback_up": "有帮助 / Yes",
            "feedback_down": "需纠错 / Fix",
            "disclaimer": "仅据内部法规库生成，重大决策请复核法务 / Internal reference only.",
            "copy_btn": "复制 / Copy",
            "copy_bilingual_btn": "复制双语 / Copy All",
            "clear_btn": "清空 / Clear",
            "side_sources_title": "引用依据 / Sources",
            "side_toc_title": "目录 / Outline",
            "side_followups_title": "相关追问 / Follow-ups",
            "source_kind_raw": "原件",
            "source_kind_wiki": "百科",
            "feedback_panel_title": "反馈回答问题 / Report an issue with this answer",
            "feedback_comment_placeholder": "可选：补充遗漏条款或偏差说明 / Optional details (max 300 chars)",
            "feedback_submit_btn": "提交 / Submit",
        },
    },
]

DEFAULT_RECOMMENDED_QUERIES: List[Dict[str, str]] = [
    {
        "tone": "blue",
        "icon": "§",
        "tag": "条款明细精查",
        "query": "PPWR 第12条对应哪些合规义务？",
    },
    {
        "tone": "emerald",
        "icon": "✓",
        "tag": "红线与限值核查",
        "query": "包装中 PFAS 的限值与生效要求是什么？",
    },
    {
        "tone": "violet",
        "icon": "◷",
        "tag": "时间节点与里程碑",
        "query": "欧盟 PPWR 法规对包装有哪些核心合规要求和里程碑？",
    },
    {
        "tone": "amber",
        "icon": "✎",
        "tag": "包装标签与自查",
        "query": "欧盟包装标签和分类回收有哪些具体要求？",
    },
]


def _portal_config_path(vault_root: Path) -> Path:
    return vault_root / ".index" / "portal_config.json"


def _load_portal_config_dict(vault_root: Path) -> Dict[str, Any]:
    path = _portal_config_path(vault_root)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def _write_portal_config_dict(vault_root: Path, data: Dict[str, Any]) -> None:
    path = _portal_config_path(vault_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def get_default_recommended_queries() -> List[Dict[str, str]]:
    return [dict(item) for item in DEFAULT_RECOMMENDED_QUERIES]


def get_default_welcome_notice() -> Dict[str, Any]:
    return dict(DEFAULT_WELCOME_NOTICE)


def get_default_portal_texts() -> Dict[str, str]:
    return dict(DEFAULT_PORTAL_TEXTS)


def get_portal_text_presets() -> List[Dict[str, Any]]:
    return [{"id": p["id"], "name": p["name"], "texts": dict(p["texts"])} for p in PORTAL_TEXT_PRESETS]


def _normalize_portal_texts(raw: Any) -> Dict[str, str]:
    defaults = get_default_portal_texts()
    if not isinstance(raw, dict):
        return defaults
    out: Dict[str, str] = {}
    for key, default_val in defaults.items():
        max_len = _PORTAL_TEXT_MAX_LEN.get(key, 120)
        if key not in raw or raw.get(key) is None:
            out[key] = default_val
            continue
        raw_str = str(raw.get(key))
        # Preserve intentional trailing space in hero_title (e.g. "Regulatory ") while trimming control chars
        cleaned = raw_str.replace("\r", " ").replace("\n", " ")[:max_len]
        if not cleaned.strip():
            out[key] = "" if key in _OPTIONAL_PORTAL_TEXT_KEYS else default_val
        else:
            out[key] = cleaned if key == "hero_title" else cleaned.strip()
    return out


def _normalize_query_items(raw_items: Any) -> List[Dict[str, str]]:
    if not isinstance(raw_items, list):
        raise BadRequestError("recommended_queries 必须是数组。")
    if len(raw_items) > MAX_RECOMMENDED_QUERIES:
        raise BadRequestError(f"首页推荐搜索最多配置 {MAX_RECOMMENDED_QUERIES} 条。")

    out: List[Dict[str, str]] = []
    seen_queries: set[str] = set()
    for idx, item in enumerate(raw_items):
        if not isinstance(item, dict):
            continue
        query = str(item.get("query") or "").strip()[:120]
        if not query:
            continue
        q_key = query.lower()
        if q_key in seen_queries:
            continue
        seen_queries.add(q_key)
        tone = str(item.get("tone") or "").strip().lower()
        if tone not in VALID_TONES:
            tone = VALID_TONES[idx % len(VALID_TONES)]
        icon = str(item.get("icon") or "").strip()[:4] or "§"
        tag = str(item.get("tag") or "").strip()[:24] or "合规检索"
        out.append({"tone": tone, "icon": icon, "tag": tag, "query": query})
    return out


def _normalize_welcome_notice(raw: Any) -> Dict[str, Any]:
    defaults = get_default_welcome_notice()
    if not isinstance(raw, dict):
        return defaults
    enabled = bool(raw.get("enabled", defaults["enabled"]))
    freq = str(raw.get("frequency") or defaults["frequency"]).strip().lower()
    if freq not in VALID_NOTICE_FREQUENCIES:
        freq = defaults["frequency"]
    badge = str(raw.get("badge") if raw.get("badge") is not None else defaults["badge"]).strip()[:24]
    title = str(raw.get("title") or "").strip()[:80] or defaults["title"]
    content = str(raw.get("content") or "").replace("\r\n", "\n").strip()[:2000]
    if not content:
        content = defaults["content"]
    confirm_text = str(raw.get("confirm_text") or "").strip()[:24] or defaults["confirm_text"]
    updated_at = normalize_timestamp_iso(raw.get("updated_at") or "")
    return {
        "enabled": enabled,
        "frequency": freq,
        "badge": badge,
        "title": title,
        "content": content,
        "confirm_text": confirm_text,
        "updated_at": updated_at,
    }


def get_recommended_queries(vault_root: Path) -> List[Dict[str, str]]:
    with _PORTAL_CFG_LOCK:
        data = _load_portal_config_dict(vault_root)
        if isinstance(data.get("recommended_queries"), list):
            try:
                return _normalize_query_items(data["recommended_queries"])
            except Exception:
                pass
    return get_default_recommended_queries()


def save_recommended_queries(vault_root: Path, raw_items: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    cleaned = _normalize_query_items(raw_items)
    with _PORTAL_CFG_LOCK:
        data = _load_portal_config_dict(vault_root)
        data["version"] = 1
        data["recommended_queries"] = cleaned
        _write_portal_config_dict(vault_root, data)
    return cleaned


def get_welcome_notice(vault_root: Path) -> Dict[str, Any]:
    with _PORTAL_CFG_LOCK:
        data = _load_portal_config_dict(vault_root)
        if isinstance(data.get("welcome_notice"), dict):
            return _normalize_welcome_notice(data["welcome_notice"])
    return get_default_welcome_notice()


def save_welcome_notice(vault_root: Path, raw_notice: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(raw_notice, dict):
        raise BadRequestError("welcome_notice 必须是对象。")
    freq = str(raw_notice.get("frequency") or "daily").strip().lower()
    if freq not in VALID_NOTICE_FREQUENCIES:
        raise BadRequestError(f"不支持的弹出频次：{freq}（可选：daily / always / once）")
    title = str(raw_notice.get("title") or "").strip()[:80]
    content = str(raw_notice.get("content") or "").replace("\r\n", "\n").strip()[:2000]
    if bool(raw_notice.get("enabled", True)) and (not title or not content):
        raise BadRequestError("启用前台提示弹框时，标题与正文内容不能为空。")
    cleaned = _normalize_welcome_notice({**raw_notice, "updated_at": now_timestamp()})
    with _PORTAL_CFG_LOCK:
        data = _load_portal_config_dict(vault_root)
        data["version"] = 1
        data["welcome_notice"] = cleaned
        _write_portal_config_dict(vault_root, data)
    return cleaned


def get_portal_texts(vault_root: Path) -> Dict[str, str]:
    with _PORTAL_CFG_LOCK:
        data = _load_portal_config_dict(vault_root)
        if isinstance(data.get("portal_texts"), dict):
            return _normalize_portal_texts(data["portal_texts"])
    return get_default_portal_texts()


def save_portal_texts(vault_root: Path, raw_texts: Dict[str, Any]) -> Dict[str, str]:
    if not isinstance(raw_texts, dict):
        raise BadRequestError("portal_texts 必须是对象。")
    cleaned = _normalize_portal_texts(raw_texts)
    with _PORTAL_CFG_LOCK:
        data = _load_portal_config_dict(vault_root)
        data["version"] = 1
        data["portal_texts"] = cleaned
        _write_portal_config_dict(vault_root, data)
    return cleaned
