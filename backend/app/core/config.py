from __future__ import annotations

import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """
    Non-secret application settings.
    API keys are NEVER stored in code or persisted to disk; they are read strictly
    from OS environment variables (default: ARK_API_KEY).
    """

    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "RegWiki — Enterprise Standard LLMWiki Engine"
    app_version: str = "0.13.1"

    # 部署模式与网络监听（统一通过 backend/.env 或环境变量配置，迁移新机器无需改代码）
    app_mode: str = "dev"          # dev | prod (prod 单端口直出 frontend/dist)
    bind_host: str = "0.0.0.0"     # 0.0.0.0=允许内网访问 | 127.0.0.1=仅本机 | 或指定内网 IP
    backend_port: int = 18801
    frontend_port: int = 15173
    public_host: str = ""          # 可选：展示给内网同事的访问 IP/域名（留空自动探测）
    frontend_dist_dir: str = "../frontend/dist"

    # 模型与向量参数（代码不硬编码具体商业模型名，统一由 backend/.env 或环境变量提供）
    llm_base_url: str = ""
    llm_model: str = ""

    embedding_base_url: str = ""
    embedding_model: str = ""

    vault_dir: str = "../vault"
    token_budget: int = 12000

    # 文档容量与上传限额（0 表示不限制，支持 backend/.env 或管理后台在线热修改）
    max_raw_docs: int = 200
    max_upload_batch: int = 20
    max_upload_file_mb: int = 50

    # 问答安全限流与每日 Token 熔断配额（0 表示不限制，支持在线热修改）
    max_question_chars: int = 500
    rate_limit_query_per_min: int = 12
    rate_limit_query_per_hour: int = 100
    max_concurrent_llm_queries: int = 12
    daily_llm_call_limit: int = 800
    daily_token_budget: int = 2000000

    # 使用监控与审计日志配置（vault/.audit/ 按日 JSONL，支持在线热修改）
    audit_log_enabled: bool = True
    audit_retention_days: int = 90

    # 企业域代理无人值守自动续期保活间隔（分钟，仅 Windows 生效；0=关闭后台定时保活，遇 407 瞬时自愈始终开启）
    proxy_keepalive_interval_minutes: int = 10
    # RegWiki 专属显式出向代理地址（仅协议+主机+端口，不含账密；凭据从 DPAPI 加密库或 REGWIKI_PROXY_* 环境变量读取）
    outbound_proxy_url: str = ""

    # 回答输出风格与防乱答门禁（程序守底线 + 参数/表达层热可配 + 历史快照一键回退）
    query_style_preset: str = "balanced"
    query_bilingual_mode: str = "parallel"  # parallel (独立同源英文生成) | mirror_translate (中文 1:1 镜像翻译)
    query_citation_display: str = "full"    # full (完整资料标题标签) | compact (极简数字角标)
    query_temperature: float = 0.1
    query_max_output_tokens: int = 2048
    query_nonsense_guard_enabled: bool = True
    query_min_vector_sim: float = 0.32
    query_refusal_message: str = ""
    query_custom_rules: str = ""

    @property
    def env_file_path(self) -> Path:
        return BACKEND_ROOT / ".env"

    @property
    def resolved_llm_api_key(self) -> str:
        from app.core.secret_vault import get_secret

        return (
            get_secret("llm_api_key")
            or get_secret("ark_api_key")
            or os.environ.get("LLM_API_KEY")
            or os.environ.get("ARK_API_KEY")
            or ""
        ).strip()

    @property
    def resolved_embedding_api_key(self) -> str:
        from app.core.secret_vault import get_secret

        return (
            get_secret("embedding_api_key")
            or get_secret("ark_api_key")
            or os.environ.get("EMBEDDING_API_KEY")
            or os.environ.get("ARK_API_KEY")
            or ""
        ).strip()

    @property
    def llm_key_source(self) -> str:
        from app.core.secret_vault import get_secret

        if get_secret("llm_api_key") or get_secret("ark_api_key"):
            return "DPAPI 加密凭据库 (secrets.dpapi)"
        if os.environ.get("LLM_API_KEY", "").strip():
            return "ENV: LLM_API_KEY"
        if os.environ.get("ARK_API_KEY", "").strip():
            return "ENV: ARK_API_KEY"
        return "未检测到密钥 (DPAPI 加密库或 ENV)"

    @property
    def embedding_key_source(self) -> str:
        from app.core.secret_vault import get_secret

        if get_secret("embedding_api_key") or get_secret("ark_api_key"):
            return "DPAPI 加密凭据库 (secrets.dpapi)"
        if os.environ.get("EMBEDDING_API_KEY", "").strip():
            return "ENV: EMBEDDING_API_KEY"
        if os.environ.get("ARK_API_KEY", "").strip():
            return "ENV: ARK_API_KEY"
        return "未检测到密钥 (DPAPI 加密库或 ENV)"

    @property
    def vault_path(self) -> Path:
        p = Path(self.vault_dir)
        if not p.is_absolute():
            p = (BACKEND_ROOT / p).resolve()
        return p

    @property
    def raw_dir(self) -> Path:
        return self.vault_path / "raw"

    @property
    def raw_files_dir(self) -> Path:
        return self.raw_dir / "files"

    @property
    def wiki_dir(self) -> Path:
        return self.vault_path / "wiki"

    @property
    def index_dir(self) -> Path:
        return self.vault_path / ".index"

    @property
    def schema_file(self) -> Path:
        return self.vault_path / "SCHEMA.md"

    @property
    def frontend_dist_path(self) -> Path:
        p = Path(self.frontend_dist_dir)
        if not p.is_absolute():
            p = (BACKEND_ROOT / p).resolve()
        return p


settings = Settings()
