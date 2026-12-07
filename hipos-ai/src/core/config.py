"""应用配置 —— 从环境变量加载，遵循 12-Factor App 原则。"""

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """hipos 全局配置。所有敏感值通过环境变量注入，禁止硬编码。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
    )

    # ── 应用 ───────────────────────────────────────────────
    app_env: str = "development"
    # 生产必须 False；True 时异常响应向客户端返回 str(exc)，泄露内部实现细节
    app_debug: bool = False
    app_cors_origins: str = "http://localhost:8000"
    # 对外可访问的 hipos 根地址：connector 等待回调时用于拼接 callback_url
    public_base_url: str = Field(
        default="http://localhost:8500",
        alias="PUBLIC_BASE_URL",
    )

    # ── 数据库 ─────────────────────────────────────────────
    # PostgreSQL 专用：默认本地开发库；其他环境通过环境变量 DATABASE_URL 注入
    database_url: str = Field(
        default="postgresql+asyncpg://hipos:hipos@localhost:5432/hipos",
        alias="DATABASE_URL",
    )

    @property
    def resolved_database_url(self) -> str:
        """实际使用的数据库连接串：统一返回 PostgreSQL 连接串（无方言回退）。

        供数据库引擎与 Alembic 统一读取。
        """
        return self.database_url

    # ── Embedding ──────────────────────────────────────────
    embedding_model: str = Field(
        default="text-embedding-3-small",
        alias="EMBEDDING_MODEL",
    )

    # ── Qdrant 向量索引（可选）──────────────────────────────
    # rag_use_qdrant=True 时启用 Qdrant 持久化向量索引（切片正文真相仍在
    # document_chunks 表）；连接失败自动降级内存向量存储，不影响功能。
    qdrant_url: str = Field(
        default="http://localhost:6333",
        alias="QDRANT_URL",
    )
    qdrant_collection: str = Field(
        default="hipos_docs",
        alias="QDRANT_COLLECTION",
    )
    rag_use_qdrant: bool = Field(
        default=False,
        alias="RAG_USE_QDRANT",
    )

    # ── RAG Cache ──────────────────────────────────────────
    rag_cache_ttl: int = Field(default=300, alias="RAG_CACHE_TTL")

    # ── LLM API Keys ───────────────────────────────────────
    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    openai_base_url: str = Field(
        default="https://api.openai.com/v1",
        alias="OPENAI_BASE_URL",
    )
    deepseek_api_key: str = Field(default="", alias="DEEPSEEK_API_KEY")
    deepseek_base_url: str = Field(
        default="https://api.deepseek.com",
        alias="DEEPSEEK_BASE_URL",
    )
    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")
    anthropic_base_url: str = Field(
        default="https://api.anthropic.com/v1",
        alias="ANTHROPIC_BASE_URL",
    )
    llm_default_model: str = Field(
        # 全局默认 = DeepSeek V4（思考模式默认开启，开箱即思考；V3 已下线不注册）
        default="deepseek-v4-flash",
        alias="LLM_DEFAULT_MODEL",
    )

    # ── JWT ────────────────────────────────────────────────
    jwt_secret_key: str = Field(
        default="",
        alias="JWT_SECRET_KEY",
    )
    jwt_algorithm: str = Field(default="HS256", alias="JWT_ALGORITHM")
    jwt_expire_minutes: int = Field(default=30, alias="JWT_EXPIRE_MINUTES")

    @model_validator(mode="after")
    def _validate_jwt_secret(self) -> "Settings":
        """拒绝启动：JWT_SECRET_KEY 未设置、过短或仍为公开默认值。

        默认密钥意味着攻击者可伪造任意用户的 access token，必须强制配置。
        """
        insecure_defaults = {"", "change-me-to-a-random-secret"}
        if self.jwt_secret_key in insecure_defaults or len(self.jwt_secret_key) < 32:
            raise ValueError(
                "JWT_SECRET_KEY 未配置或不安全：请在 .env 中设置至少 32 字符的随机密钥"
            )
        return self

    # ── Sentry ─────────────────────────────────────────────
    sentry_dsn: str = Field(default="", alias="SENTRY_DSN")


settings = Settings()
