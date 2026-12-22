# 自演化能力矩阵

证据代号及运行环境见 [主审计](self_evolving_agent_audit.md)。状态针对每一行的能力范围；生产可达表示存在实装入口，不代表当前机器的工具和许可已就绪。候选层目前没有生产入口，全表的“可复用”指后续接线。

| Capability | Current Implementation | Production Reachability | Evidence | Status | Gap | Recommendation |
|---|---|---|---|---|---|---|
| 固定 LangGraph 和条件路由 | Main / v2 / Debug 状态图 | CLI、旧 API worker、v3 Debug worker | S main.py:108、v2/graph.py:102、debug_service.py:271，T unified_debug | IMPLEMENTED_AND_VERIFIED | 固定节点和路由表 | 保留 |
| 节点目录动态选择 | WorkflowNodeKind、NodeSpec、runner recipe 目录，工具 Registry 单独管理 | 发布计划选登记能力，Agent 不能注册节点 | S workflow_models.py:54,122，T published_plan | PARTIALLY_IMPLEMENTED | 缺允许的结构操作授权 | 复用白名单 |
| 人工拓扑编辑、依赖与发布 | WorkflowGraph、编译批次、版本和 pin | IDE workflow API 到 v3 stages | T workflow_models、published_plan；H 高级链与冻结回归 | IMPLEMENTED_AND_VERIFIED | 任意开放型子图不可发 | 作为执行权威 |
| Agent 自主 Node / Edge 操作及换版 | RTL Patch 和 rerun 建议 | Debug 和 rerun 可达，拓扑操作无入口 | S unified_debug.py、canvas/actions.py、workflow_service.py | NOT_IMPLEMENTED | 缺版本化提案、独立校验和价值评估 | 新版发布复用现有服务 |
| 执行任务派发、并行、汇合 | stage edges、outbox、阶段绑定和批次 | v3 published path | S stage_scheduler.py、unified_publication.py；H 真实阶段依赖与接管 | IMPLEMENTED_AND_VERIFIED | 无策略级调度 | 复用 stage/attempt |
| 搜索图与多候选评估 | 版本、run、attempt、regression 可被引用 | 尚无 Candidate 或 Search 生产入口 | S unified_schema.py、input_pin.py；无策略状态调用链 | NOT_IMPLEMENTED | 谱系、剪枝、最优、回溯、Pareto、重复与等价识别均缺 | 建最小候选记录和有界 beam |
| 执行恢复 / 搜索恢复 | SQLite 选配、v3 阶段恢复及 Debug checkpoint | run 与 Debug 可达 | S main.py、unified_schema.py；T Debug 恢复，H outbox/失联恢复 | PARTIALLY_IMPLEMENTED | 跨候选重启、保留预算和 Pareto 缺失 | search lease 与已有 Run 关联 |
| 训练免权重更新的局部修复 | 失败证据进入结构化补丁推理 | V2 Debug、v3 Debug | T unified_debug，H live/replay FIFO，R 原生 XML | IMPLEMENTED_AND_VERIFIED | 无外部策略的持续改进 | 只纳入 L2 |
| 经验检索、失效、跨设计迁移 | 有归档、版本与租户键 | 当前查询历史可达，未见经验进入搜索 prompt | S manifest、history、ArtifactStore | NOT_IMPLEMENTED | 缺适用条件、命中依据和反事实验证 | MySQL 结构化检索即可 |
| Lint | Verilator 执行、诊断和分级 | v3 published / 旧图；候选待接线 | S published.py、verilator.py；H 原生 lint 日志和 PASS | IMPLEMENTED_AND_VERIFIED | 钉住规则、镜像与诊断格式才可比 | 硬门禁，比较同版诊断 |
| Simulation | Cocotb/Verilator，native XML、multi-suite 汇总、计数门禁 | v3 worker、旧图；候选可用已批准 suite | S/T unified_evidence、unified_publication；R 7/0/0 | IMPLEMENTED_AND_VERIFIED | 目标设计需固定 suite、seed、期望数与容器 | 缺证据或 suite 改动不得通过 |
| Formal | sby 原生 status / log，已发布 parser 限定登记 FIFO 语义 | v3 有编译及执行路径，历史高级链未安装工具 | S sby.py、published.py 的 DESIGN_SCOPED_PARSERS；T published_plan，H NOT_INSTALLED | PARTIALLY_IMPLEMENTED | 当前通用等价与受控多设计接线未知 | 定向验证 solver、深度、假设及 equivalence |
| Coverage | Verilator 产物、功能覆盖另有实现 | 旧链/专项执行与 API 证据可复用，published runner 不接 | S coverage.py、functional_coverage.py、published.py；H 原生 coverage.dat；有 real 集成测试 | PARTIALLY_IMPLEMENTED | 候选配方未接，版本和 exclusions 影响可比性 | 锁定义及分母，缺数据 unavailable |
| Mutation Testing | mutants、catalog 及工具结果 | 有专项路径，published runner 不接 | S mutation.py、mutation_v2，H test_p4_real_mutation.py 属现有验收入口，未本轮运行 | PARTIALLY_IMPLEMENTED | 预算、有效 mutant 分母和候选接线 | 留为可选昂贵门禁 |
| Synthesis | Yosys 原生报告，另有商业适配器 | 旧流与 v3 published 接线，当前容器实跑未复测 | S yosys.py、synthesis_commercial.py、published.py；H 高级链跳过，ORFS 另有真实后端 | IMPLEMENTED_NOT_VERIFIED | 工具 digest、库与映射规则需冻结，商业授权依赖环境 | 先跑开源 smoke，独立验证许可证 |
| Netlist Analysis | v3 NETLIST runner 以 netlistsvg 渲染为主要输出 | 可随综合依赖执行，未证实通用网表等价/评分 | S published.py、schematic.py，H 高级链跳过 | PARTIALLY_IMPLEMENTED | 可视化不提供可比的等价结论 | 加独立等价门禁，复用现有网表 |
| FPGA Implementation | nextpnr/Vivado/Quartus 流程目录与工具探测 | 目录可查，未找到统一真实 FPGA P&R 到 bitstream 的候选可执行接线 | S builtin_flows.py、implementation.py、published.py | UNWIRED | 器件、工具、许可证、约束及产物契约 | 不作为首轮验收 |
| ASIC Physical Design | ORFS synth 到 finish，有单独 RunManager、版本、档案 | v3 implementation POST，当前独立于 published DAG | S orfs.py、orfs_manager.py；R Aster DEF/GDS、报告 | IMPLEMENTED_AND_VERIFIED | 增加候选到 ORFS 的受控绑定、锁 PDK 镜像、重采证据 | 复用 runner 和记录，非签核 |
| STA 与可比 PPA | ORFS 末段单 corner timing、面积、估计功耗 | 随 ORFS；无通用多 corner 签核证明 | S orfs.py；R 6_report.json、6_finish.rpt | PARTIALLY_IMPLEMENTED | WNS/TNS 数据阶段、单位、corner 与约束需匹配；拥塞缺失需标记；资源成本未统一 | 固定条件；单独报告所测阶段 |
| 评估保护与租户边界 | 冻结版本、证据校验、授权、隔离、Attempt fencing | 已接线路径按配置执行 | S authorization、whitelist、unified_schema、unified_publication；T evidence，H 恢复 | PARTIALLY_IMPLEMENTED | 无策略级配额、跨设计复用授权与评估版本保护 | 源自服务端策略，禁止 LLM 修改 |
| Optimization Explorer | 双画布、Runs、Reports；无策略专用视图 | 现有画布与运行入口可达 | S DesignCanvasPage、DesignWorkflowPage、WorkflowSurface | NOT_IMPLEMENTED | 候选 DAG、剪枝、资源、Pareto、历史轨迹 | 先加只读探索页 |
