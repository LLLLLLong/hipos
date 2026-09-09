# hipos AI — 全栈开发 Makefile

# 强制 Python UTF-8 模式，规避 Windows cp936(GBK) 编码问题
export PYTHONUTF8 = 1

.PHONY: install dev dev-lite test lint build clean db-export-init

VENV = hipos-ai/.venv/Scripts

# ── 安装 ──────────────────────────────────────────────

install:
	@echo "=== 安装后端依赖 ==="
	cd hipos-ai && python -m venv .venv && .venv/Scripts/pip install --upgrade pip && .venv/Scripts/pip install -e ".[dev]"
	@echo "=== 安装前端依赖 ==="
	cd hipos-ui && npm install

install-lite:
	@echo "=== 安装后端依赖（不含 dev） ==="
	cd hipos-ai && python -m venv .venv && .venv/Scripts/pip install --upgrade pip && .venv/Scripts/pip install -e .
	@echo "=== 安装前端依赖 ==="
	cd hipos-ui && npm install

# ── 开发 ──────────────────────────────────────────────

dev:
	@echo "=== 启动后端 (port 8500) ==="
	cd hipos-ai && .venv/Scripts/uvicorn src.main:app --port 8500 --reload &
	@echo "=== 启动前端 (port 8000) ==="
	cd hipos-ui && npm start

dev-lite:
	@echo "=== 启动后端 (port 8500, 无热重载) ==="
	cd hipos-ai && .venv/Scripts/uvicorn src.main:app --port 8500 &
	@echo "=== 启动前端 (port 8000) ==="
	cd hipos-ui && npm run dev

# ── 测试 ──────────────────────────────────────────────

test:
	@echo "=== 后端测试 ==="
	cd hipos-ai && .venv/Scripts/python -m pytest tests/ -v || true
	@echo "=== 前端测试 ==="
	cd hipos-ui && npm run test

# ── 代码检查 ──────────────────────────────────────────

lint:
	@echo "=== 后端检查 ==="
	cd hipos-ai && .venv/Scripts/ruff check src/ && .venv/Scripts/mypy src/
	@echo "=== 前端检查 ==="
	cd hipos-ui && npm run lint

# ── 构建 ──────────────────────────────────────────────

build:
	@echo "=== 构建前端 ==="
	cd hipos-ui && npm run build

# ── 数据库 ────────────────────────────────────────────

db-migrate:
	cd hipos-ai && .venv/Scripts/alembic revision --autogenerate -m "$(msg)"

db-upgrade:
	cd hipos-ai && .venv/Scripts/alembic upgrade head

db-downgrade:
	cd hipos-ai && .venv/Scripts/alembic downgrade -1

# 再生成开源初始化参考数据（需先 `docker compose up -d db`）
# 内部：临时空库 → alembic upgrade head → seed → pg_dump data-only → 删临时库
db-export-init:
	@echo "=== 再生成 hipos-ai/deployments/db/init-data.sql ==="
	docker compose exec -T db psql -U hipos -d postgres -c "DROP DATABASE IF EXISTS hipos_init_export;" -c "CREATE DATABASE hipos_init_export;"
	cd hipos-ai && DATABASE_URL='postgresql+asyncpg://hipos:hipos@localhost:5432/hipos_init_export' .venv/Scripts/python -m alembic upgrade head
	cd hipos-ai && DATABASE_URL='postgresql+asyncpg://hipos:hipos@localhost:5432/hipos_init_export' .venv/Scripts/python -m src.seed
	docker compose exec -T db pg_dump -U hipos -d hipos_init_export --data-only --no-owner --no-privileges > /tmp/hipos_init_data.sql
	# 保留现有文件头部说明块（awk 截止到 pg_dump 起始标记），再拼新 dump 主体
	awk '/^-- PostgreSQL database dump/{exit} {print}' hipos-ai/deployments/db/init-data.sql > /tmp/hipos_init_hdr.sql
	cat /tmp/hipos_init_hdr.sql /tmp/hipos_init_data.sql > hipos-ai/deployments/db/init-data.sql
	rm -f /tmp/hipos_init_data.sql /tmp/hipos_init_hdr.sql
	docker compose exec -T db psql -U hipos -d postgres -c "DROP DATABASE hipos_init_export;"
	@echo "✅ 完成 → hipos-ai/deployments/db/init-data.sql"

# ── 清理 ──────────────────────────────────────────────

clean:
	rm -rf hipos-ai/.venv hipos-ai/*.db
	cd hipos-ui && rm -rf node_modules dist src/.umi
	@echo "清理完成"
