# 配置变量总表

> 新增变量一律使用 `CDA_` 前缀并登记到这里；历史变量（`CHIPDESIGN_*`、`EDA_*`、`LLM_*`）保持原名。
> 默认值已按当前源码核对；区分应用默认、Compose 注入与尚未实现的规划。操作步骤见 [runbook](runbook.md)，部署布局见 [deployment](deployment.md)。

## 控制台 API（8000）与旧入口

`/v2` 与旧 `/runs` 路由目前并存；v2/v3 运行元数据已收敛到 MySQL `platform_runs`，不再由 `CHIPDESIGN_V2_STATE_DB` 选择状态库。下表明确变量生效入口。

| 变量 | 默认 | 含义 | 来源 |
|---|---|---|---|
| `CHIPDESIGN_API_TOKEN` | 空 | Bearer 令牌；空 = 无鉴权（仅限本机） | `app/api/app.py` |
| `CHIPDESIGN_EXAMPLE_DIR` | `<repo>/examples/fifo` | 仅旧 API 的设计目录 | `app/api/app.py` |
| `CHIPDESIGN_ARTIFACTS_DIR` | `<repo>/artifacts` | API/Worker 的 Artifact 根；当前不是 `CDA_WORK_DIR` | v1/v2/v3 settings |
| `CHIPDESIGN_API_WORKERS` | `1` | 旧 API 并发线程数（1–4），不是企业 Worker | `app/api/app.py` |
| `CHIPDESIGN_API_MAX_PENDING` | `8` | 旧 API 排队上限（1–64） | 同上 |
| `CHIPDESIGN_V2_MAX_PENDING` | `8` | v2 排队上限（1–64） | 同上 |
| `CHIPDESIGN_V2_CORS_ORIGINS` | 空 = 关闭跨域 | 逗号分隔 origin，禁止 `*`；Compose 注入本机 8080，同源无需依赖 | 同上 |

## 前端部署（8080 同源反代）

| 变量 | 默认 | 含义 |
|---|---|---|
| `CDA_V2_UPSTREAM` | 无（compose 内为 `http://api:8000`） | `/v2/*` 反代目标；未配置时返回 JSON 503 `CONSOLE_UNAVAILABLE` |
| `CDA_V3_UPSTREAM` | 无（compose 内为 `http://v3:8001`） | `/api/v3/*` 反代目标；未配置时返回 JSON 503 `V3_UNAVAILABLE` |
| `CDA_API_BASE_URL` | 空 = 同源 | 经 `GET /config.json` 下发的运行时 API 地址；空串/`/` 开头/`http(s)://` 之外的值启动即失败 |

## 企业 API（8001）

| 变量 | 默认 | 含义 |
|---|---|---|
| `CDA_PLATFORM_MODE` | `enterprise` | 目前只接受此值；是否启动服务由 Compose profile 决定 |
| `CDA_PLATFORM_LEGACY_API` | `0` | 必须关闭；设 `1` 时正式入口拒绝启动，尚无统一授权兼容适配器 |
| `CDA_PLATFORM_ALLOW_PRIVATE_BREAK_GLASS` | `0` | 私有来源应急旁路；保持关闭，不能代替正常鉴权 |
| `CDA_SESSION_TTL_S` | `28800` | Cookie 会话秒数，范围 300–86400 |
| `CDA_V3_HOST` / `CDA_V3_PORT` | `127.0.0.1` / `8080` | CLI 默认；Compose 显式 8001。宿主应加 `--port 8001` 避免与 web 冲突 |
| `CDA_AUTH_MODE` | `oidc` | 鉴权入口：`oidc` / `local_token` / `none`（见「阶段 2」） |

## 存储

| 变量 | 默认 | 含义 |
|---|---|---|
| `CDA_STORAGE_BACKEND` | 解析器默认 `local`；v2/v3 生产装配要求 `minio+mysql` | 只接受 `local` / `minio+mysql`；远程配置缺失或 MySQL 不可达时拒绝启动，不静默回退 |
| `CDA_MYSQL_PROFILE` | `main` | 只接受 `main` / `test` / `scratch`；应用、迁移 CLI 与 MinIO 桶按同一 profile 解析 |
| `CDA_MYSQL_<PROFILE>_HOST` / `USER` / `PASSWORD` / `DATABASE` | 无 | `<PROFILE>` 为 `MAIN` / `TEST` / `SCRATCH`；host/user/database 必须同时提供，密码由外置配置注入 |
| `CDA_MYSQL_<PROFILE>_PORT` | `3306` | 对应 profile 的 MySQL 端口，范围 1–65535 |
| `CDA_MYSQL_<PROFILE>_MIGRATION_USER` / `PASSWORD` | 无 | 显式迁移账号；main 必须单独配置，运行账号无 DDL；test/scratch 未配置时沿用各自运行账号 |
| `CDA_MYSQL_HOST` / `PORT` / `USER` / `PASSWORD` / `DATABASE` | 无 | 仅作为 `main` 的兼容回退；`CDA_MYSQL_MAIN_*` 优先，test/scratch 绝不回退 |
| `CDA_MYSQL_TABLE` | `artifacts` | Artifact 元信息索引表；平台表（含 `platform_runs`）名称固定，不保存文件字节 |
| `CDA_MINIO_ENDPOINT` | 无 | 必填 `host:port`，不带 scheme；生成器为回环地址，Compose 覆盖为 `minio:9000` |
| `CDA_MINIO_ACCESS_KEY` / `CDA_MINIO_SECRET_KEY` | 无 | 必须与 endpoint 同时提供；不得提交秘密 |
| `CDA_MINIO_<PROFILE>_BUCKET` | `cda-artifacts-main` / `cda-artifacts-test` / `cda-artifacts-scratch` | 三 profile 独立桶；只有 main 回退旧 `CDA_MINIO_BUCKET`，test/scratch 不回退 |
| `CDA_MINIO_<PROFILE>_QUOTA_GIB` | main `100`；test/scratch `20` | 仅供 Compose `minio-init` 写入桶硬配额；不是应用运行配置 |
| `CDA_MINIO_SECURE` | `0` | TLS；接受 0/1、true/false、yes/no |
| `CDA_MINIO_REGION` | 空 | 可选区域 |
| `CDA_STORAGE_DATA_ROOT` | 由配置推导 | MySQL/MinIO bind mount 数据根；必须是 WSL ext4/原生 Linux 绝对路径，拒绝 `/mnt/*` drvfs |
| `CDA_WSL_HOME` | 无 | Windows 生成配置时可提供 WSL ext4 首页 UNC 路径，用于推导数据根；不写死个人路径 |
| `CDA_ALLOW_MAIN_DDL` | 未设 = 拒绝 | 仅显式 main 迁移可临时设为 `1`，还必须使用迁移专用账号；不开放 reset/force |

MySQL 是运行元数据与 Artifact 索引的权威，MinIO 是报告、RTL、日志、波形和导出包的字节权威，本地目录只是可重建缓存。
`platform_runs` 只存状态、时间、attempt、错误、历史、隔离、计数摘要 `counts_text` 与报告 `ArtifactRef`；列表/摘要只读 MySQL 状态列与 `counts_text`。
报告正文按需从 MinIO 读取并校验 checksum；MinIO 不可用时服务仍可启动，列表/摘要可用，详情/导出/Canvas 返回 `StorageBackendError`（HTTP 503），不回退 SQLite 或本地缓存。
MySQL 不可达或 schema 未迁移会导致启动失败。`local` 模式必须同时清除 MySQL/MinIO 配置，仅供显式注入依赖的纯逻辑单测，不能承载 v2/v3 运行记录。

## 运行时与隔离

| 变量 | 默认 | 含义 |
|---|---|---|
| `EDA_ISOLATION` | 按环境探测 | `docker` / `none`；`none` 必须显式声明 |
| `EDA_REQUIRE_DOCKER` | 关闭 | 设为 `1` 时缺少 Docker 直接失败 |
| `EDA_DOCKER_IMAGE` | 应用无默认 | 必须批准本地镜像；Compose 注入 `cda-eda:6.9`，根 Makefile 为 `cda-eda:6.8`，企业 Worker 要含应用依赖的镜像 |
| `EDA_ALLOW_UNSAFE_NONE` | `0` | 仅显式知情降级；不可信 API 输入默认必须 Docker，Worker 永不降级 |
| `EDA_DOCKER_CPUS` / `EDA_DOCKER_MEMORY` / `EDA_DOCKER_PIDS_LIMIT` | `1.0` / `2g` / `256` | 旧隔离计划的资源设置，非阶段 5 命名档位 |
| `CDA_MIN_FREE_BYTES` | `5368709120` | 磁盘准入保留 5 GiB，不自动清理 |
| `CDA_JOB_ESTIMATE_BYTES` | `268435456` | 每作业磁盘预算 256 MiB，正整数 |
| `CHIPDESIGN_ENV_FILE` | `<repo>/.env` | 凭据文件；设为空串表示完全不加载 |

## 模型

| 变量 | 默认 | 含义 |
|---|---|---|
| `LLM_MODE` | 工厂无默认 | 必须显式 `live` / `record` / `replay`；CI 使用 replay，不是所有入口的隐式默认 |
| `LLM_BASE_URL` | `https://api.openai.com/v1`（传输层） | 部署必须明确批准端点；本次不访问外网 |
| `LLM_API_KEY` / `LLM_MODEL` | 空 | live/record 必需；凭据放仓库外 |
| `LLM_TIMEOUT_S` | `120` | 单次调用超时 |
| `LLM_MAX_TOKENS` | `32768` | 单次生成上限 |
| `LLM_RECORD_DIR` | 工厂无默认 | record/replay 必须提供可用目录；CLI 参数可覆盖，一个来源一个目录 |

## 前端构建期

| 变量 | 默认 | 含义 |
|---|---|---|
| `VITE_API_BASE_URL` | 未使用 | **构建期**变量；阶段 1 起前端走同源相对路径，不再读取 |
| `CDA_BUILD_COMMIT` | `git rev-parse --short HEAD` | 构建写入的提交哈希（页脚「关于」） |
| `CDA_BUILD_TIME` | 构建时刻（UTC） | 构建时间 |

## 阶段推进中新增（按阶段追加）

### 阶段 1：部署与同源反代

| 变量 | 默认 | 含义 |
|---|---|---|
| `CDA_V2_UPSTREAM` | compose 内 `http://api:8000` | 8080 反代控制台 `/v2/*`；未配置 = JSON 503 |
| `CDA_V3_UPSTREAM` | compose 内 `http://v3:8001` | 8080 反代企业 `/api/v3/*`；未配置 = JSON 503 |
| `CDA_API_BASE_URL` | 空 = 同源 | `/config.json` 下发的运行时 API 地址，改后重启 web 容器即可，无需重新构建 |

同时废弃 `VITE_API_BASE_URL`：前端不再读取构建期地址，默认相对路径；`CHIPDESIGN_V2_CORS_ORIGINS`
只在显式跨源直连时才需要。

### 阶段 2：鉴权模式

| 变量 | 默认 | 含义 |
|---|---|---|
| `CDA_AUTH_MODE` | `oidc` | 三种模式共用同一套授权链，只在"身份从哪来"这一步分叉 |
| `CDA_OIDC_ISSUER` / `CDA_OIDC_CLIENT_ID` / `CDA_OIDC_REDIRECT_URI` | 无 | 仅 oidc 必需；固定 issuer，HTTPS（只对代码明确列出的回环允许 HTTP） |
| `CDA_OIDC_CLIENT_SECRET` | 空 | 机密客户端需要；公开客户端允许不设 |
| `CDA_OIDC_TOKEN_AUTH_METHOD` | 有 secret = `client_secret_basic`，否则 `none` | 可显式 `client_secret_basic` / `client_secret_post` / `none`；与 secret 必须一致 |
| `CDA_OIDC_SCOPES` | `openid profile email` | 空格分隔，必须包含 openid |
| `CDA_OIDC_GROUPS_CLAIM` / `CDA_OIDC_DISPLAY_CLAIM` | `groups` / `name` | 组与展示名声明字段 |
| `CDA_OIDC_ROLE_MAP_FILE` | 空 | 显式组→角色映射 JSON 文件，未知组不授予权限 |
| `CDA_OIDC_HTTP_TIMEOUT_S` / `CDA_OIDC_JWKS_TTL_S` | `10` / `600` | HTTP 超时与 JWKS 缓存秒数，各限 1–86400 |
| `CDA_OIDC_CLOCK_SKEW_S` | `60` | ID token 校验时钟容差秒数 |
| `CDA_PLATFORM_BOOTSTRAP_ADMINS` | 空 | 逗号分隔初始化管理员 subject 白名单；仅设置变量不自动执行初始化 |

模式语义：

| 模式 | 身份来源 | 监听地址 | 浏览器控制台 |
|---|---|---|---|
| `oidc`（默认） | 服务令牌 Bearer，或 `cda_session` Cookie 会话 | 任意 | 正常 SSO 登录（与阶段 2 之前一致） |
| `local_token` | `Authorization: Bearer cda_lt_...`（首启一次性令牌，或它换来的服务令牌） | **只允许回环**（`127.0.0.1` / `::1` / `localhost`），否则拒绝启动 | 不提供登录表单，常驻"开发模式"警示 |
| `none` | 隐式本地用户 `user:local`，忽略任何凭据 | 任意（仅建议单机） | 免登录，常驻“认证关闭”警示 |

本地模式启动时幂等创建默认空间（团队 `local` → 项目 `default` → 工作区）：

- `none`：主体 `user:local`，工作区 `local/default/local`；
- `local_token`：主体 `user:local-admin`，工作区 `local/default/dev`（与 `none` 分开，
  避免同一库先后切换模式时所有者冲突）。

`local_token` 首次启动时在终端（stderr）打印一次性管理员令牌，数据库只存 `sha256:` 哈希；
令牌用于换取长期凭据：

```bash
curl -X POST http://127.0.0.1:8001/api/v3/service-tokens \
  -H "Authorization: Bearer cda_lt_..." -H "Content-Type: application/json" \
  -d '{"subject":"service:ci","tenant":"local","project":"default","workspace":"dev","role":"developer"}'
```

拿到 `service` 令牌后用它访问 `/api/v3/*`；一次性令牌重放返回 401。平台表（含
`platform_local_tokens`）不再由服务启动隐式创建；先执行 `make db-init PROFILE=<profile>`，再用
`make schema-verify PROFILE=<profile>` 只读复核。main 需 `CDA_ALLOW_MAIN_DDL=1` 与迁移专用账号。

### 阶段 3：独立 Worker 与原生仿真证据

| 变量 | 默认 | 含义 |
|---|---|---|
| `CDA_JOB_COMMANDS` | 空 = 拒绝提交/启动 Worker | API 与 Worker 共用的部署批准命令表；支持历史 argv 数组及 `{"design":"fifo"}` 仿真定义 |
| `CDA_WORKER_ID` | `worker-<pid>` | Worker 租约身份；同一时刻运行的进程应使用不同 ID |
| `CDA_HOST_ID` | `socket.gethostname()` | 宿主配额与 Worker 注册身份；同一宿主应保持一致 |
| `CDA_HOST_CPUS` | `1` | 声明的 Worker 宿主容量，CLI `--capacity-cpus` 可覆盖，范围 1–8；不是自动硬件探测 |
| `CDA_HOST_MEMORY_MIB` | `2048` | 声明的宿主内存容量，CLI `--capacity-memory-mib` 可覆盖，范围 512–16384 MiB |
| `CDA_JOB_LOG_ROOT` | `<artifacts_root>/execution-logs`（Worker） | API 与 Worker 必须指向同一日志目录；API 未配置时不提供日志读取 |
| `EDA_DOCKER_IMAGE` | Worker 无默认，必须批准 | CLI `--image` 可覆盖；启动只解析本地镜像，不拉取；缺 Docker/镜像直接失败，不降级 none |
| `EDA_DOCKER_DIGEST` | 空 | 可选镜像身份校验；实际解析成功后本进程固定 `image_id`，拒绝标签漂移 |

在 WSL/原生 Linux 仓库根启动（命令示例，不是额外的执行记录）：

```bash
# 两个进程必须使用同一份命令登记和数据库/Artifact 配置。
export CDA_JOB_COMMANDS='{"fifo_sim":{"design":"fifo"}}'
export CDA_AUTH_MODE=none
python -m app.api.v3.serve --host 127.0.0.1 --port 8001
# 另一个终端设置相同环境后启动；--once 领取并执行至多一个作业。
python -m app.scheduling.serve --image cda-app:1.0 --once
# 去掉 --once 持续轮询；--poll-s 默认 5，范围 (0, 60] 秒。
```

- 两个入口都按环境变量优先、其次 `CHIPDESIGN_ENV_FILE` / 仓库 `.env` 加载；配置与凭据不挂进仿真容器。
- `POST /api/v3/workspaces/local/default/local/jobs` 选择 `command="fifo_sim"`、
  `stage="verify"`、`params={}`，必须提供 `Idempotency-Key`，资源请求遵循既有作业 schema。
  `design` 与 `expected_tests` 由服务端注册表固定，客户端不能提供 argv 或覆写期望计数。
- 阶段 3 固定执行登记 golden RTL + visible 测试，不接受设计参数/用户 RTL 覆盖。
  默认固定入口是 `python -m app.tools.eda.job_simulation --design fifo`，内部调用原 `CocotbRunner`。
- 沙箱只读挂 `app/`、`examples/`，仅本次独占 scratch 可写，固定 `--network=none`、只读根文件系统、
  丢弃 capabilities；不挂宿主 Docker socket，不自动删除容器或历史证据。
- 仿真 `results.xml` 和 `execution.json` 归档并核验后写入 `platform_simulation_results`，
  成功落库且容器停止确认才可 PASSED；退出码 0 但没有 XML 仍为 BLOCKED。
- 本次实测镜像为已有 `cda-app:1.0`，身份与真实验收见 `COMPAT.md` §17；
  `cda-eda:6.9` 缺 PyYAML，不能直接用于新的应用模块入口。没有改变旧流程的默认镜像配置，
  没有重建/拉取镜像；其它部署应准备含应用依赖与工具链的批准镜像。

## 部署、测试与内部变量补充（阶段 11 核对）

| 变量 | 默认 / 生效入口 | 含义 |
|---|---|---|
| `CDA_HOST_REPO` | Compose 必填 | 宿主可见仓库绝对路径；WSL 用 Linux 路径，挂载必须一致 |
| `CDA_DOCKER_GID` | Compose `1001` | Docker socket 组号，实际部署需探测 |
| `CDA_DOCKER_CLI` | Compose 的 Docker Desktop WSL CLI 路径 | 只为本机部署示例，其它宿主必须显式覆盖 |
| `CDA_MYSQL_ROOT_PASSWORD` | 生成器随机生成 | 仅存储初始化；不是应用连接密码，不写入仓库根 `.env` |
| `CDA_STORAGE_DATA_ROOT` / `CDA_WSL_HOME` | 生成器推导 | WSL ext4/原生 Linux 数据根及其 Windows UNC 推导来源 |
| `CDA_MINIO_PORT` / `CDA_MINIO_CONSOLE_PORT` | 生成器/Compose `9000` / `9001` | 宿主回环端口映射 |
| `CDA_MINIO_<PROFILE>_QUOTA_GIB` | `100` / `20` / `20` | Compose 初始化桶时写入的硬配额，应用不读取 |
| `CDA_STRICT_CI` | 未设 | `1` 使任何 pytest skip 失败 |
| `CDA_DOCKER_STRESS` / `CDA_STORAGE_IT` | 未设，测试夹具 | `1` 显式收集资源压测 / 真实存储测试，默认 deselected 不算通过 |
| `CDA_DOCKER_STRESS_ALLOW_FOREIGN` | 未设，隔离压测夹具 | 仅明确知晓同 daemon 既有容器风险后设 `1`，改用容器快照比对；不是可跳过隔离的开关，本次未启用 |
| `CDA_SKIP_DOCKER_TESTS` | 未设，测试夹具 | 仅无 Docker 开发机显式跳过隔离；会播报，不算已验证 |
| `CDA_V2_EDA_TRUSTED` | `0` | 仅部署侧可信 EDA 标记；API 请求不能把自己标可信 |
| `CDA_V2_FORMAL_ENVIRONMENT` | 空 | 显式探测生成的形式环境 JSON，缺失记 NOT_INSTALLED |
| `CDA_V2_PDK_CONFIG` | 空 | 服务端 PDK 登记文件；另需 `PDK_ROOT`，后端输出必须 `signoff: false` |
| `CDA_SECRET_*` | 无 | 协议网关按 secret_ref 解引用环境，不是设置中心加密主密钥 |
| `CDA_COVERAGE` / `CDA_TEST_VISIBILITY` / `CDA_RUN_CONFIG` / `CDA_FAILURE_CONTEXT` | 工具内部派生 | 仿真参数/测试选择/运行配置/失败窗口，不作为客户端部署开关 |
| `CDA_PARAM_*` / `CDA_INCLUDE_*` / `CDA_SOURCE_*` | 工具内部派生 | 服务端构造的参数、包含目录、源码列表，不能提供任意命令 |

盘点范围：当前 `app/`、`scripts/`、`docker/*.yml`、`web/src/`、Vite 配置与测试夹具；
只记录变量名称及默认值，不读取或复制本机秘密。历史契约/EDA 变量详见 deployment、contract_v2 与 toolchain-bundle。

## 规划但尚未生效（不是可用配置）

| 规划变量 | 目标阶段 | 当前结论 |
|---|---|---|
| `CDA_ALLOW_LOCAL_BACKENDS` | 7 | 设置中心本地模型例外开关未实现；协议网关仍按已有端点审批规则处理 |

`CDA_WORK_DIR` / `CDA_WORK_RETAIN_HOURS` 与 `CDA_MAX_*` 已在阶段 5 实现，见下节；
不再列为“尚未生效”。

### 阶段 4：数据收敛与显式迁移（已实现，统一验证未运行）

- 运行元数据权威为 MySQL `platform_runs`，报告与产物字节权威为 MinIO；`CHIPDESIGN_V2_STATE_DB` 已退场。
- 不再提供持续双写、outbox、projection head、切新读闸门、cutover/rollback 或 SQLite 导入开关；保留 `RunProjection`、统一查询与授权读取契约。
- schema 只能由显式迁移命令应用；启动只读校验迁移标记、DDL checksum、版本与表存在性，未迁移即失败。
- 统一初始化入口是 `make db-init PROFILE=main|test|scratch`：先应用该 profile 的 schema，再创建对应桶并写硬配额；处理步骤见 [runbook](runbook.md)。
- 旧 SQLite 只读归档为 JSONL + manifest 后下线，不导入、不删除、不改写源库；`make archive-sqlite` 与 `make archive-verify` 是持久化入口。
- `db-reset` / `minio-clear` 在代码层要求 test/scratch 名称守卫，main 一律拒绝且不提供 force。
- 本轮未执行测试、lint、Compose 校验、数据库初始化、桶创建或 SQLite 归档；整体 e2e、恢复演练与真实 MinIO 故障注入均未验证。

### 阶段 5：脱敏、存储与资源档位

| 变量 | 默认 | 含义 |
|---|---|---|
| `CDA_RESOURCE_PROFILE` | `small` | 资源档位：`small`（1c / 2048 MiB / 256 pids / 600s）、`medium`（2 / 4096 / 512 / 1800）、`large`（4 / 8192 / 1024 / 3600）；兼容旧名 `light` / `standard` / `high_memory` |
| `CDA_MAX_CPUS` / `CDA_MAX_MEMORY_MIB` / `CDA_MAX_TIMEOUT_S` | 空 | 管理员全局上限；与档位、代码硬上限（8c / 16384 MiB / 3600s）取最严，实际生效值写入该次运行记录 |
| `EDA_DOCKER_CPUS` / `EDA_DOCKER_MEMORY` / `EDA_DOCKER_PIDS_LIMIT` | 空 | 显式覆盖档位：生效档位记为 `custom`，仍受全局与硬上限约束 |
| `CDA_WORK_DIR` | 空 = `<repo>/scratch` | 受管工作区根；必须是绝对路径，拒绝符号链接/重解析目录 |
| `CDA_WORK_RETAIN_HOURS` | `24` | 配置 `CDA_WORK_DIR` 后受管工作区的保留小时数；非负有限数 |

自动清理只在配置了 `CDA_WORK_DIR` 时生效：触发点是新建工作区（`RunWorkspace.create`），
按 600s 节流，删除范围仅限“受管 owner + 已结束 + 无 `KEEP` + 非符号链接”的直接子目录，
且每项在租约下复核一次；清理失败只记告警，不阻断运行。仓库内 `scratch` 保存历史证据，
仍只允许显式 `clean_scratch`（默认保留 7 天）。

运行记录新增 `platform_runs.environment_json`（可空）：实际生效档位、cpus/memory/pids/timeout、
`clamped_by`、仿真器标识与版本、镜像标签、执行位置；旧记录为空，详情不显示，
不以当前全局常量冒充。字段对照见 [convergence-plan.md](convergence-plan.md)。

### 阶段 7：设置中心密文主密钥（页面已接：/settings）

| 变量 | 默认 | 含义 |
|---|---|---|
| `CDA_SECRET_KEY` | 空 | 设置中心密文主密钥：32 字节 base64 或 64 位十六进制；库里有密文而它缺失时服务启动失败。与协议网关按 `secret_ref` 解引用的 `CDA_SECRET_*` 完全无关 |
| `CDA_SECRET_KEY_NEW` | 空 | 仅密钥轮换命令读取：新主密钥；轮换完成后替换到 `CDA_SECRET_KEY` 并重启服务 |

轮换入口是 `python -m app.settings.rotate --profile main|test|scratch`：main 需显式
`--allow-production`；先验证旧钥可解全部密文，再在单事务内重封存，只输出条数与
`key_id`（短指纹），不打印密钥或明文。缺钥时只报变量名，不回显值。轮换同时覆盖
`platform_settings` 与 `platform_llm_providers` 两张表。

### 阶段 7：模型提供方（数据库优先 `.env`，页面已接：/settings）

| 变量 | 默认 | 含义 |
|---|---|---|
| `CDA_LLM_PROVIDER_TENANT` | `local` | 解析提供方使用的租户；与 `CDA_AUTH_MODE=none` 的隐式本地租户一致 |
| `CDA_LLM_PROVIDER` | 空 = 该租户 `is_default=1` 的启用项 | 显式指定提供方；不存在或停用直接失败，不回落 `.env` |
| `LLM_MAX_CALLS_PER_RUN` | 空 = 不设上限 | 单次运行的模型调用次数上限；管理员设置 `llm.max_calls_per_run` 优先 |
| `LLM_ALLOW_PRIVATE_ENDPOINTS` | `0` | 允许私网模型端点（自建推理）；元数据/链路本地/保留地址永远拒绝 |
| `LLM_ALLOWED_HOSTS` | 空 | 逗号分隔主机白名单（最多 16 项）；为空表示不按主机名限制 |
| `LLM_MAX_RESPONSE_BYTES` | `4194304` | 单次响应体读取上限；超限失败，不截断当成功 |

口径：

- `LLM_MODE=live|record` 时先查 `platform_llm_providers`；命中启用的提供方后
  `base_url` / `model` / `api_key` 三项整体取自库，不和 `.env` 拼接；`replay`
  不读库（离线回放必须可重复），环境变量配额仍生效。
- 解析发生在每次运行装配（`build_services`）内：保存后下一次运行即生效，不需要重启。
- 写入（管理端点或 CLI）先过 `EndpointPolicy`：远端必须 https（明文 http 仅回环），
  私网需显式 opt-in，发请求前还会复核 DNS 解析结果与重定向目标。
- 超限抛 `QuotaExceededError`，不自动放宽；调用日志只记模型名、字符数与耗时，
  不记提示词或响应正文。隐藏测试的文件名、目录与 `test_ids` 不进入调试提示词。
- 显式导入：`python -m app.settings.providers import --provider-id <id> [--tenant local]
  [--display-name ...] [--make-default] [--disable]` 把 `.env` 的
  `LLM_BASE_URL` / `LLM_MODEL` / `LLM_API_KEY` 加密落库；`list [--json]`
  只输出条数、`provider_id` 与末四位，不打印密钥。
- 管理端点：`GET/PUT/DELETE /api/v3/settings/{tenant}/providers[/{provider_id}]` 与
  `POST .../{provider_id}/default`，全部需要租户管理员；鉴权关闭时只读（写操作 403）。
  删除默认项不会自动改选，解析回落到 `.env`。

### 阶段 7：服务令牌配额与回收冷却

| 设置键 | 默认 | 含义 |
|---|---|---|
| `tokens.quota_per_user` | 未配置 = 10 | 同一租户内同一主体同时占用名额的令牌上限；按 `(tenant, subject)` 统计 |
| `tokens.recovery_minutes` | 未配置 = 60 | 撤销后名额恢复所需分钟数；这段时间内该令牌仍计入占用 |

口径：

- 计数与插入在同一事务内完成：`SELECT ... FOR UPDATE` 锁住该主体在 `subject` 索引上的
  行与间隙，并发签发不会超卖；满额抛 `QuotaExceededError`（422），不自动撤销旧令牌。
- 只有未过期且（未撤销或撤销时间仍在冷却窗口内）的令牌占名额；冷却期结束才恢复。
- 设置值来自 `platform_settings`（租户级）；缺省时用上表的保守默认值，类型或目录边界
  异常直接失败，不静默放宽。
- 危险操作：设置页删除提供方、清除设置值前都要求二次确认，取消时不发请求。
