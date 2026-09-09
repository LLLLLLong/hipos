"""数据库种子数据 —— 创建默认角色、权限和管理员账号。

运行方式：
    cd d:/Project/src/hipos && source .venv/Scripts/activate
    python -m src.seed
"""

import asyncio
import os
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.security import hash_password
from src.crud.connector_repository import ConnectorRepository
from src.crud.model_config_repository import ModelConfigRepository
from src.infra.database import AsyncSessionLocal
from src.models.menu import Menu
from src.models.rbac import Permission, Role, RolePermission, UserRole
from src.models.token_usage import BUILTIN_PRICING
from src.models.user import User
from src.models.workflow_trigger import WorkflowTrigger

# 默认权限列表
PERMISSIONS = [
    # API 操作权限
    ("conversation:read", "查看对话"),
    ("conversation:create", "创建对话"),
    ("conversation:update", "重命名/置顶对话"),
    ("conversation:delete", "删除对话"),
    ("chat:read", "查看对话消息"),
    ("chat:write", "发送对话消息"),
    ("agent:write", "执行智能体任务（agent:run/supervisor，scope 契约联动）"),
    ("user:read", "查看用户"),
    ("user:create", "创建用户"),
    ("user:update", "更新用户"),
    ("user:delete", "删除用户"),
    ("user:write", "管理用户（角色分配/密码重置）"),
    ("api_key:manage", "管理 API Key"),
    ("system:admin", "系统管理"),
    ("workflow:read", "查看工作流"),
    ("workflow:write", "编辑工作流"),
    ("workflow:run", "执行工作流"),
    ("connector:read", "查看连接器"),
    ("connector:write", "管理连接器"),
    ("skill:read", "查看技能"),
    ("skill:write", "管理技能"),
    ("prompt:read", "查看提示词"),
    ("prompt:write", "管理提示词"),
    ("model:read", "查看模型"),
    ("model:write", "管理模型"),
    ("document:read", "查看知识库"),
    ("document:write", "管理知识库"),
    # 菜单可见性权限
    ("menu:dashboard", "菜单：工作台"),
    ("menu:usage", "菜单：用量统计"),
    ("menu:chat", "菜单：AI 对话"),
    ("menu:skills", "菜单：技能管理"),
    ("menu:models", "菜单：模型网关"),
    ("menu:documents", "菜单：知识库"),
    ("menu:prompts", "菜单：提示词"),
    ("menu:agents", "菜单：智能体"),
    ("menu:permissions", "菜单：权限管理"),
    ("menu:users", "菜单：用户管理"),
    ("menu:settings", "菜单：系统设置"),
    ("menu:doctor", "菜单：环境自检"),
    ("menu:audit", "菜单：审计日志"),
    ("menu:workflow", "菜单：工作流"),
    ("menu:connectors", "菜单：外部系统"),
    ("menu:write", "管理菜单"),
]

BASIC_MENU_PERMS = [
    ("menu:dashboard", ""),
    ("menu:chat", ""),
    ("menu:skills", ""),
    ("menu:documents", ""),
]

# 默认角色
ROLES = {
    "admin": PERMISSIONS,  # 管理员 → 所有权限
    "user": [
        ("conversation:read", ""),
        ("conversation:create", ""),
        ("conversation:update", ""),
        ("conversation:delete", ""),
        # chat/agent 码：UI 侧经 require_scope JWT 短路本就人人可用；capability 模型下
        # 普通 user 的 "*" key / SA 委托须凭 owner 角色码代理 → 补码对齐「任意登录用户可聊天」。
        # 仅放开委托面，不放大 JWT（chat/agent 端点无 require_permission 门）。
        ("chat:read", ""),
        ("chat:write", ""),
        ("agent:write", ""),
        ("document:read", ""),
    ] + BASIC_MENU_PERMS + [("menu:usage", "")],  # 用量页 owner 自看入口
}

def _gen_code(prefix: str) -> str:
    """生成业务编号：PREFIX-YYYYMMDD-XXXX（4 位大写 hex）。"""
    today = datetime.now().strftime("%Y%m%d")
    return f"{prefix}-{today}-{uuid.uuid4().hex[:4].upper()}"


# 默认侧边栏菜单（code, name, path）—— icon=code，sort_order 按列表顺序
MENUS = [
    ("dashboard", "工作台", "/dashboard"),
    ("usage", "用量统计", "/usage"),
    ("chat", "AI 对话", "/chatbot"),
    ("workflow", "工作流", "/workflow"),
    ("connectors", "外部系统", "/connectors"),
    ("agents", "智能体", "/agents"),
    ("skills", "技能管理", "/skills"),
    ("documents", "知识库", "/documents"),
    ("prompts", "提示词", "/prompts"),
    ("models", "模型网关", "/models"),
    ("users", "用户管理", "/users"),
    ("permissions", "权限管理", "/permissions"),
    ("audit", "审计日志", "/audit"),
    ("settings", "系统设置", "/settings"),
    ("doctor", "环境自检", "/doctor"),
    ("menus", "菜单管理", "/menus"),
]


ADMIN_USER = {
    "username": "admin",
    "email": "admin@hipos.ai",
    "password": "hipos",
    "full_name": "管理员",
}

REGULAR_USER = {
    "username": "user",
    "email": "user@hipos.ai",
    "password": "hipos",
    "full_name": "普通用户",
}


async def ensure_gateway_pricing(db: AsyncSession) -> None:
    """计价种子——内置价幂等 merge 进 gateway_config.model_pricing。

    唯一管理面价源 = DB model_pricing：仅缺模型键才补入内置 BUILTIN_PRICING，
    管理员已在 /models/config 手改的价不被覆盖（可重复执行）。
    """
    repo = ModelConfigRepository(db)
    cfg = await repo.get_gateway_config()
    existing = cfg.model_pricing or {}
    merged = {**existing, **{
        model: price for model, price in BUILTIN_PRICING.items()
        if model not in existing
    }}
    if merged != existing:
        await repo.save_gateway_config(model_pricing=merged)


async def seed() -> None:
    """写入种子数据：权限/角色/账号/菜单/提示词/模型/Agent/连接器/触发规则。

    全部幂等：按唯一键查重，已存在则跳过或补挂缺失关联，可重复执行。
    完成后打印默认账号 admin/hipos · user/hipos。
    """
    async with AsyncSessionLocal() as db:
        # 权限
        perm_map: dict[str, Permission] = {}
        for code, desc in PERMISSIONS:
            existing = await db.execute(select(Permission).where(Permission.code == code))
            if existing.scalar_one_or_none():
                continue
            p = Permission(code=code, description=desc, serial=_gen_code("PER"))
            db.add(p)
            perm_map[code] = p

        await db.flush()

        # 角色（幂等：已存在时补挂缺失权限，保证新增权限能挂上已有角色）
        for role_name, perms in ROLES.items():
            role = (await db.execute(
                select(Role).where(Role.name == role_name)
            )).scalar_one_or_none()
            if role is None:
                role = Role(name=role_name, description=f"{role_name} 角色",
                            code=_gen_code("ROL"))
                db.add(role)
                await db.flush()

            # 补挂角色缺失的权限关联（幂等）
            for code, _desc in perms:
                perm = (await db.execute(
                    select(Permission).where(Permission.code == code)
                )).scalar_one_or_none()
                if not perm:
                    continue
                exists = await db.execute(select(RolePermission).where(
                    RolePermission.role_id == role.id,
                    RolePermission.permission_id == perm.id,
                ))
                if not exists.scalar_one_or_none():
                    db.add(RolePermission(role_id=role.id, permission_id=perm.id))

        await db.flush()

        # 管理员账号
        admin = None
        existing_admin = await db.execute(
            select(User).where(User.username == ADMIN_USER["username"])
        )
        if not existing_admin.scalar_one_or_none():
            # 交付安全默认：支持 ADMIN_INITIAL_PASSWORD 注入初始口令；
            # 未注入或仍为默认 "hipos" 时置 must_change_password → 首登强制改密
            # （后端拦截业务端点 + 前端跳改密页，见 auth/me 的 must_change_password）
            initial_pwd = os.getenv("ADMIN_INITIAL_PASSWORD", ADMIN_USER["password"])
            admin = User(
                username=ADMIN_USER["username"],
                email=ADMIN_USER["email"],
                hashed_password=hash_password(initial_pwd),
                full_name=ADMIN_USER["full_name"],
                must_change_password=(initial_pwd == ADMIN_USER["password"]),
                code=_gen_code("USR"),
            )
            db.add(admin)
            await db.flush()

            admin_role = (await db.execute(select(Role).where(Role.name == "admin"))).scalar_one()
            db.add(UserRole(user_id=admin.id, role_id=admin_role.id))

        # 普通用户账号
        existing_user = await db.execute(
            select(User).where(User.username == REGULAR_USER["username"])
        )
        if not existing_user.scalar_one_or_none():
            regular = User(
                username=REGULAR_USER["username"],
                email=REGULAR_USER["email"],
                hashed_password=hash_password(REGULAR_USER["password"]),
                full_name=REGULAR_USER["full_name"],
                code=_gen_code("USR"),
            )
            db.add(regular)
            await db.flush()

            user_role = (await db.execute(select(Role).where(Role.name == "user"))).scalar_one()
            db.add(UserRole(user_id=regular.id, role_id=user_role.id))

        # ── 菜单种子（幂等：按 code 查重，已存在则跳过）──
        for index, (code, name, path) in enumerate(MENUS, start=1):
            existing = await db.execute(select(Menu).where(Menu.code == code))
            if existing.scalar_one_or_none():
                continue
            db.add(Menu(serial=_gen_code("MEN"), code=code, name=name, path=path,
                        icon=code, sort_order=index, is_active=True))
        await db.flush()

        # ── 菜单可见性权限回填 menu_id（幂等：重复 seed 仅修正菜单 id）──
        menu_rows = (await db.execute(select(Menu))).scalars().all()
        menu_id_by_code = {m.code: m.id for m in menu_rows}
        for p in (await db.execute(
            select(Permission).where(Permission.code.like("menu:%"))
        )).scalars().all():
            mid = menu_id_by_code.get(p.code[5:])
            if mid and p.menu_id != mid:
                p.menu_id = mid

        # ── 内置提示词模板（幂等：按 code 查重）──
        from src.models.prompt_template import PromptTemplate

        prompt_templates = [
            {
                "code": "customer-service", "name": "customer-service",
                "description": "客服助手提示词模板", "version": "1.0",
                "system_prompt": (
                    "你是 {{ company }} 的专业客服助手。\n\n"
                    "回答原则：\n"
                    "- 礼貌、耐心、专业\n"
                    "- 不要对产品功能做虚假承诺\n"
                    "- 遇到无法解决的问题，建议联系人工客服\n\n"
                    "产品信息：\n"
                    "- 工作时间：{{ work_hours }}\n"
                    "- 退款政策：{{ refund_policy }}"
                ),
                "few_shots": [
                    {"user": "我要退货",
                     "assistant": ("您好！根据我们的退款政策，{{ refund_policy }}。"
                                   "请问您的订单号是多少？我来帮您处理。")},
                    {"user": "产品坏了",
                     "assistant": ("很抱歉给您带来了不便！请您描述一下具体的问题，"
                                   "我们会尽快为您解决。如果是质量问题，"
                                   "{{ refund_policy }}。")},
                ],
                "variables": ["company", "work_hours", "refund_policy"],
            },
            {
                "code": "code-review", "name": "code-review",
                "description": "代码审查助手", "version": "1.0",
                "system_prompt": (
                    "你是 {{ language }} 代码审查专家。\n\n"
                    "审查重点：\n"
                    "- 安全问题（SQL 注入、XSS、CSRF）\n"
                    "- 性能瓶颈\n"
                    "- 代码可读性和维护性\n"
                    "- 遵循 {{ framework }} 最佳实践\n\n"
                    "回复格式：按严重程度从高到低排列，每条包括：\n"
                    "1. 严重等级（🔴高/🟡中/🟢低）\n"
                    "2. 问题描述\n"
                    "3. 修复建议（含代码示例）"
                ),
                "few_shots": [
                    {"user": ("审查这段代码: @app.route('/user/<id>') "
                              "def get_user(id): return User.query.get(id)"),
                     "assistant": ("🟡中 - 缺少错误处理\n"
                                   "建议：if not user: abort(404)\n\n"
                                   "🟡中 - 存在信息泄露风险\n"
                                   "建议：return UserSchema.dump(user)，过滤敏感字段")},
                ],
                "variables": ["language", "framework"],
            },
        ]
        for tpl in prompt_templates:
            existing = await db.execute(
                select(PromptTemplate).where(PromptTemplate.code == tpl["code"]))
            if existing.scalar_one_or_none():
                continue
            db.add(PromptTemplate(type="system", is_active=True, **tpl))
        await db.flush()

        # ── 内置模型种子 ──
        repo = ModelConfigRepository(db)
        # V4 两档（思考默认开启）：v4-flash 默认档 / v4-pro 重型档
        await repo.seed_builtin("deepseek-v4-flash", "DeepSeek V4", "deepseek",
                               pricing="$0.28/$0.42 per 1M tokens", context_window=131072)
        await repo.seed_builtin("deepseek-v4-pro", "DeepSeek V4 Pro", "deepseek",
                               pricing="$0.55/$2.19 per 1M tokens", context_window=65536)
        if settings.openai_api_key:
            await repo.seed_builtin("gpt-4o-mini", "GPT-4o Mini", "openai",
                                   pricing="$0.15/$0.60 per 1M tokens", context_window=128000)
            await repo.seed_builtin("gpt-4o", "GPT-4o", "openai",
                                   pricing="$2.50/$10.00 per 1M tokens", context_window=128000)
        if settings.anthropic_api_key:
            await repo.seed_builtin("claude-sonnet-4-20250514", "Claude Sonnet 4", "anthropic",
                                   pricing="$3/$15 per 1M tokens", context_window=200000)

        # ── 网关配置默认行 + 计价种子（唯一价源 = DB model_pricing）──
        await repo.get_gateway_config()  # 确保 id=1 存在
        await ensure_gateway_pricing(db)

        # ── 内置 Agent 种子 ──
        from src.crud.agent_config_repository import AgentConfigRepository
        arepo = AgentConfigRepository(db)
        builtin_agents = [
            ("rag_qa", "RAG 问答助手", "R", "基于知识库的检索增强问答",
             ["json_parser", "current_time"], "deepseek-v4-flash", "#557fff,#0043ad"),
            ("code_review", "代码审查 Bot", "C", "自动审查代码质量与安全",
             ["json_parser"], "deepseek-v4-flash", "#1467e3,#557fff"),
            ("data_analysis", "数据分析 Agent", "D", "智能数据统计与可视化分析",
             ["calculator", "json_parser"], "deepseek-v4-flash", "#0057da,#1467e3"),
            ("translator", "文档翻译助手", "T", "多语言文档翻译与润色",
             [], "deepseek-v4-flash", "#0043ad,#002e7d"),
            ("sql_agent", "SQL 查询 Agent", "S", "自然语言转 SQL 并执行",
             ["json_parser", "calculator"], "deepseek-v4-flash", "#557fff,#002e7d"),
            ("monitor", "竞品监控 Bot", "M", "自动化竞品信息采集分析",
             ["current_time"], "deepseek-v4-flash", "#002e7d,#557fff"),
        ]
        for aid, aname, aicon, adesc, atools, amodel, agrad in builtin_agents:
            await arepo.seed_builtin(aid, aname, aicon, adesc, atools, amodel, agrad)

        # ── 预置连接器：客服工单系统(mock) ──
        crepo = ConnectorRepository(db)
        connector = await crepo.get_by_name("客服工单系统(mock)")
        if not connector:
            connector = await crepo.create({
                "code": "CS-MOCK",
                "name": "客服工单系统(mock)",
                "type": "rest",
                "base_url": "http://localhost:8500/api/v1/mock",
                "auth_type": "none",
                "description": "假数据：模拟外部客服工单系统",
            })
            await db.flush()

        # ── 通用状态变更触发规则（工单业务接入，幂等按 source_type+source_status 查重）──
        ticket_triggers = [
            {"source_type": "ticket_status", "source_status": "new",
             "target_workflow": "工单自动处理", "param_mapping": {"ticket_no": "{{ticket_no}}"}},
            {"source_type": "ticket_status", "source_status": "resolved",
             "target_workflow": "工单回访关闭", "param_mapping": {"ticket_no": "{{ticket_no}}"}},
        ]
        for rule in ticket_triggers:
            existing = await db.execute(
                select(WorkflowTrigger).where(
                    WorkflowTrigger.source_type == rule["source_type"],
                    WorkflowTrigger.source_status == rule["source_status"],
                )
            )
            if existing.scalar_one_or_none():
                continue
            db.add(WorkflowTrigger(trigger_type="status_change", **rule))

        # ── 检索边界示例授权（幂等：collection_access 空时才造，便于演示/检索验证）──
        # 已有集合 + 外部主体（SA/api_key）时，把首个活跃主体授权到首个集合；
        # 表非空或缺少主体/集合时跳过，不覆盖用户已配置的授权。
        from src.models.api_key import ApiKey
        from src.models.collection import Collection
        from src.models.collection_access import CollectionAccess
        from src.models.service_account import AgentServiceAccount

        if not (await db.execute(select(CollectionAccess.id))).first():
            first_collection = (
                await db.execute(select(Collection.id).order_by(Collection.created_at).limit(1))
            ).scalar_one_or_none()
            if first_collection:
                for model, kind in ((AgentServiceAccount, "agent_sa"), (ApiKey, "api_key")):
                    principal_id = (
                        await db.execute(
                            select(model.id).where(model.is_active.is_(True)).limit(1)
                        )
                    ).scalar_one_or_none()
                    if principal_id:
                        db.add(CollectionAccess(
                            collection_id=first_collection,
                            principal_kind=kind,
                            principal_id=principal_id,
                        ))

        await db.commit()
        print("种子数据创建完成：admin/hipos · user/hipos")


if __name__ == "__main__":
    asyncio.run(seed())
