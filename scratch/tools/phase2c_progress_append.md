
## Workspace Phase 2C：A 级历史实现清理的删除前核查（2026-12-12）

按授权进入 Phase 2C。**本轮删除 0 个文件**：审计 §10 的 A 级 4,727 行在当前工作树下几乎全部不成立。完整逐项证据落在 `docs/architecture/execution-infrastructure-audit.md` §7；本节只记结论与命令。

### 一、命令与结果

| 命令 | 结果 |
|---|---|
| `python -m scratch.tools.audit_phase2_islands_v3` | **48 岛 / 9,747 行**（审计时 51 / 10,907）；减少的 3 岛 / 1,160 行是 2b-1 接线的连带效应 |
| `python -m scratch.tools.probe_a_level` | 19 个目标模块的导入方 / 动态引用 / 文档承诺清单（`scratch/tools/probe_a_level.out`） |
| `git ls-files app/api/v2 app/workflow/v2` | **24 个文件都在 HEAD 中**（见 §三） |

### 二、为什么 A 级几乎全部不成立

| 项 | 行数 | 结论 | 关键证据 |
|---|---|---|---|
| A1 K1 沙箱编排簇 | 1,687 | **不可删** | `instance`/`leases` 已被接线的 A3 拖活（5 root）；`lifecycle`/`orchestrator`/`cleanup`/`orchestrating_executor`（1,013 行）被 B2 `managed_provider` import，删则 B2 ImportError |
| A2 K2（k8s + runtime_adapter） | 1,420 | 不删 | 既有裁决 |
| A3 `execution_infra_store` | 448 | 不删 | 2b-1 已接线 |
| A4 `run_query` + `run_projection` | 801 | 不删 | `docs/decisions.md` P14 明确"保留" |
| A5-a `security.bootstrap` | 147 | 不删 | 运维入口（`CDA_PLATFORM_BOOTSTRAP_ADMINS` 门禁），OIDC 部署初始化只能靠它 |
| A5-b `tools.eda.cli` | 172 | 不删 | 装配现役 EDA 模块（sby/openroad/yosys/schematic/probe） |
| A5-c `tools.eda.waveform` | 28 | 不删 | `docs/plan-extended-phases.md` §11.2 计划交付物 |
| A5-d `api.v2.store` | 24 | 暂不删 | 0 导入方兼容 shim，但所在 v2 包在 HEAD 中实际存在（§三） |

动态导入：全仓唯一 `__import__` 在 `execution_infra_store.py:430-431`（datetime/uuid），与 A 级候选无关。

### 三、顺带查出的记录矛盾（未处置）

`git ls-files` 与 `git log` 显示 `app/api/v2/`（6 文件）与 `app/workflow/v2/`（18 文件）在 HEAD 中被跟踪、工作树无修改、最后修改于 `eab8047 phase-6` / `d3bfa56`；而 PROGRESS/BLOCKERS 记录"阶段 4b 已删除 `app/api/v2` 全部 7 个源文件与 `app/workflow/v2` 16 个源文件"。可达性脚本把 `app/api/*/app.py` 一律当 root，所以 v2 闭包"可达"、不进岛清单——这也是审计只把 `api.v2.store` 列为零导入方的原因。

### 四、需要裁决才能继续的三项

1. **A1 的 1,013 行**：删四个模块必须同时删 B2 `managed_provider`(259)，并回退 Phase 2d 刚实施的 TD-03 硬约束与 `execution-infrastructure-design.md` §7 的裁决对象。
2. **A4 的 801 行**：`docs/decisions.md` P14 的"保留"是否仍有效。
3. **v2 源码去留**（§三）。

### 五、本轮没做的事

- **未删除、未修改任何 `app/`、`tests/`、`scripts/`、`web/` 源文件**；只改了 `docs/architecture/execution-infrastructure-audit.md`（追加 §7）与本文件。
- 未 commit（HEAD 仍为 `fbaffea`）；未改 Schema、未跑 migration、未动历史数据。
- 未处理 B 级（B1–B4）与 B' 类；未处理 C 级保护项。
- 取证产物：`scratch/tools/probe_a_level.py` / `.out`、`scratch/tools/phase2a_islands_v3.md`（重跑）、`scratch/tools/audit_doc_phase2c.md`。
