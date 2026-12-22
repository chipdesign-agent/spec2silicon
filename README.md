<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-white.png">
    <img src="docs/assets/logo-black.png" alt="ChipDesign Agent logo" width="76">
  </picture>
</p>

<h1 align="center">ChipDesign Agent</h1>

## 中文

一个做芯片 RTL 设计与验证的工作台。写需求、写 RTL 和测试、跑仿真、查问题、做物理实现，都可以在这里完成，AI 在各个环节提供辅助。

### 设计工作台

主界面是 RTL Canvas。左边是设计结构树，中间是模块与连线画布，支持 2D/3D 切换。版本、任务、运行、报告和物理实现等内容，都在同一套页签里查看。

右侧的 AI Design Copilot 会跟随你当前选中的对象。查问题时不用反复说明在看哪个模块、哪一版设计。

![RTL Canvas 设计工作台](docs/screenshots/rtl-canvas.png)

在 Implementation 页签可以加载最终版图，用 3D 视角查看，支持分层显隐、视角切换、测量和框选。Copilot 会结合当前这次运行和设计版本，列出风险点和相关证据。

![物理设计 3D 版图视图](docs/screenshots/physical-design-3d-view.png)

### AI 能帮什么

- **查失败**：仿真没过时，先归因，再给出修改建议。你审批后在子运行里回归验证，原来的失败记录会保留。
- **物理优化**：可以持续对话着调。方案有版本记录，执行前需要审批，受预算限制，也可以中途取消。
- **改进流程**：根据历史运行记录生成候选工作流，先给你预览，通过检查后才能采用。参数试验按固定规则决定是否推广，可以回退。

AI 不能修改验收标准，也不能改动正在执行的工作流。

### 工作流与任务调度

设计流程用可编辑的 DAG 图来编排，没有依赖关系的步骤可以并行。每次运行都固定使用某一版流程图和设计，方便事后追查。

EDA 任务统一排队，支持取消、重试和失联接管。执行环境相互隔离，限制 CPU、内存和进程数，默认最多同时开 3 个容器（上限 32）。内存占用和 OOM 情况可以实时看到。清理执行实例时会先列出清单，确认后才动手。

任务可以跑在本地、独立的 Linux 节点或远程 EDA 服务上。集群节点目前只有模板，还没有部署。

### 接入 EDA 工具

仿真、形式验证、综合、覆盖率、后端等工具通过配置选择，同类工具可以替换。如果工具没装、没有许可证或不支持某项功能，系统会直接报出来，不会当作成功处理。

### 目前的限制

- 这不是签核工具，开源后端和物理优化的结果都标注 `signoff: false`。
- 仿真是否通过，只看仿真工具的实际输出。形式验证、静态检查、综合和后端结果都不能代替它。
- 单点登录联调、商业 EDA 许可环境、集群部署还没有完成。

更完整的说明见 [docs/project-intro.md](docs/project-intro.md)，开发、运行与部署说明见 [DEVELOPMENT.md](DEVELOPMENT.md)。

### 许可证

本项目采用 [MIT License](LICENSE) 开源。界面中用于标识 EDA 厂商的第三方商标 logo（位于 `web/public/brand/`）不包含在 MIT 许可内，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

---

## English

A workbench for chip RTL design and verification. Writing requirements, RTL and tests, running simulation, investigating issues and doing physical implementation all happen here, with AI assistance at each step.

### Design workbench

The main view is the RTL Canvas. The design structure tree is on the left; the block-and-net canvas is in the center, with 2D/3D switching. Revisions, tasks, runs, reports and physical implementation are all available in the same tab strip.

The AI Design Copilot on the right follows the object you currently have selected. When investigating an issue, you don't need to repeat which module or which design revision you are looking at.

![RTL Canvas design workbench](docs/screenshots/rtl-canvas.png)

In the Implementation tab you can load the final layout and inspect it in 3D, with per-layer visibility, view switching, measurement and box selection. The Copilot lists risk findings and related evidence for the current run and design revision.

![Physical design 3D layout view](docs/screenshots/physical-design-3d-view.png)

### What AI can help with

- **Failure triage**: when simulation fails, it first attributes the cause and then proposes a fix. After your approval, the fix is regressed in a child run; the original failure record is preserved.
- **Physical optimization**: iterate through ongoing conversation. Proposals are versioned, require approval before execution, are bounded by budget, and can be cancelled mid-way.
- **Workflow improvement**: candidate workflows are generated from run history and shown as a preview; they can only be adopted after checks pass. Parameter experiments are promoted by fixed rules and can be rolled back.

AI cannot modify acceptance criteria or change a workflow that is currently executing.

### Workflows and task scheduling

Design flows are edited as DAG graphs; steps without dependencies can run in parallel. Every run is pinned to a specific workflow version and design so it can be traced afterwards.

EDA jobs are queued uniformly, with cancellation, retry and takeover when an executor is lost. Execution environments are isolated with CPU, memory and process limits; by default at most 3 containers run concurrently (hard cap 32). Memory usage and OOM events are visible in real time. Cleaning up execution instances lists the inventory first and only acts after confirmation.

Jobs can run locally, on standalone Linux nodes or on remote EDA services. Cluster executors currently have templates only and are not deployed yet.

### EDA tool integration

Simulation, formal verification, synthesis, coverage and back-end tools are selected through configuration; tools in the same category can be replaced. If a tool is not installed, has no license, or does not support a capability, the system reports it directly instead of treating it as success.

### Current limitations

- This is not a signoff tool; open-source back-end and physical optimization results are marked `signoff: false`.
- Simulation pass/fail is determined only by what the simulation tool actually outputs. Formal verification, lint, synthesis and back-end results cannot replace it.
- SSO integration, commercial EDA license environments and cluster deployment are not finished yet.

For the full overview see [docs/project-intro.md](docs/project-intro.md); for development, run and deployment instructions see [DEVELOPMENT.md](DEVELOPMENT.md).

### License

This project is released under the [MIT License](LICENSE). Third-party vendor logos used in the UI to identify EDA tools (under `web/public/brand/`) are not covered by the MIT License; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
