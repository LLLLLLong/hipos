"""API v1 路由聚合。"""

from typing import Any

from fastapi import APIRouter

from src.api.v1.agent_api import router as agent_router
from src.api.v1.agent_monitor_api import router as agent_monitor_router
from src.api.v1.api_keys_api import router as apikeys_router
from src.api.v1.audit_api import router as audit_log_router
from src.api.v1.auth_api import router as auth_router
from src.api.v1.changelog_api import router as changelog_router
from src.api.v1.chat_api import router as chat_router
from src.api.v1.collections_access_api import router as collections_access_router
from src.api.v1.collections_api import router as collections_router
from src.api.v1.connector_actions_api import router as connector_actions_router
from src.api.v1.connectors_api import router as connectors_router
from src.api.v1.conversations_api import router as conv_router
from src.api.v1.customer_service_api import router as customer_service_router
from src.api.v1.dashboard_api import router as dash_router
from src.api.v1.documents_api import router as docs_router
from src.api.v1.feedback_api import router as feedback_router
from src.api.v1.guardrails_api import router as security_router
from src.api.v1.menus_api import router as menus_router
from src.api.v1.mock_api import router as mock_router
from src.api.v1.models_api import router as models_router
from src.api.v1.notifications_api import router as notifications_router
from src.api.v1.permissions_api import router as perms_router
from src.api.v1.prompts_api import router as prompts_router
from src.api.v1.rag_api import router as rag_router
from src.api.v1.service_accounts_api import router as sa_router
from src.api.v1.settings_api import router as settings_router
from src.api.v1.skills_api import router as skills_router
from src.api.v1.tickets_api import router as tickets_router
from src.api.v1.upload_api import router as upload_router
from src.api.v1.usage_api import router as usage_router
from src.api.v1.users_api import router as users_router
from src.api.v1.webhook_api import router as webhook_router
from src.api.v1.webhook_trigger_api import router as webhook_trigger_router
from src.api.v1.workflow_api import router as workflow_router
from src.api.v1.workflow_callbacks_api import router as workflow_callbacks_router

api_v1_router = APIRouter(prefix="/api/v1")

api_v1_router.include_router(auth_router)
api_v1_router.include_router(chat_router)
api_v1_router.include_router(conv_router)
api_v1_router.include_router(users_router)
api_v1_router.include_router(dash_router)
api_v1_router.include_router(agent_router)
api_v1_router.include_router(agent_monitor_router)
api_v1_router.include_router(prompts_router)
api_v1_router.include_router(apikeys_router)
api_v1_router.include_router(docs_router)
api_v1_router.include_router(collections_router)
api_v1_router.include_router(collections_access_router)
api_v1_router.include_router(skills_router)
api_v1_router.include_router(security_router)
api_v1_router.include_router(webhook_router)
api_v1_router.include_router(webhook_trigger_router)
api_v1_router.include_router(changelog_router)
api_v1_router.include_router(rag_router)
api_v1_router.include_router(models_router)
api_v1_router.include_router(menus_router)
api_v1_router.include_router(notifications_router)
api_v1_router.include_router(workflow_router)
api_v1_router.include_router(workflow_callbacks_router)
api_v1_router.include_router(feedback_router)
api_v1_router.include_router(sa_router)
api_v1_router.include_router(upload_router)
api_v1_router.include_router(usage_router)
api_v1_router.include_router(perms_router)
api_v1_router.include_router(audit_log_router)
api_v1_router.include_router(settings_router)
api_v1_router.include_router(connectors_router)
api_v1_router.include_router(connector_actions_router)
api_v1_router.include_router(customer_service_router)
api_v1_router.include_router(mock_router)
api_v1_router.include_router(tickets_router)


@api_v1_router.get("/ping")
async def ping() -> dict[str, str]:
    """[GET /api/v1/ping] 健康检查端点。

    Returns:
        dict: {"message": "pong"}
    """
    return {"message": "pong"}


@api_v1_router.post("/analytics/vitals")
async def post_web_vitals(req: dict[str, Any]) -> dict[str, bool]:
    """接收前端 Web Vitals 指标。"""
    import logging
    logger = logging.getLogger("web-vitals")
    logger.info(
        "vital=%s value=%.1f rating=%s",
        req.get("name"), req.get("value", 0), req.get("rating", ""),
    )
    return {"received": True}
