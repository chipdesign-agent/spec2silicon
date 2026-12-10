# FRONTEND_ARCHITECTURE_AUDIT — 前端架构审计报告

> 审计会话：2026-12-10（接续 2026-12-08 验收报告）。
> 范围：`web/src/` 全量（API 层 / 页面 / 组件 / 画布 / 路由 / i18n / 样式）。
> 基线：`npm test` **75 files / 785 tests passed**（exit 0）；`npm run build` **PASS**（745ms）。
> 关联：`ACCEPTANCE_REPORT.md`、`PROGRESS.md`、`docs/canvas-architecture.md`、`config/ide_acceptance.json`。

---

## 1. 总体架构

前端是 React 19 + TypeScript SPA，Vite 8.3.8 构建，Vitest + jsdom 测试。
无 UI 框架依赖（无 MUI/AntD/Chakra），所有 UI 原语手写并在 `styles.css`（2000+ 行）统一管理。

```
web/src/
├── api/           14 文件 — HTTP 客户端层（v3 企业 + IDE v1 契约）
├── components/    按领域分目录（blockdiagram / design / workflow / reports / runs）
├── hooks/         通用 hook（canvas shell / 全屏 / 未保存守卫 / 可见性）
├── i18n/          I18nContext（英语单语言，部分页面已接入）
├── lib/           纯逻辑库（blockdiagram 文档模型 / 渲染 / 空间索引 / 草稿存储）
├── pages/         路由页面（10 个顶级页面）
├── App.tsx        路由表
├── tokens.css     设计令牌（颜色 / 间距 / 圆角 / 阴影）
└── styles.css     全局样式（~2000 行）
```

---

## 2. API 客户端层审计

### 2.1 文件清单与职责

| 文件 | 行数 | 职责 | 测试 |
|---|---|---|---|
| `enterprise.ts` | 1706 | v3 企业客户端：认证/会话/空间/注册表/作业/执行/Canvas | `enterprise.test.ts` 8.4KB |
| `workspace.ts` | 524 | 工作区绑定客户端：设计/版本/运行/任务/计划/回归/ORFS | — |
| `ideDesigns.ts` | 633 | IDE v1 设计契约：双草稿/文件/版本/导入/导出/生成 | `ideDesigns.test.ts` 18.5KB |
| `ideVerification.ts` | 814 | IDE v1 验证契约：工作流图/任务绑定/Plan 输入/仿真 Profile/EDA 预检 | `ideVerification.test.ts` 13KB |
| `ideProjects.ts` | 96 | IDE v1 项目元数据与活动流 | — |
| `shared.ts` | 122 | 公共 helper：ApiError / URL 规范化 / 有界 Blob 读取 | — |
| `canvasAdvice.ts` | 68 | Canvas AI 建议类型（中立 HTTP 契约） | — |
| `orfs.ts` | 276 | ORFS 后端运行提交/解析（运行时 PPA 字段校验） | `orfs.test.ts` 6.3KB |
| `runtimeConfig.ts` | 73 | 运行时配置加载（`/config.json` → apiBaseUrl） | `runtimeConfig.test.ts` 2.8KB |

### 2.2 架构模式

**传输层统一**：`createEnterpriseClient` 是唯一入口，内部维护：
- **CSRF 令牌**：内存态（`csrfToken`），从 `GET /api/v3/auth/session` 读取，写操作自动附加 `X-CSRF-Token` 头。Cookie 路径限定 `/api/v3`，脚本读不到。
- **401 处理**：统一清除 CSRF 并回调 `onUnauthorized`，由调用方跳登录页。
- **Accept 分流**：默认 `application/json`；IDE v1 契约固定 `application/vnd.chipdesign.ide.v1+json`，通过 `ideRequest` 包装，不做静默降级。

**IDE v1 内容协商**：同一批 URL 按 Accept 分流，`ideDesigns.ts` / `ideVerification.ts` / `ideProjects.ts` 共享 `IdeTransport` 类型，复用 enterprise 的 CSRF/401/错误体解析。

**乐观并发控制（OCC）**：
- 所有写操作使用 `If-Match` + ETag：读 → 改 → 写（ETag 过期 412/428）。
- 幂等键 `Idempotency-Key` 用于创建/提交类操作，重放返回原结果。
- `parseAgentTrace` 对修复提案做 300+ 行运行时校验（id 格式 / checksum 前缀 / 路径安全 / 状态枚举 / 代际限制），不合法数据直接抛错。

**运行时校验**：
- `orfs.ts`：PPA 字段逐键校验（类型 / 有限数 / 非负），缺失值用 `"—"` 而非 0（红线 8：不伪造数字）。
- `runtimeConfig.ts`：`/config.json` 读不到/超时/字段非法退回同源，不阻断启动。

### 2.3 API 覆盖范围

| 领域 | 端点前缀 | 客户端方法数 | 状态 |
|---|---|---|---|
| 认证 | `/api/v3/auth/*` | 4（loginUrl/localLogin/session/logout） | ✅ 已实现 |
| 空间 | `/api/v3/spaces` `/api/v3/projects` `/api/v3/workspaces` | 5 | ✅ 已实现 |
| RBAC | `/api/v3/memberships` `/api/v3/service-tokens` | 4 | ✅ 已实现 |
| 设置 | `/api/v3/settings/{tenant}/*` | 6 | ✅ 已实现 |
| OIDC | `/api/v3/settings/{tenant}/identity/oidc` | 2 | ✅ 已实现 |
| 注册表 | `/api/v3/registry/*` | 7（entries/revision/health/seed） | ✅ 已实现 |
| 工具路由 | `/api/v3/registry/candidates` + 绑定 | 5（route/bind/evidence/invalidate） | ✅ 已实现 |
| 作业 | `{space}/jobs` | 5（submit/list/get/executions/cancel） | ✅ 已实现 |
| 执行 | `{space}/executions/{id}/*` | 2（metrics/logs） | ✅ 已实现 |
| 事件流 | `{space}/runs/{id}/events` | 2（page/stream SSE） | ✅ 已实现 |
| Canvas | `{space}/runs/{id}/canvas/*` | 7（view/proposals/plan/confirm/rerun） | ✅ 已实现 |
| 设计 | `{space}/designs/*` | 8（CRUD/draft/revision/generate） | ✅ 已实现 |
| 验证任务 | `{space}/designs/{id}/tasks/*` | 6（CRUD/plan-versions/runs） | ✅ 已实现 |
| 运行 | `{space}/runs/*` | 8（submit/list/get/cancel/debug/patch） | ✅ 已实现 |
| 回归 | `{space}/regression/*` | 6（batches/baseline/compare） | ✅ 已实现 |
| ORFS | `/api/v3/implementation/orfs-runs` | 3（submit/list/get） | ✅ 已实现 |
| IDE 设计 | `{space}/designs/*`（IDE Accept） | 18（双草稿/文件/版本/导入/导出/生成） | ✅ 已实现 |
| IDE 验证 | `{space}/tasks/*` + profiles + EDA | 20（工作流/绑定/Plan/Profile/EDA/预检） | ✅ 已实现 |
| IDE 项目 | `/api/v3/projects/{tenant}/{project}` | 3（get/patch/activities） | ✅ 已实现 |

**结论**：API 客户端层覆盖完整，所有 v3 端点均有对应前端方法。IDE v1 契约通过 Accept 分流实现，不与 legacy 命名空间混淆。

---

## 3. 路由与页面审计

### 3.1 路由表（App.tsx）

```
/                          → ProjectsPage（项目列表）
/projects/:tenant/:project → ProjectDetailPage
/designs/:designId         → DesignCanvasPage（结构画布）
/designs/:designId/workflow→ DesignWorkflowPage（验证工作流画布）
/designs/:designId/verify  → DesignVerifyPage（提交预检与运行）
/designs/:designId/files   → DesignFilesPage（Monaco 源码编辑）
/designs/:designId/revisions → DesignRevisionsPage（版本历史与 Diff）
/designs/:designId/overview→ DesignOverviewPage
/workspace                 → WorkspaceFlow（运行/报告/作业/注册表/设置）
```

### 3.2 页面职责

| 页面 | 核心功能 | API 依赖 |
|---|---|---|
| `ProjectsPage` | 项目列表/创建/统计 | `enterprise.spaces` / `createProject` |
| `DesignCanvasPage` | 结构画布（BlockCanvas）+ 右栏 Inspector + 底部工具 | `ideDesigns.*` + `canvasAdvice` |
| `DesignWorkflowPage` | 验证工作流画布（xyflow）+ 节点 Inspector | `ideVerification.*` |
| `DesignVerifyPage` | 预检 → 提交运行 → 状态跟踪 | `ideVerification.verificationPreview` + `workspace.submit` |
| `DesignFilesPage` | Monaco 编辑器 + 文件树 | `ideDesigns.file/putFile/renameFile/deleteFile` |
| `DesignRevisionsPage` | 版本列表 + Diff 查看 + 恢复 | `ideDesigns.revisions/revisionDiff/restore` |
| `WorkspaceFlow` | 路由容器：Overview/Runs/RunDetail/Reports/Registry/Settings | `workspace.*` + `enterprise.*` |

### 3.3 WorkspaceFlow 子路由

`WorkspaceFlow.tsx` 是内部路由容器，按 path 段分发：
- `overview` → 设计概览（`workspace.overview`）
- `runs` → 运行列表（`workspace.runs`）
- `runs/:runId` → 运行详情（`workspace.run` + `agentTrace` + `job`）
- `reports` → 报告列表
- `reports/:runId` → 报告视图（`ReportView.tsx`）
- `registry` → 工具注册表
- `settings` → 租户设置

---

## 4. 画布架构审计

### 4.1 结构画布（Block Diagram）

权威文档：`docs/canvas-architecture.md`。

**分层**：
1. **文档模型**（`lib/blockdiagram/doc.ts`）：`CanvasDoc schema:2`，blocks/nets 按 id Record，确定顺序。
2. **撤销栈**（`history.ts`）：100 步 / 600ms 合并，拖拽抬手才提交一条 `move_blocks`。
3. **空间索引**（`spatial.ts`）：四叉树，按当前 scope 索引。
4. **草稿存储**（`drafts.ts`）：IndexedDB / localStorage / 内存三级降级，旧 v1 只读迁移。
5. **视口/几何**（`viewport.ts` / `render/geometry.ts`）：`screen = world * k + offset`。
6. **渲染**（`render/canvas2d.ts`）：Canvas 2D，WebGL 为显式占位（`UNSUPPORTED`）。
7. **状态层**（`useBlockEditor.ts`）：文档/选择/视口/草稿/Worker 收口。
8. **交互**（`BlockCanvas.tsx`）：指针 → 命令翻译。

**LOD 分级**：6 档阈值（text 0.32 / ports 0.24 / nets 0.16 / labels 0.55 / detail 0.7 / grid 0.18），`FIT_MIN_ZOOM = 0.6` 落在 labels 与 detail 之间。

**已有测试**：`doc.test.ts` / `ops.test.ts` / `history.test.ts` / `drafts.test.ts` / `canvas2d.test.ts` / `useBlockEditor.test.ts` / `BlocksPage.test.tsx`。

### 4.2 验证工作流画布

使用 `@xyflow/react`（原 React Flow）：
- `WorkflowSurface.tsx` 封装 xyflow 实例，支持 MiniMap / Controls / Background。
- 节点类型由服务端 `workflowCapabilities` catalogue 定义，前端不自造节点种类。
- 工作流图 schema:1（nodes + data_edges + control_edges），校验/发布走 IDE v1 契约。

---

## 5. 全局状态与持久化

### 5.1 布局偏好

`useCanvasShell`（`hooks/useCanvasShell.ts`）：
- localStorage 键 `cda.canvas.shell`，存 explorerCollapsed / railCollapsed / railWidth。
- 首次挂载不写盘（只在用户操作后持久化）。
- 写失败如实报告 `remembered=false`，不静默假装已记住。

### 5.2 全屏

`useFullscreenWorkspace`：
- 只认 `document.fullscreenElement`，不认「调用过 API」。
- jsdom / 禁用全屏浏览器返回明确原因，不假装成功。

### 5.3 未保存守卫

`useUnsavedGuard`：React Router `useBlocker` 封装，编辑态离开页面弹确认。

---

## 6. i18n 状态

`I18nContext.tsx` 提供 `useT()` hook，当前只有英语。

**接入情况**：部分页面已使用 `useT()`，但并非所有页面/组件都已完成国际化。硬编码英语字符串仍存在于若干页面。i18n 基础设施就绪，扩展多语言只需添加翻译字典。

---

## 7. 样式系统

- `tokens.css`：设计令牌（CSS 变量），颜色/间距/圆角/阴影。
- `styles.css`：~2000 行全局样式，无 CSS-in-JS。
- 响应式：`max-width` 约束内容区，画布页通过 `.canvas-shell` / `.blocks-body` 全屏铺开。
- 无暗色模式（当前只有亮色主题）。

---

## 8. 构建与测试基线（本轮真实执行）

### 8.1 前端测试

```
npm test -- --reporter=dot
Test Files  75 passed (75)
     Tests  785 passed (785)
  Duration  47.55s
exit=0
```

证据：`scratch/audit-frontend-test.log`。

### 8.2 前端构建

```
npm run build
✓ built in 745ms
exit=0
```

警告（非错误）：
- Monaco chunk > 500 kB（`editor.api-*.js` ~2.7MB）。
- `INEFFECTIVE_DYNAMIC_IMPORT`：`CodeDiff.tsx` 被 `AgentRepairPanel.tsx` 静态导入，又被 `RevisionFileDiff.tsx` 动态导入，动态分割无效。

证据：`scratch/audit-frontend-build.log`。

### 8.3 与 ACCEPTANCE_REPORT 的口径差异

| 指标 | ACCEPTANCE（2026-12-08） | 本轮（2026-12-10） | 说明 |
|---|---|---|---|
| 测试文件数 | 201 suites / 755 tests | 75 files / 785 tests | 新增 30 tests（IDE 契约/画布追加） |
| 构建时间 | 793ms | 745ms | 波动正常 |
| 结论 | PASS | PASS | 一致 |

---

## 9. 发现的问题与风险

### 9.1 低风险（不阻断交付）

| # | 问题 | 位置 | 影响 | 建议 |
|---|---|---|---|---|
| F-1 | Monaco chunk 过大 | `editor.api-*.js` ~2.7MB | 首屏加载慢 | 考虑按需加载或 code-split |
| F-2 | `CodeDiff.tsx` 动态导入无效 | `RevisionFileDiff.tsx` | 分割不生效 | 移除动态 `import()` 或统一静态导入 |
| F-3 | i18n 未全覆盖 | 部分页面硬编码英语 | 多语言扩展需补翻译 | 逐步接入 `useT()` |
| F-4 | 无暗色模式 | `styles.css` / `tokens.css` | 用户体验 | 未来可加 `prefers-color-scheme` 支持 |
| F-5 | `workspace.ts` 无独立测试文件 | — | 回归覆盖依赖集成测试 | 补充 `workspace.test.ts` |
| F-6 | `ideProjects.ts` 无独立测试文件 | — | 同上 | 补充 `ideProjects.test.ts` |

### 9.2 架构风险（需关注）

| # | 风险 | 说明 |
|---|---|---|
| R-1 | `styles.css` 2000+ 行 | 单文件样式维护成本随功能增长上升，可考虑按模块拆分 |
| R-2 | WebGL 渲染器占位 | `render/webgl.ts` 抛 `RendererUnavailableError`，万级块场景仍需 Canvas2D |
| R-3 | 无 Error Boundary 审计 | 未见全局 React Error Boundary 实现，未捕获渲染错误可能白屏 |

---

## 10. 审计结论

**前端架构整体健康**：

1. **API 层完整**：14 个文件覆盖所有 v3 端点 + IDE v1 双契约，传输层统一（CSRF/ETag/幂等键/错误体），运行时校验严格（红线 8 遵守）。
2. **画布实现成熟**：结构画布有完整文档模型/撤销/空间索引/LOD/草稿存储；验证工作流画布基于 xyflow + 服务端 catalogue。
3. **测试基线扎实**：785 tests / 75 files 全绿，API 契约测试覆盖 IDE 双草稿/版本/导入导出/预检。
4. **构建通过**：Vite 生产构建 745ms，仅 Monaco chunk 大小警告（非错误）。
5. **安全边界清晰**：CSRF 内存态 / ETag OCC / 幂等键 / 运行时校验 / 不伪造数字，与 AGENTS.md 红线一致。

**待改进**：Monaco 加载优化、i18n 全覆盖、样式模块化、Error Boundary、补充 workspace/ideProjects 测试。

---

## 附录 A：文件索引

| 类别 | 文件 | 行数 |
|---|---|---|
| API 客户端 | `api/enterprise.ts` | 1706 |
| | `api/workspace.ts` | 524 |
| | `api/ideDesigns.ts` | 633 |
| | `api/ideVerification.ts` | 814 |
| | `api/ideProjects.ts` | 96 |
| | `api/shared.ts` | 122 |
| | `api/canvasAdvice.ts` | 68 |
| | `api/orfs.ts` | 276 |
| | `api/runtimeConfig.ts` | 73 |
| API 测试 | `api/enterprise.test.ts` | ~250 |
| | `api/ideDesigns.test.ts` | ~550 |
| | `api/ideVerification.test.ts` | ~400 |
| | `api/orfs.test.ts` | ~190 |
| | `api/runtimeConfig.test.ts` | ~85 |
| 页面 | `pages/ProjectsPage.tsx` | ~200 |
| | `pages/DesignCanvasPage.tsx` | ~700 |
| | `pages/DesignWorkflowPage.tsx` | ~300 |
| | `pages/DesignVerifyPage.tsx` | ~250 |
| | `pages/DesignFilesPage.tsx` | ~200 |
| | `pages/DesignRevisionsPage.tsx` | ~300 |
| | `pages/DesignOverviewPage.tsx` | ~100 |
| | `pages/WorkspaceFlow.tsx` | ~800 |
| 核心组件 | `components/ProductShell.tsx` | ~150 |
| | `components/SidebarNav.tsx` | ~120 |
| | `components/design/DesignShell.tsx` | ~100 |
| | `components/workflow/WorkflowSurface.tsx` | ~200 |
| | `components/reports/ReportView.tsx` | ~300 |
| | `components/blockdiagram/BlockCanvas.tsx` | ~400 |
| | `components/blockdiagram/useBlockEditor.ts` | ~500 |
| Hook | `hooks/useCanvasShell.ts` | 149 |
| 样式 | `tokens.css` | ~70 |
| | `styles.css` | ~2000 |
