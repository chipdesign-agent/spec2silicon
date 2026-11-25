# 控制台与画布共用设计令牌

颜色只出现在 `web/src/tokens.css` 一处；`styles.css`、组件与 Canvas 渲染器一律读 CSS 变量，
代码里不允许再出现十六进制色值。Canvas 的调色板由 `readPalette()` 在运行时读取，
令牌缺失时回退到 CSS 系统色（`Canvas` / `CanvasText` / `GrayText` / `Highlight`）。

## 主题切换

| 场景 | 生效方式 |
|---|---|
| 默认 | `:root` 提供浅色值，`@media (prefers-color-scheme: dark)` 覆盖为深色 |
| 指定主题（截图对比、用户偏好） | `document.documentElement.dataset.theme = "light" \| "dark"` |

显式 `data-theme` 规则写在媒体查询之后，因此优先级更高；两套值保持同一组变量名，
切换主题只需要改一个属性，渲染器通过 `MutationObserver` 监听 `class/style/data-theme` 后重绘。

## 共用入口与控件

- 唯一颜色来源：`web/src/tokens.css`；`styles.css` 只负责布局与变量消费。控制台颜色已从样式文件迁入原令牌文件。
- 主题入口：`web/src/components/ConsoleCommands.tsx` 的 `ThemeControl`；深色、浅色、跟随系统共用根节点 `data-theme`。`cda.theme` 只存主题名，存储失败仍在当前会话生效并提示。
- 命令面板：`web/src/components/blockdiagram/CommandPalette.tsx`。非画布由 `ConsoleCommands` 接 Ctrl/Cmd+K；画布继续由原快捷键入口接入，追加共用命令，不挂第二个监听器。
- 控制台命令：New run、View runs、Design catalog、Settings、Theme: system/light/dark。Escape 只关闭面板。
- Monaco：`svLanguage.ts` 读取当前令牌，`CodeEditor` 监听根节点与系统主题变化，不保留另一套色板。
- 控件映射：表格/表单/标签/折叠区/抽屉共用 `--surface`、`--surface-alt`、`--border`、`--text`、`--text-muted`、`--radius`；严重程度使用 `--ok-*` / `--bad-*` / `--warn-*` / `--info-*`。主按钮前景使用 `--on-accent`，深色主题不沿用白字。
- 图标盘点：当前画布入口使用文本/符号，未找到独立图标库或共用 Icon 组件；阶段 6 沿用这些入口，不安装另一套 UI 或图标框架。该项不能表述为“已复用图标库”。

## 变量分组

`--canvas-*`（画布基底）

| 变量 | 用途 |
|---|---|
| `--canvas-bg` | 画布底色（比页面底色略深/略浅，和外壳拉开层次） |
| `--canvas-block` | 块填充（schematic 风格的符号内部） |
| `--canvas-stroke` | 块边框、端口圆点、引脚线 |
| `--canvas-title` | card 风格标题条 |
| `--canvas-wire` | 普通连线与符号轮廓（原理图风格默认单色） |
| `--canvas-bus` | 位宽 > 1 的总线（阶段 B2 使用） |
| `--canvas-clock` / `--canvas-reset` | 时钟与复位线的区分样式（虚线/颜色） |
| `--canvas-selection` | 选中高亮；未定义时回退 `--accent` |
| `--canvas-grid` / `--canvas-grid-major` | 细网格与主网格 |

`--kind-<kind>-bg` / `--kind-<kind>-fg`（块类型）

覆盖 8 种 `ModuleKind`：`io`、`register`、`counter`、`mux`、`alu`、`logic`、`fifo`、`memory`。
`bg` 是块的浅色底，`fg` 是标题/徽标颜色；同一类型在深浅主题下保持同样的语义色相
（IO 蓝、寄存器紫、计数器绿、Mux 橙、ALU 品红、逻辑灰、FIFO 青、存储棕）。

## 约束

- 新增颜色必须先加令牌，再在 `palette.ts` 里读取；不允许在渲染代码里写死色值。
- 令牌只表达"是什么"（块类型、时钟、复位、选中、错误），不表达"严重程度"以外的判断；
  错误/警告继续复用 `--bad-fg` / `--warn-fg`。
- 深色主题下相邻类型的对比度需要保持在可分辨范围内，新增类型时两种主题都要各加一对值。
