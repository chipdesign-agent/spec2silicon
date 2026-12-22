# 差距、成熟度与实施边界

## 12 个直接判断

1. 当前是有真实证据门禁的 EDA 执行和 Debug 系统，尚未形成自演化优化 Agent。
2. 最高证实 L2，适用于局部 RTL 修复和重新验证。
3. 人工 Node / Edge 管理已实现，Agent 自主变更、验证、执行和归因的闭环缺失。
4. Agent 侧已见参数和 RTL 补丁，以及预定义条件路由。执行侧允许人工发布拓扑新版本；运行中保持冻结版本。
5. 独立策略搜索、评估和下一轮选择未见生产入口。执行 DAG 和 Regression 不能当作搜索图。
6. 已有不更新权重的本次修复反馈，尚未证明外部搜索策略持续改进。
7. 现有 LangGraph、WorkflowGraph 编译器、发布和输入冻结、ArtifactStore、MySQL/MinIO、StageScheduler、attempt/outbox 以及 ORFS runner 足以起步。
8. 必要缺口是版本化策略表示、受控拓扑 mutation、搜索预算与去重、跨真实 EDA 的统一评价、候选谱系恢复及可观测的经验注入。
9. 避免第二套 Graph Runtime、重复执行记录、向量数据库、任意动态 Python 注册，以及同时引入多种搜索算法。阶段计划和运行轨迹可继续用作执行投影，避免合并到搜索状态。现有 legacy 执行入口仍有消费者，审计不建议直接删除。
10. 用现有 WorkflowGraph 加结构化变更，独立验证并钉住发布版本；最小 beam 提交候选 Run，连接 ORFS 和原生评估，写出候选与证据，再由真实结果驱动下一轮。
11. DSO.ai 类原型还缺真实 PPA 设计空间的优化策略、统一约束下的重复比较、归因、恢复与预算对照。对标只覆盖可测开源流程，工业签核和规模须独立验收。[Synopsys DSO.ai](https://www.synopsys.com/ai/ai-powered-eda/dso-ai.html)
12. 拓扑校验、去重、并发、失败分类、追溯与跨设计经验可由软件实现。适用库、角与 PDK、约束和功耗活动、商业许可、FPGA 设备、checker、等价证明与工业 QoR 数据依赖真实环境。统计优越性需要实验。

## 成熟度验收证据

| 等级 | 代码及调用链 | 测试、真实执行证据 | 缺口与未验证假设 |
|---|---|---|---|
| L0 | main.py → verify subgraph，v3 阶段发布链 | T workflow_models / evidence；R FIFO XML 7/0/0 | 只覆盖取样环境，不外推全部适配器 |
| L1 | main/v2 条件路由及 v3 编译批次 → StageScheduler | T published_plan；H 高级链对 NOT_INSTALLED 的依赖阻断 | 任意控制节点、远端和全部类型未验证 |
| L2 | v2 context 和 v3 DebugService → infer / apply → child verification，确定性结果归档 | T unified_debug；H live/replay 自动修复、真实回归；R 样本 XML，未重跑 live | 工具失败不会被误打为 RTL 失败的范围需逐入口复核 |
| L3 | 人工版本化 WorkflowGraph 和 renderer/编辑器，未见 Agent 发布工作流链 | T 仅验证既有编译器；无自主拓扑实跑 | 需证明至少一项自主变更通过契约并执行成功 |
| L4 | 已有多个可评分 EDA adapter 与 Run | T ORFS parser；R 单点 PPA；无多候选择优实验 | 缺预算化探索、真实可比指标、硬门禁和剪枝 |
| L5 | 有 MySQL/MinIO、execution recovery；策略记忆未实现 | T Debug phase 恢复；H Run 接管。无策略经验跨任务实验 | 去重、恢复、检索和迁移经过干预对照才能确认 |
| L6 | 未见受保护的搜索策略版本及受控自调优入口 | 无专项测试或真实运行 | 先验证 L5，再在同一锁定评估协议下对搜索策略做受控 A/B |

详细证据路径见 [审计](self_evolving_agent_audit.md)。优先级是先验证 L3 和 L4 的最小闭环，再把 L5 作为可独立验收的工程阶段。安全约束不随等级开放。
