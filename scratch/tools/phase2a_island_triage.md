# Phase 2 Stage A -- island false-positive triage

| module | H1 main | H2 py-string-ref | H3 nonpy-ref | H4 doc-ref | H5 test-import |
|---|---|---|---|---|---|
| `app.agent` | - | 0 | 0 | 0 | 38 |
| `app.agent.import_guard` | - | 0 | 0 | 0 | 1 |
| `app.agent.input_view` | - | 0 | 0 | 0 | 1 |
| `app.agent.v2` | - | 0 | 0 | 0 | 0 |
| `app.api` | - | 0 | 2 | 5 | 46 |
| `app.api.v2` | - | 0 | 0 | 1 | 0 |
| `app.api.v2.store` | - | 0 | 0 | 0 | 0 |
| `app.api.v3` | - | 0 | 2 | 5 | 39 |
| `app.canvas` | - | 0 | 0 | 0 | 4 |
| `app.design` | - | 0 | 0 | 0 | 36 |
| `app.design.intake` | - | 0 | 0 | 0 | 1 |
| `app.events` | - | 0 | 0 | 0 | 3 |
| `app.k8s` | - | 0 | 0 | 0 | 1 |
| `app.k8s.job_controller` | - | 0 | 0 | 0 | 1 |
| `app.k8s.runtime_adapter` | - | 0 | 0 | 0 | 1 |
| `app.models` | - | 0 | 4 | 2 | 107 |
| `app.models.reference.apb_model` | - | 0 | 0 | 0 | 1 |
| `app.models.reference.async_fifo_model` | - | 0 | 0 | 0 | 1 |
| `app.models.reference.axi_lite_model` | - | 0 | 0 | 0 | 1 |
| `app.models.reference.fifo_model` | - | 0 | 2 | 0 | 1 |
| `app.models.reference.spi_model` | - | 0 | 0 | 0 | 1 |
| `app.models.reference.uart_model` | - | 0 | 2 | 0 | 1 |
| `app.models.run_projection` | - | 0 | 0 | 0 | 1 |
| `app.observability` | - | 0 | 0 | 0 | 2 |
| `app.persistence.execution_infra_store` | - | 0 | 0 | 0 | 0 |
| `app.protocols` | - | 0 | 0 | 1 | 7 |
| `app.registry` | - | 0 | 0 | 1 | 6 |
| `app.runtime` | - | 0 | 1 | 0 | 45 |
| `app.runtime.run_query` | - | 0 | 0 | 0 | 1 |
| `app.sandbox` | - | 0 | 0 | 0 | 14 |
| `app.sandbox.cleanup` | - | 0 | 0 | 0 | 2 |
| `app.sandbox.instance` | - | 0 | 0 | 0 | 2 |
| `app.sandbox.leases` | - | 0 | 0 | 0 | 3 |
| `app.sandbox.lifecycle` | - | 0 | 0 | 0 | 3 |
| `app.sandbox.orchestrating_executor` | - | 0 | 0 | 0 | 1 |
| `app.sandbox.orchestrator` | - | 0 | 0 | 0 | 2 |
| `app.sandbox.recovery` | - | 0 | 0 | 0 | 1 |
| `app.sandbox.runtime_adapter` | - | 0 | 0 | 0 | 2 |
| `app.scheduling` | - | 0 | 0 | 4 | 23 |
| `app.security.bootstrap` | - | 0 | 0 | 0 | 0 |
| `app.settings` | - | 0 | 1 | 2 | 14 |
| `app.state` | - | 0 | 0 | 0 | 3 |
| `app.storage` | - | 0 | 1 | 1 | 59 |
| `app.tools` | - | 0 | 2 | 5 | 58 |
| `app.tools.eda.asic_impl` | - | 0 | 0 | 0 | 1 |
| `app.tools.eda.cli` | - | 0 | 0 | 0 | 0 |
| `app.tools.eda.execution_provider` | - | 0 | 0 | 0 | 4 |
| `app.tools.eda.formal_environment` | - | 0 | 0 | 0 | 0 |
| `app.tools.eda.fpga_impl` | - | 0 | 0 | 0 | 1 |
| `app.tools.eda.managed_provider` | - | 0 | 0 | 0 | 1 |
| `app.tools.eda.synthesis_commercial` | - | 0 | 0 | 0 | 1 |
| `app.tools.eda.synthesis_profiles` | - | 0 | 0 | 0 | 1 |
| `app.tools.eda.tool_adapter` | - | 0 | 0 | 0 | 1 |
| `app.tools.eda.waveform` | - | 0 | 0 | 0 | 0 |
| `app.verification.drivers` | - | 0 | 6 | 0 | 2 |
| `app.verification.execution_models` | - | 0 | 0 | 0 | 3 |
| `app.verification.execution_service` | - | 0 | 0 | 0 | 1 |
| `app.verification.execution_store` | - | 0 | 0 | 0 | 3 |
| `app.verification.packages.apb_cases` | - | 0 | 2 | 0 | 0 |
| `app.verification.packages.apb_model` | - | 0 | 0 | 0 | 0 |
| `app.verification.packages.async_fifo_cases` | - | 0 | 2 | 0 | 0 |
| `app.verification.packages.async_fifo_model` | - | 0 | 0 | 0 | 0 |
| `app.verification.packages.axi_lite_cases` | - | 0 | 2 | 0 | 0 |
| `app.verification.packages.axi_lite_model` | - | 0 | 0 | 0 | 0 |
| `app.verification.packages.collector` | - | 0 | 0 | 0 | 1 |
| `app.verification.packages.drivers` | - | 0 | 6 | 0 | 2 |
| `app.verification.packages.fifo_cases` | - | 0 | 1 | 0 | 0 |
| `app.verification.packages.fifo_model` | - | 0 | 1 | 0 | 2 |
| `app.verification.packages.spi_cases` | - | 0 | 2 | 0 | 0 |
| `app.verification.packages.spi_model` | - | 0 | 0 | 0 | 0 |
| `app.verification.packages.uart_cases` | - | 0 | 2 | 0 | 0 |
| `app.verification.packages.uart_model` | - | 0 | 1 | 0 | 0 |
| `app.verification.serial_drivers` | - | 0 | 4 | 0 | 0 |
| `app.workflow` | - | 0 | 1 | 3 | 34 |
| `app.workflow.unified` | - | 0 | 1 | 1 | 27 |

## 明细（命中内容）
### `app.api`
- H3 非 py 引用: `.env.example`, `docker/app.compose.yml`
- H4 文档引用: `PROGRESS.md`, `README.md`, `docs/deployment.md`, `docs/execution-evidence-audit.md`, `docs/runbook.md`

### `app.api.v2`
- H4 文档引用: `docs/execution-evidence-audit.md`

### `app.api.v3`
- H3 非 py 引用: `.env.example`, `docker/app.compose.yml`
- H4 文档引用: `PROGRESS.md`, `README.md`, `docs/deployment.md`, `docs/execution-evidence-audit.md`, `docs/runbook.md`

### `app.models`
- H3 非 py 引用: `examples/fifo/verification/fifo_test.py`, `examples/fifo/verification_hidden/fifo_hidden_test.py`, `examples/uart/verification/uart_test.py`, `examples/uart/verification_hidden/uart_hidden_test.py`
- H4 文档引用: `BLOCKERS.md`, `PROGRESS.md`

### `app.models.reference.fifo_model`
- H3 非 py 引用: `examples/fifo/verification/fifo_test.py`, `examples/fifo/verification_hidden/fifo_hidden_test.py`

### `app.models.reference.uart_model`
- H3 非 py 引用: `examples/uart/verification/uart_test.py`, `examples/uart/verification_hidden/uart_hidden_test.py`

### `app.protocols`
- H4 文档引用: `COMPAT.md`

### `app.registry`
- H4 文档引用: `COMPAT.md`

### `app.runtime`
- H3 非 py 引用: `docker/Dockerfile`

### `app.scheduling`
- H4 文档引用: `COMPAT.md`, `docs/decisions.md`, `docs/execution-evidence-audit.md`, `docs/runbook.md`

### `app.settings`
- H3 非 py 引用: `.env.example`
- H4 文档引用: `docs/config.md`, `docs/decisions.md`

### `app.storage`
- H3 非 py 引用: `Makefile`
- H4 文档引用: `docs/runbook.md`

### `app.tools`
- H3 非 py 引用: `docker/Dockerfile`, `scripts/docker_build_tools.sh`
- H4 文档引用: `ACCEPTANCE_REPORT.md`, `BLOCKERS.md`, `PROGRESS.md`, `docs/coverage.md`, `docs/toolchain-bundle.md`

### `app.verification.drivers`
- H3 非 py 引用: `examples/apb/verification/apb_test.py`, `examples/apb/verification_hidden/apb_hidden_test.py`, `examples/async_fifo/verification/async_fifo_test.py`, `examples/async_fifo/verification_hidden/async_fifo_hidden_test.py`, `examples/axi_lite/verification/axi_lite_test.py`, `examples/axi_lite/verification_hidden/axi_lite_hidden_test.py`

### `app.verification.packages.apb_cases`
- H3 非 py 引用: `examples/apb/verification_packages/enhanced_v1/verification/apb_enhanced_test.py`, `examples/apb/verification_packages/enhanced_v1/verification_hidden/apb_enhanced_hidden_test.py`

### `app.verification.packages.async_fifo_cases`
- H3 非 py 引用: `examples/async_fifo/verification_packages/enhanced_v1/verification/async_fifo_enhanced_test.py`, `examples/async_fifo/verification_packages/enhanced_v1/verification_hidden/async_fifo_enhanced_hidden_test.py`

### `app.verification.packages.axi_lite_cases`
- H3 非 py 引用: `examples/axi_lite/verification_packages/enhanced_v1/verification/axi_lite_enhanced_test.py`, `examples/axi_lite/verification_packages/enhanced_v1/verification_hidden/axi_lite_enhanced_hidden_test.py`

### `app.verification.packages.drivers`
- H3 非 py 引用: `examples/apb/verification_packages/enhanced_v1/verification_hidden/apb_enhanced_hidden_test.py`, `examples/async_fifo/verification_packages/enhanced_v1/verification_hidden/async_fifo_enhanced_hidden_test.py`, `examples/axi_lite/verification_packages/enhanced_v1/verification_hidden/axi_lite_enhanced_hidden_test.py`, `examples/fifo/verification_packages/enhanced_v1/verification_hidden/fifo_enhanced_hidden_test.py`, `examples/spi/verification_packages/enhanced_v1/verification_hidden/spi_enhanced_hidden_test.py`, `examples/uart/verification_packages/enhanced_v1/verification_hidden/uart_enhanced_hidden_test.py`

### `app.verification.packages.fifo_cases`
- H3 非 py 引用: `examples/fifo/verification_packages/enhanced_v1/verification/fifo_enhanced_test.py`

### `app.verification.packages.fifo_model`
- H3 非 py 引用: `examples/fifo/verification_packages/enhanced_v1/verification_hidden/fifo_enhanced_hidden_test.py`

### `app.verification.packages.spi_cases`
- H3 非 py 引用: `examples/spi/verification_packages/enhanced_v1/verification/spi_enhanced_test.py`, `examples/spi/verification_packages/enhanced_v1/verification_hidden/spi_enhanced_hidden_test.py`

### `app.verification.packages.uart_cases`
- H3 非 py 引用: `examples/uart/verification_packages/enhanced_v1/verification/uart_enhanced_test.py`, `examples/uart/verification_packages/enhanced_v1/verification_hidden/uart_enhanced_hidden_test.py`

### `app.verification.packages.uart_model`
- H3 非 py 引用: `examples/uart/verification_packages/enhanced_v1/verification_hidden/uart_enhanced_hidden_test.py`

### `app.verification.serial_drivers`
- H3 非 py 引用: `examples/spi/verification/spi_test.py`, `examples/spi/verification_hidden/spi_hidden_test.py`, `examples/uart/verification/uart_test.py`, `examples/uart/verification_hidden/uart_hidden_test.py`

### `app.workflow`
- H3 非 py 引用: `pyproject.toml`
- H4 文档引用: `BLOCKERS.md`, `PROGRESS.md`, `README.md`

### `app.workflow.unified`
- H3 非 py 引用: `pyproject.toml`
- H4 文档引用: `README.md`
