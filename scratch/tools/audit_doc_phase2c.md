
## 7. Phase 2C 删除前核查（2026-12-12）

按"A 级历史实现清理"授权先做删除前核查。**本轮删除 0 个文件**：审计 §10 的 A 级 4,727 行在当前工作树下几乎全部不成立，逐项证据如下（全部实测，非阅读推断）。

### 7.1 可达性重算（当前工作树）

`scratch/tools/audit_phase2_islands_v3.py` 重跑：**48 岛 / 9,747 行**（审计时 51 / 10,907）。减少的 3 岛 / 1,160 行正是 2b-1 的连带效应——`app.persistence.execution_infra_store` 被 `app/api/v3/implementation.py` 接线后，它 import 的 `app.sandbox.instance`(249) 与 `app.sandbox.leases`(443) 一起变成**生产可达（5 root）**。

### 7.2 逐项判定

| 项 | 审计判定 | 本轮核查结论 | 证据 |
|---|---|---|---|
| **A1** K1 全簇 1,687 行 | A 级可删 | **不可删**（须拆开看） | `instance`/`leases` 已被接线的 A3 拖活；`lifecycle`/`orchestrator`/`cleanup`/`orchestrating_executor`（1,013 行）虽不可达，但被 B2 `app.tools.eda.managed_provider` import（`SandboxLifecycleManager` / `LifecycleError`），删则 B2 必然 ImportError |
| **A2** K2 全簇 1,420 行 | A 级可删 | **不删**（既有裁决） | 用户已裁决"`execution_infra_store` 与 `app/k8s/*` 都是为沙箱管理写的，不删" |
| **A3** `execution_infra_store` 448 行 | A 级可删 | **不删**（已接线） | 2b-1 已把 `EnvironmentStore` 接进 `/api/v3/implementation/environments*`，它不再是死码 |
| **A4** `run_query` + `run_projection` 801 行 | A 级可删 | **不删**（显式决策保留） | `docs/decisions.md` P14："保留 `RunProjection`、`RunQueryService`、统一授权读取与 `EnterpriseRunSource`"；`scratch/tools/user_constraints.md` 记录同一句用户约束原话 |
| **A5-a** `app.security.bootstrap` 147 行 | A 级可删 | **不删**（运维入口） | docstring 自述"这是正式模块，不是一次性脚本；由部署方在受控环境调用一次"；带 `CDA_PLATFORM_BOOTSTRAP_ADMINS` 白名单门禁；OIDC 部署的首个租户/管理员只能靠它 |
| **A5-b** `app.tools.eda.cli` 172 行 | A 级可删 | **不删**（装配现役模块） | 0 导入方且无 `__main__` 入口，但它装配 `sby`/`openroad`/`yosys`/`schematic`/`probe` 这些现役或在建的 EDA 模块，与 B3/B4 同属"先建后用" |
| **A5-c** `app.tools.eda.waveform` 28 行 | A 级可删 | **不删**（计划交付物） | `docs/plan-extended-phases.md` §11.2 把它列为波形采集交付物（`WaveformRef`） |
| **A5-d** `app.api.v2.store` 24 行 | A 级可删 | **暂不删**（待澄清） | 0 导入方的兼容 shim，但它所在的 `app/api/v2/` 包在 HEAD 中**实际存在 6 个源文件**（见 7.3），与"阶段 4b 已删除"的记录矛盾 |

动态导入核查：全仓唯一的 `__import__` 出现在 `app/persistence/execution_infra_store.py:430-431`（`datetime` / `uuid`），与任何 A 级候选无关——**无动态引用**。

### 7.3 顺带查出的记录矛盾（不在本轮处置范围）

`git ls-files` 显示 `app/api/v2/`（`__init__`/`app`/`runner`/`schemas`/`service`/`store`）与 `app/workflow/v2/`（18 个文件）**都在 HEAD 中被跟踪且工作树无修改**；`git log` 显示它们最后修改于 `eab8047 phase-6` / `d3bfa56 feat: IDE v1 双画布全链路`。而 `PROGRESS.md` / `BLOCKERS.md` 记录"阶段 4b（2026-12-01）删除 `app/api/v2` 全部 7 个源文件、`app/workflow/v2` 16 个源文件"。

可达性脚本把 `app/api/*/app.py` 一律当 root，因此 `app.api.v2.app` 的依赖闭包全部"可达"、不计入岛——这解释了审计 §3 为什么只把 `api.v2.store` 列为零导入方。**该矛盾需要先澄清（记录超前于代码，还是删除发生在另一分支），才能判断 v2 源码是否属于本轮清理范围。**

### 7.4 需要裁决才能继续的三项

1. **A1 的 1,013 行**：删 `lifecycle`/`orchestrator`/`cleanup`/`orchestrating_executor` 必须同时删 B2 的 `managed_provider`(259)，并回退 Phase 2d 刚在 `lifecycle`/`orchestrator`/`managed_provider` 上实施的 TD-03 硬约束与 `execution-infrastructure-design.md` §7 的裁决对象。
2. **A4 的 801 行**：`docs/decisions.md` P14 的"保留"是否仍然有效。
3. **v2 源码去留**：见 7.3。
