# ===========================================================================
# SQL 核验运维台 / SQLFluff Ops Console — common tasks
# 运行 `make` 或 `make help` 查看所有目标。
# ===========================================================================
SHELL := /bin/bash
.DEFAULT_GOAL := help

ROOT := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))
PYTHON ?= $(shell if test -x "$(ROOT)/.venv/bin/python"; then echo "$(ROOT)/.venv/bin/python"; elif command -v python3.12 >/dev/null 2>&1; then command -v python3.12; elif command -v python3.11 >/dev/null 2>&1; then command -v python3.11; else echo python3; fi)
PYTHONPATH_BACKEND := $(ROOT)/backend

.PHONY: help dev demo demo-down test test-parity e2e lint verify \
        build build-arm64 build-multiarch backup restore create-admin clean

help: ## 显示帮助 / show this help
	@printf '\nSQL 核验运维台 — Makefile targets\n\n'
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| sort \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'
	@printf '\n常用变量: PYTHON=... ARGS="..." ADMIN=... BACKUP=...\n\n'

dev: ## 本地开发（后端 8080 + 前端 5173）；ARGS=--demo
	./scripts/dev.sh $(ARGS)

demo: ## 构建并前台启动演示栈；ARGS="-d" 后台运行
	./scripts/demo.sh up $(ARGS)

demo-down: ## 停止演示栈；ARGS="-v" 同时清空演示数据
	./scripts/demo.sh down $(ARGS)

test: ## 后端单元/API/契约测试（SQLite）
	cd "$(ROOT)/backend" && PYTHONPATH="$(PYTHONPATH_BACKEND)" $(PYTHON) -m pytest ../tests -q

test-parity: ## MySQL 8 parity 测试（需 MYSQL_TEST_URL）
	cd "$(ROOT)/backend" && PYTHONPATH="$(PYTHONPATH_BACKEND)" \
		MYSQL_TEST_URL="$(MYSQL_TEST_URL)" $(PYTHON) -m pytest ../tests/parity -q

e2e: ## 只运行 demo 模式 Playwright E2E
	./scripts/verify.sh --e2e-only

lint: ## 后端 ruff/mypy + 前端 lint/typecheck
	./scripts/verify.sh --lint-only

verify: ## 全量验证（lint/type/unit/parity/build/E2E）
	./scripts/verify.sh $(ARGS)

build: ## 构建本机架构镜像并加载；ARGS="--arm64 --load"
	./scripts/build-image.sh $(ARGS)

build-arm64: ## 构建 linux/arm64；ARGS="--load" 或 "--push"
	./scripts/build-image.sh --arm64 $(ARGS)

build-multiarch: ## 构建并推送 amd64+arm64；ARGS="--image registry/...:tag"
	./scripts/build-image.sh --multiarch --push $(ARGS)

backup: ## 在线备份控制台 SQLite 到 ./backups
	./scripts/backup.sh $(ARGS)

restore: ## 恢复控制台数据库；用法: make restore BACKUP=backups/x.db [ARGS=--demo]
	@test -n "$(BACKUP)" || { printf '用法: make restore BACKUP=backups/console-xxx.db\n'; exit 2; }
	./scripts/restore.sh $(ARGS) --yes "$(BACKUP)"

create-admin: ## 创建管理员；用法: make create-admin ADMIN=alice [ARGS=--demo]
	@test -n "$(ADMIN)" || { printf '用法: make create-admin ADMIN=alice\n'; exit 2; }
	./scripts/create-admin.sh $(ARGS) "$(ADMIN)"

clean: ## 清理 Python/前端构建缓存（保留 node_modules 与数据卷）
	@find "$(ROOT)/backend" "$(ROOT)/tests" -type d -name '__pycache__' -prune -exec rm -rf {} + 2>/dev/null || true
	@rm -rf "$(ROOT)/.pytest_cache" "$(ROOT)/.mypy_cache" "$(ROOT)/.ruff_cache" \
		"$(ROOT)/htmlcov" "$(ROOT)/.coverage" "$(ROOT)/frontend/dist"
	@printf '已清理构建缓存。\n'
