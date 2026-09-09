"""AgentConfig ORM 模型 —— Agent 定义 DB 存储。"""

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class AgentConfig(Base):
    """Agent 配置 —— 定义 Agent 的名称、模型、工具、外观等。"""

    __tablename__ = "agent_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    agent_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    icon: Mapped[str | None] = mapped_column(String(8), default="A")
    description: Mapped[str | None] = mapped_column(Text, default="")
    tools = mapped_column(JSON, default=list)          # ["calculator", "json_parser", ...]
    model: Mapped[str | None] = mapped_column(String(64), default="deepseek-v4-flash")
    gradient: Mapped[str | None] = mapped_column(String(64), default="#557fff,#0043ad")
    is_builtin: Mapped[bool | None] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool | None] = mapped_column(Boolean, default=True)
    priority: Mapped[int | None] = mapped_column(Integer, default=1)
    flow_definition = mapped_column(JSON, default=None)  # None=ReAct模式，非None=流程编辑器模式
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=datetime.now
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<AgentConfig {self.agent_id!r}>"
