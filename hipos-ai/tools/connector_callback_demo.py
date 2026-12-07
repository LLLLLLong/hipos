"""connector 等待回调节点 —— 可运行案例。

场景：
  1. connector 节点调用远程任务接口，并带上 callback_url / callback_token
  2. 节点挂起，执行记录 status=awaiting
  3. 远程系统完成后回调 /api/v1/workflow-callbacks/{callback_id}
  4. hipos 用回调 payload 恢复同一次执行，继续下游节点

本案例用 127.0.0.1 上的 mock HTTP server 模拟远程系统，实际会走 connector
出站 HTTP；仅对本地 mock 临时绕过 SSRF 校验，生产请使用公网地址。

运行（hipos-ai 目录，后端需已在 8500 运行）：
  PYTHONPATH=. PYTHONUTF8=1 .venv/Scripts/python.exe tools/connector_callback_demo.py
"""

import asyncio
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx
from sqlalchemy import delete, select

import src.agent.workflow_executor as wf_exec

# 仅本 demo：允许 connector 访问本地 mock；生产不要这样做
wf_exec._validate_url = lambda url: None

captured: dict[str, Any] = {}
BASE = "http://127.0.0.1:8500"


class MockRemote(BaseHTTPRequestHandler):
    """模拟远程任务系统：接收请求并记录 callback_url/token。"""

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        captured["body"] = json.loads(raw.decode("utf-8"))
        payload = json.dumps({"accepted": True}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args: Any) -> None:
        """静默 mock server 访问日志。"""


def build_flow(connector_id: str, action_id: str) -> dict[str, Any]:
    return {
        "nodes": [
            {
                "id": "start",
                "type": "start",
                "data": {
                    "label": "开始",
                    "nodeType": "start",
                    "inputs": [
                        {"name": "job_id", "type": "string", "default": "demo-job"}
                    ],
                },
            },
            {
                "id": "call_remote",
                "type": "connector",
                "data": {
                    "label": "触发远程任务",
                    "nodeType": "connector",
                    "connector_id": connector_id,
                    "action_id": action_id,
                    "mode": "async_wait",
                    "callback": {
                        "timeout_seconds": 60,
                        "output_ref": "callback_payload",
                    },
                    "params": [
                        {"name": "job_id", "value": "{{job_id}}"},
                        {"name": "callback_url", "value": "{{callback_url}}"},
                        {"name": "callback_token", "value": "{{callback_token}}"},
                    ],
                },
            },
            {
                "id": "handle",
                "type": "code",
                "data": {
                    "label": "处理回调",
                    "nodeType": "code",
                    "code": (
                        "result = '收到远程回调：' + "
                        "str(context.get('callback_payload'))"
                    ),
                    "outputs": [{"name": "summary", "type": "string"}],
                },
            },
            {
                "id": "end",
                "type": "end",
                "data": {"label": "结束", "nodeType": "end", "output_key": "summary"},
            },
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "call_remote"},
            {"id": "e2", "source": "call_remote", "target": "handle"},
            {"id": "e3", "source": "handle", "target": "end"},
        ],
    }


async def main() -> None:
    try:
        health = httpx.get(f"{BASE}/health", timeout=5)
    except Exception as exc:
        print(f"后端未启动或不可达：{exc}")
        return
    if health.status_code != 200:
        print(f"后端健康检查失败：HTTP {health.status_code}")
        return

    import src.infra.database as database
    from src.models.connector import Connector, ConnectorAction
    from src.models.workflow import Workflow
    from src.models.workflow_callback import WorkflowCallback
    from src.models.workflow_execution import WorkflowExecution
    from src.services.workflow_runtime_service import run_and_record

    server = ThreadingHTTPServer(("127.0.0.1", 0), MockRemote)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    suffix = uuid.uuid4().hex[:8]

    async with database.AsyncSessionLocal() as db:
        conn = Connector(
            code=f"DEMO-{suffix}",
            name="回调节点示例(mock remote)",
            type="rest",
            base_url=f"http://127.0.0.1:{port}",
            auth_type="none",
            auth_config={},
            field_map={},
            is_active=True,
        )
        db.add(conn)
        await db.flush()
        action = ConnectorAction(
            connector_id=conn.id,
            code=f"trigger_job_{suffix}",
            name="触发远程任务",
            method="POST",
            path="/trigger",
            params_schema=[
                {"name": "job_id", "type": "string", "required": True},
                {"name": "callback_url", "type": "string", "required": True},
                {"name": "callback_token", "type": "string", "required": True},
            ],
            danger="read",
            idempotent=False,
            is_active=True,
        )
        db.add(action)
        await db.flush()
        wf = Workflow(
            name=f"connector 回调节点示例-{suffix}",
            description="connector wait_for_callback 可运行案例",
            flow_definition=build_flow(str(conn.id), str(action.id)),
            status="active",
            is_active=True,
        )
        db.add(wf)
        await db.commit()
        wf_id, conn_id, action_id = wf.id, conn.id, action.id

    try:
        print("=== connector 回调节点示例 ===")
        print(f"mock 远程系统: http://127.0.0.1:{port}/trigger")
        result = await run_and_record(
            wf, {"job_id": f"job-{suffix}"}, source_type="manual"
        )
        print("节点执行结果:", result.get("status"))

        body = captured.get("body") or {}
        callback_url = body.get("callback_url")
        callback_token = body.get("callback_token")
        print("远程收到的 callback_url:", callback_url)
        print("远程收到 callback_token:", "是" if callback_token else "否")

        resp = httpx.post(
            callback_url,
            json={
                "callback_token": callback_token,
                "status": "success",
                "result": {"job_id": body.get("job_id"), "processed": True},
            },
            timeout=30,
        )
        print("回调 HTTP:", resp.status_code)
        print("回调响应:", json.dumps(resp.json(), ensure_ascii=False))

        async with database.AsyncSessionLocal() as db:
            cb = (
                await db.execute(
                    select(WorkflowCallback).where(
                        WorkflowCallback.workflow_id == wf_id
                    )
                )
            ).scalar_one()
            exe = (
                await db.execute(
                    select(WorkflowExecution)
                    .where(WorkflowExecution.workflow_id == wf_id)
                    .order_by(WorkflowExecution.created_at.desc())
                )
            ).scalars().first()
            print("callback 行:", cb.status, "次数:", cb.callback_count)
            print("执行记录:", exe.status, "输出:", exe.output)
    finally:
        async with database.AsyncSessionLocal() as db:
            await db.execute(
                delete(WorkflowCallback).where(WorkflowCallback.workflow_id == wf_id)
            )
            await db.execute(
                delete(WorkflowExecution).where(WorkflowExecution.workflow_id == wf_id)
            )
            await db.execute(delete(Workflow).where(Workflow.id == wf_id))
            await db.execute(
                delete(ConnectorAction).where(ConnectorAction.id == action_id)
            )
            await db.execute(delete(Connector).where(Connector.id == conn_id))
            await db.commit()
        server.shutdown()
        server.server_close()
        print("示例数据已清理")


if __name__ == "__main__":
    asyncio.run(main())
