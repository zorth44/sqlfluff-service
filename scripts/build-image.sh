#!/usr/bin/env bash
# ===========================================================================
# 多架构镜像构建 / Multi-arch image build (linux/amd64 + linux/arm64)
#
# 常用 / Examples:
#   ./scripts/build-image.sh --arm64 --load
#   ./scripts/build-image.sh --multiarch --push --image registry.intra/team/ops-console:1.0.0
#   ./scripts/build-image.sh --offline --arm64 --load
#
# 说明:
# - 默认构建本机架构并 --load 到本地 Docker。
# - 多架构镜像无法 --load 到传统 Docker 存储，必须 --push 到镜像仓库。
# - `--offline` 使用 runtime-prebuilt 目标（需要 frontend/dist 与 wheelhouse）。
# ===========================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

IMAGE="${OPS_IMAGE:-sqlfluff-ops-console:local}"
ARM=0
AMD=0
MULTI=0
LOAD=0
PUSH=0
NO_CACHE=0
OFFLINE=0
TARGET=""
EXTRA=()

usage() {
    cat <<'EOF'
用法 / Usage: scripts/build-image.sh [options] [-- extra buildx args]

  --arm64             构建 linux/arm64
  --amd64             构建 linux/amd64
  --multiarch         构建 linux/amd64,linux/arm64（需配合 --push）
  --load              加载到本地 Docker（单架构）
  --push              推送到镜像仓库（多架构必需）
  --image, -t IMAGE   镜像名（默认 $OPS_IMAGE 或 sqlfluff-ops-console:local）
  --target TARGET     Dockerfile 阶段：runtime（默认）或 runtime-prebuilt
  --offline           离线构建：PIP_NO_INDEX=1 + runtime-prebuilt
  --no-cache          不使用构建缓存
  -h, --help          显示帮助

环境变量:
  OPS_IMAGE, OPS_BUILD_TARGET, PIP_NO_INDEX, WHEELHOUSE

注意:
  * --multiarch 不能与 --load 同时使用；请使用 --push。
  * 在 amd64 上构建/加载 arm64 需要 QEMU 或 containerd 镜像存储；
    最可靠的方式是在原生 ARM64 主机或 CI 的 arm64 runner 上构建。
EOF
}

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
    case "$1" in
        --arm64) ARM=1; shift ;;
        --amd64) AMD=1; shift ;;
        --multiarch|--multi-arch) MULTI=1; shift ;;
        --load) LOAD=1; shift ;;
        --push) PUSH=1; shift ;;
        --image|--tag|-t)
            [ $# -ge 2 ] || die "$1 需要参数"
            IMAGE="$2"; shift 2 ;;
        --target)
            [ $# -ge 2 ] || die "--target 需要参数"
            TARGET="$2"; shift 2 ;;
        --offline) OFFLINE=1; shift ;;
        --no-cache) NO_CACHE=1; shift ;;
        -h|--help) usage; exit 0 ;;
        --) shift; EXTRA=("$@"); break ;;
        *) die "未知参数 / unknown option: $1（--help 查看帮助）" ;;
    esac
done

[ -n "$IMAGE" ] || die "镜像名不能为空"
command -v docker >/dev/null 2>&1 || die "未安装 docker"
docker buildx version >/dev/null 2>&1 || die "需要 docker buildx（Docker 24+ 默认包含）"
[ -f "$ROOT/deploy/Dockerfile" ] || die "缺少 deploy/Dockerfile"

if [ "$MULTI" -eq 1 ] && { [ "$ARM" -eq 1 ] || [ "$AMD" -eq 1 ]; }; then
    printf 'WARNING: --multiarch 已包含 --arm64/--amd64，忽略单架构标志。\n' >&2
    ARM=0; AMD=0
fi

# --arm64 与 --amd64 同时出现等价于 --multiarch。
if [ "$ARM" -eq 1 ] && [ "$AMD" -eq 1 ]; then
    MULTI=1
    ARM=0; AMD=0
fi

if [ "$MULTI" -eq 1 ]; then
    PLATFORMS="linux/amd64,linux/arm64"
elif [ "$ARM" -eq 1 ] && [ "$AMD" -eq 1 ]; then
    PLATFORMS="linux/amd64,linux/arm64"
elif [ "$ARM" -eq 1 ]; then
    PLATFORMS="linux/arm64"
elif [ "$AMD" -eq 1 ]; then
    PLATFORMS="linux/amd64"
else
    case "$(uname -m)" in
        arm64|aarch64) PLATFORMS="linux/arm64" ;;
        x86_64|amd64)  PLATFORMS="linux/amd64" ;;
        *) die "无法识别本机架构: $(uname -m)；请显式使用 --arm64 或 --amd64" ;;
    esac
fi

if [ "$PUSH" -eq 1 ] && [ "$LOAD" -eq 1 ]; then
    die "--push 与 --load 不能同时使用"
fi

if [ "$MULTI" -eq 1 ] && [ "$LOAD" -eq 1 ]; then
    die "多架构镜像无法 --load（传统 Docker 存储只保存单一平台）。请改用 --push。"
fi

if [ "$MULTI" -eq 1 ] && [ "$PUSH" -eq 0 ]; then
    die "多架构构建需要 --push 到镜像仓库，或分架构执行 --arm64 --load / --amd64 --load。"
fi

# 单架构默认 --load，便于本地运行。
if [ "$MULTI" -eq 0 ] && [ "$PUSH" -eq 0 ] && [ "$LOAD" -eq 0 ]; then
    LOAD=1
fi

if [ "$PUSH" -eq 1 ]; then
    case "$IMAGE" in
        */*) ;;
        *) printf 'WARNING: 镜像名 "%s" 不含仓库路径；--push 前请确认已 docker login。\n' "$IMAGE" >&2 ;;
    esac
fi

# 跨架构 --load 警告（不阻止；containerd image store 支持多平台）。
HOST_PLATFORM="linux/amd64"
case "$(uname -m)" in
    arm64|aarch64) HOST_PLATFORM="linux/arm64" ;;
esac
if [ "$LOAD" -eq 1 ] && [ "$PLATFORMS" != "$HOST_PLATFORM" ]; then
    printf 'WARNING: 正在把 %s 镜像 --load 到 %s Docker。\n' "$PLATFORMS" "$HOST_PLATFORM" >&2
    printf '         传统 Docker 存储可能报 "cannot load"；建议在原生架构主机构建，\n' >&2
    printf '         或启用 containerd image store / 使用 --push。\n' >&2
fi

# ---------------------------------------------------------------------------
# 离线模式 / offline mode
# ---------------------------------------------------------------------------
PIP_NO_INDEX_VALUE="${PIP_NO_INDEX:-0}"
WHEELHOUSE_VALUE="${WHEELHOUSE:-deploy/offline/wheelhouse}"

if [ "$OFFLINE" -eq 1 ]; then
    [ -f "$ROOT/frontend/dist/index.html" ] || die \
        "--offline 需要预构建的 frontend/dist/index.html（runtime-prebuilt 目标）"
    [ -d "$ROOT/$WHEELHOUSE_VALUE" ] || die \
        "--offline 找不到 wheelhouse: $WHEELHOUSE_VALUE（先运行 deploy/offline/build-wheelhouse.sh）"
    if ! find "$ROOT/$WHEELHOUSE_VALUE" -maxdepth 1 -name '*.whl' -print -quit | grep -q .; then
        die "--offline wheelhouse 中没有 .whl: $WHEELHOUSE_VALUE"
    fi
    PIP_NO_INDEX_VALUE=1
    [ -n "$TARGET" ] || TARGET="runtime-prebuilt"
fi

[ -n "$TARGET" ] || TARGET="${OPS_BUILD_TARGET:-runtime}"

BUILD_ARGS=(
    --build-arg "PIP_NO_INDEX=$PIP_NO_INDEX_VALUE"
    --build-arg "WHEELHOUSE=$WHEELHOUSE_VALUE"
)

cmd=(docker buildx build
    --platform "$PLATFORMS"
    --target "$TARGET"
    --file "$ROOT/deploy/Dockerfile"
    --tag "$IMAGE"
    "${BUILD_ARGS[@]}")

[ "$NO_CACHE" -eq 1 ] && cmd+=(--no-cache)
[ "$PUSH" -eq 1 ] && cmd+=(--push)
[ "$LOAD" -eq 1 ] && cmd+=(--load)
[ ${#EXTRA[@]} -gt 0 ] && cmd+=("${EXTRA[@]}")
cmd+=("$ROOT")

printf '==> 镜像 / image:   %s\n' "$IMAGE"
printf '==> 平台 / platform: %s\n' "$PLATFORMS"
printf '==> 阶段 / target:   %s\n' "$TARGET"
printf '==> 离线 / offline:  %s (PIP_NO_INDEX=%s)\n' "$OFFLINE" "$PIP_NO_INDEX_VALUE"
printf '==> 输出 / output:   %s\n' "$([ "$PUSH" -eq 1 ] && echo push || echo load)"

exec "${cmd[@]}"
