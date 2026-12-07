"""远程调度任务回调示例（方案二：Webhook 回调 + job_context 表）。

链路：
  1. 确保后续工作流「远程任务回调处理」存在（开始节点 trigger=webhook:remote-job-done）
  2. 创建 Service Account，模拟远程系统回调身份
  3. 登记 job_context：job_id → 后续工作流 + 业务上下文（order_no/customer）
  4. 模拟远程调度器执行完成，回调 POST /api/v1/webhook-trigger/remote-job-done
  5. webhook-trigger 按 job_id 取回 context，与回调 body 合并后执行后续工作流
  6. 查询任务状态、回调次数与后续工作流输出

运行（hipos-ai 目录）：
  HIPOS_PASSWORD='你的 admin 密码' .venv/Scripts/python.exe tools/remote_job_callback_demo.py
"""

import argparse
import json
import os
import sys
import time
from typing import Any

import httpx

FOLLOW_UP_NAME = "远程任务回调处理"
CALLBACK_PATH = "remote-job-done"

HANDLE_CODE = """\
result = (
    "远程任务回调处理完成"
    + " | job_id=" + str(context.get("job_id"))
    + " | order_no=" + str(context.get("order_no"))
    + " | customer=" + str(context.get("customer"))
    + " | remote_status=" + str(context.get("status"))
    + " | remote_result=" + str(context.get("result"))
)
"""

FLOW: dict[str, Any] = {
    "nodes": [
        {
            "id": "start",
            "type": "start",
            "position": {"x": 80, "y": 160},
            "sourcePosition": "right",
            "targetPosition": "left",
            "data": {
                "label": "开始",
                "nodeType": "start",
                "icon": "▶",
                "inputs": [
                    {"name": "job_id", "type": "string", "default": ""},
                    {"name": "status", "type": "string", "default": ""},
                    {"name": "result", "type": "string", "default": ""},
                    {"name": "order_no", "type": "string", "default": ""},
                    {"name": "customer", "type": "string", "default": ""},
                ],
                "trigger": {"type": "webhook", "path": CALLBACK_PATH},
            },
        },
        {
            "id": "handle",
            "type": "code",
            "position": {"x": 340, "y": 160},
            "sourcePosition": "right",
            "targetPosition": "left",
            "data": {
                "label": "处理回调",
                "nodeType": "code",
                "icon": "</>",
                "code": HANDLE_CODE,
                "outputs": [{"name": "summary", "type": "string"}],
            },
        },
        {
            "id": "end",
            "type": "end",
            "position": {"x": 600, "y": 160},
            "sourcePosition": "right",
            "targetPosition": "left",
            "data": {
                "label": "结束",
                "nodeType": "end",
                "icon": "■",
                "output_key": "summary",
            },
        },
    ],
    "edges": [
        {"id": "e_start_handle", "source": "start", "target": "handle"},
        {"id": "e_handle_end", "source": "handle", "target": "end"},
    ],
}


def check(resp: httpx.Response, expected: tuple[int, ...] = (200,)) -> httpx.Response:
    """校验 HTTP 状态，失败时打印响应并退出。"""
    if resp.status_code not in expected:
        print(f"HTTP {resp.status_code}: {resp.text}")
        sys.exit(1)
    return resp


def login(client: httpx.Client, password: str) -> None:
    """以 admin 登录，cookie 保存在 client 中。"""
    check(client.post("/api/v1/auth/login", json={"username": "admin", "password": password}))
    print("登录成功")


def ensure_follow_up_workflow(client: httpx.Client) -> str:
    """确保后续工作流存在且为 active，返回 workflow id。"""
    r = check(
        client.get(
            "/api/v1/workflows",
            params={"q": FOLLOW_UP_NAME, "page": 1, "page_size": 100},
        )
    )
    wf_id = next(
        (item["id"] for item in r.json().get("items", []) if item["name"] == FOLLOW_UP_NAME),
        None,
    )
    if wf_id is None:
        r = check(
            client.post(
                "/api/v1/workflows",
                json={
                    "name": FOLLOW_UP_NAME,
                    "description": "远程调度任务回调后的后续处理流程（Webhook 触发）",
                    "flow_definition": FLOW,
                },
            ),
            (201,),
        )
        wf_id = r.json()["id"]
        print(f"创建后续工作流: {wf_id}")
    else:
        print(f"复用后续工作流: {wf_id}")

    # 强制刷新定义与发布状态，保证 trigger path / 节点配置与脚本一致
    check(
        client.put(
            f"/api/v1/workflows/{wf_id}",
            json={"flow_definition": FLOW, "status": "active", "is_active": True},
        )
    )
    return wf_id


def create_service_account(client: httpx.Client) -> dict[str, Any]:
    """创建模拟远程系统的 Service Account（密钥仅本次返回）。"""
    r = check(
        client.post(
            "/api/v1/service-accounts",
            json={
                "name": f"remote-scheduler-demo-{int(time.time())}",
                "scopes": "*",
                "description": "远程调度任务回调演示用",
            },
        ),
        (201,),
    )
    sa = r.json()
    print(f"创建 Service Account: {sa['id']} ({sa['key_prefix']}...)")
    return sa


def register_job(client: httpx.Client, workflow_id: str, job_id: str) -> dict[str, Any]:
    """登记 job_context：job_id → 后续工作流 + 业务上下文。"""
    r = check(
        client.post(
            "/api/v1/workflow-jobs",
            json={
                "job_id": job_id,
                "workflow_id": workflow_id,
                "context": {"order_no": "ORD-2026001", "customer": "张三"},
            },
        ),
        (200, 201),
    )
    job = r.json()
    print(
        f"登记远程任务: job_id={job['job_id']} status={job['status']} "
        f"callback_path={job['callback_path']}"
    )
    return job


def simulate_remote_callback(
    base_url: str, sa_key: str, job_id: str, callback_path: str
) -> httpx.Response:
    """模拟远程调度器完成后的回调（Service Account Bearer）。"""
    url = f"{base_url.rstrip('/')}/api/v1/webhook-trigger/{callback_path}"
    headers = {
        "Authorization": f"Bearer {sa_key}",
        # 同一任务重复回调使用同一幂等键，验证去重
        "Idempotency-Key": f"{job_id}-done",
    }
    body = {
        "job_id": job_id,
        "status": "success",
        "result": "远程调度任务执行完成",
    }
    r = httpx.post(url, json=body, headers=headers, timeout=60)
    check(r)
    return r


def main() -> None:
    parser = argparse.ArgumentParser(description="远程调度任务回调示例")
    parser.add_argument(
        "--base-url",
        default=os.getenv("HIPOS_BASE_URL", "http://127.0.0.1:8500"),
        help="hipos 后端地址",
    )
    parser.add_argument(
        "--password",
        default=os.getenv("HIPOS_PASSWORD", ""),
        help="admin 密码（也可用 HIPOS_PASSWORD 环境变量）",
    )
    args = parser.parse_args()
    if not args.password:
        print("请通过 HIPOS_PASSWORD 环境变量或 --password 提供 admin 密码")
        sys.exit(2)

    base_url = args.base_url.rstrip("/")
    job_id = f"job-{int(time.time())}-{os.getpid()}"

    with httpx.Client(base_url=base_url, timeout=60) as client:
        login(client, args.password)
        wf_id = ensure_follow_up_workflow(client)
        sa = create_service_account(client)
        job = register_job(client, wf_id, job_id)

        print("模拟远程调度器执行，2 秒后回调...")
        time.sleep(2)
        first = simulate_remote_callback(base_url, sa["key"], job_id, job["callback_path"])
        print("首次回调响应:")
        print(json.dumps(first.json(), ensure_ascii=False, indent=2))

        # 重复回调：同一 Idempotency-Key 应命中 WebhookDelivery 去重
        second = simulate_remote_callback(base_url, sa["key"], job_id, job["callback_path"])
        print(
            "重复回调:",
            "X-Dedup-Replay=" + str(second.headers.get("X-Dedup-Replay")),
            "job_status=" + str(second.json().get("job_status")),
        )

        r = check(client.get(f"/api/v1/workflow-jobs/{job_id}"))
        state = r.json()
        print(
            "任务最终状态: "
            f"status={state['status']} callback_count={state['callback_count']} "
            f"last_callback_at={state['last_callback_at']}"
        )

        r = check(
            client.get(
                f"/api/v1/workflows/{wf_id}/executions",
                params={"page": 1, "page_size": 5},
            )
        )
        executions = r.json()
        print(f"后续工作流执行记录总数: {executions['total']}")
        for item in executions.get("items", [])[:3]:
            print(
                f"  - {item['id']} status={item['status']} "
                f"duration_ms={item['duration_ms']}"
            )

        # 清理演示用 SA；任务上下文与后续工作流保留，便于在页面上查看
        r = client.delete(f"/api/v1/service-accounts/{sa['id']}")
        print(f"清理 Service Account: HTTP {r.status_code}")


if __name__ == "__main__":
    main()
