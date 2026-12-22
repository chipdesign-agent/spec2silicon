# Phase 2 Stage A v2 — 不可达岛、入口归属、动态导入

root 数 38；模块总数 700；含动态导入调用 3 处

## 1. app/ 下生产不可达模块（无任何 root 可传导）
| 模块 | 行数 | 测试导入方数 | 备注 |
|---|---|---|---|
| `app.agent` | 101 | 0 | |
| `app.agent.import_guard` | 161 | 1 | |
| `app.agent.input_view` | 141 | 1 | |
| `app.agent.v2` | 1 | 0 | |
| `app.api` | 8 | 2 | |
| `app.api.v2` | 1 | 0 | |
| `app.api.v2.store` | 24 | 0 | |
| `app.api.v3` | 14 | 0 | |
| `app.canvas` | 30 | 0 | |
| `app.design` | 66 | 1 | |
| `app.design.intake` | 115 | 1 | |
| `app.events` | 19 | 0 | |
| `app.k8s` | 424 | 1 | |
| `app.k8s.job_controller` | 483 | 1 | |
| `app.k8s.runtime_adapter` | 111 | 1 | |
| `app.models` | 23 | 0 | |
| `app.models.reference.apb_model` | 29 | 1 | |
| `app.models.reference.async_fifo_model` | 41 | 1 | |
| `app.models.reference.axi_lite_model` | 49 | 1 | |
| `app.models.reference.fifo_model` | 119 | 0 | |
| `app.models.reference.spi_model` | 44 | 1 | |
| `app.models.reference.uart_model` | 38 | 1 | |
| `app.models.run_projection` | 147 | 1 | |
| `app.observability` | 5 | 0 | |
| `app.persistence.execution_infra_store` | 448 | 0 | |
| `app.protocols` | 109 | 0 | |
| `app.registry` | 77 | 0 | |
| `app.runtime` | 6 | 1 | |
| `app.runtime.run_query` | 654 | 1 | |
| `app.sandbox` | 85 | 0 | |
| `app.sandbox.cleanup` | 197 | 2 | |
| `app.sandbox.instance` | 249 | 2 | |
| `app.sandbox.leases` | 443 | 3 | |
| `app.sandbox.lifecycle` | 329 | 3 | |
| `app.sandbox.orchestrating_executor` | 123 | 1 | |
| `app.sandbox.orchestrator` | 346 | 2 | |
| `app.sandbox.recovery` | 173 | 1 | |
| `app.sandbox.runtime_adapter` | 402 | 2 | |
| `app.scheduling` | 79 | 1 | |
| `app.security.bootstrap` | 147 | 0 | |
| `app.settings` | 4 | 0 | |
| `app.state` | 27 | 0 | |
| `app.storage` | 5 | 1 | |
| `app.tools` | 1 | 0 | |
| `app.tools.eda.asic_impl` | 120 | 1 | |
| `app.tools.eda.cli` | 172 | 0 | |
| `app.tools.eda.execution_provider` | 466 | 4 | |
| `app.tools.eda.formal_environment` | 62 | 0 | |
| `app.tools.eda.fpga_impl` | 142 | 1 | |
| `app.tools.eda.managed_provider` | 242 | 1 | |
| `app.tools.eda.synthesis_commercial` | 327 | 1 | |
| `app.tools.eda.synthesis_profiles` | 92 | 1 | |
| `app.tools.eda.tool_adapter` | 357 | 1 | |
| `app.tools.eda.waveform` | 28 | 0 | |
| `app.verification.drivers` | 160 | 0 | |
| `app.verification.execution_models` | 517 | 3 | |
| `app.verification.execution_service` | 864 | 1 | |
| `app.verification.execution_store` | 956 | 3 | |
| `app.verification.packages.apb_cases` | 111 | 0 | |
| `app.verification.packages.apb_model` | 36 | 0 | |
| `app.verification.packages.async_fifo_cases` | 188 | 0 | |
| `app.verification.packages.async_fifo_model` | 59 | 0 | |
| `app.verification.packages.axi_lite_cases` | 156 | 0 | |
| `app.verification.packages.axi_lite_model` | 53 | 0 | |
| `app.verification.packages.collector` | 114 | 1 | |
| `app.verification.packages.drivers` | 148 | 0 | |
| `app.verification.packages.fifo_cases` | 101 | 0 | |
| `app.verification.packages.fifo_model` | 33 | 0 | |
| `app.verification.packages.spi_cases` | 107 | 0 | |
| `app.verification.packages.spi_model` | 43 | 0 | |
| `app.verification.packages.uart_cases` | 132 | 0 | |
| `app.verification.packages.uart_model` | 76 | 0 | |
| `app.verification.serial_drivers` | 83 | 0 | |
| `app.workflow` | 1 | 0 | |
| `app.workflow.unified` | 1 | 3 | |

**合计 75 个模块 / 12045 行**（其中 `app.sandbox*` 占 2347 行）

## 2. app/sandbox 各模块的 root 归属（判断绑在哪代 API 上）
| 模块 | 行数 | 可到达它的 root |
|---|---|---|
| `app.sandbox` | 85 | — |
| `app.sandbox.cleanup` | 197 | — |
| `app.sandbox.controller` | 770 | `app.api.v3.app`, `app.api.v3.serve`, `app.scheduling.serve` |
| `app.sandbox.environment` | 499 | `app.api.v3.app`, `app.api.v3.serve` |
| `app.sandbox.executor` | 438 | `app.scheduling.serve` |
| `app.sandbox.instance` | 249 | — |
| `app.sandbox.leases` | 443 | — |
| `app.sandbox.lifecycle` | 329 | — |
| `app.sandbox.limits` | 88 | `app.api.v3.app`, `app.api.v3.serve`, `app.scheduling.serve` |
| `app.sandbox.models` | 319 | `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`, `app.scheduling.serve`, `app.workflow.unified.cli`, `scripts.migrate_db`, `scripts.read_v2_history` |
| `app.sandbox.orchestrating_executor` | 123 | — |
| `app.sandbox.orchestrator` | 346 | — |
| `app.sandbox.reclaim` | 194 | `scripts.reclaim_containers` |
| `app.sandbox.recovery` | 173 | — |
| `app.sandbox.runtime_adapter` | 402 | — |
| `app.sandbox.storage` | 453 | `app.api.v3.app`, `app.api.v3.serve`, `app.scheduling.serve`, `app.workflow.unified.cli` |
| `app.sandbox.unified_recovery` | 122 | `app.scheduling.serve` |

## 3. 关键相邻模块可达性（三条不得删边界）
- `app.persistence.execution_infra_store`：❌ 不可达
- `app.tools.eda.managed_provider`：❌ 不可达
- `app.k8s.job_controller`：❌ 不可达
- `app.k8s.runtime_adapter`：❌ 不可达
- `app.scheduling.serve`：✅ 1 root `app.scheduling.serve`
- `app.verification.execution_store`：❌ 不可达
- `app.runtime.isolation`：✅ 21 root `app.api.app`, `app.api.v2.app`, `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`, `app.scheduling.serve`
- `app.runtime.workspace`：✅ 21 root `app.api.app`, `app.api.v2.app`, `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`, `app.scheduling.serve`

## 4. 动态导入扫描（防静态图漏判）
- `app.persistence.execution_infra_store` → `datetime`
- `app.persistence.execution_infra_store` → `uuid`
- `tests.unit.test_orfs_run_store` → `datetime`
- 含 `import_module/__import__/exec/eval` 字样的文件 7 个：`app/agent/import_guard.py`, `app/persistence/execution_infra_store.py`, `bench/cirfix/upstream/prototype/fitness.py`, `bench/cirfix/upstream/prototype/repair.py`, `tests/unit/test_import_guard.py`, `tests/unit/test_orfs_run_store.py`, `tests/unit/test_spec_coverage.py`
