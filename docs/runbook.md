# 运维手册（当前实现与收尾边界）

变量权威表：[config](config.md)；服务布局：[deployment](deployment.md)；当前状态以 [PROGRESS.md](../PROGRESS.md) 为准。
以下是操作示例，不表示本轮执行过部署、迁移回滚或真实 IdP 联调。生产部署仍需在目标环境验收 main profile 迁移、真实 IdP、独立 Worker、备份恢复与回滚。

## 1. 前置检查、存储初始化与启动顺序

- 后端与 Docker 操作在 WSL Ubuntu / 原生 Linux 的仓库根运行；Windows PowerShell 用 `;`，不要用 `&&`。
- Python 使用已装项目依赖的虚拟环境，通过 `make PYTHON=<venv>/bin/python ...` 指定；不要写死个人路径。
- 正式入口的环境加载顺序为：进程环境、显式 `CHIPDESIGN_ENV_FILE`、仓库外本地开发者凭据、仓库 `.env`。
  显式设置 `CHIPDESIGN_ENV_FILE` 时不会叠加默认本地凭据文件；空字符串完全禁止加载。
  `app.api.v3.serve`、`app.scheduling.serve` 会加载；直接 uvicorn factory 不等同该入口。
- 真实凭据保存在仓库之外、不可被 EDA 挂载，限制文件权限；不打印环境全量、不把密码写命令行或工单。
  `make storage-env` 只在本机生成 `docker/.env.storage` 与仓库根 `.env` 的标记块；生产部署应把应用所需的
  `CDA_*` 注入外置配置或 secret manager，不能把 root 口令交给应用。
- 先确认 Docker daemon 可达、本地批准镜像存在、磁盘余量、端口未占用。MySQL/MinIO 数据根必须是
  WSL ext4 或原生 Linux 本地文件系统；`CDA_STORAGE_DATA_ROOT` 由显式配置、`CDA_WSL_HOME`、
  `XDG_DATA_HOME` 或 `HOME` 推导，拒绝 `/mnt/*` drvfs。Windows 上生成配置时使用 WSL UNC 路径。

```bash
docker info
docker image inspect cda-eda:6.9 --format '{{.Id}}'
# 不执行 pull；其它环境使用部署批准、含应用依赖和 EDA 工具的本地镜像。

# 1) 生成本机存储配置；数据根未显式给出时按 WSL/Linux 环境推导。
make storage-env
# 2) 启动 MySQL 与 MinIO；不做 schema 迁移或建桶。
make storage-up
# 3) 只初始化指定 profile：应用平台/Artifact 迁移，再创建桶并写硬配额。
make db-init PROFILE=test
# 4) 只读复核迁移标记、checksum、版本与表存在性。
make schema-verify PROFILE=test
```

`PROFILE` 只接受 `main|test|scratch`，Makefile 未指定时默认 `main`。测试与演练必须显式选择：

```bash
make db-init PROFILE=scratch
# main 额外要求迁移专用账号和显式生产开关；运行账号本身没有 DDL 权限。
CDA_ALLOW_MAIN_DDL=1 make db-init PROFILE=main
```

### 未迁移即启动会失败

`ensure_schema()` 在启动路径中只做只读校验：缺表、缺迁移标记、版本或 DDL checksum 不符都会直接失败，
不会隐式建表、改列或补标记。处理顺序：

1. 暂停新提交并等待已领作业结束，确认失败进程实际选择的 `CDA_MYSQL_PROFILE` 与目标库；不要靠改库名猜测。
2. 确认 MySQL 可达、平台库与 Artifact 索引指向同一 profile/实例/schema，并配置迁移账号。
3. 执行 `make db-init PROFILE=<profile>`；main 使用上面的 `CDA_ALLOW_MAIN_DDL=1` 形式。
4. 执行 `make schema-verify PROFILE=<profile>`，通过后再启动 API/Worker。
5. 若报 checksum 不符，停止启动并核对代码版本；不要手改迁移标记或删除表来绕过校验。

MySQL 初始化 SQL 只在空数据目录首次启动时执行。已有数据目录不会因重新 `storage-up` 自动补齐三 schema 或账号；
此时按受控 DBA 流程补齐并核对权限，不删除卷、不覆盖历史。MinIO 不可用不会阻止服务启动，但桶不存在时
详情/导出/Canvas 会返回 503；确认 MySQL 迁移无误后，可单独执行 `make minio-init PROFILE=<profile>` 建桶并写配额。

## 2. 启用鉴权模式

默认 Compose 不再装配独立 v2 API；过渡 `/v2` 与产品 `/api/v3` 都代理到 v3，共用同一套鉴权。手动启动旧 v1 `scripts/serve_api.py` 的独立入口不在当前默认部署范围内，不得对外发布无保护服务。

| 模式 | 启用方法 | 校验与限制 |
|---|---|---|
| oidc（默认） | 设置 issuer/client_id/redirect_uri；机密客户端再设 client_secret；固定 role_map | 服务令牌或已验签 Cookie；未知组无权限。PyJWT[crypto] 缺失不得绕过验签 |
| local_token | `CDA_AUTH_MODE=local_token`，配置仓库外用户名与 scrypt 哈希，宿主 `--host 127.0.0.1` | 浏览器 `/login` 与一次性服务令牌均可用；非回环拒绝启动 |
| none | `CDA_AUTH_MODE=none` | 隐式 `user:local`，忽略凭据，仅单机开发；常驻认证关闭警示，不是生产方案 |

```bash
# 所有模式都需要同一套 MySQL 平台配置；示例显式选 8001，CLI 默认实际上是 8080。
export CDA_AUTH_MODE=local_token
python -m app.api.v3.serve --host 127.0.0.1 --port 8001
```

本地浏览器登录先生成仓库外凭据：

```bash
python -m scripts.configure_local_dev_login --username <developer>
```

默认文件为 `~/.config/chipdesign-agent/local-dev-login.env`，只保存用户名、scrypt 哈希与模式开关；密码通过 `getpass` 输入，不明文落盘。已有文件需显式 `--replace`。随后访问 `/login`。

local_token 首启令牌也可受控消费一次，用 `POST /api/v3/service-tokens` 换取受限服务凭据后使用 Bearer。
请求 subject/tenant/project/workspace/role 应按实际批准 scope 填写，不能复制管理员权限给所有用户。
默认空间：none = `local/default/local`，local_token = `local/default/dev`；重启不读回或重印旧明文。

OIDC 部署时保持 `CDA_PLATFORM_ALLOW_PRIVATE_BREAK_GLASS=0`、`CDA_PLATFORM_LEGACY_API=0`。
后者设 1 正式入口会拒绝启动，不是兼容回滚开关。切回 oidc 或不设 CDA_AUTH_MODE 后重启需有完整 OIDC 配置。
用 `/api/v3/health` 核对 auth/mode，oidc/local_token 的 `/api/v3/auth/session` 无凭据应 401；none 则返回隐式本地身份。health 200 不证明真实登录成功。
真实 OIDC IdP 登录仍受 `BLOCKER-008` 的离线依赖缺失影响；配置/启动/分发测试不能替代真实 IdP 验收。

## 3. 启动默认 v3 与同源代理

前置条件：已对实际 `CDA_MYSQL_PROFILE` 执行 `make db-init` 与 `make schema-verify`；MySQL 必须可达且平台库、Artifact 索引指向同一实例/schema。MinIO 配置必须完整，但服务启动不依赖 MinIO 可用性；不可用时列表/摘要仍读 MySQL，详情/导出/Canvas 返回 503。

```bash
export CDA_HOST_REPO="$(pwd)"
# 先确认存储网络 cda-storage_default 已存在；不要为启动服务重建或删除数据卷。
# oidc 为默认；纯本机演示才显式 CDA_AUTH_MODE=none。
docker compose -f docker/app.compose.yml up -d --no-build --pull never v3 web

docker compose -f docker/app.compose.yml ps
curl -fsS http://127.0.0.1:8080/config.json
curl -fsS http://127.0.0.1:8080/api/v3/health
```

现有 Compose v3 显式监听容器 `0.0.0.0:8001`、宿主只绑回环，因此不能用于 local_token（代码校验容器监听地址）。
该模式应宿主启动，另把 web 的 `CDA_V3_UPSTREAM` 指向容器可达的宿主地址；不能写容器 `127.0.0.1:8001` 指宿主。
Compose 只启动 API/Web，**没有企业 Worker 服务**。停止应用用 `docker compose -f docker/app.compose.yml stop v3 web`，不动存储。

`CDA_API_BASE_URL` 空表示同源；`CDA_V3_UPSTREAM` 默认 `http://v3:8001`，改运行时地址要重建服务进程环境并刷新页面，无需重建前端；`VITE_API_BASE_URL` 已不读取。企业入口只认 `/api/v3/health` 200，恢复后刷新重新探测。`CDA_V2_UPSTREAM` 已随旧 v2 退役移除：`/v2` 与 `/v2/*` 在同源入口固定返回 **410 `V2_API_RETIRED`**，不反代、不回退页面；排障时不要再去配置 `/v2` 上游。

## 4. 启动统一 Workspace Worker

当前产品执行链是 v3 API + 独立统一 Worker。仅启动 API/UI 不会执行 Run；Worker 必须显式传入 `--unified-workspace`，并只领取该工作区的统一 DAG 作业。

### 4.1 统一 Worker 的前置条件

1. **隔离目标**：统一演练只接受 `CDA_MYSQL_PROFILE=scratch`。MySQL 数据库名必须是 `cda_unified_scratch_<12位小写hex>`，MinIO 桶必须是 `cda-unified-scratch-<同一编号>`；两端都只能是本机 loopback。不得复用 `cda_test`、`cda_main` 或它们的桶。
2. **已准备的存储**：先由受控存储初始化流程创建空数据库、桶、访问账号与硬配额，再执行 `make schema-apply PROFILE=scratch` 和 `make schema-verify PROFILE=scratch`。当前没有一键生成随机 scratch 库/桶的正式 CLI，不要把历史 `scratch/*.py` 验收脚本当作生产引导工具。
3. **共享配置**：API 与 Worker 使用相同的 MySQL、Artifact 索引、MinIO 桶、`CHIPDESIGN_ARTIFACTS_DIR` 与 `CDA_JOB_LOG_ROOT`。宿主进程使用回环地址，不能照搬 Compose 的 `mysql` / `minio:9000` 服务名。
4. **固定镜像身份**：API 通过 `CDA_UNIFIED_SCRATCH_IMAGE_ID` 固定主镜像，Worker 的 `--image` 必须使用同一完整镜像 ID。可选的冻结/高级镜像分别通过 `CDA_UNIFIED_SCRATCH_FROZEN_IMAGE_ID`、`CDA_UNIFIED_SCRATCH_ADVANCED_IMAGE_ID` 固定，也必须为完整 `sha256:` ID；不自动 pull。
5. **显式身份**：统一 API 不接受 `CDA_AUTH_MODE=none`，且 `CDA_PLATFORM_LEGACY_API` 必须为 0。本机可使用回环 `local_token`，真实环境使用已验收的 OIDC。
6. **宿主容量登记**：启动 Worker 前，必须在同一 scratch 库调用 `QuotaStore.register_host`。声明的 CPU/内存必须与 Worker CLI 一致，并保留系统余量。

环境骨架（秘密仍从仓库外注入）：

```bash
export CDA_MYSQL_PROFILE=scratch
export CDA_MYSQL_SCRATCH_HOST=127.0.0.1
export CDA_MYSQL_SCRATCH_DATABASE='cda_unified_scratch_<12hex>'
export CDA_MINIO_SCRATCH_BUCKET='cda-unified-scratch-<同一12hex>'
export CDA_MINIO_ENDPOINT='127.0.0.1:9000'
export CDA_STORAGE_BACKEND='minio+mysql'
export CDA_AUTH_MODE=local_token
export CDA_PLATFORM_LEGACY_API=0
export CDA_UNIFIED_SCRATCH_IMAGE_ID='sha256:<64hex>'
export CDA_HOST_ID='host-local-01'
export CDA_HOST_CPUS=2
export CDA_HOST_MEMORY_MIB=3072
export CDA_WORKER_ID='worker-local-01'
```

登记宿主（示例容量为 2 CPU / 3072 MiB）：

```bash
python - <<'PY'
import os
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.scheduling.quota import QuotaStore

settings = PlatformSettings.from_env()
if settings is None:
    raise SystemExit('未配置 scratch 平台库')
QuotaStore(PlatformDatabase(settings)).register_host(
    os.environ['CDA_HOST_ID'],
    capacity_cpus=int(os.environ['CDA_HOST_CPUS']),
    capacity_memory_mib=int(os.environ['CDA_HOST_MEMORY_MIB']),
)
PY
```

在 API 与 Worker 两个进程中注入同一套环境后，分别启动：

```bash
python -m app.api.v3.serve --host 127.0.0.1 --port 8001

python -m app.scheduling.serve \
  --unified-workspace "$CDA_TENANT" "$CDA_PROJECT" "$CDA_WORKSPACE" \
  --worker-id "$CDA_WORKER_ID" --host-id "$CDA_HOST_ID" \
  --image "$CDA_UNIFIED_SCRATCH_IMAGE_ID" \
  --capacity-cpus "$CDA_HOST_CPUS" \
  --capacity-memory-mib "$CDA_HOST_MEMORY_MIB"
```

`CDA_TENANT`、`CDA_PROJECT`、`CDA_WORKSPACE` 必须指向已创建且当前身份有权执行的工作区。加 `--once` 只领取至多一个作业；持续运行不加。产品提交口是 `POST /api/v3/workspaces/{tenant}/{project}/{workspace}/runs`，必须固定 Design Revision 与 `Idempotency-Key`，不是旧的 `/jobs` 命令提交口。

### 4.2 执行与回收边界

- 单 Worker 同时最多一个作业；多个进程使用不同 `worker_id`，同一宿主保持 `host_id` 一致，不夸大声明容量。
- Docker 与镜像在启动时真实探测，固定 `image_id`；不拉取、不降级 `none`。容器使用 `network=none`、只读根文件系统、丢弃 capabilities、禁止提权；只读挂载 `app/examples` 与 `/src/design`，独占 `/src/scratch` 可写，不挂配置、密钥或 Docker socket。
- 执行结束且证据保存后，默认删除受管容器及匿名卷；`CDA_SANDBOX_KEEP_CONTAINERS=1` 仅用于调试。失败日志、XML、波形与 Manifest 仍按证据合同归档，不因删容器而删除。
- PASSED 需要容器版本标签、实际输入摘要、原生 `results.xml` 计数、工具执行状态均一致，且证据已落库、容器已停止；`/bin/true` 或退出码 0 不能产生 PASS。无 XML 即 BLOCKED。
- SIGINT/SIGTERM 停止轮询并等待当前作业收口；不能仅凭 CLI 退出删除租约或手改 PASSED。调试保留的容器通过受管回收入口逐项处理，禁止全局 `docker prune`。

不带 `--unified-workspace` 会进入兼容 Worker，仍需 `CDA_JOB_COMMANDS`；它不是当前 Workspace Run 的执行器，不能用于替代上述统一链路。

## 5. 存储后端与 profile

| 维度 | 当前操作 | 边界 |
|---|---|---|
| v3/历史兼容运行元数据 | `CDA_STORAGE_BACKEND=minio+mysql`，运行记录写 `platform_runs` | 不再读取或双写 SQLite；local 不能承载运行记录 |
| Artifact 字节/索引 | MinIO 为字节权威，MySQL 为元信息权威，本地目录只是缓存 | 缓存可重建，不能作为 MinIO 不可用时的权威回退 |
| profile | 管理命令用 `make ... PROFILE=test|scratch|main`；应用进程用 `CDA_MYSQL_PROFILE` 与对应 `CDA_MYSQL_<PROFILE>_*` | 只有 main 回退旧 `CDA_MYSQL_*`；test/scratch 不回退 |
| 旧执行隔离 | `EDA_ISOLATION=docker`，批准 `EDA_DOCKER_IMAGE`；受信本地脚本才显式 none | 企业 Worker 无 none；不是 bridge/MCP 执行适配器切换 |
| 模型来源 | 设置中心 DB 优先并支持热更新；外置环境作为启动配置 | 加密保存与主密钥轮换已实现；生产主密钥与 main profile 仍需验收 |
| Renderer | 当前 UI 固定 Canvas 2D | WebGL 是 UNSUPPORTED 占位，见 canvas-architecture |

切换到另一 profile 时，先对目标执行 `make db-init PROFILE=<profile>` 和 `make schema-verify PROFILE=<profile>`，
再让 API/Worker 使用相同的 `CDA_MYSQL_PROFILE` 与 `CDA_MINIO_<PROFILE>_BUCKET` 重启。没有持续双写、outbox、
projection head、切新读闸门或 cutover/rollback 开关。

MinIO 故障语义：列表/摘要只读 MySQL 状态列与 `counts_text`；详情/导出/Canvas 需要 MinIO 正文，失败返回
`StorageBackendError`（HTTP 503）。不回退 SQLite，也不把本地缓存当作权威副本。MySQL 不可达或 schema 未迁移
仍会导致启动失败。

## 6. 显式迁移、旧 SQLite 归档与受限回退

执行前暂停新提交、等已领作业结束；保存已知可用应用版本、配置、数据库备份与 MinIO 对象清单。
备份的读回验证与授权由运维负责；不删除旧表旧列、数据目录或 MinIO 对象。

### 6.1 旧 SQLite：只读归档后下线，不导入

```bash
# 输出目录必须尚不存在；源库默认 runs/v2/api.sqlite3。
make archive-sqlite ARCHIVE_SOURCE=runs/v2/api.sqlite3 ARCHIVE_OUTPUT=runs/archive/<archive-id>
# 用同一源库复核 JSONL、manifest、逐行 sha256 与库 checksum。
make archive-verify ARCHIVE=runs/archive/<archive-id> ARCHIVE_SOURCE=runs/v2/api.sqlite3
```

- 源库以 `mode=ro&immutable=1` 打开，并设置 `query_only`；存在未合并 WAL 时拒绝归档。
- `runs.jsonl` 逐行导出规范化 JSON；`manifest.json` 记录总行数、逐表行数、每行 sha256、JSONL 与源库 checksum。
- 导出后会重新只读打开源库逐行复核；校验通过才发布最终归档目录。失败时保留暂存目录，不发布、不删源库。
- 归档校验通过后，才允许停止旧版本读取并把 SQLite 标记为只读归档。原文件不删除、不改写、不导入 MySQL；
  新服务本身不再打开该文件。未通过校验不得下线旧证据。

### 6.2 Schema 与历史 Artifact

```bash
# 平台/Artifact schema：只作用于显式 profile。
make schema-apply PROFILE=test
make schema-verify PROFILE=test
# main 需 CDA_ALLOW_MAIN_DDL=1 和迁移专用账号。

# 历史本地 Artifact 导入是独立工具，不是 SQLite 运行导入；--root 放在子命令之前。
python -m app.storage.migrate --root artifacts import-local --dry-run
python -m app.storage.migrate --root artifacts import-local
python -m app.storage.migrate --root artifacts verify
# 索引故障时，经批准可从 MinIO meta.json 重建（会写 MySQL）：
python -m app.storage.migrate rebuild-index
```

- `schema-apply` 记录 `platform_schema_migrations` 与 DDL checksum，重复执行幂等；启动只校验，不补迁移。
- Artifact `import-local` 默认保留本地，同版本不同字节拒绝覆盖；空扫描不等于完成迁移，必须核对预期清单/计数。
- **没有 down 子命令、逆向历史映射或自动回滚脚本**。回退到已知应用版本时，新增表/对象原样保留；禁止删表、删列、删卷来回滚。
- 若已写新运行，须先逐条对账并制定数据恢复方案，不直接恢复旧 DB 覆盖新记录，不切到 local 权威模式。
- 恢复后核 `/config.json`、`/api/v3/health`、身份角色、历史节点/Artifact 可读与计数一致，再恢复提交和 Worker。
  统一 A/B 备份恢复、回填重放与故障回滚已有真库演练，见 [unified-design-to-eda-acceptance.md](unified-design-to-eda-acceptance.md)；
  这不能替代目标生产环境的迁移与恢复验收。

### 6.3 破坏性操作守卫

- `db-reset` 与 `minio-clear` 在代码层要求目标名包含 `test` 或 `scratch`，且与显式 profile 对应；不满足一律拒绝。
- main 禁止清空/重置，不提供 `--force`。`storage-purge` 已禁用，不会删除卷或数据目录。
- `gen_storage_env.py --force` 只轮换本机配置，不删除数据；已初始化数据库的口令不会自动更新，需另行按批准的
  `ALTER USER` 流程处理并同步应用配置。

## 7. 故障排查

| 症状 | 安全检查顺序 | 判定/恢复边界 |
|---|---|---|
| 启动报缺表/迁移标记/checksum | `CDA_MYSQL_PROFILE`、目标库、迁移账号、`make schema-verify` | 未迁移即失败；按 §1 先 db-init 再启动，不手改标记或删表 |
| MySQL 不可达 | 宿主/容器地址、网络、账号、健康 | 启动失败；真实存储集成测试以 `InfrastructureFault`/69 失败，不 skip |
| MinIO 不可用或桶不存在 | endpoint、网络、凭据、profile 桶 | 服务可启动；列表/摘要可用，详情/导出/Canvas 返回 503；不回退 SQLite/缓存 |
| 企业入口消失、502/503 | v3 服务状态、v3 日志、反代配置、`/api/v3/health` HTTP 状态 | 未配置为 503，不可达为 502；不要把 SPA 200 当 API 成功；恢复后刷新 |
| local_token 不能启动 | 实际 --host、auth_mode | 只回环；Compose 0.0.0.0 必然拒绝，不放宽代码 |
| 401 / 403 | 模式、令牌过期/一次性重放、subject/scope、组映射、Cookie CSRF | 401 身份，403 权限；不关闭鉴权掩盖缺角色 |
| OIDC 登录失败 | 固定 issuer/redirect、时间、JWKS、依赖状态 | 缺 PyJWT[crypto] fail-closed；不跳验签、不从真实密钥做离线诊断 |
| Worker 不领取 | 进程/心跳、worker/host ID、scratch 库桶、固定镜像 ID、宿主登记、容量/配额、租约 | 排队不是仿真失败；保留 fencing，不手动释放未停止容器的资源 |
| FINISHED/BLOCKED | 同 attempt 的 XML、execution.json、checksum、归档/落库、容器停止 | 退出 0 不足以 PASS；证据不齐保持 BLOCKED，修基础设施后建新作业 |
| XML 存在却不 PASS | testcase 数、failures/errors/skipped、expected_tests | 不改测试/参考模型或期望数量来刷 PASS |
| SQLite 归档失败 | 未合并 WAL、输出目录是否已存在、manifest/JSONL/源库 checksum | 不发布最终目录、不删源库；修复后重新归档并 verify，通过前不下线 |
| db-reset/minio-clear 被拒绝 | profile、数据库名/桶名是否含 test 或 scratch | 这是预期守卫；main 无 force，不通过改名或改 profile 绕过 |
| 已有数据目录缺三 schema | 是否首次初始化、账号/权限、DBA 变更记录 | init SQL 不会自动重跑；受控补齐，不删卷、不覆盖历史 |
| 挂载为空 / 工具缺失 | WSL 路径、已批准镜像 ID、CLI、只读挂载范围 | NOT_INSTALLED/UNSUPPORTED 如实返回；不自动 pull 或联网安装 |
| 磁盘不足 | `CDA_MIN_FREE_BYTES`、作业预算、桶硬配额、受管工作区清单 | 先拒绝新批次；不删失败证据或用户文件 |
| 草稿读取/保存失败 | IndexedDB 权限/阻塞、3 秒超时提示、浏览器存储 | 写失败不改道；保留原草稿，迟到读取仅未编辑时采纳 |
| 全量 pytest 很慢 / lint 红 | 等最终汇总，读进程与 I/O 状态，核 lint 基线 | WSL drvfs 慢不等于死锁；全仓 lint 遗留不能写成绿 |

日志/SQL/报告中的路径与校验和只在受控排障环境查看，分享前脱敏。公开字段白名单、全应用零泄漏门禁与真实 OIDC 登录仍需按各自验收范围单独证明，不能由 health 200 推断。
