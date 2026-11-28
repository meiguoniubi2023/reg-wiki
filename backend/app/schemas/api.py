from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field


class CompileRequest(BaseModel):
    raw_path: str = Field(..., description="Layer 1 raw/*.md 相对路径")


class IndexRequest(BaseModel):
    include_vectors: bool = Field(True, description="是否构建 Doubao 向量索引")


class LintRequest(BaseModel):
    use_llm: bool = Field(False, description="是否追加 LLM 语义矛盾巡检")


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=1, description="用户口语化合规问题")
    include_repealed: bool = Field(False, description="是否包含已废止法规")
    token_budget: Optional[int] = Field(None, ge=1000, le=64000)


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


class AdminLoginRequest(BaseModel):
    password: str = Field(..., min_length=1, description="管理员口令")
