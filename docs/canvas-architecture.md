# 画布架构与视口约定

面向 `web/src/components/blockdiagram/` 与 `web/src/lib/blockdiagram/`。
这里只描述"结构权威是浏览器里的手绘图"这条链路，不涉及 run 证据、仿真或综合结果。

## 分层

| 层 | 位置 | 职责 |
|---|---|---|
| 文档模型 | `lib/blockdiagram/doc.ts`、`ops.ts` | `schema:2` 文档、`Op` 补丁、`applyOps`；不存文件内容 |
| 撤销栈 | `lib/blockdiagram/history.ts` | 100 步、600ms 合并；拖拽抬手才提交一条 `move_blocks` |
| 空间索引 | `lib/blockdiagram/spatial.ts` | 四叉树，只索引当前 scope；编辑走 `syncSceneIndex` 增量更新 |
| 草稿 | `lib/blockdiagram/drafts.ts` | IndexedDB → localStorage（v1 只读迁移）→ 内存；键按设计名区分 |
| 视口/几何 | `lib/blockdiagram/viewport.ts`、`render/geometry.ts` | `screen = world * k + offset`；引脚锚点、走线点 |
| 渲染 | `lib/blockdiagram/render/*` | Canvas 2D；`SymbolDef` 提供几何，`palette.ts` 读设计令牌 |
| 状态层 | `components/blockdiagram/useBlockEditor.ts` | 文档/选择/视口/草稿/Worker 任务全部在这里收口 |
| 交互 | `components/blockdiagram/BlockCanvas.tsx` | 只做"指针 → 命令"的翻译 |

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
