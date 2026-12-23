# ChipDesign Agent 项目介绍

> 仓库：<https://github.com/chipdesign-agent/spec2silicon>
>
> 本文从**产品能力**角度介绍 ChipDesign Agent，不涉及技术栈与具体实现；功能背后的执行记录与验收口径见 [PROGRESS.md](../PROGRESS.md)、[ACCEPTANCE_REPORT.md](../ACCEPTANCE_REPORT.md)、[BLOCKERS.md](../BLOCKERS.md)。

## 1. 产品定位

ChipDesign Agent 是一个面向数字芯片前端设计与验证的 **AI 工作台**。它把「写需求 → 写 RTL → 写测试 → 跑仿真 → 查失败 → 修 RTL → 再回归」这条链路做成一条**可编排、可迭代、可追溯、可管控资源**的产品化流水线：

```text
自然语言需求 / 规格
      ↓
设计草稿与版本（每次提交都是不可变版本，可对比、可恢复）
      ↓
验证任务与验证计划（冻结设计版本与验证条件）
      ↓
可迭代 DAG 工作流（按依赖编排阶段，失败驱动自动迭代）
      ↓
真实 EDA 工具执行（在受管环境中调度、限额、可观测）
      ↓
原生工具结果 → 权威证据与校验和 → 回归 / 调试 / 物理设计
      ↓
可交付、可审计的已验证工程
```

它要解决的核心问题有三个：

- **结果可信**：PASS 只能来自真实 EDA 工具产生的原生结果，不能靠退出码或模型自评；失败版本与历史证据永不覆盖。
- **过程可控**：谁在跑、跑了什么版本、占了多少资源、为什么失败，全部可查、可追溯、可停可重试。
- **工具可换**：仿真、形式验证、综合、网表、覆盖率、后端等 EDA 能力可以按需启用、停用或替换，不把某一家工具写死。

## 2. 功能全景

| 功能域 | 能做什么 |
|---|---|
| 设计工作台 | 自然语言/图形化创建设计；结构画布与 RTL 画布；草稿自动保存、冲突检测、不可变版本、历史对比与恢复；多人协作与评论 |
| 验证编排 | 一个设计对应多个验证任务；每个任务有多个不可变验证计划；按计划多次提交运行，结果可横向对比 |
| **DAG 自迭代图** | 可视化编排阶段依赖；失败自动进入调试迭代；根据历史运行生成改进后的候选工作流图；物理设计做配对策略试验并按固定规则自动晋升 |
| **EDA 资源调度** | 统一队列与租约、失联接管、取消/重试；执行环境隔离与 CPU/内存/进程数限额；资源监控、内存准入、OOM 归因；并发上限与自动回收；支持本地、独立 Linux 节点与远程 EDA 提供方 |
| **灵活 EDA 插拔** | 以「能力」注册工具与流程配置；仿真器配置、工具注册、流程版本均可按需增删改；运行前预检、能力浏览、缺失时明确返回不可用 |
| 证据与回归 | 原生结果判定、权威运行清单、产物版本与校验和、回归基线对比、多套件失败聚合、项目回收站前校验 |
| 物理设计与优化 | 版图与 GDS 浏览器预览、自动对比；物理风险评审与外部报告证据；局部布局（内边距/阻挡/移动/宏）；RTL 区域修改提案；物理优化 Agent 与策略试验（演示级，不签核） |
| 企业治理 | 空间/项目/工作区、角色与成员、登录与单点认证、审计、服务令牌、模型连接与租户策略、项目归档与恢复 |

## 3. DAG 自迭代图

这是产品的核心体验：**工作流不是一条写死的直线，而是一张会根据运行结果自我修正的图**。分四层实现「自迭代」，每层都不允许模型越权修改验收标准或执行中的图：

### 3.1 可编辑的工作流 DAG

- 每个验证任务有独立的工作流图，阶段之间按依赖连线，支持并行、汇合与条件接入。
- 图为版本化对象：草稿可反复编辑，发布后成为不可变版本；每次运行都绑定**冻结的图版本 + 冻结的设计版本**。
- 阶段来自已登记的可用能力（如仿真、形式验证、综合、网表、覆盖率等），未知能力与未授权变更在发布前被拒绝。
- 运行中每个阶段独立记录状态、产物与失败原因，支持取消、重试、断点恢复与执行节点失联后接管。

### 3.2 失败驱动的调试迭代闭环

- 阶段失败（仿真不通过、形式验证失败、工具缺失等）会进入结构化失败归因，区分设计缺陷、测试问题、环境故障与接口变更需求。
- 调试 Agent 基于失败证据生成修复提案并展示差异，人工审批后才派生新的设计版本并创建验证子运行。
- 子运行回归通过才关闭问题；**父运行的失败结论、原始证据与测试基线保持不变**，测试文件被改动即判失败。
- 整个过程保留父子关系、提案版本与审批记录，可回放每一步。

### 3.3 历史驱动的图演化（自迭代工作流）

- 基于同一设计、同一任务下**已归档的真实运行历史**，系统可生成候选工作流图：在保持既有阶段与依赖不变的前提下，有限度地新增已登记阶段或调整编排。
- 候选只以「预览」形式返回，附带所参考的历史证据、生成策略与排序依据；**预览不保存、不发布、不启动 EDA**。
- 候选必须通过图编译、发布前预检与拓扑去重才能被采纳；采纳仍走草稿版本与冻结计划绑定，保留原图与历史。
- 历史中的工具缺失、超时、取消不会被当作设计失败统计；模型只提出增量候选，不能改测试、不能改验收条件、不能改执行中图。

### 3.4 受控的策略试验与自动晋升（自演化）

- **配对策略试验**：针对已通过真实仿真验证的固定设计版本，自动安排成对的后端参数试验（多轮、交替顺序、固定预算与时限），每轮结果都基于工具原生报告与不可变镜像摘要。
- **固定规则晋升**：晋升条件由服务端规则确定（例如结果齐全、可比较条件一致、无违规、指标不退化且核心指标达到预设改善幅度），**模型不能修改规则，也不能决定 PASS**。
- **作用域与回退**：晋升只作用于当前工作区、当前设计版本与同一比较范围；旧策略版本、失败试验与全部证据保留，可恢复对照。
- **物理优化 Agent**：以持续对话方式评审历史证据、提出问题与候选方案、编辑版本化优化计划、绑定验证运行、提交审批后派发试验；具备预算预扣、租约与幂等保护，取消后停止后续派发。
- **边界**：每个会话有轮次、候选数、并发、时长与用量上限；物理试验输出永远是演示级，不构成签核结论。

## 4. EDA 资源调度

EDA 作业又重又慢、工具许可证与算力昂贵，产品把「调度与资源」作为一等能力：

### 4.1 作业调度

- **统一队列**：按工作区领取作业，提交幂等；每次运行对应明确的执行记录与执行身份。
- **租约与接管**：执行节点续约心跳，失联或超时后自动接管或重新派发；取消、重试、失败重入都有明确状态。
- **阶段级调度**：DAG 中各阶段按依赖就绪后独立派发；并行与汇合由依赖关系决定，而不是一把梭全跑。
- **执行账本**：哪些作业在哪个环境、哪个版本、花了什么资源、结果如何，都有账可查，重启后能对账恢复。

### 4.2 隔离与资源上限

- 每个作业在受管隔离环境中执行：输入只读、工作区独立可写、结果单独归档。
- 可按运行配置 **CPU、内存、进程数上限**；资源类失败与工具本身退出码严格区分。
- 并发受控：默认最多 3 个受管执行容器（硬上限 32），创建前先回收已退出容器，达上限直接拒绝，避免无上限起临时容器。
- 清理只针对本项目受管对象，支持先预览后执行；不会做全局清理，也不会动存储与部署容器。

### 4.3 实时资源可观测

- 运行中持续采集内存使用、限制、峰值、交换、压力、OOM 计数与 CPU，并估算接近内存上限的剩余时间。
- 宿主内存准入检查：预计超额时提前拦截并记录原因，而不是等系统卡死。
- 退出后核对容器 OOM / 外部终止事件，避免把环境问题误判成 RTL 缺陷。
- 任务总览实时展示 RAM、CPU、压力、剩余时间、风险与近期异常，按阶段关联到工作区与运行。

### 4.4 多种执行目标

- **本地受管执行环境**：开箱即用的开发与演示路径。
- **独立 Linux 执行节点**：把重型 EDA 作业放到独立节点，由主站统一派发、授权与回账。
- **远程 EDA 提供方**：注册远程执行提供方、执行版本与调度信息，按统一协议接入。
- **容器集群执行节点**：已提供调度与回收能力模板（先创建挂起任务、写好账本再放行，按周期预览并回收），当前尚未部署为默认路径。
- **执行实例核算与回收**：独立的周期回收入口默认只预览清单，显式确认才执行；作业日志、租约、终态与本地日志核对通过才允许回收。

## 5. 灵活 EDA 插拔

产品的目标不是绑定一套工具链，而是让 EDA 能力像插件一样按环境、按项目、按阶段插拔：

### 5.1 能力注册与配置

- **工具注册中心**：登记每个 EDA 工具的可用能力、版本、阶段权限与环境要求；配置入口集中在设置页，可浏览、编辑、预检。
- **验证流程配置（Profile）**：把「用哪些阶段、用哪个工具版本、资源上限、附加阶段权限」打包成版本化配置；每次运行固定一个配置版本，保证结果可复现。
- **仿真器配置**：集中管理不同仿真器配置的能力、就绪状态与本机探测结果，提交前给出预检反馈，避免跑到一半才发现不可用。
- **流程发布与编排**：工作流阶段只允许引用已登记、已批准的能力；未登记或未授权阶段在发布前就会被拦住。

### 5.2 可替换、可降级、可如实报告

- **工具可替换**：仿真、形式验证、综合、网表、覆盖率、变异测试、后端等类别下可并存多个工具适配，选择哪个由配置决定，不写死在业务逻辑里。
- **远程与本地一致接入**：本地受管环境、独立节点与远程提供方使用同一套能力描述与证据口径，换后端不换用法。
- **缺失即如实返回**：工具未安装、许可证不可用、能力不支持时，阶段明确返回 `NOT_INSTALLED` / `LICENSE_UNAVAILABLE` / `UNSUPPORTED`，绝不降级伪造成功；可选阶段缺失标为依赖跳过，不会假装跑过。
- **工具链打包与锁定**：支持按环境准备固定工具链包并锁定版本，减少「本机能跑、换机就挂」的问题。

### 5.3 插拔不影响证据口径

- 不管插拔了哪套工具，判定规则不变：仿真 PASS 只认真实仿真工具的原生结果与用例计数；覆盖率、变异、形式证明、面积时序数据只认工具原生报告。
- 形式验证、静态检查、综合或后端结果**不能替代仿真 PASS**；开源后端链路始终标注演示级、非签核。

## 6. 其他应用功能

### 6.1 设计管理

- 设计与版本：草稿自动保存、冲突检测、不可变版本、版本对比与恢复；提交运行必须绑定明确版本，不会偷偷用最新草稿或示例。
- 双画布：结构画布管理模块/端口/连线与分层下钻；RTL 画布支持源码与结构联动、版本跳转与区域选择 Copilot。
- 协作：评论、提案、区域分析、模板与草图生成，以及从提案到新版本的审批链路。

### 6.2 证据、回归与归档

- 每次运行产出权威运行清单：工具版本、执行身份、产物列表、大小与校验和。
- 产物版本化下载与校验；回归对比基于固定基线，区分新失败与历史失败。
- 多套件失败证据聚合与补全；失败样本、失败运行、旧版本全部保留，不覆盖历史。
- 项目支持归档、回收站与恢复；归档前校验权威存储回读与校验和，未结束的执行或未释放的租约阻止归档；不提供永久删除。

### 6.3 物理设计与优化（演示级）

- 版图查看器支持大版本图元渲染与自动对比，支持局部选区、密度与走线诊断摘要。
- 物理风险评审支持上传外部报告作为证据（保留来源、上传者、时间、校验和与版本），不把附件自动当作签核证据。
- 手动与 Agent 提案式局部布局：内边距、阻挡、移动、宏固定，确认后独立重跑并对比变化。
- 物理优化 Agent 与策略试验：见 §3.4；所有物理输出强制标注非签核。

### 6.4 治理与安全

- 空间 / 项目 / 工作区三级边界，角色与成员管理，服务令牌配额与危险操作二次确认。
- 登录支持企业单点认证与仅回环可用的本地开发登录；会话、跨站请求防护、权限范围与审计完整。
- 个人模型连接与组织模型分离，测试通过才可设为默认；凭据加密保存、接口脱敏、日志不泄露。
- 不硬编码密钥、许可证地址或厂商路径；命令执行走白名单与参数数组，模型不能构造任意命令。

## 7. 界面截图与证据

> 以下两张截图来自运行中的产品实例，分别展示 RTL 设计画布与物理设计验证阶段的 3D 版图视图；物理设计结果标注为非签核演示级，截图中的版图与指标仅代表该次运行。

### 7.1 RTL Canvas：设计工作台

![RTL Canvas 设计工作台](screenshots/rtl-canvas.png)

- 顶部页签串联 Overview / Block Diagram / Files / Revisions / Tasks / Runs / Reports / Implementation，覆盖从设计、版本、任务、运行到报告与物理实现的完整链路。
- 左侧结构树按类型列出模块、逻辑、计数器、存储与端口；画布中显示区块与连线关系，支持分区、缩放、拟合与 2D/3D 切换。
- 右侧 AI Design Copilot 随选中对象联动：截图选中一条网络，展示位宽、方向、连接关系与局部建议（位宽检查、复位处理检查、时序改进建议、解释该模块、检查逻辑依赖），并可发起「请求修改」。
- 底部状态栏显示当前作用域的块与连线数量、结构版本与语义校验和，草稿与版本状态一目了然。

### 7.2 物理设计验证阶段：3D 版图视图

![物理设计 3D 版图视图](screenshots/physical-design-3d-view.png)

- 进入物理设计的 Implementation 页签，加载最终版图数据并以 3D 视角查看：界面显示已加载与已绘制图元数量（截图约 10.9 万个形状的采样渲染规模），支持 Top / Iso / Front / Side 等视角切换与视图复位。
- 左侧工具栏提供框选、测量、坐标定位等查看能力；图层面板按层列出形状、顶点、线/孔数量，可逐层显隐。
- 右侧 AI Design Copilot 绑定当前运行与设计版本：展示运行指标与风险发现条数、外部证据（可附加报告）、评审范围与「解释 / 请求修改」入口，支持只读评审与基于证据的优化请求。
- 底部状态栏明确标注 `ORFS · signoff: false`，表明物理结果为演示级、非签核；页面同时提供 PPA / 检查与归档产物入口。

更早阶段的画布与控制台截图仍保存在 `docs/screenshots/` 目录中作为历史记录。

## 8. 真实执行记录摘要

以下数据来自 [ACCEPTANCE_REPORT.md](../ACCEPTANCE_REPORT.md)（2026-12-08 独立验收会话）与 [PROGRESS.md](../PROGRESS.md) 中记录的真实执行结果，不是本文写作时的重新执行：

| 验收项 | 结论 |
|---|---|
| 后端质量门禁（静态检查 + 严格测试 + 真实 FIFO 仿真 + 确定性/replay 门禁） | 通过；严格测试 2737 项通过，FIFO 真实仿真 7 项用例 0 失败 |
| 前端类型检查 / 生产构建 / 组件测试 | 通过；全量测试 755 通过、0 失败（后续审计口径 785 项通过） |
| 受管环境四样本调试闭环 | 4/4 关闭，父运行失败结论与证据保持不变 |
| Live 模型修复闭环 | 2 个样本通过（宿主环境执行，明确标注隔离级别） |
| 真实浏览器端到端走查 | 单样本通过，报告校验和经权威存储独立重算一致 |
| 当时未安装的工具能力（形式验证 / 综合 / 演示后端 / 商业仿真） | 如实记录为阻塞/未安装，未冒充通过 |

后续阶段的真实记录（详见 PROGRESS.md）：

- 开源 ASIC 后端链路在开源工艺平台上真实跑通一次（综合 553 cell，面积 / WNS / DRC 来自工具报告），输出强制标注演示级、非签核。
- 物理设计运行完成并归档布局结果与 GDS，物理指标为演示级；支持大版图预览与自动对比。
- 物理优化 Agent 完成持久化、审批绑定校验和、预算与租约、双审批、幂等运行与取消等验证。
- 资源监护、宿主内存准入、容器 OOM 归因与执行实例回收完成单元与集成验证；集群执行节点尚未部署。

## 9. 适用场景与明确边界

**适用场景**

- 教学与实验：用小模块走完需求 → 设计 → 验证 → 调试 → 回归全流程。
- 小型 IP 快速迭代：版本化设计、自动验证编排、失败自动调试与回归。
- 团队验证平台：统一证据口径、资源治理、工具按环境插拔、企业协作与审计。
- 物理设计探索：在演示级流程上做参数/局部布局探索与策略对照。

**明确边界**

- 本项目**不是签核工具**：仿真 PASS 是交付门槛；形式验证、静态检查、综合与后端结果不能替代仿真 PASS；开源后端与物理优化结果始终标注 `signoff: false`。
- 真实单点登录联调、商业 EDA 许可环境、集群执行节点部署等依赖外部条件的项尚未完成，仓库以阻塞项如实记录，不伪造成功。
- 部分前端与物理页验收存在已记录但未逐项归因的既有失败项，详见 PROGRESS.md；未放宽任何断言或证据校验。

## 10. English Overview

**ChipDesign Agent** is an AI workbench for digital chip front-end design and verification. It turns a natural-language requirement into a verifiable engineering result: design drafts and immutable revisions → verification tasks and plans → a self-iterating DAG workflow → real EDA tools running in managed, resource-limited environments → tool-native results, logs and waveforms archived as auditable evidence.

### Key capabilities

- **Self-iterating DAG workflows** — editable, versioned workflow graphs; failure-driven debug-and-regression loops that never overwrite failed evidence; history-driven candidate graph evolution (preview only, adopted through normal versioning); bounded paired policy experiments with rule-based promotion; a physical optimization agent with versioned plans, approvals, budgets and cancellation.
- **EDA resource scheduling** — unified queue, leases and takeover on lost executors, cancel/retry, execution ledger; isolated execution with CPU/memory/process limits; default concurrency cap (3 managed containers, hard cap 32) with automatic reclaim; real-time resource monitoring, host memory admission and OOM attribution; local, standalone Linux node, remote EDA provider and cluster executor targets.
- **Pluggable EDA tools** — capabilities and tools are registered and configured rather than hard-coded: tool registry, versioned verification profiles, simulator profiles, per-run pinned versions, preflight checks, replaceable tools per category, and honest `NOT_INSTALLED` / `LICENSE_UNAVAILABLE` / `UNSUPPORTED` results when tools or licenses are missing.
- **Evidence and regression** — simulation PASS only from real tool-native results and counts; authoritative run manifests with checksums; versioned artifacts, baseline regression comparison, multi-suite failure aggregation; archive/recycle-bin with integrity verification before archival.
- **Physical design and optimization (demo-grade, non-signoff)** — 3D layout viewer with layer control and auto-comparison; risk review with external report evidence; local placement operations; RTL region proposals; physical optimization agent and paired strategy experiments. All physical outputs are marked `signoff: false`.

### Screenshots

- **RTL Canvas** (`screenshots/rtl-canvas.png`) — design workbench block canvas with structure tree, block/net relationships and the AI Design Copilot.
- **Physical design 3D view** (`screenshots/physical-design-3d-view.png`) — 3D layout view of the final DEF in the implementation stage, with layer panel, AI Design Copilot and `ORFS · signoff: false`.

> This project is not a signoff tool. Formal, lint, synthesis and back-end results never replace simulation PASS. Unfinished items (real SSO integration, commercial EDA licenses, cluster executor deployment) are tracked honestly in BLOCKERS.md.

## 11. 延伸阅读

| 文档 | 内容 |
|---|---|
| [README.md](../README.md) | 安装、配置、运行与开发说明 |
| [PROGRESS.md](../PROGRESS.md) | 当前状态、最近真实验收、未完成项与历史专题索引 |
| [ACCEPTANCE_REPORT.md](../ACCEPTANCE_REPORT.md) | 独立验收结论与证据索引 |
| [BLOCKERS.md](../BLOCKERS.md) | 阻塞项与解除 / 更正记录 |
| [docs/architecture/workflow_evolution_preview.md](architecture/workflow_evolution_preview.md) | 工作流演化预览与有限范围策略试验 |
| [docs/architecture/self_evolving_target_architecture.md](architecture/self_evolving_target_architecture.md) | 自演化搜索与策略晋升的目标架构 |
| [docs/physical-evidence.md](physical-evidence.md) | 物理分析外部证据 |
| [docs/managed-compute.md](managed-compute.md) | 计算环境与远程执行提供方部署 |
