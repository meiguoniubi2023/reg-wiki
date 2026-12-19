from __future__ import annotations

from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class PlannedPageSpec(BaseModel):
    category: str = Field(..., description="summaries | entities | concepts | comparisons | syntheses")
    filename: Optional[str] = None
    title: str = Field(..., min_length=1)
    subtype: Optional[str] = None
    aliases: List[str] = Field(default_factory=list)
    status: str = "active"
    contested: bool = False
    focus: str = ""
    merge_target_path: Optional[str] = Field(
        default=None,
        description="显式指定合并更新的既有 Wiki 相对路径（如 wiki/entities/xxx.md）；为空则按新建处理",
    )


class CompilePlanRequest(BaseModel):
    raw_path: str = Field(..., description="Layer 1 raw/*.md 相对路径")
    custom_instruction: Optional[str] = Field(
        default=None,
        max_length=500,
        description="可选：管理员针对本次文档的额外提取重点提示",
    )


class CompileRequest(BaseModel):
    raw_path: str = Field(..., description="Layer 1 raw/*.md 相对路径")
    custom_instruction: Optional[str] = Field(default=None, max_length=500)
    planned_pages: Optional[List[PlannedPageSpec]] = Field(
        default=None,
        description="可选：管理员审阅微调后的规划清单；不传则自动执行 Stage 1+2 一键直出",
    )
    compile_summary: Optional[str] = None


class CompileRollbackRequest(BaseModel):
    compile_id: str = Field(..., min_length=6, max_length=64, description="编译快照 ID")


class IndexRequest(BaseModel):
    include_vectors: bool = Field(True, description="是否构建 Doubao 向量索引")


class LintRequest(BaseModel):
    use_llm: bool = Field(False, description="是否追加 LLM 语义矛盾巡检")


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=1, description="用户口语化合规问题")
    include_repealed: bool = Field(False, description="是否包含已废止法规")
    token_budget: Optional[int] = Field(None, ge=1000, le=64000)
    bilingual: bool = Field(False, description="是否开启中英文双语同步对照输出")


class QueryFeedbackRequest(BaseModel):
    """End-user 👍/👎 answer quality feedback & correction report (public endpoint)."""

    rating: Literal["up", "down"] = Field(..., description="up=有帮助 | down=需纠错")
    question: str = Field(..., min_length=1, max_length=1000)
    answer_preview: str = Field("", max_length=500)
    cited_titles: List[str] = Field(default_factory=list, max_length=8)
    bilingual: bool = Field(False)
    reason_tag: str = Field(
        "",
        max_length=32,
        description="可选纠错标签：missing_clause | inaccurate | outdated | irrelevant | other",
    )
    comment: str = Field("", max_length=500, description="可选纠错补充说明")


class SaveFileRequest(BaseModel):
    path: str = Field(..., description="Vault 内相对路径（禁止写 raw/）")
    content: str = Field(..., description="完整文件内容")


class ConfigUpdateRequest(BaseModel):
    """Only non-sensitive runtime settings may be updated via API; keys come strictly from OS env."""

    llm_base_url: Optional[str] = None
    llm_model: Optional[str] = None
    embedding_base_url: Optional[str] = None
    embedding_model: Optional[str] = None
    token_budget: Optional[int] = Field(None, ge=1000, le=64000)

    # 文档容量与限流熔断参数（0 表示不限制，热生效并持久化至 backend/.env）
    max_raw_docs: Optional[int] = Field(None, ge=0, le=100000)
    max_upload_batch: Optional[int] = Field(None, ge=0, le=500)
    max_upload_file_mb: Optional[int] = Field(None, ge=0, le=500)
    max_question_chars: Optional[int] = Field(None, ge=0, le=10000)
    rate_limit_query_per_min: Optional[int] = Field(None, ge=0, le=1000)
    rate_limit_query_per_hour: Optional[int] = Field(None, ge=0, le=50000)
    max_concurrent_llm_queries: Optional[int] = Field(None, ge=0, le=200)
    daily_llm_call_limit: Optional[int] = Field(None, ge=0, le=1000000)
    daily_token_budget: Optional[int] = Field(None, ge=0, le=1000000000)
    audit_log_enabled: Optional[bool] = None
    audit_retention_days: Optional[int] = Field(None, ge=0, le=3650)

    # 回答输出风格与防乱答控制（有界安全范围，不可覆盖核心合规铁律）
    query_style_preset: Optional[str] = Field(None, max_length=32)
    query_bilingual_mode: Optional[str] = Field(None, max_length=32)
    query_citation_display: Optional[str] = Field(None, max_length=32)
    query_temperature: Optional[float] = Field(None, ge=0.0, le=0.5)
    query_max_output_tokens: Optional[int] = Field(None, ge=1024, le=8192)
    query_nonsense_guard_enabled: Optional[bool] = None
    query_min_vector_sim: Optional[float] = Field(None, ge=0.25, le=0.65)
    query_refusal_message: Optional[str] = Field(None, max_length=200)
    query_custom_rules: Optional[str] = Field(None, max_length=500)


class QueryOutputPreviewRequest(BaseModel):
    """Admin sandbox preview using unsaved draft output settings (zero impact on live users)."""

    question: str = Field(..., min_length=1, max_length=1000)
    include_repealed: bool = False
    query_style_preset: Optional[str] = Field(None, max_length=32)
    query_bilingual_mode: Optional[str] = Field(None, max_length=32)
    query_citation_display: Optional[str] = Field(None, max_length=32)
    query_temperature: Optional[float] = Field(None, ge=0.0, le=0.5)
    query_max_output_tokens: Optional[int] = Field(None, ge=1024, le=8192)
    query_nonsense_guard_enabled: Optional[bool] = None
    query_min_vector_sim: Optional[float] = Field(None, ge=0.25, le=0.65)
    query_refusal_message: Optional[str] = Field(None, max_length=200)
    query_custom_rules: Optional[str] = Field(None, max_length=500)


class ConfigRollbackRequest(BaseModel):
    snapshot_id: Optional[str] = Field(None, max_length=64, description="留空默认回退至最近一次配置快照")


class AdminLoginRequest(BaseModel):
    password: str = Field(..., min_length=1, description="管理员口令")
    issue_handoff: bool = Field(False, description="是否签发一次性跨页签换票码（用于嵌入页验证后独立打开后台）")


class AdminHandoffExchangeRequest(BaseModel):
    code: str = Field(..., min_length=8, max_length=128, description="一次性独立后台换票码")


class RawDownloadTicketRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=500, description="待下载原件相对路径")


class WritebackDraftRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    answer_md: str = Field(..., min_length=1)
    cited_paths: List[str] = Field(default_factory=list)
    target_category: str = Field("syntheses", description="syntheses | comparisons")
    merge_target_path: Optional[str] = None


class WritebackCommitRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    category: str = Field("syntheses", description="syntheses | comparisons")
    body_md: str = Field(..., min_length=1)
    sources: List[str] = Field(..., min_length=1)
    aliases: List[str] = Field(default_factory=list)
    subtype: str = Field("guide", max_length=40)
    merge_target_path: Optional[str] = None
    derived_from_pages: List[str] = Field(default_factory=list)
    question: str = Field("", max_length=500)
    sync_vectors: bool = True


class WritebackAliasRequest(BaseModel):
    page_path: str = Field(..., min_length=1)
    aliases: List[str] = Field(..., min_length=1)


class ChangelogScopeRequest(BaseModel):
    scope_notice: str = Field("", max_length=300)


class ChangelogEntryCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=180)
    summary: str = Field("", max_length=600)
    operator: str = Field("", max_length=64)
    timestamp: str = Field("", max_length=32)
    pinned: bool = False
    visible: bool = True
    files: List[Dict[str, str]] = Field(default_factory=list)


class ChangelogEntryUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=180)
    summary: Optional[str] = Field(default=None, max_length=600)
    operator: Optional[str] = Field(default=None, max_length=64)
    timestamp: Optional[str] = Field(default=None, max_length=32)
    pinned: Optional[bool] = None
    visible: Optional[bool] = None


class RecommendedQueryItemSpec(BaseModel):
    tone: str = Field("blue", max_length=20)
    icon: str = Field("§", max_length=8)
    tag: str = Field("合规检索", max_length=24)
    query: str = Field(..., min_length=1, max_length=120)


class RecommendedQueriesUpdateRequest(BaseModel):
    items: List[RecommendedQueryItemSpec] = Field(default_factory=list, max_length=8)


class WelcomeNoticeUpdateRequest(BaseModel):
    enabled: bool = True
    frequency: str = Field("daily", max_length=16, description="daily | always | once")
    badge: str = Field("", max_length=24)
    title: str = Field("", max_length=80)
    content: str = Field("", max_length=2000)
    confirm_text: str = Field("我知道了，开始试用", max_length=24)


class PortalTextsUpdateRequest(BaseModel):
    texts: Dict[str, str] = Field(default_factory=dict)
