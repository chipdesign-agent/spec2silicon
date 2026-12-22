# ChipDesign Agent 自演化架构审计

## 判定与证据口径

审计时间 2026-12-16。HEAD 为 `fbaffea`（fix(evidence): aggregate multi-suite failure evidence and backfill status）。开始时工作树有 178 个修改、4 个删除、585 个未跟踪条目。结论适用于现场工作树。尤其是统一执行、前端和本地工具产物，未经提交不能视为 HEAD 的发布能力。审计覆盖源码、入口装配、DDL、既有工具产物和定向测试。未查询生产库记录，未改变产品代码与数据库。

**整体判定为 L2。** 系统可根据验证反馈调整 RTL 或重验任务，也能执行人工发布的版本化验证 DAG。尚无证据显示 Agent 能以真实反馈自主生成、验证、执行、选择并记住新拓扑。架构目标与产品基线见 [差距分析](self_evolving_gap_analysis.md)。

证据分三档。**S** 为源码和调用链，**T** 为本轮测试，**R** 为核对的既有运行产物。**H** 为历史报告或历史操作记录，不能替代原始产物。参考材料只用于定义目标，不证明仓库能力。[AlphaEvolve](https://deepmind.google/blog/alphaevolve-a-gemini-powered-coding-agent-for-designing-advanced-algorithms/) · [AFlow](https://proceedings.iclr.cc/paper_files/paper/2025/hash/5492ecbce4439401798dcd2c90be94cd-Abstract-Conference.html) · [ADAS](https://arxiv.org/abs/2408.08435) · [Synopsys DSO.ai](https://www.synopsys.com/ai/ai-powered-eda/dso-ai.html)

## A、B 工作流和逻辑分层

| 路径 | StateGraph、状态与生产调用链 | 拓扑、路由及恢复 |
|---|---|---|
| 旧主图 | [main.py](../../app/graph/main.py) 的 MainState、RTLDesignState、VerificationState、DebugState。CLI `scripts/run_workflow.py` 与 `app/api/workers.py` 调用 `run_workflow` | 主图与三子图固定。澄清、lint、仿真、debug 等出口预声明。可注入 checkpointer，CLI 提供 SQLite saver，普通 worker 不因此具备策略恢复 |
| v2 | [graph.py](../../app/workflow/v2/graph.py) 与 [subgraphs.py](../../app/workflow/v2/subgraphs.py) 用 WorkflowStateV2。旧 runner、CLI 和 v2 regression 调用 `run_workflow_v2` | spec、design、verify、eda、debug、finalize 固定。resume plan 可选已定义入口。编译未传 saver，递归上限随 Debug 预算。v3 的 compat route 不能当作直接运行旧图的证据 |
| v3 Debug | v3 app 装配 [unified_debug 路由](../../app/api/v3/unified_debug.py) 和 worker，进入 [DebugService](../../app/verification/debug_service.py)，调用 [unified_debug.py](../../app/agent/unified_debug.py) 的 DebugGraphState | collect、infer、apply、register 为预定义步骤。按持久化 phase 恢复，审批卡住发布。模型产出受限 RTL 修改，拓扑固定 |
| v3 已发布验证 DAG | [ide_workflows.py](../../app/api/v3/ide_workflows.py) → [workflow_service.py](../../app/verification/workflow_service.py) → [WorkflowGraph.compile](../../app/verification/workflow_models.py#L544) → workflow version。Run 经冻结输入 → [PublishedPlanService](../../app/workflow/unified/published_service.py) → [compile_published_workflow](../../app/workflow/unified/published.py#L259) → [StageScheduler](../../app/scheduling/stage_scheduler.py) → worker 和 [publication](../../app/scheduling/unified_publication.py) | 声明式 DAG，固定节点类型与已接线 runner。编译检查端口、依赖、循环、能力、冻结参数和证据解析器，生成批次。使用数据库状态、outbox 和租约恢复。生产 DAG 路径未调用 LangGraph StateGraph.compile |

A 静态图已实现，B 条件路由已实现，C 可发表 DAG 的阶段派发已实现，D 人工生成与发布工作流已实现，Agent 自主生成未见接线，E 已有人控拓扑换版，F 反馈驱动的持续拓扑改进未实现。节点目录是白名单，不会从模型输出导入 Python。边依赖与顺序可在提交新图时修改，拓扑批次可表达独立分支和有类型的汇合。动态探索和子图执行是不同概念，现有 LangGraph 只挂载预定义子图。运行钉住版本与 plan digest，新版本不改写旧 Run 的证据。

现有 Debug 与公开 DAG 分别提供局部决策和执行层能力。跨候选的 Meta Controller 目前缺失。执行 DAG 与旧 LangGraph 有业务重叠，但入口语义不同。Phase 0 先列消费者和迁移条件，不能仅凭名称删旧图。Canvas 的 `plan_rerun` 为重跑计划，不能当作通用编译器或搜索器。

## C、D 搜索表示与结构操作

RTL Design Canvas 表示模块、端口和连线。验证 Workflow Canvas 表示有类型的执行依赖。Run stage、attempt、revision 和 artifact 是执行记录。现有系统未发现能绑定候选 ID、父 ID、工作流版本、动作、评估、证据、状态指纹、成本和终止原因的独立 Strategy Search Graph。多 suite / regression 并发、Debug 父子 run、批次和恢复分别是执行能力。未见候选谱系、最优集、搜索剪枝、跨分支回溯、等价去重、跨 run 记忆复用或 Pareto 维护的生产链。

| 操作 | 现有入口、验证与执行 | 自动提出、价值评估、版本与回滚 |
|---|---|---|
| Add / Remove / Replace Node | Canvas 编辑整图，草稿校验及发布，只有合法的已接线组合能派发 | 有整图版本和旧版本固定证据，无 Agent mutation 或结果归因。恢复通过选择并绑定获准旧版本创建后续 Run |
| Reconfigure Node | Typed configs 和受限 profile/recipe。发布执行拒绝与冻结输入冲突 | 可人工改配；Agent 改 RTL 不等于修改任务配置。无候选排名 |
| Duplicate / Compose / Decompose Node | 可人工重组合法 DAG，唯一 ID 和端口契约生效。没有独立语义变换或通用子工作流组合接口 | 无自动变换、语义等价与收益评估。图文档和版本可追溯，操作语义尚未保存 |
| Connect / Disconnect / Redirect Edge | 人工编辑 `DataEdge` 与 `ControlEdge`，验证端口类型及 DAG，发布后由执行计划使用 | 已有版本边界，无 LLM 提案执行或因果评估 |
| Conditional Dependency | control trigger / gate 有契约。具体拓扑必须通过 published 编译与 runner 门禁，不应按 UI 能力推定任意条件可调度 | 无 Agent 改边提案和收益验证 |
| Parallel Branch / Join | 拓扑批次、依赖证据交接与汇合。生产并行度还受 provider、worker 和租约控制 | 手动可发表结构。独立策略并行、合并或动态 fork 未实现 |
| Feedback Loop | 发布 DAG 拒绝环。旧 Debug 有硬编码的有界回路 | 无通用可发表反馈循环。应由 Meta Controller 有界迭代启动独立 Run |

## E、G、H、I 反馈、搜索、记忆和护栏

现有 feedback 进入 Debug prompt 并影响下一份 RTL 补丁。v2 上下文从 XML 提取失败用例，v3 `DebugService` 从恢复状态取 feedback。采购可用模型或使用 replay 不更新权重。该局部改进没有策略定义、拓扑 mutation、候选选择或跨任务检索闭环。历史、日志、ArtifactRef、版本和回归对照均能追溯执行，但没有发现其作为策略经验进入后续候选排名的调用点。

独立搜索预算、探索与利用、候选排名、剪枝和语义重复检测缺失。已有最大 Debug 次数、递归上限、工具超时、容器与租约约束。幂等与 Attempt fencing 对运行有用，执行去重 key 不能替代设计状态指纹或语义等价。工具未安装、许可不足、容器失联和超时不能作为设计失效标签。建议 [两层目标架构](self_evolving_target_architecture.md) 采用有界 beam 与 Pareto 比较。

MySQL 可存策略元数据、谱系、预条件及状态，MinIO 可保存不可变提案、证据、大型观察及报告。现有 `platform_unified_*` 表保存 runs、stages、stage_edges、attempt_leases、stage_publications、工具执行和 history，验证版本存 graph_json、dag_json、checksum。输入、测试、工具配置和冻结版本复用 RunInputPin；新增搜索实体只引用它们。先用结构化索引，按 scope、设计族、约束、工具指纹查询并重新验证。无跨租户迁移默认权限。

现有硬护栏见 [编译契约](../../app/workflow/unified/published.py)、[证据](../../app/workflow/unified/evidence.py)、[发布](../../app/scheduling/unified_publication.py)、[白名单](../../app/runtime/whitelist.py)、[权限](../../app/security/authorization.py)、[租约 schema](../../app/persistence/unified_schema.py)。冻结 RTL revision、测试/参考模型与结果计数，证据需验摘要及发布权限。现有边界并非全局证明，尤其需复核不同运行入口、远端代理、许可证与硬件环境。策略域新增不可写的评估协议、搜索配额和终止条件，禁止将测试删减、评估器改版、未授权工具、更换 PDK 或超预算作为可评分动作；保留失败证据。PASS 只由确定性门禁产生。

## F、J、K、L 与验证证据

F 的逐工具接线、可比指标及环境缺口见 [能力矩阵](self_evolving_capability_matrix.md)。J 已有 [DesignCanvasPage](../../web/src/pages/DesignCanvasPage.tsx) 与 [DesignWorkflowPage](../../web/src/pages/DesignWorkflowPage.tsx) 及 [WorkflowSurface](../../web/src/components/workflow/WorkflowSurface.tsx)。保留双画布。新探索页采用只读策略树、候选表、Pareto 和 Run 链接，不把策略节点写入 RTL 图。K 按等级验收见 [差距分析](self_evolving_gap_analysis.md)。L 的四组真实评估见 [验收方案](self_evolving_acceptance_protocol.md)。

- **T** 本轮使用项目 WSL 虚拟环境，`python -B -m pytest -p no:cacheprovider -q` 跑 `test_verification_workflow_models.py`、`test_unified_published_plan.py`、`test_unified_debug.py`、`test_unified_evidence.py`、`test_orfs_parser.py`，148 passed。编译、输入钉住、证据、Debug 状态恢复及 ORFS 解析得到了本轮复测，单测不等于外部工具执行。
- **R** 本轮执行 `python -B -m pytest -p no:cacheprovider -q -rs tests/integration/test_workflow_verilator.py::test_golden_workflow_passes_with_real_evidence`，1 passed in 24.58s。测试调用真实 Verilator/Cocotb，校验结果归档和测试文件摘要。另当场读取 `artifacts/control-5a2b4f0a73574a46afea66305832e50c/fifo_fifo_results/v0001/results.xml`，7 testcase，failure / error / skipped 均为 0。查到 `artifacts/h9-final.json` 和 `artifacts/h8-advanced-summary.json`，背景与限制见 [统一验收](../unified-design-to-eda-acceptance.md)。
- **R** 当场读取本地 `scratch/unified-live-b3e9e489df33/aster-replacement-orfs-work` 下的 `6_report.json`，SHA-256 `1d08368bf106c295a411c183d2767641e32dc5c9f9e14d3a75a1172e8076ed17`。原生键的值为 area 215274、setup WS 86.781、setup TNS 0、power total 0.00252089。同目录树存在 finish 报告及 DEF/GDS。只报告原键值，未重新执行也未做跨 Run 比较或签核。
- **H** [总验收记录](../../ACCEPTANCE_REPORT.md) 有真实回归和有限 live Debug 样本；[阶段计划](../plan-extended-phases.md) 与 [历史执行基础设施审计](execution-infrastructure-audit.md) 用于定位代码。历史高级链在一套镜像中 formal 为 `NOT_INSTALLED` 且下游跳过，不能据此断言所有部署都缺工具。无本轮实跑的自主搜索或成熟度晋级证据。
