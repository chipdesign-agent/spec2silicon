# 最小改造计划

本方案需要用户授权才实施。文件名表示责任归属。候选模块的精确命名在 Phase 0 接线确认后定案。共有边界是原有 RTL 验证及签核口径不变、任何新 schema 先在隔离实例验证、只允许已批准工具与 immutable evidence。

| 阶段 | 复用、拟改文件与最小新增 | 数据、API 与界面 | 安全、验收及回滚 |
|---|---|---|---|
| 0 复用确认与重复抽象清理 | 核实 app/api/v3/app.py、compat_v2.py、旧 api/workers.py、workflow/v2 和 published 路径的部署消费者。登记 WorkflowGraph、RunInputPin、ORFS、scheduler 与 proof parser。先做调用链与测试，暂不删旧图 | 无 schema、API、前端变更 | 用当前产物复验 route、工具配置、fencing、权限。缺消费者证据的任何清理延后。记录镜像/PDK 与高级链 readiness |
| 1 策略表示与版本化定义 | 复用 verification/workflow_models.py、workflow_store.py、unified/input_pin.py。增加最小 candidate/session schema DTO 及 canonical fingerprint。图仍使用现有版本表 | scoped search/candidate 元数据及复用版本引用。先内部 CLI 或域服务，前端无改动 | proof-bound identity、迁移/回读、相同指纹和不同环境测试。关闭功能入口，保留新增审计行，不强回滚数据库 |
| 2 受控 mutation | 在 verification/workflow_service.py 复用校验发布。新增纯函数 mutation validator，约束可修改字段，保护必选门禁。模型提交严格 Pydantic schema | 增操作提案 ArtifactRef、父 checksum、拒绝诊断。可先通过域服务，之后只读 diff | CAS 基版；拒绝越权工具、删门禁、非法端口、环、隐式命令。验证通过才发表新版本，冻结运行保留原版。关闭 mutation 后仍能审计候选 |
| 3 搜索与真实 EDA | 新增轻量 controller/评估归一化；用 published_service、StageScheduler、unified_publication、OrfsRunManager 执行。评估解析留在 app/tools/eda。使用单一有界 beam，不加 MCTS 等组合 | 候选关联 verification Run 和独立 ORFS run；记录 outcome/可比性、成本、Pareto。先 CLI 或管理员 beta API，前端沿用 Run 链接 | 锁 RTL/测试/约束、工具镜像和评价协议；真实三候选证据、环境失败分类、硬门禁、并发与预算。停开关和安全取消，留证据 |
| 4 持久化和断点续跑 | 复用 stage outbox、fencing、ArtifactStore。给 controller 增加 scoped store、租约及幂等申报，已有 attempt 持久化继续原样 | 搜索状态、预算 reservation、候选到 Run 的唯一映射、经验可读投影。增加只读 Session 和显式取消/恢复 | 在提交前后及发布后注入故障，通过对账验证已完成不重跑、未知不并发。恢复旧版本仍查到历史，关闭新提交保留读取 |
| 5 跨 Design／Revision 复用 | 利用 MySQL 结构索引和现有 ArtifactRef。新增适用性检索与 revalidation，不引入向量库 | cursor 只读列表，候选记录命中证据及复验结果。必要时补设计族/工具指纹索引 | 同域默认、条件不符拒绝、投入新实验重验，不能把旧指标拷贝成新成绩。对照启停检索，降级无经验推理 |
| 6 Explorer 与可观测性 | web/src/pages 下新建轻量探索页，复用 WorkflowSurface 的图形组件或 Runs/Reports 的表格、状态与深链 | 搜索只读分页、候选、Pareto、耗用、工作流 diff。DesignCanvasPage 和 DesignWorkflowPage 无语义改变 | 服务端 scope、失败类型、证据缺失和审计可查。隐藏新路由即可回滚，旧工作台可用 |
| 7 对照实验 | 复用现有真实 EDA 集成测试和历史原生产物，新增隔离实验编排与报告脚本；[运行协议](self_evolving_acceptance_protocol.md) | 实验版本、预算与清单归档，结果只读 | 同预算盲化比较，断点恢复、跨设计复验、门禁和成本验收。未达标准如实保留上一等级，不切换默认策略 |

阶段 1 至 3 可作为 L3/L4 的最小实施批次。阶段 4 至 5 对应 L5。阶段 6 可在 API 稳定后并行设计，不阻塞后端实证。L6 需要冻结评估协议并进行控制策略实验；当前无需另写通用自修改架构。
