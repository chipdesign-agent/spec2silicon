 
## P6 前端接线：报告索引改由服务端驱动（2026-12-12）

接续《P6（服务端只读侧）》留下的"前端尚未接入本轮新端点"。本轮只做前端接线，**未改任何 `app/` 文件**，
也未新造服务端能力：接的是已经存在的 `GET …/reports`（游标分页 + 服务端过滤/排序 + 过滤命中总量）。

### 一、改动

| 文件 | 变更 |
|---|---|
| `web/src/api/workspace.ts` | 新增 `ReportItem` / `ReportFilters` / `ReportPage` / `ReportQuery` 类型与 `reports(query, signal)` 方法（`states` 为多值参数、`order`、`limit`、`cursor` 全部按服务端契约拼装） |
| `web/src/components/reports/ReportsList.tsx` | 改为服务端驱动：过滤/排序/翻页全部交给服务；搜索串 300ms 防抖；`Load more` 用 `next_cursor` 续页；计数显示服务端 `total`（过滤命中量）而不是已加载页行数；条件变化时作废上一轮续页结果；只读失败用 `CapabilityNotice` 可见呈现 |
| `web/src/components/reports/ReportComparison.tsx` | 数据源从 `LogicalRunView[]` 换成 `ReportItem[]` + 显式 `scope`（`loadManifest` 需要 scope；`manifest_version` / `manifest_checksum` 直接取索引行） |
| `web/src/pages/WorkspaceFlow.tsx` | `Reports` 页只取设计名单（用于显示名称），报告索引由 `ReportsList` 自己向服务端要；`DesignReportsRoute` 传 `scope` |
| `web/src/pages/DesignRunsPage.tsx` | `DesignReportsPage` 改为服务端 `design_id` 收窄，不再请求 `runs` / `overview` 后本地筛 |
| 测试 | `ReportView.test.tsx`（比较与过滤两条改为服务端口径）、`WorkspaceFlow.test.tsx`（报告列表与 503 两条）、`DesignRunsPage.test.tsx`（设计级报告两条 + `mount` 传 scope） |

### 二、顺带消除的两条旧限制（此前在 UI 上明说"不是完整索引"）

1. All Reports：原"Search, state filtering and sorting apply only to loaded reports." /
   "At most 100 recent runs are loaded; this is not a complete historical index."——现在是服务端全量索引上的过滤与翻页。
2. 设计级 Reports：原"收窄发生在浏览器…只覆盖最近 100 条里的本设计 Run"（《P2》记录的服务端缺口）——
   现在按 `design_id` 在服务端收窄，页面不再需要窗口说明。

### 三、门禁（Windows 侧 `web/`，本轮真实输出）

| 命令 | 结果 |
|---|---|
| `npm run test` | **82 files / 843 tests passed**，52.01s |
| `npm run build` | **exit 0**（仅既有 chunk 体积告警） |
| `npm run typecheck` | **exit 2，23 条**——与本轮改动前逐条相同（`ideProjects.test.ts` 9 / `workspace.test.ts` 13 / `ErrorBoundary.test.tsx` 1），本轮改动零新增类型错误 |

定向复跑：`ReportView.test.tsx` + `WorkspaceFlow.test.tsx` + `DesignRunsPage.test.tsx` = **38 passed**。

### 四、边界（不得当作 P6 通过）

- **子资源 UI 未接**：`…/reports/{id}/testcases|formal|synthesis|coverage|mutation|waveform|waveform/window` 服务端已就位，
  本轮**没有**加对应客户端方法（避免留下无使用者的死契约），报告页仍不显示结构化 testcases / formal / synthesis / 波形窗口。
- **未做实机浏览器验收**：只有 typecheck / Vitest / build；游标续页、搜索防抖与 `total` 口径目前是 jsdom 级证据。
- Coverage / Mutation 仍只有可用性口径（P8 范围），报告页不会显示任何覆盖率或变异数字。
- 未 commit（HEAD 仍为 `fbaffea`）；未改后端、Schema、迁移与历史数据。
