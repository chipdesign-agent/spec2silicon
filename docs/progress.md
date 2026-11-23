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
交汇点实心节点、总线斜杠位宽、单色线条配色、自动布局（拓扑分层，Worker 接口）。

完成项：

| 模块 | 内容 |
|---|---|
| `render/types.ts` | `RenderScene`（doc/scope/index/viewport/selection/hover/issues/style/palette/showGrid）、`Renderer` 接口（`flush`/`hitTestBlock`/`hitTestNet`/`hitTestPort`/`invalidate`/`setScene`/`setSize`/`dispose`）、`Palette`、`SymbolStyle`。 |
| `render/metrics.ts` | 设计令牌形状的度量：块宽、端口行高、引脚长度、线宽/总线宽、斜杠长度、路由间距、字号；绘制代码只读度量，不写死尺寸。 |
| `render/symbols.ts` | `SymbolDef` 双风格：`card`（圆角卡片 + 标题栏 + 边缘端口）与 `schematic`（AND/OR/NOT/XOR/NAND/NOR 标准门、Mux 轮廓、方框、时钟三角、框内端口名、取反气泡）。名称推断门类型，显式 `gate` 只对 logic 生效。 |
| `render/geometry.ts` | `slotRect`/`portAnchor`/`pinPoint`（引脚外端与风格无关：输入左、输出右）、`wireShape`/`wireEnds`/`wirePoints`/`wireMidpoint`/`wirePointAt`/`wireDirection`/`distanceToWire`；命中与绘制共用同一条几何。 |
| `render/routing.ts` | `orthogonalRoute`（H-V-H 三段、同 y/同 x 单段、反向/过近向右绕 gap）、`routeAll`（Worker 形状）、`junctionPoints`（≥3 条路径共享端点才画点）、线段距离函数。路由为独立纯模块，后续可替换为避障并搬进 Worker。 |
| `render/palette.ts` | 从 CSS 变量读取 `--canvas-*` / `--kind-*` / 字体；缺失时回退 Canvas/CanvasText 系统色。渲染文件没有十六进制色值。 |
| `render/canvas2d.ts` | rAF 合批 + 脏区域裁剪 + DPR 缩放；LOD（完整 → 方框 → 色块；`LOD.nets` 以下连线批量成一条路径的直线，避免两万次 stroke）；总线斜杠 + `name[msb:lsb]` 延迟到块之后绘制并沿弧长避开块体；原理图时钟线虚线；选中/悬停/错误/时钟/复位用色，其余单色。 |
| `render/webgl.ts` | 同接口占位：所有方法返回 `not-implemented` 或不绘制，证明接口可替换。 |
| `layout.ts` | `layeredLayout`：Kahn 拓扑 + 最长路径分层（输入 0 层、输出压到末层、跨层边界输出），环用有限轮松弛兜底；返回 `positions/layers/cycles/width/height`，`layoutMoves` 生成可撤销补丁。 |
| `worker/` | `TaskKind = layout|lint|route`；`computeTask` 重载 + `dispatchTask` + `createLocalTaskRunner` / `createWorkerTaskRunner`（8s 超时，失败/超时回退本地并停用）。 |
| `web/bench.html` + `web/src/bench/*` | 1k/5k/10k 基准页：生成/序列化/解析/索引/布局/撤销 + 双风格 × 4 档缩放全量重绘、平移、缩放动画、400 次块/线/端口命中、四叉树框选；结果写 `<pre id="report">` 与 `window.__BENCH__`，动作只读不编造。 |
| `web/schematic.html` + `web/src/bench/schematic.ts` | 验收页：FIFO 模板（17 块 / 28 线）→ `layeredLayout` → 原理图渲染；`?style=card` 切风格。 |

未完成项：

- 原理图路由第一版不做避障（按需求），长时钟分配线会从块体下方穿过；接口已预留 Worker 替换点。
- 极小缩放（< `LOD.nets`）时不区分总线粗细与时钟/复位颜色，只保留选中/悬停/错误上色。
- `hitTestNet` 在 0.05 缩放、2 万线时约 2–3.6ms/次：网的 AABB 很长导致候选过多，阶段 3 需按段索引细化。
- `@xyflow/react` 仍在 `package.json` 中未使用，按约束本轮不动，记录为“待移除”。

测试：`npx vitest run src/lib/blockdiagram/render src/bench src/lib/blockdiagram/layout.test.ts src/lib/blockdiagram/worker`
8 个文件 78 例全过（符号库 13、几何 13、路由 13、渲染 15、调色板 4、布局 6、Worker 7、基准场景 7）；
全量 `npm test` 51 文件 446 例通过；`npm run typecheck` 通过。工程无 lint 脚本（package.json 只有 dev/build/preview/typecheck/test）。

验收截图：`docs/screenshots/phase2-fifo-schematic.png`（HeadlessChrome 1560×1010，原理图风格）：
输入 clk/rst/din[7:0]/wr_en/rd_en 在左，输出 dout[7:0]/full/empty 在右，连线为水平/垂直折线，
总线带 `din[7:0]`、`q[3:0]`、`wdata[7:0]`、`rdata[7:0]` 等位宽标注，clk 线为虚线，rst 不画虚线。

性能基准（原始数据 `docs/bench-phase2.json`）：HeadlessChrome 157（`--disable-gpu`，软件光栅）、
Windows、`hardwareConcurrency = 24`、DPR 1、画布 1600×900、每档缩放 12 帧、平移/缩放动画各 16 帧、
命中 400 次。可复现命令：

```
cd web; npm run dev   # 另一个终端
& "C:\Program Files\Google\Chrome\Application\chrome.exe" --headless=new --disable-gpu `
  --window-size=1620,1400 --dump-dom "http://127.0.0.1:5173/bench.html?frames=12"
```

| 规模（块/线） | 生成 | 序列化 | 解析 | 建索引 | 分层布局 | JSON |
|---|---|---|---|---|---|---|
| 1k / 2k | 9.3ms | 3.5ms | 5.8ms | 4.8ms | 2.7ms | 1.27MB |
| 5k / 10k | 24.3ms | 14.7ms | 15.4ms | 20.7ms | 8.8ms | 6.38MB |
| 10k / 20k | 73.9ms | 45.8ms | 44.4ms | 41.1ms | 32.7ms | 12.8MB |

全量重绘 p50 / p95（ms），括号内为视口内块数/线数：

| 规模 | 风格 | 1x (30/279) | 0.4x (180/977) | 0.2x (696/2875) | 0.05x (9190/19898) | 平移 p50/p95 | 缩放动画 p50/p95 |
|---|---|---|---|---|---|---|---|
| 1k | 卡片 | 1.5 / 12.9 | 1.8 / 3.1 | 2.9 / 3.5 | 0.9 / 1.4 | 1.7 / 2.3 | 2.4 / 4.1 |
| 1k | 原理图 | 1.2 / 3.6 | 2.0 / 4.3 | 2.8 / 3.3 | 0.9 / 1.0 | 2.6 / 9.9 | 2.0 / 3.0 |
| 5k | 卡片 | 2.1 / 5.1 | 2.2 / 2.7 | 2.9 / 4.8 | 3.7 / 4.5 | 1.8 / 14.2 | 2.4 / 7.0 |
| 5k | 原理图 | 1.9 / 2.8 | 1.9 / 3.1 | 2.8 / 3.7 | 3.4 / 4.4 | 2.6 / 4.2 | 3.1 / 7.0 |
| 10k | 卡片 | 4.3 / 7.2 | 3.1 / 4.7 | 6.3 / 8.3 | 12.6 / 16.1 | 4.6 / 6.0 | 7.5 / 27.8 |
| 10k | 原理图 | 9.6 / 11.8 | 5.7 / 9.1 | 11.8 / 13.5 | 19.3 / 22.1 | 11.1 / 12.7 | 6.1 / 29.8 |

命中测试（0.05 缩放，400 次随机点，命中块/线/端口）：10k 卡片 335/347/356、原理图 335/346/356；
块命中 3.3–3.5µs、端口命中 16.5–34.5µs、线命中 2057–3648µs（见未完成项）、四叉树框选 0.1ms。

早期实测（未批量描边、且未缓存引脚锚点）在 10k@0.05 为 203–1163ms；改为“直线退化 + 单路径批量
描边 + `pinPoint` 不构建 SymbolDef”后降到 12.6–19.3ms，是本次最重要的性能修正。

## 阶段 3：全屏布局与交互

（待填写）

## 阶段 4：IDE 视觉

（待填写）

## 收尾

（待填写）
