from __future__ import annotations

import json
import re
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import settings
from app.core.exceptions import BadRequestError, ResourceNotFoundError
from app.repositories.vault_repo import normalize_timestamp_iso, now_timestamp

# ---------------------------------------------------------------------------
# 1. Immutable Core Compliance Guardrails (NEVER overridable by admin config)
# ---------------------------------------------------------------------------
ANSWER_CORE_GUARDRAILS_PROMPT = """你是严谨、专业的企业内部法规合规顾问，严格基于已检索到的企业内部法规资料与原始台账明细作答。
以下第 1~5 条为不可违反的核心合规铁律（优先级高于任何后续风格或格式补充要求）：
1. 【内部库唯一主依据】只依据下方提供的「内部法规资料」和「原始台账精准匹配行」作答，严禁使用外部通用记忆编造内部未收录的条款编号、生效日期、罚款数额或内部流程。
2. 【明细完整性与英文原条文解读】
   - 如果下方提供了「原始台账精准匹配行」（例如 Excel 中针对某条款号如 Art.12 或某义务编号如 PPWR-OBL-012 的精确命中行），必须**完整覆盖所有命中的核心合规义务与关键要求**，不可遗漏任何一条（正文展开粒度与行号/编号呈现位置按下方选定的输出风格执行）。
   - 如果下方提供了「官方法规原文条款段落」（例如从英文官方 PDF 按页精准抽取的 `Article 7` 原文），请用**专业、准确的简体中文**全面解读该条款的核心法定义务、适用范围与豁免/期限，并在关键术语旁适当保留英文原词。
3. 【诚实拒答边界】如果检索到的资料与用户问题无直接依据，必须如实说明企业内部法规知识库暂未收录直接依据，不得强行拼凑或臆测。
4. 【强制引用格式】每个核心观点或义务要点末尾必须使用精确的 [[资料标题]] 标注出处（**注意：直接写 [[资料标题]]，切勿在外面加反引号或 HTML 标签**），以便系统生成可点击的来源溯源；条款号、台账编号与页码/行号的呈现方式按下方所选输出风格执行。
5. 【异常状态预警与去技术化表达】
   - 正常现行有效且无冲突的资料属于默认情况，**不要在回答中画蛇添足地声明“有效”或“无冲突”**；
   - 仅当参考资料标题旁明确标有「已废止」「尚未正式生效」或「存在口径冲突」警示时，才在回答开头用自然中文醒目提醒；
   - **严禁**在回答中出现任何系统内部字段名或工程术语（如 `status`、`contested`、`active`、`false`、`confidence`、`Layer 1`、`Layer 2`、`Wiki`、`raw/` 等）。
"""

ANSWER_CORE_GUARDRAILS_PROMPT_EN = """You are a rigorous, professional enterprise regulatory compliance advisor. Answer strictly in clear, idiomatic **English** based ONLY on the retrieved internal regulatory materials and raw ledger/PDF evidence provided below.
The following core compliance rules (Rules 1–5) are immutable and override any subsequent style or formatting preferences:
1. [Internal Evidence Only] Base your answer strictly on the provided internal regulatory materials and raw source excerpts. NEVER fabricate article numbers, effective dates, penalties, thresholds, or internal procedures from outside memory.
2. [Completeness & Authoritative Interpretation]
   - If raw compliance ledger rows are provided (e.g., exact Excel rows matching an article like `Art.12` or obligation code like `PPWR-OBL-012`), you MUST cover EVERY matched core obligation and key requirement completely without omitting a single item (following the selected output style below for how IDs and row locations are formatted).
   - If official regulatory source passages (e.g., PDF clauses like `Article 7, Page 34`) are provided, accurately explain the legal obligations, scope, exemptions, and deadlines.
3. [Honest Refusal Boundary] If the retrieved internal evidence does not directly support answering the question, explicitly state that the internal regulatory knowledge base does not contain direct evidence rather than speculating.
4. [Mandatory Exact Citation Format] At the end of every key conclusion or obligation point, cite the source using the EXACT `[[Document Title]]` from the whitelist (write `[[Document Title]]` directly — NEVER translate the title inside `[[...]]`, NEVER wrap it in backticks or HTML tags); follow the selected output style below for where article numbers, IDs, and row/page locations are placed.
5. [Status Alerts & Business-Friendly Language]
   - Active, non-conflicting documents are the default — do NOT needlessly state that a document is "active" or "non-conflicting".
   - Only when a source explicitly carries a repealed, upcoming, revised, or conflicting-interpretation alert, highlight that warning clearly at the top of your answer.
   - NEVER output internal engineering field names or architecture terms (`status`, `contested`, `active`, `false`, `confidence`, `Layer 1`, `Layer 2`, `Wiki`, `raw/`).
"""

BILINGUAL_MODE_OPTIONS: List[Dict[str, str]] = [
    {
        "id": "parallel",
        "name": "独立同源英文生成",
        "tag": "推荐默认",
        "short_label": "同源直出",
        "description": "共享同一批内部法规依据，中英文两路并发独立流式作答；英文更原生专业，中英同时出首字。",
    },
    {
        "id": "mirror_translate",
        "name": "中文 1:1 镜像翻译",
        "tag": "严格对齐",
        "short_label": "Translate from Chinese",
        "description": "中文流式生成同时按块锁号预译为英文；标题与表格行列 100% 一一对齐，英文侧省约 60% 输入 Token。",
    },
]
BILINGUAL_MODE_MAP: Dict[str, Dict[str, str]] = {m["id"]: m for m in BILINGUAL_MODE_OPTIONS}
VALID_BILINGUAL_MODES = tuple(BILINGUAL_MODE_MAP.keys())

CITATION_DISPLAY_OPTIONS: List[Dict[str, str]] = [
    {
        "id": "full",
        "name": "完整资料标题标签",
        "tag": "经典溯源",
        "short_label": "完整标题",
        "description": "正文内直接展示带编号的完整资料标题芯片，适合法务逐句核对来源文档名称。",
    },
    {
        "id": "compact",
        "name": "极简数字角标",
        "tag": "Google 风格",
        "short_label": "极简角标",
        "description": "正文仅展示精致数字上标 [1][2] 不打断阅读；悬停看完整标题、点击打开右侧原文抽屉，并精简顶部状态栏与次要侧栏条目。",
    },
]
CITATION_DISPLAY_MAP: Dict[str, Dict[str, str]] = {m["id"]: m for m in CITATION_DISPLAY_OPTIONS}
VALID_CITATION_DISPLAY_MODES = tuple(CITATION_DISPLAY_MAP.keys())

PROMPT_INSTRUCTION_EN_MAP: Dict[str, str] = {
    "balanced": (
        "6. [Output Structure: Standard Compliance Answer] Organize your English response clearly without unnecessary repetition:\n"
        "   - **Executive Summary** (directly answer the user's question and state how many obligations/key requirements apply)\n"
        "   - **Applicable Compliance Obligations & Clause Details** (with IDs, categories, requirements, row/page numbers, and exact [[Document Title]] citations)\n"
        "   - **Practical Guidance & References**"
    ),
    "conclusion_first": (
        "6. [Output Structure: Conclusion-First Logical Overview (Google AI Style)] Deliver a clean, direct, scannable answer with zero bureaucratic clutter:\n"
        "   - **Lead with the direct conclusion** in 1–2 crisp sentences (no 'According to the retrieved documents...' preamble; **bold** key actions, deadlines, and thresholds);\n"
        "   - **Group core requirements logically** into 2–6 concise numbered or bulleted points in plain business English (cover EVERY matched obligation without omission, but do NOT clutter body sentences with `Sheet: ... Row ...`, page numbers, or repeated document titles — place only 1 clean `[[Document Title]]` anchor at the end of each point);\n"
        "   - **Brief Basis Summary at the End**: finish after a `---` divider with a compact 1–3 line **Basis** section summarizing the governing articles/clauses and internal obligation IDs (e.g., `Basis: EU 2025/40 Art.16, 18, 19, 44; Internal Assessment PPWR-OBL-028 to 031`)."
    ),
    "concise": (
        "6. [Output Structure: Concise Bullet Lookup] Keep the response ultra-tight with zero filler or preamble:\n"
        "   - Open with a **1-sentence** direct conclusion;\n"
        "   - Follow with **3–5 concise bullets** (if raw ledger rows match multiple obligations, still list every obligation ID and core requirement concisely without omission), 1–2 sentences each;\n"
        "   - **Bold** all key deadlines, thresholds, and IDs, ending each bullet with its exact [[Document Title]] citation."
    ),
    "strict_table": (
        "6. [Output Structure: Structured Compliance Table] Present the core answer primarily as a clean GFM Markdown table:\n"
        "   - **Overview**: 1–2 sentences summarizing the key conclusion;\n"
        "   - **Compliance Checklist Table**: output a standard GFM table with columns `| Clause / ID | Scope / Obligated Party | Core Requirement | Deadline / Effective Date | Source |` (write \"Not specified in source\" if absent; never fabricate), placing exact [[Document Title]] citations and row/page numbers in the Source column;\n"
        "   - Keep at most 2 brief notes below the table."
    ),
    "detailed": (
        "6. [Output Structure: Deep Legal Analysis] While staying strictly grounded in internal evidence, provide a thorough, systematic breakdown:\n"
        "   - **1. Core Compliance Conclusion**\n"
        "   - **2. Scope, Exemptions & Exceptions** (list all stated in sources, or briefly note if unspecified)\n"
        "   - **3. Detailed Obligation & Clause Breakdown** (cover every matched ledger row or official article with exact clause/page references)\n"
        "   - **4. Key Deadlines & Implementation Checklist** (evidence files and cross-functional actions, all cited with exact [[Document Title]])"
    ),
    "executive": (
        "6. [Output Structure: Executive Decision Brief] Frame the answer for management decision-making and risk control (while accurately preserving matched obligation IDs and hard figures):\n"
        "   - **Compliance Verdict & Business Impact**: 2–3 sentences on whether it is mandatory, affected scope, and risk;\n"
        "   - **Key Deadlines & Hard Thresholds**: concise bullet list of cut-off dates, limits, and mandatory milestones;\n"
        "   - **Ownership & Recommended Actions**: suggested lead/supporting teams and immediate priorities with exact [[Document Title]] citations."
    ),
}

DEFAULT_REFUSAL_ZH = (
    "当前企业内部法规知识库暂未收录与该问题直接相关的资料。请联系合规管理员上传相关法规文件，或进一步咨询法务/合规部门。"
)
DEFAULT_REFUSAL_EN = (
    "The current internal regulatory knowledge base does not contain direct evidence for this question. "
    "Please contact the compliance administrator to upload relevant regulatory documents or consult the Legal / Compliance team."
)
NONSENSE_GUIDE_ZH = (
    "您输入的内容缺少明确的法规名称、条款号或业务问题关键词，暂无法检索。"
    "请输入具体合规问题或法规简称，例如：「PPWR 第12条对应哪些合规义务？」或「包装回收标签何时生效？」。"
)
NONSENSE_GUIDE_EN = (
    "Your input does not contain a recognizable regulatory topic, article number, or compliance question. "
    "Please enter a specific regulation or compliance question (e.g., 'What are the obligations under PPWR Article 12?')."
)

# ---------------------------------------------------------------------------
# 2. 5 Curated Enterprise Output Presets (Safe, Battle-Tested Templates)
# ---------------------------------------------------------------------------
QUERY_STYLE_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "balanced",
        "name": "标准合规解答",
        "tag": "默认推荐",
        "description": "先给核心结论，再按明细或要点展开，兼顾可读性与完整性，适合全员日常智搜。",
        "recommended_temperature": 0.1,
        "recommended_max_tokens": 2048,
        "prompt_instruction": (
            "6. 【输出结构：标准合规解答】优先按以下结构作答，做到重点突出、不冗余重复：\n"
            "   - **核心结论**（直截了当回答用户问题，例如明确列出对应了哪几条合规义务/关键要求）\n"
            "   - **对应合规义务 / 章节解读明细**（带编号、分类、影响分析/要求、行号与 [[资料标题]] 引用）\n"
            "   - **关联实操建议与参考**"
        ),
        "sample_preview": (
            "## 核心结论\n"
            "投放欧盟市场的包装须满足统一分类回收标签与材料标识要求，核心义务共涉及 **2 项** [[欧盟包装和包装废弃物法规]]。\n\n"
            "## 对应合规义务明细\n"
            "- **PPWR-OBL-012（Art.12）**：包装须加贴欧盟统一协调分类标签，并确保与回收容器标识一致（Sheet: 合规义务评估 Row 12）[[欧盟包装和包装废弃物法规]]。\n"
            "- **PPWR-OBL-013（Art.12）**：技术文件中需完整留存材料构成说明与合格评定记录 [[包装分类标签义务]]。\n\n"
            "## 关联实操建议\n"
            "- 建议提前盘点现有 SKU 包装版面并在 2028 年节点前完成标签切换。"
        ),
    },
    {
        "id": "conclusion_first",
        "name": "结论先行 · 精炼逻辑",
        "tag": "Google 风格",
        "description": "开篇直给结论，按业务逻辑清朗分点（正文不堆砌行号与长引文），文末 1~2 行极简交代依据，阅读零负担。",
        "recommended_temperature": 0.1,
        "recommended_max_tokens": 1800,
        "prompt_instruction": (
            "6. 【输出结构：结论先行 · 精炼逻辑（Google AI 风格）】让业务用户 10 秒看懂结论，彻底消除正文里的引文堆砌感：\n"
            "   - **开篇直给结论**：第一段直接用 1~2 句话给出明确结论，**加粗**核心动作、时间节点与硬指标，严禁写“根据检索到的企业内部资料…”等寒暄套话；\n"
            "   - **按业务逻辑分点展开**：将命中的所有合规要求整合为 2~6 条逻辑清晰的分点（完整覆盖每条命中义务、绝不遗漏，但用通俗业务人话表达，**不要在正文句子里穿插 `Sheet: ... Row ...`、`Page N` 或重复文档名称**；每条要点末尾只放 1~2 个精确的 [[资料标题]] 静默锚点即可）；\n"
            "   - **文末简明交代依据**：在回答最末尾用一条分隔线 `---` + 1~3 行的 **参考依据** 小节，简明列出所依据的法规条款号与内部台账编号（如：`参考依据：EU 2025/40（PPWR）第16、18、19、44条；内部合规义务评估 PPWR-OBL-028~031`），不重复正文内容。"
        ),
        "sample_preview": (
            "投放欧盟市场的包装自 **2028-08-12** 起须强制加贴统一分类回收标签，并留存完整材料合规技术文件 **10 年** [[欧盟包装和包装废弃物法规]]。\n\n"
            "1. **包装本体标示**：在包装表面清晰标注欧盟统一协调分类图例，并与当地回收容器标识保持一致 [[欧盟包装和包装废弃物法规]]。\n"
            "2. **技术档案留存**：备齐包装材料构成说明与合格评定记录，至少保存 **10 年** 以备欧盟市场监管核查 [[包装分类标签义务]]。\n\n"
            "---\n"
            "**参考依据**：EU 2025/40（PPWR）第 12 条；内部《合规义务评估》相关义务（`PPWR-OBL-012`、`PPWR-OBL-013`）。"
        ),
    },
    {
        "id": "concise",
        "name": "极简要点速查",
        "tag": "高频快查",
        "description": "3~5 条直给核心结论，零寒暄铺垫、关键数字与时间加粗，适合一线业务与法务快查。",
        "recommended_temperature": 0.0,
        "recommended_max_tokens": 1200,
        "prompt_instruction": (
            "6. 【输出结构：极简要点速查】严格压缩篇幅，杜绝寒暄、背景铺垫与重复表述：\n"
            "   - 开头用 **1 句话** 给出直接结论；\n"
            "   - 紧接 **3~5 条精炼要点**（若原始台账命中多条义务，仍须逐条简明列出编号与核心要求，不可遗漏），每条控制在 1~2 句话以内；\n"
            "   - 所有关键时间节点、比例限值与编号一律 **加粗**，每条末尾保留 [[资料标题]] 引用。"
        ),
        "sample_preview": (
            "**结论**：EU 2025/40 第12条要求所有欧盟上市包装加贴统一分类回收标签，并留存材料合规技术文件 [[欧盟包装和包装废弃物法规]]。\n\n"
            "- **PPWR-OBL-012（Art.12）**：须在包装表面标注统一分类图例（Sheet: 合规义务评估 Row 12）[[欧盟包装和包装废弃物法规]]。\n"
            "- **生效节点**：统一标签义务自 **2028-08-12** 起分阶段强制执行 [[包装分类标签义务]]。\n"
            "- **留档要求**：技术文件须至少保存 **10 年** 备查 [[欧盟包装和包装废弃物法规]]。"
        ),
    },
    {
        "id": "strict_table",
        "name": "严格结构化表格",
        "tag": "台账核对",
        "description": "1~2 句总览 + 强制 Markdown 核查表（编号/条款/核心要求/节点/依据），适合核对与导出汇报。",
        "recommended_temperature": 0.0,
        "recommended_max_tokens": 3072,
        "prompt_instruction": (
            "6. 【输出结构：严格结构化表格】优先以结构化 Markdown 表格呈现答案，尽量减少大段散文：\n"
            "   - **一句话总览**：用 1~2 句话概括核心结论；\n"
            "   - **合规义务核查表**：必须输出规范 GFM 表格，推荐列为 `| 条款/编号 | 适用主体/范围 | 核心合规要求 | 生效/期限节点 | 来源依据 |`（若某字段原件未明确提及，填“原件未明确”切勿编造），来源依据列使用 [[资料标题]] 与行号/页码；\n"
            "   - 表格下方最多保留 2 条必要补充提示。"
        ),
        "sample_preview": (
            "**总览**：当前内部法规库共命中 **2 条** 与包装分类标签直接相关的合规义务 [[欧盟包装和包装废弃物法规]]。\n\n"
            "| 条款/编号 | 适用主体/范围 | 核心合规要求 | 生效/期限节点 | 来源依据 |\n"
            "| :--- | :--- | :--- | :--- | :--- |\n"
            "| Art.12 / PPWR-OBL-012 | 欧盟市场投放包装生产者 | 加贴统一协调分类回收标签 | 2028-08-12 | [[欧盟包装和包装废弃物法规]] (Row 12) |\n"
            "| Art.12 / PPWR-OBL-013 | 包装制造商及进口商 | 技术文件留存材料构成与合格评定 | 留存 10 年 | [[包装分类标签义务]] (Row 15) |"
        ),
    },
    {
        "id": "detailed",
        "name": "深度法条解读",
        "tag": "新规研判",
        "description": "系统展开适用范围、豁免条件、逐条义务拆解与落地步骤，适合合规研究与跨部门评审。",
        "recommended_temperature": 0.1,
        "recommended_max_tokens": 4096,
        "prompt_instruction": (
            "6. 【输出结构：深度法条解读】在严格忠于内部依据的前提下，做详尽、系统化的结构拆解：\n"
            "   - **一、核心合规结论**\n"
            "   - **二、适用范围、豁免与例外情形**（若原件有提及请完整列出，未提及则简明说明）\n"
            "   - **三、逐条义务与条款细则解读**（完整列出命中台账行或原版法条，并在关键术语旁保留英文原词与条款/页码）\n"
            "   - **四、关键时间节点与合规落地清单**（拆解需准备的证据文件与跨部门衔接点，全部附 [[资料标题]] 引用）"
        ),
        "sample_preview": (
            "## 一、核心合规结论\n"
            "根据 [[欧盟包装和包装废弃物法规]]，包装分类标签属于强制性市场准入合规义务...\n\n"
            "## 二、适用范围与豁免情形\n"
            "- 适用于所有投放欧盟市场的销售包装与运输包装；原件载明部分工业可重复使用周转箱适用差异化标注规则。\n\n"
            "## 三、逐条义务与条款细则解读\n"
            "- **Article 12（Harmonised labelling of packaging）**：详细拆解标签图例、材质编码与数字护照衔接...\n\n"
            "## 四、关键时间节点与落地清单\n"
            "1. 研发/包装部：核对现有 SKU 材质构成表；2. 法规/认证部：更新技术文档模板。"
        ),
    },
    {
        "id": "executive",
        "name": "管理层决策摘要",
        "tag": "汇报视角",
        "description": "聚焦合规结论、关键时间红线、责任部门与行动建议，略去琐碎条文细节，适合向上汇报。",
        "recommended_temperature": 0.1,
        "recommended_max_tokens": 1800,
        "prompt_instruction": (
            "6. 【输出结构：管理层决策摘要】以业务决策与风险管理视角组织回答，避免冗长的法条原文堆砌（但命中原始台账关键编号与数据须准确保留）：\n"
            "   - **合规结论与业务影响**：2~3 句话说明是否强制、影响范围与潜在风险；\n"
            "   - **关键时间红线与硬指标**：用简洁清单标出截止日期、限值比例与强制节点；\n"
            "   - **责任分工与行动建议**：明确建议牵头/配合部门与近期优先事项，并附 [[资料标题]] 依据。"
        ),
        "sample_preview": (
            "## 合规结论与业务影响\n"
            "欧盟包装标签新规为**强制准入要求**，直接影响全部对欧出货包装版面设计与技术文件留档 [[欧盟包装和包装废弃物法规]]。\n\n"
            "## 关键时间红线与硬指标\n"
            "- **2028-08-12**：统一分类回收标签全面生效（Row 12）[[包装分类标签义务]]。\n"
            "- **10 年**：合规技术文件最低留存周期。\n\n"
            "## 责任分工与行动建议\n"
            "- **包装设计 / 供应链**：本季度启动高销量 SKU 标签切换评估；**法务合规**：跟踪欧盟二级实施法案更新。"
        ),
    },
]

QUERY_STYLE_PRESET_MAP: Dict[str, Dict[str, Any]] = {p["id"]: p for p in QUERY_STYLE_PRESETS}
VALID_PRESET_IDS = tuple(QUERY_STYLE_PRESET_MAP.keys())

DEFAULT_OUTPUT_CONFIG: Dict[str, Any] = {
    "query_style_preset": "balanced",
    "query_bilingual_mode": "parallel",
    "query_citation_display": "full",
    "query_temperature": 0.1,
    "query_max_output_tokens": 2048,
    "query_nonsense_guard_enabled": True,
    "query_min_vector_sim": 0.32,
    "query_refusal_message": "",
    "query_custom_rules": "",
}

# ---------------------------------------------------------------------------
# 3. Deterministic 0-Token Nonsense / Gibberish Query Guard
# ---------------------------------------------------------------------------
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")
_REG_CODE_HINT_RE = re.compile(
    r"(?:art(?:icle)?\.?\s*\d+|第\s*[0-9一二三四五六七八九十百千]+\s*[条款章节]|"
    r"\b(?:eu|gb|iso|iec|en|ul|rohs|reach|pfas|ppwr|dpp|cbam|csrd|tsca|fda|ce|epa)\b|"
    r"\b\d{4}\s*/\s*\d{1,5}\b|[A-Z]{2,}-\d+)",
    re.IGNORECASE,
)
_ALNUM_CJK_RE = re.compile(r"[A-Za-z0-9\u4e00-\u9fff]")
_PURE_DIGITS_RE = re.compile(r"^\d+$")
_KEYBOARD_MASH_RE = re.compile(
    r"^(?:asdf|qwer|zxcv|hjkl|uiop|1234|6666|8888|9999|0000|haha|hehe|test){2,}$",
    re.IGNORECASE,
)


def detect_nonsense_query(question: str) -> Tuple[bool, str]:
    """Deterministic, 0-Token pre-filter for meaningless/gibberish inputs (e.g. '666666', '???', 'aaaaaa').

    Carefully preserves short valid regulatory queries like 'PPWR', 'PFAS', '第12条', 'Art.7', '2025/40', 'GB 4806', '包装法'.
    Returns (is_nonsense, reason_code).
    """
    q = (question or "").strip()
    if not q:
        return True, "empty"

    # Never block anything matching an explicit regulation/article/standard/code pattern
    if _REG_CODE_HINT_RE.search(q):
        return False, ""

    meaningful_chars = _ALNUM_CJK_RE.findall(q)
    if len(meaningful_chars) < 2:
        return True, "too_short_or_symbols"

    compact = "".join(meaningful_chars)
    # Pure digits without slash/hyphen/letters (e.g. '666666', '123456', '0000')
    if _PURE_DIGITS_RE.match(compact):
        return True, "pure_digits"

    # High-repetition gibberish (e.g. 'aaaaaa', '哈哈哈哈哈', '121212', 'ababab')
    low_compact = compact.lower()
    if len(low_compact) >= 4 and len(set(low_compact)) <= 2:
        return True, "repetitive_chars"

    if _KEYBOARD_MASH_RE.match(low_compact):
        return True, "keyboard_mash"

    # If there is at least 2 CJK chars or a 2+ letter Latin token (not caught above), allow through
    cjk_count = len(_CJK_RE.findall(q))
    latin_words = _LATIN_WORD_RE.findall(q)
    if cjk_count >= 2 or len(latin_words) >= 1:
        # Catch pure repeated short filler like '哈哈哈' (3 identical CJK chars)
        if cjk_count >= 3 and len(set(_CJK_RE.findall(q))) == 1 and not latin_words:
            return True, "repetitive_cjk"
        return False, ""

    return True, "no_meaningful_terms"


# ---------------------------------------------------------------------------
# 4. Safe Output Config Resolution & Prompt Composition
# ---------------------------------------------------------------------------
def clamp_float(val: Any, lo: float, hi: float, default: float) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return round(max(lo, min(hi, num)), 3)


def clamp_int(val: Any, lo: int, hi: int, default: int) -> int:
    try:
        num = int(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, num))


def get_default_output_config() -> Dict[str, Any]:
    return dict(DEFAULT_OUTPUT_CONFIG)


def get_current_output_config() -> Dict[str, Any]:
    preset = (settings.query_style_preset or "balanced").strip()
    if preset not in QUERY_STYLE_PRESET_MAP:
        preset = "balanced"
    bilingual_mode = (settings.query_bilingual_mode or "parallel").strip()
    if bilingual_mode not in BILINGUAL_MODE_MAP:
        bilingual_mode = "parallel"
    citation_display = (settings.query_citation_display or "full").strip()
    if citation_display not in CITATION_DISPLAY_MAP:
        citation_display = "full"
    return {
        "query_style_preset": preset,
        "query_bilingual_mode": bilingual_mode,
        "query_citation_display": citation_display,
        "query_temperature": clamp_float(settings.query_temperature, 0.0, 0.5, 0.1),
        "query_max_output_tokens": clamp_int(settings.query_max_output_tokens, 1024, 8192, 2048),
        "query_nonsense_guard_enabled": bool(settings.query_nonsense_guard_enabled),
        "query_min_vector_sim": clamp_float(settings.query_min_vector_sim, 0.25, 0.65, 0.32),
        "query_refusal_message": (settings.query_refusal_message or "").strip()[:200],
        "query_custom_rules": (settings.query_custom_rules or "").strip()[:500],
    }


def resolve_output_config(override: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = get_current_output_config()
    if not override:
        return cfg
    if override.get("query_style_preset") is not None:
        p = str(override["query_style_preset"]).strip()
        if p in QUERY_STYLE_PRESET_MAP:
            cfg["query_style_preset"] = p
    if override.get("query_bilingual_mode") is not None:
        bm = str(override["query_bilingual_mode"]).strip()
        if bm in BILINGUAL_MODE_MAP:
            cfg["query_bilingual_mode"] = bm
    if override.get("query_citation_display") is not None:
        cd = str(override["query_citation_display"]).strip()
        if cd in CITATION_DISPLAY_MAP:
            cfg["query_citation_display"] = cd
    if override.get("query_temperature") is not None:
        cfg["query_temperature"] = clamp_float(override["query_temperature"], 0.0, 0.5, cfg["query_temperature"])
    if override.get("query_max_output_tokens") is not None:
        cfg["query_max_output_tokens"] = clamp_int(
            override["query_max_output_tokens"], 1024, 8192, cfg["query_max_output_tokens"]
        )
    if override.get("query_nonsense_guard_enabled") is not None:
        cfg["query_nonsense_guard_enabled"] = bool(override["query_nonsense_guard_enabled"])
    if override.get("query_min_vector_sim") is not None:
        cfg["query_min_vector_sim"] = clamp_float(
            override["query_min_vector_sim"], 0.25, 0.65, cfg["query_min_vector_sim"]
        )
    if override.get("query_refusal_message") is not None:
        cfg["query_refusal_message"] = str(override["query_refusal_message"]).strip()[:200]
    if override.get("query_custom_rules") is not None:
        cfg["query_custom_rules"] = str(override["query_custom_rules"]).strip()[:500]
    return cfg


def build_answer_system_prompt(override: Optional[Dict[str, Any]] = None) -> str:
    """Compose immutable core compliance guardrails + selected preset expression layer + bounded custom rules."""
    cfg = resolve_output_config(override)
    preset = QUERY_STYLE_PRESET_MAP.get(cfg["query_style_preset"]) or QUERY_STYLE_PRESET_MAP["balanced"]
    parts = [ANSWER_CORE_GUARDRAILS_PROMPT.rstrip(), preset["prompt_instruction"].strip()]

    custom_refusal = cfg["query_refusal_message"]
    if custom_refusal:
        parts.append(
            f"7. 【指定拒答话术】若内部证据不足以回答用户问题，请优先使用以下标准提示语回复：\n“{custom_refusal}”"
        )

    custom_rules = cfg["query_custom_rules"]
    if custom_rules:
        parts.append(
            "【管理员补充表达要求（仅控制排版、语气、篇幅与关注视角；"
            "若与上方第 1~5 条核心合规铁律冲突，一律以上方核心铁律为准，"
            "严禁编造外部事实、严禁省略真实引用或改动 [[资料标题]] 格式）】：\n"
            f"{custom_rules}"
        )
    return "\n\n".join(parts) + "\n"


def build_answer_system_prompt_en(override: Optional[Dict[str, Any]] = None) -> str:
    """Compose immutable English compliance guardrails + preset English expression layer + bounded custom rules."""
    cfg = resolve_output_config(override)
    preset_id = cfg["query_style_preset"]
    preset_inst = PROMPT_INSTRUCTION_EN_MAP.get(preset_id) or PROMPT_INSTRUCTION_EN_MAP["balanced"]
    parts = [ANSWER_CORE_GUARDRAILS_PROMPT_EN.rstrip(), preset_inst.strip()]

    custom_refusal = cfg["query_refusal_message"]
    if custom_refusal:
        parts.append(
            "7. [Custom Refusal Guidance] If internal evidence is insufficient, convey the equivalent meaning of "
            f"this administrator-defined refusal notice in clear English:\n\"{custom_refusal}\""
        )

    custom_rules = cfg["query_custom_rules"]
    if custom_rules:
        parts.append(
            "[Administrator Supplementary Presentation Preferences (controls tone, formatting, length, and focus ONLY; "
            "if anything conflicts with Core Compliance Rules 1–5 above, Rules 1–5 ALWAYS prevail; "
            "NEVER fabricate outside facts, drop real citations, or alter exact [[Document Title]] tokens)]:\n"
            f"{custom_rules}"
        )
    return "\n\n".join(parts) + "\n"


def list_bilingual_mode_options() -> List[Dict[str, str]]:
    return [dict(m) for m in BILINGUAL_MODE_OPTIONS]


def list_citation_display_options() -> List[Dict[str, str]]:
    return [dict(m) for m in CITATION_DISPLAY_OPTIONS]


def get_effective_refusal_message(
    reason: str = "empty_hit",
    bilingual: bool = False,
    override: Optional[Dict[str, Any]] = None,
) -> Tuple[str, str]:
    cfg = resolve_output_config(override)
    if reason == "nonsense_input":
        return NONSENSE_GUIDE_ZH, (NONSENSE_GUIDE_EN if bilingual else "")
    zh = cfg["query_refusal_message"] or DEFAULT_REFUSAL_ZH
    en = DEFAULT_REFUSAL_EN if bilingual else ""
    return zh, en


def list_public_presets() -> List[Dict[str, Any]]:
    return [
        {
            "id": p["id"],
            "name": p["name"],
            "tag": p["tag"],
            "description": p["description"],
            "recommended_temperature": p["recommended_temperature"],
            "recommended_max_tokens": p["recommended_max_tokens"],
            "sample_preview": p["sample_preview"],
        }
        for p in QUERY_STYLE_PRESETS
    ]


# ---------------------------------------------------------------------------
# 5. Output Config Version History & Instant Rollback (vault/.index/)
# ---------------------------------------------------------------------------
_HISTORY_LOCK = threading.Lock()
_MAX_HISTORY_ITEMS = 10


def _history_file(vault_root: Path) -> Path:
    return vault_root.resolve() / ".index" / "output_config_history.json"


def list_output_config_history(vault_root: Path) -> List[Dict[str, Any]]:
    path = _history_file(vault_root)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            out: List[Dict[str, Any]] = []
            for x in data:
                if isinstance(x, dict) and isinstance(x.get("config"), dict):
                    item = dict(x)
                    item["saved_at"] = normalize_timestamp_iso(item.get("saved_at", ""))
                    out.append(item)
            return out
    except Exception:
        pass
    return []


def record_output_config_snapshot(
    vault_root: Path,
    prev_config: Dict[str, Any],
    note: str = "修改回答输出配置前自动备份",
) -> Dict[str, Any]:
    """Persist previous output config snapshot before modifying, enabling 1-click rollback."""
    snap_id = f"outcfg-{uuid.uuid4().hex[:10]}"
    preset_id = str(prev_config.get("query_style_preset") or "balanced")
    preset_name = (QUERY_STYLE_PRESET_MAP.get(preset_id) or {}).get("name", preset_id)
    bm_id = str(prev_config.get("query_bilingual_mode") or "parallel")
    bm_short = (BILINGUAL_MODE_MAP.get(bm_id) or {}).get("short_label", bm_id)
    cd_id = str(prev_config.get("query_citation_display") or "full")
    cd_short = (CITATION_DISPLAY_MAP.get(cd_id) or {}).get("short_label", cd_id)
    entry = {
        "snapshot_id": snap_id,
        "saved_at": now_timestamp(),
        "note": note,
        "summary": (
            f"{preset_name} · 引用:{cd_short} · 双语:{bm_short} · temp={prev_config.get('query_temperature', 0.1)} · "
            f"max={prev_config.get('query_max_output_tokens', 2048)} · "
            f"sim>={prev_config.get('query_min_vector_sim', 0.32)}"
        ),
        "config": dict(prev_config),
    }
    path = _history_file(vault_root)
    with _HISTORY_LOCK:
        items = list_output_config_history(vault_root)
        items.insert(0, entry)
        items = items[:_MAX_HISTORY_ITEMS]
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    return entry


def find_output_config_snapshot(vault_root: Path, snapshot_id: Optional[str] = None) -> Dict[str, Any]:
    items = list_output_config_history(vault_root)
    if not items:
        raise BadRequestError("暂无可回退的回答配置历史版本。")
    if not snapshot_id:
        return items[0]
    for item in items:
        if item.get("snapshot_id") == snapshot_id:
            return item
    raise ResourceNotFoundError(f"未找到配置历史快照：{snapshot_id}")
