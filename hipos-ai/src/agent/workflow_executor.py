"""Agent 工作流执行器 —— 流程编辑器运行时。

DAG 拓扑执行：节点按边拓扑顺序执行，扇出并发、汇合等待、switch 分支路由。
节点用 outputs 数组声明输出、inputs 数组声明显式输入（渐进式严格：未声明则回退全局）。
每节点输出写入共享 context，下游用 {{变量}} 引用；容器节点（parallel/loop）调度子图。
"""

import ast
import asyncio
import hashlib
import inspect
import json
import logging
import re
import uuid
from typing import Any

from sqlalchemy.exc import IntegrityError

from src.agent.connector_tools import register_connector_action_tools
from src.agent.registry import registry
from src.agent.tools import register_builtin_tools
from src.core.net import validate_url as _validate_url
from src.gateway.enhanced import EnhancedGateway
from src.gateway.smart_router import resolve_default_model
from src.infra.database import AsyncSessionLocal

logger = logging.getLogger(__name__)

register_builtin_tools()
# 连接器动作工具注册进全局工具池 —— workflow 画布 agent 节点工具下拉
#（/agent/tools 动态渲染）与 /agent/run 可见性由权限过滤统一控制（见 permissions）
register_connector_action_tools()

# 资源硬上限：并行扇出最多 8 个节点；单流程节点总执行次数上限 1000（防嵌套 loop 爆炸）
_MAX_PARALLEL_NODES = 8
_MAX_NODE_EXECUTIONS = 1000

# 写/破坏性动作缺流程授权时的统一对外文案（不透内部细节，含堆栈走 logger）
_ACTION_DENIED_TEXT = "写/破坏性动作未获流程授权，已拒绝执行"
# 危险等级强度序：grant.max_danger 须 >= 动作 danger 才放行（read < write < destructive）
_DANGER_LEVEL = {"read": 0, "write": 1, "destructive": 2}


def _danger_covered(grant_max: str | None, danger: str) -> bool:
    """授权危险级上限是否覆盖动作分级。"""
    return _DANGER_LEVEL.get(grant_max or "read", 0) >= _DANGER_LEVEL.get(danger or "read", 0)


class _WorkflowBudgetError(Exception):
    """流程节点执行次数超出硬上限。"""


class _UnsupportedAwaitingError(Exception):
    """并行/循环容器内不允许出现 awaiting 断点，中断并报固定文案。"""


_UNSUPPORTED_AWAIT_MSG = "并行/循环容器内暂不支持人工审批节点，流程已中止"


def _sanitize_json_value(value: Any) -> Any:
    """checkpoint 值 JSON 净化：可序列化原样保留，否则 str() 兜底（防 resume_state 落库失败）。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    try:
        json.dumps(value, ensure_ascii=False)
        return value
    except (TypeError, ValueError):
        return str(value)


def _awaiting_meta(step: dict[str, Any]) -> dict[str, Any]:
    """提取 awaiting step 的挂起元数据：前端审批弹层 + 落 pending_info 均用此形状。

    kind 区分挂起来源：node=画布 awaiting 断点；connector_action=连接器动作运行时
    缺授权挂起待审。后者额外透传连接器/动作字段，供 resume 分流补授权放行或落拒绝。
    """
    meta = {
        "kind": step.get("kind", "node"),
        "node_id": step.get("node_id", ""),
        "mode": step.get("mode", "approval"),
        "prompt": step.get("prompt", ""),
        "ref": step.get("ref", ""),
        "outputs": step.get("outputs", []),
        "label": step.get("label", ""),
    }
    for key in (
        "connector_id",
        "connector_name",
        "action_id",
        "action_code",
        "danger",
        "request_body",
        "idempotency_key",
        "callback_id",
        "callback_url",
        "expires_at",
    ):
        if key in step:
            meta[key] = step[key]
    return meta


def _awaiting_step(
    node_id: str, data: dict[str, Any], context: dict[str, Any]
) -> dict[str, Any]:
    """构建 awaiting 节点挂起 step：不执行任何逻辑，携带断点元数据供 checkpoint/前端。"""
    mode = data.get("mode") if data.get("mode") in ("approval", "input") else "approval"
    label = str(data.get("label") or ("人工审批" if mode == "approval" else "人工输入"))
    ref = (str(data.get("ref") or "").strip() or "").strip()
    prompt = _render(str(data.get("prompt") or ""), context).strip()
    outs = data.get("outputs")
    outs = [dict(o) for o in outs if isinstance(o, dict)] if isinstance(outs, list) else []
    return {
        "node_id": node_id,
        "type": "awaiting",
        "status": "awaiting",
        "mode": mode,
        "prompt": prompt,
        "ref": ref,
        "outputs": outs,
        "label": label,
        "result": "",
    }


def _connector_pending_step(
    node_id: str,
    *,
    connector_id: str,
    connector_name: str,
    action_code: str,
    action_id: str,
    danger: str,
    request_body: dict[str, Any],
    idempotency_key: str | None,
) -> dict[str, Any]:
    """连接器动作授权待审挂起 step：值守流程动作缺授权由闸转挂起（不落 denied 不外呼）。

    type 保持 connector（下游/历史语义不变）；status=awaiting 使主循环停步序列化 checkpoint；
    kind=connector_action 供 resume 分流（approve 补授权重跑放行，reject 落 denied 中止）。
    """
    return {
        "node_id": node_id,
        "type": "connector",
        "status": "awaiting",
        "kind": "connector_action",
        "mode": "approval",
        "label": f"连接器动作授权：{connector_name} / {action_code}",
        "prompt": f"连接器「{connector_name}」动作 {action_code}（{danger}）请求授权执行",
        "ref": "",
        "outputs": [],
        "connector_id": connector_id,
        "connector_name": connector_name,
        "action_id": action_id,
        "action_code": action_code,
        "danger": danger,
        "request_body": request_body,
        "idempotency_key": idempotency_key,
        "result": "",
    }


def _mark_awaiting_decision(
    steps: list[dict[str, Any]], node_id: str, decision: str, injected: dict[str, Any]
) -> None:
    """续跑时在 steps 时间线上回写 awaiting step 的人工决策，供同一执行审计追溯。

    按 status=awaiting 匹配而非 type（node 断点与连接器动作授权 step 同属挂起态），
    使 node 型与 connector_action 型审批后时间线一致标记 ✓/✗。
    """
    for s in reversed(steps):
        if s.get("node_id") == node_id and s.get("status") == "awaiting":
            s["decision"] = {"decision": decision, "inputs": injected}
            return


def _build_checkpoint(
    *,
    context: dict[str, Any],
    visited: set[str],
    completion: dict[str, str],
    completion_order: list[str],
    steps: list[dict[str, Any]],
    indegree: dict[str, int],
    budget: dict[str, int],
    final_output: str,
    pending: dict[str, Any],
) -> dict[str, Any]:
    """序列化挂起现场为续跑 checkpoint（JSON 安全，供 resume 作种子重新播种）。"""
    return {
        "context": {k: _sanitize_json_value(v) for k, v in context.items()},
        "visited": sorted(visited),
        "steps": list(steps),
        "completion": dict(completion),
        "completion_order": list(completion_order),
        "indegree": {str(k): int(v) for k, v in indegree.items()},
        "budget_count": int(budget["count"]),
        "final_output": final_output,
        "pending": pending,
    }


async def execute_workflow(
    workflow: dict[str, Any],
    inputs: dict[str, str] | None = None,
    *,
    usage_ctx: dict[str, Any] | None = None,
    workflow_execution_id: uuid.UUID | None = None,
    retrieval_subject: Any = None,
    workflow_id: uuid.UUID | None = None,
    seed: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """执行工作流。兼容旧 JSON 格式（mode + tool 节点）和新流程编辑器格式。

    seed 为 awaiting 人工断点续跑种子（checkpoint + decision/inputs），提供时
    视为一次"续跑"——恢复挂起现场，注入人工值后继续推进 awaiting 下游。awaiting 节点
    触发挂起时返回 {"status":"awaiting","awaiting_node","checkpoint",...}。

    Args:
        workflow: 流程定义。
        inputs: 流程入参（键对应开始节点的输入变量名）。
        usage_ctx: usage 出口记账上下文 {"endpoint": str, "user_id": ...}；
            提供时节点 LLM/agent 调用的 EnhancedGateway 出口以该 endpoint 写
            token_usage（如 agent-monitor 按 /agent/run/{agent_id} 归属）。
        workflow_execution_id: 单次执行成本归属——manual/webhook/定时/客服 run
            预生成 execution id 传入，流内节点网关出口按该 id 记 token_usage，
            供执行完成后聚合 cost/tokens 回写 WorkflowExecution。None（agent-monitor
            flow 等无执行日志路径）按 endpoint 归属，不写该列。
        retrieval_subject: 检索边界运行主体。外部主体（API Key/Agent SA）触发的
            流程，knowledge 节点在其上叠加授权集合约束（显式越权→空）；None/站内
            （现有 jwt 触发链）→ 现状全量，零回归；connector/webhook 触发亦复用此通道。
        workflow_id: 流程归属——connector 节点动作授权闸按该 workflow 查 grant
            （写/破坏性动作真实外呼前须有流程预授权）；None（裸/测试/agent flow 等
            无 Workflow 行路径）→ 闸跳过，零回归。
        seed: awaiting 续跑种子（checkpoint + decision/inputs），None=首次运行。

    Returns:
        {"output": "...", "steps": [...], "error": "..."}；awaiting 挂起时为
        {"status": "awaiting", "steps", "awaiting_node", "checkpoint"}。
    """
    # 兼容旧格式（仅工具节点，无 LLM/agent 记账场景）
    if "mode" in workflow:
        return await _execute_legacy(workflow)
    return await _execute_flow(
        workflow, inputs, usage_ctx, workflow_execution_id, retrieval_subject, workflow_id, seed
    )


# ═══════════════════════════════════════════════════════════
#  旧格式兼容（tool 节点 + mode=linear/parallel）
# ═══════════════════════════════════════════════════════════


async def _execute_legacy(workflow: dict[str, Any]) -> dict[str, Any]:
    """执行旧 JSON 格式工作流（tool 节点 + mode=linear/parallel）。

    与流程编辑器格式兼容：按边拓扑序串行执行工具节点，上一节点输出作为
    下一节点上下文（previous_output 逐节点传递）。
    """
    nodes = workflow.get("nodes", [])
    edges = workflow.get("edges", [])

    if not nodes:
        return {"output": "", "steps": [], "error": "工作流无节点"}

    node_map = {n["id"]: n for n in nodes}
    indegree = {n["id"]: 0 for n in nodes}
    for e in edges:
        tgt = e.get("target", "")
        if tgt in indegree:
            indegree[tgt] += 1

    queue = [nid for nid, d in indegree.items() if d == 0]
    order = list(queue)

    while queue:
        current = queue.pop(0)
        for e in edges:
            if e.get("source") == current:
                tgt = e["target"]
                indegree[tgt] -= 1
                if indegree[tgt] == 0:
                    order.append(tgt)
                    queue.append(tgt)

    steps: list[dict[str, Any]] = []
    previous_output = ""

    # mode=parallel 原实现全量并发、忽略已计算的拓扑依赖，改为与 linear 一致按拓扑序执行
    for node_id in order:
        if node_id not in node_map:
            continue
        node = node_map[node_id]
        nid, result, error = await _execute_tool_node(node, previous_output)
        steps.append(
            {
                "node_id": nid,
                "tool": node.get("tool", "?"),
                "status": "error" if error else "ok",
                "result": result,
                "error": error,
            }
        )
        if not error and result:
            previous_output = result

    return {"output": previous_output, "steps": steps}


async def _execute_tool_node(node: dict[str, Any], context: str) -> tuple[str, str, str]:
    """执行工具节点 —— 旧格式兼容。"""
    params = node.get("params", {}) or {}
    if isinstance(params, str):
        try:
            params = json.loads(params) if params.strip() else {}
        except json.JSONDecodeError:
            params = {}
    tool = registry.get(node.get("tool", ""))
    if not tool:
        return node.get("id", "?"), "", f"工具 '{node.get('tool', '')}' 不存在"
    try:
        result = tool.func(**params) if params else tool.func()
        # 兼容 async 工具（如 knowledge_search）：同步调用返回协程时 await
        if inspect.isawaitable(result):
            result = await result
        return node.get("id", "?"), str(result), ""
    except Exception:
        logger.exception("工具节点执行失败: node=%s", node.get("id", "?"))
        return node.get("id", "?"), "", "工具执行失败"


# ═══════════════════════════════════════════════════════════
#  流程编辑器格式（DAG 拓扑 + 容器子图）
# ═══════════════════════════════════════════════════════════


async def _execute_flow(
    workflow: dict[str, Any],
    inputs: dict[str, str] | None = None,
    usage_ctx: dict[str, Any] | None = None,
    workflow_execution_id: uuid.UUID | None = None,
    retrieval_subject: Any = None,
    workflow_id: uuid.UUID | None = None,
    seed: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """执行流程编辑器格式的工作流（DAG 扇出并发）。

    支持扇出并行：一个节点连多条出边 → 下游节点并发执行。
    支持汇合：多个节点连同一个下游 → 下游等所有上游完成后再执行。
    支持 switch：只激活匹配分支的边，其余分支跳过。
    awaiting 人工断点：主拓扑节点执行到 awaiting 时挂起，返回 status=awaiting +
    checkpoint 现场；seed 提供时视为续跑——恢复现场、注入人工值后激活 awaiting 出边继续。
    容器内 awaiting 不支持，抛 _UnsupportedAwaitingError 中断报错。

    Args:
        workflow: 流程定义。
        inputs: 流程入参，写入 context 供节点 {{变量}} 引用。
        usage_ctx: usage 出口记账上下文 {"endpoint": str, "user_id": ...}；
            提供时播种进 context，flow 内 LLM/agent 节点网关按该 endpoint 写
            token_usage；缺省不记账。
        workflow_execution_id: 单次执行归属——播种进 context，节点网关出口按
            该 id 记 token_usage（None 则只按 endpoint 归属）。
        retrieval_subject: 检索边界运行主体，播种进 context 供 knowledge 节点
            叠加授权集合约束；None=站内全量。
        seed: awaiting 续跑种子（checkpoint + decision/inputs 覆盖），None=首次运行。

    Returns:
        {"output": "...", "steps": [...]}；awaiting 挂起时为
        {"status": "awaiting", "output", "steps", "awaiting_node", "checkpoint"}。
    """
    nodes = workflow.get("nodes", [])
    edges = workflow.get("edges", [])

    if not nodes:
        return {"output": "", "steps": [], "error": "工作流无节点"}

    node_map = {n["id"]: n for n in nodes}

    # 容器映射：parentId → 子节点 id 列表
    containers: dict[str, list[str]] = {}
    child_of: dict[str, str] = {}  # 子节点 → 容器 id
    for n in nodes:
        pid = n.get("parentId")
        if pid and pid in node_map:
            containers.setdefault(pid, []).append(n["id"])
            child_of[n["id"]] = pid

    # 构建邻接表 + 入度（只计算「容器」和「非容器子节点」的边）
    # 容器子节点不参与边拓扑，由容器统一调度
    out_edges: dict[str, list[dict[str, Any]]] = {nid: [] for nid in node_map}
    in_edges: dict[str, list[dict[str, Any]]] = {nid: [] for nid in node_map}
    for e in edges:
        src, tgt = e.get("source", ""), e.get("target", "")
        if src in out_edges and tgt in node_map:
            out_edges[src].append(e)
            in_edges[tgt].append(e)

    # 状态播种：首次运行（fresh）走 else 从零初始化；awaiting 续跑（seed）恢复现场。
    # 闭包 run_one/并发层会读写这些状态，故先统一声明类型，两支路各自纯赋值
    context: dict[str, Any]
    visited: set[str]
    steps: list[dict[str, Any]]
    completion: dict[str, str]
    completion_order: list[str]
    indegree: dict[str, int]
    budget: dict[str, int]
    resume_pending: dict[str, Any]
    if seed is not None:
        context = dict(seed.get("context") or {})
        visited = set(seed.get("visited") or [])
        steps = list(seed.get("steps") or [])
        # 完成记录：nid → result，用于计算节点执行时 _last 的「直接上游最后结果」
        completion = dict(seed.get("completion") or {})
        completion_order = list(seed.get("completion_order") or [])
        indegree = {str(k): int(v) for k, v in (seed.get("indegree") or {}).items()}
        final_output = str(seed.get("final_output") or "")
        # 单流程节点总执行次数上限（防嵌套 loop 乘积爆炸），续跑承接已消耗额度
        budget = {"count": int(seed.get("budget_count") or 0), "max": _MAX_NODE_EXECUTIONS}
        resume_pending = dict(seed.get("pending") or {})
    else:
        # 初始化 context：流程入参 + 输入节点声明的输入变量（不覆盖已存在的入参）
        # 值类型为混合（str/int/并行结果 dict），用 Any 表达真实语义
        context = dict(inputs or {})
        # usage 出口记账：usage_ctx 提供时把 endpoint/user 播种进 context，节点网关据此写
        # token_usage（如 agent-monitor 按 /agent/run/{agent_id} 归属 flow 内 LLM/agent 调用）；
        # 缺省不设键 → 节点网关 endpoint 为空不记账。带 workflow_execution_id 的 run
        # 另播种 _usage_execution_id，网关出口按单次执行归属（与 endpoint 并列维度）
        if usage_ctx:
            context["_usage_endpoint"] = usage_ctx.get("endpoint") or ""
            context["_usage_user_id"] = usage_ctx.get("user_id")
            # 值守源（manual run，HITL）播键——动作缺授权转挂起待审而非即拒；
            # 无人值守面（触发/定时/webhook，run_and_record 不传 hitl）不播，保持立即拒绝。
            if usage_ctx.get("hitl"):
                context["_usage_hitl"] = True
        if workflow_execution_id:
            context["_usage_execution_id"] = workflow_execution_id
        if workflow_id:
            # 流程归属播种：connector 节点授权闸按 _usage_workflow_id 查流程 grant
            context["_usage_workflow_id"] = workflow_id
        if retrieval_subject is not None:
            context["_retrieval_subject"] = retrieval_subject
        for n in nodes:
            if n.get("data", {}).get("nodeType") in ("start", "input"):
                raw_inputs = n.get("data", {}).get("inputs")
                if isinstance(raw_inputs, str):
                    # 旧格式：每行一个变量名，空串占位
                    for var in raw_inputs.splitlines():
                        var = var.strip()
                        if var and var not in context:
                            context[var] = ""
                elif isinstance(raw_inputs, list):
                    # 新格式：{ name, type, default }，默认值按类型转换后作为初始值
                    for item in raw_inputs:
                        if not isinstance(item, dict):
                            continue
                        name = (item.get("name") or "").strip()
                        if name and name not in context:
                            context[name] = _coerce(
                                item.get("default", ""), item.get("type", "string")
                            )

        # 入度：只统计非容器子节点（容器子节点由容器内部处理）
        indegree = {}
        for nid in node_map:
            if nid in child_of:
                continue  # 容器子节点不入拓扑
            indegree[nid] = len(in_edges[nid])

        steps = []
        visited = set()
        final_output = ""
        # 完成记录：nid → result，用于计算节点执行时 _last 的「直接上游最后结果」
        completion = {}
        completion_order = []
        budget = {"count": 0, "max": _MAX_NODE_EXECUTIONS}
        resume_pending = {}

    async def run_one(nid: str) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
        """执行一个节点，返回 (nid, step, 激活的出边列表)。"""
        budget["count"] += 1
        if budget["count"] > budget["max"]:
            raise _WorkflowBudgetError
        node = node_map[nid]
        data = node.get("data", {})
        ntype = data.get("nodeType", "")

        # 容器节点：并发执行其所有子节点，全部完成后才返回
        if ntype == "parallel" and nid in containers:
            child_ids = containers[nid]
            child_steps = await asyncio.gather(*[_gated(cid) for cid in child_ids])
            combined = "\n".join(
                str(s[1].get("result", "")) for s in child_steps if s[1].get("status") == "ok"
            )
            # 结构化结果：子节点首个输出名（或 node_id）→ result，供下游 {{results.分支}} 取用
            results_map: dict[str, Any] = {}
            for cid, s in zip(child_ids, child_steps, strict=False):
                cdata = node_map[cid].get("data", {})
                outs = cdata.get("outputs")
                if isinstance(outs, list) and outs and isinstance(outs[0], dict):
                    key = (outs[0].get("name") or "").strip() or cid
                else:
                    key = (cdata.get("output_key") or "").strip() or cid
                results_map[key] = s[1].get("result", "")
            step = {
                "node_id": nid,
                "type": "parallel",
                "status": "ok",
                "result": combined,
                "outputs": {"results": results_map},
                "child_count": len(child_ids),
                "child_steps": [s[1] for s in child_steps],
            }
            # 结构化结果写入 context，下游用 {{并行输出名.分支}} 取用
            out_key = (data.get("output_key") or "parallel_results").strip()
            if out_key:
                context[out_key] = results_map
            # 容器也记录 completion，供下游 _last 取直接上游结果
            completion[nid] = str(combined)
            completion_order.append(nid)
        # 循环容器节点：串行迭代执行其所有子节点（foreach 遍历 / count 固定次数）
        elif ntype == "loop" and nid in containers:
            child_ids = containers[nid]
            mode = data.get("mode", "foreach")
            try:
                max_iter = int(data.get("max_iterations") or 100)
            except (TypeError, ValueError):
                max_iter = 100

            # 确定迭代值列表（受 max_iterations 安全上限截断）
            if mode == "count":
                try:
                    count = int(data.get("count") or 5)
                except (TypeError, ValueError):
                    count = 0
                iter_values = [str(i) for i in range(min(count, max_iter))]
            else:  # foreach
                local = _build_local_inputs(data, context)
                raw = (data.get("array_var") or "").strip()
                arr = local.get(raw) if raw else None
                if not isinstance(arr, list):
                    arr = None
                    if raw:
                        try:
                            parsed = json.loads(raw)
                            arr = parsed if isinstance(parsed, list) else None
                        except (json.JSONDecodeError, TypeError):
                            arr = None
                iter_values = (arr or [])[:max_iter]

            # 串行执行循环体：按子图拓扑（支持 switch 分流 + break/continue）
            results: list[str] = []
            iteration_steps: list[list[dict[str, Any]]] = []
            for index, item in enumerate(iter_values):
                context["item"] = item
                context["index"] = index
                round_steps, last_result, break_flag, continue_flag = await _run_loop_body(
                    child_ids, node_map, edges, context, budget
                )
                results.append(last_result)
                iteration_steps.append(round_steps)
                if break_flag:
                    break  # 终止整个循环
                # continue_flag 时继续下一轮迭代（本轮已提前结束）

            # 清理迭代保留变量，避免污染下游
            context.pop("item", None)
            context.pop("index", None)

            combined = json.dumps(results)
            outs = data.get("outputs")
            first = outs[0] if isinstance(outs, list) and outs else None
            out_key = (first.get("name") or "").strip() if isinstance(first, dict) else ""
            out_key = out_key or (data.get("output_key") or "").strip() or "loop_results"
            context[out_key] = combined
            context["_last"] = combined

            step = {
                "node_id": nid,
                "type": "loop",
                "status": "ok",
                "result": combined,
                "iterations": len(iter_values),
                "iteration_steps": iteration_steps,
                "child_count": len(child_ids),
            }
            # 容器也记录 completion，供下游 _last 取直接上游结果
            completion[nid] = str(combined)
            completion_order.append(nid)
        else:
            # awaiting 人工节点：挂起不执行任何逻辑；出现在并行容器内（nid 属容器子）
            # 不支持 → 中断报错（循环容器内 await 由 _execute_flow_node 分支同样拦截）
            if ntype == "awaiting":
                if nid in child_of:
                    raise _UnsupportedAwaitingError
                return nid, _awaiting_step(nid, data, context), []

            # 执行前：将 _last 设为「直接上游中最后完成」的结果，而非全局最后完成节点
            # 修复并行扇出时，单上游节点被不相干分支污染 _last 的竞态
            upstream = [e.get("source", "") for e in in_edges.get(nid, [])]
            done_upstream = [s for s in upstream if s in completion]
            if done_upstream:
                last_src = max(done_upstream, key=lambda s: completion_order.index(s))
                context["_last"] = completion[last_src]
            else:
                context["_last"] = ""

            step, _ = await _execute_flow_node(node, context)

            # 写入共享 context（供下游 {{变量}} 引用）
            # 注意：end/output 节点的输出是「读取」语义，不是「写入」，跳过
            if ntype not in ("end", "output"):
                _write_outputs(context, data, step)

            # 记录完成（供下游计算直接上游最后结果）
            # switch 是路由节点，不产生业务数据，不记录，让下游 _last 透传到 switch 上游
            if ntype != "switch":
                completion[nid] = str(step.get("result", ""))
                completion_order.append(nid)

        # 决定激活哪些出边
        outs = out_edges.get(nid, [])

        if ntype == "switch":
            # switch 只激活匹配分支的边（IF 多条件，命中 target 对应出边）
            matched_target = _switch_target(data, _build_local_inputs(data, context))
            if matched_target:
                activated = [e for e in outs if e.get("target") == matched_target]
            else:
                activated = outs[:1] if outs else []
        elif step.get("status") == "error" and data.get("on_error", "interrupt") == "interrupt":
            # 异常节点默认中断：不激活任何出边，流程在出错处停下
            activated = []
        else:
            # 普通节点：激活全部出边（扇出并行）
            activated = outs

        return nid, step, activated

    # 并行扇出并发上限：同批次节点最多同时执行 _MAX_PARALLEL_NODES 个
    node_sem = asyncio.Semaphore(_MAX_PARALLEL_NODES)

    async def _gated(nid: str) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
        """信号量门控执行单个节点——限制同批次扇出并发不超过 _MAX_PARALLEL_NODES。"""
        async with node_sem:
            return await run_one(nid)

    # 续跑 prologue：awaiting 断点先注入人工值/拒绝中止，再按入度计算就绪批
    # （首次运行 resume_pending 为空，跳过；就绪批从入度重算，覆盖断点所在批已结算的
    # 旁路下游，避免续跑漏调度）
    if resume_pending:
        awid = resume_pending.get("node_id") or ""
        if awid not in node_map:
            return {"output": final_output, "steps": steps,
                    "error": "流程定义已变更，无法继续人工审批节点"}
        decision = (seed or {}).get("decision") or "approve"
        injected = (seed or {}).get("inputs") or {}
        if decision != "approve":
            _mark_awaiting_decision(steps, awid, "reject", {})
            return {"output": final_output, "steps": steps,
                    "error": "人工审批已拒绝，流程中止"}
        if resume_pending.get("kind") == "connector_action":
            # 连接器动作授权 approve：授权已由 resume 服务层先 upsert 落库；把被批动作节点从
            # visited 摘下重新入就绪批执行——闸现查到新 grant → 放行真实外呼后推进下游。
            # 无 ref/输出注入（动作审批不产输入变量）；原挂起 step 留在 steps 并标记决策供
            # 时间线审计（与 node 型断点 approve 一致显示 ✓）。
            _mark_awaiting_decision(steps, awid, "approve", {})
            visited.discard(awid)
        else:
            ref = (resume_pending.get("ref") or "").strip()
            mode = resume_pending.get("mode") or "approval"
            for k, v in injected.items():
                context[k] = _sanitize_json_value(v)
            # ref 为审批/输入值落点变量：approval 未传默认 approved，input 缺值置空串
            if ref and ref not in context:
                context[ref] = "approved" if mode == "approval" else ""
            _mark_awaiting_decision(steps, awid, "approve", dict(injected))
            # 完成 awaiting 节点（供下游 _last 取直接上游结果）后激活其出边
            completion[awid] = str(context.get(ref, "")) if ref else ""
            completion_order.append(awid)
            # 声明输出落 context：与普通节点一致，下游用 {{输出名}} 取审批注入值
            _write_outputs(
                context,
                node_map[awid].get("data", {}),
                {"status": "ok", "result": completion[awid]},
            )
            for e in out_edges.get(awid, []):
                tgt = e.get("target", "")
                if tgt in indegree:
                    indegree[tgt] -= 1

    ready: list[str] = [nid for nid, d in indegree.items() if d == 0 and nid not in visited]
    if not ready and not visited:
        ready = [nodes[0]["id"]]

    # 分层 BFS：每层并发执行，执行完更新下游入度
    while ready:
        batch = ready
        ready = []

        try:
            results = await asyncio.gather(*[_gated(nid) for nid in batch])
        except _WorkflowBudgetError:
            return {"output": final_output, "steps": steps, "error": "节点执行次数超出上限，已中止"}
        except _UnsupportedAwaitingError:
            return {"output": final_output, "steps": steps, "error": _UNSUPPORTED_AWAIT_MSG}

        paused: dict[str, Any] | None = None
        for nid, step, activated in results:
            if nid in visited:
                continue
            visited.add(nid)
            steps.append(step)
            if step.get("status") == "awaiting":
                if paused is not None:
                    # 同批出现多个断点：暂不支持并行挂起，报错而非静默只挂起一个
                    return {"output": final_output, "steps": steps,
                            "error": "流程含并发多个人工审批节点，暂不支持并行挂起"}
                paused = step
                continue  # 断点本步不推进下游（出边由续跑激活）
            if step.get("status") == "ok" and step.get("result"):
                final_output = step.get("result", "")

            # 激活的边 → 下游入度减 1，减到 0 则加入下一批
            for e in activated:
                tgt = e.get("target", "")
                if tgt in indegree:
                    indegree[tgt] -= 1
                    if indegree[tgt] == 0:
                        ready.append(tgt)

        # awaiting 命中：停止推进下游，序列化 checkpoint 现场返回（供续跑作种子）
        if paused is not None:
            pending = _awaiting_meta(paused)
            return {
                "status": "awaiting",
                "output": final_output,
                "steps": steps,
                "awaiting_node": pending,
                "checkpoint": _build_checkpoint(
                    context=context,
                    visited=visited,
                    completion=completion,
                    completion_order=completion_order,
                    steps=steps,
                    indegree=indegree,
                    budget=budget,
                    final_output=final_output,
                    pending=pending,
                ),
            }

    # 输出节点指定了输出变量 → 返回该变量的值
    for n in nodes:
        if n.get("data", {}).get("nodeType") in ("end", "output"):
            out_key = (n.get("data", {}).get("output_key") or "").strip()
            if out_key and out_key in context:
                final_output = context[out_key]

    return {"output": final_output, "steps": steps}


async def _execute_flow_node(
    node: dict[str, Any], context: dict[str, Any]
) -> tuple[dict[str, Any], str | None]:
    """执行单个流程节点，返回 (step_dict, next_node_id | None)。"""
    node_id = node.get("id", "?")
    data = node.get("data", {})
    ntype = data.get("nodeType", "")

    if ntype == "llm":
        return await _exec_llm(node_id, data, _build_local_inputs(data, context)), None
    elif ntype == "agent":
        return await _exec_agent(node_id, data, _build_local_inputs(data, context)), None
    elif ntype == "intent":
        return await _exec_intent(node_id, data, _build_local_inputs(data, context)), None
    elif ntype == "knowledge":
        return await _exec_knowledge(node_id, data, _build_local_inputs(data, context)), None
    elif ntype == "switch":
        return _exec_switch(node_id, data, _build_local_inputs(data, context)), None
    elif ntype == "code":
        return _exec_code(node_id, data, context), None
    elif ntype == "http":
        return await _exec_http(node_id, data, _build_local_inputs(data, context)), None
    elif ntype == "connector":
        return await exec_connector(node_id, data, _build_local_inputs(data, context)), None
    elif ntype == "awaiting":
        # 仅循环容器子节点经 _execute_flow_node 分发到达此分支（顶层/并行容器内
        # awaiting 由 run_one 先行拦截）；容器内不支持人工断点 → 中断报错
        raise _UnsupportedAwaitingError
    elif ntype == "schedule":
        # 定时触发节点：调度语义由 workflow_trigger_service 读取，
        # 执行期仅作为标记节点跳过，不参与业务数据流。
        return {
            "node_id": node_id,
            "type": "schedule",
            "status": "ok",
            "result": "定时任务配置",
        }, None
    elif ntype == "parallel":
        # 并行不再需要特殊节点——扇出模式自动并发执行多出边
        return {
            "node_id": node_id,
            "type": "parallel",
            "status": "ok",
            "result": "并行标记节点（实际并行由扇出连线驱动）",
        }, None
    elif ntype == "loop":
        # 空循环（无子节点）兜底；正常由 run_one 的容器分支串行处理
        return {"node_id": node_id, "type": "loop", "status": "ok", "result": "[]"}, None
    elif ntype == "start":
        return {"node_id": node_id, "type": "start", "status": "ok", "result": "开始"}, None
    elif ntype == "input":
        return {"node_id": node_id, "type": "input", "status": "ok", "result": "输入"}, None
    elif ntype == "end":
        return {"node_id": node_id, "type": "end", "status": "ok", "result": "结束"}, None
    elif ntype == "output":
        return {"node_id": node_id, "type": "output", "status": "ok", "result": "输出"}, None
    else:
        return {
            "node_id": node_id,
            "type": "unknown",
            "status": "error",
            "error": f"未知节点类型: {ntype}",
        }, None


def _render(template: str, ctx: dict[str, Any]) -> str:
    """渲染模板 —— 支持 {{key}}、{{a.b}}、{{a[0]}} 及混合路径。

    context 中的值可能是 str/数字/dict/list。dict/list 用 JSON 输出，
    字符串形式的 JSON 会自动解析后继续按路径访问；路径解析失败保留原占位符。
    """

    def _get(value: Any, key: str | int) -> Any:
        """按 key 从 value 取值，字符串形式的 JSON 自动解析后递归访问。"""
        if isinstance(value, dict):
            return value.get(key) if isinstance(key, str) else None
        if isinstance(value, list) and isinstance(key, int) and 0 <= key < len(value):
            return value[key]
        if isinstance(value, str):
            try:
                return _get(json.loads(value), key)
            except (json.JSONDecodeError, TypeError):
                return None
        return None

    def _stringify(value: Any) -> str:
        """标量 str 化，dict/list 转 JSON，bool 转小写 true/false。"""
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False)
        return str(value)

    def _resolve(expr: str) -> tuple[Any, bool]:
        """解析路径表达式，返回 (值, 是否命中)。"""
        expr = expr.strip()
        m = re.match(r"[A-Za-z_][\w_]*", expr)
        if not m or m.group(0) not in ctx:
            return None, False
        value = ctx[m.group(0)]
        rest = expr[m.end() :]
        pos = 0
        while pos < len(rest):
            if rest[pos] == ".":
                pos += 1
                m2 = re.match(r"[A-Za-z_][\w_]*", rest[pos:])
                if not m2:
                    return None, False
                value = _get(value, m2.group(0))
                pos += len(m2.group(0))
            elif rest[pos] == "[":
                m2 = re.match(r"\[(\d+)\]", rest[pos:])
                if not m2:
                    return None, False
                value = _get(value, int(m2.group(1)))
                pos += m2.end()
            else:
                return None, False
            if value is None:
                return None, False
        return value, True

    def _replace(m: re.Match[str]) -> str:
        """re.sub 替换回调：解析占位符路径并 str 化；路径未命中则保留原始占位符。"""
        value, found = _resolve(m.group(1))
        return _stringify(value) if found else m.group(0)

    return re.sub(r"\{\{([^{}]+)\}\}", _replace, template)


def _render_deep(value: Any, ctx: dict[str, Any]) -> Any:
    """递归渲染：字符串用 _render 替换 {{}}，dict/list 递归每个元素，其余原样。"""
    if isinstance(value, str):
        return _render(value, ctx)
    if isinstance(value, dict):
        return {k: _render_deep(v, ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [_render_deep(v, ctx) for v in value]
    return value


_SAFE_BUILTINS = {
    # 常用纯函数与类型转换，供 code 节点使用；刻意排除 open/eval/exec/__import__ 等危险能力
    "len": len,
    "str": str,
    "int": int,
    "float": float,
    "bool": bool,
    "list": list,
    "dict": dict,
    "tuple": tuple,
    "set": set,
    "min": min,
    "max": max,
    "sum": sum,
    "abs": abs,
    "round": round,
    "sorted": sorted,
    "reversed": reversed,
    "enumerate": enumerate,
    "zip": zip,
    "range": range,
    "map": map,
    "filter": filter,
    "isinstance": isinstance,
    "getattr": getattr,
    "type": type,
}


async def _retry_async(
    fn: Any, *, timeout: float, retry: int, node_id: str, timeout_msg: str, error_msg: str
) -> tuple[Any, str]:
    """通用超时 + 重试：对 async 函数 fn 执行 retry+1 次。

    Returns:
        (result, "") 成功；否则 (None, 错误消息)——超时用 timeout_msg，其它异常用 error_msg。
    """
    last_error = error_msg
    for _ in range(retry + 1):
        try:
            return await asyncio.wait_for(fn(), timeout=timeout), ""
        except asyncio.TimeoutError:
            last_error = timeout_msg
        except Exception:
            logger.exception("节点执行失败: node=%s", node_id)
            last_error = error_msg
    return None, last_error


def _coerce(value: str, var_type: str) -> Any:
    """按变量类型转换值：number → float，json → 解析，失败/其它回退原字符串。"""
    if var_type == "number":
        try:
            return float(value)
        except (ValueError, TypeError):
            return value
    if var_type == "json":
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return value
    return value


def _build_local_inputs(data: dict[str, Any], global_ctx: dict[str, Any]) -> dict[str, Any]:
    """渐进式严格：渲染节点的显式输入为局部 dict；未声明则回退全局 context。"""
    inputs = data.get("inputs")
    if not isinstance(inputs, list) or not inputs:
        return global_ctx  # 未声明 → 直接返回全局（旧行为，零拷贝）
    local: dict[str, Any] = {}
    # 系统保留变量自动注入：严格局部下 {{_last}}/item/index 仍可用；
    # _usage_endpoint/_usage_user_id/_usage_execution_id 供 LLM/agent 节点网关按
    # usage_ctx / workflow_execution_id 记账（缺省不存在）
    auto_inject = (
        "_last",
        "item",
        "index",
        "_usage_endpoint",
        "_usage_user_id",
        "_usage_execution_id",
        "_usage_workflow_id",
    )
    for key in auto_inject:
        if key in global_ctx:
            local[key] = global_ctx[key]
    for inp in inputs:
        if not isinstance(inp, dict):
            continue
        name = (inp.get("name") or "").strip()
        if not name:
            continue
        value = _render(inp.get("default") or "", global_ctx)
        local[name] = _coerce(value, inp.get("type", "string"))
    return local


def _write_outputs(context: dict[str, Any], data: dict[str, Any], step: dict[str, Any]) -> None:
    """把节点的声明输出写入 context（outputs 数组 + _coerce，兼容旧 output_key）。"""
    outs = data.get("outputs")
    if not isinstance(outs, list):
        legacy_key = (data.get("output_key") or "").strip()
        outs = [{"name": legacy_key, "type": "string"}] if legacy_key else []
    step_outputs = step.get("outputs")
    named = step_outputs if isinstance(step_outputs, dict) else {}
    for o in outs:
        if not isinstance(o, dict):
            continue
        name = (o.get("name") or "").strip()
        if name and step.get("status") == "ok":
            value = named[name] if name in named else step.get("result", "")
            context[name] = _coerce(value, o.get("type", "string"))


# ── 节点执行器 ──────────────────────────────────────────


def _parse_json_output(content: str) -> Any:
    """容错解析 JSON 输出：整段 parse → 提取首个 {...} 再 parse → 回退原文。"""
    try:
        return json.loads(content)
    except (json.JSONDecodeError, TypeError):
        m = re.search(r"\{[^{}]*\}", content)
        if m:
            try:
                return json.loads(m.group(0))
            except (json.JSONDecodeError, TypeError):
                return content
        return content


def _parse_json_response(body: str, content_type: str) -> dict[str, Any] | None:
    """content-type 含 json 时解析整段响应；dict 展平顶层，列表/标量包 {value: ...}。

    解析失败或非 JSON content-type 返回 None（调用方保持原 body 回执不变）。
    """
    if "json" not in (content_type or "").lower():
        return None
    try:
        parsed = json.loads(body)
    except (json.JSONDecodeError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else {"value": parsed}


async def _exec_llm(node_id: str, data: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """LLM 节点：渲染 system/user 提示词 → 调 LLM（超时+重试）→ 返回结果。"""
    user_prompt = _render(
        data.get("user_prompt") or data.get("prompt") or "请回答：{{_last}}",
        context,
    )
    system_prompt = _render(data.get("system_prompt") or "", context)
    output_format = data.get("output_format", "text")
    model = data.get("model") or "deepseek-v4-flash"
    try:
        temperature = float(data.get("temperature", 0.7))
    except (TypeError, ValueError):
        temperature = 0.7  # 非法温度值回退默认
    timeout = float(data.get("timeout") or 180)
    retry = int(data.get("retry_count") or 0)

    # 构造 messages：json 格式追加 JSON 指令；system_prompt 非空前置 system 消息
    content = user_prompt
    if output_format == "json":
        content += "\n\n请只输出合法的 JSON，不要输出其它文字。"
    messages = [{"role": "user", "content": content}]
    if system_prompt:
        messages.insert(0, {"role": "system", "content": system_prompt})

    # json 格式：请求 API 层强制 JSON 输出（DeepSeek/OpenAI 原生支持，Anthropic 静默忽略）
    generate_kwargs: dict[str, Any] = {
        "messages": messages,
        "model": model,
        "temperature": temperature,
    }
    if output_format == "json":
        generate_kwargs["response_format"] = {"type": "json_object"}

    last_error = ""
    # context 播种 _usage_endpoint 时网关出口写 token_usage（无则为空，不记账）
    usage_endpoint = context.get("_usage_endpoint") or ""
    # 增强网关：单次 generate 自带指数退避重试 + 降级链 + 熔断；
    # 节点级 retry_count 仅作为整次调用的额外重试（默认 0，不双重）
    async with AsyncSessionLocal() as db:
        gateway = EnhancedGateway(
            db=db,
            endpoint=usage_endpoint,
            user_id=context.get("_usage_user_id"),
            # 单次执行成本归属（execute_workflow 带 execution_id 时按次记 usage）
            workflow_execution_id=context.get("_usage_execution_id"),
        )
        for attempt in range(retry + 1):
            try:
                resp = await asyncio.wait_for(
                    gateway.generate(**generate_kwargs),
                    timeout=timeout,
                )
                text = resp.get("content", "")
                result: Any = _parse_json_output(text) if output_format == "json" else text
                step: dict[str, Any] = {
                    "node_id": node_id,
                    "type": "llm",
                    "status": "ok",
                    "result": result,
                    "prompt": user_prompt,
                    "attempts": attempt + 1,
                }
                if output_format == "json" and isinstance(result, dict):
                    step["outputs"] = result
                if usage_endpoint:
                    # usage 已由网关出口写入本会话，独立会话需显式提交才落库
                    await db.commit()
                return step
            except asyncio.TimeoutError:
                last_error = "执行超时"
            except Exception:
                # 不把内部异常细节透出给流程结果，避免泄露堆栈/密钥等
                logger.exception("LLM 节点调用失败: node=%s", node_id)
                last_error = "工作流执行失败，详情见服务端日志"

    return {
        "node_id": node_id,
        "type": "llm",
        "status": "error",
        "error": last_error,
    }


async def _exec_agent(
    node_id: str, data: dict[str, Any], context: dict[str, Any]
) -> dict[str, Any]:
    """Agent 节点：渲染 prompt → 加载技能提示词 → 调 ReActAgent（超时+重试）→ 返回结果。"""
    prompt = _render(data.get("prompt") or "请处理：{{_last}}", context)
    tools = data.get("tools") or []
    skills_prompt = await _load_skills_prompt(
        node_id, data.get("skills") or [], user_id=context.get("_usage_user_id")
    )
    try:
        timeout = float(data.get("timeout") or 180)
    except (TypeError, ValueError):
        timeout = 180
    try:
        retry = int(data.get("retry_count") or 0)
    except (TypeError, ValueError):
        retry = 0

    async def _do() -> tuple[str, int, list[dict[str, Any]]]:
        """单次 Agent 执行：独立会话 + 增强网关 + ReActAgent（供 _retry_async 整体重试）。

        agent 节点内 knowledge_search 也须遵守运行主体的检索边界——
        context 播种的 _retrieval_subject（外部主体触发时）透传给 ReActAgent，
        否则 workflow 内 agent 节点将绕过授权集合白名单。
        """
        from src.agent.react_agent import ReActAgent

        # 单次节点执行复用同一会话 + 增强网关，ReAct 循环内每次 LLM 调用
        # 均走增强网关的指数退避重试 + 降级链 + 熔断
        # context 播种 _usage_endpoint 时网关出口写 token_usage（无则为空，不记账）
        usage_endpoint = context.get("_usage_endpoint") or ""
        async with AsyncSessionLocal() as db:
            gateway = EnhancedGateway(
                db=db,
                endpoint=usage_endpoint,
                user_id=context.get("_usage_user_id"),
                # 单次执行成本归属（execute_workflow 带 execution_id 时按次记 usage）
                workflow_execution_id=context.get("_usage_execution_id"),
            )

            async def _llm_call(messages: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
                """ReActAgent 的 LLM 调用适配器：转发到增强网关（自带重试/降级/熔断）。"""
                return await gateway.generate(messages=messages, **kw)

            agent = ReActAgent(
                # 节点未显式指定模型时取 DB route_rules.default（不回退硬编码模型）
                model=data.get("model") or await resolve_default_model(db),
                allowed_tools=tools if tools else None,
                llm_call=_llm_call,
                # workflow agent 节点内工具激活归 source=workflow（user 随 usage_ctx）
                tool_logging={"source": "workflow", "user_id": context.get("_usage_user_id")},
            )
            # agent 节点内连接器动作调用归属当前 workflow —— connector_subject
            # 透传给 ReActAgent → call_connector_action 走动作授权闸时以本 workflow 查 grant
            #（与画布 connector 节点同一授权口径）；无归属（独立 agent）默认只读封顶。
            # 宽容解析：续跑恢复的 context 经 checkpoint 序列化可能是 str。
            _wf = context.get("_usage_workflow_id")
            _conn_subject: uuid.UUID | None = None
            if _wf:
                try:
                    _conn_subject = uuid.UUID(str(_wf))
                except (ValueError, TypeError):
                    _conn_subject = None
            output, iterations, trace = await agent.run(
                user_input=prompt,
                system_prompt=skills_prompt,
                # 透传运行主体（外部触发时约束 agent 内 knowledge_search 白名单）
                retrieval_subject=context.get("_retrieval_subject"),
                connector_subject=_conn_subject,
            )
            if usage_endpoint:
                # usage 已由网关出口写入本会话，独立会话需显式提交才落库
                await db.commit()
            return output, iterations, trace

    result, err = await _retry_async(
        _do,
        timeout=timeout,
        retry=retry,
        node_id=node_id,
        timeout_msg="Agent 执行超时",
        error_msg="Agent 执行失败",
    )
    if err:
        return {"node_id": node_id, "type": "agent", "status": "error", "error": err}

    result_text, iterations, _ = result
    return {
        "node_id": node_id,
        "type": "agent",
        "status": "ok",
        "result": result_text,
        "iterations": iterations,
    }


async def _load_skills_prompt(
    node_id: str, skill_ids: list[str], user_id: uuid.UUID | None = None
) -> str:
    """加载挂载技能的系统提示词，拼接为注入 ReActAgent 的上下文。

    技能缺失或加载失败仅记日志，返回空串，不阻断 agent 执行。
    埋点：仅对实际注入提示词的技能（已安装且 system_prompt 非空）各写一条
    skill_executions(source="workflow")；user_id 按 context 的 _usage_user_id 归属
    （无执行用户上下文为 None 不归属）。埋点失败单独 catch，不影响提示词加载。

    Args:
        node_id: agent 节点 id（日志定位用）。
        skill_ids: 节点配置挂载的技能 skill_id 列表。
        user_id: 执行用户 UUID（可选）。
    """
    if not skill_ids:
        return ""
    from sqlalchemy import select

    from src.infra.database import AsyncSessionLocal
    from src.models.skill import Skill
    from src.models.skill_execution import SkillExecution

    try:
        async with AsyncSessionLocal() as db:
            r = await db.execute(
                select(Skill).where(Skill.skill_id.in_(skill_ids), Skill.is_installed.is_(True))
            )
            skills = r.scalars().all()
            active = [s for s in skills if s.system_prompt]
            # 适用场景非空才插行，让模型自决"何时用此技能"；Skill ORM 对象自带新列
            parts = [
                f"【技能：{s.name}】\n适用场景：{s.when_to_use}\n{s.system_prompt}"
                if (s.when_to_use or "").strip()
                else f"【技能：{s.name}】\n{s.system_prompt}"
                for s in active
            ]
            if active:
                try:
                    db.add_all(
                        [
                            SkillExecution(
                                skill_id=s.skill_id,
                                code=s.code or "",
                                source="workflow",
                                user_id=user_id,
                            )
                            for s in active
                        ]
                    )
                    await db.commit()
                except Exception:
                    logger.warning(
                        "技能执行埋点失败: node=%s skills=%s",
                        node_id,
                        skill_ids,
                        exc_info=True,
                    )
        return "\n\n".join(parts)
    except Exception:
        logger.warning("技能加载失败: node=%s skills=%s", node_id, skill_ids, exc_info=True)
        return ""


async def _exec_intent(
    node_id: str,
    data: dict[str, Any],
    context: dict[str, Any],
) -> dict[str, Any]:
    """意图识别节点：用 LLM 将文本归类到预定义意图，输出意图名 + 置信度。"""
    text = _render(data.get("text") or "{{_last}}", context)
    intents = [
        {
            "name": (i.get("name") or "").strip(),
            "description": (i.get("description") or "").strip(),
            "examples": [
                str(e).strip()
                for e in (i.get("examples") or [])
                if isinstance(e, str) and e.strip()
            ],
        }
        for i in (data.get("intents") or [])
        if isinstance(i, dict) and (i.get("name") or "").strip()
    ]
    if not intents:
        return {
            "node_id": node_id,
            "type": "intent",
            "status": "error",
            "error": "未配置意图类别",
        }

    lines = "\n".join(
        f"{idx}. {it['name']}"
        + (f"（{it['description']}）" if it["description"] else "")
        + ("\n   " + " ".join(f"示例「{e}」" for e in it["examples"]) if it["examples"] else "")
        for idx, it in enumerate(intents, start=1)
    )
    prompt = (
        "你是意图识别助手。请将下面文本归类到唯一的预定义意图。\n"
        f"意图列表：\n{lines}\n\n"
        f"待识别文本：{text}\n\n"
        "请只输出一行 JSON："
        '{"intent":"意图名","confidence":0.0到1.0之间的小数}，不要输出其它文字。'
    )
    model = data.get("model") or "deepseek-v4-flash"
    try:
        temperature = float(data.get("temperature", 0.1))
    except (TypeError, ValueError):
        temperature = 0.1  # 非法温度值回退默认（与 LLM 节点一致）
    try:
        min_confidence = float(data.get("min_confidence", 0.0))
    except (TypeError, ValueError):
        min_confidence = 0.0
    min_confidence = max(0.0, min(1.0, min_confidence))

    try:
        from src.gateway.llm import get_gateway

        resp = await get_gateway().generate(
            messages=[{"role": "user", "content": prompt}],
            model=model,
            temperature=temperature,
        )
        content = resp.get("content", "")

        # 容错解析：先整段 json.loads，失败则用正则提取第一个 {...}
        parsed = None
        try:
            parsed = json.loads(content)
        except (json.JSONDecodeError, TypeError):
            match = re.search(r"\{[^{}]*\}", content)
            if match:
                try:
                    parsed = json.loads(match.group(0))
                except (json.JSONDecodeError, TypeError):
                    parsed = None

        if not isinstance(parsed, dict):
            parsed = {}
        intent = parsed.get("intent") or ""
        if not isinstance(intent, str):
            intent = ""
        try:
            confidence = float(parsed.get("confidence", 0.0))
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))

        # 低置信度兜底：低于阈值则 intent 置空，下游可用 is_empty 判断转人工
        if confidence < min_confidence:
            intent = ""

        return {
            "node_id": node_id,
            "type": "intent",
            "status": "ok",
            "result": intent,
            "outputs": {"intent": intent, "confidence": confidence},
            "confidence": confidence,
        }
    except Exception:
        logger.exception("意图识别失败: node=%s", node_id)
        return {
            "node_id": node_id,
            "type": "intent",
            "status": "error",
            "error": "意图识别失败",
        }


async def _exec_knowledge(
    node_id: str,
    data: dict[str, Any],
    context: dict[str, Any],
) -> dict[str, Any]:
    """知识库检索节点：渲染检索问题 → 调 RAG 检索（不做生成）→ 拼接上下文。

    节点 data.collection_id 指定集合时，仅检索该集合内文档（空/未指定=检索全量）；
    外部主体运行（context 含 _retrieval_subject）时叠加授权集合约束。
    """
    query = _render(data.get("query") or "{{_last}}", context)
    try:
        top_k = int(data.get("top_k") or 5)
    except (TypeError, ValueError):
        top_k = 5
    use_rerank = data.get("use_rerank", True)

    try:
        sources = await _node_knowledge_sources(context, data.get("collection_id"))
        from src.rag.pipeline import get_rag

        results = await get_rag().search(query, top_k=top_k, use_rerank=use_rerank, sources=sources)
        context_text = "\n\n".join(
            f"[来源{i + 1}] {r.get('content', '')}" for i, r in enumerate(results)
        )
        return {
            "node_id": node_id,
            "type": "knowledge",
            "status": "ok",
            "result": context_text,
            "outputs": {"results": results, "context": context_text},
            "count": len(results),
        }
    except Exception:
        logger.exception("知识库检索失败: node=%s", node_id)
        return {
            "node_id": node_id,
            "type": "knowledge",
            "status": "error",
            "error": "知识库检索失败",
        }


async def _knowledge_sources(collection_id_raw: Any) -> set[str] | None:
    """把集合 ID 解析为该集合内文档文件名集合；无集合/解析失败返回 None（检索全量）。"""
    if not collection_id_raw:
        return None
    try:
        from uuid import UUID

        from src.crud.document_repository import DocumentRepository
        from src.infra.database import AsyncSessionLocal

        collection_uuid = UUID(str(collection_id_raw).strip())
        async with AsyncSessionLocal() as db:
            return set(await DocumentRepository(db).list_sources_by_collection(collection_uuid))
    except (ValueError, TypeError):
        return None


async def _node_knowledge_sources(
    context: dict[str, Any], collection_id_raw: Any
) -> set[str] | None:
    """知识节点的检索范围：现有 collection_id 过滤上叠加运行主体授权集合约束。

    外部主体（context 含 _retrieval_subject）→ resolve_sources 解析授权白名单，
    显式越权集合返回空集合（knowledge 工具内空结果，不泄露库存在性）；
    站内/无注入 → 沿用 _knowledge_sources 现状。
    """
    subject = context.get("_retrieval_subject")
    if subject is not None and getattr(subject, "is_external", False):
        from uuid import UUID

        from src.infra.database import AsyncSessionLocal
        from src.services.retrieval_boundary import (
            CollectionNotAuthorizedError,
            resolve_sources,
        )

        collection_uuid: Any = None
        if collection_id_raw:
            try:
                collection_uuid = UUID(str(collection_id_raw).strip())
            except (ValueError, TypeError):
                collection_uuid = None
        async with AsyncSessionLocal() as db:
            try:
                return await resolve_sources(db, subject, collection_uuid)
            except CollectionNotAuthorizedError:
                return set()
    return await _knowledge_sources(collection_id_raw)


def _eval_condition(actual: str, op: str, expected: str) -> bool:
    """单条件求值：actual/expected 统一 str，数值比较优先 float，正则异常兜底 False。"""
    actual, expected = str(actual), str(expected)

    if op in (">", ">=", "<", "<="):
        try:
            a, b = float(actual), float(expected)
        except (TypeError, ValueError):
            # 回退字符串比较（两边同为 str，字典序比较；与数值路径结果等价）
            if op == ">":
                return actual > expected
            if op == ">=":
                return actual >= expected
            if op == "<":
                return actual < expected
            return actual <= expected
        if op == ">":
            return a > b
        if op == ">=":
            return a >= b
        if op == "<":
            return a < b
        return a <= b
    if op == "==":
        return actual == expected
    if op == "!=":
        return actual != expected
    if op == "contains":
        return expected in actual
    if op == "not_contains":
        return expected not in actual
    if op == "is_empty":
        return not actual.strip()
    if op == "is_not_empty":
        return bool(actual.strip())
    if op == "regex":
        try:
            return re.search(expected, actual) is not None
        except re.error:
            return False
    return False


def _switch_target(data: dict[str, Any], context: dict[str, Any]) -> str:
    """计算 switch 匹配的跳转目标：优先 conditions（分支内 rules 全 AND 命中），
    回退旧 field+branches。"""
    conditions = data.get("conditions") or []
    if conditions:
        for cond in conditions:
            if not isinstance(cond, dict):
                continue
            rules = cond.get("rules")
            if isinstance(rules, list) and rules:
                # 新格式：分支内多个规则全部满足（AND）才命中
                if all(
                    isinstance(r, dict)
                    and _eval_condition(
                        context.get((r.get("field") or "").strip(), ""),
                        (r.get("op") or "").strip(),
                        r.get("value", ""),
                    )
                    for r in rules
                ):
                    return cond.get("target") or ""
            else:
                # 旧格式：单规则平铺，向后兼容
                field = (cond.get("field") or "").strip()
                op = (cond.get("op") or "").strip()
                if _eval_condition(context.get(field, ""), op, cond.get("value", "")):
                    return cond.get("target") or ""
        return data.get("default_target") or ""
    # 向后兼容：旧 field + branches 单字段精确值映射（branches 约定为 {值: 目标节点 id}）
    field = (data.get("field") or "").strip()
    branches: dict[str, str] = data.get("branches") or {}
    return branches.get(context.get(field, ""), "")


def _exec_switch(node_id: str, data: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """Switch 节点：不执行任何逻辑，仅计算匹配的跳转目标供路由使用。"""
    matched_target = _switch_target(data, context)
    return {
        "node_id": node_id,
        "type": "switch",
        "status": "ok",
        "matched_target": matched_target,
        "result": matched_target,
    }


async def _run_loop_body(
    child_ids: list[str],
    node_map: dict[str, Any],
    edges: list[dict[str, Any]],
    context: dict[str, Any],
    budget: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], str, bool, bool]:
    """循环体子图按边拓扑执行：支持 switch 分流与 break/continue。

    Args:
        child_ids: 循环体子节点 id 列表。
        node_map: 所有节点的 id → node 映射。
        edges: 全部边（从中提取循环体内部边）。
        context: 共享上下文（会写入子节点输出）。
        budget: 执行预算（count/max），None 时不校验节点执行次数上限。

    Returns:
        (steps, last_result, break_flag, continue_flag)。
        code 节点设置 context["_break"]/context["_continue"] 触发 break/continue。
    """
    id_set = set(child_ids)
    # 循环体内部边（source/target 都在循环体内）
    out_edges: dict[str, list[dict[str, Any]]] = {cid: [] for cid in child_ids}
    indegree: dict[str, int] = dict.fromkeys(child_ids, 0)
    for e in edges:
        src, tgt = e.get("source", ""), e.get("target", "")
        if src in id_set and tgt in id_set:
            out_edges[src].append(e)
            indegree[tgt] += 1

    ready = [cid for cid, d in indegree.items() if d == 0]
    if not ready:
        ready = child_ids[:1]  # 兜底：循环体无入度 0 时取第一个

    steps: list[dict[str, Any]] = []
    visited: set[str] = set()
    last_result = ""
    break_flag = False
    continue_flag = False

    while ready:
        cid = ready.pop(0)
        if budget is not None:
            budget["count"] += 1
            if budget["count"] > budget["max"]:
                raise _WorkflowBudgetError
        if cid in visited:
            continue
        visited.add(cid)
        cdata = node_map[cid].get("data", {})
        ctype = cdata.get("nodeType", "")

        if ctype == "switch":
            # switch 只激活匹配分支的出边（路由）
            matched = _switch_target(cdata, _build_local_inputs(cdata, context))
            step = {
                "node_id": cid,
                "type": "switch",
                "status": "ok",
                "matched_target": matched,
                "result": matched,
            }
            activated = [e for e in out_edges[cid] if e.get("target") == matched] if matched else []
        else:
            cstep, _ = await _execute_flow_node(node_map[cid], context)
            if ctype not in ("end", "output"):
                _write_outputs(context, cdata, cstep)
            context["_last"] = str(cstep.get("result", ""))
            last_result = cstep.get("result", "")
            step = cstep
            activated = out_edges[cid]

        steps.append(step)

        # break/continue：code 节点设置 context 标记
        if context.get("_break"):
            break_flag = True
        if context.get("_continue"):
            continue_flag = True
        if break_flag or continue_flag:
            break

        for e in activated:
            tgt = e.get("target", "")
            if tgt in indegree:
                indegree[tgt] -= 1
                if indegree[tgt] == 0:
                    ready.append(tgt)

    # 清理标记，避免污染
    context.pop("_break", None)
    context.pop("_continue", None)
    return steps, last_result, break_flag, continue_flag


# code 节点禁用的内置/反射名：__import__/open/eval/exec 直通 RCE；
# getattr/type/vars/globals/locals/dir/setattr 可经赋值（如 g = getattr）后反射
# 访问 __ 属性绕过白名单，一并禁止
_FORBIDDEN_NAMES = frozenset(
    {
        "__builtins__",
        "__import__",
        "open",
        "eval",
        "exec",
        "getattr",
        "type",
        "globals",
        "locals",
        "vars",
        "dir",
        "setattr",
    }
)


def _assert_safe_code(code: str) -> None:
    """AST 白名单校验：拦截 code 节点的逃逸操作，防止 RCE。

    拒绝三类：
    1. 任何属性名以 __ 开头或结尾（Attribute.attr）——阻断 __class__/__bases__/__subclasses__ 链
    2. Name 为 __builtins__/__import__/open/eval/exec 及反射函数名 —— 直接禁用，
       反射函数名一并禁止引用（如 g = getattr 赋值后反射）防止绕过属性链检查
    3. 调用 getattr/type/globals/locals/vars —— 阻断反射绕过白名单（冗余双保险）

    命中任一条即抛 ValueError，错误信息为固定文案，不泄露细节。

    Raises:
        ValueError: 代码含禁用操作或语法错误。
    """
    try:
        tree = ast.parse(code)
    except SyntaxError:
        raise ValueError("代码语法错误") from None
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and (
            node.attr.startswith("__") or node.attr.endswith("__")
        ):
            raise ValueError("代码节点含禁用操作")
        if isinstance(node, ast.Name) and node.id in _FORBIDDEN_NAMES:
            raise ValueError("代码节点含禁用操作")
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in {"getattr", "type", "globals", "locals", "vars"}
        ):
            raise ValueError("代码节点含禁用操作")


def _exec_code(node_id: str, data: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """Code 节点：AST 白名单校验后在隔离命名空间中执行 Python 代码，返回结果。"""
    code = data.get("code") or ""
    if not code.strip():
        return {"node_id": node_id, "type": "code", "status": "error", "error": "代码为空"}

    # 隔离命名空间：白名单 builtins + json 模块；注入 context 与显式输入变量
    local = _build_local_inputs(data, context)
    safe_globals = {"__builtins__": _SAFE_BUILTINS, "json": json}
    safe_locals = {"context": local}
    if isinstance(data.get("inputs"), list) and data.get("inputs"):
        # 声明了 inputs：局部变量名作为顶层变量注入，代码可直接用变量名
        for k, v in local.items():
            safe_locals.setdefault(k, v)

    try:
        _assert_safe_code(code)
    except ValueError as exc:
        logger.warning("代码节点被拦截: node=%s reason=%s", node_id, exc)
        return {"node_id": node_id, "type": "code", "status": "error", "error": str(exc)}

    try:
        exec(code, safe_globals, safe_locals)
        result = safe_locals.get("result", safe_locals.get("output", str(safe_locals)))
        if callable(result):
            result = result()
        return {
            "node_id": node_id,
            "type": "code",
            "status": "ok",
            "result": result,
            **({"outputs": result} if isinstance(result, dict) else {}),
        }
    except Exception:
        logger.exception("代码执行失败: node=%s", node_id)
        return {"node_id": node_id, "type": "code", "status": "error", "error": "代码执行失败"}


async def _exec_http(node_id: str, data: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """HTTP 节点：渲染 URL/headers/body → 校验目标地址（防 SSRF）→
    发 HTTP 请求（超时+重试）→ 返回响应。"""
    url = _render(data.get("url") or "", context)
    try:
        await asyncio.to_thread(_validate_url, url)
    except ValueError as exc:
        logger.warning("HTTP 节点 URL 被拦截: node=%s %s", node_id, exc)
        return {"node_id": node_id, "type": "http", "status": "error", "error": str(exc)}
    method = (data.get("method") or "GET").upper()
    headers = _render_deep(data.get("headers") or {}, context)
    # 过滤空 header 名（前端键值对编辑器可能残留空行）
    if isinstance(headers, dict):
        headers = {k: v for k, v in headers.items() if k.strip()}
    body = _render_deep(data.get("body"), context)
    try:
        timeout = float(data.get("timeout") or 15)
    except (TypeError, ValueError):
        timeout = 15
    try:
        retry = int(data.get("retry_count") or 0)
    except (TypeError, ValueError):
        retry = 0

    async def _do() -> Any:
        """单次 HTTP 请求：新建客户端按 method/headers/body 发起（供 _retry_async 整体重试）。"""
        import httpx

        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.request(method, url, headers=headers, json=body)
        return resp

    resp, err = await _retry_async(
        _do,
        timeout=timeout,
        retry=retry,
        node_id=node_id,
        timeout_msg="HTTP 请求超时",
        error_msg="HTTP 请求失败",
    )
    if err:
        return {"node_id": node_id, "type": "http", "status": "error", "error": err}

    try:
        limit = int(data.get("truncate_limit") or 5000)
    except (TypeError, ValueError):
        limit = 5000
    result = resp.text[: max(0, limit)]  # 截断长响应（长度可配，默认 5000）
    outputs: dict[str, Any] = {"body": result, "status_code": resp.status_code}
    # 开关 parse_json（默认开）+ content-type 为 json → 顶层字段结构化透传下游
    if bool(data.get("parse_json", True)):
        parsed = _parse_json_response(resp.text, resp.headers.get("content-type", ""))
        if parsed:
            outputs = {**outputs, **{k: v for k, v in parsed.items() if k not in outputs}}
    return {
        "node_id": node_id,
        "type": "http",
        "status": "ok",
        "result": result,
        "status_code": resp.status_code,
        "outputs": outputs,
    }


def _connector_headers(auth_type: str, auth_config: dict[str, Any]) -> dict[str, str]:
    """按认证类型构造请求头（仅用于发送，不落库，避免 token 泄露）。"""
    if auth_type == "bearer":
        token = auth_config.get("token") or ""
        return {"Authorization": f"Bearer {token}"} if token else {}
    if auth_type == "api_key":
        header_name = auth_config.get("header_name") or "X-API-Key"
        api_key = auth_config.get("api_key") or ""
        return {header_name: api_key} if api_key else {}
    if auth_type == "custom_header":
        headers = auth_config.get("headers") or {}
        return headers if isinstance(headers, dict) else {}
    return {}


# ── 连接器动作参数轻量校验（6 型，手写不引 jsonschema） ──────────


def _coerce_action_value(value: Any, ptype: str) -> Any:
    """把已渲染参数字符串按 schema 类型转目标值；类型不符抛 ValueError。

    bool 收 true/false/1/0/yes/no；array/object 走 JSON 解析并校验容器类型。
    """
    raw = str(value).strip()
    if ptype == "string":
        return raw
    if ptype == "int":
        return int(raw)
    if ptype == "float":
        return float(raw)
    if ptype == "bool":
        lowered = raw.lower()
        if lowered in ("true", "1", "yes"):
            return True
        if lowered in ("false", "0", "no"):
            return False
        raise ValueError
    parsed = json.loads(raw)
    if ptype == "array" and not isinstance(parsed, list):
        raise ValueError
    if ptype == "object" and not isinstance(parsed, dict):
        raise ValueError
    return parsed


def _validate_action_params(
    schema: Any, rendered: list[tuple[str, str]]
) -> tuple[dict[str, Any], str]:
    """按动作 params_schema 校验/求值已渲染参数，返回 (类型化 dict, 错误消息)。

    缺必填/类型不符 → ({}, 可读错误)；schema 之外的参数宽松透传（兼容旧行为）。
    """
    typed: dict[str, Any] = dict(rendered)
    for spec in schema or []:
        if not isinstance(spec, dict):
            continue
        name = str(spec.get("name") or "").strip()
        ptype = str(spec.get("type") or "string")
        if name not in typed:
            if spec.get("required"):
                return {}, f"缺少必填参数 {name}"
            continue
        try:
            typed[name] = _coerce_action_value(typed[name], ptype)
        except (ValueError, json.JSONDecodeError):
            return {}, f"参数 {name} 类型应为 {ptype}"
    return typed, ""


def _derive_idempotency_key(
    connector_id: uuid.UUID, action_code: str, request_body: dict[str, Any]
) -> str:
    """确定性出站幂等键：sha256(connector_id|action_code|请求体规范序列化)[:32]。

    请求体 dict 键序无关（sort_keys）——同一动作同一参数重放得到同 key，
    供 exec_connector 幂等去重守卫与失败重试复用；[:32] 截断控制列长。
    """
    canonical = json.dumps(request_body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(f"{connector_id}|{action_code}|{canonical}".encode()).hexdigest()
    return digest[:32]


async def exec_connector(
    node_id: str,
    data: dict[str, Any],
    context: dict[str, Any],
    *,
    retry_call_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Connector 节点：读连接器 → 拼请求 → HTTP 调用 → 落调用记录。

    data 带 action_id/action_code 走连接器动作分支（method/path 从动作取 + 入参 schema 校验）；
    未带保持 REST 裸调（旧工作流零回归）。async_mode=true 发请求即返回 call_id 等回调。

    出站幂等：动作 idempotent=True 时执行前生成/复用幂等键（data.idempotency_key 优先），
    同步模式按同 key 成功记录去重——命中则重放不再真实外呼；键随 ConnectorCall 落库，
    真实外呼时同值随 Idempotency-Key 请求头发给外部系统（响应丢失重试时外部可据此去重）。
    并发同 key 双写由 success 行部分唯一索引判负，败者回查采纳胜者响应（IntegrityError 兜底）。

    retry_call_id：失败调用重试时传原记录 id，成功/失败结果就地回写该记录而非新增。
    """
    import time as _time
    from uuid import UUID

    from src.core.audit import log_audit
    from src.crud.connector_action_repository import ConnectorActionRepository
    from src.crud.connector_grant_repository import ConnectorActionGrantRepository
    from src.crud.connector_repository import (
        ConnectorCallRepository,
        ConnectorRepository,
    )
    from src.infra.database import AsyncSessionLocal

    # 调用模式：sync / async（发出去即返回）/ async_wait（挂起等回调）。
    # 兼容旧字段：wait_for_callback > async_mode > sync。
    raw_mode = str(data.get("mode") or "").strip()
    if raw_mode in ("sync", "async", "async_wait"):
        invoke_mode = raw_mode
    elif bool(data.get("wait_for_callback", False)):
        invoke_mode = "async_wait"
    elif bool(data.get("async_mode", False)):
        invoke_mode = "async"
    else:
        invoke_mode = "sync"
    async_mode = invoke_mode == "async"
    wait_for_callback = invoke_mode == "async_wait"
    effective_async_mode = async_mode

    callback_cfg = data.get("callback")
    if not isinstance(callback_cfg, dict):
        callback_cfg = {}
    try:
        callback_timeout_seconds = int(
            callback_cfg.get("timeout_seconds", data.get("callback_timeout", 3600))
        )
    except (TypeError, ValueError):
        callback_timeout_seconds = 3600
    callback_ref_default = (
        str(callback_cfg.get("output_ref", data.get("callback_ref", "callback_payload")))
        .strip()
        or "callback_payload"
    )

    callback_id: str | None = None
    callback_token: str | None = None
    callback_token_hash: str | None = None
    callback_url: str | None = None
    callback_ref = callback_ref_default
    callback_expires_at: Any = None
    callback_uuid: uuid.UUID | None = None
    callback_execution_id: uuid.UUID | None = None
    # 流程归属：由 execute_workflow 播种的 context 键（run 链路过 workflow_id 时
    # 注入）；裸直调/重试（context 空）无此键 → workflow_uuid=None → 授权闸跳过（零回归）。
    # 注：仅落 workflow_id 归因——workflow 行先于执行已存在（FK 安全）；execution_id 列
    # 不动（execution 行在 run 结束后才落，执行中写会撞 FK）。
    # 续跑恢复的 context 经 checkpoint JSON 序列化已是 str；宽容转回 UUID——gate 的 grant
    # 查询与 denied/成功落库均以 UUID 绑列，str 会触发 SQLAlchemy 类型错误（'str'.hex）。
    _wf_uuid = context.get("_usage_workflow_id")
    workflow_uuid: uuid.UUID | None = None
    if _wf_uuid:
        try:
            workflow_uuid = uuid.UUID(str(_wf_uuid))
        except (ValueError, TypeError):
            workflow_uuid = None
    connector_id_raw = str(data.get("connector_id") or "").strip()
    action_id_raw = str(data.get("action_id") or "").strip()
    action_code_raw = str(data.get("action_code") or "").strip()
    try:
        connector_uuid = UUID(connector_id_raw)
    except (ValueError, TypeError):
        connector_uuid = None

    start = _time.monotonic()
    status = "ok"
    error_msg = ""
    result_text = ""
    http_status = None
    request_body: dict[str, Any] = {}
    response_payload = None
    raw_text = ""
    resp_content_type = ""
    action_id = None
    action_code = None
    idempotency_key: str | None = None
    replay = None

    try:
        if connector_uuid is None:
            return {
                "node_id": node_id,
                "type": "connector",
                "status": "error",
                "error": "连接器不存在",
            }

        async with AsyncSessionLocal() as db:
            connector = await ConnectorRepository(db).get_by_id(connector_uuid)
            if connector is None:
                return {
                    "node_id": node_id,
                    "type": "connector",
                    "status": "error",
                    "error": "连接器不存在",
                }

            # 动作解析：按 action_id/action_code 加载动作，校验归属连接器
            action = None
            if action_id_raw or action_code_raw:
                arepo = ConnectorActionRepository(db)
                try:
                    action = (
                        await arepo.get_by_id(UUID(action_id_raw))
                        if action_id_raw
                        else await arepo.get_by_code(action_code_raw)
                    )
                except ValueError:
                    action = None
                if action is None:
                    return {
                        "node_id": node_id,
                        "type": "connector",
                        "status": "error",
                        "error": "动作不存在",
                    }
                if action.connector_id != connector_uuid:
                    return {
                        "node_id": node_id,
                        "type": "connector",
                        "status": "error",
                        "error": "动作不属于该连接器",
                    }
                action_id = action.id
                action_code = action.code

            if wait_for_callback:
                if workflow_uuid is None:
                    return {
                        "node_id": node_id,
                        "type": "connector",
                        "status": "error",
                        "error": "等待回调需要工作流归属",
                    }
                try:
                    callback_execution_id = uuid.UUID(
                        str(context.get("_usage_execution_id") or "")
                    )
                except (ValueError, TypeError):
                    return {
                        "node_id": node_id,
                        "type": "connector",
                        "status": "error",
                        "error": "等待回调需要 execution_id",
                    }
                import secrets
                from datetime import datetime as _dt
                from datetime import timedelta as _td

                from src.core.config import settings as _settings

                callback_uuid = uuid.uuid4()
                callback_id = str(callback_uuid)
                callback_token = secrets.token_urlsafe(32)
                callback_token_hash = hashlib.sha256(
                    callback_token.encode("utf-8")
                ).hexdigest()
                callback_url = (
                    f"{_settings.public_base_url.rstrip('/')}"
                    f"/api/v1/workflow-callbacks/{callback_id}"
                )
                timeout_seconds = max(
                    10, min(callback_timeout_seconds, 7 * 24 * 3600)
                )
                callback_ref = callback_ref_default
                callback_expires_at = _dt.now() + _td(seconds=timeout_seconds)
                # 供节点 params/body 用 {{callback_url}} / {{callback_token}} 渲染
                context["callback_id"] = callback_id
                context["callback_url"] = callback_url
                context["callback_token"] = callback_token

            # 渲染业务参数；动作分支按 params_schema 校验求值，裸调则原样透传
            params = data.get("params") or []
            # 模型字段为 Column[Any]，显式 Any 抑制类型推断
            field_map: Any = connector.field_map or {}
            rendered_params = []
            for p in params:
                if not isinstance(p, dict):
                    continue
                name = (p.get("name") or "").strip()
                if not name:
                    continue
                rendered_params.append((name, _render(p.get("value") or "", context)))
            body_values: dict[str, Any] = {}
            if action is not None:
                body_values, verr = _validate_action_params(action.params_schema, rendered_params)
                if verr:
                    return {
                        "node_id": node_id,
                        "type": "connector",
                        "status": "error",
                        "error": f"动作参数校验失败：{verr}",
                    }
            else:
                body_values = dict(rendered_params)
            for name, value in body_values.items():
                body_key = field_map.get(name, name) if field_map else name
                request_body[body_key] = value

            # raw callback token 只用于本次出站请求与渲染；持久化/checkpoint 中用掩码，
            # 避免 ConnectorCall/pending_info 泄露 token。
            stored_request_body = request_body
            if wait_for_callback and callback_token:
                stored_request_body = {
                    key: ("***" if value == callback_token else value)
                    for key, value in request_body.items()
                }
                context.pop("callback_token", None)

            # method/path：动作分支从动作取（path 支持 {参数} 占位替换）；裸调沿用节点配置
            if action is not None:
                method = (action.method or "POST").upper()
            else:
                method = (data.get("method") or "POST").upper()
            if connector.type == "rest":
                tpl = (action.path or "") if action is not None else (data.get("path") or "")
                path = _render(tpl, context).strip()
                if action is not None:
                    for name, value in body_values.items():
                        path = path.replace("{" + name + "}", str(value))
                base = (connector.base_url or "").rstrip("/")
                url = base + (path if path.startswith("/") else f"/{path}" if path else "")
            else:
                # webhook 单端点：整 URL=base_url，保持 POST 语义（动作只记录语义/分级）
                method = "POST"
                url = connector.base_url or ""

            headers = _connector_headers(connector.auth_type or "", connector.auth_config or {})

            # 出站幂等：仅幂等动作生成/复用幂等键，并按同 key 成功记录去重——
            # 命中则重放不再真实外呼；失败记录不进守卫（重试/换场景正是要重跑）。
            # 异步模式仍落键供回调成功后去重，但本次照常外呼（回调后按键去重）。
            if action is not None and action.idempotent:
                idempotency_key = str(data.get("idempotency_key") or "").strip() or None
                if not idempotency_key:
                    idempotency_key = _derive_idempotency_key(
                        connector_uuid, action.code, request_body
                    )
                if not async_mode and not wait_for_callback:
                    replay = await ConnectorCallRepository(db).find_success_by_key(
                        connector_uuid, action.code, idempotency_key
                    )

            if replay is None:
                # SSRF 防护：发请求前校验目标地址（复用 HTTP 节点同一校验逻辑）
                await asyncio.to_thread(_validate_url, url)

                # 动作级授权闸：放在幂等去重之后、真实外呼之前——纯缓存重放不经此处，
                # 只拦将要发生的真实外呼。read 放行；write/destructive 须命中该
                # (workflow, connector, action) 授权且 max_danger 覆盖动作分级才放行。
                # 无流程归属（裸直调）或失败重试（retry_call_id）跳过闸（零回归）。
                danger = (action.danger or "read") if action is not None else "read"
                if (
                    action is not None
                    and workflow_uuid is not None
                    and retry_call_id is None
                    and danger != "read"
                ):
                    grant = await ConnectorActionGrantRepository(db).get(
                        workflow_uuid, connector_uuid, action.code
                    )
                    if grant is None or not _danger_covered(grant.max_danger, danger):
                        if wait_for_callback:
                            # 等待回调不做授权挂起：挂起后重跑会丢失本次 raw token
                            return {
                                "node_id": node_id,
                                "type": "connector",
                                "status": "error",
                                "error": "等待回调的写动作需要预先授权",
                            }
                        # 值守流程（usage_ctx.hitl 已播键）动作缺授权 → 分流挂起待审：
                        # 转挂起待审（kind=connector_action），不落 denied 不外呼，等人工审批；
                        # 无人值守面走下方立即拒绝（闸对外，落 denied 记录 + 审计）。
                        if context.get("_usage_hitl"):
                            return _connector_pending_step(
                                node_id,
                                connector_id=connector_id_raw,
                                connector_name=str(getattr(connector, "name", "") or ""),
                                action_code=str(action.code or ""),
                                action_id=str(action_id) if action_id else "",
                                danger=danger,
                                request_body=stored_request_body,
                                idempotency_key=idempotency_key,
                            )
                        # 被拒：不产生任何外呼；落 denied 记录（含流程/执行归因）+ 审计，
                        # 返回固定文案 step。落库失败不改变拒绝结论（闸不对外）。
                        denied_ms = int((_time.monotonic() - start) * 1000)
                        logger.warning(
                            "连接器动作被流程授权拒绝: node=%s workflow=%s connector=%s "
                            "action=%s danger=%s",
                            node_id,
                            workflow_uuid,
                            connector_uuid,
                            action.code,
                            danger,
                        )
                        try:
                            async with AsyncSessionLocal() as adb:
                                denied_call = await ConnectorCallRepository(adb).create(
                                    {
                                        "connector_id": connector_uuid,
                                        "workflow_id": workflow_uuid,
                                        "action_id": action_id,
                                        "action_code": action_code,
                                        "idempotency_key": idempotency_key,
                                        "status": "denied",
                                        "request_payload": stored_request_body,
                                        "error": _ACTION_DENIED_TEXT,
                                        "duration_ms": denied_ms,
                                    }
                                )
                                await log_audit(
                                    adb,
                                    user_id=context.get("_usage_user_id"),
                                    action="connector_action_denied",
                                    resource="connector_call",
                                    resource_id=str(denied_call.id),
                                    detail=(
                                        f"workflow={workflow_uuid} "
                                        f"connector={connector_uuid} "
                                        f"action={action.code} danger={danger} 未授权拒绝"
                                    ),
                                    status="denied",
                                )
                                await adb.commit()
                        except Exception:
                            logger.exception("连接器动作被拒记录落库失败: node=%s", node_id)
                        return {
                            "node_id": node_id,
                            "type": "connector",
                            "status": "denied",
                            "result": _ACTION_DENIED_TEXT,
                            "outputs": {"status": "denied", "reason": _ACTION_DENIED_TEXT},
                            "error": _ACTION_DENIED_TEXT,
                            "connector_id": connector_id_raw,
                            "duration_ms": denied_ms,
                        }

                if (
                    wait_for_callback
                    and callback_uuid is not None
                    and callback_execution_id is not None
                ):
                    from src.crud.workflow_callback_repository import (
                        WorkflowCallbackRepository,
                    )

                    try:
                        async with AsyncSessionLocal() as cb_db:
                            await WorkflowCallbackRepository(cb_db).create(
                                {
                                    "id": callback_uuid,
                                    "execution_id": callback_execution_id,
                                    "workflow_id": workflow_uuid,
                                    "node_id": node_id,
                                    "token_hash": callback_token_hash,
                                    "status": "pending",
                                    "result_status": "success",
                                    "ref": callback_ref,
                                    "expires_at": callback_expires_at,
                                    "callback_count": 0,
                                }
                            )
                            await cb_db.commit()
                    except Exception:
                        logger.exception("回调记录创建失败: node=%s", node_id)
                        return {
                            "node_id": node_id,
                            "type": "connector",
                            "status": "error",
                            "error": "回调记录创建失败",
                        }

                import httpx

                try:
                    limit = int(data.get("truncate_limit") or 2000)
                except (TypeError, ValueError):
                    limit = 2000
                async with httpx.AsyncClient(timeout=30) as client:
                    # 幂等键出站：与落库键同值发 Idempotency-Key 头，供外部系统侧去重——
                    # 本地同 key 回查只在"记录已成功"时拦截；外部先成功但响应丢失时重试仍会
                    # 真实外呼，靠该头让外部认出重复。发送前现拼，不改上方认证头 headers 本身。
                    resp = await client.request(
                        method,
                        url,
                        headers={
                            **headers,
                            **({"Idempotency-Key": idempotency_key} if idempotency_key else {}),
                        },
                        json=request_body,
                    )
                    raw_text = resp.text
                    resp_content_type = resp.headers.get("content-type", "")
                    result_text = raw_text[: max(0, limit)]
                    http_status = resp.status_code
                response_payload = result_text
            else:
                # 幂等重放命中：直接复用既有成功记录的响应/状态，不再真实外呼
                http_status = replay.http_status
                response_payload = replay.response_payload
                result_text = replay.response_payload or ""
                raw_text = ""
                resp_content_type = ""
    except Exception:
        logger.exception("连接器调用失败: node=%s connector=%s", node_id, connector_id_raw)
        status = "error"
        error_msg = "连接器调用失败"

    duration_ms = int((_time.monotonic() - start) * 1000)

    # 远程响应可能回显 callback_token，落库前掩码
    stored_response_payload = response_payload
    if wait_for_callback and callback_token and isinstance(response_payload, str):
        stored_response_payload = response_payload.replace(callback_token, "***")

    if wait_for_callback and callback_uuid is not None and status != "ok":
        try:
            from src.crud.workflow_callback_repository import WorkflowCallbackRepository

            async with AsyncSessionLocal() as cb_db:
                await WorkflowCallbackRepository(cb_db).set_status(
                    callback_uuid, "failed", completed=True
                )
        except Exception:
            logger.exception("回调记录失败状态回写失败: node=%s", node_id)

    # 提取关联工单号（如有）：供异步回调后回写工单状态
    ticket_no = request_body.get("ticket_no")
    ticket_no = str(ticket_no) if ticket_no else None

    # 异步模式：请求已受理即返回，落 pending 记录等待外部回调
    if effective_async_mode and status == "ok":
        import secrets

        callback_token = secrets.token_urlsafe(24)
        try:
            async with AsyncSessionLocal() as db:
                call = await ConnectorCallRepository(db).create(
                    {
                        "connector_id": connector_uuid,
                        "workflow_id": workflow_uuid,
                        "action_id": action_id,
                        "action_code": action_code,
                        "idempotency_key": idempotency_key,
                        "status": "pending",
                        "callback_token": callback_token,
                        "ticket_no": ticket_no,
                        "request_payload": stored_request_body,
                        "http_status": http_status,
                        "duration_ms": duration_ms,
                    }
                )
                await db.commit()
                call_id = str(call.id)
        except Exception:
            logger.exception("连接器异步调用记录落库失败: node=%s", node_id)
            return {
                "node_id": node_id,
                "type": "connector",
                "status": "error",
                "error": "连接器调用记录创建失败",
            }
        return {
            "node_id": node_id,
            "type": "connector",
            "status": "ok",
            "result": call_id,
            "outputs": {"call_id": call_id, "status": "pending"},
            "async": True,
            "connector_id": connector_id_raw,
            "duration_ms": duration_ms,
        }

    # 同步模式：写 success/failed 记录（独立会话；失败不影响执行返回）。
    # 重试（retry_call_id）就地回写原记录不新增；幂等重放命中不重复落记录。
    assert connector_uuid is not None  # 上方 connector_uuid None 均已提前返回错误
    call_status = "success" if status == "ok" else "failed"
    try:
        async with AsyncSessionLocal() as db:
            repo = ConnectorCallRepository(db)
            if retry_call_id is not None:
                existing = await repo.get_by_id(retry_call_id)
                if existing is not None:
                    existing.status = call_status
                    existing.http_status = http_status
                    existing.response_payload = stored_response_payload
                    existing.error = error_msg or None
                    existing.duration_ms = duration_ms
                    if idempotency_key:
                        existing.idempotency_key = idempotency_key
                await db.commit()
            elif replay is None:
                try:
                    await repo.create(
                        {
                            "connector_id": connector_uuid,
                            "workflow_id": workflow_uuid,
                            "action_id": action_id,
                            "action_code": action_code,
                            "idempotency_key": idempotency_key,
                            "status": call_status,
                            "ticket_no": ticket_no,
                            "request_payload": stored_request_body,
                            "response_payload": stored_response_payload,
                            "http_status": http_status,
                            "error": error_msg or None,
                            "duration_ms": duration_ms,
                        }
                    )
                    await db.commit()
                except IntegrityError:
                    # 并发同 key 双写判负：success 行部分唯一索引冲突——回查胜者已落 success
                    # 并采纳其响应当次返回（不新增、不报错，输出与去重重放一致）。只包
                    # create+commit，retry 就地回写与重放路径不误吞前置校验逻辑。
                    await db.rollback()
                    winner = await repo.find_success_by_key(
                        connector_uuid, action_code or "", idempotency_key or ""
                    )
                    if winner is not None:
                        http_status = winner.http_status
                        response_payload = winner.response_payload
                        result_text = winner.response_payload or ""
                        raw_text = ""
                        resp_content_type = ""
                        call_status = "success"
                    else:
                        # 罕见：胜者尚未提交成行，无法重放——按本次调用结果落库失败处理
                        logger.exception("幂等并发冲突但无既有成功记录: node=%s", node_id)
    except Exception:
        logger.exception("连接器调用记录落库失败: node=%s", node_id)

    # 等待回调：出站成功且已记录 ConnectorCall 后挂起，等远程系统回调再续跑
    if wait_for_callback and status == "ok" and callback_id is not None:
        return {
            "node_id": node_id,
            "type": "connector",
            "status": "awaiting",
            "kind": "callback",
            "mode": "input",
            "callback_id": callback_id,
            "callback_url": callback_url or "",
            "expires_at": (
                callback_expires_at.isoformat() if callback_expires_at else ""
            ),
            "ref": callback_ref,
            "outputs": [],
            "prompt": "等待远程任务回调",
            "label": f"等待回调：{action_code or connector_id_raw}",
            "result": "",
            "connector_id": connector_id_raw,
            "duration_ms": duration_ms,
        }

    # content-type 为 json 且开关开 → 顶层字段并入 outputs（body/status_code 保留）
    outputs: dict[str, Any] = {"body": result_text, "status_code": http_status}
    if status == "ok" and bool(data.get("parse_json", True)):
        parsed = _parse_json_response(raw_text, resp_content_type)
        if parsed:
            outputs = {**outputs, **{k: v for k, v in parsed.items() if k not in outputs}}

    return {
        "node_id": node_id,
        "type": "connector",
        "status": status,
        "result": result_text if status == "ok" else error_msg,
        "outputs": outputs,
        "status_code": http_status,
        "connector_id": connector_id_raw,
        "duration_ms": duration_ms,
        **({"error": error_msg} if status == "error" else {}),
    }
