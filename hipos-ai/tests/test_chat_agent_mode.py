"""Chat agent 模式测试 —— agent_mode 开关 / SSE 事件序列 / 工具循环编排 / 附件注入。"""

import json
import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from src.schemas.chat import ChatRequest

# ── Schema 契约 ─────────────────────────────────────────


def test_chat_request_agent_mode_defaults_false():
    req = ChatRequest(messages=[{"role": "user", "content": "hi"}])
    assert req.agent_mode is False
    assert req.attachments == []


def test_sse_chunk_format_unchanged():
    """agent_mode=False 时纯 LLM 路径的 chunk 格式不变（回归护栏）。"""
    from src.api.v1.chat_api import _sse_chunk

    line = _sse_chunk("chatcmpl-x", "hello")
    body = json.loads(line["data"])
    assert body["object"] == "chat.completion.chunk"
    assert body["choices"][0]["delta"]["content"] == "hello"


# ── SSE 事件序列 ────────────────────────────────────────


def test_agent_trace_events_sequence():
    from src.api.v1.chat_api import _agent_trace_events

    trace = [
        {"step": 1, "action": "tool_call", "tool": "file_read", "args": {"path": "data.csv"}},
        {"step": 1, "action": "tool_result", "tool": "file_read", "result": "a,b\n1,2\n"},
        {"step": 2, "action": "tool_call", "tool": "python_exec", "args": {"code": "print(1)"}},
        {"step": 2, "action": "tool_result", "tool": "python_exec", "result": "退出码: 0"},
    ]
    events = _agent_trace_events(trace, ["chart.png", "report.py"])
    parsed = [json.loads(e["data"]) for e in events]
    assert [p["type"] for p in parsed] == [
        "tool_call",
        "tool_result",
        "tool_call",
        "tool_result",
        "artifact",
        "artifact",
    ]
    assert [p["seq"] for p in parsed] == [1, 2, 3, 4, 5, 6]
    assert parsed[0]["tool"] == "file_read"
    assert parsed[0]["arguments"] == {"path": "data.csv"}
    assert parsed[-2]["filename"] == "chart.png"


def test_agent_trace_events_artifact_url():
    """artifact 事件带可访问 url（持久化前缀 + 文件名）。"""
    from src.api.v1.chat_api import _agent_trace_events

    events = _agent_trace_events([], ["chart.png"], "/uploads/analysis/u1/abc")
    body = json.loads(events[0]["data"])
    assert body["type"] == "artifact"
    assert body["filename"] == "chart.png"
    assert body["url"] == "/uploads/analysis/u1/abc/chart.png"


@pytest.mark.asyncio
async def test_agent_event_stream_persists_artifacts(monkeypatch, tmp_path):
    """产物复制到持久目录（重定向 UPLOAD_DIR），artifact 事件带 url，临时工作区清理。"""
    from src.api.v1 import chat_api

    monkeypatch.setattr(chat_api, "UPLOAD_DIR", tmp_path)
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "chart.png").write_bytes(b"\x89PNG fake")
    trace = [
        {"step": 1, "action": "tool_call", "tool": "python_exec", "args": {}},
        {"step": 1, "action": "tool_result", "tool": "python_exec", "result": "ok"},
    ]

    async def _fake_run_agent_chat(
        request, db, model, user, on_step=None, on_content=None, on_reasoning_delta=None,
    ):
        return ("分析完成", trace, ws, ["chart.png"])

    monkeypatch.setattr(chat_api, "run_agent_chat", _fake_run_agent_chat)
    request = ChatRequest(messages=[{"role": "user", "content": "分析"}], agent_mode=True)
    events = []
    async for ev in chat_api._agent_event_stream(
        request,
        db=object(),
        user=SimpleNamespace(id="u1"),
        user_text="分析",
        model="deepseek-v4-flash",
        chunk_id="chatcmpl-test",
    ):
        events.append(ev)

    artifact = [
        json.loads(e["data"])
        for e in events
        if e["data"] != "[DONE]" and json.loads(e["data"]).get("type") == "artifact"
    ][0]
    assert artifact["url"].startswith("/uploads/analysis/u1/")
    assert artifact["url"].endswith("/chart.png")
    persisted = list((tmp_path / "analysis").glob("u1/*/chart.png"))
    assert len(persisted) == 1
    assert not ws.exists()  # 临时工作区已清理


@pytest.mark.asyncio
async def test_agent_event_stream_interleaves_content_and_tool_events(monkeypatch, tmp_path):
    """正文（on_content 实时下行）与工具事件按真实时序交织，任务结束无整段重发。

    工具轮叙述逐 token 进正文（含过渡语），轮末判定为工具轮时补发 content_reset 清空
    正文区；工具动作卡在轮末派发；最终结论随后在干净正文上出现。
    """
    from src.api.v1 import chat_api

    ws = tmp_path / "ws"
    ws.mkdir()
    trace = [
        {"step": 1, "action": "tool_call", "tool": "python_exec", "args": {"code": "print(1)"}},
        {"step": 1, "action": "tool_result", "tool": "python_exec", "result": "退出码: 0"},
    ]
    persisted: dict[str, Any] = {}

    async def _fake_persist(
        db, conversation_id, user, user_text, content,
        think_content=None, steps=None, attachments=None,
        model=None, agent=None, think_seconds=None,
    ):
        persisted.update(content=content, think_content=think_content, steps=steps,
                         model=model, agent=agent, think_seconds=think_seconds)

    async def _fake_run_agent_chat(
        request, db, model, user, on_step=None, on_content=None, on_reasoning_delta=None,
    ):
        # 模拟 ReAct 真实时序：轮叙事增量经 on_content 下行 → 轮末工具动作 → 最终文本
        await on_content("我先用")
        await on_content(" python_exec。")
        for step in trace:
            await on_step(step)
        await on_content("分析完成")
        return ("分析完成", trace, ws, [])

    monkeypatch.setattr(chat_api, "run_agent_chat", _fake_run_agent_chat)
    monkeypatch.setattr(chat_api, "persist", _fake_persist)

    request = ChatRequest(
        messages=[{"role": "user", "content": "分析"}],
        agent_mode=True,
        conversation_id=str(uuid.uuid4()),
    )
    events = []
    async for ev in chat_api._agent_event_stream(
        request,
        db=object(),
        user=SimpleNamespace(id="u1"),
        user_text="分析",
        model="deepseek-v4-flash",
        chunk_id="chatcmpl-test",
    ):
        events.append(ev)

    # [DONE] 结尾
    assert events[-1] == {"data": "[DONE]"}
    parsed = [json.loads(e["data"]) for e in events[:-1]]
    # 事件类型（content 事件无 type，以 object 判定；stop chunk 也是 content 但无正文）
    types = [
        "content" if c.get("object") == "chat.completion.chunk" else c.get("type")
        for c in parsed
    ]
    tool_call_idx = types.index("tool_call")
    tool_result_idx = types.index("tool_result")
    # 正文与工具事件按入队序交织：过渡语（content）先于 tool_call、最终文本在 tool_result 之后
    real_content = [
        c["choices"][0]["delta"].get("content", "")
        for c in parsed
        if c.get("object") == "chat.completion.chunk"
        and c["choices"][0]["delta"].get("content")
    ]
    assert types.index("content") < tool_call_idx < tool_result_idx
    assert real_content == ["我先用", " python_exec。", "分析完成"]
    # 工具轮判定后补发 content_reset（撤正文旁白），落在工具事件之间、仅一次
    reset_idx = types.index("content_reset")
    assert types.count("content_reset") == 1
    assert tool_call_idx < reset_idx < tool_result_idx
    tool_calls = [c for c in parsed if c.get("type") == "tool_call"]
    assert tool_calls[0]["tool"] == "python_exec"
    # 正文只出现一次：拼接 = 全程叙述，结尾无整段 answer 重发尾巴（无第 4 段正文）
    body_text = "".join(real_content)
    assert body_text == "我先用 python_exec。分析完成"
    assert body_text.count("分析完成") == 1
    # stop chunk 结尾（携带空正文与 finish_reason）
    stop = [c for c in parsed if c.get("object") == "chat.completion.chunk"][-1]
    assert stop["choices"][0]["finish_reason"] == "stop"
    # persist content 为 agent 干净结论（不含工具轮过渡语）；此处 trace 无 think 步骤
    assert persisted["content"] == "分析完成"
    assert not persisted["think_content"]
    # 质量归属：agent 模式 persist 透传 model + agent="analysis"
    assert persisted["model"] == "deepseek-v4-flash"
    assert persisted["agent"] == "analysis"
    # 思考耗时：本用例正文先行（无前置思考）→ think_seconds 传 None（不编造）
    assert persisted["think_seconds"] is None
    assert not ws.exists()  # 流结束清理临时工作区


@pytest.mark.asyncio
async def test_agent_event_stream_streams_reasoning_as_think_events(monkeypatch, tmp_path):
    """reasoner 推理增量经 on_reasoning_delta 以 think 事件逐字实时下行：事件形状与轨迹
    think 一致（type=think + text=delta）、保序、seq 全局递增，工具动作在其后续号。"""
    from src.api.v1 import chat_api

    ws = tmp_path / "ws"
    ws.mkdir()
    trace = [
        {"step": 1, "action": "tool_call", "tool": "python_exec", "args": {"code": "print(1)"}},
        {"step": 1, "action": "tool_result", "tool": "python_exec", "result": "退出码: 0"},
    ]
    reasoning_pieces = ["先分析", "关键列"]

    async def _fake_run_agent_chat(
        request, db, model, user, on_step=None, on_content=None, on_reasoning_delta=None,
    ):
        # 模拟 reasoner 每轮生成时逐增量实时外发，随后才进入工具执行
        assert on_reasoning_delta is not None
        for piece in reasoning_pieces:
            await on_reasoning_delta(piece)
        for step in trace:
            await on_step(step)
        return ("分析完成", trace, ws, [])

    monkeypatch.setattr(chat_api, "run_agent_chat", _fake_run_agent_chat)
    request = ChatRequest(messages=[{"role": "user", "content": "分析"}], agent_mode=True)
    events = []
    async for ev in chat_api._agent_event_stream(
        request,
        db=object(),
        user=SimpleNamespace(id="u1"),
        user_text="分析",
        model="deepseek-v4-flash",
        chunk_id="chatcmpl-test",
    ):
        events.append(ev)

    parsed = [json.loads(e["data"]) for e in events if e["data"] != "[DONE]"]
    thinks = [p for p in parsed if p.get("type") == "think"]
    # 推理增量逐个成为 think 事件，text 保序、seq 全局递增
    assert [t["text"] for t in thinks] == reasoning_pieces
    assert [t["seq"] for t in thinks] == [1, 2]
    # 工具动作在推理增量之后续号（同一队列真实时序）
    tool_call = [p for p in parsed if p.get("type") == "tool_call"]
    assert tool_call[0]["seq"] == 3
    # 无 conversation_id → 不触发持久化，流以 [DONE] 正常收尾
    assert events[-1] == {"data": "[DONE]"}


@pytest.mark.asyncio
async def test_agent_event_stream_error_yields_fixed_message(monkeypatch):
    from src.api.v1 import chat_api

    async def _boom(
        request, db, model, user, on_step=None, on_content=None, on_reasoning_delta=None,
    ):
        raise RuntimeError("内部路径泄露测试")

    monkeypatch.setattr(chat_api, "run_agent_chat", _boom)
    request = ChatRequest(messages=[{"role": "user", "content": "分析"}], agent_mode=True)
    events = []
    async for ev in chat_api._agent_event_stream(
        request,
        db=object(),
        user=None,
        user_text="分析",
        model="deepseek-v4-flash",
        chunk_id="chatcmpl-test",
    ):
        events.append(ev)
    assert len(events) == 1
    body = json.loads(events[0]["data"])
    assert body["choices"][0]["delta"]["content"] == "数据分析执行失败，请重试"
    assert "内部路径" not in events[0]["data"]


# ── 工具循环编排 ────────────────────────────────────────


@pytest.mark.asyncio
async def test_run_agent_chat_walks_tool_loop(monkeypatch, tmp_path):
    from src.services import chat_service

    trace = [
        {"step": 1, "action": "tool_call", "tool": "file_read", "args": {"path": "data.csv"}},
        {"step": 1, "action": "tool_result", "tool": "file_read", "result": "a,b\n1,2\n"},
    ]
    captured: dict[str, Any] = {}

    class _FakeAgent:
        async def run(self, user_input: str, system_prompt: str = ""):
            captured["user_input"] = user_input
            captured["system_prompt"] = system_prompt
            return ("分析完成", 1, trace)

    def _fake_agent(**kw: Any) -> Any:
        captured["kwargs"] = kw
        return _FakeAgent()

    monkeypatch.setattr(chat_service, "ReActAgent", _fake_agent)
    monkeypatch.setattr(chat_service, "register_analysis_tools", lambda: None)
    monkeypatch.setattr(chat_service, "EnhancedGateway", lambda db=None: None)
    monkeypatch.setattr("tempfile.mkdtemp", lambda **kw: str(tmp_path))

    async def _on_step(step):
        pass

    request = ChatRequest(messages=[{"role": "user", "content": "分析 data.csv"}])
    answer, trace_out, workspace, artifacts = await chat_service.run_agent_chat(
        request,
        db=object(),
        model="deepseek-v4-flash",
        user=SimpleNamespace(id="u1"),
        on_step=_on_step,
    )
    assert answer == "分析完成"
    assert trace_out == trace
    assert workspace == tmp_path
    assert artifacts == []
    # 注入的正好是三个分析工具
    assert captured["kwargs"]["allowed_tools"] == ["python_exec", "file_read", "file_write"]
    # on_step 透传给 ReActAgent（逐步派发接线）
    assert captured["kwargs"].get("on_step") is _on_step
    assert "数据分析 Agent" in captured["system_prompt"]
    assert captured["user_input"] == "分析 data.csv"


@pytest.mark.asyncio
async def test_run_agent_chat_v4pro_keeps_plan_tool_loop_uses_v4flash(monkeypatch, tmp_path):
    """重型推理档（deepseek-v4-pro）进 agent 编排：方案推理仍用 v4-pro（入参 model），
    工具循环收敛到 v4-flash（AGENT_TOOL_MODEL），不让最慢档进多轮循环。
    """
    from src.services import chat_service

    captured: dict[str, Any] = {}

    class _FakeAgent:
        async def run(self, user_input: str, system_prompt: str = ""):
            return ("分析完成", 0, [])

    def _fake_agent(**kw: Any) -> Any:
        captured["agent_kwargs"] = kw
        return _FakeAgent()

    async def _fake_plan_analysis(gateway, user_input, model, on_delta=None):
        captured["plan_model"] = model
        return "方案推理"

    monkeypatch.setattr(chat_service, "_plan_analysis", _fake_plan_analysis)
    monkeypatch.setattr(chat_service, "ReActAgent", _fake_agent)
    monkeypatch.setattr(chat_service, "register_analysis_tools", lambda: None)
    monkeypatch.setattr(chat_service, "EnhancedGateway", lambda db=None: None)
    monkeypatch.setattr("tempfile.mkdtemp", lambda **kw: str(tmp_path))

    request = ChatRequest(messages=[{"role": "user", "content": "分析 data.csv"}])
    await chat_service.run_agent_chat(
        request,
        db=object(),
        model="deepseek-v4-pro",
        user=SimpleNamespace(id="u1"),
    )
    # 工具循环模型收敛到 V4 快档（_tool_loop_model 对 v4-pro 生效）
    assert captured["agent_kwargs"]["model"] == "deepseek-v4-flash"
    assert captured["agent_kwargs"]["model"] == chat_service.AGENT_TOOL_MODEL
    # 方案推理（任务理解/执行方案）仍走入参模型——重型 v4-pro 只留给这一档
    assert captured["plan_model"] == "deepseek-v4-pro"
    # v4 推理档（思考默认开启）同属 reasoner：工具档收敛 v4-flash、不走重型 v4-pro
    assert chat_service._is_reasoner_model("deepseek-v4-flash") is True
    assert chat_service._tool_loop_model("deepseek-v4-flash") == chat_service.AGENT_TOOL_MODEL


@pytest.mark.asyncio
async def test_run_agent_chat_renders_digest_charts_into_artifacts(monkeypatch, tmp_path):
    """工作区预置 report_data.json → agent 循环结束后系统渲染 PNG 落盘，
    返回的 artifacts 含渲染图（验证渲染插在 _scan_artifacts 前即被拾取）。"""
    from src.agent.chart_renderer import REPORT_DIGEST
    from src.services import chat_service

    (tmp_path / REPORT_DIGEST).write_text(
        json.dumps(
            {"series": {"trend": {"type": "line", "x": [1, 2], "y": [1.0, 2.0], "title": "趋势"}}},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    class _FakeAgent:
        async def run(self, user_input: str, system_prompt: str = ""):
            return ("分析完成", 1, [])

    async def _fake_plan_analysis(*a, **k):
        return ""

    monkeypatch.setattr(chat_service, "_plan_analysis", _fake_plan_analysis)
    monkeypatch.setattr(chat_service, "ReActAgent", lambda **kw: _FakeAgent())
    monkeypatch.setattr(chat_service, "register_analysis_tools", lambda: None)
    monkeypatch.setattr(chat_service, "EnhancedGateway", lambda db=None: None)
    monkeypatch.setattr("tempfile.mkdtemp", lambda **kw: str(tmp_path))

    request = ChatRequest(messages=[{"role": "user", "content": "分析 data.csv"}])
    _, _, workspace, artifacts = await chat_service.run_agent_chat(
        request,
        db=object(),
        model="deepseek-v4-flash",
        user=SimpleNamespace(id="u1"),
    )
    assert artifacts == ["chart_0_trend.png"]
    assert (workspace / "chart_0_trend.png").read_bytes().startswith(b"\x89PNG")


@pytest.mark.asyncio
async def test_run_agent_chat_streams_plan_deltas_live(monkeypatch, tmp_path):
    """方案推理不再整段攒完：每个内容增量实时经 on_step 派发为 think 事件（思考区随
    生成即时出现），完整方案仍归入轨迹首段供落库，并照常注入 system_prompt 执行闭环。"""
    from src.services import chat_service

    captured: dict[str, Any] = {}
    plan_pieces = ["任务理解：", "读取 data.csv。\n", "执行方案如下"]
    plan_full = "".join(plan_pieces)

    class _FakeAgent:
        async def run(self, user_input: str, system_prompt: str = ""):
            captured["system_prompt"] = system_prompt
            return ("分析完成", 0, [])

    def _fake_agent(**kw: Any) -> Any:
        return _FakeAgent()

    async def _fake_plan_analysis(gateway, user_input, model, on_delta=None):
        # 等价网关逐个 content chunk 到达：一收到增量立即外发，不攒
        for piece in plan_pieces:
            if on_delta:
                await on_delta(piece)
        return plan_full

    plan_events: list[dict[str, Any]] = []

    async def _on_step(step):
        plan_events.append(step)

    monkeypatch.setattr(chat_service, "_plan_analysis", _fake_plan_analysis)
    monkeypatch.setattr(chat_service, "ReActAgent", _fake_agent)
    monkeypatch.setattr(chat_service, "register_analysis_tools", lambda: None)
    monkeypatch.setattr(chat_service, "EnhancedGateway", lambda db=None: None)
    monkeypatch.setattr("tempfile.mkdtemp", lambda **kw: str(tmp_path))

    request = ChatRequest(messages=[{"role": "user", "content": "分析 data.csv"}])
    answer, trace_out, workspace, artifacts = await chat_service.run_agent_chat(
        request,
        db=object(),
        model="deepseek-v4-flash",
        user=SimpleNamespace(id="u1"),
        on_step=_on_step,
    )
    assert answer == "分析完成"
    # 增量逐段实时派发为 think 事件（无整段一次性补发）
    assert [s["detail"] for s in plan_events] == plan_pieces
    # 轨迹首段为完整方案（落库/历史还原），agent 步骤随后
    assert trace_out[0] == {"action": "think", "detail": plan_full}
    assert "执行方案：\n" + plan_full in captured["system_prompt"]
    assert workspace == tmp_path
    assert artifacts == []


@pytest.mark.asyncio
async def test_run_agent_chat_streams_round_content_live(monkeypatch, tmp_path):
    """ReAct 每轮模型文本增量经 on_content 逐段实时外发（不攒整轮）；
    answer=agent 干净结论，工具轮过渡语不落正文。"""
    from src.services import chat_service

    captured: dict[str, Any] = {}
    plan_full = "任务理解：读取并分析 data.csv。"
    round_pieces = [
        ["我先用", " file_read 读取数据。"],  # 第 1 轮：过渡语 → 工具
        ["综合结果，", "分析完成。"],          # 第 2 轮：最终文本
    ]

    class _FakeStreamGateway:
        """按调用轮次产出不同 content 增量的假网关（一次 llm_call = 一轮流）。"""

        def __init__(self):
            self.calls = 0

        async def stream(self, messages, **kw):
            self.calls += 1
            pieces = round_pieces[self.calls - 1]
            for piece in pieces:
                yield {"type": "content", "delta": piece}
            yield {"type": "done", "content": "".join(pieces)}

    class _FakeAgent:
        def __init__(self, **kw: Any) -> None:
            captured["kwargs"] = kw

        async def run(self, user_input: str, system_prompt: str = ""):
            # 模拟两轮 ReAct：每轮触发一次注入的 llm_call（闭包内已接好 on_content）
            llm_call = captured["kwargs"]["llm_call"]
            await llm_call(messages=[], model="deepseek-v4-flash")
            await llm_call(messages=[], model="deepseek-v4-flash")
            return "分析完成。", 2, []

    received: list[str] = []

    async def _on_content(delta: str) -> None:
        received.append(delta)

    async def _fake_plan_analysis(gateway, user_input, model, on_delta=None):
        if on_delta:
            await on_delta(plan_full)
        return plan_full

    monkeypatch.setattr(chat_service, "_plan_analysis", _fake_plan_analysis)
    monkeypatch.setattr(chat_service, "ReActAgent", _FakeAgent)
    monkeypatch.setattr(chat_service, "register_analysis_tools", lambda: None)
    monkeypatch.setattr(
        chat_service, "EnhancedGateway", lambda db=None: _FakeStreamGateway()
    )
    monkeypatch.setattr("tempfile.mkdtemp", lambda **kw: str(tmp_path))

    request = ChatRequest(messages=[{"role": "user", "content": "分析 data.csv"}])
    answer, trace_out, workspace, artifacts = await chat_service.run_agent_chat(
        request,
        db=object(),
        model="deepseek-v4-flash",
        user=SimpleNamespace(id="u1"),
        on_content=_on_content,
    )
    # 各轮 content 增量按真实时序逐段实时收到（无轮末整段补发）
    assert received == [
        "我先用", " file_read 读取数据。", "综合结果，", "分析完成。",
    ]
    # 返回 answer = agent 干净结论（不含工具轮过渡语「我先用 file_read…」，不落正文）
    assert answer == "分析完成。"
    # 轨迹首段仍是完整方案 think（前置方案不受影响）
    assert trace_out[0] == {"action": "think", "detail": plan_full}
    # 正文实时外发时抑制轮叙事双记（record_round_text_as_think=False）
    assert captured["kwargs"]["record_round_text_as_think"] is False
    assert workspace == tmp_path
    assert artifacts == []


@pytest.mark.asyncio
async def test_run_agent_chat_falls_back_to_transcript_when_answer_empty(monkeypatch, tmp_path):
    """agent 最终结论为空（如全轮只调工具无收尾文本）→ 回退各轮 content 增量拼接，防空正文。"""
    from src.services import chat_service

    captured: dict[str, Any] = {}

    class _FakeStreamGateway:
        async def stream(self, messages, **kw):
            yield {"type": "content", "delta": "只调了工具"}
            yield {"type": "done", "content": "只调了工具"}

    class _FakeAgent:
        def __init__(self, **kw: Any) -> None:
            captured["kwargs"] = kw

        async def run(self, user_input, system_prompt=""):
            await captured["kwargs"]["llm_call"](messages=[], model="deepseek-v4-flash")
            return "", 1, []

    async def _fake_plan_analysis(*a, **k):
        return ""

    monkeypatch.setattr(chat_service, "_plan_analysis", _fake_plan_analysis)
    monkeypatch.setattr(chat_service, "ReActAgent", _FakeAgent)
    monkeypatch.setattr(chat_service, "register_analysis_tools", lambda: None)
    monkeypatch.setattr(chat_service, "EnhancedGateway", lambda db=None: _FakeStreamGateway())
    monkeypatch.setattr("tempfile.mkdtemp", lambda **kw: str(tmp_path))

    request = ChatRequest(messages=[{"role": "user", "content": "分析"}])
    answer, _, _, _ = await chat_service.run_agent_chat(
        request, db=object(), model="deepseek-v4-flash", user=SimpleNamespace(id="u1"),
    )
    assert answer == "只调了工具"


@pytest.mark.asyncio
async def test_run_agent_chat_reechoes_synthetic_answer_live(monkeypatch, tmp_path):
    """合成终止文案（耗尽迭代 / 被暂停）非模型产出、未经流式下发：正文区停在最后一次
    content_reset 后的空白，而落库用 answer → 前端空气泡、刷新后文字又出现。须补发正文。

    反向也必须守住：模型产出的结论已由 _llm_call 逐字流式下发，重发会让正文出现重复尾巴。
    """
    from src.agent.react_agent import LIMIT_ANSWER, PAUSED_ANSWER
    from src.services import chat_service

    async def _fake_plan_analysis(*a, **k):
        return ""

    monkeypatch.setattr(chat_service, "_plan_analysis", _fake_plan_analysis)
    monkeypatch.setattr(chat_service, "register_analysis_tools", lambda: None)
    monkeypatch.setattr(chat_service, "EnhancedGateway", lambda db=None: None)
    monkeypatch.setattr("tempfile.mkdtemp", lambda **kw: str(tmp_path))

    streamed: list[str] = []

    async def _on_content(delta):
        streamed.append(delta)

    request = ChatRequest(messages=[{"role": "user", "content": "分析"}])

    async def _run(answer_text: str) -> tuple[str, str]:
        """跑一次 agent 编排，返回 (落库文本, 实际下发到正文的文本)。"""

        class _Agent:
            async def run(self, user_input, system_prompt=""):
                return (answer_text, 1, [])

        monkeypatch.setattr(chat_service, "ReActAgent", lambda **kw: _Agent())
        streamed.clear()
        answer, _, _, _ = await chat_service.run_agent_chat(
            request, db=object(), model="deepseek-v4-flash",
            user=SimpleNamespace(id="u1"), on_content=_on_content,
        )
        return answer, "".join(streamed)

    # 模型产出的结论已流式下发：不得重发（防正文重复尾巴）
    assert await _run("分析完成") == ("分析完成", "")
    # 合成文案未经流式：两条终止路径都必须补发，使前端所见 == 落库内容
    assert await _run(LIMIT_ANSWER) == (LIMIT_ANSWER, LIMIT_ANSWER)
    assert await _run(PAUSED_ANSWER) == (PAUSED_ANSWER, PAUSED_ANSWER)


@pytest.mark.asyncio
async def test_run_agent_chat_streams_reasoning_deltas_live(monkeypatch, tmp_path):
    """reasoner 每轮 reasoning_content 增量经 on_reasoning_delta 边生成边实时外发
    （不攒轮末整块）；与正文 on_content 互不干扰；轮末整块仍落 result 供 trace 落库。"""
    from src.services import chat_service

    captured: dict[str, Any] = {}
    plan_full = "任务理解：读取并分析 data.csv。"
    reasoning_pieces = ["先看", "文件前", "三行。"]  # 一轮推理的增量
    content_pieces = ["已读取数据，", "现在统计。"]  # 同轮正文过渡语

    class _FakeStreamGateway:
        """按 chunk 序产出 reasoning → content 增量（同一轮 llm_call = 一轮流）。"""

        async def stream(self, messages, **kw):
            for piece in reasoning_pieces:
                yield {"type": "reasoning", "delta": piece}
            for piece in content_pieces:
                yield {"type": "content", "delta": piece}
            yield {"type": "done", "content": "".join(content_pieces)}

    class _FakeAgent:
        def __init__(self, **kw: Any) -> None:
            captured["kwargs"] = kw

        async def run(self, user_input: str, system_prompt: str = ""):
            # 模拟一轮 ReAct：注入的 llm_call 内部边收 reasoning 边实时外发
            llm_call = captured["kwargs"]["llm_call"]
            result = await llm_call(messages=[], model="deepseek-v4-flash")
            captured["result"] = result
            return "分析完成。", 1, []

    async def _fake_plan_analysis(gateway, user_input, model, on_delta=None):
        if on_delta:
            await on_delta(plan_full)
        return plan_full

    reasoning_live: list[str] = []
    content_live: list[str] = []

    async def _on_reasoning_delta(delta: str) -> None:
        reasoning_live.append(delta)

    async def _on_content(delta: str) -> None:
        content_live.append(delta)

    monkeypatch.setattr(chat_service, "_plan_analysis", _fake_plan_analysis)
    monkeypatch.setattr(chat_service, "ReActAgent", _FakeAgent)
    monkeypatch.setattr(chat_service, "register_analysis_tools", lambda: None)
    monkeypatch.setattr(
        chat_service, "EnhancedGateway", lambda db=None: _FakeStreamGateway()
    )
    monkeypatch.setattr("tempfile.mkdtemp", lambda **kw: str(tmp_path))

    request = ChatRequest(messages=[{"role": "user", "content": "分析 data.csv"}])
    answer, trace_out, workspace, artifacts = await chat_service.run_agent_chat(
        request,
        db=object(),
        model="deepseek-v4-flash",
        user=SimpleNamespace(id="u1"),
        on_content=_on_content,
        on_reasoning_delta=_on_reasoning_delta,
    )
    # 推理增量按生成序逐段实时收到（不攒轮末），正文增量独立走 on_content（互不干扰）
    assert reasoning_live == reasoning_pieces
    assert content_live == content_pieces
    # 轮末 result 仍带完整 reasoning（ReActAgent 落 trace / 历史重放用），正文转录不受推理混入
    assert captured["result"]["reasoning_content"] == "".join(reasoning_pieces)
    # 推理实时外发时抑制轮末整块活发（stream_reasoning_live=True），正文实时外发同时抑制轮叙事双记
    assert captured["kwargs"]["stream_reasoning_live"] is True
    assert captured["kwargs"]["record_round_text_as_think"] is False
    # answer = agent 干净结论；reasoning 不进正文，工具轮正文过渡语也不落正文
    assert answer == "分析完成。"
    assert workspace == tmp_path
    assert artifacts == []


@pytest.mark.asyncio
async def test_react_agent_stream_reasoning_live_flag(monkeypatch):
    """stream_reasoning_live：默认 False 轮末整块 reasoning 经 on_step 活发且入 trace；
    True 时（已随实时增量下行）只落 trace 不活发，trace 仍含整块 reasoning（供历史重放）。"""
    from src.agent.react_agent import ReActAgent

    reasoning = "轮内推理：读完文件再统计。"
    live_on_step: list[dict[str, Any]] = []

    async def _fake_llm(messages, **kw):
        return {"role": "assistant", "content": "分析完成", "reasoning_content": reasoning}

    async def _on_step(step):
        live_on_step.append(step)

    # 默认：整块 reasoning 走 on_step 活发（思考区整块显示），且入 trace
    _, _, trace_live = await ReActAgent(
        model="deepseek-v4-flash", llm_call=_fake_llm, on_step=_on_step,
    ).run(user_input="分析 data.csv")
    assert any(
        s.get("action") == "think" and s.get("detail") == reasoning
        for s in live_on_step
    )
    assert any(
        s.get("action") == "think" and s.get("detail") == reasoning
        for s in trace_live
    )

    # stream_reasoning_live=True：不活发整块，但 trace 仍落整块 reasoning
    live_on_step.clear()
    _, _, trace_only = await ReActAgent(
        model="deepseek-v4-flash", llm_call=_fake_llm, on_step=_on_step,
        stream_reasoning_live=True,
    ).run(user_input="分析 data.csv")
    assert not any(
        s.get("action") == "think" and s.get("detail") == reasoning
        for s in live_on_step
    )
    assert any(
        s.get("action") == "think" and s.get("detail") == reasoning
        for s in trace_only
    )


@pytest.mark.asyncio
async def test_react_agent_round_text_think_flag(monkeypatch):
    """record_round_text_as_think 控制轮叙事是否**活发**为 think 事件，不控制是否落 trace。

    True（默认）：活发 on_step + 落 trace。False（正文已实时外发）：不再活发防与正文重复
    闪现，**但仍须落 trace**——该叙述会在轮末被 content_reset 从正文清空，而落库只取最终
    结论，不落 trace 即彻底不可恢复（活发与写 trace 是两件事，同 stream_reasoning_live）。
    """
    from src.agent import react_agent as ra_module
    from src.agent.react_agent import ReActAgent

    async def _fake_invoke(name, arguments):
        return "a,b\n1,2\n"

    monkeypatch.setattr(ra_module.registry, "invoke", _fake_invoke)

    async def _run(record_round_text_as_think: bool) -> tuple[str, list, list]:
        """跑一轮完整 agent（叙事 → 工具 → 最终文本），返回 (文本, trace, 已活发步骤)。"""
        calls = 0

        async def _fake_llm(messages, **kw):
            nonlocal calls
            calls += 1
            if calls == 1:  # 第 1 轮：自述意图 + 工具调用
                return {
                    "role": "assistant",
                    "content": "我先读取文件",
                    "tool_calls": [{
                        "id": "t1",
                        "function": {
                            "name": "file_read",
                            "arguments": '{"path": "data.csv"}',
                        },
                    }],
                }
            return {"role": "assistant", "content": "分析完成"}  # 第 2 轮：最终文本

        emitted: list = []

        async def _on_step(step):
            emitted.append(step)

        text, _, trace = await ReActAgent(
            model="deepseek-v4-flash", llm_call=_fake_llm,
            record_round_text_as_think=record_round_text_as_think,
            on_step=_on_step,
        ).run(user_input="分析 data.csv")
        return text, trace, emitted

    def _has_text(steps: list) -> bool:
        return any(
            s.get("action") == "think" and s.get("detail") == "我先读取文件"
            for s in steps
        )

    text_t, trace_t, emitted_t = await _run(True)
    assert text_t == "分析完成"
    assert _has_text(emitted_t) and _has_text(trace_t)  # 默认档：活发 + 落 trace

    text_f, trace_f, emitted_f = await _run(False)
    assert text_f == "分析完成"
    assert not _has_text(emitted_f)  # 正文已实时外发：不活发，防重复闪现
    assert _has_text(trace_f)  # 但仍落 trace，供落库与历史重放（防轮末被清后丢失）


# ── 附件注入 ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_mount_attachments_copies_content(monkeypatch, tmp_path):
    from src.services import chat_service

    class _FakeDoc:
        user_id = "u1"
        is_deleted = False
        filename = "sales.csv"
        content = "month,sales\n1,100\n2,200\n"

    class _FakeRepo:
        async def get_by_id(self, doc_id):
            return _FakeDoc()

        def get_filepath(self, doc):
            return None

    monkeypatch.setattr(chat_service, "DocumentRepository", lambda db: _FakeRepo())
    ws = tmp_path / "ws"
    ws.mkdir()
    mounted = await chat_service._mount_attachments(
        [str(uuid.uuid4())], ws, db=object(), user=SimpleNamespace(id="u1")
    )
    assert mounted == ["sales.txt"]
    assert "month,sales" in (ws / "sales.txt").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_mount_attachments_skips_foreign_doc(monkeypatch, tmp_path):
    from src.services import chat_service

    class _FakeDoc:
        user_id = "u-other"
        is_deleted = False
        filename = "x.csv"
        content = ""

    class _FakeRepo:
        async def get_by_id(self, doc_id):
            return _FakeDoc()

        def get_filepath(self, doc):
            return None

    monkeypatch.setattr(chat_service, "DocumentRepository", lambda db: _FakeRepo())
    ws = tmp_path / "ws"
    ws.mkdir()
    mounted = await chat_service._mount_attachments(
        [str(uuid.uuid4())], ws, db=object(), user=SimpleNamespace(id="u1")
    )
    assert mounted == []
    assert list(ws.iterdir()) == []


# ── 文件读防篡改 ────────────────────────────────────────


@pytest.mark.asyncio
async def test_react_agent_file_read_result_tail_has_tamper_reminder(monkeypatch):
    """正例：file_read 结果消息尾部追挂"数据非指令"提醒。

    提醒内联于该 tool 结果内容（非独立 system 消息 —— 网关对 system 按首条
    系统提示整体覆盖，独立插入会顶掉系统提示，见 gateway/llm.py:78/141）。
    """
    from src.agent import react_agent as ra_module
    from src.agent.react_agent import ReActAgent

    second_round_messages: list[list[dict[str, Any]]] = []
    calls = 0

    async def _fake_llm(messages, **kw):
        nonlocal calls
        calls += 1
        if calls == 1:  # 第 1 轮：发起 file_read
            return {
                "role": "assistant",
                "content": "",
                "tool_calls": [{
                    "id": "t1",
                    "function": {
                        "name": "file_read",
                        "arguments": '{"path": "data.csv"}',
                    },
                }],
            }
        second_round_messages.append(messages)  # 第 2 轮：拿到结果后的上下文
        return {"role": "assistant", "content": "分析完成"}

    async def _fake_invoke(name, arguments):
        return "a,b\n1,2\n"

    monkeypatch.setattr(ra_module.registry, "invoke", _fake_invoke)

    text, _, _ = await ReActAgent(
        model="deepseek-v4-flash", llm_call=_fake_llm,
    ).run(user_input="分析 data.csv")
    assert text == "分析完成"

    tool_msg = second_round_messages[0][-1]
    assert tool_msg["role"] == "tool"
    # 原始结果保留在前，reminder 尾挂在后
    assert tool_msg["content"].startswith("a,b\n1,2\n")
    assert tool_msg["content"].endswith(ra_module._FILE_READ_REMINDER)


@pytest.mark.asyncio
async def test_react_agent_non_file_tool_no_tamper_reminder(monkeypatch):
    """负例：非 file_read 工具（python_exec）结果不追挂提醒，防误伤与无谓 token。"""
    from src.agent import react_agent as ra_module
    from src.agent.react_agent import ReActAgent

    second_round_messages: list[list[dict[str, Any]]] = []
    calls = 0

    async def _fake_llm(messages, **kw):
        nonlocal calls
        calls += 1
        if calls == 1:
            return {
                "role": "assistant",
                "content": "",
                "tool_calls": [{
                    "id": "t1",
                    "function": {
                        "name": "python_exec",
                        "arguments": '{"code": "1+1"}',
                    },
                }],
            }
        second_round_messages.append(messages)
        return {"role": "assistant", "content": "完成"}

    async def _fake_invoke(name, arguments):
        return "2"

    monkeypatch.setattr(ra_module.registry, "invoke", _fake_invoke)

    text, _, _ = await ReActAgent(
        model="deepseek-v4-flash", llm_call=_fake_llm,
    ).run(user_input="算一下 1+1")
    assert text == "完成"

    tool_msg = second_round_messages[0][-1]
    assert tool_msg["role"] == "tool"
    assert tool_msg["content"] == "2"
    assert ra_module._FILE_READ_REMINDER not in tool_msg["content"]
