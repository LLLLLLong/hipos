"""ReAct 循环 v4 工具样式回归 —— 子轮 assistant 消息须回传 reasoning_content。

DeepSeek v4 思考默认开启：工具循环内把「带 tool_calls 的 assistant 消息」塞回上下文时
若丢掉本轮 reasoning_content 会 400（官方强制，见 react_agent.run 注释）。本文件守卫该
回传行为——缺之则下轮请求载荷非法，多轮工具 agent 在 v4 下直接失败。
"""

import pytest

from src.agent.react_agent import ReActAgent

REASONING = "思考：先取当前日期再查天气"


class _FakeRegistry:
    """registry 打桩：只暴露一个 get_date 工具，invoke 返回固定日期，不触真实工具。"""

    def list_schemas(self) -> list[dict[str, object]]:
        return [{
            "type": "function",
            "function": {
                "name": "get_date", "description": "Get current date",
                "parameters": {"type": "object", "properties": {}},
            },
        }]

    async def invoke(self, name: str, arguments: dict[str, object]) -> str:
        assert name == "get_date"
        return "2026-09-06"


@pytest.mark.asyncio
async def test_react_inloop_assistant_echoes_reasoning_content(monkeypatch):
    """首轮产 reasoning + tool_calls → 二轮请求里的 assistant 消息带 reasoning_content。"""
    from src.agent import react_agent

    monkeypatch.setattr(react_agent, "registry", _FakeRegistry())
    seen: list[list[dict[str, object]]] = []

    async def _fake_llm(messages: list[dict[str, object]], **kw: object) -> dict[str, object]:
        seen.append(messages)
        if len(seen) == 1:
            return {
                "role": "assistant", "content": "先取日期",
                "reasoning_content": REASONING,
                "tool_calls": [{
                    "id": "call_1",
                    "function": {"name": "get_date", "arguments": "{}"},
                }],
            }
        # 第 2 轮：校验上轮回传的 assistant 消息带 reasoning_content（v4 强制，缺之 400）
        echo = messages[-2]
        assert echo["role"] == "assistant"
        assert echo["tool_calls"]
        assert echo.get("reasoning_content") == REASONING
        return {"role": "assistant", "content": "今天是 2026-09-06。", "tool_calls": None}

    agent = ReActAgent(model="deepseek-v4-flash", llm_call=_fake_llm)
    answer, iterations, _trace = await agent.run("今天几号？")
    assert answer == "今天是 2026-09-06。"
    assert iterations == 2
    assert len(seen) == 2  # 确认二轮确实发生（校验在二轮内执行）


@pytest.mark.asyncio
async def test_react_inloop_omits_reasoning_key_when_absent(monkeypatch):
    """无 reasoning 产出的模型（假 id，不绑档位）→ 回传 assistant 消息不挂该键（载荷干净）。"""
    from src.agent import react_agent

    monkeypatch.setattr(react_agent, "registry", _FakeRegistry())

    async def _fake_llm(messages: list[dict[str, object]], **kw: object) -> dict[str, object]:
        if len([m for m in messages if m.get("role") == "user"]) == 1 and len(messages) == 2:
            return {
                "role": "assistant", "content": "",
                "tool_calls": [{
                    "id": "call_1",
                    "function": {"name": "get_date", "arguments": "{}"},
                }],
            }
        echo = messages[-2]
        assert echo["role"] == "assistant"
        assert "reasoning_content" not in echo
        return {"role": "assistant", "content": "今天是 2026-09-06。", "tool_calls": None}

    # 测试假 id：表达「无 reasoning 产出」的模型（V3 已下线，无真实普通档）
    agent = ReActAgent(model="test-model", llm_call=_fake_llm)
    answer, _it, _trace = await agent.run("今天几号？")
    assert answer == "今天是 2026-09-06。"
