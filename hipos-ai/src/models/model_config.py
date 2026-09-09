"""模型网关配置 ORM —— 内置模型 + 自定义模型 + 路由策略统一存储。"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, func
from sqlalchemy.dialects.postgresql import JSON, UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class ModelConfig(Base):
    """模型定义 —— 内置 + 用户自定义统一存储。"""

    __tablename__ = "model_configs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    model_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False, default="custom")
    is_builtin: Mapped[bool | None] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool | None] = mapped_column(Boolean, default=True)
    api_base_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # 明文存储：MVP 单用户场景接受；生产需加密（Fernet）
    api_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    context_window: Mapped[int | None] = mapped_column(Integer, default=0)
    pricing: Mapped[str | None] = mapped_column(String(128), default="")
    priority: Mapped[int | None] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=datetime.now
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<ModelConfig {self.model_id!r} ({self.provider})>"


class GatewayConfig(Base):
    """网关路由配置 —— 单行（id=1），key-value 模式。"""

    __tablename__ = "gateway_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    smart_route: Mapped[bool | None] = mapped_column(Boolean, default=True)
    failover: Mapped[bool | None] = mapped_column(Boolean, default=True)
    route_rules = mapped_column(JSON, default=lambda: {
        # 开箱即思考：无显式模型一律 V4（思考模式默认开启，见 deepseek-v4-flash 推理档迁移）
        "simple": "deepseek-v4-flash",
        "default": "deepseek-v4-flash",
        "complex": "deepseek-v4-flash",
    })
    fallback_chain = mapped_column(JSON, default=dict)
    model_pricing = mapped_column(JSON, default=dict)
    latency_threshold_ms: Mapped[int | None] = mapped_column(Integer, default=10000)
    experiment = mapped_column(JSON, default=lambda: {
        "enabled": False,
        "split_ratio": 0.3,
        "experiment_model": "",
        "control_model": "",
    })

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<GatewayConfig smart_route={self.smart_route}>"
