"""Agent API —— ReAct Agent + 多 Agent 协作。

POST /api/v1/agent/run        → 单 Agent 任务（需认证）
POST /api/v1/agent/supervisor → 多 Agent 协作（需认证）
GET  /api/v1/agent/tools      → 当前用户有权使用的工具列表（可选认证）

认证走 deps.get_current_user 全链（JWT Cookie / Bearer / API Key / Agent SA），
与全站统一；工具调用受限于委托用户的 RBAC 范围。

嵌入方 agent run 面收口：/run·/supervisor（执行面）挂 require_scope("agent","write")，
嵌入方（API Key/SA）须声明 agent:write scope 才可执行（同 chat 面收口先例）；
JWT 站内用户短路放行（访问权由登录身份决定）。/tools 仅列元数据保持只读可选认证。

权限委派 —— Agent 工具调用受限于委托用户的 RBAC 范围；
工具级权限控制 —— 每个工具可声明所需权限，Agent 运行前过滤。
"""

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent.connector_tools import register_connector_action_tools
from src.agent.permissions import (
    BUILTIN_TOOL_PERMISSIONS,
    ToolPermissionValidator,
    build_tool_policy,
)
from src.agent.react_agent import ReActAgent
from src.agent.registry import registry
from src.agent.supervisor import SupervisorAgent
from src.agent.tools import register_builtin_tools
from src.api.deps import (
    get_optional_user,
    get_user_roles,
    require_scope,
    subject_capability,
)
from src.core.guardrails import scan_injection
from src.gateway.enhanced import EnhancedGateway, make_llm_call
from src.gateway.smart_router import resolve_default_model
from src.infra.database import get_db
from src.models.user import User
from src.schemas.agent import AgentRunRequest, AgentRunResponse

router = APIRouter(prefix="/agent", tags=["agent"])
logger = logging.getLogger(__name__)
register_builtin_tools()
# 连接器动作工具注册进 /agent/run 可用池（可见/可用性由权限过滤控制）
register_connector_action_tools()


def _check_injection(text: str, field: str) -> None:
    """入口注入检测：任务描述/系统提示词直入 LLM（ReAct 内部无 guard），命中即 400。

    与 chat / customer-service / workflow 的入口扫描模式保持一致。
    """
    scan = scan_injection(text)
    if not scan.passed:
        logger.warning("agent %s 被拦截: %s", field, scan.message)
        raise HTTPException(status_code=400, detail=scan.message)


@router.post("/run")
async def agent_run(
    request: AgentRunRequest,
    raw: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_scope("agent", "write")),
) -> AgentRunResponse:
    """运行单 Agent 任务 —— 权限受限于当前主体 capability。

    默认模型取 DB route_rules.default（无显式模型时）；注入 EnhancedGateway
    llm_call，agent 每次 LLM 调用出口统一写 token_usage（endpoint=/agent/api）。
    工具集按认证时推导的 capability（JWT 角色码 / 凭证声明）过滤，非 JWT 依声明集。
    """
    try:
        _check_injection(request.input, "input")
        _check_injection(request.system_prompt, "system_prompt")

        model = request.model or await resolve_default_model(db)
        validator, restricted = build_tool_policy(subject_capability(raw, user))
        gateway = EnhancedGateway(db=db, endpoint="/agent/api", user_id=user.id)

        async def _llm_call(
            messages: list[dict[str, Any]], **kw: Any
        ) -> dict[str, Any]:
            """转发到请求会话绑定的增强网关（自带重试/降级/熔断/DB 自定义模型）。"""
            return await gateway.generate(messages=messages, **kw)

        agent = ReActAgent(
            model=model, allowed_tools=restricted, llm_call=_llm_call,
            # /agent/run 工具激活归 source=agent
            tool_logging={"source": "agent", "user_id": user.id},
        )

        output, iterations, trace = await agent.run(
            user_input=request.input,
            system_prompt=request.system_prompt,
            tool_validator=validator,
        )

        return AgentRunResponse(
            output=output,
            model=request.model or model,
            iterations=iterations,
            trace=trace,
        )
    except Exception as exc:
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(status_code=500, detail="执行失败") from exc


@router.post("/supervisor")
async def agent_supervisor(
    request: AgentRunRequest,
    raw: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_scope("agent", "write")),
) -> dict[str, Any]:
    """多 Agent 协作 —— Supervisor 拆解任务，并行执行。

    仅扫描 input：system_prompt 在 Supervisor 路径被忽略（run 只收 user_input）。
    子 Agent 经 make_llm_call 每次调用独立会话 + EnhancedGateway 出口记账
    （子任务并发，共享请求会话不安全）。工具受限集同 agent_run（按 capability）。
    """
    try:
        _check_injection(request.input, "input")

        model = request.model or await resolve_default_model(db)
        _, restricted = build_tool_policy(subject_capability(raw, user))
        sup = SupervisorAgent(
            model=model,
            allowed_tools=restricted,
            llm_call=make_llm_call(endpoint="/agent/supervisor", user_id=user.id),
        )
        result = await sup.run(request.input)
        return result
    except Exception as exc:
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(status_code=500, detail="执行失败") from exc


@router.get("/tools")
async def list_tools(raw: Request,
                     user: User | None = Depends(get_optional_user)) -> dict[str, Any]:
    """返回当前主体有权使用的工具列表。

    未认证返回全量工具元数据（名称/描述，无执行权限）；认证主体按 capability
    （JWT 角色码 / 凭证声明）标记可用性，role 字段仅呈现角色名（SA 为空）。
    """
    tools = [
        {"name": t["function"]["name"], "description": t["function"]["description"]}
        for t in registry.list_schemas()
    ]
    if user is None:
        return {
            "tools": [{**t, "available": False, "reason": "需要登录"} for t in tools],
            "authenticated": False,
        }

    roles = get_user_roles(user)
    allowed = ToolPermissionValidator(capability=subject_capability(raw, user)).filter_tool_names(
        BUILTIN_TOOL_PERMISSIONS
    )
    return {
        "tools": [{**t, "available": t["name"] in allowed} for t in tools],
        "authenticated": True,
        "role": roles,
    }
