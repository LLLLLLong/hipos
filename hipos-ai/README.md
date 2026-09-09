# hipos AI 后端(FastAPI)

hipos AI 全栈开发脚手架系统的后端 —— **Python 3.10+ / FastAPI**,内置 SSE 流式对话、RAG 知识库、ReAct Agent + Supervisor 多 Agent 编排、RBAC 权限、提示词注入防御等生产级能力,配套 Python SDK 与命令行工具。


## 启动速查

```bash
docker-compose up -d db              # 先起 PostgreSQL（仓库根目录，hipos/hipos@localhost:5432/hipos）
cd hipos-ai
python -m venv .venv
source .venv/Scripts/activate        # Windows；macOS/Linux 用 source .venv/bin/activate
pip install -e ".[dev]"
# 手动创建 .env:必填 DEEPSEEK_API_KEY + JWT_SECRET_KEY(≥32 字符)
alembic upgrade head                 # 建表
# 种子数据二选一：① 幂等种子脚本（推荐）；② 导入预导出的参考数据（等价 seed 输出）
python -m src.seed
#   docker compose exec -T db psql -U hipos -d hipos < deployments/db/init-data.sql
uvicorn src.main:app --reload --port 8500
```

Swagger UI: <http://127.0.0.1:8500/docs>

前端联动:见 [hipos-ui/README.md](../hipos-ui/README.md) 或总手册 §2。

## 本目录要点

| 项 | 说明 |
|---|---|
| 定位 | 可交付脚手架:187 REST API / 34 路由模块 / 38 DB 表 / 405 自动化测试 |
| 分层 | 接入层(`src/api/v1`)→ 业务层(`src/services`)→ crud(`src/crud`)→ 能力层(`src/gateway|agent|rag`)→ 模型(`src/models`) |
| DB | PostgreSQL 唯一后端(`DATABASE_URL`,本地 `docker-compose up -d db` 起库);测试独立 `hipos_test` 库(conftest 自动建);Alembic 迁移版本化 |
| AI 能力 | SSE 流式对话 · RAG 管道 · ReAct + Supervisor · Workflow 执行器 · 模型网关 · 提示词/技能(全 DB 化) |
| 认证 | JWT Bearer + HttpOnly Cookie + API Key + Service Account 四通道;capability `resource:action` RBAC |
| 配套 | Python SDK(`hipos-ai/sdk/`,`HiposClient`)+ CLI(`hipos`)+ OpenAPI 契约驱动前端生成 |
| 安全 | 25 个提示词注入模式防御 · 敏感数据脱敏 · 登录防爆破(失败 5 次锁 15 分) |
