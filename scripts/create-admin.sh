#!/usr/bin/env bash
# ===========================================================================
# 创建管理员 / Create an admin user inside the running container.
#
#   ./scripts/create-admin.sh admin
#   ./scripts/create-admin.sh --demo admin
#
# 应用会以交互方式提示输入密码（不会把密码写进 shell 历史）。
# ===========================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECT="${OPS_COMPOSE_PROJECT:-sqlfluff-ops-console}"

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
    cat <<'EOF'
用法 / Usage: scripts/create-admin.sh [--demo] <username> [-- 额外 CLI 参数]

  --demo    使用演示 overlay（与 demo.sh 启动的栈一致）
  -h        显示帮助

示例:
  ./scripts/create-admin.sh admin
  ./scripts/create-admin.sh --demo admin
EOF
}

DEMO=0
POSITIONAL=()
EXTRA=()

while [ $# -gt 0 ]; do
    case "$1" in
        --demo) DEMO=1; shift ;;
        -h|--help) usage; exit 0 ;;
        --) shift; EXTRA=("$@"); break ;;
        -*) die "未知参数 / unknown option: $1" ;;
        *) POSITIONAL+=("$1"); shift ;;
    esac
done

[ ${#POSITIONAL[@]} -ge 1 ] || { usage; die "缺少用户名 / username"; }
USERNAME="${POSITIONAL[0]}"
[ -n "$USERNAME" ] || die "用户名不能为空"

command -v docker >/dev/null 2>&1 || die "未安装 docker"
if docker compose version >/dev/null 2>&1; then
    COMPOSE=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
    COMPOSE=(docker-compose)
else
    die "未找到 Docker Compose v2"
fi

FILES=(-f "$ROOT/deploy/docker-compose.yml")
[ "$DEMO" -eq 1 ] && FILES+=(-f "$ROOT/deploy/docker-compose.demo.yml")

compose() {
    "${COMPOSE[@]}" -p "$PROJECT" "${FILES[@]}" "$@"
}

cid="$(compose ps -q ops-console 2>/dev/null | head -n 1 || true)"
[ -n "$cid" ] || die "ops-console 容器未运行；先执行 ./scripts/demo.sh 或 docker compose ... up -d"

TTY_FLAG=()
[ -t 0 ] || TTY_FLAG=(-T)

printf '==> 在容器内创建管理员: %s\n' "$USERNAME"
printf '    应用将提示输入密码（输入不会显示）。\n'

exec "${COMPOSE[@]}" -p "$PROJECT" "${FILES[@]}" exec ${TTY_FLAG[@]+"${TTY_FLAG[@]}"} ops-console \
    python -m app.cli create-admin --username "$USERNAME" ${EXTRA[@]+"${EXTRA[@]}"}
