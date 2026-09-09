# 贡献指南

感谢你愿意为 hipos 贡献力量！请花几分钟读完本指南，让协作更顺畅。

## 项目结构

| 目录 | 说明 |
|---|---|
| `hipos-ai/` | 后端：Python 3.10+ / FastAPI + SQLAlchemy + Agent / RAG / 网关 |
| `hipos-ui/` | 前端：React 19 / Umi Max 4 / antd v6 |
| `sdk/`（在 `hipos-ai/` 内） | Python SDK（`hipos-sdk`，轻量客户端） |


## 开发环境

- Python 3.10+、Node 22+、npm（不用 yarn / pnpm）
- 一个 LLM API Key（至少配置 `DEEPSEEK_API_KEY`）

```bash
make install    # 安装后端 + 前端依赖
make dev        # 同时启动后端(8500) + 前端(8000)
```

## 提交前必须通过的质量门禁

| 命令 | 覆盖 |
|---|---|
| `make lint` | 后端 ruff + mypy(strict)，前端 biome + tsc(strict) |
| `make test` | 后端 pytest，前端 vitest |
| `make build` | 前端生产构建（涉及构建改动时） |

CI 会在每个 PR 上自动跑同样的门禁（后端 ruff / mypy / pytest + 前端 biome / tsc / vitest + SDK ruff / pytest），全绿才可合并。

## 编码规范

- **可读性优先**：函数 ≤40 行 / ≤4 参数 / 嵌套 ≤3 层（详见 [PRD.md 第十三章](PRD.md)）
- **Python**：Ruff（line length 100）+ mypy strict，所有公共函数带类型注解与 docstring
- **TypeScript/React**：Biome + TypeScript strict，不用 ESLint / Prettier
- **所有端点必须认证**：读端点 `get_optional_user`，写端点 `get_current_user`
- **前端服务层**：`src/services/ant-design-pro/` 为自动生成区，禁止手改
- **修改数据模型**：改 Model → `make db-migrate msg="xxx"` → `make db-upgrade` → 更新 `seed.py` 与 `models/__init__.py`；内置参考数据变更后 `make db-export-init` 刷新 `deployments/db/init-data.sql`
- **删除代码同步清理**：删除模块/字段时，同步清理对应测试、重导出、文档与 `.gitignore` 引用

## 提交信息（Conventional Commits）

```
<type>(<scope>): <中文简短描述>
```

- type：`feat` / `fix` / `refactor` / `chore` / `docs` / `style`
- scope：尽可能具体（如 `chatbot`、`auth`、`gateway`、`sidebar`）

```text
feat(chat): 支持会话重命名
fix(auth): 修复刷新 token 并发竞态
docs(readme): 更新快速开始示例
```

## 提交流程

1. 从 `master` 切分支：`git checkout -b feat/你的功能`
2. 做改动，并为新逻辑补测试
3. `make lint && make test` 全绿
4. 提交（Conventional Commits，见上）
5. 推送并开 PR，模板里描述改动 + 关联 issue
6. CI 通过后等待 review

## 调试与常用命令

- 后端单测：`cd hipos-ai && .venv/Scripts/python -m pytest tests/xxx.py -v`
- 前端单测：`cd hipos-ui && npm run test -- <文件或用例名>`
- 数据库迁移：`make db-migrate msg="xxx"` / `make db-upgrade` / `make db-export-init`（刷新开源初始化参考数据）
- Windows 前端重启异常：删除 `hipos-ui/src/.umi` 后 `npm start`


