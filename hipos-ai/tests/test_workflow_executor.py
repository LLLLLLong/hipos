"""工作流执行引擎核心逻辑单元测试。

覆盖：变量渲染、switch 多条件、超时重试、并行结构化、循环 break/continue。
全部测试纯函数，无需数据库 / 网络 / LLM。
"""

import asyncio

import pytest

# ── 变量渲染（_render / _render_deep） ─────────────────────


def test_render_simple():
    from src.agent.workflow_executor import _render
    assert _render("hello {{name}}", {"name": "world"}) == "hello world"


def test_render_nested_path():
    from src.agent.workflow_executor import _render
    ctx = {"order": {"status": "signed", "items": [{"name": "A"}, {"name": "B"}]}}
    assert _render("{{order.status}}", ctx) == "signed"
    assert _render("{{order.items[1].name}}", ctx) == "B"


def test_render_json_string_auto_parse():
    from src.agent.workflow_executor import _render
    ctx = {"resp": '{"data": {"list": [10, 20, 30]}}'}
    assert _render("{{resp.data.list[1]}}", ctx) == "20"


def test_render_missing_keeps_placeholder():
    from src.agent.workflow_executor import _render
    assert _render("{{missing}}", {}) == "{{missing}}"
    assert _render("{{order.missing}}", {"order": {}}) == "{{order.missing}}"


def test_render_dict_to_json():
    from src.agent.workflow_executor import _render
    ctx = {"order": {"status": "signed"}}
    assert _render("{{order}}", ctx) == '{"status": "signed"}'


def test_render_deep_recursive():
    from src.agent.workflow_executor import _render_deep
    ctx = {"uid": "U123", "token": "abc"}
    out = _render_deep(
        {"Authorization": "Bearer {{token}}", "meta": {"user": "{{uid}}"}}, ctx
    )
    assert out == {"Authorization": "Bearer abc", "meta": {"user": "U123"}}


# ── switch 多条件 AND（_switch_target / _eval_condition） ──


def test_switch_multi_rule_and():
    from src.agent.workflow_executor import _switch_target
    data = {
        "conditions": [
            {
                "rules": [
                    {"field": "intent", "op": "==", "value": "投诉"},
                    {"field": "urgency", "op": ">", "value": "0.8"},
                ],
                "target": "high_priority",
            },
            {"rules": [{"field": "intent", "op": "==", "value": "投诉"}], "target": "normal"},
        ],
        "default_target": "default",
    }
    assert _switch_target(data, {"intent": "投诉", "urgency": "0.9"}) == "high_priority"
    assert _switch_target(data, {"intent": "投诉", "urgency": "0.3"}) == "normal"
    assert _switch_target(data, {"intent": "咨询", "urgency": "0.1"}) == "default"


def test_switch_legacy_flat_condition():
    from src.agent.workflow_executor import _switch_target
    data = {
        "conditions": [{"field": "intent", "op": "==", "value": "投诉", "target": "old"}],
    }
    assert _switch_target(data, {"intent": "投诉"}) == "old"


def test_switch_empty_rules_not_match():
    from src.agent.workflow_executor import _switch_target
    data = {"conditions": [{"rules": [], "target": "x"}], "default_target": "def"}
    assert _switch_target(data, {"intent": "投诉"}) == "def"


def test_eval_condition_numeric_and_regex():
    from src.agent.workflow_executor import _eval_condition
    assert _eval_condition("0.9", ">", "0.8") is True
    assert _eval_condition("abc", "regex", "^a") is True
    assert _eval_condition("abc", "regex", "^z") is False
    assert _eval_condition("abc", "regex", "[") is False  # 非法正则兜底 False


# ── 超时重试（_retry_async） ─────────────────────────────


@pytest.mark.asyncio
async def test_retry_async_success():
    from src.agent.workflow_executor import _retry_async

    async def fn():
        return "ok"

    result, err = await _retry_async(
        fn, timeout=1, retry=2, node_id="t", timeout_msg="超时", error_msg="失败"
    )
    assert result == "ok"
    assert err == ""


@pytest.mark.asyncio
async def test_retry_async_retries_then_fails():
    from src.agent.workflow_executor import _retry_async

    calls = {"n": 0}

    async def fn():
        calls["n"] += 1
        raise ValueError("boom")

    result, err = await _retry_async(
        fn, timeout=1, retry=2, node_id="t", timeout_msg="超时", error_msg="失败"
    )
    assert result is None
    assert err == "失败"
    assert calls["n"] == 3  # retry=2 → 共 3 次尝试


@pytest.mark.asyncio
async def test_retry_async_timeout():
    from src.agent.workflow_executor import _retry_async

    async def fn():
        await asyncio.sleep(5)

    result, err = await _retry_async(
        fn, timeout=0.1, retry=1, node_id="t", timeout_msg="超时", error_msg="失败"
    )
    assert result is None
    assert err == "超时"


# ── 并行结构化（_run_loop_body 依赖的容器逻辑无法直接测，这里测 _write_outputs + 结果映射）

# 并行容器的 results_map 构造逻辑内嵌在 run_one 闭包里，无法独立调用。
# 改为直接验证 _write_outputs 的结构化输出写入行为。


def test_write_outputs_structured():
    from src.agent.workflow_executor import _write_outputs
    context = {}
    data = {"outputs": [{"name": "body", "type": "string"}, {"name": "code", "type": "number"}]}
    step = {"status": "ok", "result": "fallback", "outputs": {"body": "响应", "code": 200}}
    _write_outputs(context, data, step)
    assert context["body"] == "响应"
    assert context["code"] == 200


def test_write_outputs_legacy_output_key():
    from src.agent.workflow_executor import _write_outputs
    context = {}
    data = {"output_key": "result"}
    step = {"status": "ok", "result": "hello"}
    _write_outputs(context, data, step)
    assert context["result"] == "hello"


# ── 循环 break/continue（_run_loop_body） ─────────────────


@pytest.mark.asyncio
async def test_loop_body_break():
    from src.agent.workflow_executor import _run_loop_body

    nodes = {
        "c1": {"id": "c1", "data": {"nodeType": "code", "code": 'context["_break"]=True; result="stop"'}},  # noqa: E501  # 嵌套 workflow fixture 节点紧凑单行，展开破坏结构
        "c2": {"id": "c2", "data": {"nodeType": "code", "code": 'result="should_not_run"'}},
    }
    steps, last, brk, cont = await _run_loop_body(["c1", "c2"], nodes, [], {})
    assert brk is True
    assert cont is False
    assert last == "stop"
    assert [s["type"] for s in steps] == ["code"]


@pytest.mark.asyncio
async def test_loop_body_switch_route():
    from src.agent.workflow_executor import _run_loop_body

    nodes = {
        "sw": {"id": "sw", "data": {"nodeType": "switch", "conditions": [
            {"field": "x", "op": "==", "value": "yes", "target": "yes_node"}
        ]}},
        "yes_node": {"id": "yes_node", "data": {"nodeType": "code", "code": 'result="YES"', "output_key": "r"}},  # noqa: E501  # 嵌套 workflow fixture 节点紧凑单行，展开破坏结构
        "no_node": {"id": "no_node", "data": {"nodeType": "code", "code": 'result="NO"', "output_key": "r"}},  # noqa: E501  # 嵌套 workflow fixture 节点紧凑单行，展开破坏结构
    }
    edges = [
        {"source": "sw", "target": "yes_node"},
        {"source": "sw", "target": "no_node"},
    ]
    steps, last, brk, cont = await _run_loop_body(
        ["sw", "yes_node", "no_node"], nodes, edges, {"x": "yes"}
    )
    assert last == "YES"
    assert [s["type"] for s in steps] == ["switch", "code"]


@pytest.mark.asyncio
async def test_loop_body_linear_without_edges():
    from src.agent.workflow_executor import _run_loop_body

    nodes = {
        "c1": {"id": "c1", "data": {"nodeType": "code", "code": 'result="A"', "output_key": "a"}},
        "c2": {"id": "c2", "data": {"nodeType": "code", "code": 'result="B"', "output_key": "b"}},
    }
    ctx = {}
    steps, last, brk, cont = await _run_loop_body(["c1", "c2"], nodes, [], ctx)
    assert last == "B"
    assert ctx["a"] == "A"
    assert ctx["b"] == "B"
    assert brk is False
    assert cont is False


# ── 并行扇出 _last 竞态修复 ─────────────────────────────


@pytest.mark.asyncio
async def test_last_not_polluted_by_unrelated_branch():
    """单上游节点的 _last 不应被不相干的并行分支污染。

    场景：start → A → C，start → B（不相干并行分支）。
    C 的直接上游只有 A，执行时 _last 必须是 A 的结果，而不是 B。
    """
    from src.agent.workflow_executor import _execute_flow

    workflow = {
        "nodes": [
            {"id": "start", "data": {"nodeType": "start", "inputs": []}},
            {"id": "A", "data": {"nodeType": "code", "code": 'result="A_RESULT"', "output_key": "a"}},  # noqa: E501  # 嵌套 workflow fixture 节点紧凑单行，展开破坏结构
            {"id": "B", "data": {"nodeType": "code", "code": 'result="B_RESULT"', "output_key": "b"}},  # noqa: E501  # 嵌套 workflow fixture 节点紧凑单行，展开破坏结构
            {"id": "C", "data": {"nodeType": "code", "code": 'result = context.get("_last", "NO_LAST")', "output_key": "c"}},  # noqa: E501  # 嵌套 workflow fixture 节点紧凑单行，展开破坏结构
        ],
        "edges": [
            {"source": "start", "target": "A"},
            {"source": "start", "target": "B"},
            {"source": "A", "target": "C"},
        ],
    }
    result = await _execute_flow(workflow)
    c_step = next(s for s in result["steps"] if s["node_id"] == "C")
    assert c_step["result"] == "A_RESULT"


@pytest.mark.asyncio
async def test_last_merge_takes_latest_upstream():
    """汇合节点的 _last 取最后完成的上游结果。"""
    from src.agent.workflow_executor import _execute_flow

    workflow = {
        "nodes": [
            {"id": "start", "data": {"nodeType": "start", "inputs": []}},
            {"id": "A", "data": {"nodeType": "code", "code": 'result="A"', "output_key": "a"}},
            {"id": "B", "data": {"nodeType": "code", "code": 'result="B"', "output_key": "b"}},
            {"id": "C", "data": {"nodeType": "code", "code": 'result = context.get("_last", "")', "output_key": "c"}},  # noqa: E501  # 嵌套 workflow fixture 节点紧凑单行，展开破坏结构
        ],
        "edges": [
            {"source": "start", "target": "A"},
            {"source": "start", "target": "B"},
            {"source": "A", "target": "C"},
            {"source": "B", "target": "C"},
        ],
    }
    result = await _execute_flow(workflow)
    c_step = next(s for s in result["steps"] if s["node_id"] == "C")
    # 汇合节点 _last 是 A 或 B 中最后完成的，两者都算正确（确定性不保证，但必须是其一）
    assert c_step["result"] in ("A", "B")


@pytest.mark.asyncio
async def test_loop_container_downstream_last():
    """loop 容器下游的 _last 应为聚合结果，而非被覆盖为空。"""
    from src.agent.workflow_executor import _execute_flow

    workflow = {
        "nodes": [
            {"id": "start", "data": {"nodeType": "start", "inputs": []}},
            {"id": "loop1", "data": {"nodeType": "loop", "mode": "count", "count": 2, "max_iterations": 10, "output_key": "loop_results"}},  # noqa: E501  # 嵌套 workflow fixture 节点紧凑单行，展开破坏结构
            {"id": "child1", "data": {"nodeType": "code", "code": 'result="ITEM"+str(context.get("index",0))', "output_key": "x"}, "parentId": "loop1"},  # noqa: E501  # 嵌套 workflow fixture 节点紧凑单行，展开破坏结构
            {"id": "after", "data": {"nodeType": "code", "code": 'result = context.get("_last", "EMPTY")', "output_key": "after"}},  # noqa: E501  # 嵌套 workflow fixture 节点紧凑单行，展开破坏结构
        ],
        "edges": [
            {"source": "start", "target": "loop1"},
            {"source": "loop1", "target": "after"},
        ],
    }
    result = await _execute_flow(workflow)
    after = next(s for s in result["steps"] if s["node_id"] == "after")
    assert after["result"].startswith("[")  # 聚合结果是 JSON 数组
    assert "EMPTY" not in after["result"]
