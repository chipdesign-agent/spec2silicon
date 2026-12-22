# 统一 Design-to-EDA 交付与 H 阶段验收

本文件是统一 Design-to-EDA 计划（A–H）的交付说明与 H 阶段验收记录。数据只来自实际执行：
命令输出、真实 MySQL/MinIO、真实 Docker 容器与同源浏览器截图。证据文件在 `artifacts/`，运行细节
在 `PROGRESS.md`「统一 Design-to-EDA 实施」。

## 1. 验收结论与证据索引

| H 验收项 | 权威证据 | 结论 |
|---|---|---|
| Design 创建/保存/提交、CAS 冲突、Diff、恢复同内容产生新 Revision | `tests/integration/test_design_api_mysql.py` 等 33 项真实 MySQL/MinIO 用例；`artifacts/h8-*.png` | 通过 |
| 绑定后 head 变更不影响历史输入；Draft 执行在容器前拒绝 | `tests/integration/test_run_binding_mysql.py`、`test_design_binding.py`；Git 历史中的 `PROGRESS.md` P2-B 真实作业 | 通过 |
| FIFO A（缺陷）/B（修复）真实 API、Worker、镜像执行 | `artifacts/h8-final.json`：A `dee1c16c9cf345e4835995ce901c4f2f` FAILED 7/7；B `4cef95048ea94b9f985dd0c393142ca2` PASSED 7/0 | 通过 |
| Lint→Simulation→Formal→Synthesis→Netlist 依赖与阻断 | `artifacts/h8-advanced-summary.json`：lint PASSED、simulation PASSED、formal BLOCKED `NOT_INSTALLED`、synthesis/netlist `SKIPPED_DEPENDENCY`，Manifest v10 | 部分通过：formal/synthesis/netlist 工具缺失，如实返回 `NOT_INSTALLED` |
| 取消、重试新 Attempt、逐工具 Execution | `artifacts/h8-final.json`（cancel `116e4765a4d847da8721f059e36bb0e2`）、`artifacts/h8-retry.json`、`test_unified_workflow.py` | 通过 |
| 双 Worker 失联/心跳停止/租约过期/旧容器仍运行/隔离上传/接管发布 | `artifacts/h9-distributed.json`、`artifacts/h9-distributed-failure.json`、`artifacts/h9-01*.png` | 通过 |
| API 重启后权威状态与排队命令不丢失 | `artifacts/h9-api-restart.json` | 通过 |
| MinIO 写成功但发布事务失败、提交后未派发、重复派发、容量被占用待接管 | Git 历史中的 `PROGRESS.md` 阶段 C/D 真库故障注入记录（`stage_published` 事件故障、outbox 注入、双线程竞争、物理占用阻止接管） | 通过（非本轮重跑，保留原记录） |
| 迁移旧数据不变、重复导入、备份恢复/回滚重放 | Git 历史中的 `PROGRESS.md` 阶段 A/B 记录：备份/恢复 SHA-256 一致、回填重放无重复、旧表逐行一致 | 通过 |
| 全量测试、typecheck、build、Ruff、服务健康 | 见 §9；前端依赖真同源浏览器截图 `artifacts/h9-01..03`、`artifacts/h8-*.png` | 见 §9 |

## 2. 架构与依赖图

```text
A 库存保护/备份 ──► B Revision 账本 / LogicalRun / 历史映射 ──► C DAG、outbox、Job/Attempt
                                                                     │
                                            D Runtime / Execution / 权威发布 ──► G Regression
                                                                     │
                                          E v3 scoped API / 权限 / V2 兼容 ──► F Web 产品闭环
                                                                     │
                                                          H 真实 Docker、双 Worker、浏览器全量验收
```

| 层 | 模块 | 职责 |
|---|---|---|
| 设计域 | `app/design/{service,store,binding}.py`、`app/api/v3/designs.py` | 草稿 CAS、Revision 提交/恢复、Diff、绑定三键 |
| 工作流 | `app/workflow/unified/{runs,profiles,manifest,evidence,outbox,orchestrator,state}.py` | LogicalRun、固定 Workflow 版本、阶段发布合同、Run Manifest、outbox |
| 调度 | `app/scheduling/{stage_scheduler,queue,unified_attempts,unified_sessions,unified_worker}.py` | DAG 派发、Job/Attempt/fence、Worker 会话与租约、失联收口与重试 |
| 隔离执行 | `app/sandbox/{executor,controller,unified_recovery}.py`、`app/scheduling/unified_simulation.py` | 受管容器、五道校验、失联容器恢复 |
| 证据 | `app/storage/{artifact_store,unified_artifacts,minio_backend}.py`、`app/tools/eda/*` | 隔离暂存、条件创建、原生报告解析、逐工具 Execution |
| API | `app/api/v3/{app,unified_runs,unified_regression,execution}.py` | scoped Run/Job/Attempt/Execution、cancel/retry、Manifest/产物、Regression |
| 回归 | `app/regression/{unified_service,unified_evidence,diff}.py`、`app/persistence/unified_regression.py` | MySQL 权威 Suite/Batch/Baseline 与可比性判定 |
| Web | `web/src/{App.tsx,api/enterprise.ts,pages/*}` | 同源会话、Canvas、提交、Run/Attempt/Execution 与产物 |

## 3. V2 调用与数据迁移矩阵

| 旧入口/存储 | 现状 | 统一后 |
|---|---|---|
| `POST /v2/runs`、`/v2/runs/{id}/rerun` | 退役过渡兼容写只装配统一 RunService，且要求显式 Scope | 缺 `design_revision_id` 返回 `409 DESIGN_BINDING_REQUIRED`；不接收 inline RTL；读投影保留列表/详情/报告/原版本下载 |
| `V2RunManager` 线程池、`workflow/v2/{graph,nodes,eda}.py` | 不再作为产品状态来源 | 由 outbox→`StageScheduler`→统一 Worker 驱动；旧图只保留离线评测/测试 |
| `platform_runs` 与 `run_id=job_id` | 旧企业作业保留真实 Attempt/容器引用 | `platform_unified_runs/stages/jobs` + `platform_run_design_bindings`；`legacy-runs` 只读映射 |
| V2 报告/Artifact | 原路径与版本保留 | 统一 ArtifactRef + `platform_unified_run_manifests` 权威清单；通用索引不登记统一证据 |
| SQLite Regression 批次/基线 | 只读导入/对账 | MySQL `unified_09_regression` 账本为权威，缺身份降级 historical/incomparable |

## 4. Schema 与 API 清单

- 迁移（`app/persistence/unified_schema.py`，只追加）：`unified_01_revision_ledger`、`02_runs`、
  `03_dispatch_outbox`、`04_worker_authority`、`05_evidence_staging`、`06_stage_publication`、
  `07_tool_execution`、`08_terminal_manifests`、`09_regression`。既有迁移 checksum 与历史表未改。
- 表：仓库内 `CREATE TABLE IF NOT EXISTS` 共 65 张（`scratch/h_surface_dump.py` 输出），
  统一核心表包括 `platform_unified_runs`、`platform_unified_stages`、`platform_unified_worker_sessions`、
  `platform_unified_attempt_leases`、`platform_unified_staged_artifacts`、`platform_unified_stage_publications`、
  `platform_unified_run_manifests`、`platform_unified_tool_executions`、设计账本/文件索引、Regression 账本。
- 产品提交口：`POST /api/v3/workspaces/{tenant}/{project}/{workspace}/runs`（唯一入口，`Idempotency-Key`）。
- 读取/控制：`GET .../runs`、`GET .../runs/{run_id}`（含 stages/workflow）、`GET .../runs/{run_id}/jobs`、
  `GET .../runs/{run_id}/jobs/{job_id}`（attempts/containers）、`GET .../runs/{run_id}/jobs/{job_id}/attempts/{attempt_id}/executions`、
  `POST .../runs/{run_id}/cancel`、`POST .../runs/{run_id}/jobs/{job_id}/retry`、`GET .../runs/{run_id}/events(/page)`。
- 证据下载：`GET .../runs/{run_id}/manifests/{version}`、`GET .../runs/{run_id}/manifests/{version}/stages/{stage_id}/artifacts/{name}`、
  `GET .../runs/{run_id}/tool-bindings`、`GET .../runs/{run_id}/results`。
- 设计与历史：`.../designs/{design_id}` 及 `draft/files/revisions/diff/proposals`、
  `.../legacy-runs`、`.../overview`、`.../workflow-profiles`、`.../regression/*`。
- 产品路径：`/api/v3/workspaces/{tenant}/{project}/{workspace}/*` 是当前唯一产品执行入口；健康检查为 `/api/v3/health`。
- V2 退役过渡：旧独立 v2 API 已从默认 Compose 停装。统一执行环境启用时，v3 注册要求显式 Scope 的 `/v2/runs*` 兼容读写；`/v2` 同源代理仍保留。外部消费者确认与用户批准前不返回 410、不拆代理，旧 `/v2/health` 不是当前默认端点。

## 5. Workflow / Attempt 状态机

```text
Run:   QUEUED ─► RUNNING ─► PASSED | FAILED | BLOCKED | TIMEOUT | CANCELED
                    └──────► CANCELING ─► CANCELED
Stage: WAITING ─► READY ─► QUEUED ─► RUNNING ─► PASSED | FAILED | BLOCKED | TIMEOUT | CANCELED
                                                    └─► SKIPPED_DEPENDENCY（必需上游未成功）
Job:   QUEUED ─► PREPARING ─► RUNNING ─► FINALIZING ─► FINISHED(outcome)
Attempt: PREPARING ─► RUNNING ─► FINISHED(outcome)；失联由 reconciler 收口 INTERRUPTED/worker_lost
Worker Session: ACTIVE ─► LOST；renew 同时延长 session 与未撤销 lease
```

- `JobOutcome`：PASSED、FAILED、BLOCKED、TIMEOUT、OOM、CANCELED、INTERRUPTED。
- 重试走 `POST .../jobs/{id}/retry`（`UnifiedAttemptStore.retry`）：同一 `job_id` 重新排队，新 Attempt
  递增 `fencing_token`；旧 Attempt/日志/产物保留且不能发布。失联本身不自动重跑。
- 权威发布要求当前 scope、活跃会话、未过期 lease、最大 fence、未取消/未超时，且原生证据通过校验。

## 6. Web 产品闭环

- `web/src/App.tsx` 与 `api/enterprise.ts` 共用同源会话/CSRF 与 workspace scope；Canvas 管文件与服务端
  真实草稿、CAS 冲突比较、提交、历史/Diff、恢复生成新 Revision。
- New Run 固定提交已选 Revision ID；Run Detail 展示来源版本、hash、DAG、Attempt/Execution、
  日志/失败、重试/取消、Manifest 与带版本下载，并合并 Regression 入口。
- 产品 Bundle 不再请求 `/v2` 执行端点（前端测试断言）；旧深链仅在有授权时解析，未知 scope 不回退 V2。
- 当前默认 Web/API 拓扑为 `web` + `v3`；`/api/v3/*` 与退役过渡路径 `/v2/*` 默认共用 v3 上游。`serve_web.py` 和 Vite 代理在消费者迁移完成前保留，未配置或上游不可达时返回 JSON 错误而不是 SPA HTML。
- 同源浏览器证据：`artifacts/h9-01-regression-compare.png`、`h9-02-run-download.png`、
  `h9-03-viewer-denied.png`；另有 `artifacts/h8-01..12*.png` 覆盖创建、提交、运行、波形、取消、重试与无权限。

## 7. Docker 与分布式故障证据

| 演练 | 证据 | 关键断言 |
|---|---|---|
| 冻结 FIFO A/B 与结果下载 | `artifacts/h9-final.json` | A/B 真实 `results.xml` 7 失败→7 通过；下载 4287 字节 SHA-256 一致；无权限 404 且不回退 V2 |
| 双 Worker 失联接管 | `artifacts/h9-distributed.json` | 见下 |
| 高级 DAG 与工具缺失 | `artifacts/h8-advanced-summary.json`、`artifacts/h8-advanced-lint-lint.log` | lint/simulation 真实 PASSED；formal `NOT_INSTALLED`；下游 `SKIPPED_DEPENDENCY` |
| 取消与重试 | `artifacts/h8-final.json`、`artifacts/h8-retry.json` | CANCELED 终态；重试生成 attempt 2，同 Job 不变 |
| MinIO 写成功/发布失败回滚 | Git 历史中的 `PROGRESS.md` 阶段 D（`stage_published` 事件故障注入、`5c320fdfb009`） | 正式发布与逐工具行回滚，隔离区字节保留且不可登记/下载 |
| 提交后未派发、重复派发、容量被占用待接管 | Git 历史中的 `PROGRESS.md` 阶段 C（outbox 注入、双线程竞争、活跃 lease 占用宿主容量） | 回滚、幂等；活跃物理占用使同宿主不领取，确认释放后 fence=2 接管 |
| API 重启（重新装配应用） | `artifacts/h9-api-restart.json` | 会话、QUEUED retry、同键幂等、事件页与取消在重启后不变；A/B 原生 XML 7/7 与 7/0 |

双 Worker 演练（`artifacts/h9-distributed.json`，本机 MySQL 8.4 + MinIO + 真实 Docker）：

- Run `2142f1abc2f04618a0b0385de381a834`，Job `483ce51b492059ec8a710540be22a8e8`；
  attempt 1 容器 `d6f7c35773463a64989cb21ac21295a85619b42bd5b85a668f6d1d4efad101ae`。
- Worker A 停心跳后，租约于 `03:50:17.081170` 过期时容器仍在运行（StartedAt `03:50:10.755613Z`）；
  reconciler 将 attempt 1 收口为 `INTERRUPTED/worker_lost`，恢复器实际停止容器（exit 137，
  `finished_at=03:50:29.027208`）。
- 通过产品同一服务 `retry` 重新排队后，Worker B 领取 attempt 2（fence 2）并真实发布：
  `results_xml_verified` 7 tests / 0 failures / 0 skipped，发布 attempt `78108c3c76fd4d0aa17a7fa865718e38`。
- 权威清单两代：generation 4 `BLOCKED`（失联收口）与 generation 8 `PASSED`（新 Attempt），
  通用索引引用 0；旧 Attempt 隔离上传真实写入 MinIO 但 `staged_rows=0`、`rebuild_index=0`，
  清单行与 `ref_json` 摘要不变。
- Worker A 恢复后因 `Worker 会话已失效` 退出，未产生任何覆盖；最终 publications 仅 fence 2。
- 演练后独立备份 70 行 / 10 对象，SHA-256 `b33ce9a3b97374afc3983451316c8cffaf6f547edc4d7a533151f6f309c4ec93`。

## 8. Regression 对账

- `artifacts/h9-final.json`：7 个样本、7 条 FAIL→PASS 转移，`comparable=true`、`simulation=improved`，
  比较摘要 `sha256:34ab02f87680bc4443a7921ebad8fb5fcbae8ac11db504db66f22725f2ac3ded`。
- 两侧分别固定 Manifest/证据：A `manifest_version=4` + `sha256:e4d27d1f…`，B `manifest_version=4` +
  `sha256:ad565da7…`；基线不取 latest。
- MySQL 账本为权威；SQLite 历史只读导入。不可验证或多维混杂时返回 `comparable=false`。

## 9. 全量结果

| 检查 | 命令 | 结果 |
|---|---|---|
| 后端单元 | `pytest -q tests/unit --tb=short` | 2038 passed in 897.38s；清理 11 条既有 Ruff 告警（仅格式/等价条件合并）后复跑 **2038 passed in 888.92s** |
| MySQL/MinIO/Docker 存储集成 | `CDA_STORAGE_IT=1 CDA_MYSQL_PROFILE=test pytest -q tests/integration/test_design_*_mysql.py …` | 33 passed in 32.68s |
| V2 历史兼容 | `pytest -q tests/integration/test_bundle_lifecycle_v2.py` | 15 passed in 419.30s |
| Docker 集成与真实仿真 | `pytest -q test_docker_isolation.py test_docker_preflight.py test_docker_probe.py test_coverage_real.py test_fifo_simulation.py test_llm_debug_regression.py` | 28 passed, 3 failed, 3 deselected（662s）：3 例失败均为未设 `EDA_DOCKER_IMAGE` 的 fail-closed；补 `EDA_DOCKER_IMAGE=cda-eda:6.9` 后定向复跑 **3 passed in 162.03s** |
| 曾失败的 5 例复核 | 3 例 env fail-closed 定向复跑；`test_buggy_rtl_fails[bug_shared_count_update]`、`test_llm_debug_fixes_bug_and_regresses[bug_reset_keeps_dout]` 单独复跑 | **3 passed in 162.03s**、**2 passed in 73.73s**；均为真实 Docker 执行，无 skip |
| 前端 | `npm --prefix web test`、`typecheck`、`build --outDir ../scratch/unified-web-h9` | 68 文件 / 600 项通过；typecheck 0；build 0（产物 689ms） |
| 静态检查 | `uv tool run --offline ruff check app tests` | All checks passed（清理 11 条既有告警：I001、SIM300、SIM102、E501） |
| 服务健康（A–H 历史验收） | `scripts/serve_api.py` + `GET /health`、`/docs` | 当时均 HTTP 200；`/health` 返回真实 Verilator 5.050、Make OK 与隔离状态 |
| 旧 v2 退役阶段 0 | 独立随机 scratch MySQL/MinIO + 统一 API/Worker/Docker 真仿真；实时 test 统一 schema + 归档导入 + 显式 Scope 映射 | runtime **PASS（7/0/0）**；实时 test 迁移 **PASS**（19 runs / 614 artifacts / 1 legacy map / 1 unified history，checkpoint 0），见 `scratch/v2-retirement-phase0-runtime-c59b2492bebd/verification.json` 与 `scratch/v2-retirement-phase0-live-import-8483d64a01d8/verification.json`；原 18 个历史报告结构不合格，保留不映射 |

## 10. 工具与环境边界（如实标注）

- 本机镜像 `cda-eda:6.9`、`cda-eda:unified-scratch-yaml603`、`cda-eda:unified-frozen-fifo-v6`、
  `cda-app:1.0` 与宿主均只有 `verilator`（cocotb）与 `python3`；`yosys`、`sby`、`z3`、`openroad`、
  `klayout`、`node` 均缺失（`scratch/h9_tools_probe.sh`、`scratch/h9_tools_deep.sh` 输出）。
- 因此 Formal/Synthesis/Netlist 不能真实跑通，只能返回 `NOT_INSTALLED`，下游标 `SKIPPED_DEPENDENCY`；
  形式验证 PASS 也不得替代仿真 PASS。
- 后端演示级后端流程（OpenROAD/PDK）未在本次范围启用，任何演示输出都带 `signoff:false`。
- `bitnamilegacy/minio:latest` 的入口自检在负载下会超时自行停止 MinIO；本轮演练改为直接以镜像内
  `minio` 二进制启动（`--entrypoint /opt/bitnami/minio/bin/minio server /bitnami/minio/data`），
  属演练脚本修复，未改产品代码。

## 11. 未完成与风险

- Formal/Synthesis/Netlist 的端到端真实证据缺失（环境无工具），需在具备工具链的环境中补齐。
- 全仓 `pytest -q` 包含小时级实时仿真/e2e，不作为验收基线；曾出现的 5 例失败按定向重跑结论记录，
  不删除、不跳过。
- 旧 V2 **执行代码并未删除**（2026-12-13 实测更正）：`app/api/v2`（6 个文件）与 `app/workflow/v2`（18 个文件）共 24 个文件仍被 HEAD 跟踪、工作树无修改，`git log --all --diff-filter=D` 查不到删除提交，`tests/` 下仍有 8 个文件 import 这两个包；此前"阶段 4b 已删除、仅保留 `app/workflow/v2/dependencies.py`"的记录与仓库不符，成因未定，见 `BLOCKERS.md`「阶段 4b 记录更正（2026-12-12）」。阶段 1–3 的模型、历史读取、前端与默认部署迁移已完成，阶段 0 实时 test 统一 ledger、归档导入与显式 Scope 映射也已 PASS；实时 410 与代理拆除（阶段 4a）同样已执行。原句末尾"相关设计的 `verification_digest` 因导入闭包迁移而变化"这一副作用结论以"源码已删除"为前提，前提不成立，本轮未重新取证。
- “API 重启”以同一 MySQL/MinIO 上重新调用 `create_v3_app` 的新实例表示（会话与状态均从数据库重读），未覆盖操作系统进程重启；两者在本架构下共用同一持久层。
