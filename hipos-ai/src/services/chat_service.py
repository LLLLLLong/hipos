"""对话业务逻辑层 —— 消息构建、技能注入、历史压缩/加载、预处理管线、写后处理。

函数从 src/api/v1/chat.py 迁移而来，供路由层复用（模块间不跨 api.v1 层依赖）。
"""

import json
import logging
import re
import shutil
import tempfile
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.agent.chart_renderer import render_digest_charts
from src.agent.react_agent import SYNTHETIC_ANSWERS, ReActAgent
from src.agent.sandbox import workspace_var
from src.agent.tools import register_analysis_tools
from src.core.guardrails import guard
from src.core.token_tracker import get_session_budget_stats, log_usage
from src.crud.conversation_repository import ConversationRepository
from src.crud.document_repository import DocumentRepository
from src.crud.skill_execution_repository import log_skill_executions
from src.gateway.enhanced import EnhancedGateway
from src.gateway.smart_router import _route_internal
from src.models.audit_log import AuditLog
from src.models.conversation import Conversation
from src.models.skill import Skill
from src.models.system_config import SystemConfig
from src.models.user import User
from src.prompts.loader import render_skill_prompt
from src.schemas.chat import ChatRequest

logger = logging.getLogger(__name__)

# ── 常量 ──
COMPRESS_KEEP = 6  # 压缩时保留最近 N 条消息
SUMMARIZE_MAX_CHARS = 200  # 历史摘要每条截断长度
TITLE_MAX_LEN = 30  # 自动标题最大长度
PLAN_MAX_LEN = 300  # 方案推理文本截断长度（思考过程第一段）
_PLAN_PROMPT = (
    "你是数据分析执行规划。用户上传了数据并提出任务。请先用中文给出：\n"
    "1. 任务理解（一句话）\n"
    "2. 执行方案（2-4 步，简洁明确，说明读什么、怎么分析、是否出图）\n"
    "只输出方案本身，不要调用任何工具，不要多余寒暄。"
)
# 匹配 @技能名：首字符为 Unicode 字母/数字（非下划线），后续可含下划线/连字符；
# 负向断言避免误提取 me@example.com 中的 example
SKILL_MENTION_RE = re.compile(r"(?<!\w)@([^\W_][\w-]*)")

# ── Agent 工具轮模型档位 ──
# 工具执行轮默认 V4 快档：v4 系思考默认开启，官方工具样式要求子轮 assistant 消息回传
# reasoning_content（react_agent 循环内已 echo，缺之 400）。选定 deepseek-v4-flash 让
# 默认 agent 的方案与工具循环同一模型、全档走思考；重型推理档（deepseek-v4-pro / o1/o3/o4）
# 作方案档时，工具「读/算/写」仍落到 v4-flash，不让最慢档进多轮循环（见 _tool_loop_model）。
AGENT_TOOL_MODEL = "deepseek-v4-flash"


def _is_reasoner_model(model: str) -> bool:
    """模型是否属推理档（reasoner 标记 / deepseek-v4 思考默认开 / thinking 后缀 / o1 o3 o4 前缀，
    与前端口径一致；semantic_cache._is_reasoning_model 同步，改动须两处一致）。

    v4 推理档 = 思考默认开启：语义缓存拒绝、前端按「思考中」措辞；重型推理档
    （deepseek-v4-pro / o1/o3/o4）不进多轮工具循环（工具档见 _tool_loop_model）。
    """
    lowered = model.lower()
    return (
        "reasoner" in lowered
        or "deepseek-v4" in lowered
        or "thinking" in lowered
        or lowered.startswith(("o1", "o3", "o4"))
    )


def _tool_loop_model(model: str) -> str:
    """ReAct 工具循环应使用的模型：推理档收敛到 AGENT_TOOL_MODEL（v4-flash），非推理档原样透传。

    默认 deepseek-v4-flash 时工具档即自身；重型推理档（deepseek-v4-pro / o1/o3/o4）作方案档
    时不进多轮循环。方案/思考推理仍走入参 model（重型推理档留在 _plan_analysis）。
    """
    return AGENT_TOOL_MODEL if _is_reasoner_model(model) else model


def build_messages(request: ChatRequest) -> list[dict[str, str]]:
    """从 ChatRequest 提取 {'role', 'content'} 消息列表。

    Args:
        request: 前端发来的聊天请求。

    Returns:
        list[dict]: [{"role": "...", "content": "..."}, ...]
    """
    return [{"role": m.role, "content": m.content} for m in request.messages]


async def inject_skills(
    user_text: str,
    db: AsyncSession,
    skill_variables: dict[str, Any] | None = None,
    installed_names: set[str] | None = None,
    user_id: uuid.UUID | None = None,
) -> list[dict[str, str]]:
    """扫描用户输入中的 @技能名，从 DB 注入对应的系统提示词。

    Args:
        user_text: 用户输入的文本。
        db: 数据库会话（查询技能 system_prompt 用）。
        skill_variables: {"@技能名": {"变量名": 填值}}，有值时渲染 instructions。
        installed_names: 已安装技能名集合；提供时仅注入集合内的技能
            （技能页关闭后不再注入）。
        user_id: 当前用户 UUID；非 None 时对实际激活的技能写 skill_executions
            （技能激活埋点，仅聊天注入路径触发；失败不阻断对话）。

    Returns:
        list[dict]: 注入的 system 消息列表（可能为空）。
    """
    matches = SKILL_MENTION_RE.findall(user_text)
    if not matches:
        return []

    wanted = [m for m in matches if installed_names is None or m in installed_names]
    if not wanted:
        return []

    # 技能缺失/加载失败仅记日志，返回空不阻断对话
    try:
        r = await db.execute(
            select(
                Skill.name, Skill.skill_id, Skill.code,
                Skill.system_prompt, Skill.when_to_use,
            ).where(
                or_(Skill.name.in_(wanted), Skill.skill_id.in_(wanted))
            )
        )
        # name 与 skill_id 双键注册，@技能名 / @sk-xxx 均可命中（loader 旧语义）；
        # hit 记录每个键最终命中的技能 (skill_id, code)，与 prompts 同序同源，
        # 供埋点精确还原"实际激活"（同名/同 id 覆盖时与渲染一致）
        prompts: dict[str, str] = {}
        whens: dict[str, str] = {}
        hit: dict[str, tuple[str, str]] = {}
        for row_name, row_id, code, sysp, wtu in r.all():
            text = sysp or ""
            for key in (row_name, row_id):
                prompts[key] = text
                whens[key] = wtu or ""
                hit[key] = (row_id, code or "")
    except Exception:
        logger.warning("技能加载失败: @%s", ",".join(wanted), exc_info=True)
        return []

    parts = []
    for name in matches:
        instructions = prompts.get(name)
        if instructions is None:
            continue
        if skill_variables and name in skill_variables:
            instructions = render_skill_prompt(instructions, skill_variables.get(name) or {})
        wtu = whens.get(name)
        # 适用场景让模型自决"何时用此技能"；为空则保持原注入形态不加行
        if wtu:
            parts.append(f"\n\n[技能「{name}」已激活]\n适用场景：{wtu}\n{instructions}")
        else:
            parts.append(f"\n\n[技能「{name}」已激活]\n{instructions}")

    # 技能激活埋点：只在实际聊天注入路径记录；对命中的已注入技能（去重）各写一条
    if user_id is not None and parts:
        try:
            seen: dict[str, str] = {}
            for key in matches:
                row = hit.get(key)
                if row:
                    seen.setdefault(row[0], row[1])  # 同技能多次 @ 只记一条
            if seen:
                await log_skill_executions(db, [
                    {"skill_id": sid, "code": code, "source": "chat", "user_id": user_id}
                    for sid, code in seen.items()
                ])
        except Exception:
            logger.warning("技能执行埋点写入失败（不影响对话）", exc_info=True)

    return [{"role": "system", "content": "".join(parts)}] if parts else []


def compress_messages(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    """对话历史压缩：token 超出阈值时将旧消息替换为摘要。

    Args:
        messages: 完整消息列表。

    Returns:
        list[dict]: 压缩后的消息列表（历史替换为 system 摘要 + 最近 N 条）。
    """
    # 估算 token 数（粗略：每 4 字符 ≈ 1 token）
    if (
        sum(len(m.get("content", "")) // 4 for m in messages) <= 4000
        or len(messages) <= 8  # 条数太少时不值得压缩
    ):
        return messages

    # 分离旧消息和最近消息
    older = messages[:-COMPRESS_KEEP]
    recent = messages[-COMPRESS_KEEP:]

    # 构造摘要输入：旧消息转「角色: 内容」片段，供摘要拼接
    parts = [
        f"[{'用户' if m['role'] == 'user' else '助手'}]: "
        f"{m.get('content', '')[:SUMMARIZE_MAX_CHARS]}"
        for m in older
        if m.get("content")
    ]
    if not parts:
        return recent

    # 摘要上限 10 条旧消息，避免摘要过长
    return [{"role": "system", "content": "对话历史摘要：\n" + "\n".join(parts[-10:])}] + recent


async def load_history(
    conversation_id: str | None, db: AsyncSession, user_id: uuid.UUID | None = None
) -> list[dict[str, str]]:
    """从 DB 加载对话历史消息，转换为 OpenAI 格式。

    Args:
        conversation_id: 对话 UUID 字符串，None 表示无历史。
        db: 数据库会话。
        user_id: 对话归属用户 ID；非 None 时仅加载属于该用户的历史，
            跨用户访问返回空历史（与 persist 的静默跳过语义一致）。

    Returns:
        list[dict]: [{"role": "...", "content": "..."}, ...]
    """
    if not conversation_id:
        return []
    try:
        conv_id = uuid.UUID(conversation_id)
    except ValueError:
        return []

    conditions = [Conversation.id == conv_id, Conversation.is_deleted.is_(False)]
    if user_id is not None:
        conditions.append(Conversation.user_id == user_id)
    result = await db.execute(
        select(Conversation).where(*conditions).options(selectinload(Conversation.messages))
    )
    conv = result.scalar_one_or_none()
    if not conv:
        return []

    # 稳定排序（created_at,id）：relationship 加载无序，缺序会导致 LLM 上下文错乱
    history = []
    for m in sorted(
        (conv.messages or []),
        key=lambda m: (str(m.created_at or ""), str(m.id)),
    ):
        if not m.is_deleted:
            history.append({"role": m.role, "content": m.content or ""})
    return history


async def setup_request(
    request: ChatRequest,
    db: AsyncSession,
    model_override: str | None = None,
    user: User | None = None,
) -> tuple[list[dict[str, str]], str, str, dict[str, Any]]:
    """统一预处理管线：加载历史 → 构建消息 → 注入技能 → 审查 → 路由。

    Args:
        request: ChatRequest 入参。
        db: 数据库会话。
        model_override: 强制指定模型（可选）。
        user: 当前用户，用于校验对话历史归属（跨用户访问返回空历史）。

    Returns:
        tuple: (消息列表, 用户文本, 选中的模型, 路由决策信息)
    """
    # 1. 加载对话历史 + 当前消息（按归属校验，防止越权读取他人对话）
    history = await load_history(
        request.conversation_id,
        db,
        user_id=(user.id if user else None),
    )
    msgs = compress_messages(history + build_messages(request))
    user_text = msgs[-1]["content"] if msgs else ""

    # 2. 注入技能（@技能名，含变量渲染）；仅注入 DB 中已安装且激活的技能
    r = await db.execute(
        select(Skill.name).where(Skill.is_installed.is_(True), Skill.is_active.is_(True))
    )
    installed_names = {row[0] for row in r.all()}
    skill_msgs = await inject_skills(
        user_text, db, request.skill_variables, installed_names=installed_names,
        user_id=user.id if user else None,
    )
    if skill_msgs:
        msgs = skill_msgs + msgs

    # 3. 内容审查：审查全部用户提交消息（历史消息写入时已审查），
    #    避免前置 system 注入指令绕过仅对最后一条消息的检查
    for m in build_messages(request):
        result = guard(m["content"])
        if not result.passed:
            raise HTTPException(status_code=400, detail=result.message)

    # 4. 智能路由（只执行一次：同时拿到选中模型与完整决策信息，
    #    避免二次路由在 override 场景下 info["model"] 与 resolved 不一致）
    # 数据分析 agent（agent_mode）定档 default：任务提示天然含「分析/统计」等命中 complex
    # 的字眼会升 complex 档（重型 v4-pro/o1/o3/o4），而三场景双模型对照实测该任务档 chat
    # 质量持平、延迟快 2-3 倍（重型静默思考耗时为因）。显式 model_override 仍是最高优先级。
    force_tier = "default" if request.agent_mode and model_override is None else None
    info = await _route_internal(
        msgs, default_model=model_override, db=db, force_tier=force_tier
    )
    return msgs, user_text, info["model"], info


# ── 会话级成本预算（仅会话级 chat/agent 两路径；workflow/后台不参与） ──

SESSION_BUDGET_WARN_PCT = 80.0  # 达到上限 80% 注入"预算将尽"提示让模型收尾
# 超限/将尽文案统一中文约定（不暴露内部异常；X 为美元，与 cost_estimate 同币种）
_BUDGET_OVER_MSG = (
    "本会话已达成本上限（已用 $%.4f / 上限 $%.4f），本次未执行生成。"
    "请新建会话继续，或联系管理员调整预算。"
)


def budget_over_message(budget: dict[str, Any]) -> str:
    """超限时给用户的固定提示文案（含金额，便于理解为何被拦）。"""
    return _BUDGET_OVER_MSG % (budget["used"], budget["limit"])


def _budget_inject_text(budget: dict[str, Any] | None) -> str | None:
    """预算启用时生成注入 system prompt 的会话成本行；关/无会话返回 None 不注入。"""
    if not budget:
        return None
    note = (
        f"[会话成本预算] 本会话已用 ${budget['used']:.4f}，"
        f"上限 ${budget['limit']:.4f}，剩余 ${budget['remaining']:.4f}。"
    )
    if budget["over_limit"]:
        note += " 预算已耗尽，请立即停止生成并如实告知用户需新建会话。"
    elif budget["warn"]:
        note += " 会话预算将尽，请尽快收尾完成当前任务，不要继续调用工具或扩展输出。"
    return note


async def session_budget_state(
    db: AsyncSession,
    conversation_id: str | uuid.UUID | None,
    user_id: uuid.UUID | None = None,
) -> dict[str, Any] | None:
    """查询某会话的预算状态。

    缺省语义（关）：conversation_id 为空/非法、system_config 无该行、
    chat_budget_per_session 为 None/0 → 返回 None（不限额不注入不提醒）。
    启用时返回 {enabled, used, limit, remaining, over_limit, warn, pct}，
    其中 used 为本请求开始前该会话的累计成本（会话归属列引入起计入；历史行无归属不回溯）。

    Args:
        db: 数据库会话。
        conversation_id: 会话 UUID（字符串或 UUID）。
        user_id: 会话属主用户 UUID —— 累计按（conversation_id, user_id）过滤，
            防冒用他人会话 id 污染预算/越权读成本（网关记账行 user_id 为真实认证用户）。

    Returns:
        预算状态字典；预算关时 None。
    """
    if not conversation_id:
        return None
    try:
        conv_id = uuid.UUID(str(conversation_id))
    except ValueError:
        return None
    cfg = await db.get(SystemConfig, 1)
    limit = cfg.chat_budget_per_session if cfg else None
    if limit is None or float(limit) <= 0:
        return None
    used = float(
        (await get_session_budget_stats(db, conv_id, user_id=user_id))["cost"]
    )
    over = used >= float(limit)
    remaining = round(max(0.0, float(limit) - used), 6)
    pct = round(used / float(limit) * 100, 1) if limit else 0.0
    return {
        "enabled": True,
        "used": used,
        "limit": float(limit),
        "remaining": remaining,
        "over_limit": over,
        "warn": (not over and pct >= SESSION_BUDGET_WARN_PCT),
        "pct": pct,
    }


def _conversation_uuid(conversation_id: str | None) -> uuid.UUID | None:
    """conversation_id → UUID（非法返回 None，记账归属跳过）。"""
    if not conversation_id:
        return None
    try:
        return uuid.UUID(str(conversation_id))
    except ValueError:
        return None


# ── Agent 模式（数据分析） ───────────────────────────────

ANALYSIS_TOOLS = ("python_exec", "file_read", "file_write")


async def _plan_analysis(
    gateway: EnhancedGateway,
    user_input: str,
    model: str,
    on_delta: Callable[[str], Awaitable[None]] | None = None,
) -> str:
    """方案推理：工具循环前让 LLM 产出任务理解与执行方案（纯文本，不调工具）。

    DeepSeek 工具模式不返回 reasoning_content，思考过程缺真正的推理段；
    用一次独立纯文本调用生成方案，展示在思考过程顶部并注入执行上下文。

    方案是模型最先产出的内容，若等整段生成完才外发，前端思考区会一直空转等结果。
    故按内容增量经 on_delta 实时回调外发（前端随生成逐字出现）；on_delta 为 None
    （非流式调用方）时退化为原行为——只返回整段文本，不回调。

    Args:
        gateway: 模型网关。
        user_input: 用户任务文本。
        model: 当前模型名（必须显式传入，否则网关降级链为空直接失败）。
        on_delta: 每产出一段方案文本时的异步回调（接收增量 str）。

    Returns:
        str: 方案文本（失败或空返回空串，主流程降级跳过）。
    """
    messages = [
        {"role": "system", "content": _PLAN_PROMPT},
        {"role": "user", "content": user_input},
    ]
    parts: list[str] = []
    streamed = 0  # 已实时外发的字符数：封顶 PLAN_MAX_LEN，避免思考区超出正文截断上限
    try:
        async for chunk in gateway.stream(messages=messages, model=model):
            if chunk.get("type") == "content":
                delta = chunk.get("delta", "")
                if delta:
                    parts.append(delta)
                    if on_delta is not None and streamed < PLAN_MAX_LEN:
                        piece = delta[: PLAN_MAX_LEN - streamed]
                        await on_delta(piece)
                        streamed += len(piece)
    except Exception:
        logger.warning("方案推理失败，跳过（不影响主流程）", exc_info=True)
        return ""
    text = "".join(parts).strip()
    return text[:PLAN_MAX_LEN]


def _analysis_system_prompt() -> str:
    """数据分析 Agent 的系统提示词：读数据 → 分析 → 摘要出图 → 收敛结论。

    出图走「摘要内嵌图」契约：模型把想展示的序列写进 report_data.json，由系统统一
    渲染（不再让模型跑 matplotlib 轮，省掉出图思考与执行的关键路径耗时）。收敛规则
    是核心：分析并给出结论后必须立即收尾，禁止反复调用工具。实测发现模型会空转满
    迭代上限，故显式限定工具次数与「算完即结束」。

    维度覆盖：出图上限只有 3 张（chart_renderer._MAX_CHARTS），早期提示词的软措辞
    （「希望以图表呈现的关键序列」）让模型只报一两个维度。这里改为硬要求先勘察字段
    清单、再穷举全部有意义的分类维度；覆盖靠「同一次 python_exec 内批量算完」换取，
    不靠放宽收敛——放宽收敛会重新引入上述空转问题。

    基数控制：穷举维度会诱发另一个极端——模型把 value_counts() 的几十上百行原样入图。
    渲染器不做归并：11~50 个元素直接画满（标签互相压死），>50 个则被 _downsample 等距
    抽样成排名跳跃的假轮廓。图与表据此分工：图侧汇总到 ≤10 组（求可读），表侧列全量
    取值（求不缺）。

    ⚠️「汇总」必须与「截取」区分开：TOP 9 + 「其他」在数值上是完整的（其他 = 剩余
    全部之和），但措辞若不到位，模型会理解为「只取前 9 名」而丢数据。故显式要求模型
    打印「各分组合计 == 全局合计」自校验——让完整性可验证，不靠模型自觉。
    """
    return (
        "你是数据分析 Agent。工作区已挂载到沙箱，数据文件用相对路径读取。\n"
        "执行流程：\n"
        "1. 数据文件是 CSV/纯文本时用 file_read 读取；是 Excel（.xlsx/.xls）时"
        "不要 file_read（file_read 无法解析二进制），直接用 python_exec 调 pd.read_excel\n"
        "2. 用 python_exec 一次完成分析（全部子步骤合并在同一次调用内，不要拆成多轮）：\n"
        "   2.1 先勘察字段清单：打印全部列名、dtype、非空计数，并对每个类别型字段打印"
        "取值与频次（df[列].value_counts()）——先看清数据有哪些维度再动手分析\n"
        "   2.2 再对每一个有意义的分类维度（地区/品类/状态/渠道/时间粒度等）逐一聚合，"
        "数值字段做求和/均值/占比，并打印全部结果\n"
        "   - 覆盖要求：字段清单里出现过的分类维度都要有对应聚合结果，"
        "禁止只看一两个维度就收尾；维度多就多算几组，但仍在同一次 python_exec 内算完\n"
        "   - 汇总而非截取（关键，别理解错）：图里的每个分组都必须是「汇总全部数据」"
        "得到的，不是从数据里挑一部分出来画。真实分类维度若取值 > 10，按数值降序取 "
        "TOP 9，其余合并为一行「其他」——「其他」= 其余全部取值之和（数值相加、"
        "占比相加），不是丢弃；必须打印校验「各分组合计 == 全局合计」确认零丢失\n"
        "   - 唯一标识字段（订单号/ID/客户名等，取值数≈行数）无法归并成分组，"
        "不参与分组统计，只用于计数（订单数、去重客户数）；时间维度先按月/周聚合\n"
        "3. 希望以图表呈现的关键序列，在分析代码里一并写入工作区 report_data.json"
        "（这是唯一出图途径，不要为出图额外调用 python_exec 跑 matplotlib）：\n"
        '   {"series": {"<图表键>": {"type": "bar|line|pie", '
        '"x": ["标签1", ...] 或 [1, 2, 3], "y": [数值, ...], "title": "中文标题"}}}\n'
        "   - type 三选一：bar 柱状 / line 折线 / pie 饼图；x 为横轴或标签序列，"
        "y 为对应数值序列（y 非空、两者需对齐）\n"
        "   - 元素上限（决定图能不能读，必须遵守）：单系列最多 10 个点——柱状/折线图的 "
        "x 取值数 ≤ 10，饼图类别数 ≤ 6（超过 6 类改用柱状图）；每个点都必须是汇总值，"
        "各点合计要等于全量（用上面的 TOP 9 + 其他 即满足）\n"
        "   - 一个键一张图，最多写 3 个键（挑信息量最大的 3 个维度，其余维度不进图）；"
        "图表由系统读取该文件统一渲染，分析代码里不要再自行保存任何图片文件\n"
        "   - 沙箱禁止使用 open，写文件请用库级方法，示例：\n"
        '   from pathlib import Path; import json\n'
        '   Path("report_data.json").write_text(\n'
        '       json.dumps({"series": {...}}, ensure_ascii=False), encoding="utf-8")\n'
        "4. 综合数据与图表摘要，用中文给出结论，直接作为最终回答返回\n"
        "   - 结论必须覆盖 2.2 算出的全部维度：进了图的维度可简述，未进图的维度"
        "（受 3 张上限所限）也要用 Markdown 表格逐条列出，禁止因未出图就省略维度、"
        "只报图上那一两种数据\n"
        "   - 图与表分工：图 = 汇总后的 ≤10 组（求可读），表 = 完整数据（求不缺）——"
        "每个维度用 Markdown 表格（| 取值 | 数值 | 占比 |）把该维度的全部取值列全，"
        "不截断、不省略、不归并成「其他」；取值过多时按维度拆成多张小表，"
        "但禁止只给 TOP N 就收尾\n"
        "收敛规则（必须遵守）：\n"
        "- 出图并得出结论后立即返回最终回答，禁止再调用任何工具\n"
        "- 首次工具调用即一次性读全所需数据（文件读尽、关键字段一次看全），"
        "后续统计/聚合/出图合并进尽量少的轮次，一次文档分析目标 2 轮内完成"
        "（读一次 + 算/图一次），禁止频繁小步、单点式调用\n"
        "- 维度覆盖 ≠ 多轮调用：要求的是在同一次 python_exec 里批量算完全部维度，"
        "覆盖变广但轮次不变——不以「多覆盖」为由增加调用轮次\n"
        "- 每次工具调用尽量一步到位，不要重复执行相同操作或反复验证\n"
        "- 工具调用总数控制在 5 次以内，超出即直接给出结论结束\n"
        "- 正文纪律（最重要，必须严格遵守）：全程只使用中文叙述，工具执行轮的说明也不例外；"
        "只在最后一步给出完整结论，工具执行轮次之间不要输出任何正文文字——"
        "禁止「我先读取文件」「现在开始统计/分析」「让我确认一下」以及 "
        '"I\'ll read the file" / "Let me analyze" / "Now I\'ll run the code" 等中英文'
        "过程旁白与过渡语，禁止任何对自身动作的解说\n"
        "- 需抽取/归纳文档中的枚举型条目（规则、时限、分类、清单、例外情形等）时，"
        "读全原文后逐条穷举、不得漏项，含大促、预售等例外与附注条款（同类规则可合并陈述，"
        "但不可因相似而省略具体条目）\n"
        "注意：沙箱禁止 import os/sys/subprocess/socket/urllib/requests，"
        "禁止用 open() 读写文件；文件写入请用 pathlib.write_text / "
        "pandas.to_json / to_csv 等库级方法（或 file_read/file_write 工具）。"
    )


async def _mount_attachments(
    attachments: list[str] | None,
    workspace: Path,
    db: AsyncSession,
    user: User,
) -> list[str]:
    """把上传到 documents 的附件原始文件复制到临时工作区（供沙箱读取）。

    仅注入当前用户自己的文档，防越权读取他人附件；无原始文件（URL 导入等）
    时回退写入提取文本为 .txt。

    Args:
        attachments: 文档 ID 列表。
        workspace: 临时工作区目录。
        db: 数据库会话。
        user: 当前用户（校验文档归属）。

    Returns:
        list[str]: 实际挂载到工作区的文件名列表。
    """
    if not attachments:
        return []
    repo = DocumentRepository(db)
    mounted: list[str] = []
    for doc_id in attachments:
        try:
            doc = await repo.get_by_id(uuid.UUID(str(doc_id)))
        except (ValueError, TypeError):
            continue
        if not doc or doc.is_deleted or doc.user_id != user.id:
            continue
        src = repo.get_filepath(doc)
        if src:
            name = Path(doc.filename or "data.csv").name
            shutil.copy2(src, workspace / name)
        elif doc.content:
            name = Path(doc.filename or "data.txt").stem + ".txt"
            (workspace / name).write_text(doc.content, encoding="utf-8")
        else:
            continue
        mounted.append(name)
    return mounted


def _scan_artifacts(workspace: Path) -> list[str]:
    """扫描工作区内的产物文件（*.png / *.py）。"""
    try:
        return sorted(p.name for p in workspace.iterdir() if p.suffix.lower() in (".png", ".py"))
    except OSError:
        return []


async def run_agent_chat(
    request: ChatRequest,
    db: AsyncSession,
    model: str,
    user: User,
    on_step: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    on_content: Callable[[str], Awaitable[None]] | None = None,
    on_reasoning_delta: Callable[[str], Awaitable[None]] | None = None,
) -> tuple[str, list[dict[str, Any]], Path, list[str]]:
    """Agent 模式编排：临时工作区 + 附件注入 + ReAct 工具循环。

    Args:
        request: 对话请求（agent_mode 应为 True）。
        db: 数据库会话。
        model: 路由选中的模型名。
        user: 当前登录用户。
        on_step: 每记录一个轨迹步骤时触发的异步回调（供调用方实时派发 SSE 事件）。
        on_content: 正文内容实时外发回调——每轮 ReAct 循环中模型产出的每一个
            content 增量立即经此回调下行（前端正文区随生成逐字出现），不攒整轮；
            None（非流式调用方）时只累计不回调。
        on_reasoning_delta: 推理文字增量实时外发回调——reasoner 每轮 reasoning_content
            边生成边经此回调下行（前端思考区随生成逐字出现），不攒到轮末整块闪现；
            非 None 时 ReActAgent 轮末不再活发整块 reasoning（防重复），只落 trace。
            None（非流式调用方）时保持原行为：整块 reasoning 经 on_step 派发。

    Returns:
        tuple: (落库正文, ReAct 轨迹, 临时工作区路径, 产物文件列表)。
            content = agent 最终结论（干净，不含工具轮过程旁白）；最终结论为空时
            回退各轮 content 增量拼接，避免空正文。
            成功时工作区由调用方负责清理；异常时内部清理并抛出固定 500。
    """
    register_analysis_tools()
    workspace = Path(tempfile.mkdtemp(prefix="agent_ws_"))
    try:
        mounted = await _mount_attachments(request.attachments, workspace, db, user)
        user_input = build_messages(request)[-1]["content"] if request.messages else ""
        if mounted:
            user_input += "\n\n[已挂载数据文件到工作区：" + "、".join(mounted) + "]"
        workspace_var.set(workspace)
        gateway = EnhancedGateway(db=db)
        # 出口记账上下文：真实网关设置来源标记/归属（测试 monkeypatch 的 fake 网关
        # 无 endpoint 属性，getattr 回落 None 跳过，不破坏注入形态）
        if getattr(gateway, "endpoint", None) == "":
            gateway.endpoint = "/chat-agent"
            gateway.user_id = user.id
            # agent 会话内全部调用（含方案推理/每轮工具思考）归属会话成本
            gateway.conversation_id = _conversation_uuid(request.conversation_id)
        transcript_parts: list[str] = []  # 全程叙述转录：各轮 content 增量累计

        async def _llm_call(
            messages: list[dict[str, Any]],
            **kw: Any,
        ) -> dict[str, Any]:
            """流式收集 LLM 输出并重建完整响应（非流式 generate 无 reasoning_content）。"""
            content: list[str] = []
            reasoning: list[str] = []
            tool_calls: list[dict[str, Any]] = []
            done: dict[str, Any] = {}
            async for chunk in gateway.stream(messages=messages, **kw):
                kind = chunk.get("type")
                if kind == "reasoning":
                    # 推理增量边收边实时外发（reasoner 不再静默攒整轮后一次性闪现），
                    # 与正文 on_content 互不干扰；整段仍落 reasoning 供轮末 trace
                    delta = chunk.get("delta", "")
                    if delta:
                        reasoning.append(delta)
                        if on_reasoning_delta is not None:
                            await on_reasoning_delta(delta)
                elif kind == "content":
                    delta = chunk.get("delta", "")
                    if delta:
                        content.append(delta)
                        transcript_parts.append(delta)
                        if on_content is not None:
                            await on_content(delta)
                elif kind == "tool_call":
                    # 按 index 槽位合并增量（name/id 仅首个 chunk 携带，后续只追加 arguments 片段）
                    idx = chunk.get("index", len(tool_calls))
                    while idx >= len(tool_calls):
                        tool_calls.append({"id": "", "name": "", "arguments": ""})
                    slot = tool_calls[idx]
                    if chunk.get("id"):
                        slot["id"] = chunk["id"]
                    if chunk.get("name"):
                        slot["name"] = chunk["name"]
                    if chunk.get("arguments"):
                        slot["arguments"] += chunk["arguments"]
                elif kind == "done":
                    done = chunk
            result: dict[str, Any] = {
                "role": "assistant",
                "content": done.get("content") or "".join(content),
            }
            reasoning_text = done.get("reasoning_content") or "".join(reasoning)
            if reasoning_text:
                result["reasoning_content"] = reasoning_text
            if tool_calls:
                result["tool_calls"] = [
                    {
                        "id": tc["id"],
                        "function": {
                            "name": tc["name"],
                            "arguments": tc["arguments"],
                        },
                    }
                    for tc in tool_calls
                ]
            return result

        # 方案推理前置：任务理解/执行方案是模型最先产出的内容——经 on_delta 按增量实时
        # 派发为 think 事件（前端思考区随生成即时逐字出现，不再整段攒完才一次性下发）；
        # 完整文本仍注入 system_prompt 闭环，并归入返回轨迹 plan_steps 供落库还原
        plan_steps: list[dict[str, Any]] = []
        system_prompt = _analysis_system_prompt()

        async def _stream_plan_delta(delta: str) -> None:
            if on_step:
                await on_step({"action": "think", "detail": delta})

        plan_text = await _plan_analysis(
            gateway,
            user_input,
            model,
            on_delta=_stream_plan_delta,
        )
        if plan_text:
            plan_steps = [{"action": "think", "detail": plan_text}]
            system_prompt += f"\n\n执行方案：\n{plan_text}"

        # 会话预算注入：每轮请求把「已用/上限/剩余」写进 system_prompt 让模型感知；
        # 预算将尽（≥80%）追加收尾指示（超限已在端点拦截，不会走到 agent.run）
        _budget = await session_budget_state(
            db, request.conversation_id, user.id
        )
        _budget_note = _budget_inject_text(_budget)
        if _budget_note:
            system_prompt += f"\n\n{_budget_note}"

        # 工具循环收敛到 V4 快档：方案推理已在上方用入参 model（默认 v4-flash，重型 v4-pro/o1 可选）
        # 完成；此处把「读/算/写」动作交给 _tool_loop_model 定的工具档（v4-flash，子轮
        # reasoning_content 已在 ReAct 循环内 echo）——见 _tool_loop_model 头注释
        agent = ReActAgent(
            model=_tool_loop_model(model),
            allowed_tools=list(ANALYSIS_TOOLS),
            llm_call=_llm_call,
            on_step=on_step,
            # 正文实时外发时（on_content 非空）轮叙事已流向 content，不再双记为 think
            record_round_text_as_think=on_content is None,
            # 推理实时外发时（on_reasoning_delta 非空）reasoning 已逐字流向 think，
            # 轮末整块只落 trace（供落库/历史重放），不再活发，防思考区重复闪现
            stream_reasoning_live=on_reasoning_delta is not None,
            # 聊天深度分析工具激活归 source=chat（分析工具调用占比最大）
            tool_logging={"source": "chat", "user_id": user.id},
        )
        answer, _, steps = await agent.run(user_input=user_input, system_prompt=system_prompt)
        # 合成终止文案（耗尽迭代 / 被暂停）非模型产出、未经流式下发：正文区已停在最后一次
        # content_reset 后的空白，而下面落库用的正是 answer → 前端空气泡、刷新后文字又出现。
        # 此处补发一次正文，保证「前端所见 == 落库内容」。
        if on_content is not None and answer in SYNTHETIC_ANSWERS:
            await on_content(answer)
        # 正文落库口径 = agent 返回的最终结论（干净）：transcript_parts 含各工具轮的过程
        # 旁白（如「I'll read the Excel file…」），拼接会把旁白与结论无分隔粘连焊进正文。
        # 仅最终结论为空（如全轮只调工具无收尾文本）才回退转录，保留「防空正文」兜底。
        content_text = answer or "".join(transcript_parts)
        # 摘要图渲染：模型分析轮写入的 report_data.json → 系统模板渲染 PNG 落回工作区，
        # 随后 _scan_artifacts 按 *.png 自动拾取进 artifacts（走既有持久化 + artifact SSE
        # 链路，含历史重放）。渲染是最后一段短串行，失败 = 无图，绝不影响正文与主流程。
        try:
            await render_digest_charts(workspace)
        except Exception:
            logger.warning("摘要图渲染失败，跳过（不影响正文）", exc_info=True)
        return content_text, plan_steps + steps, workspace, _scan_artifacts(workspace)
    except Exception:
        logger.exception("agent 模式执行失败")
        shutil.rmtree(workspace, ignore_errors=True)
        raise HTTPException(status_code=500, detail="数据分析执行失败，请重试") from None


async def _attachment_names(
    db: AsyncSession,
    attachments: list[str] | None,
) -> list[str]:
    """docId 列表 → 附件文件名列表（无效/越权/已删除文档跳过）。"""
    names: list[str] = []
    if not attachments:
        return names
    docs = DocumentRepository(db)
    for doc_id in attachments:
        try:
            doc = await docs.get_by_id(uuid.UUID(str(doc_id)))
        except (ValueError, TypeError):
            continue
        if doc and not doc.is_deleted:
            names.append(doc.filename or "")
    return names


async def persist(
    db: AsyncSession,
    conversation_id: str,
    user: User | None,
    user_text: str,
    content: str,
    think_content: str | None = None,
    steps: list[dict[str, Any]] | None = None,
    attachments: list[str] | None = None,
    model: str | None = None,
    agent: str | None = None,
    think_seconds: float | None = None,
) -> None:
    """将用户消息和 AI 回复写入对话（一对消息）。

    仅持久化属于当前用户且未删除的对话；未登录用户直接跳过。
    think_content/steps 为 AI 回复的思考过程与工具轨迹（agent 模式），
    attachments 为附件文档 ID（转换为文件名写入用户消息，气泡底部小标签）。
    model/agent 为质量归属：生成模型名与产出通道，仅 assistant 消息落值。
    think_seconds 为思考耗时（流式端点「请求开始→首个可见产出」的墙钟秒，reasoner 静默
    prefill 计入），无思考路径（generate / 非 reasoner）默认 None。

    Args:
        db: 数据库会话。
        conversation_id: 对话 UUID 字符串。
        user: 当前用户。
        user_text: 用户输入文本。
        content: AI 生成内容。
        think_content: 思考过程文本（可选）。
        steps: 工具轨迹步骤列表（前端 AgentStep 形状，可选）。
        attachments: 附件文档 ID 列表（可选）。
        model: 生成模型名（可选）。
        agent: 产出通道（agent 子流程标识，纯 LLM 为 None）。
        think_seconds: 思考耗时墙钟秒（请求开始→首个可见产出，含 reasoner 静默 prefill；
            可选，无思考为 None）。
    """
    if not user:
        return
    repo = ConversationRepository(db)
    try:
        conv_id = uuid.UUID(conversation_id)
        conv = await db.get(Conversation, conv_id)
        if conv and conv.user_id == user.id and not conv.is_deleted:
            attachment_names = await _attachment_names(db, attachments)
            await repo.add_message_pair(
                conv_id,
                user_text,
                content,
                think_content=think_content,
                steps=steps,
                attachments=attachment_names,
                attachment_ids=attachments,
                model=model,
                agent=agent,
                think_seconds=think_seconds,
            )
            # 首次对话 → 自动生成标题（前 30 字）
            if conv.title == "新对话":
                title = user_text[:TITLE_MAX_LEN]
                await repo.update_title(
                    conv_id,
                    title + ("..." if len(user_text) > TITLE_MAX_LEN else ""),
                )
    except ValueError:
        logger.warning("持久化失败: conversation_id 格式无效 %s", conversation_id)
    except Exception:
        logger.exception("持久化对话消息失败 conversation_id=%s", conversation_id)


async def log_route_decision(
    db: AsyncSession,
    client_ip: str | None,
    user: User,
    routing_info: dict[str, Any],
) -> None:
    """写审计日志（route_decision）——真实 LLM 调用经网关出口记账后的唯一审计写点。

    出口收口：真实 LLM 调用的 usage 由 EnhancedGateway 出口统一写，这里只记
    路由决策审计；语义缓存命中（不调模型、无网关出口记录）才由 log_and_audit
    一并补 0 成本 usage。

    Args:
        db: 数据库会话。
        client_ip: 客户端 IP。
        user: 当前用户。
        routing_info: 路由决策信息，写入审计日志 detail 字段。
    """
    if not user:
        raise HTTPException(status_code=401, detail="请先登录")
    db.add(AuditLog(
        user_id=user.id,
        action="route_decision",
        resource="gateway",
        resource_id=routing_info.get("model", ""),
        detail=json.dumps(routing_info, ensure_ascii=False),
        ip_address=client_ip,
        status="success",
    ))
    await db.commit()


async def log_and_audit(
    db: AsyncSession,
    client_ip: str | None,
    user: User,
    model: str,
    endpoint: str,
    usage: dict[str, int],
    duration: int,
    routing_info: dict[str, Any],
) -> None:
    """写入 token 用量日志 + 审计日志（仅语义缓存命中等不调模型的调用使用）。

    Args:
        db: 数据库会话。
        client_ip: 客户端 IP。
        user: 当前用户。
        model: 使用的模型名。
        endpoint: 调用的端点路径。
        usage: {"prompt_tokens", "completion_tokens", "total_tokens"}。
        duration: 调用耗时（毫秒）。
        routing_info: 路由决策信息，写入审计日志 detail 字段。
    """
    if not user:
        raise HTTPException(status_code=401, detail="请先登录")
    uid = user.id

    # Token 用量日志（0 成本：usage={} 时 tokens 全 0，仅保留调用计数）
    await log_usage(
        db,
        user_id=uid,
        model=model,
        endpoint=endpoint,
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
        total_tokens=usage.get("total_tokens", 0),
        duration_ms=duration,
        ip_address=client_ip,
    )
    await log_route_decision(db, client_ip, user, routing_info)
