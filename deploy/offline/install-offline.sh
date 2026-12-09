#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# SQL 核验运维台 — ARM64 离线 Docker 安装脚本
#
# 用法（在目标 ARM64 离线服务器上解压 offline bundle 后执行）:
#   ./install-offline.sh            # 校验 + 导入镜像 + 生成 deploy/.env
#   ./install-offline.sh --demo     # 校验 + 导入镜像 + 立即启动 Demo 模式
# ---------------------------------------------------------------------------
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${ROOT_DIR}"

START_DEMO=0
for arg in "$@"; do
  case "${arg}" in
    --demo) START_DEMO=1 ;;
    -h|--help)
      echo "用法: $0 [--demo]"
      echo "  默认: 校验 SHA256、导入 ARM64 Docker 镜像、准备 deploy/.env 并打印启动命令"
      echo "  --demo: 导入后立即以 Demo 模式启动容器 (http://127.0.0.1:8080)"
      exit 0
      ;;
    *)
      echo "未知参数: ${arg}" >&2
      exit 1
      ;;
  esac
done

ARCH="$(uname -m)"
if [ "${ARCH}" != "aarch64" ] && [ "${ARCH}" != "arm64" ]; then
  echo "[警告] 当前主机架构为 ${ARCH}，此离线包面向 linux/arm64 (aarch64)。" >&2
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "[错误] 未检测到 docker，请先安装 Docker Engine (24+)。" >&2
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
  else
    echo "[警告] 未找到 sha256sum/shasum，跳过校验。" >&2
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

# 同时打上 sqlfluff-ops-console:local 标签，方便默认 docker-compose.yml 直接使用
docker tag "${LOADED_IMAGE}" sqlfluff-ops-console:local

ACTUAL_PLATFORM="$(docker image inspect "${LOADED_IMAGE}" --format '{{.Os}}/{{.Architecture}}')"
echo "==> 镜像已就绪: ${LOADED_IMAGE} (同时标记为 sqlfluff-ops-console:local, 平台: ${ACTUAL_PLATFORM})"

if [ ! -f deploy/.env ] && [ -f deploy/.env.example ]; then
  cp deploy/.env.example deploy/.env
  chmod 600 deploy/.env
  if grep -q '^OPS_IMAGE=' deploy/.env 2>/dev/null; then
    sed -i.bak "s|^OPS_IMAGE=.*|OPS_IMAGE=${LOADED_IMAGE}|" deploy/.env && rm -f deploy/.env.bak
  else
    printf '\n# 离线导入的 ARM64 镜像标签\nOPS_IMAGE=%s\n' "${LOADED_IMAGE}" >> deploy/.env
  fi
  echo "==> 已生成配置文件 deploy/.env (权限 600)，请按需填写只读 MySQL 连接串与管理员密码。"
fi

if [ "${START_DEMO}" = "1" ]; then
  echo "==> 启动 Demo 演示模式 (无需 MySQL)..."
  OPS_IMAGE="${LOADED_IMAGE}" docker compose \
    -f deploy/docker-compose.yml \
    -f deploy/docker-compose.demo.yml \
    up -d --no-build
  echo ""
  echo "Demo 模式已启动: http://127.0.0.1:8080"
  echo "演示账号: admin / demo-admin-123"
  echo "查看状态: docker compose -f deploy/docker-compose.yml ps"
  exit 0
fi

cat <<EOF

===================================================================
离线镜像导入完成！下一步：

1. 编辑生产配置（填写 MySQL 只读账号与首次登录管理员密码）：
   vi deploy/.env

2. 离线启动服务（不联网构建/拉取）：
   OPS_IMAGE=${LOADED_IMAGE} docker compose -f deploy/docker-compose.yml up -d --no-build

3. 如需先体验 Demo 模式（内置 14 天仿真数据，无需 MySQL）：
   ./install-offline.sh --demo

4. 健康检查：
   curl -fsS http://127.0.0.1:8080/ops-api/v1/healthz
===================================================================
EOF
