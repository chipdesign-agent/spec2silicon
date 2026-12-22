# Workspace Phase 2 — Stage A 只读生产引用审计报告

审计日期：2026-12-11
授权任务书：`用户第 7 条指令` + `Q775（jsonl-line 3364）Phase 2 段`
改动范围：**零**。本轮未修改、未删除、未移动任何产品代码，未 commit。

任务书原话（作为边界锚点）：

> Phase 2：清理重复 Sandbox 抽象
> **先进行生产引用检查，再决定是否删除 app/sandbox 下未接线的实现。**
> **不得删除实际运行路径依赖的 ExecutionEnvironment、execution_infra_store 或 scheduling 组件。**
> 同时审计 Lease 命名：ResourceLease=资源配额占用 / AttemptFencing=执行尝试的写入权 / WorkerRegistration=Worker 注册与心跳。
> **本阶段不改变数据库业务语义。**

---

## 0. 结论摘要

1. 生产可达性重算后，`app/` 下**生产不可达岛 = 51 模块 / 10,907 行**（v2 曾报 75/12,045；差异全部来自我修掉的两个方法学缺陷，见 §1）。
2. 其中**真正的死码候选 = 8,987 行 / 29 模块**（分级后 A 级 4,727 + B 级 4,260），且**全部集中在一个自封闭簇**：簇内互引、簇对 `app/` 其余部分与 `scripts/` **零引用**（§3、§5）。
3. 其中**1,920 行必须排除**（X1 Golden 参考模型 620 + X2 cocotb 夹具/驱动 1,300）：`app/models/reference/*` 与 `app/verification/packages/*` 是 cocotb 在容器内加载的 Golden 模型与测试夹具，静态导入图看不见，但确为真实执行路径（§4）。
4. **意外发现（比死码更重要）**：安全护栏 `check_source` / `assert_no_secrets` / `LLMInputView` 在 `app/` 与 `scripts/` **零调用点**——只被 `__init__` 导出、只被单测覆盖，从未接线（§6）。这是缺陷，不是膨胀。
   **→ 本条已被 §13 推翻部分**：接线前复核发现三个符号命运不同——`assert_no_secrets` 确为真缺口（已接），
   `import_guard` 是**设计上死**（其前提被 `check_target_allowed` 架构性封死，无处可接），`LLMInputView` 与现役 builder 重叠（不接）。
5. **`execution_infra_store` 的约束条件不成立**：任务书保护的是"实际运行路径依赖的"组件，而该模块**导入方数量为 0（连测试都不 import）**。但它关联的表由活迁移链建立，属"表活/码死"（§7）。
6. **Lease 命名审计**：目标词汇三概念，代码实为**六套并存**；`WorkerRegistration` 全仓 **0 命中**（§8）。
7. **删除成本量化**：绑定这些岛的测试约 **12 文件 / 4,814 行 / 287 个 test 函数**。清理不是删 9 千行，而是同时处置 4.8 千行测试（§9）。
8. **裁决后（Phase 2b）已执行一项代码变更**：出向密钥门禁接进 `RenderedPrompt.__post_init__`（§13.3），
   误报实测 299 语料 / 305 prompt / 429 response 均为 0（§13.4）；`execution_infra_store` **需拆判**：
   `EnvironmentStore` 可接（与现役 `ExecutionEnvironment` 相容），`InstanceStore` / `MySQLSandboxLeaseStore` 与
   “暂不引入一等 Sandbox 实体”冲突，维持 NOT WIRED（§13.6）。

---

## 1. 方法与两次自我纠正（必须先交代，否则数字不可信）

工具链：AST 解析全部 `app/ scripts/ tests/ bench/` 的 `.py` → 建模块级 import 图 → 从入口 root 集合做 BFS → `reached_by` 为空即"生产不可达"。

**v1 → v2 纠正**：root 定义缺 `app/api/*/app.py`，导致整个 v3 API 被误判。

**v2 → v3 纠正（本轮，两处）**：

| 缺陷 | 后果 | 修法 |
|---|---|---|
| **F1 包 `__init__.py` 未随子模块导入而可达** | `app.sandbox.recovery`、`app.agent.import_guard` 等 21 个模块被误判为死码。实际上 `import app.sandbox.controller` 必先执行 `app/sandbox/__init__.py`，其顶层 import 闭包全部加载 | BFS 时对每个到达节点追加 `ancestors(mod)`（存在的包 init），并继续传导 |
| **F2 root 缺 CLI / console_scripts 入口** | `-m app.` 与 `[project.scripts]` 声明的入口不在图里 | 显式并入 `CLI_ROOTS`：`app.persistence.migrate`、`app.storage.migrate`、`app.api.v3.serve`、`app.scheduling.serve`、`app.workflow.unified.cli`、`app.settings.rotate`、`app.settings.providers`、`app.tools.eda.bundle`、`app.tools.eda.job_{simulation,lint,advanced}` |

v3 实测：`root 38 / 模块 689 / 岛 51 / 10,907 行`；被救回 17 个模块（含 `app.sandbox`、`app.sandbox.recovery`、`app.api`、`app.api.v3`、`app.workflow*`、`app.tools.eda.job_*`）。

**取证纪律（本轮严格执行）**：任何"零命中"必须 (a) 换路径口径重跑，(b) 用已知存在符号做对照组。对照组实测 `HostSandboxController` 10 文件 / `ManagedDockerExecutor` 4 文件 / `ExecutionStore` 8 文件，故 `RemoteExecutionService` = 仅自身 是真零，不是口径问题。

**已避开的两个假阳性**：
- `RunQuery` 在 `app/api/v2/service.py:60`、`app/api/v3/compat_v2.py:26`、`app/persistence/run_store.py:35` 命中——但那是 `app.persistence.run_store.RunQuery`，与 `app.runtime.run_query` **同名不同物**。
- `ExecutionResult` 簇外命中 25 文件——`app/sandbox/orchestrator.py:89` 定义的 `ExecutionResult` 与 `app/tools/eda/base.py` 等处的同名类**不是同一个**；真正的门面 `ExecutionOrchestrator` / `ExecutionContract` 簇外命中为 0。

---

## 2. 活的运行路径（不得动的基线）

38 个 root 中，承载生产的只有 4 个：

| root | 证据 | 说明 |
|---|---|---|
| `app.api.v3.app` / `app.api.v3.serve` | `README.md:93`、`docs/deployment.md:190,283`、`docs/runbook.md:71,165`、`docker/app.compose.yml` | 唯一对外 API |
| `app.scheduling.serve` | `docs/decisions.md:290`、`docs/runbook.md:167`、`docs/execution-evidence-audit.md:899,991` | worker/调度器进程 |
| `app.persistence.migrate` | `Makefile:247,250,255,262,265,269,273` | DDL 落地 |
| `app.workflow.unified.cli` | `pyproject.toml:27` `cda-submit-run`、`README.md:153` | 分发入口 |

**运行路径上的 Sandbox 形状**（全部可达，属任务书保护项）：

```
app.scheduling.serve
  ├─ app.sandbox.controller  (770)  HostSandboxController          ← 真实容器生命周期
  ├─ app.sandbox.executor    (438)  ManagedDockerExecutor          ← 真实执行
  ├─ app.sandbox.storage     (453)  ExecutionStore / MetricsStore
  ├─ app.sandbox.models      (319)  ContainerSpec / ContainerRef …
  ├─ app.sandbox.limits      (88)
  └─ app.sandbox.unified_recovery (122)                            ← 现役恢复实现
app.api.v3.app / serve
  └─ app.sandbox.environment (499)  ExecutionEnvironment + 4 BUILTIN 环境  ← 任务书点名保护
app.sandbox/__init__ (85) ──顶层 import──> app.sandbox.recovery (173)   ← 加载但无调用点
```

`app/sandbox/` 共 17 模块 5,230 行；**可达 10 个 / 3,141 行，不可达 7 个 / 2,089 行**。

---

## 3. 死码簇 K1–K8（候选清理池 8,987 行）

**关键结构特征：这是一个自封闭组件。** 簇内互引成环，簇对 `app/` 其余部分与 `scripts/` 零引用（探测 §5 表）。即：它不是"接了一半的线"，而是**一整代被弃用的设计原样留在仓库里**。

| 簇 | 模块（行数） | 合计 | 簇外引用 | 绑定的测试 |
|---|---|---|---|---|
| **K1 未接线的编排式 Sandbox（第二代设计）** | `orchestrating_executor`(123) `orchestrator`(346) `cleanup`(197) `leases`(443) `lifecycle`(329) `instance`(249) | **1,687** | 0 | 4 文件 / 1,228 行 / 85 函数 |
| **K2 k8s 第二执行后端** | `app/k8s`(424) `k8s.job_controller`(483) `k8s.runtime_adapter`(111) `sandbox.runtime_adapter`(402) | **1,420** | 0 | 2 文件 / 558 行 / 44 函数 |
| **K3 Provider 抽象层** | `tools.eda.managed_provider`(242) `tools.eda.execution_provider`(466) | **708** | 0 | 1 文件 / 274 行 / 21 函数 |
| **K4 远程执行子系统**（表活/码死） | `verification.execution_models`(517) `execution_service`(864) `execution_store`(956) | **2,337** | 0 | 3 文件 / 1,760 行 / 91 函数 |
| **K5 未接线的租约持久层**（表活/码死） | `persistence.execution_infra_store`(448) | **448** | **0，且无任何测试导入** | 无 |
| **K6 Run 投影/查询栈** | `runtime.run_query`(654) `models.run_projection`(147) | **801** | 0（`app/api` 全域 grep 为空） | 1 文件 / 580 行 / 16 函数 |
| **K7 零散无导入方** | `api.v2.store`(24) `design.intake`(115) `tools.eda.cli`(172) `tools.eda.waveform`(28) `tools.eda.formal_environment`(62) `security.bootstrap`(147) | **548** | 0 | 1 文件 / 115 行 |
| **K8 EDA 工具适配层（仅测试用）** | `tools.eda.tool_adapter`(357) `synthesis_commercial`(327) `synthesis_profiles`(92) `asic_impl`(120) `fpga_impl`(142) | **1,038** | 0 | 3 文件 / 约 700 行 / 53 函数 |

**没有任何配置开关能接线这些后端**：`grep -iE 'orchestrat|k8s|managed_provider|sandbox_backend|EXECUTION_BACKEND|KUBECONFIG'` 在 `.env.example`、`docker/app.compose.yml`、`app/api/v3/config.py` 全部为空。

---

## 4. 排除项 X1–X2（2,222 行，静态图假阳性，绝不删）

这些模块在生产不可达清单里，但**是真实执行路径**——由 cocotb 在仿真容器内 import，静态图看不到：

| 证据（H3 非 .py 引用） | 目标模块 |
|---|---|
| `examples/fifo/verification/fifo_test.py`、`examples/fifo/verification_hidden/fifo_hidden_test.py` | `app.models.reference.fifo_model` |
| `examples/uart/verification/uart_test.py` + `_hidden_` | `app.models.reference.uart_model` |
| `examples/{spi,uart}/verification/*_test.py` | `app.verification.serial_drivers` |
| `examples/{apb,async_fifo,axi_lite}/verification*/` | `app.verification.drivers` |
| `examples/*/verification_packages/enhanced_v1/verification*/` | `app.verification.packages.{6×_cases, drivers, collector, *_model}` |

- **X1 Golden 参考模型 12 模块 / 620 行** —— 红线 4（禁止修改测试或 Reference Model 掩盖 RTL 缺陷）直接覆盖。
- **X2 cocotb 夹具/驱动 10 模块 / 1,300 行** —— Phase 8 覆盖率与变异测试的证据来源。

**顺带查出的一个真实重复**（不属本轮处置范围，仅登记）：参考模型存在**两代并存**——`app/models/reference/<design>_model.py`（fifo/uart 在用）与 `app/verification/packages/<design>_model.py`（apb/async_fifo/axi_lite/spi 在用）。同一职责、两个位置、按设计随机分派。

---

## 5. 死簇对外门面符号引用表（对照组基准同批执行）

| 符号 | 定义处 | `app/`+`scripts/` 簇外引用 |
|---|---|---|
| `ExecutionOrchestrator` | `app/sandbox/orchestrator.py:112` | 无 |
| `ExecutionContract` | `app/sandbox/orchestrator.py:57` | 无 |
| `SandboxLeaseStore` | `app/sandbox/leases.py:93` | 无 |
| `MySQLSandboxLeaseStore` | `app/persistence/execution_infra_store.py:320` | 无（**全仓仅定义处 1 处**） |
| `SandboxInstance` | `app/sandbox/instance.py` | 无 |
| `CleanupManager` | `app/sandbox/cleanup.py` | 无 |
| `ManagedExecutionProvider` | `app/tools/eda/managed_provider.py` | 无 |
| `K8sJobController` | `app/k8s/job_controller.py` | 无 |
| `ExecutionLease` | `app/verification/execution_models.py:379` | 无 |
| `RemoteExecutionService` | `app/verification/execution_service.py:112` | 无 |
| `RunQueryService` | `app/runtime/run_query.py:531` | 无 |
| `RunProjection` / `RunLifecycle` / `VerdictSource` | `app/models/run_projection.py` | 仅 `app/runtime/run_query.py`（本身死） |
| **对照** `HostSandboxController` | `app/sandbox/controller.py` | 10 文件 ✅ |
| **对照** `ManagedDockerExecutor` | `app/sandbox/executor.py` | 4 文件 ✅ |

---

## 6. 意外发现 G1：安全护栏已实现、已导出、已测试，但从未接线

`app/agent/__init__.py:32-33` 导出，`app/agent/__init__.py:80,86` 进 `__all__`；
在 `app/` 与 `scripts/` 全域搜索调用点：

| 符号 | 语义 | 生产调用点 |
|---|---|---|
| `check_source` | 源码导入白名单校验 | **0** |
| `inspect_testbench` | testbench 检查 | **0** |
| `assert_no_secrets` | 送入 LLM 前断言无密钥 | **0** |
| `LLMInputView` | LLM 输入脱敏视图 | **0** |
| `SourceInspection` / `InputViewError` | 配套类型 | **0** |

覆盖它们的测试：`tests/unit/test_import_guard.py`、`tests/unit/test_input_view.py`。

含义：AGENTS.md 红线"LLM 不能构造任意命令 / 不硬编码 API Key"目前有实现、有测试，但**没有生效路径**。这两模块**不应作为死码删除，而应接线或删除其"已生效"的暗示**。属本轮最高优先级发现。

同类"加载但无调用点"：`app.sandbox.recovery` 的 `SandboxRecovery`（`app/sandbox/__init__.py:38,77` 导出，8 root 加载，唯一外部出现处是 `__init__` 自身）。现役恢复实现是 `app/sandbox/unified_recovery.py`（`app.scheduling.serve` 可达）。→ 被取代的一代，可清理，但**必须同步改 `__init__.py`**，否则 import 报错。

---

## 7. 数据库耦合度：表活 / 码死

`app/persistence/unified_schema.py` 是**活模块**（`apply_unified_schema` 由 `app/design/asset_store.py:121`、`ledger.py:72`、`asset_project.py:24`、`app/persistence/migrate.py:247` 调用），而它：

```python
unified_schema.py:6   from app.persistence.execution_infra_schema import EXECUTION_INFRA_MIGRATIONS
unified_schema.py:7   from app.persistence.execution_schema import EXECUTION_MIGRATIONS
unified_schema.py:466     *EXECUTION_MIGRATIONS,
unified_schema.py:469     *EXECUTION_INFRA_MIGRATIONS,
```

| 表 | DDL 来源 | 是否在活迁移链 | Python 消费者 | 结论 |
|---|---|---|---|---|
| `platform_sandbox_leases` | `execution_infra_schema.py:78` | **是** | `MySQLSandboxLeaseStore`（0 导入方） | 表建了没人用 |
| `platform_execution_leases` | `execution_schema.py:106` | **是** | `verification.execution_store`（不可达） | 同上 |
| `platform_remote_executions` / `_receipts` | `execution_schema.py` | **是** | 同上 | 同上 |
| `platform_resource_leases` | `platform_db.py:257` | 是 | `scheduling/{queue,quota,leases,unified_attempts}`、`sandbox/unified_recovery` | **活，配额占用真身** |
| `platform_unified_attempt_leases` | `unified_schema.py:207` | 是 | `scheduling/unified_*` | **活，AttemptFencing 真身** |
| `platform_worker_leases` / `platform_scheduler_leases` | `platform_db.py:306,322` | 是 | `scheduling/leases.py`、`unified_worker.py` | **活** |

**对本轮的可操作结论**：删除 K1/K2/K3/K5 的 Python **不会改变数据库业务语义**（表仍由活链建立，只是继续孤儿）——符合任务书"本阶段不改变数据库业务语义"。反过来说，**孤儿表要清理就必须改 DB 语义，那不在 Phase 2 范围内**。

---

## 8. Lease 命名审计（对齐任务书三词汇）

任务书给定的目标词汇只有三个。代码实际有**六套 lease 概念 + 一处语义误名**：

| 目标概念（任务书） | 代码载体 | 表 | 生产可达 | 命名对齐判定 |
|---|---|---|---|---|
| **ResourceLease** = 资源配额占用 | `scheduling/leases.py:193 ResourceLeaseStore` | `platform_resource_leases` | ✅ | ✅ **完全对齐** |
| **AttemptFencing** = 执行尝试的写入权 | 无同名类；逻辑在 `scheduling/unified_attempts.py`（`has_unreleased_leases` 等）+ `unified_worker.py` | `platform_unified_attempt_leases` | ✅ | ⚠️ **半错位**：概念是 fencing，表名却叫 `..._leases`，且没有类型承载它 |
| **WorkerRegistration** = Worker 注册与心跳 | `scheduling/leases.py:37 WorkerLeaseStore` + `scheduling/models.py:272 LeaseRecord` | `platform_worker_leases` | ✅ | ❌ **错位**：`WorkerRegistration` 在 `app/`+`scripts/` **0 命中**；实为"注册+心跳"却叫 Lease |
| （任务书未列）调度领导者选举 | `scheduling/leases.py:269 SchedulerLeaseStore` + `models.py:336 SchedulerLease` | `platform_scheduler_leases` | ✅ | 合理；建议保留但补文档 |
| （任务书未列，死）实例级租约 | `sandbox/leases.py:93 SandboxLeaseStore` / `:41 SandboxLease` / `:67 FencingDecision` | `platform_sandbox_leases` | ❌ | ❌ **与 AttemptFencing 语义重叠**（都在管"谁能提交结果"），且未接线 |
| （任务书未列，死）MySQL 版实例租约 | `persistence/execution_infra_store.py:320 MySQLSandboxLeaseStore` | 同上 | ❌（0 导入方） | ❌ **AttemptFencing 的第四种形状** |
| （任务书未列，死）远程执行租约 | `verification/execution_models.py:379 ExecutionLease` / `:112 LeaseState` | `platform_execution_leases` | ❌ | ❌ 第三套未接线的 attempt/lease 混合 |
| **不是租约** | `runtime/workspace.py:145 file_lease()` | 无表（`scratch/.locks/`） | ✅ 21 root | ❌ **命名错位最严重**：实为进程互斥锁（mutex），却叫 lease；被 `app/persistence/regression_store.py:324` 与 `workspace.py:203,294,354` 使用 |

`app/sandbox/leases.py` 的 docstring 本身就写明了这条错误分工：

> WorkerLeaseStore 管 Worker 进程的生命周期（心跳、TTL、LOST 标记）
> SandboxLeaseStore 管 SandboxInstance 的执行授权（哪个 Worker 拥有哪个实例）
> 生产环境应替换为 MySQL 实现。  ← 实际另建 `MySQLSandboxLeaseStore` 后两者都弃用，未替换也未删

---

## 9. 清理的真实成本

| 项 | 数量 |
|---|---|
| 候选死码（K1–K8） | **8,987 行 / 29 模块**（A 级 4,727 + B 级 4,260） |
| 绑定这些岛的测试 | **12 文件 / 约 4,814 行 / 287 个 test 函数** |
| 必须同步修改的 `__init__.py` | 2 个（`app/sandbox/__init__.py` 去 recovery；`app/agent/__init__.py` 视 G1 裁决而定） |
| 会留下的孤儿表 | `platform_sandbox_leases`、`platform_execution_leases`、`platform_remote_executions`、`platform_execution_receipts` |
| 需重跑的回归基线 | 全量 `make verify`（历史口径 strict 488 passed） |

即：**净删除约 9 千行生产码，但要一并处置约 4.8 千行测试**。测试处置方式（整体删除 / 保留契约快照 / 迁移到 `bench/`）必须由用户裁决——任务书写的是"不允许通过……删除断言……完成任务"，删测试与被删的码一起走虽然逻辑自洽，但这是解释而非事实，需明确授权。


---

## 10. 分级清单（等授权，本轮一项未动）

> 池子守恒：v3 岛 10,907 = X1 620 + X2 1,300 + K1–K8 8,987；下 A 级 4,727 + B 级 4,260 = 8,987，**互斥且不重不漏**。

### A 级 — 证据充分、无 DB 耦合、无配置开关、无文档承诺（4,727 行 / 15 模块）

| 项 | 行数 | 依据 | 风险 |
|---|---|---|---|
| **A1** K1 全簇：`sandbox/{orchestrating_executor,orchestrator,cleanup,leases,lifecycle,instance}.py` | 1,687 | 簇外 0 引用；门面符号 `ExecutionOrchestrator`/`SandboxLeaseStore` 等全无簇外使用；无 env 开关 | 需同步删/改 4 个测试文件（1,228 行 / 85 函数） |
| **A2** K2 全簇：`app/k8s/*` + `sandbox/runtime_adapter.py` | 1,420 | 无表引用（J1 实测全部「无表引用」）；簇外 0 引用 | k8s 是「计划中的第二后端」还是「已放弃」？见 Q-b |
| **A3** `app/persistence/execution_infra_store.py` | 448 | **全仓 0 导入方，含 tests**（最强死码信号） | 任务书点名此项；虽保护条件不成立，仍须用户确认，见 Q-a |
| **A4** `app/runtime/run_query.py` + `app/models/run_projection.py` | 801 | `app/api/` 全域 grep 为空；v3 运行查询另有实现 | 二者互相引用形成死对，须同批处置 |
| **A5** `api.v2.store`(24) `tools.eda.cli`(172) `tools.eda.waveform`(28) `security.bootstrap`(147) | 371 | 0 导入方 | `security.bootstrap` 涉及初始化，删前需确认无人工运维用法 |

### B 级 — 技术上是死码，但需要产品/架构裁决（4,260 行 / 14 模块）

| 项 | 行数 | 为什么不能直接归 A |
|---|---|---|
| **B1** K4 `verification/execution_*` | 2,337 | **表活/码死**：`platform_remote_executions` 等仍由活迁移链建立。删码留表 = 孤儿表；清表 = 改 DB 语义（Phase 2 禁止）。且它是 50 个 test 函数 + `tests/integration/test_eda_executions_mysql.py` 的被测对象 |
| **B2** K3 `tools/eda/{managed_provider,execution_provider}.py` | 708 | `execution_provider.py` 与既有计划文件 `Execution_Provider_Interface` 同名同主题；未经用户请求不得据本审计启动该计划 |
| **B3** K8 EDA 工具适配层 `tool_adapter`(357) `synthesis_commercial`(327) `synthesis_profiles`(92) `asic_impl`(120) `fpga_impl`(142) | 1,038 | Phase 9/12（SVA/sby、OpenROAD 后端）计划交付物，属「先建后用」，非废弃 |
| **B4** `design/intake.py`(115) `tools/eda/formal_environment.py`(62) | 177 | 前者是需求摄取前置（Phase 4 语义入口），后者是 sby 环境预检；与 G1 同类——**更可能是「该接线」而非「该删」** |

### B' 类 — 不是岛，但零调用点（475 行 / 3 模块，与 §6 G1 同批裁决）

这些模块**在活加载路径上**（被可达的包 `__init__.py` 顶层 import 拉起），因此不在 10,907 行岛池里；但其公开符号在生产中无任何调用点：

| 模块 | 行数 | 加载它的 init | 零调用点的公开符号 |
|---|---|---|---|
| `app/sandbox/recovery.py` | 173 | `app/sandbox/__init__.py:34` | `SandboxRecovery`（仅出现在 init 自身与 `__all__`）；现役替代 `unified_recovery.py` 已可达 → **被取代的一代** |
| `app/agent/import_guard.py` | 161 | `app/agent/__init__.py:32` | `check_source` / `inspect_testbench` / `SourceInspection` → **护栏，应接线** |
| `app/agent/input_view.py` | 141 | `app/agent/__init__.py:33` | `assert_no_secrets` / `LLMInputView` / `InputViewError` → **护栏，应接线** |

删除任一都**必须同步修改对应 `__init__.py`**，否则 import 期即报错。

### C 级 — 勿动（本轮明确排除）

| 项 | 行数 | 保护依据 |
|---|---|---|
| **C1** X1 Golden 参考模型 12 模块 | 620 | cocotb 容器内真实加载；红线 4 |
| **C2** X2 cocotb 夹具/驱动 10 模块 | 1,300 | 同上 + Phase 8 证据来源 |
| **C3** `app/sandbox/environment.py`（`ExecutionEnvironment`） | 499 | 任务书点名保护，且实测在活路径（4 root） |
| **C4** `app/scheduling/*` 全部 | — | 任务书点名保护，实测全可达 |
| **C5** `app/sandbox/{controller,executor,storage,models,limits,unified_recovery,__init__}` | 2,291 | 现役执行链 |
| **C6** 前端 Canvas 全家族（含 `blockdiagram/`、双 Canvas） | — | 用户第 7 条指令："双 Canvas 的产品意图没有重新裁决之前，不允许因为零引用就删除相关组件" |
| **C7** `docs/tech-debt.md` 的 ENV-01 | — | 用户第 7 条指令："暂时不动" |
| **C8** B-3 JOIN 相关 | — | 用户第 7 条指令："保持关闭，不重新讨论" |

---

## 11. 需要用户裁决的具体问题

- **Q-a**：任务书写的是"**不得删除实际运行路径依赖的** …execution_infra_store… 组件"。审计结论是 `execution_infra_store.py` **不在**任何运行路径上（0 导入方）。这条保护是（i）条件句，条件不成立即可删；还是（ii）你当时按"它在用"的认知给出的绝对保护？
- **Q-b**：`app/k8s/` 是**已放弃的第二后端**，还是**将来要接的第二后端**？前者归 A2 删，后者归 B 保留并补 NOT WIRED 说明。
- **Q-c**：`PROGRESS.md:2247 / 2356` 两处"明确不动：…Sandbox/ResourceLease/WorkerLease…"——我的读法是**各阶段"变更范围"小节里的范围记录（本阶段没动）**，并非常设禁令，否则 Phase 2 任务书"决定是否删除 app/sandbox 下未接线的实现"自相矛盾。请确认或纠正这个读法。
- **Q-d**：G1 的护栏（`check_source` / `assert_no_secrets`）——本轮是**登记为待接线缺陷**，还是就地接线？后者已超出"只读审计"授权。
- **Q-e**：清理时的测试处置口径——随码删除，还是保留为契约快照？

---

## 12. 本轮没有做的事

- 未删除/修改任何 `app/`、`scripts/`、`tests/`、`web/` 文件；未改 Schema；未跑 migration。
- 未运行 `pytest` / `make verify`（本轮无代码变更，跑了也不构成新证据）。
- 未 commit。所有产物在 `scratch/tools/`（按既定约定 scratch 全部不入库）。
- 未处理 ENV-01、B-3、前端 Canvas（遵守第 7 条指令三条钉死的边界）。
- 未启动 `Execution_Provider_Interface` 计划文件对应的实施；仅记录 `app.tools.eda.execution_provider` 的可达性事实。

## 13. 裁决后复核（Phase 2b）：护栏代际判定与实际接线

用户在 §11 三项裁决中要求 G1「本轮就接线」。接线前必须先回答一个问题：
`input_view` / `import_guard` 与已接线的 `prompt_guard` 到底是**互补缺口**还是**两代重叠**。
若为后者，"接线"就是把废弃护栏重新插回活链。

### 13.1 护栏图谱：四种职责，不是两代

| 资产 | 职责 | 生产调用点 | 证据 |
|---|---|---|---|
| `prompt_guard.guard_untrusted` | 防**提示注入**（检出/转义/截断/包装） | 活，5 处 | `prompts/__init__.py:126,177,207,208`、`unified_debug.py:27` |
| `patches.check_target_allowed` | 红线 4：补丁只能打 RTL | 活 | `patches.py:985` ← `apply_model_patch`；v2 侧 `v2/debugger.py:104,149` 有 per-design `forbidden_targets()` |
| `llm_transport.redact` | **入向**脱敏（错误体回显/日志） | 活，5 处 | 全部在响应侧：`llm_transport.py:299,329,332,335,338`；`generate()` 对出向 prompt 零内容检查 |
| `input_view.assert_no_secrets` | **出向**密钥 fail-closed | **0（已补，见 13.3）** | `prompt_guard.py` 全文无 secret/token/AKIA/Bearer 规则（探测 N5 空输出） |
| `input_view.LLMInputView` | 输入视图 + `render()` | 0（**判定不接线**） | 与 `build_rtl_prompt` / `build_debug_prompt` 同职责 |
| `import_guard.check_source` | Python 源码 AST 白名单 | 0（**判定无处可接**） | 见 13.2 |

结论：不存在"两代护栏重叠"。注入防护只有一代且活着；出向密钥门禁**确实缺失**。

### 13.2 `import_guard` 是设计上死，不是漏接

它的 docstring 自陈前提是"对**要落盘成测试文件**的源码做体检"。而：

1. LLM 产出只有一种语言：`designers.py:extract_systemverilog` 强制单 ```systemverilog 围栏 + `module`/`endmodule`，不存在 Python 分支；
2. Debug 链路产出是打在 `.sv` 上的行级补丁（`debug_policy.py:415-435` → `apply_model_patch`）；
3. 要写 Python 会被两道活闸拦掉：v1 `check_target_allowed`（`FORBIDDEN_TARGETS` 含 `verification/`）+ v2 `forbidden_targets(profile)`；
4. 全仓唯一的 testbench 来源是 `examples/*/verification/*.py` 静态文件，且红线 4 禁止改动（checksum 校验）。

→ 该模块**没有可接的落盘点**。它的存在意义是"未来若开放 LLM 生成 testbench"的前置校验，属能力未上，不属漏接。
不接线、不删除，登记为 Phase 待裁决项。

### 13.3 接线落点：`RenderedPrompt.__post_init__`（一处覆盖八处）

`RenderedPrompt(` 全仓 8 个构造点：`prompts/__init__.py:135,180,227` + `v2/prompts.py:133,182,198,234,282`（v2 从 v1 import 该类，`v2/prompts.py:19`）。

为何不是"多重保险"而是**真缺口**：`build_*_prompt` 只把需求/反馈/RTL/失败现场当不可信数据转义，
而规格正文（`title` / `statement` / `condition`）经 `render_spec_for_rtl` 作为**可信内容**直接渲染在数据区之外。
LLM 生成的 spec 或人工改过的 `spec.yaml` 若混入凭据，此前会原样外发。收口层是唯一能拦住的位置。

配套改动（3 个文件，均为最小必要）：
- `app/errors.py`：新增 `SecretLeakError(ChipDesignError)`，`code=SECRET_LEAK_DETECTED`、`http_status=422`；
- `app/agent/input_view.py`：`InputViewError` 基类 `ValueError` → `SecretLeakError`（挂生产链后必须可归一化；全仓无 `except ValueError` 依赖，探测 S5 空）；
- `app/agent/prompts/__init__.py`：`RenderedPrompt.__post_init__` 调 `assert_no_secrets(self.text, where="提示词")`。

**只拒不改写**：若做静默脱敏会改变 prompt 字节，而 `recording.call_fingerprint` 只覆盖 prompt+hint，会直接打断 record/replay 对齐。

### 13.4 误报实测（接线的决策依据，非推断）

| 语料口径 | 规模 | 命中 |
|---|---|---|
| `examples/**/*.sv` | 137 | **0** |
| `examples/**/*.py`（测试台） | 75 | **0** |
| `bench/**`（.py/.json） | 61 | **0** |
| `app/models/**` | 26 | **0** |
| 重建的生产 prompt（31 spec × 真实 .sv × strict/soft） | 305 | **0** |
| 历史录制 `out/records*/` 的 `response`（会回灌进 debug prompt） | 429 | **0** |
| `docs/*.md` | 38 | 2（`docs/config.md:129`、`docs/security.md:74`，均为文档在描述这些模式本身，不入 prompt） |

附带查明的结构事实：**录制文件不存 prompt 正文**，只存 `prompt_sha256`（`recording.py:54`）。
所以"历史 prompt 会不会被踩响"只能靠重建验证，已重建 305 份，0 命中。

### 13.5 测试结果与基线对照

- `ruff check app tests`（`uv tool run --offline`）：All checks passed。
- `tests/unit/test_input_view.py`：**46 passed**（新增 6 项，含 31 参数化的真实语料防回归）。
- `tests/unit` 全量：**3302 passed / 3 failed**。
- `tests/integration` 全量：**93 passed / 3 failed / 313 deselected**。
- 6 个失败**全部为既有失败**：用 `git archive HEAD` 解出纯净副本 `scratch/baseline-head-g1/`，
  3 个单元失败在其中逐一复现（报错文本一致）；3 个集成失败同为 `ISOLATION_UNAVAILABLE`（`EDA_DOCKER_IMAGE` 未配置）。

既有失败清单（**不属于 Phase 2 范围，未动，仅登记**）：

| 用例 | 症状 | 性质 |
|---|---|---|
| `test_db_profiles.py::test_unified_schema_methods_reject_test_without_explicit_opt_in` | 本行原写“`ensure_unified_schema()` 无条件调 `ensure_schema()`，守卫失效”——**已被 §14.2 推翻** | 实为陈旧测试 + 死授权旋钮，**已修** |
| `test_legacy_history_api_v3.py::test_v3_app_factory_registers_native_history_without_old_runner` | `create_v3_app` 要求 `ConditionalObjectStore`，测试传本地 `ArtifactStore` | 契约漂移 |
| `test_serve_web.py::test_assets_are_served_with_immutable_cache_when_directory_exists` | `/assets/*` 无 `cache-control` 头 | 回归 |

### 13.6 沙箱治理处置方案（回答 §11 两问）

关键约束：Phase 2 任务书审计结论第 3 条是**"暂不引入一等 Sandbox 实体"**，
而 `SandboxInstance` 正是一等实体。因此"引入沙箱管理"必须走**不依赖 `SandboxInstance`** 的路径。

已核实的三条低成本事实：

1. **接缝已存在**：`sandbox/runtime_adapter.py:225 DockerRuntimeAdapter(controller)` 就是包装现役
   `HostSandboxController` 的适配器；`k8s/runtime_adapter.py:26 K8sRuntimeAdapter` 是其兄弟实现，`runtime_type="kubernetes"`。
   两者都实现同一 `RuntimeAdapter` Protocol（11 方法），且 `tests/unit/test_runtime_adapter.py`、`test_k8s_control.py` 已在测。
2. **k8s 链干净**：`app/k8s/*.py` 只 import `app.k8s` / `app.observability.logging` / `app.sandbox.runtime_adapter`，
   **不 import** `sandbox.instance` / `lifecycle` / `leases`。把 K1 簇拖进来的只有 `tools/eda/managed_provider.py:16-18`。
3. **infra 目录的读侧“看似已活”、写侧缺持久化**：`api/v3/implementation.py` 提供
   `/api/v3/implementation/environments[/{id}]` 只读端点，数据源写的是
   `sandbox/environment.py:485 _registry` 内存单例（`create_builtin_environments()` 硬编码 4 条）；
   而 `persistence/execution_infra_store.py:38 EnvironmentStore` 恰是它的 MySQL 镜像 —— 只差没人 import。
   **（§14.3 实测推翻“已活”）** 生产路径从不调用 `register_builtin_environments()`，两个端点实际**恒返空**。

据此，`execution_infra_store` **必须拆开判**（不应整块保留或删除）：

| 组件 | 依赖 | 与"暂不引入一等 Sandbox 实体" | 处置 |
|---|---|---|---|
| `EnvironmentStore` + 表 `..._environments` | 仅 `ExecutionEnvironment`（**现役**） | 相容 | **接线**（2b-1，已做）：实际接在端点读取收口而非注册表，见 §14.3 |
| `InstanceStore` + 表 `..._instances` | `SandboxInstance` | **冲突** | NOT WIRED，保留代码与表，等 §11 裁决 3 是否推翻结论 |
| `MySQLSandboxLeaseStore` + 表 `..._leases` | `SandboxLease` | **冲突**，且与 `platform_unified_attempt_leases` 的 fencing、`scheduling/leases.py` 三套 lease 语义重叠 | NOT WIRED；沙箱并发额度改由 `scheduling.ResourceLeaseStore` 承担 |

分阶段（均不在本轮实施，等授权）：
- **2b-1**：`EnvironmentStore` 接进 environments 读侧（DB 可用则读库、否则回落 builtins 并在响应里标注来源），零新表、零 DDL 变更
  —— 现有表由活迁移链已建好。**（已完成，但落点改为端点收口，理由见 §14.3）**
- **2b-2**：`RuntimeAdapter` 作为唯一运行时抽象，`HostSandboxController` 收敛为其 Docker 实现；清理 §3 K1 中真重复的 `ContainerSpec`/`RuntimeContainerSpec`、`MountSpec`/`RuntimeMountSpec` 两套模型。
- **2b-3**：`K8sRuntimeAdapter` 挂注册表，按 `runtime_type` 选择；`app/k8s` 由岛转活。
- **2b-4**：Lease 三词汇改名（§8），`file_lease` 误名优先。

## 14. Phase 2b 执行轮（2026-12-11）：删除、定性更正与 2b-1

本轮把 §13 里“只登记”的部分推到了结论，并对两条自己的判定做了证据推翻。
详细执行记录在 `PROGRESS.md` 的《Workspace Phase 2b（续）》；本节只写审计口径的变化。

### 14.1 护栏命运最终版：三个符号，三种下场

| 资产 | §13 结论 | 本轮结果 |
|---|---|---|
| `assert_no_secrets` | 真缺口，已接线 | 保留，并从 `input_view.py` 搬入 `prompt_guard.py`（入向/出向同模块） |
| `LLMInputView` | 不接线（与 builder 重叠） | **已删除**。用户裁决：“不赞成长期保留两个没有实际生产职责的抽象” |
| `import_guard` | 不接线不删除，登记为能力待上项 | **已删除**（同上）。理由：它不是一个“漏接的安全能力”，而是依赖尚未上线的产品能力，留着会让人误以为已有防护 |

删除前四项核查（全部实测）：动态导入 **0**；外部 API/插件入口 **0**（`app/api/v3/schemas.py:956 def _check_source`
是 pydantic 校验器同名，误命中已排除）；类型定义依赖仅 `app/agent/__init__.py` 门面，而门面消费者 **0**；
测试中的独立契约已全部迁移，未随文件消失（去向表见 PROGRESS.md 续节 §二）。
量化：删除产品码 **300 行**、测试码 **237 行**（含上一轮自加的 68 行），新增 `test_prompt_secret_gate.py` **44 例**。
`docs/security.md` 同步 6 处 + 新增 §6.5（不再宣称已不存在的防护）。

### 14.2 §13.5 的“安全相关”定性不成立（自我推翻）

复核链条：`ensure_schema()` 只读校验、不执行 DDL → 库名门禁对它无意义；`b21c4c8 fix(arch): decouple IDE
data management from execution image gate`（2026-12-10）**刻意移除**该门禁并附 IDE 端点实测 200；
而失败用例在 `d3bfa56` 引入、早于该提交且未同步。按原定性“恢复守卫”等于回退架构决策、重新引入 404。

真正的缺陷是两个：测试陈旧（已拆为两条各锁一半契约）+ `allow_test` 死旋钮（已删；`migrate.py:248` 原本真在传
`allow_test=True`，看起来像在授权、实际什么卡都没放）。全仓其余 11 个 `ensure_unified_schema()` 调用点本来就无参调用。
写侧 `apply_unified_schema(allow_test=…)` 守卫未动。

审计教训：**失败测试不是安全属性**。把它当“守卫失效”上报前应先查提交历史；否则修复动作会反转一项已落地的架构决策。

### 14.3 2b-1 已落地，但落点与 §12/§13.6 的方案不同

新发现的硬事实（推翻了“读侧已活”）：生产代码**无任何位置调用** `register_builtin_environments()`（只有 `tests/`），
所以 `_registry` 在生产进程里是空的 → `GET /api/v3/implementation/environments` **恒返空列表**、
详情端点**恒 404**；同时 `execution_infra_store` 零 import、零测试。即“码死 + 读侧也死”，只是被内置硬编码掩盖了症状。

因此没按原计划“接进 `get_environment_registry()`”：该函数返回内存类型 `EnvironmentRegistry`，其消费者
`sandbox/lifecycle.py:92`、`sandbox/orchestrator.py:257`、`tools/eda/managed_provider.py:69` 全在用户划定不动的
K1/K3 簇里；改单例后端会同时改变执行侧语义并引入“启动期注册全局单例”的隐式副作用。
实际落点：`EnvironmentStore.__init__` 对齐 unified 约定（`ensure_unified_schema()`），新增
`resolve_environments()` / `resolve_environment()`，两个端点走收口并透出三态 `source`
（`mysql` / `builtin_no_db` / `builtin_empty`），故障按本文件既有约定返 503、**绝不降级成内置清单**。
零新表零 DDL（`exec_infra_01_environments` 已在 `PLATFORM_MIGRATIONS` 与 26 条 `UNIFIED_MIGRATIONS` 中）。
执行侧注册表缺口保留为 TD-03，归 2b-2 裁决。

### 14.4 口径变化

| 项 | §13.5 记录 | 本轮实测 |
|---|---|---|
| `tests/unit` 全量 | 3 failed / 3302 passed | **2 failed / 3309 passed**（删除后一度 3/3288；本轮 +20 例新测试、回收 1 条失败） |
| 既有失败 | 3 条（含 db_profiles） | **2 条**（TD-01 / TD-02）；db_profiles 已修 |
| `verification_digest` | 6/6 漂移（由 `app/errors.py` 引入） | **零额外漂移**：6 个值与 §13.5 时逐字相同，闭包内仍只有 `app/errors.py` |
| 新测试可信度 | — | 归因实验：临时回退两处接线 → 5 failed / 15 passed；还原后 md5 逐字相同 |

---

## 附：本报告的产物与可复现命令

| 文件 | 说明 |
|---|---|
| `scratch/tools/audit_phase2_islands_v3.py` | 修正版可达性（含包 init 传导 + CLI root） |
| `scratch/tools/phase2a_islands_v3.md` | 51 岛 / 10,907 行明细 + sandbox 归属 + 边界复核 |
| `scratch/tools/triage_islands.py` → `phase2a_island_triage.md` | 假阳性排除（H1 main / H2 py 字符串 / H3 非 py / H4 文档 / H5 测试） |
| `scratch/tools/fix_pkg_init.py` | 包 init 漏判量化（21 个误判） |
| `scratch/tools/probe_gens.sh` / `probe_gens2.sh` / `probe_gens3.sh` / `probe_gens4.sh` | 护栏代际判定（M/L/N/Q 四组） |
| `scratch/tools/probe_wire_site.sh` | `RenderedPrompt` 8 构造点、异常基类依赖面 |
| `scratch/tools/measure_secret_fp.py` / `measure_prompt_fp.py` / `scan_recordings.py` | 误报实测（299 语料 / 305 prompt / 429 response，全 0） |
| `scratch/tools/probe_sandbox_shape.sh` / `probe_infra_shape.sh` | 沙箱接缝形状与 infra 目录读写侧归属 |
| `scratch/baseline-head-g1/` | `git archive HEAD` 纯净副本，用于既有失败归因 |
| `scratch/tools/BENCH_DEBUG_REPLAY.after-g1.json` | 接线后 p55 replay 门禁产物（失败为既有，非本次引入） |
| `scratch/tools/probe_del_guard.sh` / `verify_guard_removal.sh` / `check_digest_drift.sh` / `attr_probe.sh` / `count_cases.sh` / `round_scale.sh` | §14 各项取证与归因（删除前四项核查、漂移复核、接线回退实验） |
| `scratch/tools/unit_after_removal.log` / `unit_after_2b1.log` / `it_after_2b1.log` | 本轮单元与集成原始输出 |
| `scratch/tools/probe_cli_entries.sh` / `probe_intent.sh` / `probe_lease_naming.sh` / `probe_db_coupling.sh` / `probe_verify_control.sh` / `probe_cluster_facade.sh` / `probe_runquery.sh` / `probe_facade_final.sh` / `probe_guards.sh` / `probe_provider.sh` | 各项专项取证 |
| `scratch/tools/tier_sum.py` | 分簇求和（排除项 2,222 / 候选 8,987） |
| `scratch/tools/extract_constraints.py` → `user_constraints.md` | 从 transcript 还原用户约束原话（Q775 = jsonl-line 3364） |
