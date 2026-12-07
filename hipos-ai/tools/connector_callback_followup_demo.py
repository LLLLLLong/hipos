"""connector 回调节点 —— 完整后续动作示例。

链路：
  connector(async_wait) 调用远程任务
    → 回调 payload 写入 callback_payload
    → 代码节点解析 remote_status / ticket_id / summary
    → switch
        ├─ resolved：connector 更新工单 → 代码生成客服回复 → 结束
        └─ 其他：awaiting 人工审核 → 结束

运行（hipos-ai 目录，后端需在 8500 运行）：
  PYTHONPATH=. PYTHONUTF8=1 .venv/Scripts/python.exe tools/connector_callback_followup_demo.py
"""

import asyncio
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx
from sqlalchemy import delete

import src.agent.workflow_executor as wf_exec

# 仅 demo：允许 connector 访问本地 mock；生产使用公网地址
wf_exec._validate_url = lambda url: None

captured: dict[str, Any] = {}
BASE = "http://127.0.0.1:8500"


class MockRemote(BaseHTTPRequestHandler):
    """模拟远程任务系统 + 工单系统。"""

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        body = json.loads(raw.decode("utf-8")) if raw else {}
        if self.path.startswith("/trigger"):
            captured["trigger"] = body
            payload = {"accepted": True}
        elif self.path.startswith("/tickets/"):
            captured.setdefault("tickets", []).append(
                {"path": self.path, "body": body}
            )
            payload = {"updated": True}
        else:
            self.send_response(404)
            self.end_headers()
            return
        data = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: Any) -> None:
        """静默 mock 访问日志。"""


def build_flow(connector_id: str, run_action_id: str) -> dict[str, Any]:
    return {
        "nodes": [
            {
                "id": "start",
                "type": "start",
                "data": {
                    "label": "开始",
                    "nodeType": "start",
                    "inputs": [
                        {"name": "job_id", "type": "string", "default": "job"},
                        {"name": "ticket_id", "type": "string", "default": "TK-001"},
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
                    "action_id": run_action_id,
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
                "id": "parse_callback",
                "type": "code",
                "data": {
                    "nodeType": "code",
                    "label": "解析回调",
                    "code": (
                        "payload = context.get('callback_payload') or {}\n"
                        "remote_status = str(payload.get('remote_status', ''))\n"
                        "ticket_id = str(payload.get('ticket_id') or "
                        "context.get('ticket_id', ''))\n"
                        "summary = str(payload.get('summary', ''))\n"
                        "result = {\n"
                        "    'remote_status': remote_status,\n"
                        "    'ticket_id': ticket_id,\n"
                        "    'summary': summary,\n"
                        "}"
                    ),
                    "outputs": [
                        {"name": "remote_status", "type": "string"},
                        {"name": "ticket_id", "type": "string"},
                        {"name": "summary", "type": "string"},
                    ],
                },
            },
            {
                "id": "route",
                "type": "switch",
                "data": {
                    "label": "按回调结果分流",
                    "nodeType": "switch",
                    "conditions": [
                        {
                            "rules": [
                                {
                                    "field": "remote_status",
                                    "op": "==",
                                    "value": "resolved",
                                }
                            ],
                            "target": "update_ticket",
                        }
                    ],
                    "default_target": "human_review",
                },
            },
            {
                "id": "update_ticket",
                "type": "code",
                "data": {
                    "nodeType": "code",
                    "label": "更新工单（示例）",
                    "code": (
                        "ticket_id = str(context.get('ticket_id', ''))\n"
                        "result = '工单 ' + ticket_id + ' 已更新为 resolved'"
                    ),
                    "outputs": [{"name": "update_result", "type": "string"}],
                },
            },
            {
                "id": "reply",
                "type": "code",
                "data": {
                    "nodeType": "code",
                    "label": "生成客服回复",
                    "code": (
                        "summary = str(context.get('summary', ''))\n"
                        "result = '工单已处理完成：' + summary"
                    ),
                    "outputs": [{"name": "reply", "type": "string"}],
                },
            },
            {
                "id": "end_success",
                "type": "end",
                "data": {"label": "成功结束", "nodeType": "end", "output_key": "reply"},
            },
            {
                "id": "human_review",
                "type": "awaiting",
                "data": {
                    "label": "人工审核",
                    "nodeType": "awaiting",
                    "mode": "approval",
                    "prompt": (
                        "远程任务 {{ticket_id}} 处理失败，请人工审核：\n"
                        "{{summary}}"
                    ),
                    "ref": "approval",
                    "outputs": [{"name": "approval", "type": "string"}],
                },
            },
            {
                "id": "end_human",
                "type": "end",
                "data": {
                    "label": "人工处理结束",
                    "nodeType": "end",
                    "output_key": "approval",
                },
            },
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "call_remote"},
            {"id": "e2", "source": "call_remote", "target": "parse_callback"},
            {"id": "e3", "source": "parse_callback", "target": "route"},
            {"id": "e4", "source": "route", "target": "update_ticket"},
            {"id": "e5", "source": "route", "target": "human_review"},
            {"id": "e6", "source": "update_ticket", "target": "reply"},
            {"id": "e7", "source": "reply", "target": "end_success"},
            {"id": "e8", "source": "human_review", "target": "end_human"},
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

    from src.infra.database import AsyncSessionLocal
    from src.models.connector import Connector, ConnectorAction, ConnectorCall
    from src.models.workflow import Workflow
    from src.models.workflow_callback import WorkflowCallback
    from src.models.workflow_execution import WorkflowExecution
    from src.services.workflow_runtime_service import run_and_record

    server = ThreadingHTTPServer(("127.0.0.1", 0), MockRemote)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    suffix = uuid.uuid4().hex[:8]

    async with AsyncSessionLocal() as db:
        conn = Connector(
            code=f"FOLLOW-{suffix}",
            name="回调后续动作示例(mock)",
            type="rest",
            base_url=f"http://127.0.0.1:{port}",
            auth_type="none",
            auth_config={},
            field_map={},
            is_active=True,
        )
        db.add(conn)
        await db.flush()
        run_action = ConnectorAction(
            connector_id=conn.id,
            code=f"run_job_{suffix}",
            name="触发远程任务",
            method="POST",
            path="/trigger",
            params_schema=[
                {"name": "job_id", "type": "string", "required": True},
                {"name": "callback_url", "type": "string", "required": True},
                {"name": "callback_token", "type": "string", "required": True},
            ],
            danger="read",
            is_active=True,
        )
        db.add(run_action)
        await db.flush()
        wf = Workflow(
            name=f"回调后续动作示例-{suffix}",
            description="回调成功后更新工单并回复；失败转人工",
            flow_definition=build_flow(str(conn.id), str(run_action.id)),
            status="active",
            is_active=True,
        )
        db.add(wf)
        await db.commit()
        wf_id, conn_id = wf.id, conn.id

    async def run_scenario(
        label: str,
        job_id: str,
        ticket_id: str,
        result: dict[str, Any],
    ) -> None:
        captured.pop("trigger", None)
        captured.pop("tickets", None)
        started = await run_and_record(
            wf,
            {"job_id": job_id, "ticket_id": ticket_id},
            source_type="manual",
        )
        body = captured.get("trigger") or {}
        response = httpx.post(
            body.get("callback_url"),
            json={
                "callback_token": body.get("callback_token"),
                "status": "success",
                "result": result,
            },
            timeout=60,
        )
        print(f"\n[{label}] 节点状态:", started.get("status"))
        print(f"[{label}] 回调 HTTP:", response.status_code)
        print(f"[{label}] 回调响应:", json.dumps(response.json(), ensure_ascii=False))
        execution_id = response.json().get("execution_id")
        async with AsyncSessionLocal() as db:
            exe = await db.get(WorkflowExecution, uuid.UUID(execution_id))
            print(
                f"[{label}] execution:",
                exe.status,
                "output:",
                exe.output,
                "error:",
                exe.error,
            )
            if exe.pending_info:
                print(f"[{label}] 待人工:", exe.pending_info.get("prompt"))

    try:
        await run_scenario(
            "成功",
            f"job-ok-{suffix}",
            f"TK-OK-{suffix}",
            {
                "ticket_id": f"TK-OK-{suffix}",
                "remote_status": "resolved",
                "summary": "退款已处理",
            },
        )
        await run_scenario(
            "失败转人工",
            f"job-fail-{suffix}",
            f"TK-FAIL-{suffix}",
            {
                "ticket_id": f"TK-FAIL-{suffix}",
                "remote_status": "failed",
                "summary": "远程处理失败，需要人工介入",
            },
        )
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(
                delete(ConnectorCall).where(ConnectorCall.connector_id == conn_id)
            )
            await db.execute(
                delete(WorkflowCallback).where(
                    WorkflowCallback.workflow_id == wf_id
                )
            )
            await db.execute(
                delete(WorkflowExecution).where(
                    WorkflowExecution.workflow_id == wf_id
                )
            )
            await db.execute(delete(Workflow).where(Workflow.id == wf_id))
            await db.execute(
                delete(ConnectorAction).where(ConnectorAction.connector_id == conn_id)
            )
            await db.execute(delete(Connector).where(Connector.id == conn_id))
            await db.commit()
        server.shutdown()
        server.server_close()
        print("\n示例数据已清理")


if __name__ == "__main__":
    asyncio.run(main())
