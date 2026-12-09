#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# SQL 核验运维台 — 停止脚本（保留持久化数据卷）
# ---------------------------------------------------------------------------
set -euo pipefail

if ! docker info >/dev/null 2>&1; then
  echo "[错误] 无法连接 Docker 守护进程，请使用 sudo ./stop-ops.sh" >&2
  exit 1
fi

STOPPED=0
for name in sqlfluff-ops-console sqlfluff-ops-demo; do
  if docker ps -a --format '{{.Names}}' | grep -qx "${name}"; then
    docker rm -f "${name}" >/dev/null
    echo "已停止并移除容器: ${name}（持久化卷已保留）"
    STOPPED=1
  fi
done

if [ "${STOPPED}" = "0" ]; then
  echo "当前没有运行中的 sqlfluff-ops-console / sqlfluff-ops-demo 容器。"
fi
