#!/usr/bin/env bash
# ===========================================================================
# 恢复控制台数据库 / Restore the console SQLite database
#
#   ./scripts/restore.sh --yes backups/console-20261209T030000Z.db
#   ./scripts/restore.sh --demo --yes backups/console-....db
#
# 流程:
#   1) 可选：先做一次在线预备份（--no-backup 跳过）
#   2) 停止 ops-console
#   3) 以 uid 10001 通过 stdin 流式写入控制台 SQLite 文件（无需 docker cp）
#   4) 重启并等待健康检查
#
# 该脚本只恢复控制台自己的 SQLite；绝不写源 MySQL。
# ===========================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECT="${OPS_COMPOSE_PROJECT:-sqlfluff-ops-console}"

DEMO=0
YES=0
NO_BACKUP=0
FORCE=0
BACKUP_FILE=""
TARGET_PATH=""

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
    cat <<'EOF'
用法 / Usage: scripts/restore.sh [--demo] [--yes] [--no-backup] [--target PATH] <backup.db>

  --demo          恢复演示数据库（默认目标 /data/demo/console.db）
  --target PATH   容器内目标路径（默认 /data/console.db）
  --yes           确认执行（必需；恢复会覆盖现有控制台数据）
  --no-backup     跳过恢复前的自动预备份
  --force         跳过 SQLite 文件头检查（危险）
  -h, --help      显示帮助

示例:
  ./scripts/restore.sh --yes backups/console-20261209T030000Z.db
  ./scripts/restore.sh --demo --yes backups/console-20261209T030000Z.db
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --demo) DEMO=1; shift ;;
        --yes|-y) YES=1; shift ;;
        --no-backup) NO_BACKUP=1; shift ;;
        --force) FORCE=1; shift ;;
        --target)
            [ $# -ge 2 ] || die "--target 需要参数"
            TARGET_PATH="$2"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        -*) die "未知参数 / unknown option: $1" ;;
        *)
            [ -z "$BACKUP_FILE" ] || die "只能指定一个备份文件"
            BACKUP_FILE="$1"; shift ;;
    esac
done

[ -n "$BACKUP_FILE" ] || { usage; die "缺少备份文件 / backup file"; }
[ -f "$BACKUP_FILE" ] || die "备份文件不存在: $BACKUP_FILE"

# 绝对路径，供 stdin 重定向使用。
BACKUP_ABS="$(cd "$(dirname "$BACKUP_FILE")" && pwd)/$(basename "$BACKUP_FILE")"
[ -r "$BACKUP_ABS" ] || die "备份文件不可读: $BACKUP_ABS"

if [ -z "$TARGET_PATH" ]; then
    if [ "$DEMO" -eq 1 ]; then
        TARGET_PATH="/data/demo/console.db"
    else
        TARGET_PATH="${OPS_CONSOLE_DB_PATH:-/data/console.db}"
    fi
fi

case "$TARGET_PATH" in
    /*) ;;
    *) die "--target 必须是容器内绝对路径" ;;
esac
case "$TARGET_PATH" in
    *[!A-Za-z0-9._/-]*) die "--target 含非法字符（仅允许字母、数字、. _ / -）" ;;
esac

if [ "$FORCE" -eq 0 ]; then
    HEADER="$(head -c 15 "$BACKUP_ABS" 2>/dev/null || true)"
    [ "$HEADER" = "SQLite format 3" ] || die \
        "文件不是 SQLite 3 数据库；确认选对备份，或使用 --force 跳过检查"
fi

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

if [ "$YES" -ne 1 ]; then
    cat <<EOF

!! 危险操作 / DESTRUCTIVE !!
   将把容器内 $TARGET_PATH
   替换为 $BACKUP_ABS
   现有控制台数据（用户/会话/审计/读模型）会被覆盖。

   确认执行请加 --yes
EOF
    exit 2
fi

cid="$(compose ps -q ops-console 2>/dev/null | head -n 1 || true)"
if [ "$NO_BACKUP" -eq 0 ]; then
    if [ -n "$cid" ]; then
        printf '==> 恢复前自动预备份...\n'
        OPS_COMPOSE_PROJECT="$PROJECT" "$SCRIPT_DIR/backup.sh" \
            || die "预备份失败；如确认可跳过，使用 --no-backup"
    else
        printf 'WARNING: 容器未运行，跳过预备份。\n' >&2
    fi
fi

APP_STOPPED=0
# 恢复失败/被中断时不自动启动：目标文件可能只写入了一半。保持停止更安全，
# 修复后重新执行 restore 或手动 `docker compose start ops-console`。
trap 'if [ "$APP_STOPPED" -eq 1 ]; then printf "\nWARNING: 恢复未完成，ops-console 保持停止状态。\n" >&2; fi' EXIT

printf '==> 停止 ops-console...\n'
compose stop ops-console >/dev/null
APP_STOPPED=1

printf '==> 写入数据库: %s -> %s\n' "$BACKUP_ABS" "$TARGET_PATH"
# 通过 stdin 流式写入，避免 docker cp 改变属主；容器内以 uid 10001 运行。
compose run --rm --no-deps -T -u 10001:10001 \
    --entrypoint sh ops-console -c \
    "set -eu; mkdir -p '$(dirname "$TARGET_PATH")'; cat > '$TARGET_PATH'; chmod 600 '$TARGET_PATH'; rm -f '$TARGET_PATH-wal' '$TARGET_PATH-shm'" \
    < "$BACKUP_ABS"

printf '==> 启动 ops-console...\n'
compose up -d --no-build >/dev/null
APP_STOPPED=0

printf '==> 等待健康检查...\n'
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
    printf '==> 恢复完成，服务 healthy。\n'
else
    printf 'WARNING: 服务尚未 healthy；查看日志: docker compose -p %s logs --tail=100 ops-console\n' "$PROJECT" >&2
fi
