#!/usr/bin/env bash
# ===========================================================================
# 备份控制台数据库 / Backup the console SQLite database
#
#   ./scripts/backup.sh                 # 备份到 ./backups/
#   ./scripts/backup.sh --out /backup   # 自定义宿主机目录
#   ./scripts/backup.sh --no-copy       # 只保存在容器卷 /data/backup
#
# 使用应用内置的 `python -m app.cli backup`（SQLite Online Backup API），
# 备份期间无需停机。备份包含用户、会话、审计链和 T1/T2 读模型。
# 源 MySQL 无需备份（本应用只读）。
# ===========================================================================
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PROJECT="${OPS_COMPOSE_PROJECT:-sqlfluff-ops-console}"

OUT_DIR="$ROOT/backups"
NO_COPY=0

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
    cat <<'EOF'
用法 / Usage: scripts/backup.sh [--out DIR] [--no-copy]

  --out DIR   宿主机输出目录（默认 ./backups）
  --no-copy   只在容器卷 /data/backup 中保留备份
  -h          显示帮助
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --out)
            [ $# -ge 2 ] || die "--out 需要参数"
            OUT_DIR="$2"; shift 2 ;;
        --no-copy) NO_COPY=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) die "未知参数 / unknown option: $1" ;;
    esac
done

command -v docker >/dev/null 2>&1 || die "未安装 docker"
if docker compose version >/dev/null 2>&1; then
    COMPOSE=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
    COMPOSE=(docker-compose)
else
    die "未找到 Docker Compose v2"
fi

compose() {
    "${COMPOSE[@]}" -p "$PROJECT" -f "$ROOT/deploy/docker-compose.yml" "$@"
}

cid="$(compose ps -q ops-console 2>/dev/null | head -n 1 || true)"
[ -n "$cid" ] || die "ops-console 容器未运行，无法在线备份"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
CONTAINER_PATH="/data/backup/console-${STAMP}.db"

printf '==> 创建在线备份: %s\n' "$CONTAINER_PATH"
compose exec -T ops-console mkdir -p /data/backup
compose exec -T ops-console \
    python -m app.cli backup --out "$CONTAINER_PATH"

if [ "$NO_COPY" -eq 1 ]; then
    printf '==> 备份保留在容器卷中: %s\n' "$CONTAINER_PATH"
    printf '    复制到宿主机: docker compose cp ops-console:%s ./backups/\n' "$CONTAINER_PATH"
    exit 0
fi

mkdir -p "$OUT_DIR"
HOST_FILE="$OUT_DIR/console-${STAMP}.db"
compose cp "ops-console:${CONTAINER_PATH}" "$HOST_FILE"
chmod 600 "$HOST_FILE" 2>/dev/null || true

[ -s "$HOST_FILE" ] || die "备份文件为空或复制失败: $HOST_FILE"

SIZE="$(wc -c < "$HOST_FILE" | tr -d ' ')"
printf '==> 备份完成: %s (%s bytes)\n' "$HOST_FILE" "$SIZE"
printf '    恢复: ./scripts/restore.sh --yes %s\n' "$HOST_FILE"
