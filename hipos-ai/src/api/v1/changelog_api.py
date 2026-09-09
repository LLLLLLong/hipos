"""API 版本变更日志。

GET /api/v1/changelog → 所有版本的变更日志
"""

from typing import Any

from fastapi import APIRouter

router = APIRouter(prefix="/changelog", tags=["changelog"])

CHANGELOG = [
    {
        "version": "2.0.0",
        "date": "2026-07-16",
        "changes": [
            {"type": "added",
             "description": "多 Agent 协作 Supervisor 模式 (POST /api/v1/agent/supervisor)"},
            {"type": "added", "description": "Webhook 机制 (POST/GET/DELETE /api/v1/webhooks)"},
            {"type": "added", "description": "在线 API Playground (/playground)"},
            {"type": "added", "description": "TypeScript SDK (@hipos/sdk)"},
        ],
    },
    {
        "version": "1.2.0",
        "date": "2026-07-16",
        "changes": [
            {"type": "added",
             "description": "Guardrails 提示词注入防御 (POST /api/v1/security/scan)"},
            {"type": "added", "description": "Casbin RBAC 权限裁决"},
            {"type": "added", "description": "增强模型网关（重试/熔断/降级/限流）"},
            {"type": "added", "description": "Python SDK (hipos-sdk)"},
            {"type": "added", "description": "K8s Deployment + Nginx 配置"},
        ],
    },
    {
        "version": "1.1.0",
        "date": "2026-07-16",
        "changes": [
            {"type": "added", "description": "ReAct Agent + 工具注册 (POST /api/v1/agent/run)"},
            {"type": "added", "description": "提示词 (GET/POST /api/v1/prompts)"},
            {"type": "added", "description": "API Key 管理 (POST/GET/DELETE /api/v1/api-keys)"},
            {"type": "added", "description": "知识库 (CRUD /api/v1/documents)"},
            {"type": "added", "description": "技能系统 (GET /api/v1/skills)"},
            {"type": "changed", "description": "JWT 认证链升级（Cookie + Bearer + API Key）"},
        ],
    },
    {
        "version": "1.0.0",
        "date": "2026-07-15",
        "changes": [
            {"type": "added", "description": "FastAPI 后端骨架 + SQLAlchemy async + Alembic"},
            {"type": "added", "description": "SSE 流式对话 (POST /api/v1/chat)"},
            {"type": "added",
             "description": "对话管理 CRUD (GET/POST/PUT/DELETE /api/v1/conversations)"},
            {"type": "added",
             "description": "用户认证 (POST /api/v1/auth/login, register, GET /me)"},
            {"type": "added", "description": "RBAC 用户/角色/权限"},
            {"type": "added", "description": "前端 ChatPage + JWT 拦截器"},
        ],
    },
]


@router.get("")
async def get_changelog() -> dict[str, Any]:
    """[GET /api/v1/changelog] 获取所有版本的 API 变更日志及最新版本号。

    Returns:
        dict: 含 versions（各版本变更详情的数组）和 latest（最新版本号字符串）。
    """
    return {"versions": CHANGELOG, "latest": CHANGELOG[0]["version"]}
