#!/usr/bin/env bash
# ===========================================================================
# 一键演示 / One-command demo
#
#   ./scripts/demo.sh              # 前台启动并构建，Ctrl-C 停止
#   ./scripts/demo.sh up -d        # 后台启动
#   ./scripts/demo.sh logs         # 跟踪日志
#   ./scripts/demo.sh down         # 停止（保留数据卷）
#   ./scripts/demo.sh down -v      # 停止并清空演示数据
#
# 演示凭据: admin / demo-admin-123（仅限本地演示，切勿用于生产）
# ===========================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECT="${OPS_COMPOSE_PROJECT:-sqlfluff-ops-console}"

BASE_FILE="$ROOT/deploy/docker-compose.yml"
DEMO_FILE="$ROOT/deploy/docker-compose.demo.yml"

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
    cat <<'EOF'
用法 / Usage: scripts/demo.sh [up|down|logs|ps|config] [docker compose 参数...]

  up (默认)   构建并启动演示栈；额外参数透传给 `docker compose up`
  down        停止演示栈（加 -v 清空演示数据）
  logs        跟踪日志
  ps          查看状态
  config      打印合并后的 compose 配置

环境变量:
  OPS_PORT             宿主机端口（默认 8080）
  OPS_COMPOSE_PROJECT  Compose 项目名（默认 sqlfluff-ops-console）
EOF
}

[ -f "$BASE_FILE" ] || die "缺少 $BASE_FILE"
[ -f "$DEMO_FILE" ] || die "缺少 $DEMO_FILE"
command -v docker >/dev/null 2>&1 || die "未安装 docker"

if docker compose version >/dev/null 2>&1; then
    COMPOSE=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
    COMPOSE=(docker-compose)
else
    die "未找到 Docker Compose v2（docker compose）"
fi

action="${1:-up}"
[ $# -gt 0 ] && shift

# 读取 deploy/.env 中的 OPS_PORT（仅用于打印正确的 URL）。
ENV_PORT=""
if [ -f "$ROOT/deploy/.env" ]; then
    ENV_PORT="$(sed -n 's/^[[:space:]]*OPS_PORT[[:space:]]*=[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$ROOT/deploy/.env" | tail -n 1)"
fi
HOST_PORT="${OPS_PORT:-${ENV_PORT:-8080}}"

compose() {
    "${COMPOSE[@]}" -p "$PROJECT" -f "$BASE_FILE" -f "$DEMO_FILE" "$@"
}

case "$action" in
    up)
        printf '\n'
        printf '  SQL 核验运维台 — 演示模式 / demo mode\n'
        printf '  地址 / URL:   http://localhost:%s\n' "$HOST_PORT"
        printf '  账号 / User:  admin\n'
        printf '  密码 / Pass:  demo-admin-123\n'
        printf '  数据卷 / Vol: %s_ops-data（首次启动会播种演示数据）\n' "$PROJECT"
        printf '  停止 / Stop:  ./scripts/demo.sh down\n'
        printf '\n'

        detach=0
        build=1
        for arg in "$@"; do
            case "$arg" in
                -d|--detach) detach=1 ;;
                --no-build) build=0 ;;
            esac
        done

        up_args=(up)
        [ "$build" -eq 1 ] && up_args+=(--build)
        up_args+=("$@")

        if [ "$detach" -eq 1 ]; then
            compose "${up_args[@]}"
            printf '\n==> 等待健康检查...\n'
            healthy=0
            for _ in $(seq 1 60); do
                cid="$(compose ps -q ops-console 2>/dev/null | head -n 1 || true)"
                if [ -n "$cid" ]; then
                    status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$cid" 2>/dev/null || true)"
                    if [ "$status" = "healthy" ]; then healthy=1; break; fi
                fi
                sleep 2
            done
            if [ "$healthy" -eq 1 ]; then
                printf '==> 就绪: http://localhost:%s\n' "$HOST_PORT"
            else
                printf 'WARNING: 尚未变为 healthy（演示数据播种在 ARM64 上可能较慢）。\n' >&2
                printf '         查看日志: ./scripts/demo.sh logs\n' >&2
            fi
        else
            exec "${COMPOSE[@]}" -p "$PROJECT" -f "$BASE_FILE" -f "$DEMO_FILE" "${up_args[@]}"
        fi
        ;;
    down)
        compose down "$@"
        ;;
    logs)
        compose logs -f "$@"
        ;;
    ps)
        compose ps "$@"
        ;;
    config)
        compose config "$@"
        ;;
    -h|--help|help)
        usage
        ;;
    *)
        usage
        die "未知动作 / unknown action: $action"
        ;;
esac
