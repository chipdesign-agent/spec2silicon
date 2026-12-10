# 数据收敛字段对照表（阶段 4 合并用）

> **历史方案提示（2026-11-30）**：本文保留阶段 4/5 的字段对照与双写建议，不是当前执行指令。旧 v2 工作流已进入退役阶段，阶段 1–3 代码迁移完成，阶段 0 实时 test 统一 ledger、归档导入与显式 Scope 映射已 PASS；当前不得按本文重新启用旧 `/v2` 端点、双写或删除历史表。当前规则以 `PROGRESS.md`「旧 v2 工作流退役」和退役计划为准。

> 本文件由阶段 5 产出。阶段 4 把 v2 运行表与企业调度表合并时，按这里的对照关系逐列映射；
> **只加列、不删旧表旧列、不移动对象**（见 `docs/decisions.md` P14 与红线 6）。
>
> 对外字段一律由 `app/security/public_view.py` 的 `public_*` 映射函数产出，路由与响应模型
> 不直接序列化内部表字段。合并后如果列名变化，**只改映射层**，不改路由、不改前端契约。

## 0. 当前权威分布

| 数据 | 权威 | 说明 |
|---|---|---|
| v2 运行元数据 | MySQL `platform_runs` | API 提交的 run 状态、请求摘要、报告引用、隔离与环境 |
| v3 调度元数据 | MySQL `platform_jobs` + `platform_attempts` | 队列、租约、fencing、资源申请/批准 |
| Artifact 索引 | MySQL `artifact_index`（`ArtifactStore` 侧） | 可重建的物化视图 |
| 字节 | MinIO（远程模式） | 报告/L0G/波形/导出包；本地目录只是可重建缓存 |
| 事件 | MySQL `platform_run_events` | 已脱敏的小对象，写入即清洗 |
| 临时工作区 | `CDA_WORK_DIR`（未配置时仓库内 `scratch/`） | 受管 owner、24h 保留、只清已结束目录 |

## 1. 运行主体字段对照

| 合并目标列（建议） | v2 `platform_runs` 现列 | v3 `platform_jobs` / `platform_attempts` 现列 | 对外字段（public_view） | 备注 |
|---|---|---|---|---|
| `run_id` | `run_id` | `job_id` | `run_id` | v3 侧需建立 `platform_legacy_runs` 之类的映射行，不就地改 ID |
| `design` | `design` | `request_json.design` | `design` | v3 从请求体派生，合并时物化成一列 |
| `status` | `status` | `state` + `outcome` | `status` | `state=RUNNING` 且 `outcome=NULL` 时对外为 `RUNNING`；终态取 `outcome` |
| `request_json` | `request_json` | `request_json` | 详情 `request`（仅元数据） | 报告里的 `request` 引用整块不对外 |
| `submitted_at` | `submitted_at` | `queued_at` | `submitted_at` | 时间统一 UTC，入库剥时区 |
| `started_at` | `started_at` | `started_at`（job 与 attempt 各有一份） | `started_at` | 对外取 job 级；attempt 级留在明细表 |
| `finished_at` | `finished_at` | `finished_at` | `finished_at` | 同上 |
| `attempt` | `attempt` | `platform_attempts.attempt` | 详情阶段明细 `attempt` | 主体的 `attempt` 是最新一次 |
| `report_ref_json` | `report_ref_json` | — | 详情 `report_artifact`（摘要） | 合并后仍只存引用；`uri`/`checksum` 不进对外视图 |
| `errors_json` | `errors_json` | `reason`（单条） | `errors[].code/message/context`（脱敏） | v3 的 `reason` 转成单条 `ERROR` |
| `history_json` | `history_json` | `platform_run_events` | `history[]`（脱敏） | 合并后两者并存：状态历史留 JSON，事件流仍单独表 |
| `counts_text` | `counts_text` | — | 列表 `counts` | 只来自真实 results.xml 汇总 |
| `isolation_json` | `isolation_json` | `clamp_json` 的一部分 | 详情 `isolation`（白名单） | 只保留 requested/effective/unsafe/reason/image/limits |
| `environment_json` | `environment_json`（阶段 5 新增） | `requested_*`/`approved_*`/`clamp_json` | 列表与详情 `environment` | 见第 2 节；旧记录为 `NULL`，不补值 |
| `scope_key` 等企业列 | — | `scope_key`/`tenant_id`/`project_id`/`workspace_id`/`owner_subject` | — | 合并时新表必须带企业作用域列；v2 存量行按迁移映射表回填 |
| `worker_id`/`host_id`/`fencing_token` | — | 同名列 | — | 只在调度内部使用，不对外 |
| `created_at`/`updated_at` | 同名列 | `queued_at`/`deadline_at` | — | 运维用途 |

`platform_attempts` 保持为明细表，不外扩到 v2 的响应：阶段明细继续来自报告的 `stages[]`，
`attempts` 只用于调度审计。

## 2. `environment_json` 子字段（阶段 5 新增）

写入方：`app/api/v2/runner.py::_environment()`，在真实装配沙箱后采集一次。
读取方：`app/security/public_view.py::public_environment()` → `RunSummaryV2.environment` /
`RunDetailV2.environment`。列定义见 `app/persistence/platform_db.py::PLATFORM_RUN_ENVIRONMENT_DDL`。

| 键 | 类型 | 来源（v2） | 来源（合并后的 v3 调度） | 对外（旧记录缺失时） |
|---|---|---|---|---|
| `resource_profile` | str | `SandboxPlan.resource_profile`（`small`/`medium`/`large`/`custom`） | 请求的档位或按 `approved_*` 反推的 `custom` | 不输出 |
| `cpus` | number | `SandboxPlan.cpus`（已含全局/硬上限） | `approved_cpus` | 不输出 |
| `memory_mib` | int | `SandboxPlan.memory_mib` | `approved_memory_mib` | 不输出 |
| `pids_limit` | int | `SandboxPlan.pids_limit` | 由档位解析（v3 未单列） | 不输出 |
| `timeout_s` | int | `min(请求 timeout, 档位/上限)` | `approved_timeout_s` | 不输出 |
| `clamped_by` | str[] | `global_limit` / `hard_limit` | `clamp_json` 的裁剪来源 | 不输出 |
| `simulator` | str | `verilator`（适配器标识） | 同一适配器探测结果 | 不输出 |
| `simulator_version` | str/null | `VerilatorAdapter.probe().version`（探测失败为 `null`） | 同源 | 不输出 |
| `image` | str/null | `SandboxPlan.image` | 调度侧镜像标签 | 不输出 |
| `image_tag` | str/null | 同 `image`（独立字段便于前端展示标签） | 同 | 不输出 |
| `location` | str | `builtin-sandbox` / `host-restricted` | 同 | 不输出 |

规则：

1. **只记实际值**。`environment` 为空（`NULL`）就表示"这次运行没有记录"，响应里给 `null`，
   绝不用当前 `CDA_RESOURCE_PROFILE` 或 `EDA_DOCKER_*` 回填。
2. **写一次**。`mark_running` 写入，终态 `finish` 只做覆盖式补写（防 runner 中途退出丢字段）。
3. **不存敏感值**。不写挂载路径、宿主端口、bucket、DSN、Docker 引擎版本。

## 3. 对外字段白名单（脱敏口径）

| 接口 | 允许出现的字段 | 明确不出现的 |
|---|---|---|
| `/v2/health` | `status/version/auth/designs/runs`、`isolation{requested,effective,sandboxed,unsafe,image,location,reason,limits,resources,docker.status}`、`state{backend,schema_version,cors_origins,profile}`、`storage{mode,backend,byte_authority,meta_authority,local_role,probe_ok,minio{available,secure},mysql{available,table_exists}}` | 主机路径、挂载根、端口、DSN、库名、桶名、镜像 digest、Docker 版本号、错误原文 |
| `/v2/capabilities` | 静态登记：`design/verification_package/specification_version/parameters/parameter_values`、`formal_tasks{name,mode,depth}`、`visible_suite_ids/hidden_scene_ids` | 形式脚本路径、引擎、假设、属性清单（`manifest`） |
| `/v2/designs`、`/v2/designs/{design}` | `design/top/level/ports/parameters/clocks/visible_tests/hidden_tests`、`formal_tasks{name,mode,depth}`、`visible_suites`、`hidden_suite_present`、`scene_matrix_present` | `spec_path`、`golden_rtl`、`reference_model`、`visible_test`、`profile_digest`、`additional_suites` 路径 |
| `/v2/runs`（列表） | 摘要 + `environment`（白名单） | 同上全部位置类信息 |
| `/v2/runs/{id}`（详情） | 摘要 + `errors/history`（脱敏）+ `artifacts`（摘要 `name/version/filename/size_bytes/media_type/kind`）+ `report`（去 `dependency_manifest`/`request`/`environment`/`spec_path`，ArtifactRef 降级为摘要） | 位置、DSN、桶名、Docker 版本 |
| `/v2/runs/{id}/report` | 原始报告正文 | **契约例外**：含 `sha256:` 内容摘要与 ArtifactRef 原件，前端证据链与复核用 |
| `/v2/runs/{id}/artifacts`、下载头 | 完整 `ArtifactView`（含 `uri`/`checksum`）、`ETag`/`X-Artifact-Checksum` | **契约例外**：这是字节契约，不是浏览视图 |
| SSE `/v2/runs/{id}/events` | 写入即脱敏 + 输出前再脱敏 | 位置、DSN、暂存路径、凭据键 |

## 4. 合并时的迁移顺序（建议）

1. 新表/新列先加：`environment_json`、`scope_key` 等企业列，全部可空。
2. 双写：v2 写入路径先写旧列与新列；v3 调度在批准资源时写 `approved_*` 与同一份 `environment`。
3. 回填：按 `platform_legacy_runs` 把存量 run 补 `scope_key`；`environment_json` **不回填**。
4. 切换读取：`public_view` 先切新列；旧列保留只读一段时间。
5. 回退：停写新列即可，旧列仍在；不执行 down 破坏性 DDL。

## 5. 阶段 5 已落地的相关改动

| 改动 | 文件 |
|---|---|
| 公开映射层 | `app/security/public_view.py` |
| 脱敏三层（位置/值/文本） | `app/security/redaction.py` |
| 错误公开投影 | `app/errors.py::ChipDesignError.public_dict()` |
| 运行环境采集 | `app/api/v2/runner.py::_environment/_apply_budget` |
| 环境列与迁移 | `app/persistence/platform_db.py::PLATFORM_RUN_ENVIRONMENT_DDL` |
| 资源档位 | `app/runtime/resources.py`（`small/medium/large` + `CDA_MAX_*` + 硬上限） |
| 系统临时工作区 | `app/runtime/workspace.py`（`CDA_WORK_DIR`、`CDA_WORK_RETAIN_HOURS=24`、`auto_clean`） |
| SSE/日志/预览脱敏 | `app/events/store.py`、`app/observability/logging.py`、`app/api/v3/execution.py` |
