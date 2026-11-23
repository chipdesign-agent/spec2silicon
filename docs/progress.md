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
| 1 | 规范化数据层、补丁 history、四叉树、选择/剪贴板/吸附、分组校验、IndexedDB 草稿 | `web/src/lib/canvas/*` | 旧草稿迁移与既有 64 块上限冲突；补丁逆操作易漏级联 |
| 2 | Renderer 接口 + Canvas 2D、LOD、脏区域、信号配色、基准脚本 | `web/src/lib/canvas/render/*`、`web/src/bench/*` | 10k 规模绘制预算；jsdom 无真实光栅 |
| 3 | 全屏布局、交互、浮层、问题面板、语义树 | `web/src/pages/CanvasPage.tsx`、`web/src/components/rtl-designer/*`、`web/src/App.tsx`、`web/src/styles.css` | 与既有测试契约冲突；键盘与输入框冒泡 |
| 4 | 设计令牌、IDE 视觉、命令面板、截图与对比度 | `web/src/tokens.css`、`docs/design-tokens.md` | 深色/浅色令牌遗漏导致 renderer 取色失败 |

## 阶段 0：基线

- 完成项：`web/` 此前从未入库（`git ls-files web` 为空），本阶段将既有前端源码作为基线提交，
  便于后续阶段独立 diff；写入本文件与 `docs/decisions.md`。
- 未完成项：无。
- 测试：本阶段无代码改动，未运行测试。

## 阶段 1：数据层与空间索引

（待填写）

## 阶段 2：Renderer 与 Canvas 2D

（待填写）

## 阶段 3：全屏布局与交互

（待填写）

## 阶段 4：IDE 视觉

（待填写）

## 收尾

（待填写）
