# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概览

hipos 是一套可运行的全栈 AI 应用脚手架，由两个独立应用组成：

- `hipos-ai/` — Python 3.10+ / FastAPI 后端（端口 8500），含 SSE 流式对话、RAG、ReAct/Supervisor Agent、Workflow、模型网关、RBAC。另有 `hipos-ai/sdk/`（`hipos-sdk` Python 客户端）和 `hipos-ai/src/cli/`（`hipos` 命令）。
- `hipos-ui/` — React 19 / Umi Max 4 / antd v6 / Ant Design Pro v6 前端（端口 8000），通过 `/api/v1/` 契约对接后端。
- 根目录 `Makefile`（开发/测试/迁移入口）与 `docker-compose.yml`（backend + frontend + PostgreSQL，Qdrant 可选）。

数据库只支持 PostgreSQL（SQLAlchemy 2.0 async + asyncpg + Alembic）。文档、注释、UI 文案、提交信息均为中文。

## 常用命令

### 首次启动

```bash
docker compose up -d db                  # 根目录；hipos/hipos@localhost:5432/hipos
cd hipos-ai
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"    # macOS/Linux 用 .venv/bin/pip
# 手动创建 hipos-ai/.env：必须设置 DEEPSEEK_API_KEY 和 JWT_SECRET_KEY(≥32 字符，否则启动即报错)
.venv/Scripts/alembic upgrade head       # 建表
.venv/Scripts/python -m src.seed         # 幂等种子数据（admin/hipos、user/hipos）
.venv/Scripts/uvicorn src.main:app --reload --port 8500
```

```bash
cd hipos-ui
npm install                              # 仅用 npm，不用 yarn/pnpm
npm start                                # http://localhost:8000，/api/ 与 /uploads/ 代理到 8500
```

`make dev` 可同时启动前后端。Makefile 使用 `hipos-ai/.venv/Scripts`（Windows venv 路径）和 sh 语法，需在 Git Bash 类环境运行；macOS/Linux 需改用 `.venv/bin`。`make` 设置 `PYTHONUTF8=1` 规避 Windows GBK 编码问题。

### 质量门禁

```bash
# 后端（从 hipos-ai/）
.venv/Scripts/ruff check src/            # Ruff，line-length 100
.venv/Scripts/mypy src/                  # mypy strict
.venv/Scripts/python -m pytest tests/ -v
.venv/Scripts/python -m pytest tests/test_rbac_security.py -v   # 单文件

# 前端（从 hipos-ui/）
npm run lint                             # biome lint + tsc --noEmit
npx antd lint ./src                      # 提交前也须通过（antd 代码规范）
npm run test                             # vitest run
npm run test -- src/pages/chatbot/AgentThink.test.tsx            # 单文件/用例
npm run build                            # 生产构建

# SDK（从 hipos-ai/sdk/）
pytest tests
```

- `make test` 中后端 pytest 带 `|| true`，不会让目标失败；验证后端请直接运行 pytest。
- 后端测试需要本地 PostgreSQL。`tests/conftest.py` 会自动创建并复用 `hipos_test` 库，各测试文件自行 `drop_all + create_all`。
- E2E 测试（如 `tests/test_e2e.py`）还要求后端已在 `127.0.0.1:8500` 运行，并以 `admin/hipos` 登录。
- 前端 Vitest 用 happy-dom，配置在 `hipos-ui/vitest.config.ts`；`src/pages/user/login/login.test.tsx` 依赖 Umi 测试设施，已被排除。

### 数据库

```bash
make db-migrate msg="add_xxx_column"     # alembic revision --autogenerate
make db-upgrade                          # alembic upgrade head
make db-downgrade                        # 回退一版
make db-export-init                      # 重新生成 deployments/db/init-data.sql（需 db 在跑）
```

修改数据模型的固定顺序：改 `src/models/*` → `make db-migrate` → `make db-upgrade` → 更新 `src/seed.py`，并在 `src/models/__init__.py` 导出 → 内置参考数据变化后 `make db-export-init` 刷新 `hipos-ai/deployments/db/init-data.sql`。

### CLI / SDK

```bash
hipos status | api-list | run "<prompt>" | models | doctor
hipos skill list | hipos skill install <id>
```

CLI 配置存于 `~/.hipos/config.json`，服务地址由 `hipos_API_BASE` 覆盖（默认 `http://localhost:8500/api/v1`）。

## 后端架构

入口 `src/main.py`：

- lifespan 启动时清理 `uploads/` 孤儿文件，并拉起后台循环 `workflow_trigger_service.schedule_loop()` 与 `sla_service.sla_check_loop()`。
- 挂载 `/api/currentUser`（供 Umi 读取登录态，返回 `{success, data}` 包络，未登录时 `isLogin: false`）、`/uploads` 静态文件（带 nosniff/CSP 头）、`/health`、`/ready`、`/health/full`、`/observability`。
- 全局 500 处理返回 `{code, message, data, trace_id}`；排查线上问题时可凭 trace_id 在服务端日志定位。

分层（自上而下）：

```
src/api/v1/      34 个路由模块，统一在 router.py 注册，前缀 /api/v1
src/services/    跨模块业务编排：chat_service、workflow_runtime/trigger、connector、retrieval_boundary、sla
src/crud/        仓储层，按聚合根拆分（*_repository.py）
src/gateway/     LLM 网关：llm.py（DeepSeek/OpenAI/Anthropic 原生）、enhanced.py（重试/降级/熔断）、smart_router.py（DB 配置的档位路由/A-B/成本）、semantic_cache.py
src/agent/       registry 工具注册、react_agent、supervisor、permissions、tools、sandbox、workflow_executor、connector_tools
src/rag/         loader → splitter → embedder → retriever(BM25+向量混合) → rerank → pipeline
src/models/      SQLAlchemy ORM（所有模型须经 models/__init__.py 导出，Alembic 依赖）
src/schemas/     Pydantic 请求/响应模型
src/core/        横切能力：config、security、auth_rate_limit、guardrails、audit、redact、response、observability、pagination
src/infra/       database.py（async engine + get_db）
```

新增后端接口：在 `src/api/v1/<domain>_api.py` 建 `APIRouter(prefix=..., tags=[...])` → 在 `router.py` 导入并 include → 用 `src/api/deps.py` 的认证依赖 → 业务放 services/crud，schema 放 `src/schemas/`。

### 认证与权限（最容易被误解的部分）

`src/api/deps.py` 是唯一裁决点。认证链顺序：**HttpOnly Cookie > JWT Bearer > API Key Bearer > Agent Service Account Bearer**。`get_current_user` 成功后把主体种类写入 `request.state.auth_method`，并推导唯一能力码集 `request.state.capability`：

- JWT：角色权限码集合；角色名 `admin` 短路为 `["*:*"]`。
- API Key：`owner 实时角色码 ∩ 声明 scopes`（`"*"` 声明 = 跟随 owner 实时权限）；保证 key ≤ owner，防自授权提权。
- Agent SA：创建时校验 ⊆ owner，运行时冻结为自身声明集，不继承 owner 角色（因此 `user.roles` 被清空）。

三个权限依赖，语义不同：

- `require_permission(resource, action)` — 站内写/管理端点，JWT 也按角色码裁决。
- `require_scope(resource, action)` — 核心能力（如 chat），JWT 直接放行，外部凭证须声明 `resource:action`。
- `require_internal_permission(...)` — 仅站内 JWT 可过；`documents` CRUD 用它，外部主体读原文只能走 RAG 检索面（集合授权 `collection_access`）。

`must_change_password` 用户改密前会被 `_capability_requirement` 拦截业务端点；只有 `auth/me`、`change-password`、`logout` 不经过该依赖。

其余安全要点：登录失败 5 次锁 15 分钟（`auth_rate_limit.py`）、提示词注入模式库在 `core/guardrails.py`、敏感信息脱敏在 `core/redact.py`、写操作应记 `core/audit.py`。CONTRIBUTING 约定读端点用 `get_optional_user`、写端点用 `get_current_user`。

### 数据库约定

- `get_db` 在请求成功结束后自动 `commit`，异常自动 `rollback`；不要手动 commit。
- `Base.metadata` 使用统一命名约定（`ix_/uq_/fk_/pk_`），Alembic autogenerate 依赖它。
- 连接串来自 `settings.resolved_database_url`（`DATABASE_URL`），Alembic `env.py` 与引擎共用同一来源。
- 测试库默认为 `hipos_test`，可用 `TEST_DATABASE_URL` 覆盖。

### 配置

`src/core/config.py` 用 pydantic-settings 读取 `hipos-ai/.env`。`JWT_SECRET_KEY` 少于 32 字符或为空会**在导入时抛错**，因此任何导入 `settings` 的命令（含 alembic、pytest）都需要有效密钥；测试通过 `tests/conftest.py` 注入固定值。

关键环境变量：`DEEPSEEK_API_KEY`（至少一个 LLM Key）、`OPENAI_API_KEY` / `ANTHROPIC_API_KEY`（按需）、`JWT_SECRET_KEY`（必填）、`DATABASE_URL`、`QDRANT_URL` + `RAG_USE_QDRANT=true`（可选向量库，失败自动降级内存索引）、`EMBEDDING_MODEL`、`RAG_CACHE_TTL`、`SENTRY_DSN`、`APP_ENV`、`APP_DEBUG`、`APP_CORS_ORIGINS`。

### AI 能力链路

- **对话**：`src/api/v1/chat_api.py` 返回 SSE；`chat_service.py` 负责消息构造、技能注入、历史加载、会话成本预算、Agent 模式、持久化与审计。
- **SSE 事件契约**：`content`（正文增量）、`think`、`tool_call`、`tool_result`、`artifact`（`filename` + `url`）、`content_reset`（工具轮末清空正文旁白）、`budget`、`[DONE]`。前后端字段必须逐一对齐（前端解析见 `hipos-ui/src/pages/chatbot/service.ts`）。
- **SSE 不可被压缩缓冲**：`_sse_response` 强制 `Cache-Control: no-transform`，否则 Umi dev 代理/nginx 的 gzip 会把流攒到最后一次性下发。生产 nginx 已配置 `proxy_buffering off` + 长 `proxy_read_timeout`。
- **Agent**：工具在 `src/agent/registry.py` 注册（`Tool(name, description, parameters, func)`）；`tools.py` 注册内置工具，`connector_tools.py` 注册连接器动作工具。工具可用性按 capability 过滤（`src/agent/permissions.py`）。`workflow_executor.py` 执行 DAG，支持 parallel/loop/switch 与人工审批（awaiting）。
- **RAG**：切片正文与嵌入持久化在 `document_chunks`；BM25 从该表重建，向量索引可切 Qdrant，未启用/连接失败时用内存 `VectorStore`。检索出口必须经过 `services/retrieval_boundary.py` 的集合授权边界。
- **网关**：`gateway/llm.py` 直接调用 OpenAI 兼容接口与 Anthropic Messages API；`enhanced.py` 提供指数退避、fallback 链、熔断（模块级状态）；`smart_router.py` 从 `gateway_config` 表读路由规则，30 秒内存缓存。用量记账经网关出口写入 `token_usage`。

## 前端架构

- `hipos-ui/config/routes.ts` 是路由唯一来源。管理页统一挂在 `path: '/'` 的 `PageShell` 父路由下，父子路由均为 `layout: false`，避免 ProLayout 双重包裹；`/chatbot` 与 `/user/*` 也是 `layout: false` 的独立页。
- `src/components/PageShell/` 提供侧边栏 + 多页签外壳：菜单来自 `GET /api/v1/menus`，按 `parent_id` 组树并按权限裁剪；已打开页签存 `localStorage["hipos_pages_tabs"]`。
- 新增管理页需要四处对齐：`src/pages/<name>/index.tsx` + `service.ts`、`config/routes.ts`、`src/constants/pages.ts`（`code` 必须与 Sidebar 菜单 code 一致，供面包屑/页签）、菜单表数据（导航可见性由 DB 菜单驱动，不是 routes.ts）。
- 请求层：`src/app.tsx` 的 `request` 配置 `baseURL: ''`；dev 由 `config/proxy.ts` 把 `/api/`、`/uploads/` 代理到 8500，生产由 nginx 反代。错误处理在 `src/requestErrorConfig.ts`：FastAPI 非 2xx 读 `detail`。
- `src/services/ant-design-pro/` 是 Umi OpenAPI 生成区（`npm run openapi` 重新生成），不要手改；业务请求写在各页面的 `service.ts`。
- 样式：antd-style + Tailwind v4；设计 token 集中在 `src/styles/form-tokens.ts`，`PageShell` 注入 `--db-*` CSS 变量跟随主题。
- i18n 固定单语言中文，`config/config.ts` 中 `baseNavigator: false`；不要引入多语言切换。
- 身份：`getInitialState` 调 `/api/v1/auth/me` 并处理 `must_change_password`；权限仅 `canAdmin`（`src/access.ts`）。

## 编码约定与坑

- Python：Ruff（line length 100）+ mypy strict，公共函数需类型注解与 docstring。`pyproject.toml` 把 mypy `python_version` 设为 3.14 以匹配运行环境，改动前不要随意下调。
- TypeScript/React：Biome + tsc strict；**不使用 ESLint / Prettier**。Biome 忽略 `src/services`、`.umi*`、`mock`。
- 可读性约束（CONTRIBUTING）：函数 ≤40 行、≤4 参数、嵌套 ≤3 层。
- 删除模块/字段时，同步清理测试、重导出、文档与 `.gitignore` 引用。
- 提交信息：Conventional Commits，`<type>(<scope>): <中文简短描述>`，如 `feat(chat): 支持会话重命名`。从 `master` 切分支，PR 前 `make lint && make test` 全绿。
- 源文件统一 UTF-8（无 BOM）+ LF。Windows 默认代码页为 GBK(936)：PowerShell `Get-Content` 默认按 GBK 解码 UTF-8 文件，需加 `-Encoding utf8` 或先 `chcp 65001`；编辑器请保持 UTF-8，不要以 GBK 保存。
- Windows 前端重启异常：删除 `hipos-ui/src/.umi` 后重新 `npm start`。
- Docker 端口：compose 中 backend 容器监听 8002、映射 8500；frontend 80；db 5432；qdrant 6333。`hipos-ai/Dockerfile` 安装 `.[demo]`（pandas/matplotlib/openpyxl/xlrd）与中文字体，用于 Agent 沙箱出图与 xlsx 解析；未装则自动降级为纯文本。
- 部署资产在 `hipos-ai/deployments/`（k8s、nginx、Prometheus 告警规则）与 `hipos-ui/nginx.conf`；生产前端同域反代 `/api/`。
