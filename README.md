# hipos AI · 全栈 AI 应用开发脚手架

> 把全栈 AI 应用的开发周期从「周级别」压缩到「小时级别」。

<!-- CI 徽章：push 到 GitHub 后生效，将 <your-github-username> 替换为实际仓库地址 -->
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)

**hipos** 是一套开箱即用的全栈 AI 应用脚手架：**Python 3.10+ / FastAPI 后端** + **React 19 / Umi Max 4 / antd v6 前端**，内置企业级 AI 应用所需的基础设施——SSE 流式对话、RAG 知识库、ReAct Agent + Supervisor 多 Agent 编排、Workflow 执行器、RBAC 权限、提示词注入防御，并配套 Python SDK 与命令行工具。

## 📌 项目背景

生成式 AI 把「应用能做什么」的想象力推到了新高度，但把一个可交付的 **AI 原生应用**从想法变成产品，工程门槛反而更高：流式对话、RAG 知识库、ReAct Agent、多智能体编排、工作流执行——再加上认证、权限、审计、限流、可观测这些「看不见却绕不开」的企业级底座，每一个都要重踩一遍，且彼此咬合紧密。

市面上的脚手架与模板大多停留在「静态样板页」，回答不了那个关键问题：**LLM 能力怎么接入、怎么编排、怎么稳定上线**。hipos 因此而生——它不是模板，而是一套**可运行的完整 AI 全栈应用底座**：

- 当前规模：**187 个 REST API · 34 个路由模块 · 38 张数据表 · 405 个自动化测试**
- 既是开箱即用的生产骨架，也是学习「全栈 AI 应用如何工程化落地」的范本
- 目标是让开发者的创造力不再被工程底座拖住

## ✨ 特性

| 能力 | 说明 |
|---|---|
| 🗣️ SSE 流式对话 | `/api/v1/chat` 逐 token 推送，支持思考链展示、语义缓存命中回放 |
| 🧠 Agent 编排 | ReAct（Reason + Act）循环 + Supervisor 多 Agent 协作 + 工具级权限控制 |
| 📚 RAG 知识库 | 加载 → 切块 → 向量化 → BM25 + 向量混合检索 → 增强生成（幻觉检测） |
| 🔁 Workflow 执行器 | 多节点工作流编排，支持 Webhook 触发 |
| 🔌 模型网关 | DeepSeek / OpenAI / Anthropic 无缝切换，智能路由 + 语义缓存 |
| 🔐 安全底座 | 四通道认证 + capability `resource:action` 授权 + 25 个提示词注入模式防御 + 审计日志 |
| 🗄️ 数据底座 | PostgreSQL 唯一后端（`docker-compose up -d db` 本地起库），Alembic 迁移版本化 |
| 📊 数据与治理 | 用量 / 成本 / 质量 / 可靠性可视化，技能、提示词、Agent 全 DB 化管理 |
| 📦 开发者体验 | Python SDK（`HiposClient`）+ CLI（`hipos`）+ OpenAPI 契约驱动前端代码生成 |

## 🎯 企业应用场景

hipos 面向「需要把大模型能力落到真实业务、又不想从零搭底座」的企业场景，开箱覆盖：

- **企业智能客服 / 知识助手**——基于知识库的流式问答，答案可溯源、对话可回看、操作有留痕
- **私有化知识库问答**——文档上传分块、向量检索、集合级权限控制，核心资料不出域
- **统一 LLM 网关 / AI 中台**——多模型统一接入与智能路由，用量与成本可视化治理
- **多智能体业务自动化**——Agent 自主调用工具，连接器对接外部系统，可授权、可回收
- **工作流编排与人工介入**——多环节流程固化，可审批、可重跑、可观测
- **提示词 / 技能 / Agent 治理**——全部落库集中管理，支持导入导出与团队复用
- **高合规行业落地（金融 / 政务）**——RBAC 权限矩阵、操作审计、注入防护满足留痕与分权硬门槛
- **赋能存量业务系统**——通过 API / SDK / 连接器把 AI 能力「长」进已有 CRM、OA、ERP、工单系统，不推翻重建

## 🧭 能用来构建什么系统

凡「要跟大模型对话 / 检索私有数据 / 让 AI 干活，又需要后台管理、权限与审计」的系统，hipos 已搭好 80% 骨架：

- 企业智能客服 / 售前咨询机器人
- 私有知识库问答系统（企业内网 GPT）
- 智能文档助手（Wiki / 制度 / 产品手册）
- 工单 / 客服自动处理系统
- 企业 AI 中台 / 统一模型网关与治理后台
- 业务自动化工作流平台
- 内部运营管理后台（用户 / 角色权限 / 菜单 / 通知 / 审计一体）
- 垂直行业原型（政务咨询、金融合规问答、医疗知识、教育助教）——换知识库即可改造

## 📊 数据分析能力

hipos 的数据分析定位清晰：**不替代数仓，而是把数据变成「看得见、问得出、管得住」的 AI 资产**，分三层：

- **① 内置运营可视分析**——模型用量与成本、问答质量、系统可靠性、延迟与错误分布开箱即用，回答「花了多少钱、答得好不好、稳不稳定」
- **② 私有数据智能问答**——文档 / 报表类数据入库向量化后支持自然语言提问，答案带来源、落在权限与审计边界内
- **③ 业务系统 AI 查数**——Agent + 工具调用 + 连接器对接业务数据源，代为取数、聚合与解读，全程可追溯

边界明确：海量数据的采集、数仓建模与实时计算交给成熟大数据平台，hipos 在其上做检索、问答、可视化与治理，通过 API 与既有数据生态衔接。

<img width="2549" height="1352" alt="微信图片_20260909164517_67_2" src="https://github.com/user-attachments/assets/96036253-ea4b-455f-94a9-88c73eb6f8bf" />

<img width="2549" height="1352" alt="微信图片_20260909164430_64_2" src="https://github.com/user-attachments/assets/62d7fdaf-56f6-4b32-bd8a-e5678977bdf5" />

<img width="2549" height="1352" alt="微信图片_20260909164444_65_2" src="https://github.com/user-attachments/assets/d58be476-e8a1-4543-acb1-3915f310276f" />

<img width="2549" height="1352" alt="微信图片_20260909164459_66_2" src="https://github.com/user-attachments/assets/348111fa-ea0d-446c-916e-021b268561c7" />



## 技术栈

| 端 | 技术 |
|---|---|
| 后端 | Python 3.10+ · FastAPI · SQLAlchemy 2.0 async · Alembic · SSE |
| 前端 | React 19 · Umi Max 4.6 · Ant Design v6 · ProComponents v3 · TypeScript strict |
| 部署 | Docker Compose · Kubernetes · Nginx |

## 🚀 快速开始

### 环境要求

- Python 3.10+、Node 22+
- Docker（本地 PostgreSQL，`docker-compose up -d db`）
- 一个 LLM API Key（至少配置 `DEEPSEEK_API_KEY`）

### 后端（端口 8500）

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

Swagger UI：<http://127.0.0.1:8500/docs>

### 前端（端口 8000）

```bash
cd hipos-ui
npm install
npm start                            # /api/ 代理到 localhost:8500
```

登录账号：`admin` / `hipos`（或 `user` / `hipos`）。

### 一键启动 & Docker

```bash
make dev                  # 前后端同时启动（仓库根目录）
docker-compose up -d      # PostgreSQL + backend + frontend（Qdrant 可选）
```

更多命令见 `make help` 

## 📖 文档

| 文档 | 内容 |
|---|---|
| [hipos-ai/README.md](hipos-ai/README.md) | 后端目录速查（启动命令 + 本目录要点） |
| [hipos-ui/README.md](hipos-ui/README.md) | 前端目录速查（启动命令 + 常用命令 + 本目录要点） |

## 🛡️ 安全设计

- **认证**：JWT Bearer / HttpOnly Cookie / API Key / Service Account 四通道
- **授权**：capability `resource:action` 授权（JWT 角色码 / 凭证声明，统一裁决），写端点强制登录
- **防御**：25 个提示词注入模式检测、敏感数据脱敏、输入长度上限、限流
- **可观测**：审计日志 + Token 用量统计 + 全链路日志（Sentry 可选）

## 质量门禁

CI（GitHub Actions）全绿：后端 `ruff` + `mypy`（strict）+ `pytest`，前端 `biome` + `tsc`（strict）+ `vitest`。

## 🤝 参与贡献

欢迎提交 issue 与 PR。开发环境搭建、架构说明见，提交规范见 [CONTRIBUTING.md](CONTRIBUTING.md)；发现安全问题请通过 [SECURITY.md](SECURITY.md) 中的渠道报告，请勿公开披露。

<img width="820" height="1225" alt="微信图片_20260909164854_69_394" src="https://github.com/user-attachments/assets/52d15fdd-66b4-437e-aada-8fb29b599f26" />



## 🙏 致谢

前端基于 [Ant Design Pro](https://pro.ant.design)(MIT)v6.0.2 模板二次开发,并受益于 [Ant Design](https://ant.design) / [Umi](https://umijs.org) 等优秀开源项目。

## 📄 License

[MIT](LICENSE) © 2026 Jermyn
