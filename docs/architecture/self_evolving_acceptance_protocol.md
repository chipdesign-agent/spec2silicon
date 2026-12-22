# 自演化优化验收协议

## 基线和冻结输入

第一阶段用仓库同步 FIFO 固定 revision，复用七项 Cocotb golden 测试。第二阶段与跨设计保留组使用已验证且许可允许公开复现的 Aster RV32IM revision，先补齐并冻结可比较的功能验证 suite。任何第三个设计须独立批准，禁止从保留组搜结果反哺训练或预调策略。

每个实验写入 manifest，包含设计文件和依赖摘要、reference/testbench/expected count、clock 与 I/O/SDC、PDK 和 Liberty 摘要、stage、corner、ORFS/Yosys/OpenROAD/Verilator 镜像 digest、CPU/RAM/并发、seed、版本、LLM 模型标识和计费规则。统一预算示例是每组每种 seed 8 次 ORFS 提交、最多 2 个并发、固定 90 分钟墙钟、固定机器时间额度及 LLM 额度。具体值在 baseline smoke 后预先登记，禁止按组调整。用互不重叠的 run ID、等效 executor 和冷/暖缓存规则。记录所有 seed 与失败。

当前真实入口包括验证 Workflow → plan/task → Run worker，以及 `POST /api/v3/implementation/orfs-runs`。先提交冻结 FIFO 仿真，再以 `sky130hd`、同一 top/RTL/clock 固定约束跑 ORFS baseline。第一批候选将 `core_utilization` 设为 30、40、50，值仅作可重复基准。已有 API 接受该轴，但训练免权重更新的 Agent 仍须自主提出候选与至少一个有效拓扑变化，例如为某分支插入已批准的综合预筛，或改依赖安排使轻量检查先剪枝。固定验证门禁不得移除；ORFS 第一次正式评分必须用相同 finish 阶段。不能运行的节点在编译期拒绝。工业规模 sweep、多 corner、可比功耗 activity、全流程拥塞需单独扩展实验。

## 四组对照

| 组 | 决策方式 | 预算约束 |
|---|---|---|
| 固定工作流 | 静态 DAG，预注册相同的次序与参数序列 | 上限与环境相同，不强迫耗尽 |
| LLM Reflection | 同一模型与固定图，允许按本次结果调整参数或 RTL，使用当前失败文本 | 同一 token / EDA 配额 |
| 随机搜索 | 确定性种子下从同一批准动作域抽样，使用共同门禁 | 同一 EDA 按次与成本上限 |
| 自演化 Graph | 受限提案、确定性发布、beam/Pareto、反馈和经验检索 | 同一配额、并发、种子及硬门禁；额外记录记忆干预 |

先每组重复同一组预注册 seed。按设计和 seed 配对，报告逐次轨迹、中位数、分布和失败比例。确定性复现以相同命令/输入证明，若工具本身非确定则固定线程和 seed，另报容差。样本不足时只报观测，不宣布算法排名或优越性。

## 执行步骤和验收门禁

1. 给 baseline 产生不可变 RunInputPin 与初版工作流，验证 native XML 的 7/0/0。锁定工具链和预登记指标。Aster 没有可比测试包时将其标成待补的验收任务。
2. Agent 读取设计、约束和 baseline observation，自主输出至少三个不同 canonical fingerprint。每条有父 ID、机器可读动作、预期与理由。
3. 至少生成一个真正改变依赖或节点的安全候选。同时投一个非法环、欠缺门禁或越权工具提案作为负控，确认不会派发。冻结图、计划及试验输入。
4. 执行真实 Verilator/Cocotb、Yosys/ORFS 的所需阶段。保留 native artifacts、checksum、runtime、运行配置、资源、许可和所有失败证据。新增结构的安全性依赖独立 validator；模型报告禁止生成指标。
5. 先按功能通过、等价（凡改 RTL 且协议要求）、输入证据完整、权限和约束门禁筛除。每一个失败、超时、受阻与未知单列。记录剪枝原因及所用证据，基础设施失败不能作为策略差样本。
6. 使用真实观察进第二轮，记录选择了哪个 parent、依据了哪条原始记录。通过移除／交换经验输入的 A/B（在同 seed、模型和预算下重复）验证提案或确定性排名是否变化，并由真实工具重验效果。这一条不能只数 prompt 行数。
7. 在至少一个 Run 完成发布、另一条正在执行时终止控制器，从持久状态恢复；再模拟写意图后、派发前和发布后崩溃窗口。比对 Run ID、工具执行 ID、摘要、fencing、已消费预算和候选谱系。已完成不能重派，未定状态先核对。重放不再扣减同笔预算。
8. 固定最终选择规则并对获胜候选全量重验，完整归档保留组结果。跨 revision 和跨设计分别比较命中、拒绝、重新执行、冷启动收益及误迁移成本。所有获胜设计必须满足正确性门禁。

| 量 | 采集和比较规则 |
|---|---|
| Functional Correctness / Formal Equivalence | XML 期望测试数一致、失败/error/skip 为零。必要的正式等价基于冻结 miter、工具结果和判据，形式通过不替代仿真。范围、深度有变化时不可比较 |
| WNS/TNS、Area、Power | 同过程阶段、目标库、温度、corner、约束、单位和 power activity。记录 WS 与 WNS 的原始定义，禁止把正余量错误改成负 slack。Pareto 以满足 WNS/TNS 约束后比较面积和功耗，可另列时序余量 |
| Congestion | 只能用同 grid/capacity 口径的原始报告。缺产物 `unavailable`，解析或可信度未知 `unknown` |
| Runtime、Compute Cost | wall、CPU、内存峰值、许可占用、工具调用数、失败开销、模型 tokens 实用量。没有供应商价格时单报资源量 |
| Search 与 Transfer | 记录正确性通过率、Pareto、最终 QoR、重复尝试数/总候选、去重原因、恢复一致性、跨任务 reuse 命中与重验收益。配额耗尽和空 Pareto 都是合法结果 |

## 审计现状

本轮实际执行 148 项定向单测和 1 项真实 FIFO Verilator/Cocotb golden 仿真，均通过。同时核对了已有 FIFO 与 ORFS 产物，详见 [主报告](self_evolving_agent_audit.md)。上述四组实验、候选拓扑自动派发、搜索恢复与经验因果对照待实现和授权。
