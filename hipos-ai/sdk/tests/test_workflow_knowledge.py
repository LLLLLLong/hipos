"""SDK 扩面：Workflow / Knowledge 能力调用契约测试 —— 纯 mock 零网络。

断言 URL 路径 + payload 精确对齐后端真实契约（workflow_api / rag_api）：
- run 无 inputs 发空体 {}（RunWorkflowRequest.inputs 可选，POST 带 body 需 {}）
- resume 恒带 decision，inputs 可选追加
- rag 可选 collection_id 无值时不出现在 payload
"""

from hipos import HiposClient


def test_workflow_list_paginates(fake_httpx):
    client = HiposClient(api_key="k")
    client.workflow.list(page=2, page_size=50)

    method, url, _ = fake_httpx.calls[0]
    assert method == "get"
    assert url.endswith("/api/v1/workflows?page=2&page_size=50")


def test_workflow_run_with_inputs(fake_httpx):
    client = HiposClient(api_key="k")
    client.workflow.run("wf-1", inputs={"customer": "张三"})

    method, url, payload, _ = fake_httpx.calls[0]
    assert method == "post"
    assert url.endswith("/api/v1/workflows/wf-1/run")
    assert payload == {"inputs": {"customer": "张三"}}


def test_workflow_run_without_inputs_sends_empty_body(fake_httpx):
    client = HiposClient(api_key="k")
    client.workflow.run("wf-2")

    _, url, payload, _ = fake_httpx.calls[0]
    assert url.endswith("/api/v1/workflows/wf-2/run")
    assert payload == {}


def test_workflow_executions_lists_by_workflow(fake_httpx):
    client = HiposClient(api_key="k")
    client.workflow.executions("wf-1")

    method, url, _ = fake_httpx.calls[0]
    assert method == "get"
    assert url.endswith("/api/v1/workflows/wf-1/executions")


def test_workflow_resume_approve_with_inputs(fake_httpx):
    client = HiposClient(api_key="k")
    client.workflow.resume("ex-1", decision="approve", inputs={"note": "已核"})

    method, url, payload, _ = fake_httpx.calls[0]
    assert method == "post"
    assert url.endswith("/api/v1/workflows/executions/ex-1/resume")
    assert payload == {"decision": "approve", "inputs": {"note": "已核"}}


def test_workflow_resume_reject_without_inputs(fake_httpx):
    client = HiposClient(api_key="k")
    client.workflow.resume("ex-2", decision="reject")

    _, url, payload, _ = fake_httpx.calls[0]
    assert url.endswith("/api/v1/workflows/executions/ex-2/resume")
    assert payload == {"decision": "reject"}


def test_knowledge_search_defaults(fake_httpx):
    client = HiposClient(api_key="k")
    client.knowledge.search("发票识别准确率")

    method, url, payload, _ = fake_httpx.calls[0]
    assert method == "post"
    assert url.endswith("/api/v1/rag/search")
    assert payload == {"query": "发票识别准确率", "top_k": 5}


def test_knowledge_search_with_collection(fake_httpx):
    client = HiposClient(api_key="k")
    client.knowledge.search("工单分类", collection_id="col-1")

    _, url, payload, _ = fake_httpx.calls[0]
    assert url.endswith("/api/v1/rag/search")
    assert payload == {"query": "工单分类", "top_k": 5, "collection_id": "col-1"}


def test_knowledge_query_enhanced_answer(fake_httpx):
    client = HiposClient(api_key="k")
    client.knowledge.query("上季度营收多少？")

    method, url, payload, _ = fake_httpx.calls[0]
    assert method == "post"
    assert url.endswith("/api/v1/rag/query")
    assert payload == {"question": "上季度营收多少？", "top_k": 5}
