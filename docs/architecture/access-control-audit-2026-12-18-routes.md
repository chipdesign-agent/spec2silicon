# ChipDesign 访问控制审计附录 · HTTP 路由清单

[返回审计报告](./access-control-audit-2026-12-18.md) · 2026-12-18 · 工作树基线 `fbaffea`

静态读取 `app/api/v3/*.py` 的 FastAPI 路由装饰器，包含兼容入口、受配置开关控制的分支和 IDE 协商路由。共 37 个有声明的源文件，286 处声明，按方法和路径字符串去重后为 275 组。11 组路径同时有旧版与 IDE 处理函数，请分别测试。此表不表示某次部署的实际挂载情况。

- 依赖列摘录处理函数中的 `Depends`，省略 `get_context`。`require_csrf` 先取身份，仅 Cookie 会话校验 CSRF。`visible_scope` 等二级依赖需要继续看其定义。
- 动作列只列函数内直接引用的 `Action` 枚举值。横线表示没有直接引用，不能据此判断放行或拒绝。服务层、身份控制、委托复核和查询过滤见主报告。
- 行号链接指向路由装饰器。`W` 表示 `/api/v3/workspaces/{tenant}/{project}/{workspace}`。静态路径由源码常量、字符串拼接与格式化表达式展开。

## app.py · 15

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [736](../../app/api/v3/app.py#L736) | GET | `/api/v3/health` | `health` | — | — |
| [755](../../app/api/v3/app.py#L755) | GET | `/api/v3/spaces` | `list_spaces` | `get_identity` | — |
| [763](../../app/api/v3/app.py#L763) | POST | `/api/v3/projects` | `create_project` | `require_csrf` | CREATE_PROJECT |
| [782](../../app/api/v3/app.py#L782) | POST | `/api/v3/workspaces` | `create_workspace` | `require_csrf` | CREATE_WORKSPACE, MANAGE_MEMBERS |
| [821](../../app/api/v3/app.py#L821) | POST | `/api/v3/workspaces/visibility` | `set_visibility` | `require_csrf` | PUBLISH_WORKSPACE |
| [846](../../app/api/v3/app.py#L846) | POST | `/api/v3/memberships` | `grant_membership` | `require_csrf` | — |
| [869](../../app/api/v3/app.py#L869) | DELETE | `/api/v3/memberships` | `revoke_membership` | `require_csrf` | — |
| [896](../../app/api/v3/app.py#L896) | GET | `W/members` | `list_members` | `get_identity` | READ |
| [922](../../app/api/v3/app.py#L922) | POST | `/api/v3/service-tokens` | `issue_service_token` | `require_csrf` | CREATE_RUN |
| [963](../../app/api/v3/app.py#L963) | DELETE | `/api/v3/service-tokens/{token_id}` | `revoke_service_token` | `require_csrf` | CREATE_RUN |
| [989](../../app/api/v3/app.py#L989) | GET | `/api/v3/audit/{tenant}` | `read_audit` | `get_identity` | READ_AUDIT |
| [1011](../../app/api/v3/app.py#L1011) | POST | `/api/v3/legacy-runs/mappings` | `map_legacy_run` | `require_csrf` | MANAGE_ASSETS |
| [1039](../../app/api/v3/app.py#L1039) | GET | `W/legacy-runs` | `list_legacy_runs` | `get_identity` | READ |
| [1077](../../app/api/v3/app.py#L1077) | GET | `W/runs/{base_run_id}/artifacts` | `list_scoped_artifacts` | `get_identity` | READ |
| [1108](../../app/api/v3/app.py#L1108) | GET | `W/runs/{base_run_id}/artifacts/{name}` | `download_scoped_artifact` | `get_identity` | DOWNLOAD_ARTIFACT |

## auth.py · 9

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [71](../../app/api/v3/auth.py#L71) | GET | `/api/v3/auth/methods` | `methods` | — | — |
| [82](../../app/api/v3/auth.py#L82) | GET | `/api/v3/auth/login` | `login` | — | — |
| [97](../../app/api/v3/auth.py#L97) | GET | `/api/v3/auth/callback` | `callback` | — | — |
| [132](../../app/api/v3/auth.py#L132) | POST | `/api/v3/auth/logout` | `logout` | `require_csrf` | — |
| [143](../../app/api/v3/auth.py#L143) | GET | `/api/v3/auth/session` | `session` | `get_identity` | — |
| [154](../../app/api/v3/auth.py#L154) | POST | `/api/v3/auth/password` | `password` | `require_csrf` | — |
| [161](../../app/api/v3/auth.py#L161) | POST | `/api/v3/auth/reauthenticate` | `reauthenticate` | `require_csrf` | — |
| [168](../../app/api/v3/auth.py#L168) | POST | `/api/v3/auth/reauthenticate/oidc` | `oidc_reauthentication` | `require_csrf` | — |
| [178](../../app/api/v3/auth.py#L178) | POST | `/api/v3/auth/recovery/login` | `recovery` | — | — |

## canvas.py · 8

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [85](../../app/api/v3/canvas.py#L85) | POST | `W/canvas/advice` | `canvas_advice` | `require_csrf` | REFINE_RTL |
| [109](../../app/api/v3/canvas.py#L109) | GET | `W/runs/{base_run_id}/canvas` | `get_canvas` | `get_identity` | READ |
| [127](../../app/api/v3/canvas.py#L127) | POST | `W/runs/{base_run_id}/canvas/proposals` | `create_proposal` | `require_csrf` | REFINE_RTL |
| [194](../../app/api/v3/canvas.py#L194) | GET | `W/runs/{base_run_id}/canvas/proposals` | `list_proposals` | `get_identity` | READ |
| [212](../../app/api/v3/canvas.py#L212) | GET | `W/runs/{base_run_id}/canvas/proposals/{proposal_id}` | `get_proposal` | `get_identity` | READ |
| [236](../../app/api/v3/canvas.py#L236) | POST | `W/runs/{base_run_id}/canvas/proposals/{proposal_id}/confirm` | `confirm_proposal` | `require_csrf` | REFINE_RTL |
| [318](../../app/api/v3/canvas.py#L318) | POST | `W/runs/{base_run_id}/canvas/rerun-plan` | `plan_rerun_from_node` | `require_csrf` | RERUN_FROM_NODE |
| [355](../../app/api/v3/canvas.py#L355) | POST | `W/runs/{base_run_id}/canvas/fallback` | `fallback_to_old_bundle` | `require_csrf` | RERUN_FROM_NODE |

## compat_v2.py · 9

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [99](../../app/api/v3/compat_v2.py#L99) | POST | `/v2/runs` | `create` | `require_csrf` | CREATE_RUN |
| [128](../../app/api/v3/compat_v2.py#L128) | POST | `/v2/runs/{run_id}/rerun` | `rerun` | `require_csrf` | CREATE_RUN |
| [190](../../app/api/v3/compat_v2.py#L190) | GET | `/v2/runs` | `list_runs` | `visible_scope` | — |
| [208](../../app/api/v3/compat_v2.py#L208) | GET | `/v2/runs/stats` | `stats` | `visible_scope` | — |
| [224](../../app/api/v3/compat_v2.py#L224) | GET | `/v2/runs/{run_id}` | `detail` | `visible_run` | — |
| [231](../../app/api/v3/compat_v2.py#L231) | GET | `/v2/runs/{run_id}/report` | `report` | `visible_run` | — |
| [244](../../app/api/v3/compat_v2.py#L244) | GET | `/v2/runs/{run_id}/artifacts` | `artifacts` | `visible_run` | — |
| [249](../../app/api/v3/compat_v2.py#L249) | GET | `/v2/runs/{run_id}/artifacts/{name}` | `download` | `downloadable_scope` · `visible_run` | — |
| [263](../../app/api/v3/compat_v2.py#L263) | GET | `/v2/runs/{run_id}/export` | `export` | `downloadable_scope` · `visible_run` | — |

## design_index.py · 3

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [93](../../app/api/v3/design_index.py#L93) | GET | `W/designs/{design_id}/files` | `list_design_files` | `get_identity` | READ |
| [122](../../app/api/v3/design_index.py#L122) | POST | `W/designs/{design_id}/files/rebuild` | `rebuild_design_index` | `require_csrf` | REFINE_RTL |
| [145](../../app/api/v3/design_index.py#L145) | GET | `W/designs/{design_id}/proposals` | `list_design_proposals` | `get_identity` | READ |

## designs.py · 12

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [98](../../app/api/v3/designs.py#L98) | GET | `W/designs` | `list_designs` | `get_identity` | VIEW_DESIGN |
| [117](../../app/api/v3/designs.py#L117) | POST | `W/designs` | `create_design` | `require_csrf` | EDIT_DESIGN |
| [148](../../app/api/v3/designs.py#L148) | GET | `W/designs/{design_id}` | `get_design` | `get_identity` | VIEW_DESIGN |
| [166](../../app/api/v3/designs.py#L166) | GET | `W/designs/{design_id}/draft` | `get_draft` | `get_identity` | VIEW_DESIGN |
| [185](../../app/api/v3/designs.py#L185) | PUT | `W/designs/{design_id}/draft` | `put_draft` | `require_csrf` | EDIT_DESIGN |
| [216](../../app/api/v3/designs.py#L216) | POST | `W/designs/{design_id}/revisions` | `commit_revision` | `require_csrf` | COMMIT_DESIGN_REVISION |
| [257](../../app/api/v3/designs.py#L257) | GET | `W/designs/{design_id}/revisions` | `list_revisions` | `get_identity` | VIEW_DESIGN |
| [282](../../app/api/v3/designs.py#L282) | GET | `W/designs/{design_id}/revisions/{revision_id}` | `get_revision` | `get_identity` | VIEW_DESIGN |
| [305](../../app/api/v3/designs.py#L305) | POST | `W/designs/{design_id}/revisions/{revision_id}/restore` | `restore_revision` | `require_csrf` | EDIT_DESIGN |
| [339](../../app/api/v3/designs.py#L339) | POST | `W/designs/{design_id}/generate` | `generate_candidate` | `require_csrf` | EDIT_DESIGN |
| [375](../../app/api/v3/designs.py#L375) | POST | `W/designs/{design_id}/diagram-sketch` | `generate_diagram_candidate` | `require_csrf` | EDIT_DESIGN |
| [407](../../app/api/v3/designs.py#L407) | POST | `W/designs/{design_id}/revisions/{revision_id}/restore-commit` | `restore_commit` | `require_csrf` | COMMIT_DESIGN_REVISION |

## diffs.py · 2

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [77](../../app/api/v3/diffs.py#L77) | GET | `W/designs/{design_id}/revisions/{base_revision_id}/diff/{compare_revision_id}` | `revision_diff` | `get_identity` | READ |
| [107](../../app/api/v3/diffs.py#L107) | GET | `W/regression/diff` | `regression_diff` | `get_identity` | READ |

## execution.py · 9

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [109](../../app/api/v3/execution.py#L109) | POST | `W/jobs` | `submit_job` | `require_csrf` | CREATE_RUN |
| [193](../../app/api/v3/execution.py#L193) | GET | `W/jobs` | `list_jobs` | `get_identity` | READ |
| [211](../../app/api/v3/execution.py#L211) | GET | `W/jobs/{job_id}` | `get_job` | `get_identity` | READ |
| [229](../../app/api/v3/execution.py#L229) | POST | `W/jobs/{job_id}/cancel` | `cancel_job` | `require_csrf` | CANCEL_RUN |
| [257](../../app/api/v3/execution.py#L257) | GET | `W/jobs/{job_id}/executions` | `list_executions` | `get_identity` | READ |
| [281](../../app/api/v3/execution.py#L281) | GET | `W/runs/{run_id}/events` | `stream_events` | `get_identity` | READ, VIEW_EXECUTION |
| [356](../../app/api/v3/execution.py#L356) | GET | `W/runs/{run_id}/events/page` | `page_events` | `get_identity` | READ, VIEW_EXECUTION |
| [385](../../app/api/v3/execution.py#L385) | GET | `W/executions/{execution_id}/metrics` | `execution_metrics` | `get_identity` | READ |
| [413](../../app/api/v3/execution.py#L413) | GET | `W/executions/{execution_id}/logs` | `execution_logs` | `get_identity` | READ |

## http_cli_runner.py · 1

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [32](../../app/api/v3/http_cli_runner.py#L32) | POST | `/api/v3/internal/eda/http-cli-bridge` | `http_cli_bridge` | — | — |

## ide_designs.py · 28

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [225](../../app/api/v3/ide_designs.py#L225) | GET | `W/designs` | `list_designs` | `get_identity` | VIEW_DESIGN |
| [265](../../app/api/v3/ide_designs.py#L265) | GET | `W/design-templates` | `list_design_templates` | `get_identity` | VIEW_DESIGN |
| [274](../../app/api/v3/ide_designs.py#L274) | POST | `W/designs` | `create_design` | `require_csrf` | EDIT_DESIGN |
| [288](../../app/api/v3/ide_designs.py#L288) | GET | `W/designs/{design_id}` | `get_design` | `get_identity` | VIEW_DESIGN |
| [296](../../app/api/v3/ide_designs.py#L296) | PATCH | `W/designs/{design_id}` | `patch_design` | `require_csrf` | EDIT_DESIGN |
| [318](../../app/api/v3/ide_designs.py#L318) | GET | `W/designs/{design_id}/draft` | `get_source` | `get_identity` | VIEW_DESIGN |
| [327](../../app/api/v3/ide_designs.py#L327) | PUT | `W/designs/{design_id}/draft` | `put_source` | `require_csrf` | EDIT_DESIGN |
| [339](../../app/api/v3/ide_designs.py#L339) | GET | `W/designs/{design_id}/structure/draft` | `get_structure` | `get_identity` | VIEW_DESIGN |
| [348](../../app/api/v3/ide_designs.py#L348) | PUT | `W/designs/{design_id}/structure/draft` | `put_structure` | `require_csrf` | EDIT_DESIGN |
| [360](../../app/api/v3/ide_designs.py#L360) | POST | `W/designs/{design_id}/revisions` | `commit` | `require_csrf` | COMMIT_DESIGN_REVISION |
| [387](../../app/api/v3/ide_designs.py#L387) | GET | `W/designs/{design_id}/revisions` | `list_revisions` | `get_identity` | VIEW_DESIGN |
| [421](../../app/api/v3/ide_designs.py#L421) | GET | `W/designs/{design_id}/revisions/{revision_id}` | `get_revision` | `get_identity` | VIEW_DESIGN |
| [428](../../app/api/v3/ide_designs.py#L428) | GET | `W/designs/{design_id}/revisions/{base_revision_id}/diff/{compare_revision_id}` | `revision_diff` | `get_identity` | VIEW_DESIGN |
| [448](../../app/api/v3/ide_designs.py#L448) | POST | `W/designs/{design_id}/revisions/{revision_id}/restore-preview` | `restore_preview` | `require_csrf` | VIEW_DESIGN |
| [462](../../app/api/v3/ide_designs.py#L462) | POST | `W/designs/{design_id}/revisions/{revision_id}/restore` | `restore` | `require_csrf` | EDIT_DESIGN |
| [483](../../app/api/v3/ide_designs.py#L483) | GET | `W/designs/{design_id}/files/{logical_path:path}` | `get_file` | `get_identity` | VIEW_DESIGN |
| [505](../../app/api/v3/ide_designs.py#L505) | PUT | `W/designs/{design_id}/files/{logical_path:path}` | `put_file` | `require_csrf` | EDIT_DESIGN |
| [519](../../app/api/v3/ide_designs.py#L519) | PATCH | `W/designs/{design_id}/files/{logical_path:path}` | `rename_file` | `require_csrf` | EDIT_DESIGN |
| [530](../../app/api/v3/ide_designs.py#L530) | DELETE | `W/designs/{design_id}/files/{logical_path:path}` | `delete_file` | `require_csrf` | EDIT_DESIGN |
| [540](../../app/api/v3/ide_designs.py#L540) | GET | `W/designs/{design_id}/exports` | `export` | `get_identity` | VIEW_DESIGN |
| [563](../../app/api/v3/ide_designs.py#L563) | POST | `W/designs/{design_id}/imports` | `import_preview` | `require_csrf` | EDIT_DESIGN |
| [575](../../app/api/v3/ide_designs.py#L575) | GET | `W/designs/{design_id}/imports/{import_id}` | `get_import` | `get_identity` | VIEW_DESIGN |
| [583](../../app/api/v3/ide_designs.py#L583) | POST | `W/designs/{design_id}/imports/{import_id}/apply` | `apply_import` | `require_csrf` | EDIT_DESIGN |
| [616](../../app/api/v3/ide_designs.py#L616) | POST | `W/designs/{design_id}/structure/validate` | `validate_structure` | `get_identity` | VIEW_DESIGN |
| [631](../../app/api/v3/ide_designs.py#L631) | POST | `W/designs/{design_id}/generate` | `generate` | `require_csrf` | EDIT_DESIGN |
| [650](../../app/api/v3/ide_designs.py#L650) | GET | `W/designs/{design_id}/generations/{generation_id}` | `get_generation` | `get_identity` | VIEW_DESIGN |
| [659](../../app/api/v3/ide_designs.py#L659) | POST | `W/designs/{design_id}/generation-applications` | `apply_generation` | `require_csrf` | EDIT_DESIGN |
| [681](../../app/api/v3/ide_designs.py#L681) | POST | `W/designs/migrate-legacy` | `migrate_legacy` | `require_csrf` | MANAGE_ASSETS |

## ide_previews.py · 1

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [75](../../app/api/v3/ide_previews.py#L75) | POST | `W/designs/{design_id}/verification-previews` | `create_preview` | `get_identity` | — |

## ide_profiles.py · 10

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [196](../../app/api/v3/ide_profiles.py#L196) | GET | `W/simulator-profiles` | `list_profiles` | `get_identity` | READ |
| [236](../../app/api/v3/ide_profiles.py#L236) | GET | `W/simulator-catalogue` | `get_catalogue` | `get_identity` | READ |
| [249](../../app/api/v3/ide_profiles.py#L249) | POST | `W/simulator-profiles/preview` | `preview_profile` | `get_identity` | READ |
| [260](../../app/api/v3/ide_profiles.py#L260) | POST | `W/simulator-profiles` | `create_profile` | `require_csrf` | MANAGE_SIMULATOR_PROFILES |
| [300](../../app/api/v3/ide_profiles.py#L300) | GET | `W/simulator-profiles/{profile_id}` | `get_profile` | `get_identity` | READ |
| [309](../../app/api/v3/ide_profiles.py#L309) | PATCH | `W/simulator-profiles/{profile_id}` | `patch_profile` | `require_csrf` | MANAGE_SIMULATOR_PROFILES |
| [343](../../app/api/v3/ide_profiles.py#L343) | GET | `W/simulator-profiles/{profile_id}/versions` | `list_versions` | `get_identity` | READ |
| [377](../../app/api/v3/ide_profiles.py#L377) | POST | `W/simulator-profiles/{profile_id}/versions` | `add_version` | `require_csrf` | MANAGE_SIMULATOR_PROFILES |
| [401](../../app/api/v3/ide_profiles.py#L401) | PATCH | `W/simulator-profiles/{profile_id}/versions/{version}` | `set_version_status` | `require_csrf` | MANAGE_SIMULATOR_PROFILES |
| [420](../../app/api/v3/ide_profiles.py#L420) | POST | `W/simulator-profiles/{profile_id}/validate` | `validate_profile` | `get_identity` | READ |

## ide_projects.py · 3

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [47](../../app/api/v3/ide_projects.py#L47) | GET | `/api/v3/projects/{tenant}/{project}` | `get_project` | `get_identity` | READ |
| [55](../../app/api/v3/ide_projects.py#L55) | PATCH | `/api/v3/projects/{tenant}/{project}` | `patch_project` | `require_csrf` | EDIT_PROJECT |
| [66](../../app/api/v3/ide_projects.py#L66) | GET | `/api/v3/projects/{tenant}/{project}/activities` | `project_activities` | `get_identity` | READ |

## ide_providers.py · 9

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [255](../../app/api/v3/ide_providers.py#L255) | GET | `W/eda-providers` | `list_providers` | `get_identity` | READ |
| [278](../../app/api/v3/ide_providers.py#L278) | GET | `W/eda-providers/{provider_id}` | `get_provider` | `get_identity` | READ |
| [288](../../app/api/v3/ide_providers.py#L288) | GET | `W/eda-providers/{provider_id}/versions` | `list_versions` | `get_identity` | READ |
| [308](../../app/api/v3/ide_providers.py#L308) | POST | `W/eda-providers` | `register_provider` | `require_csrf` | MANAGE_REGISTRY |
| [332](../../app/api/v3/ide_providers.py#L332) | POST | `W/eda-providers/{provider_id}/connection-tests` | `start_connection_test` | `require_csrf` | MANAGE_REGISTRY |
| [386](../../app/api/v3/ide_providers.py#L386) | GET | `W/eda-providers/{provider_id}/connection-tests` | `list_connection_tests` | `get_identity` | READ |
| [408](../../app/api/v3/ide_providers.py#L408) | GET | `W/eda-providers/{provider_id}/connection-tests/{probe_id}` | `get_connection_test` | `get_identity` | READ |
| [426](../../app/api/v3/ide_providers.py#L426) | POST | `W/eda-providers/{provider_id}/approvals` | `approve_provider` | `require_csrf` | MANAGE_REGISTRY |
| [442](../../app/api/v3/ide_providers.py#L442) | POST | `W/eda-providers/{provider_id}/status` | `set_provider_status` | `require_csrf` | MANAGE_REGISTRY |

## ide_workflows.py · 12

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [229](../../app/api/v3/ide_workflows.py#L229) | GET | `W/tasks/{task_id}/workflow/draft` | `get_draft` | `get_identity` | VIEW_DESIGN |
| [238](../../app/api/v3/ide_workflows.py#L238) | PUT | `W/tasks/{task_id}/workflow/draft` | `put_draft` | `require_csrf` | MANAGE_VERIFICATION_TASK |
| [261](../../app/api/v3/ide_workflows.py#L261) | POST | `W/tasks/{task_id}/workflow/evolve` | `evolve` | `require_csrf` | MANAGE_VERIFICATION_TASK |
| [282](../../app/api/v3/ide_workflows.py#L282) | POST | `W/tasks/{task_id}/workflow/validate` | `validate_graph` | `get_identity` | VIEW_DESIGN |
| [295](../../app/api/v3/ide_workflows.py#L295) | POST | `W/tasks/{task_id}/workflow/versions` | `publish` | `require_csrf` | MANAGE_VERIFICATION_TASK |
| [318](../../app/api/v3/ide_workflows.py#L318) | GET | `W/tasks/{task_id}/workflow/versions` | `list_versions` | `get_identity` | VIEW_DESIGN |
| [354](../../app/api/v3/ide_workflows.py#L354) | GET | `W/tasks/{task_id}/workflow/versions/{workflow_version_id}` | `get_version` | `get_identity` | VIEW_DESIGN |
| [366](../../app/api/v3/ide_workflows.py#L366) | GET | `W/tasks/{task_id}/workflow/capabilities` | `get_capabilities` | `get_identity` | VIEW_DESIGN |
| [381](../../app/api/v3/ide_workflows.py#L381) | GET | `W/tasks/{task_id}/binding` | `get_binding` | `get_identity` | VIEW_DESIGN |
| [390](../../app/api/v3/ide_workflows.py#L390) | PUT | `W/tasks/{task_id}/binding` | `put_binding` | `require_csrf` | MANAGE_VERIFICATION_TASK |
| [412](../../app/api/v3/ide_workflows.py#L412) | GET | `W/tasks/{task_id}/plan-versions/{plan_version_id}/full-input` | `get_full_input` | `get_identity` | VIEW_DESIGN |
| [426](../../app/api/v3/ide_workflows.py#L426) | PUT | `W/tasks/{task_id}/plan-versions/{plan_version_id}/full-input` | `pin_full_input` | `require_csrf` | MANAGE_VERIFICATION_TASK |

## identity_admin.py · 19

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [72](../../app/api/v3/identity_admin.py#L72) | GET | `/api/v3/settings/identity/config` | `config` | `get_identity` | — |
| [83](../../app/api/v3/identity_admin.py#L83) | POST | `/api/v3/settings/identity/oidc/versions` | `save` | `require_csrf` | — |
| [91](../../app/api/v3/identity_admin.py#L91) | GET | `/api/v3/settings/identity/oidc/versions` | `versions` | `get_identity` | — |
| [98](../../app/api/v3/identity_admin.py#L98) | POST | `/api/v3/settings/identity/oidc/versions/{version}/connection-tests` | `connection_test` | `require_csrf` | — |
| [105](../../app/api/v3/identity_admin.py#L105) | POST | `/api/v3/settings/identity/oidc/versions/{version}/login-tests` | `login_test` | `require_csrf` | — |
| [119](../../app/api/v3/identity_admin.py#L119) | GET | `/api/v3/settings/identity/operations/{operation}/launch` | `launch` | `get_identity` | — |
| [132](../../app/api/v3/identity_admin.py#L132) | GET | `/api/v3/settings/identity/operations/{operation}` | `operation` | `get_identity` | — |
| [141](../../app/api/v3/identity_admin.py#L141) | GET | `/api/v3/auth/oidc-test/callback` | `test_callback` | — | — |
| [163](../../app/api/v3/identity_admin.py#L163) | POST | `/api/v3/settings/identity/oidc/{action}` | `transition` | `require_csrf` | — |
| [171](../../app/api/v3/identity_admin.py#L171) | PATCH | `/api/v3/settings/identity/policy` | `policy` | `require_csrf` | — |
| [178](../../app/api/v3/identity_admin.py#L178) | GET | `/api/v3/settings/identity/users` | `users` | `get_identity` | — |
| [185](../../app/api/v3/identity_admin.py#L185) | POST | `/api/v3/settings/identity/users` | `create_user` | `require_csrf` | — |
| [190](../../app/api/v3/identity_admin.py#L190) | PATCH | `/api/v3/settings/identity/users/{subject}` | `update_user` | `require_csrf` | — |
| [196](../../app/api/v3/identity_admin.py#L196) | DELETE | `/api/v3/settings/identity/users/{subject}/sessions` | `revoke_sessions` | `require_csrf` | — |
| [204](../../app/api/v3/identity_admin.py#L204) | GET | `/api/v3/settings/identity/users/{subject}/sessions` | `user_sessions` | `get_identity` | — |
| [218](../../app/api/v3/identity_admin.py#L218) | POST | `/api/v3/settings/identity/recovery/users/{subject}` | `recover_user` | `require_csrf` | — |
| [223](../../app/api/v3/identity_admin.py#L223) | GET | `/api/v3/settings/identity/tokens` | `tokens` | `get_identity` | — |
| [240](../../app/api/v3/identity_admin.py#L240) | PATCH | `/api/v3/settings/identity/tokens/{token_id}` | `token_status` | `require_csrf` | — |
| [258](../../app/api/v3/identity_admin.py#L258) | GET | `/api/v3/settings/identity/events` | `events` | `get_identity` | — |

## implementation.py · 16

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [285](../../app/api/v3/implementation.py#L285) | GET | `/api/v3/implementation/tools` | `list_tools` | — | — |
| [322](../../app/api/v3/implementation.py#L322) | GET | `/api/v3/implementation/tools/{tool_name}` | `get_tool` | — | — |
| [331](../../app/api/v3/implementation.py#L331) | GET | `/api/v3/implementation/flows` | `list_flows_api` | — | — |
| [349](../../app/api/v3/implementation.py#L349) | GET | `/api/v3/implementation/flows/{flow_id}` | `get_flow` | — | — |
| [358](../../app/api/v3/implementation.py#L358) | GET | `/api/v3/implementation/stages` | `list_stages` | — | — |
| [367](../../app/api/v3/implementation.py#L367) | GET | `/api/v3/implementation/categories` | `list_categories` | — | — |
| [375](../../app/api/v3/implementation.py#L375) | GET | `/api/v3/implementation/targets` | `list_targets` | — | — |
| [415](../../app/api/v3/implementation.py#L415) | GET | `/api/v3/implementation/environments` | `list_environments` | — | — |
| [460](../../app/api/v3/implementation.py#L460) | GET | `/api/v3/implementation/environments/{environment_id}` | `get_environment` | — | — |
| [490](../../app/api/v3/implementation.py#L490) | GET | `/api/v3/implementation/resource-profiles` | `list_resource_profiles` | — | — |
| [512](../../app/api/v3/implementation.py#L512) | GET | `/api/v3/implementation/security-profiles` | `list_security_profiles` | — | — |
| [557](../../app/api/v3/implementation.py#L557) | POST | `W/designs/{design_id}/physical-exploration/preview` | `preview_orfs_exploration` | `require_csrf` | CREATE_RUN |
| [581](../../app/api/v3/implementation.py#L581) | POST | `/api/v3/implementation/orfs-runs` | `submit_orfs_run` | `require_csrf` | CREATE_RUN |
| [644](../../app/api/v3/implementation.py#L644) | GET | `/api/v3/implementation/orfs-runs` | `list_orfs_runs` | `get_identity` | READ |
| [674](../../app/api/v3/implementation.py#L674) | GET | `/api/v3/implementation/orfs-runs/{run_id}` | `get_orfs_run` | `get_identity` | READ |
| [709](../../app/api/v3/implementation.py#L709) | GET | `/api/v3/implementation/orfs-runs/{run_id}/artifacts/{name}` | `download_orfs_artifact` | `get_identity` | DOWNLOAD_ARTIFACT |

## legacy_runs.py · 5

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [141](../../app/api/v3/legacy_runs.py#L141) | GET | `W/legacy-runs/{legacy_run_id}` | `detail` | `readable_archive` | — |
| [148](../../app/api/v3/legacy_runs.py#L148) | GET | `W/legacy-runs/{legacy_run_id}/report` | `report` | `readable_archive` | — |
| [157](../../app/api/v3/legacy_runs.py#L157) | GET | `W/legacy-runs/{legacy_run_id}/artifacts` | `artifacts` | `readable_archive` | — |
| [167](../../app/api/v3/legacy_runs.py#L167) | GET | `W/legacy-runs/{legacy_run_id}/artifacts/{name}` | `download_artifact` | `get_identity` · `readable_archive` · `readable_scope` | DOWNLOAD_ARTIFACT |
| [192](../../app/api/v3/legacy_runs.py#L192) | GET | `W/legacy-runs/{legacy_run_id}/export` | `export` | `get_identity` · `readable_archive` · `readable_scope` | DOWNLOAD_ARTIFACT |

## local_auth.py · 1

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [58](../../app/api/v3/local_auth.py#L58) | POST | `/api/v3/auth/local/login` | `local_login` | — | — |

## model_connections.py · 9

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [106](../../app/api/v3/model_connections.py#L106) | GET | `/api/v3/settings/{tenant}/model-connections` | `list_connections` | `get_identity` | — |
| [114](../../app/api/v3/model_connections.py#L114) | POST | `/api/v3/settings/{tenant}/model-connections` | `create` | `require_csrf` | — |
| [120](../../app/api/v3/model_connections.py#L120) | GET | `/api/v3/settings/{tenant}/model-connections/{connection_id}` | `get` | `get_identity` | — |
| [126](../../app/api/v3/model_connections.py#L126) | PATCH | `/api/v3/settings/{tenant}/model-connections/{connection_id}` | `update` | `require_csrf` | — |
| [133](../../app/api/v3/model_connections.py#L133) | DELETE | `/api/v3/settings/{tenant}/model-connections/{connection_id}` | `delete` | `require_csrf` | — |
| [141](../../app/api/v3/model_connections.py#L141) | PUT | `/api/v3/settings/{tenant}/model-connections/default` | `default` | `require_csrf` | — |
| [158](../../app/api/v3/model_connections.py#L158) | POST | `/api/v3/settings/{tenant}/model-connections/{connection_id}/models` | `discovery` | `require_csrf` | — |
| [163](../../app/api/v3/model_connections.py#L163) | POST | `/api/v3/settings/{tenant}/model-connections/{connection_id}/tests` | `test` | `require_csrf` | — |
| [168](../../app/api/v3/model_connections.py#L168) | GET | `W/model-options` | `options` | `get_identity` | VIEW_DESIGN |

## oidc_admin.py · 2

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [89](../../app/api/v3/oidc_admin.py#L89) | GET | `/api/v3/settings/{tenant}/identity/oidc` | `get_oidc_config` | `get_identity` | — |
| [141](../../app/api/v3/oidc_admin.py#L141) | POST | `/api/v3/settings/{tenant}/identity/oidc/test` | `test_oidc_connection` | `require_csrf` | — |

## orfs_experiments.py · 3

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [53](../../app/api/v3/orfs_experiments.py#L53) | POST | `W/designs/{design_id}/physical-experiments` | `create` | `require_csrf` | CREATE_RUN, DOWNLOAD_ARTIFACT |
| [71](../../app/api/v3/orfs_experiments.py#L71) | GET | `W/designs/{design_id}/physical-experiments` | `recent` | `get_identity` | VIEW_EXECUTION |
| [78](../../app/api/v3/orfs_experiments.py#L78) | GET | `W/designs/{design_id}/physical-experiments/{experiment_id}` | `get` | `get_identity` | VIEW_EXECUTION |

## physical_risk.py · 5

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [40](../../app/api/v3/physical_risk.py#L40) | GET | `W/designs/{design_id}/physical-runs/{run_id}/risk-review/evidence` | `list_evidence` | `get_identity` | VIEW_EXECUTION |
| [47](../../app/api/v3/physical_risk.py#L47) | POST | `W/designs/{design_id}/physical-runs/{run_id}/risk-review/evidence` | `upload_evidence` | `require_csrf` | MODIFY_RUN |
| [67](../../app/api/v3/physical_risk.py#L67) | GET | `W/designs/{design_id}/physical-runs/{run_id}/risk-review/evidence/{evidence_id}` | `download_evidence` | `get_identity` | DOWNLOAD_ARTIFACT |
| [95](../../app/api/v3/physical_risk.py#L95) | GET | `W/designs/{design_id}/physical-runs/{run_id}/risk-review` | `physical_evidence` | `get_identity` | — |
| [101](../../app/api/v3/physical_risk.py#L101) | POST | `W/designs/{design_id}/physical-runs/{run_id}/risk-review` | `physical_review` | `require_csrf` | DOWNLOAD_ARTIFACT, VIEW_EXECUTION |

## protocols.py · 12

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [87](../../app/api/v3/protocols.py#L87) | GET | `/api/v3/protocols/endpoints` | `list_endpoints` | `get_identity` | READ |
| [116](../../app/api/v3/protocols.py#L116) | GET | `/api/v3/protocols/endpoints/{endpoint_id}` | `get_endpoint` | `get_identity` | READ |
| [140](../../app/api/v3/protocols.py#L140) | POST | `/api/v3/protocols/endpoints` | `create_endpoint` | `require_csrf` | MANAGE_REGISTRY |
| [169](../../app/api/v3/protocols.py#L169) | POST | `/api/v3/protocols/endpoints/{endpoint_id}/decision` | `decide_endpoint` | `require_csrf` | MANAGE_REGISTRY |
| [215](../../app/api/v3/protocols.py#L215) | POST | `/api/v3/protocols/endpoints/{endpoint_id}/check` | `check_endpoint` | `require_csrf` | READ |
| [249](../../app/api/v3/protocols.py#L249) | POST | `/api/v3/protocols/schemas/validate` | `validate_schema` | `require_csrf` | — |
| [264](../../app/api/v3/protocols.py#L264) | GET | `/api/v3/protocols/plugins` | `list_plugins` | `get_identity` | READ |
| [292](../../app/api/v3/protocols.py#L292) | POST | `/api/v3/protocols/plugins` | `submit_plugin` | `require_csrf` | MANAGE_REGISTRY |
| [322](../../app/api/v3/protocols.py#L322) | POST | `/api/v3/protocols/plugins/{plugin_id}/{version}/decision` | `decide_plugin` | `require_csrf` | MANAGE_REGISTRY |
| [377](../../app/api/v3/protocols.py#L377) | GET | `/api/v3/protocols/releases` | `list_releases` | `get_identity` | READ |
| [407](../../app/api/v3/protocols.py#L407) | POST | `/api/v3/protocols/releases` | `create_component_release` | `require_csrf` | MANAGE_REGISTRY |
| [456](../../app/api/v3/protocols.py#L456) | POST | `/api/v3/protocols/releases/{release_id}/approve` | `approve_component_release` | `require_csrf` | MANAGE_REGISTRY |

## providers.py · 5

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [73](../../app/api/v3/providers.py#L73) | POST | `/api/v3/settings/{tenant}/providers/{provider_id}/tests` | `test_provider` | `require_csrf` | — |
| [96](../../app/api/v3/providers.py#L96) | GET | `/api/v3/settings/{tenant}/providers` | `list_providers` | `get_identity` | — |
| [120](../../app/api/v3/providers.py#L120) | PUT | `/api/v3/settings/{tenant}/providers/{provider_id}` | `put_provider` | `require_csrf` | — |
| [151](../../app/api/v3/providers.py#L151) | POST | `/api/v3/settings/{tenant}/providers/{provider_id}/default` | `make_default_provider` | `require_csrf` | — |
| [171](../../app/api/v3/providers.py#L171) | DELETE | `/api/v3/settings/{tenant}/providers/{provider_id}` | `delete_provider` | `require_csrf` | — |

## registry.py · 12

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [76](../../app/api/v3/registry.py#L76) | GET | `/api/v3/registry/entries` | `list_entries` | `get_identity` | READ |
| [102](../../app/api/v3/registry.py#L102) | GET | `/api/v3/registry/entries/{entry_id}` | `get_entry` | `get_identity` | READ |
| [126](../../app/api/v3/registry.py#L126) | POST | `/api/v3/registry/entries` | `create_entry` | `require_csrf` | MANAGE_REGISTRY |
| [152](../../app/api/v3/registry.py#L152) | POST | `/api/v3/registry/entries/{entry_id}/revisions` | `add_revision` | `require_csrf` | MANAGE_REGISTRY |
| [186](../../app/api/v3/registry.py#L186) | POST | `/api/v3/registry/entries/{entry_id}/status` | `set_status` | `require_csrf` | MANAGE_REGISTRY |
| [217](../../app/api/v3/registry.py#L217) | POST | `/api/v3/registry/health` | `report_health` | `require_csrf` | MANAGE_REGISTRY |
| [245](../../app/api/v3/registry.py#L245) | POST | `/api/v3/registry/seed` | `seed_default_entries` | `require_csrf` | MANAGE_REGISTRY |
| [275](../../app/api/v3/registry.py#L275) | POST | `/api/v3/registry/candidates` | `resolve_candidates` | `get_identity` | READ |
| [300](../../app/api/v3/registry.py#L300) | POST | `W/runs/{run_id}/tool-bindings` | `bind_tool` | `require_csrf` | CREATE_RUN |
| [339](../../app/api/v3/registry.py#L339) | GET | `W/runs/{run_id}/tool-bindings` | `list_bindings` | `get_identity` | READ |
| [365](../../app/api/v3/registry.py#L365) | POST | `W/runs/{run_id}/tool-bindings/{binding_id}/evidence` | `attach_evidence` | `require_csrf` | MODIFY_RUN |
| [404](../../app/api/v3/registry.py#L404) | POST | `W/runs/{run_id}/tool-bindings/invalidate` | `invalidate_bindings` | `require_csrf` | MODIFY_RUN |

## remote_execution_ledger.py · 1

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [155](../../app/api/v3/remote_execution_ledger.py#L155) | GET | `W/runs/{run_id}/execution-ledger` | `execution_ledger` | `get_identity` | VIEW_EXECUTION |

## run_advice.py · 1

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [29](../../app/api/v3/run_advice.py#L29) | POST | `W/designs/{design_id}/runs/{run_id}/ai-review` | `review_run` | `require_csrf` | DOWNLOAD_ARTIFACT, REFINE_RTL, VIEW_EXECUTION |

## settings.py · 6

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [73](../../app/api/v3/settings.py#L73) | GET | `/api/v3/settings/{tenant}/personal` | `list_personal_settings` | `get_identity` | — |
| [92](../../app/api/v3/settings.py#L92) | PUT | `/api/v3/settings/{tenant}/personal/{key}` | `put_personal_setting` | `require_csrf` | — |
| [114](../../app/api/v3/settings.py#L114) | DELETE | `/api/v3/settings/{tenant}/personal/{key}` | `delete_personal_setting` | `require_csrf` | — |
| [134](../../app/api/v3/settings.py#L134) | GET | `/api/v3/settings/{tenant}/admin` | `list_admin_settings` | `get_identity` | — |
| [151](../../app/api/v3/settings.py#L151) | PUT | `/api/v3/settings/{tenant}/admin/{key}` | `put_admin_setting` | `require_csrf` | — |
| [170](../../app/api/v3/settings.py#L170) | DELETE | `/api/v3/settings/{tenant}/admin/{key}` | `delete_admin_setting` | `require_csrf` | — |

## task_resources.py · 1

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [14](../../app/api/v3/task_resources.py#L14) | GET | `W/task-resources` | `get_task_resources` | `get_identity` | VIEW_EXECUTION |

## unified_debug.py · 5

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [72](../../app/api/v3/unified_debug.py#L72) | POST | `W/runs/{run_id}/debug` | `start_debug` | `require_csrf` · `writable_run` | DOWNLOAD_ARTIFACT |
| [87](../../app/api/v3/unified_debug.py#L87) | POST | `W/runs/{run_id}/debug/resume` | `resume_debug` | `require_csrf` · `writable_run` | DOWNLOAD_ARTIFACT, REVIEW_PATCH |
| [106](../../app/api/v3/unified_debug.py#L106) | POST | `W/runs/{run_id}/debug/cancel` | `cancel_debug` | `writable_run` | — |
| [110](../../app/api/v3/unified_debug.py#L110) | GET | `W/runs/{run_id}/debug` | `debug_state` | `current_run` | — |
| [114](../../app/api/v3/unified_debug.py#L114) | GET | `W/runs/{run_id}/debug/trace` | `debug_trace` | `current_run` · `get_identity` | DOWNLOAD_ARTIFACT |

## unified_notifications.py · 1

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [105](../../app/api/v3/unified_notifications.py#L105) | GET | `W/notifications` | `list_notifications` | `get_identity` · `visible_scope` | — |

## unified_patches.py · 9

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [129](../../app/api/v3/unified_patches.py#L129) | GET | `W/runs/{run_id}/agent-trace` | `agent_trace` | `current_run` | — |
| [145](../../app/api/v3/unified_patches.py#L145) | GET | `W/runs/{run_id}/patches` | `list_patches` | `current_run` | — |
| [149](../../app/api/v3/unified_patches.py#L149) | GET | `W/runs/{run_id}/patches/{proposal_id}` | `patch_detail` | `current_run` | — |
| [153](../../app/api/v3/unified_patches.py#L153) | GET | `W/runs/{run_id}/patches/{proposal_id}/patch` | `download_patch` | `authorized_download` · `current_run` | — |
| [161](../../app/api/v3/unified_patches.py#L161) | GET | `W/runs/{run_id}/patches/{proposal_id}/trace` | `download_trace` | `authorized_download` · `current_run` | — |
| [169](../../app/api/v3/unified_patches.py#L169) | GET | `W/runs/{run_id}/patches/{proposal_id}/diff` | `download_diff` | `authorized_download` · `current_run` | — |
| [196](../../app/api/v3/unified_patches.py#L196) | POST | `W/runs/{run_id}/patches/{proposal_id}/approve` | `approve_patch` | `current_run` · `require_csrf` | — |
| [204](../../app/api/v3/unified_patches.py#L204) | POST | `W/runs/{run_id}/patches/{proposal_id}/reject` | `reject_patch` | `current_run` · `require_csrf` | — |
| [212](../../app/api/v3/unified_patches.py#L212) | POST | `W/runs/{run_id}/reverify` | `reverify_run` | `current_run` · `require_csrf` | REVIEW_PATCH |

## unified_regression.py · 10

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [82](../../app/api/v3/unified_regression.py#L82) | PUT | `W/regression/suites/{suite_id}/{suite_version}` | `put_suite` | `require_csrf` · `write_scope` | — |
| [93](../../app/api/v3/unified_regression.py#L93) | GET | `W/regression/suites/{suite_id}/{suite_version}` | `read_suite` | `visible_scope` | — |
| [98](../../app/api/v3/unified_regression.py#L98) | POST | `W/regression/batches` | `submit_batch` | `require_csrf` · `write_scope` | — |
| [106](../../app/api/v3/unified_regression.py#L106) | GET | `W/regression/batches` | `list_batches` | `visible_scope` | — |
| [111](../../app/api/v3/unified_regression.py#L111) | GET | `W/regression/batches/{batch_id}` | `read_batch` | `visible_scope` | — |
| [115](../../app/api/v3/unified_regression.py#L115) | POST | `W/regression/batches/{batch_id}/cases/{case_id}/results/{version}` | `capture_result` | `write_scope` | — |
| [120](../../app/api/v3/unified_regression.py#L120) | GET | `W/regression/batches/{batch_id}/cases/{case_id}/results/{version}` | `read_result` | `visible_scope` | — |
| [125](../../app/api/v3/unified_regression.py#L125) | PUT | `W/regression/baselines/{baseline_id}/{baseline_version}` | `pin_baseline` | `require_csrf` · `write_scope` | — |
| [133](../../app/api/v3/unified_regression.py#L133) | GET | `W/regression/baselines/{baseline_id}/{baseline_version}` | `read_baseline` | `visible_scope` | — |
| [138](../../app/api/v3/unified_regression.py#L138) | POST | `W/regression/comparisons` | `compare` | `require_csrf` · `write_scope` | — |

## unified_reports.py · 10

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [124](../../app/api/v3/unified_reports.py#L124) | GET | `W/reports` | `list_reports` | `get_identity` · `visible_reports` | — |
| [159](../../app/api/v3/unified_reports.py#L159) | GET | `W/reports/{run_id}` | `report_detail` | `evidence_scope` | — |
| [164](../../app/api/v3/unified_reports.py#L164) | GET | `W/reports/{run_id}/comparison` | `report_comparison` | `evidence_scope` | — |
| [174](../../app/api/v3/unified_reports.py#L174) | GET | `W/reports/{run_id}/testcases` | `report_testcases` | `evidence_scope` | — |
| [179](../../app/api/v3/unified_reports.py#L179) | GET | `W/reports/{run_id}/formal` | `report_formal` | `evidence_scope` | — |
| [184](../../app/api/v3/unified_reports.py#L184) | GET | `W/reports/{run_id}/synthesis` | `report_synthesis` | `evidence_scope` | — |
| [189](../../app/api/v3/unified_reports.py#L189) | GET | `W/reports/{run_id}/coverage` | `report_coverage` | `evidence_scope` | — |
| [194](../../app/api/v3/unified_reports.py#L194) | GET | `W/reports/{run_id}/mutation` | `report_mutation` | `evidence_scope` | — |
| [199](../../app/api/v3/unified_reports.py#L199) | GET | `W/reports/{run_id}/waveform` | `report_waveform` | `evidence_scope` | — |
| [204](../../app/api/v3/unified_reports.py#L204) | GET | `W/reports/{run_id}/waveform/window` | `report_waveform_window` | `evidence_scope` | — |

## unified_runs.py · 13

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [210](../../app/api/v3/unified_runs.py#L210) | GET | `W/workflow-profiles` | `profiles` | `visible_scope` | — |
| [216](../../app/api/v3/unified_runs.py#L216) | GET | `W/overview` | `overview` | `get_identity` · `visible_scope` | VIEW_DESIGN |
| [225](../../app/api/v3/unified_runs.py#L225) | GET | `W/runs` | `list_runs` | `get_identity` · `visible_scope` | — |
| [275](../../app/api/v3/unified_runs.py#L275) | GET | `W/designs/{design_id}/timeline` | `design_timeline` | `get_identity` · `visible_scope` | — |
| [329](../../app/api/v3/unified_runs.py#L329) | GET | `W/runs/{run_id}` | `run_detail` | `current_run` | — |
| [334](../../app/api/v3/unified_runs.py#L334) | GET | `W/runs/{run_id}/input-pin` | `run_input_pin` | `current_run` | — |
| [346](../../app/api/v3/unified_runs.py#L346) | GET | `W/runs/{run_id}/jobs/{job_id}` | `run_job` | `current_run` | — |
| [363](../../app/api/v3/unified_runs.py#L363) | GET | `W/runs/{run_id}/jobs/{job_id}/attempts/{attempt_id}/executions` | `tool_calls` | `current_run` | — |
| [382](../../app/api/v3/unified_runs.py#L382) | GET | `W/runs/{run_id}/manifests/{version}` | `download_manifest` | `authorized_download` | — |
| [388](../../app/api/v3/unified_runs.py#L388) | GET | `W/runs/{run_id}/manifests/{version}/stages/{stage_id}/artifacts/{name}` | `download_stage_artifact` | `authorized_download` | — |
| [399](../../app/api/v3/unified_runs.py#L399) | POST | `W/designs/{design_id}/runs` | `submit_run` | `require_csrf` | CREATE_RUN |
| [426](../../app/api/v3/unified_runs.py#L426) | POST | `W/runs/{run_id}/cancel` | `cancel_run` | `current_run` · `require_csrf` | CANCEL_RUN |
| [437](../../app/api/v3/unified_runs.py#L437) | POST | `W/runs/{run_id}/jobs/{job_id}/retry` | `retry_job` | `current_run` · `require_csrf` | RETRY_JOB |

## verification_tasks.py · 9

| 行 | 方法 | 路径 | 处理函数 | 依赖 | 直接引用的动作 |
|---:|---|---|---|---|---|
| [78](../../app/api/v3/verification_tasks.py#L78) | GET | `W/tasks` | `list_workspace_tasks` | `get_identity` | VIEW_DESIGN |
| [142](../../app/api/v3/verification_tasks.py#L142) | GET | `W/designs/{design_id}/tasks` | `list_tasks` | `get_identity` | VIEW_DESIGN |
| [167](../../app/api/v3/verification_tasks.py#L167) | POST | `W/designs/{design_id}/tasks` | `create_task` | `require_csrf` | MANAGE_VERIFICATION_TASK |
| [203](../../app/api/v3/verification_tasks.py#L203) | GET | `W/designs/{design_id}/tasks/{task_id}` | `get_task` | `get_identity` | VIEW_DESIGN |
| [221](../../app/api/v3/verification_tasks.py#L221) | PATCH | `W/designs/{design_id}/tasks/{task_id}` | `update_task` | `require_csrf` | MANAGE_VERIFICATION_TASK |
| [254](../../app/api/v3/verification_tasks.py#L254) | GET | `W/tasks/{task_id}/plan-versions` | `list_plans` | `get_identity` | VIEW_DESIGN |
| [276](../../app/api/v3/verification_tasks.py#L276) | POST | `W/tasks/{task_id}/plan-versions` | `append_plan` | `require_csrf` | MANAGE_VERIFICATION_TASK |
| [307](../../app/api/v3/verification_tasks.py#L307) | GET | `W/tasks/{task_id}/plan-versions/{plan_version_id}` | `get_plan` | `get_identity` | VIEW_DESIGN |
| [331](../../app/api/v3/verification_tasks.py#L331) | GET | `W/tasks/{task_id}/runs` | `list_task_runs` | `get_identity` | VIEW_EXECUTION |
