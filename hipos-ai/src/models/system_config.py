"""SystemConfig ORM —— 系统全局设置，单行 id=1。"""

from sqlalchemy import Boolean, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class SystemConfig(Base):
    """系统全局设置 —— 单行（id=1）key-value 式存储应用级配置。"""

    __tablename__ = "system_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    app_name: Mapped[str | None] = mapped_column(String(128), default="Hipos AI")
    # 全局默认模型 = V4（思考模式默认开启，v4-flash 默认档 / v4-pro 重型档可选）
    default_model: Mapped[str | None] = mapped_column(String(128), default="deepseek-v4-flash")
    max_context_length: Mapped[int | None] = mapped_column(Integer, default=32768)
    stream_enabled: Mapped[bool | None] = mapped_column(Boolean, default=True)
    temperature: Mapped[float | None] = mapped_column(Float, default=0.7)
    rate_limit_per_min: Mapped[int | None] = mapped_column(Integer, default=100)
    guard_injection: Mapped[bool | None] = mapped_column(Boolean, default=True)
    guard_mask: Mapped[bool | None] = mapped_column(Boolean, default=True)
    audit_enabled: Mapped[bool | None] = mapped_column(Boolean, default=True)
    # 会话级成本预算上限（美元）：None/0 = 预算关（不限额不注入不提醒）；
    # >0 时仅会话级 chat/agent 两路径生效（workflow/后台不参与）
    chat_budget_per_session: Mapped[float | None] = mapped_column(Float, default=None)
