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

完成项：

| 模块 | 内容 |
|---|---|
| `components/blockdiagram/useBlockEditor.ts` | 状态与命令层：文档、撤销栈、草稿（400ms 防抖）、校验（250ms 防抖）、视口、选择/悬停、连线 pending、Worker 布局（`createWorkerTaskRunner`，失败回退本地）。所有编辑走「构造 Op → applyOps → syncSceneIndex → history.commit」；拖拽中 `moveLive` 只更新文档，抬手 `commitMove` 提交一条 `move_blocks`；删除块前用 `withDescendants` 展开后代，避免 `parent_id` 悬空。 |
| `components/blockdiagram/BlockCanvas.tsx` | Canvas 2D 挂载 + `ResizeObserver` 尺寸 + `readPalette` 调色板（`MutationObserver` 跟随主题/令牌变化）+ 指针交互：端口命中优先（点击式连线，output→input，Esc 取消）、块拖动、线选择、空白框选（overlay `div`，不用 SVG）、空格/中键/右键平移、非 passive 滚轮缩放（指针锚点）、双击进入子图/空白适配、`resolveHotkey` 快捷键（Ctrl+Z/Y/A/C/V/D、F、±、Esc）。悬停命中经 `requestAnimationFrame` 合并。 |
| `components/blockdiagram/SemanticTree.tsx` | 当前 scope 的层级树：展开子图（本地 UI 状态）、点选、双击居中、`↳` 进入子图、每块问题计数与 collapsed 徽章。 |
| `components/blockdiagram/BlockInspector.tsx` | 块/线/多选检查器：名称、位宽、深度（fifo/memory）、备注、折叠、端口增删、居中/复制/删除；数值输入用本地文本状态，避免 clamp 把清空重输的中间态弹回去；线视图显示两端 `block.port` 与删除。 |
| `components/blockdiagram/IssuePanel.tsx` | `groupIssues` 分组展示本地结构检查，点击定位块/线；显式声明「不是仿真/综合/形式结论」。 |
| `components/blockdiagram/CanvasToolbar.tsx` | 设计切换、加块/输入输出引脚、撤销/重做、自动布局、模板/清空（两步确认）、导出 JSON、`schematic\|card` 风格、网格、缩放/适配、子图面包屑。 |
| `pages/BlocksPage.tsx`、`App.tsx`、`styles.css` | 全屏工作台（工具条 / 语义树 / 画布 / 检查器+问题 / 状态栏），`?design=` 与 URL 同步；`/canvas` 指向新页，旧 `CanvasPage` 保留在 `/canvas/legacy`；`main` 在画布路由加 `content-blocks` 去掉 1180px 限宽。状态栏显示草稿状态、scope 内块/线数、缩放与保存错误。 |
| `web/vite.config.ts` | `build.rollupOptions.input` 显式声明 `index/schematic/bench` 三入口，容器 `scripts/serve_web.py` 托管 `web/dist` 时演示页不再回退成 SPA 404。 |

未完成项：

- `hitTestNet` 仍是整条网的 AABB（阶段 2 遗留），0.05 缩放、2 万线时约 2–3.6ms/次；阶段 4 之后再按线段索引细化。
- 初始适配在 1600×900 下约为 32%，恰在 `LOD.text`（0.32）边界，块名不显示，需要放大才能看到；尚未做「最小可读缩放」策略。
- 跨层端口推广不做（子图内可以用父块端口作为边界，但不自动生成）；剪贴板只在内存，刷新即失效。
- 草稿读取没有超时兜底：IndexedDB 被其他标签页阻塞时状态栏会停在 loading；真实浏览器实测正常（`draft saved`），仅在 `--virtual-time-budget` 的 headless 截图中冻结。
- `@xyflow/react` 仍在 `package.json` 中未使用，按约束本轮不动。

测试：

- 新增 `web/src/pages/BlocksPage.test.tsx`（3 例）：全屏画布+语义树+模板计数、加块与撤销、从语义树选中块后检查器显示名称与 `Ports (7)`。
- `npm run typecheck` 通过；`npm test` 52 文件 / 449 例全过；`npm run build` 成功（main 493.61kB、editor 2.70MB 惰性块、worker 6.99kB）。

部署与验证（Docker `cda-app-web`，8080）：

- `web/dist` 用最新源码重建后 `docker restart cda-app-web`（容器宿主仓库只读挂载，`serve_web.py` 直接读 dist，无需重建镜像）。
- Chrome headless 截图：`scratch/live-8080/canvas.png`（1600×900，32%，整图与工具条/语义树/状态栏）、`scratch/live-8080/canvas-wide.png`（2560×1400，77%，块名、端口名、位宽标注与正交连线可见）。
- 真实浏览器操作验证：状态栏为 `draft saved`、点击语义树 `write_ptr` 后检查器显示 `Reg`/`write_ptr`/`Ports (4)`（d、clk、rst、q）、连点 `+` 缩放到 173%、未编辑时 Undo 禁用且提示 `Nothing to undo`、控制台无报错。

## 追加需求排期（阶段 4 期间插入）

评审提出 A/B/C 三类追加项。阶段 3 已提交（`5cb28f6`）且前端测试全绿，满足“不打断”前提，
因此全部插入阶段 4 的提交序列：不新增阶段，不重做已验收内容。

| 插入项 | 计划提交 | 排期理由 / 依赖 |
|---|---|---|
| A2 初始适配与 Fit（最小可读缩放、超长块名省略号 + tooltip） | `phase-4a` | 与阶段 4 的视口同一批文件；FIFO 初始可读是阶段 4 截图的前置条件 |
| A3 草稿读取超时兜底 | `phase-4a` | 只改 `useBlockEditor` 的加载路径，与 A2 同文件，合并提交避免重复改同一处 |
| 平移失效修复（滚轮平移、拖拽平移） | `phase-4a` | 阶段 3 实测缺陷：`viewportRef` 未随 `setViewportState(fitTo(...))` 同步，属视口问题 |
| 设计令牌 `tokens.css` + `docs/design-tokens.md`、`docs/canvas-architecture.md` | `phase-4a` | 阶段 4 主线；B2/B3/B5 的颜色都依赖它，必须先落地 |
| A1 AI 建议面板（未选中入口、选中后上下文/快捷问题/提问框、工具条与右键聚焦） | `extra-a1` | 独立组件，无依赖；单独提交便于“丢失即失败”的测试定位 |
| B6 全屏沉浸 + 返回控制台 + Esc 退出 + 语义树图标栏 | `phase-4b` | B6 要求“已列入主线则并入主线”；属布局，不依赖 B1–B5 |
| B1 引脚与端口名/位宽（SymbolDef 几何） | `extra-b1` | 改变 SymbolDef 与引脚几何，必须先于 B2/B4/B5 |
| B3 块类型视觉区分（时钟三角、标题条与图标） | `extra-b3` | 与 B1 同属符号几何；不新增门符号，已有 AND/OR/Mux 复用 |
| B2 总线位宽标注 + 交汇连接点（含 card 风格） | `extra-b2` | 依赖 B1 的引脚几何；只改绘制 |
| B4 连线通道错开（共享走线区间分配通道） | `extra-b4` | 依赖 B1 的端点几何；只改路由与绘制 |
| B5 选中联动高亮 + 悬停网名 tooltip | `extra-b5` | 依赖 B4 的通道（高亮沿同一条路径）与 B1 的端口名 |
| 命令面板（Ctrl/Cmd+K） | `phase-4c` | 阶段 4 原有内容；`hotkeys.ts` 已解析该组合，`BlockCanvas` 的 case 为空 |
| 截图（深浅初始、选中块含检查器+AI、放大端口）、对比度、基准复跑、专业度自检表 | `phase-4d` | 收尾证据；基准必须等 B1–B5 全部完成后重跑 |
| C1 Yosys 只读综合结构图 | 不实施 | 需改后端与执行层（要求单独分支），本轮画布阶段不做。设计要点仅记录：沙箱内 `--network=none` 跑 Yosys JSON → netlistsvg → 运行详情页只读展示，标注“由综合结果生成，非手绘”，带超时、输出大小上限且响应不含服务器路径 |

执行顺序（依赖优先，插入项各自单独提交）：

`phase-4a` → `extra-a1` → `phase-4b` → `extra-b1` → `extra-b3` → `extra-b2` → `extra-b4` → `extra-b5` → `phase-4c` → `phase-4d`。

- 每个 `extra-*` 只暂存该插入项涉及的文件；工作区中的 v3 企业平台改动一律不混入。
- 单提交目标 ≤ 约 1000 行；某项连续 3 次验收不通过则回滚该项、在此记录原因并跳过，不影响主线。
- 追加项完成后重跑 10k 基准，若相对阶段 2 数据明显退化，需写明原因与处理。

## 阶段 4：IDE 视觉

（进行中：提交序列见上方“追加需求排期”；各项哈希见阶段末汇报表）

### phase-4a：设计令牌 + 可读适配 + 平移修复 + 草稿超时（含 A2、A3）

提交：只暂存画布相关文件（v3 企业平台改动未混入）；哈希见阶段末汇报表（哈希只能在提交后才能确定，避免自引用）。

完成项：

| 模块 | 内容 |
|---|---|
| `web/src/tokens.css`（新增） | 画布令牌唯一来源：`--canvas-bg/block/stroke/title/wire/bus/clock/reset/selection/grid(-major)` 与 8 组 `--kind-<kind>-bg/fg`；`:root` 浅色 + `prefers-color-scheme: dark` + `:root[data-theme=light\|dark]` 显式覆盖；在 `main.tsx` 于 `styles.css` 之前引入。|
| `lib/blockdiagram/viewport.ts` | `FIT_MIN_ZOOM = 0.6`；`fitTo(content, size, padding, minZoom)` 支持可读性下限（内容超视口时保持比例并居中，其余交给平移）；新增 `fitToReadable()`。|
| `components/blockdiagram/useBlockEditor.ts` | ① 视口统一入口 `setViewport()`（同时写 `viewportRef` 与 state）与 `fitViewport()`；替换 `replaceDoc` / 加载 effect / `setScope` / `setViewportSize` / `fitToContent` / `runLayout` 里绕过 ref 的 5 处 `setViewportState(fitTo(...))`——这是“只能缩放、拖不动”的根因。② A3：草稿读取 3s 超时降级（不卡 loading），迟到的草稿在用户未编辑时仍被采纳，避免自动保存覆盖用户数据；新增 `BlockEditorOptions{store, loadTimeoutMs}` 便于测试注入。|
| `components/blockdiagram/BlockCanvas.tsx` | 平移改为“上一次位置 → 当前位置”的增量（原来用起点位移导致加速漂移）；滚轮默认平移、`Ctrl/⌘ + 滚轮` 缩放；平移时 `grabbing` 光标；A2 悬停块显示完整名称 tooltip；底部常驻导航提示。|
| `web/src/styles.css` | 新增 `.blocks-nav-hint`、`.blocks-tooltip`，颜色全部取现有令牌。|
| 文档 | `docs/design-tokens.md`（令牌分组/主题切换/约束）、`docs/canvas-architecture.md`（分层、视口不变量、LOD、渲染顺序、草稿加载）。|

A2 验收：

- 初次加载与 `Fit`/`F` 都走 `fitToReadable()`，1600×900 下 FIFO 模板为 60%（不再是 32%），块名不再被省略号截断（已有截图 `scratch/phase4a/canvas-1600.png`）；最右侧块在当前 820px 画布宽度下仍被视口边缘裁掉一部分，待 `phase-4b` 收起控制台侧栏/收窄语义树后消除。
- 图宽超出视口时不再继续缩小：保持 60% 居中，两侧由平移补齐。
- 超长块名仍按可用宽度截成省略号，悬停显示全名 tooltip。
- 单测：`fitToReadable` 对 FIFO 模板在 1440×900 / 1280×720 下 `k ≥ FIT_MIN_ZOOM` 且 `k ≥ LOD.labels`；超宽内容在 floor 处居中；无 floor 时 `fitTo` 行为不变；平移从适配后的视口起算且 `k` 不变。

A3 验收：

- `saveState` 超时后离开 `loading`，`saveError` 为空，`notice` 说明存储未响应；模板仍可用。
- 迟到草稿在用户未编辑时替换模板（单测 `adopts a late draft when the user has not edited the template yet`）。
- 注：`--virtual-time-budget` 的 headless 截图会冻结 IndexedDB，因而截图中会看到超时提示；真实浏览器中草稿正常读取（状态栏 `draft saved`）。最终验收截图改用真实浏览器。

测试：

- `npm run typecheck` 通过；`npm test` 53 文件 / 455 例全过（新增 6 例：viewport 3、useBlockEditor 3）；`npm run build` 成功（main 494.35kB、editor 2.70MB、styles 58.53kB）。

### extra-a1：AI 建议面板可见性（A1）

背景：旧 `/canvas/legacy` 页有 `AdvicePanel`，新的 `BlocksPage` 从未接入，因此截图中右侧只有 Inspector + Local checks，不是重构丢失。

完成项：

| 模块 | 内容 |
|---|---|
| `components/blockdiagram/AiPanel.tsx`（新增） | 右侧 AI 评审面板：未选中块时显示入口说明 + 禁用输入框；选中块后显示“Context sent”说明、四个快捷问题、提问框与 Ask AI；请求体与原 `AdvicePanel` 完全一致（design / focus_module_id / question / modules / nets，`POST /v2/canvas/advice`），未改后端契约；503/404/502/422/401 错误文案沿用旧面板，结果附 provenance/disclaimer，并在面板内声明“模型输出，不是仿真/lint/形式结果”。|
| `focusSignal` 机制 | `BlocksPage` 维护自增信号，工具条 `Ask AI` 与右键菜单均会自增；面板收到新值后聚焦提问框（无选中块时聚焦面板本身，不伪造可输入状态）。|
| `BlockCanvas.tsx` | 右键短按（位移 < 4px）弹上下文菜单：“Ask AI about <block>”并先选中该块；右键拖动仍是平移，两者不冲突；Esc 关闭菜单。|
| `CanvasToolbar.tsx` | 新增 `Ask AI` 按钮（可访问名 “Ask AI about the selected block”，与面板内的提交按钮区分）。|
| `styles.css` | `.blocks-context-menu`、`.blocks-ai` 紧凑排版，颜色均取自令牌。|

A1 验收：

- 右侧栏在未选中/选中两种状态下均可见：入口说明、Context sent、快捷问题、提问框、Ask AI、免责声明（截图 `scratch/phase4a/ai-panel.png`，未选中态；选中态与深浅色终稿在 `phase-4d` 用真实浏览器重拍）。
- 工具条与右键菜单能聚焦提问框；“丢失即失败”的组件测试：`BlocksPage.test.tsx` 新增一例，断言面板可见、入口文案、禁用→可用状态、快捷问题与焦点。

测试：`npm run typecheck` 通过；`npm test` 53 文件 / 456 例全过；`npm run build` 成功。

### phase-4b：沉浸式外壳 + 返回控制台 + Esc 退出 + 语义树图标栏（B6）

完成项：

| 模块 | 内容 |
|---|---|
| `web/src/App.tsx` | `/canvas` 进入沉浸模式：不渲染 `TopBar`/`SidebarNav`，外壳类 `shell-body-full`，主区域直接占满视口。API 不可达时（`health.error !== null`）退回普通外壳，`TokenGate` 的错误页仍可通过顶栏品牌链接离开，避免进入无出口的白屏。|
| `CanvasToolbar.tsx` | 第一组最左新增 “← Console” 链接（可访问名 `Back to console`，`<Link to="/">`），URL 可直达、可右键新标签打开；工具条组改为 `flex: 0 0 auto`，窗口变窄时整组换行而不是把右侧按钮裁出视口。|
| `BlockCanvas.tsx` | 新增 `onExit`；Esc 改为分级：右键菜单打开 → 关菜单；起线中 → 取消起线；有选中块/网 → 清空选择；都没有 → 退出沉浸画布回控制台。输入框聚焦时 `resolveHotkey` 返回 null，编辑器里按 Esc 不会误退。|
| `SemanticTree.tsx` | 新增 `collapsed` / `onToggleCollapse`：展开态标题行带“◂”折叠按钮；折叠后为 56px 图标栏（每块一个 kind 角标，`aria-label`/`title` 为块名，点击选中、双击居中，另有“▸”展开按钮）。左栏默认宽度 248px → 208px。|
| `BlocksPage.tsx` | `useNavigate` 注入 `onExit`；`treeCollapsed` 状态切换 `.blocks-body-tree-collapsed` / `.blocks-rail-collapsed`。|
| `styles.css` | `.content-blocks` 改为 `height: 100vh`（沉浸模式无顶栏）；`.shell-body-full`、`.blocks-body-tree-collapsed`（56px 左栏）、`.blocks-rail-collapsed`、`.blocks-back-link`、`.blocks-tree-toggle`、`.blocks-icon-rail`/`.blocks-icon-btn(-active)`，颜色全部取自令牌。|
| 测试 | `BlocksPage.test.tsx` 新增 3 例：返回控制台链接存在且点击后到达 `/`；折叠为图标栏后点名仍能选中并联动检查器、再展开恢复；Esc 先清空选择（检查器消失）再第二次才离开画布。|

B6 验收：

- 沉浸模式实测（CDP，1600×900）：页面 `1600×900`、`scrollWidth` 1600（无横向溢出），左栏 208、画布 1072、右栏 320；右栏 AI 面板内容 `1291..1590`，无遮挡。
- “← Console” 位于工具条 (12,11)，点击后 `location.pathname` 变为 `/`；Esc 分级由组件测试覆盖。
- 语义树折叠后左栏 56px，画布宽度 1072 → 1232（截图中整张 FIFO 图可见）；展开/折叠按钮均有可访问名。
- 截图：`scratch/phase4b/tree-collapsed-dark-1600.png`（图标栏）、`scratch/phase4b/initial-dark-1600.png`（沉浸初始）、`scratch/phase4b/selected-block-dark-1600.png`（选中块 + 检查器 + AI 上下文）、`scratch/phase4b/initial-light-1600.png`。终稿截图在 `phase-4d` 按 `docs/screenshots/` 要求重拍。

已知边界（A2 与 B6 的组合）：FIFO 模板内容包围盒约 2050 世界单位宽，在 1600 宽 + 双栏展开时，60% 的可读下限会让内容比 1072px 画布宽约 158px，初始视图两端各裁掉约 79px（左侧 5 个输入引脚半露、右侧 3 个输出引脚在视口外）。这是 A2“太大时先保证可读、允许平移”的既定退化路径：折叠语义树（画布 1232）或窗口 ≥ 1900 宽时 17 个块全部可见（`scratch/phase4b/immersive-1920.png`）。不通过继续缩小来“凑全景”，否则块名会重新出现 `storage_…` 截断（42% 实测）。

测试：`npm run typecheck` 通过；`npm test` 53 文件 / 459 例全过（新增 3 例）；`npm run build` 成功（main 502.26kB、editor 2.70MB）。

### extra-b1：引脚与端口名/位宽（B1）

核对结论：B1 的“引脚短线 + 端口名 + 位宽 + 三级 LOD + 几何来自 `SymbolDef`”在阶段 2–3 已经落地，本次是补缺口 + 把验收固化成渲染测试，不重写符号库。

完成项：

| 模块 | 内容 |
|---|---|
| `render/canvas2d.ts` | 抽出 `drawPortNames()`：方框类符号仍把端口名写在体内、与引脚同一行；**门符号（`portInside === false`）此前只画引脚不写名字**，现在把名字写在主体外侧的引脚线上方，并用背景色描边压住穿过的线，保证放大后每个块都能直接读出端口名。|
| `render/canvas2d.test.ts` | `makeRenderer()` 支持注入自定义 `CanvasMetrics`；新增 6 例覆盖 B1 的三个 LOD 级别、引脚几何来源与门符号端口名。|

B1 验收：

- 放大后无需选中即可读端口名与位宽：`storage_array` 实测读出 `we`、`waddr[3:0]`、`wdata[7:0]`、`re`、`raddr[3:0]`、`clk`、`rdata[7:0]`；`write_ptr` 读出 `d[3:0]`、`clk`、`rst`、`q[3:0]`（截图 `scratch/phase4b/ports-zoom-dark-1600.png`，104%）。
- 三级 LOD 各有一个渲染测试：`k = 1` → 块名 + 端口名/位宽；`k = 0.4`（`block`）→ 只保留块名，端口名隐藏但端口仍可命中；`k = 0.15`（`solid`）→ 只有色块，不写文字也不描边框。
- 引脚几何不由渲染代码硬编码：测试按 `symbolFor()` 的 `body.x` / `body.width` 与 `block.x` / `blockWidth` 校验引脚短线的两端；换一组 `metrics.pinLength` 后，同样的断言跟着变（30 而不是 14）。
- 门符号复用既有 AND/OR/XOR 轮廓，不新增符号；端口名写在主体外侧（`a[7:0]`、`y[7:0]`）。

测试：`npm run typecheck` 通过；`npm test` 53 文件 / 465 例全过（新增 6 例）；`npm run build` 成功（main 502.xxkB）。

### extra-b3：块类型视觉区分（B3）

完成项：

| 模块 | 内容 |
|---|---|
| `render/canvas2d.ts` | 原理图方框改用 `palette.kind[kind].fill/stroke`（即 `--kind-*-bg/fg` 令牌）填充与描边；新增 `drawKindHeader()`：块名与端口区之间画一条 kind 色分隔线（标题条），并在右下角贴一个跨在底边上的 kind 色小标签（`REG/CNT/RAM/FIFO/IN/OUT/&`，IO 按 `io_direction` 显示 IN/OUT）；门/Mux 仍用标准单色轮廓、不加标签。|
| `render/canvas2d.test.ts` | recording context 改为同时记录属性赋值（`set:fillStyle`/`set:strokeStyle`），新增 3 例：类型标签齐全且颜色来自 kind 令牌、0.4 倍仍着色但不写标签、门/Mux 不画类型标签。|
| `docs/decisions.md` | D16：B3 修正 D13 的“原理图单色”约定（只给方框着色，连线/引脚/门仍单色），并说明标签为什么不放标题行。|

B3 验收：

- 类型可辨（CDP 实测 104%）：`storage_array` 金色 + `RAM`，`write_ptr`/`read_ptr`/`dout_reg` 紫色 + `REG`，`count` 绿色 + `CNT`，`full_logic`/`empty_logic` 灰色 + `&`；IO 块蓝色 + `IN`/`OUT`。截图 `scratch/phase4b/ports-zoom-dark-1600.png`、`scratch/phase4b/initial-light-1600.png`。
- 寄存器时钟三角保留（既有渲染测试继续通过）；门和 Mux 复用既有 AND/OR/XOR/Mux 轮廓，没有新增符号；颜色全部来自 `readPalette()` 读取的 kind 令牌，渲染代码没有新增色值字面量。
- 60% 适配比例下 FIFO 模板 17 个块名不被类型标签挤短（标签常驻底边，不占标题行宽度），`storage_array` 仍完整可读。

测试：`npm run typecheck` 通过；`npm test` 53 文件 / 468 例全过（新增 3 例）；`npm run build` 成功。

### extra-b2：总线与连接点（B2）

核对结论：B2 的三项能力在阶段 2–3 已实现（总线粗线 + 斜杠位宽标注、`junctionPoints()` 只在三条及以上线共享端点时画点、`lintScope` 的 `net-width` 错误让线标红），本次不重写，只补渲染层验收。

完成项：

| 模块 | 内容 |
|---|---|
| `render/canvas2d.test.ts` | 新增 3 例：多比特线用 `busWidth` + 总线色 + `din[7:0]` 标注；位宽不匹配（`lintScope` 报 `net-width`）时线用 `palette.error` 描边；三条线共享同一端点画 1 个实心节点、两条时 0 个。|

B2 验收：

- 总线：`width > 1` 的线用 `busWidth`（3px）、总线色，并带斜杠 + `name[msb:lsb]`；斜杠与文字的落笔点沿弧长避开块体（已有 `busLabelAnchor`）。
- 连接点：只在三条及以上线共享端点（端口/分支点）时画实心点；仅交叉、或一条线结束在另一条线中段但不共享端口时不画（`routing.test.ts` 与本次渲染测试双重覆盖）。card 风格不额外画点：那里的共享端点就是端口圆点，再画一个没有新信息。
- 位宽不匹配：`lintScope` 产出 `net-width` 错误，渲染器把该网标成 `--canvas-error` 色（截图与问题面板一致）。
- 截图：`scratch/phase4b/b2-junction-dark-1600.png`、`scratch/phase4b/b2-junction-light-1600.png`（86%，平移后 `clk/rst/wr_en/rd_en` 的扇出点均可见实心节点，`din[7:0]` 总线更粗）。

测试：`npm run typecheck` 通过；`npm test` 53 文件 / 471 例全过（新增 3 例）。

### extra-b4：连线可读性（B4）

完成项：

| 模块 | 内容 |
|---|---|
| `render/routing.ts` | `RouteOptions` 增 `offset`（只平移竖直段）；抽出 `routeMidX()`，路由与通道分配共用同一套 midX 规则。|
| `render/geometry.ts` | `wireShape()` 增可选 `offset`；新增 `channelOffsets()`：只处理 schematic 三段式路由，按 midX 落桶（容差 4 世界单位）、桶内按 `net_order` 居中分配 `(i - (n-1)/2) * channelStep`；单线/同水平/同垂直/card 不分配。新增 `wireLength()` 供网名阈值判断。|
| `render/metrics.ts` | 新增 `channelStep: 14`、`netLabelMinLength: 260`（世界单位）。|
| `render/canvas2d.ts` | 通道偏移按 doc + 风格缓存，绘制、命中测试、连接点共用同一份偏移；新增可选网名单线标签（`showNetNames` && `k >= LOD.detail` && 线长 ≥ 260，总线仍用斜杠位宽标签）；标签沿弧长避开块体、且不与本帧已画标签重叠（`labelBoxes`），找不到就不写。时钟虚线 / 复位色样式保持既有。|
| `components/blockdiagram/*` | `useBlockEditor` 增 `showNetNames/setShowNetNames`（默认开）；`CanvasToolbar` 增 `Net names` 复选框；`BlockCanvas` 传入场量。|
| `bench/*` | `schematic` 演示开启网名；`main.ts` 基准显式关闭，保持 10k 基准与之前口径可比。|
| 测试 | `routing.test.ts` +2（offset 只平移竖直段、`routeMidX` 规则），`geometry.test.ts` +4（同 midX 错道、card 不分配、`wireShape` 偏移、`wireLength`），`canvas2d.test.ts` +2（共享竖直段实际画出两个通道且命中也沿通道；网名开关生效）。|

B4 验收：

- 通道错开：FIFO 模板 `storage_array` 与 `read_ptr` 之间 `waddr/raddr` 两条竖直段实测分成两条平行线（截图 `scratch/phase4b/b4-channels-right-{dark,light}-1600.png`，149%）；`middle` 区域之前完全重叠的两条 `q[3:0]` 也各走各的通道。
- FIFO 模板 `storage_array` 附近 `we / waddr / wdata / re / raddr / rdata` 六组线肉眼可分辨（截图同上）。
- 可选网名：149% 下 `clk`、`rst`、`wr_en`、`rd_en`、`y` 等长单线写出网名；关闭 `Net names` 后不再写（渲染测试覆盖开/关两种）。总线仍写 `q[3:0]`、`rdata[7:0]` 等位宽标签，不再与网名重复。
- 时钟虚线、复位橙色保持可区分；命中测试也使用同一份通道偏移（测试断言 `hitTestNet` 落在偏移后的竖直段上）。

测试：`npm run typecheck` 通过；`npm test` 53 文件 / 479 例全过（新增 8 例）；`npm run build` 成功；CDP 深/浅色截图见 `scratch/phase4b/b4-*.png`。

### extra-b5：选中联动高亮 + 悬停网名（B5）

完成项：

| 模块 | 内容 |
|---|---|
| `render/geometry.ts` | 新增 `netTitle(doc, net)`：报源端口名与两端较大位宽（`rdata · 8-bit`），供 tooltip 与后续面板复用；不改任何几何。|
| `render/canvas2d.ts` | 选中块：与之相连的线改 accent 色并提到 `hoverWidth`，其余线 0.3 alpha；选中线：整条网用 selection 色 + `selectedWidth`，两端块槽位外画 accent 聚焦环（`drawFocusRing`）、两端引脚画 accent 圈（`drawFocusedPins`，半径 `portDiameter/2+3`），其余块与线 0.3 alpha；悬停线仍走既有 hover 分支。颜色只用 `palette` 令牌。|
| `components/blockdiagram/BlockCanvas.tsx` | 悬停 tooltip 由“只显示块名”扩为“块名优先，其次网名 · 位宽”，复用 `netTitle`；请求格式与发送内容不变。|
| 测试 | `canvas2d.test.ts` +2（选块：相连线提宽 + 其余线淡化；选线：selection 色整网、两块聚焦环、两个引脚圈、其余淡化），`geometry.test.ts` +2（`netTitle` 单线与总线）。|

B5 验收：

- 选块：`storage_array` 选中后，与其相连的 `we/waddr/wdata/re/raddr/rdata` 线全部提亮加粗，其余线淡化（`scratch/phase4b/b5-block-{dark,light}-1600.png`，149%）。
- 选线：选中 `rdata[7:0]`（`storage_array.rdata → dout_reg.d`）时整条网高亮，两端块出现聚焦环、两端引脚出现 accent 圈，其余块与线淡化（`scratch/phase4b/b5-net-{dark,light}-1600.png`）。
- 悬停：指针移到线上，tooltip 显示 `rdata · 8-bit`（`scratch/phase4b/b5-hover-{dark,light}-1600.png`）。
- 交互路径：语义树点击 = 选块，画布点击线 = 选线；两种状态均由渲染测试覆盖（选块/选线各一例）。

测试：`npm run typecheck` 通过；`npm test` 53 文件 / 483 例全过（新增 4 例）；`npm run build` 成功；`docker restart cda-app-web` 后 CDP 深/浅色截图见 `scratch/phase4b/b5-*.png`。

### phase-4c：命令面板（Ctrl/Cmd+K）

完成项：

| 模块 | 内容 |
|---|---|
| `components/blockdiagram/CommandPalette.tsx`（新增） | 无业务依赖的面板：自动聚焦搜索框、空格分词过滤（label + keywords）、↑/↓ 循环选择、Enter 执行当前项、Esc 只关闭（D6 第一优先级）、点击遮罩关闭；`role=dialog`/`listbox`/`option` 带 `aria-selected`。|
| `components/blockdiagram/BlockCanvas.tsx` | 新增 `onCommandPalette` 回调，`case "command-palette"` 从空实现改为 `preventDefault + 转交`；输入框聚焦时 `resolveHotkey` 返回 null，面板 Esc 与画布 Esc 不冲突。|
| `pages/BlocksPage.tsx` | 组装命令并只在页面层持有开关：Fit / Auto layout / Zoom in-out / 按 `MODULE_LIBRARY` 逐个加块 / 加 In-Out pin / Grid / Net names / Symbol style / 折叠语义树 / Ask AI / Export JSON；全部等同工具条一次点击，不改 AI 请求体。|
| `styles.css` | `.blocks-palette*` 覆盖层与列表，背景/边框/激活色取 `--surface/--border/--info-bg`，无新增色值。|
| 测试 | `CommandPalette.test.tsx` +3（聚焦 + 过滤 + Enter、方向键 + 点击 + Esc、空结果不执行），`BlocksPage.test.tsx` +1（真实按 Ctrl+K 打开、过滤到 `Hide grid` 并执行，关闭后 Grid 勾选变 false）。|

验收：

- Ctrl/Cmd+K 在画布任意位置可打开（CDP 真实按键验证 `palette open true`，焦点落在 `Search commands`）；输入 `add` 得到 9 条加块/加引脚命令（`scratch/phase4b/p4c-palette-{dark,light}-1600.png`）。
- 命令只调用 editor 已有方法或工具条同等动作：不需要新增接口、不触碰后端与 AI 请求格式。
- Esc 逐级优先级保持 D6：面板打开时 Esc 先关面板，不会直接退出沉浸画布。

测试：`npm run typecheck` 通过；`npm test` 54 文件 / 487 例全过（新增 4 例）；`npm run build` 成功。

### phase-4d：终稿截图 + 对比度 + 基准复跑 + 专业度自检

完成项：

| 模块 | 内容 |
|---|---|
| `docs/screenshots/phase4-initial-{dark,light}.png` | FIFO 模板首次加载（`fitToReadable()` → 60%）。17 个块名全部完整，无 `storag…` 截断；右侧栏可见检查器入口说明与 AI 面板入口说明。|
| `docs/screenshots/phase4-selected-{dark,light}.png` | 从语义树选中 `storage_array`：右侧栏同时出现 BLOCK 检查器（Name/Width/Depth/Note/Ports(7)/Center）与 `AI REVIEW · STORAGE_ARRAY`（Context sent 说明 + 4 个快捷问题 + 提问框 + Ask AI + 声明）；画布上该块有选中环、相连线提亮、其余线淡化。|
| `docs/screenshots/phase4-ports-{dark,light}.png` | 选中后点 `Center` 再放大到 166%：`we / waddr[3:0] / wdata[7:0] / re / raddr[3:0] / clk / rdata[7:0]`、`d[3:0] / d[7:0] / q[3:0] / q[7:0]` 无需选中即可直接读出。|
| 截图口径 | HeadlessChrome 157，CDP `Emulation.setDeviceMetricsOverride` 1920×1200、`deviceScaleFactor 1`，`prefers-color-scheme` 分别 dark/light；真实浏览器导航（不用 `--virtual-time-budget`，避免冻结 IndexedDB 导致误报草稿超时）。选择 1920 而非 1600 的原因：1600×900 下 A2 的 60% 可读下限会让内容比画布宽约 158px（`phase-4b` 已记录的边界），初始截图会裁掉两端引脚；1920 宽时 17 个块全部可见。1600 版本另存 `scratch/phase4b/initial-{dark,light}-1600.png`。|
| 对比度审计 | `scratch/phase4b/p4d-contrast.mjs` 直接读 `tokens.css`/`styles.css` 现算 WCAG 相对亮度比，58 对颜色：文本类全部 ≥ 4.5（最低 4.61：浅色 counter 角标 `#1a7f37` on `#eaf7f0`；块名/端口名 5.1–16.2）；图形类 wire 7.22/11.73、bus 5.93/9.18、clock 5.78/7.01、reset 5.07/8.93、selection 与 accent 4.51/7.55（浅/深）。|
| 基准复跑 | 10k 基准全量重跑（B1–B5 完成后），原始数据 `docs/bench-phase4.json`；结论见下表，未出现退化。|

10k / 20k 基准（HeadlessChrome 157、`--disable-gpu`、1600×900、每档 12 帧、平移与缩放各 16 帧、命中 400 次；口径与阶段 2 相同，`showNetNames` 在基准页显式关闭）：

| 指标 | 阶段 2 | phase-4d | 说明 |
|---|---|---|---|
| 生成 / 序列化 / 解析 | 73.9 / 45.8 / 44.4ms | 57.1 / 33.8 / 37.7ms | 持平或更快 |
| 建索引 / 分层布局 | 41.1 / 32.7ms | 28.3 / 18.9ms | 持平或更快 |
| 卡片全量重绘 p50/p95（1x） | 4.3 / 7.2ms | 3.7 / 6.1ms | 视口内 30/279，块数线数完全一致 |
| 卡片全量重绘 p50/p95（0.4x / 0.2x / 0.05x） | 3.1/4.7、6.3/8.3、12.6/16.1 | 2.2/18.0、3.3/4.5、6.9/7.5 | 0.4x 的 p95 18.0ms 是单帧离群（p50 2.2），其余更低 |
| 原理图全量重绘 p50/p95（1x / 0.4x / 0.2x / 0.05x） | 9.6/11.8、5.7/9.1、11.8/13.5、19.3/22.1 | 4.3/17.5、2.8/3.8、4.8/5.9、7.8/9.5 | 1x 的 p95 17.5ms 同为单帧离群（p50 4.3） |
| 平移 p50/p95（卡片 / 原理图） | 4.6/6.0、11.1/12.7 | 2.0/2.8、4.3/6.1 | 更低 |
| 缩放动画 p50/p95（卡片 / 原理图） | 7.5/27.8、6.1/29.8 | 3.7/11.8、4.3/11.6 | 更低 |
| 命中 块 / 线 / 端口（0.05x，400 次） | 3.3–3.5µs / 2057–3648µs / 16.5–34.5µs | 1.8–2.8µs / 845–2390µs / 7.5–14.0µs | 命中数 335/346/356 未变 |
| 四叉树框选 | 0.1ms | < 0.05ms（打印 0） | 20 次取分布 |

两次运行同为 HeadlessChrome 157、同一画布尺寸与帧数，视口内块/线数逐档一致（30/279、180/977、696/2875、9190/19898），口径可比；差异主要来自本次运行机器空闲（阶段 2 记录时同一台机器上还跑着 dev server 与测试）。为排除“变快是因为没画东西”，另用 `scratch/phase4b/p4d-bench-pixels.mjs` 读取画布像素并截图 `scratch/phase4b/p4d-bench-page.png`，确认内容真实光栅化（整张图可见）。

已知边界（对比度）：

- 块描边 `--canvas-stroke` 对底色只有 1.79（浅）/1.98（深），低于非文本 3:1 建议值。它是装饰性边界而非唯一识别线索——块类型由 kind 填充、标题分隔线、类型角标（REG/CNT/RAM/IN/OUT/&）与端口共同表达；若把它提到 3:1 需改成约 `#9099a3`/`#6b7684`，会重画已验收的外观与全部截图，故本轮不动，记录为已知边界。
- 重置线 `--canvas-reset` 在浅色 5.07、深色 8.93，语义上可分辨；时钟线继续用虚线 + `--canvas-clock`，不靠颜色单独区分。

测试：`npm run typecheck` 通过；`npm test` 54 文件 / 487 例全过（本轮只新增文档与截图，未改代码）；`npm run build` 成功。

## 收尾

### 阶段 4 专业度自检表

| 检查项 | 结论 | 依据 / 截图 |
|---|---|---|
| 端口可见 | 满足 | 166% 下无需选中即可读出 `we / waddr[3:0] / wdata[7:0] / re / raddr[3:0] / clk / rdata[7:0]`、`d[3:0] / q[3:0] / q[7:0]`：`docs/screenshots/phase4-ports-{dark,light}.png` |
| 位宽标注 | 满足 | 总线 3px + 斜杠位宽（`din[7:0]`、`q[3:0]`、`rdata[7:0]`）在上述三组截图中均可见；渲染测试 `canvas2d.test.ts`（B2 三例） |
| 类型可辨 | 满足 | kind 填充 + 标题分隔线 + 角标（`REG/CNT/RAM/IN/OUT/&`），寄存器保留时钟三角：`docs/screenshots/phase4-ports-light.png`、`phase4-initial-dark.png` |
| 连线可追踪 | 满足 | 共享走线按通道错开（`channelStep 14`）、≥3 线共享端点画实心点、可选网名；`storage_array` 周围 `we/waddr/wdata/re/raddr/rdata` 可分：`phase4-ports-{dark,light}.png`、`docs/screenshots/phase4-initial-dark.png` |
| 名称完整 | 满足 | 1920×1200 初始视图 17 个块名全部完整、无省略号：`phase4-initial-{dark,light}.png`；超长名仍按宽度截断并带 tooltip |
| 选中联动 | 满足 | 选块：选中环 + 相连线提亮 + 其余淡化；选线：整网高亮 + 两端块聚焦环 + 引脚圈 + 其余淡化；悬停显示 `net · N-bit`：`phase4-selected-{dark,light}.png`，交互测试 2 例 |
| AI 面板可见 | 满足 | 初始态显示入口说明；选中态显示 `AI REVIEW · STORAGE_ARRAY` / Context sent / 4 个快捷问题 / 提问框 / Ask AI / 免责声明：`phase4-selected-{dark,light}.png`（面板底边 1009.5 < 视口 1200） |
| 可返回控制台 | 满足 | 工具条最左 `← Console`（可访问名 `Back to console`）→ `/`；`BlocksPage.test.tsx` 路由测试 + CDP 实测 `location.pathname` 变 `/` |
| 页面声明 | 满足 | 状态栏常驻 “Draft stays in this browser; nothing is uploaded or executed.”；问题面板与 AI 面板各自声明非仿真/lint/形式结论 |

### 插入项汇报表

| 插入项 | 状态 | 提交哈希 | 验收通过数/总数 | 插入在哪个阶段之后 | 备注 |
|---|---|---|---|---|---|
| A1 AI 建议面板可见性 | 完成 | `f348420` | 2/2 | `phase-4a` 之后（阶段 3 已验收的前提成立） | 面板原本从未接入新页，不是重构丢失；请求体与旧面板一致；“丢失即失败”测试 1 例 |
| A2 初始适配与 Fit | 完成 | `cc61cec` | 4/4 | 阶段 3 之后（并入 `phase-4a`） | 60% 可读下限；1600×900 下两端各裁约 79px 属既定退化路径，1920×1200 全可见 |
| A3 草稿读取超时兜底 | 完成 | `cc61cec` | 3/3 | 同 A2 | 3s 超时降级不卡加载；迟到草稿在未编辑时仍采纳 |
| B6 左栏与布局（图标栏 / 沉浸 / 返回控制台） | 完成 | `69536ef` | 4/4 | `extra-a1` 之后（并入 `phase-4b`） | 沉浸模式本已在主线计划内，按要求并入；语义树折叠为 56px 图标栏 |
| B1 引脚与端口显示 | 完成 | `31ca1f9` | 4/4 | `phase-4b` 之后 | 能力主体已在阶段 2–3；本次补门符号端口名 + 三级 LOD 渲染测试 |
| B3 块类型视觉区分 | 完成 | `fa5748e` | 3/3 | `extra-b1` 之后 | 依赖 B1 的符号几何；门/Mux 复用既有轮廓，未新增符号 |
| B2 总线与连接点 | 完成 | `adb4ca4` | 4/4 | `extra-b3` 之后 | 三项能力本已存在，本次补渲染测试固化验收 |
| B4 连线可读性 | 完成 | `9015c59` | 4/4 | `extra-b2` 之后 | 简单通道偏移，无避障；网名标签可关 |
| B5 选中联动高亮 | 完成 | `5bbd7a0` | 3/3 | `extra-b4` 之后 | 选块/选线/悬停三种状态；2 例渲染测试 |
| 命令面板（阶段 4 主线） | 完成 | `162ec2b` | 3/3 | `extra-b5` 之后 | Ctrl/Cmd+K；只分发，不改接口与请求格式 |
| 截图 / 对比度 / 基准 / 自检表 | 完成 | 本提交 `phase-4d` | 3/3（截图 6 张、对比度 58 对、基准 3 档） | `phase-4c` 之后 | 10k 基准未退化；块描边 1.79/1.98 记为已知边界 |
| C1 只读综合结构图 | 跳过（仅记录设计） | — | 0/1 | — | 需改后端与执行层并要求单独分支，本轮不实施；设计要点见“追加需求排期”表 |

阶段 4 提交序列：`cc61cec` → `f348420` → `69536ef` → `31ca1f9` → `fa5748e` → `adb4ca4` → `9015c59` → `5bbd7a0` → `162ec2b` → `phase-4d`。每个 `extra-*` 只暂存该插入项的画布相关文件，v3 企业平台改动未混入。

未完成项：

- `hitTestNet` 仍是整条网 AABB（阶段 2 遗留）：0.05 缩放、2 万线时 845–2390µs/次，未退化但仍是最大单次开销。
- 1600×900 + 双栏全展开时初始视图两端各裁约 79px（A2 的 60% 可读下限优先于全景），折叠语义树或 ≥1900 宽可消除。
- 块描边对比度 1.79/1.98 低于非文本 3:1 建议值（见 `phase-4d` 已知边界）。
- C1 只读“综合结构图”未实施。

---

# 平台整改（`feat/platform-overhaul`）

> 任务书：「总指令：ChipDesign 平台整改（全自动、可续跑）」，阶段 0–11。
> 本文件是续跑入口：每次启动先读本表，从第一个「未开始/部分」且依赖已满足的阶段继续。
> 上半部分是既有「RTL Canvas v3」实现记录；整改阶段 9 复用它，只做回归核对、不重写。既有实现完成不等于本次专项回归完成。
> 注意提交前缀：画布自有的 `phase-0`…`phase-4d` 与整改阶段号不通用，按提交标题区分。

## 阶段状态表

| 阶段 | 主题 | 状态 | 提交 | 备注 |
|---|---|---|---|---|
| 0 | 保存现状与基线 | 完成 | `d52d922` … `657902f`（35 个 `phase-0:`） | 见下节 |
| 1 | 部署与同源反代 | 完成 | `2dec16f` | 见下节 |
| 2 | 企业模块可启动与鉴权模式 | 部分 | `6d9e10d`、`2dd14ef` | 四项运行门禁 4/4；PyJWT[crypto] 与依赖锁定/真实 IdP 仍缺（BLOCKER-008） |
| 3 | Worker 装配与 verdict 闭环 | 完成 | `7cfc865` | 原生 XML / 缺证据负例 / network=none / 旧新一致，4/4 |
| 4 | 收敛（数据、鉴权、投影）4a–4e | 跳过（本次收尾） | — | 未实施；保留为后续任务 |
| 5 | 脱敏、存储与资源档位 | 完成（已确认提交，边界保留） | `b73a8c9` | 45 项提交；下载未流式等边界见 PROGRESS.md；不推送、不合并 |
| 6 | 控制台页面改版 6.1–6.6 | 完成（企业真实数据未验） | 基线 `b73a8c9`；提交见 PROGRESS.md | 五页改版 + 服务端分页 + 十张深浅截图；ruff 仍不可用（BLOCKERS OPEN） |
| 7 | 设置中心 | 跳过（本次收尾） | — | 未实施；前置阶段 2、6 |
| 8 | 仿真器与执行后端抽象 | 跳过（本次收尾） | — | 执行切换未装配；只用 icarus / verilator / Mock |
| 9 | 设计画布（只核对，不重做） | 部分 | `d0e5147` … `ed846e0`（既有实现） | 实现保留；本次专项回归与 canvas-regression.md 尚未完成 |
| 10 | 整体联调验收 | 跳过 | — | 前置未满足；e2e-report.md 0/9 组，执行 0/9 |
| 11 | 收尾 | 部分 | `1ce9918`；溯源补录见末尾 | 文档与检查结果已补；pytest 1466 passed/6 deselected，lint 865 条；不推送、不合并 |

## 阶段 0：保存现状与基线

- 完成项：分支 `feat/platform-overhaul` 建立；既有工作区按模块分 35 批提交（`phase-0:` 前缀，
  `d52d922` … `657902f`），每批只暂存对应路径；`docs/naming-and-boundaries.md`（版本标记盘点、
  模块边界、「必须保持不变」清单）；`docs/deployment.md`（容器、enterprise profile、环境变量、
  重新构建与发布、运行时配置修改）；构建溯源 `web/src/buildInfo.ts` + `vite.config.ts` 的
  `__BUILD_COMMIT__/__BUILD_TIME__` + 页脚 About。
- 未完成项：无。
- 测试输出摘要：本会话只复核产物与 git 历史（`git log --oneline main..HEAD` 49 条，其中 `phase-0:` 35 条）；
  各批次当时的检查输出未落盘，未重跑。阶段 1 的全套检查见下节。
- 构建时间 / 提交哈希：阶段 0 当时未单独记录；当前 `web/dist` 由阶段 1 重新构建。
- 实际执行的命令类别：`git status` / `git log`（只读）。

## 阶段 1：部署与同源反代

完成项：

| 交付 | 内容 |
|---|---|
| 8080 同源反代 | `scripts/serve_web.py` 重写：`/v2/*` → 控制台 API、`/api/v3/*` → 企业服务，**保留原路径**；未配置 503、不可达 502 都是 JSON，不回退 `index.html`；错误体不含上游主机与端口 |
| 运行时配置 | `GET /config.json` 返回 `{"api_base_url": ""}`（`Cache-Control: no-store`）；`CDA_API_BASE_URL` 只接受空串、`/` 开头相对路径或 `http(s)://`，其它值启动即失败；前端 `loadRuntimeConfig()` 先读再渲染，读不到退回同源 |
| 前端改相对路径 | `api/provider.tsx` 去掉 `VITE_API_BASE_URL` 默认值；`api/client.ts` 的 `resolveRequestUrl()` 在同源时补 `location.origin`；`main.tsx` 注入运行时地址 |
| 开发态 | `vite.config.ts` `server.proxy`：`/v2`→8000、`/api`→8001 |
| 企业能力探测 | `hooks/useEnterpriseAvailability.tsx`：`/api/v3/health` 仅 200 可用、2.5s 超时；`SidebarNav` 隐藏整组、`/enterprise` 路由不注册、`CanvasTab` 不再渲染「未部署」占位面板 |
| 部署 | `docker/app.compose.yml` 注入 `CDA_V2_UPSTREAM` / `CDA_V3_UPSTREAM` / `CDA_API_BASE_URL` |
| 文档与文案 | `docs/config.md`、`docs/deployment.md` 更新；决策见 `docs/decisions.md` P1–P5；`TokenGate` / `SettingsPage` 改「同源 / 运行时配置」语义 |

验收（任务书阶段 1 三条）：

| 验收项 | 结果 | 证据 |
|---|---|---|
| 未启用企业 profile 时控制台功能与现在一致 | 通过 | 浏览器实测 `http://127.0.0.1:8080/`：导航无 Enterprise 分组、无占位面板；`/runs` 显示 “6 of 6 loaded”；`/config.json`、`/v2/health`、`/v2/runs` 均 200；截图 `artifacts/enterprise-off-home.png`、`artifacts/enterprise-off-runs.png` |
| 既有测试全绿 | 通过 | 前端 57 文件 / 499 例全过；后端 `tests/unit` 1317 例全过 |
| 构建后经 8080 访问各页面正常 | 通过 | `curl`：`/` 200、`/runs` 200（深链回退 SPA）、`/assets/main-*.js` 200、`/v2/runs/none/artifacts` 404 JSON（真实转发而非 SPA）、`/api/v3/health` 502 `V3_UNREACHABLE`、`/config.json` 200 |

测试输出摘要：

- `cd web && npm run typecheck`：通过（`tsconfig.json` 与 `tsconfig.node.json`）。
- `cd web && npm test -- --run`：**57 文件 / 499 例全过**。新增 `runtimeConfig.test.ts`、`SidebarNav.test.tsx`、
  `useEnterpriseAvailability.test.tsx`，并在 `CanvasTab.test.tsx` 追加「企业不可用时隐藏企业层」用例；
  未修改或弱化任何既有断言。
- `cd web && npm run build`：成功，`built in 631ms`，产物 `dist/assets/main-BnpBw2s-.js`。
- `pytest tests/unit`（WSL，`~/.venvs/cda/bin/python`）：**1317 passed in 983.04s**。新增
  `tests/unit/test_serve_web.py` 9 例：503/502 是 JSON 而非 HTML、路径与 query 与 body 保留、
  `/config.json` 默认值与覆盖值、非法 base URL 启动失败、SPA 深链。
- `uv tool run --offline ruff check scripts/serve_web.py tests/unit/test_serve_web.py`：通过。
  全仓 `ruff check app tests` 仍有 868 处既有告警（E501 638、B008 122、I001 53 …），
  **均在本阶段之前存在**（集中在阶段 0 批次导入的 `app/api/v3/*`、`app/workflow/v2/*` 等文件，
  阶段 0 未做 lint 清理；`main` 分支不含这批文件），本阶段未新增，也未顺手改无关文件。

构建时间 / 提交哈希：

- 已构建。当前产物构建时间 `2026-11-23T12:15:34Z`，对应提交 `2dec16f`（页脚 About 可见）。
- 首次构建 `2026-11-23T11:28:06Z`（HEAD 为 `657902f`）用于容器验收；提交后重新构建，
  使页脚哈希与本阶段提交一致。

实际执行的命令类别：`git add`（仅指定路径）/`commit`/`amend`/`log`/`status`、`npm run typecheck`、
`npm test`、`npm run build`、`pytest`、`ruff`、`docker ps`/`logs`/`compose up -d --force-recreate web`、
`curl 127.0.0.1:8080`、浏览器只读浏览。

未完成项 / 已知边界：

- 全仓 `ruff check app tests` 仍是红的：868 处阶段 0 导入代码的遗留告警，本轮不清理
  （改动面远超单阶段 1500 行上限，且不属于阶段 1 范围）。
- **阶段 2 的首个动作被卡住**：`PyJWT[crypto]` 未安装、离线缓存里也没有，
  `uv pip install --offline` 解不出候选（详见 `BLOCKERS.md` BLOCKER-008）。

- `docs/canvas-regression.md`（阶段 9 的核对产物）尚未产出；属阶段 9，不阻塞阶段 2。
- 本机 Docker Desktop：`compose` 必须以 **WSL 侧 CLI** 启动（`CDA_HOST_REPO=/mnt/c/...`）。
  用 Windows 侧 `docker.exe` 传 `/mnt/c/...` 会被当成 VM 内路径，挂成空目录（本次已踩到并复原）。
- 探活只认 200：企业服务若以 3xx/401 响应（例如强制登录重定向），会被判为不可用而隐藏入口；
  服务恢复后需刷新页面重新探测。

## 阶段 2：企业模块可启动与鉴权模式

完成项：

| 交付 | 内容 |
|---|---|
| 统一鉴权分发 | `app/api/v3/deps.py:get_identity` 按 `AuthMode` 三分支（`_implicit_local_identity` / `_local_token_identity` / `_oidc_identity`），下游授权仍统一走 `AuthorizationService`；「无 CSRF 门」只属于 none 模式（没有 Cookie），oidc 会话缺令牌仍 401 |
| 模式配置 | `app/security/auth_mode.py`：`AuthMode` StrEnum `none|local_token|oidc`；**不设置即 oidc**（回滚开关 = 不设变量）；未知值 fail-closed 启动失败；`enforce_bind_host` 要求 local_token 只绑回环（`127.0.0.1`/`::1`/`localhost`/`localhost.localdomain`），否则 `ConfigurationError` 拒绝启动 |
| 本地令牌 | `app/security/local_token.py` + `app/persistence/local_token_store.py`：`cda_lt_` + `secrets.token_urlsafe(32)`；库内只存 `sha256:<hex>`（71 字符）；一次性令牌用 `UPDATE ... SET used_at WHERE used_at IS NULL` 原子消费；`authenticate` 拒绝 malformed/revoked/expired/used |
| 首启引导令牌 | 启动时 `ensure_bootstrap`：已有未消费或可用令牌则不再签发（重启不重印），否则签发 24h 一次性引导令牌并只经 stderr 打印一次；没有读回接口 |
| 默认空间 | `app/security/local_access.py`：none → 主体 `user:local` + 空间 `local/default/local`；local_token → `user:local-admin` + 空间 `local/default/dev`；幂等建 tenant/project/workspace 与三条角色绑定，owner 不一致抛 `ConfigurationError` |
| 平台表迁移 | `app/persistence/migrate.py`：复用 `ensure_schema()` 的 `CREATE TABLE IF NOT EXISTS`，不删改旧表旧列、不升 `SCHEMA_VERSION`；自带 `.env` 加载（`CHIPDESIGN_ENV_FILE` 仍可覆盖）；新表 `platform_local_tokens` 9 列 |
| 缺陷修复 | `PlatformDatabase.connection()` 改为「块即事务」：正常退出 `commit()`、异常 `rollback()`（回滚失败保留原始异常），`transaction()` 语义不变。此前块内写入（会话、成员关系、令牌）被服务器静默回滚——none 模式 `roles: []` 即由此产生 |
| 前端警示 | `hooks/useEnterpriseAuthMode.ts` + `EnterprisePage`：`/api/v3/health` 的 `auth` 驱动常驻警示（local_token「开发模式」、none「认证关闭」），非 oidc 不渲染 SSO 按钮；配色只用 `--warn-*` 令牌 |
| 部署 | `docker/app.compose.yml` v3 服务加 `CDA_AUTH_MODE: ${CDA_AUTH_MODE:-oidc}`，并注明容器监听 0.0.0.0 时只能 oidc/none |

验收（任务书阶段 2 四条）：

| 验收项 | 结果 | 证据 |
|---|---|---|
| 三种模式各有测试 | 通过 | 新增 `test_auth_mode_v3.py` / `test_local_token_v3.py` / `test_auth_dispatch_v3.py` 共 **26 例**：模式解析与 fail-closed、回环拒绝、哈希存储、一次性消费、过期/吊销、引导不重发、`caplog` 无明文、三模式分发（none 忽略 Bearer 且无 CSRF 门；local_token 缺 Bearer 401、重放 401、服务令牌回退；oidc 会话 + CSRF + 服务令牌 + 无凭据 401） |
| 企业服务均能启动并通过健康检查 | 通过 | 本机回环实机：none `:8101` `/api/v3/health` 200 `auth=none`、session 200 `user:local` + 3 条角色 + `local/default/local`；local_token `:8102` health 200，无令牌 401，引导令牌首次 200、重放 401，换取 `service:acceptance` 201，服务令牌 session 200（`via=service_token`），重启不再打印；oidc `:8103` health 200 `auth=oidc`/`oidc_configured=true`、session 401（沿用旧行为）；`local_token --host 0.0.0.0` 启动即拒绝 |
| none 模式回归测试全绿 | 通过 | `pytest tests/unit` **1343 passed**（既有 1317 + 新增 26）；前端 59 文件 / **506 例**全过 |
| 明文不出现在数据库/日志/审计 | 通过 | DB 断言：`platform_local_tokens` 只有 `sha256:` 前缀、`LENGTH(token_hash)=71`、`one_time=1`、`used_at` 已置位、`plaintext_hashes=0`；服务令牌同样只存哈希；`test_plaintext_never_enters_logs` 用 `caplog` 断言令牌串不出现；引导令牌只在 stderr 一次性横幅里出现 |

测试输出摘要：

- `uv tool run --offline ruff check`（本阶段新增/修改的 14 个文件）：通过。`app/api/v3/app.py` 38 处、
  `deps.py` 4 处、`platform_db.py` 9 处经 `git show HEAD:<file> | ruff check --stdin-filename` 复核为
  HEAD 基线，本阶段未新增（自查发现新写的 `try/except/pass` 触发 SIM105，已改 `contextlib.suppress`）。
- `cd web && npm run typecheck`：通过（`tsconfig.json` + `tsconfig.node.json`）。
- `cd web && npm test`：**59 文件 / 506 例全过**。新增 `useEnterpriseAuthMode.test.tsx`（取值映射与文案）、
  `EnterprisePage.test.tsx`（local_token 有横幅无 SSO；none 提示认证关闭；oidc 有 SSO 无横幅），未改既有断言。
  注：首次全量在 Windows 侧并发跑构建/后端全量时，`RunDetailPage` 有 1 例 5s 等待超时；空载复跑与单跑均通过。
- `cd web && npm run build`：成功。验收前 `built in 579ms`（`main-DSmdRoiQ.js`，提交 `3c79f57`）；
  提交后为嵌入新哈希重建两次（`621ms` / `594ms`），最终产物 `main-bsGiJTMT.js`（嵌入 `6d9e10d`），
  样式文件名 `main-BFb7xVNw.css` 不变。
- `pytest tests/unit`（WSL，`~/.venvs/cda/bin/python`）：**1343 passed**。首跑 `1080.23s`（0:18:00）；
  把新代码里的 `try/except/pass` 改成 `contextlib.suppress` 后对最终代码完整重跑一次：
  **935.93s（0:15:35）**，两次均全绿。
- `python -m app.persistence.migrate`：连跑两次均成功（幂等），32 张表，`platform_local_tokens` 9 列。
- 8080 的 web 容器挂的是仓库 `web/dist`（ro），重建后无需重启容器即已服务新产物（`/` 已指向
  `/assets/main-bsGiJTMT.js`）；v3 容器本轮未启动（enterprise profile），三模式验收用宿主回环端口。

构建时间 / 提交哈希：

- 首次构建 `2026-11-23T12:38:58Z`（HEAD `3c79f57`，用于提交前验收）；
  提交后按阶段 1 惯例重建，最终构建 `2026-11-23T13:04:38Z`，嵌入提交 `6d9e10d`（页脚 About 可见），
  产物 `main-bsGiJTMT.js`，8080 已实际服务该文件。

实际执行的命令类别：`git add`（仅指定路径）/`commit`/`amend`/`log`/`status`、`pytest`、`ruff`、
`npm run typecheck` / `npm test` / `npm run build`、`python -m app.persistence.migrate`、
宿主回环启动 `uvicorn`（none/local_token/oidc 三次）+ `curl` 探活、MySQL 只读查询、`docker ps`。

未完成项 / 已知边界：

- `PyJWT[crypto]` 离线仍装不上（BLOCKER-008 OPEN）：真实 OIDC 联调要等网络；本阶段 oidc 只做假 issuer
  启动 + 健康检查 + 分发单测，没有对真实 IdP 的端到端登录。
- local_token 明确不做浏览器登录表单（只接受 `Authorization: Bearer`），企业页在该模式下常驻开发警示。
- 全仓 `ruff check app tests` 仍红（阶段 0 存量），本阶段未新增、未顺手清理无关文件。

## 阶段 3：独立 Worker 与原生 verdict 闭环

完成项：

- `app.scheduling.serve` 装配命令表、容量、心跳、受管 Docker、原生仿真判读及事务落库；固定本地镜像 image_id，不 pull、不自动删除容器。
- EDA 实现保持在 `app/tools/eda/`；复用 `CocotbRunner` 与 `assess_results_xml`，客户端不能覆写 golden/visible/expected_tests 或构造 argv。
- 提交/领取/执行/归档/落库以 scope、job、attempt、fencing、container/image 身份绑定；只有容器已停止、有效原生 XML 与数据库写入都成功才可 PASSED。
- 新增 `platform_simulation_results`，仅建缺失表；未删除或改动旧表旧列。配置与运行说明在阶段 11 文档中收口。

验收（本阶段四个门禁，不是阶段 10 整体 e2e）：

| 门禁 | 结果 | 真实证据 |
|---|---|---|
| 提交 → 独立 Worker → PASSED，归档落库 | 通过 | job `cd9a50b5d4b4457685ea5808fe99429d`；FINISHED/PASSED，reason=results_xml_verified；tests=7/failures=0/skipped=0/expected=7，attempt=1/fencing=1 |
| 退出 0 但缺 XML 不得 PASS | 通过 | job `c88052ee04674b809ddb334309ac059f`；`/bin/true` 退出 0，FINISHED/BLOCKED/evidence_invalid，results_xml/counts/verdict 均 null |
| network=none | 通过 | 两次受管执行的 Docker inspect 均为 none；只读 app/examples 与独占可写 scratch，不挂密钥或 socket |
| 旧/企业同设计结论一致 | 通过 | 旧 `p3-legacy-ee3719946b6c42d28108246485b86c2e` 与企业 fifo visible 均 7/0/0/PASS；两个 XML checksum 不同是独立执行，不要求逐字节相同 |

证据来源：`scratch/p3-accept-efb46e2add264c03a208cbb387d56c1d/report.json`（受控本地记录，非公开 API）。
企业 XML SHA-256：`86658bacb4ca36ba86b75025b09b3f9e62b2041579e8b64bd3a529465e785fbe`；
旧 XML SHA-256：`f3e0d67596bef35b6d02636bc22e7f4a6f08389fe60db1feace339942867c342`。
镜像 `cda-app:1.0`，image_id=`sha256:8791cea2413e2e4b75190422f4f83ff583643c098d3fbe1e9af5fd703089cd70`；工具见 COMPAT §17。

测试与检查：

- 定向 pytest：`test_enterprise_worker_p3.py` / `test_sandbox_c1.py` / `test_results_xml.py` / `test_cocotb_runner.py` / `test_workflow_v2_workflow.py`，**98 passed in 470.97s**；其中新增 Worker 单元 39 例，夹具 XML 不是真实仿真。
- 后端单元全量：**1382 passed in 732.51s**（先前记录）；首次全量有 1 例失败、单跑及后续全量通过，首次原因未确定，不记作已修复缺陷。
- 离线 lint 与 HEAD 对照：13 个阶段 3 Python 文件**新增 0 条**；新 Worker / job_simulation / job_verdict / 单测及 commands/build/results_xml 文件均零告警。全仓仍 865 条，不能写“全量 lint 通过”。
- 前端未改；阶段 11 的全量测试/typecheck/build 另记，不拿构建代替真实 XML。

实际命令类别：pytest、离线 ruff、Docker info/image inspect/受管 create/start/wait/inspect、宿主 API 与独立 Worker 启动、回环 HTTP、MySQL 事务/只读对账、git 指定路径 add/commit/状态检查。

边界：只完成固定 golden + visible 执行，不接受任意用户 RTL；实测 observed CPU/内存为 null，不补造采样。
旧仿真封装仍保留其既有 `--rm` 行为，新的受管 Worker 不自动删除容器；本阶段没有改变旧清理策略。
验收时 auth=none、storage=minio+mysql、legacy_api=false、private_break_glass=false；不是本次收尾重新探活的声明。
阶段 4–8 未实施，阶段 9 专项回归及阶段 10 整体联调未完成；按本次阶段 11 收尾请求登记缺口，不越阶段实施。

## 阶段 5：脱敏、存储与资源档位

状态：**实现完成，用户已确认提交并开始阶段 6**。前置阶段 4 未实施，因此按用户要求只做“可合并的字段对照”
（[convergence-plan.md](convergence-plan.md)），不合并两张运行表。

交付：

| 交付 | 落点 |
|---|---|
| 统一脱敏 | `app/security/redaction.py`：`redact_text` / `redact_locations` / 递归值与敏感键；接入错误公开投影、JSON/Text 日志与 traceback、事件写入与 SSE 回放、v3 日志预览 |
| 公开视图映射层 | `app/security/public_view.py`：`public_artifact/isolation/environment/errors/history/report/state/storage_health/design`；v2 路由与 schemas 只消费映射结果 |
| 运行实际环境 | `platform_runs.environment_json`（幂等迁移 `phase5_run_environment`，可空）；v2 runner 采集档位/cpus/内存/pids/超时/clamped_by/仿真器与版本/镜像标签/执行位置；详情只显示该次实际值，旧记录为空不显示 |
| 系统临时工作区 | `CDA_WORK_DIR`（绝对路径、拒 symlink）+ `CDA_WORK_RETAIN_HOURS=24`；受管自动清理接入 `RunWorkspace.create`（600s 节流、失败只告警）；仓库 `scratch` 仍只允许显式清理 |
| 资源档位 | `app/runtime/resources.py`：`small/medium/large`（兼容 `light/standard/high_memory`）、`custom` 覆盖、`CDA_MAX_*` 全局上限与代码硬上限取最严；实际值进入 `SandboxPlan` 与运行记录 |
| 前端同步 | `web/src/api/types.ts` 与相关页面：去掉路径/端点/桶名/引擎版本/checksum 依赖，运行详情新增实际环境面板（旧记录显示“未记录”） |

未完成 / 边界：

- 产物下载仍为整体读入 `Response`，未做流式（阶段 5 原文不要求，本次未改）。
- `/v2/runs/{id}/report`、`/v2/runs/{id}/artifacts`、下载/导出响应头保留 `sha256` 内容摘要（证据身份，
  已写入 [security.md](security.md) §10.4）。
- v3 执行日志预览仍读本地日志文件（非对象存储），但返回前已脱敏。

测试摘要（真实命令见 PROGRESS.md）：新增 `test_resources.py`（33）、`test_workspace_managed.py`（20）、
`test_public_view.py`（18）；`tests/unit` 全量 **1511 passed**（701.07s，含新增 2 例）；前端 `typecheck` 通过、`vitest` 59 文件 / 506 passed。
真实 test profile 验收：`/v2/health`、`/v2/designs`、`/v2/runs`、运行详情禁用词命中均为 0，MinIO 仅 `cda-artifacts-test`。

## 阶段 11：收尾检查与交付

状态：**部分**。配置、运维、画布架构及状态报告完成；全仓 lint 未通过，整体整改与阶段 10 验收不能声明完成。
阶段 2 的历史运行四门禁仍为 4/4，但本次把总状态修正为“部分”，因为任务要求的依赖锁定未完成；不覆盖旧证据。

### 当前检查结果与实际命令

| 检查 | 实际命令 | 结果 / 证据 |
|---|---|---|
| 后端默认全套 | `wsl -d Ubuntu -- env CHIPDESIGN_ENV_FILE= LLM_MODE=replay EDA_DOCKER_IMAGE=cda-eda:6.9 CDA_STRICT_CI=1 /home/aw/.venvs/cda/bin/python -m pytest tests -q -W error -p no:cacheprovider --junitxml=scratch/p11-pytest.xml` | **1466 passed、6 deselected**，1906.47s，exit=0；JUnit 实际 testcase 与计数一致，0 failures/errors/skipped |
| 前端类型检查 | `npm --prefix web run typecheck` | 通过，两个 tsconfig；没有独立 ESLint 脚本，不冒称执行前端 lint |
| 前端全量 | `npm --prefix web test` | 59 文件 / **506 passed**，31.76s |
| 全仓 lint | 离线 `ruff check app tests --output-format json`（`scratch/p11_checks.py` 捕获） | exit=1，**865** 条；E501 636/B008 122/I001 52/B905 15/F401 12 等；BLOCKER-009 OPEN |
| 增量 lint | `wsl -d Ubuntu -- /home/aw/.venvs/cda/bin/python scratch/p3_quality.py` | 阶段 3 的 13 个 Python 文件与提交前 HEAD 比较新增 **0**；不等于全仓通过 |
| 构建 | `npm --prefix web run build` | 成功，860 modules，619ms；首次阶段 11 产物 `main-DGprW_ng.js` |
| 补丁格式 | `git -c core.whitespace=cr-at-eol diff --check` 与暂存区对应检查 | 通过；只用本次命令的 CRLF 识别配置，不改全局 git config，不全仓格式化 |

首次阶段 11 构建溯源：产物实际嵌入 `2dd14ef`、`2026-11-23T15:49:46.462Z`；
`2dd14ef` 当时带阶段 3 工作区修改，因此是检查时 HEAD 标签，不表示该提交独立包含这些修改。
提交后最终构建：`npm --prefix web run build` → **860 modules / 656ms / exit=0**，产物 `main-B-kj8CFs.js`。
产物实际嵌入 **`1ce9918` / `2026-11-23T16:28:12.649Z`**；`scratch/p11-build.json` 保存提取片段，HEAD 匹配为 true。
`1ce9918` 是收尾正文提交；之后的 phase-11 溯源提交仅补进度文档，不改变源码，也不把该补录哈希冒充产物哈希。
保留 chunk >500kB 与 CodeEditor 静态/动态双导入两类警告，未调阈值掩盖。
提交正文成功后，Git 自动 geometric-repack 报 `cannot create standard output pipe for pack-objects: Permission denied`；
随后 `git log` 确认提交存在，工作区干净，`git fsck --connectivity-only` 通过。该维护错误不代表提交失败；本次未改 Git 配置或重写历史。
JUnit 是 pytest 汇总；Cocotb 仿真仍单独核原生 results.xml，不把 npm/build/形式/后端结果替代仿真 PASS。
`storage_docker` 与 `docker_stress` 是已有显式启用套件，本次未设置 `CDA_STORAGE_IT=1` / `CDA_DOCKER_STRESS=1`，共 **6 deselected**，不算通过。
- 真实存储 3 项：`test_write_through_to_minio_and_mysql`、`test_second_version_keeps_history_in_both_stores`、`test_wrong_mysql_password_fails_closed`。
- 资源压测 3 项：`test_c5a_pids_limit_stops_fork_bomb`、`test_c5b_memory_limit_triggers_oom`、`test_c5c_dead_loop_is_killed`。
- JUnit 独立核对记录：`scratch/p11-pytest-summary.json`；报告 1466 与实际 1466 个 testcase 一致，无失败/错误/跳过；排除项由 pytest 终端汇总登记，不从 JUnit 伪造。
- 文档/变量检查：`scratch/p11_checks.py --metadata`，新增 CDA 环境变量名称缺口 0、六份文档本地链接失效 0；名称覆盖不代表所有默认值或业务行为已经验收。

### 文档验收

| 本次收尾分组 | 结论 |
|---|---|
| 全量测试、lint、构建质量组 | 未通过（pytest/Vitest/typecheck/build 通过，lint 865 条仍红；6 个可选项未执行） |
| 新增配置与运维操作组 | 通过：config.md 总表；runbook.md 鉴权、profile、Worker、四维后端、非 down 回退、排障；同步 deployment.md 错误默认值 |
| 画布架构组 | 通过：分层图、Renderer 接口、未来 WebGL 实现步骤与层级模型；明确 UI 仍固定 Canvas 2D，不宣称占位可用 |
| 状态/证据/风险汇报组 | 通过：本节与 e2e-report.md；未执行阶段与失败门禁保留，不以报告落盘冒称实现完成 |

收尾通过 **3/4 组**；这是按本次四项要求的收口分组，不是 506 例单测或 EDA 测试数量。
未执行手册中的新部署、迁移/回滚命令，未做阶段 9/10 新浏览器验收；没有新截图或零泄漏结论。
临时诊断在忽略的 `scratch/`，正式文档在 docs；不删除用户文件、旧表旧列、失败历史或受管容器。

### e2e 结论、跳过阶段及原因

- [e2e-report.md](e2e-report.md)：阶段 10 **跳过，整组通过 0/9、执行 0/9**；九组是报告核对分组，实际子用例清单未建立。旧 tests/e2e 与阶段 3 的后端 4/4 不折算成阶段 10 通过。
- 阶段 4–8：本次未实施；用户当前要求收尾，前序实施缺口没有由收尾自动补齐。阶段 4 缺数据/鉴权/投影收敛及回滚对账；5 缺公开白名单、系统临时目录/24h、命名资源档位；6 缺四步向导与全页面改版；7 缺加密设置/轮换/热生效；8 缺实际 bridge/MCP 执行装配。
- 阶段 9：既有画布能力保留、架构已核对，专项浏览器回归、canvas-regression.md 与新基准未执行；状态为部分，不把历史画布提交编号误当整改阶段完成。
- 阶段 10：功能前置未满足，不能执行要求的完整路径并宣称验收完成。真 IdP/外网/真实秘密也不在本次执行范围。
- 资源压测与可选真实存储套件未主动启用；默认测试排除项不是 PASS，历史存储 1087 条 verify 记录不是阶段 4 对账或本次重新核验。

### 遗留风险

1. 全仓 lint 865 条未收口，含 coverage.py 中 ArtifactRef 未定义的两条静态诊断，不全部归为无影响风格；应限定范围优先处理行为/类型风险，再重跑对应测试。
2. v2 Bearer、旧 API 与 v3 身份/数据库/运行投影未统一；企业鉴权不保护另一个 v2 服务。none 只适合回环开发，不得对外发布。
3. PyJWT[crypto] 与锁文件缺失；health 200 不证明真实 OIDC 验签/IdP 登录。local_token 无浏览器登录表单且只回环。
4. 阶段 5 白名单与全应用零泄漏门禁未完成，health/日志/报告仍可能带宿主路径、存储标识、checksum；受控诊断公开前需脱敏。
5. 没有平台 down/逆向历史映射或已实测回滚；切 local 缺远程副本会丢读路径，不能删表列/对象来回滚。
6. 独立 Worker 当前只跑固定 golden+visible，非任意用户 RTL；观测 CPU/内存为 null。镜像供应链/跨宿主组合未由本次验证，不沿用旧扫描结论。
7. Compose 仍使用仓库开发配置与无 Worker 服务；旧沙箱可能挂仓库根，真实秘密必须外置，gitignore 不是安全边界。
8. WebGL 仍 UNSUPPORTED、scopeToLegacy 省略 owner 边界；画布 Net AABB 命中与小窗口初始裁边/描边对比度属已有边界。主题/快捷键全应用联调尚缺。
9. 阶段 3 首次全量失败后复跑通过但首次原因未定；不据单次绿色承诺无波动，最终默认全量范围与可选套件分别记录。

### 保留旧结构与清理条件

| 当前保留 | 建议清理条件（本次不删除） |
|---|---|
| `/runs` 旧 API、`/v2` 控制台、`/api/v3` 平台及多个 models/state/workflow 版本 | 阶段 4 统一元数据/授权/投影、双读/双写逐条对账与回退演练通过；确认所有调用方迁移且历史可读，再单独批准清理 |
| v2 SQLite、本地 meta.json/缓存、原 Artifact 索引与 platform_legacy_runs | 备份可恢复、历史节点与 Artifact 数/身份一致、回滚窗口结束；不能直接删旧表旧列或远程唯一副本 |
| 旧 rtlDesign/SVG 画布与 v1 草稿导入、只读运行轨迹投影 | 阶段 9 回归、草稿迁移读回、路由/AI 契约与引用盘点完成；编辑器和证据查看器职责不同，不为合名删证据链 |
| Canvas2DRenderer 直接装配与 WebGL 占位 | 两种 Renderer 共享契约/命中/主题/像素/context-loss/基准通过，UI 工厂有明确失败提示后再开放选择；不删除可用 2D 回退 |
| `@xyflow/react` 依赖与 lock 条目 | **@xyflow/react 待移除**；本次源码搜索无现行 import，但不据此立即删。确认源码/样式/演示/构建无引用、阶段 9 回归通过，单独更新 package 与锁文件并重跑 typecheck/test/build |
| Compose 开发 `.env` 加载、存储生成器、旧 Makefile 镜像默认 | 外置配置与受控秘密管理、独立 Worker 部署、批准镜像/回滚演练完成；不可用批量替换影响旧仿真 |
| scratch 失败工作区、原生报告与受管停止容器 | 按所有权、保留期、停止确认与归档清单逐项批准；本次不清理，不用退出码或 PID 猜可删 |

### 建议人工复核的前 5 个点

1. 访问与授权：部署实际监听/反代，none 是否仅回环，v2 是否有独立保护；管理员/普通用户/跨 workspace 不可越权。
2. 原生证据链：抽查阶段 3 正例/缺 XML 负例的同 attempt/fencing/container/image、XML testcase、checksum 与落库；确认无 XML 不 PASS。
3. 迁移回退与历史：先备份读回，逐条对账旧运行/节点/Artifact；新增数据后回退不覆盖新记录、不删旧表列/对象。
4. 公开脱敏与配置：health、报告、SSE、页面/日志不暴露宿主路径或秘密；确认真实配置外置，且 OIDC/加密设置未验不被误报可用。
5. 画布与构建：深浅主题、Ctrl+K/Esc、undo/redo/连线命中、草稿失败/迟到读、AI/Fit/引脚总线联动；核对 About 哈希/UTC 时间与实际构建，不把 WebGL 占位或旧截图当新验收。

### 最终阶段汇报表

口径：完成=本阶段范围兑现；部分=有明确未完成项；跳过=本次未执行，不代表永久取消。
旧阶段的命令/构建时间仅引用其历史记录，本次收尾实际新增命令见上表；`—` 表示无可核计数，不造分母。

| 阶段 | 状态(完成/部分/跳过) | 提交哈希 | 构建时间 | 验收通过数/总数 | 对账结果(如适用) | e2e 通过项/总项(仅阶段 10) | 开关状态 | 实际执行的命令类别 | 备注 |
|---|---|---|---|---|---|---|---|---|---|
| 0 保存基线 | 完成 | d52d922…657902f | 历史未单列 | — | — | — | 保留基线 | git 状态/历史/指定路径提交 | 35 个 phase-0；各批输出未全部落盘 |
| 1 部署反代 | 完成 | 2dec16f / 4f6a3bc / 3c79f57 | 2026-11-23T12:15:34Z | 3/3 | HTTP 与列表历史核对通过 | — | 同源；企业入口 health 200 门禁 | pytest/npm/ruff、容器/回环 HTTP/浏览器、git | 全仓 lint 存量未清 |
| 2 鉴权启动 | 部分 | 6d9e10d / 2dd14ef | 2026-11-23T13:04:38Z | 4/4（运行子门禁） | 令牌哈希、一次性消费/重放核对通过 | — | 默认 oidc；local_token 只回环 | pytest/npm/ruff、迁移/回环启动/SQL、git | 缺 PyJWT[crypto] 锁定与真 IdP，不记完整完成 |
| 3 Worker闭环 | 完成 | 7cfc865 | 2026-11-23T16:28:12.649Z（整体前端） | 4/4 | 旧/企业 fifo visible 均 7/0/0/PASS；负例 BLOCKED | — | 验收 none/远程；network=none；legacy/break_glass 关 | pytest/ruff、Worker/API/Docker/SQL/HTTP、git | 固定 golden+visible，非阶段 10 |
| 4 收敛迁移 | 跳过 | — | 未构建 | —（未执行） | 未做新旧逐条/回滚对账 | — | 新读/双写未实现 | 无本阶段实施命令 | 保留旧表旧列/对象 |
| 5 脱敏资源 | 跳过 | — | 未构建 | —（未执行） | — | — | 白名单/临时目录/命名档位未完成 | 无本阶段实施命令 | 无全应用零泄漏结论 |
| 6 控制台 | 跳过 | — | 未构建 | —（未执行） | — | — | 新向导/全局主题命令未完成 | 无本阶段实施命令 | 保留当前控制台 |
| 7 设置中心 | 跳过 | — | 未构建 | —（未执行） | — | — | 加密/轮换/DB优先热生效未完成 | 无本阶段实施命令 | 不虚构 CDA_SECRET_KEY 可用 |
| 8 后端抽象 | 跳过 | — | 未构建 | —（未执行） | — | — | bridge/MCP 未装配 | 无本阶段实施命令 | 仅保留已有 icarus/verilator/Mock 契约 |
| 9 画布回归 | 部分 | d0e5147…ed846e0（历史） | 历史未单列 | —（专项未执行） | — | — | Canvas 2D；WebGL UNSUPPORTED | 本次仅文档/源码核对与全量 Vitest | canvas-regression.md/新浏览器基准缺；@xyflow/react 待移除 |
| 10 整体e2e | 跳过 | 1ce9918（仅状态报告） | 未做整体会话构建 | 0/9（核对组） | 迁移/回滚未验 | **0/9，执行0/9** | 前置未完成 | 仅收尾状态报告，无整体联调命令 | e2e-report.md，旧 e2e 不折算 |
| 11 收尾 | 部分 | 1ce9918；溯源补录见 git log | 2026-11-23T16:28:12.649Z | **3/4 组** | 未重做迁移对账 | — | 严格 CI/replay；可选压测/存储未启 | pytest/typecheck/Vitest/离线ruff/build、文档、git | lint 865 条；不 merge、不 push |

本轮无分支合并或推送，无 destructive Git、外网或真实秘密调用；未清理用户文件、数据卷、旧表旧列或受管容器。

## 阶段 6 启动与共用外壳（2026-11-24）

- 用户已确认阶段 5；提交 `b73a8c96069cdaff8216fe81f4d40cd8d10b783d`，启动时工作区为空。阶段 5 已完成项不重做，已披露的边界保留。
- 原始总指令及 6.1–6.6 已从历史附件恢复；范围为四步向导、详情、列表、Overview、Designs、服务端查询、深浅各五张截图。设计画布只追加共用入口，不重画。
- 共用外壳：控制台颜色迁入原 `tokens.css`；深/浅/系统主题共用根节点；控制台与画布复用原命令面板；Monaco 改读当前令牌，主按钮使用主题相关前景。
- 实测：定向 Vitest 3 文件 / 16 例；完整前端 Vitest 60 文件 / 511 例通过；typecheck 通过；build 760ms 成功。首次 typecheck 的新代码元组类型错误已修复后复测通过。构建基线为 `b73a8c9` 加未提交改动，构建时间待最终产物核录。
- 当前命令类别：git 状态/历史/差异检查、npm typecheck/test/build。尚未执行本阶段 pytest、lint、真实 API/浏览器/对比度验收；不报告阶段 6 完成或零泄漏。
- 待完成：资源请求与注册表展示、服务端分页/筛选、五页改版与组件测试、脱敏全文扫描、十张主题截图、完整回归及分批提交。

## 阶段 6 完成与验收（2026-11-25）

### 交付

| 规格 | 实现 |
|---|---|
| 6.1 四步向导 | `NewRunPage` 四步（选设计 / RTL 来源 / 附加信息 / 确认）；来源字段、预设（Quick check、Full verification）、高级选项折叠；确认页只列与默认不同的字段，预览与提交共用 `buildRequest`；字段旁与汇总两处校验可跳转；本地草稿 `cda.new-run-draft.v1`；专家模式与向导同一请求结构 |
| 6.2 详情摘要化 | `RunDetailPage` 摘要头 + 实际资源折叠 + 未执行可选检查分类（requested/not requested/request not recorded）+ 技术详情（默认折叠）+ Tab 计数 + 失败入口 + RTL/Evidence/Artifacts/Activity 视图；`EnterpriseRunPanel` 只在企业会话可用时渲染 |
| 6.3 Runs 列表 | 摘要标签、ID tooltip、原因列、整行点击、去掉 Artifacts 列、View 菜单、状态计数、Compare 原因、相对时间；`/v2/runs?limit&offset&q&status&sort` 服务端分页与筛选，旧保存视图在服务端模式下回退 `newest` |
| 6.4 Overview | 状态条、三个入口（Start a run / Find a run / Check the catalogue）、条件 Attention、最近运行、状态标签、系统状态折叠 |
| 6.5 Designs | 注册元数据与复杂度、最近运行、共享 `DesignCard`、抽屉（焦点循环）、条件验证包下拉、搜索/难度/排序与表格视图、预选进入第二步 |
| 6.6 验收素材 | 五页深浅各一张截图（`docs/screenshots/phase6-*.png`）、30 组令牌对比度测试、组件测试、页面全文脱敏扫描 |

后端同时补齐：`/v2/runs` 分批与状态计数、`/v2/designs` 展示元数据（不进 digest）、资源档位白名单、`/v2/capabilities` 实例内缓存。

### 实际执行的检查

| 检查 | 实测结果 |
|---|---|
| 后端定向（`test_console_v2.py`、`test_api_v2.py`） | 55 passed in 23.12s（含新增 capabilities 缓存用例） |
| 后端 `tests/unit` 全量 | **1529 passed in 975.68s**（`LLM_MODE=replay`、`EDA_DOCKER_IMAGE=cda-eda:6.9`、`CDA_STRICT_CI=1`、`-W error`；JUnit `scratch/phase6-unit.xml`） |
| 前端 `npm run typecheck` | 通过（含 `tsconfig.node.json`） |
| 前端 `npm test` | **64 files / 569 tests passed**（37.08s） |
| 前端 `npm run build` | 成功 705ms；`main-dpGqeVrF.js` 570.42 kB（gzip 166.70）；仅既存 chunk>500kB 与 INEFFECTIVE_DYNAMIC_IMPORT 警告 |
| 对比度（令牌） | `consoleContrast.test.ts` 30 例通过；浅色 `--accent` 改 `#1b63d8` 后 `accent` 对 `bg`/`surface-alt` ≥ 4.5 |
| 离线 ruff | **未执行**：WSL/Windows 均 `No module named ruff`，`uv tool run --offline` 无缓存；BLOCKERS.md 保持 OPEN |

### 浏览器验收（真实只读服务）

服务：WSL `scratch/phase6_server.py`（`CDA_MYSQL_PROFILE=test`、`CDA_STORAGE_BACKEND=minio+mysql`、`LLM_MODE=replay`）监听 8000，既有 `scripts/serve_web.py` 在 8080 同源反代；服务端加只读中间件，非 GET/HEAD/OPTIONS 返回 403 `READ_ONLY_GATE`。MySQL（`cda-storage-mysql`）与 MinIO 均 healthy；`/v2/runs?limit=5` 返回真实 BLOCKED/PASSED 记录，`/v2/health` 200。

`scratch/phase6_browser_check.mjs` 用本机 headless Chrome 158（CDP，无外网）依次打开 `/`、`/runs/new`、`/runs/it-run-8bf406f10e374f12`、`/runs`、`/designs`，浅/深各一次：

| 页面 | 主题 | 渲染文字对比度最小值 | 违规 | unknown/路径/哈希/本机地址 | 控制台错误 |
|---|---|---|---|---|---|
| Overview | light / dark | 4.50 / 5.33 | 0 | 0 | 0 |
| New run | light / dark | 5.12 / 5.33 | 0 | 0 | 0 |
| Run detail | light / dark | 4.50 / 5.33 | 0 | 0 | 0 |
| Runs | light / dark | 4.50 / 5.33 | 0 | 0 | 0 |
| Designs | light / dark | 4.98 / 5.33 | 0 | 0 | 0 |

- 10 张截图为 `docs/screenshots/phase6-{overview,new-run,run-detail,runs,designs}-{light,dark}.png`，1440×900 视口、整页高度；运行时主题由 `localStorage.cda.theme` 决定。
- 唯一网络失败是 `/api/v3/health` 503（本机无企业服务），页面不报错、不显示企业面板；`/api/v3` 的真实交互未验。
- Runs 搜索用不匹配词实测：10 行 → 0 行 → 清空后 10 行，URL 依次为 `?q=fifo`、`?q=zzz-no-such-run`；全部记录都是 FIFO，匹配词本身不足以证明过滤生效。
- 每页等引导态（`Contacting the console API…`）与本页内容结构都出现后才测量；实测 1.05–3.38s（首页首次需拉能力声明，最慢）。

### 本轮发现并修复

| 问题 | 证据 | 处理 |
|---|---|---|
| 详情页整页空白 | 真实 run `it-run-8bf406f10e374f12` 的 `report` 只有 `{run_id,status,tests,failures}`，`groupStages(undefined)` 抛 `TypeError: e is not iterable` | 详情把无 `stages` 的报告当作“summary report only”：不崩溃、不补 verdict；新增回归用例 |
| 向导误报“服务端未声明” | `/v2/capabilities` 首次需 3.4–5.0s，加载期间显示 `Expert compatibility mode` | 加载中显示 `Loading capability declarations…`；能力声明改为每实例缓存，二次 36–49ms |
| 设计卡片谎称“没有最近运行” | 向导页未查最近运行却显示 `No recent run recorded` | `DesignCard` 区分「未查询」与「查过但无记录」；向导不再显示该行 |
| 浅色 accent 不达标 | `accent` 对 `bg` 4.32、对 `surface-alt` 4.13 | 令牌改 `#1b63d8`，30 组配对锁定 |
| 截图曾在引导态被当成已落定 | `phase6-overview-light.png` 仅 13.6 KB，画面停在 `Contacting the console API…`、顶部显示 offline，报告仍标 settled | 脚本增加“无引导/加载文字 + 至少两个内容结构块”判定，并把落定时的文本样本写进报告；十张重拍后 overview-light 97.4 KB，正文含健康状态与运行列表 |
| 切换流身份后事件残留 | 无法用真实企业服务验证；由组件用例覆盖（seq/终态重置） | 保留用例，标注未做真实企业验证 |

### 边界（未完成 / 未验证）

- 本机无 v3 企业服务：企业面板在真实浏览器中不可见，排队原因、SSE 绑定、实际资源面板只有组件测试（6 例）。
- ruff 不可用，BLOCKERS.md 仍 OPEN；不声称 lint 通过。
- 截图只覆盖 1440×900 默认视图五个页面；未做窄屏、移动端、键盘导航截图。
- 验收服务器是只读门禁（写请求 403），未提交新 run，因此没有新的真实仿真 PASS 证据；本轮 PASS 记录来自既有 `results.xml`。
- 仿真 PASS 仍只来自真实 `results.xml`；形式/静态/后端结论不替代。

## 阶段 7 设置中心（2026-11-25，已完成）

本阶段原始规格附件在本轮开始时已被系统临时目录清理，只剩摘要保留的八条要求；作用域/端点/表名的假设记在 `docs/decisions.md` P21，不把假设当成已按原文验收。

| 项 | 实测 |
|---|---|
| 加密依赖探测 | `Crypto 4.5.0`（`Crypto.Cipher.AES` 可用）；`cryptography`、`nacl` 均不存在 |
| `app/settings/crypto.py` | AES-256-GCM，密文头带 `key_id` 短指纹，AAD 绑定 `settings/<租户>/<主体或->/<键>`，对外只给末四位 |
| `tests/unit/test_settings_crypto.py` | **11 passed in 2.19s** |

### 设置存储（2026-11-25）

| 项 | 实测 |
|---|---|
| 迁移 | `python -m app.persistence.migrate schema-apply --profile test` → `version=1 migrations=phase7_settings` |
| `platform_settings` | 主键 `(tenant_id, owner, setting_key)`；密文/明文两列互斥；`revision` 每次保存 +1；`owner=''` 为租户级 |
| `app/settings/catalog.py` | 13 个键分五区；未登记键/敏感标记/类型/作用域由目录统一收口；资源上限与 `app.scheduling.models` 由单测锁定 |
| `app/settings/store.py` | `get/list` 不含明文，`read()` 才解密；`rotate_secrets` 先全验后写；未知键、缺密文、标记不符一律 `StorageBackendError` |
| 授权 | `Action.MANAGE_SETTINGS` → `Role.TENANT_ADMIN`，并加入 `AUDITED_ACTIONS` |
| 单元测试 | `test_settings_{crypto,catalog,store}.py` → **32 passed in 5.10s** |
| MySQL 集成 | `CDA_STORAGE_IT=1 … test_settings_store_mysql.py` → **6 passed in 2.15s** |
| 存储回归 | `test_storage_docker + test_run_store_mysql + test_storage_isolation` → **6 passed in 2.53s** |

边界：v3 管理端点、轮换命令与设置页尚未接入（后续切片）；MySQL 容器当时为 `Exited (127)`，`docker start cda-storage-mysql` 恢复 healthy 后才执行迁移；ruff 仍不可用。

`phase7_settings` 只对 test profile 执行；main profile 未执行 DDL，仍停在原迁移集，因此用 main 启动服务会因缺迁移 fail-closed，需部署方显式执行 `make db-init PROFILE=main`（仍需 `CDA_ALLOW_MAIN_DDL=1`）。

### 设置 API 与密钥轮换（2026-11-25）

| 项 | 实测 |
|---|---|
| v3 端点 | `GET/PUT/DELETE /api/v3/settings/{tenant}/personal[/{key}]` 与 `/admin[/{key}]`；个人项 owner 取自会话主体，管理员项读写均需 `Action.MANAGE_SETTINGS` |
| 鉴权关闭 | `AuthMode.NONE` 下 GET 仍可读并带 `writable=false`；PUT/DELETE 服务端 403（`mode=none`），不靠前端隐藏 |
| 不可见/越权 | 非成员访问个人项 404；非管理员访问管理员项 403，授权层同时写 denied 审计 |
| 主密钥启动检查 | 装配期 `ensure_key_ready()`：库里有密文而缺 `CDA_SECRET_KEY` → 启动失败 |
| 轮换命令 | `python -m app.settings.rotate --profile test`（`CDA_SECRET_KEY` + `CDA_SECRET_KEY_NEW`；main 需 `--allow-production`；只输出条数与 key_id） |
| 单元测试 | `test_settings_api_v3.py` 10 例 + `test_settings_rotate.py` 6 例；全量 `tests/unit` → **1578 passed in 1057.18s** |
| MySQL 集成 | `CDA_STORAGE_IT=1 … test_settings_api_mysql.py + test_settings_store_mysql.py` → **7 passed in 5.68s** |

后续切片（7A-4 模型提供方、7A-5 管理端点、7A-6 设置页、7A-7 令牌配额与危险操作确认）的逐条命令与输出以 `PROGRESS.md` 为准。边界：浏览器截图回归需真实 v3 + MySQL 部署，本轮未执行；`phase7_*` 迁移只对 test profile 执行，main profile 待部署方显式执行；未推送。静态检查经 `uv tool run --offline ruff check` 可用，本轮 5 个 Python 文件 All checks passed。
