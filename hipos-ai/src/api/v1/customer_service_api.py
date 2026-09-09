"""客服对话 API —— 多轮客服对话（端点层多轮循环 + 工作流单轮处理）。

POST /api/v1/customer-service/chat → 多轮客服对话

架构：对话层做多轮循环（复用 conversations/messages 表 + ConversationRepository），
工作流「客服工单处理」做单轮处理（意图识别 → 槽位判断 → 分流追问/意图路由）。
槽位填充：llm_slot 节点根据对话历史判断缺信息则追问、信息齐则按意图路由各分支。
"""

import json
import logging
import time
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent.workflow_executor import execute_workflow
from src.api.deps import get_current_user
from src.core.guardrails import scan_injection
from src.crud.conversation_repository import ConversationRepository
from src.infra.database import get_db
from src.models.conversation import Conversation
from src.models.user import User
from src.models.workflow import Workflow
from src.schemas.customer_service import CustomerServiceChatRequest
from src.services.workflow_runtime_service import record_execution

router = APIRouter(prefix="/customer-service", tags=["customer-service"])
logger = logging.getLogger(__name__)

_HISTORY_LIMIT = 10  # 参与槽位判断的最近消息条数
_WORKFLOW_NAME = "客服工单处理"
_TITLE_MAX_LEN = 30  # 自动标题截断长度


def _serialize_history(messages: list[Any]) -> str:
    """将历史消息序列化为 JSON 字符串，作为工作流 history 入参。"""
    return json.dumps(
        [{"role": m.role, "content": m.content or ""} for m in messages],
        ensure_ascii=False,
    )


async def _load_workflow(db: AsyncSession) -> Workflow:
    """按名称查「客服工单处理」工作流。"""
    wf = (
        (
            await db.execute(
                select(Workflow).where(
                    Workflow.name == _WORKFLOW_NAME, Workflow.is_active.is_(True)
                )
            )
        )
        .scalars()
        .first()
    )
    if not wf:
        raise HTTPException(status_code=500, detail="客服工作流未配置")
    if not wf.flow_definition:
        raise HTTPException(status_code=500, detail="客服工作流定义为空")
    return wf


@router.post("/chat")
async def customer_service_chat(
    data: CustomerServiceChatRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """POST /api/v1/customer-service/chat — 多轮客服对话。

    无 conversation_id 时新建对话；否则加载已有对话（校验所有权）。
    读最近 N 条历史消息作为 history 入参，执行「客服工单处理」工作流，
    将用户消息与 AI 回复持久化后返回回复文本。
    """
    # 注入防护：客服消息直入工作流 LLM 节点（工作流内部不做 guardrails），
    # 与 chat 模块一致，入口对消息做注入检测，命中即 400
    scan = scan_injection(data.message)
    if not scan.passed:
        raise HTTPException(status_code=400, detail=scan.message)

    repo = ConversationRepository(db)

    # 1. 新建或加载对话；读最近 N 条历史消息
    conv_id: uuid.UUID | None = None
    is_new = False
    if data.conversation_id:
        conversation = await repo.get_by_id(data.conversation_id)
        if not conversation:
            raise HTTPException(status_code=404, detail="对话不存在")
        if conversation.user_id != user.id:
            raise HTTPException(status_code=403, detail="无权操作")
        conv_id = conversation.id
        # get_by_id 已 selectinload 预加载 messages，这里不再触发懒加载
        history_msgs = [m for m in (conversation.messages or []) if not m.is_deleted][
            -_HISTORY_LIMIT:
        ]
    else:
        conversation = Conversation(user_id=user.id, title="新对话")
        db.add(conversation)
        await db.flush()
        conv_id = conversation.id
        await db.commit()  # 立即提交释放写锁，避免阻塞工作流内部写库
        is_new = True
        history_msgs = []

    # 2. 序列化历史消息为 history JSON
    history_json = _serialize_history(history_msgs)

    # 3. 查工作流并执行（单轮处理）
    wf = await _load_workflow(db)
    # 客服单轮流同样落执行记录——预生成 id 归属单次 usage 成本（此前客服流
    # 无 usage 归属、成本完全隐身）；失败路径也留痕（status=error），不改变对外 500。
    execution_id = uuid.uuid4()
    started = time.monotonic()
    raise_detail: str | None = None
    try:
        inputs = {
            "text": data.message,
            "order_no": "",
            "history": history_json,
        }
        if data.idempotency_key:
            inputs["idempotency_key"] = data.idempotency_key
        result = await execute_workflow(
            wf.flow_definition,
            inputs=inputs,
            usage_ctx={"endpoint": f"/workflow/run/{wf.id}", "user_id": user.id},
            workflow_execution_id=execution_id,
            workflow_id=wf.id,
        )  # 流程归属：connector 授权闸按此查 grant
    except Exception:
        logger.exception("客服工作流执行失败 workflow=%s", wf.id)
        result = {"output": "", "steps": [], "error": "客服工作流执行失败，请稍后重试"}
        raise_detail = "客服工作流执行失败，请稍后重试"
    if not raise_detail and result.get("error"):
        # 流程返回 error（已脱敏文案）——执行留痕原 error，对外仍固定 500 文案不泄露细节
        raise_detail = "客服工作流执行失败"
    # awaiting：客服流遇人工断点同样落 awaiting 态 + resume_state（供执行历史续跑），
    # 同步聊天无弹层，回话给固定提示，由人工在执行历史中审批续跑
    _awaiting = result.get("status") == "awaiting"
    _output = result.get("output", "")
    if _output is not None and not isinstance(_output, str):
        _output = json.dumps(_output, ensure_ascii=False)
    await record_execution(
        workflow_id=wf.id,
        user_id=user.id,
        source_type="customer_service",
        status="awaiting" if _awaiting else ("error" if result.get("error") else "success"),
        inputs=inputs,
        output=_output,
        steps=result.get("steps", []),
        duration_ms=int((time.monotonic() - started) * 1000),
        error=result.get("error"),
        execution_id=execution_id,
        resume_state=result.get("checkpoint") if _awaiting else None,
        pending_info=result.get("awaiting_node") if _awaiting else None,
    )
    if raise_detail:
        raise HTTPException(status_code=500, detail=raise_detail)

    reply = result.get("output", "") or ""
    if not isinstance(reply, str):
        reply = json.dumps(reply, ensure_ascii=False)
    if _awaiting:
        reply = reply or "该流程已挂起等待人工审批处理，请稍后在执行历史中跟进"

    # 4. 持久化用户消息 + AI 回复，更新 message_count/last_message_at
    # 归属列（model/agent）故意不传：workflow 执行可跨多 LLM 节点产出，单模型归属不成立
    # → 保持 NULL；质量聚合按维度下钻时该消息归 "未知"（诚实不编造，见 Message.model 注释）
    await repo.add_message_pair(conv_id, data.message, reply)
    if is_new:
        title = data.message[:_TITLE_MAX_LEN]
        await repo.update_title(
            conv_id,
            title + ("..." if len(data.message) > _TITLE_MAX_LEN else ""),
        )
    await db.commit()

    return {"conversation_id": str(conv_id), "reply": reply}
