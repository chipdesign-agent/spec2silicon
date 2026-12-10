# Canvas v3 决策记录

按任务要求，执行中遇到的歧义一律按"更简单且可测试"的默认方案处理，并记录在此。

## D1 渲染方案：自研 Canvas 2D，不引入 React Flow / SVG

- 结论：块与线全部由 `CanvasRenderingContext2D` 绘制，不在 SVG 中绘制；不引入 `@xyflow/react`。
- 理由：现有数据模型、纯函数编辑与测试是资产；React Flow 的收益（pan/zoom/minimap）自研成本可控，
  而端口语义、位宽红边、20px 命中区、双击原地改名、层级下钻仍需大量自定义；jsdom 下 React Flow
  依赖真实尺寸测量，组件测试会变脆。
- `@xyflow/react` 已安装但全仓未使用：本轮不动 `package.json` 与 lock 文件，在 `docs/progress.md`
  记录"待移除"。

## D2 图标：不新增图标库依赖

- 结论：不安装 lucide 等新依赖；在 `web/src/components/icons.tsx` 提供一组 16px 线性图标
  （stroke=currentColor，视觉风格与 lucide 一致），全站统一从这里取用，不使用 emoji。
- 理由：任务要求"其他新依赖原则上不加"；图标数量有限（返回/撤销/重做/适应屏幕/导出/折叠/
  删除/复制/AI/主题/命令面板/网格/小地图），本地组件即可覆盖且零包体积。

## D3 分支与提交基线

- `web/` 目录在此前从未入库（`git ls-files web` 为空）。为使每阶段提交可独立审阅，
  在 `feat/canvas-v3` 上先做一个 `phase-0` 基线提交，内容为既有 `web/` 源码与锁文件，
  不含任何功能改动。
- 工作区中既有的后端修改（app/、tests/ 等）不属于本任务范围，保持未提交状态，不纳入任何
  canvas 提交。
- 不推送、不合并、不改其它分支。

## D4 草稿存储：IndexedDB 优先，localStorage 降级

- 结论：主存储为 IndexedDB（库 `cda-rtl-canvas`，store `drafts`，按 design 建键），
  文档带 `schema: 2` 版本号。
- 降级：当运行环境没有 IndexedDB（jsdom 测试、部分隐私模式）时，降级到
  `localStorage` 键 `cda.rtlCanvas.v2.<design>`，状态栏提示"localStorage fallback"。
- 迁移：首次打开时若 v1 键 `cda.rtlCanvas.v1.<design>` 存在且无 v2 草稿，则解析并转换为
  v2 模型。**迁移不删除原键**，解析失败时保留原数据、在状态栏给出提示并使用模板/空图。

## D5 保存口径与退出确认

- 以"草稿写入成功"为已保存：写入成功后退出不弹确认。
- 仅在以下情况弹确认：最近一次写入失败，或 400ms 合并窗口内仍有未落盘改动。
- 写入失败时状态栏常驻"Unsaved draft"警告，并提供 Export 入口。

## D6 Esc 优先级

Esc 依次处理：关闭命令面板 → 关闭右键菜单 → 取消重命名 → 取消拖线 → 取消框选 →
清空选择 → 返回控制台（若草稿未落盘则确认）。输入框聚焦时由输入框自行处理 Esc，
不触发退出（重命名浮层 Esc 只取消重命名）。

## D7 端口命中与缩放

- 端口视觉直径为屏幕 8px，命中半径为屏幕 10px（直径 20px）。所有绘制在屏幕空间完成，
  因此命中区与文字尺寸不随缩放变化；世界坐标只参与几何计算。

## D8 连线规则

- 允许从输出口或输入口起拖，落到相反方向端口；同一对端口不允许重复连线；不同块之间才可连。
- 位宽不匹配仍然建立连线（不偷偷修正），连线标红、状态栏提示，并计入本地校验错误。
- 删除块/端口级联删除其连线，且作为同一条 history 补丁记录，撤销时一并恢复。

## D9 层级模型

- 块带 `parent_id`：`null` 表示根图；非空表示该块属于某个父块的子图（下钻目标）。
- 连线带 `scope_id`：`null` 为根图，否则属于该 owner 块的子图。
- 子图内允许以父块自身的端口作为边界引脚（用于跨层连接）。本轮实现下钻、面包屑、折叠标记，
  不做跨层自动端口推导。
- 深度上限 8，块/端口/连线规模上限见 `lib/blockdiagram/doc.ts`。

## D10 校验与 Web Worker

- `ValidationService` 定义 `validate(doc) => CanvasIssue[]`（全量）与 `lintScope(doc, scopeId)`（单层）；
  本轮同步实现，接口形状可直接改为 `postMessage` 调用（见 `lib/blockdiagram/lint.ts` 注释与
  `docs/canvas-architecture.md`）。
- "无驱动"类警告按块分组：每个块每条规则最多一条，附带端口名列表，不逐端口罗列。

## D11 视觉令牌

- 颜色只允许定义在 `web/src/tokens.css`（CSS 变量，深浅两套）。组件与渲染代码只能通过
  `var(--token)` 或运行时读取的 token 调色板取色，不得出现十六进制色值。
- Canvas 渲染器在挂载/主题切换时读取计算样式，生成 `Palette` 传给渲染器；主题切换后重绘。

## D12 坐标与性能

- 世界坐标 = 画布内容坐标；屏幕坐标 = `world * zoom + offset`。缩放以光标为锚点。
- 绘制采用屏幕空间：文字固定 11/12/13px，端口固定 8px，箭头固定尺寸。
- 视口裁剪使用四叉树；增量更新（块移动/新增/删除时移除并重插），不整树重建。

## D13 原理图风格（追加要求）

- 块外形由 `SymbolDef` 描述（尺寸、标题栏高度、引脚长度、外形类型），渲染器不硬编码块形状；
  两套符号库可切换：`card`（卡片，默认）与 `schematic`（原理图）。
- 原理图风格：AND/OR/NOT/XOR/NAND/NOR/Mux 用标准门符号；寄存器/功能块为方框，
  寄存器带时钟三角标记；引脚为伸出块体的短线，输入在左、输出在右；端口名画在框内。
- 原理图连线使用正交三段式路由（`H → V → H`），路由函数为独立纯模块，输入输出都是普通数据，
  后续可替换为避障算法并搬进 Worker。
- 连接点只在“三条及以上连线共享同一个端点（端口/分支点）”时画实心点；两条线交叉不画，
  一条线结束在另一条线中段（无共享端口）也不画。理由：数据模型的连接只存在于端口之间，
  第一版无避障时误重叠的线不应被误认为连接。
- 总线用粗线 + 斜杠位宽标记，端口与网名统一 `name[msb:lsb]`；位宽标签沿路径弧长寻找
  不压块体的落笔点（文字包围盒参与判定），找不到就省略——宁可少标也不把字叠到端口名上。
  时钟线在原理图风格下用虚线，复位线保持实线，两者颜色均来自调色板。
- 单色线条为主，颜色只用于选中/悬停/错误/时钟/复位；`LOD.nets`（0.16）以下连线退化为
  直线并批量成一条路径描边（两万线一次 stroke），此时不再区分总线/时钟/复位，
  仅对选中、悬停、错误线单独上色。
- "自动布局"按信号流分层（输入左、输出右），本轮用简单拓扑分层，算法在 Worker 中运行；
  后续可替换为 ELK。

## D14 阶段 2 基准口径

- 基准图用 DAG（只连 `i < j`）：随机有向图会形成巨型 SCC，`layeredLayout` 的环松弛最坏近似
  O(n²)，测到的就不是正常信号流路径。DAG 既符合“信号流”语义，又能保证 10k 规模可测。
- 基准只记录浏览器实测：页面把原始 JSON 写进 `<pre id="report">`（同时挂 `window.__BENCH__`），
  数据落盘为 `docs/bench-phase2.json`；动作只读，不写仿真/校验/形式结论。
- 每档缩放额外记录视口内的块/线数量（`visible`），否则“10k 图重绘耗时”无法解释——
  同一缩放级别下视口只看到其中一部分。
- 报告环境（HeadlessChrome、软件光栅、DPR、硬件线程数）与采集方式随数据一起记录；
  不用 `--virtual-time-budget`，因为它会冻结 `performance.now()`，使所有耗时为 0。

## D15 阶段 3 交互与应用集成

- 状态层集中到 `useBlockEditor`：组件只做「指针 → 命令」翻译，文档变更一律走
  「构造 Op → `applyOps` → `syncSceneIndex` → `history.commit`」；不产生整图快照，也不在组件里改 doc。
- 拖拽不入撤销栈：`moveLive` 每帧只更新文档（带 20px 吸附），抬手 `commitMove` 用拖拽起点
  合成一条 `move_blocks` 补丁；这样 100 步撤销栈不会被一次拖动刷满。
- 删除块在 UI 层展开后代（`withDescendants`）：`ops.deleteBlocksOps` 故意不做级联，
  因为补丁语义要保持最小；但 `parent_id` 悬空会让 `parseDoc` 拒绝整张图，所以入口必须自己补齐。
- 连线沿用点击式（output → input），不做拖拽临时线：命中端口优先于块体，pending 期间 Esc 取消，
  位宽不匹配仍连接并由检查器/问题面板提示。理由是第一版不引入临时线渲染与跨风格命中差异。
- 框选用绝对定位 `div` overlay，不用 SVG/React Flow：库本身不依赖 SVG，
  屏幕矩形在抬手时经 `screenToWorld` 换成世界矩形再走四叉树。
- 视口交互：空格/中键/右键拖 = 平移；滚轮 `preventDefault` 且以指针为锚点缩放（必须非 passive 监听）；
  双击有子图的块 = 进入子图，双击空白 = 适配全图。
- 草稿保存 400ms 防抖、校验 250ms 防抖、拖拽中不跑 lint；保存失败常驻状态栏错误，不静默改道。
- 路由切换而非重写：`/canvas` 指向新的 `BlocksPage`，旧 `CanvasPage` 保留在 `/canvas/legacy`，
  既有测试与旧链接不破坏；`main.content` 只在画布路由加 `content-blocks` 去限宽。
- 容器托管多入口：`vite.config.ts` 显式声明 `index/schematic/bench`，因为 `serve_web.py` 读的是
  `web/dist`，缺入口时演示页会被 SPA 回退吞掉；部署只需重建 dist + `docker restart cda-app-web`。
- 阶段 3 不添加新色值：画布配色仍全部来自 `readPalette` 读取的 CSS 令牌，新加的 `blocks-*` 样式
  只引用既有 `--bg/--surface/--border/--text/--accent/--bad-*/--warn-*/--info-*`。

## D16 原理图风格的块类型着色（B3 修正 D13）

D13 规定原理图为“单色线条为主”，但追加需求 B3 要求寄存器/存储/计数器/组合逻辑/IO/FIFO
在图中可直接区分。两者冲突时按“更简单且可测试”处理：

- 方框类符号（io/register/counter/logic/fifo/memory/alu）的填充与描边改用 `--kind-<kind>-bg/fg`
  令牌；连线、引脚、时钟三角仍为单色，选中/悬停/错误/时钟/复位色的优先级不变。
- 门与 Mux 继续用标准单色轮廓，不参与着色，也不加类型标签：外形本身已经足够区分。
- 方框在块名与端口区之间加一条 kind 色分隔线（标题条），并在右下角贴一个跨在底边上的
  kind 色小标签（`REG/CNT/RAM/FIFO/IN/OUT/&`）；标签放在底边上而不是标题行，
  是为了不缩短块名的可写宽度——FIFO 模板在 60% 适配比例下仍要能显示完整块名（A2）。
- 不新增颜色字面量：所有颜色仍来自设计令牌与 `readPalette`。

## D17 连线通道错开与可选网名（B4）

B4 要求“同区域平行重叠的线错开，先简单通道偏移，不引入避障算法”：

- 只处理 schematic 的三段式路由：竖直段固定在 `routeMidX`。按 midX 落桶（容差 4 世界单位），
  桶内按 `net_order` 定序、居中分配 `(i - (n-1)/2) * channelStep`（14 世界单位）。
  单线不分配，同水平/同垂直与 card 风格也跳过；偏移只平移竖直段，不改变端点。
- `routeMidX` 由 `orthogonalRoute` 与 `channelOffsets` 共用，避免“算通道”和“画线”两套规则漂移；
  渲染、命中测试与连接点都用同一份偏移（按 doc + 风格缓存，doc 不可变）。
- 不做避障：偏移后可能更贴近块体，但换来的“线可分辨”是 B4 的验收目标，也便于单测。
  已知限制：四叉树的 net 包围盒仍按未偏移的贝塞尔控制点估算，极端贴边时可能晚一帧裁剪。
- 网名标签是“可选显示”：默认开启，工具栏 `Net names` 可关；只在 `k >= LOD.detail` 且线长
  超过 `netLabelMinLength`（260 世界单位）的单线上写，总线已由位宽标签覆盖。
  标签沿弧长找避开块体且不与本帧已画标签重叠的位置，找不到就不写。
- 基准（`bench/main.ts`）显式关闭网名标签，保证 10k 块基准与 B4 之前口径可比。

## D18 选中联动高亮与悬停网名（B5）

B5 要求“选块亮相连线、选线亮整条网、悬停显示网名与位宽”，不新增数据字段：

- 选中块：`drawNet` 里用 `selectedBlocks` 判断端点归属，相连线颜色取 `palette.accent`、线宽至少 `hoverWidth`，
  不相关的线 `globalAlpha = 0.3`；块自身仍由既有 selection 环标记。
- 选中线：整条网用 `palette.selection` + `selectedWidth`；两端块在槽位外画 accent 聚焦环，
  两端引脚画 accent 圈（`portDiameter/2 + 3`，只圈具体端口，不整块描边），其余块与线 `globalAlpha = 0.3`。
  聚焦环与引脚圈都走 `symbolFor`/`portAnchor`，不硬编码几何，与通道偏移无关。
- 颜色只用 `palette` 令牌；jsdom 里 `--canvas-selection` 回退到 `--accent`，测试不依赖两者可区分。
- 悬停 tooltip 复用 `geometry.netTitle(doc, net)`（源端口名 + 两端较大位宽），块名优先；
  只改前端展示，不改 AI 请求体与发送内容。
- 淡化阈值固定 0.3 alpha（与既有 LOD 淡化一致），不引入动画：避免在 10k 块场景下触发额外重绘。

---

# 平台整改（`feat/platform-overhaul`）决策记录

> 上半部分属于画布 v3（= 整改的阶段 9）。本段记录整改阶段 0–11 的默认决策。

## P1 反代保留既有路径，不改成 `/api/v2`

- 任务书示例写法是"控制台 API 经同源路径访问（如 /api/v2 → 8000）"，但同时要求
  "不得修改既有路由与 run ID 格式"。
- 结论：8080 直接把 `/v2/*` 反代到控制台 API（保留原路径），`/api/v3/*` 反代到企业服务。
  两者都不重写前缀，前端 `client.ts` 的 `/v2/...` 与 `enterprise.ts` 的 `/api/v3/...` 一行不用改。
- 理由：同源的目的是"页面与接口同一个源"，与路径前缀叫什么无关；改前缀会连带改 API 路由、
  run 链接、导出与既有测试，收益为零、风险是破坏书签与历史链接。
- 若将来要换成 `/api/v2`，只需在 `scripts/serve_web.py` 的 `_forward` 里加一次前缀映射，
  前端与后端都不用动。

## P2 反代失败一律 JSON，绝不回退 SPA

- 未配置 upstream → `503 CONSOLE_UNAVAILABLE` / `V3_UNAVAILABLE`；上游不可达 → `502 CONSOLE_UNREACHABLE` / `V3_UNREACHABLE`。
- 错误体里只有"能否连接"的通俗说明，**不含**上游主机名与端口（这些只属于运维侧）。
- 理由：接口路径回退成 `index.html` 会让前端把 HTML 当 JSON 解析，报出与真实原因无关的错；
  同时避免把内部拓扑写进用户可见响应。

## P3 运行时配置：`/config.json` 而不是构建期变量

- `scripts/serve_web.py` 新增 `GET /config.json`（`Cache-Control: no-store`），返回 `{"api_base_url": ...}`；
  前端启动时先读它再挂载 React，读不到（404/超时/非 JSON）就退回同源，不阻断启动。
- 取值只接受空串、`/` 开头的相对路径、`http(s)://`；其它（如 `javascript:`）启动即 `SystemExit`。
- `VITE_API_BASE_URL` 不再被读取：构建期地址会让"换地址必须重新构建"，与"无需重新构建即可修改"冲突。
- 开发态用 `vite.config.ts` 的 `server.proxy`（`/v2`→8000、`/api`→8001）复现同一套相对路径语义。

## P4 企业入口：只由探测决定，checking 也隐藏

- 探测 `GET /api/v3/health`，**仅 200** 视为可用；超时 2.5s，异常与其它状态一律不可用。
- 不可用时：侧边栏整个 Enterprise 分组隐藏、`/enterprise` 路由不注册（落到既有的 NotFound），
  控制台页面不出现任何"未部署"占位面板。
- 探测中（`checking`）同样不显示入口：先显示再消失比"根本不显示"更像故障。
- 组件测试没有 Provider 时默认 `"available"`，保持既有画布/企业相关测试的注入式契约不变。

## P5 同源相对路径在客户端拼成绝对地址

- `createClient` 的 `baseUrl` 允许为空串（同源）或相对路径；真正发请求时用
  `resolveRequestUrl()` 补上 `window.location.origin`。
- 理由：请求仍然只发往当前源，但地址是绝对的，既有测试里 `new URL(String(input))` 的
  stub 仍能解析，不必为了改地址而改测试。

## P6 `CDA_AUTH_MODE` 默认 `oidc`：开关本身就是回滚路径

- 三种模式只在 `app/api/v3/deps.py` 的 `get_identity` 一处分叉，下游授权（`AuthorizationService`）、
  审计、路由都不按模式分支；`oidc` 分支即阶段 2 之前的代码原样。
- 默认值必须是 `oidc`：未设置环境变量的既有部署行为零变化，切回 `oidc` 就等于回滚本次改动。
- `none` 映射为隐式主体 `user:local` + 默认空间 `local/default/local`；`local_token` 映射为
  `user:local-admin` + `local/default/dev`。两者工作区 ID 分开，避免同一个库先后切换模式时
  "所有者不是本地主体"的接管冲突（`ensure_local_access` 发现所有者不一致会直接失败）。
- `none` 与 `local_token` 都不读取 Cookie 会话，因此 `require_csrf` 天然放行；`require_session`
  仍然 401（登出、读取 CSRF 令牌这类动作在本地模式下没有意义）。

## P7 `local_token` 只能回环绑定，浏览器控制台不做本地登录

- `local_token` 在 `create_v3_app(bind_host=...)` 校验监听地址：只接受 `127.0.0.1` / `::1` /
  `localhost` / `localhost.localdomain`，否则 `ConfigurationError` 拒绝启动。容器监听 `0.0.0.0`，
  所以 compose 里的 `CDA_AUTH_MODE` 只允许 `oidc` / `none`。
- 浏览器控制台不提供"输入本地令牌换 Cookie 会话"的表单：会话 Cookie 是 `Secure`，
  在 http 回环上可能被浏览器丢弃，硬做会得到"登录成功但立刻 401"的假象。控制台改为常驻
  "开发模式"警示 + 提示用 `Authorization` 头调接口。
- 首启引导令牌：`ensure_bootstrap` 只在"该主体从未消费过任何令牌，且当前没有未过期的可用令牌"
  时签发一个 24h 的一次性令牌；明文只在 `serve` 启动时写 stderr 一次，数据库只存
  `sha256:` 哈希，一次性令牌依赖 `UPDATE ... WHERE used_at IS NULL` 的原子消费。
- 引导令牌不是"永久管理员密码"：推荐路径是先用它 `POST /api/v3/service-tokens` 换一个
  `service:` 长期令牌（`local_token` 模式同样接受服务令牌），之后一直用服务令牌。
  已消费后重启不会再打印，避免把它固化成共享口令。

## P8 `PlatformDatabase.connection()` 改为"块即事务"

- 阶段 2 实机验收发现：`connection()` 之前只 `close()`，未提交的写入被服务器回滚——
  成员关系、会话、令牌都会"写成功但不落库"。`space_store` / `identity_store` /
  `local_token_store` 的写入大多走 `connection()`，所以这是静默丢数据，不是单点问题。
- 修法：`connection()` 正常退出 `commit()`，异常 `rollback()`（回滚失败时保留原始异常）；
  `transaction()` 语义不变，需要 `SELECT ... FOR UPDATE` 或多语句原子执行时继续用它。
- 验证：`none` 模式下 `/api/v3/auth/session` 的 `roles` 从 `[]` 变为三条绑定；
  `platform_local_tokens` 中一次性令牌出现 `used_at`，服务令牌持久化后可再次认证。

## P9 平台表与依赖锁

- `platform_local_tokens` 用 `CREATE TABLE IF NOT EXISTS` 追加，不改旧表旧列，因此
  `SCHEMA_VERSION` 保持 1；`python -m app.persistence.migrate` 可重复执行（连跑两次结果一致），
  与 `serve` 一样优先读命令行环境变量、其次仓库 `.env`。
- `PyJWT[crypto]` 未安装时：`oidc` 模式仍是 `_jwt_module()` 惰性导入 + fail closed，本地两种
  模式完全不受影响；锁文件条目待允许联网的会话补齐（`BLOCKERS.md` BLOCKER-008）。

## P10 共享 results.xml 判定，不在企业流程再写一份

- `app/tools/eda/results_xml.py:assess_results_xml` 组合既有 `parse_results_xml` 与
  `app/models/results.py:derive_simulation_verdict`；原 `CocotbRunner` 和企业 verdict 共用。
  保留原 tests/expected/failures/skipped 语义；不以 stdout 的 PASS 或退出码 0 代替 XML。
- 解析器拒绝零 testcase、声明计数冲突、坏 XML、DOCTYPE/ENTITY、链接及超 16 MiB 文件。
  原流程与企业流程对 PASS/failure/error/skipped/数量不符有同源测试断言。
- 企业层只增加作业收口条件：检查 scope/job/attempt/fencing/container/image 身份，归档 XML 字节，
  对归档后的同一快照解析，核 `execution.json` 的 `make.run`、实际退出与停止状态。
- 计数、verdict、outcome、原生证据及报告引用先写 `platform_simulation_results`，然后才返回 PASSED；
  落库失败收口 BLOCKED，不能先报成功。新增表用幂等 DDL 追加，不删改旧表旧列，不提升 schema 版本。

## P11 独立 Worker 是装配根，容器只执行固定仿真入口

- `python -m app.scheduling.serve` 装配既有 `WorkerLoop`、`HostSandboxController`、
  `ManagedDockerExecutor` 与共享 verdict；`--once` 供验收，默认持续轮询；finally 停止 Worker 心跳。
- API 和 Worker 使用同一个 `JobCommandPolicy.approved_payload`。提交的 argv/契约如果与当前登记漂移，
  Worker 拒绝执行；命令设计从注册表取期望测试数，阶段 3 不开放参数/用户 RTL 覆盖。
- `job_simulation` 在容器内只复用 `CocotbRunner` 执行登记 golden + visible，不读凭据、不连接平台库；
  原生 `results.xml`/`execution.json` 用独占写入导出。数据库和 Artifact 操作留在宿主装配层。
- 源码只读挂 `app/` 与 `examples/`，独占 scratch 可写；企业沙箱固定 network=none、read-only、
  cap-drop=ALL、no-new-privileges，不挂 socket、不使用 --rm。确认停止才能释放租约；
  未确认时不伪造 DEAD、不写 execution 终态。保留失败版本及容器，恢复/清理未作为本阶段验收。

## P12 本地镜像身份与备用编译器探测

- Worker 启动要求真实 docker.info 与本地镜像解析，禁止隐式拉取/none 降级；解析成功后固定 image_id，
  标签重指向不能换镜像。本地镜像没有 RepoDigests 时使用真实 image_id，不拼接伪 manifest digest。
- 实测验收使用已有 `cda-app:1.0`；`cda-eda:6.9` 缺 PyYAML，无法直接运行新应用入口。
  没有改默认旧镜像、重建或拉取。镜像版本和适用边界登记在 `COMPAT.md` §17。
- 实机 triplet-only 工具链暴露 `_tool_version` 的裸 g++ 缺失异常阻断备用探测。
  现在只捕获 `ToolNotInstalledError` 后继续白名单备用探测，全部缺失仍 NOT_INSTALLED、
  执行过但无有效版本仍 UNSUPPORTED；版本来自真实输出，不创建软链、不伪造可用。
- Docker Desktop 的 NanoCpus 按实际单位换算 cpu_quota，修复已批准 CPU 被错误拒绝；
  有对应边界单测，不把单次 stats 当硬件峰值或压测结论。

## P13 阶段 3 门禁与通过范围

- 实机四项断言：企业提交到 PASSED；XML 7/0/0 归档落库；两沙箱实际 NetworkMode=none；
  /bin/true 无 XML 虽退出 0 仍 BLOCKED；同一 FIFO 在原 `CocotbRunner` Docker 路径与企业路径
  verdict/计数一致。证据见 Git 历史中的 `docs/progress.md` 阶段 3，失败尝试一并保留。
- 原流程对照改用其既有 `eda_executor` Docker 装配，避免宿主非交互 PATH 缺 Verilator；
  不改变产品判定、不把环境缺失当 PASS。测试夹具 XML 只测契约，不充当实机证据。
- 本阶段不声明真实 OIDC/商业 EDA/六设计参数组合/隐藏套件/恢复压测通过，也不扩展企业作业为
  完整 v2 工程交付。阶段 3 验收与回归未收尾前不进入阶段 4。

## P14 阶段 4 数据权威收敛：MySQL 元数据、MinIO 字节

- 结论：`platform_runs` 是 v2/v3 运行元数据权威；报告正文、RTL、日志、波形与导出包以 MinIO 为字节权威；本地目录只作可重建缓存。
- `platform_runs` 只保存状态、时间、attempt、错误、历史、隔离、`counts_text` 与报告 `ArtifactRef`；列表/摘要不读取报告正文。
- 删除 SQLite 运行读取路径及 `CHIPDESIGN_V2_STATE_DB` 分支，不保留持续双写、outbox、projection head、切新读闸门、cutover/rollback。
- 保留 `RunProjection`、`RunQueryService`、统一授权读取与 `EnterpriseRunSource`；scope 仍只来自显式映射或企业来源行，不从 run_id 前缀推断。
- 理由：单一权威避免判定分叉与缓存被误当作远程副本；投影契约保留可减少调用方与授权链路改动。

## P15 单实例三 profile 与显式迁移

- 结论：单 MySQL 实例使用 `cda_main` / `cda_test` / `cda_scratch`，MinIO 使用三个独立桶；`CDA_MYSQL_PROFILE` 默认 main，只有 main 回退旧 `CDA_MYSQL_*`。
- main 运行账号无 DDL；显式迁移使用 `CDA_MYSQL_MAIN_MIGRATION_USER/PASSWORD`，并要求 `--allow-production` 与 `CDA_ALLOW_MAIN_DDL=1`。test/scratch 使用各自账号，不回退 main。
- `ensure_schema()` 翻转为只读校验：缺表、缺迁移标记、版本或 DDL checksum 不符即启动失败；建表只发生在 `schema-apply` / `db-init`。
- 统一入口 `make db-init PROFILE=<profile>` 只对指定 profile 应用 schema、创建桶并写硬配额；未迁移即启动失败的处理顺序写入 runbook。
- 理由：显式边界防止测试误写生产，也让部署顺序可审计；不提供自动升级或隐式回滚。

## P16 旧 SQLite：只读归档后下线，不导入

- 结论：旧 `runs/v2/api.sqlite3` 以 `mode=ro&immutable=1` 与 `query_only` 打开，导出 JSONL 与 manifest；存在未合并 WAL 时拒绝归档。
- manifest 记录源库大小/checksum、总行数、逐表行数、逐行 sha256、JSONL checksum 与逻辑内容 checksum；导出后重新只读打开源库逐行复核。
- 只有复核通过才发布最终归档目录并允许停止旧版本读取；失败保留暂存目录，不发布、不删除源库。原文件不删除、不改写、不导入 MySQL。
- 理由：历史证据保持可独立校验，同时避免一次性导入引入映射歧义和持续双写。

## P17 MinIO 故障语义：列表降级读取，正文依赖 fail-closed

- 结论：MinIO 不可用不阻止服务启动；列表/摘要只读 MySQL 状态列与 `counts_text`，Artifact 元数据列表只读 MySQL 索引。
- 详情、导出与 Canvas 需要权威正文时，MinIO 故障原样映射为 `StorageBackendError` / HTTP 503；不回退 SQLite，也不把本地缓存当作 MinIO 可用证据。
- MySQL 不可达或 schema 未迁移仍导致启动失败。
- 理由：把元数据可用性与正文可用性分开，避免一个存储故障拖垮全部只读页面，同时不伪造正文证据。

## P18 破坏性守卫、WSL ext4 数据根与资源上限

- 结论：`db-reset` / `minio-clear` 在代码层校验目标名：test profile 必须含 `test`，scratch 必须含 `scratch`；main 一律拒绝且不提供 force。
- MySQL/MinIO 数据目录改为 `CDA_STORAGE_DATA_ROOT` 下的 bind mount；由显式配置、`CDA_WSL_HOME`、XDG/HOME 推导，拒绝 `/mnt/*` drvfs，不写死个人路径。
- Compose 设置 MySQL 2 CPU/2 GiB/256 PID、MinIO 1 CPU/1 GiB/256 PID、`minio-init` 0.5 CPU/256 MiB/64 PID；桶硬配额默认 main 100 GiB、test/scratch 各 20 GiB。
- 初始化 SQL 只含占位密码，真实口令仅从环境变量注入；`storage-purge` 禁用，不删除卷或数据目录。
- 理由：把破坏性操作和容量边界前移到代码/配置层，避免依赖运维记忆；旧命名卷保留为历史，不自动迁移或删除。

## P19 阶段 4 验证边界

- 本轮只实现，不运行 pytest、ruff、mypy、compileall、Compose 校验、数据库初始化、桶创建、配额写入、SQLite 归档或真实故障注入。
- 因此不声称迁移、归档、MinIO 503、资源上限或集成测试通过；统一测试时须使用 test profile，MySQL/MinIO 不可用返回 `InfrastructureFault`/69，不 skip。
- 历史 `COMPAT.md` 中命名卷与镜像实测记录保留，阶段 4 配置另标“已实现、未实测”。

## P20 阶段 6 控制台：展示、查询与证据边界

- 展示元数据（显示名/摘要/难度/资源标签）不进 Profile digest；注册表决定可请求组合，展示层不另建副本。
- 预设（Quick check / Full verification）只修改运行选项与 Formal 任务，不改 seed / timeout / debug attempts；确认步骤只列与默认请求不同的字段，预览与提交共用 `buildRequest`。
- `/v2/runs` 分批：`limit ≤ 200`、默认 50；序号按 `offset + index + 1` 生成，旧保存视图的最长/状态排序在服务端模式下退回 `newest`，因为服务端只支持 newest/oldest；200 条以外不声称可搜。
- 详情页把无 `stages` 的旧/摘要报告视为“无阶段级报告”：不崩溃、不补模拟验证状态、不在默认视图显示 checksum/路径；完整报告才渲染阶段判定。
- 企业可用性与记录关联分开：面板只在有企业会话时渲染；队列按授权空间取最近 200 条 Job；详情只认 `job_id === runId` 或 `base_run_id === runId`，无关联时明确说明，不从全局可用推断资源；关联执行不替代仿真证据。
- 能力声明加载中不等于“服务端未声明”：向导在加载时显示 Loading，不显示 Expert 兼容模式文案。
- `/v2/capabilities` 在同一 `V2RunManager` 实例内缓存：登记组合来自仓库静态 profile，重复构建实测 3–5 秒，缓存后 36–49 毫秒。
- 文字令牌按 WCAG 实算：浅色 `--accent` 由 `#1f6feb` 改为 `#1b63d8`，`accent` 对 `bg`/`surface-alt` 才达到 4.5:1；30 组配对由 `consoleContrast.test.ts` 锁定。
- 理由：控制台只展示可核对的事实；缺失字段、未请求的检查与无关执行都不补默认值。

## P21 阶段 7 设置中心：作用域、密文与假设

- 约束：本阶段原始规格附件在本轮开始时已被系统临时目录清理，只剩八条要求。作用域、端点路径与表名未逐字保留，因此先落定最小可核对的实现，并在此记录假设，不把假设写成“已按规格验收”。
- 作用域：设置按 `tenant_id` 分行存储，而不是实例级全局。理由：v3 已有租户/角色/审计，若做成全局，任一租户管理员都能改其他租户生效的模型与后端配置；代价是 v2（无租户上下文）读取时固定落到 `default` 租户，需在文档写明。
- 管理端点放 `/api/v3/settings/*`，按 `Role.TENANT_ADMIN` 判权，越权返回 403；控制台页面在未登录时只展示“我的连接”与只读状态，不把 401/403 伪装成空配置。
- 密文：AES-256-GCM（`pycryptodome`，已在锁文件），主密钥只来自 `CDA_SECRET_KEY`，32 字节 base64 或十六进制；AAD 绑定 `settings/<租户>/<主体或->/<键>`，防止把密文抄到别的租户、主体或键位；对外只给末四位，长度短于 8 的值整体遮住。
- 失败口径：库里已有密文但进程没有主密钥 → 启动失败（`ConfigurationError`），不降级为空值、不回退明文存储；解密失败同样是错误，不是“设置为空”。
- 轮换：密文头部的 `key_id` 只是主密钥短指纹，用于判定记录由哪把钥匙封存；轮换命令必须先验证旧钥可解、再重封存、最后报告条数，不打印明文。
- 理由：先把“存得下、拿得回、轮得动、失败得响”做成可测的底座，再在上面接模型来源、配额与页面；避免先做 UI 再回头改密钥形状。
- 适用与失效条件：适用于当前单实例、可多租户的 v3 部署；若后续规格明确要求实例级全局设置，需同时改存储主键、端点权限与文档，并补迁移。

## P22 阶段 7 设置存储：目录闸门、个人作用域与轮换语义

- 键名只能来自 `app/settings/catalog.py`：未登记的键在发 SQL 前拒绝；敏感/类型/作用域在目录里一次写死，存储层不接受调用方自报“这是密钥”。
- 主键 `(tenant_id, owner, setting_key)`：`owner=''` 为租户级，非空为该主体个人设置。“我的连接”按人与租户隔离；管理员项不允许个人作用域，个人项也不允许写成租户级（错配直接 400）。
- 敏感值与明文值两列互斥：密文进 `secret_token`，非敏感值进 `value_json`；读取时若 `is_secret` 与目录不符、缺密文或取值越界，一律 `StorageBackendError`（fail-closed），不猜默认值。
- 对外记录（`get`/`list`）不含明文：敏感项只有 `••••末四位`；需要明文的装配路径走 `read()`，且必须有主密钥。
- 轮换 `rotate_secrets(new_box)`：先全量解密验证旧钥可解，再单事务重封存；任一行失败在写入前中止；`revision`/`updated_at` 不因轮换变化（轮换不是人工修改）。
- 迁移只追加 `phase7_settings`，不改 base/phase4/phase5 的 DDL（checksum 校验会拒绝启动）；test profile 实测 `schema-apply` 新增该迁移。
- 绝对上限（CPU 8 / 内存 16384 MiB / 档位名）与 `app.scheduling.models` 对齐，由单元测试锁定；服务端环境变量上限只能更窄。
- 理由：把“谁可见、什么能存、失败怎么办”放在存储层，而不是指望每个调用点都记得。

## P23 阶段 7 设置 API 与密钥轮换：读写门槛、只读模式与命令面

- 端点固定为 `/api/v3/settings/{tenant}/personal[/{key}]` 与 `/admin[/{key}]`；路径里的 `tenant` 受 `SCOPE_ID_PATTERN`（≤24 字符）约束，与 v3 其他作用域一致。
- 个人项只允许会话主体读写自己的行：owner 取自 `identity.principal.subject`，请求体没有 owner 字段；“属于该租户”以角色绑定里的 tenant 判定，非成员一律 404（不探测租户是否存在），不要求租户级角色。
- 管理员项的读写都要求 `Action.MANAGE_SETTINGS`（租户管理员）并写审计：列表里带端点地址与末四位提示，同属敏感信息，不能以“只读”为由绕过；越权 403，并由授权层同时记录 denied 审计。
- 鉴权关闭（`CDA_AUTH_MODE=none`）时服务端强制只读：GET 仍返回目录与取值并带 `writable: false`，PUT/DELETE 一律 403；不依赖前端隐藏按钮，因为 none 模式下的隐式主体本身就是管理员。
- 主密钥就绪性在 `register_settings_routes` 装配期检查：库里有密文而 `CDA_SECRET_KEY` 缺失即启动失败；路由层不返回明文，敏感项只有 hint。
- 轮换命令 `python -m app.settings.rotate --profile <main|test|scratch>`：旧钥 `CDA_SECRET_KEY`、新钥 `CDA_SECRET_KEY_NEW`；main 需显式 `--allow-production`；只打印条数与 `key_id`，不打印密钥或明文。
- 理由：把“谁能改、改不了时怎么表现、换钥怎么换”固化为服务端行为，页面只消费 `writable` 与遮罩值。
- 适用与失效条件：适用于以 v3 租户为边界的部署；若后续要给租户管理员开放“查看他 人个人连接”，需新增明确的 break-glass 动作与审计，而不是放宽本组端点。

## P24 阶段 7 模型提供方：数据库优先、热生效与配额口径

- `platform_llm_providers` 以 `(tenant_id, provider_id)` 为主键，密文与末四位提示分列；`provider_id` 只接受小写稳定标识（≤64），因为它要进入日志与管理 URL。
- 解析优先级：`LLM_MODE` 为 `live|record` 时，库内启用的提供方**整体**覆盖 `base_url` / `model` / `api_key` 三项，不与 `.env` 混拼；`replay` 完全不读库，保证离线回放可重复（环境变量配额仍生效）。
- 显式选择：`CDA_LLM_PROVIDER` 指定的提供方不存在或停用 → `ConfigurationError`，不静默回落 `.env`；未指定时取 `is_default=1 AND enabled=1`。解析租户默认 `local`（`CDA_LLM_PROVIDER_TENANT`），与 `AuthMode.NONE` 的隐式主体一致；无租户上下文的 v2 入口不做多租户推导。
- 单默认：MySQL 无部分唯一索引，`put(make_default)` / `set_default` 在同一事务内先清同租户其它默认再置位；运行期发现多默认视为损坏（`StorageBackendError`），不随便挑一条。
- 停用与删除：默认项不允许停用；删除默认项不自动改选，解析回落 `.env`；停用的默认行返回 None 而不是报错，避免“停用即无法启动”。
- 热生效：解析发生在每次运行的 `build_services` 里，保存后下一次运行即生效，不改进程内全局状态；`build_services` 只把合并后的 env 视图交给 `build_v2_llm`。
- 端点：写入即过 `EndpointPolicy`（https / 私网 / 白名单），运行时 `HttpChatClient` 再复核 DNS、重定向与响应大小；管理端点与 CLI 共用同一 store，不存在“页面绕过策略”的路径。
- 配额：`llm.max_calls_per_run`（目录键，TENANT）优先于 `LLM_MAX_CALLS_PER_RUN`；`CallBudgetLLM` 超限时抛 `QuotaExceededError` 且不调用内层，日志只记模型名、字符数、耗时，不记提示词或响应正文。
- 隐藏测试：调试提示词只带公开失败现场；hidden 路径、父目录与 `test_ids` 不出现在提示词里，并登记为 `forbidden_targets`（确定性测试锁定）。
- 管理端点：`/api/v3/settings/{tenant}/providers` 全部要求 `Action.MANAGE_SETTINGS`（含列表）；鉴权关闭时写操作 403 且 `writable=false`；响应只有末四位提示，没有明文字段。显式导入 CLI 是批量入口，只打印条数、id 与末四位。
- 轮换：同一命令覆盖 `platform_settings` 与 `platform_llm_providers`，先全量验证旧钥可解、再单事务重封存，任一行失败在写入前中止。
- 理由：把“到底在调谁、谁有权改、失败会不会静默降级”固化成可测的服务端行为，页面只消费投影。
- 适用与失效条件：适用于单实例、按租户分库的 v3 与 `local` 租户的 v2；若后续引入跨租户共享提供方或实例级全局默认，需改主键、解析顺序与审计口径，并补迁移。

## P25 阶段 7 服务令牌：配额计数、撤销冷却与二次确认

- 配额按 `(tenant_id, subject)` 统计，不按令牌作用域或签发人：一个 CI 主体在租户内共用一份名额，避免换工作区重复领取。
- 计数与插入在同一事务内：`SELECT token_id ... FOR UPDATE` 锁住该主体在 `subject` 索引上的行与间隙；若先查后插，两个管理员并发签发会同时通过，等于配额失效。
- 只有未过期的令牌占名额；撤销后 `tokens.recovery_minutes` 内仍占用，冷却结束才恢复。撤销即释放会让“撤销→立刻重签”绕过追责与审计节奏。
- 未配置设置时用保守默认（每人每租户 10 个、冷却 60 分钟），不让“缺设置”变成无限签发；设置值类型或范围异常直接 `ConfigurationError`，不回落更宽松值。
- 超限抛 `QuotaExceededError`（422），上下文带配额、当前占用与冷却分钟数；不自动撤销最旧令牌——由人决定牺牲哪一个，并留下审计。
- 危险操作二次确认放在界面：删除提供方、清除设置值（含密文）在发请求前 `window.confirm`，取消则不调用 API；服务端仍按原授权与审计执行，不把确认当成授权。
- 理由：配额、冷却与确认都改变“谁能做什么”的边界，放在服务端计数 + 界面确认两侧，既防并发超卖，也防误触。
- 适用与失效条件：适用于当前单实例签发路径；若改为多实例且使用读已提交/行锁超时较短的隔离级别，需改为配额行计数或分布式锁，并补并发测试。

## P26 阶段 E / Phase 13：执行目标 = 仿真器 Profile × 执行后端

- 新规格登记为**阶段 E / Phase 13**，不改 `docs/plan-extended-phases.md` 既有 Phase 8（覆盖率+变异）与 Phase 9（SVA+sby）的定义与验收。
- 两个维度分开：`SimulatorProfile` 描述“用哪个仿真器、支持哪些 trace/coverage、有哪些固定参数”；`EdaBackend` 描述“在哪执行、怎么连”（local_process / docker / mcp）。New Run 选择的是两者组合出的执行目标，而不是单个下拉项。
- 仿真器不由请求体 argv 决定：服务端按 profile 生成工作区 `profile.mk`，白名单只增加 `CDA_PROFILE_MK=<工作区路径>` 一项；`simulation.mk` 改为 `SIM ?= verilator` 并 `-include` 该文件。`shell=False` 与参数白名单不变。
- MCP 复用现有传输层：`app/protocols/gateway.py` 的 `Transport`、限流/断路器、`transported` 位与 `EndpointGuard`；不新写网络栈，不绕过 `ProtocolKind.MCP`。
- 判定门槛：外部后端只有回传可解析的 `results.xml` 并经 `assess_results_xml` 通过才算仿真 PASS；仅传输成功、exit 0 或外部 JSON `PASS` 一律为 `EXTERNAL_REPORT_UNVERIFIED`。
- 隐藏测试只在内置沙箱执行；profile/后端若要求隐藏套件，直接拒绝，不下沉。
- 凭据：只存密文与 `secret_ref`（复用 `platform_settings`/`platform_llm_providers` 的加密与末四位口径）；MCP 响应视为不可信数据，不进入提示词指令。
- 缓存身份：`build_key` 必须包含 profile id、profile 版本、生效参数与后端标识，避免换仿真器后命中旧 `sim_build`。
- 默认行为不变：未显式选择执行目标时仍为 `verilator` + 当前本地/容器执行路径；既有运行记录与判定不变。
- 理由：把“用哪个仿真器”与“在哪跑”解耦，才能同时支持开源本地、客户自建商业 EDA 与未来厂商 MCP，而不让任一维度污染判定口径。
- 适用与失效条件：适用于当前单实例 + 租户隔离的部署；若厂商 MCP 改为长任务句柄（Tasks 扩展）或要求流式回传，需要新增后端适配与超时语义，但不改本决策的判定门槛。

---

# 双画布 RTL Verification IDE（P0–P7）决策记录

## DP-1 双画布 P5：编排节点不进入统一 EDA 调度器，由服务链 + 子 Run 实现

- 结论：画布工作流里的 `analysis / agent_debug / rtl_patch / reverification` 是**编排节点**，不作为统一执行器（`app/workflow/unified/`）的可调度 `StageKind`。`published.py` 在 compile 阶段拒绝含编排节点的图（`ORCHESTRATION_KINDS` → `ConflictError`）是**正确边界**，不是待修缺陷；不得为了「让 DAG 跑通」而删除/放宽该拒绝，也不得给统一 `StageState` 硬塞 `WAITING_APPROVAL` 来伪装调度完成。
- 理由：统一执行器只派发真实 EDA 作业并以 `results.xml` 判定；编排节点的语义是人工审批、Agent 调用与派生独立子 Run，天然需要跨 Run 生命周期与数据库事务，塞进单 Run 的阶段机会破坏「一个 Run = 一张固定 EDA 阶段图 + 一份 Manifest」的不变量与 workflow hash 稳定性。
- 落地方式：审批门（`requires_approval`）在**服务端**由 PatchStore 的 CAS 决策 + 提案 TTL（数据库时钟）强制，`reverify` 必须先 approved 且 CAS 命中才派生新 Revision/Plan/子 Run（`test_reverify_requires_approval_and_cas`、`test_concurrent_approve_has_single_winner`、`test_late_approval_after_cancel_is_refused`）；「等待审批」是前端 Run/Patch 面板展示的提案状态（`proposed`），不是统一执行器的 stage 状态。
- 取消 / 后台续跑 / 可恢复执行：`Orchestrator.request_cancellation` 先取消 pending 审批再收口 stage/job；后台 Debug Worker 在 claim 前后复核权限/主体/凭据、异常持久化 BLOCKED；Main Graph＋子图按 `collect/infer/apply/register` 业务 phase 从 checkpoint 恢复（`app/agent/unified_debug.py`）。这些即 P5「工作流 Debug、等待审批、取消、后台续跑」的服务层实现，均有真存储集成证据（P5c/P5d/P5e）。
- 控制边（`on_success/on_failure/on_terminal`）：在画布图编译期校验（P3），运行期以「失败仿真 → 触发 Debug 提案 → 审批 → 子 Run 重验」的子 Run 链表达，不在统一执行器内做失败分支回环调度。若未来要在控制台内做原生 DAG 回环，属计划 P6+ 独立设计，须单独论证且不改动本决策的判定与 hash 边界。
- 适用与失效条件：适用于当前 v3 统一执行 + 独立子 Run 派生架构；若把编排节点改造成执行器一等公民，需同时重定义 workflow hash 口径、Manifest 收单条件与全部相关回归，不能作为 P5 收尾的捷径。关联 `BLOCKER-015`（live / 受管 Runtime / 真实浏览器外部验收）。
