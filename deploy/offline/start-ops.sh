#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# SQL 核验运维台 — 离线一键启动脚本（无需 docker compose！）
#
# 用法:
#   sudo ./start-ops.sh           # 默认内网直连模式（免登录，网页端配数据源与实例）
#   sudo ./start-ops.sh --demo    # 离线 Demo 演示模式（内置 14 天仿真数据）
#   OPS_PORT=9090 sudo -E ./start-ops.sh  # 自定义宿主机端口
# ---------------------------------------------------------------------------
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${ROOT_DIR}"

DEMO_MODE=0
for arg in "$@"; do
  case "${arg}" in
    --demo) DEMO_MODE=1 ;;
    -h|--help)
      echo "用法: $0 [--demo]"
      echo "  默认: 启动运维台（内网免登录，数据源和 sqlfluff-service 实例均在网页端动态配置）"
      echo "  --demo: 启动内置仿真数据演示模式"
      exit 0
      ;;
    *) echo "未知参数: ${arg}" >&2; exit 1 ;;
  esac
done

if ! docker info >/dev/null 2>&1; then
  echo "[错误] 无法连接 Docker 守护进程。请使用 sudo ./start-ops.sh 或将当前用户加入 docker 组。" >&2
  exit 1
fi

PORT="${OPS_PORT:-8080}"
IMAGE="${OPS_IMAGE:-sqlfluff-ops-console:local}"

if ! docker image inspect "${IMAGE}" >/dev/null 2>&1; then
  FOUND_IMAGE="$(docker images --format '{{.Repository}}:{{.Tag}}' | grep '^sqlfluff-ops-console:' | head -n 1 || true)"
  if [ -n "${FOUND_IMAGE}" ]; then
    IMAGE="${FOUND_IMAGE}"
  else
    echo "[错误] 未找到镜像 ${IMAGE}，请先运行: sudo ./install-offline.sh" >&2
    exit 1
  fi
fi

if [ "${DEMO_MODE}" = "1" ]; then
  CONTAINER="sqlfluff-ops-demo"
  VOLUME="sqlfluff-ops-demo-data"
  docker volume create "${VOLUME}" >/dev/null
  docker rm -f "${CONTAINER}" >/dev/null 2>&1 || true

  echo "==> 正在启动 Demo 模式容器 (${CONTAINER}, 镜像 ${IMAGE})..."
  docker run -d \
    --name "${CONTAINER}" \
    --restart unless-stopped \
    -p "0.0.0.0:${PORT}:8080" \
    -e TZ=UTC \
    -e OPS_DEMO_MODE=true \
    -e OPS_DEMO_SEED=true \
    -e OPS_AUTH_MODE=none \
    -e OPS_COOKIE_SECURE=false \
    -e OPS_MUTATIONS_ENABLED=true \
    -e OPS_ALLOW_PRIVATE_TARGETS=true \
    -e OPS_DATA_DIR=/data \
    -e OPS_STATIC_DIR=/app/static \
    -e OPS_PORT=8080 \
    -v "${VOLUME}:/data" \
    "${IMAGE}" >/dev/null
else
  CONTAINER="sqlfluff-ops-console"
  VOLUME="sqlfluff-ops-data"
  docker volume create "${VOLUME}" >/dev/null
  docker rm -f "${CONTAINER}" >/dev/null 2>&1 || true

  ENV_ARGS=()
  if [ -f deploy/.env ]; then
    ENV_ARGS+=(--env-file deploy/.env)
  fi

  echo "==> 正在启动运维台容器 (${CONTAINER}, 镜像 ${IMAGE})..."
  docker run -d \
    --name "${CONTAINER}" \
    --restart unless-stopped \
    -p "0.0.0.0:${PORT}:8080" \
    "${ENV_ARGS[@]}" \
    -e TZ=UTC \
    -e OPS_DATA_DIR=/data \
    -e OPS_STATIC_DIR=/app/static \
    -e OPS_PORT=8080 \
    -v "${VOLUME}:/data" \
    "${IMAGE}" >/dev/null
fi

echo "==> 等待服务就绪..."
for i in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:${PORT}/ops-api/v1/healthz" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

HOST_IP="$(hostname -I 2>/dev/null | awk '{print $1}' || echo '127.0.0.1')"
cat <<EOF

===================================================================
SQL 核验运维台已启动！
访问地址: http://${HOST_IP}:${PORT}   (本机: http://127.0.0.1:${PORT})

- 默认内网免登录直进（如需开启账号登录，在 deploy/.env 设 OPS_AUTH_MODE=local）
- MySQL 数据源与 sqlfluff-service 实例均可在左侧菜单直接可视化配置、测试连接与热切换
- 查看日志: sudo docker logs -f ${CONTAINER}
- 停止服务: sudo ./stop-ops.sh
===================================================================
EOF
