#!/usr/bin/env bash
# ===========================================================================
# SQL 核验运维台 / SQLFluff Ops Console — offline wheelhouse builder
#
# 在可联网的构建机上执行，为内网 ARM64 / x86_64 目标下载 cp312 二进制 wheel。
# Run on an internet-connected host; produces a flat wheelhouse usable by:
#
#   docker buildx build --platform linux/arm64 \
#     --target runtime-prebuilt \
#     --build-arg PIP_NO_INDEX=1 \
#     --build-arg WHEELHOUSE=deploy/offline/wheelhouse \
#     -f deploy/Dockerfile -t sqlfluff-ops-console:offline --load .
#
# 说明 / Notes:
# - 只下载 wheel（--only-binary=:all:），不会在目标机编译 cryptography 等包。
# - cp312 + abi3 + none，兼容普通 cp312 wheel、abi3 wheel 和纯 Python wheel。
# - 默认严格使用 manylinux2014_aarch64 / manylinux2014_x86_64（bookworm 兼容）。
#   如果某个依赖只有更新的 manylinux 标签，可通过环境变量追加：
#     WHEEL_PLATFORMS_ARM64="manylinux2014_aarch64 manylinux_2_28_aarch64"
#     WHEEL_PLATFORMS_AMD64="manylinux2014_x86_64 manylinux_2_28_x86_64"
# - 建议用 Python 3.12 运行本脚本，避免环境标记 (markers) 按旧版本求值。
# ===========================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

PYTHON_BIN="${PYTHON:-python3}"
REQUIREMENTS="${REQUIREMENTS_FILE:-$ROOT/backend/requirements.txt}"
OUT="${WHEELHOUSE_DIR:-$ROOT/deploy/offline/wheelhouse}"
CLEAN=0
TARGETS=()

usage() {
    cat <<'EOF'
用法 / Usage: build-wheelhouse.sh [options]

Options:
  --arm64                只下载 aarch64 wheel
  --amd64                只下载 x86_64 wheel
  --both, --multiarch    同时下载两种架构（默认）
  --out DIR              输出目录（默认 deploy/offline/wheelhouse）
  -r, --requirement FILE 依赖文件（默认 backend/requirements.txt）
  --python PATH          用于 pip download 的 Python（建议 3.12）
  --clean                下载前清空输出目录中的 *.whl
  -h, --help             显示帮助

环境变量:
  PYTHON, REQUIREMENTS_FILE, WHEELHOUSE_DIR
  WHEEL_PLATFORMS_ARM64 / WHEEL_PLATFORMS_AMD64
      覆盖/追加 pip --platform 列表（空格分隔）。默认严格使用
      manylinux2014_aarch64 / manylinux2014_x86_64；若依赖只有
      manylinux_2_28 等更新标签，可显式追加。
EOF
}

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
    case "$1" in
        --arm64) TARGETS+=("arm64"); shift ;;
        --amd64) TARGETS+=("amd64"); shift ;;
        --both|--multiarch) TARGETS=("arm64" "amd64"); shift ;;
        --out|--wheelhouse)
            [ $# -ge 2 ] || die "--out 需要参数"
            OUT="$2"; shift 2 ;;
        -r|--requirement)
            [ $# -ge 2 ] || die "--requirement 需要参数"
            REQUIREMENTS="$2"; shift 2 ;;
        --python)
            [ $# -ge 2 ] || die "--python 需要参数"
            PYTHON_BIN="$2"; shift 2 ;;
        --clean) CLEAN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) die "未知参数 / unknown option: $1（--help 查看帮助）" ;;
    esac
done

[ ${#TARGETS[@]} -gt 0 ] || TARGETS=("arm64" "amd64")

[ -f "$REQUIREMENTS" ] || die "依赖文件不存在: $REQUIREMENTS（需先由后端 Stream 生成并锁定版本）"
[ -x "$PYTHON_BIN" ] || command -v "$PYTHON_BIN" >/dev/null 2>&1 \
    || die "Python 不可执行: $PYTHON_BIN"

"$PYTHON_BIN" -m pip --version >/dev/null 2>&1 \
    || die "$PYTHON_BIN 没有可用的 pip（python -m pip --version 失败）"

PY_VER="$("$PYTHON_BIN" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
if [ "$PY_VER" != "3.12" ]; then
    printf 'WARNING: 当前 Python 为 %s，建议使用 3.12 运行本脚本，\n' "$PY_VER" >&2
    printf '         否则依赖的环境标记 (markers) 可能按错误版本求值。\n' >&2
fi

mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"

if [ "$CLEAN" -eq 1 ]; then
    rm -f "$OUT"/*.whl
fi

platforms_for() {
    case "$1" in
        arm64) printf '%s' "${WHEEL_PLATFORMS_ARM64:-manylinux2014_aarch64}" ;;
        amd64) printf '%s' "${WHEEL_PLATFORMS_AMD64:-manylinux2014_x86_64}" ;;
        *) die "未知架构: $1" ;;
    esac
}

label_for() {
    case "$1" in
        arm64) printf '%s' "linux/arm64" ;;
        amd64) printf '%s' "linux/amd64" ;;
    esac
}

for target in "${TARGETS[@]}"; do
    platforms="$(platforms_for "$target")"
    printf '==> 下载 %s wheel (cp312): %s\n' "$(label_for "$target")" "$platforms"

    tmp="$OUT/.tmp-$target"
    rm -rf "$tmp"
    mkdir -p "$tmp"

    args=(
        download
        --requirement "$REQUIREMENTS"
        --dest "$tmp"
        --only-binary=:all:
        --python-version 312
        --implementation cp
        # 普通 cp312 wheel + abi3 wheel（cryptography 等）+ 纯 Python wheel
        --abi cp312
        --abi abi3
        --abi none
        --timeout 30
        --retries 3
    )
    for platform in $platforms; do
        args+=(--platform "$platform")
    done

    if ! "$PYTHON_BIN" -m pip "${args[@]}"; then
        rm -rf "$tmp"
        die "下载 $(label_for "$target") 依赖失败。请确认所有依赖都有 cp312 manylinux2014 wheel；若依赖只有更新标签（如 manylinux_2_28），通过 WHEEL_PLATFORMS_ARM64/WHEEL_PLATFORMS_AMD64 显式追加。"
    fi

    count="$(find "$tmp" -maxdepth 1 -type f -name '*.whl' | wc -l | tr -d ' ')"
    [ "$count" -gt 0 ] || { rm -rf "$tmp"; die "$(label_for "$target") 未下载到任何 wheel"; }

    # 扁平存放：pip --find-links 不递归子目录；两种架构的纯 Python wheel
    # 文件名相同，覆盖是安全的。
    find "$tmp" -maxdepth 1 -type f -name '*.whl' -exec mv -f {} "$OUT/" \;
    rm -rf "$tmp"
    printf '    已获取 %s 个 wheel\n' "$count"
done

# 记录解析所用的依赖清单，便于审计 / reproducibility。
cp -f "$REQUIREMENTS" "$OUT/requirements.cp312.txt"

total="$(find "$OUT" -maxdepth 1 -type f -name '*.whl' | wc -l | tr -d ' ')"
[ "$total" -gt 0 ] || die "wheelhouse 为空: $OUT"

# SHA256SUMS：跨机传输后先校验 / verify after transfer.
(
    cd "$OUT"
    files="$(find . -maxdepth 1 -type f \( -name '*.whl' -o -name 'requirements.cp312.txt' \) -print | LC_ALL=C sort)"
    if [ -n "$files" ]; then
        while IFS= read -r file; do
            [ -n "$file" ] || continue
            if command -v sha256sum >/dev/null 2>&1; then
                sha256sum "$file"
            else
                shasum -a 256 "$file"
            fi
        done <<EOF
$files
EOF
    fi
) > "$OUT/SHA256SUMS"

printf '\n==> wheelhouse 就绪: %s\n' "$OUT"
printf '    wheel 总数: %s\n' "$total"
for arch in aarch64 x86_64; do
    n="$(find "$OUT" -maxdepth 1 -type f -name "*.whl" -name "*${arch}*" | wc -l | tr -d ' ')"
    printf '    %-8s 专用 wheel: %s\n' "$arch" "$n"
done
printf '    纯 Python / 通用 wheel: %s\n' "$((total - $(find "$OUT" -maxdepth 1 -type f -name '*.whl' -name '*aarch64*' | wc -l) - $(find "$OUT" -maxdepth 1 -type f -name '*.whl' -name '*x86_64*' | wc -l)))"
printf '    校验文件: %s/SHA256SUMS\n' "$OUT"

FIRST_PLATFORM="linux/arm64"
case "${TARGETS[0]}" in
    amd64) FIRST_PLATFORM="linux/amd64" ;;
    arm64) FIRST_PLATFORM="linux/arm64" ;;
esac

cat <<EOF

下一步 / Next:
  1) 内网传输后校验 / verify transfer:
       cd wheelhouse && sha256sum -c SHA256SUMS   # Linux
       cd wheelhouse && shasum -a 256 -c SHA256SUMS  # macOS

  2) 构建 ${FIRST_PLATFORM} 镜像（离线，使用预构建 frontend/dist）:
       docker buildx build --platform ${FIRST_PLATFORM} \\
         --target runtime-prebuilt \\
         --build-arg PIP_NO_INDEX=1 \\
         --build-arg WHEELHOUSE=deploy/offline/wheelhouse \\
         -f deploy/Dockerfile -t sqlfluff-ops-console:offline --load .

  详见 deploy/offline/README.md
EOF
