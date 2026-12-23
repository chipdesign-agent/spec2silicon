<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-white.png">
    <img src="docs/assets/logo-black.png" alt="ChipDesign Agent logo" width="76">
  </picture>
</p>

<h1 align="center">ChipDesign</h1>

## English

**ChipDesign** is a browser-based EDA workbench that covers RTL design, verification and physical implementation in one environment: a 2D/3D RTL block canvas, a DEF/GDS layout viewer, a versioned DAG flow engine with selectable EDA tools, and an AI copilot that works from the current canvas selection and the project's real run reports.

### RTL canvas

- Module hierarchy tree plus a block/net diagram canvas with 2D/3D switching; every view is pinned to a specific RTL revision.
- Inspect driver/load, bus bit mapping and cross-hierarchy traces directly on the canvas to locate signal sources and loads.
- Select a block or net and ask the copilot how to improve the design; the request carries the selected hierarchy, revision and connectivity, so the answer refers to real signals and structure instead of a generic checklist.

![RTL canvas design workbench](docs/screenshots/rtl-canvas.png)

### Physical design viewer

- Load a full-chip DEF/GDS (tested with 109k shapes) and inspect it in 2D or 3D with layer visibility, view presets, measurement and box selection; large layouts are rendered with tile aggregation.
- Inspect placement, routing, layers and instance properties; compare runs and open the layout analysis panel for the current run.
- Box-select cells, nets or wires on the layout to request physical changes. Proposals are versioned, require approval before execution and are bounded by budget. Open-source ORFS results are marked `signoff: false`.

![Physical design 3D layout view](docs/screenshots/physical-design-3d-view.png)

### Full IC flow with selectable EDA tools

- Specification, RTL revisions, simulation, formal/lint, synthesis, coverage and place-and-route are orchestrated as an editable DAG; every run is pinned to a workflow version and a design revision so it can be traced afterwards.
- Tools are registered by capability and chosen per stage — simulator, formal solver, synthesizer, P&R backend — so tools can be swapped per task without rewriting the flow. Preflight reports `NOT_INSTALLED`, `LICENSE_UNAVAILABLE` or `UNSUPPORTED` instead of passing silently.
- EDA jobs are queued uniformly and run in isolated containers with CPU, memory and process limits (3 concurrent by default, hard cap 32), with cancellation, retry and takeover when an executor is lost. Memory usage and OOM events are visible in real time.

### AI analysis over run reports

- All evidence comes from tool-generated reports: Cocotb `results.xml`, coverage `coverage.dat`, `sby` status/log and OpenROAD `report_*.rpt`; reports and artifacts are immutable and checksummed.
- A failed simulation is first attributed to design, test or environment, then a fix is proposed; after approval a child regression run is created while the failed parent and its evidence are preserved.
- Across runs, the copilot reads existing reports to iterate on the design: candidate workflow improvements are previewed and checked before adoption, and physical optimization proposals are versioned, budgeted, approvable and cancellable. AI cannot modify acceptance criteria or change a workflow that is currently executing.

### Current limitations

- This is not a signoff tool; open-source back-end and physical optimization results are marked `signoff: false`.
- Simulation pass/fail is determined only by the result file the simulator actually produces. Formal verification, lint, synthesis and back-end results cannot replace it.
- SSO integration, commercial EDA license environments and cluster deployment are not finished yet.

For the full overview see [docs/project-intro.md](docs/project-intro.md); for development, run and deployment instructions see [DEVELOPMENT.md](DEVELOPMENT.md).

---

## 中文

**ChipDesign** 是浏览器里的 EDA 工作台，把 RTL 设计、验证与物理实现放在同一环境：2D/3D RTL 框图画布、DEF/GDS 版图可视化、带可切换 EDA 工具链的版本化 DAG 流程引擎，以及能结合画布当前选中对象和真实运行报告工作的 AI Copilot。

### RTL 画布

- 左侧模块层次树 + 中间框图/连线画布，支持 2D/3D 切换；每个视图固定对应某一版 RTL revision。
- 可在画布上查看 driver/load、总线 bit mapping 和跨层次 trace，直接定位信号来源与负载。
- 选中模块或连线即可向 Copilot 提问如何改进；请求自动带上当前层次、revision 和连接关系，回答针对实际信号与结构，而不是泛泛而谈。

![RTL Canvas 设计工作台](docs/screenshots/rtl-canvas.png)

### 物理设计可视化

- 加载整芯片 DEF/GDS（已实测 109k shapes），支持 2D/3D 视图、分层显隐、视角预设、测量与框选；大版图按 tile 聚合渲染。
- 查看布局、布线、层分布和实例属性，支持运行间对比与当前 run 的版图分析面板。
- 可在版图上框选 cell/net/wire 直接提出物理修改请求，方案有版本记录，执行前需审批并受预算限制。开源 ORFS 后端结果标注 `signoff: false`。

![物理设计 3D 版图视图](docs/screenshots/physical-design-3d-view.png)

### IC 全链路与 EDA 工具动态选择

- 从规格、RTL revision 到仿真、形式验证/lint、综合、覆盖率、布局布线，全部编排为可编辑 DAG；每次运行都绑定工作流版本与设计 revision，结果可追溯。
- 工具按能力注册、按阶段选择：仿真器、形式求解器、综合器、布局布线后端可以按任务切换，不必改流程定义。预检缺工具、缺许可证或不支持能力时明确返回 `NOT_INSTALLED` / `LICENSE_UNAVAILABLE` / `UNSUPPORTED`，不会静默通过。
- EDA 任务统一排队，在受管容器中限制 CPU、内存与进程数（默认 3 并发，上限 32），支持取消、重试与执行节点失联接管；内存占用和 OOM 情况可实时查看。

### 基于运行报告的 AI 分析与迭代

- 证据全部来自工具报告：Cocotb `results.xml`、覆盖率 `coverage.dat`、`sby` status/log、OpenROAD `report_*.rpt`；报告与产物不可变、带 checksum。
- 仿真失败先做归因（设计缺陷、测试问题或环境故障），给出修复提案；审批后派生验证子运行回归，原失败记录与证据保留。
- 跨运行读取已有报告做迭代：候选工作流改进先预览并校验再采用，物理优化方案版本化、受预算约束、可审批、可取消。AI 不能修改验收标准，也不能改动正在执行的工作流。

### 目前的限制

- 这不是签核工具，开源后端和物理优化的结果都标注 `signoff: false`。
- 仿真是否通过，只看仿真器实际产出的结果文件。形式验证、lint、综合和后端结果都不能代替它。
- 单点登录联调、商业 EDA 许可环境、集群部署还没有完成。

更完整的说明见 [docs/project-intro.md](docs/project-intro.md)，开发、运行与部署说明见 [DEVELOPMENT.md](DEVELOPMENT.md)。
