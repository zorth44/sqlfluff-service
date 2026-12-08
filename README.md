# SQL 核验运维台

面向 SQLFluff 批处理服务的**只读运维控制台**：一个容器、一个 Uvicorn worker，提供实时队列/Worker/任务视图、失败分诊与重试、规则与完整性分析、SQL 演练场、审计与 RBAC。

- 后端：FastAPI + SQLite（控制台状态）+ MySQL 8（只读源库）
- 前端：React + Vite + Tailwind CSS v4
- 部署：Docker / Docker Compose，支持 `linux/amd64` 与 `linux/arm64`，支持离线 wheelhouse

---

## 1. 零改造保证

本控制台**不修改** SQLFluff 服务、Worker、数据库表结构或部署方式：

| 保证 | 实现 |
|---|---|
| 不写源库 | 使用独立只读账号；每个连接执行 `SET SESSION TRANSACTION READ ONLY`；语句守卫只允许 `SELECT` / `WITH` / `SHOW`；无 DDL/DML |
| 不改源库时区 | 不设置 MySQL `time_zone`，时钟偏差由控制台检测并展示 |
| 不改 SQLFluff 代码/表 | 仅通过既有 HTTP 接口与既有表读取数据 |
| 控制台状态独立 | 用户、会话、审计、T1/T2 读模型保存在 `/data` 下的 SQLite，不进入业务库 |
| 变更可控 | 取消/重试等写操作必须由 operator/admin 显式触发，逐条审计；`OPS_MUTATIONS_ENABLED=false` 可全局熔断 |
| 脱敏 | viewer 的 `sql_line`、`support` 等字段由服务端置空并标记 `masked` |
| 降级可用 | 源库或上游不可用时控制台仍可启动，返回 T1/T2 缓存并显示降级横幅，不返回 500 |
| 内网/离线 | 运行期不访问互联网；演示模式只写自己的 SQLite 演示库 |

---

## 2. 架构

```text
浏览器 ──HTTPS──> nginx / ingress ──/ops-api/v1──> FastAPI BFF（1 worker）
                                      └──/─────────> 静态 SPA

FastAPI ├─ poller / health_poller / rollup（进程内 asyncio）
        ├─ 只读 SELECT ───────────────> MySQL 8（SQLFluff 业务库）
        ├─ HTTP（固定端点）───────────> SQLFluff Service /health 等
        └─ 控制台 SQLite ─────────────> /data/console.db（用户/会话/审计/读模型）
```

- **T0**：源库/上游实时查询，客户端 10s 轮询。
- **T1**：poller 每 15s 同步到控制台 SQLite。
- **T2**：rollup 每 5 分钟重算最近 3 天。
- 单容器单 worker 是显式假设；横向扩展需要外部 poller 与 MySQL 控制台库（不在 v1 范围）。

---

## 3. 快速开始：Demo 模式

无需 MySQL、无需配置，首次启动会播种 14 天演示数据（约 840 jobs / 6.7k tasks / 35k violations）。

**要求**：Docker 24+、Docker Compose v2.24+（Apple Silicon / ARM64 原生可用）。首次构建需要访问 PyPI 与 npm；离线环境见 [`deploy/offline/README.md`](deploy/offline/README.md)。

```bash
git clone <repo> && cd sqlfluff-service

./scripts/demo.sh          # 或 make demo
# 构建 + 启动，前台显示日志
```

浏览器打开 **http://localhost:8080**

| 用户名 | 密码 |
|---|---|
| `admin` | `demo-admin-123` |

常用操作：

```bash
./scripts/demo.sh up -d     # 后台启动并等待 healthy
./scripts/demo.sh logs      # 查看日志
./scripts/demo.sh down      # 停止，保留数据卷
./scripts/demo.sh down -v   # 停止并清空演示数据（下次重新播种）
```

> 演示凭据是公开的，**只能用于本地演示**。演示栈仍保留 `read_only`、`cap_drop: ALL`、`no-new-privileges` 等加固。

---

## 4. 生产部署（MySQL 只读）

### 4.1 创建只读 MySQL 账号

在源 MySQL 8 上执行（把主机段和密码替换为真实值）：

```sql
-- 限制来源 IP；不要使用 '%'，除非网络层已严格隔离
CREATE USER 'ops_ro'@'10.20.30.40' IDENTIFIED BY 'REPLACE_WITH_STRONG_PASSWORD';

-- 仅 SELECT；应用使用 SELECT/WITH/SHOW，不需要任何写权限
GRANT SELECT ON `sqlfluff`.* TO 'ops_ro'@'10.20.30.40';

-- 如果查询会读取视图，再按需追加：
-- GRANT SHOW VIEW ON `sqlfluff`.* TO 'ops_ro'@'10.20.30.40';

FLUSH PRIVILEGES;
```

验证：

```bash
mysql -h mysql.intra -u ops_ro -p -e \
  "SELECT 1; SELECT @@transaction_read_only;" sqlfluff
```

> MySQL 8 默认 `caching_sha2_password`。镜像已包含 `cryptography`，PyMySQL 在非 TLS 下也能完成认证；生产仍建议启用 TLS。

### 4.2 配置

```bash
cp deploy/.env.example deploy/.env
chmod 600 deploy/.env
${EDITOR:-vi} deploy/.env
```

最少需要设置：

```dotenv
# 二选一：DSN 优先于 MYSQL_* 分项
SERVICE_DATABASE_URL=mysql+pymysql://ops_ro:CHANGE_ME@mysql.intra:3306/sqlfluff?charset=utf8mb4

# 首次启动管理员（登录后从 .env 删除密码）
OPS_BOOTSTRAP_ADMIN_USER=admin
OPS_BOOTSTRAP_ADMIN_PASSWORD=CHANGE_ME_STRONG_RANDOM

OPS_COOKIE_SECURE=true          # HTTPS 环境
OPS_BIND_ADDR=127.0.0.1         # 仅通过 nginx 暴露
FORWARDED_ALLOW_IPS=172.17.0.1  # 宿主机 nginx 访问容器时的来源地址
```

完整变量说明（MySQL/DSN、认证模式、RBAC、SSRF、轮询、演示）见 [`deploy/.env.example`](deploy/.env.example)。

### 4.3 启动

```bash
docker compose -f deploy/docker-compose.yml up -d --build

docker compose -f deploy/docker-compose.yml ps
curl -fsS http://127.0.0.1:8080/ops-api/v1/healthz
```

首次启动会自动迁移控制台 SQLite、创建管理员。若未设置 `OPS_BOOTSTRAP_ADMIN_*`：

```bash
./scripts/create-admin.sh admin
./scripts/backup.sh            # 立即做一次基线备份
```

### 4.4 反向代理

```bash
cp deploy/nginx/ops-console.conf.sample /etc/nginx/conf.d/ops-console.conf
# 修改 server_name、TLS 证书、上游地址
nginx -t && systemctl reload nginx
```

- 已包含 CSP、`X-Content-Type-Options`、`X-Frame-Options`、Referrer-Policy 等安全头。
- 已包含 WebSocket/SSE 的 `Upgrade`/`Connection` 头与 `proxy_buffering off`。
- 代理认证示例（oauth2-proxy）：样本内注释了 `auth_request`；应用侧需设置 `OPS_AUTH_MODE=proxy`、`OPS_PROXY_TRUSTED_CIDRS`，并确保客户端无法伪造身份头。
- `FORWARDED_ALLOW_IPS` 必须包含 nginx 来源（宿主机 nginx 通常是 Docker 网桥地址，如 `172.17.0.1` 或 `172.16.0.0/12`）。

---

## 5. ARM64 Docker 部署

镜像基于 **Debian bookworm (glibc)**，不是 Alpine：

- Tailwind CSS v4 的 `@tailwindcss/oxide` 与 Rollup 使用预编译原生二进制；musl 下会失败或被迫源码编译。
- 所有 Python 依赖都有 cp312 `manylinux2014_aarch64` / `x86_64` wheel；运行镜像中没有编译器。
- 前端阶段使用 `--platform=$BUILDPLATFORM`，跨架构构建时 Node 不会跑在 QEMU 下。

### 5.1 在 ARM64 主机上原生构建

```bash
docker compose -f deploy/docker-compose.yml build
docker compose -f deploy/docker-compose.yml up -d
docker image inspect sqlfluff-ops-console:local \
  --format '{{.Os}}/{{.Architecture}}'   # linux/arm64
```

### 5.2 多架构构建 / 推送

```bash
# 多架构必须推送到镜像仓库（传统 Docker 存储无法 --load 多平台）
./scripts/build-image.sh --multiarch --push \
  --image registry.intra/team/sqlfluff-ops-console:1.0.0

# 单架构 arm64 本地加载（需原生 ARM64 或 QEMU/containerd store）
./scripts/build-image.sh --arm64 --load

# 强制离线依赖（需先准备 frontend/dist 与 wheelhouse）
./scripts/build-image.sh --offline --arm64 --load
```

发布时建议固定基础镜像 digest（`python:3.12-slim-bookworm@sha256:...`）。

### 5.3 完全离线 / 内网

见 **[`deploy/offline/README.md`](deploy/offline/README.md)**，包含 wheelhouse 生成、校验、基础镜像搬运、`runtime-prebuilt` 构建与故障排查。核心命令：

```bash
# 联网机
./deploy/offline/build-wheelhouse.sh --both
(cd frontend && corepack pnpm install --frozen-lockfile && corepack pnpm build)

# 内网 ARM64
docker buildx build --platform linux/arm64 \
  --target runtime-prebuilt \
  --build-arg PIP_NO_INDEX=1 \
  --build-arg WHEELHOUSE=deploy/offline/wheelhouse \
  -f deploy/Dockerfile -t sqlfluff-ops-console:1.0.0 --load .
```

---

## 6. RBAC 角色

| 权限 | viewer | operator | admin |
|---|:---:|:---:|:---:|
| 核心看板、队列、Worker、任务、失败、规则、完整性（只读） | ✓ | ✓ | ✓ |
| 查看 SQL 文本 / `support` / HTML 导出 / 单任务 lint 结果 | – | ✓ | ✓ |
| 取消任务、重试失败任务、SQL 演练场 | – | ✓ | ✓ |
| 实例、用户、审计、诊断、阈值管理 | – | – | ✓ |

- viewer 的 SQL 文本与 support 由服务端脱敏。
- 认证模式：`local`（默认）、`proxy`（可信代理头）、`none`（仅 `OPS_ALLOW_INSECURE=true`，禁止生产）。
- 所有变更还受 `OPS_MUTATIONS_ENABLED` 总开关约束。

---

## 7. 运维命令

| 命令 | 作用 |
|---|---|
| `./scripts/dev.sh [--demo]` | 本地后端 8080 + 前端 5173 |
| `./scripts/demo.sh` | 构建并启动演示栈 |
| `./scripts/build-image.sh --arm64/--multiarch --load/--push` | 镜像构建 |
| `./scripts/create-admin.sh <user>` | 容器内创建管理员（交互输入密码） |
| `./scripts/backup.sh` | 在线备份控制台 SQLite 到 `./backups/` |
| `./scripts/restore.sh --yes <file>` | 停服、恢复、重启（无 `--yes` 拒绝执行） |
| `./scripts/verify.sh` | 后端 lint/type/unit + parity（如有 MySQL）+ 前端构建 + demo E2E |

`make` 目标：`dev`、`demo`、`demo-down`、`test`、`test-parity`、`e2e`、`lint`、`verify`、`build`、`build-arm64`、`build-multiarch`、`backup`、`restore`、`create-admin`、`clean`。

**备份策略**：控制台 SQLite 是唯一需要备份的状态；源 MySQL 只读无需备份。备份文件含用户/审计数据，权限应为 `600`，建议异地保留并定期恢复演练。

---

## 8. 安全清单

- [ ] 生产使用 HTTPS，`OPS_COOKIE_SECURE=true`；HTTP 仅限隔离内网演示。
- [ ] `OPS_BIND_ADDR=127.0.0.1`，只通过 nginx/ingress 暴露；不要直接开放 8080。
- [ ] MySQL 账号只有 `SELECT`（视图按需 `SHOW VIEW`），来源 IP 限定到控制台主机。
- [ ] `OPS_BOOTSTRAP_ADMIN_PASSWORD` 使用强随机值，首次登录后从 `.env` 删除。
- [ ] proxy 认证模式必须配置 `OPS_PROXY_TRUSTED_CIDRS`，并在 nginx 清空客户端传入的身份头。
- [ ] `FORWARDED_ALLOW_IPS` 只包含真实代理地址，绝不使用 `*` 暴露公网。
- [ ] `OPS_ALLOW_INSECURE=false`；`OPS_AUTH_MODE=none` 永不用于生产。
- [ ] 按需设置 `OPS_TARGET_ALLOWLIST`；公网实例把 `OPS_ALLOW_PRIVATE_TARGETS=false`。
- [ ] `OPS_MUTATIONS_ENABLED` 作为应急熔断开关；审计链定期用 `/audit/verify` 校验。
- [ ] SQLite 数据卷必须位于本地磁盘（禁止 NFS），并纳入备份与容量监控。
- [ ] `.env` 权限 `600`，不提交 Git；镜像发布固定 digest 并做漏洞扫描。
- [ ] nginx 启用样本中的 CSP、HSTS（全站 HTTPS 后）、`X-Frame-Options: DENY`；CSP 的 `script-src 'unsafe-inline'` 仅用于首屏主题脚本，前端改为外置脚本后可移除。

---

## 9. 故障排查

| 现象 | 排查 |
|---|---|
| 登录后立刻 401 / Cookie 不生效 | HTTP 环境下 `OPS_COOKIE_SECURE=true` 会导致浏览器不发送 Cookie；仅演示可设为 `false`。 |
| 写操作 403 `CSRF_INVALID` | 必须同源访问并携带 `ops_csrf` Cookie 与 `X-Ops-CSRF` 头；反向代理不要剥离 Cookie/自定义头。 |
| `healthz` 失败 | `docker compose logs ops-console`；检查 `/data` 权限（uid 10001）、端口、启动异常。 |
| 源库连不上但页面可开 | 预期降级行为；检查 `SERVICE_DATABASE_URL`、账号来源 IP、MySQL TLS/`caching_sha2_password`。 |
| ARM64 上 `exec format error` | 镜像架构不匹配；`docker image inspect` 必须是 `linux/arm64`，不要混用 amd64 镜像。 |
| 前端构建在 Alpine 下失败 | 必须使用 `node:22-bookworm-slim`（glibc），不要改为 Alpine。 |
| 时间显示异常 | 保持 `TZ=UTC`；不要设置 MySQL session 时区，控制台会检测并展示时钟偏差。 |
| 恢复后权限错误 | 数据卷属主需为 `10001:10001`；使用 `scripts/restore.sh` 可避免 `docker cp` 改变属主。 |

---

## 10. 目录

```text
deploy/        Dockerfile、Compose、环境变量样例、nginx、离线 wheelhouse
scripts/       dev/demo/build/create-admin/backup/restore/verify
backend/       FastAPI BFF、poller、源库只读层（其他 Stream 实现）
frontend/      React SPA（其他 Stream 实现）
tests/         单元/API/parity/契约测试
```

更多实现细节见架构规格文档；部署相关入口为 `deploy/` 与 `scripts/`。
