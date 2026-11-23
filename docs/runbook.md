# 运维手册（当前实现与收尾边界）

变量权威表：[config](config.md)；服务布局：[deployment](deployment.md)；阶段证据：[progress](progress.md)。
以下是操作示例，不表示本轮执行过部署、迁移回滚或真实 IdP 联调。阶段 4–8 与阶段 10 尚未完成，不能用于生产验收声明。

## 1. 前置检查与配置优先级

- 后端与 Docker 操作在 WSL Ubuntu / 原生 Linux 的仓库根运行；Windows PowerShell 用 `;`，不要用 `&&`。
- Python 使用已装项目依赖的虚拟环境。本机为 `/home/aw/.venvs/cda/bin/python`；其它部署自行替换。
- 进程环境优先于 `CHIPDESIGN_ENV_FILE` 文件；未设回退仓库 `.env`，空字符串完全禁止加载。
  正式入口 `app.api.v3.serve`、`app.scheduling.serve` 会加载；直接 uvicorn factory 不等同该入口。
- 真实凭据保存在仓库之外、不可被 EDA 挂载，限制文件权限；不打印环境全量、不把密码写命令行或工单。
  现有 Compose 仍用 `../.env`，存储生成器也会写仓库标记块，这是保留的开发结构，不是生产秘密管理方案。
- 先确认 Docker daemon 可达、本地批准镜像存在、磁盘余量、MySQL/MinIO 连通、端口未占用。
  本机必须用 WSL Docker CLI 与 WSL 可见路径；Windows CLI 传 `/mnt/c/...` 可能挂出空目录。

```bash
docker info
docker image inspect cda-app:1.0 --format '{{.Id}}'
# 不执行 pull；其它环境使用部署批准、含应用依赖和 EDA 工具的本地镜像。
export CHIPDESIGN_ENV_FILE="$HOME/.config/chipdesign-agent/platform.env"
python -m app.persistence.migrate
```

迁移入口只建立缺失平台表；启动也会 ensure_schema。不能据退出码声称历史收敛迁移已完成。

## 2. 启用鉴权模式

v2 的 `CHIPDESIGN_API_TOKEN` 与企业 `CDA_AUTH_MODE` **尚未收敛**；开启企业鉴权不会保护另一个服务的 `/v2`。
不要对外发布未加令牌的控制台 API，反代/CORS 也不能代替鉴权。

| 模式 | 启用方法 | 校验与限制 |
|---|---|---|
| oidc（默认） | 设置 issuer/client_id/redirect_uri；机密客户端再设 client_secret；固定 role_map | 服务令牌或已验签 Cookie；未知组无权限。PyJWT[crypto] 缺失不得绕过验签 |
| local_token | `CDA_AUTH_MODE=local_token`，宿主 `--host 127.0.0.1` | 首启 stderr 一次性管理员令牌；没有浏览器登录表单；非回环拒绝启动 |
| none | `CDA_AUTH_MODE=none` | 隐式 `user:local`，忽略凭据，仅单机开发；常驻认证关闭警示，不是生产方案 |

```bash
# 所有模式都需要同一套 MySQL 平台配置；示例显式选 8001，CLI 默认实际上是 8080。
export CDA_AUTH_MODE=local_token
python -m app.api.v3.serve --host 127.0.0.1 --port 8001
```

local_token 首启令牌只能受控消费一次；用 `POST /api/v3/service-tokens` 换取受限服务凭据后使用 Bearer。
请求 subject/tenant/project/workspace/role 应按实际批准 scope 填写，不能复制管理员权限给所有用户。
默认空间：none = `local/default/local`，local_token = `local/default/dev`；重启不读回或重印旧明文。

OIDC 部署时保持 `CDA_PLATFORM_ALLOW_PRIVATE_BREAK_GLASS=0`、`CDA_PLATFORM_LEGACY_API=0`。
后者设 1 正式入口会拒绝启动，不是兼容回滚开关。切回 oidc 或不设 CDA_AUTH_MODE 后重启需有完整 OIDC 配置。
用 `/api/v3/health` 核对 auth/mode，oidc/local_token 的 `/api/v3/auth/session` 无凭据应 401；none 则返回隐式本地身份。health 200 不证明真实登录成功。
阶段 2 只验证了配置/启动/分发，真实 IdP 登录仍待依赖与单独验收。

## 3. 开启 enterprise profile 与同源代理

```bash
export CDA_HOST_REPO=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent
# 先确认存储网络 cda-storage_default 已存在；不要为启动服务重建或删除数据卷。
# oidc 为默认；纯本机演示才显式 CDA_AUTH_MODE=none。
docker compose -f docker/app.compose.yml --profile enterprise up -d --no-build --pull never v3

docker compose -f docker/app.compose.yml ps
curl -fsS http://127.0.0.1:8080/config.json
curl -fsS http://127.0.0.1:8080/v2/health
curl -fsS http://127.0.0.1:8080/api/v3/health
```

现有 Compose v3 显式监听容器 `0.0.0.0:8001`、宿主只绑回环，因此不能用于 local_token（代码校验容器监听地址）。
该模式应宿主启动，另把 web 的 CDA_V3_UPSTREAM 指向容器可达的宿主地址；不能写容器 `127.0.0.1:8001` 指宿主。
profile 只启动 API，**Compose 没有企业 Worker 服务**。停止企业演示用 `docker compose -f docker/app.compose.yml stop v3`，不动存储。

CDA_API_BASE_URL 空表示同源，CDA_V2_UPSTREAM/CDA_V3_UPSTREAM 控制反代。改运行时地址要重建服务进程环境并刷新页面，
无需重建前端；`VITE_API_BASE_URL` 已不读取。企业入口只认 health 200，恢复后刷新重新探测。

## 4. 启动独立 Worker

API 与 Worker 必须共享数据库、Artifact 配置、部署命令表，日志根必须指向双方可见的同一目录。
宿主 Worker 使用宿主可达 MySQL/MinIO 地址，不能照搬 Compose 的 `mysql` / `minio:9000` 服务名。

```bash
export CDA_JOB_COMMANDS='{"fifo_sim":{"design":"fifo"}}'
export CDA_WORKER_ID=worker-local-01
export CDA_HOST_ID=host-local-01
# 在 API 进程也提供相同 CDA_JOB_COMMANDS 和配置，再在另一终端运行：
python -m app.scheduling.serve --image cda-app:1.0 --capacity-cpus 1 --capacity-memory-mib 2048 --once
# 持续运行：去掉 --once；--poll-s 默认 5 秒，范围 (0,60]。
```

- 单 Worker 同时最多一个作业；多个进程用不同 worker_id，同一宿主保持 host_id 一致，不夸大声明容量。
- `POST /api/v3/workspaces/<tenant>/<project>/<workspace>/jobs`：命令 fifo_sim、stage verify、params `{}`，
  提供 Idempotency-Key；客户端不能提供 argv 或改 expected_tests。当前只运行服务端固定 golden + visible，不接受任意用户 RTL。
- 启动真实探测 Docker 与镜像，固定 image_id；不拉取、不降级 none。容器 network=none/read-only/cap-drop/no-new-privileges，
  只读 app/examples，独占 scratch 可写，不挂配置/密钥/Docker socket，不自动删除容器或证据。
- PASSED 需同一次执行原生 results.xml 计数正确、工具执行正常、证据归档落库成功、容器停止确认；
  `/bin/true` 或外部口头“成功”不能产生 PASS。无 XML 即 BLOCKED；不把 pytest 夹具 XML 当真实仿真。
- SIGINT/SIGTERM 请求停止轮询；先等待当前作业与容器停止确认，不能仅凭 CLI 退出删除租约或手改 PASSED。
  保留容器与失败工作区用于排查，清理需另行按批准对象执行。

## 5. 切换后端

| 后端维度 | 当前操作 | 不包含的能力 |
|---|---|---|
| Artifact 字节/索引 | CDA_STORAGE_BACKEND = local 或 minio+mysql，重启 API/Worker | 不迁移 v2 SQLite，也不统一平台身份/运行模型 |
| 旧执行隔离 | EDA_ISOLATION=docker，批准 EDA_DOCKER_IMAGE；受信本地脚本才显式 none | 企业 Worker 无 none；不是 bridge/MCP 执行适配器切换 |
| 模型来源 | 切换外置配置文件与 LLM_MODE/BASE_URL/MODEL/RECORD_DIR，重启 | 设置中心 DB 优先/热生效/密钥轮换未实现 |
| Renderer | 当前 UI 固定 Canvas 2D | WebGL 是 UNSUPPORTED 占位，见 canvas-architecture |

切远程：完整提供 MySQL 与 MinIO 配置，保留本地副本，导入并逐条核对后再重启读路径。
切 local：清除所有远程连接配置再设 local；远程唯一副本不会自动下载，先确认目标本地副本完整。企业仍需要 MySQL，
不能照搬纯本地控制台配置启动企业服务。阶段 4 新读/双写/投影切换与阶段 8 Mock bridge/MCP 不在此手册中伪造开关。

## 6. 迁移与回滚（非 down 迁移）

执行前暂停新提交、等已领作业结束；保存已知可用应用版本、配置、数据库备份、对象清单与 v2 SQLite 一致快照。
备份的读回验证与授权由运维负责；本轮不操作生产数据、不删除旧表旧列、不移动 MinIO 对象。

```bash
# 仅 Artifact 导入工具；--root 必须放在子命令之前。缺远程配置非零退出。
python -m app.storage.migrate --root artifacts import-local --dry-run
python -m app.storage.migrate --root artifacts import-local
python -m app.storage.migrate --root artifacts verify
# 索引故障时，经批准可从 MinIO meta.json 重建（会写 MySQL）：
python -m app.storage.migrate rebuild-index
```

- import-local 默认保留本地；同版本不同字节拒绝覆盖。verify 的业务比对不写数据，但 store 初始化可能 ensure 表/桶，
  dry-run 同样会连接远程；空扫描不等于完成迁移，必须核对预期清单/计数。
- 当前平台入口只 `CREATE TABLE IF NOT EXISTS`，**没有 down 子命令/逆向历史映射/自动回滚脚本**。
  回滚可采用已知可用应用版本与配置回退，新增表/对象原样保留；禁止通过删表/删列/删卷“回滚”。
- 如果上一步只新增表且未切读，可恢复旧服务配置；若已写新运行或改变读路径，须先逐条对账并制定数据恢复方案，
  不直接恢复旧 DB 覆盖新记录，不切到缺副本 local。数据回滚需人工批准与备份恢复演练。
- 恢复后核 `/config.json`、v2/v3 health、身份角色、历史节点/Artifact 可读与计数一致，再恢复提交和 Worker。
  阶段 4 的回滚页面逐节点一致性尚未实测；不能据此把阶段 4/10 标完成。
- 不使用 `--purge-local`、`storage-purge`、生成器 `--force` 作为排障常规步骤；本轮未执行任何清理。

## 7. 故障排查

| 症状 | 安全检查顺序 | 判定/恢复边界 |
|---|---|---|
| 企业入口消失、502/503 | profile 状态、v3 日志、反代配置、health HTTP 状态 | 未配置为 503，不可达为 502；不要把 SPA 200 当 API 成功；恢复后刷新 |
| local_token 不能启动 | 实际 --host、auth_mode | 只回环；Compose 0.0.0.0 必然拒绝，不放宽代码 |
| 401 / 403 | 模式、令牌过期/一次性重放、subject/scope、组映射、Cookie CSRF | 401 身份，403 权限；不关闭鉴权掩盖缺角色 |
| OIDC 登录失败 | 固定 issuer/redirect、时间、JWKS、依赖状态 | 缺 PyJWT[crypto] fail-closed；不跳验签、不从真实密钥做离线诊断 |
| Worker 不领取 | 进程/心跳、worker/host ID、命令表、容量/配额、租约 | 排队不是仿真失败；保留 fencing，不手动释放未停止容器的资源 |
| FINISHED/BLOCKED | 同 attempt 的 XML、execution.json、checksum、归档/落库、容器停止 | 退出 0 不足以 PASS；证据不齐保持 BLOCKED，修基础设施后建新作业 |
| XML 存在却不 PASS | testcase 数、failures/errors/skipped、expected_tests | 不改测试/参考模型或期望数量来刷 PASS |
| MinIO/MySQL 错误 | 地址是否按宿主/容器区分、网络、配置齐全、权限、健康 | 远程 fail-closed，不静默写本地；上传失败保留工作区 |
| 挂载为空 / 工具缺失 | WSL 路径、已批准镜像 ID、CLI、只读挂载范围 | NOT_INSTALLED/UNSUPPORTED 如实返回；不自动 pull 或联网安装 |
| 磁盘不足 | CDA_MIN_FREE_BYTES、作业预算、受管工作区清单 | 先拒绝新批次；不删失败证据或用户文件 |
| 草稿读取/保存失败 | IndexedDB 权限/阻塞、3 秒超时提示、浏览器存储 | 写失败不改道；保留原草稿，迟到读取仅未编辑时采纳 |
| 全量 pytest 很慢 / lint 红 | 等最终汇总，读进程与 I/O 状态，核 lint 基线 | WSL drvfs 慢不等于死锁；全仓 lint 遗留不能写成绿 |

日志/SQL/报告中的路径与校验和只在受控排障环境查看，分享前脱敏。当前阶段 5 的公开字段白名单与全应用零泄漏门禁未完成。
