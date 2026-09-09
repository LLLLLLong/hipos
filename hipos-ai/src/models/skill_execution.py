"""技能执行记录模型 —— 技能实际激活（chat 注入 / workflow agent 节点）落一条，只写不改。

供「今日执行/累计」统计使用；skill_id/code 冗余存储免 join（技能删除后记录仍可读）。
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class SkillExecution(Base):
    """技能执行事件 —— 单次激活一条不可变记录。"""

    __tablename__ = "skill_executions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    skill_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    source: Mapped[str] = mapped_column(String(16), nullable=False)  # "chat" | "workflow"
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), index=True
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<SkillExecution {self.id} {self.skill_id} {self.source}>"
