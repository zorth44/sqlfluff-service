#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# SQL 核验运维台 — ARM64 离线 Docker 安装脚本（不依赖 docker compose）
#
# 用法:
#   sudo ./install-offline.sh          # 校验 + 导入镜像 + 自动启动服务
#   sudo ./install-offline.sh --load   # 仅校验并导入镜像，不自动启动
#   sudo ./install-offline.sh --demo   # 校验 + 导入镜像 + 启动 Demo 模式
# ---------------------------------------------------------------------------
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${ROOT_DIR}"

MODE="start"
for arg in "$@"; do
  case "${arg}" in
    --demo) MODE="demo" ;;
    --load|--no-start) MODE="load" ;;
    -h|--help)
      echo "用法: $0 [--demo | --load]"
      echo "  默认:   校验 SHA256、导入 ARM64 镜像并直接启动运维台（无需 docker compose）"
      echo "  --demo: 导入后直接启动内置 14 天仿真数据的 Demo 模式"
      echo "  --load: 仅校验并导入镜像，稍后手动运行 ./start-ops.sh"
      exit 0
      ;;
    *) echo "未知参数: ${arg}" >&2; exit 1 ;;
  esac
done

ARCH="$(uname -m)"
if [ "${ARCH}" != "aarch64" ] && [ "${ARCH}" != "arm64" ]; then
  echo "[警告] 当前主机架构为 ${ARCH}，此离线包面向 linux/arm64 (aarch64)。" >&2
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "[错误] 未检测到 docker，请先安装 Docker Engine。" >&2
  exit 1
fi

if ! docker info >/dev/null 2>&1; then
  echo "[错误] 当前用户无权访问 /var/run/docker.sock。请改用:" >&2
  echo "  sudo ./install-offline.sh" >&2
  exit 1
fi

IMAGE_TAR="$(ls -1 sqlfluff-ops-console-*-linux-arm64.tar.gz 2>/dev/null | head -n 1 || true)"
if [ -z "${IMAGE_TAR}" ]; then
  echo "[错误] 当前目录未找到 sqlfluff-ops-console-*-linux-arm64.tar.gz" >&2
  exit 1
fi

if [ -f SHA256SUMS ]; then
  echo "==> 校验 SHA256..."
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum -c SHA256SUMS
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 -c SHA256SUMS
  fi
fi

echo "==> 导入离线 Docker 镜像: ${IMAGE_TAR}"
LOAD_OUT="$(docker load -i "${IMAGE_TAR}")"
echo "${LOAD_OUT}"

LOADED_IMAGE="$(echo "${LOAD_OUT}" | awk '/Loaded image:/ {print $3}' | head -n 1)"
if [ -z "${LOADED_IMAGE}" ]; then
  echo "[错误] 无法解析已导入镜像名，请检查 docker load 输出。" >&2
  exit 1
fi

docker tag "${LOADED_IMAGE}" sqlfluff-ops-console:local
ACTUAL_PLATFORM="$(docker image inspect "${LOADED_IMAGE}" --format '{{.Os}}/{{.Architecture}}')"
echo "==> 镜像已就绪: ${LOADED_IMAGE} (同时标记为 sqlfluff-ops-console:local, 平台: ${ACTUAL_PLATFORM})"

if [ ! -f deploy/.env ] && [ -f deploy/.env.example ]; then
  cp deploy/.env.example deploy/.env
  chmod 600 deploy/.env
  if grep -q '^OPS_IMAGE=' deploy/.env 2>/dev/null; then
    sed -i.bak "s|^OPS_IMAGE=.*|OPS_IMAGE=${LOADED_IMAGE}|" deploy/.env && rm -f deploy/.env.bak
  else
    printf '\nOPS_IMAGE=%s\n' "${LOADED_IMAGE}" >> deploy/.env
  fi
fi

if [ "${MODE}" = "demo" ]; then
  exec env OPS_IMAGE="${LOADED_IMAGE}" "${ROOT_DIR}/start-ops.sh" --demo
elif [ "${MODE}" = "start" ]; then
  exec env OPS_IMAGE="${LOADED_IMAGE}" "${ROOT_DIR}/start-ops.sh"
fi

echo "==> 导入完成！随时执行 sudo ./start-ops.sh 启动服务。"
