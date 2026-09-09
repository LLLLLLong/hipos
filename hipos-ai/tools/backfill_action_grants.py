"""存量回填：为已存在 connector 节点的流程补齐动作预授权。

背景：动作级授权上线后写/破坏性动作默认只读——历史已配置 write/destructive 动作的流程
未迁移时真实外呼会被授权闸拒绝。本脚本扫描全部流程 flow_definition 的 connector 节点，
把节点引用的动作（danger ∈ write/destructive）按其分级 upsert 成流程 grant，
保证存量流程行为与动作级授权上线前一致；read 动作不需要 grant，跳过。

用法（在 hipos-ai/ 下）：
    python tools/backfill_action_grants.py [--dry-run]
默认 dry-run 只打印将写入的 grant；加 --dry-run=no 实际落库。
"""

import argparse
import asyncio
import json
import uuid
from typing import Any

from sqlalchemy import select

from src.crud.connector_action_repository import ConnectorActionRepository
from src.crud.connector_grant_repository import ConnectorActionGrantRepository
from src.infra.database import AsyncSessionLocal
from src.models.workflow import Workflow


def _collect_connector_refs(flow: Any) -> list[dict[str, Any]]:
    """从流程定义抽 connector 节点引用：连接器 id + 动作 id/code（无动作的裸调跳过）。"""
    refs: list[dict[str, Any]] = []
    nodes = flow.get("nodes", []) if isinstance(flow, dict) else []
    for n in nodes:
        data = n.get("data", {}) if isinstance(n, dict) else {}
        if data.get("nodeType") != "connector":
            continue
        connector_id = str(data.get("connector_id") or "").strip()
        action_id = str(data.get("action_id") or "").strip()
        action_code = str(data.get("action_code") or "").strip()
        if not connector_id or not (action_id or action_code):
            continue  # 裸调（无动作契约）不受闸约束
        refs.append(
            {
                "connector_id": connector_id,
                "action_id": action_id or None,
                "action_code": action_code or None,
            }
        )
    return refs


async def run(dry_run: bool) -> int:
    """扫描所有流程并回填授权；返回将/已写入的 grant 条数。"""
    planned = 0
    async with AsyncSessionLocal() as db:
        workflows = list((await db.execute(select(Workflow))).scalars().all())
        action_repo = ConnectorActionRepository(db)
        grant_repo = ConnectorActionGrantRepository(db)
        for wf in workflows:
            flow = wf.flow_definition
            if isinstance(flow, str):
                try:
                    flow = json.loads(flow)
                except json.JSONDecodeError:
                    continue
            for ref in _collect_connector_refs(flow):
                try:
                    connector_uuid = uuid.UUID(ref["connector_id"])
                    if ref["action_id"]:
                        action = await action_repo.get_by_id(uuid.UUID(ref["action_id"]))
                    else:
                        action = await action_repo.get_by_code(ref["action_code"] or "")
                except ValueError:
                    continue
                if action is None:
                    continue
                danger = action.danger or "read"
                if danger == "read":
                    continue  # 默认放行，无需 grant
                planned += 1
                if not dry_run:
                    await grant_repo.upsert(wf.id, connector_uuid, action.code or "", danger)
                print(
                    f"[{'DRY' if dry_run else 'WRITE'}] workflow={wf.id} "
                    f"connector={connector_uuid} action={action.code} danger={danger}"
                )
        if not dry_run:
            await db.commit()
    print(f"\n计划回填 grant 数：{planned}（{'未落库' if dry_run else '已落库'}）")
    return planned


def main() -> None:
    """CLI 入口：--dry-run 默认只看不回写；--dry-run=no 实际 upsert。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        default="yes",
        choices=["yes", "no"],
        help="yes=只打印计划（默认）；no=实际回填落库",
    )
    args = parser.parse_args()
    asyncio.run(run(args.dry_run != "no"))


if __name__ == "__main__":
    main()
