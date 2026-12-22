# Phase 2 Stage A v3 — 修正版不可达岛（含包 init 传导 + CLI 入口）

root 数 38（v2 为 38）；模块总数 685；岛 48 个 / 9747 行（v2 为 75 / 12045）
其中包 init 1 个；`app.sandbox*` 5 个 / 1360 行

## 1. 修正后仍生产不可达的 app/ 模块
| 模块 | 行数 | 测试导入方 | 是否包 init |
|---|---|---|---|
| `app.api.v2.store` | 24 | 0 | 否 |
| `app.design.intake` | 115 | 1 | 否 |
| `app.k8s` | 424 | 1 | 是 |
| `app.k8s.job_controller` | 483 | 1 | 否 |
| `app.k8s.runtime_adapter` | 111 | 1 | 否 |
| `app.models.reference.apb_model` | 29 | 1 | 否 |
| `app.models.reference.async_fifo_model` | 41 | 1 | 否 |
| `app.models.reference.axi_lite_model` | 49 | 1 | 否 |
| `app.models.reference.fifo_model` | 119 | 0 | 否 |
| `app.models.reference.spi_model` | 44 | 1 | 否 |
| `app.models.reference.uart_model` | 38 | 1 | 否 |
| `app.models.run_projection` | 147 | 1 | 否 |
| `app.runtime.run_query` | 654 | 1 | 否 |
| `app.sandbox.cleanup` | 197 | 2 | 否 |
| `app.sandbox.lifecycle` | 336 | 3 | 否 |
| `app.sandbox.orchestrating_executor` | 123 | 1 | 否 |
| `app.sandbox.orchestrator` | 357 | 2 | 否 |
| `app.sandbox.runtime_adapter` | 347 | 2 | 否 |
| `app.security.bootstrap` | 147 | 0 | 否 |
| `app.tools.eda.asic_impl` | 120 | 1 | 否 |
| `app.tools.eda.cli` | 172 | 0 | 否 |
| `app.tools.eda.execution_provider` | 466 | 4 | 否 |
| `app.tools.eda.formal_environment` | 62 | 0 | 否 |
| `app.tools.eda.fpga_impl` | 142 | 1 | 否 |
| `app.tools.eda.managed_provider` | 259 | 1 | 否 |
| `app.tools.eda.synthesis_commercial` | 327 | 1 | 否 |
| `app.tools.eda.synthesis_profiles` | 92 | 1 | 否 |
| `app.tools.eda.tool_adapter` | 357 | 1 | 否 |
| `app.tools.eda.waveform` | 28 | 0 | 否 |
| `app.verification.drivers` | 160 | 0 | 否 |
| `app.verification.execution_models` | 517 | 3 | 否 |
| `app.verification.execution_service` | 864 | 1 | 否 |
| `app.verification.execution_store` | 956 | 3 | 否 |
| `app.verification.packages.apb_cases` | 111 | 0 | 否 |
| `app.verification.packages.apb_model` | 36 | 0 | 否 |
| `app.verification.packages.async_fifo_cases` | 188 | 0 | 否 |
| `app.verification.packages.async_fifo_model` | 59 | 0 | 否 |
| `app.verification.packages.axi_lite_cases` | 156 | 0 | 否 |
| `app.verification.packages.axi_lite_model` | 53 | 0 | 否 |
| `app.verification.packages.collector` | 114 | 1 | 否 |
| `app.verification.packages.drivers` | 148 | 0 | 否 |
| `app.verification.packages.fifo_cases` | 101 | 0 | 否 |
| `app.verification.packages.fifo_model` | 33 | 0 | 否 |
| `app.verification.packages.spi_cases` | 107 | 0 | 否 |
| `app.verification.packages.spi_model` | 43 | 0 | 否 |
| `app.verification.packages.uart_cases` | 132 | 0 | 否 |
| `app.verification.packages.uart_model` | 76 | 0 | 否 |
| `app.verification.serial_drivers` | 83 | 0 | 否 |

## 2. v2 -> v3 被救回的模块（原判死，实为随包加载或被 CLI 入口带动）
- `app.api` ← `app.api.app`, `app.api.v2.app`, `app.api.v3.app`, `app.api.v3.serve`
- `app.api.v3` ← `app.api.v3.app`, `app.api.v3.serve`, `app.scheduling.serve`, `app.workflow.unified.cli`
- `app.canvas` ← `app.api.v2.app`, `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`
- `app.events` ← `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`, `app.scheduling.serve`
- `app.observability` ← `app.api.app`, `app.api.v2.app`, `app.api.v3.app`, `app.api.v3.serve`
- `app.protocols` ← `app.api.app`, `app.api.v2.app`, `app.api.v3.app`, `app.api.v3.serve`
- `app.registry` ← `app.api.app`, `app.api.v2.app`, `app.api.v3.app`, `app.api.v3.serve`
- `app.sandbox` ← `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`, `app.scheduling.serve`
- `app.sandbox.recovery` ← `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`, `app.scheduling.serve`
- `app.settings` ← `app.api.v2.app`, `app.api.v3.app`, `app.api.v3.serve`, `app.scheduling.serve`
- `app.state` ← `app.api.app`, `app.api.v2.app`, `app.workflow.v2.cli`, `scripts.run_workflow`
- `app.storage` ← `app.api.app`, `app.api.v2.app`, `app.api.v3.app`, `app.api.v3.serve`
- `app.tools.eda.job_advanced` ← `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`, `app.scheduling.serve`
- `app.tools.eda.job_lint` ← `app.scheduling.serve`, `app.tools.eda.job_lint`
- `app.tools.eda.job_simulation` ← `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`, `app.scheduling.serve`
- `app.workflow` ← `app.api.v2.app`, `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`
- `app.workflow.unified` ← `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`, `app.scheduling.serve`

## 3. app/sandbox 模块归属（修正后）
| 模块 | 行数 | 可达 root |
|---|---|---|
| `app.sandbox` | 85 | `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`, `app.scheduling.serve`, `app.workflow.unified.cli` |
| `app.sandbox.cleanup` | 197 | — 不可达 — |
| `app.sandbox.controller` | 770 | `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`, `app.scheduling.serve`, `app.workflow.unified.cli` |
| `app.sandbox.environment` | 538 | `app.api.v3.app`, `app.api.v3.serve`, `app.scheduling.serve`, `app.workflow.unified.cli`, `scripts.read_v2_history` |
| `app.sandbox.executor` | 438 | `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`, `app.scheduling.serve`, `app.workflow.unified.cli` |
| `app.sandbox.instance` | 249 | `app.api.v3.app`, `app.api.v3.serve`, `app.scheduling.serve`, `app.workflow.unified.cli`, `scripts.read_v2_history` |
| `app.sandbox.leases` | 443 | `app.api.v3.app`, `app.api.v3.serve`, `app.scheduling.serve`, `app.workflow.unified.cli`, `scripts.read_v2_history` |
| `app.sandbox.lifecycle` | 336 | — 不可达 — |
| `app.sandbox.limits` | 88 | `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`, `app.scheduling.serve`, `app.workflow.unified.cli` |
| `app.sandbox.models` | 319 | `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`, `app.scheduling.serve`, `app.workflow.unified.cli` |
| `app.sandbox.orchestrating_executor` | 123 | — 不可达 — |
| `app.sandbox.orchestrator` | 357 | — 不可达 — |
| `app.sandbox.reclaim` | 194 | `scripts.reclaim_containers` |
| `app.sandbox.recovery` | 173 | `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`, `app.scheduling.serve`, `app.workflow.unified.cli` |
| `app.sandbox.runtime_adapter` | 347 | — 不可达 — |
| `app.sandbox.storage` | 453 | `app.api.v3.app`, `app.api.v3.serve`, `app.persistence.migrate`, `app.scheduling.serve`, `app.workflow.unified.cli` |
| `app.sandbox.unified_recovery` | 122 | `app.scheduling.serve` |

## 4. 关键相邻模块可达性（不得删边界，修正后）
- `app.persistence.execution_infra_store`：✅ 5 root
- `app.tools.eda.managed_provider`：❌ 不可达
- `app.tools.eda.execution_provider`：❌ 不可达
- `app.k8s.job_controller`：❌ 不可达
- `app.k8s.runtime_adapter`：❌ 不可达
- `app.verification.execution_store`：❌ 不可达
- `app.verification.execution_service`：❌ 不可达
- `app.verification.execution_models`：❌ 不可达
- `app.runtime.run_query`：❌ 不可达
- `app.sandbox.leases`：✅ 5 root
- `app.sandbox.recovery`：✅ 8 root
- `app.sandbox.lifecycle`：❌ 不可达
- `app.sandbox.orchestrator`：❌ 不可达
- `app.sandbox.instance`：✅ 5 root
- `app.sandbox.cleanup`：❌ 不可达
- `app.sandbox.runtime_adapter`：❌ 不可达
- `app.sandbox.orchestrating_executor`：❌ 不可达
- `app.models.reference.fifo_model`：❌ 不可达
- `app.verification.serial_drivers`：❌ 不可达
