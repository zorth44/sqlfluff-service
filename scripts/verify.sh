#!/usr/bin/env bash
# ===========================================================================
# 全量验证 / Verification gate
#
#   ./scripts/verify.sh                # 后端 lint/type/unit + parity(如有 MySQL)
#                                      # + 前端 typecheck/build + demo E2E(如可用)
#   ./scripts/verify.sh --fast         # 跳过 E2E
#   ./scripts/verify.sh --lint-only    # 只跑 lint / typecheck
#   ./scripts/verify.sh --e2e          # 强制运行 demo E2E
#   ./scripts/verify.sh --e2e-only     # 只跑 demo E2E
#   STRICT=1 ./scripts/verify.sh       # 跳过项视为失败（CI 推荐）
#
# Parity 需要 MYSQL_TEST_URL 指向一个可写的 MySQL 8 测试库。
# E2E 需要 Docker daemon、Playwright 及浏览器（pnpm exec playwright install chromium）。
# 其他环境变量:
#   STRICT=1            跳过项计为失败（CI 推荐）
#   VERIFY_PORT=8080    E2E 宿主端口；设为 auto 自动选择空闲端口
#   KEEP_VERIFY_STACK=1 E2E 结束后保留容器（默认 down -v）
# ===========================================================================
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECT="${OPS_COMPOSE_PROJECT:-sqlfluff-ops-console}"

STRICT="${STRICT:-0}"
ONLY_LINT=0
NO_E2E=0
FORCE_E2E=0
E2E_ONLY=0
SKIP_BACKEND=0
SKIP_FRONTEND=0
FORCE_PARITY=0
INSTALL_DEPS=0

PASSED=0
FAILED=0
SKIPPED=0

die() { printf 'ERROR: %s\n' "$*" >&2; exit 2; }

usage() {
    cat <<'EOF'
用法 / Usage: scripts/verify.sh [options]

  --fast            跳过 demo E2E（仍执行单测与前端构建）
  --lint-only       只执行后端 ruff/mypy 与前端 lint/typecheck
  --e2e             强制运行 demo E2E（缺少条件时失败）
  --e2e-only        只运行 demo E2E
  --no-e2e          跳过 E2E
  --parity          强制运行 parity（必须设置 MYSQL_TEST_URL）
  --skip-backend    跳过所有后端检查
  --skip-frontend   跳过所有前端检查
  --install         强制重新安装前端依赖
  --strict          跳过项计为失败（等价 STRICT=1）
  -h, --help        显示帮助
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --fast|--no-e2e|--skip-e2e) NO_E2E=1; shift ;;
        --e2e) FORCE_E2E=1; shift ;;
        --e2e-only) E2E_ONLY=1; FORCE_E2E=1; SKIP_BACKEND=1; SKIP_FRONTEND=1; shift ;;
        --lint-only) ONLY_LINT=1; NO_E2E=1; shift ;;
        --parity) FORCE_PARITY=1; shift ;;
        --skip-backend) SKIP_BACKEND=1; shift ;;
        --skip-frontend) SKIP_FRONTEND=1; shift ;;
        --install) INSTALL_DEPS=1; shift ;;
        --strict) STRICT=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) die "未知参数 / unknown option: $1" ;;
    esac
done

if [ "$FORCE_E2E" -eq 1 ] && [ "$NO_E2E" -eq 1 ]; then
    die "--e2e 与 --no-e2e/--fast/--lint-only 冲突"
fi

section() { printf '\n== %s ==\n' "$*"; }
pass()    { PASSED=$((PASSED + 1)); printf '  [PASS] %s\n' "$*"; }
fail()    { FAILED=$((FAILED + 1)); printf '  [FAIL] %s\n' "$*"; }
skip()    {
    SKIPPED=$((SKIPPED + 1))
    printf '  [SKIP] %s\n' "$*"
    if [ "$STRICT" -eq 1 ]; then
        FAILED=$((FAILED + 1))
        printf '         (STRICT=1: 跳过视为失败)\n'
    fi
}
run_step() {
    desc="$1"; shift
    printf '  --> %s\n' "$desc"
    if "$@"; then
        pass "$desc"
        return 0
    else
        fail "$desc"
        return 1
    fi
}

# ---------------------------------------------------------------------------
# Python 选择
# ---------------------------------------------------------------------------
PYTHON_BIN="${PYTHON:-}"
if [ -z "$PYTHON_BIN" ] && [ -x "$ROOT/.venv/bin/python" ]; then
    PYTHON_BIN="$ROOT/.venv/bin/python"
fi
if [ -z "$PYTHON_BIN" ] && command -v python3.12 >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3.12)"
fi
if [ -z "$PYTHON_BIN" ] && command -v python3.11 >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3.11)"
fi
if [ -z "$PYTHON_BIN" ] && command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3)"
fi
if [ -z "$PYTHON_BIN" ] && command -v python >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python)"
fi

py_has() {
    [ -n "$PYTHON_BIN" ] || return 1
    "$PYTHON_BIN" -c 'import importlib.util,sys; sys.exit(0 if importlib.util.find_spec(sys.argv[1]) else 1)' "$1" >/dev/null 2>&1
}

# ---------------------------------------------------------------------------
# 后端 / backend
# ---------------------------------------------------------------------------
backend_ruff()  { ( cd "$ROOT/backend" && "$PYTHON_BIN" -m ruff check . ); }
backend_mypy()  { ( cd "$ROOT/backend" && "$PYTHON_BIN" -m mypy app ); }

backend_pytest() {
    args=("$ROOT/tests" -q)
    [ -d "$ROOT/tests/parity" ] && args+=(--ignore="$ROOT/tests/parity")
    # Run from backend/ so pytest loads backend/pyproject.toml
    # (asyncio_mode, pythonpath, warning filters, testpaths).
    ( cd "$ROOT/backend" && PYTHONPATH="$ROOT/backend${PYTHONPATH:+:$PYTHONPATH}" \
        "$PYTHON_BIN" -m pytest "${args[@]}" )
}

backend_parity() {
    ( cd "$ROOT/backend" && PYTHONPATH="$ROOT/backend${PYTHONPATH:+:$PYTHONPATH}" \
        MYSQL_TEST_URL="$MYSQL_TEST_URL" "$PYTHON_BIN" -m pytest "$ROOT/tests/parity" -q )
}

if [ "$SKIP_BACKEND" -eq 1 ]; then
    section "后端 / backend"
    skip "backend（--skip-backend）"
else
    section "后端 / backend"
    if [ ! -d "$ROOT/backend" ]; then
        skip "backend/ 不存在"
    elif [ -z "$PYTHON_BIN" ]; then
        fail "找不到 Python（设置 PYTHON 或创建 .venv）"
    else
        if [ -f "$ROOT/backend/ruff.toml" ] || [ -f "$ROOT/backend/pyproject.toml" ]; then
            if py_has ruff; then
                run_step "ruff check" backend_ruff
            else
                fail "ruff 未安装（pip install -r backend/requirements-dev.txt）"
            fi
        else
            skip "ruff 未配置"
        fi

        if [ -f "$ROOT/backend/mypy.ini" ] || { [ -f "$ROOT/backend/pyproject.toml" ] && grep -q '\[tool\.mypy\]' "$ROOT/backend/pyproject.toml"; }; then
            if py_has mypy; then
                run_step "mypy" backend_mypy
            else
                fail "mypy 未安装（pip install -r backend/requirements-dev.txt）"
            fi
        else
            skip "mypy 未配置"
        fi

        if [ "$ONLY_LINT" -eq 0 ]; then
            if [ -d "$ROOT/tests" ]; then
                if py_has pytest; then
                    run_step "backend tests（unit/API/contract）" backend_pytest
                else
                    fail "pytest 未安装（pip install -r backend/requirements-dev.txt）"
                fi
            else
                skip "tests/ 不存在"
            fi

            if [ -d "$ROOT/tests/parity" ]; then
                if [ -n "${MYSQL_TEST_URL:-}" ]; then
                    run_step "MySQL parity" backend_parity
                elif [ "$FORCE_PARITY" -eq 1 ]; then
                    fail "MYSQL_TEST_URL 未设置，无法运行 parity"
                else
                    skip "MySQL parity（未设置 MYSQL_TEST_URL）"
                fi
            else
                if [ "$FORCE_PARITY" -eq 1 ]; then
                    fail "tests/parity 不存在"
                else
                    skip "tests/parity 不存在"
                fi
            fi
        else
            skip "backend tests（--lint-only）"
            skip "MySQL parity（--lint-only）"
        fi
    fi
fi

# ---------------------------------------------------------------------------
# 前端 / frontend
# ---------------------------------------------------------------------------
PM=""
NODE_READY=0

detect_pm() {
    if [ -f "$ROOT/frontend/pnpm-lock.yaml" ]; then
        if command -v pnpm >/dev/null 2>&1; then PM="pnpm"
        elif command -v corepack >/dev/null 2>&1; then PM="corepack-pnpm"
        else PM=""; fi
    elif [ -f "$ROOT/frontend/package-lock.json" ]; then
        if command -v npm >/dev/null 2>&1; then PM="npm"; else PM=""; fi
    else
        if command -v pnpm >/dev/null 2>&1; then PM="pnpm"
        elif command -v corepack >/dev/null 2>&1; then PM="corepack-pnpm"
        elif command -v npm >/dev/null 2>&1; then PM="npm"
        else PM=""; fi
    fi
}

pm_run() {
    case "$PM" in
        pnpm) pnpm "$@" ;;
        corepack-pnpm) corepack pnpm "$@" ;;
        npm) npm "$@" ;;
        *) return 1 ;;
    esac
}

pm_exec() {
    case "$PM" in
        pnpm) pnpm exec "$@" ;;
        corepack-pnpm) corepack pnpm exec "$@" ;;
        npm) npx --no-install "$@" ;;
        *) return 1 ;;
    esac
}

pm_install() {
    case "$PM" in
        pnpm|corepack-pnpm) pm_run install --frozen-lockfile ;;
        npm) npm ci ;;
        *) return 1 ;;
    esac
}

pm_has_script() {
    [ -f "$ROOT/frontend/package.json" ] || return 1
    command -v node >/dev/null 2>&1 || return 1
    node -e 'const p=require(process.argv[1]); process.exit(p && p.scripts && p.scripts[process.argv[2]] ? 0 : 1)' \
        "$ROOT/frontend/package.json" "$1" >/dev/null 2>&1
}

frontend_install()   { ( cd "$ROOT/frontend" && pm_install ); }
frontend_lint()      { ( cd "$ROOT/frontend" && pm_run lint ); }
frontend_typecheck() { ( cd "$ROOT/frontend" && pm_run typecheck ); }

frontend_typecheck_fallback() {
    ( cd "$ROOT/frontend" && pm_exec tsc --noEmit )
}

frontend_build() { ( cd "$ROOT/frontend" && pm_run build ); }

if [ "$SKIP_FRONTEND" -eq 1 ]; then
    section "前端 / frontend"
    skip "frontend（--skip-frontend）"
else
    section "前端 / frontend"
    if [ ! -f "$ROOT/frontend/package.json" ]; then
        skip "frontend/package.json 不存在"
    elif ! command -v node >/dev/null 2>&1; then
        fail "未找到 Node 22（前端检查需要 node）"
    else
        detect_pm
        if [ -z "$PM" ]; then
            fail "未找到 pnpm/corepack/npm，无法安装前端依赖"
        else
            if [ "$INSTALL_DEPS" -eq 1 ] || [ ! -d "$ROOT/frontend/node_modules" ]; then
                if run_step "frontend install ($PM)" frontend_install; then
                    NODE_READY=1
                fi
            else
                NODE_READY=1
                skip "frontend install（node_modules 已存在）"
            fi

            if [ "$NODE_READY" -eq 1 ]; then
                if [ "$ONLY_LINT" -eq 1 ] && pm_has_script lint; then
                    run_step "frontend lint" frontend_lint
                fi

                if pm_has_script typecheck; then
                    run_step "frontend typecheck" frontend_typecheck
                elif [ -f "$ROOT/frontend/tsconfig.json" ]; then
                    run_step "frontend tsc --noEmit" frontend_typecheck_fallback
                else
                    skip "frontend typecheck 未配置"
                fi

                if [ "$ONLY_LINT" -eq 0 ]; then
                    if pm_has_script build; then
                        run_step "frontend build" frontend_build
                    else
                        fail "frontend package.json 缺少 build 脚本"
                    fi
                else
                    skip "frontend build（--lint-only）"
                fi
            else
                skip "frontend typecheck（依赖安装失败）"
                [ "$ONLY_LINT" -eq 0 ] && skip "frontend build（依赖安装失败）"
            fi
        fi
    fi
fi

# ---------------------------------------------------------------------------
# Demo E2E / Playwright
# ---------------------------------------------------------------------------
detect_compose() {
    if docker compose version >/dev/null 2>&1; then
        COMPOSE=(docker compose)
    elif command -v docker-compose >/dev/null 2>&1; then
        COMPOSE=(docker-compose)
    else
        return 1
    fi
}

find_free_port() {
    if [ -n "$PYTHON_BIN" ] && { [ -x "$PYTHON_BIN" ] || command -v "$PYTHON_BIN" >/dev/null 2>&1; }; then
        "$PYTHON_BIN" - <<'PY'
import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])
s.close()
PY
    else
        printf '18080\n'
    fi
}

E2E_PROJECT=""
E2E_STARTED=0
COMPOSE=()

cleanup_e2e() {
    if [ "$E2E_STARTED" -eq 1 ] && [ "${KEEP_VERIFY_STACK:-0}" != "1" ]; then
        "${COMPOSE[@]}" -p "$E2E_PROJECT" \
            -f "$ROOT/deploy/docker-compose.yml" \
            -f "$ROOT/deploy/docker-compose.demo.yml" \
            down -v >/dev/null 2>&1 || true
    fi
}
trap cleanup_e2e EXIT INT TERM

run_e2e() {
    E2E_DIR="$ROOT/frontend/e2e"
    HAS_SPECS=0
    if [ -d "$E2E_DIR" ] && find "$E2E_DIR" -maxdepth 2 -type f \( -name '*.spec.ts' -o -name '*.spec.js' -o -name '*.spec.tsx' \) -print -quit | grep -q .; then
        HAS_SPECS=1
    fi

    if [ "$HAS_SPECS" -eq 0 ]; then
        if [ "$FORCE_E2E" -eq 1 ]; then fail "frontend/e2e 缺少 Playwright specs"; else skip "E2E（无 specs）"; fi
        return
    fi

    if ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
        if [ "$FORCE_E2E" -eq 1 ]; then fail "Docker daemon 不可用"; else skip "E2E（Docker 不可用）"; fi
        return
    fi

    if ! detect_compose; then
        if [ "$FORCE_E2E" -eq 1 ]; then fail "Docker Compose v2 不可用"; else skip "E2E（Compose 不可用）"; fi
        return
    fi

    # --e2e-only / --skip-frontend 时前端检测段未执行，这里补齐。
    if [ -z "$PM" ]; then
        if ! command -v node >/dev/null 2>&1; then
            fail "E2E 需要 Node 22"
            return
        fi
        detect_pm
    fi
    if [ -z "$PM" ]; then
        fail "E2E 需要前端依赖，但未找到 pnpm/corepack/npm"
        return
    fi

    if [ ! -d "$ROOT/frontend/node_modules" ]; then
        if [ -z "$PM" ]; then fail "E2E 需要前端依赖，但未找到包管理器"; return; fi
        if ! ( cd "$ROOT/frontend" && pm_install ); then
            fail "E2E 前端依赖安装失败"
            return
        fi
    fi

    if ! ( cd "$ROOT/frontend" && pm_exec playwright --version >/dev/null 2>&1 ); then
        fail "Playwright 未安装；执行 (cd frontend && pnpm exec playwright install --with-deps chromium)"
        return
    fi

    # 默认与 demo 文档/spec 一致使用 8080（Playwright 配置通常也指向它）。
    # 设置 VERIFY_PORT=auto 可自动选择空闲端口。
    if [ "${VERIFY_PORT:-}" = "auto" ]; then
        PORT="$(find_free_port)"
    else
        PORT="${VERIFY_PORT:-8080}"
    fi
    E2E_PROJECT="${PROJECT}-verify-$$"
    E2E_IMAGE="sqlfluff-ops-console:verify-$$"

    printf '  --> 启动 demo 栈（端口 %s，项目 %s）\n' "$PORT" "$E2E_PROJECT"
    if ! env \
        "OPS_PORT=$PORT" \
        "OPS_BIND_ADDR=127.0.0.1" \
        "OPS_IMAGE=$E2E_IMAGE" \
        "OPS_BUILD_TARGET=runtime" \
        "PIP_NO_INDEX=${PIP_NO_INDEX:-0}" \
        "WHEELHOUSE=${WHEELHOUSE:-deploy/offline/wheelhouse}" \
        "${COMPOSE[@]}" -p "$E2E_PROJECT" \
        -f "$ROOT/deploy/docker-compose.yml" \
        -f "$ROOT/deploy/docker-compose.demo.yml" \
        up --build -d; then
        fail "demo 栈启动失败"
        return
    fi
    E2E_STARTED=1

    printf '  --> 等待 healthy...\n'
    healthy=0
    for i in $(seq 1 120); do
        cid="$("${COMPOSE[@]}" -p "$E2E_PROJECT" \
            -f "$ROOT/deploy/docker-compose.yml" \
            -f "$ROOT/deploy/docker-compose.demo.yml" \
            ps -q ops-console 2>/dev/null | head -n 1 || true)"
        if [ -n "$cid" ]; then
            status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$cid" 2>/dev/null || true)"
            if [ "$status" = "healthy" ]; then healthy=1; break; fi
            if [ "$status" = "exited" ] || [ "$status" = "dead" ]; then break; fi
        fi
        [ $((i % 15)) -eq 0 ] && printf '      ... %ss\n' "$((i * 2))"
        sleep 2
    done

    if [ "$healthy" -ne 1 ]; then
        "${COMPOSE[@]}" -p "$E2E_PROJECT" \
            -f "$ROOT/deploy/docker-compose.yml" \
            -f "$ROOT/deploy/docker-compose.demo.yml" \
            logs --tail=120 ops-console 2>/dev/null || true
        fail "demo 栈未在 240s 内 healthy"
        return
    fi

    printf '  --> Playwright\n'
    PW_CONFIG=""
    if [ -f "$ROOT/frontend/e2e/playwright.config.ts" ]; then
        PW_CONFIG="--config=e2e/playwright.config.ts"
    elif [ -f "$ROOT/frontend/e2e/playwright.config.js" ]; then
        PW_CONFIG="--config=e2e/playwright.config.js"
    fi

    if [ -n "$PW_CONFIG" ]; then
        ( cd "$ROOT/frontend" && \
            CI="${CI:-1}" \
            OPS_E2E_BASE_URL="http://127.0.0.1:$PORT" \
            E2E_BASE_URL="http://127.0.0.1:$PORT" \
            pm_exec playwright test "$PW_CONFIG" )
    else
        ( cd "$ROOT/frontend" && \
            CI="${CI:-1}" \
            OPS_E2E_BASE_URL="http://127.0.0.1:$PORT" \
            E2E_BASE_URL="http://127.0.0.1:$PORT" \
            pm_exec playwright test )
    fi
    E2E_RC=$?

    if [ "$E2E_RC" -eq 0 ]; then
        pass "demo E2E"
    else
        fail "demo E2E（退出码 $E2E_RC）"
    fi
}

section "Demo E2E / Playwright"
if [ "$ONLY_LINT" -eq 1 ]; then
    skip "E2E（--lint-only）"
elif [ "$NO_E2E" -eq 1 ]; then
    skip "E2E（--no-e2e/--fast）"
else
    run_e2e
fi

# ---------------------------------------------------------------------------
# 汇总 / summary
# ---------------------------------------------------------------------------
printf '\n==============================================\n'
printf '结果 / Result: %d passed, %d failed, %d skipped\n' "$PASSED" "$FAILED" "$SKIPPED"
printf '==============================================\n'

if [ "$FAILED" -gt 0 ]; then
    exit 1
fi
exit 0
