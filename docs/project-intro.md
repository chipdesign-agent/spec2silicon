# ChipDesign Agent 项目介绍

> 仓库：<https://github.com/xtp111/spec2silicon>
> 本文基于仓库现有文档与真实执行记录整理，引用的截图均来自仓库内已归档的证据图片；所有结论口径以 [PROGRESS.md](../PROGRESS.md)、[ACCEPTANCE_REPORT.md](../ACCEPTANCE_REPORT.md)、[COMPAT.md](../COMPAT.md)、[BLOCKERS.md](../BLOCKERS.md) 为准。

## 1. 项目是什么

ChipDesign Agent 是一个**芯片 RTL 设计与验证工作台**，目标是把芯片前端设计与验证从「自然语言需求」一路推进到「可核验的仿真证据」：

```text
自然语言需求
  → 结构化 Specification
  → Design Draft / 不可变 Revision
  → Verification Task / Plan
  → 统一 DAG 调度真实 EDA 作业（受管 Docker 容器）
  → Verilator + Cocotb 真实仿真，产出原生 results.xml
  → Debug 失败自动修复并回归（父结论与失败证据保留）
  → 覆盖率 / 变异 / 形式验证 / 开源后端演示链路
  → 带 version + checksum 的可审计工程与证据归档
```

项目保留 LangGraph 离线工作流用于评测与兼容测试；当前产品执行入口是 **v3 API + Workspace Canvas + 独立 Worker**，不再以旧 v2 Runner 作为产品状态来源。

**项目红线**（完整规则见 [AGENTS.md](../AGENTS.md)）：

1. **不伪造仿真结果**：PASS 必须来自真实 Cocotb `results.xml`，且 tests / failures / skipped 计数与预期一致；仅凭退出码 0 不算 PASS。
2. 工具缺失、许可证不可用时返回 `NOT_INSTALLED` / `LICENSE_UNAVAILABLE` / `UNSUPPORTED`，绝不假装成功。
3. 禁止通过修改测试或 Reference Model 掩盖 RTL 缺陷；Debug 阶段测试文件 checksum 变化视为失败。
4. 禁止 `shell=True`；所有进程使用参数数组并走命令白名单，LLM 不能构造任意命令。
5. 覆盖率、变异得分、形式证明、面积/时序数据只能来自工具生成的报告文件。
6. 形式验证、静态检查、后端 PASS **不得替代仿真 PASS**；开源后端输出必须带 `signoff: false`。

## 2. 核心能力

| 能力 | 当前实现 |
|---|---|
| 设计管理 | 服务端 Draft、CAS 冲突检测、不可变 Revision、历史 Diff、恢复、文件索引与提案关联 |
| 验证编排 | 一个 Design 对应多个 Verification Task；每个 Task 对应多个不可变 Plan 和多次 Run |
| Workspace Canvas | Canvas 2D 设计编辑、Task/Plan 编排、Revision 选择、Run 历史与结果导航；RTL 索引投影与实例下钻 |
| 统一执行 | 固定 Workflow / Revision 的 DAG、Job / Attempt / fencing、取消、重试、Worker 失联接管 |
| 隔离与资源 | Docker 受管容器、只读输入、独立可写工作区、CPU/内存/PID 限制、默认最多 3 个受管容器；容器 cgroup 资源监护与 OOM 归因 |
| 证据与回归 | 原生 XML 判定、权威 Run Manifest、版本化下载、固定基线 Regression 对比、多套件失败证据聚合 |
| 物理设计 | ORFS 流程（Sky130 / ihp-sg13g2 演示级）、DEF/GDS 浏览器预览、物理风险评审、局部布局（padding / blockage / move / macro）、物理优化 Agent 与版本化计划审批 |
| 形式与覆盖率 | SVA + SymbiYosys（bmc / prove / cover）、覆盖率闭环、真实编译/仿真的变异测试 |
| 存储 | MySQL 保存元数据与权威账本；MinIO 保存产物字节；本地目录只作为缓存或归档 |
| 鉴权与治理 | OIDC、回环 `local_token`、仅开发用的 `none`；会话、CSRF、Scope、角色授权、成员与空间治理、项目回收站 |
| 计算与远程执行 | Remote EDA Providers、独立 Linux Runner、执行账本、Docker/Kubernetes 执行实例核算与回收（预览优先） |
| 旧版隔离 | 产品前端只调用 `/api/v3/*`；`/v2` 与 `/v2/*` 在同源入口返回 410 `V2_API_RETIRED`，历史数据不删除 |

## 3. 架构总览

```mermaid
flowchart LR
    U["用户 / CI / cda-submit-run"] --> API["v3 API（FastAPI）<br/>鉴权 / CSRF / Scope / ETag"]
    API --> DB[("MySQL<br/>元数据 / 权威账本")]
    API --> OBJ[("MinIO<br/>Artifact 字节")]
    API --> Q["统一 DAG / Job 队列"]
    Q --> W["独立 Worker<br/>Attempt / Fencing / 失联接管"]
    W --> SB["受管 Docker 沙箱<br/>只读输入 + 独立工作区 + 资源限额"]
    SB --> SIM["Verilator + Cocotb"]
    SB --> FRM["Yosys / SymbiYosys"]
    SB --> ORFS["OpenROAD / ORFS"]
    SIM --> XML["results.xml"]
    FRM --> RPT["status / logfile"]
    ORFS --> RPT2["report_*.rpt / DEF / GDS"]
    XML --> EV["权威 Run Manifest<br/>version + checksum 证据链"]
    RPT --> EV
    RPT2 --> EV
    EV --> WEB["React + Vite 前端<br/>Projects / Designs / Canvas / Runs / Reports"]
```

关键架构约束：

- Main Graph + 三个子图（RTL Design / Verification / Debug）+ 确定性工具层，禁止多 Agent 自由对话代替工作流。
- EDA 逻辑只在 `app/tools/eda/`，不写进 LangGraph Node；业务逻辑不写进 API Controller。
- State 只存结构化小数据；RTL、日志、波形用 `ArtifactRef(uri, version, checksum)` 引用。
- LLM 输出一律用 Pydantic Structured Output 校验；`LLM_MODE=live|record|replay` 支持无 API Key 跑 CI。

## 4. 端到端工作流

1. **设计草稿与 Revision**：在 Workspace Canvas 或设计页编辑 RTL / 结构草稿，服务端 CAS 保存 Draft；提交生成不可变 Revision。
2. **验证任务与计划**：把 Design 绑定到 Verification Task，选择不可变 Plan（Simulator Profile / 工具环境 / 资源预算）。
3. **提交 Run**：`POST /api/v3/workspaces/{tenant}/{project}/{workspace}/runs` 必须固定 Design Revision 并使用 `Idempotency-Key`；缺少 Revision 返回 `409 DESIGN_BINDING_REQUIRED`，不会偷偷回退到最新草稿或仓库 golden。
4. **Worker 执行**：后台按工作区领取作业，在受管容器内运行真实 EDA 工具；输入只读、工作区独立可写，执行结束保存证据后默认回收容器。
5. **证据归档与判定**：仿真 PASS 只认原生 `results.xml` 计数；Manifest 记录工具版本、容器执行身份、产物校验和；下载与回归对比均基于不可变 Artifact。
6. **Debug 与回归**：失败样本进入 Debug 子图，补丁经 Diff、审批、验证子 Run 回归；父 Run 结论与失败证据不被改写，测试文件 checksum 变化即失败。
7. **物理设计与优化**：对通过仿真门禁的设计可进入 ORFS 流程；支持风险评审、手动局部布局、RTL 区域派生提案，以及带审批/预算/租约的物理优化 Agent；所有物理结果强制 `signoff: false`。

## 5. 界面截图与证据

> 以下图片均为仓库内既有截图，分为「早期阶段证据」与「当前界面组件渲染」。当前界面截图来自只读组件夹具渲染，仅用于展示正式组件布局与交互，不是真实业务数据或 EDA 执行结果。

### 5.1 当前界面（只读组件夹具渲染）

统一设置界面（桌面 1280px，浅色主题）：

![当前统一设置界面](screenshots/current-settings-general-1280.png)

工作区成员管理（桌面 1280px，长名称截断与角色操作）：

![工作区成员管理](screenshots/current-workspace-members-1280.png)

物理优化 Agent 抽屉（Agent / Classic 切换、版本化计划、审批前不执行工具）：

![物理优化 Agent](screenshots/current-physical-optimization-agent.png)

### 5.2 早期阶段证据（Phase 2 / 4 / 6 归档截图）

Phase 2 FIFO 结构示意画布（经典画布，含 block/port、连线与 AI Review 面板）：

![Phase 2 FIFO 结构画布](screenshots/phase2-fifo-schematic.png)

Phase 4 结构画布（浅色 / 深色，ports 与选中态）：

| 深色 | 浅色 |
|---|---|
| ![Phase 4 ports dark](screenshots/phase4-ports-dark.png) | ![Phase 4 ports light](screenshots/phase4-ports-light.png) |

| 深色（选中） | 浅色（选中） |
|---|---|
| ![Phase 4 selected dark](screenshots/phase4-selected-dark.png) | ![Phase 4 selected light](screenshots/phase4-selected-light.png) |

Phase 6 控制台（旧 v2 控制器界面，作为历史阶段证据保留）：

| 概览（深色） | 设计列表（深色） |
|---|---|
| ![Phase 6 overview dark](screenshots/phase6-overview-dark.png) | ![Phase 6 designs dark](screenshots/phase6-designs-dark.png) |

| 运行列表（深色） | 运行详情（深色） |
|---|---|
| ![Phase 6 runs dark](screenshots/phase6-runs-dark.png) | ![Phase 6 run detail dark](screenshots/phase6-run-detail-dark.png) |

> 说明：Phase 6 截图来自已退役的 v2 控制台（界面标注 `ChipDesign v2 console`），仅用于记录历史阶段；当前产品前端为 v3 Workspace 体系，不再加载 v2 页面。

## 6. 真实验收记录摘要

以下数据来自 [ACCEPTANCE_REPORT.md](../ACCEPTANCE_REPORT.md)（2026-12-08 独立验收会话）与 [PROGRESS.md](../PROGRESS.md)，均为该次执行时真实记录的文件与计数，不代表本文写作时的重新执行：

| 验收项 | 结论 | 依据 |
|---|---|---|
| 后端门禁 `scripts/verify.py` | PASS（exit 0） | `scratch/acceptance-verify.log` |
| ├ Ruff lint | PASS | 同上 |
| ├ 严格测试 `CDA_STRICT_CI=1 pytest tests -W error` | 2737 passed, 245 deselected | 同上 |
| ├ FIFO 真实仿真 | PASS `tests=7 failures=0 skipped=0` | `results.xml` 计数与 checksum |
| └ Phase 5.5 门禁（确定性 + replay 基准） | PASS | 同上 |
| 前端 typecheck / build | PASS | `scratch/acceptance-typecheck.log` / `acceptance-build.log` |
| 前端 vitest 全量 | 755 passed / 0 failed（201 suites），后续审计口径 75 files / 785 tests | `scratch/acceptance-ui-all2.json` 等 |
| 受管 Runtime 四样本闭环（MR-4） | 4/4 CLOSED_MANAGED_PASS | `scratch/mr_four_sample_evidence.json` + 8 份 `mr4_*.xml` |
| live LLM 修复闭环 | 2 样本 CLOSED_LIVE_PASS（宿主仿真，`isolation: none`） | `scratch/p5_live_evidence_*.json` + child `results.xml` |
| 真实浏览器端到端 | PASS（单样本，MinIO 直接重算 sha256） | 子 Manifest v4 + `artifacts/accept-step*.png` |
| Phase 9 / 12 / 商业 EDA | 当时 BLOCKED / NOT_INSTALLED | `scratch/acceptance-tool-probe.log` |

后续扩展阶段的真实执行记录（详见 PROGRESS.md）：

- **Phase 8–12**：覆盖率闭环、真实编译/仿真变异战役、SVA + SymbiYosys 形式验证、设计阶梯（异步 FIFO → APB → UART/SPI → AXI-Lite）、开源后端演示链路。
- **开源后端实跑**：在 `cda-eda:phase12-demo` + `ihp-sg13g2` 上真实跑通一次（综合 553 cell，后端 area/WNS/DRC 来自工具报告行），输出强制 `signoff: false`；实测版本与镜像 digest 见 [COMPAT.md](../COMPAT.md) §12。
- **ORFS / Sky130HD**：FIFO Run `101214af5756460ab40a965887228bc5` 成功（`orfs_status_OK`），归档 24 项，含 `6_final.def`、`6_final.gds` 与 `6_report.json`；物理结果为非签核。
- **物理优化 Agent**：新增 Session / Plan / Message / Trial / Event 五表与确定性 LangGraph 服务链；审批绑定版本与 checksum，预算预扣、租约 / fencing、幂等 Run ID；新 `physical-optimization-v2` 分开评价硬目标、可比性与改善，跨版本仅作诊断。
- **资源治理**：每容器 cgroup v2 资源监护线程，宿主 RAM 准入检查，按阶段把资源样本与原因事件关联到 workspace 与 run；Docker/Kubernetes 执行实例回收默认预览、`--apply` 才生效。
- **大版图预览**：HX24 顶层 5 个块、36 条连线；同一 Sky130 Run 的 `6_final.def` 为 85.54 MiB，浏览器下载字节 SHA-256 一致并显示轴测版图，解析触发 550,000 形状上限时界面显示几何截断。

## 7. 仓库结构

```text
app/
  api/            v3 HTTP 入口与历史兼容层
  agent/          LLM 客户端、Structured Output、Prompt 守卫与物理优化 Agent
  design/         Draft、Revision、绑定、Diff、模板与协作
  workflow/       LangGraph 离线工作流与统一 DAG
  scheduling/     Worker、队列、Attempt、失联恢复、资源与回收进程
  sandbox/        受管 Docker 执行、配额与回收
  tools/eda/      EDA 适配、构建、仿真、ORFS/OpenROAD、形式验证与物理分析
  persistence/    MySQL schema、迁移、账本与归档
  storage/        Artifact / MinIO 抽象
  verification/   Verification Task / Plan / Debug / 物理优化服务
web/              React + Vite 前端（Workspace Canvas、Reports、Settings）
examples/         设计 golden（fifo、apb、uart、spi、axi_lite、async_fifo、aster_rv32im 等）与缺陷样本
bench/            评测、变异与 CirFix 工具
docs/             架构、配置、运维、接口合同与专题验收文档
scripts/          维护与验收脚本
docker/           受管 EDA 镜像与部署 Compose
```

## 8. 快速开始

最短本地验证（命令与完整前提见 [README.md](../README.md) 与 [docs/runbook.md](runbook.md)）：

```bash
# 单元测试
make test PYTHON="$HOME/.venvs/cda/bin/python"

# Ruff + 严格测试 + FIFO 真实仿真 + replay 门禁
make verify PYTHON="$HOME/.venvs/cda/bin/python"

# 只跑 FIFO golden，结论以 results.xml 的 tests/failures/skipped 为准
make fifo PYTHON="$HOME/.venvs/cda/bin/python"

# 前端
npm --prefix web ci
npm --prefix web run typecheck
npm --prefix web test
npm --prefix web run build
```

本地平台开发需要 MySQL / MinIO（test profile）与 v3 API、前端 dev server，完整步骤见 [README.md](../README.md)「本地平台开发」与 [docs/runbook.md](runbook.md)。

## 9. 明确边界与未完成项

- 宿主 PATH 上没有 `yosys`、`sby`、`z3`、`openroad`、`klayout`；这些工具只在受管容器内可用（`cda-eda:formal`、`cda-eda:phase12-demo`）。未选定环境时 Formal / Synthesis / Netlist 会真实返回 `NOT_INSTALLED` 或 `SKIPPED_DEPENDENCY`。
- 开源后端链路是**演示级**，不等于 foundry 兼容性或签核结论，输出必须带 `signoff: false`。
- 真实 OIDC IdP 联调未完成；离线环境缺 `PyJWT[crypto]`，见 [BLOCKERS.md](../BLOCKERS.md) 的 `BLOCKER-008`。
- `local_token` 只允许绑定回环地址，仅用于本地开发；Compose 的 v3 容器监听 `0.0.0.0`，不能使用该模式。
- Compose 没有企业 Worker service；生产或完整演示需要单独启动 Worker。
- WebGL Renderer 仍是 `UNSUPPORTED` 占位，当前 UI 固定使用 Canvas 2D。
- 旧 v2 执行链已退役，但 `app/api/v2` 与 `app/workflow/v2` 源码仍在仓库中（历史记录更正见 [BLOCKERS.md](../BLOCKERS.md)）；产品前端不再调用 `/v2/*`。
- 前端全量测试与物理页验收记录中存在未逐项归因的既有失败项，详见 [PROGRESS.md](../PROGRESS.md) 相应小节；未放宽任何断言或证据校验。

## 10. 延伸阅读

| 文档 | 内容 |
|---|---|
| [README.md](../README.md) | 安装、配置、入口路由、验证目标与仓库结构总览 |
| [PROGRESS.md](../PROGRESS.md) | 当前状态、最近真实验收、未完成项与历史专题索引 |
| [ACCEPTANCE_REPORT.md](../ACCEPTANCE_REPORT.md) | 独立验收会话结论与真实证据索引 |
| [BLOCKERS.md](../BLOCKERS.md) | 阻塞项与解除 / 更正记录 |
| [COMPAT.md](../COMPAT.md) | 环境与工具版本锁定（含 Phase 12 实测） |
| [FRONTEND_ARCHITECTURE_AUDIT.md](../FRONTEND_ARCHITECTURE_AUDIT.md) | 前端架构审计 |
| [docs/unified-design-to-eda-acceptance.md](unified-design-to-eda-acceptance.md) | 统一 Design-to-EDA 架构与 H 阶段验收 |
| [docs/physical-evidence.md](physical-evidence.md) | 物理分析外部证据 |
| [docs/managed-compute.md](managed-compute.md) | 计算环境、远程调度与独立 Linux Runner 部署 |
| [docs/runbook.md](runbook.md) | 存储、启动、Worker、迁移、归档与排障 |
| [docs/security.md](security.md) | 鉴权、隔离、脱敏与证据安全 |
| [docs/config.md](config.md) | 环境变量权威表 |
