# 离线 / 内网 ARM64 部署指南

本文说明如何在一台**可联网的构建机**上准备全部依赖，然后把镜像构建与运行搬到**完全隔离的内网 ARM64 (linux/arm64)** 主机。适用于无法访问 PyPI、npm registry 和 Docker Hub 的环境。

> 关键点：Python 依赖来自 wheelhouse；前端在联网机构建好 `frontend/dist` 后使用镜像的 `runtime-prebuilt` 阶段，内网构建时不会执行 Node/pnpm，也不会访问 npm。基础镜像通过 `docker save` / `docker load` 搬运。

---

## 0. 前置条件

| 角色 | 要求 |
|---|---|
| 联网构建机 | Linux/macOS、Docker 24+（BuildKit）、Python 3.12 + pip、Node 22 + pnpm 10（仅用于构建前端）、`tar`、`sha256sum`/`shasum` |
| 内网 ARM64 主机 | linux/arm64、Docker 24+（BuildKit）、Docker Compose v2.24+、至少 2 CPU / 2 GB RAM / 5 GB 磁盘 |
| 网络 | 构建机可访问 PyPI、npm registry、Docker Hub；内网机完全离线 |

所有命令均在仓库根目录执行（`sqlfluff-service/`）。

---

## 1. 联网构建机：生成 wheelhouse

`build-wheelhouse.sh` 会为 cp312 严格下载 **manylinux2014_aarch64** 与 **manylinux2014_x86_64** 二进制 wheel（含 abi3 与纯 Python wheel），并生成 `SHA256SUMS`。如果某个依赖只提供更新的 manylinux 标签（如 `manylinux_2_28`），脚本会失败并提示通过环境变量显式追加，而不会静默放宽。

```bash
# 建议显式使用 Python 3.12；脚本也会提示版本不匹配
python3.12 --version

./deploy/offline/build-wheelhouse.sh --both

# 产物：
#   deploy/offline/wheelhouse/*.whl
#   deploy/offline/wheelhouse/requirements.cp312.txt
#   deploy/offline/wheelhouse/SHA256SUMS
```

只准备 ARM64：

```bash
./deploy/offline/build-wheelhouse.sh --arm64
```

> 如果构建机没有 Python 3.12，可改用官方 3.12 容器执行（依赖的环境标记会按 3.12 求值）：
>
> ```bash
> docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp \
>   -v "$PWD:/src" -w /src python:3.12-slim \
>   bash deploy/offline/build-wheelhouse.sh --both
> ```
>
> 建议优先使用 Python 3.12；脚本在其他版本下会给出警告，且 pip 解析环境标记时可能引入多余或缺少的传递依赖。

> 脚本使用 `pip download --only-binary=:all: --python-version 312 --implementation cp --abi cp312 --abi abi3 --abi none --platform manylinux2014_aarch64 ...`。如果某个依赖没有对应 wheel，脚本会直接失败，而不是留下一个到内网才炸的包。**不要**为了“能下载”而移除 `--only-binary=:all:`；运行镜像里没有编译器。
>
> 确实需要更新标签时（例如 bookworm glibc 2.36 可以使用 manylinux_2_28），显式覆盖：
>
> ```bash
> WHEEL_PLATFORMS_ARM64="manylinux2014_aarch64 manylinux_2_28_aarch64" \
> WHEEL_PLATFORMS_AMD64="manylinux2014_x86_64 manylinux_2_28_x86_64" \
>   ./deploy/offline/build-wheelhouse.sh --both
> ```

**校验产物：**

```bash
cd deploy/offline/wheelhouse
sha256sum -c SHA256SUMS          # Linux
shasum -a 256 -c SHA256SUMS      # macOS
```

---

## 2. 联网构建机：构建前端 `frontend/dist`

内网构建使用 `runtime-prebuilt` 目标，因此需要一份与源码一致的前端产物。任选一种：

### 方式 A：本机 Node 22 + pnpm 10

```bash
cd frontend
corepack enable
corepack prepare pnpm@10 --activate
pnpm install --frozen-lockfile
pnpm build
cd ..
test -f frontend/dist/index.html && echo "frontend dist OK"
```

### 方式 B：用官方 Node 镜像构建（本机无需 Node）

```bash
docker run --rm \
  -v "$PWD/frontend:/web" -w /web \
  node:22-bookworm-slim \
  bash -c 'corepack enable && corepack prepare pnpm@10 --activate && pnpm install --frozen-lockfile && pnpm build'

test -f frontend/dist/index.html && echo "frontend dist OK"
```

> 前端产物与 CPU 架构无关。`frontend/dist` 在 `.gitignore` 中，但 `.dockerignore` 刻意保留它，供离线构建使用。

---

## 3. 联网构建机：导出基础镜像

内网主机需要 **linux/arm64** 的 Python 基础镜像。`runtime-prebuilt` 不依赖 Node 镜像。

```bash
docker pull --platform linux/arm64 python:3.12-slim-bookworm

docker save -o python-3.12-slim-bookworm-arm64.tar \
  python:3.12-slim-bookworm

docker image inspect python:3.12-slim-bookworm \
  --format '{{.Os}}/{{.Architecture}}'      # 期望输出 linux/arm64
```

如果内网构建机使用内部 npm 镜像并打算走默认 `runtime` 目标（在容器内构建前端），则还需要导出与**构建机架构**一致的 Node 镜像：

```bash
# 在 ARM64 内网机构建时：
docker pull --platform linux/arm64 node:22-bookworm-slim
docker save -o node-22-bookworm-slim-arm64.tar node:22-bookworm-slim
```

推荐的 `runtime-prebuilt` 路径**不需要** Node 镜像。

此外，Dockerfile 顶部的 `# syntax=docker/dockerfile:1.7` 会让 BuildKit 拉取
`docker/dockerfile:1.7` 前端镜像。完全离线构建前请一并镜像它（使用构建机架构）：

```bash
docker pull --platform linux/arm64 docker/dockerfile:1.7
docker save -o dockerfile-frontend-1.7-arm64.tar docker/dockerfile:1.7
# 内网：docker load -i dockerfile-frontend-1.7-arm64.tar
```

如果内网无法镜像该前端镜像，请使用第 9 节的“联网机构建完整镜像再搬运”方案。

---

## 4. 打包并传输到内网

```bash
# 在仓库根目录生成传输包（示例）
tar -czf ops-console-offline-bundle.tgz \
  --exclude='.git' \
  --exclude='frontend/node_modules' \
  --exclude='backend/.venv' \
  --exclude='deploy/.env' \
  --exclude='.dev-data' \
  --exclude='backups' \
  --exclude='data' \
  .

sha256sum ops-console-offline-bundle.tgz > ops-console-offline-bundle.tgz.sha256
```

传输到内网主机后：

```bash
sha256sum -c ops-console-offline-bundle.tgz.sha256
tar -xzf ops-console-offline-bundle.tgz -C /opt/ops-console
cd /opt/ops-console
```

确认以下内容存在：

```bash
test -f backend/requirements.txt
test -f frontend/dist/index.html
ls deploy/offline/wheelhouse/*.whl | wc -l    # 应大于 0
```

---

## 5. 内网 ARM64 主机：加载基础镜像并校验 wheelhouse

```bash
docker load -i /path/to/python-3.12-slim-bookworm-arm64.tar
docker image inspect python:3.12-slim-bookworm \
  --format '{{.Os}}/{{.Architecture}}'        # 必须是 linux/arm64

cd deploy/offline/wheelhouse
sha256sum -c SHA256SUMS
cd -
```

---

## 6. 内网 ARM64 主机：完全离线构建镜像

```bash
docker buildx build \
  --platform linux/arm64 \
  --target runtime-prebuilt \
  --build-arg PIP_NO_INDEX=1 \
  --build-arg WHEELHOUSE=deploy/offline/wheelhouse \
  -f deploy/Dockerfile \
  -t sqlfluff-ops-console:1.0.0 \
  --load .
```

若环境没有 buildx 子命令，使用经典 BuildKit 入口：

```bash
DOCKER_BUILDKIT=1 docker build \
  --platform linux/arm64 \
  --target runtime-prebuilt \
  --build-arg PIP_NO_INDEX=1 \
  --build-arg WHEELHOUSE=deploy/offline/wheelhouse \
  -f deploy/Dockerfile \
  -t sqlfluff-ops-console:1.0.0 \
  --load .
```

**可选：证明构建不访问网络**（基础镜像已本地加载时）：

```bash
docker buildx build --network=none ...   # 其余参数同上
```

> 为什么能离线：
> - `PIP_NO_INDEX=1` 让 pip 只使用 `--find-links=/wheels`，wheelhouse 以 BuildKit bind mount 注入，不进入最终镜像层。
> - `runtime-prebuilt` 目标不依赖 `web` 阶段，BuildKit 会直接裁剪掉 Node/pnpm 下载与构建。
> - Dockerfile 只在基础镜像缺少 CA 证书时才执行 `apt-get`；官方 `python:3.12-slim-bookworm` 已内置证书。

确认镜像架构：

```bash
docker image inspect sqlfluff-ops-console:1.0.0 \
  --format '{{.Os}}/{{.Architecture}}'      # linux/arm64
```

---

## 7. 配置并启动

```bash
cp deploy/.env.example deploy/.env
chmod 600 deploy/.env
vi deploy/.env
```

至少确认：

```dotenv
OPS_IMAGE=sqlfluff-ops-console:1.0.0
OPS_PORT=8080
OPS_BIND_ADDR=127.0.0.1
OPS_COOKIE_SECURE=true
OPS_AUTH_MODE=local
# 宿主机 nginx 反代时填写其来源地址（常见为 Docker 网桥 172.17.0.1）
FORWARDED_ALLOW_IPS=172.17.0.1

# 生产源库使用只读账号；二选一：
SERVICE_DATABASE_URL=mysql+pymysql://ops_ro:CHANGE_ME@mysql.intra:3306/sqlfluff?charset=utf8mb4
# 或
# MYSQL_DATABASE_HOST=mysql.intra
# MYSQL_DATABASE_PORT=3306
# MYSQL_DATABASE_USERNAME=ops_ro
# MYSQL_DATABASE_PASSWORD=CHANGE_ME
# MYSQL_DATABASE_NAME=sqlfluff

# 首次启动管理员（登录后从 .env 删除密码）
OPS_BOOTSTRAP_ADMIN_USER=admin
OPS_BOOTSTRAP_ADMIN_PASSWORD=CHANGE_ME_STRONG_RANDOM
```

启动时**不要加 `--build`**，否则 Compose 会尝试走默认 `runtime` 阶段（需要 Node 网络）：

```bash
docker compose -f deploy/docker-compose.yml up -d --no-build

docker compose -f deploy/docker-compose.yml ps
curl -fsS http://127.0.0.1:8080/ops-api/v1/healthz
```

首次启动会自动迁移控制台 SQLite 并创建管理员。数据位于命名卷 `sqlfluff-ops-console_ops-data`（容器内 `/data`）。

---

## 8. 升级

```bash
# 1) 先备份（应用需运行中）
./scripts/backup.sh

# 2) 在联网机构建新版本并导出
docker save -o ops-console-1.1.0-arm64.tar sqlfluff-ops-console:1.1.0

# 3) 内网加载并切换
docker load -i ops-console-1.1.0-arm64.tar
sed -i 's/^OPS_IMAGE=.*/OPS_IMAGE=sqlfluff-ops-console:1.1.0/' deploy/.env
docker compose -f deploy/docker-compose.yml up -d --no-build

# 4) 验证
curl -fsS http://127.0.0.1:8080/ops-api/v1/healthz
docker compose -f deploy/docker-compose.yml ps
```

保留上一版本镜像 tag，便于回滚；SQLite 数据卷升级前必须备份。

---

## 9. 备选方案：在联网机构建完整镜像再搬运

如果内网主机不方便构建，可直接在联网机构建 ARM64 镜像（使用 QEMU 或原生 ARM64 构建机），然后搬运镜像 tar：

```bash
# 联网构建机（需 buildx + QEMU）
./scripts/build-image.sh --arm64 --push --image registry.example/...   # 或：
docker buildx build --platform linux/arm64 \
  -f deploy/Dockerfile -t sqlfluff-ops-console:1.0.0 --load .
docker save -o ops-console-1.0.0-arm64.tar sqlfluff-ops-console:1.0.0

# 内网
docker load -i ops-console-1.0.0-arm64.tar
```

这条路径不需要 wheelhouse，也不需要内网构建工具链；适合一次性交付。日常 CI 推荐仍保留 wheelhouse 以审计依赖来源。

---

## 10. 故障排查

| 现象 | 原因 / 处理 |
|---|---|
| `No matching distribution found` | 依赖缺少 cp312 manylinux wheel，或 wheelhouse 未包含该架构。重新运行脚本并检查输出；不要移除 `--only-binary=:all:`。 |
| `Could not find a version that satisfies ...` 且 `PIP_NO_INDEX=1` | wheelhouse 不完整或路径错误。确认 `--build-arg WHEELHOUSE=deploy/offline/wheelhouse` 指向包含 `.whl` 的目录。 |
| pip 尝试编译 `cryptography` / 出现 gcc 错误 | wheel 缺失或架构/ABI 不匹配。确认使用 cp312 + `abi3` wheel，且构建平台为 linux/arm64。 |
| 构建时仍访问 npm / 下载 pnpm | 使用了默认 `runtime` 目标。改用 `--target runtime-prebuilt`，并确保 `frontend/dist/index.html` 存在。 |
| `exec format error` | 加载了错误架构的镜像/基础镜像。`docker image inspect ... --format '{{.Os}}/{{.Architecture}}'` 必须是 `linux/arm64`。 |
| `Permission denied` 写 `/data` | 数据卷属主不是 uid 10001。新建卷通常会从镜像继承；沿用旧卷时可临时修复：`docker run --rm -v sqlfluff-ops-console_ops-data:/data alpine chown -R 10001:10001 /data`。 |
| healthcheck 一直 unhealthy | `docker compose logs ops-console`；检查 `/data` 权限、端口、MySQL 连通性、`requirements` 安装日志。源库不可用时应显示降级而非崩溃。 |
| `SHA256SUMS` 校验失败 | 传输损坏；重新传输，勿使用损坏的 wheel。 |

---

## 11. 离线安全清单

- [ ] 传输包与 wheelhouse 均通过 SHA256 校验。
- [ ] 基础镜像在联网机完成漏洞扫描，内网只加载已扫描的 tar。
- [ ] 生产 `.env` 权限 `600`，不包含演示凭据。
- [ ] MySQL 账号仅有 `SELECT`（如使用视图再加 `SHOW VIEW`），来源 IP 限制到控制台主机。
- [ ] 镜像以 `--load` 或内部仓库分发；上线前记录 image digest。
- [ ] 备份文件保存在内网独立介质，定期做恢复演练。
