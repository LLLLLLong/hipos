"""连接器模型 —— 外部系统集成配置 + 调用记录 + 流程动作授权。

同步调用落库、异步回调更新状态；ConnectorCall 带 workflow/execution 归因
（写/破坏性动作未获授权被拒时以 denied 状态留痕，供对账后补授权重放）。
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class Connector(Base):
    """连接器配置 —— 定义外部系统的接入方式、认证与字段映射。"""

    __tablename__ = "connectors"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, default="")
    type: Mapped[str | None] = mapped_column(String(16), default="webhook")
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    auth_type: Mapped[str | None] = mapped_column(String(16), default="none")
    auth_config = mapped_column(JSON, default=dict)
    field_map = mapped_column(JSON, default=dict)
    is_active: Mapped[bool | None] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=datetime.now
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<Connector {self.name!r}>"


class ConnectorAction(Base):
    """连接器业务动作 —— 语义化封装一个外部调用（方法+路径+入参契约+危险分级）。

    供模型/工作流按业务语义调用，而非裸拼 REST。危险分级 read|write|destructive。
    """

    __tablename__ = "connector_actions"
    __table_args__ = (CheckConstraint("danger IN ('read', 'write', 'destructive')", name="danger"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    connector_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("connectors.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, default="")
    method: Mapped[str | None] = mapped_column(String(8), default="POST")
    path: Mapped[str | None] = mapped_column(String(512), default="")
    params_schema = mapped_column(JSON, default=list)
    danger: Mapped[str | None] = mapped_column(String(16), default="read")
    idempotent: Mapped[bool | None] = mapped_column(Boolean, default=False)
    output_fields = mapped_column(JSON, nullable=True)
    is_active: Mapped[bool | None] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), index=True
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<ConnectorAction {self.code!r}>"


class ConnectorCall(Base):
    """连接器调用记录 —— 同步调用落一条；异步先落 pending，回调后更新状态。"""

    __tablename__ = "connector_calls"
    __table_args__ = (
        # 并发 exactly-once：同 (连接器, 动作, 幂等键) 仅允一条 success——去重守卫是
        # check-then-act，此部分唯一索引兜底并发双写（败者 IntegrityError 后回查胜者重放）。
        # 失败/待回调记录不入唯一（失败要能重试）；PG-only 部分唯一索引带 WHERE。
        Index(
            "uq_connector_calls_success_idemkey",
            "connector_id",
            "action_code",
            "idempotency_key",
            unique=True,
            postgresql_where=text("status = 'success' AND idempotency_key IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    connector_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("connectors.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workflow_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("work_flows.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    execution_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workflow_executions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # success / failed / pending / denied（写/破坏性动作未获流程授权被拒——非外呼失败，
    # 不可走失败重试 /retry；需补授权后经 /denied-replay 重放）
    status: Mapped[str | None] = mapped_column(String(16), default="success")
    request_payload = mapped_column(JSON, default=dict)
    response_payload = mapped_column(JSON, nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, default=0)
    # 异步回调验证令牌
    callback_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 关联工单号（回调成功后回写工单状态）
    ticket_no: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # 动作调用溯源：记录所用动作；动作删除后 id 置 NULL，code 仍保留供历史可读
    action_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("connector_actions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    action_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 出站幂等键：幂等动作执行前确定性生成/重放复用；去重靠"查既有成功记录"+
    # 上方 success 行部分唯一索引（可空非唯一列，唯一只在 success 子集上成立）
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), index=True
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<ConnectorCall {self.id} {self.status}>"


class ConnectorActionGrant(Base):
    """流程动作预授权 ——(workflow_id, connector_id, action_code) 放行记录。

    默认只读：connector 动作 danger ∈ {write, destructive} 在真实外呼前须命中本表
    grant 且 max_danger 覆盖动作 danger（write 上限放行 write，destructive 需 grant
    同为 destructive）。workflow 维度授权统一覆盖有主体（manual/webhook/customer_service）
    与无主体（schedule/status_change）全部触发面；动作删除不级联（action_code 语义键保留）。
    """

    __tablename__ = "connector_action_grants"
    __table_args__ = (
        CheckConstraint("max_danger IN ('read', 'write', 'destructive')", name="max_danger"),
        UniqueConstraint(
            "workflow_id",
            "connector_id",
            "action_code",
            name="uq_connector_action_grants_wf_conn_act",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workflow_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("work_flows.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    connector_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("connectors.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # 动作语义 code（全局唯一）；不挂 action_id FK——动作删除后授权记录保留语义可读
    action_code: Mapped[str] = mapped_column(String(64), nullable=False)
    # 授权危险级上限：read < write < destructive（仅 ≥ 动作 danger 才放行）
    max_danger: Mapped[str] = mapped_column(String(16), nullable=False, default="write")
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), index=True
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<ConnectorActionGrant wf={self.workflow_id} act={self.action_code}>"
