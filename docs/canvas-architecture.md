# 画布架构与视口约定

面向 `web/src/components/blockdiagram/` 与 `web/src/lib/blockdiagram/`。
这里只描述“结构权威是浏览器里的手绘图”这条链路，不涉及 run 证据、仿真或综合结果。
定位是 **RTL 架构框图编辑器 / AI 评审辅助**，不是 EDA 工具。运行详情中的轨迹投影是另一条只读证据链。
阶段 11 只核对并补充本说明；不等于阶段 9 浏览器回归已完成。

## 分层

| 层 | 位置 | 职责 |
|---|---|---|
| 文档模型 | `lib/blockdiagram/doc.ts`、`ops.ts` | `schema:2` 文档、`Op` 补丁、`applyOps`；不存文件内容 |
| 撤销栈 | `lib/blockdiagram/history.ts` | 100 步、600ms 合并；拖拽抬手才提交一条 `move_blocks` |
| 空间索引 | `lib/blockdiagram/spatial.ts` | 四叉树，只索引当前 scope；编辑走 `syncSceneIndex` 增量更新 |
| 草稿 | `lib/blockdiagram/drafts.ts` | 按 API 可用性选择 IndexedDB / localStorage / 内存；旧 v1 只读迁移，键按设计名区分；运行失败不自动改道 |
| 视口/几何 | `lib/blockdiagram/viewport.ts`、`render/geometry.ts` | `screen = world * k + offset`；引脚锚点、走线点 |
| 渲染 | `lib/blockdiagram/render/*` | Canvas 2D；`SymbolDef` 提供几何，`palette.ts` 读设计令牌 |
| 状态层 | `components/blockdiagram/useBlockEditor.ts` | 文档/选择/视口/草稿/Worker 任务全部在这里收口 |
| 交互 | `components/blockdiagram/BlockCanvas.tsx` | 只做“指针 → 命令”的翻译 |

```mermaid
flowchart TB
  UI[BlocksPage / 工具条 / 检查器 / 命令面板] --> Editor[useBlockEditor 状态与命令]
  Pointer[BlockCanvas 指针与键盘事件] --> Editor
  Editor --> Ops[Op / applyOps / History]
  Ops --> Doc[CanvasDoc schema 2：唯一结构权威]
  Doc --> Draft[DraftStore：本浏览器草稿]
  Doc --> Tasks[Worker：布局 / 检查 / 路由]
  Tasks --> Editor
  Editor --> Scene[RenderScene：当前 scope / 索引 / 视口 / 选择 / Palette]
  Scene --> Renderer[Renderer 接口]
  Renderer --> C2D[Canvas2DRenderer：当前 UI 实现]
  Renderer -. 预留未实现 .-> GL[WebGLRenderer]
  Tokens[CSS tokens / metrics / geometry / LOD] --> Scene
  Editor --> AI[显式 AI 评审：scopeToLegacy 投影]
```

`BlockCanvas` 当前直接创建 `Canvas2DRenderer`，并非已经接入可切换工厂；图中的 Renderer
是已有契约，不表示 WebGL 可运行。Worker 输出只更新草稿/检查结果，不能成为仿真证据。

## Renderer 契约与 WebGL 扩展

权威定义：`web/src/lib/blockdiagram/render/types.ts`；工厂：`render/index.ts`。

```ts
interface Renderer {
  readonly kind: RendererKind; // "canvas2d" | "webgl"
  setScene(scene: RenderScene): void;
  setSize(cssWidth: number, cssHeight: number, dpr: number): void;
  invalidate(region?: Rect): void;
  flush(): void;
  hitTestBlock(screen: Point, slack?: number): string | null;
  hitTestNet(screen: Point, slack?: number): string | null;
  hitTestPort(screen: Point, slack?: number): PortHit | null;
  screenToWorld(screen: Point): Point;
  worldToScreen(world: Point): Point;
  dispose(): void;
}
// RendererFactory(canvas: HTMLCanvasElement | null): Renderer | null
```

- `RenderScene` 只读消费 doc/scope/index/viewport/selection/hover/issues/style/palette 与显示开关；
  Renderer 不执行编辑、持久化、AI 或服务端业务。
- `setSize` 的宽高与命中输入是 CSS px，DPR 仅用于 backing store；世界↔屏幕变换只由同一视口公式定义。
- `invalidate` 标脏，rAF 合批绘制；`flush` 提供首帧/测试的立即绘制，`dispose` 释放资源且必须幂等。
- 当前 `render/webgl.ts` 是显式占位：除 `dispose` 外操作抛 `RendererUnavailableError`（UNSUPPORTED）。
  `createRenderer("webgl", canvas)` 不自动回退，也不证明初始化成功。

新增可用 WebGL 的步骤（未来工作，本轮未实施）：

1. 在现有 `webgl.ts` 实现完整 Renderer，探测上下文与能力；初始化/上下文丢失必须明确报错。
   复用 `metrics.ts`、`palette.ts`、`symbols.ts`、`geometry.ts`、`routing.ts` 和 LOD，不另造几何/主题规则。
2. GPU 绘制与 CPU 命中使用同一世界坐标几何与当前 scope 的 SceneIndex；避免 DPR、缩放或端口锚点漂移。
   实现网格、线、块、连接点、总线标签、选择/悬停与问题提示，不返回空画面冒充成功。
3. 将 `BlockCanvas` 的 ref 类型改为 Renderer，生命周期接入 `createRenderer`，增加明确的后端选择与
   `RendererUnavailableError` 回退提示。已获取 WebGL context 的 canvas 不能保证再获取 2D context，
   降级时需重新挂载 canvas；原 Renderer 必须先 dispose。
4. 两种实现共享契约测试：null canvas、DPR/resize、坐标往返、各 LOD 命中、scope 隔离、主题、
   选择联动、context loss、反复挂载释放。另做真实浏览器像素/交互对照与同口径 10k 块/20k 线基准。
5. 通过上述测试和基准后再开放选择开关；不修改 CanvasDoc、AI 请求或撤销历史来适配 Renderer。

## 层级文档模型

权威类型为 `lib/blockdiagram/types.ts`，解析与投影在 `doc.ts`：

- `CanvasDoc.schema = 2`；blocks/nets 按 id 的 Record 保存，block_order/net_order 给确定顺序，cursor 管新 ID。
- `CanvasBlock.parent_id = null` 属根图，否则属父块子图；collapsed 只影响展示，不删除子块。
- `CanvasNet.scope_id = null` 属根图，否则属 owner 块子图；端点为 `{block, port}` 引用而非复制端口内容。
- `listBlocks` / `listNets` 只返回当前 scope；`ancestorPath` 形成面包屑。owner 自身端口可作子图边界，
  与当前子块端口一起受 `isInScope` 校验。不能把任意跨层连线当合法内部网。
- 解析预算：最多 10000 块、20000 网、8 层 scope；保留父引用、端点与循环层级校验。
  `docFromLegacy` 只读导入 schema 1，根图 ID 保留；旧草稿键不删除。
- `scopeToLegacy` 给旧 AI 的是当前子块及两端都内部的连线投影，**省略 owner 边界**，
  不是完整层级无损导出。浏览器自动保存不上传；用户显式 Ask AI 会发送页面说明的投影上下文，
  该动作仍不执行 RTL，AI 建议不能当仿真/lint/formal 结论。

已有测试：`doc.test.ts`、`ops.test.ts`、`history.test.ts`、`drafts.test.ts`、
`render/canvas2d.test.ts`、`useBlockEditor.test.ts`、`BlocksPage.test.tsx`。
阶段 11 的全量 Vitest 包含这些测试；本轮未重拍截图或执行阶段 9 专项浏览器回归。

## 视口不变量

1. 视口只有 `{x, y, k}`；`screen = world * k + offset`。
2. **`viewportRef` 与 `viewport` state 必须同时更新**。历史缺陷：适配时只写了 state，
   下一次平移从旧视口起算，表现为"缩放跳回 100% 且越拖越快"。
   现在统一走 `setViewport(next)`，适配统一走 `fitViewport(content)`。
3. 适配（首次加载、`Fit` 按钮、`F`、切 scopes、切设计、自动布局、草稿替换）一律使用
   `fitToReadable()`：包围盒居中，但比例不低于 `FIT_MIN_ZOOM = 0.6`。
   图比视口大时接受"放大后可读 + 平移"，不再给一张看不清的缩略图。
4. 平移：右键/中键拖、空格 + 左键拖、滚轮。滚轮平移不改变 `k`；`Ctrl/⌘ + 滚轮`
   以指针为锚点缩放（锚点下的世界坐标不动）。
5. 平移按"上一次位置 → 当前位置"的增量累加，不能用"起点 → 当前位置"，否则会重复叠加。

## 细节分级（LOD）

阈值集中在 `viewport.ts` 的 `LOD`，渲染与命中逻辑共用：

| 阈值 | 含义 |
|---|---|
| `text 0.32` | 低于此值只画色块 |
| `ports 0.24` | 低于此值不画端口圆点/引脚 |
| `nets 0.16` | 低于此值连线退化为直线 |
| `labels 0.55` | 高于此值才画端口名与位宽 |
| `detail 0.7` | 高于此值才画块副标题 |
| `grid 0.18` | 低于此值网格淡出 |

`FIT_MIN_ZOOM` 取 0.6，落在 `labels` 与 `detail` 之间：初始视图直接进入"有端口名"的档位。
块名在画布内按可用宽度截断为省略号，完整名称在悬停 tooltip 里显示。

## 渲染顺序

`grid → nets（批量描边）→ blocks（symbol/card）→ junctions → bus labels`。
连线坐标由 `geometry.wireShape()` 统一给出，schematic 风格使用正交路由，card 风格使用曲线；
命中检测复用同一批点，避免"看不见却能点到"。

## 草稿加载

- 读取超时 `DRAFT_LOAD_TIMEOUT_MS = 3000`：IndexedDB 被其他标签页阻塞时不把页面卡在 loading，
  直接显示模板并提示；迟到的草稿在用户尚未编辑时仍会被采纳，避免自动保存覆盖用户数据。
- 保存 400ms 防抖；写失败常驻状态栏错误，不静默改道到 localStorage。
- 页面声明保持不变：草稿只在本机浏览器，不上传、不执行，不产生仿真/lint/formal 结论。
