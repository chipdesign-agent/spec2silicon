# 命名与模块边界（阶段 0 基线盘点）

> 本文是「平台整改」的命名与边界基线。后续阶段的改名、合并、拆分都要先改这里再改代码。
> 盘点时间：2026-11-23；基线提交见 `docs/progress.md` 阶段 0。

## 1. 版本标记盘点

| 位置 | 现有标记 | 说明 |
|---|---|---|
| HTTP 路由（控制台） | `/v2/health`、`/v2/designs`、`/v2/runs`、`/v2/artifacts`、`/v2/canvas/advice`、`/v2/capabilities` | 无 `/api` 前缀，由 `app/api/v2/app.py` 注册；监听 8000（`app/api/app.py` 挂载） |
| HTTP 路由（企业） | `/api/v3/health`、`/api/v3/auth/*`、`/api/v3/spaces`、`/api/v3/memberships`、`/api/v3/service-tokens`、`/api/v3/audit/{tenant}`、`/api/v3/workspaces/.../runs/{id}/events`、`/api/v3/canvas/*`、`/api/v3/registry/*`、`/api/v3/protocols/*`、`/api/v3/legacy-runs/mappings` | 带 `/api` 前缀，由 `app/api/v3/` 注册；独立进程监听 8001（`app/api/v3/serve.py`） |
| 服务版本 | `API_VERSION = "0.1.0"`（`app/api/app.py`）、`API_V3_VERSION = "0.3.0"`（`app/api/v3/app.py`） | 出现在 OpenAPI 与 `/v2/health`、`/api/v3/health` 的 `version` 字段 |
| 前端包 | `chipdesign-agent-ui 0.1.0`（`web/package.json`） | 单一 SPA，同时承载控制台、设计画布、企业功能 |
| 平台库 schema | `SCHEMA_VERSION = 1`，表 `platform_schema`（`app/persistence/platform_db.py`） | DDL 一律 `CREATE TABLE IF NOT EXISTS`，只建缺失表 |
| 运行记录 | run_id 只允许 `[A-Za-z0-9][A-Za-z0-9._-]*`（≤128，`app/models/artifacts.py`） | 新流程产生的 run_id 形如 `api-<UTC 时间戳>-<hash>`，不改变 |
| 设计画布文档 | `CanvasDoc.schema = 2`（`web/src/lib/blockdiagram/types.ts`）；旧图 `DesignGraph.schema = 1` | 草稿带版本信封；v1 草稿只读迁移 |
| 画布投影锚点 | `graph_revision = "sha256:<64 hex>"`（`app/canvas/models.py`） | 仅内部校验用，不得出现在页面文案 |
| 配置变量前缀 | 历史变量无统一前缀（`LLM_*`、`CHIPDESIGN_ENV_FILE`、`EDA_REQUIRE_DOCKER`）；企业侧已用 `CDA_*` | 本轮新增变量一律 `CDA_`；历史变量保持原名 |

**不一致项（保留，不在本轮改名）**：控制台路由无 `/api` 前缀而企业路由有；`API_VERSION` 仍是 0.1.0。用户要求的「路由与 run ID 格式不变」优先，前缀差异只记入本文件与 `docs/config.md`。

## 2. 模块关系

```
浏览器 SPA（web/src，单一构建）
├── 控制台            pages/{Dashboard,Runs,NewRun,RunDetail,Designs,Artifacts,Settings}Page.tsx
│                     api/client.ts → /v2/*
├── 设计画布          pages/BlocksPage.tsx + lib/blockdiagram/*（本地存储，不上传、不执行）
│                     pages/CanvasPage.tsx（/canvas/legacy，旧编辑器，仅 AI 建议走 /v2/canvas/advice）
├── 运行轨迹（只读）  components/rtl-canvas/V2CanvasPanel.tsx（浏览器投影）
│                     components/rtl-canvas/RtlCanvasPanel.tsx（企业侧，读后端投影）
└── 企业功能          pages/EnterprisePage.tsx + components/enterprise/* → /api/v3/*

服务端
├── 控制台 API 8000   app/api/app.py（健康、工具探测）+ app/api/v2/*
│                     service/runner → app/workflow/v2（LangGraph 工作流）
│                     → app/runtime（进程白名单/沙箱）+ app/tools/eda（EDA 逻辑）
│                     → app/storage（ArtifactRef、MinIO/本地）
├── 企业 API 8001     app/api/v3/*（鉴权中间件、空间、配额、作业、画布、注册表、协议）
│                     → app/security（OIDC/会话/RBAC）+ app/persistence/platform_db.py
│                     → app/registry、app/protocols、app/scheduling、app/sandbox、app/events
└── Worker（未装配）  app/scheduling/worker.py + app/sandbox/controller.py + app/sandbox/executor.py
```

## 3. 各模块拥有的数据表 / 鉴权 / 投影 / 页面

| 模块 | 数据表（或存储） | 鉴权 | 投影 | 页面 |
|---|---|---|---|---|
| 控制台 | 运行记录目录 `runs/`（`app/api/v2/service.py` 读取）；`legacy_store`、`artifact_index` 提供对照 | `Authorization: Bearer <CDA_API_TOKEN>`（`protected` 依赖；未配置时放行） | 后端 `RunDetailV2`；运行轨迹由前端 `lib/canvasV2.ts` 从 report 浏览器端投影 | `/`、`/runs`、`/runs/new`、`/runs/:id`、`/designs`、`/artifacts` |
| 企业功能 | `platform_tenants`、`platform_projects`、`platform_workspaces`、`platform_memberships`、`platform_sessions`、`platform_login_attempts`、`platform_service_tokens`、`platform_audit`、`platform_jobs`、`platform_attempts`、`platform_executions`、`platform_run_events`、`platform_run_cursors`、`platform_quotas`、`platform_resource_leases`、`platform_hosts`、`platform_worker_leases`、`platform_scheduler_leases`、`platform_metrics_samples`、`platform_legacy_runs`、`platform_registry_*`、`platform_tool_bindings`、`platform_gateway_endpoints`、`platform_plugin_manifests`、`platform_component_releases`、`platform_canvas_proposals` | OIDC 会话 Cookie + `X-CSRF-Token`；服务令牌 `service:` 前缀；RBAC（`app/security/authorization.py`） | 后端 `app/canvas/projection.py`，锚点 `app/canvas/anchors.py`；`executable` 仅在服务端校验通过时为 true | `/enterprise` |
| 设计画布 | 浏览器 IndexedDB / localStorage（`web/src/lib/blockdiagram/drafts.ts`） | 无（不经过后端） | 无（本地渲染） | `/canvas`、`/canvas/legacy` |
| 存储 | MinIO 桶（字节权威）+ MySQL 元信息；本地目录是可删缓存 | 由调用方（控制台/企业）鉴权 | ArtifactRef（`uri/version/checksum`） | `/artifacts` |
| 回归 | SQLite `batch`/`run`/`baseline`（`app/regression/regression_store.py`） | 无 HTTP 暴露 | 无 | 无 |

## 4. 命名建议

用户可见文案（必须执行，阶段 6 落地）：

| 现在 | 改为 |
|---|---|
| Console / v2 console | 控制台 |
| Canvas（`/canvas`） | 设计画布 |
| RTL Canvas（运行详情内的只读视图） | 运行轨迹 |
| Enterprise console / v3 | 企业功能 |
| 「数据来自 /v2/…」 | 删除（不暴露接口路径） |

代码内部命名（渐进，不做一次性重命名）：

- 保留 `app/api/v2`、`app/api/v3`、`web/src/api/client.ts`、`web/src/api/enterprise.ts` 等现有目录/文件名，避免大范围 diff 与路由改动；新代码按职责命名（`console`、`enterprise`、`canvas`、`storage`）。
- 新模块禁止再用 `v2`/`v3` 作为业务概念前缀；版本号只用于协议与目录。

## 5. 并存期规则

1. 两套运行记录（`runs/` 目录 + `platform_*` 表）在阶段 4 统一前**并行存在**；旧结构不删、不改名。
2. 读路径由开关控制（阶段 4c），缺省行为与现状一致；开关只能切换读路径，不能改变判定结果。
3. 运行轨迹的浏览器投影（`lib/canvasV2.ts`）在阶段 4d 后保留在开关之后，默认走服务端投影。
4. 企业服务在未启用 profile 时不可达；前端入口按能力探测隐藏（阶段 1）。

## 6. 必须保持不变

- 既有路由路径与 HTTP 方法（含 `/v2/*` 无前缀、`/api/v3/*` 有前缀）。
- run_id 字符集与既有生成格式。
- ArtifactRef 的三元组语义（`uri/version/checksum`）与 MinIO 对象路径。
- `results.xml` 作为唯一 PASS 证据；判定逻辑只能抽取复用，不能复制第二份。
- 设计画布「仅本地、不上传、不执行、不产生仿真/lint/formal 结论」的声明。
- 隐藏测试内容不出现在页面、模型请求、外部后端请求中。
- 所有颜色来自设计令牌（`web/src/tokens.css`）。
