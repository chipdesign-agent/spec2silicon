# 统一执行证据平台 — 只读架构审计（历史快照）

> **当前状态提示（2026-12-01）**：本文保留审计时的代码与拓扑事实，不代表当前默认部署。文中的旧独立 `/v2/health`、`app/api/v2/app.py` 与 8000 控制台 API 属于历史快照；当前默认产品入口为 `/api/v3/*` 与 Workspace Canvas，旧独立 v2 API 已停装，`/v2` 与 `/v2/*` 在同源入口固定返回 410 `V2_API_RETIRED`；`app/api/v2`（6 个文件）与 `app/workflow/v2`（18 个文件）源码**仍在 HEAD 中、并未删除**（2026-12-13 实测，`git log --all --diff-filter=D` 查不到删除提交），此前"阶段 4b 已删除、仅留 `app/workflow/v2/dependencies.py`"的说法与仓库不符，见 `BLOCKERS.md`「阶段 4b 记录更正（2026-12-12）」。当前状态以 `PROGRESS.md`「旧 v2 工作流退役」、`BLOCKERS.md` 和旧 v2 退役计划为准。

> 审计性质：**只读**。本次审计未修改任何源码、数据库结构、迁移、API 契约、Docker 配置、MinIO 对象或执行流程；未创建迁移；未启动 compose；未对现网 MySQL / MinIO 实例执行任何写操作。
>
> 审计目的：为后续设计 **Unified Execution Evidence（统一执行证据）** 模型提供完整、可复用、可追溯的现状底稿。本文只描述"代码里已经存在什么"，所有"应该怎么做"集中在第 G 节，并与事实严格分区。

## 0. 审计方法与标记约定

| 标记 | 含义 |
|---|---|
| ✅ 事实 | 已通过阅读源码/配置确认，附文件路径与函数名 |
| ⚠️ 未验证 | 代码可读但未在真实集群/实例上运行验证（例如 compose 实际启动结果、MinIO 桶配额是否生效） |
| 🔮 建议 | 属于第 G 节的架构建议，不代表现状 |

阅读路径：`app/persistence/*`（表结构）→ `app/storage/*`（对象存储）→ `app/api/v2/*`（无容器编排的执行链）→ `app/workflow/v2/*`（工作流与产物）→ `app/scheduling/*` + `app/sandbox/*`（企业受管执行）→ `app/api/v3/*`（企业 API）→ `web/src/*`（前端）→ `docker/*` + `Makefile` + `.env.example`（部署）。

> **补充审计（2026-11-25）**：按「Design Management & RTL-to-Run Lifecycle」需求追加了设计域审计，事实汇总见第 **H** 节；详细设计拆成 6 份配套文档（`design-management-architecture.md`、`design-revision-and-snapshot-design.md`、`canvas-persistence-design.md`、`design-to-run-workflow.md`、`run-design-binding-design.md`、`design-provenance-and-revision-diff.md`）。本节与 H 节均为只读审计，未修改任何代码或数据库。

**本次审计明确未覆盖（不得据此下结论）**：

- 未实际连接 MySQL 执行 `SHOW TABLES` / `SHOW INDEX`，表清单来自 DDL 源码（`app/persistence/platform_db.py`、`app/persistence/artifact_index.py`）。
- 未实际访问 MinIO 列出对象，key 结构来自 `ArtifactRef.relative_path` 与 `MinioArtifactBackend` 实现。
- 未启动 `docker/app.compose.yml` / `docker/storage.compose.yml`，部署结论均为配置文本层面（⚠️）。
- 未审计 `scripts/` 下全部脚本与 `docs/deployment.md` 与现网的一致性。
- 前端只审计到 API 客户端与页面/组件清单，未逐页核对交互细节。

---

# 1. MySQL Schema Inventory

## 1.1 迁移与 Schema 管理机制 ✅

| 事实 | 位置 |
|---|---|
| 迁移单元为 `Migration(name, statements)`，带 sha256 checksum；重放时 checksum 不符直接拒绝 | `app/persistence/schema.py`（`Migration`、`apply_migrations`、`verify_migrations`，`MIGRATIONS_TABLE = "platform_schema_migrations"`） |
| 平台库迁移清单：`base` → `phase4_platform_runs` → `phase5_run_environment` → `phase7_settings` → `phase7_llm_providers` | `app/persistence/platform_db.py`（`PLATFORM_MIGRATIONS`） |
| 服务启动**只做只读校验**：`PlatformDatabase.ensure_schema()`，缺表/版本不符直接 fail-closed；DDL 只在 `python -m app.persistence.migrate schema-apply` 执行 | `platform_db.py`（`ensure_schema` / `apply_schema`）、`app/persistence/migrate.py` |
| Artifact 索引表是**独立迁移** `base_artifacts`，表名默认 `artifacts`，可用 `CDA_MYSQL_TABLE` 改名 | `app/persistence/artifact_index.py`（`artifacts_migration`、`SCHEMA_TEMPLATE`） |
| v2 / v3 / 迁移命令都会调用 `require_same_mysql_target(...)`，强制平台表与 Artifact 索引落在**同一 host/port/database** | `app/api/v2/app.py`、`app/api/v3/app.py`、`app/persistence/migrate.py`、`app/persistence/db_profiles.py`（`require_same_mysql_target`） |
| Profile 三套：`main` / `test` / `scratch`；main 上执行破坏性 DDL 需要 `CDA_ALLOW_MAIN_DDL=1` 且提供 `CDA_MYSQL_MAIN_MIGRATION_USER` | `db_profiles.py`、`.env.example` |

结论：**平台库与 Artifact 索引同库不同表**，迁移受 checksum 保护，不存在运行时隐式建表（`platform_db.py` 模块头注释明确写入该约束）。

## 1.2 表清单总览（按职责分组）✅

共 **35 张 `platform_*` 表 + 1 张 `artifacts` 索引表 + 1 张 `platform_schema_migrations` 迁移标记表**。全部来自上述两处 DDL。

### A. 身份与空间（租户/项目/工作区/成员/会话/令牌/审计）

| 表 | 主键 | 关键索引 | 职责 |
|---|---|---|---|
| `platform_tenants` | `tenant_id` | — | 租户。`display_name`、`created_at` |
| `platform_projects` | `(tenant_id, project_id)` | — | 项目，隶属租户 |
| `platform_workspaces` | `(tenant_id, project_id, workspace_id)` | `platform_workspaces_owner(owner_subject)` | 工作区，含 `owner_subject`、`visibility`（默认 `private`） |
| `platform_memberships` | `(subject, scope_key)` | `_tenant(tenant_id, scope_level)`、`_source(subject, source)` | 成员关系；`scope_level` 决定团队/项目/工作区级授权 |
| `platform_sessions` | `token_hash` | `_subject`、`_expiry` | 浏览器会话（OIDC 登录）；`csrf_token`、`revoked_at` |
| `platform_login_attempts` | `state_hash` | `_expiry` | OIDC state/PKCE 一次性记录 |
| `platform_service_tokens` | `token_id` | `UNIQUE _hash`、`_subject` | 服务令牌，只存哈希 |
| `platform_local_tokens` | `token_id` | `UNIQUE _hash`、`_subject` | `CDA_AUTH_MODE=local_token` 的开发令牌 |
| `platform_audit` | `audit_id` (AUTO_INCREMENT) | `_subject(subject, created_at)`、`_tenant` | 授权审计；`context_json` 为 MEDIUMTEXT |
| `platform_legacy_runs` | `legacy_run_id` | `_scope(tenant_id, project_id, workspace_id)` | 旧 run → 工作区的显式映射（`mapped_by`/`note`/`mapped_at`）；不复制旧数据 |

### B. 调度与资源（企业链路）

| 表 | 主键 | 关键索引 | 职责 |
|---|---|---|---|
| `platform_jobs` | `job_id` CHAR(32) | `UNIQUE (scope_key, subject, idempotency_key)`；`_state(state, priority, queued_at)`；`_tenant`；`_scope`；`_worker` | 作业申请与状态机；**请求/批准资源分列**；`fencing_token`、`attempt` |
| `platform_attempts` | `attempt_id` CHAR(32) | `UNIQUE (job_id, attempt)`；`_worker(worker_id, state)` | 单次领取记录；`fencing_token`、`worker_id`、`host_id`、`state`、`outcome` |
| `platform_resource_leases` | `lease_id` CHAR(32) | `UNIQUE (job_id, attempt)`；`_active(released_at, scope_key)`；`_subject`；`_tenant`；`_host` | CPU/内存租约；`released_at` 为空表示仍占用 |
| `platform_quotas` | `quota_key` | `_kind(kind)` | 并发/CPU/内存上限（`kind` 区分租户/项目/工作区等） |
| `platform_hosts` | `host_id` | — | 宿主容量与保留量（`reserved_cpus` 默认 1、`reserved_memory_mib` 默认 1024） |
| `platform_worker_leases` | `worker_id` | `_expiry(state, expires_at)`、`_host` | Worker 心跳租约；`last_job_id` |
| `platform_scheduler_leases` | `lease_name`（固定 `"scheduler"`） | — | 调度器领导者单行租约；`holder`、`fencing_token`、`expires_at` |
| `platform_tenant_rotation` | `tenant_id` | — | 租户轮转公平性游标（`last_served_at`） |

### C. 受管容器与执行证据（企业链路）

| 表 | 主键 | 关键索引 | 职责 |
|---|---|---|---|
| `platform_executions` | `execution_id` CHAR(32) | `UNIQUE (job_id, attempt, stage)`；`_container(container_id)`；`_scope(scope_key, started_at)` | 一次受管容器执行；镜像 `image_reference`+`image_id`；批准/观测资源分列；`log_ref`；终态 `state`/`exit_code`/`failure_class`/`oom_killed` |
| `platform_metrics_samples` | `sample_id` (AUTO_INCREMENT) | `_execution(execution_id, sampled_at)`、`_container` | `docker stats` 采样；`sampled_max` 标记是否峰值 |
| `platform_simulation_results` | `execution_id` | `_job(scope_key, job_id, attempt)` | 仿真结论：`tests`/`failures`/`skipped`/`expected_tests`/`verdict`/`outcome`/`reason` + `evidence_json` |
| `platform_run_events` | `event_id` (AUTO_INCREMENT) | `UNIQUE (run_id, seq)`；`_scope(scope_key, run_id, seq)`；`_created` | 运行事件流（SSE 数据源）；`kind`、`payload_json` |
| `platform_run_cursors` | `run_id` | — | 事件 seq 单调递增的单行计数器 |

### D. 运行（v2 链路）

| 表 | 主键 | 关键索引 | 职责 |
|---|---|---|---|
| `platform_runs` | `run_id` VARCHAR(64) | `_status(status, submitted_at)`、`_design(design, submitted_at)` | v2 运行元数据；`request_json`、`report_ref_json`、`errors_json`、`history_json`、`isolation_json`、`environment_json`（phase5 新增可空列）、`counts_text`、`attempt`（目前恒为 1） |

### E. 产物索引

| 表 | 主键 | 关键索引 | 职责 |
|---|---|---|---|
| `artifacts`（表名可配） | `(run_id, name, version)` | 仅主键；`list_runs` 走 `SELECT DISTINCT run_id` | Artifact 元信息（不含字节）；`object_key` = `ArtifactRef.relative_path` |

### F. 工具注册表 / 插件 / 网关 / 画布 / 设置

| 表 | 主键 | 职责 |
|---|---|---|
| `platform_registry_entries` | `(tenant_id, entry_id)` | 工具登记（kind/source_kind/ecosystem/transport/status/current_revision） |
| `platform_registry_revisions` | `(tenant_id, entry_id, revision)` | 版本：`adapter`/`parser`/`image_digest`/`endpoint_ref`/`secret_ref`/`capabilities_json`/`params_json` |
| `platform_registry_health` | `(tenant_id, entry_id, revision)` | 健康探测结果与过期时间 |
| `platform_tool_bindings` | `binding_id`；`UNIQUE (scope_key, run_id, stage)` | 某 run 某阶段实际绑定的工具版本 + `evidence_checksum` |
| `platform_gateway_endpoints` | `(scope_key, endpoint_id)` | 外部网关端点批准（`host_allowlist_json`、`allow_private`） |
| `platform_plugin_manifests` | `(scope_key, plugin_id, version)` | 插件清单（`image_digest`、`command_names_json`、`profiles_json`、`status`） |
| `platform_component_releases` | `release_id` | 组件发布批准（`artifact_checksum`、`approved`） |
| `platform_canvas_proposals` | `proposal_id` | 画布补丁提案：`base_run_id`/`attempt`/`stage`/`patch_checksum`/`status`/`rerun_plan_json`/`manifest_ref_json` |
| `platform_settings` | `(tenant_id, owner, setting_key)` | 服务端设置；敏感值落 `secret_token`（AES-256-GCM），`value_json` 只存非敏感值 |
| `platform_llm_providers` | `(tenant_id, provider_id)` | 租户级模型提供方；`api_key_token` 加密、`is_default` 由代码维护单默认 |

### G. 非 MySQL 的持久化 ✅

| 存储 | 位置 | 表 | 说明 |
|---|---|---|---|
| SQLite | `runs/regression.db` | `batch`、`run`、`baseline` | 回归批次与基线；`app/persistence/regression_store.py` 使用 `sqlite3`，与 MySQL 无关联 |

> 这意味着"证据"分散在 **MySQL（平台库 + artifacts 索引）+ MinIO + 本地文件系统 + SQLite 回归库** 四处，没有统一主键。

## 1.3 核心表职责与关系（逐表）

### platform_runs（v2 运行）✅

写入点唯一：`app/persistence/run_store.py` 的 `MySqlRunStore`。

- `create(run_id, design, request, submitted_at)`：只接受 `PENDING`；1062 重复键转换为 `ConfigurationError`。
- `mark_running(run_id, started_at, isolation, environment)`：`WHERE status='PENDING'`，影响行数不为 1 即报错。
- `finish(run_id, status, report_ref, counts, errors, history, isolation, environment)`：一次写入 `status`/`finished_at`/`report_ref_json`/`counts_text`/`errors_json`/`history_json`/`isolation_json`/`environment_json`。
- `mark_interrupted(message)`：把 `status IN ('PENDING','RUNNING')` 全部改为 `INTERRUPTED`，并向 `errors_json` 追加 `{"code": "INTERRUPTED"}`。
- `count_active()`：`COUNT(*) WHERE status IN ('PENDING','RUNNING')`。
- `stats()`：按状态聚合（PASSED/FAILED/BLOCKED/INTERRUPTED/ERROR/RUNNING）。

状态枚举：`PENDING`、`RUNNING`、`PASSED`、`FAILED`、`BLOCKED`、`ERROR`、`INTERRUPTED`（`run_store.py` 的 `RUN_STATUSES`；终态集合见 `app/models/run_record.py`）。

关系：`platform_runs.run_id` **没有**外键指向 `artifacts`。关联方式是字符串相等：`artifacts.run_id = platform_runs.run_id`。`report_ref_json` 里再冗余一份 `ArtifactRef`（JSON 文本）。

### platform_jobs（企业作业）✅

- 请求资源与批准资源分列：`requested_cpus/memory_mib/timeout_s` 与 `approved_cpus/...`，`clamp_json` 记录裁剪原因（`app/scheduling/models.py` 的 `clamp_resources`）。
- `state` ∈ `QUEUED`/`PREPARING`/`RUNNING`/`FINALIZING`/`FINISHED`；`outcome` ∈ `PASSED`/`FAILED`/`BLOCKED`/`TIMEOUT`/`OOM`/`CANCELED`/`INTERRUPTED`（`app/scheduling/models.py` 的 `JobState`/`JobOutcome`）。
- `base_run_id`：作业请求里由客户端给出的 base run（用于 scoped artifact 命名空间），**不是** `platform_runs.run_id` 外键。
- `fencing_token` 与 `attempt` 都在行内；`attempt` 默认 1。
- 时间列：`queued_at`、`deadline_at`、`started_at`、`finished_at`。

### platform_attempts（领取记录）✅

`app/scheduling/queue.py` 的 `_do_claim` 在同一事务内：`UPDATE platform_jobs SET state='PREPARING', fencing_token=fencing_token+1, worker_id=...`，然后 `INSERT INTO platform_attempts`，再 `INSERT INTO platform_resource_leases`。

因此 `platform_attempts.fencing_token` 与 `platform_jobs.fencing_token` 在领取时相等；任何旧 attempt 的写回都因 `WHERE fencing_token=%s` 不匹配而被拒绝（`ExecutionStore.finish`、`SimulationResultStore.save`）。

审计结论 ✅：**没有 requeue / retry 入口**。全仓没有把 `platform_jobs.attempt` 递增的 SQL（`_do_claim` 不写 `attempt`），也没有把 `FINISHED` 改回 `QUEUED` 的路径。`queue.cancel` 只允许 `QUEUED`。

### platform_executions（容器执行）✅

`app/sandbox/storage.py` 的 `ExecutionStore`：

- `begin(...)`：`ContainerState.CREATED` 插入；要求 `scope.executable`（必须工作区级）；`stage` 长度 ≤ 32。
- `mark_running(...)`：只允许 `CREATED → RUNNING`。
- `finish(...)`：只接受容器观测态 `EXITED`/`DEAD`，且 `WHERE execution_id=%s AND fencing_token=%s`。
- `for_job` / `find_by_container` / `known_container_ids`：按 job/container 反查。

`state` 取值来自 `app/sandbox/models.py` 的 `ContainerState`：`created`/`running`/`exited`/`dead`/`unknown`。`failure_class` 取 `FailureClass`（`assertion_failure`/`compile_error`/`timeout`/`oom`/`not_installed`/`license_unavailable`/`protocol_error`/`image_error`/`interrupted`/`evidence_invalid`/`unknown`）。

**这张表是"容器证据"的核心**，但 `log_ref` 只是**相对路径字符串**（见 2.9 与 4.6），不是 Artifact 引用。

### platform_simulation_results（仿真结论）✅

`SimulationResultStore.save()`：先 `SELECT * FROM platform_jobs WHERE job_id=%s FOR UPDATE`，校验 `scope_key`、`fencing_token`、`attempt`、`state='RUNNING'`，再 `INSERT`。`evidence_json` 存结构化证据摘要（含 ArtifactRef 的 JSON），XML 字节本身在 MinIO。

主键是 `execution_id`，因此**一个容器执行最多一条仿真结论**。

### platform_run_events + platform_run_cursors（事件流）✅

`app/events/store.py`：

- `EVENT_KINDS` 白名单 11 种：`job_queued`/`job_claimed`/`job_running`/`job_finished`/`execution_started`/`execution_stopped`/`resource_sample`/`tool_fallback`/`tool_blocked`/`recovery_attempt`/`session_revoked`。
- `_validate_payload`：拒绝凭据类键名，payload > 8 KiB 拒绝，`redact_locations_value` 脱敏宿主路径。
- `_next_seq`：`UPDATE platform_run_cursors SET last_seq=LAST_INSERT_ID(last_seq+1) WHERE run_id=%s`，在同一事务内取 seq。
- `append`（同事务）/`append_now`（独立事务）/`list`/`latest_seq`/`as_sse`。
- `prune(days=7)`：**已实现但无任何调用点**（全仓 grep `prune` 仅定义处命中）。

`run_id` 在此表是**逻辑命名空间**（`{tenant}.{project}.{workspace}.a{attempt}.{base_run_id}`），同样不是数据库外键。

### platform_metrics_samples ✅

`MetricsStore.record()` 每次 `docker stats` 采样写一行；`series()`/`latest()` 按 `sampled_at` 排序；`prune(hours=24)` **无调用点**。采样间隔常量 `METRICS_SAMPLE_INTERVAL_S = 2`。

### artifacts（Artifact 索引）✅

DDL 见 §5.2。关键点：主键即版本三元组，`object_key` 冗余存储了 MinIO key（与 `ArtifactRef.relative_path` 相同）。

## 1.4 JSON 字段清单 ✅

**重要事实：没有一个字段使用 MySQL 原生 `JSON` 类型。** 所有"JSON"字段都是 `TEXT`/`MEDIUMTEXT`，由 Python 侧 `json.dumps` / Pydantic 序列化，读取时再解析。

| 表 | 字段 | 类型 | 内容 |
|---|---|---|---|
| `platform_runs` | `request_json` | MEDIUMTEXT | 完整 `RunRequestV2` |
| | `report_ref_json` | TEXT | `ArtifactRef.to_manifest()` |
| | `errors_json` / `history_json` | MEDIUMTEXT | 错误与阶段历史 |
| | `isolation_json` / `environment_json` | MEDIUMTEXT | 实际生效隔离与环境身份 |
| `platform_jobs` | `request_json` | MEDIUMTEXT | 批准后的命令 + params + mounts + workdir + evidence_root |
| | `clamp_json` | TEXT | 资源裁剪原因 |
| `platform_executions` | — | — | 无 JSON 列（结构化列） |
| `platform_simulation_results` | `evidence_json` | TEXT | 证据摘要（含 ArtifactRef） |
| `platform_run_events` | `payload_json` | TEXT | 事件载荷（≤ 8 KiB，已脱敏） |
| `platform_audit` | `context_json` | MEDIUMTEXT | 授权上下文 |
| `platform_tool_bindings` | `params_json` | TEXT | 绑定参数 |
| `platform_canvas_proposals` | `patch_ref_json`/`rerun_plan_json`/`manifest_ref_json` | TEXT | 补丁与重跑计划 |
| `platform_registry_revisions` | `capabilities_json`/`params_json` | TEXT | 能力与参数模式 |
| `platform_plugin_manifests` | `capabilities_json`/`command_names_json`/`profiles_json` | TEXT | 插件声明 |
| `platform_gateway_endpoints` | `target_json`/`host_allowlist_json` | TEXT | 网关配置 |
| `platform_settings` | `value_json` | TEXT | 非敏感设置值 |
| `platform_component_releases` | `profiles_json` | TEXT | 资源档位 |

## 1.5 状态字段汇总 ✅

| 表 | 字段 | 取值 |
|---|---|---|
| `platform_runs` | `status` | PENDING / RUNNING / PASSED / FAILED / BLOCKED / ERROR / INTERRUPTED |
| `platform_runs` | `attempt` | 恒 1（DDL 注释明示"保留列以便将来续跑"） |
| `platform_jobs` | `state` | QUEUED / PREPARING / RUNNING / FINALIZING / FINISHED |
| `platform_jobs` | `outcome` | PASSED / FAILED / BLOCKED / TIMEOUT / OOM / CANCELED / INTERRUPTED |
| `platform_attempts` | `state` / `outcome` | 与 Job 同名集合 |
| `platform_executions` | `state` | created / running / exited / dead / unknown |
| `platform_executions` | `failure_class` | 11 种（含 `unknown`） |
| `platform_simulation_results` | `verdict` / `outcome` | verdict 为仿真计数推导（如 `results_xml_verified`），outcome 用 JobOutcome |
| `platform_worker_leases` | `state` | ACTIVE / LOST / STOPPED |
| `platform_memberships` | `role` / `scope_level` | 见 `app/security/authz.py` 的 `Role`/`ScopeLevel` |
| `platform_canvas_proposals` | `status` | 提案状态（`proposed`/`confirmed`/…，见 `app/canvas/models.py`） |

**没有统一的"执行状态"枚举**：v2 用 `RunStatus`，企业用 `JobState`+`JobOutcome`+`ContainerState`，前端还有 `RunLifecycle`（`app/models/run_projection.py`：QUEUED/RUNNING/FINISHED/INTERRUPTED）做投影映射。

## 1.6 时间字段 ✅

- 所有时间列均为 `DATETIME(6)`，写入前统一去时区（`_naive(...)`），库层不做默认值，全部由应用写入。
- v2：`submitted_at`、`started_at`、`finished_at`、`created_at`、`updated_at`。
- 企业：`queued_at`、`deadline_at`、`started_at`、`finished_at`（jobs）；`acquired_at`/`released_at`（leases）；`heartbeat_at`/`expires_at`（worker leases）；`sampled_at`（metrics）；`created_at`（events）。
- 业务语义上的"耗时"（duration）**没有任何列存储**，只能由 `finished_at - started_at` 事后计算；v2 的 `counts_text` 也不含时长。

## 1.7 外键与引用完整性 ✅

**全库零 FOREIGN KEY。** 所有跨表关系都是字符串列 + 应用层校验：

| 关系 | 实际连接方式 | 校验点 |
|---|---|---|
| run ↔ artifact | `artifacts.run_id = platform_runs.run_id` | 无（索引不检查 run 是否存在） |
| job ↔ attempt | `platform_attempts.job_id` | `_do_claim` 同事务插入 |
| job/attempt ↔ execution | `platform_executions (job_id, attempt, stage)` 唯一 | `ExecutionStore.begin` |
| execution ↔ simulation | `platform_simulation_results.execution_id` | `save` 内 `FOR UPDATE` 校验 |
| execution ↔ metrics | `platform_metrics_samples.execution_id` | 无 |
| run ↔ events | `platform_run_events.run_id`（逻辑命名空间） | 无 |
| execution ↔ 日志 | `platform_executions.log_ref`（相对路径字符串） | `_log_path` 越界防护（读取时） |
| job ↔ scoped artifacts | `ScopedArtifactStore` 由 `(scope, base_run_id, attempt)` 现算 `run_id` | `_check` 三重校验 |

推论：**删除/归档任何一个域对象都不会级联**，也没有"孤儿检测"任务。

## 1.8 重复与重叠概念识别 ✅

| 概念 | 存在的多份实现 | 重叠点 | 差异 |
|---|---|---|---|
| "一次运行" | `platform_runs`（v2）、`platform_jobs`（企业）、`RunWorkspace`（磁盘目录）、`platform_legacy_runs`（映射） | 都有 id、都有时间与状态 | 三套 id 互不相通；`platform_runs` 无 scope，`platform_jobs` 有 scope |
| "一次执行" | `platform_executions`（企业容器）、v2 的"每次工具调用一个 `docker run --rm`" | 都是容器 | v2 完全无记录；企业有 execution_id + fencing |
| "结论" | `platform_simulation_results`（企业）、`platform_runs.status` + `report_ref_json`（v2）、`regression.db.run` | 都是 PASS/FAIL | 企业与 v2 的判定来源不同（results.xml vs 报告派生） |
| "资源用量" | `platform_metrics_samples`（采样）、`platform_executions.observed_cpus/observed_memory_mib`、`platform_runs.isolation_json`（批准值） | 都有 CPU/内存 | 只有企业链路有真实采样；v2 只有申请值 |
| "环境身份" | `platform_runs.environment_json`、`DependencyManifest.environment`（Artifact）、`cdb` 环境报告 Artifact | 同一份信息被写 2–3 次 | v2 API 路径**从不注入** `EnvironmentIdentity`，manifest 里恒为 `unknown`（见 3.5） |
| "事件/历史" | `platform_run_events`（企业）、`platform_runs.history_json`（v2） | 都是时间线 | 事件表有 seq/SSE，history 只有字符串数组 |
| "产物索引" | `artifacts`（MySQL）、每版本 `meta.json`（MinIO）、本地目录 | 同一元信息三份 | 只有 MySQL 可检索，MinIO 是权威 |

---

# 2. MinIO Object Storage Inventory

## 2.1 后端选择与桶配置 ✅

| 事实 | 位置 |
|---|---|
| 后端由 `CDA_STORAGE_BACKEND=local|minio+mysql` 决定；缺配置或配置矛盾直接 `ConfigurationError`（fail-closed），`local` 仅用于单元测试注入 | `app/storage/factory.py`（`StorageSettings.from_env`、`build_store`） |
| 桶名默认 `cda-artifacts-<profile>`，可被 `CDA_MINIO_<PROFILE>_BUCKET` 覆盖 | `app/storage/minio_backend.py`（`MinioSettings.from_env`） |
| `require_bucket()` 只读检查，缺失即报错；`create_bucket()` 只在初始化入口调用；`clear_bucket()` 受 `require_disposable_name` 保护 | 同上 |
| 部署侧桶由 `minio-init` 一次性创建并设配额（main 100GiB / test 20 / scratch 20），并 `mc anonymous set none` | `docker/storage.compose.yml`（⚠️ 未实际启动验证） |
| 端点/凭据/secure 全部环境变量：`CDA_MINIO_ENDPOINT`、`CDA_MINIO_ACCESS_KEY`、`CDA_MINIO_SECRET_KEY`、`CDA_MINIO_SECURE` | `.env.example`、`minio_backend.py` |

本地目录角色：`storage_summary()` 明确 `byte_authority=minio`、`meta_authority=mysql`、`local_role=cache`（`app/storage/artifact_store.py`）。

## 2.2 Object key 生成 ✅

唯一来源是 `ArtifactRef.relative_path`（`app/models/artifacts.py`）：

```
<run_id>/<name>/v<version:04d>/<filename>
```

`MinioArtifactBackend` **直接把该字符串当 object key**，不做任何再映射（`minio_backend.py: put()`）。每个对象旁写一个 `meta.json`，key 为同目录下的 `meta.json`（`ArtifactStore._meta_key(ref)`）。

因此对象命名空间完全由 `run_id` 决定：

- v2：`v2-<UTC yyyymmddThhmmssZ>-<8hex>`（`app/workflow/v2/graph.py: new_run_id`）。
- 企业：`scoped_run_id(scope, base_run_id, attempt)` = `{tenant}.{project}.{workspace}.a{attempt}.{base_run_id}`（`app/storage/scoped.py`），三部分都已在 `ArtifactRef` 正则白名单内。
- 回归基线：`regress_<design>_golden`、`v2_regression_<run_id>` 等直接作为 `name`。

正则约束：`run_id` / `name` / `filename` 均只允许 `[A-Za-z0-9._-]` 且不得以符号开头（`artifacts.py` 的三个 `field_validator`），从源头阻断路径穿越。

## 2.3 上传实现 ✅

调用链：`ArtifactStore.put_bytes` → 内部按 `(run_id, name)` 加进程内锁 → `_allocate_version`（`mkdir` 原子仲裁版本号）→ `_guard_indexed_version`（索引里已有该版本则校验 checksum）→ `_atomic_write`（本地临时文件 + `os.replace`）→ `_write_meta`（本地 `meta.json`）→ **`self._backend.put(ref.relative_path, data)`** → **`self._backend.put(self._meta_key(ref), meta_bytes)`** → `self._index.record(ref)`（MySQL）。

`MinioArtifactBackend.put` 用 `client.put_object(BytesIO(data), length=len(data), content_type=...)`。

`put_text` / `put_json` / `put_file` 都是 `put_bytes` 的薄封装（`artifact_store.py`）。

**顺序很关键**：本地落盘 → MinIO 内容 → MinIO meta → MySQL 索引。任何一步失败，前面的残留可被 `rebuild_index` 幂等修复（因为 meta.json 与内容都在 MinIO）。

## 2.4 下载实现 ✅

- 读取权威字节：`ArtifactStore.read_authoritative_bytes(ref)` —— 只信 MinIO，不读本地缓存。
- 本地快速路径：`path_of(ref)` 先比 `size_bytes`，再比 `sha256`；不一致就删缓存并回源（`artifact_store.py`）。
- MinIO 层：`MinioArtifactBackend.get(key)`，把 `NoSuchKey` / `NoSuchObject` / `NoSuchBucket` 统一映射为 `ArtifactNotFoundError`。
- API 层：v2 `GET /v2/runs/{run_id}/artifacts/{name}` 返回 `X-Artifact-Checksum`、`X-Artifact-Version`、`ETag`（`app/api/v2/app.py`）；企业 `GET .../runs/{base_run_id}/artifacts/{name}` 走 `ScopedArtifactStore.read_authoritative_bytes`（`app/api/v3/app.py`）。

## 2.5 元数据（meta.json）✅

`_write_meta` 写入的内容即 `ArtifactRef.to_manifest()` 加上存储层附加字段 `written_at`（`from_manifest` 会丢弃 `uri` 与 `written_at`）：

```json
{"uri","run_id","name","version","filename","checksum","size_bytes","media_type","kind","phase","created_at","duplicate_of"}
```

`meta.json` 是**对象存储侧的权威元信息**：`rebuild_index` 扫 `list_prefix(f"{run_id}/")` 读所有 `meta.json` 并幂等 `record()` 重建 MySQL 索引（`app/storage/artifact_store.py`）。

## 2.6 Checksum 实现 ✅

- 算法：SHA-256，格式统一为 `sha256:<64 hex>`（`normalize_checksum`，`artifacts.py`）。
- 写入时由 `ArtifactStore` 计算并写入 `ArtifactRef.checksum`；`meta.json` 与 MySQL 索引都存同一值。
- 读取时两处校验：`path_of` 校验本地缓存；`validate_archived_simulation` / `_artifact_bytes` 校验证据字节（`app/workflow/v2/dependencies.py`）。
- **MinIO 层不做服务端校验**（未使用 `x-amz-checksum-*`，也未使用对象锁）。

## 2.7 删除 / 保留 / 清理 ✅（关键缺口）

| 能力 | 现状 |
|---|---|
| 单对象删除 API | **不存在**。`MinioArtifactBackend` 无 `remove/delete` 方法；`ArtifactStore` 无删除方法 |
| 版本删除 / 墓碑 | **不存在**。索引与对象都只增不删 |
| 生命周期规则（ILM/Expiration） | **不存在**。compose 与代码中均无 `lifecycle` 配置 |
| 桶清空 | `clear_bucket()` 仅用于 test/scratch，且要求桶名含 disposable 标记 |
| 孤儿对象清理 | 无。`storage-migrate` / `_prune_empty` 只清理**本地缓存空目录**（`app/storage/migrate.py`） |
| 配额 | compose 侧 `mc quota set`（⚠️ 未验证） |

## 2.8 MySQL ↔ MinIO 的精确关系 ✅

```
artifacts.run_id + name + version   ←→   object key  <run_id>/<name>/vNNNN/<filename>
artifacts.object_key                ==   ArtifactRef.relative_path（同一字符串）
artifacts.checksum / size_bytes     ==   meta.json 同名字段（唯一权威来源仍是 MinIO 字节）
```

- MySQL 侧是**可重建的物化视图**；MinIO 侧（内容 + meta.json）是**唯一权威**。
- MySQL 无 FK、无 cascade；`clear_bucket` 不会清索引，`reset_schema` 不会清对象 —— 两侧可独立漂移，靠 `rebuild_index` / `rebuild_all_indexes` 收敛。
- 企业链路的 `platform_executions`/`platform_simulation_results` 与 MinIO **没有直接列**关联；只能通过 `scope + base_run_id + attempt` 现算 `run_id` 再去查 `artifacts` 表。

## 2.9 Presigned URL ✅（不存在）

全仓 grep `presign` **0 命中**。下载一律经 API 进程从 MinIO 取字节后流式返回。这意味着：

- 下载带宽/内存由 API 进程承担（`DEFAULT_PREVIEW_BYTES` 限制预览，完整下载走 `Response`）。
- 没有"临时直链"，前端无法绕过 API 鉴权。
- 大产物（波形、导出 zip）的下载都要过一次 Python 进程。

## 2.10 企业日志文件不在 MinIO ✅

`platform_executions.log_ref` 存的是**相对路径**（`log_root/<scope>/<job_id>/a<attempt>.log`），`log_root` 默认 `settings.artifacts_root/"execution-logs"`（`app/api/v3/execution.py: _log_root`）。日志写入由 `ManagedDockerExecutor` 的 `_sink` 完成（`app/sandbox/executor.py`），**不经过 ArtifactStore，也不进 MinIO**。

因此：容器删除后日志只依赖宿主磁盘；`docker compose down` 或换机器即丢失。

---

# 3. V2 Execution Flow

## 3.1 完整调用链 ✅

```
浏览器 / CLI
  │  POST /v2/runs  {design, verification_package, parameters, ...}
  ▼
app/api/v2/app.py : create_run
  │  1) preflight_isolation(...)     ← 先探测 Docker/镜像，不允许不可信输入无隔离执行
  │  2) manager.submit(payload)
  ▼
app/api/v2/service.py : V2RunManager.submit
  │  3) records.count_active() >= max_pending → TooManyRunsError（默认 8）
  │  4) run_id = new_run_id()            ← app/workflow/v2/graph.py
  │  5) records.create(PENDING, request_json)   ← MySQL platform_runs（持久化点 ①）
  │  6) self._pool.submit(self._execute, run_id, payload)  ← ThreadPoolExecutor(max_workers=1)
  ▼
V2RunManager._execute
  │  7) records.mark_running(started_at, isolation={}, environment=None)（持久化点 ②）
  │  8) outcome = self._runner(run_id, payload)
  │  9) records.finish(status, report_ref, counts, errors, history, isolation, environment)（持久化点 ⑨）
  ▼
app/api/v2/runner.py : build_v2_runner → _run
  │ 10) source = dict(os.environ); source[CDA_RESOURCE_PROFILE] = payload.resource_profile
  │ 11) executor = prepare_executor(trusted=False, env=source, root=...)
  │ 12) run_workflow_v2(request, run_id, env, root, store, executor)   ← ⚠️ 未传 environment=
  ▼
app/workflow/v2/graph.py : run_workflow_v2 → initial_state_v2
  │ 13) put_json(<design>_v2_request, filename=request.json)     （持久化点 ③ MinIO+MySQL）
  │ 14) put_json(<design>_v2_profile, filename=profile.json)     （持久化点 ④）
  │ 15) graph.invoke(state)
  ▼
LangGraph：spec → design → verify → (debug → design)↺ → eda → finalize
  │ 16) 每个节点通过 RunServices 的 ArtifactStore 归档中间产物（见 3.3）
  │ 17) 每个工具命令：ProcessExecutor.run(argv) → SandboxPlan.wrap(argv) → `docker run --rm ...`
  │ 18) finalize：put_json(<design>_v2_report, workflow_report.json)
  ▼
V2RunManager._execute 收集 report.stages 的 simulation 计数 → counts
```

关键实现事实：

| # | 事实 | 位置 |
|---|---|---|
| 1 | v2 **只允许单 worker**，`V2RunManager.__init__` 中 `if workers != 1: raise ValueError("v2 API 只允许单 worker：不引入并行执行")` | `app/api/v2/service.py` |
| 2 | 每命令一个**一次性容器**：`docker run --rm --network=none --cpus=... --memory=... --pids-limit=... --cap-drop=ALL --security-opt=no-new-privileges --mount=type=bind,src=<root>,dst=<root>[,readonly] [--mount ...] --workdir=<cwd> [--user=uid:gid] <image> [timeout --signal=KILL Ns] <argv...>`；**无 `--name`、无 label** | `app/runtime/isolation.py : SandboxPlan.wrap`、`SANDBOX_FIXED_FLAGS` |
| 3 | 容器内超时看门狗由宿主 `timeout` 命令注入（`timeout_s + timeout_grace_s`） | 同上 |
| 4 | API 启动时把库里所有 `PENDING/RUNNING` 改成 `INTERRUPTED`，并写 `errors_json` 的 `INTERRUPTED` 条目 | `app/api/v2/app.py : create_v2_app` → `records.mark_interrupted(...)` |
| 5 | `run_workflow_v2(...)` 调用处**没有** `environment=` 参数，`capture_dependencies(environment=None)` 回落到 `EnvironmentIdentity()` 默认值 | `app/api/v2/runner.py`、`app/workflow/v2/dependencies.py` |

第 5 条的后果（✅ 逻辑推导，可复核）：`DependencyManifest.environment.isolation == "unknown"`、`evidence is None`、`complete == False`，于是：

- `compare_dependencies` 必然返回 `ENVIRONMENT_UNKNOWN`（`dependencies.py` 第 410 行附近）。
- 环境证据 Artifact（`ArtifactKind.ENVIRONMENT`）在 v2 API 路径上**从未产生**。
- `platform_runs.environment_json` 只有资源档位/镜像标签等，没有工具版本、镜像 digest、Python 包 checksum。

## 3.2 持久化点清单 ✅

| 序号 | 内容 | 载体 | 代码 |
|---|---|---|---|
| ① | 运行创建 | MySQL `platform_runs` (PENDING) | `MySqlRunStore.create` |
| ② | 开始执行 | MySQL `platform_runs.status=RUNNING, started_at` | `MySqlRunStore.mark_running` |
| ③ | 请求快照 | MinIO + MySQL `artifacts`（`<design>_v2_request`） | `graph.initial_state_v2` → `ArtifactStore.put_json` |
| ④ | 设计档位快照 | 同上（`<design>_v2_profile`） | 同上 |
| ⑤ | Spec / 场景矩阵 | 同上（`<design>_v2_spec`、`<design>_v2_scene_manifest`） | `app/workflow/v2/services.py` |
| ⑥ | RTL 候选（每轮） | 同上（`<design>_v2_rtl`，版本递增） | 同上 |
| ⑦ | 依赖清单 | 同上（`<design>_v2_dependency_manifest`） | `RunServices.capture_dependencies` |
| ⑧ | 阶段结果 | 同上（`<design>_v2_<stage>_stage`） | `RunServices.record_stage` |
| ⑨ | 仿真证据 | 同上（`results.xml`、`execution.json`、`dump.vcd`、`failure_window`） | `CocotbRunner` → `SimulationRun.summary` 引用 |
| ⑩ | 覆盖率 | 同上（`artifact_name(design,"v2","coverage",<module>,...)`） | `app/tools/eda/coverage.archive_coverage` |
| ⑪ | EDA 证据 | 同上（`_v2_formal_*`、`_v2_synth`、`_v2_schematic`、`_v2_backend`） | `app/workflow/v2/eda.py` |
| ⑫ | 报告 | 同上（`<design>_v2_report` / `workflow_report.json`） | `app/workflow/v2/nodes.py` finalize |
| ⑬ | 导出包 | 同上（`<design>_v2_export`，`application/zip`） | `app/workflow/v2/export.py : export_project` |
| ⑭ | 运行收口 | MySQL `platform_runs.status/finished_at/report_ref_json/counts_text/...` | `MySqlRunStore.finish` |

`counts` 的派生规则：`V2RunManager._counts` 只从报告的 `stages` 中取 simulation 阶段的 `tests/failures/skipped`；没有仿真证据时返回 `None`（`counts_text` 为 NULL），不会伪造 0。

## 3.3 数据分布：内存 / 本地 / MySQL / MinIO ✅

以一次典型 `POST /v2/runs` 为例：

| 数据 | 内存 | 本地文件系统 | MySQL | MinIO |
|---|---|---|---|---|
| 请求体 | ✅ payload 对象 | ❌ | ✅ `request_json` | ✅ `<design>_v2_request`（快照） |
| 工作流 State（`WorkflowStateV2`） | ✅ LangGraph state | ❌ | ❌ | ❌ |
| 沙箱隔离决定（`SandboxPlan`） | ✅ | ❌ | 仅 `isolation_json` 摘要 | ❌ |
| 容器 id / 容器日志 | ✅（进程内） | 容器内 `/src/scratch` | ❌ | ❌ |
| 编译中间物（`sim_build/`、`obj_dir/`、`*.o`） | ❌ | ✅ `scratch/**` | ❌ | ❌ |
| `results.xml` / `execution.json` / `dump.vcd` | 短时 | ✅ 源文件 | 元信息 | ✅ 字节 |
| 报告 JSON | ✅ | ✅ 中间文件 | 元信息 + 摘要 counts | ✅ 字节 |
| 运行状态/错误/历史 | ❌ | ❌ | ✅ `platform_runs` | ❌ |
| 事件流 | ❌ | ❌ | ❌（v2 不写 `platform_run_events`） | ❌ |

**v2 不写事件表**：`EventStore` 只被企业链路使用（`app/sandbox/executor.py` 注入），v2 的时间线只有 `history_json` 字符串数组。

## 3.4 容器生命周期与"证据蒸发" ✅

- v2 容器无名字、无标签、`--rm`：进程结束后 daemon 立即删除容器与匿名卷，`docker inspect`、`docker logs`、`docker stats` 历史全部不可得。
- 没有 `platform_executions` 行，因此无法回答"这次运行的哪个阶段用了哪个镜像 digest、申请了多少 CPU、实际峰值是多少"。
- 唯一留下的"执行证据"是 `execution.json`（由 `CocotbRunner` 从真实执行采集后归档为 Artifact）与 `results.xml`。
- 若 LLM 之外的工具（yosys/verilator/sby/openroad）产生重要 stderr，只有被 `StageResultV2.reason_code` 或报告摘要捕获的那部分可追溯。

## 3.5 V2 链路当前丢失的信息（清点）✅

| 丢失项 | 原因 |
|---|---|
| 容器 id / 容器名 / 镜像 digest（每次工具调用） | 一次性 `--rm` 容器，未记录 |
| 真实的 CPU/内存/IO 峰值 | 无 `docker stats` 采样 |
| 工具进程的完整 stdout/stderr | 只保留 `execution.json` 摘要与失败窗口 |
| 工具二进制版本 / 镜像 digest / Python 包 checksum | `EnvironmentIdentity` 恒为默认值（见 3.1 第 5 条） |
| 每阶段真实耗时 | 只有 `started_at`/`finished_at` 两个整运行时间戳 |
| 运行事件时间线（可重放/可 SSE） | v2 不写 `platform_run_events` |
| 容器退出码（工具级） | 未入库；`execution.json` 若未归档则完全丢失 |
| Docker 镜像是否被 pull、pull 时间 | 无记录 |
| 并发/排队等待时长 | 无 `queued_at`（`submitted_at` 与 `started_at` 之差含调度+启动） |
| 运行中断前的最后进度 | 只有 `INTERRUPTED` 标记 + 阶段历史，无 partial evidence |

---

# 4. Enterprise Execution Flow

## 4.1 完整调用链 ✅

```
POST /api/v3/workspaces/{t}/{p}/{w}/jobs
  ▼
app/api/v3/execution.py : submit_job
  │  1) authorize(Action.CREATE_RUN)
  │  2) clamp_resources(request) → approved + clamp_json
  │  3) JobQueue.submit(...)  → INSERT platform_jobs (QUEUED) + outbox event job_queued
  ▼
app/scheduling/worker.py : WorkerLoop.run_once
  │  4) SchedulerLeaseStore.acquire()      ← platform_scheduler_leases 单行，TTL 30s
  │  5) heartbeat()                        ← platform_worker_leases
  │  6) JobQueue.claim(worker, host)       ← 行锁顺序：用户→工作区→项目→团队→host→quota
  │       UPDATE platform_jobs SET state='PREPARING', fencing_token=fencing_token+1, worker_id=...
  │       INSERT platform_attempts(job_id, attempt=1, fencing_token=...)
  │       INSERT platform_resource_leases(cpus, memory_mib)
  │  7) JobQueue.mark_running() → state=RUNNING, started_at
  │  8) executor(claim) → PreparedJobExecutor.__call__
  ▼
app/scheduling/serve.py : PreparedJobExecutor
  │  9) policy.approved_payload(command, stage, params) → 与 request 逐字段相等才放行
  │ 10) RunWorkspace.create("batch", parent_run_id=job_id)   ← 本地 scratch 目录
  │ 11) mounts = /src/app(ro), /src/examples(ro), workspace→/src/scratch(rw)
  │ 12) ManagedDockerExecutor(claim)
  ▼
app/sandbox/executor.py : ManagedDockerExecutor.__call__
  │ 13) HostSandboxController.resolve_image(pull=False)
  │ 14) controller.create(spec) → `docker create --name=cda-<job12>-a1-f<fence> --label=cda.* ...`
  │ 15) ExecutionStore.begin(...) → platform_executions (created)     ← 持久化 ①
  │ 16) EventStore.append("execution_started")                        ← 持久化 ②
  │ 17) controller.start(ref) → ExecutionStore.mark_running           ← 持久化 ③
  │ 18) controller.verify_observed(ref, spec)  ← 不一致即 stop + ConflictError
  │ 19) 轮询：controller.sample(ref) → MetricsStore.record(...)        ← 持久化 ④（每 2s）
  │ 20) 超时 → controller.stop(ref)（TERM→确认→KILL→再确认）
  │ 21) controller.capture_logs(ref, sink=<log_root>/<scope>/<job>/a<attempt>.log)  ← 本地文件
  │ 22) ExecutionStore.finish(state, exit_code, failure_class, oom_killed, log_ref) ← 持久化 ⑤
  │ 23) EventStore.append("execution_stopped", exit_code/failure_class/log_truncated)
  │ 24) verdict(outcome) → EnterpriseSimulationVerdict                    ← 持久化 ⑥⑦
  │ 25) cleanup=False → 容器保留
  │ 26) 返回 ExecutionResult(outcome, reason, stop_confirmed_by="host_sandbox_controller")
  ▼
WorkerLoop
  │ 27) JobQueue.finish(job_id, attempt, outcome, reason, stop_confirmed_by=...)
  │       UPDATE platform_jobs.state=FINISHED, outcome, finished_at
  │       仅当 stop_confirmed_by 非空 → UPDATE platform_resource_leases.released_at
  │       EventStore.append("job_finished")
```

## 4.2 Job / Attempt 生命周期 ✅

```
QUEUED ──claim──► PREPARING ──mark_running──► RUNNING ──finish──► FINISHED(outcome)
   │                                                                    ▲
   └──────────── cancel（仅 QUEUED）────────────► FINISHED(CANCELED) ───┘
```

| 事实 | 位置 |
|---|---|
| `ACTIVE_STATES = (PREPARING, RUNNING, FINALIZING)` | `app/scheduling/models.py` |
| `attempt` 在领取时**不递增**；`_do_claim` 只 `fencing_token+1` | `app/scheduling/queue.py` |
| `platform_attempts` 唯一键 `(job_id, attempt)`，因此**同一 job 无法产生第二条 attempt** | DDL + `_do_claim` |
| `cancel` 只允许 `QUEUED`，不允许打断运行中的容器 | `queue.cancel` |
| `JobQueue.expire_waiting()`（排队超 `deadline_at` → TIMEOUT）与 `JobQueue.interrupt()`（按 job+fencing → INTERRUPTED）**已实现但全仓无调用点**：过期排队作业不会被收口 | `app/scheduling/queue.py` |
| `finish` 只在 `stop_confirmed_by` 非空时释放资源租约，否则租约保持占用，防止迟到 Worker 争抢同一算力 | `queue.finish` + `executor` 返回的 `stop_confirmed_by` |
| `WorkerLoop.run_once` 异常时收口为 `BLOCKED` 且 `stop_confirmed_by=None`（租约不释放） | `app/scheduling/worker.py` |
| `_executor is None` 时直接 `ConfigurationError`，不静默跳过 | 同上 |

推论 ✅：**"重试/续跑"在企业链路不存在**。要重跑只能新建 job（新的 `job_id`）；`base_run_id` 可以相同，但 `attempt` 永远为 1，scoped run_id 里 `.a1.` 恒定。

## 4.3 Fencing ✅

- 领取时 `platform_jobs.fencing_token = fencing_token + 1`，并复制到 `platform_attempts` 与 `platform_resource_leases`。
- 所有终态写回都是条件更新：
  - `ExecutionStore.finish`：`WHERE execution_id=%s AND fencing_token=%s`
  - `SimulationResultStore.save`：先 `SELECT ... FOR UPDATE` 校验 `job.state='RUNNING'`、`fencing_token`、`attempt`
- 容器名与标签里带 fencing token：`cda-<job12>-a1-f<fence>`，`--label=cda.fencing=<fence>`，因此**从容器侧也能反查是否属于当前 attempt**（`find_by_container`）。
- 旧 Worker 恢复后写回会被静默拒绝并抛 `ConflictError`/`WorkflowStateError`。

## 4.4 容器标签与观测校验 ✅

标签（`app/sandbox/models.py : ContainerSpec.labels`）：

| label | 值 |
|---|---|
| `cda.managed` | `1` |
| `cda.job` | job_id |
| `cda.attempt` | attempt |
| `cda.fencing` | fencing_token |
| `cda.scope` | `tenant/project/workspace` |
| `cda.tenant` / `cda.owner` / `cda.subject` | 身份 |

`verify_observed(ref, spec)`（`app/sandbox/controller.py`）把 `docker inspect` 的 `HostConfig` 与申请值比对（CPU quota、memory limit、pids 等）；不一致立即 `stop` 并抛 `ConflictError`。**这是"声称的资源 = 实际的资源"的唯一强制点**，v2 链路没有对应机制。

## 4.5 资源批准 / 配额 / 租约 ✅

- 申请 → 批准：`clamp_resources`（硬上限 `HARD_RESOURCE_LIMITS = (8 cpus, 16 GiB, 3600 s)`），结果写入 `approved_*` 与 `clamp_json`。
- 配额：`platform_quotas`（`quota_key` + `kind`），领取事务内按固定锁顺序检查并发/CPU/内存。
- 租约：`platform_resource_leases` 每 `(job_id, attempt)` 一行，`released_at` 为空即占用。
- 宿主容量：`platform_hosts`（`capacity_*` 减 `reserved_*`）。
- 审计缺口：**租约的历史释放原因没有专门列**，只有 `released_by`；`released_at` 被覆盖式写入，无法回溯"何时被谁强制释放"。

## 4.6 Stats 与 Logs ✅

**Stats**

- 采样：`ManagedDockerExecutor` 在轮询循环里每 `METRICS_SAMPLE_INTERVAL_S = 2` 秒调一次 `controller.sample(ref)`。
- 落库：`MetricsStore.record(execution_id, sample)` → `platform_metrics_samples`，`sampled_max=0` 表示单次采样（不冒充内核峰值）。
- 查询：`GET .../executions/{id}/metrics`，返回 `peak_basis="sampled"`（`app/api/v3/execution.py`）。
- 保留：`prune(hours=24)` **无调用点**，实际会无限增长。

**Logs**

- 采集：`controller.capture_logs(ref, sink=...)`，`sink` 为 `_sink(scope_key, job_id, attempt)` → `<log_root>/<scope_key>/<job_id>/a<attempt>.log`。
- 元信息：`platform_executions.log_ref` 存**相对路径**（`_relative_ref`）。
- 读取：`GET .../executions/{id}/logs`，`_log_path` 拒绝绝对路径与 `..`，只读 `DEFAULT_PREVIEW_BYTES`，再经 `redact_text` 脱敏后返回。
- 缺口：日志**不进 MinIO**、无 checksum、无大小列、无截断标记的历史（截断信息只在 `execution_stopped` 事件 payload 里）。

## 4.7 Recovery ✅（已实现但未接线）

`app/sandbox/recovery.py : SandboxRecovery.scan()`：

1. `ExecutionStore.known_container_ids()` + `controller.list_managed()`；
2. 对每个登记过的 execution `inspect`：
   - 容器不存在 → 计入 `missing`（**保持记录不变**，不臆断终态）；
   - 已退出 → `finish(...)`（带 fencing 条件）；
   - 仍运行 → 计入 `still_running`；
3. 对"有受管标签但库里没有记录"的容器 → 计入 `orphans`（不删除）；
4. 发出 `recovery_attempt` 事件。

**全仓 grep 显示 `SandboxRecovery` 只在测试中出现**（`tests/unit/test_sandbox_c1.py`），生产入口（worker 启动、v3 启动、定时任务）都没有调用。因此企业链路目前**没有自动对账**：进程崩溃后，`platform_executions` 会长期停留在 `running`。

## 4.8 证据保留 ✅

| 证据 | 位置 | 容器删除后 |
|---|---|---|
| 容器本身 | Docker daemon | `cleanup=False`（`serve.build_worker`）→ 保留，可 inspect |
| 执行记录 | `platform_executions` | 保留 |
| 资源采样 | `platform_metrics_samples` | 保留（无清理） |
| 仿真结论 | `platform_simulation_results` | 保留 |
| 事件 | `platform_run_events` | 保留（`prune` 未接线） |
| 日志 | 宿主 `<artifacts_root>/execution-logs/...` | 保留（但不在 MinIO） |
| results.xml / execution.json / verdict | MinIO（`ScopedArtifactStore`） | 保留 |

`EnterpriseSimulationVerdict`（`app/tools/eda/job_verdict.py`）的归档顺序：

1. `ScopedArtifactStore(scope, base_run_id=job_id, attempt)`；
2. `put_bytes("simulation_results", results.xml, kind=RESULTS_XML)`；
3. `put_bytes("simulation_execution", execution.json)`；
4. `put_json("simulation_verdict", ...)`；
5. `SimulationResultStore.save(...)` 写 `platform_simulation_results`；
6. outcome 判定顺序：`TIMEOUT → OOM → FAIL → UNKNOWN(BLOCKED) → exit≠0(BLOCKED) → PASSED("results_xml_verified")`。

注意：企业产物命名空间用 **`base_run_id = job_id`**，与 v2 的 `v2-...` run_id 属于两个完全不同的命名空间，前端需要分别寻址（`/api/v3/.../runs/{base_run_id}/artifacts`）。

## 4.9 可直接复用的组件（结论）✅

| 组件 | 可复用性 | 说明 |
|---|---|---|
| `platform_jobs` / `platform_attempts` | 高 | 已有的申请-领取-收口模型，`fencing_token` 语义完整 |
| `platform_resource_leases` + `platform_quotas` + `platform_hosts` | 高 | 资源账本 |
| `platform_executions` | 高 | 容器级证据主表，字段覆盖镜像/资源/退出码/失败分类 |
| `platform_metrics_samples` | 高 | 采样表；需补清理调度 |
| `platform_simulation_results` | 中 | 结构可用，但只能存"仿真"一类证据 |
| `platform_run_events` + `platform_run_cursors` | 高 | 唯一具备"可重放时间线"的机制 |
| `EventStore` 白名单/脱敏/seq | 高 | 直接作为证据事件总线 |
| `ExecutionStore` 的 fencing 条件更新 | 高 | 所有未来证据写回应继承该模式 |
| `SandboxRecovery` | 中 | 逻辑完整，**缺生产入口** |
| `ScopedArtifactStore` | 高 | 多租户命名空间 + 三重校验 |
| `HostSandboxController.verify_observed` | 高 | 资源声明的强制校验 |
| `EnterpriseSimulationVerdict` | 中 | 只覆盖仿真一种 verdict，需抽象成多类型 |

---

# 5. Artifact Manager Audit

## 5.1 组件拓扑 ✅

```
ArtifactStore (app/storage/artifact_store.py)
  ├── ArtifactIndex (Protocol) ── MySQLArtifactIndex (app/persistence/artifact_index.py)
  ├── ArtifactBackend (Protocol) ─ LocalDirBackend | MinioArtifactBackend (app/storage/minio_backend.py)
  ├── 本地缓存目录 (root/<run_id>/<name>/vNNNN/)
  └── meta.json（本地 + MinIO 各一份）

ScopedArtifactStore (app/storage/scoped.py)  ← 企业多租户包装
  └── run_id = scoped_run_id(scope, base_run_id, attempt)
```

`build_store()`（`app/storage/factory.py`）只做 `index.ensure_schema()`（只读校验），**不探测 MinIO**；桶存在性在 `MinioArtifactBackend.require_bucket()` 中按需检查。

## 5.2 元数据 Schema ✅

DDL（`app/persistence/artifact_index.py : SCHEMA_TEMPLATE`）：

```sql
CREATE TABLE IF NOT EXISTS `artifacts` (
    run_id       VARCHAR(128) NOT NULL,
    name         VARCHAR(128) NOT NULL,
    version      INT NOT NULL,
    filename     VARCHAR(200) NOT NULL,
    checksum     CHAR(71) NOT NULL,         -- sha256:<64hex>
    size_bytes   BIGINT NOT NULL,
    media_type   VARCHAR(128) NOT NULL,
    kind         VARCHAR(64) NOT NULL,      -- ArtifactKind 枚举
    phase        VARCHAR(32) NULL,          -- Phase 枚举（可空）
    duplicate_of INT NULL,                  -- 内容与历史版本相同时指向旧版本
    object_key   VARCHAR(512) NOT NULL,     -- = <run_id>/<name>/vNNNN/<filename>
    created_at   DATETIME(6) NOT NULL,
    PRIMARY KEY (run_id, name, version)
)
```

**没有**：`tenant_id`、`scope_key`、`job_id`、`execution_id`、`producer`、`stage`、`expires_at`、`deleted_at`、`content_type_charset`、`parent_ref`、`labels`。租户维度只存在于 `run_id` 字符串前缀里。

`kind` 取值来自 `app/models/enums.py : ArtifactKind`（SPEC / RTL / REPORT / RESULTS_XML / WAVEFORM / ENVIRONMENT / …），**这是当前唯一的"证据类型"分类维度**。

## 5.3 版本分配 ✅

`ArtifactStore._allocate_version`：

1. 取本地已有目录的 max version 与索引 max version 的较大者 + 1；
2. 用 `os.mkdir(version_dir)` 的原子性在做仲裁（EEXIST 则重算）；
3. `_guard_indexed_version` 检查索引中是否已存在该版本（跨机器重跑时防覆盖）。

因此：**版本号是 `(run_id, name)` 维度的单调递增整数，不可回退、不可复用**；`duplicate_of` 记录"内容相同"的旧版本，避免把重复写入误判为新证据。

## 5.4 写路径与失败语义 ✅

`put_bytes` 的严格顺序（见 2.3）：本地原子写 → 本地 meta → MinIO 内容 → MinIO meta → MySQL `record()`。

失败语义（`MySQLArtifactIndex.record`）：

- 重复键 + checksum 相同 → 幂等成功（日志 `artifact meta already indexed`）；
- 重复键 + checksum 不同 → `ArtifactIntegrityError`（"拒绝覆盖历史"）；
- 其它 → `StorageBackendError`。

**没有事务跨越 MySQL 与 MinIO**。若在"MinIO 写完、MySQL 未写"之间崩溃，索引缺失但对象存在 —— `rebuild_index(run_id)` / `rebuild_all_indexes()` 可恢复（幂等）。

## 5.5 读路径与校验 ✅

| 方法 | 行为 |
|---|---|
| `versions(run_id, name)` | 索引全部版本（升序） |
| `latest(run_id, name)` | 最大版本（**不可作为可复现引用**） |
| `path_of(ref)` | 本地缓存校验 size + sha256，失败删缓存并回源 |
| `read_bytes(ref)` / `read_authoritative_bytes(ref)` | 后者只信 MinIO |
| `manifest(run_id)` | 该 run 全部 ArtifactRef |
| `iter_runs()` | 本地 + 索引 `list_runs()` 合并 |
| `search_artifacts` | v2 API 层跨 run 检索，**只扫最近 N 个 run**（`V2RunManager.search_artifacts`） |

## 5.6 Upload / Download API ✅

| 入口 | 方法 | 说明 |
|---|---|---|
| v2 | `GET /v2/runs/{run_id}/artifacts/{name}?version=` | 返回 `X-Artifact-Version`/`X-Artifact-Checksum`/`ETag` |
| v2 | `GET /v2/runs/{run_id}/artifacts` | 列表（`ArtifactViewV2`） |
| v2 | `GET /v2/artifacts` | 跨 run 检索（`search_artifacts`） |
| v2 | `GET /v2/runs/{run_id}/export` | 导出 zip |
| v3 | `GET /api/v3/workspaces/{t}/{p}/{w}/runs/{base_run_id}/artifacts?attempt=` | scoped 列表 |
| v3 | `GET .../runs/{base_run_id}/artifacts/{name}?version=&attempt=` | scoped 下载 |
| v3 | `GET .../legacy-runs/{legacy_run_id}/artifacts/{name}` | 旧 run 下载（需已映射） |

**没有上传 API**：所有 Artifact 都由服务端进程内部写入（workflow / verdict / export），客户端无法直接上传证据。这是重要的安全属性，也意味着"外部证据导入"目前没有通道。

## 5.7 访问控制 ✅

| 层 | 机制 |
|---|---|
| v2 | `CHIPDESIGN_API_TOKEN` Bearer；**未设置时无鉴权**（单机/内网假设） |
| v3 | 会话 cookie + CSRF（`enterprise.ts` 只把 CSRF 存内存）+ `Action.DOWNLOAD_ARTIFACT` 等授权 |
| 命名空间 | `ScopedArtifactStore._check` 三重校验：`scope` 一致、`attempt` 一致、`inner.run_id` 等于现算 run_id，否则 `AccessDeniedError` |
| 成员关系 | `platform_memberships`（`scope_level` + `role`）+ `MIN_ROLE` 映射（`app/security/authz.py`） |

`ScopedArtifactStore.__init__` 要求 `scope.executable`（工作区级），因此租户/项目级 scope 不能直接读写 Artifact。

## 5.8 生命周期与清理 ✅

- **无删除**：没有 `delete`/`gc`/`retention` API；只增不删。
- 本地缓存可删（`storage-migrate`、`_prune_empty`），MinIO 对象不动。
- 无 TTL、无版本淘汰、无"证据封存（legal hold）"。
- 无"孤儿对象"扫描（只有 `rebuild_index` 的**反向**修复：对象 → 索引）。

## 5.9 能否作为 Execution Evidence 的存储层？

**结论：可以承担"字节层 + 元数据注册层"，但不能单独承担"执行证据模型"。**

可以复用的（✅ 现有能力）：

1. 内容寻址：`checksum` 强制、版本只增、`duplicate_of` 去重语义。
2. 双权威：MinIO 字节 + MySQL 可检索索引 + 可重建物化视图。
3. 多租户命名空间：`ScopedArtifactStore` 的 `run_id` 前缀 + 三重校验。
4. 下载 API 已经有版本/校验和响应头，前端已按其实现（`web/src/api/client.ts : artifactText`）。

必须补齐的（不属于 Artifact 现有职责）：

| 缺口 | 说明 |
|---|---|
| 域归属 | `artifacts` 表没有 `execution_id`/`job_id`/`stage`/`producer`，无法回答"这个文件由哪次执行产生" |
| 证据类型 | `kind` 只有 9 类左右的 ArtifactKind，缺少"容器日志 / 采样序列 / 资源批准 / 失败归因 / 环境探测"等证据类别 |
| 生命周期 | 无过期、无封存、无删除、无"证据完整性状态"（missing/corrupt/superseded） |
| 关联完整性 | 无 FK、无级联、无孤儿检测 |
| 事件耦合 | 证据写入与事件写入不在同一事务（Artifact 写 MySQL 用独立连接） |
| 大对象 | 日志/波形无分片、无压缩策略、无 Range 下载 |

**Artifact ≠ Evidence**：Artifact 是"不可变字节 + 版本"，Evidence 是"某个执行事实的可验证断言"，需要额外的 `subject（谁）/ action（做了什么）/ occurrence（何时何地）/ attestation（如何证明）/ custody（谁保管）` 维度。

---

# 6. API and Frontend Inventory

## 6.1 v2 API（`app/api/v2/app.py`，factory `create_v2_app`）✅

| 方法 | 路径 | 鉴权 | 说明 |
|---|---|---|---|
| GET | `/v2/health` | 无 | 存储/DB/Docker 探测摘要（`_ProbeCache` 缓存） |
| GET | `/v2/capabilities` | protected | 静态登记能力（不探测） |
| GET | `/v2/designs` | protected | 设计清单 |
| GET | `/v2/designs/{design}` | protected | 档位/参数 |
| POST | `/v2/canvas/advice` | protected | 画布建议（LLM/规则） |
| POST | `/v2/runs` | protected | 创建运行，**202** |
| POST | `/v2/runs/{run_id}/rerun` | protected | 从某阶段续跑，返回**新** run |
| GET | `/v2/runs` | protected | 列表（分页/过滤） |
| GET | `/v2/runs/stats` | protected | 状态统计 |
| GET | `/v2/runs/{run_id}` | protected | 详情（含 `request`/`report`） |
| GET | `/v2/runs/{run_id}/report` | protected | 报告 JSON |
| GET | `/v2/artifacts` | protected | 跨 run 检索（只扫最近 N run） |
| GET | `/v2/runs/{run_id}/artifacts` | protected | 产物列表 |
| GET | `/v2/runs/{run_id}/artifacts/{name}` | protected | 下载（版本/checksum/ETag 头） |
| GET | `/v2/runs/{run_id}/export` | protected | 导出 zip |
| POST | `/v2/regression/compare` | protected | 回归对比 |
| POST | `/v2/regression/baseline` | protected | 提升基线 |

鉴权：`protected` 依赖仅校验 `Authorization: Bearer <CHIPDESIGN_API_TOKEN>`；**未配置 token 时全部放行**（`app/api/v2/app.py` 的 `_auth_dependency`）。CORS 白名单来自 `CHIPDESIGN_V2_CORS_ORIGINS`，暴露 `X-Artifact-*`/`ETag` 等头。

## 6.2 v3 企业 API（按模块）✅

| 模块 | 路由组 |
|---|---|
| `app/api/v3/app.py` | `/api/v3/health`；`/auth/login`、`/auth/callback`、`/auth/logout`、`/auth/session`；`/spaces`；`POST /projects`、`POST /workspaces`、`POST /workspaces/visibility`、`POST|DELETE /memberships`、`GET .../members`；`POST /service-tokens`、`DELETE /service-tokens/{id}`；`GET /audit/{tenant}`；`POST|GET .../legacy-runs`；`GET .../runs/{base_run_id}/artifacts`、`GET .../artifacts/{name}`；`GET .../legacy-runs/{id}/artifacts/{name}` |
| `app/api/v3/execution.py` | `POST|GET .../jobs`；`GET .../jobs/{job_id}`；`POST .../jobs/{job_id}/cancel`；`GET .../jobs/{job_id}/executions`；`GET .../runs/{run_id}/events`（SSE）；`GET .../runs/{run_id}/events/page`；`GET .../executions/{execution_id}/metrics`；`GET .../executions/{execution_id}/logs` |
| `app/api/v3/canvas.py` | `GET .../runs/{base_run_id}/canvas`；`POST|GET .../canvas/proposals`；`GET .../proposals/{id}`；`POST .../proposals/{id}/confirm`；`POST .../canvas/rerun-plan`；`POST .../canvas/fallback` |
| `app/api/v3/registry.py` | `/api/v3/registry/entries`（GET/POST）、`/{entry_id}`、`/revisions`、`/status`、`/health`、`/seed`、`/candidates`；`.../runs/{run_id}/tool-bindings`（GET/POST）、`.../runs/{run_id}` 相关投影 |
| `app/api/v3/settings.py` | `/api/v3/settings/{tenant}/personal[/{key}]`、`/settings/{tenant}/admin[/{key}]` |
| `app/api/v3/providers.py` | `/api/v3/settings/{tenant}/providers[/{provider_id}]`、`.../default` |

共同特征：workspace-scoped 路径统一为 `/api/v3/workspaces/{tenant}/{project}/{workspace}/...`；每个端点都显式 `authz.authorize(principal, scope, Action.*, target_type, target_id, request_id)` 并写 `platform_audit`。

## 6.3 前端客户端与页面 ✅

**API 客户端**

| 文件 | 内容 |
|---|---|
| `web/src/api/client.ts` | `createClient()` → `ApiClient`：`health`、`capabilities?`、`designs`、`designConfiguration`、`createRun`、`rerunRun`、`listRuns`、`getRun`、`listArtifacts`、`searchArtifacts`、`fetchArtifact`、`exportRun`、`canvasAdvice?`；`artifactText()` 校验 checksum+version；`resolveRequestUrl`/`normalizeBaseUrl`/`exportPackageKind` |
| `web/src/api/enterprise.ts` | `createEnterpriseClient()`（CSRF 只存内存）；`settingsPath()` |
| `web/src/api/sse.ts` | 事件流消费 |
| `web/src/api/session.ts` | `sessionStorage` 存 token（`readToken`/`writeToken`/`clearToken`） |
| `web/src/api/runtimeConfig.ts` | `/config.json` 运行时覆盖 API base |
| `web/src/api/provider.tsx` | `ApiProvider`/`useApi`（同源 base 为空串） |

**页面**（`web/src/pages/`；`CanvasPage`/`DashboardPage`/`DesignsPage` 由 `ConsolePages.test.tsx` 统一覆盖，其余各有同名测试）：`DashboardPage`、`RunsPage`、`RunDetailPage`、`NewRunPage`、`DesignsPage`、`ArtifactsPage`、`EnterprisePage`、`BlocksPage`、`CanvasPage`、`SettingsPage`。

**组件**（`web/src/components/`，与证据展示相关）：`ArtifactTable`、`RunCompare`、`RerunPanel`、`ResourcePanel`、`EnterpriseRunPanel`、`EvidenceNote`、`EvidenceScope`、`VcdWaveform`、`CoverageCard`、`MutationCard`、`FormalTable`、`SimulationCard`、`SynthCard`、`IsolationBanner`。

## 6.4 可复用 API 与缺失能力 ✅

| 可复用 | 说明 |
|---|---|
| `GET .../runs/{id}/artifacts` + 下载 | 已有版本/checksum 语义，前端已实现校验 |
| `GET .../runs/{run_id}/events`（SSE） | 已有的实时时间线，`EventStore.as_sse` |
| `GET .../executions/{id}/metrics` | 已有采样查询（`peak_basis=sampled`） |
| `GET .../executions/{id}/logs` | 已有日志预览（脱敏 + 越界防护） |
| `.../tool-bindings` | 已把"某 run 某阶段绑定的工具版本"落库 |

| 缺失 | 影响 |
|---|---|
| `GET /executions`（全局/按 scope 列表） | 只能从 job 反查；无"执行台账"入口 |
| `GET /artifacts/{id}`（按执行查证据） | Artifact 表无 execution 维度 |
| 证据完整性查询（missing/corrupt） | 无 |
| 统一"执行证据包"下载（含日志+采样+结论） | 需分别调 3–4 个端点 |
| 证据导出/签名/公证 | 无 |
| v2 运行的事件流 | v2 不写 events 表 |
| 证据保留/删除 API | 无 |

---

# 7. Deployment and Infrastructure

## 7.1 服务拓扑（`docker/app.compose.yml`）✅

| service | 镜像/命令 | 端口 | 说明 |
|---|---|---|---|
| `api` | `uvicorn app.api.v2.app:create_v2_app --factory` | `127.0.0.1:8000` | v2 API；挂宿主仓库（同路径）+ `/var/run/docker.sock` + 宿主 docker CLI；`EDA_ISOLATION=docker`、`EDA_DOCKER_IMAGE=cda-eda:6.9` |
| `web` | `scripts/serve_web.py --dist web/dist` | `127.0.0.1:8080` | 静态页 + 同源反代：`/v2 → api:8000`、`/api/v3 → v3:8001`（`CDA_V2_UPSTREAM`/`CDA_V3_UPSTREAM`） |
| `v3` | `python -m app.api.v3.serve` | `127.0.0.1:8001` | `profiles: ["enterprise"]`，默认不启动；`CDA_AUTH_MODE=oidc` |

**没有 worker service**。企业 Worker 必须手工启动：`python -m app.scheduling.serve ...`（`app/scheduling/serve.py : main`）。`Makefile` 中**没有** worker 目标（grep 0 命中）。

## 7.2 存储栈（`docker/storage.compose.yml`）✅

| service | 说明 |
|---|---|
| `mysql` | `mysql:8.4`（digest 固定）、`utf8mb4_bin`、`--default-time-zone=+00:00` |
| `minio` | bitnami/minio `2025.5.24`；`minio-init` 创建三套桶并 `mc quota set`（main 100GiB / test 20 / scratch 20）、`mc anonymous set none` |
| 网络 | `cda-storage_default`，app compose 以 `external: true` 接入 |

⚠️ 未实际启动验证；配额与桶策略仅从 compose 文本确认。

## 7.3 中间件与调度 ✅

| 项 | 结论 |
|---|---|
| Redis / Celery / RabbitMQ / Kafka | **不存在**（全仓 grep 仅命中 `app/security/redaction.py` 的敏感键正则） |
| 定时任务 / cron | **不存在**；`EventStore.prune`、`MetricsStore.prune`、`SandboxRecovery.scan` 均无调度入口 |
| 后台线程 | 仅 v2 的 `ThreadPoolExecutor(max_workers=1)`（进程内，非持久队列） |
| 消息/队列 | 用 MySQL 行锁 + `platform_jobs.state` 模拟队列（`JobQueue.claim`） |

## 7.4 本地目录与卷 ✅

| 路径 | 用途 | 清理 |
|---|---|---|
| `CDA_STORAGE_DATA_ROOT`（必须 WSL ext4） | MySQL/MinIO 数据卷 | 手动 |
| `CDA_WORK_DIR` | 受管 scratch（`RunWorkspace.create`） | `auto_clean()` 在**新建工作区时**节流触发（`AUTO_CLEAN_INTERVAL_S`）；只清受管、已结束、无 `KEEP`、非符号链接目录 |
| 仓库内 `scratch/` | 默认工作区 | 只允许显式 `clean_scratch(run_ids, older_days, dry_run)` |
| `<artifacts_root>/execution-logs/` | 企业容器日志 | **无清理** |
| `<artifacts_root>/` | Artifact 本地缓存（可删） | `storage-migrate` / `_prune_empty` |

`RunWorkspace` 还会写 `workspace.json`（元信息）与 `finished.json`（结束标记），并以 `scratch/.locks/<run_id>` 文件锁防止并发复用。

## 7.5 环境变量（`.env.example` 摘要）✅

| 组 | 变量 |
|---|---|
| 存储 | `CDA_STORAGE_BACKEND`、`CDA_MYSQL_PROFILE`、`CDA_MYSQL_<PROFILE>_{HOST,PORT,USER,PASSWORD,DATABASE,TABLE}`、`CDA_MINIO_<PROFILE>_{ENDPOINT,BUCKET,ACCESS_KEY,SECRET_KEY,QUOTA_GIB,SECURE}`、`CDA_STORAGE_DATA_ROOT` |
| v2 | `CHIPDESIGN_API_TOKEN`、`CHIPDESIGN_ARTIFACTS_DIR`、`CHIPDESIGN_V2_MAX_PENDING`、`CHIPDESIGN_V2_CORS_ORIGINS` |
| EDA | `EDA_ISOLATION`、`EDA_DOCKER_IMAGE`、`EDA_DOCKER_DIGEST`、`CDA_DOCKER_CLI`、`CDA_DOCKER_GID`、`CDA_RESOURCE_PROFILE`、`CDA_SIM_TIMEOUT_S` |
| 工作区 | `CDA_WORK_DIR`、`CDA_WORK_RETAIN_HOURS` |
| 企业 | `CDA_AUTH_MODE`、OIDC 三项、`CDA_BOOTSTRAP_ADMINS`、`CDA_SECRET_KEY`、`CDA_PLATFORM_MODE`、`CDA_PLATFORM_LEGACY_API`、`CDA_JOB_LOG_ROOT` |
| 迁移 | `CDA_ALLOW_MAIN_DDL`、`CDA_MYSQL_MAIN_MIGRATION_USER` |
| LLM | `LLM_MODE=live|record|replay`、`CDA_LLM_PROVIDER`、key/base/model |

## 7.6 多实例与并发结论 ✅

| 维度 | 结论 | 证据 |
|---|---|---|
| 多个 v2 API 实例 | **不支持** | `workers != 1` 直接抛错；且启动时 `mark_interrupted` 会把**其它实例**正在跑的 run 标成 `INTERRUPTED` |
| v2 并发执行 | 不支持 | `ThreadPoolExecutor(max_workers=1)`，`max_pending` 只做排队上限 |
| 多个企业 API 实例 | 读路径可水平扩展（会话在 MySQL），但需共享同一 MySQL/MinIO | 无进程内状态；`require_same_mysql_target` |
| 多个企业 Worker | 设计上支持 | `platform_worker_leases` 按 `host_id` 记账；`platform_hosts` 容量；`platform_resource_leases` 互斥；调度器领导者单行租约 |
| 多个调度器 | 同一时刻只允许一个 | `SchedulerLeaseStore.acquire` 单行 `FOR UPDATE` + TTL 30s |
| 跨宿主 | 依赖 bind mount 路径一致 | compose 把仓库按宿主绝对路径挂进容器；跨机器需要同路径仓库 |

---

# A. 现有架构图

## A.1 V2 执行链（单进程、无容器编排）

```mermaid
flowchart TD
    U[浏览器/CLI] -->|POST /v2/runs| API[FastAPI create_v2_app]
    API -->|preflight_isolation| PROBE[Docker 探测]
    API --> MGR[V2RunManager]
    MGR -->|INSERT PENDING| R[(platform_runs)]
    MGR --> POOL[ThreadPoolExecutor max_workers=1]
    POOL --> RUNNER[build_v2_runner._run]
    RUNNER -->|prepare_executor trusted=False| EXEC[ProcessExecutor + SandboxPlan]
    RUNNER --> WF[run_workflow_v2]
    WF --> ST[initial_state_v2 写 request/profile]
    ST --> G{"LangGraph: spec→design→verify→debug*→eda→finalize"}
    G -->|每个工具命令| WRAP[docker run --rm ...]
    WRAP -->|stdout/results.xml| G
    G -->|put_* 产物| AS[ArtifactStore]
    AS --> MYSQL[(artifacts 索引)]
    AS --> MINIO[(MinIO 对象 + meta.json)]
    AS --> CACHE[(本地 artifacts 缓存)]
    G -->|report| MGR
    MGR -->|UPDATE 终态 + counts| R
    API -->|GET 列表/详情/下载| MGR
```

## A.2 企业执行链（MySQL 队列 + 受管容器）

```mermaid
flowchart TD
    U[企业前端] -->|POST .../jobs| V3[FastAPI v3]
    V3 -->|INSERT QUEUED| J[(platform_jobs)]
    V3 -->|event job_queued| EV[(platform_run_events)]
    W[WorkerLoop python -m app.scheduling.serve] -->|acquire| SL[(platform_scheduler_leases)]
    W -->|heartbeat| WL[(platform_worker_leases)]
    W -->|claim: fencing+1| J
    W -->|INSERT| A[(platform_attempts)]
    W -->|INSERT| L[(platform_resource_leases)]
    W --> PJE[PreparedJobExecutor]
    PJE -->|RunWorkspace.create| WS[(本地 scratch)]
    PJE --> MDE[ManagedDockerExecutor]
    MDE -->|docker create --name --label| DC[Docker 容器]
    MDE -->|begin| EX[(platform_executions)]
    MDE -->|sample 每2s| MS[(platform_metrics_samples)]
    MDE -->|capture_logs| LOG[(本地 execution-logs/*.log)]
    MDE -->|finish 带 fencing| EX
    MDE -->|execution_started/stopped| EV
    MDE -->|verdict| VER[EnterpriseSimulationVerdict]
    VER -->|put_bytes/put_json| SAS[ScopedArtifactStore]
    SAS --> MYSQL[(artifacts)]
    SAS --> MINIO[(MinIO)]
    VER -->|save| SR[(platform_simulation_results)]
    MDE -->|ExecutionResult.stop_confirmed_by| W
    W -->|finish: 释放租约| L
    W -->|job_finished| EV
    V3 -->|SSE /events| U
```

---

# B. Database Relationship Diagram

```mermaid
erDiagram
    platform_tenants ||..o{ platform_projects : "tenant_id (逻辑)"
    platform_projects ||..o{ platform_workspaces : "tenant+project"
    platform_memberships }o..|| platform_workspaces : "scope_key"
    platform_jobs ||..o{ platform_attempts : "job_id (逻辑)"
    platform_jobs ||..o| platform_resource_leases : "job_id+attempt"
    platform_jobs ||..o{ platform_executions : "job_id+attempt+stage"
    platform_executions ||..o| platform_simulation_results : "execution_id"
    platform_executions ||..o{ platform_metrics_samples : "execution_id"
    platform_run_events }o..o| platform_run_cursors : "run_id (逻辑命名空间)"
    platform_runs ||..o{ artifacts : "run_id (字符串，无 FK)"
    platform_jobs ||..o{ platform_legacy_runs : "无直接关系"
    platform_runs {
      varchar run_id PK
      varchar design
      varchar status
      mediumtext request_json
      text report_ref_json
      mediumtext errors_json
      mediumtext history_json
      mediumtext isolation_json
      mediumtext environment_json
      varchar counts_text
      int attempt
      datetime submitted_at
      datetime started_at
      datetime finished_at
    }
    platform_jobs {
      char job_id PK
      varchar scope_key
      varchar state
      varchar outcome
      mediumtext request_json
      int requested_cpus
      int approved_cpus
      text clamp_json
      varchar base_run_id
      int attempt
      bigint fencing_token
      varchar worker_id
      datetime queued_at
      datetime deadline_at
    }
    platform_attempts {
      char attempt_id PK
      char job_id
      int attempt
      bigint fencing_token
      varchar worker_id
      varchar host_id
      varchar state
      varchar outcome
    }
    platform_executions {
      char execution_id PK
      char job_id
      int attempt
      bigint fencing_token
      varchar scope_key
      varchar stage
      varchar container_id
      varchar image_reference
      char image_id
      varchar state
      int exit_code
      varchar failure_class
      tinyint oom_killed
      varchar log_ref
      datetime started_at
      datetime finished_at
    }
    platform_simulation_results {
      char execution_id PK
      char job_id
      int attempt
      bigint fencing_token
      int tests
      int failures
      int expected_tests
      varchar verdict
      varchar outcome
      text evidence_json
    }
    platform_metrics_samples {
      bigint sample_id PK
      char execution_id
      varchar container_id
      datetime sampled_at
      decimal cpu_percent
      int memory_used_mib
      tinyint sampled_max
    }
    artifacts {
      varchar run_id PK
      varchar name PK
      int version PK
      varchar filename
      char checksum
      bigint size_bytes
      varchar media_type
      varchar kind
      varchar phase
      int duplicate_of
      varchar object_key
      datetime created_at
    }
```

> 图例：`||..o{` 表示**逻辑引用、无数据库外键**（本库 0 个 FOREIGN KEY）。`platform_run_events` 的 `run_id` 是企业 scoped 命名空间字符串，与 `platform_runs.run_id` 不同源。

**User / 身份**：`platform_sessions.subject`、`platform_memberships.subject`、`platform_service_tokens.subject`、`platform_local_tokens.subject`、`platform_audit.subject` 全部引用**外部 IdP 的 subject 字符串**，没有 `users` 表（审计要点：不存在 `Users` 实体表）。

---

# C. Storage Architecture Diagram

```mermaid
flowchart LR
    subgraph 执行侧
      C1[容器内 /src/scratch 产物]
      C2[宿主 workspace 目录]
      C3[execution-logs/**.log]
    end
    subgraph 进程侧
      R[Runner / Workflow 节点]
      AS[ArtifactStore.put_*]
      TMP[本地临时文件 + os.replace]
    end
    subgraph 持久侧
      L[(本地 artifacts 缓存 root/run/name/vNNNN)]
      M[(MinIO bucket=profile)]
      D[(MySQL artifacts 索引)]
    end
    C1 -->|capture / 读取| R
    C2 -->|RunWorkspace| R
    C3 -->|log_ref 相对路径| D
    R --> AS
    AS --> TMP --> L
    AS -->|put_object| M
    AS -->|put meta.json| M
    AS -->|INSERT 幂等| D
    D -.->|rebuild_index 反向重建| M
    L -.->|path_of 校验失败即删| M
    M -->|read_authoritative_bytes| R
    D -->|版本/checksum 元信息| R
```

要点：

- **字节唯一权威是 MinIO**；本地目录只是缓存；MySQL 只是索引。
- **企业日志不进入该图**：`execution-logs` 只落宿主磁盘，MySQL 仅存相对路径。
- **没有删除边**：图中不存在 MySQL→MinIO 或 MinIO→MySQL 的删除/级联路径。

---

# D. Existing Component Reuse Matrix

| Component | Existing Implementation | Reusable | Required Changes |
|---|---|---|---|
| 运行元数据（v2） | `platform_runs` + `MySqlRunStore`（`app/persistence/run_store.py`） | 是 | 需补 `scope_key`/`tenant` 维度、事件流、执行引用；否则企业/证据侧无法统一寻址 |
| 作业与领取（企业） | `platform_jobs`/`platform_attempts` + `JobQueue`（`app/scheduling/queue.py`） | 是 | `attempt` 恒 1；若要重试需改为真正递增并配套 scoped run_id 变化 |
| 容器执行证据 | `platform_executions` + `ExecutionStore`（`app/sandbox/storage.py`） | 是 | 需增加"证据清单"关联（artifact/event 引用）、容器保留策略字段 |
| 仿真结论 | `platform_simulation_results` + `SimulationResultStore` | 是（结构） | 只能表达仿真一类；需泛化为 `evidence_assertions(kind, subject, verdict, evidence_ref)` |
| 资源采样 | `platform_metrics_samples` + `MetricsStore` | 是 | 需接入 `prune` 调度；需补 `peak` 与 `sampled` 语义标注（现有 `sampled_max` 可用） |
| 事件流 | `platform_run_events`/`platform_run_cursors` + `EventStore`（`app/events/store.py`） | **是（最高价值）** | 需扩展 `EVENT_KINDS`（证据登记/校验/封存）、接入定时 prune、补 v2 写入 |
| 资源账本 | `platform_resource_leases`/`quotas`/`hosts` | 是 | 无历史释放原因；需补审计列 |
| 领导者/心跳租约 | `platform_scheduler_leases`/`platform_worker_leases` | 是 | 若要跑 Recovery 定时任务，可复用 leader lease 做单实例执行 |
| 容器控制器 | `HostSandboxController`（`app/sandbox/controller.py`） | 是 | `list_managed`/`inspect`/`logs` 已够用；需把 `log_ref` 升级为 Artifact |
| 恢复对账 | `SandboxRecovery`（`app/sandbox/recovery.py`） | 是（逻辑） | **缺生产入口**：需挂到 worker 启动或 leader 定时任务 |
| 产物存储 | `ArtifactStore` + `MySQLArtifactIndex` + `MinioArtifactBackend` | **是（字节层）** | 需增加 `execution_id`/`scope_key`/`producer`/`expires_at` 等证据维度（新表或新列，不能改历史语义） |
| 多租户命名空间 | `ScopedArtifactStore`（`app/storage/scoped.py`） | 是 | v2 无 scope，若要统一需给 v2 也分配 scope 或引入"默认租户" |
| 产物下载 API | v2/v3 下载端点 + `artifactText` 前端校验 | 是 | 需补"证据包"聚合下载与 Range |
| 审计 | `platform_audit` + `authz.authorize` | 是 | 需把"证据读取/导出"也纳入 Action 集合 |
| 前端证据展示 | `ArtifactTable`/`EvidenceScope`/`SimulationCard`/`VcdWaveform` 等 | 是 | 需新增"执行证据"视图（容器/采样/日志/结论聚合） |
| 迁移体系 | `Migration` + `apply_migrations`/`verify_migrations` | **是** | 新表必须新增 `Migration(...)` 追加，不能修改既有 base |
| Runtime Manager | **不存在**（无统一运行时抽象；v2 用 `SandboxPlan`，企业用 `HostSandboxController`） | 否 | 需新建（见 G） |

---

# E. Persistence Gap Analysis

## E.1 已持久化在 MySQL ✅

- 运行状态/请求/报告引用/错误/历史/隔离摘要/环境摘要（`platform_runs`）
- 作业申请与批准资源、fencing、状态机（`platform_jobs`/`platform_attempts`）
- 资源租约、配额、宿主容量、worker/leader 租约
- 容器级证据：镜像引用+digest、批准/观测资源、退出码、失败分类、OOM、`log_ref`、起止时间（`platform_executions`）
- 资源采样（`platform_metrics_samples`）
- 仿真结论（`platform_simulation_results`）
- 事件流与 seq 游标（`platform_run_events`/`platform_run_cursors`）
- Artifact 元信息（`artifacts`）
- 身份/成员/会话/令牌/审计；工具注册表/绑定/插件/网关；画布提案；设置与 LLM provider
- 回归批次/基线（**SQLite** `runs/regression.db`，不算 MySQL）

## E.2 已持久化在 MinIO ✅

- 全部 Artifact 字节（spec / RTL / 场景 / 依赖清单 / 阶段结果 / results.xml / execution.json / 波形 / 覆盖率 / 形式/综合/后端报告 / 报告 / 导出 zip）
- 每个版本的 `meta.json`（可重建索引）
- 企业：`simulation_results`、`simulation_execution`、`simulation_verdict`（经 `ScopedArtifactStore`）

## E.3 仅本地文件系统 ⚠️

| 数据 | 位置 | 风险 |
|---|---|---|
| 企业容器完整日志 | `<artifacts_root>/execution-logs/<scope>/<job>/a<attempt>.log` | 无 checksum、无副本、`compose down` 即失 |
| 执行 scratch（编译中间物、sim_build、obj_dir） | `CDA_WORK_DIR` / 仓库 `scratch/` | 被 `auto_clean` 删除后不可复现 |
| Artifact 本地缓存 | `<artifacts_root>/<run_id>/...` | 可删（MinIO 有权威副本） |
| 导出中间目录 | `scratch/` 临时目录 | 最终 zip 已入 MinIO |
| 容器自身（企业） | Docker daemon（`cleanup=False`） | 换机器/清 daemon 即失 |
| SQLite 回归库 | `runs/regression.db` | 无备份、无迁移、与 MySQL 无关联 |

## E.4 仅内存（进程退出即丢失）✅

- LangGraph `WorkflowStateV2`（v2 全部中间推理与阶段内上下文）
- `SandboxPlan` 完整对象（只有摘要进 `isolation_json`）
- 容器 stdout/stderr 在被 `capture_logs`/`execution.json` 采样之前的原始流
- `docker stats` 未采样到的瞬时峰值（每 2s 一次，必定漏采）
- v2 的 `ThreadPoolExecutor` future 与 `_futures` 字典
- `V2RunManager._capabilities` 缓存、`_ProbeCache`
- LLM 对话历史（若未写入 `history_json`/报告）

## E.5 当前完全未记录 ✅（关键缺口）

| 缺口 | 说明 |
|---|---|
| v2 每次工具调用的容器身份 | 无 `--name`/`--label`，无 `platform_executions` 行 |
| v2 工具级退出码 | 只有阶段级 `StageStatus` |
| v2 环境身份 | `EnvironmentIdentity` 恒默认；无 ENVIRONMENT Artifact |
| v2 事件时间线 | 不写 `platform_run_events` |
| 企业日志的完整性证明 | 无 checksum/大小/截断记录（截断仅在事件 payload） |
| 容器 ↔ Artifact 关联 | `platform_executions` 与 `artifacts` 无任何连接列 |
| 容器删除/回收审计 | `cleanup=False` 未发生；若开启，无删除事件 |
| 执行耗时分项 | 只有整体 `started_at`/`finished_at`；无排队→拉镜像→创建→运行→收尾分解 |
| 镜像拉取记录 | 无（`pull=False` 时缺失会直接失败，但不留痕） |
| 证据完整性状态 | 无 `verified_at`/`missing`/`corrupt` 字段 |
| 证据保留策略执行 | 无 TTL/删除；`prune` 未接线 |
| 崩溃后对账 | `SandboxRecovery` 未接线 |
| 排队超时收口 | `expire_waiting` 无调用点；`QUEUED` 且已过 `deadline_at` 的作业会永久停在 `QUEUED` |
| 卡死作业收口 | `interrupt` 无调用点；崩溃 Worker 留下的 `PREPARING/RUNNING` 记录永久停留 |
| 外部证据导入 | 无上传通道 |

---

# F. Execution Evidence Design Constraints

以下是**现有实现已经确立、新模型不得破坏**的约束（每条都可追溯到代码）：

1. **PASS 只能来自真实执行**：仿真结论必须由 `results.xml` 计数推导（`app/tools/eda/job_verdict.py`、`app/workflow/v2/simulation.py` 模块头注释），不得用退出码 0 或 LLM 判断替代。
2. **证据只增不改**：Artifact 版本不可覆盖（`MySQLArtifactIndex.record` 的 1062 分支），fencing 条件写回拒绝迟到写入。
3. **元信息与字节分权**：MySQL 是索引（可重建），MinIO 是权威（`storage_summary().byte_authority`）。任何新证据表都必须能说明"字节在哪、如何校验"。
4. **写入顺序不可颠倒**：本地 → 对象存储 → 索引；索引先写会造成"有元信息无字节"的不可恢复状态。
5. **跨域无 FK**：现有库 0 外键；新表若引入外键会与既有迁移风格冲突，需显式决策。
6. **fencing token 是所有终态写回的条件**（`ExecutionStore.finish`、`SimulationResultStore.save`）；新证据写回必须继承。
7. **资源声明必须可核验**：企业链路的 `verify_observed` 是唯一强制点；v2 无此机制，统一模型若声称"批准=实际"必须补校验。
8. **事件 payload ≤ 8 KiB 且脱敏**：`EventStore._validate_payload` 拒绝凭据键与超大载荷；证据引用（ArtifactRef）可以进事件，证据正文不行。
9. **日志/波形不进事件表**（`app/events/store.py` 模块头注释）；同理新模型不得把大对象塞进 MySQL。
10. **命名空间即租户边界**：`ScopedArtifactStore` 的 `run_id` 前缀 + `_check` 三重校验；任何"全局证据视图"都必须先过授权。
11. **fail-closed**：缺表/缺迁移/缺桶/缺 Docker 一律报错，不降级、不伪造（红线 2）。
12. **v2 单实例假设**：启动 `mark_interrupted` 会误伤多实例；统一平台若要多实例，必须先把"启动清理"改成"租约保护"。
13. **Docker CLI 白名单 + shell=False**：容器相关命令只能经 `ProcessExecutor` + `CommandRegistry`（`app/runtime/whitelist.py`）；新功能不得直接拼 shell。
14. **迁移 append-only**：`PLATFORM_MIGRATIONS` 只允许追加；修改 `base`/`phase4`/`phase5` 会破坏 checksum 校验。
15. **环境变量承载全部凭据**：不得硬编码 API Key/许可证/厂商路径。

---

# G. Recommended Architecture Decisions

> 以下全部是 🔮 **建议**，不是现状。每条注明"复用/新建/改造"。

## G.1 Execution Domain Model

🔮 建议引入三级实体，避免再造第四套"运行"：

```
ExecutionSubject（现有 platform_runs 或 platform_jobs 之一，按来源适配）
  └── Execution（现有 platform_executions + 新增 v2 的 execution 行）
        ├── ExecutionAttempt（企业已有 platform_attempts；v2 恒 1）
        ├── ExecutionArtifact（新表：execution_id ↔ artifact 三元组）
        ├── ExecutionMetric（现有 platform_metrics_samples）
        ├── ExecutionEvent（现有 platform_run_events）
        └── ExecutionAssertion（新表/泛化 platform_simulation_results）
```

决策要点：

- **不要统一 `platform_runs` 与 `platform_jobs` 两张主表**：它们的状态机、作用域、终态语义不同（v2 无 scope；企业有 fencing/资源）。建议新增一层 `execution_subject(kind, subject_id, scope_key, ...)` 视图/映射表，而不是改表。
- `execution_id` 作为**唯一物理执行标识**，v2 需要新增：每个 `SandboxPlan.wrap` 调用生成一个 execution 记录（`docker run` 前 `begin`，结束后 `finish`），沿用 `ExecutionStore` 的 fencing 语义（v2 可用 `fencing_token=1` 固定值或引入 run 级单调 token）。
- 终态枚举复用现有集合，不新造：`ContainerState` + `JobOutcome` + `StageStatus` 已覆盖；统一层只做**映射表**（如 `app/runtime/run_query.py` 已有的 `_LIFECYCLE`/`_V2_VERDICT`）。

## G.2 Evidence Manager

🔮 建议**独立于 ArtifactStore** 的薄服务：

| 职责 | 做法 |
|---|---|
| 证据登记 | `EvidenceManager.record(subject, execution_id, kind, artifact_ref, verdict, producer, occurred_at)` → 写 `execution_evidence` 表 + `execution_registered` 事件（同事务） |
| 完整性 | 登记时 `read_authoritative_bytes` 复核 checksum/size；落 `verified_at`/`verify_state` |
| 幂等 | 以 `(execution_id, kind, artifact.run_id, name, version)` 唯一键去重 |
| 聚合 | 生成"证据包"摘要（事件 + 引用，不含正文），用于 UI 与导出 |
| 关联 | 显式外键列（`execution_id`），不靠字符串推断 |

**关键**：Evidence 不等于 Artifact。Artifact 只回答"字节是什么"，Evidence 还要回答"是谁在哪个执行的哪个阶段、基于什么输入、得出什么断言"。

## G.3 Runtime Manager

🔮 现状**没有** Runtime Manager（v2 = `SandboxPlan`，企业 = `HostSandboxController`）。建议：

- 抽取 `RuntimeManager` 接口：`resolve_image` / `create` / `start` / `inspect` / `sample` / `logs` / `stop` / `remove`，以 `HostSandboxController` 为唯一实现基线。
- v2 迁移到"受管一次性容器"：保留 `--rm` 语义但**在删除前先记录**（execution 行 + 日志归档 + inspect 快照），或改为 `create → start → 放弃 → 显式 remove`（与企业一致）。这会改变 v2 的隔离行为，需要单独评估（性能/清理成本）。
- 统一"批准资源 vs 观测资源"：v2 也走 `verify_observed`。

## G.4 Artifact Manager 集成

🔮 结论：**Artifact Manager 作为字节层与版本层保留不动**，Evidence 通过引用组合它。

- 不修改 `artifacts` 表语义（版本只增、checksum 强制）。
- 新增 `execution_evidence` 关联表（或 `artifact_links`），列：`execution_id`、`run_id`、`name`、`version`、`kind`、`role`（input/output/log/…）、`created_at`。
- 若必须给 Artifact 增加租户维度，**新增列并回填**，不要改主键（主键变更会破坏 `rebuild_index` 的幂等假设）。
- 企业日志应改为"先落 Artifact（`kind=LOG`）再删容器"，`platform_executions.log_ref` 保留为本地缓存路径的兼容列。

## G.5 MySQL Schema 复用

🔮 建议：

| 决策 | 理由 |
|---|---|
| 新表一律追加 `Migration(...)`，不改历史 | checksum 校验不可破坏 |
| 复用 `platform_run_events` 作为唯一事件表 | 已有 seq/SSE/脱敏/保留工具 |
| 复用 `platform_metrics_samples`，补 `retention` 调度 | 避免第二套采样表 |
| 复用 fencing 模式；新表写回都带 `fencing_token` | 迟到写入防护 |
| 用 `scope_key` + `owner_subject` 复制现有列风格（不建 users 表） | 与现有身份模型一致 |
| 证据断言表泛化 `platform_simulation_results`（新表 + 视图/迁移回填），不要 ALTER 原表主键 | 原表主键=`execution_id`，一执行一结论 |
| 引入显式 FK 需单独立项 | 与现有"零 FK"风格冲突，且历史数据可能已有孤儿 |

## G.6 MinIO Object Organization

🔮 建议保持 key 规则不变（`<run_id>/<name>/vNNNN/<filename>`），仅扩展 `run_id` 语义：

- v2 执行级证据：`<v2_run_id>/execution-<seq>/...`（把 execution 作为 run_id 的二级段，避免破坏现有解析）。
- 企业：继续 `<tenant>.<project>.<workspace>.a<attempt>.<base_run_id>`。
- 新增对象类别：`execution-log`、`inspect-snapshot`、`metrics-export`、`evidence-bundle`（zip）。
- 补**生命周期**：按 `kind` 设不同保留期（日志 30 天、波形 90 天、结论永久），用 MinIO ILM 规则而非代码删除；删除前必须留墓碑事件。
- 可选：为"证据包"生成**预签名 URL**（现无实现），但必须绑定短期 TTL 与租户校验。

## G.7 Event Persistence

🔮 建议：

- 把 v2 纳入 `EventStore`：`run_submitted`/`stage_started`/`stage_finished`/`artifact_written`/`run_finished`（复用现有 kind 白名单，需新增枚举值）。
- 事件与状态在**同一事务**写（v2 目前 `mark_running`/`finish` 与产物写入是分离的，需引入 outbox 或合并事务）。
- 事件正文只放 `ArtifactRef` + 计数/状态，不放日志。
- 补 `EventStore.prune` 的调度（可用 `platform_scheduler_leases` 做单实例 leader 执行）。

## G.8 Recovery and Reconciliation

🔮 建议：

1. 把 `SandboxRecovery` 挂到 Worker 启动 + leader 定时任务（复用 `SchedulerLeaseStore`），扫描频率 ≤ 5 分钟。
2. 对账对象：`platform_executions(state in created/running)` ↔ `docker inspect`；`artifacts` ↔ MinIO `list_prefix`；`execution_evidence` ↔ 两侧。
3. 对账结果必须是**事件 + 状态**：`evidence_reconciled` / `evidence_missing` / `evidence_corrupt`，不得静默修复计数。
4. `missing` 保持"未知"而非推断失败（现有 `recovery.py` 已如此实现）。
5. v2 需要单独的 orphan 扫描（因为无标签），建议先给 v2 容器加 `cda.managed=1` + `cda.run=<run_id>` 标签，再复用同一套扫描。

## G.9 建议的落地顺序（不含实现）

1. 先做**只读聚合视图**（evidence 只从现有四张表派生），验证 UI 与查询需求；
2. 再补 **v2 execution 记录 + 容器标签**（最小侵入，先写不删）；
3. 再引入 `execution_evidence` 关联表与"证据包"；
4. 最后接入保留策略与对账调度。

---

# H. Design Domain 审计索引（RTL-to-Run 生命周期）

> 本节是「Design Management & RTL-to-Run Lifecycle」需求的只读审计汇总，只陈述事实与裁决，不重复 A–G 的结论。详细设计见 6 份配套文档。

## H.1 实体盘点 ✅

| 需求实体 | 现状 | 位置 |
|---|---|---|
| DesignProject | 不存在；对应 `platform_projects`（`PK(tenant_id, project_id)`，仅 `display_name`）+ `platform_workspaces`（`PK(tenant_id, project_id, workspace_id)`，含 `owner_subject`/`visibility`） | `app/persistence/platform_db.py:68-88` |
| Design | 不存在实体；身份来自 `DesignId`（名字）+ `DesignProfile`（仓库文件）；`platform_runs.design` 是 `VARCHAR(128)` 名字列 | `app/workflow/v2/registry.py:84-109`、`platform_db.py:663-682` |
| DesignRevision | 不存在 | — |
| DesignFile | 仅存在于一次 run 的 bundle 内（`SourceText`/`BundleFile`） | `app/models/rtl_bundle.py:44-137` |
| DesignSnapshot | 不存在；最接近的是 `RTLBundle`（文件的子集）与 `text_bundle_digest` | `rtl_bundle.py:140-184` |
| DesignConstraint | 仅注册设计有（`DesignProfile.assertions` / 包内 `spec.yaml`） | `registry.py:105` |
| DesignConfiguration | 随 run 请求走（`WorkflowOptionsV2`/`parameters`/`execution_target`），不随设计走 | `app/api/v2/schemas.py:92-108` |
| RunDesignBinding | 不存在；隐式落在 `platform_runs.request_json` 与报告 `rtl_bundle` 里 | `app/api/v2/service.py:278-285`、`app/workflow/v2/schemas.py:769-788` |

## H.2 关键事实（逐条可核对）✅

| # | 事实 | 位置 |
|---|---|---|
| 1 | Canvas 是**从已归档报告反向投影**的只读视图，`RunSnapshot` 注释写明“Canvas 的唯一输入由服务端重建，客户端不能自带” | `app/canvas/models.py:266-267`、`app/api/v3/canvas.py:94` |
| 2 | 唯一 Canvas 持久化是 `platform_canvas_proposals`（AI patch 提案，状态 `proposed/confirmed/expired/superseded`），不存设计正文 | `app/canvas/store.py:29-89` |
| 3 | 块图草稿只存浏览器：IndexedDB `cda-rtl-canvas`/`drafts` → localStorage `cda.rtlCanvas.v2.<design>` → 内存；自动保存去抖 400 ms，读超时 3 s | `web/src/lib/blockdiagram/drafts.ts:18-22,171-181`、`web/src/components/blockdiagram/useBlockEditor.ts:92-99` |
| 4 | RTL 文本草稿也只存浏览器（`cda.new-run-draft.v1`），且写入时剥离未知字段 | `web/src/lib/runDraft.ts:4`、`web/src/lib/consoleContracts.test.ts:31-38` |
| 5 | Canvas 页面明确“不读 run 证据、不执行任何东西” | `web/src/pages/BlocksPage.tsx:2-6` |
| 6 | 两套客户端图模型并存：`CanvasDoc{schema:2}` 与 `DesignGraph{schema:1}`；代码库中不存在任何“图→RTL”emitter | `web/src/lib/blockdiagram/types.ts:83-92`、`web/src/lib/rtlDesign.ts:11-62` |
| 7 | Run 输入四选一：`debug_candidate` > 续跑 `state.rtl` > `request.rtl`（inline/registered）> LLM 生成 | `app/workflow/v2/nodes.py:145-160` |
| 8 | `rtl=null`（默认）时，执行期从**仓库工作树**读取注册 golden，输入字节未被事先固定 | `app/tools/eda/rtl_bundle.py:106-128`、`app/workflow/v2/cli.py:150-162` |
| 9 | 多文件提交契约已存在：≤32 文件、单文件 ≤1 MiB、总量 ≤8 MiB；inline ≤64 KiB；bundle 的 top/parameters 必须与所选设计契约一致 | `app/models/rtl_bundle.py:15-17,92-115`、`app/api/v2/schemas.py:51-96,129-132` |
| 10 | `platform_runs.request_json` 会把 `V2RunRequest` 原样落库（含内联/多文件源码正文），但 `registered` 分支不含字节；契约演进后 `model_validate` 失败即 `request=None` | `app/api/v2/service.py:282,644-650` |
| 11 | v2 提交是“先落库 `RunRecord`、再 `pool.submit`”，二者之间无补偿 | `app/api/v2/service.py:278-286` |
| 12 | 企业 job 的批准负载只有 `command/stage/argv/params/workdir/mounts`，**无设计身份**；`base_run_id` 允许 NULL | `app/scheduling/commands.py:90-107`、`platform_db.py:218` |
| 13 | 企业链路没有 Run 实体：事件里的 `run_id = base_run_id or job_id` | `app/api/v3/execution.py:126-132` |
| 14 | `ArtifactRef` 带 `created_at`/`phase`/`duplicate_of` 默认字段，直接 `model_dump` 再哈希会得到非确定性结果 | `app/models/artifacts.py:50-54,91-105` |
| 15 | `EVENT_KINDS` 是硬编码 frozenset（11 种），未登记类型直接拒绝 | `app/events/store.py:29-43,132-133` |
| 16 | 此前被否决的 `projects/project_files/file_versions/snapshots` 草案，否决理由是“端到端一次性生成、输入不复用”；本需求正是要引入输入复用 | `docs/mysql-schema-draft.md:1-10` |

## H.3 实体裁决（回应“不得未经审计新增重复实体”）🔮

| 候选 | 裁决 | 载体 |
|---|---|---|
| DesignProject | 不新建 | `platform_projects` + `platform_workspaces` |
| Design | 新建 | `platform_designs` |
| DesignRevision | 新建 | `platform_design_revisions` |
| DesignFile | 不建表 | revision manifest 的 `files[]`（+ P2 可选派生索引） |
| DesignSnapshot | 不建表 | 内容寻址对象，`snapshot_id ≡ snapshot_hash` |
| DesignConstraint | 不建表 | 快照 `constraints[]` |
| DesignConfiguration | 不建表 | 快照 `configuration{}` + `config_hash` |
| RunDesignBinding | 新建 | `platform_run_design_bindings`（`PK run_id`） |

净新增：**3 张表 + 1 条迁移 + 2 类内容寻址对象**；不新增桶、不新增 Artifact 索引表、不复用 `artifacts` 存设计。

## H.4 必须同时修的三处硬缺陷（否则不变量退化为文档承诺）⚠️

1. **执行期读仓库**：`registered` 分支在运行时读 `examples/`，导致“同请求不同字节”（H.2 #8）。
2. **v2 提交无补偿**：`pool.submit` 抛错会留下永久 `PENDING` run（H.2 #11），直接违反不变量 6。
3. **企业 job 无设计身份**：`approved_payload` 不含 binding，导致执行产物无法追溯版本（H.2 #12）。

## H.5 配套文档

| 文档 | 内容 |
|---|---|
| `docs/design-management-architecture.md` | 领域模型、实体裁决、3 张表字段草案、10 条不变量 → 强制点、两条链路接线点 |
| `docs/design-revision-and-snapshot-design.md` | 快照 identity、三层哈希、不可变写入与 verify-on-read、与 `RTLBundle` 的关系 |
| `docs/canvas-persistence-design.md` | Live/Draft/Revision 三层、服务端 Draft（MySQL vs ArtifactStore 裁决）、冲突与提交、API 草案 |
| `docs/design-to-run-workflow.md` | 需求八步 → 现状映射、两个入口、校验清单 V1–V10、两条提交链与回滚 |
| `docs/run-design-binding-design.md` | binding 字段与 checksum、存储位置裁决、三层校验、执行期只读快照、Toolchain Profile |
| `docs/design-provenance-and-revision-diff.md` | 四跳追溯、manifest 扩展、Revision Diff 与 Regression Diff 的边界与可比性前置条件 |

---

# 附录：不可验证项与检索结论

| 项 | 状态 |
|---|---|
| 未实际连接 MySQL 验证表/索引存在性 | ⚠️ 仅 DDL 源码 |
| 未实际访问 MinIO 验证桶/对象/key 结构 | ⚠️ 仅实现代码 |
| 未启动 compose 验证 `minio-init` 配额、healthcheck、绑定端口 | ⚠️ 仅配置文本 |
| 未验证 `docs/deployment.md` 与现网一致性 | ⚠️ 未逐条比对 |
| 未审 `scripts/` 全部脚本 | ⚠️ 只看了 `serve_web.py` 与 `clean_scratch.py` 的引用 |
| 未审 `app/api/v3/config.py` 全部配置项 | ⚠️ 只用到 `EnterpriseSettings` 的公开字段 |
| 前端页面与 API 的逐页映射 | ⚠️ 只到客户端方法级别 |

**关键检索结论（全仓）**：

| 关键词 | 命中 | 结论 |
|---|---|---|
| `presign` / `presigned` | 0 | 无预签名 URL |
| `redis` / `celery` / `rabbitmq` / `kafka` | 仅 `app/security/redaction.py` 正则 | 无 Redis / 消息队列 |
| `FOREIGN KEY` | 0 | 全库无外键 |
| `SandboxRecovery(` | 仅 `tests/unit/test_sandbox_c1.py` | 恢复逻辑未接生产 |
| `.prune(` | 仅定义处（`EventStore.prune`、`MetricsStore.prune`） | 无调度调用 |
| `auto_clean(` | `app/runtime/workspace.py : _maybe_auto_clean`（`RunWorkspace.create` 内节流触发） | 唯一自动清理机制 |
| `max_workers=1` | `app/api/v2/service.py` | v2 单并发 |
| `mark_interrupted` | `app/api/v2/app.py` 启动路径 | 单实例假设 |
| `expire_waiting` / `interrupt` | 仅定义处（`app/scheduling/queue.py`） | 排队超时与卡死作业无自动收口 |
