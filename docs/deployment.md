# 部署指南（服务容器、模型凭据与环境变量）

> 本文分两部分：§0 是服务容器的部署与发布；§1 起是模型凭据（LLM API Key）的部署。
> 变量总表见 [`docs/config.md`](config.md)，安全边界见 [`docs/security.md`](security.md)。
> 当前鉴权、独立 Worker、数据收敛、显式迁移与非 down 回退操作见 [runbook](runbook.md)；本页命令是部署示例，不是阶段 4 的执行记录。

## 0. 服务容器

### 0.1 默认启动的容器

Compose 文件：`docker/app.compose.yml`。所有端口只绑 `127.0.0.1`。

| 容器 | 端口 | 作用 | 默认是否启动 |
|---|---|---|---|
| `cda-app-v3` | 8001 | 默认 v3 API；产品 `/api/v3/*` 与过渡兼容 `/v2/*` | 是 |
| `cda-app-web` | 8080 | 托管 `web/dist`（单一 SPA），并把 `/v2/*` 与 `/api/v3/*` 同源反代到 v3 | 是 |

存储不在本 compose 里：`docker/storage.compose.yml` 提供 `mysql:3306` 与 `minio:9000`，
业务容器经外部网络 `cda-storage_default` 访问，不依赖宿主端口映射。MySQL/MinIO 数据目录通过
`CDA_STORAGE_DATA_ROOT` 绑定到 WSL ext4 或原生 Linux 本地文件系统，不再是命名卷。

两个关键约束（改动前先读文件头注释）：

1. 仓库按**宿主绝对路径**挂到容器内同一位置（API 内的沙箱把 `-v <repo_root>` 交给宿主 daemon）；
2. 旧独立 API 已停装，其 Docker socket 权限随服务移除；当前 v3 容器不挂 Docker socket，统一 Worker 必须使用单独批准的镜像与权限边界。

### 0.2 存储初始化、启动、停止与重建

**未迁移即启动会失败**：服务启动只读校验迁移标记、DDL checksum、版本与表存在性，不会隐式建表或升级。
首次部署或切换到新 profile 时，先停写并完成以下顺序：

```bash
# 1) 生成本机存储配置；数据根从显式配置/CDA_WSL_HOME/XDG/HOME 推导。
make storage-env
# 2) 启动 MySQL 与 MinIO；此时不应用 schema、不创建桶。
make storage-up
# 3) 只初始化指定 profile：应用平台/Artifact 迁移，再建桶并写硬配额。
make db-init PROFILE=test
# 4) 只读复核后再启动应用。
make schema-verify PROFILE=test
```

生产 main 必须使用迁移专用账号，并显式打开生产 DDL 开关；该开关不用于清空或重置：

```bash
CDA_ALLOW_MAIN_DDL=1 make db-init PROFILE=main
make schema-verify PROFILE=main
```

`PROFILE` 只接受 `main|test|scratch`，未指定时默认 `main`。应用进程的 `CDA_MYSQL_PROFILE` 必须与初始化目标一致；
平台库与 Artifact 索引还必须指向同一实例/schema。checksum 不符时停止启动并核对代码版本，不手改迁移标记、不删表绕过。
MySQL 初始化 SQL 只在空数据目录首次启动时执行；已有目录不会自动补齐 schema/账号，按受控 DBA 流程处理，不删卷、不覆盖历史。

存储容量与资源上限（配置值，尚未实测）：

| 服务 | CPU | 内存上限 / 预留 | PID 上限 | 容量边界 |
|---|---|---|---|---|
| MySQL | 2.0 | 2 GiB / 512 MiB | 256 | `max_connections=64`、InnoDB buffer pool 512 MiB |
| MinIO | 1.0 | 1 GiB / 256 MiB | 256 | main/test/scratch 桶硬配额默认 100/20/20 GiB |
| `minio-init` | 0.5 | 256 MiB / 未设 | 64 | 仅显式初始化时运行，写桶配额 |

`CDA_STORAGE_DATA_ROOT` 必须是绝对路径；Windows 上使用 WSL UNC 路径，WSL/Linux 下拒绝 `/mnt/*` drvfs。
Compose 将其绑定到 `${CDA_STORAGE_DATA_ROOT}/mysql` 与 `${CDA_STORAGE_DATA_ROOT}/minio`，仓库不写死个人路径。
初始化 SQL 只含占位密码，真实口令由容器环境变量注入；MySQL root 口令不进入应用配置。

存储与账号就绪后启动应用。产品 Compose 必须提供 `CDA_WEB_PUBLIC_ORIGIN`（可信 HTTPS origin）、`CDA_WEB_TLS_DIR`（仓库外，含 `fullchain.pem`、`privkey.pem`）、`CDA_DEPLOY_ENV_FILE`（仓库外运行凭据）与 `CDA_DEPLOY_CONFIG_DIR`（仓库外审批文件和私有 CA）。边缘直接终止 TLS、校验 Host、重建转发头，并限制请求大小和写入频率。若另有外层反向代理，使用可信 TLS 回源并保留批准的 Host，不把明文 8080/8001 暴露给员工。

```bash
export CDA_HOST_REPO="$(pwd)"   # 在仓库根执行；必须是宿主看到同一个路径

# 启动（首次或改了 Dockerfile/依赖后加 --build）
docker compose -f docker/app.compose.yml up -d --build

# 只重建镜像、不立刻替换容器
docker compose -f docker/app.compose.yml build v3 web

# 状态与日志
docker compose -f docker/app.compose.yml ps
docker compose -f docker/app.compose.yml logs -f --tail=100 v3

# 停止（不删数据目录/卷，不动存储容器）
docker compose -f docker/app.compose.yml down
```

MinIO 不可用不会阻止服务启动；列表/摘要只读 MySQL 状态列与 `counts_text`，详情/导出/Canvas 返回 HTTP 503。
MySQL 不可达或 schema 未迁移仍会导致启动失败。健康检查：

```bash
curl -fsS http://127.0.0.1:8001/api/v3/health | head -c 400
# 通过可信公共证书验证浏览器同源入口；私有 CA 使用 --cacert 指定受信 CA。
curl -fsS -o /dev/null -w '%{http_code}\n' "$CDA_WEB_PUBLIC_ORIGIN/"
curl -fsS "$CDA_WEB_PUBLIC_ORIGIN/config.json"
curl -fsS "$CDA_WEB_PUBLIC_ORIGIN/api/v3/health"
```

产品入口固定返回 `/v2` HTTP 410，不转发独立旧 API；仅 `/api/v3` 反代到 v3。文档、内部桥接和恢复管理路径不会从员工入口暴露。

### BYOK 上线顺序

1. 使用独立迁移账号对获准数据库运行平台追加迁移，复核 `enterprise_model_connections_01`；运行账号无 DDL。先备份数据库，另行加密保管主密钥，确认恢复流程。服务启动只校验，不执行 DDL。
2. 按[模型目录格式](config.md#企业-web部署批准目录)准备批准目标与项目策略。配置路径按容器内 `/run/cda-config` 给出。外部模型、私有 CA、项目授权分别复核；后台 Debug 只沿原始委托执行。
3. 先运行 `python -m app.settings.providers --profile test migrate-personal` 查看聚合 dry-run，再在同一获准测试库显式追加 `--apply`。迁移不删除旧资料、不自动设个人默认，导入项必须重新测试。公司旧凭据可用 `adopt-organization` 同地址同模型重封，也可在管理页为批准目标重新提交；环境凭据仅能显式导入（受管 `import` 必须指定 `--target-id`）。
4. 先验证受控用户、授权和模型测试，再启用 `CDA_BYOK_ENABLED=1`。如果需要回滚，关闭个人开关或撤销目标/项目许可；不恢复环境密钥回退，也不清空持久连接。

### 0.3 默认 v3 服务与鉴权

v3 是 Compose 的默认主服务，不再需要 `enterprise` profile：

```bash
docker compose -f docker/app.compose.yml up -d --no-build --pull never v3 web
```

前置条件：

- 默认 `CDA_AUTH_MODE=oidc`：外置配置提供 issuer / client id / redirect URI；机密客户端另需 client secret，公开客户端可不设。缺失时拒绝启动，不自动降级；
- Compose 只用于 `local` 或 `oidc` 正式身份；`none`、`local_token` 只允许回环监听，应按 runbook 宿主启动；
- 已对同一 `CDA_MYSQL_PROFILE` 执行 `make db-init` 和 `make schema-verify`；服务启动不再隐式建表；
- MySQL 可达且平台库/Artifact 索引同实例同 schema（同一 `cda-storage_default` 网络）；MinIO 配置完整，但不可用时仅详情/导出/Canvas 返回 503，列表/摘要仍可用。

8080 的 `/api/v3/*` 反代到 `http://v3:8001`；`/v2` 与 `/v2/*` 已在同源入口退役，固定返回 **410 `V2_API_RETIRED`**，不再反代，也不回退成页面。`/api/v3` 未配置上游时返回 JSON 503，上游不可达时返回 JSON 502。
前端启动时探测 `GET /api/v3/health`，只有 **200** 才显示企业入口。旧独立 v2 API 已停装；其执行源码（`app/api/v2` 6 个文件、`app/workflow/v2` 18 个文件）**仍在 HEAD 中、并未删除**（2026-12-13 实测，`git log --all --diff-filter=D` 查不到删除提交；见 `BLOCKERS.md`「阶段 4b 记录更正（2026-12-12）」）；v3 进程内部仍保留显式 Scope 的 `/v2/runs*` 兼容路由（仅在配置统一 scratch 镜像时装配，仅供内部/已知消费者直连 8001），任何经同源入口的 `/v2` 请求都是 410。

### 0.4 环境变量（部署相关）

| 变量 | 默认值 | 含义 |
|---|---|---|
| `CDA_HOST_REPO` | 无（必填） | 仓库的宿主绝对路径，容器内挂到同一路径 |
| `CDA_V3_UPSTREAM` | 产品 Compose 固定 `http://v3:8001` | 独立回环开发可覆盖；未配置时返回 JSON 503 |
| `CDA_API_BASE_URL` | 产品固定同源 | 仅回环开发可覆盖，产品不把凭据发向不同源 |
| `CDA_WEB_PUBLIC_ORIGIN` / `CDA_WEB_TLS_DIR` | 必填 | 产品批准的 HTTPS origin 和仓库外 TLS 目录 |
| `CDA_DEPLOY_ENV_FILE` / `CDA_DEPLOY_CONFIG_DIR` | 必填 | 仓库外运行凭据与模型审批目录；迁移账号和备份解密材料不得放入运行容器 |
| `CDA_PLATFORM_MODE` | `enterprise`（compose 内） | 企业服务模式 |
| `CDA_PLATFORM_LEGACY_API` | `0` | 正式入口设 1 拒绝启动；尚无同一授权链的旧入口适配器 |
| `CDA_PLATFORM_ALLOW_PRIVATE_BREAK_GLASS` | 关闭 | 仅限应急的私有地址登录旁路，默认关闭 |
| `CDA_SESSION_TTL_S` | `28800` | 会话秒数，范围 300–86400 |
| `CDA_AUTH_MODE` | `oidc` | oidc / local_token / none；默认部署没有独立 `/v2` 服务；同源入口的 `/v2` 已退役并固定返回 410 |
| `CDA_V3_HOST` / `CDA_V3_PORT` | `127.0.0.1` / `8080`（CLI） | Compose 显式 8001；宿主启动应指定 `--port 8001` |
| `CDA_MYSQL_PROFILE` | `main` | 应用与迁移命令选择 `main` / `test` / `scratch` |
| `CDA_MYSQL_<PROFILE>_HOST` / `PORT` / `USER` / `PASSWORD` / `DATABASE` | host 在 compose 内为 `mysql`，其余来自外置配置 | 三 profile 独立连接；只有 main 回退旧 `CDA_MYSQL_*` |
| `CDA_MYSQL_<PROFILE>_MIGRATION_USER` / `PASSWORD` | 无 | 显式迁移账号；main 运行账号无 DDL |
| `CDA_MINIO_ENDPOINT` / `CDA_MINIO_SECURE` | `minio:9000` / `0`（compose 内） | 覆盖 `.env` 里的宿主地址；endpoint 不带 scheme |
| `CDA_MINIO_<PROFILE>_BUCKET` | `cda-artifacts-<profile>` | 三 profile 独立桶；运行期不隐式建桶 |
| `CDA_STORAGE_DATA_ROOT` | 由配置推导 | WSL ext4/原生 Linux bind mount 数据根 |
| `CDA_ALLOW_MAIN_DDL` | 未设 = 拒绝 | 仅显式 main 迁移可设 `1`；不开放 reset/force |
| `EDA_ISOLATION` | `docker`（compose 内） | 沙箱隔离方式；未配置时按环境探测 |
| `EDA_DOCKER_IMAGE` | `cda-eda:6.9`（Compose） | 旧仿真镜像；应用无默认，企业 Worker 需含应用依赖的批准镜像（本次验收 cda-app:1.0） |
| `CHIPDESIGN_V2_CORS_ORIGINS` | 空 | 旧独立 API 的兼容变量；默认 Compose 不装配旧 API，仅手动运行旧入口时使用 |
| `CHIPDESIGN_API_TOKEN` | 空 | 旧 v1 `scripts/serve_api.py` 的 Bearer 令牌；不是当前 v3 产品入口 |
| `VITE_API_BASE_URL` | 未使用 | **构建期**变量，阶段 1 起前端改用同源相对路径，不再读该变量 |

### 0.5 运行时配置修改（不重新构建前端）

| 想改什么 | 做法 | 是否需要重新构建 |
|---|---|---|
| 反代目标、数据库/对象存储地址、鉴权令牌、隔离方式 | 改 `.env` 或 compose `environment` 后 `docker compose up -d v3 web`（复用镜像） | 否 |
| 前端静态文件 | `cd web && npm run build` 后重启 `web` 容器（dist 由宿主目录挂入） | 是，仅前端 |
| Python 依赖 | 改 `requirements.lock` → `docker compose build v3 web` | 是 |
| 兼容 API 地址 | 改 `CDA_API_BASE_URL`（空 = 同源）后重启 `web` 容器；值经 `GET /config.json` 下发 | 否 |

> `CDA_API_BASE_URL` 只接受空串、`/` 开头的相对路径或 `http(s)://`；其它值（如 `javascript:`）
> 会让 `scripts/serve_web.py` 启动即失败，不会把非法地址带进浏览器。
> 保持空串即同源部署：页面与接口同一个源，不再需要 CORS 白名单。

### 0.6 发布步骤（本仓库）

```bash
# 1) 确认分支与提交，工作区干净
git status --short && git log --oneline -1

# 2) 先初始化实际 profile 的存储；main 需迁移账号与显式生产开关。
make storage-env
make storage-up
CDA_ALLOW_MAIN_DDL=1 make db-init PROFILE=main
make schema-verify PROFILE=main

# 3) 前端构建：产物会写入提交哈希与构建时间（页脚「关于」可见）
cd web && npm install && npm run build && cd ..

# 4) 镜像与容器
export CDA_HOST_REPO=$(pwd -W 2>/dev/null || pwd)     # Git Bash；PowerShell 用仓库绝对路径
docker compose -f docker/app.compose.yml build v3 web
docker compose -f docker/app.compose.yml up -d

# 5) 冒烟
curl -fsS http://127.0.0.1:8001/api/v3/health >/dev/null && echo v3-ok
curl -fsS -o /dev/null -w 'web %{http_code}\n' "$CDA_WEB_PUBLIC_ORIGIN/"
```

发布后在 `PROGRESS.md` 记录「已构建/未构建、构建时间、对应提交哈希」。

### 0.7 本机开发验证环境标准（唯一推荐组合）

本机只保留**一套**用于开发与测试验证的环境；本文 §0.1 的 compose 两个服务用于发布验证，不是在每台开发机常驻的。
默认常驻的只有存储层与 EDA 镜像，应用进程直接跑源码。

| 层 | 标准态 | 不是标准态（应当清理） |
|---|---|---|
| 存储容器 | `cda-storage-mysql`、`cda-storage-minio`（`docker/storage.compose.yml`），`make storage-up` 起、`make storage-down` 停 | 一次性探针容器（`*-a1-f1`、`*-probe`）、手工 `docker run` 起的临时库 |
| 应用 | 源码进程：`python -m app.api.v3.serve --host 127.0.0.1 --port 8001` + `npm --prefix web run dev` | 把 `cda-app:1.0` 当日常开发入口；该镜像只用于发布验证，改代码后必须重建才有效 |
| EDA 镜像 | **仅** `cda-eda:6.9`（与 `docker/app.compose.yml` 和 Makefile 的 `EDA_DOCKER_IMAGE` 一致） | 同时存在 `cda-eda:6.5/6.8/6.9` 多轨；旧 tag 不做保留，需要回退就重建 |
| MySQL 库 | `cda_main` / `cda_test` / `cda_scratch` 三 profile | 阶段四之前的单库 `chipdesign`（已 dump 后 DROP，不再使用） |
| MinIO 桶 | `cda-artifacts-test`（本机开发只初始化 test；旧单库时代的 `chipdesign-artifacts` 已打包归档到 `backup-20261124T071529Z/` 后用 `mc rb --force` 删除） | `cda-artifacts-main` 不在开发机创建——它是**部署动作**，只能由 `db-init PROFILE=main --allow-production` 在生产就绪后执行 |
| 数据目录 | `${CDA_STORAGE_DATA_ROOT}/mysql` 与 `/minio`（bind mount，WSL ext4） | 旧命名卷 `cda-storage-mysql-data` / `cda-storage-minio-data`（2026-11-24 之前的运行时，现为备份，确认无需回滚后再删） |

本机 profile 约定：`CDA_MYSQL_PROFILE=test`，桶 `cda-artifacts-test`。**main 只做只读校验**
（`make schema-verify PROFILE=main`），不建桶、不写入；因此“main 桶不存在导致详情/导出/Canvas 503”
在开发环境是设计态，不是缺陷——只有部署到主 profile 后才需要建桶。

清理与复核（可重复执行，删除动作只针对具名对象，不用 `prune` 一把梭）：

```bash
# 1) 看现状：容器 / 镜像 / 卷 / 占用
docker ps -a --format '{{.Names}}\t{{.Image}}\t{{.Status}}'
docker images --format '{{.Repository}}:{{.Tag}}\t{{.Size}}'
docker volume ls -q
docker system df

# 2) 删已退出的容器与悬空卷（先核对名字，再逐个删）
docker rm <exited-容器名...>
docker volume rm <悬空卷-id...>

# 3) 镜像只留 4 个：cda-eda:6.9 / mysql:8.4 / bitnamilegacy-minio / cda-app（发布验证需要时）
docker rmi <多余镜像...>

# 4) 复核：应用侧健康与存储目标一致
curl -fsS http://127.0.0.1:8001/api/v3/health | head -c 400
make schema-verify PROFILE=test
```

`llmentor-env_*` 之类的卷属于其他项目，不在本仓库的清理范围内；
`cda-storage-minio` 上还会有一个 `/certs` 匿名卷，它由镜像的 `VOLUME` 声明产生，容器在时不可删。
镜像 tag 不使用可变标签（`latest` / 复用的 `1.0`）：重建时用 git 短哈希或日期 tag，避免“改了代码但容器还是旧二进制”。
`cda-app:1.0` 只作发布验证用途且是修复前构建，开发态一律走源码进程；需要发布前重建时改 tag 并重新验收。

## 1. 开发环境与生产环境的区别

| 维度 | 开发环境（本机） | 生产环境 |
|---|---|---|
| 凭据位置 | WSL `$HOME/.config/chipdesign-agent/env.<来源名>` | 仓库之外：`/etc/chipdesign-agent/` 或 `$HOME/.config/chipdesign-agent/` |
| 是否入库 | 否（不放项目路径） | 否（不经 git 分发） |
| POSIX 权限 | WSL Linux 文件系统：目录 `700` / 文件 `600` | ext4/xfs 上 `600` 生效，必须校验 |
| 是否在沙箱挂载根内 | 否 | 否 |
| 适合谁用 | 本机开发，含 Docker 沙箱 | 服务部署 |

开发和生产均须外置真实凭据：沙箱把仓库根整体只读挂进容器，bind mount 无法排除单个文件。
`config/` 只保留说明，Git 忽略不是凭据保密措施；不要把秘密文件复制或链接回项目路径。

## 2. 生产部署：`scripts/provision_config.sh`

脚本职责：把凭据文件落到指定目录，设置权限，校验关键键存在，**不打印任何值**。

```bash
# 从现成文件部署（推荐：文件本身由 secret manager 生成）
sudo scripts/provision_config.sh \
  --target /etc/chipdesign-agent \
  --from "$HOME/.config/chipdesign-agent/env.qwen"

# 从环境变量生成（适合 CI/CD 从 Vault / K8s Secret 注入了变量）
LLM_MODE=record \
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1 \
LLM_API_KEY=... LLM_MODEL=... LLM_RECORD_DIR=/var/lib/chipdesign-agent/records \
  sudo -E scripts/provision_config.sh --target /etc/chipdesign-agent --from-env
```

行为与退出码：

| 场景 | 结果 |
|---|---|
| 目标已存在且未加 `--force` | 退出 **2**，拒绝覆盖 |
| 缺 `LLM_MODE` / `LLM_API_KEY` / `LLM_MODEL` / `LLM_BASE_URL` | 退出 **3**，不生成半残文件 |
| 源文件不可读 | 退出 **4** |
| `--dry-run` | 只打印 `TARGET` / `KEYS`，不创建目录、不落盘 |
| 成功 | 目录 `700`、文件 `600`，打印 `DEPLOYED` / `PERM` / 写入的键名 |

`LLM_BASE_URL` 为空时会退回 `https://api.openai.com/v1`（国内不可达），所以脚本默认把它当必需项；
确实要用默认端点时显式加 `--allow-default-endpoint`。

## 3. 让服务进程指向它

`app/runtime/env.py` 的 `env_file_path()` 只认环境变量 `CHIPDESIGN_ENV_FILE`：

- 未设置 → 回退仓库根 `.env`（生产不该存在该文件）
- 设为空字符串 → **完全不加载**（测试/CI 隔离用）
- 设置为路径 → 加载该文件；已存在的进程环境变量优先，不被文件覆盖

systemd 示例：

```ini
[Service]
Environment=CHIPDESIGN_ENV_FILE=/etc/chipdesign-agent/.env
Environment=EDA_REQUIRE_DOCKER=1
ExecStart=/opt/chipdesign-agent/.venv/bin/python -m app.api.v3.serve --host 0.0.0.0 --port 8001
User=chipdesign
Group=chipdesign
```

Docker Compose 示例（凭据不进镜像，只挂只读卷）：

```yaml
services:
  cda:
    image: chipdesign-agent:latest
    env_file: []                      # 不要用 env_file 把宿主凭据打进容器环境
    environment:
      CHIPDESIGN_ENV_FILE: /run/secrets/cda.env
    volumes:
      - cda-secrets:/run/secrets:ro
volumes:
  cda-secrets:
```

> 注意：上面是**服务本体**容器。项目自己的 EDA 沙箱（`app/runtime/isolation.py`）会把仓库根
> 只读挂进去，所以 `CHIPDESIGN_ENV_FILE` 指向的路径必须落在仓库之外，否则沙箱内可读。

## 4. 部署后校验（不要跳过）

```bash
# 只做配置探测，不发网络请求；期望 status=OK
python scripts/smoke_llm.py --json

# 需要确认端点与鉴权时，显式允许真实调用
python scripts/smoke_llm.py --json --call --require-live
```

判定标准：

- 启动日志出现 `已从 .env 读取：<键名列表>（值不回显）`，且**没有**任何值被打印；
- `status=OK` 且 `missing=[]`；
- `--call` 退出码 0。返回空正文且 `finish_reason=length` 时先调大 `LLM_MAX_TOKENS`（默认 32768），
  不要误判为鉴权失败；而“连接端点失败/read timeout”属于网络与超时配置（读超时 `LLM_TIMEOUT_S`，默认 120 秒，
  非法值直接 `ConfigurationError`），与 token 预算无关。网关/端点较慢时把它调大（实测 300 秒的必要性见
  `docs/benchmark_e1.md` §8.5），调过之后的结果需在文件名/会话里标明，不与该默认值的结果混比。

## 5. 多来源与录制目录

一个来源一个文件（`env.qianwen` / `env.qwen`），各自独立 `LLM_RECORD_DIR`：

| 变量 | 生产建议 |
|---|---|
| `LLM_RECORD_DIR` | `/var/lib/chipdesign-agent/records/<source>`，持久卷，按来源分目录 |
| 切换来源 | 改 `CHIPDESIGN_ENV_FILE`（或进程内的 `--record-dir`），不要共享录制目录 |

共享录制目录会直接报错：录制文件记录了 `model`，`record` 复用与 `replay` 都做一致性校验。

## 6. 轮换与回滚

```bash
# 轮换：先备份，再覆盖，再重启，最后校验
sudo cp -a /etc/chipdesign-agent/.env /etc/chipdesign-agent/.env.bak.$(date +%Y%m%d)
sudo scripts/provision_config.sh --target /etc/chipdesign-agent --from ./new.env --force
sudo systemctl restart chipdesign-agent
python scripts/smoke_llm.py --json
```

回滚：把 `.env.bak.*` 覆盖回去（脚本同样支持 `--force`），重启并复跑校验。
凭据从未入库，所以回滚不能依赖 git。

## 7. 禁止事项

- **不要**把凭据写进镜像（`COPY .env`）、提交进 git、或打印到日志/工单；
- **不要**用 `config/` 或项目内其他目录存放任何环境的真实凭据；
- **不要**在目标已存在时直接用 `cp` 覆盖（会丢权限、丢审计）；用脚本或 `--force`；
- **不要**把 `LLM_BASE_URL` 留空还宣称"已配置"——它会静默退回 OpenAI 官方端点。

## 8. 本机现状（2026-11-17）

| 项 | 状态 |
|---|---|
| 开发环境 | 两份完整配置已迁回 `~/.config/chipdesign-agent/`：`env.qianwen`（默认）与 `env.qwen`；逐字节复制校验一致，目录 700 / 文件 600，项目副本移除；`~/.profile` / `~/.bashrc` 仅在变量未设置时导出默认值 |
| 生产部署 | **尚未执行**；本轮只交付脚本与本文档（未在任何服务器上运行过） |
| 已验证边界 | 登录/交互 shell 的默认来源、显式 qwen 路径、显式禁用共 6 项通过；真实 EDA Docker 沙箱看不到外置文件及项目旧路径；证据 `out/p8_evidence.log` |
| 未验证项 | 本次迁移不重新调用在线模型、不复测 API 鉴权；旧 Qwen record/replay 证据见 COMPAT，不等于完整工作流验证 |
