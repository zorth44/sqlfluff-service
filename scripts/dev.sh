#!/usr/bin/env bash
# ===========================================================================
# 本地开发：后端 uvicorn --reload (:8080) + 前端 Vite (:5173)
# Local dev: FastAPI reload server + Vite dev server with /ops-api proxy.
#
#   ./scripts/dev.sh            # 使用现有 .env / 源库配置
#   ./scripts/dev.sh --demo     # 本地 SQLite 演示模式，无需 MySQL
# ===========================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

PYTHON_BIN="${PYTHON:-}"
DEMO=0
DEV_DATA="${OPS_DEV_DATA_DIR:-$ROOT/.dev-data}"

usage() {
    cat <<'EOF'
用法 / Usage: scripts/dev.sh [--demo] [--python PATH]

  --demo         启用演示模式（SQLite + DemoServiceClient，无需 MySQL）
  --python PATH  指定 Python 解释器（默认 .venv/bin/python 或 python3）
  -h, --help     显示帮助

后端 :8080，前端 :5173；Vite 会把 /ops-api 代理到后端。
EOF
}

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
    case "$1" in
        --demo) DEMO=1; shift ;;
        --python)
            [ $# -ge 2 ] || die "--python 需要参数"
            PYTHON_BIN="$2"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) die "未知参数 / unknown option: $1（--help 查看帮助）" ;;
    esac
done

[ -f "$ROOT/backend/app/main.py" ] || die "backend/app/main.py 不存在；请先完成后端 Stream A。"
[ -f "$ROOT/frontend/package.json" ] || die "frontend/package.json 不存在；请先完成前端 Stream E。"

# ---------------------------------------------------------------------------
# Python
# ---------------------------------------------------------------------------
if [ -z "$PYTHON_BIN" ]; then
    if [ -x "$ROOT/.venv/bin/python" ]; then
        PYTHON_BIN="$ROOT/.venv/bin/python"
    elif command -v python3.12 >/dev/null 2>&1; then
        PYTHON_BIN="$(command -v python3.12)"
    elif command -v python3.11 >/dev/null 2>&1; then
        PYTHON_BIN="$(command -v python3.11)"
    elif command -v python3 >/dev/null 2>&1; then
        PYTHON_BIN="$(command -v python3)"
    else
        die "找不到 Python 3.12；请创建 .venv 或设置 PYTHON。"
    fi
fi

"$PYTHON_BIN" -c 'import fastapi, uvicorn, sqlalchemy, pydantic_settings' >/dev/null 2>&1 || die \
    "当前 Python 缺少后端依赖。建议：python3.12 -m venv .venv && .venv/bin/pip install -r backend/requirements.txt"

# ---------------------------------------------------------------------------
# 包管理器 / package manager
# ---------------------------------------------------------------------------
PM=""
if [ -f "$ROOT/frontend/pnpm-lock.yaml" ]; then
    if command -v pnpm >/dev/null 2>&1; then
        PM="pnpm"
    elif command -v corepack >/dev/null 2>&1; then
        PM="corepack-pnpm"
    else
        die "检测到 pnpm-lock.yaml，但未找到 pnpm/corepack。请安装 Node 22 并执行 corepack enable。"
    fi
elif [ -f "$ROOT/frontend/package-lock.json" ]; then
    command -v npm >/dev/null 2>&1 || die "检测到 package-lock.json，但未找到 npm。"
    PM="npm"
else
    if command -v pnpm >/dev/null 2>&1; then
        PM="pnpm"
    elif command -v corepack >/dev/null 2>&1; then
        PM="corepack-pnpm"
    elif command -v npm >/dev/null 2>&1; then
        PM="npm"
    else
        die "未找到 pnpm / npm。请安装 Node 22。"
    fi
fi

pm_run() {
    case "$PM" in
        pnpm) pnpm "$@" ;;
        corepack-pnpm) corepack pnpm "$@" ;;
        npm) npm "$@" ;;
        *) die "内部错误：未知包管理器 $PM" ;;
    esac
}

# 首次运行自动安装前端依赖。
if [ ! -d "$ROOT/frontend/node_modules" ]; then
    printf '==> 安装前端依赖 (%s)...\n' "$PM"
    if [ "$PM" = "npm" ]; then
        ( cd "$ROOT/frontend" && npm ci )
    else
        ( cd "$ROOT/frontend" && pm_run install --frozen-lockfile )
    fi
fi

# ---------------------------------------------------------------------------
# 环境变量 / environment
# ---------------------------------------------------------------------------
mkdir -p "$DEV_DATA"
export OPS_DATA_DIR="$DEV_DATA"
export OPS_PORT="${OPS_PORT:-8080}"
export OPS_LOG_LEVEL="${OPS_LOG_LEVEL:-INFO}"
export OPS_COOKIE_SECURE="${OPS_COOKIE_SECURE:-false}"

if [ "$DEMO" -eq 1 ]; then
    mkdir -p "$DEV_DATA/demo"
    export OPS_DEMO_MODE="true"
    export OPS_DEMO_SEED="true"
    export OPS_DEMO_RESET_ON_START="false"
    export OPS_AUTH_MODE="local"
    export OPS_ALLOW_INSECURE="false"
    export OPS_MUTATIONS_ENABLED="true"
    export OPS_BOOTSTRAP_ADMIN_USER="${OPS_BOOTSTRAP_ADMIN_USER:-admin}"
    export OPS_BOOTSTRAP_ADMIN_PASSWORD="${OPS_BOOTSTRAP_ADMIN_PASSWORD:-demo-admin-123}"
    export CONSOLE_DATABASE_URL="sqlite:///$DEV_DATA/demo/console.db"
    export SERVICE_DATABASE_URL="sqlite:///$DEV_DATA/demo/service.db"
fi

BACK_PID=""
FRONT_PID=""

cleanup() {
    trap - EXIT INT TERM
    [ -n "$BACK_PID" ] && kill "$BACK_PID" 2>/dev/null || true
    [ -n "$FRONT_PID" ] && kill "$FRONT_PID" 2>/dev/null || true
    wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

printf '==> 后端 http://127.0.0.1:%s  (OPS_DATA_DIR=%s)\n' "$OPS_PORT" "$DEV_DATA"
if [ "$OPS_PORT" != "8080" ]; then
    printf 'WARNING: frontend/vite.config.ts 的 /ops-api 代理固定指向 8080；\n' >&2
    printf '         请使用 OPS_PORT=8080，或同步修改 Vite 代理。\n' >&2
fi
if [ "$DEMO" -eq 1 ]; then
    printf '    演示登录: %s / %s\n' "$OPS_BOOTSTRAP_ADMIN_USER" "$OPS_BOOTSTRAP_ADMIN_PASSWORD"
fi

(
    cd "$ROOT/backend"
    exec "$PYTHON_BIN" -m uvicorn app.main:app \
        --reload --host 127.0.0.1 --port "$OPS_PORT"
) &
BACK_PID=$!

printf '==> 前端 http://127.0.0.1:5173\n'

case "$PM" in
    pnpm)
        ( cd "$ROOT/frontend" && exec pnpm run dev -- --host 127.0.0.1 --port 5173 --strictPort ) &
        ;;
    corepack-pnpm)
        ( cd "$ROOT/frontend" && exec corepack pnpm run dev -- --host 127.0.0.1 --port 5173 --strictPort ) &
        ;;
    npm)
        ( cd "$ROOT/frontend" && exec npm run dev -- --host 127.0.0.1 --port 5173 --strictPort ) &
        ;;
esac
FRONT_PID=$!

printf '==> Ctrl-C 停止两个进程。\n'

# bash 3.2 (macOS) 没有 wait -n，轮询即可。
while kill -0 "$BACK_PID" 2>/dev/null && kill -0 "$FRONT_PID" 2>/dev/null; do
    sleep 1
done
