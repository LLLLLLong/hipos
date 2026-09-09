"""多 Agent 协作 —— Supervisor 模式。

一个主管 Agent 接收用户输入，拆解为子任务，分发给多个专用 Agent 并行执行，
最后汇总结果。每个子 Agent 使用独立的 ReActAgent 实例。

权限委派 —— 子 Agent 继承 Supervisor 的权限范围；
工具级控制 —— allowed_tools 传递给每个子 Agent。

使用方式：
    from src.gateway.enhanced import make_llm_call
    from src.agent.supervisor import SupervisorAgent

    sup = SupervisorAgent(llm_call=make_llm_call(endpoint="/agent/supervisor"))
    result = await sup.run("分析这份财报并给出投资建议")

须注入 llm_call（子 Agent 用量才经网关出口记账）；裸 SupervisorAgent()
走兜底网关，无 endpoint 归属，用量静默不落库。
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from src.agent.react_agent import ReActAgent


class SupervisorAgent:
    """主管 Agent — 协调多个子 Agent 完成复杂任务。

    工作流：
    1. 分析任务 → 拆解为子任务列表
    2. 并行分发 → 每个子任务独立执行 ReAct 循环
    3. 汇总结果 → 合并各子任务输出

    权限委派：所有子 Agent 共享相同的 allowed_tools 权限范围。
    用量归属：传入 llm_call 后所有派生子 Agent 的每次 LLM 调用均经网关注入（子任务
        并发执行，llm_call 每次调用独立会话，规避共享 AsyncSession 竞态）。
    """

    default_specialists = {
        "analyst": "你是数据分析师，负责分析数据、计算、统计。",
        "writer": "你是内容写手，负责撰写清晰有条理的报告和总结。",
        "critic": "你是质量审核员，负责检查结果是否准确、有无遗漏。",
    }

    def __init__(
        self,
        model: str | None = None,
        allowed_tools: list[str] | None = None,
        llm_call: Callable[..., Awaitable[dict[str, Any]]] | None = None,
    ):
        """初始化主管 Agent。

        Args:
            model: 指定 LLM 模型名称，为 None 时使用默认模型。
            allowed_tools: 允许子 Agent 调用的工具列表，为 None 时使用全部工具。
                子 Agent 将继承此权限范围。
            llm_call: 注入所有子 ReActAgent 的 LLM 调用（走 EnhancedGateway，
                子任务并发执行时每次调用独立会话）。
        """
        self.model = model
        self.allowed_tools = allowed_tools
        self.llm_call = llm_call

    def _make_agent(self) -> ReActAgent:
        """创建子 Agent —— 继承 Supervisor 的权限范围与 llm_call。"""
        return ReActAgent(
            model=self.model,
            allowed_tools=self.allowed_tools,
            llm_call=self.llm_call,
        )

    async def run(self, user_input: str) -> dict[str, Any]:
        """执行多 Agent 协作任务。"""

        # 1. 拆解任务
        planner = self._make_agent()
        plan_prompt = (
            "将以下任务拆解为 2-3 个子任务。每个子任务一行，用数字标号。"
            f"可用的子Agent：{', '.join(self.default_specialists)}"
            f"\n\n任务：{user_input}"
        )
        plan_text, _, _ = await planner.run(plan_prompt)

        subtasks = [
            line.strip()
            for line in plan_text.split("\n")
            if line.strip() and line[0].isdigit()
        ]

        if not subtasks:
            solo = self._make_agent()
            result, _, _ = await solo.run(user_input)
            return {
                "result": result,
                "subtasks": [],
                "model": self.model or "deepseek-v4-flash",
            }

        # 2. 并行执行子任务 —— 所有子 Agent 继承权限范围
        async def run_subtask(task: str) -> str:
            """创建独立子 Agent 执行一个子任务。

            Args:
                task: 子任务描述文本。

            Returns:
                str: 子 Agent 的输出文本。
            """
            agent = self._make_agent()
            output, _, _ = await agent.run(task)
            return output

        results = await asyncio.gather(*[run_subtask(t) for t in subtasks])

        # 3. 汇总
        summary_agent = self._make_agent()
        context = "\n\n".join(
            f"子任务 {i + 1}: {subtasks[i]}\n结果: {results[i]}"
            for i in range(len(subtasks))
        )
        summary, _, _ = await summary_agent.run(
            f"根据以下子任务结果，给出最终综合回答。\n\n{context}"
        )

        return {
            "result": summary,
            "subtasks": subtasks,
            "sub_results": results,
            "model": self.model or "deepseek-v4-flash",
        }
