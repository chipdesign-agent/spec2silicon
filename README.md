# ChipDesign Agent

ChipDesign Agent 是一个芯片 RTL 设计与验证工作台：从自然语言需求出发，管理设计草稿与不可变版本，编排可自迭代的 DAG 工作流，统一调度与限额 EDA 资源，支持仿真、形式验证、综合、后端等 EDA 能力按需插拔，并把原生仿真结果、日志和波形作为可核验证据归档。

> 功能导向的项目介绍（DAG 自迭代图、EDA 资源调度、EDA 灵活插拔与证据截图）见 [docs/project-intro.md](docs/project-intro.md)。

项目保留 LangGraph 离线工作流用于评测与兼容测试；当前产品执行入口是 **v3 API + Workspace Canvas + 独立 Worker**，不再以旧 v2 Runner 作为产品状态来源。

> 本项目不是生产签核工具。仿真 PASS 必须来自真实 Cocotb `results.xml`；形式验证、静态检查、综合或后端结果不能替代仿真 PASS。

## 当前能力

| 能力 | 当前实现 |
|---|---|
| 设计管理 | 服务端 Draft、CAS 冲突检测、不可变 Revision、历史 Diff、恢复、文件索引与提案关联 |
| 验证编排 | 一个 Design 对应多个 Verification Task；每个 Task 对应多个不可变 Plan 和多次 Run |
| Workspace Canvas | Canvas 2D 设计编辑、Task/Plan 编排、Revision 选择、Run 历史与结果导航 |
| 统一执行 | 固定 Workflow / Revision 的 DAG、Job / Attempt / fencing、取消、重试、Worker 失联接管 |
| 隔离与资源 | Docker 受管容器、只读输入、独立可写工作区、CPU/内存/PID 限制、默认最多 3 个受管容器 |
| 证据与回归 | 原生 XML 判定、权威 Run Manifest、版本化下载、固定基线 Regression 对比 |
| 存储 | MySQL 保存元数据与权威账本；MinIO 保存产物字节；本地目录只作为缓存或归档 |
| 鉴权 | OIDC、回环 `local_token`、仅开发用的 `none`；会话、CSRF、Scope 与角色授权 |
| 旧版隔离 | 产品前端不加载 v2 页面、不请求 `/v2/*`，Vite 不再提供 `/v2` 代理；`serve_web.py` 仅保留可选旧消费者代理，未配置 `CDA_V2_UPSTREAM` 时返回 503 |

## 明确边界

- 宿主 PATH 上没有 `yosys`、`sby`、`z3`、`openroad`、`klayout`；这些工具只在受管容器内可用（`cda-eda:formal`、`cda-eda:phase12-demo`）。未选定该环境时 Formal / Synthesis / Netlist 会真实返回 `NOT_INSTALLED` 或 `SKIPPED_DEPENDENCY`，不会伪装通过。
- 开源后端链路是演示级，任何输出都必须带 `signoff: false`。它已在 `cda-eda:phase12-demo` + `ihp-sg13g2` 上真实跑通一次（综合 553 cell、后端 area/WNS/DRC 全部来自工具报告行），实测版本、镜像 digest 与未做签核项见 [COMPAT.md](COMPAT.md) §12；这不等于 foundry 兼容性或签核结论。
- 真实 OIDC IdP 联调仍未完成；离线环境缺 `PyJWT[crypto]`，见 [BLOCKERS.md](BLOCKERS.md) 的 `BLOCKER-008`。
- `local_token` 只允许绑定回环地址，仅用于本地开发；Compose 的 v3 容器监听 `0.0.0.0`，不能使用该模式。
- Compose 没有企业 Worker service；生产或完整演示需要单独启动 Worker。
- WebGL Renderer 仍是 `UNSUPPORTED` 占位，当前 UI 固定使用 Canvas 2D。
- 旧 v2 执行链已退役（阶段 4a，2026-12-01）：产品前端不再调用 `/v2/*`，`/v2` 与 `/v2/*` 在同源入口固定返回 410 `V2_API_RETIRED`；静态服务中的可选代理与后端 compat_v2 是独立历史兼容边界，历史数据不删除。
- **旧 v2 源码并未删除（2026-12-13 实测更正）**：`app/api/v2`（6 个文件）与 `app/workflow/v2`（18 个文件）共 24 个文件仍被 HEAD 跟踪、工作树无修改，`git log --all --diff-filter=D` 查不到任何删除提交；`app/workflow/v2/` 最近一次修改就是当前 HEAD `fbaffea`。两包之外的生产代码没有 import 它们（只有注释引用）。此前"阶段 4b 已删除源码、仅保留 `app/workflow/v2/dependencies.py`"的记录与仓库不符，成因未定，见 [BLOCKERS.md](BLOCKERS.md)「阶段 4b 记录更正（2026-12-12）」。

## 快速开始

### 1. 环境要求

- WSL Ubuntu 或原生 Linux；Windows PowerShell 命令分隔符使用 `;`，不要使用 `&&`。
- Python 3.12、项目虚拟环境、GNU Make。
- Node.js >= 20.19 与 npm。
- Docker daemon、本地批准的 `cda-eda:6.9` 镜像；不要依赖自动 pull。
- 真实平台运行还需要 MySQL 8.4 与 MinIO。

Python 可通过 `make PYTHON=<venv>/bin/python` 指定。不要写死个人路径。

### 2. 最短本地验证

```bash
# 单元测试
make test PYTHON="$HOME/.venvs/cda/bin/python"

# Ruff + 严格测试 + FIFO 真实仿真 + replay 门禁
make verify PYTHON="$HOME/.venvs/cda/bin/python"

# 只跑 FIFO golden，结论以 results.xml 的 tests/failures/skipped 为准
make fifo PYTHON="$HOME/.venvs/cda/bin/python"
```

前端：

```bash
npm --prefix web ci
npm --prefix web run typecheck
npm --prefix web test
npm --prefix web run build
```

直接运行 pytest 时，Docker 用例需要显式设置 `EDA_DOCKER_IMAGE=cda-eda:6.9`；未设置时 fail-closed 失败是预期行为。

### 3. 本地平台开发

先初始化 test profile 的存储与 schema：

```bash
make storage-env
make storage-up
make db-init PROFILE=test
make schema-verify PROFILE=test
export CDA_MYSQL_PROFILE=test
```

配置仓库外的本地开发者登录（密码通过 `getpass` 输入，不明文落盘）：

```bash
python -m scripts.configure_local_dev_login --username <developer>
```

默认凭据文件是 `~/.config/chipdesign-agent/local-dev-login.env`。该文件必须放在仓库外；确认轮换密码时才使用 `--replace`。

在另一个终端启动 v3 API：

```bash
CDA_MYSQL_PROFILE=test \
python -m app.api.v3.serve --host 127.0.0.1 --port 8001
```

以上命令只启动 API 与前端，不代表已能执行统一 Workspace Run。统一 Worker 还需要专用 scratch 数据库/桶、固定镜像 ID 和宿主容量登记，准备步骤与启动命令见 [docs/runbook.md](docs/runbook.md) §4.1。

最后启动前端开发服务器：

```bash
npm --prefix web run dev
```

访问 `http://127.0.0.1:5173/projects`。Vite 将 `/api` 代理到 `127.0.0.1:8001`，不提供 `/v2` 代理；产品前端只调用 `/api/v3/*`。

如果需要 8080 同源静态入口，先执行 `npm --prefix web run build`，再运行：

```bash
CDA_V3_UPSTREAM=http://127.0.0.1:8001 \
python scripts/serve_web.py --dist web/dist --host 127.0.0.1 --port 8080
```

完整部署、迁移、归档与故障排查见 [docs/runbook.md](docs/runbook.md)。

## 当前入口与路由

| 入口 | 用途 |
|---|---|
| `/`、`/workspaces` | 重定向到 `/projects` |
| `/projects` | 从当前身份可见的 space grants 聚合项目与工作区 |
| `/workspaces/:tenant/:project/:workspace/*` | Designs、Design/Canvas、Verify、All Runs、Run、Execution 与 Reports 工作区 |
| `/designs`、`/runs` | 重定向到当前工作区对应页面；无工作区时先到 Projects |
| `/runs/:runId` | 重定向到当前工作区 Run 详情；无工作区时先到 Projects |
| `/canvas`、`/canvas/legacy`、`/runs/new`、`/artifacts` | 显示迁移说明，不加载旧页面 |
| `/settings` | 重定向到 `/settings/profiles` |
| `/settings/profiles` | Verification Workflow Profiles 与 Registered Tools（两者分栏） |
| `/settings/providers` | Remote EDA Providers，含 Registry、执行版本与[计算环境、远程调度、独立 Linux Runner 部署](docs/managed-compute.md) |
| `/settings/access` | Workspace / Access：空间治理、供给与审计 |
| `/settings/model` | Model / Account：个人连接、模型提供方与租户设置 |
| `/enterprise` | 重定向到 `/settings/access` |
| `/login` | `local_token` 浏览器登录 |
| `/api/v3/health` | 默认 v3 服务健康检查 |
| `/v2`、`/v2/*` | 不进入产品前端 Router；Vite 不代理，静态服务仅保留可选旧消费者代理（未配置时 503） |

产品提交口：

```text
POST /api/v3/workspaces/{tenant}/{project}/{workspace}/runs
```

提交必须固定 Design Revision；使用 `Idempotency-Key`。缺少 Revision 返回 `409 DESIGN_BINDING_REQUIRED`，不会按最新草稿或仓库 golden 偷偷回退。

CI 可使用统一 CLI：

```bash
cda-submit-run --api-url https://cda.example.invalid \
  --tenant "$CDA_TENANT" --project "$CDA_PROJECT" --workspace "$CDA_WORKSPACE" \
  --design-id "$CDA_DESIGN_ID" --revision-id "$CDA_REVISION_ID" \
  --profile managed-simulation --profile-version 1 \
  --idempotency-key "$CI_RUN_KEY"
```

从源码执行时使用 `python -m app.workflow.unified.cli`。退出码 0 只表示 API 已受理或幂等重放，不表示仿真通过。

## 配置与鉴权

- 进程环境优先于显式 `CHIPDESIGN_ENV_FILE`，再回退到仓库外本地开发者凭据，最后才读取仓库 `.env`。显式设置 `CHIPDESIGN_ENV_FILE` 时不会叠加默认本地凭据文件，本地登录变量需放入该文件或进程环境。
- 真实密钥、许可证和 IdP 配置必须放在仓库外，不能挂进 EDA 沙箱。
- `CDA_AUTH_MODE=oidc` 是默认企业模式；配置缺失会 fail-closed。
- `CDA_AUTH_MODE=local_token` 支持本地浏览器登录，只能绑定 `127.0.0.1` / `::1`。
- `CDA_AUTH_MODE=none` 仅适合单机开发，不能对外部署。
- `CDA_PLATFORM_LEGACY_API=1` 会让正式 v3 入口拒绝启动，不是兼容回滚开关。

企业用户在 `/settings/model` 的 **My AI Connections** 保存个人模型连接并执行生成测试；只有验证成功的当前版本可以设为个人默认。支持 OpenAI Chat Completions 兼容、Anthropic Messages、Gemini GenerateContent。工作区的 **AI model** 选择器可显式选用项目获准的 **Organization Models**；个人连接缺失或失败不会借用公司或环境 Key。

变量权威表见 [docs/config.md](docs/config.md)，HTTPS 入口、迁移及回滚见 [docs/deployment.md](docs/deployment.md)。

### 本地 Workspace 的 EDA 工具环境

在 WSL/Linux 的仓库根目录启动开发工具栈：

```bash
docker compose -f docker/workspace-eda.compose.yml up -d --wait
docker compose -f docker/workspace-eda.compose.yml ps
```

`cda-eda-dev` 集中管理 Verilator/Cocotb、Yosys/SymbiYosys/netlistsvg 和 OpenROAD/ORFS/Sky130。服务健康检查验证工具和工艺文件可读。现有 8101 开发实例可通过 `python -m scratch.tools.reload_isolated_api --apply` 接入。启动器从三个健康服务读取本机镜像 ID，作业继续在各自的临时隔离容器内运行，证据仍由应用归档。

同一开发实例里的新旧 Workspace 共用工具栈。创建 Workspace 时只写业务元数据。首次提交 Run 后，后台按工作区领取作业，使用由 Compose 启动器固定的工具镜像并保留独立执行授权。

可用 `CDA_EDA_SIMULATION_IMAGE`、`CDA_EDA_ADVANCED_IMAGE` 和 `CDA_EDA_ORFS_IMAGE` 指定本地镜像。用另一个 Compose project 时，给 Compose 的 `-p` 与对应实例的 `CDA_EDA_COMPOSE_PROJECT` 配置同一个名称。指定镜像需要先存在于本地；更新工具镜像后重新启动 Compose 服务，再重载 API 以使用新镜像 ID。若某项不健康，用 `docker compose -f docker/workspace-eda.compose.yml ps` 检查对应服务。

## Docker 资源治理

受管容器默认配置：

```dotenv
CDA_SANDBOX_MAX_CONTAINERS=3
CDA_SANDBOX_REAP_GRACE_S=60
CDA_SANDBOX_KEEP_CONTAINERS=0
```

- 创建前先在同一进程锁内回收静置超期的 exited/dead 受管容器；仍达上限就拒绝创建。
- 执行结束并保存证据后默认删除容器及其匿名卷；调试时可设 `CDA_SANDBOX_KEEP_CONTAINERS=1`。
- 只处理带受管标签、本项目前缀或本项目镜像的对象；compose 存储/应用容器和具名卷受保护。
- 禁止全局 `docker prune`。

手动回收先看 dry-run：

```bash
python scripts/reclaim_containers.py
# 确认清单后显式生效
python scripts/reclaim_containers.py --apply
```

## 验证与验收

| 目标 | 范围 |
|---|---|
| `make test` | 后端单元测试 |
| `make lint` | `app tests` 的 Ruff 检查 |
| `make strict` | 全测试集合，warnings 视为错误，skip 视为失败 |
| `make verify` | Ruff、严格测试、FIFO 真仿真、Phase 5.5 replay 门禁 |
| `make storage-it` | 显式 test profile 的真实 MySQL / MinIO 集成 |
| `make docker-stress` | 资源类压测，不进入默认门禁 |
| `make mutants` | 真实编译/仿真的变异战役，不进入默认门禁 |
| `npm --prefix web run typecheck` | 前端类型检查 |
| `npm --prefix web test` | 前端组件与逻辑测试 |
| `npm --prefix web run build` | 前端生产构建 |

最近一次真实验收基线、未完成项和证据索引见 [PROGRESS.md](PROGRESS.md)。

## 仓库结构

```text
app/
  api/            v3 HTTP 入口与历史兼容层
  design/         Draft、Revision、绑定与 Diff
  workflow/       LangGraph 离线工作流与统一 DAG
  scheduling/     Worker、队列、Attempt 与失联恢复
  sandbox/        受管 Docker 执行、配额与回收
  tools/eda/      EDA 适配、构建、仿真与结果解析
  persistence/    MySQL schema、迁移、账本与归档
  storage/        Artifact / MinIO 抽象
  verification/   Verification Task / Plan
web/              React + Vite 前端
examples/         设计 golden、测试与缺陷样本
bench/            评测、变异与 CirFix 工具
scratch/tools/    受 Git 跟踪的维护工具；其余 scratch 为忽略产物
artifacts/        本地验收证据缓存，不作为远端权威存储
out/              replay、评测与历史输出，忽略入库
runs/             本地运行/回归记录，忽略入库
docs/             架构、配置、运维与专题验收文档
```

## 安全红线

1. 不伪造仿真、覆盖率、变异、形式证明或后端结果。
2. 工具缺失时返回 `NOT_INSTALLED` / `LICENSE_UNAVAILABLE` / `UNSUPPORTED`。
3. 不通过修改测试、Reference Model、覆盖率排除项或证明深度来掩盖缺陷。
4. 不使用 `shell=True`；进程命令走白名单，LLM 不能构造任意命令。
5. 不覆盖用户文件，不删除失败证据、旧表、旧列、数据卷或远端唯一副本。
6. 不硬编码 API Key、许可证地址或厂商安装路径。

完整规则见 [AGENTS.md](AGENTS.md)。

## 文档索引

| 文档 | 内容 |
|---|---|
| [docs/project-intro.md](docs/project-intro.md) | 项目详细介绍：能力矩阵、架构、界面与证据截图、真实验收摘要 |
| [PROGRESS.md](PROGRESS.md) | 当前状态、最近真实验收、未完成项与历史专题索引 |
| [BLOCKERS.md](BLOCKERS.md) | 阻塞与解除记录 |
| [COMPAT.md](COMPAT.md) | 环境与工具版本锁定 |
| [docs/unified-design-to-eda-acceptance.md](docs/unified-design-to-eda-acceptance.md) | 统一 Design-to-EDA 架构与 H 阶段验收 |
| [docs/canvas-persistence-design.md](docs/canvas-persistence-design.md) | Workspace Canvas、Draft、Task/Plan 与 Revision 边界 |
| [docs/design-management-architecture.md](docs/design-management-architecture.md) | 设计账本、绑定、Diff 与生命周期 |
| [docs/execution-targets.md](docs/execution-targets.md) | Simulator Profile 与执行后端 |
| [docs/security.md](docs/security.md) | 鉴权、隔离、脱敏与证据安全 |
| [docs/runbook.md](docs/runbook.md) | 存储、启动、Worker、迁移、归档与排障 |
| [docs/deployment.md](docs/deployment.md) | 容器与部署布局 |
| [docs/config.md](docs/config.md) | 环境变量权威表 |
| [docs/scratch-retention.md](docs/scratch-retention.md) | scratch 保留与清理策略 |
