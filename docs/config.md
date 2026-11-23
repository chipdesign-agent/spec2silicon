# 配置变量总表

> 新增变量一律使用 `CDA_` 前缀并登记到这里；历史变量（`CHIPDESIGN_*`、`EDA_*`、`LLM_*`）保持原名。
> 默认值以代码为准，本表随阶段推进补充。部署步骤见 `docs/deployment.md`。

## 控制台 API（8000）

| 变量 | 默认 | 含义 | 来源 |
|---|---|---|---|
| `CHIPDESIGN_API_TOKEN` | 空 | Bearer 令牌；空 = 无鉴权（仅限本机） | `app/api/app.py` |
| `CHIPDESIGN_EXAMPLE_DIR` | `<repo>/examples/fifo` | 设计目录根 | 同上 |
| `CHIPDESIGN_ARTIFACTS_DIR` | `<repo>/artifacts` | 产物根（阶段 5 改为 `CDA_WORK_DIR`） | 同上 |
| `CHIPDESIGN_API_WORKERS` | `1` | 并发 worker 数（1–4） | 同上 |
| `CHIPDESIGN_API_MAX_PENDING` | `8` | 待处理运行上限（1–64） | 同上 |
| `CHIPDESIGN_V2_CORS_ORIGINS` | 本机 8080 | 控制台 CORS 白名单；阶段 1 后同源部署不再依赖 | `app/api/v2/app.py` |

## 前端部署（8080 同源反代）

| 变量 | 默认 | 含义 |
|---|---|---|
| `CDA_V2_UPSTREAM` | 无（compose 内为 `http://api:8000`） | `/v2/*` 反代目标；未配置时返回 JSON 503 `CONSOLE_UNAVAILABLE` |
| `CDA_V3_UPSTREAM` | 无（compose 内为 `http://v3:8001`） | `/api/v3/*` 反代目标；未配置时返回 JSON 503 `V3_UNAVAILABLE` |
| `CDA_API_BASE_URL` | 空 = 同源 | 经 `GET /config.json` 下发的运行时 API 地址；空串/`/` 开头/`http(s)://` 之外的值启动即失败 |

## 企业 API（8001）

| 变量 | 默认 | 含义 |
|---|---|---|
| `CDA_PLATFORM_MODE` | 未设置 | 企业模式开关（compose 里为 `enterprise`） |
| `CDA_PLATFORM_LEGACY_API` | 关闭 | 企业服务是否同时挂载旧入口 |
| `CDA_PLATFORM_ALLOW_PRIVATE_BREAK_GLASS` | 关闭 | 应急旁路，默认关闭 |
| `CDA_SESSION_TTL_S` | 见 `app/api/v3/config.py` | 企业会话有效期 |
| `CDA_V3_HOST` / `CDA_V3_PORT` | `127.0.0.1` / `8001` | 企业服务监听地址 |
| `CDA_AUTH_MODE` | `oidc` | 鉴权入口：`oidc` / `local_token` / `none`（见「阶段 2」） |

## 存储

| 变量 | 默认 | 含义 |
|---|---|---|
| `CDA_STORAGE_BACKEND` | 未设置 = 本地 | `local` / `minio` |
| `CDA_MYSQL_HOST` / `CDA_MYSQL_PORT` / `CDA_MYSQL_DATABASE` | 本地 Docker 默认 | MySQL 元信息库 |
| `CDA_MYSQL_USER` / `CDA_MYSQL_PASSWORD` | 由 `scripts/gen_storage_env.py` 生成 | 不写进仓库 |
| `CDA_MINIO_ENDPOINT` | `127.0.0.1:9000` | MinIO 地址（不带 scheme） |
| `CDA_MINIO_ACCESS_KEY` / `CDA_MINIO_SECRET_KEY` | 同上 | 不写进仓库 |
| `CDA_MINIO_BUCKET` | `cda-artifacts` | 桶名，不得出现在响应/页面/日志 |
| `CDA_MINIO_SECURE` | `0` | 是否 TLS |

## 运行时与隔离

| 变量 | 默认 | 含义 |
|---|---|---|
| `EDA_ISOLATION` | 按环境探测 | `docker` / `none`；`none` 必须显式声明 |
| `EDA_REQUIRE_DOCKER` | 关闭 | 设为 `1` 时缺少 Docker 直接失败 |
| `EDA_DOCKER_IMAGE` | `cda-eda:6.9` | 仿真沙箱镜像 |
| `CHIPDESIGN_ENV_FILE` | `<repo>/.env` | 凭据文件；设为空串表示完全不加载 |

## 模型

| 变量 | 默认 | 含义 |
|---|---|---|
| `LLM_MODE` | `replay` | `live` / `record` / `replay` |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | 空 | 模型接入；空值时 `live` 启动失败 |
| `LLM_TIMEOUT_S` | `120` | 单次调用超时 |
| `LLM_MAX_TOKENS` | `32768` | 单次生成上限 |
| `LLM_RECORD_DIR` | `runs/records` | record/replay 目录，一个来源一个目录 |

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
| `CDA_OIDC_ISSUER` / `CDA_OIDC_CLIENT_ID` / `CDA_OIDC_REDIRECT_URI` | 无 | 仅 `oidc` 模式需要；缺失即启动失败（fail closed） |

模式语义：

| 模式 | 身份来源 | 监听地址 | 浏览器控制台 |
|---|---|---|---|
| `oidc`（默认） | 服务令牌 Bearer，或 `cda_session` Cookie 会话 | 任意 | 正常 SSO 登录（与阶段 2 之前一致） |
| `local_token` | `Authorization: Bearer cda_lt_...`（首启一次性令牌，或它换来的服务令牌） | **只允许回环**（`127.0.0.1` / `::1` / `localhost`），否则拒绝启动 | 不提供登录表单，常驻"开发模式"警示 |
| `none` | 隐式本地用户 `user:local`，忽略任何凭据 | 任意（仅建议单机） | 免登录，常驻"开发模式"警示 |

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
`platform_local_tokens`）用 `python -m app.persistence.migrate` 初始化，可重复执行。
