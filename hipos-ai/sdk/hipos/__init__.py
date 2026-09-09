"""hipos AI Python SDK

Usage:
    from hipos import HiposClient

    client = HiposClient(api_key="hipos-xxx")
    # or client = HiposClient(email="admin@hipos.ai", password="ant.design")

    # Chat
    response = client.chat.generate("你好，1+1等于几？")
    for chunk in client.chat.stream("讲个笑话"):
        print(chunk, end="")

    # Conversations
    convs = client.conversations.list()
    msgs = client.conversations.messages(conv_id)
    client.conversations.create("新对话")
    client.conversations.delete(conv_id)

    # Agent
    result = client.agent.run("计算 128*37")
    tools = client.agent.tools()

    # Workflow（流程发现/运行/值守审批/执行跟踪）
    wfs = client.workflow.list()
    run = client.workflow.run(wf_id, inputs={"customer": "张三"})
    client.workflow.resume(run["execution_id"], decision="approve", inputs={"note": "已核"})

    # Knowledge（RAG 检索/增强问答）
    docs = client.knowledge.search("发票识别准确率")
    answer = client.knowledge.query("上季度营收多少？")
"""

import httpx


class ChatAPI:
    def __init__(self, client: "HiposClient"):
        self._c = client

    def generate(self, content: str, model: str | None = None) -> dict:
        resp = self._c._post("/api/v1/chat/generate", json={
            "messages": [{"role": "user", "content": content}],
            "model": model,
        })
        return resp.json()

    def stream(self, content: str, model: str | None = None):
        return self._c._stream("/api/v1/chat", json={
            "messages": [{"role": "user", "content": content}],
            "model": model,
        })


class ConversationsAPI:
    def __init__(self, client: "HiposClient"):
        self._c = client

    def list(self):
        return self._c._get("/api/v1/conversations").json()

    def create(self, title: str = "新对话") -> dict:
        return self._c._post("/api/v1/conversations", json={"title": title}).json()

    def messages(self, conv_id: str):
        return self._c._get(f"/api/v1/conversations/{conv_id}/messages").json()

    def delete(self, conv_id: str) -> None:
        self._c._delete(f"/api/v1/conversations/{conv_id}")


class AgentAPI:
    def __init__(self, client: "HiposClient"):
        self._c = client

    def run(self, input_text: str) -> dict:
        return self._c._post("/api/v1/agent/run", json={"input": input_text}).json()

    def tools(self):
        return self._c._get("/api/v1/agent/tools").json()


class WorkflowAPI:
    """流程编排：触发运行、值守审批续跑、跟踪执行。"""

    def __init__(self, client: "HiposClient"):
        self._c = client

    def list(self, page: int = 1, page_size: int = 20) -> dict:
        """流程列表（分页）→ {items, total, page, page_size}。"""
        return self._c._get(
            f"/api/v1/workflows?page={page}&page_size={page_size}"
        ).json()

    def run(self, workflow_id: str, inputs: dict | None = None) -> dict:
        """运行流程 → 执行上下文（含 execution_id，等待值守审批时交 resume）。"""
        body: dict = {}
        if inputs is not None:
            body["inputs"] = inputs
        return self._c._post(
            f"/api/v1/workflows/{workflow_id}/run", json=body
        ).json()

    def executions(self, workflow_id: str) -> dict:
        """某流程的执行历史（含值守挂起待审批项）。"""
        return self._c._get(
            f"/api/v1/workflows/{workflow_id}/executions"
        ).json()

    def resume(self, execution_id: str, decision: str, inputs: dict | None = None) -> dict:
        """值守续跑：approve=通过（可注入 inputs）续跑；reject=拒绝中止。"""
        body: dict = {"decision": decision}
        if inputs is not None:
            body["inputs"] = inputs
        return self._c._post(
            f"/api/v1/workflows/executions/{execution_id}/resume", json=body
        ).json()


class KnowledgeAPI:
    """知识库检索（RAG）：混合检索 + 增强问答。"""

    def __init__(self, client: "HiposClient"):
        self._c = client

    def search(self, query: str, top_k: int = 5, collection_id: str | None = None) -> dict:
        """混合检索 → {query, results, total}（相关文档块）。"""
        body: dict = {"query": query, "top_k": top_k}
        if collection_id is not None:
            body["collection_id"] = collection_id
        return self._c._post("/api/v1/rag/search", json=body).json()

    def query(self, question: str, top_k: int = 5, collection_id: str | None = None) -> dict:
        """RAG 增强问答 → {question, answer, sources}。"""
        body: dict = {"question": question, "top_k": top_k}
        if collection_id is not None:
            body["collection_id"] = collection_id
        return self._c._post("/api/v1/rag/query", json=body).json()


class HiposClient:
    def __init__(
        self,
        api_key: str | None = None,
        email: str | None = None,
        password: str | None = None,
        base_url: str = "http://localhost:8500",
    ):
        self.base_url = base_url.rstrip("/")
        self._httpx = httpx.Client(timeout=60)
        self._auth_header: dict[str, str] = {}

        if api_key:
            self._auth_header = {"Authorization": f"Bearer {api_key}"}
        elif email and password:
            resp = self._post(
                "/api/v1/auth/login",
                json={"username": email, "password": password},
                auth_skip=True,
            )
            token = resp.json().get("token", "")
            self._auth_header = {"Authorization": f"Bearer {token}"}

        self.chat = ChatAPI(self)
        self.conversations = ConversationsAPI(self)
        self.agent = AgentAPI(self)
        self.workflow = WorkflowAPI(self)
        self.knowledge = KnowledgeAPI(self)

    def _get(self, path: str) -> httpx.Response:
        return self._httpx.get(f"{self.base_url}{path}", headers=self._auth_header)

    def _post(self, path: str, json: dict | None = None, auth_skip: bool = False) -> httpx.Response:
        headers = {} if auth_skip else self._auth_header
        return self._httpx.post(f"{self.base_url}{path}", json=json, headers=headers)

    def _delete(self, path: str) -> httpx.Response:
        return self._httpx.delete(f"{self.base_url}{path}", headers=self._auth_header)

    def _stream(self, path: str, json: dict):
        import json as _json
        with self._httpx.stream(
            "POST", f"{self.base_url}{path}", json=json, headers=self._auth_header
        ) as r:
            for line in r.iter_lines():
                if line.startswith("data: "):
                    try:
                        event = _json.loads(line[6:])
                        if event.get("type") == "content":
                            yield event["delta"]
                    except _json.JSONDecodeError:
                        pass

    def close(self):
        self._httpx.close()
