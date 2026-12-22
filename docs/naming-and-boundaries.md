# 命名与模块边界（阶段 0 基线盘点）

> 本文是「平台整改」的命名与边界基线。后续阶段的改名、合并、拆分都要先改这里再改代码。
> 盘点时间：2026-11-23；基线细节见 Git 历史中的 `docs/progress.md` 阶段 0。
> **当前状态（2026-11-30）**：默认部署已收敛为 v3 API + Web，旧独立 v2 API 已停装；下文第 1–4 节保留 2026-11-23 历史基线，不能直接当作当前端点清单。当前规则见第 0、5 节与 `PROGRESS.md`「旧 v2 工作流退役」。

## 0. 当前默认拓扑（2026-11-30）

- 产品 API 为 `/api/v3/*`，由 `app/api/v3/` 注册，默认进程监听 8001；健康检查是 `/api/v3/health`。
- Web 通过同源代理访问 `/api/v3/*`。退役路径 `/v2` 与 `/v2/*` 在 `serve_web.py` 与 Vite 入口固定返回 `410 V2_API_RETIRED`，不反代、不回退 SPA HTML。
- 旧独立 `api` 服务已从默认 Compose 移除；旧 `/v2/health`、`/v2/designs`、`/v2/capabilities` 不属于当前默认 API。`app/api/v2/` 与 `app/workflow/v2/` 的源码**并未删除**（2026-12-13 实测：共 24 个文件仍被 HEAD 跟踪、工作树无修改，`git log --all --diff-filter=D` 查不到删除提交），见 `BLOCKERS.md`「阶段 4b 记录更正（2026-12-12）」。
- 统一执行环境启用时，v3 内部注册要求显式 tenant/project/workspace 的 `/v2/runs*` 兼容读写路由；产品前端使用 v3 原生端点。边缘入口 `/v2/*` 固定 410，兼容路由仅供内部/已知消费者直连 v3 使用。
- 独立 Worker 仍需单独部署，默认 Compose 不包含 Worker service。
- 实时历史映射已完成：`cda_test` 已启用统一 ledger 并导入合格真实归档，v3 原生历史读取可用；原 18 个历史报告不是合法 `WorkflowReportV2`，保留不映射。仓库外 `/v2` 消费者已确认迁移，阶段 4a（410 + 拆代理）已执行；阶段 4b（删除旧执行源码）**未发生**，源码仍在 HEAD 中（见 `BLOCKERS.md`「阶段 4b 记录更正（2026-12-12）」）。

## 1. 版本标记盘点（2026-11-23 历史基线）

| 位置 | 现有标记 | 说明 |
|---|---|---|
| HTTP 路由（旧控制台，历史） | `/v2/health`、`/v2/designs`、`/v2/runs`、`/v2/artifacts`、`/v2/canvas/advice`、`/v2/capabilities` | 2026-11-23 由 `app/api/v2/app.py` 注册、监听 8000（`app/api/app.py` 挂载）；旧独立 API 已从默认部署停装，`app/api/v2/` 源码**仍在 HEAD 中、未删除**（见 `BLOCKERS.md`「阶段 4b 记录更正（2026-12-12）」），边缘 `/v2/*` 固定 410 |
| HTTP 路由（当前产品 API） | `/api/v3/health`、`/api/v3/auth/*`、`/api/v3/spaces`、`/api/v3/memberships`、`/api/v3/service-tokens`、`/api/v3/audit/{tenant}`、`/api/v3/workspaces/.../runs/{id}/events`、`/api/v3/canvas/*`、`/api/v3/registry/*`、`/api/v3/protocols/*`、`/api/v3/legacy-runs/mappings` | 带 `/api` 前缀，由 `app/api/v3/` 注册；默认进程监听 8001（`app/api/v3/serve.py`） |
| 服务版本 | `API_VERSION = "0.1.0"`（旧 `app/api/app.py`）、`API_V3_VERSION = "0.3.0"`（`app/api/v3/app.py`） | 旧版本字段曾出现在 `/v2/health`；当前默认健康检查为 `/api/v3/health` |
| 前端包 | `chipdesign-agent-ui 0.1.0`（`web/package.json`） | 单一 SPA，同时承载控制台、设计画布、企业功能 |
| 平台库 schema | `SCHEMA_VERSION = 1`，表 `platform_schema`（`app/persistence/platform_db.py`） | DDL 一律 `CREATE TABLE IF NOT EXISTS`，只建缺失表 |
| 运行记录 | run_id 只允许 `[A-Za-z0-9][A-Za-z0-9._-]*`（≤128，`app/models/artifacts.py`） | 新流程产生的 run_id 形如 `api-<UTC 时间戳>-<hash>`，不改变 |
| 设计画布文档 | `CanvasDoc.schema = 2`（`web/src/lib/blockdiagram/types.ts`）；旧图 `DesignGraph.schema = 1` | 草稿带版本信封；v1 草稿只读迁移 |
| 画布投影锚点 | `graph_revision = "sha256:<64 hex>"`（`app/canvas/models.py`） | 仅内部校验用，不得出现在页面文案 |
| 配置变量前缀 | 历史变量无统一前缀（`LLM_*`、`CHIPDESIGN_ENV_FILE`、`EDA_REQUIRE_DOCKER`）；企业侧已用 `CDA_*` | 本轮新增变量一律 `CDA_`；历史变量保持原名 |

**历史不一致项（保留，不在本轮改名）**：旧控制台路由无 `/api` 前缀而企业路由有；旧 `API_VERSION` 仍是 0.1.0。当前默认产品路径统一为 `/api/v3/*`，`/v2/*` 仅为退役过渡路径。

## 2. 模块关系（2026-11-23 历史基线）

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

## 3. 各模块拥有的数据表 / 鉴权 / 投影 / 页面（2026-11-23 历史基线）

| 模块 | 数据表（或存储） | 鉴权 | 投影 | 页面 |
|---|---|---|---|---|
| 控制台 | 运行记录目录 `runs/`（历史只读）；`legacy_store`、`artifact_index` 提供对照 | `Authorization: Bearer <CDA_API_TOKEN>`（`protected` 依赖；未配置时放行） | 后端 `RunDetailV2`；运行轨迹由前端 `lib/canvasV2.ts` 从 report 浏览器端投影 | `/`、`/runs`、`/runs/new`、`/runs/:id`、`/designs`、`/artifacts` |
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

- 保留 `app/api/v3`、`web/src/api/enterprise.ts` 等现有目录/文件名；`app/api/v2` 已随阶段 4b 删除，不得再新建 `v2` 业务目录。新代码按职责命名（`console`、`enterprise`、`canvas`、`storage`）。
- 新模块禁止再用 `v2`/`v3` 作为业务概念前缀；版本号只用于协议与目录。

## 5. 当前并存与退役规则

1. 默认产品状态来自 v3 工作区与统一执行账本；旧 `runs/` 目录和历史表只读保留，不作为新的产品状态来源。
2. 产品前端统一请求 `/api/v3/*`；旧 Canvas、Runs、Designs、Artifacts 页面已迁移或重定向，Workspace Canvas 是当前入口。
3. `/v2` 与 `/v2/*` 已在阶段 4a 固定返回 410 `V2_API_RETIRED`；不得恢复代理或兼容回退。
4. 历史报告、Artifact、ZIP、数据库卷和 Artifact 卷继续保留；不得通过改写历史报告或伪造样本解除阻塞。旧执行源码已在阶段 4b 删除，仅保留 `app/workflow/v2/dependencies.py`（历史 `verification_digest` 指纹闭包依赖其路径）。
5. 阶段 4a 与 4b 均已获用户批准并执行（2026-12-01）；任何进一步删除历史数据仍需单独授权。

## 6. 必须保持不变

- 当前产品路由 `/api/v3/*` 保持稳定；`/v2` 与 `/v2/*` 固定 410 `V2_API_RETIRED`，不得恢复代理。
- run_id 字符集与既有生成格式。
- ArtifactRef 的三元组语义（`uri/version/checksum`）与 MinIO 对象路径。
- `results.xml` 作为唯一 PASS 证据；判定逻辑只能抽取复用，不能复制第二份。
- 设计画布「仅本地、不上传、不执行、不产生仿真/lint/formal 结论」的声明。
- 隐藏测试内容不出现在页面、模型请求、外部后端请求中。
- 所有颜色来自设计令牌（`web/src/tokens.css`）。
