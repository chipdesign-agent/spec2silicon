# 自演化 Agent 的最小目标架构

复用 v3 已发布执行 DAG。Meta Controller 是独立逻辑层，可从现有进程/调度方式运行。它生成声明式变更、管理候选与预算并读取证据。Execution Graph 继续负责校验后执行、隔离、原生评估和发表。现有 LangGraph 主图与 Debug 可继续承载设计／修复，首轮无需改写其拓扑或另建 Runtime。

```mermaid
flowchart LR
  A["冻结设计、约束与评估协议"] --> M["有界搜索控制器"]
  H["MySQL 同域历史与策略谱系"] --> M
  M --> P["模型生成结构化候选"]
  P --> V["确定性验证和版本发布"]
  V --> E["现有执行计划、阶段调度与 ORFS"]
  E --> G["工具原生证据与正确性门禁"]
  G --> S["预算、剪枝与 Pareto 选择"]
  S --> H
```

## 合同与存储

| 对象 | 最小内容 | 权威来源 |
|---|---|---|
| SearchSession | scope、目标设计／revision、评估协议版本、搜索算法及 seed、迭代／EDA 时间／token 预算、已预约成本、状态、终止原因及执行者租约 | MySQL scoped 行 |
| StrategyCandidate | ID、parent_id、source revision、父工作流版本、操作提案引用、目标工作流版本、fingerprint、阶段、结构化 observation 和 gate 决策、成本、失败分类、Run/attempt 关联 | MySQL 状态及 ArtifactRef |
| Workflow Revision | base checksum、受控变更后图内容、编译结果、graph/plan digest 和 compiler version | 现有 workflow 版本表，不复制图 |
| Evaluation Artifact | 固定协议摘要、输入 pin、工具与环境指纹、各指标的单位、运行阶段、corner、可比性、native evidence Ref、未知原因、门禁和版本 | 现有 ArtifactStore 与 MinIO |
| Reusable experience | 已验证候选引用、适用条件、最后复验、命中来源，可从候选表筛出。跨设计阶段再加索引或独立投影 | MySQL，MinIO 持原件 |

候选 fingerprint 为版本化 canonical hash，包括同域、来源 RTL/依赖、图语义、约束、评估协议、测试、seed 和工具环境。在证实前只把相同指纹当重复；不同 RTL 的功能等价不代表 PPA 等价。固定同一评估协议后才做多目标比较。不同尝试共享 fingerprint 时保留各自 attempt，基础设施失败允许受控重试。

## 提出、批准与执行

提案包含结构化操作、理由和预期影响、父候选、base graph checksum、前置约束与成本上限。第一版实现 Add/Remove/Replace/Reconfigure 和 Connect/Disconnect/Redirect，选择登记类型，不提供脚本、路径、镜像或命令输入。并行和 Join 由 DAG 依赖组合。条件依赖只允许已有契约可编译的 trigger。Duplicate/Compose/Decompose 可展开为有限原语，暂不开放动态子图。反馈循环由搜索会话控制，不加入可发表 DAG。

应用到不可变输入副本。先检查 scope、允许类型和基版 CAS，再检查依赖、端口、资源、工具、必需门禁、阶段成本与无环，最后由现有 publisher 生成独立已验证版本。候选版本与 workspace 默认版本分离，禁止默默推进 design head。编排层发布请求只包含批准过的 RunInputPin。ORFS 首版通过受控手柄交接到现有 manager，冻结参数、已验证 revision 和 PDK；取得 PPA 归档再归一化。正式发布路径需进行权限明确的采纳。模型不能写数据库状态、定义验收条件、控制许可证或直接执行工具。

## 搜索与恢复

首版用小 beam（并发一到两路、保留两名、按资源预算限深），成功候选按满足约束后 Pareto 非支配排序，固定 tie-break。为探索保留固定配额，生成前提供历史动作和失败分类。低价值分支需可信指标或下界才提前剪枝。设计验证失败直接拒绝，环境和基础设施故障独立记录并按重试政策处理。配置不受支持的候选在编译期退出并说明。

为创建候选、冻结图和派发交易设计可重放步骤。候选幂等键映射现有 Run/ORFS run，先在 DB 锁定预算、记录意图，再交 outbox；恢复按已存 Run、attempt fence 与 manifest 对账。不能承诺物理工具在所有崩溃窗口恰好执行一次。能证明已完成的试验不得重新派发；状态不明时等证据或明确人工裁决，防止并行重复占用许可和资源。

经验检索先按同域、design family、工具与 PDK 摘要、clock/IO 约束和协议匹配，再按历史可用指标排序。输入 LLM 的摘要记录候选与证据 ID、适用范围及失败类别。跨 Design 仅复用同域的经批准策略模板，并作为新候选重验。跨 Tenant 复用只可通过显式审核的公共策略工件，不能携带原设计、绝对路径或指标。保留禁用检索的对照能力。

独立 Optimization Explorer 复用 Run 与 Reports 的路由及只读状态组件。按 Search ID 展示树或 DAG、当前候选、祖先、工作流 diff、证据、历史最优、Pareto 和失败分类。规模扩大时分页读取，先完成服务端可验证数据链。Design Canvas 和 Verification Workflow Canvas 继续编辑各自的图。
