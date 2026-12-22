# Phase 2 Stage A — app/sandbox 生产引用审计（只读）

## 0. 方法
- 扫描范围：`app`, `scripts`, `tests`, `bench` 下全部 `.py`（排除 `__pycache__` / `.venv` / `node_modules` / `tests/fixtures`），共 700 文件
- 解析：`ast` 抽取 `import` / `from-import`（含相对导入归一化）构建模块级导入图
- 入口定义（root）：含 `if __name__ == "__main__"` 的 `app/` 或 `scripts/` 模块 ∪ `app/api/**/app.py` → 共 38 个 root
- 可达性：从 root 做 BFS 闭包；不可达 = 无任何生产入口可传导到该模块

## 1. 模块级结论
| 模块 | 行数 | 生产导入方 | 测试导入方 | 生产可达 |
|---|---|---|---|---|
| `app.sandbox` | 85 | 0 | 0 | ❌ 不可达 |
| `app.sandbox.cleanup` | 197 | 0 | 2 | ❌ 不可达 |
| ↳ 内部被引用 | | 1: `app.sandbox.orchestrator` | | |
| `app.sandbox.controller` | 770 | 2: `app.api.v3.execution`, `app.scheduling.serve` | 3 | ✅ app.scheduling.serve → app.sandbox.controller |
| ↳ 内部被引用 | | 5: `app.sandbox`, `app.sandbox.executor`, `app.sandbox.lifecycle`, `app.sandbox.recovery`, `app.sandbox.unified_recovery` | | |
| `app.sandbox.environment` | 499 | 3: `app.api.v3.implementation`, `app.persistence.execution_infra_store`, `app.tools.eda.managed_provider` | 5 | ✅ app.api.v3.app → app.api.v3.implementation → app.sandbox.environment |
| ↳ 内部被引用 | | 2: `app.sandbox.lifecycle`, `app.sandbox.orchestrator` | | |
| `app.sandbox.executor` | 438 | 3: `app.scheduling.serve`, `app.scheduling.unified_simulation`, `app.tools.eda.job_verdict` | 1 | ✅ app.scheduling.serve → app.sandbox.executor |
| ↳ 内部被引用 | | 1: `app.sandbox` | | |
| `app.sandbox.instance` | 249 | 2: `app.persistence.execution_infra_store`, `app.tools.eda.managed_provider` | 2 | ❌ 不可达 |
| ↳ 内部被引用 | | 2: `app.sandbox.cleanup`, `app.sandbox.lifecycle` | | |
| `app.sandbox.leases` | 443 | 1: `app.persistence.execution_infra_store` | 3 | ❌ 不可达 |
| ↳ 内部被引用 | | 2: `app.sandbox.cleanup`, `app.sandbox.orchestrator` | | |
| `app.sandbox.lifecycle` | 329 | 1: `app.tools.eda.managed_provider` | 3 | ❌ 不可达 |
| ↳ 内部被引用 | | 2: `app.sandbox.cleanup`, `app.sandbox.orchestrator` | | |
| `app.sandbox.limits` | 88 | 0 | 1 | ✅ app.scheduling.serve → app.sandbox.controller → app.sandbox.limits |
| ↳ 内部被引用 | | 2: `app.sandbox.controller`, `app.sandbox.executor` | | |
| `app.sandbox.models` | 319 | 8: `app.api.v3.execution`, `app.api.v3.schemas`, `app.regression.unified_evidence`, `app.scheduling.unified_publication`, `app.scheduling.unified_simulation`, `app.tools.eda.job_verdict`, `app.tools.eda.managed_provider`, `app.workflow.unified.evidence` | 5 | ✅ app.api.v3.app → app.api.v3.execution → app.sandbox.models |
| ↳ 内部被引用 | | 8: `app.sandbox`, `app.sandbox.controller`, `app.sandbox.executor`, `app.sandbox.lifecycle`, `app.sandbox.recovery`, `app.sandbox.runtime_adapter`, `app.sandbox.storage`, `app.sandbox.unified_recovery` | | |
| `app.sandbox.orchestrating_executor` | 123 | 0 | 1 | ❌ 不可达 |
| `app.sandbox.orchestrator` | 346 | 0 | 2 | ❌ 不可达 |
| ↳ 内部被引用 | | 1: `app.sandbox.orchestrating_executor` | | |
| `app.sandbox.reclaim` | 194 | 1: `scripts.reclaim_containers` | 1 | ✅ scripts.reclaim_containers → app.sandbox.reclaim |
| `app.sandbox.recovery` | 173 | 0 | 1 | ❌ 不可达 |
| ↳ 内部被引用 | | 1: `app.sandbox` | | |
| `app.sandbox.runtime_adapter` | 402 | 2: `app.k8s.job_controller`, `app.k8s.runtime_adapter` | 2 | ❌ 不可达 |
| `app.sandbox.storage` | 453 | 7: `app.api.v3.app`, `app.api.v3.execution`, `app.api.v3.schemas`, `app.api.v3.unified_runs`, `app.runtime.run_query`, `app.scheduling.serve`, `app.tools.eda.job_verdict` | 3 | ✅ app.api.v3.app → app.sandbox.storage |
| ↳ 内部被引用 | | 3: `app.sandbox`, `app.sandbox.executor`, `app.sandbox.recovery` | | |
| `app.sandbox.unified_recovery` | 122 | 2: `app.scheduling.serve`, `app.scheduling.unified_worker` | 1 | ✅ app.scheduling.serve → app.sandbox.unified_recovery |

## 2. 待核符号的生产/测试引用分布（按文件数）
- `CONTAINER_NAME_PATTERN`: app=2 scripts=0 tests=0 bench=0 md=0
- `ContainerInspection`: app=6 scripts=0 tests=3 bench=0 md=0
- `ContainerRef`: app=8 scripts=0 tests=0 bench=0 md=0
- `ContainerSpec`: app=6 scripts=0 tests=3 bench=0 md=2
- `ContainerState`: app=12 scripts=0 tests=4 bench=0 md=1
- `DEFAULT_LOG_BUDGET_BYTES`: app=3 scripts=0 tests=0 bench=0 md=0
- `DEFAULT_PREVIEW_BYTES`: app=3 scripts=0 tests=0 bench=0 md=1
- `ExecutionOutcome`: app=5 scripts=0 tests=2 bench=0 md=0
- `ExecutionRecord`: app=7 scripts=0 tests=3 bench=0 md=0
- `ExecutionStore`: app=8 scripts=0 tests=0 bench=0 md=2
- `FailureClass`: app=6 scripts=0 tests=2 bench=0 md=1
- `HostSandboxController`: app=10 scripts=0 tests=5 bench=0 md=3
- `LogChunk`: app=4 scripts=0 tests=1 bench=0 md=0
- `METRICS_RETENTION_HOURS`: app=2 scripts=0 tests=0 bench=0 md=0
- `METRICS_SAMPLE_INTERVAL_S`: app=2 scripts=0 tests=0 bench=0 md=1
- `ManagedDockerExecutor`: app=4 scripts=0 tests=1 bench=0 md=3
- `MetricsStore`: app=5 scripts=0 tests=0 bench=0 md=1
- `MountSpec`: app=7 scripts=0 tests=1 bench=0 md=0
- `ObservedResources`: app=3 scripts=0 tests=0 bench=0 md=0
- `PULL_TIMEOUT_S`: app=2 scripts=0 tests=0 bench=0 md=0
- `RECOVERY_LIMIT`: app=2 scripts=0 tests=0 bench=0 md=0
- `RecoveryAction`: app=2 scripts=0 tests=0 bench=0 md=0
- `RecoveryReport`: app=2 scripts=0 tests=0 bench=0 md=0
- `ResolvedImage`: app=5 scripts=0 tests=3 bench=0 md=1
- `ResourceSample`: app=6 scripts=0 tests=0 bench=0 md=0
- `SAMPLE_INTERVAL_S`: app=2 scripts=0 tests=0 bench=0 md=0
- `STOP_GRACE_S`: app=2 scripts=0 tests=0 bench=0 md=0
- `SandboxRecovery`: app=2 scripts=0 tests=1 bench=0 md=1
- `StopReport`: app=3 scripts=0 tests=1 bench=0 md=0
- `Verdict`: app=20 scripts=1 tests=18 bench=0 md=0
- `classify_failure`: app=8 scripts=1 tests=2 bench=0 md=0
- `container_name`: app=12 scripts=0 tests=6 bench=0 md=0
- `ensure_docker_available`: app=2 scripts=0 tests=0 bench=0 md=0
- `execution_payload`: app=2 scripts=0 tests=0 bench=0 md=0
- `observed_from_inspection`: app=3 scripts=0 tests=1 bench=0 md=0

## 3. 入口 root 清单
- `app.api.app`
- `app.api.v2.app`
- `app.api.v3.app`
- `app.api.v3.serve`（__main__）
- `app.persistence.migrate`（__main__）
- `app.scheduling.serve`（__main__）
- `app.settings.providers`（__main__）
- `app.settings.rotate`（__main__）
- `app.storage.migrate`（__main__）
- `app.tools.eda.bundle`（__main__）
- `app.tools.eda.job_advanced`（__main__）
- `app.tools.eda.job_lint`（__main__）
- `app.tools.eda.job_simulation`（__main__）
- `app.tools.eda.streamout`（__main__）
- `app.workflow.unified.cli`（__main__）
- `app.workflow.v2.cli`（__main__）
- `scripts.bench_debug`（__main__）
- `scripts.check_results`（__main__）
- `scripts.compare_models`（__main__）
- `scripts.configure_local_dev_login`（__main__）
- `scripts.gen_storage_env`（__main__）
- `scripts.migrate_db`（__main__）
- `scripts.p55_gate`（__main__）
- `scripts.probe_env`（__main__）
- `scripts.read_v2_history`（__main__）
- `scripts.reclaim_containers`（__main__）
- `scripts.regress`（__main__）
- `scripts.report_fifo_runs`（__main__）
- `scripts.run_coverage`（__main__）
- `scripts.run_debug_samples`（__main__）
- `scripts.run_fifo_sim`（__main__）
- `scripts.run_ladder`（__main__）
- `scripts.run_workflow`（__main__）
- `scripts.serve_api`（__main__）
- `scripts.serve_web`（__main__）
- `scripts.smoke_llm`（__main__）
- `scripts.storage_selftest`（__main__）
- `scripts.verify`（__main__）
