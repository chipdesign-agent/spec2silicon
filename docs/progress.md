# RTL Canvas v3 进度

分支：`feat/canvas-v3`（不推送、不合并）。设计决策见 `docs/decisions.md`，
架构说明见 `docs/canvas-architecture.md`，视觉规范见 `docs/design-tokens.md`。

## 实施前审计（改造起点）

| 项 | 现状 |
|---|---|
| 渲染 | 自研 SVG：`<svg viewBox="0 0 1200 820">`，块 = `<rect>`+`<text>`+端口 `<circle r=6>`，线 = 三次贝塞尔 `<path>` + marker 箭头。CSS `.designer-canvas { width:100%; height:auto; aspect-ratio:1200/820 }`，画布高度由宽度决定。 |
| 视口 | 无。坐标换算只有 `1200 / rect.width` 一个比例；没有 zoom / pan / fit。 |
| 状态 | 全部在 `CanvasPage` 的 `useState`：`graph, design, source, selectedId, selectedNetId, pending, notice, storageError, armed`。 |
| 数据模型 | `DesignGraph { schema:1, design, modules[], nets[] }`，模块内嵌 `ports[]`；无层级、无折叠。 |
| 编辑 | `lib/rtlDesign.ts` 纯函数：`moveModule / patchModule / removeModule / addPort / removePort / connect / removeNet`；删除块已级联删线。 |
| 撤销 | **没有**；拖拽时每次 `pointermove` 直接替换 graph（若直接接 history 会刷爆步数）。 |
| 校验 | `lintDesign` 逐端口输出 warning（20 条 "no driver" 平铺），`DesignIssue` 只有 `module_id`。 |
| 接线 | click-click 状态机（`pending`），无拖拽预览、无兼容高亮；端口命中半径随 SVG 缩放。 |
| 持久化 | `localStorage`，键 `cda.rtlCanvas.v1.<design>`，`useEffect([graph])` 即时写入。 |
| 布局 | `Shell(TopBar+Sidebar) → main.content(max-width 1180px, padding) → Panel → 三栏 grid`；面板与画布同列，页面整体滚动。 |
| 测试 | Vitest + Testing Library；`rtlDesign.test.ts`（9 例）、`DesignerCanvas.test.tsx`（3 例）；jsdom 已 mock canvas 2d context 与 ResizeObserver。 |

## 阶段计划

| 阶段 | 内容 | 主要文件 | 风险 |
|---|---|---|---|
| 1 | 规范化数据层、补丁 history、四叉树、选择/剪贴板/吸附、分组校验、IndexedDB 草稿 | `web/src/lib/blockdiagram/*` | 旧草稿迁移与既有 64 块上限冲突；补丁逆操作易漏级联 |
| 2 | Renderer 接口 + Canvas 2D（`SymbolDef` 双风格：卡片/原理图，正交路由）、LOD、脏区域、信号配色、基准脚本 | `web/src/lib/blockdiagram/render/*`、`web/src/bench/*` | 10k 规模绘制预算；jsdom 无真实光栅；正交路由与符号库的几何一致性 |
| 3 | 全屏布局、交互、浮层、问题面板、语义树 | `web/src/pages/CanvasPage.tsx`、`web/src/components/rtl-designer/*`、`web/src/App.tsx`、`web/src/styles.css` | 与既有测试契约冲突；键盘与输入框冒泡 |
| 4 | 设计令牌、IDE 视觉、命令面板、截图与对比度 | `web/src/tokens.css`、`docs/design-tokens.md` | 深色/浅色令牌遗漏导致 renderer 取色失败 |

## 阶段 0：基线

- 完成项：`web/` 此前从未入库（`git ls-files web` 为空），本阶段将既有前端源码作为基线提交，
  便于后续阶段独立 diff；写入本文件与 `docs/decisions.md`。
- 未完成项：无。
- 测试：本阶段无代码改动，未运行测试。

## 阶段 1：数据层与空间索引

完成项（`web/src/lib/blockdiagram/`）：

| 模块 | 内容 |
|---|---|
| `types.ts` | `CanvasDoc`（schema:2）：`blocks/nets` 按 id 索引、`block_order/net_order`、`cursor`；块带 `parent_id`/`collapsed`，连线带 `scope_id`。 |
| `doc.ts` | 只读迁移 `docFromLegacy`、严格 `parseDoc`（环/io 父块/深度 8/规模上限一律整张拒绝）、`listBlocks/listNets`、`ancestorPath`、`scopeToLegacy`（AI 请求格式不变，跨层边界线不伪造）。 |
| `ops.ts` | 补丁 Op（8 种，均可逆）：增删块/线、移动、改块、增删端口；删除块/端口把级联线放进同一 Op；`connectionCheck/connectOps` 统一连线判定（位宽不匹配仍连）；剪贴板 id 重映射、网格吸附。 |
| `history.ts` | `{past,future}` 补丁栈，默认上限 100（≥50）；`commit` 支持 `key + 600ms` 合并连续输入；`applyUndo/applyRedo` 返回新文档。 |
| `spatial.ts` | 四叉树（容量 16/深度 8）：`queryRect/queryPoint/contentBounds`；`buildSceneIndex` + `syncSceneIndex` 按 Op 增量更新，邻接表只刷新被移动块相关的线。 |
| `selection.ts` | 单选/多选/线选、`pruneSelection`、`selectionBounds`、`blocksInRect`。 |
| `viewport.ts` | `screen = world*k+offset`、光标锚点缩放、`fitTo`、`visibleWorldRect`、吸附、LOD 阈值表。 |
| `lint.ts` | `lintScope/lintDoc/countIssues/groupIssues` + `syncValidation`（Worker 形状预留）；无驱动/未连接按块聚成一条。 |
| `drafts.ts` | `DraftStore`：IndexedDB 优先，localStorage/memory 降级；带版本信封；v1 只读迁移；读取/写入失败都报错且保留原数据。 |
| `random.ts` / `hotkeys.ts` | 确定性随机图（基准用）；快捷键解析（输入框内不抢键）。 |

未完成项：

- `drafts.ts` 的 400ms 合并窗口在 UI 层（阶段 3）接入；本阶段只提供 `save()`。
- `@xyflow/react` 仍在 `package.json` 中未使用，按约束本轮不动，记录为“待移除”。

测试（`npx vitest run src/lib/blockdiagram`）：9 个文件、67 例全过。覆盖撤销栈（60 步回退、批量逆序、删块连线恢复、输入合并、redo 清空）、四叉树（命中/框选/移动增量/删除清理）、
剪贴板（id 重映射/跨选择线丢弃）、旧草稿迁移与迁移失败保留、写入失败抛出、校验分组与位宽定位。
全量前端测试 43 文件 / 368 例通过；`npm run typecheck` 通过。

## 阶段 2：Renderer 与 Canvas 2D

追加要求（原理图风格）：`SymbolDef` 符号库（`card` / `schematic` 双风格）、正交三段式路由、
交汇点实心节点、总线斜框位宽、单色线条配色、自动布局（拓扑分层，Worker 接口）。

## 阶段 3：全屏布局与交互

（待填写）

## 阶段 4：IDE 视觉

（待填写）

## 收尾

（待填写）
