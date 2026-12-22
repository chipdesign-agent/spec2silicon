# PROGRESS.md — 当前进度与真实验收索引

## 物理设计流程抽屉

- 左侧「流程」入口改为窄抽屉，顶部显示后端绑定的当前流程、版本和运行配置入口。阶段缩为一行顺序展示，其他流程及执行环境按需展开；不可启动的流程标明状态。
- `npm --prefix web test -- src/pages/ImplementationCanvasPage.test.tsx src/components/orfs/OrfsRunPanel.test.tsx` 共 26 项通过，TypeScript 检查及生产构建通过。8100 已加载新产物，索引摘要 `e102e4d0a9498d8eabcc7b4febe9a8983fd054c71695f2aedab250d66b3ca95c`，API 代理检查返回 200。

## 项目默认流程与物理运行配置 P0

- 项目创建可选 ORFS 或稍后配置。项目、默认工作区与流程偏好在同一事务写入，保留旧创建请求的幂等性。新增统一迁移 `unified_23_implementation_defaults`，无需修改旧项目或 RTL Revision。
- 物理页根据工作区接口展示 ORFS 配置，旧项目可手动运行 ORFS。提交时校验流程版本，时钟周期和核心利用率仅用于本次运行。历史由 Run 记录回读流程版本、RTL、工艺和时钟等实际提交值。
- 定向验证：`npm --prefix web run typecheck`、生产构建、前端 50 项、后端 38 项通过。WSL Docker 下隔离 MySQL 的旧创建与新默认流程两项测试通过。
- 校验开发库和 MinIO 备份 `scratch/access-settings-backup-f5033419db7e4e18a9631902cdf1448d` 后，重载原 8101 API 和 8100 前端。健康检查为 200，原有 32 条 ORFS 记录保留。8100 代理返回可配置流程 `asic-orfs` v1。
- 8101 开发库迁移已只读核验。8100 登录验收窗口等待超时，因此用独立 MySQL 和真实 Docker ORFS 完成集成验收。FIFO Run `101214af5756460ab40a965887228bc5` 在 Sky130HD 成功（`orfs_status_OK`），归档 24 项，包括 `6_final.def`、`6_final.gds` 和 `6_report.json`。历史接口读回 ORFS v1、`rtl/fifo.sv`、`clk`、27 ns、38%，运行后项目默认流程一致。物理结果为非签核；8100 登录后的提交与历史界面验收尚待完成。

## 物理优化 Agent：实施与开发实例更新

- 策略实验新增 Agent / Classic 切换；Agent 支持持续消息、历史证据、问题/候选卡、Diff、版本化计划编辑、验证运行绑定、审批和取消，可展开/停靠/调宽。Classic、原物理画布、风险评审、手动布局及报告保留；TaskOverview 接入独立优化活动，不伪造统一 Run。
- 后端新增物理优化 Session/Plan/Message/Trial/Event 五表和确定性 LangGraph 服务链，证据由权威 Artifact 收集，模型复用现有出站授权；审批绑定版本与 checksum，预算预扣、租约/fencing、幂等 Run ID与消息事件持久化。参数和已有 placement 经预检后派发；RTL 只修改已共享的单文件源码，批准后派生 Revision、复用冻结测试验证，通过原生 XML 门禁后才进 ORFS。父运行和原测试不修改。取消停止后续派发，活动工具待真实完成；运行中 ORFS 不承诺重启无损续跑。
- 新 physical-optimization-v2 分开评价硬目标、可比性及改善，使用实例面积、功耗和最差 slack，缺数据为 unknown；跨版本仅作诊断，不冒充同 cohort 收益。旧 v1 晋升规则不改，新 Session 不替换 Classic champion，始终 signoff=false。
- 验证：`npm --prefix web run typecheck`、`npm --prefix web test -- --maxWorkers=4`（132 文件、1512 项）及 build 通过；ORFS/物理风险/优化/备份定向后端 76 项通过；`CDA_STORAGE_IT=1` 下独立 MySQL+MinIO 11 项通过，涵盖迁移重入、备份库存包含五表、权威字节回读、双审批、CAS/fencing、调用预算、稳定试验登记与取消。服务审计到审批测试使用明确的模型/报告夹具，非 live 或 EDA 成功证据。新 Python 文件和测试 Ruff 通过。
- xtp111 真实登录态已确认 Agent/Classic、展开/停靠、画布 DOM 保留和 Session API 200；此工作区模型 options 为 404 未配置，所选 counter 基线没有可用 PASSED 仿真，未启动 live 优化或假造成功。独立 Edge 对正式组件的只读夹具测得 1280/820/390 px 无水平溢出、composer 在视口内，展开/Classic/恢复通过；截图 `.qoder/physical-agent-fixture-1280.png` 与 `-390.png`，报告 `.qoder/physical-agent-ui-verification.json`。临时夹具与 5174 服务已清理，不把夹具当真实业务验收。
- 用户明确授权更新当前开发实例后，先完成备份 `scratch/access-settings-backup-403fec0ddaf8491f9cc22fc6d6bc7f0a`（1043 objects，manifest 947c11d633faeeaade183955065724dd10c89c1d1222ee9aea95fd0b235b3075），只追加 unified_22_physical_optimization，31 条 ORFS 历史保持不变。最终 API PID 31087、8100 前端 PID 31281；页面与最新 dist 字节一致，index SHA-256 1a8fe747ea06bf032fea39755b6027baa26ff4f9a25e073ccdf40f60b7582028，health 200。主库未迁移，既有账号、设计、存储与工作区改动保留，未提交或推送。

## Codex 式统一设置与左下角账户

- 主导航仅保留单个 Settings 入口；所有设置子页共用分类导航与内容区。保留原有仿真器、EDA Providers、Login / SSO、AI Models、个人安全/访问、成员、服务令牌、用户、审计与历史导入页面，管理员入口继续使用原有会话权限规则，旧别名与 query/hash 深链保持兼容。
- 语言与 System/Light/Dark 主题移入 General；规划与任务总览移入设置，继续打开同一个 WorkbenchDrawer，未删减规划、提交、工具、资源和证据能力。任务未读标记同步到 Settings 入口及规划分类。顶栏保留品牌和空间选择器，账户头像、用户名及原有安全/访问/模型/登出操作移至左下角，支持 Escape、外部点击关闭及登出失败重试。
- 验证：`npm --prefix web run typecheck` 通过；`npm --prefix web test` 为 130 文件、1499 项通过；`npm --prefix web run build` 成功。App/SidebarNav/TopBar/AccessSettingsPage/ConsoleCommands 定向 54 项通过，覆盖新设置路由、权限可见性、偏好持久化、旧链接兼容和规划抽屉。按 CRLF 口径执行本轮已跟踪前端文件 `git diff --check` 无错误，未修改 Git 持久配置。
- 浏览器：IDE Browser 连接超时；独立 Playwright + Edge 在当前生产构建上使用仅浏览器内的只读响应夹具，1280/820/390 px 的实际 innerWidth 与页面 scrollWidth 一致，账户位于左下角且弹出菜单均在视口内；主题、语言、规划抽屉与菜单动作验证通过，无 pageerror。报告 `.qoder/settings-fixture-verification.json`，截图 `.qoder/settings-fixture-1280.png`、`.qoder/settings-fixture-menu-390.png`。夹具不签发凭据、不创建账号、不写业务数据，不能替代真实登录态验收。
- 当前 8100 前端按原参数、原环境精确重启，新 PID 22839；`/settings` 与最新 `web/dist/index.html` 字节一致，SHA-256 为 `868e8ae52dc53197393df9d9a2c62d62cee69dcef74d66fa95b3ff16e4ba58c0`，反代 `/api/v3/health` 为 HTTP 200。8101 API 与现有存储未重启、未迁移；工作区已有改动和历史数据保留，未提交。独立浏览器没有 xtp111 现有 Cookie，真实入口转到 `/login?return_to=%2Fsettings`，真实账户交互仍待登录后走查。

## HX24 版本 RTL 主画布与大版图预览

- 空结构草稿优先显示当前固定版本的 RTL 索引投影。主画布支持架构与 RTL 两种粒度、实例下钻和版本源码跳转，结构草稿由单独入口编辑。连线依据索引中的位连接生成。
- 物理查看器在支持 Worker 的浏览器中可读取最多 128 MiB 的 DEF，继续校验归档 SHA-256 并执行解析及渲染预算。其他格式维持 64 MiB 上限。长期方案是在归档时生成分层、分区的预览数据供视口按需加载。
- 8100 实测 HX24 顶层 5 个块、36 条连线，进入 `u_p_cluster` 后 10 个块、88 条连线，成功打开固定版本 `rtl/aqx86_soc.sv:70`。同一 Sky130 Run `7f3cff7f` 的 `6_final.def` 为 85.54 MiB，浏览器确认下载字节 SHA-256 一致并显示轴测版图。解析触发 550,000 形状上限，界面显示几何截断。
- `npm.cmd --prefix web run typecheck` 和 `npm.cmd --prefix web run build` 通过。画布、RTL 索引、BlockCanvas、物理页面、DEF Worker 和 ORFS API 的 7 个 Vitest 文件共 104 项通过。

## 设置页面 UI/UX 细节优化

- 恢复顶部圆形首字母头像，`UserAvatar` 在顶栏、设置账户摘要、成员和用户列表共用；`xtp111` 显示 X。空间选择器限制宽度、单行省略、右侧箭头不压缩；弹出菜单展示完整项目与空间名并保持在视口内。成员页使用单个管理对象选择器，保留工作区/项目/团队权限与动作，去掉重复工作区上下文。
- 设置导航、内容、账户和长文本补齐 min-width/shrink/overflow；头像和图标固定尺寸，窄屏按现有断点重排，颜色/边框/聚焦沿用设计变量。没有修改路由、API 或成员授权逻辑。
- `npm --prefix web run typecheck`、`npm --prefix web test -- --reporter=dot`（1482 项）和 `npm --prefix web run build` 均通过。Playwright + Edge 实际渲染正式组件的只读临时夹具，验证 1280/820/390 px × 深浅主题 × 短/长空间名/长项目名/同时超长/长用户名，共 30 组；无页面水平溢出、顶栏相撞、头像压缩或菜单水平越界。截图保存 `.qoder/settings-desktop.png` 与 `.qoder/settings-narrow-menu.png`，临时夹具已清理。
- 真实 8100 设置页 `/api/v3/auth/session` 返回 401；没有新建或切换账户、未改认证。认证会话下的实际部署验收仍未完成，以上浏览器结果仅为正式组件的只读夹具验证。

## 统一 RTL 设计画板

- 工作区 `/designs/:designId/canvas` 只挂载 `DesignCanvasPage`，各设计继续使用自己的 ID、草稿与历史。复用旧画板的图标工具条和折叠样式，保留区域 Copilot、RTL Diff、结构保存、文件、仿真/综合和 Run 历史。浏览器旧草图只能通过显式预览导入。
- 新增单设计 `structure/legacy-upgrade`：GET 只读验证并投影已有结构，POST 由资产管理员显式确认指定 version/checksum 后复用原子草稿升级。保留原草稿内容和历史 Revision，不自动迁移、不批量迁移。
- `npm --prefix web run typecheck`、`npm --prefix web run build` 与画板/工作区/概览/版本/任务/验证/物理面板相关 Vitest 均通过（116 项）；修改的 Python 文件通过 Ruff。`CDA_STORAGE_IT=1` 下在隔离 MySQL/MinIO 跑单设计升级、坏旧图、区域评审、兼容 OpenAPI 和双草稿契约，5 项通过。
- 通过 `xtp111` 的现有会话，只读确认 8100 的 `fifo-e1c426` 是 `assets`，`Live RTL probe` 是 `legacy`。浏览器核对的是运行中实例的原有界面；未更新运行中的后端或迁移实际设计，因此新构建在 8100 的浏览器联调仍待完成。

## 设计画板选区 Copilot 与 RTL 派生

- RTL 结构画板新增 `Select area`，可框选块和连线并单独发起 `Analyze selection` 或 `Ask for RTL changes`。默认只发送已保存的选区拓扑；共享源码须显式开启，有受信绑定时按冻结版本定位，否则可手动选择准确的模块体行范围。普通多选、结构草稿 AI 与物理画板行为不变。
- 新增 `unified_21_region_proposals`，提案对象纳入统一备份校验。确认前检查提案摘要、当前结构草稿版本、Revision head 和源码摘要；确认后只新增标为 Unverified 的 Revision，不改两份草稿，不启动 Run。并发确认实测暴露 Windows 权威读取反复替换健康缓存的问题，修复后仍按每次回源校验、只物化缺失或损坏缓存。
- `CDA_STORAGE_IT=1` 下运行选区、远端存储、Artifact、物理风险单测及双草稿/IDE API 对应 MySQL+MinIO 集成用例：69 通过。模型路径使用测试夹具或未配置状态，未声称完成 live 模型调用。`npm --prefix web run typecheck`、`npm --prefix web run build` 与 BlockCanvas、DesignCanvasPage、DesignRevisionsPage、PhysicalRiskPanel 定向 Vitest（55 项）均通过；本次涉及的 Python 文件 Ruff 检查通过。
- 浏览器已打开本地登录页，但无可复用的 `xtp111` 已认证会话，未执行画板交互或 live 模型验收。未对现有部署应用迁移。

## 仿真、综合与 ORFS 资源监控

- 新增每容器资源监护线程，读取 Docker cgroup v2 的内存使用、限制、峰值、交换、压力、OOM 计数和 CPU；以最近四个样本估算接近内存限制的时间。退出后通过固定白名单 Docker events 查询同一容器的 OOM 或外部 kill，避免把工具退出码或 OOM 误判成 RTL 仿真失败。
- 本机受管任务与每个 ORFS 阶段执行宿主 RAM 准入检查，并按阶段将资源样本和原因事件关联到 workspace 与 run。物理任务总览增加 RAM、CPU、压力、剩余时间、风险与近期 OOM、超时、宿主内存拦截展示，前端每 5 秒刷新资源。
- 12 GiB Aquila 重跑参数准备完成，上一条失败 run 与 MinIO 报告不覆盖。WSL 实测可用内存约 12.8 GiB，12 GiB 预算加 512 MiB 预留达到准入门槛，margin 会随宿主其他负载变化。
- 验证 scratch/tools/check_guardian_p0.py --probe 实际启动了限额 64 MiB 的隔离容器，连续读取 cgroup v2，并确认容器自动删除后的 Docker OOM 事件仍将这次退出码 2 识别为 OOM。开发库实时资源查询成功，运行中 task 0、ORFS 0。
- 后端回归 resource guardian、task resource、ORFS runner/manager、sandbox C1、whitelist 和通知共 133 passed。前端 TaskOverview 测试 3 passed，TypeScript 检查通过，生产构建通过，最大 JS 分块 295.31 kB。8100 和 8101 的 health 均返回 HTTP 200。
- Aquila 复跑 run 3091c6db06634c02a2a4b6cfdb1b2ca3 已开始，Sky130、6 CPU、12 GiB、40% 利用率、20 ns 时钟，关联既有 revision e4074c5a19064486b820ea9a93e5a9ea；当前数据库状态仍为 running，Docker stats 约 6.3 GiB / 12 GiB。此手动验收脚本之前未给 ORFS manager 注入 EventStore，因此该条运行没有任务页资源事件。已为后续脚本补上注入。最终 PPA/物理报告待实际归档后确认。
- 实际完成后 run 3091c6db06634c02a2a4b6cfdb1b2ca3 在 ORFS synth 失败，exit 2，非 OOM、非超时。Yosys check 报告 960 个未映射的 ALDFFE cells，日志指向 24 个 aq_frontend.pc_q 实例。现有 RTL 在 aq_frontend 的异步低有效复位分支把 pc_q 装载为运行时输入 boot_addr，而 Sky130 映射库不能把这种任意异步数据装载映射成触发器。需保留启动地址语义，调整 RTL 表达后再提交新的 revision 和 ORFS run。未篡改既有 revision 或失败证据。
- 将 Aquila 当前同步复位草稿提交为 revision 71e6d911e2ca44a683baed9a6fc8420e（seq 3），保留 reset 下 boot_addr 装载语义。基于新 revision 启动 ORFS run c74feccdf2f3458dbbb59ceaa855d351，EventStore 已注入。当前 synth 正在执行，资源账本峰值约 6480 MiB / 12288 MiB，OOM 计数 0。尚未完成 synth 或后续物理阶段。

## 前端回归与生产分块复测

- 补齐报告 fixture 的容器执行身份，保持生产证据校验不变；同步登录、设置导航和 Registry / Execution 交互测试。`npm --prefix web test -- --reporter=dot` 1427 通过、31 失败（7 个文件），剩余设计页、工作区、Provider；RemoteProvidersPage.tsx 遇 IDE 保存错误，未继续编辑。
- `npm --prefix web run build` 与 `npm --prefix web run typecheck` 通过。Rolldown 分块并启用 strictExecutionOrder 后最大 JS 分块 295.31 kB，浏览器强制刷新 /login、/settings/profiles 不再白屏。API 502，恢复 MySQL 后后端仍有 ConfigurationError，未验收登录、抽屉或真实写入，详见 BLOCKERS.md。

## Simulator Profiles 单页配置与能力浏览修复

- 列表和表单共享 Supported Simulators 抽屉，仅可编辑草稿可回填。对齐 ready/not_ready/unknown，区分目录能力、附加阶段权限与本机探测，移除不合法的 schematic，修正高级资源字段缩进与预检反馈。后端合同不变。
- `npm --prefix web test -- SimulatorProfileManager --reporter=dot` 18 项通过；`npm --prefix web test -- App.test.tsx SettingsPages.test.tsx -t 'Simulator Profiles|settings/profiles' --reporter=dot` 3 项通过。覆盖切换、取消、焦点恢复、Viewer、预检、幂等与 ETag。
- `npm --prefix web run typecheck`、`npm --prefix web run build` 通过，构建仍有大分块警告。`npm --prefix web test -- --reporter=dot` 全量 1405 通过、53 失败（11 个文件），未逐项归因。未进行真实浏览器登录验收或 EDA 实跑。

## 项目回收站、归档校验与 Kubernetes Worker（2026-12-18）

- 项目管理员可归档、移入回收站及恢复。状态变更使用行锁和 revision，保留历史数据及管理员绑定；未结束的执行或未释放的租约阻止归档和软删除。普通任务和统一 Run 不接受非活动项目的新提交。项目管理页接入确认、恢复和列表刷新流程，不提供永久删除。
- 回收前校验日志的权威存储回读及已登记证据的大小、SHA-256；不能确认则保留实例。Kubernetes Worker 先创建挂起 Job，写执行账本后复核同一版本的规格再放行。已加入 Docker systemd 和 Kubernetes 周期回收部署模板；未部署。
- WSL `python -m pytest -q tests/unit/test_k8s_control.py tests/unit/test_runtime_adapter.py tests/unit/test_sandbox_capacity.py tests/unit/test_unified_recovery.py tests/unit/test_sandbox_reclaim.py tests/unit/test_runtime_gc.py tests/unit/test_worker_lifecycle.py --tb=short`：112 通过。归档校验为测试存储验证，不是 MinIO 联验。
- `npm --prefix web test -- ProjectsPage projectCreate --reporter=dot`：33 通过；`npm --prefix web run typecheck`、`npm --prefix web run build` 通过，Vite 报大分块警告。此前前端全量报告 56 项失败，尚未逐一定位；未进行真实浏览器验收。全仓 `git diff --check` 曾报告其他未提交文件中的行尾空白，不记为通过。
- `python -m app.scheduling.reaper --runtime docker --host-id preview`：返回 `UNSUPPORTED` / `StorageBackendError`。只读探测确认 MySQL Artifact 索引连接报 `OperationalError 2003`，WSL 连接配置的回环 `3306` 端口被拒绝，尚未到达迁移校验或 MinIO 回读。未切换到本地存储，未使用 `--apply`，未删除任何资源。
- `kubectl config current-context` 返回未设置当前上下文。真实 MySQL 生命周期迁移、非空账本的 MinIO 归档回读以及 Kubernetes Job/Pod/PVC 与回收联验仍待完成，本轮没有产生真实 EDA 执行证据。

## Docker / Kubernetes 执行实例回收（2026-12-18）

- 新增共用 RuntimeGC 和独立周期入口，默认只预览；按不可变 ID、作用域、宿主、Attempt、Fence、终态、已释放租约和本地日志核对。Docker Worker 创建前接入账本保护，统一撤权恢复补采日志。K8s 集群内客户端使用 ServiceAccount；按 Job UID 和 resourceVersion 删除，Job 与关联 Pod 未消失不能确认停止。账本受管 Job 不预设 TTL，需部署回收进程。
- WSL `python -m pytest -q tests/unit/test_k8s_control.py tests/unit/test_runtime_adapter.py tests/unit/test_sandbox_capacity.py tests/unit/test_unified_recovery.py tests/unit/test_sandbox_reclaim.py tests/unit/test_runtime_gc.py --tb=short`：104 通过。`python -m app.scheduling.reaper --runtime docker --host-id preview` 预览清单为空；同命令切换 kubernetes 返回 UNSUPPORTED（未挂载集群凭据）。
- 部署按宿主分别指定实际租约 host-id、平台数据库和相同 CDA_JOB_LOG_ROOT，`--interval 60` 周期预览，显式 `--apply` 才回收。本次未启动常驻服务、未删除资源；无真实集群或非空账本清理联验。Worker 任务执行仍为 Docker；未实现 K8s 任务分发、MinIO 归档完整性门禁、项目回收站及管理 UI。

## 物理画布全景密度与自动对比（2026-12-18）

- 默认 Full Detail，保留 Performance，新增 Routing 与 Silicon；同运行 DEF/GDS 联合显示，修改基准仍为已校验 DEF。自动对比不再套用原框选裁剪，手动返回选区仍可用。
- `npm --prefix web run test -- --run src/lib/physical src/components/physical`：16 文件 240 测试通过（jsdom 导航提示）；`npm --prefix web run build` 成功，有大分块警告。
- xtp111 浏览器 Aster 1393a691 → 78cbd296：原自动裁剪仅余 1,000 候选，修复后解析 463,344，候选 463,343；同视角 Full Detail 绘制 181,866、聚合 213,855、未绘制 67,622；Performance 绘制 68,200，切回统计恢复。未在该大样本实测 Routing、Silicon 或帧率，未修改设计或重跑 ORFS。

## 局部布局与 RTL 派生：三项实测（2026-12-18）

- Sky130HD：`python -m scratch.tools.probe_placement macro`，Docker ORFS `run-20261218T135220Z-c292de4a556d41d0b5724d7c4bcfba54` 完成至 finish。固定映射 multiply_add_64x64 的 LEF/LIB/GDS；OpenDB Block 检查通过，回执 1，最终 DEF 中 u_mac 为 `FIXED ( 100000 100000 ) N`。仅独立 Runner 验证该宏。
- `python -m scratch.tools.probe_live_revision seed`：独立计数器基准 e1c12bd7d1774a24969aac8698581bca，Live 提案 `q+1` → `q+16'd1`；MySQL 父 d2840c1b16234ed6857dca658ed4210e → 子 f6bcb53788de4987936a3555bf791e3f，重复确认幂等，MinIO 权威字节与摘要一致，父源码不变。服务层验证，未验证企业模型 Web 授权及浏览器 RTL 确认，未发送 Aster 源码，未仿真新版本。
- xtp111 浏览器 Aster RV32IM：`python -m scratch.tools.inspect_aster_physical 1393a69125e953b99421af7a322d023e 78cbd2963f884df0aa1fbaea599438bf`，同 Revision、45% 目标利用率、100 ns，均 succeeded。MinIO 最终 DEF/GDS 及回执 SHA-256 复核通过。300–325 µm 正方形区域每侧 Padding 1 site，命中 31，不等于最终间距证明。浏览器对比含填充原点 110→119、位移 33；独立 DEF 统计剔除 fill 后原点 44→42，基准框内同名同型号 44 个中 31 个移动。框内普通走线中心线 1553.84→1689.64 µm，不能判定拥塞改善。
- 整版实例面积 212488→212435 µm²，总功耗 2.58043→2.57077 mW，Setup WS 86.5619→86.5566 ns，Hold WS 0.38126→0.399962 ns；两次 Setup/Hold TNS、Route DRC 均为 0。signoff=false，不能替代仿真。
- `python -m pytest tests/unit -k 'orfs or physical_risk or physical_changes or placement' -q --tb=short`：148 passed；Vitest PhysicalLayoutExplorer / PhysicalRiskPanel：31 passed，TypeScript 检查通过。

## 局部布局与 RTL 派生（2026-12-18，初验）

- 画布接入 padding、blockage、move、macro 的手动与模型提案，确认后独立重跑。按基准 DEF、单位及选区复核，局部操作保持基准利用率和时钟，不继承上次局部约束。仅后端固定 Tcl 模板，拒绝脚本输入。
- 独立 Docker ORFS / sky130hd 探测（scratch/tools/probe_placement.py）：Padding 回执命中 8 个实例（run-20261218T131726Z-c9ad11fead9f4433836ba1661d9d346c），非最终间距证明；Blockage 和 Move 已复核最终 DEF 矩形及 FIXED 位置。Macro 仅模板和 DEF 样本测试，未用真实宏跑通。signoff=false，未据此判定仿真 PASS。
- RTL 需授权共享，单文件唯一片段替换，确认后复核基准和校验和再调用派生服务。脚本模型与模拟版本服务测试通过，未完成 Live 模型、数据库落库、浏览器及新增 API 到容器的端到端联验，未对新 RTL 执行仿真。
- `python -m pytest tests/unit -k 'physical or orfs or asset_revision_identity' -q --tb=short`：174 passed；`npm --prefix web test -- physical orfs --reporter=dot`：19 文件 280 passed（jsdom 导航提示）；前端 typecheck 与 build 通过，构建有大分块警告。

## 物理版图区域请求修改与 ORFS 对比（2026-12-18）

- 手动试跑终态：首次确认 `8815369574ce482a9a32644502908a31` 返回 202 后因 `ISOLATION_UNAVAILABLE` 失败，保留记录。`scratch/tools/start_physical_api.py` 补充 Docker 强制隔离及镜像预检，WSL `python -m scratch.tools.start_physical_api --supervise` 方式运行，8100/8101 健康检查均 200；独立后台启动模式曾报 supervisor stopped。用户再次授权后提交 `cbc820af06e64b53bc39e2f19814325b`，基准及 Revision 不变，ORFS succeeded / OK，1 warning，signoff=false，simulation_pass=false。新 DEF 下载 SHA-256 `98ab63a5ed3f0f014e7a9e4a2d4aa7e779736a162f5a93c180763886d29def65` 与报告一致。
- 浏览器自动对比：原区域实例 19→24，中心线长 358.64→317.75 µm，图元 +143/−200，移动 9。归档报告：实例面积 212488→212615 µm²，Core 面积 427910→438124 µm²，功耗 2.58043→2.56824 mW，Setup WS 86.5619→86.4144 ns，Hold WS 0.38126→0.403288 ns，详细布线 DRC 0→0。非局部约束，不代表全面改善。
- 手动试跑预览阶段：8101 重新加载后经 8100 使用 xtp111 原会话，基准 `1393a69125e953b99421af7a322d023e`，依据 DEF 坐标通过 DOM 指针事件框选 19 Cells、34 Nets、1 Pin、144 Wires（358.64 µm）。手动预览 HTTP 200，整版 45% → 44%，100 ns 不变，未调用模型，未提交。隐藏浏览器中心拖拽命中空区，需可见视图复核坐标映射。Live AI 仍依赖企业模型授权。
- `npm --prefix web run typecheck`、`npm --prefix web run build` 通过（包大小警告）；`npm --prefix web test -- physical orfs ImplementationCanvasPage --maxWorkers=3 --reporter=dot` 20 文件 289 通过。`.test-venv` 下 `python -m pytest tests/unit/test_physical_risk.py tests/unit/test_physical_risk_api.py tests/unit/test_orfs_api_v3.py tests/unit/test_orfs_run_store.py --basetemp=.p7z42 -q --tb=short` 44 通过，含手动输入边界、拒绝附加 RTL、校验和不符及不调用模型。

- 在校验过的最终 DEF 上框选后，将坐标、对象样本、原点密度、裁剪线长及已加载诊断带入物理助手。本地面积/拥塞摘要另行勾选，不过滤其他区域诊断。预览整版利用率和时钟周期修改，确认后新建 Run，保留原 Revision 与基准 Run。未实现局部 placement、自由 Tcl 或 RTL 改写。
- 新 Run 关联原 Run，展示报告指标及差值。最终 DEF 可比时聚焦原区域，展示走线图元包围盒和同名同类型实例位移。原点密度不是面积利用率；时钟变更后不可当作原约束下的时序改善。signoff: false。
- Windows `.test-venv` 执行 `python -m pytest -q --tb=short --basetemp=.p8k32` 指定 tests/unit 下 orfs_runner、physical_risk、physical_risk_api 三个测试文件：51 通过；`--tb=line --basetemp=.ptak9` 指定 orfs_api_v3、orfs_manager、orfs_parser、orfs_run_store、orfs_experiments、orfs_exploration、physical_evidence：93 通过。
- `npm --prefix web run typecheck`、`npm --prefix web run build` 通过（包大小警告）。`npm --prefix web test -- physical orfs ImplementationCanvasPage --maxWorkers=3 --reporter=dot`：20 文件 288 通过，含新增的确认防重复、诊断授权及 DEF 区域变化测试。
- `npm --prefix web test -- --reporter=dot --maxWorkers=4`：1386 通过、56 失败（11 文件），包括 ReportView 的执行证据校验失败，未放宽校验。以上为软件测试，不是物理结果或仿真通过证据。

- 浏览器联验：8100 代理与 8101 直连的 `/api/v3/health` 均返回 HTTP 200。使用现有 `xtp111` 会话打开成功基准 Run `1393a69125e953b99421af7a322d023e`，其 `6_final.def` 返回 HTTP 200；框选坐标与对象样本进入“请求修改”面板，界面明确说明调整作用于整版。
- 提案请求为仅降低 `CORE_UTILIZATION` 1 个百分点、保持时钟不变，未附带 RTL 或额外报告。提案接口返回 HTTP 503（企业模型服务未配置），模型选项接口返回 HTTP 404，未生成提案、未确认或创建新 Run。待配置模型连接后验证 Live AI 提案；手动路径后续已完成 ORFS 与对比。浏览器截图：`out/ask-for-changes-model-blocker.png`。

## 工作区 AI 模型选择器界面整合（2026-12-18）

- 移除工作区所有页面顶部的独立模型按钮；选择状态由工作区级 Provider 保持，仍通过原有请求绑定传给后续 AI 调用。选择器只在设计画布 AI 助手、物理风险分析和图转 RTL 生成区出现，嵌入现有操作栏。
- 模型目录按需加载；HTTP 404 显示“模型服务未配置”和设置入口，其他加载错误可重试。当前隔离实例未配置模型服务，因此没有宣称实际模型调用成功。
- `npm.cmd run typecheck`、`npm.cmd run build` 通过；三个定向前端测试文件 **11 passed**。`WorkspaceFlow.test.tsx` 全文件 **23 passed / 9 failed**，失败项为既有页面文案和结构断言漂移，与本次模型选择器行为无关；定向模型选择、跨面板保持及错误路径测试全部通过。
- 8100 前端使用新构建，8101 后端复用原 `b3e9e489df33` MySQL/MinIO 容器重载，基础/统一 DDL 新增均为 0。浏览器检查确认顶部按钮已消失，物理 AI 抽屉有紧凑模型选择器；模型目录因本实例未配置企业模型服务而不可用。

## 多用户模型与 BYOK 整改

- 已实现：批准目标和项目数据分类、个人多连接及默认、组织显式选型、凭据绑定与 CAS、受限 HTTPS 传输、三种协议与当前版本的生成测试、Debug 持久委托与逐次复核。ORFS 模型生成在提交请求内完成，后台只消费冻结的 EDA 参数，不外呼模型。追加迁移、个人迁移 dry-run/apply 和组织接管/轮换由运维显式执行；未改旧迁移，未启动现网部署。
- 改造后的企业 Web 不从环境变量借用模型密钥。前端模型选择绑定租户/工作区与会话主体；换号后旧请求取消，Key 不回填或持久化。产品 Compose 只经可信 HTTPS，将独立 `/v2` 固定为 410；既有工程 RBAC、证据与底层仿真行为不变。
- Windows `.test-venv/Scripts/python.exe -B -m pytest -p no:cacheprovider tests/unit -q -W error -k 'byok_models or serve_web or settings or providers_api or llm_endpoint_policy or diagram_api_v3 or unified_debug or physical_risk_api or orfs_experiments'` → **226 passed，3257 deselected**。三协议使用实际回环 TLS 和合成 Key；确认认证头、路径、错误脱敏、总超时和 API 主体/CSRF，并非厂商实跑。
- `npm --prefix web run typecheck` 与 `npm --prefix web run build` 成功；设置页、企业/IDE API、RTL 生成与 Agent Debug 前端定向 **63 passed**。全量 Vitest **1381 passed，56 failed**（125 文件，11 文件失败），观察到报告夹具未满足发布阶段执行身份契约等失败，尚未完成全量归因，不作为全绿验收。
- 专项最初因缺仓库外 test 配置而跳过；经用户授权，已复用本机持久 MySQL/MinIO，自带的 `cda_test` 和 `cda-artifacts-test` 均已实连。临时设置 `CDA_BYOK_IT_LOCAL_STORAGE=1` 执行 `.test-venv/Scripts/python.exe -B -m pytest -p no:cacheprovider -m storage_docker tests/integration/test_byok_mysql.py -q -W error` → **3 passed**。验证追加 schema 及重入、个人跨所有者隔离/默认/并发 CAS/撤销、组织旧凭据同目标接管与换目标拒用，以及 MinIO 临时对象的写入、读取和删除。独立只读校验确认 `enterprise_model_connections_01`；只改动测试库，清理本次测试行和对象，未改 `cda_main`、未重启或新建服务。
- 仍待验收：旧个人设置数据迁移、主密钥轮换、真实双账号浏览器、部署 TLS 与实际模型厂商。

## 企业认证闭环 A/B 实施中（2026-12-17）

- A 实现：新增追加式身份 schema、事务目录与实例权限；OIDC subject 始终按精确 issuer/sub 编码；企业会话增加来源、凭据版本与策略 epoch 校验；none/local_token 非回环拒绝。未重写旧 owner/scope/Artifact 或已有迁移。
- B/C 接线进行中：企业 Local 用户、密码修改/重置、限流、受控初始化/恢复 CLI、配置快照、两类测试及激活/禁用/回滚服务和 API 已接线。前端双登录入口和实例认证设置正在补齐，尚未整体验收。
- 实际验证：Windows `.test-venv/Scripts/python.exe -m pytest tests/unit/test_enterprise_identity.py tests/unit/test_oidc_security.py -q -W error` → **35 passed**；WSL `/home/aw/.venvs/cda/bin/python -m pytest tests/unit/test_enterprise_identity.py tests/unit/test_oidc_security.py tests/unit/test_auth_mode_v3.py tests/unit/test_identity_https_flow.py tests/unit/test_identity_admin_api.py -q -W error` → **56 passed**；`npm --prefix web run typecheck` 成功；`npm --prefix web run test -- IdentitySettingsPanel.test.tsx LoginPage.test.tsx enterprise.test.ts SettingsPage.test.tsx useEnterpriseAuthMode.test.tsx` → **32 passed**；WSL MySQL 集成 `env CDA_STORAGE_IT=1 /home/aw/.venvs/cda/bin/python -m pytest tests/integration/test_enterprise_identity_mysql.py -q -W error` → **3 passed**（复用持久 cda-storage-mysql，未新建容器）。
- 已有裸 sub 与 none 公网监听的认证测试已改为新安全契约的正/负例，没有修改 RTL 测试或 Reference Model。
- Windows 全量 unit 命令 `--maxfail=10` → **10 failed / 107 passed**，其中 1 项为已修正的旧 none 监听契约，其余涉及 Windows 长路径、路径分隔符和已有资产导入行为；不能报告全仓通过。后续使用 WSL 全量回归。
- 待验证：真实 MySQL 追加迁移/并发、HTTPS 测试 IdP 往返、企业 IdP/私有 CA/反向代理、浏览器与自动化执行闸门。未执行 main profile 迁移，未修改部署配置，未提交或推送。
- 全量回归：WSL `/home/aw/.venvs/cda/bin/python -m pytest tests/unit -q -W error --maxfail=8` → **8 failed / 1988 passed**；失败均为既有资产导入/路径分隔符/远程执行 provider 历史契约，与本轮身份改造无关。未修改 RTL 测试或 Reference Model。

## Aster RV32IM Sky130 六次 ORFS 配对结果（2026-12-17）

- 实验 `95b8489ae22a43bb9b3114165f32630a` 已终态 `retained`。确定性挑战策略明确标记为 `utilization-ladder`，三组 control/challenger 共六次真实 ORFS 均成功，六份原生报告齐全；结论原因 `paired_regression`，现行策略保留，没有晋升。
- 三组 utilization 对照为 29/35%、31/40%、28/45%。候选 core area 分别由 666264 降至 551989、623010 降至 482094、689198 降至 427910 µm²。第 1 组功耗从 0.00248414 升至 0.00251612 W（+1.29%），第 3 组从 0.00251208 升至 0.00258043 W（+2.72%），超过策略允许的 +1%；因此虽 DRC 为 0、setup/hold slack 均为正且面积下降，仍按规则不晋升。第 2 组功耗增加约 0.73%，在限值内。
- 只读状态命令：`python -B scripts/run_aster_replacement_orfs.py --instance scratch/unified-live-b3e9e489df33/instance.json --status`。为恢复状态检查，仅重启实验专用 MySQL/MinIO 容器；没有重新运行 ORFS。`scripts/run_aster_replacement_orfs.py` 的状态输出已补充每组原生 PPA、DRC 和耗时，便于复查决策依据。
- 本结果是该开源 ORFS/Sky130 配置下的物理实现比较，不代表商业 signoff 或芯片签核。历史上的验证 Run `56b04d02e5de453fab22fb7d1deeea27` 虽为 PASSED 但缺完整冻结输入，仍不符合配对门禁；本次正式配对使用 `8d8782f7629a4bbeaaf24ec41fae1dbc`，原生 Cocotb 结果为 2 项通过、0 失败、0 跳过。

## Aster RV32IM 受管仿真与 Sky130 配对（2026-12-16）

- Tasks 页新增「运行验证」。Aster 可见套件复用现有 Cocotb 测试，受管工作进程将校验后的测试文件复制到独立的只读容器输入。完整验证计划绑定已发布工作流、Verilator Profile、RTL 修订版和测试包摘要。
- 正式 Run `8d8782f7629a4bbeaaf24ec41fae1dbc` 已发布。原生 `results.xml` 共 2 项、0 失败、0 跳过，SHA-256 `11bbd18aa34851cabcb9eab547bc6639ea7e271aef159314127d10da9a653bdd`。配对门禁已复核固定输入与证据。较早的通过 Run `56b04d02e5de453fab22fb7d1deeea27` 缺少完整 Profile 与工作流版本绑定，不能用于配对。
- 锁定镜像的 Sky130 基线 `55c8eb53a1ba497fad7a1e84d0ce693e` 已从当前 RTL 提交。已确认采用确定性利用率阶梯挑战固定邻域对照，晋升判定继续依赖六次真实 ORFS 原生报告。

## 设计短链接恢复（2026-12-16）

- 设计根路径现在跳转到该设计的概览页，并保留查询参数与锚点。隔离库已核对 `local/default/dev` 工作区及本地账号的关联。
- `npm test -- src/pages/WorkspaceFlow.test.tsx -t "bare design link"` 通过。生产构建成功，8100 已返回新版主脚本，HTTP 200。

## ORFS 策略试验复测与本地实例恢复（2026-12-16）

- Docker 恢复后重跑 `python -B -m pytest -p no:cacheprovider -q -m storage_docker tests/integration/test_orfs_run_store_mysql.py::test_policy_versions_and_promotion_survive_store_restart`，隔离 MySQL 集成测试通过 1 项。覆盖试验列表、跨工作区隔离、终态和晋升事务。
- 复用原有 MySQL 和 MinIO 容器，重启 8101 API 与 8100 Web 入口，并在该实例设置 `CDA_WORKFLOW_EVOLUTION=1`。原 5 条 ORFS 记录仍在，活动任务、资源租约和活动 ORFS 均为 0。
- `npm run build` 成功，8100 的物理设计入口、服务健康检查和新主脚本均返回 HTTP 200。OpenAPI 注册策略试验列表、提交及详情接口，匿名列表请求返回 HTTP 401。未提交实际 ORFS 配对试验。

## ORFS 策略试验工作台入口（2026-12-16）

- 物理设计左侧工具栏提供可收起的「策略试验」，支持选定基线、同版本仿真 Run、挑战目标和参考运行。面板轮询配对状态，展示冻结输入、策略版本、原生指标及晋升结论，可跳转到相应 Run。试验列表由服务端按工作区和设计查询，重开页面可恢复查看。
- 前端 `npm run typecheck` 通过，`npm test -- src/components/orfs/OrfsRunPanel.test.tsx src/api/orfs.test.ts src/pages/DesignRunsPage.test.tsx` 通过 41 项，`npm run build -- --outDir <临时目录>` 成功。WSL `python -B -m pytest -p no:cacheprovider -q tests/unit/test_orfs_experiments.py tests/unit/test_orfs_api_v3.py` 通过 16 项。
- 补充了隔离 MySQL 列表筛选与状态断言。Docker Desktop Linux 引擎未连接，本轮容器启动失败，新增 SQL 查询尚待真实 MySQL 验证。现有运行实例未重启或启用策略试验。

## ORFS 策略版本、配对试验和自动晋升（2026-12-16）

- 新增 MySQL 策略版本、比较范围和配对试验持久化。后台使用固定 Run ID 派发三对 ORFS 试验。自动晋升复核冻结 RTL 的原生仿真 XML 和每次 ORFS 的原生物理证据，并在同一事务内提交结论和默认策略。
- WSL `python -B -m pytest -p no:cacheprovider -q tests/unit/test_orfs_experiments.py tests/unit/test_orfs_exploration.py tests/unit/test_orfs_manager.py tests/unit/test_orfs_api_v3.py tests/unit/test_orfs_runner.py tests/unit/test_unified_published_plan.py` 通过 110 项。
- WSL `python -B -m pytest -p no:cacheprovider -q -rs -m storage_docker tests/integration/test_orfs_run_store_mysql.py::test_policy_versions_and_promotion_survive_store_restart` 通过 1 项，使用隔离 MySQL 验证迁移、重读和原子晋升。已验证新增 API 模块可导入。
- 功能默认关闭。当前交付后端接口和调度，现有实例尚未启用，也未提交六次真实 ORFS 配对运行。启用要求见 [工作流演化文档](docs/architecture/workflow_evolution_preview.md)。

## RTL→GDSII 的历史驱动探索预览（2026-12-16）

- 在现有 ORFS 管理器增加默认关闭的探索预览路由。读取同设计同 revision 的原生 PPA，核对 RTL、SDC、工艺及报告口径。AI 与固定近邻策略分别建议未试过的 20%–65% core utilization。只有不可变镜像一致的历史才比较初步物理 Pareto；缺失或不达标的时序／DRC 不参与排序。新运行请求归档包含执行镜像引用。
- WSL `python -B -m pytest -p no:cacheprovider -q tests/unit/test_orfs_exploration.py tests/unit/test_orfs_runner.py tests/unit/test_orfs_parser.py tests/unit/test_orfs_api_v3.py tests/unit/test_unified_published_plan.py` 共 121 项通过。未调用 live 模型，未提交新 ORFS 试验，未启用预览开关。签核及功能正确性仍按独立证据判定。
- 后续有限 RSI 需要带策略版本的试验回执，绑定独立 ORFS 运行，最后以留出配对数据决定晋升。用法见 [工作流演化预览](docs/architecture/workflow_evolution_preview.md)。

## 历史驱动的工作流候选生成（2026-12-16）

- 增加默认关闭的 v3 工作流演化预览入口。由同一工作区、设计版本、验证任务下冻结输入一致的权威运行清单产生观察，根据历史调整生成提示和排序规则。候选保留基线仿真和原依赖，最多新增两个已批准本地节点，经过结构校验、发布编译预检及拓扑去重再返回。
- WSL `python -B -m pytest -p no:cacheprovider -q tests/unit/test_unified_published_plan.py tests/unit/test_ide_workflow_api_v3.py tests/unit/test_verification_workflow_models.py` 共 68 项通过。覆盖反馈干预、候选编译和去重、跨任务拒绝，以及预览的 ETag 和无发布写入。未启用部署开关，未调用 live 模型或提交 EDA 候选。
- [预览用法与有限 RSI 实施顺序](docs/architecture/workflow_evolution_preview.md)。策略版本的配对验证、经验持久化与自动晋升尚未实现。

## 物理版图缩放图层与交互分辨率（2026-12-16）

- 亚像素过滤曾让视口内的细小图层整体失去几何。保留每个候选图层最多 32 个真实图元供概览使用，仍服从视口、图层显隐、选中优先级和绘制预算。
- 大版图在滚轮、平移和旋转时复用网格，按浏览器帧间隔调整绘图缓冲区像素比例。停止输入 130 ms 后恢复原始像素比例，视口或缩放超出缓存范围时重建细节。未实测 Chrome 实际设备帧率。
- aster_rv32im DEF 在 1440×900 概览下按 0.0005 至 0.002 CSS 像素／dbu 的五档重建，每档均提交 12 层几何。物理、WebGL、ORFS 前端 364 项测试通过，类型检查和生产构建通过。本地 8100 已提供 main-BYT3_Bfc.js。

## 设计画布与物理设计入口（2026-12-16）

- 修复没有最近设计时两个侧栏入口跳到同一列表且丢失目标的问题。列表按入口提示选设计，选中后直达对应页面。已打开的设计优先取当前路由，成功加载物理设计后记录最近设计。
- 侧栏、设计列表与物理工作台 31 项测试通过，类型检查和生产构建通过。内置浏览器从 Runs 点击进入 Aster RV32IM 设计画布，再从侧栏进入物理设计，看到 6_final.def 已选中。无最近设计的分支由自动化测试覆盖，未验证独立 Chrome 的现有用户会话。

## 物理版图 · 自适应绘制预算（2026-12-16）

- 以原 60000 个长方体的 66240000 字节作为新增实体的参考预算。扣除基础样本的网格、实例、模板和高亮轮廓估算后，按每个实例 44 字节补齐可见对象，再按图层与区域补充跨度至少 0.15 CSS 像素的小图形。画布每 8 个 CSS 像素分配一个名额，限制在 6 万至 24 万，面积变化超过 10% 后触发更新。显式 maxShapes 和无实例化路径保持原限制。
- 预算用于控制增量，保留原有基础样本，不能代表 GPU 实际可用显存或整页硬内存上限。静态上传量不等于显存占用。更多图形会增加 CPU 构建、拾取和三角形绘制成本，尚未测实际设备帧率。
- aster_rv32im DEF 的 Node 场景 + WebGL 调用桩，1440×900 顶视由 60000 个实体、5 层增至 162000 个实体、12 层，首次静态上传 7145464 字节。1920×1080 顶视 240000 个实体、12 层、10577464 字节。L1M1_PR 隔离显示 63944 个过孔，省略 0。无头 Chrome 用同一 25 万对象合成场景连续调整画布，800×600 → 1440×900 → 1920×1080 → 800×600 实测 60000 → 162000 → 240000 → 60000，均读到着色像素且 gl.getError() 为 0。
- web 下 npm.cmd test -- src/lib/physical src/components/physical src/components/orfs src/lib/gl src/lib/blockdiagram 共 46 文件 620 项通过。npm.cmd run typecheck 和 npm.cmd run build 通过（分块大小警告），8100 首页引用 main-5NoWXQV0.js。

## 物理版图 · WebGL 2 实例化（2026-12-16）

- 保留 60000 实体预算。场景达到 128 个候选实体后，矩形过孔、实例、引脚、填充与正交直线可复用单位长方体，单独保存范围、方向及颜色。按角色检查矩形资格，混合不规则形状的同类几何回退原网格以保留透明绘制顺序。WebGL 1 或实例着色器不可用时沿用普通绘制。
- Node 加载本地 aster_rv32im DEF，1440×900 顶视与隔离 L1M1_PR 均使用独立 WebGL 调用桩对比。首次静态上传从 66256744 到 2657464 字节（6 次到 7 次），实体绘制均为一次，720000 三角形、60000 个拾取对象一致。未测物理显卡 FPS。
- 独立无头 Chrome 上用 256 个测试矩形和走线调用 readPixels。初测斜视有差异，修正矩形起点、边顺序与侧面法线后，包含正反向水平和竖直线的 90°、52°、25°、5° 四组逐通道差异均为 0，gl.getError() 为 0。未对整份 DEF 逐像素复验。
- web 下 npm.cmd test -- src/lib/physical src/components/physical src/components/orfs src/lib/gl src/lib/blockdiagram 共 46 文件 617 项通过。npm.cmd run typecheck、npm.cmd run build 通过（分块大小警告），8100 首页已引用 main-DwzmkK_j.js。

## 物理版图 · GPU 合批与几何缓存（2026-12-16）

- 物理查看器合并相邻且绘制状态兼容的 32 位实体批次并重定位索引，合并辅助线。独立保留高亮深度状态与 16 位索引拆批。按位置、法线、颜色和索引检查上一场景并复用 GPU 缓冲。布局行和引脚名开关复用主体网格与拾取列表。缓存只保留当前场景，绘制上限不变。
- 真实 aster_rv32im DEF 在 Node + WebGL 调用桩下以 1440×900 顶视对照开关。720000 三角形与 299 线段不变，几何绘制 4 → 2 次，首次上传 12 → 6 次（均 66256744 字节），相同场景重交 0 字节，met1 改色 23040000 字节。关闭引脚名静态上传 0 字节，随后关闭行线上传 224 字节。未测浏览器像素、GPU 耗时及帧率。
- 测试改用 setScene 调用次数直接断言重建，另核对缓冲复用和释放。新增标注测试显式打开默认隐藏的 NAME 层。web 下 npm.cmd test -- src/lib/physical src/components/physical src/components/orfs src/lib/gl src/lib/blockdiagram 46 文件共 615 项通过，npm.cmd run typecheck、npm.cmd run build 通过（分块大小警告）。本地 8100 已引用 main-BDrvQ_lo.js。

## 物理版图 P1 · 分层与分区细节预算（2026-12-16）

- 保持原画布和 60000 实体预算。仅可见对象参与分配，优先选中项、高亮网和引脚，电源网和普通几何共享剩余预算。按图层及 16×16 分区对真实图形确定性抽样，保留原拾取 ID。单层隔离绕过亚像素过滤。读数显示 LOD 绘制量，详情分别统计缩放与预算省略。
- Node 解析本地 aster_rv32im DEF，1440×900 顶视，按实体中心统计有绘制结果的层与分区组合从 721 增到 748，单次场景构建从 618 ms 到 739 ms，非浏览器帧率。概览保留 60000 个实体，缩放省略 351410，超预算 57668。中心 4 倍覆盖 12 层，16 倍 11795 实体、缩放省略 31、预算省略 0。单独显示 L1M1_PR 过孔层保留 60000，预算省略 3944。未验证浏览器实际帧率及全部图层视觉效果。
- web 下 npm.cmd test -- src/lib/physical src/components/physical src/components/orfs src/lib/gl 354 项通过。npm.cmd run typecheck、npm.cmd run build 通过（分块大小警告）。8100 首页已引用 main-Bs1TV5lk.js。

## 物理版图 P1 · 大图视口复用（2026-12-16）

- 超过 12000 个图形时，首帧优先以 DIEAREA 预估缩放，最终仍按场景取景。顶视局部网格复用四边 20% 余量。相对已构建网格缩放超出 1/1.15 到 1.15、视口越界或顶视与斜视互切时，停顿 130 ms 后更新。测试覆盖回退取消、累计缩放、选中对象与网络高亮。
- web 下 npm.cmd test -- src/lib/physical src/components/physical src/components/orfs src/lib/gl 共 352 项通过。npm.cmd run typecheck、npm.cmd run build 通过（分块大小警告）。8100 首页引用 main-AJp_h15w.js。
- Node 加载 aster_rv32im 的 469079 图形 DEF，1440×900 顶视预估与实际取景缩放一致（0.0009959123），无需二次构建。仍触及 60000 实体预算，720000 三角形，首屏未展示全部图形。未实测浏览器 GPU 帧率。

## 物理版图 P1 · DEF 内存与传输（2026-12-16）

- DEF 逐词解析，Worker 接收转移的字节缓冲，每批最多 8192 个图形，收到确认后继续。两个 DEF 独立校验 SHA-256 一致时复用当前设计。大图斜视平移、旋转时复用同缩放级别的几何。
- web 下 npm.cmd test -- src/lib/physical src/components/physical src/components/orfs 234 项通过，npm.cmd run typecheck 和 npm.cmd run build 通过（分块大小警告）。恢复 b3e9e489df33 原容器与 8101 / 8100，健康检查通过，首页引用 main-BMOsDAz0.js。
- Node 对两份同摘要 aster_rv32im 的 6_final.def 强制双解析并执行 routeChanges，新增和删除均 0。峰值 RSS 从约 1737 降到 956 MiB，单次耗时从 4.4 增至 7.5 秒。另用 Node worker_threads 加载构建后 def.worker-BVBq4TLz.js，58 批共 469079 图形，未触发预算截断。DEF 跳过 15 个段，未测浏览器峰值、帧率和不同摘要的大文件端到端耗时。

## 逻辑与物理设计 AI 助手（2026-12-15）

- 两个工作台使用右侧抽屉。桌面视口宽度约三分之二，窄屏全宽，支持 Escape、焦点回到触发按钮和 Ctrl/Command+Enter 提交。逻辑画布工具栏、右侧栏和右键菜单可打开助手。
- 逻辑画布支持解释当前范围或选中对象。从解释切到请求修改时可带入建议，预览候选的元件、端口及连线差异，确认后应用到可撤销的画布草稿。保存仍沿用现有草稿流程。
- 物理助手以选中的运行为上下文，支持证据解释和修改建议，可选择附加已归档 RTL 或报告。修改建议提供复核步骤，版图数据仍来自已运行的工具产物。
- 本地 8100 已提供新版前端。后端在无活动作业、租约或 ORFS 运行时安全重载，前后各有 5 条 ORFS 历史记录。重载后 OpenAPI 确认画布范围解释和物理评审接口可用。
- 前端 5 个相关测试文件共 56 项通过，`npm.cmd --prefix web run typecheck` 和 `npm.cmd --prefix web run build` 通过。WSL 中 `pytest tests/unit/test_canvas_advice.py tests/unit/test_canvas_advice_api_v3.py tests/unit/test_physical_risk.py tests/unit/test_physical_risk_api.py -q` 共 17 项通过。未实跑在线模型。

## Runs 紧凑视图（2026-12-15）

- Runs 搜索、状态、设计与刷新合并为紧凑工具栏。工作流、排序和技术列按需展开，活动记录通过 Activity 切换查看。
- 工作区 Runs 展示验证和 ORFS 物理记录，支持按类型切换。物理搜索针对最近最多 100 条记录，达到上限时界面提示。设计级 Runs 分开显示验证和物理记录。
- 定向前端测试 37 项通过，类型检查和构建通过。浏览器验证现有 5 条物理运行及类型切换。构建仍有现有大包提示。

## 任务总览后端安全重载（2026-12-15）

- 重载前确认活动作业、资源租约和 ORFS 运行均为 0。保留原 MySQL、MinIO 容器及数据，重载前后 ORFS 记录均为 5 条。
- 首次启动因旧 Worker 会话尚未到期而被拒绝。等待租约自然失效后启动成功，未强制撤销租约。重载脚本增加等待时间以避免重复启动冲突。
- 已确认 OpenAPI 注册 `task-resources`，浏览器任务总览显示 0 个活动租约及运行记录。当前无 Docker/K8s 实时利用率采样，页面据实提示。

## 任务总览与资源状态（2026-12-15）

- 顶栏入口改为任务总览。左侧展开约三分之二屏宽，统一展示验证与 ORFS 运行、方法和状态。验证工作流按依赖展示，前置阶段未通过时禁用下游入口。ORFS 当前仅展示已有的整体运行状态。
- 任务完成、排队及活动事件通过红点提示，打开总览后标为已读。已读状态保存在当前浏览器，并按工作区隔离。
- 新增工作区资源接口，返回调度租约、登记容量和已有的运行时采样。未采集到的数据显示不可用。当前运行中的隔离后端尚未重载新接口，浏览器资源区暂显示不可用；部署后需验证 Docker/K8s 实际采样。
- 前端定向测试 23 项通过，类型检查和构建通过。后端资源接口单元测试 2 项通过。浏览器验证任务列表、展开和物理运行入口可用。

## 设计详情恢复与错误弹窗（2026-12-15）

- 修复旧版设计草稿缺少 `compile_order` 时的详情页崩溃。旧版响应提供只读概览和旧画布入口，避免向不兼容接口提交版本。
- 工作区导航保留在错误边界外。详情异常时显示可关闭、重试和返回的非模态恢复面板，切换页面可恢复。
- Aster RV32IM 注册顶层与实际 `rtl/fifo.sv` 草稿顶层不同，界面增加提醒。本次未修改数据库或运行仿真。
- 前端错误边界、详情和工作区测试共 46 项通过，类型检查和构建通过。浏览器已验证原详情页和画布可打开。

> 本文件只维护当前有效状态、最近真实验收、未完成项和专题索引。
> 历史 Phase 的逐条命令与失败尝试保存在 Git 历史中，不再堆叠在正文。
> 所有 PASS 必须来自真实执行；未执行、工具缺失或证据不完整一律如实标注。

## 登录页极简设计（2026-12-15）

- 登录卡片居中，标志和 ChipDesign 字标置于卡片上方，移除常规宣传描述。白底背景将原标志投射到球面，使用顺时针 30° 旋转和 45° 倾斜。WebGL 不可用时使用 CSS 透视后备。
- 字标优先使用本机 Styrene A，未提供字体文件时使用 Helvetica Neue 或 Arial。保留现有认证和错误处理。
- 验证 `npm.cmd --prefix web run test -- --silent=true src/pages/LoginPage.test.tsx` 8 项通过，`npm.cmd --prefix web run typecheck` 和 `npm.cmd --prefix web run build` 通过。已在浏览器检查登录页。

## 物理工作台全屏与风险分析（2026-12-15）

- 物理工作台支持全屏与退出，浏览器不支持全屏时使用应用内沉浸视图。保留版图、图层、运行历史和风险分析入口，支持 Escape 退出。
- 风险面板关联选定 ORFS 运行的时序、布线 DRC 和功耗证据。热、压降、电迁移及制造良率缺少专门报告时显示证据不足。AI 提问使用租户默认模型配置，RTL 片段需主动勾选发送。未进行真实在线模型调用验收。
- `Aster RV32IM` 已作为隔离工作区的新版本提交，原 FIFO 历史保留。真实 Verilator/Cocotb `results.xml` 为 2 项测试、0 失败、0 错误。ORFS 运行 `442f1f6c32084e9abf36688485d8110d` 成功，已从对象存储读取校验 DEF/GDS。该流程为演示级，`signoff=false`，后端报告的 `simulation_pass=false`。
- 验证命令 `python -m pytest tests/unit/test_physical_risk.py tests/unit/test_physical_risk_api.py tests/unit/test_orfs_api_v3.py -q`，20 项通过。前端针对性测试 11 项通过，`npm --prefix web run typecheck` 和 `npm --prefix web run build` 通过。全量回归与真实在线模型验收未执行。

## 工作区 Verification Tasks 索引（2026-12-15）

- 新增 `GET /api/v3/workspaces/{tenant}/{project}/{workspace}/tasks`，以授权后的工作区为范围，支持设计筛选、归档筛选、精确总数和更新时间 keyset 分页。游标复用 `CDA_IDE_CURSOR_KEY` 签名，并绑定主体、设计空间、设计/归档过滤条件、排序和页大小；未配置游标签名时首屏仍可读，但响应如实标记不完整，不发伪造的可翻页游标。
- Tasks 页面默认跨设计展示，提供设计/归档筛选、“加载更多”和任务→设计/运行详情直达。服务端负责排序、过滤和分页，不在浏览器拼接各设计的任务列表。
- 保留不在首屏 100 项设计列表中的 `?design=` 深链筛选，避免切换执行中心时丢失设计上下文；补上无游标签名、游标过滤不匹配与只读成员访问的 API 回归。
- 验证：`npm.cmd --prefix web test -- --run` 全量 **113 个文件、1383 项通过**；`npm.cmd --prefix web run typecheck`、`npm.cmd --prefix web run build` 通过（保留既有大 chunk 提示）；隔离环境 `.test-venv` 按 `requirements.lock` 安装依赖后运行 `python -m pytest tests/unit/test_verification_tasks.py tests/unit/test_verification_task_api_v3.py tests/unit/test_ide_workflow_api_v3.py tests/unit/test_ide_baseline.py -q`：**4 个文件、50 项通过**。
- 依赖安装需要在沙箱外完成：沙箱拒绝 uv 写解释器缓存；使用项目内独立 `.test-venv`，未修改已有 WSL `.venv`。构建保留既有大 chunk 提示。
- 将过期 ORFS API 测试夹具迁移到当前不可变 revision 契约：请求只传 `rtl_path`，由 revision 服务夹具提供 RTL 正文；未配置后端、只读权限、空 RTL 和成功入队等断言保留。`test_orfs_api_v3.py`：**14 项通过**。
- 完整后端在已登记的 WSL Python 3.12.3 环境通过：`wsl.exe -d Ubuntu -- /home/aw/.venvs/cda/bin/python -m pytest /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/tests/unit -q`：**3405 项通过**（132.37s）。`Ubuntu-24.04` 名称无效；实际发行版名为 `Ubuntu`。
- 完整前端测试最初有两项设计级 Runs/Reports 链接断言仍要求丢弃 `design` 查询参数；更新为当前保持设计上下文的交互后，**113 个文件、1383 项通过**。

## EDA 工作区与执行中心入口整合（2026-12-15）

- 顶部工作台入口、ChipDesign 品牌和设计空间选择器收敛到同一行；原工作区选择改称“设计空间”，减少将工作区误认为项目或运行机器的歧义。
- 新增工作区级 Tasks 导航和任务索引页；当前服务端任务接口仍按单个 design 查询，因此页面明确提供设计选择器，不把一项设计的任务伪装成全工作区聚合。任务链接直达设计任务和其最新 run。
- Runs、Tasks、Reports 使用统一紧凑执行导航，`?design=` 在三页间保留当前设计筛选。画布与物理设计紧凑导航显示实际设计名称，页面大标题仍供辅助技术读取；移除重复工作区面包屑条和无引用样式。
- 验证：`npm.cmd --prefix web test` 全量 **113 个测试文件、1381 项通过**；定向测试 **8 个文件、105 项通过**；`npm.cmd --prefix web run typecheck` 通过；`npm.cmd --prefix web run build` 通过（保留既有大 chunk 提示）。
- 最终补上筛选上下文到 Run/Report 详情页的往返保留后，复测 **4 个文件、47 项通过**，类型检查与构建再次通过。
- 未做浏览器手工复核；自动测试覆盖导航、设计筛选传播、任务跨链接和画布/物理壳层。

## Designs 页面崩溃与工作画布布局回归（2026-12-15）

- 修复 `DesignsPage` 与 `DesignOverviewPage` 在旧版/不完整设计投影缺少 `metadata` 时的渲染崩溃；分类、标签、描述和模板来源安全回退，并添加列表/概览回归用例。
- 将 RTL 工作画布左右面板基础类改为专用 `.ws-side-panel`，折叠状态由 React 显式映射到 `.ws-main`，避免通用 `.ws-panel` 样式/`:has()` 决定画布列宽。主画布网格显式占满可用宽高、保留中央 `minmax(0, 1fr)` 轨道。
- `npm.cmd --prefix web run test -- --silent=true src/pages/DesignsPage.test.tsx src/pages/DesignOverviewPage.test.tsx src/pages/WorkspaceFlow.test.tsx`：**3 个测试文件、45 个测试通过**；`npm.cmd --prefix web run test -- --silent=true` 全量 **112 个文件、1380 个测试通过**。
- `npm.cmd --prefix web run typecheck`：通过。`npm.cmd --prefix web run build`：通过；保留现有大 chunk 提示。
- 本地浏览器刷新验证未完成：Computer Use 返回“被用户按 Escape 停止”，按指示停止了后续浏览器操作。页面最终尺寸/实际运行栈仍待浏览器复核。

## 画布布局与物理设计工作台（2026-12-15）

- 将顶部工作区菜单从画布侧栏的 `.ws-panel` 样式中拆出。两种逻辑画布的左右面板与中央视口使用明确的网格轨道，页面高度由顶栏的实际占用和视口剩余空间决定。
- 物理设计默认显示已归档 DEF/GDS 的 3D 版图。左侧打开流程与运行历史，右侧打开图层与属性，顶部配置 ORFS，底部查看 PPA、检查与归档。打开面板保留当前版图和相机状态。
- 商业流程的状态由同工作区的 Provider 审批、连接探测、工具能力与许可证记录决定。缺少条件时置灰并标明原因。商业整流程提交仍缺少执行入口，ORFS 继续使用既有版本绑定的提交接口。
- `npm.cmd --prefix web run typecheck` 与 `npm.cmd --prefix web run build` 已通过。同步项目页折叠入口断言后，`npm.cmd --prefix web run test -- --silent` 全量通过，112 个文件、1378 个测试。
- 本地演示地址 `127.0.0.1:8100` 无法连接。本轮未在真实浏览器测量画布尺寸，未提交实际 EDA 运行。

## 完整双画布 RTL Verification IDE（新计划）

新计划处于实施中，计划文件保持不动。旧「v3 产品化前端」完成记录只代表历史范围，不能证明本轮完整 IDE 已完成。

### P0：契约与可重复基线（2026-12-03）

状态：基线阶段通过；P1–P7 尚未实施完成，23 组产品需求全部保持 `pending`，不将下面的回归结果计作新功能验收。

- `config/ide_acceptance.json` 固定 IDE-001…023 的来源、页面/API/验收点与既有回归测试去向；保护 20 个 Canvas/波形测试文件、3 组历史能力迁移和 11 个统一迁移 checksum。
- `app/api/v3/ide_contract.py` 实现新媒体类型协商、独立双 Draft precondition、Verify 必填 Task/Plan/Revision/input checksum、强 ETag（428/412）、操作幂等身份、50/200 分页边界、HMAC keyset cursor。cursor 绑定 scope/actor/resource/filter/sort，不代替授权。**公共契约尚未接入产品写入口**，由后续领域服务逐项装配；旧 409 和旧 DTO 保留。
- `python -m app.persistence.migrate schema-dry-run --profile scratch` 新增显式只读 CLI：检查 checksum、迁移前缀、缺表、无标记表、未知迁移；不调用 apply/MinIO/迁移凭据。检查范围明确为 marker 与表存在性，ALTER/列/索引恢复标为需要进一步 review，不能作为生产迁移授权。
- 冻结旧 Revision identity/hash/原始字节/compile_order fixture；以真实 Controller 生成的 OpenAPI 冻结 Design/Task 的 50 个 schema、12 个路径摘要。新增测试保护旧契约，未知 schema/缺绑定不会被新 DTO 静默接受。
- 本轮新增 49 个单元用例、1 个独立 MySQL 集成用例；未修改旧迁移 DDL、测试/Reference Model、既有 Canvas 源码、实时库/桶或用户账号。进入本轮时大量未提交修改保持原状，不归为本轮工作。

| 命令（WSL Python 为 `/home/aw/.venvs/cda/bin/python`） | 真实结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit -q -p no:cacheprovider --junitxml=scratch/ide-p0-unit.xml` | **1940 passed**，73.61s；修改前基线为 1891 passed | `scratch/ide-p0-unit.xml` |
| `python -m pytest tests/integration/test_ide_migration_preview_mysql.py -q -m storage_docker -p no:cacheprovider --junitxml=scratch/ide-p0-migration-preview.xml` | **1 passed**，15.72s；一次性 MySQL 的仅 SELECT 账号，真实写入被 1142 拒绝；迁移前后预检无写入，半迁移不补标记 | `scratch/ide-p0-migration-preview.xml` |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed**；新增代码两轮风格检查发现的泛型写法/超长行已修正后全量复验 | 本轮终端输出 |
| `npm --prefix web run typecheck` | **PASS** | 本轮终端输出 |
| `npm --prefix web run test -- --reporter=dot` | **47 files / 432 tests passed**，31.66s | 本轮终端输出 |
| `npm --prefix web run build` | **PASS**，829 modules，732ms；Monaco 大 chunk 警告保留，未提高告警阈值 | 本轮终端输出 |
| `python scratch/tools/verify_v2_retirement_phase0_runtime.py` | 独立 MySQL/MinIO/API/Worker/Docker 的真实 FIFO XML **7/0/0**，checksum/manifest/容器关联验证通过，测试容器均清理 | `scratch/v2-retirement-phase0-runtime-bebebe2c1959/verification.json`、`run-manifest.json`、`results.xml` |

真实 Run：`e8eb1e027fa14857a4337e6a8d602ba8`；Revision：`1302618ce8244068b2e8db2b516351b8`；XML checksum：`sha256:f309fa6f1f76a57151ca06478ff00aa6092c992234a0d0867d67e8d9307fb6e2`；Manifest v4 checksum：`sha256:eab8e3728fae311f56029f08a9aaba8cce691592c67608071198fedcdfa447ce`。

边界：该 Run 仍走既有单阶段 profile，Task/Plan 为空，只是 P0 兼容执行基线，**不是新完整绑定闭环**。测试 session 由隔离装配签发，不是 OIDC IdP 验收。未执行本轮浏览器、商业 EDA、live Agent、全套非单元 pytest、生产迁移/恢复或性能 soak。P1 接续双草稿存储与 unified_12/13，需实现逐语句 DDL 重入和真实 MinIO/双 CAS 验收。

首次 WSL 执行被沙箱 `Wsl/Service/E_ACCESSDENIED` 阻止，取得外部执行权限后同一命令成功，不算业务失败。Windows CRLF 使默认 `git diff --check` 报行尾空白；仅以命令级 `-c core.whitespace=cr-at-eol` 复验通过，未改 Git 配置、未批量重写文件换行。

### P1：资产存储、双草稿与 Revision 核心服务（进行中）

状态：**部分实现并通过下列验证，不是 P1 退出门禁通过**。计划文件未修改；P2–P7 未因此完成。所有数据库/对象测试均使用随机生成凭据的一次性 MySQL/MinIO，不读取用户存储环境文件，不迁移实时库，不更改账号。

已实现：
- 追加 `unified_12_asset_metadata`、`unified_13_structure_revision`；旧 11 个迁移内容与 checksum 不变。新表正文只保存 ArtifactRef/摘要；源码和结构分别拥有不可变版本与 CAS head，Revision 附件仍关联既有统一 ledger。
- `table_layout.py` / `reentrant_migrations.py` 以声明式列、索引、外键、表选项核验真实信息架构；同数据库全局锁、独立 autocommit、逐语句 started/verified 检查点处理 DDL 隐式提交。已有错误形状、步骤摘要漂移、缺表拒绝自动接管。此恢复保证针对新声明式迁移，**不代表旧 ALTER 已补齐所有宕机窗口**。
- Source Draft schema4 与 `rtl-structure@1` 分离；保留原始 UTF-8 字节、compile_order、配置与旧 toolchain；布局/折叠/备注改变 document checksum，不改变 semantic checksum。层级、方向、位宽、多驱动、路径、跨 Design 引用与有界验证资产均复验。
- `DraftAssetService` 显式迁移旧草稿、权威对象读取、独立保存/历史读取。先上传/校验对象，再事务 CAS、写版本和审计；迁移期间旧草稿变化会拒绝切换，事务失败仅留下未引用对象。已切换 Design 的旧保存/新提交被 authority 守卫拒绝，未迁移对象保持原行为。
- `DesignSnapshotIdentityV2` 固定源码、结构双摘要、生成器/映射摘要、约束与验证附件摘要；identity1 算法/fixture 保持原样。只有约束摘要而缺正文引用的历史草稿可读，但不能冒充完整新 Revision 提交。
- `AssetRevisionService` / `AssetRevisionStore` 在同事务校验两个草稿 version/checksum、ledger head、附件/文件索引和审计。Commit 幂等绑定 scope/Design/actor/操作/请求：同键重放原 Revision，换正文 409，不同显式键即使内容相同也产生新历史节点；读取与重放均重新验证权威对象。
- Restore preview 不发布新对象；Restore 服务只推进双草稿、不推进 Revision head；恢复后显式 Commit 才创建新节点。旧 identity1 无固定结构时明确 `legacy_absent` 并要求确认清除当前图。未知 schema、数据库 head/版本摘要漂移、远程缺失/损坏均 fail-closed。
- `DraftAssetService.create` 空白/批准模板新建：同事务登记 Design、metadata、双草稿 version 0/head 与审计；父工作区行锁串行化同键并发，幂等回执经 `IdeOperationStore`，重放返回原设计，同 design_key 换幂等键是业务冲突。模板按批准 registry 复制 Golden 原始字节并校验摘要，不改测试、不声称已生成或已验证。幂等键绑定在对象上传之前，缺键/非法键不产生孤立上传。
- `DesignMetadata` / `AssetDesignCreate` / `AssetDesignPatch` / `AssetDesignView` 有界产品属性；Design ETag 覆盖共享 Design 行与 metadata 版本，旧入口改名/改状态/推进 head 也会失效。`patch_design` CAS 编辑名称/描述/分类/标签/状态，归档后除显式恢复 active 外拒写；`adopt_legacy` 保留用户已填 metadata 并推进版本。HTTP 侧 `POST W/designs`、`GET/PATCH D` 已接入统一 IDE 协商路由（真会话/RBAC/CSRF/强 ETag/If-Match/幂等键）。
- `DraftAssetService.migrate_legacy_batch` 分批迁移 workspace 内 legacy 草稿（§4.5 回填）：按 (updated_at, design_id) 排序逐 Design 复用 adopt_legacy 原子切换；归档与已切换 authority 不选中；并发已完成的记 skipped，其余领域异常逐条记录 design_id 与原因，remaining 反映真实未迁移数；批次大小限 1..500，可重入直到 remaining 稳定后人工处理 failed 项。暂为服务级能力，管理端点未开放。
- ZIP 导入预检与确认应用（§5.2）：`AssetImportService` + `POST D/imports`、`GET D/imports/{id}`、`POST D/imports/{id}/apply` 三路由（统一 IDE 协商、真会话/RBAC/CSRF/强 ETag/幂等键，原始正文流式限额）。预检按安全链解析归档（拒绝 Zip Slip、symlink/设备文件、加密成员、BZIP2、路径大小写碰撞、非 UTF-8 与超额：40MiB 归档/512 条目/32MiB 累计/单文件 1MiB/32 文件），内容寻址上传归档对象（kind ARCHIVE）并登记 `unified_13b_import_sessions`（稳定投影+摘要，FK design_id 显式前缀索引）；conflicts/warnings 按当前草稿动态计算不入库、不参与摘要。应用时重解析归档并复验预检摘要，再按内容寻址上传源码合并草稿（双 CAS 保存）；overwrite 需显式，生成映射文件不可被导入覆盖，大小写不同冲突按归档路径替换；幂等回执独立事务登记，同键重放原结果，同键换请求 409。apply 的 If-Match 绑定请求体声明的期望草稿版本（`source: DraftPrecondition`），与 commit/restore 同构：真实 DB CAS 与幂等回放都在领域服务内完成，草稿推进后的同键重试仍读回原回执。

最新验证（WSL Python `/home/aw/.venvs/cda/bin/python`，离线依赖；无 EDA 结果冒充）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit -q -p no:cacheprovider --junitxml=scratch/ide-p1-unit.xml` | **1975 passed**，68.26s；包含旧 1940 项与新增 35 项 | `scratch/ide-p1-unit.xml` |
| `python -m pytest tests/integration/test_draft_assets_mysql.py tests/integration/test_asset_migrations_mysql.py tests/integration/test_ide_migration_preview_mysql.py -q -m storage_docker -p no:cacheprovider --junitxml=scratch/ide-p1-storage.xml` | **25 passed**，117.57s；20 项双草稿/Revision、4 项迁移恢复、1 项只读预检 | `scratch/ide-p1-storage.xml` |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed** | 本轮终端输出 |
| `git -c core.whitespace=cr-at-eol diff --check -- app/design app/persistence app/models tests/support/unified_mysql.py tests/unit/test_draft_assets.py tests/unit/test_asset_revision_identity.py tests/integration/test_asset_migrations_mysql.py tests/integration/test_draft_assets_mysql.py COMPAT.md PROGRESS.md` | **PASS**；保留已有 LF/CRLF 提示，不改 Git 配置；未跟踪新文件由 Ruff/pytest 实际加载验证 | 本轮终端输出 |

新建设计与 metadata（2026-12-03 会话）追加验证：

| 命令 | 结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit -q -p no:cacheprovider --junitxml=scratch/ide-p1-unit-after-create.xml` | **2013 passed**，82.86s；含新建/metadata 契约 9 项 | `scratch/ide-p1-unit-after-create.xml` |
| `python -m pytest tests/integration/test_draft_assets_mysql.py -q -m storage_docker -p no:cacheprovider` | **28 passed**，45.04s；新增 4 项：原子新建/幂等重放/design_key 冲突/缺工作区、批准模板字节复制、metadata CAS/归档恢复/共享字段失效、adopt 保留旧 metadata 与 checksum 损坏拒绝 | 本轮终端输出 |
| `python -m pytest tests/integration/test_ide_design_api_mysql.py -q -m storage_docker -p no:cacheprovider` | **15 passed**，75.34s；新增 2 项：HTTP 新建（空白/模板/缺幂等键 422/重放 200/冲突 409/ETag 一致/黄金文件原文）与 Design PATCH（428/422/412/归档 409/恢复 active/viewer 403/未知设计 404） | 本轮终端输出 |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed**（修正路由 2 处超长行、测试 try/except-pass 与 1 处超长行后复验） | 本轮终端输出 |
| `git -c core.whitespace=cr-at-eol diff --check -- app/design app/api/v3/ide_designs.py tests/integration/test_ide_design_api_mysql.py tests/integration/test_draft_assets_mysql.py tests/unit/test_asset_design_metadata.py` | **PASS** | 本轮终端输出 |
| `python -m pytest tests/integration/test_draft_assets_mysql.py -q -m storage_docker -p no:cacheprovider`（批量迁移追加后复跑） | **29 passed**，48.52s；追加 1 项：健康迁移/损坏 checksum fail-closed 逐条记录/归档与已迁移不选中/重入 remaining 真实/limit=1 与越界拒绝 | 本轮终端输出 |
| `python -m pytest tests/unit -q ... --junitxml=scratch/ide-p1-unit-after-batch.xml` | **2013 passed**，75.29s（服务层追加批量迁移后全量复验） | `scratch/ide-p1-unit-after-batch.xml` |

ZIP 导入（2026-12-04 会话）追加验证：

| 命令 | 结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit/test_asset_import.py -q` | **18 passed**，8.11s；解析安全链 8 种危险路径参数化、symlink/加密位（手改 header flag）、UTF-8 与限额、合并决策（冲突/overwrite/生成映射保护/casefold 替换需显式 entry/blank 多源需 entry/未知 entry 拒绝）、回执损坏拒绝 | 本轮终端输出 |
| `python -m pytest tests/integration/test_draft_assets_mysql.py -q -m storage_docker -p no:cacheprovider` | **32 passed**，48.57s；新增 3 项：预检/应用/同键重放/过期 CAS 412、冲突 409 与 overwrite（生成映射保护/legacy 409/归档 409）、远程篡改 checksum 拒绝与预检投影篡改拒绝 | 本轮终端输出 |
| `python -m pytest tests/integration/test_ide_design_api_mysql.py tests/integration/test_draft_assets_mysql.py tests/integration/test_asset_migrations_mysql.py -q -m storage_docker -p no:cacheprovider` | **53 passed**，243.44s；新增 2 项 HTTP 导入：预检 201/GET 一致/空正文 422/缺 If-Match 428/缺幂等键 422/成功应用/幂等重放/服务层过期 CAS 412/冲突 409 加 overwrite、legacy authority 409 与 Zip Slip/非 ZIP/错误入口 422；13b 迁移重入包含在内 | 本轮终端输出 |
| `python -m pytest tests/unit -q -p no:cacheprovider` | 初轮 **2030 passed / 1 failed**：`ArtifactKind` legacy OpenAPI 基线漂移（见下）。护栏脚本证实 schema 漂移仅此一项、path 零漂移后显式刷新 fixture，复验 **2031 passed**，72.97s | `scratch/refresh_ide_baseline.py`、本轮终端输出 |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed** | 本轮终端输出 |
| `git -c core.whitespace=cr-at-eol diff --check` | 仅 `BLOCKERS.md:694` EOF 空行（分支既有）；本轮触碰文件（ide_designs.py、ide_design_schemas.py、asset_import.py、asset_schema.py、两个集成测试文件、单测与 fixture）均不在告警清单 | 本轮终端输出 |

生成映射闭环（2026-12-04 会话，继同日 ZIP 导入）：结构图 → RTL 候选预览/确认应用（计划 §P1）：`AssetGenerationService` + `POST D/structure/validate`、`POST D/generate`、`GET D/generations/{id}`、`POST D/generation-applications` 四路由。转换层拒绝 External Block/层级/inout/位宽与端口超限；预览调真实注入 LLM（生产 build_llm(env)，未配置 fail-closed），候选正文与逐文件生成映射（kind GENERATION_MAP）内容寻址上传，会话投影摘要入库；应用走源码+结构双 CAS、会话一致性复验（预览摘要/语义摘要/候选重读校验）、divergence 检测（人工修改生成文件需显式 overwrite 并报告 divergent）；幂等回执：预览同键同请求读回同一会话（HTTP 200）、应用同键读回原回执，换声明即换请求 409。

| 命令 | 结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit/test_asset_generation.py -q` | **9 passed**，2.95s（初轮 2 failed 见失败留痕）；转换拒绝边界（外部块/合法层级文档/inout/1024 位宽/空端口/空画布）、合并决策（新增候选/冲突需 overwrite/divergence 报告/blank 自动入口/多源需 entry/未知 entry）、冲突与警告投影、回执损坏拒绝 | 本轮终端输出 |
| `python -m pytest tests/integration/test_draft_assets_mysql.py::test_generation_preview_apply_replay_and_stale_cas -q -m storage_docker -p no:cacheprovider` | **1 passed**，22.40s；结构草稿写入 → 预览（requirement 路径/同键重放同会话）→ 应用（binding 摘要与语义一致/幂等重放同键同请求读回/换声明 409）→ 新预览后旧源码声明 412、旧结构声明 412 → 不 overwrite 冲突 409 重试仍 409 → legacy authority 409 | 本轮终端输出 |
| `python -m pytest tests/integration/test_ide_design_api_mysql.py::test_http_generation_validate_preview_apply_and_idempotent_replay -q -m storage_docker -p no:cacheprovider` | **1 passed**，28.19s；HTTP 新建空白设计 → validate 空画布诊断 → 写入结构草稿 → lint 零 issue → 预览 201/缺幂等键 422/同键重放 200 同 ETag/GET 一致 → 应用缺 If-Match 428/成功/同键重放 200/过期声明 412 → 二次生成不 overwrite 409 | 本轮终端输出 |
| `python -m pytest tests/integration/test_ide_design_api_mysql.py tests/integration/test_draft_assets_mysql.py tests/integration/test_asset_migrations_mysql.py -q -m storage_docker -p no:cacheprovider` | **55 passed**，248.43s；13c GENERATION_SESSIONS 迁移重入包含在内 | 本轮终端输出 |
| `python -m pytest tests/unit -q -p no:cacheprovider` | 初轮 **2039 passed / 1 failed**（`ArtifactKind` 基线漂移，见失败留痕）；护栏确认仅 GENERATION_MAP 一项、path 零漂移后显式刷新 fixture，复验 **2040 passed**，77.29s | `scratch/refresh_ide_baseline.py`、本轮终端输出 |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed** | 本轮终端输出 |
| `git -c core.whitespace=cr-at-eol diff --check` | 仅 `BLOCKERS.md:694` EOF 空行（分支既有）；本轮触碰文件（asset_generation.py、ide_designs.py、ide_design_schemas.py、asset_schema.py、两个集成测试文件、单测、fixture）均不在告警清单 | 本轮终端输出 |

真实集成覆盖：每条新 DDL 后/完成 marker 后故障重入、全局锁与形状漂移拒绝；空缓存重建服务后 MinIO reload；同版本并发写只有一个赢家；Commit 上传之后任一草稿变化都拒绝；同幂等键并发提交只生成一个 Revision；迁移/保存/提交/恢复审计故障回滚；对象 IO 不进入业务事务；跨 scope/base Revision 拒绝；旧提交/恢复入口保护；旧无图恢复确认；恢复后再 Commit；未知 schema、正式引用损坏与缓存不降级。

失败留痕：初轮迁移测试 **3 passed / 1 failed**，新增断言误用了异常 `.details`，已改为项目实际 `.context`；下一轮组合 **4 passed / 1 基础设施失败**，一次性 MySQL 未在原 60 秒门禁内就绪。后续原门禁、原断言下先复验 **12 passed**，扩展 Revision 后 **15 passed**，最终上述 **25 passed**，未延长超时或跳过失败。新增代码的 Ruff 超长行/条件写法已修正；未更改 RTL/Reference Model/旧 hash 断言。中途 1940/1975 项通过记录不替代此处最新完整结果。

新建/metadata 集成初轮 **13 passed / 2 failed**，均为测试脚本自身错误：黄金文件比较误用 `read_text`（universal newline 丢失 CRLF，改为原始字节解码）；legacy 视图断言写在 adopt 之后（移到独立会话的 adopt 之前）。实现代码未为通过测试而更改，修正后同一文件 **15 passed**。另将 `create` 的幂等键绑定提前到对象上传之前，缺键 422 不再产生孤立上传。批量迁移测试初轮 2 次失败：工厂 `_record` 的固定 design_key 在同 scope 冲突（改用唯一 design_key），`DesignRecord` 是 dataclass 误用 `model_copy`（改用 `replace`）；实现代码未变。

ZIP 导入初轮：一次性容器 setup 两次 `docker run` 失败——Docker Desktop 未运行（`dockerDesktopLinuxEngine` 管道不存在）；手动启动 Docker Desktop 并等待引擎就绪（29.9.3）后原命令重跑通过，非代码或断言问题。单测加密位用例初版失败：stdlib zipfile 写入会重置 flag_bits，改为手工改写 local/central header 的 general purpose flag。表 `unified_13b_import_sessions` 定义初版 ValueError：FK design_id 非复合 PK 前缀，补显式前缀索引。集成断言 3 处修正：compile_order 基于错误的 3 文件假设、entry_suggestion 双源应为 None、tamper 用例初版只改本地缓存被 path_of 回源 MinIO 抵消（改为覆盖远程对象并断言 checksum 拒绝——正是权威回源防篡改的验证路径）；实现代码未为通过测试而更改。`entry_suggestion` HTTP 断言写反（归档为单 source+header，建议应为该 source 而非 None），修正测试断言。`ArtifactKind` 新增 `ARCHIVE` 枚举成员（本分支为导入归档工件所需，仅组件枚举新增成员，无任何路径/载荷变化），按基线测试设计显式刷新 `tests/fixtures/ide_legacy_openapi.json` 的该 schema 摘要，护栏脚本固定“除 ArtifactKind 外零漂移”约束。apply 路由初版用 `current()` 以实时 DB 状态校验 If-Match，使幂等重放在 HTTP 层不可达（重试必 412）；按 restore 既有模式改为请求体声明前置条件 + 领域服务先回放后 CAS，服务层签名与既有存储集成测试不变。

生成映射初轮：单测 2 failed——结构拒绝边界三个子 case（层级/1024 位宽/空端口）的文档构造被 StructureDocument 自身校验先拒绝（跨层连线需 scope_id==子块 parent_id；改端口破坏连线一致性），改为构造合法层级文档（连线两端同为父块子块）与脱离连线的块变体触达服务层检查，实现未改；merge 用例暴露**服务层真实缺陷**——`applied.pop(file.path)` 构建 merged 时消耗被替换路径，随后的旧 binding 过滤用已被掏空的 dict，同名替换后“生成映射的文件路径重复”，修复为 pop 前固化 casefold 路径集合过滤（探针定位 merge1 成功/merge2 失败）。存储集成初轮 3 failed：`_upload_candidate` 误把 DiagramGenerateView 级字段当 CandidateFile 属性（改为签名接收 view）；幂等重放断言误用推进后的声明同键调用（幂等语义正确返回“幂等键已用于不同请求”409，改为原始声明重放并补 409 断言）；第二个预览 requirement 6 字符低于 8 字符下限被模型校验拒绝（加长文本）。HTTP 集成初轮 2 failed：空画布断言失败（adopt 迁入 legacy canvas 使画布非空，改为 HTTP 新建空白设计走真实空画布路径）；generate 同键重放返回 201（lookup 实际命中，路由静态 status_code=201，GenerationSession 加 replayed 标记、重放时降为 200 与 create 契约一致）。`ArtifactKind` 新增 `GENERATION_MAP` 枚举成员（仅组件枚举新增成员，无路径/载荷变化），护栏确认后显式刷新 legacy OpenAPI fixture。

P1 收尾三项（2026-12-04 会话，继生成映射闭环）：Project 级 metadata 与活动、identity2 在旧消费者中的显式适配、批量迁移管理端点。

* **Project metadata/活动**：`ProjectMetadata/Patch/View/ActivityItem` 模型 + `AssetProjectStore`（`platform_project_metadata`，unified_12 既有表首次接入）；metadata 只存产品属性，活动真相是同事务写入的 `platform_audit` 行（scope_level='project'），查询只读审计不建第二份账；counts 为 `platform_designs`/`platform_workspaces` 实时投影。IDE 路由 `GET/PATCH /api/v3/projects/{tenant}/{project}` + `/activities`，`Action.EDIT_PROJECT`（PROJECT_ADMIN）+ 审计集合 + If-Match ETag（版本+checksum CAS）。
* **identity2 显式适配**：`DesignService.verify_revision_record` 读 manifest 后显式分派——schema 2 拒绝并指认 `AssetRevisionService.read`，未知 schema 拒绝，identity1 不受影响（旧链不再落入模糊的哈希重算失败）；`DesignIndexService` 新增 `revisions` 注入点，rebuild 按 manifest schema 走分派读取（identity2 走双草稿权威校验后投影 `index_rows`），生产装配在统一模式注入 `AssetRevisionService`。
* **批量迁移管理端点**：`POST .../designs/migrate-legacy`（`Action.MANAGE_ASSETS`，Idempotency-Key 必填，limit ≤50 保证回执有界）；回执走 `IdeOperationStore`（同键同请求读回原批次，`replayed` 标记）；新增 `insert_once`（独立事务 + 仅吞 1062 主键冲突，同键并发先到者为准，迁移本身可重入）。

| 命令 | 结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit/test_asset_revision_identity.py -q` | **17 passed**，3.13s；新增 legacy verify 的 schema 分派（identity2 显式拒绝/未知 schema 拒绝/identity1 落到文件校验不误伤） | 本轮终端输出 |
| `python -m pytest tests/integration/test_draft_assets_mysql.py::test_project_metadata_activities_and_identity2_index_rebuild -q -m storage_docker -p no:cacheprovider` | **1 passed**，22.90s；Project metadata CAS 推进/过期 412/审计即活动流/真实 counts、identity2 legacy 链显式拒绝、rebuild 分派读取后删索引行能整版修复且重跑干净 | 本轮终端输出 |
| `python -m pytest tests/integration/test_ide_design_api_mysql.py::test_http_project_metadata_and_batch_migration -q -m storage_docker -p no:cacheprovider` | **1 passed**，22.44s；Project GET/ETag 稳定/PATCH 缺 If-Match 428/成功/activities、迁移缺幂等键 422/唯一 legacy 设计迁移/同键重放 replayed=true/非管理主体 403 | 本轮终端输出 |
| `python -m pytest tests/integration/test_ide_design_api_mysql.py tests/integration/test_draft_assets_mysql.py tests/integration/test_asset_migrations_mysql.py -q -m storage_docker -p no:cacheprovider` | **57 passed**，200.48s；13c 迁移重入包含在内 | 本轮终端输出 |
| `python -m pytest tests/unit -q -p no:cacheprovider` | **2041 passed**，70.35s（legacy OpenAPI 基线零漂移，未刷新 fixture） | 本轮终端输出 |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | 初轮 1 处 `Header` 未用 import，移除后 **All checks passed** | 本轮终端输出 |
| `git -c core.whitespace=cr-at-eol diff --check` | 仅 `BLOCKERS.md:694` EOF 空行（分支既有）；本轮触碰文件（asset_project.py、ide_projects.py、ide_designs.py、ide_design_schemas.py、service.py、file_index.py、design_index.py、ide_operations.py、app.py、三个测试文件）均不在告警清单 | 本轮终端输出 |

P1 收尾初轮集成 2 failed：单测进程内先断言 Project 计数再建数据（view 在 create 之前，改为 identity2 段先建设计/工作区再断言真实 counts）；`PROJECT_ADMIN` 不能绑 workspace 级作用域（client_for 对该角色补 project 级绑定 + workspace 级 DEVELOPER 保底），403 用例改用无管理员绑定的新主体且先设工作区 SHARED 可见性（private 工作区对非成员是 404）。rebuild 报告断言初版误读 `consistent` 语义（=本次巡检未发现 dirty，修复后仍为 False），改为断言 `rebuilt_revisions==1` + 重跑干净。实现代码未为通过测试而更改。

P1 已全部完成：Project 级 metadata 与活动（审计即活动流）、identity2 在旧文件索引/legacy 读取链中的显式适配（执行链此前已统一 ledger 感知）、批量迁移管理端点（服务级 + HTTP 幂等回执）。Design 域新 API 已接入统一 IDE 路由并有真会话集成测试，但前端产品页面（七页面工作区、Design 列表/模板入口）尚未接入，属于 P2 范围，不能宣称用户产品路径已可用。未执行本轮浏览器、商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

### P2：七页面设计工作区（进行中）

状态：**Project 产品信息页、Design 列表页、空白/模板/ZIP 导入三入口，以及统一 IDE 路由接线已实现并通过下列门禁；结构画布已完成「草稿链路 + fail-closed 策略」与工作台外壳（左右面板可折叠、分隔条调宽、全屏、布局偏好持久化），见下方《结构画布》小节；七个 Design 一级页面（Overview / Canvas / Files / Revisions / Tasks / Runs / Reports）已共用同一 `DesignShell` 布局并全部有测试，见下方《七页面 Layout》小节；Revision 文件对比已接本地 Monaco DiffEditor，见下方《Revision 并排 Diff》小节；未保存改动的离开确认已在 Files 与结构画布上接线，见下方《dirty 守卫》小节；上述六项（模板建 Design、两次 Revision 提交、ZIP 导入、服务端 diff、Monaco 并排 Diff 挂载、结构画布与 dirty 守卫）已在真实统一实例 + 真实浏览器会话上跑过一轮集成取证，并修出一个 Reload 不重新播种的真缺陷，见下方《P2 集成证据》小节**；以上均不代表 P2 退出门禁通过：当时列出的四个余项里，`UD/tasks/:taskId/workflow` 与 `UD/tasks/:taskId/verify` 已在 P3 建出（见下方《P3》小节），而 legacy 四页签仍在草稿编辑器里、Runs/Reports 只按浏览器窗口收窄、并排 Diff 的像素级外观未经浏览器截图确认，这三条仍未解决；P4–P7 未实施。计划文件未修改。前端门禁在 Windows 侧 `web/` 执行，后端门禁在 WSL 执行；所有数据库测试仍使用一次性 MySQL/MinIO，不读取用户存储环境文件、不迁移实时库。

已实现：

- 游标密钥：新增 `CDA_IDE_CURSOR_KEY`（≥32 字节 base64 或 64 hex），未配置时列表端点 fail-closed 返回 500 `CONFIGURATION_ERROR`，不复用 `CDA_SECRET_KEY`，不签发未签名游标。游标 HMAC-SHA256 签名并绑定 scope/主体/过滤/排序，按 `(created_at, design_id)` 或 `(head_seq, design_id)` 稳定 keyset；`limit` 默认 50、上限 200；回执 `{items, next_cursor, has_more, count}`。
- 契约：`GET W/designs`（q/status/category/tag/sort/limit/cursor）与 workspace 级 `GET W/design-templates`（避开 legacy `/designs/{design_id}` 抢占）；模板目录只投影批准 registry 与固定规格，不暴露仓库路径。
- 存储/服务层：`DraftAssetStore.list_designs` + `DraftAssetService.list_designs` / `approved_templates`；设计视图 JOIN `platform_unified_design_heads` 取权威 head，`head_seq` 不再从 legacy 侧推断。
- 两处后端修复：① `COUNT(*)` 与 keyset 条件分离（原先复用含游标锚点的 where，翻页时 count 逐页缩小）；② head 权威 JOIN 修正。
- 前端：`api/ideDesigns.ts`（IDE v1 业务模块，Accept 固定 `application/vnd.chipdesign.ide.v1+json`，会话/CSRF/401/错误体与 legacy 同源）、`api/enterprise.ts` 的 `ide(space)` 命名空间（调用方显式 Accept 优先）、`hooks/useOperationKey.ts`、`components/design/ZipImportPanel.tsx`、`pages/DesignsPage.tsx`、`pages/DesignOverviewPage.tsx`，以及 `WorkspaceFlow` 的 `designs` 与 `designs/:designId/overview` 路由。
- Revision 历史端点：新增 `GET D/revisions`（`limit` 1..200 + 签名游标，按 `seq` 降序稳定 keyset，回执 `{items, next_cursor, has_more, count}`，`count` 恒等于 `count_revisions`）。新增 `AssetRevisionStore.list_revisions_page`：与 `get_revision` 同口径、**不过滤** `operation_kind` —— `DesignStore.list_revisions` 在 ledger 下会套用 `_ordinary_revisions`（仅 `operation_kind='commit'`），把 restore-commit 产生的 Revision 从历史里抹掉，而单读能读到它们；列表与单读口径不一致会让 head 可能不在历史里。`IdeRevisionSummaryView` 只投影账本行，不读 manifest、不返回文件字节。
- Project 产品信息：`api/ideProjects.ts`、`components/ProductSessionContext.ts`、`pages/ProjectDetailPage.tsx`（真实计数、可访问工作区、Recent Designs、Needs Attention、Recent Results、活动流、metadata 编辑带 If-Match）与 `App.tsx` 的 `/projects/:tenant/:project` 路由。
- Revisions 页：`pages/DesignRevisionsPage.tsx` + `WorkspaceFlow` 的 `designs/:designId/revisions` 路由；`api/ideDesigns.ts` 新增 `revisions` / `revisionDiff` / `restorePreview` / `restore` 与 11 个 DTO，`post<T>()` 专用于无请求体的写操作（预检仍是 POST + CSRF，不降级为 GET）。恢复严格用 `restore-preview` 返回的 ETag 作 `If-Match`，body 用同一份 `current` 双草稿 version/checksum（客户端无法自算 `restore_etag`）；`requires_legacy_absent_confirmation` 时必须额外勾选才可提交；恢复只替换草稿，不创建 Revision。Overview 不再声称「无 revision 列表端点」，改为指向 Revisions 页的真实链接。
- Files 页：`pages/DesignFilesPage.tsx` + `WorkspaceFlow` 的 `designs/:designId/files` 路由；文件树（`components/design/FileTree.tsx`）+ `components/design/RtlEditor.tsx`（浏览器走 Monaco，测试/加载失败降级为纯文本编辑，CAS 语义不变）。写入前置条件分两类：**已有文件**（保存/重命名/删除）用文件级 ETag；**新建文件**与**整草稿回写**（入口文件、编译顺序）用整草稿 ETag —— 新文件尚不存在，拿不到文件级 ETag；整草稿回写必须原样回传刚读到的完整清单（含 `artifact`），只改 `entry_file` / `compile_order`。逻辑路径按段 `encodeURIComponent`（斜杠保持为分隔符）。入口文件不能直接删除（需先将另一文件设为入口，否则服务端 422），页面明示并禁用删除按钮；删除必须显式勾选确认。Revision 模式（`revision_id` 查询）下所有写入口禁用，文件内容来自 `GET D/files/{path}?revision_id=`，并提供 `GET D/exports?revision_id=` 导出。Overview 的 Files 区块新增指向 Files 页的真实链接（汇总表是只读的）。
- 结构画布（IDE v1 structure draft）：新增 `pages/DesignCanvasPage.tsx` 与 `lib/blockdiagram/structure.ts`；`WorkspaceFlow` 的 `CanvasRoute` 拆为 `CanvasRoute`（仍负责 `rememberDesign` 与 `?task=/?plan=` 透传）+ `DesignCanvasEntry`（按 `draft_authority` 分发编辑器）。`api/ideDesigns.ts` 新增 5 个方法：`saveStructureDraft`（PUT `D/structure/draft`，body 是**原始** `rtl-structure@1` 文档而非视图包装）、`validateStructure`（POST `D/structure/validate`，无请求体）、`generate`（POST `D/generate` + `Idempotency-Key`，键随同一段需求文本复用）、`generation`（GET `D/generations/{id}` 重读预览）、`applyGeneration`（POST `D/generation-applications`，If-Match 绑定刚读到的**源码**草稿 ETag，与请求体声明的 version/checksum 同源）。转换器 `readStructure` 严格解析不可信草稿，`structureProblems` 按与服务端同口径的规则做保存前预检（跨层级、位宽不匹配、方向反转、多驱动、悬空端点、同层重名、成环、`io` 缺方向、非法标识符、order 漏项、侧表 `external_source`、configuration ≤64 键 / ≤8 KiB），`docToStructure` 将服务端 `configuration` 侧表原样往返。
- 结构画布工作台外壳：新增 `hooks/useCanvasShell.ts`（左右面板折叠 + 右栏宽度 clamp 到 240..640、默认 320、步长 24；布局偏好存 `cda.canvas.shell`，首次挂载只读不写盘，写失败置 `remembered=false` 由页面显式报警；坏存储整体忽略而非部分采纳）与 `useFullscreenWorkspace`（状态只认 `document.fullscreenElement`，不认「我调用过 API」；浏览器不暴露 Fullscreen API 时返回说明文案而非假装成功）；`DesignCanvasPage` 的三栏容器改为 `canvas-shell`（网格变量驱动，折叠即 44px，不依赖 `:has()`，与既有 `.ws-main` 同思路但自己持类名），竖直分隔条 `role="separator"` 带 `aria-valuenow/min/max`，支持键盘 ±24 / Home / End、指针拖动、双击复位；工具栏增加全屏与 `Reset panel layout`（仅在偏离默认宽度时可用）。
- 七页面 Layout：新增 `components/design/DesignShell.tsx`（`DESIGN_PAGES` 七条 + `designPageHref`；导航是真实 `<Link>` 而非 tablist，故用 `aria-current="page"`；只有路由已存在且能读到真实数据才允许进入 `DESIGN_PAGES`）；`WorkspaceFlow` 新增 `designs/:designId/tasks`、`designs/:designId/tasks/:taskId`、`designs/:designId/runs`、`designs/:designId/reports` 四条路由；新增 `pages/DesignTasksPage.tsx`（列表 + 详情，详情页直接复用 `VerificationTaskPanel` 里 `export` 出来的 `TaskDetail`，不复制计划/ CAS 行为）、`pages/DesignRunsPage.tsx`（`DesignRunsPage` / `DesignReportsPage`，复用 `RunTable` / `ReportsList`）；Overview / Canvas / Files / Revisions 四页改为套 `DesignShell` 并删掉各自的 breadcrumb+header；`ReportView` 与 `VerifyPanel` 的验证上下文深链改指 `UD/tasks/:taskId?plan=`。
- Revision 并排 Diff：新增 `components/CodeDiff.tsx`（本地 Monaco 装配的 `createDiffEditor`，只读、`renderSideBySide`、`automaticLayout`、**`ignoreTrimWhitespace: false`**（RTL 里的缩进与行尾空格变化是有意义的改动，不能沿用 Monaco 默认值），两个 `createModel` 产物在卸载时显式 dispose，主题跟随根节点）与 `components/design/RevisionFileDiff.tsx`（按 diff 响应里的 `before`/`after` revision 各读一次 `GET D/files/{path}?revision_id=`；`omitted_reason === "binary"` 时不提供文本对比且零请求；`added`/`removed` 只读存在的一侧；`text_changed: false` 说明只是元数据变化）；`DesignRevisionsPage` 的文件变更项接上该组件，并把服务端 hunks 从裸 `<pre>` 改为 `HunkLines` 着色（`+`/`-`/`@@` 行前缀 → `diff-add`/`diff-remove`/`diff-hunk`，正文不改写）；`styles.css` 新增 `.monaco-diff-host` / `.revision-file-sides` 等 8 条规则。
- dirty 守卫（未保存改动的离开确认）：新增 `hooks/useUnsavedGuard.ts` 与 `components/UnsavedChangesDialog.tsx`。实测 `react-router-dom@7.18.6` 的 `useBlocker` 在声明式路由下直接抛 `useBlocker must be used within a data router.`（本应用是 `<BrowserRouter>` + 嵌套 `<Routes>`），因此守卫改在 **document 的捕获阶段拦 `<a>` 点击**：只拦同源、普通左键、非 `target` / `download`、且 pathname 与当前路由不同的链接，`preventDefault()` + `stopPropagation()` 后把目标地址交给确认条，用户选「Discard and continue」才真正 `navigate()`；关页与刷新走 `beforeunload`。`DesignFilesPage` 用它包住三类会抹掉编辑框正文的动作（离开本页、FileTree 换文件、Browse 切 Revision），`DesignCanvasPage` 的结构画布用它包住离开本页（画布不写本地草稿存储，离开即丢全部本地编辑与撤销栈）。`styles.css` 另加 4 条 `.unsaved-guard*` 规则（未复用无样式的 `button-danger`）。

边界（不得当作已完成能力）：

- 列表排序只支持 `created_at:*` 与 `head_seq:*`，不支持 `updated_at`（受 `CursorPosition` 契约限制）。
- `category` / `tag` 过滤参数服务端已支持，DesignsPage 未在 UI 暴露（只暴露 q / status / sort）。
- Revision 列表不读 manifest：不返回 `identity_schema` 与结构 presence，二者只能由 `GET D/revisions/{id}` 判定；`manifest_identity_required` 是账本行原样投影。
- `limit == 200`（`REVISION_LIST_LIMIT`）时无法多取一条探测下一页，`has_more` 退化为「满页即可能还有下一页」，可能多一次空页。
- Overview 仍只显示 head Revision；完整历史在 Revisions 页。
- 画布按 `draft_authority` 分发：`assets` → `DesignCanvasPage`（IDE v1 结构草稿），其余 → legacy `DesignCanvas`。两套草稿共用同一设计 URL、靠 Accept 头分流，所以分发要额外读一次 IDE 契约；authority 读失败时显示错误，**不猜**一个编辑器上去。`UD/canvas` 因此每次多一次设计详情读。
- 结构画布表达不了的构造（`external` kind、pinned `external_source`、顶层 `inout`、`inout` 端口）整体只读并逐条列出原因，**不发出任何写请求**；不做「忽略该块后继续编辑」这种部分降级。
- 读不回 `rtl-structure@1` 的草稿直接报错，不退化成空画布 —— 否则一次 Save 就会把看不到的内容抹掉。
- 生成面板读写的是**已保存**的结构版本，画布未保存的改动不参与 validate / generate；apply 前重新读源码草稿，版本已动则拒绝并停手。
- `canvasAdvice`、AiAssistant、运行步骤属 legacy Canvas 端点，未接入结构画布；结构画布的生成入口只有 `POST D/generate` + 预览 + apply 这一条。
- 画布 clamp（width ≤1024、note ≤200）与服务端标识符/总量规则不完全同源，因此保存前跑 `structureProblems` 预检并禁用 Save，而不是靠 412/422 兜底。
- 外壳的调宽只在 jsdom 下验证了**键盘**路径：`PointerEvent` 不存在，指针拖动分支（`onPointerDown` / `window` 上的 `pointermove`/`pointerup`）未被任何用例执行，双击复位同样只测了触发回调；`:fullscreen` 的真实视觉效果与 `Escape` 退出未经浏览器验证，用例只断言了「状态来源是 `document.fullscreenElement`」与「无 API 时不谎报」。
- `components/blockdiagram/ProjectExplorer.tsx`、`RightRail.tsx`、`CanvasToolbar.tsx`、`WorkspaceDock.tsx`、`WorkspaceTopBar.tsx`（共 ~1494 行）**当前无任何 import、无任何测试**，是早期 RTL Canvas v3 阶段留下的孤儿组件；结构画布用的是自写的 `CanvasExplorer` / `RailSplitter`，不是这几个。本轮决定**不删除也不接线**（保留历史、不拿它当作已完成的可折叠面板），去留归 P4 验证画布一并处理；若届时确认不用，删除时必须先说明为何不违反「旧测试去向」条（这五个组件本就 0 条测试）。
- ZIP 导入前端流程：建空设计 → `POST D/imports` 预检 → 用户确认（冲突需显式 overwrite）→ apply（重新读草稿取 version/checksum/ETag 作 If-Match，加 Idempotency-Key）。
- Files 页只做文件与整草稿层面的操作：**不**做单文件级 `compile_order` 局部补丁（服务端只有整草稿 `PUT D/draft`），也**不**展示未接线的能力（无单文件 diff、无文件级历史、无重命名冲突预检）；412/409 统一提示「草稿已被他人改动，刷新后重试」。
- Files 页的 Revision 浏览只读，且不提供 Revision 文件的写入入口（服务端同样拒绝）；Revision 列表（Files 页下拉）只取前 20 条，更早的 Revision 需去 Revisions 页翻页。
- 七页面 Layout **没有拆掉 legacy 四页签**：`DraftEditor`（非 `assets` authority）仍走 `DesignWorkspace` 的 Design / Revisions / Verification / Runs 四个 tab。曾尝试在 `CanvasRoute` 把 `?tab=verification|revisions|runs` redirect 到新页，**已回退**：legacy `RevisionHistory` 走 `/restore-commit`，与新 Revisions 页的 `restore-preview` 不是同一条链路，在 legacy 画布退役前强行 redirect 会让「确认式恢复」在 UI 里无路可走（当时直接打中 5 个用例）。现在只保证**新建的深链**走合法页面。
- `UD/runs` 与 `UD/reports` 的按设计收窄发生在浏览器：`GET W/runs` 只有 `limit`（上限 100）、没有 design 过滤参数（`app/api/v3/unified_runs.py:134`），所以页面只能声明「只覆盖最近 ≤100 条里的本设计 Run」；服务端查询属 P6。空表措辞已限定为「在已加载窗口内」，不作为「从未跑过」的证据。
- 计划里的 `UD/tasks/:taskId/workflow` 与 `UD/tasks/:taskId/verify` 在 P2 轮未建，**已在 P3 建出**（两条路由 + 验证画布页 + Verify 预检页）；任务详情页的「New run from this task」仍指向 legacy `UD/designs/:id/run?task=&plan=`（那是已有真实提交与资源审批逻辑的唯一入口），本轮不在新页复制一份提交页。
- `DesignShell` 只包 `DesignCanvasPage`（结构画布）分支；legacy `DraftEditor` 仍用 `DesignWorkspace` 自带的 header，所以同一 `UD/canvas` URL 在两种 authority 下的面包屑不同。
- 并排 Diff 的**差异计算与组件挂载已经真实浏览器验证**（见《P2 集成证据》：两个真实 Revision 的 hunks 正确、`.monaco-diff-editor` 四容器齐备、console 0 error）；但**像素级外观仍未确认**——原生浏览器视图报 `NATIVE_BROWSER_VIEWPORT_UNAVAILABLE`，截图拿不到，且 jsdom 依旧不实例化 `CodeDiff`（`MODE !== "test"`），并排渲染无任何自动覆盖。
- 并排对比每次展开都重新读两份全文（无缓存）：服务端 diff 端点本来就不含正文（只有预算内的 hunks），这是数据源限制而不是前端省略；因此 hunks 行仍保留在页面上，作为无需额外读取即可看到的证据。
- dirty 守卫**拦不住浏览器前进/后退（POP）**：声明式路由下没有 blocker 能力，POP 发生时组件已卸载，本地编辑随之丢失；`beforeunload` 只覆盖关页与刷新，且弹条文案由浏览器决定、不可自定义。要覆盖 POP 必须整体迁到 `createBrowserRouter` + `RouterProvider`，那会让现有几十个自带 `<MemoryRouter>` 的页面测试失去 data-router 上下文，属独立改造，本轮未做。
- 结构画布的守卫已在真实浏览器里命中（弹条、文案、Keep editing 后仍停在本页且改动未丢），但 **Files 页的守卫只在 jsdom 里验证过**：Monaco 走 EditContext 输入通道，CDP 合成键事件进不了 model，浏览器侧无法制造「编辑器内改动」这个前提（对照实验里普通 `<input>` 能收键），见《P2 集成证据》。
- 守卫只挂在两个 IDE 页面（Files / 结构画布）；legacy `DraftEditor` 的 `?tab=` 编辑器仍只有状态提示“Unsaved local edits”，无离开确认——它按计划在 P4 随 legacy 画布一并退役，不在这里补第二套。
- 守卫只认锚点点击：代码里直接调 `navigate()` 的跨页入口不经过它。目前此类入口都在同一页面内且已改走 `guard.request()`；以后新增跨页写入口时必须显式走守卫，否则等于绕过确认。

验证（真实执行输出）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit -q -p no:cacheprovider`（WSL） | **2052 passed**，71.15s | 本轮终端输出 |
| `CDA_STORAGE_IT=1 python -m pytest tests/integration/test_ide_design_api_mysql.py -q -m storage_docker -p no:cacheprovider`（WSL） | **24 passed**，94.83s（含新增 revision 历史 keyset/游标绑定与 fail-closed 2 项） | 本轮终端输出 |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed** | 本轮终端输出 |
| `npm run typecheck`（`web/`） | 通过（无错误输出） | 本轮终端输出 |
| `npm test -- --run`（`web/`） | **53 files / 476 tests passed**，29.79s；含新增 `pages/DesignFilesPage.test.tsx` 6 项、`pages/DesignRevisionsPage.test.tsx` 7 项、`api/ideDesigns.test.ts` 扩到 13 项（新增文件读/写/整草稿回写 3 项）、`pages/ProjectDetailPage.test.tsx` | 本轮终端输出 |
| `npm run build`（`web/`） | 成功，`built in 619ms`；仅 chunk 体积告警 | 本轮终端输出 |

失败留痕：集成测试初轮 **1 failed / 21 passed** —— `list_designs` 的 `COUNT(*)` 复用含 keyset 锚点的 where，末页 count 缩小（真实缺陷，已修）；修复后 **1 failed** 为测试自身错误（head_seq 排序只翻 2 页却断言覆盖全部设计，改为翻到底再断言集合与 `(head_seq, design_id)` 降序），实现代码未为通过测试而更改。前端 `ideDesigns.test.ts` 最后一个用例初版用裸 transport 断言 reject（该层不做 ok 检查，不会 reject），改为经 `createEnterpriseClient` 验证 IDE Accept 与 ApiError 传播；`DesignsPage` 三个创建入口初版用 `<details>/<summary>`（jsdom 下 summary 点击激活不可靠），改为始终可见的 `<section aria-labelledby>`；Overview 测试初版在 head Revision 未返回时断言 `revision_id`，改为 `findByText` 等待。

本轮失败留痕：`ProjectDetailPage.test.tsx` 初版 `getByText("Tape-out candidate.")` 同时命中页头 `<p>` 与受控 `<textarea>`（`getMultipleElementsFoundError`），改为按 `selector: "p"` 断言并单独断言 textarea `.value`，页面实现未改。`DesignRevisionsPage.test.tsx` 初版 **3 failed**：① 恢复目标 revision 只存在于第二页，`fireEvent.change` 选中不存在的 option 使 select 值变空、preview 未发出（改为选第一页已有 revision）；② 详情断言用文件路径，同时命中 `Entry file` 与 `Files` 两处（改为断言只出现在详情里的 snapshot hash）；③ 同 ① 的连带失败。`DesignOverviewPage.test.tsx` 断言的旧文案「this contract has no revision list endpoint yet」在新增列表端点后已不成立，改为断言指向 Revisions 页的真实链接 href。实现代码未为通过测试而更改。本轮未执行浏览器、商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

Files 页留痕：`npm run typecheck` 初轮 **1 error** —— `DesignFilesPage.test.tsx` 的 `screen.findByLabelText(...) as HTMLTextAreaElement` 因 `as` 优先于 `await` 实际打在 `Promise` 上（TS2352），改为 `(await ...) as HTMLTextAreaElement`；页面实现未改。`api/ideDesigns.test.ts` 新增的整草稿回写用例初版只声明了 `schema`/`design_id`/`compile_order` 三个字段，与 `IdeSourceDraft` 必填字段不符（且会让「必须原样回传完整清单」的断言失去意义），改为完整草稿。Files 页与 client 新增用例一次通过（6 + 3 项），未为通过测试而更改实现代码。

### 结构画布（Canvas 接 IDE v1 structure draft）

Canvas 行为 ↔ 旧测试对应表（计划要求：每项旧行为必须有迁移后的测试去向）。本轮**未删除任何旧测试、未删除 legacy `DesignCanvas` 组件**，只是在 `UD/canvas` 加了一层分发点，所以多数旧行为的去向仍是它自身：

| 旧 Canvas 行为 | 旧测试 | 迁移后的测试去向 |
|---|---|---|
| 新服务端草稿默认落到登记的 legacy 验证包 | `WorkspaceFlow.test.tsx:87` | 保留（属源码草稿默认值，结构画布不写源码草稿）；源码侧由 `api/ideDesigns.test.ts` 的 `saveSourceDraft` 用例覆盖 |
| 冲突编辑留在本地 + 用采纳后的 CAS 版本保存 + 恢复需显式确认 | `WorkspaceFlow.test.tsx:108` | 保留（legacy 草稿）+ 新增 `DesignCanvasPage.test.tsx` “saves with the ETag the structure read returned”、“reports a stale draft”；确认式恢复已迁至 `DesignRevisionsPage.test.tsx` |
| 以服务端图为准，画布编辑与 RTL 落同一 CAS 草稿 | `WorkspaceFlow.test.tsx:167` | 保留（legacy）+ 新增 “draws the saved structure …”、“keeps the server-recorded block configuration …”（结构草稿已独立存储，不再与 RTL 同 CAS） |
| 显式导入本地 diagram，CAS 冲突时不改 RTL 与其它草稿输入 | `WorkspaceFlow.test.tsx:517` | 保留（legacy）+ 新增 “discloses the dropped server configuration before an import replaces the canvas”、“discards a staged import …”（导入只改本地画布，确认前零写请求） |
| diagram JSON 只作为 diagram 导入，保存时随未改动的服务端草稿输入回写 | `WorkspaceFlow.test.tsx:559` | 保留（legacy）+ 新增 “rejects a JSON file that is not a canvas diagram” |
| `?task=` / `?plan=` 直达验证上下文 | `WorkspaceFlow.test.tsx:450/473/511` | 保留在 `CanvasRoute`（legacy 分支仍接收 `requestedTask/requestedPlan`）；结构画布不承载验证上下文 |
| 布局外壳：页签激活、query 参数保留、键盘导航 | `components/design/DesignWorkspace.test.tsx`（3 项，挂载点即 `/designs/:id/canvas`） | 保留，未改动 |
| 顶层 `/canvas`、`/canvas/legacy` 显示迁移说明且不加载旧页 | `App.test.tsx:71`（it.each 4 例） | 保留，未改动 |
| Canvas 入口链接与侧栏直达 | `lib/workspaceLink.test.ts:29`、`DesignOverviewPage.test.tsx:168` | 保留；Overview 的 assets 分支由「未接线」文案改为真实入口链接，并新增与 legacy 入口互斥的断言 |

验证（本轮真实输出）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `npm run typecheck`（`web/`） | 通过（无错误输出） | 本轮终端输出 |
| `npm run test -- --run`（`web/`） | **56 files / 535 tests passed**，32.91s | 本轮终端输出 |
| `npx vitest run src/pages/DesignCanvasPage.test.tsx` | **20 passed**（14 → 20，新增外壳 6 项：键盘折叠/调宽/复位、从存储恢复、坏存储整体忽略、存储拒绝时如实报警、无 Fullscreen API 不谎报、跟随真实 `fullscreenElement`） | 本轮终端输出 |
| `npx vitest run src/hooks/useCanvasShell.test.ts` | **4 passed**（clamp 值域、只读不写盘、改动后才持久化、写入被拒时 `remembered=false`） | 本轮终端输出 |
| `npx vitest run src/lib/blockdiagram/structure.test.ts` | **29 passed** | 本轮终端输出 |
| `npx vitest run src/api/ideDesigns.test.ts` | **19 passed**（13 → 19，新增结构草稿读写 / validate / generate / generations / apply 6 项） | 本轮终端输出 |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests`（WSL） | **All checks passed** | 本轮终端输出 |
| `python -m pytest tests -q -p no:cacheprovider`（WSL） | **3 failed, 2118 passed, 116 deselected**，889.95s | 本轮终端输出 |
| `npm run build`（`web/`） | 成功，`built in 635ms`；仅既有 chunk 体积告警（Monaco `editor.api` 2.70 MB） | 本轮终端输出 |

pytest 的 3 例失败均为依赖真实 Docker 的集成用例（`tests/integration/test_coverage_real.py::test_docker_coverage_readonly_mounts[visible|hidden]`、`tests/integration/test_fifo_simulation.py::test_host_and_docker_runs_isolate_workspaces`），报错为 `app/runtime/isolation.py:444` 的 `IsolationUnavailableError`（`EDA_REQUIRE_DOCKER` 已开、`EDA_DOCKER_IMAGE` 未配置）—— 即红线要求的 fail-closed，不是假装成功。本轮未修改任何 `app/` 代码；`BLOCKERS.md` 已记录该组用例需在 `EDA_DOCKER_IMAGE=cda-eda:6.9` 下执行。

结构画布留痕：`DesignCanvasPage.test.tsx` 初版 **12 failed** —— `getByRole("button", { name: /producer/ })` 同时命中块树按钮与连接行「producer.q → consumer.d」（按钮可访问名是「类型标签 + 名字」直接拼接，不含空格分隔），改为行尾锚定 `/producer$/`；再 **3 failed**：① `/2 blocks · 1 nets/` 命中侧栏标题与状态栏 → 收窄为 “… in this scope”；② stale 提示在 note 与 `role="alert"` 两处重复 → **改页面** 删除 save 失败回调里的 note（保留更完整的 alert）；③ 误断言 apply 与 generate 共用幂等键 —— 读 `hooks/useOperationKey.ts` 证实按 signature 复用、成功即 clear，二者必然不同 → 改为断言均为 UUID 且互不相等，并补「同一需求重试 generate 复用同一 key」用例；最后 **3 failed** 为断言写法（用 `getByText` 断「不存在」应为 `queryByText`；`/412/` 与 CapabilityNotice 的 `PRECONDITION_FAILED (412)` 撞重复；`CapabilityNotice` 展示的是 `code (status)`、不外露服务端 message）。

本轮自查修掉两个自己写下的页面缺陷（并非测试问题）：① 导入替换靠 key 重挂载编辑器，`dirty` / `status` 被抹掉导致 Save 锁死 → `StructureWorkspace` 新增 `initialDirty` / `initialStatus`，状态栏改读 `head.current.semantic`；② 页面又放了一个 `CanvasMinimap`，而 `BlockCanvas.tsx` 内部已渲染（会重叠出两个缩略图）→ 删除重复渲染与 import。

夹具与契约对齐：`DesignOverviewPage.test.tsx` / `DesignRevisionsPage.test.tsx` 的 `draft: null` 与新 DTO 冲突（`StructureDraftView.draft` 恒为 `rtl-structure@1` 文档，服务端不允许 null），改为完整空文档；typecheck 第二轮暴露 5 个新文件错误 —— `IdeSourceDraft` 已升 `schema: 4`（`files` 项改为 `size_bytes` / `file_digest` / `artifact`，新增 `compile_order` / `declared_ports` / `constraints`）、`structureView(draft: unknown)` 需显式收窄、未使用变量。实现代码未为通过测试而更改；本轮未执行浏览器、商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

外壳留痕：`clampRailWidth` 初版用 `!Number.isFinite` 把 `±Infinity` 也退回默认，与钉到端点的期望不符——钉端保留了「尽量宽 / 尽量窄」的意图，只有 NaN 才需要退默认，故**改实现**为 `Number.isNaN`。折叠态持久化引入跨用例泄漏，`DesignCanvasPage.test.tsx` 新增 `beforeEach(() => window.localStorage.clear())`。三元 else 分支的 `</aside>` 漏闭合花括号（TS1005）。jsdom 无 `PointerEvent`，调宽只能走键盘断言；Fullscreen 用例必须在 `try/finally` 里挂 `HTMLElement.prototype.requestFullscreen` 与 `Object.defineProperty(document, "fullscreenElement", { get, configurable: true })`，否则桩会泄漏给后续用例。另：本轮先把「外壳未实现」写进边界（当时确实为真），随后实现并回改措辞；`scratch/scan-cjk.mjs` 扫本轮改动文件，14 处生僻字均为正常用词（用户手势 / 抹掉 / 无障碍 / 披露 / 老浏览器 / 臃肿…），无单字污染。

### 七页面 Layout（DesignShell + Tasks / Runs / Reports）

旧 `?tab=` 行为 ↔ 迁移后的测试去向（计划要求：每项旧行为必须有去向，不得以旧组件名消失为理由删覆盖）。本轮**未删除任何旧测试用例**，只把一条深链断言改指向新页：

| 旧行为 | 旧测试 | 迁移后的去向 |
|---|---|---|
| Verification tab：建任务（带 `Idempotency-Key`）、追加计划（归一化相同则复用）、ETag 冲突保留本地 | `WorkspaceFlow.test.tsx:353`（保留，未改） | 新增 `DesignTasksPage.test.tsx`：“creates a task with an idempotency key and then shows it in the list”、“appends plan versions and reuses an identical normalized plan on the task page”、“keeps local task edits when the server task version already changed” |
| viewer 只读：计划可读、不给提交入口、零写请求 | `WorkspaceFlow.test.tsx:446`（保留，未改） | 新增 “keeps plans readable for a viewer without issuing a single write”（同时钉住 `?plan=` 深链选中的 Plan 版本） |
| `?task=` / `?plan=` 直达验证上下文 | `WorkspaceFlow.test.tsx:450/473/511` | legacy 分支保留；`WorkspaceFlow.test.tsx:511` 的断言改为新地址 `UD/designs/:id/tasks/:taskId?plan=`（ReportView / VerifyPanel 的新深链同址），标题断言改为 `"FIFO regression"` |
| Runs / Reports 列表与发布过滤 | `WorkspaceFlow.test.tsx:210/289/313/329/344`（保留，`UD/runs`、`UD/reports` 仍是全局权威入口） | 新增 `DesignRunsPage.test.tsx` 5 项（设计过滤、窗口披露、空窗口不说成从未跑过、失败读取不落空态、只看已发布 manifest） |
| Revisions tab 的 `/restore-commit` 确认式恢复 | `WorkspaceFlow.test.tsx:108` | 保留在 legacy 页，**不做 redirect**（理由见上方边界）；新 Revisions 页的 `restore-preview` 链路由 `DesignRevisionsPage.test.tsx` 覆盖 |
| 布局外壳页签行为（激活、query 保留、键盘导航） | `components/design/DesignWorkspace.test.tsx`（3 项） | 保留；新的 `DesignShell` 导航另由 `DesignShell.test.tsx` 5 项覆盖（七条 href、唯一 `aria-current`、designId 转义、键盘焦点顺序、header 只一份） |

验证（本轮真实输出）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `npm run typecheck`（`web/`） | 通过（无错误输出） | 本轮终端输出 |
| `npm test -- --run`（`web/`） | **59 files / 553 tests passed**，36.68s（56/535 → 59/553） | 本轮终端输出 |
| `npx vitest run src/components/design/DesignShell.test.tsx src/pages/DesignTasksPage.test.tsx src/pages/DesignRunsPage.test.tsx` | **18 passed**（5 + 8 + 5） | 本轮终端输出 |
| `npx vitest run src/pages/WorkspaceFlow.test.tsx` | **23 passed**（旧四 tab 行为全部保留 + 深链迁移断言） | 本轮终端输出 |
| `npm run build`（`web/`） | 成功，844 modules transformed、`built in 606ms`；仅既有 chunk 体积告警 | 本轮终端输出 |
| ruff / pytest | **本轮未重跑** —— 本轮只改 `web/` 与文档，`app/`、`tests/` 下无任何文件变动；上一轮记录见《结构画布》小节（ruff All checks passed；pytest 3 failed, 2118 passed） | — |

七页面留痕：`?tab=` redirect 初版写完即 **WorkspaceFlow.test.tsx 5 failed**（点 tab 后被导航走，`Restore revision ID` / `Verification task` 找不到、`Regression context` 重复、href 断言不符）—— 定位为链路不同而非用例过时，**回退 redirect** 并保留旧测试原样。`DesignTasksPage.test.tsx` 初版 **1 failed**：点「Create plan version」时资源输入框尚未渲染 —— profile 列表是独立的一次 `useAbortableLoad`，必须先 `findByLabelText("CPUs")` 再改配置；第二版仍偶发 1 failed：提交后同步断言 `Current Plan v2: …`，而选中项要等 `plans.refresh()` 回读才能命中，改为 `findByText` 等待（与全量一起跑时才暴露，属测试自身时序，页面未改）。`DesignRunsPage.test.tsx` 初版 **2 failed**：`All Runs` 在顶栏动作与窗口说明里各一个（改 `getAllByRole` 逐个断言 href）、把路由地址当成 API 前缀来比 href（新增 `pagePath` 与 `designPath` 分开）。`WindowNote` 初版用 `<Link to="../../runs">`，在 `/designs/:id/runs` 下被解析成 `/designs/runs`，改为绝对 `${root}/runs` 并补 `root` 参数。typecheck 初轮 **2 errors**：`PageProps.canManage?: boolean` 传给必填 props（在四个 Route 包装里加 `= false` 默认）与测试内 `SpaceRefV3` 误从 `api/workspace` 导入、计划 body 用 `Record<string, unknown>` 使 `message` 为 unknown（改导 `VerificationPlanCreateRequest`）。实现代码未为通过测试而更改。另：`scratch/scan-cjk.mjs` 补了两个缺陷——git 对未跟踪目录只报目录名导致新目录没被扫到（改为展开），以及全分支未跟踪时排除法失效（改为支持命令行指定本轮文件）；扫本轮 14 个改动/新增文件仅余 4 个早已核对过的正常用词，无单字污染。本轮未执行浏览器、商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

### Revision 并排 Diff（Monaco Diff Editor）

计划第 259 行的「Monaco Diff」与第 208 行「DiffView 行为映射到 Monaco Diff」由此落地。关键取向：服务端的 `GET D/revisions/{base}/diff/{compare}` **不返回全文**（`app/design/asset_diff.py` 的 `MAX_FILE_DIFF_BYTES` / `MAX_TOTAL_DIFF_BYTES` 预算截断，只给 hunks 与文件元数据），所以并排视图不能从 diff 响应拼一个假全文，必须另读 `GET D/files/{path}?revision_id=` 两侧的真实正文；旧 `<pre>{hunks.join("")}</pre>` 保留为无需额外读取的证据，只是改为着色行。行为去向：

| 旧行为 | 旧覆盖 | 现在的去向 |
|---|---|---|
| 对比两个 Revision 后直接看到服务端 hunks | `DesignRevisionsPage.test.tsx` “compares two chosen revisions …”（保留，未改） | 仍然直接可见；新增用例断 `@@ -1 +1 @@` 在页面上渲染出来 |
| 无任何并排 diff 能力 | — | 新增 `RevisionFileDiff` 7 项（两侧正文按 diff 响应的 before/after 读取、added 只读一侧、403 不落空对比、binary 零请求不假装、预算截断披露、metadata-only、hunks 着色不改正文）+ 页面接线 1 项 |
| Monaco 只用于 RTL 编辑与只读查看（`CodeEditor`） | 无单测（jsdom 不实例化） | 新增 `CodeDiff` 与 `CodeEditor` 同一降级策略；**并排渲染本身仍无自动覆盖**，归入 P2 集成证据 |

验证（本轮真实输出）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `npm run typecheck`（`web/`） | 通过（无错误输出） | 本轮终端输出 |
| `npm test -- --run`（`web/`） | **60 files / 561 tests passed**，36.20s（59/553 → 60/561） | 本轮终端输出 |
| `npx vitest run src/components/design/RevisionFileDiff.test.tsx src/pages/DesignRevisionsPage.test.tsx` | **2 files / 15 passed**（新增 7 项 + `DesignRevisionsPage.test.tsx` 由 7 → 8） | 本轮终端输出 |
| `npm run build`（`web/`） | 成功，846 modules transformed、`built in 787ms`；`CodeDiff` 单独分包 `2.24 kB`（gzip 1.03 kB），Monaco 依旧不污染主包（`main` 534.71 kB）；仅既有 chunk 体积告警 | 本轮终端输出 |
| ruff / pytest | **本轮未重跑** —— 只改 `web/` 与文档，`app/`、`tests/` 无变动；上一轮记录见《结构画布》小节 | — |

并排 Diff 留痕：`SourceChangeView` 初版直接引用页面里的 `items`（模块级组件拿不到该变量），编译不通过——改为页面在调用处传 `labelOf`，取不到 seq 就原样显示 revision id，不猜一个序号上去。测试初版 **2 failed**：① 403 用例把对比侧写成 `throw new Error("Unexpected request")`，`Promise.all` 先拒到这个普通 Error，页面渲染的是本地异常文案而不是权限文案——改对比侧正常返回（两侧请求仍都发出），并断 `CapabilityNotice` 的 403 文案；② `HunkLines` 断言里每个 hunk 尾部换行会多出一个空 span——属实现噪声，**改实现**（显示层去掉尾部空行）而不是放宽断言。`getByText("sha256:1…")` 命中不到：`Checksums A → B` 的可访问文本是所有直接文本子节点拼接后的整串，改用整段正则。CJK 自查：`scratch/scan-cjk.mjs` 扫本轮 6 个文件只余 `销毁`（CodeDiff 注释里的正常用词）与 `styles.css` 中早已存在的 `老`，无单字污染；但本轮仍两次写坏中文（「视觉」→「井观/井渲染」、「跟随」→「跟」），均在回读 diff 时改回——中文措辞必须逐字核对而不是只删改一次。本轮未执行浏览器、商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

### dirty 守卫（未保存改动的离开确认）

计划第 202 行有前后两半。**前半「切换 scope/design 取消旧请求、清理订阅与编辑状态」此前已满足**：`WorkspaceFlow.tsx` 七个 Route 包装全部按 `designId` 打 `key`（任务详情页按 `${designId}:${taskId}`），workspace 容器按 `root` 打 `key`，重挂载即清空本地状态；所有读请求经 `useAbortableLoad`，依赖变化时 abort 上一笔。本节只补后半。

| 丢弃渠道 | 处理方式 | 用例 |
|---|---|---|
| 点 DesignShell / 面包屑 / 侧栏的站内链接离开本页 | 捕获阶段拦 `<a>`，确认后才 `navigate()` | `useUnsavedGuard.test.tsx` “blocks an in-app navigation while edits are unsaved and proceeds only after the confirmation”、“refuses to run without a data router …”（反向证据） |
| 同页只改 query / hash（`?revision_id=`、legacy `?tab=`）、跨源链接、`target` / `download` | 不拦（拦了会把用户困在同一页） | “leaves a query-only change, an outside link and a new-tab link alone” |
| FileTree 换文件、Browse 切 Revision（两者都会用服务端正文覆盖编辑框） | `guard.request()` 挂起动作，确认后才执行 | `DesignFilesPage.test.tsx` “defers switching to another file until the discard is confirmed”（并断挂起期间不多发一次文件读取） |
| 关页 / 刷新 | `beforeunload` + `preventDefault()` | “warns the browser before a reload or tab close only while edits are unsaved” |
| 浏览器前进 / 后退（POP） | **无能力拦截**，见上方边界 | — |

验证（本轮真实输出）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `npm run typecheck`（`web/`） | 通过（无错误输出） | 本轮终端输出 |
| `npm test -- --run`（`web/`） | **61 files / 571 tests passed**，36.00s（60/561 → 61/571） | 本轮终端输出 |
| `npx vitest run src/hooks/useUnsavedGuard.test.tsx src/pages/DesignFilesPage.test.tsx src/pages/DesignCanvasPage.test.tsx` | **3 files / 36 passed**（7 + 8 + 21） | 本轮终端输出 |
| `npm run build`（`web/`） | 成功，848 modules transformed、`built in 712ms`（846 → 848 即两个新文件） | 本轮终端输出 |
| ruff / pytest | **本轮未重跑** —— 只改 `web/` 与文档，`app/`、`tests/` 无变动；上一轮记录见《结构画布》小节 | — |

dirty 守卫留痕：首版按文档用 `useBlocker`，7 个用例全红，报 `useBlocker must be used within a data router.` —— 这是**实现前提错了**而不是用例过时，故改实现（改到锚点捕获层）而不是放宽断言，并把那条失败原因留作反向证据用例；该用例会让 jsdom 往 stderr 打两次原始异常，属实录，不刻意抹掉。`DesignFilesPage.test.tsx` 首版 **1 failed**：`getByText("Files")` 同时命中导航链接、页头 h1 与右侧区块标题，改用 `getByRole("heading", { level: 1, name: "Files" })` 才能真正证明「仍停在本页」。另修一处自己引入的缩进（`const [dirty, setDirty]` 被多缩成 4 空格）。`leaveMessage` 改存 ref：调用方传内联箭头时不该让 document 监听器每次渲染重挂一遍。两个页面测试各加一条目标路由（Overview / Files），否则无法区分「被拦下」与「目标页不存在」。CJK 自查：本轮 8 个文件仅余 `抹`（抹掉）、`披`（披露）、`碍`/`老`（早已核对）等正常用词，另把一处文言的 `亦` 改为 `也`。本轮未执行浏览器、商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

### P3：Task / Workflow / Plan / Simulator 配置（2026-12-05）

计划第 262-265 行。状态：**九张新表（`unified_14_task_workflow` + `unified_15_profiles_providers`）、`verification-workflow@1` 领域模型与 DAG 编译器、草稿/版本/校验/发布服务、Task binding、Simulator Profile 持久化管理、Plan schema 2 完整输入、Verify 预检服务、22 个 IDE v1 端点，以及前端「验证画布 / Verify 预检 / Simulator Profile 管理」三页，已实现并通过下列门禁**。P3 不新增任何真实 EDA 执行入口：画布只到「服务端重编译出 DAG → 发布不可变版本 → 预检报告」，Run 仍由既有统一链路提交。

已实现：

- 迁移与表形状：`app/persistence/workflow_schema.py` 用 `TableLayout` 声明 `platform_verification_task_bindings`、`platform_verification_workflow_drafts`、`platform_verification_workflow_draft_versions`、`platform_verification_workflow_versions`、`platform_verification_plan_bindings`（`unified_14_task_workflow`）；`app/persistence/profiles_schema.py` 声明 `platform_simulator_profiles`、`platform_simulator_profile_versions`、`platform_eda_provider_versions`、`platform_eda_provider_probes`（`unified_15_profiles_providers`）。两拨都进 `CHECKPOINTED` 台账，因此《P1》记录的逐语句 DDL 崩溃注入、幂等重入、形状漂移 fail-closed 自动覆盖它们；Task/Plan 主体表保持历史裸 DDL，未改旧表旧列。
- 领域模型 `verification-workflow@1`（`app/verification/workflow_models.py`）：15 种节点（analysis / lint / simulation / formal / coverage / mutation / synthesis / netlist / schematic / demo_backend / ppa / openroad / agent_debug / rtl_patch / reverification），每种由 `NODE_SPECS` 固定端口名与类型、必需输入、`config_model`、`verdict_source`（只有它能挂 `on_failure`）、`requires_simulation_evidence`、`requires_approval`；`MAX_NODES=64`、`MAX_EDGES=512`、图正文 ≤512 KiB、单节点 config ≤8 KiB、修复世代 ≤3；`compile()` 产出拓扑序 DAG 与 `dag_checksum`（`COMPILER_VERSION=1`）。
- 图校验 14 个诊断码：结构类 `node_config_invalid`、`data_edge_duplicate`、`data_edge_unknown_node`、`data_edge_unknown_port`、`data_edge_type_mismatch`、`data_edge_multi_driver`、`required_input_missing`、`control_edge_duplicate`、`control_edge_unknown_node`、`control_trigger_unsupported`、`graph_cycle`；红线类 `simulation_evidence_required`（图里没有 simulation 节点即阻塞——形式/覆盖率/后端结论不得顶替真实 `results.xml`）、`repair_budget_exceeded`；`orchestration_only` 为 warning。`validate` 把**结构错误**与**环境未就绪**分栏（`WorkflowValidationReport.valid` 只由结构错误决定；执行链没接通不等于用户的图画错了），环境判定来自装配根注入的 `readiness`，服务自己不探测工具。
- 草稿 / 版本 / 编辑历史：草稿 head 与逐版本历史分表，`version` + `checksum` 是 CAS 前置；发布只接受服务端当前 head 并由服务端重编译，客户端传不进第二张图；`platform_verification_workflow_versions` 是 append-only 死行（graph_json / dag_json / 两个 checksum / compiler_version / message）。
- Task binding：`GET/PUT T/binding` 整体替换四个指针（revision / plan_version / workflow_version / simulator_profile），`binding_version` 自增、正文摘要进 `checksum`；空 binding 也有合法 ETag（服务端同源算摘要，不需要额外初始化端点）；跨 Task 拿别人的 workflow_version 一律 404。
- Simulator Profile（`profile_models.py` / `profile_store.py` / `profile_service.py`）：spec 只有 `catalogue_profile_id`、`hdl_standard`、`trace_format`、`coverage`、`stages`、`resources`，`extra="forbid"` 让 argv / 镜像 / 宿主路径这类键直接 422；仿真器标识、experimental、本地可执行性一律由批准目录反查（`app/tools/eda/profiles.py`：verilator、icarus + questa/vcs/xcelium 三个 experimental），本机可执行性由 `app/tools/eda/simulators.py::host_simulators` 的白名单 `which` 级探测给出，探测本身失败 = `unknown`，绝不回落成「假设已装」。诊断：`provider_required`、`local_execution_unavailable`、`coverage_unsupported`（能力越界即 `UNSUPPORTED`，不静默关掉覆盖率）、`resources_clamped`、`trace_enabled`、`simulator_not_installed`。版本 append-only + head/default 指针 + 逐版本启停。
- Plan 完整输入（`plan_models.py`，`verification-plan-input@2`）：schema 1 的 Plan 正文一字未动（加字段会改变已有行摘要、历史 Run 立刻读不出来），完整输入落 `platform_verification_plan_bindings.spec_json`，`UNIQUE(plan_version_id)` 保证「一个 Plan 版本一份输入」；验证资产用「逻辑路径 + 期望 checksum + 字节数」引用 Revision 里的文件而不复制正文，testbench / reference_model / assertions 三角色单独出一个摘要——这就是红线 4「测试文件 checksum 变化即失败」的比对基准；资源 clamp 只在 `accept_clamp` 为真时允许。
- Verify 预检（`preflight_service.py` + `POST D/verification-previews`）：展开固定输入、逐阶段能力/许可证就绪、批准资源与 clamp 差异、不可执行原因；本模块不 import 任何 Run 创建入口、不写表，序列化里 `created_run` 恒为 `False`（写死，不是可翻转字段）。
- API（22 个 IDE v1 端点，统一 `ide-v1` 强 ETag + `Vary: Accept` + `Cache-Control: no-store`）：`ide_workflows.py` 11 个（draft 读/写、validate、发布、版本列表/单读、capabilities、binding 读/写、full-input 读/写）、`ide_profiles.py` 10 个（列表、目录、preview、创建、详情、patch、版本列表、加版本、版本启停、validate）、`ide_previews.py` 1 个。写入口缺 `If-Match` → 428，不匹配 → 412；创建与登记类走 `Idempotency-Key` 回执（同键同正文 → 200 `created:false`，不产生第二行）；相同正文加版本由服务端去重；三个服务在 `app/api/v3/app.py` 装配。
- 前端：`api/ideVerification.ts`（`bindIdeVerification(ide.request, scope)` 复用 IDE 已配好会话/CSRF/401/错误体解析的传输层，22 个方法：7 工作流 + 2 binding + 2 full-input + 10 profile + 1 预检；18 条用例盯的是 CAS 标签、Accept、幂等键与错误传播，验证侧不写第二套认证）、`lib/workflow/model.ts`（画布纯函数：增删/移动/重命名节点、连数据与控制边、改 trigger、撤销栈、与服务端同口径的 64/512 clamp）、`components/workflow/WorkflowSurface.tsx`（节点种类与端口只渲染服务端 `capabilities` 返回的内容，前端不自造节点）、`lib/verification/preflight.ts`（资产映射 / 配方映射 / pin 草稿 / 资源行 / Revision 摘要五个纯函数）、`pages/DesignWorkflowPage.tsx`（草稿编辑 + 校验分栏 + 发布 + 版本只读回放 + 运行态叠层 + binding 表单）、`pages/DesignVerifyPage.tsx`（预检报告 + 固定输入登记与幂等反馈）、`components/enterprise/SimulatorProfileManager.tsx` + `pages/SimulatorProfilesPage.tsx`（`/settings/profiles`，与既有 Workflow Profiles / Registered Tools 三个区块并列，不改名不合并）；`WorkspaceFlow.tsx` 新增 `UD/tasks/:taskId/workflow` 与 `UD/tasks/:taskId/verify` 两条路由并在任务面板挂入口。

自动化验收逐条（计划第 264 行）：

| 要求 | 落点 |
|---|---|
| 两画布状态隔离 | `test_workflow_canvas_mysql.py::test_structure_canvas_and_verification_canvas_never_overwrite_each_other`（三条 head 行 + 历史行数原始比对） |
| 图类型 / 环 / 失败条件 / 配置校验 | `tests/unit/test_verification_workflow_models.py`（16 项，逐个诊断码）+ `DesignWorkflowPage.test.tsx` 的本地预检拒绝用例 |
| Plan 冻结 | `test_plan_full_input_pin_is_append_only_per_plan_version`（改内容 → 409，只能新版本）+ `test_verification_plan_models.py`（25 项） |
| Profile 版本 / 禁用 | `test_simulator_profiles.py`（32 项）+ `test_relogin_restores_every_configuration_and_cas_tags`（第二版本与 head 指针读回） |
| scope 约束 | `test_ide_workflow_api_v3.py`（20 项）+ `test_tasks_under_one_design_keep_independent_workflow_state`（跨 Task 指针 404） |
| 资源 clamp | `test_simulator_profiles.py` 的 `resources_clamped` + `preflight_service` 的「未接受 clamp 即阻塞」 |
| 幂等重复点击 | `test_published_versions_are_immune_to_later_draft_writes`（同 head 重放 → 200 `created:false` 且行数不变）+ full-input 换键同正文 + 前端 `useOperationKey` 复用 |

验证（本轮真实输出）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit -q -p no:cacheprovider`（WSL） | **2204 passed**，90.34s（P2 基线 2052 → +152，全部来自 P3 八个文件） | `out/gate-unit-p3.txt` |
| 逐文件单测 | workflow_models 16 / plan_models 25 / simulator_profiles 32 / preflight 25 / ide_workflow_api 20 / ide_profiles_api 23 / ide_previews_api 7 / schema_columns 4 | `scratch/p3_unit_counts.sh` |
| `CDA_STORAGE_IT=1 pytest <五片> -m storage_docker -q`（WSL，分片脚本） | b1 **21 passed** 125.59s、b2 **34 passed** 67.59s、b3 32 passed + 1 INFRA 失败、b4 **26 passed** 27.52s、b5 **29 passed** 130.23s（合计 143 条） | `scratch/p3_it_shards.out` |
| b3 失败文件单跑 | `test_ide_migration_preview_mysql.py` **1 passed** 16.19s —— 判定为容器争用而非产品回归 | `out/it-b3-rerun.txt` |
| `pytest tests/integration/test_workflow_canvas_mysql.py -m storage_docker` | **6 passed** 65.14s（真 MySQL + MinIO + 真会话 HTTP 层） | 本轮终端输出 |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed** | `out/guard-alone.txt` |
| `npm run typecheck` / `npm test -- --run` / `npm run build`（`web/`） | 通过（无错误输出） / **68 files · 686 tests passed** 41.83s / 成功 `built in 767ms`（新增 7 个测试文件 · 114 条用例：client 18、画布 15、profile 管理 12、preflight 22、model 23、workflow 页 14、verify 页 10；仅既有 chunk 体积告警） | 本轮终端输出 |

发现的真实缺陷（改的是产品代码，不是断言）：

- **`platform_verification_task_bindings` 没有 `scope_json` 列，而 `workflow_store` 的两处 SELECT 都带着它**（普通读 + `FOR UPDATE` 读）。真库上任何一次 Task binding 读写必然 503 `STORAGE_BACKEND_ERROR (1054, "Unknown column 'scope_json' in 'field list'")`；单元层全部桩数据，看不见这类错——是 P3 集成第一次真正读回 binding 才暴露的。修法：新增 `_require_scope()` 只复核 `scope_key` 与可执行作用域（作用域真相在 Task 行的 `scope_json`，由 `lock_task` 校验），两条 SELECT 去掉该列；**没有改 schema 去迁就代码**。
- 为这一类「手写 SQL 列名与迁移声明形状不一致」补了不依赖 mysql 的纯文本门禁 `tests/unit/test_verification_schema_columns.py`（SELECT 列表 / INSERT 列与占位符数 / UPDATE 的 SET 目标 ⊆ 迁移 `TableLayout` 声明列），并留一条负例把真实踩到的 `,scope_json` 塞回去断言门禁恰好报出一条违规——证明它敏感，不是恒绿。

边界（不得当作已完成能力）：

- 两条新路由的 URL 直达未在 `WorkspaceFlow.test.tsx` 增加用例（页面测试自带 `MemoryRouter` 命中真实路径，但「从任务面板点进去」这条链路只到入口按钮）。
- 画布的运行态叠层只读一次真实 Run 的阶段状态并统计「有节点却没跑到」的阶段，P3 不触发执行；`claim/lease/fence/typed receipts` 属 `unified_16`（P4）。
- 批准目录里只有 verilator、icarus 两个本地可执行配方，questa / vcs / xcelium 恒判 `local_execution_unavailable`（error）；预检对商业许可证不做推断，没探测就是 `unknown`。这三者的真实执行门禁按计划在 P4 现场验证，缺失即 BLOCKED，不在 P3 用假数据补。
- 历史 Plan（schema 1）没有完整输入登记，`GET …/full-input` 返回 404 是预期，前端如实显示「未登记」而不是当作校验通过。
- 列名门禁只盯 SELECT 列表、INSERT 列/占位符、UPDATE 的 SET 目标；`WHERE` 里的列名、多表 JOIN 的裸列、以及历史裸 DDL 表不在覆盖内（由 `tests/integration/*_mysql.py` 用真库盯）。动态占位符只静态展开 `{sep.join('%s' for _ in range(N))}` 一种写法，展开不了的字段跳过计数。
- 全量 `tests/integration -m storage_docker` 在同一进程里串行建/拆 21 个隔离 MySQL 容器会把 60 秒就绪窗口压穿（本轮首跑 24 个 `INFRA_FAULT` + 2 个连带失败；分五片后除一次超时外全绿，超时的文件单跑通过）。这是本机基础设施边界：**不得当作产品通过，也没有放宽就绪窗口**。分片脚本留在 `scratch/p3_it_shards.sh`。该边界本应单独立为 `BLOCKERS.md` 的 BLOCKER-015，但那个文件处于 IDE 待审改动状态、本轮无法编辑（写入被工具拒绝），所以只在此处与下方留痕完整记录现象/定界/绕行与解除条件。**2026-12-13 更正**：该条基础设施边界已正式登记为 `BLOCKERS.md` 的 **BLOCKER-016**（`BLOCKER-015` 编号已被“计划 P5 外部验收门禁”占用）；上述当时的记录原文不改写，本轮除新增该编号指向外，未放宽就绪窗口、未重跑全量。
- `unified_14/15` 只落表与服务，未接生产库；所有数据库测试仍用一次性 MySQL/MinIO，不读取用户存储环境文件。

留痕：`test_workflow_canvas_mysql.py` 初轮 **6 failed** 全因夹具签名误用（`base(scope, design)` 要带 `.design_id` 的对象，我传了字符串 id → `AttributeError`），改为本地 `design_root()` 后 4 passed；再 2 failed：① Task binding 读回 503（即上面那条真实缺陷）；② profile 第二版把 `trace_format` 改成 `fst` → 503 `UNSUPPORTED`，verilator 目录只声明 vcd，**这是产品 fail-closed 正确、我的正文非法**，改为只动 `resources.memory_mib` 与 `notes`。relogin 用例初版把「旧标签 PUT 应 412」写在了没人推进 head 的位置上（标签当时确实还有效，返回 200 是对的），改为另一会话先存一版再让旧标签撞 412——这才是 CAS 语义。新门禁自身三轮修补：无界常量展开 → RecursionError（改有界 4 轮）；JOIN 两表时把版本表的列当成 head 表的（改解析 FROM 别名，多表只校验限定列）；`range(11)` 动态占位符数错判成「列数 11 与占位符 1 不一致」（改为连花括号静态展开，展开不了只跳过计数，并补 `probe(11)` / `probe(10)` 两条正反用例）。另：把 `scripts/` 一起交给 ruff 会命中 12 条历史 E402（`import` 不在文件顶部），不属本轮改动、未动，门禁口径仍是 `ruff check app tests`。另：`BLOCKERS.md` 本轮写不进去（IDE 报「无法确认旧会话中待审改动的来源」），按工具要求停编辑而不是绕过（不终端覆写、不改名），容器争用那条基础设施边界因此只记在上方边界与留痕里，解除前不得把它当作已完成记录。本轮未执行浏览器、商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

### P4：完整执行链路、Provider 与真实 EDA 证据（2026-12-06）

计划第 267-270 行。状态：**`unified_16_run_input_pins` 与 `unified_16b_remote_executions` 两拨追加迁移、Run 写入口冻结完整输入、已发布画布 DAG 编译为可调度阶段图（批准目录闸 + 原生证据 parser）、Remote EDA Provider 的登记/探测/批准/恢复四事实落库、typed receipts 与租约围栏的 SQL 语义、10 个新 IDE v1 端点，以及 Verilator+Cocotb / Lint / 覆盖率 / 变异四类真实执行证据已经拿到**。Formal / Synthesis / Netlist / OpenROAD / 商业仿真五类门禁按本机探测结论判 **BLOCKED** —— 既不是通过，也不是失败。P4 不接生产库、不接商业许可证、不联网取工具。

已实现：

- 迁移与表形状：`app/persistence/input_pin_schema.py` 增 `unified_16_run_input_pins`（表 `platform_run_input_pins`：Revision 快照、受管工作流版本、Simulator Profile 版本、Provider 摘要、测试资源与配方摘要、`expected_tests`、`checksum`、`reason_json` 缺项码）；`app/persistence/execution_schema.py` 增 `unified_16b_remote_executions`（`platform_remote_executions` / `platform_execution_receipts` / `platform_execution_leases`）。两条都进 `CHECKPOINTED` 台账，因此《P1》记录的逐语句 DDL 崩溃注入、幂等重入、形状漂移 fail-closed 自动覆盖它们。执行侧唯一约束写死在库里：`UNIQUE(attempt_id)`（超时后必须先 reconcile 同一条记录，不许因为「没收到回复」就再建一个作业）、`UNIQUE(provider_version_id, remote_job_id)`（两个 attempt 共用一个远程作业会让证据归属变成猜测）；回执只存摘要与脱敏正文，凭据、原始 header、任意远程 artifact URL 一律不落库。
- Run 完整输入（`app/workflow/unified/input_pin.py` + `input_pin_store.py`）：`pin_managed_run` 在 Run 创建事务内冻结投影，权威行仍在各自表里（只冻结、不复制真相，读回时与登记摘要逐字比对，不符即 `ArtifactIntegrityError`）。未绑定 Task/Plan 的入口（旧 Job 兼容口、回归派发）也必须留下 pin 行，`source='unbound'` 且 Plan 侧字段全空，缺哪些维度用机器码 `reasons` 写死，允许的码由 `UNBOUND_REASONS` 白名单固定；`missing_dimensions()` 只报事实、不构成通过判定。统一执行侧提交前按 Run 的冻结输入把阶段图算回来，装配缺失直接 `ConfigurationError`，不静默退回服务端写死的模板。
- 画布 DAG → 可调度阶段图（`app/workflow/unified/published.py::compile_published_workflow`）：同一发布版本 + 同一冻结输入永远编译出同一阶段图，`plan_sha256` 让发布器能复验存储的阶段没被改写。三道闸写死在编译期：`RUNNER_RECIPES`（本构建真正带容器 runner 的阶段才进得来）、`PARSER_BY_STAGE`（每个阶段必须点名一个真实存在的原生 parser：`verilator-lint-report` / `cocotb-results-xml` / `sby-native-status` / `yosys-synthesis-report` / `netlistsvg-render`）、`DESIGN_SCOPED_PARSERS`（`sby-native-status` 只对 `fifo` 成立，换个 top 编译时就拒，不等运行时）；编排节点（analysis / agent_debug / rtl_patch / reverification）本轮统一执行器未接通 → 明确拒绝，不静默丢弃后声称等价。客户端写在节点里的 argv / 镜像 / 路径一律不参与。
- Provider（`provider_models.py` / `provider_store.py` / `provider_service.py`）：登记、探测、许可、仿真四件事用类型固化成互不越界的四层事实 —— `ProbeFindings` 的 `reachable` / `protocol_ok` / `auth_ok` / `tools` 逐层依赖（「连不上却报告已认证」在构造期就 `ValidationError`），能力只能来自 discovery 回填 + 管理员批准（`vendor` 只是候选品牌，必须被 `observed_vendor` 印证）；`ran_simulation` 被钉死为 `False`，协议层能给出的最好结论只是「拿到了可解析的原生报告」；`endpoint` 必须等于一条已批准网关端点的目标 URI，SSRF 判定仍在 `ProtocolGateway` 单点做；`secret_ref` 只是 `CDA_SECRET_*` 引用，从不接受也不回显凭据物料。版本行与探测行只追加/终态化，迟到结果不得覆写已终结探测；`running` 行在读取时回收成 `lost`。
- typed receipts 与执行身份（`app/verification/execution_models.py` / `execution_store.py` / `execution_service.py`）：`ExecutionReceipt` 是判别联合而不是塞满可空字段的大字典 —— `LocalContainerReceipt` 必须带真实容器身份（`container_execution_id` / `image_id` / `command_key` / `trace_sha256`，只能来自已落库的容器台账），`RemoteProviderReceipt` 必须带 provider 版本 + `remote_job_id` + `input_digest`，两类在构造期就无法互相冒充。终态不可回退（`succeeded` / `failed` / `cancelled` / `lost`），迟到结果只能作为新回执追加；`uncertain` 是一等状态：提交超时既不算失败也不算成功，必须先按幂等键回查，回查无定论就一直留在 `uncertain`。本域**没有 PASS**，执行结论仍只来自 `results_xml` 解析。
- API（10 个新 IDE v1 端点）：`app/api/v3/ide_providers.py` 9 个（列表 / 详情 / 版本列表 / 登记 201 / `connection-tests` **202 + 轮询列表 + 单读** / approve / 启停）+ `app/api/v3/unified_runs.py` 的 `GET …/runs/{id}/input-pin`。`connection-tests` 强制 `Idempotency-Key`（探测行主键是 uuid，没幂等键时客户端重试就是两次真实网络往返）；202 只表示「探测已受理」，绝不表示连通；`facts.simulation_passed` 在类型层面恒为 `false`。provider 的数据作用域在项目、鉴权按工作区判（更深的门），反过来做会让同一端点在每个工作区变成一个新身份。
- 商业与远程降级（`app/tools/eda/commercial.py` / `remote_adapter.py` / `mcp_backend.py`）：VCS / Xcelium / Questa 目录在位但本机探测恒 `NOT_INSTALLED`；`RemoteEDAAdapter` 七方法（discover/submit/query/cancel/logs/collect/recover）全部只经 `ProtocolGateway`，网络之外不做任何判定；`McpBridgeAdapter` 的结论必须带 `transport` 指纹（`scripted` 回放的 `capability_digest` 与 `http` 现场是两个值，归档不能拿回放冒充现场）。
- 验证资产（`examples/fifo/verification_packages/enhanced_v1/`）：八条已登记变异变换 + 四套 suite（可见 / 隐藏 × 基础 / 增强）。为让 golden 与变体真能进仿真，本窗口在 `rtl/fifo.sv` 做了**一处**抑制（见下方「红线 8 说明」），已登记的八条变换片段逐字节未动。

真实执行证据（本轮实测，数字只来自工具产生的报告文件）：

| 环节 | 真实结果 |
|---|---|
| 内置 FIFO Golden | `make verify` 的 fifo-verify：`rtl/fifo.sv`、seed `20261112`、visible `fifo_test` **7 tests / 0 failures / 0 skipped**、exit 0、`verdict=PASS`，`results.xml sha256:5419abf4bca628b4c48bcde31fd3beb0924b0c31cdaaee9aceb98589e4054d9d`，`cocotb.log` 同批归档，真实 `make` 执行 25.914s |
| 用户导入多文件 RTL + 独立测试包 | 3 文件（entry `rtl/fifo.sv` + `rtl/fifo_array.sv` + `rtl/fifo_defs.svh`），bundle digest `sha256:27ac66a9…`；**7/0/0、exit 0、verdict=PASS**，`results.xml sha256:8f10f16792e48dfe69a35e38644481bbe60fd90e0cfd8856b4572ccc4919ee88` |
| 反向对照（缺陷必须真失败） | 往同一导入 bundle 注入缺陷 → 该链路判 **FAILED**（`test_injected_defect_in_the_imported_bundle_fails_for_real`），证明 PASS 不是因为判定恒绿 |
| Lint | Verilator 5.050 `--lint-only -Wall -Wno-fatal` 跑三文件 bundle：exit 0、**errors 0 / warnings 0**、combined 输出 300 bytes、报告正文 313 bytes 首行 `exit_code=0`、调用 trace 两次 `['verilator.version','verilator.bundle_lint']`；示例 RTL（fifo / counter / async_fifo）同样 0/0 |
| Lint 反向对照 | 故意写坏的 `scratch/p4-lint-probe/unclean.sv` → **warnings=2**（`%Warning-WIDTHTRUNC …:9:14`、`%Warning-UNUSEDSIGNAL …:4:25`），证明计数来自工具输出而非硬编码 0 |
| 覆盖率 | 真实 `coverage.dat` 经 `verilator_coverage` 导出：总 **line 6/6、toggle 374/374**；逐文件 `fifo.sv` line 0/0 · toggle 44/44、`fifo_array.sv` line 4/4 · toggle 330/330、`fifo_defs.svh` line 2/2 · toggle 0/0（workspace `run-20261206T045917Z-e5b4d234351b4ae4ae89896c1b7b4a7b`） |
| 变异（enhanced-v1 八候选，真实 Verilator+Cocotb） | 公开报告 `p4mut-fifo/fifo_v2_mutation/v0001/mutation_report.json`：**`quality_status=evaluated`、`total 8`、`readable 8`、`killed 8`、`score 100.0`**；控制阶段 `status=PASSED`、`expected_suites 4 = completed_suites 4`、用例 6/7/3/3 且 failures 0；`bundle_digest sha256:4f90a75d…`、`specification_digest sha256:8eb94a67…`、`verification_digest sha256:c26cd2ab…`、`environment_digest sha256:fc28d52a…`、`plan_digest sha256:81fa5717…`；policy 是 `report-only`（`minimum_score=null`），`quality_passed` 如实为 `null`，不拿分数冒充门禁 |

八条候选的逐套件真实失败数（`failures/tests`，全部 KILLED，私有归档 `scratch/p4-mutation-store/private-mutation-0d980f2ac6a0428986c538fb03b1c28d`）：

| 候选 | `fifo_enhanced_test` | `fifo_test` | `fifo_enhanced_hidden_test` | `fifo_hidden_test` |
|---|---|---|---|---|
| m01 | 2/6 | 3/7 | 3/3 | 2/3 |
| m02 | 5/6 | 6/7 | 3/3 | 3/3 |
| m03 | 5/6 | 4/7 | 3/3 | 3/3 |
| m04 | 6/6 | 7/7 | 3/3 | 3/3 |
| m05 | 4/6 | 5/7 | 3/3 | 3/3 |
| m06 | 5/6 | 4/7 | 3/3 | 3/3 |
| m07 | 6/6 | 6/7 | 3/3 | 3/3 |
| m08 | 1/6 | 2/7 | 3/3 | 2/3 |

自动化验收逐条（计划第 269-270 行）：

| 要求 | 落点 |
|---|---|
| claim / lease / fence | `test_execution_service.py::test_takeover_bumps_fence_and_blocks_the_stale_worker`、`test_submit_refuses_stale_fence_before_any_write` + `test_eda_executions_mysql.py`（真库上租约接管把 fence 加一，旧持有者的 `advance` / `heartbeat` / `remote_job_id` 回写全部撞墙） |
| 取消与重试故障注入 | `test_execution_service.py` 的 `test_cancel_confirmed_closes_execution` / `test_cancel_not_confirmed_leaves_state_to_query` / `test_cancel_uncertain_marks_uncertain` / `test_cancel_on_terminal_is_refused_without_calling_bridge` / `test_cancel_exception_marks_uncertain`（桥说取消才算取消，说不清就留给 query） |
| remote timeout 的 uncertain outcome | `test_submit_timeout_with_empty_reconcile_is_safe_to_retry`、`test_submit_exception_is_uncertain_and_redacted`（异常正文里的凭据物料被脱敏后才落库） |
| 迟到结果 | `test_late_collect_after_terminal_appends_only`（终态只追加回执、不改状态）、`test_eda_executions_mysql.py::test_stale_probes_are_harvested_as_lost` |
| 原生报告坏样本 | `test_results_xml.py::test_broken_xml_is_rejected`、`test_enterprise_worker_p3.py::test_missing_or_invalid_xml_never_passes_even_exit_zero`（+ 符号链接/超限 XML 拒绝）、`test_cocotb_runner.py::test_zero_exit_without_results_xml_is_rejected` |
| SSRF / 凭据 | `test_protocols_e1.py` 的 SSRF 段（默认拒绝、私网仅显式例外、回环与元数据永不放行、DNS 重绑定）、`redact_secret` 与 `SecretValue` repr 掩码；P4 侧 `test_provider_service.py` 把 `EndpointDeniedError` 归成 `ProbeFailure.DENIED`、`test_remote_adapter.py` 拒绝伪造的认证层 |
| 对象 checksum | `test_collect_verifies_inline_checksum`、`test_approve_rejects_tampered_probe_body`、`test_execution_models.py::test_execution_readback_rejects_malformed_digests`、`test_draft_assets_mysql.py::test_remote_corruption_and_missing_objects_never_fall_back_to_valid_cache` |
| 画布 → 派发 → 发布全链 | `test_unified_published_dispatch_mysql.py`（真 MySQL：画布编译出的 DAG 提交、派发、发布，与固定模板 workflow 互不覆盖） |
| 缺失环境不冒充 | `test_p4_blocked_gates.py`（9 项）+ `test_p4_real_execution.py::test_missing_frontend_tools_report_not_installed` |

验证（本轮真实输出）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `make verify`（WSL，四阶段） | **exit 0**。lint：`uv tool run --offline ruff check app tests` → `All checks passed!`（0.4s）；strict：`python3 -m pytest tests -q -W error -p no:cacheprovider` → **2585 passed / 193 deselected in 1202.28s（0:20:02）**；fifo-verify：`scripts/run_fifo_sim.py --expected-tests 7` → **7/0/0 PASS**（28.8s）；p55-gate：确定性 **67 passed** + replay 12 runs → **门禁通过**（1270.1s） | `scratch/p4_make_verify.log` |
| `CDA_MUTATION_IT=1 pytest tests/integration/test_p4_real_mutation.py -m mutation_real` | **3 passed in 1394.48s（0:23:14）**，exit 0（04:55:12Z→05:18:56Z） | `scratch/mutation_it_run2.log`、`scratch/mutation_progress.sh` |
| `pytest tests/integration/test_p4_real_execution.py` | **5 passed in 89.43s** | `scratch/p4_exec_rerun.log` |
| `pytest tests/integration/test_p4_blocked_gates.py` | **9 passed in 15.97s** | 本轮终端输出 |
| `CDA_STORAGE_IT=1 pytest <七片 24 个 *_mysql.py> -m storage_docker`（WSL） | 最终 **187 passed / 0 failed**：m1 **21 passed** 169.55s、m2 **34 passed** 66.87s、m3 **33 passed**（9 + 单文件 24 passed 122.11s）、m4 **26 passed** 33.20s、m5 **29 passed** 174.70s、m6 **16 passed** 61.37s、m7 **28 passed** 80.32s | `scratch/p4_it_shards.out`、`p4_it_m1.log`、`p4_it_m3.log`、`p4_it_m3b.log`、`p4_it_m4.log` |
| `npm run typecheck` / `npm test -- --run` / `npm run build`（`web/`） | 通过（无错误输出） / **68 files / 686 tests passed** 33.37s / 成功 `built in 654ms`（仅既有 chunk 体积告警；P4 未改前端） | `scratch/p4_fe_gates.log` |
| `uv tool run --offline ruff check app tests` | **All checks passed** | `scratch/p4_make_verify.log` 的 lint 阶段 |

发现的真实缺陷（改的是产品代码，不是断言）：

- **失败窗口判读失败会否决整次真实执行**（`app/tools/eda/cocotb_runner.py`）：enhanced-v1 战役首跑 **3 failed**，八条候选全记 `INVALID / MUTATION_INVALID`、`exit_code=None`、`results_xml=None`，被拒归档里同一句「失败窗口无法判读，原始执行证据已保留」。真相是该运行**已经有完整干净的 `results.xml`**（离线用真实 `parse_results_xml` 复读：每条候选 tests 6/3、failures 1-6，无 `<error>`、classname 正确），只是 `failure_context.json` 的正文判读不了，而 runner 在 `assess_results_xml` 之前就把整次运行抛 `SimulationResultError` 作废 —— 失败运行的定罪证据因此整体丢失。修法照 `coverage_error` 的既有先例降级：新增 `SimulationRun.failure_window_error`，原始窗口文件仍归档、窗口不附上、记 reason code 并 `logger.warning`，**结论继续由 `results.xml` 决定**；不动任何断言、不改 RTL 资产。补 2 条用例锁死（`legacy-window` 不否决、`contract-window` 照常附上）。
- **画布 DAG 顶着 profile 名字登记会撞主键**（`app/workflow/unified/published.py`）：`platform_unified_workflows` 主键是 `(workflow_id, version)` 且全局唯一，沿用 profile 当身份时，同一部署里的第二张画布会撞进同一行、被判成「已登记其他定义」——不同 Design/Task 的 Run 互相打死。改为按阶段图内容摘要命名（`<profile-slug>-dag-<digest16>`），同一张图仍可幂等重登记，固定模板继续占用 profile 本身。
- **备份清单只盯 `platform_unified_` 前缀，看不见执行证据**（`app/persistence/unified_backup.py`）：`unified_14/15/16b` 引入的 `platform_verification_*`、`platform_simulator_*`、`platform_eda_provider_*`、`platform_run_input_pins`、`platform_remote_executions/receipts/leases` 都不带该前缀，漏进清单会让恢复演练看不见 Run 的冻结输入与执行回执；改为按迁移台账取「统一执行迁移」并依声明外键定恢复顺序（legacy 的 sessions / service tokens / LLM 配置 / 网关端点仍不属执行证据面，不导出）。
- 测试侧缺陷（非产品）：`test_p4_real_mutation.py::private_archive` 的 glob 同时命中 store 自己写的 `meta.json`，把元数据当成被摘要覆盖的证据正文读；改为只匹配 `<name>/v*/<name>.json` 并在 docstring 写明理由。

红线 8 说明（改了资产必须写理由并重跑基线）：`examples/fifo/verification_packages/enhanced_v1/rtl/fifo.sv` 第 10-15 行把 `WIDTHEXPAND` 在该模块作用域内降为非致命。理由是 golden 语义一字未动（`count` 仍是 `ADDR_BITS+1` 位，与 32 位 `integer` 比较在语法上必须零扩展），而 Verilator 5.050 默认把 `WIDTHEXPAND` 当致命错误（`%Error: Exiting due to 1 warning(s)`），不改这里 golden 与八条已登记变体都进不了仿真、拿不到任何 `results.xml`；八条变换片段被 precondition 要求逐字节精确匹配，无法在变体侧改，修正点只能落本文件；静态检查阶段仍用独立的 `-Wall -Wno-fatal` 报出位宽问题（本轮 lint 证据即来自该路径）。基线重跑：`make verify` strict 阶段 **2585 passed / 193 deselected**、fifo-verify **7/0/0**、变异战役 **3 passed**，均在此抑制存在的前提下完成。

边界（不得当作已完成能力）：

- **五类门禁 BLOCKED，依据是探测而不是推断**：`docs/p4-toolchain-probe-20261205.md` 实录本机与三个 `cda-eda` 镜像都缺 `sby` / `yosys` / `openroad` / `iverilog` / `sv2v`，商业仿真器本机不存在。Formal / Synthesis / Netlist / 演示后端（PPA、OpenROAD）/ 商业仿真（VCS、Xcelium、Questa）因此全部 `NOT_INSTALLED → BLOCKED`；`test_p4_blocked_gates.py` 那 9 项证明的是「缺工具时不伪造 status / metrics / SVG / netlist」，**不证明**这些阶段可用。补齐环境后必须先重跑探测命令、把新的真实输出追加进该文档，再解除对应门禁。
- **失败窗口的 schema 分裂未收敛**（本轮只做降级，未动设计）：`app/verification/packages/drivers.py::CycleBench.check` 写 `{"schema_version":1,"cycles":[{"cycle","inputs","observed"}]}`，而 `app/tools/eda/failure_window.py::FailureRecorder` 写契约形状（`visibility` / `source` / `failure_kind` / `samples` / `failure_cycle`），两者都自称 schema 1；`CycleBench` 的 `drive()` 预沿检查与 `step()` 后沿检查天然落在同一 cycle，违反 `FailureWindow`「cycle 严格递增唯一」的不变式；全仓库没有任何旧格式消费者，唯一读者 `load_failure_window` 只会拒。结果是增强套件的失败现场被归档但判读不了（`failure_window_error` 有记录、不静默），且 `app/regression/service.py:142-147` 对增强套件仍会抛异常。收敛要么改四种设计共用的 golden 驱动、要么改契约模型，属超出 P4 的设计决策，**记为已知缺口**。
- 变异报告的 `environment_known=false`、`simulation_pass=false`、`equivalence_proven=false`、`quality_passed=null` 是报告的真实字段，不是漏填：本策略是 report-only，且变异结论不得顶替仿真 PASS（红线 9），两类证据分别归档。
- `unified_16` / `unified_16b` 只落表与服务，未接生产库；所有数据库测试仍用一次性 MySQL/MinIO，不读取用户存储环境文件；历史 Run（迁移之前创建）读回「未固定 / 未登记」，不补写。
- 远程执行的现场链路只到「适配器 + 落库 + 回执 + 恢复查询」全部真实可用，但没有真实远程 EDA 端点可连：`connection-tests` 的 202→探测→`lost`/`failed` 生命周期用可注入的桥验证，`test_p4_blocked_gates.py::test_commercial_simulators_grant_nothing_without_a_bridge` 明确无桥时不授予任何能力。
- MySQL 集成现场有**两类独立的基建前提，本轮都被踩到**（结论：不是产品缺陷，但必须按证据说明，不能靠重跑蒙过去）。① **共享存储容器必须在位**：`test_run_store_mysql.py` 一类用例连的是 `make storage-up` 起的 `cda-storage-mysql`，首轮七片跑之前该容器已是 `Exited (127)`（`docker logs` 末尾停在 "ready for connections"、无优雅关闭记录），于是 m1/m4 大面积失败（合计 42 例失败）。A/B 取证：未起存储 → `exit=69`、**2 failed**（`scratch/p4_it_before.log`）；`docker compose --env-file docker/.env.storage -f docker/storage.compose.yml up -d mysql` 20s 转 healthy 后同一片 → **2 passed in 3.62s**（`scratch/p4_it_after.log`）。conftest 用退出码 69 表达「存储不可用」而不是 skip，正是为了不假装通过。② **隔离容器就绪窗口在串行建拆时会被压穿**（沿用《P3》记录）：`tests/support/unified_mysql.py::isolated_unified_mysql` 每个模块启拆一个 `mysql:8.4`，`_wait_for_mysql` 固定 60 次 × 1s；存储起来后重跑 m3，`test_ide_design_api_mysql.py` 24 例全在 setup 报 `INFRA_FAULT：隔离 MySQL 容器在 60 秒内未就绪`，而单文件独跑同一片 → **24 passed in 122.11s**，同时实测空闲机上手起同一个镜像到可连接只要 **8s**（`scratch/p4_it_m3_solo.sh`）——差的是争用而不是代码。**本轮没有放宽那个 60 秒窗口，也没有改任何断言**；七片仍按容器亲和度切分（`scratch/p4_it_shards.sh`），最终 187 passed / 0 failed。该边界仍因 `BLOCKERS.md` 处于 IDE 待审锁定状态而无法单独立条。
- `config/ide_acceptance.json` 的 23 组需求仍全部 `pending`：P4 的证据够写进 `PROGRESS.md`，但把 `state` 翻成 `passed` 需要按 `test_ide_baseline.py` 的要求同时给出 `automated_evidence` 与 `integration_evidence`，属最终验收会话的工作，本轮不擅自翻牌。

留痕：本轮四次误判都值得留下。① 变异战役首跑失败时，最容易的做法是把 `quality_status == "evaluated"` 断言放宽成 `in {"evaluated","unknown"}` —— 那正是红线禁止的方向，实际链路是「归档 reason code → `_rejected` 正文 → 窗口旧格式 → `FailureWindow` 拒绝 → runner 否决整次运行」，一路读到 `results.xml` 离线复读才定位。② 为取覆盖率数字，探针先按 `CoverageFile.file` 读字段名报 `AttributeError`（真实字段是 `source`），另一处按 `SimulationCounts.errors` 读也是猜的（该模型只有 tests / failures / skipped）——两处都改成读盘复用真实 parser，而不是再跑一次仿真凑数。③ Lint 的 `errors=0 warnings=0` 单独看毫无说服力（恒 0 也算绿），所以补了故意写坏 SV 的反向对照拿到 `warnings=2`。④ 分片脚本首版为了精简输出给每片加了 `| tail -6`，结果 42 例失败的细节被截掉，什么也定不了，只能整片重跑——取证日志必须完整落盘，汇总另行裁，于是定界脚本（`scratch/p4_it_retry.sh`）改成每片写独立 `.log`。另一次定界弯路：把「存储容器已在位」当默认前提，先怀疑产品回归，直到 `docker ps -a` 看见 `cda-storage-mysql` 是 `Exited (127)` 才改判基建；基础设施结论同样要拿 A/B 证据。工具坑：后台长任务在 `wsl bash -lc "… &"` 里会随会话退出被带走（日志也不落盘），改用工具的后台模式 + `tee` 才稳住 23 分钟战役；PowerShell 仍会打断内联 `for` / 引号 / 管道（本轮 `printf '%s ' \$d` 与 `/proc/<pid>/cmdline` 两次踩到，后又一次把 `| tail -30` 当成 PowerShell 命令解析），一律落 `scratch/*.sh`。探测脚本（只读、不进证据目录）：`scratch/mutation_entry_probe.sh`、`mutation_rejected_probe.sh`、`window_probe.sh`、`raw_xml_probe.sh`、`mutation_progress.sh`、`mutation_report_dump.sh`、`p4_numbers.sh`、`p4_numbers2.sh`、`p4_lint_numbers.sh`、`p4_lint_single.sh`、`p4_lint_control.sh`、`verify_probe.sh`、`p4_module_list.sh`、`p4_it_shards.sh`、`p4_it_retry.sh`、`p4_it_m3_solo.sh`、`p4_it_summary.sh`、`shards_why.sh`、`shards_tail.sh`、`p4_evidence_check.sh`。本轮未执行浏览器、商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

收口卫生与可回查自检：P4 小节里每一个引用路径都过了一遍存在性检查（`scratch/p4_evidence_check.sh`），`scratch/p4_make_verify.log` 里的 `All checks passed!`、`2585 passed, 193 deselected in 1202.28s (0:20:02)`、`tests=7 failures=0 verdict=PASS` 与 `results_checksum sha256:5419abf4…` 逐字对得上正文。会话结束时 `docker ps -a` 只剩两个 healthy 存储容器（`cda-storage-mysql` / `cda-storage-minio`，有意保留给后续使用）与 5 个历史 `Exited (255)` 容器，无孤儿 `pytest` / `verilator` / `make` 进程；集成用例自己启拆的隔离容器已全部回收。**本轮未删除任何 scratch 运行目录**：`docs/scratch-retention.md` §清理入口写死了「实际操作必须逐项 `--run-id` 并得用户批准、禁止通配符与全量 apply」，所以只刷新盘点数字（见下方《仓库瘦身审计》），不用命令删文件。

## P2 集成证据（真实统一实例 + 真实浏览器会话）

计划第 260 行「浏览器使用真实后端创建项目/设计……记录截图和操作证据」本轮部分补齐。环境全部实测（不是推断）：存储容器 `cda-storage-mysql` / minio → v3 隔离统一实例 `127.0.0.1:8101`（一次性库 `cda_unified_scratch_23d021d9e052`，PID 2176）→ 同源边缘 `127.0.0.1:8100`（`scripts/serve_web.py --dist web/dist`，PID 1601）→ 登录复用既有开发者账号 **xtp111**（不新建账号、不碰口令）。匿名 `GET /api/v3/health` 200、`GET …/designs` 401，证明统一 IDE 路由只装配在该隔离实例上（实时库名不满足 `cda_unified_scratch_<12hex>` 条件，见 `app/api/v3/app.py:314`）。

真实产物（均可回查）：

| 环节 | 真实结果 |
|---|---|
| 模板建 Design | design `80eb7ec2690c4218a39a5635288ba599`，key `p2_fifo_viewer`，top `fifo`，来源 `registry:fifo:legacy`，`created_by user:local-admin · 2026/12/5 00:49:31`；Overview 直接回显 `rtl/fifo.sv 2590 bytes sha256:f14bb4da…`、source draft v0 `sha256:5e2ec7c5…`、structure draft v0 `sha256:fd760df4…` |
| Revision 1 | `aa674f798b7d4eccbba87712943ca6e1`，parent none，1 file，snapshot `sha256:6a5aa5f457e1a7f50cfb18b9823ee3c5739ce32267947684d50da15b597727d8`（`POST D/revisions` 201） |
| ZIP 导入 | `POST D/imports` **201**（session `c6ee354fd112480d8c52f9110f8866c1`）；预览如实给出 archive `sha256:8b89d922…` / 2808 bytes unpacked / `rtl/fifo.sv 2741 bytes sha256:8824af9a…` + `rtl/p2_defs.svh 67 bytes sha256:94dedf36…`，并提示「存在同名冲突，应用默认拒绝覆盖；需要显式 overwrite=true」；勾选后 `POST D/imports/{id}/apply` **200** → 「Applied 2 file(s). Source draft is now v1.」 |
| Revision 2 | `9581de2cb3cc48aa9957d98737328e62`，parent `aa674f79…`，2 files 2808 bytes，snapshot `sha256:d2282470ab48c22117ef66f1e5668b4c09572a92cb688e49fe709d633077fc38` |
| Revision 列表 | 「2 of 2 revision(s) loaded.」（签名游标，`CDA_IDE_CURSOR_KEY` 已补） |
| 服务端 diff | hunks 真实：`@@ -1,3 +1,5 @@`（2 增）、`@@ -9,10 +11,9 @@`（1 删 1 改），行尾 `\r` 原样可见 |
| Monaco 并排 Diff | 点 Compare side by side 后 `.monaco-diff-editor` 真实挂载（670×460），`.editor.original` / `.editor.modified` / `original-in-monaco-diff-editor` / `modified-in-monaco-diff-editor` 四容器齐备；console 0 error / 0 warn |
| 结构画布 | `canvas.blocks-canvas` 690×371；合成 pointerdown/up 落一个 register 块（id `m1`，端口 d/clk/rst/q，2 warnings）；导入 `scratch/p2-import/p2-diagram.json` → staged 面板 → 勾选替换 → Apply → 2 blocks · 1 net（`reg_a.q → reg_b.d`）；Save → 「Saved structure draft v1. Semantic sha256:c395cb879bc2cc76ee608fafff640a5e354329aab05554ddddf2375f0729a7ec.」 |
| dirty 守卫 | 有未保存改动时点侧栏 Runs：URL 不变、`.unsaved-guard`（`role="alertdialog"`）弹条出现，文案「Unsaved local edits / Opening /workspaces/local/default/dev/runs discards the unsaved canvas edits. / Keep editing / Discard and continue」；Keep editing 后弹条消失、仍在 /canvas、2 blocks 未丢 |

### 发现并修复的真实缺陷：页内 Reload 不重新播种

- **现象**：在画布页内导入并 Save 到 structure draft v1 后点「Reload from server」，顶部 chip 已是 v1，但画布变成 **0 blocks · 0 nets**、提示回到「Saved through v0.」；整页重新进入则正确还原。服务端数据完好（同会话 `GET …/structure/draft` 200，`blocks = [b_reg_a, b_reg_b]`、`nets = [n_ab]`）——**不是数据丢失，是展示层读到了旧缓存**。
- **根因**：`reload()` 只把 `epoch` 加一，而点击那一轮渲染里 `seed` 仍是**上一次**读数（页内 Save 不刷新 `loaded.data`），编辑器按旧草稿（v0 空文档）重新播种；新读数到达时 `editorEpoch` 已不再变化，永远不再重播种。
- **影响面**：不仅限于 Save 后——只要两次读数不同（他人写入、导入后未刷页）就会发生 Reload 后画面不变；用户看到「服务端的当前草稿」与实际画布不一致，容易误读为改动被丢。
- **修复**：`web/src/pages/DesignCanvasPage.tsx` 的 `editorEpoch` 加上服务端读数身份（`seed.version:seed.checksum`）；`epoch` 仍然保留，否则「服务端内容未变但本地有未保存改动」时 Reload 不再兑现「丢弃本地改动」。
- **验证**：新增用例 “re-seeds the canvas from the refetched draft after Reload”（并断重新播种后必须带走新 ETag，否则下一次保存会拿着已作废的 `If-Match` 去撞 412）。**反向对照**：把修复行临时还原后同一用例 **failed**（`canvasReady` 等不到 producer，即画布仍空），证明用例真能抓住该缺陷而非恒绿；随后已恢复修复行。

验证（本轮真实输出）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `npm run typecheck`（`web/`） | 通过（无错误输出） | `out/gate-typecheck.txt`，exit 0 |
| `npm test -- --run` / `npx vitest run`（`web/`） | **61 files / 572 tests passed**，37.52s（571 → 572） | `out/gate-vitest.txt`，exit 0 |
| `npx vitest run src/pages/DesignCanvasPage.test.tsx -t "re-seeds"` | **1 passed / 21 skipped**，180ms | `out/vitest-reload.txt` |
| 同用例 × 未修复代码 | **1 failed**（反向对照，仅临时改一行、已恢复） | `out/vitest-reload-buggy.txt` |
| `npm run build`（`web/`） | 成功，848 modules transformed、`built in 757ms`；`main-tkQVWSVA.js` 537.11 kB、`CodeDiff-lb8QmcxX.js` 2.24 kB；仅既有 chunk 体积告警 | `out/gate-build.txt`；边缘 8100 已在托管该哈希（`curl` index.html 比对一致） |
| ruff / pytest | **本轮未重跑** —— 只改 `web/` 与文档，`app/`、`tests/` 无变动；上一轮记录见《dirty 守卫》小节 | — |

未取证（必须说清的边界）：

- **本节取证到此为止，由用户裁定定性（2026-12-06）**：原话「p2 不需要收集证据了，我检查过正常的，你直接到 p3 再继续」。因此下面几条**不再计划补齐**：像素级目视确认由用户本人完成，Agent 侧不声称自己「看过」，也不把上面表格里的 DOM / 尺寸 / 状态码结论改写成「已看屏验收」。本来要做的两件事（本机 Chrome+CDP 重跑像素取证、为该边界单立 `BLOCKER-015`）因此取消，`BLOCKERS.md` 也没写那一条；P3/P4 全程未改 `web/`（P4 的前端三门禁只是重跑既有 68 文件 / 686 项），所以本轮定性不会使上面的展示层结论失效。仍成立的限制：Reload 不重新播种那个真实缺陷是在这一轮浏览器操作里发现的，已修并有回归用例（见上）。
- **截图只拿到一张**：`artifacts/p2-ide-02-design-overview.png`（Overview 真实回显）。后续 `take_screenshot` 均返回 `NATIVE_BROWSER_VIEWPORT_UNAVAILABLE … visible=false, attached=false, cdpAttached=true, visibilityState=hidden`，请用户切前台后复查仍 hidden，最后 browser-use MCP 通道整体断开（`list_pages` 也返回 transport error）。因此 **Monaco 并排两侧的逐行外观、diff 行着色、画布渲染观感仍未经像素级确认**；上表结论全部来自 DOM 查询、尺寸读数与网络状态码，不宣称「看过」。后端 8100/8101 本轮结束时仍在 200。
- hidden 状态下 Monaco 不做绘制（`.view-line` 只 2 条、`.margin-view-overlays` 子节点 0）——**不能据此判定渲染缺陷**，也不能据此宣称已渲染完成。
- 编辑器内输入无法自动化：`textarea.ime-text-area` 为 `readonly=true`（Monaco 走 EditContext 输入通道），CDP 合成键事件进不了 model（`Control+End` / `Enter` / `x` 均无效，状态仍 Saved），`fill`/`click` 作用于 Monaco 容器或 `<canvas>` 会 5000ms 超时。这是自动化链路限制，不是应用缺陷：`RtlEditor.tsx` 传的是 `readOnly={disabled}`，而 `disabled = !canManage || revisionId !== ""` 在本轮为 false，编辑器本可写。本轮改用 ZIP 导入与画布 JSON 导入产生真实内容改动，**Files 页的编辑态 dirty 链未走浏览器**。
- `Discard and continue` 分支未走浏览器（弹条后通道断开），仅由 `DesignCanvasPage.test.tsx` “asks before leaving the canvas with unsaved edits” 覆盖。

留痕：本轮两次误读都是**同一个 `evaluate_script` 里触发事件后立即读 DOM**——React 尚未 flush，于是把「已生效」读成 0 blocks / guard 仍在，下一次调用重读才正常；这不是页面缺陷。对比表单初次填写把 Base 与 Compare 都选成了 Rev 2（改用显式 revision id 重设）。ZIP 脚本首版用 `read_text` 触发 universal newlines，把基线 CRLF 归一成 LF 会让并排 diff 整篇变红 —— 改为 `open(newline="")` + 按基线行尾拼接，并用「本地基线 raw sha256 == 服务端 draft 摘要 `f14bb4da…`」反向证明字节一致；临时脚本与素材留在 `scratch/tools/prep_import_zip.sh`、`scratch/p2-import/`（已 gitignore，不进证据目录）。本轮未执行商业 EDA、live Agent、生产迁移/恢复、性能/soak 或最终验收。

## 历史范围状态（不代表新双画布目标已完成）

| 领域 | 状态 | 说明 |
|---|---|---|
| 基础工程与 FIFO 真仿真 | 已完成 | Verilator + Cocotb，原生 `results.xml` 计数判定 |
| LLM record / replay 与自动 Debug | 已完成 | 四个固定缺陷样本有真实修复与回归记录 |
| 覆盖率与变异测试 | 已完成 | 结论只来自工具报告；变异语料与私有工作区忽略入库 |
| 设计阶梯 | 已完成 | FIFO、async_fifo、APB、UART、SPI、AXI-Lite 已有真实 Verilator 证据 |
| 形式 / 综合 / 网表 / 后端 | 部分完成 | 代码与契约已实现；本机工具缺失，不能声明端到端 PASS |
| 波形、失败现场与 Regression | 已完成 | 原生报告、波形、固定基线与版本化下载已接通 |
| MySQL / MinIO 持久化 | 已完成 | 元数据与字节分层；启动只校验 schema，不隐式迁移 |
| 企业 API、Scope 与鉴权 | 部分完成 | `local_token` 已通过真实浏览器登录与数据库活跃会话核验；真实 OIDC IdP 仍受阻 |
| 独立 Worker 与分布式恢复 | 已完成 | 真实 Docker、双 Worker 失联、fence 与旧 Attempt 隔离发布已验收 |
| Design / Revision / Diff | 已完成 | 服务端 Draft CAS、不可变 Revision、恢复、文件索引与 Diff |
| Verification Task / Plan | 已完成 | 一个 Design 多个 Task，每个 Task 多个不可变 Plan 与多次 Run |
| Workspace Canvas | 已完成 | 阶段 A–F 已完成产品外壳、Design 工作台、Verify、All Runs、独立 Reports、Settings 与旧代码清理 |
| 历史产物清理 | 部分完成 | dry-run 773 个候选 / 590.08 MiB；首批批准的 620 个 simulation 已删除，153 个未批准候选保留；后续批次仍待逐项授权 |
| 旧 v2 工作流 | 前端入口已移除 | 活动 Router、Sidebar、TopBar、WorkspaceFlow 不再 import v2 页面或 client；旧路径显示迁移说明，不请求 `/v2/*`。Vite 不代理 `/v2`；静态服务可选旧消费者代理与后端 compat_v2 保持独立，历史数据未修改 |
| 仓库文档精简 | 已完成 | README、根 PROGRESS 与 `docs/progress.md` 已去重；本地链接校验通过，历史细节转 Git 追溯 |

## 最近真实验收基线

| 日期 | 范围 | 真实结果 | 证据 / 备注 |
|---|---|---|---|
| 2026-11-23 | v3 产品化前端阶段 F：旧代码清理、文档与真实验收 | 前端 **47 文件 / 432 项通过**；typecheck/build 通过；WSL 后端单元 **1891 passed**；Ruff 通过；隔离统一实例端到端 **PASS（7/0/0）**；浏览器主流程、720px 窄屏与 Providers 正则复验通过 | 旧 v2 client/Provider/TokenGate、页面、Run 查看器及专用组件已清理；生产入口可达 103 个模块，活动源码旧导航命名、v2 import 与 `/v2/` 调用为 0；`scratch/unified-live-74fb7cc82dfe/e2e-verification.json`（run `61420b10d2b444d8a88757af615ac37b`，XML `sha256:2283f633…`）；12 张截图 `artifacts/v3-product-phase-f-01…12…png`；Providers 5 个标识字段通过浏览器 `v` 模式编译，非法值 `checkValidity()=false`，console error 0 |
| 2026-11-23 | v3 产品化前端阶段 E：Settings 信息架构与管理 UI | 前端 **80 文件 / 694 项通过**；typecheck/build 通过；后端单元 **1891 passed**；Ruff 通过；真实实例 `/api/v3/health` 200（auth=none）、`/api/v3/spaces` 返回 3 个授权空间、`/settings/providers` 返回 200；该实例 workflow-profiles 为 404、Registry 返回 0 条 | Profiles/Providers/Access/Model 四路由拆分；Workflow Profiles 与 Registered Tools 分栏；Registry 创建、追加不可变 Revision、启停/Tombstone 使用真实 API；健康仅展示服务端回报、来源、TTL 与过期状态；Test Connection 明确禁用；Viewer 与 auth=none 只读；未修改后端契约、数据库或 compat_v2；真实浏览器验收留待阶段 F |
| 2026-11-23 | v3 产品化前端阶段 D：独立 Reports 与 ReportView | 前端 **79 文件 / 683 项通过**；typecheck/build 通过；后端单元 **1891 passed**；Ruff 通过；活动源码旧导航命名、v2 import 与 `/v2/` 调用扫描为 0 | Reports 仅合并 `manifest != null` 的真实记录并按 Run 去重；Report 复用 Run 加载与 pinned Manifest；Status/Diagnostics/Results/Artifacts 分层；XML 可读视图与下载均校验 checksum；BLOCKED、无 manifest、无 waveform/coverage、Viewer 只读与 503 状态有测试；未伪造 Testcase/Assertion 明细 |
| 2026-12-03 | v3 产品化前端阶段 C：Verify 与 All Runs | 前端 **79 文件 / 678 项通过**；typecheck/build 通过；后端单元 **1891 passed**；Ruff 通过 | Verify 固定不可变 Revision/Plan；All Runs 关联真实 Design 并提供客户端搜索、State/Design/Workflow 筛选与时间/时长/状态排序；明确最多 100 条、无服务端分页；404/503 显示能力未启用，403/409 有明确状态 |
| 2026-12-03 | v3 产品化前端阶段 B：Design 工作台 | 前端 **78 文件 / 670 项通过**；`npm run typecheck`、`npm run build` 通过 | 文件树、RTL/Diagram、Inspector、Problems、Revision History 与 Design Runs 接入同一 Draft；保留 CAS 409 本地修改、显式恢复确认、幂等提交与 viewer 只读；侧面板按需挂载 |
| 2026-12-03 | v3 产品化前端阶段 A：外壳与路由 | 前端 **76 文件 / 664 项通过**；`npm run typecheck`、`npm run build` 通过；活动源码扫描旧导航命名、v2 页面 import 与 `/v2/` 调用均为 0 | `/`、`/workspaces` → `/projects`；三组导航 Workspace / Verification / Settings；顶栏只保留品牌、工作区切换与用户菜单；旧 `/canvas`、`/canvas/legacy`、`/runs/new`、`/artifacts` 显示迁移说明；401/503 有明确状态 |
| 2026-12-02 | 隔离统一执行实例：v3 Runs/Results 真实接通 | 一次性 MySQL+MinIO+v3+Worker 常驻实例受管仿真 **PASS（7/0/0）**；`probe_unified_routes` 期望 7/7 路由装配、总路由 108；浏览器登录 → Runs 见 PASSED → Run 详情 `results_xml_verified` + 7/0/0 + 可下载 manifest/results.xml；前端 **75 文件 / 668 项**（含 TokenGate 修复 2 例）、typecheck/build 通过 | 证据 `scratch/unified-live-953fcd676029/e2e-verification.json`（run `7b23f80f46c74ac3b941a971785f8347`、results.xml `sha256:e4dff9f1…`）；截图 `artifacts/accept-step*.png`；实时 `cda_test`/`cda_main`/现有桶未写一个字节，未用全局 prune |
| 2026-12-02 | 前端流程收口：v3 工作区提为主入口 | 前端 **75 文件 / 666 项通过**（`npm test`）；`npm run typecheck` 与 `npm run build` 通过（built in 704ms）；后端本轮未改动 | 侧栏拆成 Workspace（v3）/ Legacy console（v2）/ Enterprise / Settings 四组；新增 `web/src/lib/workspaceLink.ts` 与 5 个用例，`SidebarNav.test.tsx` 由 3 例扩到 7 例；Canvas 入口直达最近打开的设计画布 |
| 2026-12-01 | v3 图 → RTL 候选 + 控制台恢复收口 | 后端单元 **1891 passed / 0 failed**（`pytest tests/unit`，104.88s）；`ruff check app tests` → `All checks passed!`；前端 **74 文件 / 657 项通过**（`npm test`），`npm run typecheck` 与 `npm run build` 通过 | 新增 `app/design/diagram_rtl.py` 与 `POST /api/v3/workspaces/{t}/{p}/{w}/designs/{id}/generate`；新增后端用例 17 个（`test_diagram_rtl.py` 12 + `test_diagram_api_v3.py` 5）、前端用例 6 个（`GenerateRtlPanel.test.tsx`）；同轮修复 20 个既有失败 |
| 2026-12-01 | 旧 v2 退役阶段 4b（删除旧执行源码） | 全量 pytest **1943 passed / 53 deselected / 0 failed**（`EDA_DOCKER_IMAGE=cda-eda:6.9`，1220.10s，退出码 0）；`ruff check app tests` 与 `ruff check tests` 均 `All checks passed!`；collection **1943/1996 collected，0 errors**；真实启动 smoke **PASS**：v3 `/api/v3/health` 200（`version=0.3.0`、`mode=enterprise`、`auth=none`、`storage_backend=minio+mysql`、`legacy_api=false`）、边缘 `/api/v3/health` 200、边缘 `/v2/runs` 410 且 body `code=V2_API_RETIRED` | 删除 `app/api/v2` 7 个源文件、`app/workflow/v2` 16 个源文件、17 个测试文件，并在 6 个测试文件内删除仅属旧链的用例；未注入镜像的基线为 `4 failed / 1939 passed`，4 例均已定位为环境或白名单问题并单独复验（3 个 docker 用例带镜像 → `3 passed in 162.91s`；隐藏路径白名单更新后 → `5 passed`），fail-closed 设计未弱化。smoke 脚本 `scratch/p4b-v3-smoke.sh`（:18001 v3 + :18080 边缘）；未配置 `CDA_UNIFIED_SCRATCH_IMAGE_ID` 时 v3 内部 `/v2/runs` 为 404（兼容路由不装配），属预期 |
| 2026-11-30 | 旧 v2 退役阶段 0 | 独立 scratch 统一 API → Worker → Docker → Cocotb → 原生 XML **PASS（7/0/0）**；当时历史映射 **BLOCKED（0/18 合格）** | runtime 证据 `scratch/v2-retirement-phase0-runtime-c59b2492bebd/verification.json`；历史证据 `scratch/v2-retirement-phase0-history-candidates-verified.json`，见 `BLOCKER-011`（已关闭，实时映射改由合格归档完成） |
| 2026-11-30 | 旧 v2 退役阶段 0 本地归档 | 真实归档 18 Artifact / 114,924 bytes 导入随机 scratch；visible **7/0/0**、hidden **3/0/0**；ledger 回填与 v3 原生读取、公开/viewer 下载、私有证据拒绝均 **PASS** | 证据 `scratch/v2-retirement-phase0-archive-import-c7575d5ec0bd/verification.json`，SHA-256 `8110ecc7f4c6d83538b50bd72dfb9de1efea210f0325194f2bfa50ac685922e4`；仅验证隔离副本，不代表实时 `cda_test` 已映射 |
| 2026-11-30 | 旧 v2 退役阶段 0 收口（实时迁移前） | 汇总 **BLOCKED / PARTIAL_BLOCKED**；定向 **23 passed**；隔离归档导入 PASS；JSON 解析与 diff check **PASS** | 汇总证据 `scratch/v2-retirement-phase0-verification.json`，SHA-256 `0b0da2e1779e31aca021a9ba637ea027ca79ded4d15045f6a7ce0ce8b42b9b72`；生成于实时迁移之前，实时历史映射随后已关闭 |
| 2026-11-30 | 旧 v2 退役阶段 0 实时迁移前置 | 用户已批准实时 test 迁移；只读守卫探测实际退出码 1：`cda_test` 被拒绝，scratch 正例退出码 0 | `require_unified_scratch_name()` 只允许 SCRATCH profile 与 `cda_unified_scratch_<12hex>`；登记 `BLOCKER-013`，未写实时数据库或 MinIO |
| 2026-11-30 | 旧 v2 退役阶段 0 实时迁移代码 | 受控 test schema 入口完成；定向 **43 passed**、真实 scratch MySQL **1 passed**、相关历史/退役 **20 passed**；Ruff 与 diff check PASS | 仅精确 `test/cda_test` 且显式确认时允许追加统一 DDL；`main`、非精确 test 与 scratch 边界不变；`BLOCKER-013` CLOSED，未写实时库 |
| 2026-11-30 | 实时存储恢复 | MySQL 已从 Ubuntu 原数据目录恢复；`schema-verify --profile test` PASS，18 个历史 Run（9 PASSED / 9 BLOCKED）恢复 | 根因是 PowerShell 启动 Compose 时 `/home/aw/...` 被 Docker Desktop 解释到自身发行版；改由 WSL 执行后挂载正确。冷备份 SHA-256 `d22dbd4e17321c890c0502c5bb396b4e8f1236e1362b991d2c0cf736a654c720`，含私钥，仅限本机敏感备份 |
| 2026-11-30 | 旧 v2 退役阶段 0 正式备份诊断 | 正式 `unified-backup` **fail-closed**；596 个 Artifact 中 26 个对象不一致，全部为既有测试篡改字节；17 个被孤儿索引行引用 | 18 个历史 Run 的 18 个报告 Artifact 共 1,422 bytes 且字节完整；坏对象不在历史 Run 上，但整库备份仍不合格。证据 `scratch/v2-retirement-phase0-live-artifact-diagnosis.json`，SHA-256 `0fecb08202e1490debfea57da257cd928918f52ed03f1898342ecdc95149f83a`；登记 `BLOCKER-014`，未应用 schema 或导入归档 |
| 2026-11-30 | 实时存储字节级冷备份 | 用户批准后停止 MySQL/MinIO，生成只读源目录冷备份；SHA-256 校验两项均 OK，容器重启后 healthy | `scratch/storage-cold-20261130T155639Z/`；MySQL `504e069462c51c584b3bb7e6126905ce19be0c0b259e74dc80c1c6ab067b796b`，MinIO `7c95fa36625a2f6613b4a25017ccb4140767992340b7e557094d5c2b5c61a41f`。仅作为回滚证据，26 个坏对象原样保留；`BLOCKER-014` 迁移阻塞 CLOSED，完整性缺陷作为残留风险保留 |
| 2026-11-30 | 旧 v2 退役阶段 0 实时 test 迁移 | 真实归档导入 live `cda_test` / `cda-artifacts-test`：`platform_runs` 18→19、`artifacts` 596→614、`platform_legacy_runs` 0→1、`platform_unified_history` 0→1，`platform_unified_checkpoints` 保持 0；v3 原生详情 / 报告 / 列表 / 固定版本下载均 200，匿名 401，hidden、私有报告、ZIP、错误版本与不可见 scope 均 fail closed | 证据 `scratch/v2-retirement-phase0-live-import-8483d64a01d8/verification.json`；先决字节级冷备份 SHA-256 两项校验 OK；未启用 unified runtime、未写 checkpoint、未改写历史字节 |
| 2026-11-30 | 旧 v2 退役阶段 0 消费者盘点 | 仓库内扫描 **PASS**：运行时活跃 `/v2` 字面量 0、新鲜构建 `/v2` 0；前端 **73 文件 / 652 项**、typecheck/build、后端定向 **15 passed** | 证据 `scratch/v2-retirement-phase0-consumers-confirm.json`，SHA-256 `c97bc555fad9a7b11a1c026540d1716a10b7efc9f262320220aa2dae3b0c1e23`；仓库外四项已由用户确认无旧依赖或已迁移，410 与代理拆除仍未执行 |
| 2026-11-30 | 旧 v2 退役阶段 3 | 后端定向 **52 passed**；前端 **73 文件 / 652 项**、typecheck、build、Ruff 通过；构建产物 `/v2/` 调用为 0 | v3 原生历史路由与显式 Scope 映射已验收；410、代理拆除和旧执行链删除未执行，证据在 `scratch/v2-retirement-phase3-verification.json` |
| 2026-12-01 | 旧 v2 退役阶段 4a | 后端定向 **14 + 57 passed**、真实集成 **8 passed**；前端 **73 文件 / 652 项**、typecheck/build、Ruff 通过；真实 8099 同源入口 `/v2` 五个 GET 路径 + POST + HEAD 全 **410 `V2_API_RETIRED`**，`/api/v3/health` **200**（`minio+mysql`、`legacy_api=false`），`/` **200 HTML**；构建产物 `/v2` 调用 **0**、`/api/v3` 31 | 证据 `scratch/v2-retirement-phase4a-verification.json`，SHA-256 `23a7dbf81392afdb3249603be97cfd684ac1d30cd782262ab9d381d67539abc2`；探测原文 `scratch/v2-retire-410-probe.txt`，SHA-256 `c4394fd87edb9382c48b5795e3b402fbd520ca27a7bef3f320b0ae2784eef9a3`；旧执行源码与历史数据未删除 |
| 2026-12-01 | `BLOCKER-014` 受控修复 | 两个篡改测试在覆盖前保存权威字节、`finally` 写回，`_purge` 增删 `platform_design_files`；历史 **26** 个坏对象按 fixture 原字节修复（拒绝 0），**126** 个孤儿索引行清理（余 4 行属现存 Design）；修复后诊断 626/626 → 完整集成 652/652 → 修复后复跑两例 658/658，三次不一致均为 **0**、sidecar 全有效；真实全量备份两次 **PASS**（修复当时 1,304 对象；幂等复跑后 **1,316** 对象、`verify_matches=true`）；孤儿索引行复核 **0** | 证据 `scratch/tamper-object-repair-result.json`（SHA-256 `75956c146ee4e85c05aee046fb6565a7fde927996f65d46eac2fbc97a937ff40`）、`scratch/design-files-orphan-purge-result.json`（SHA-256 `520645dcd27be789728bb058f25b8c6ab9c455d3181195f0967af7f3e77a731e`）、`scratch/v2-retirement-phase0-live-artifact-diagnosis.json`（SHA-256 `7351ab7caaff01b01588eadf637761235a7448253e14aea67286f06c49f43032`）、`scratch/design-files-orphan-probe.json`（SHA-256 `61baa9c877727aad47cacaba6dffef5dea118f9f5d121e5176a40d0efe75609a`）；终态备份目录 `scratch/backup-check-test-postfix-20261201T125114Z`，manifest SHA-256 `5fa77cb53ef222ac546f531dca775f7d2b7c3f9e9d9294330a866cc20d6227e4`；脚本 `scratch/tamper-verify-rerun.sh`、`scratch/tamper-verify-final.sh` |
| 2026-11-29 | 受管容器、镜像与卷治理 | 后端单元 **2135 passed**；定向 **121 passed**；Ruff 通过 | 回收 222 个遗留容器、5 个旧镜像标签、134 个匿名卷；只剩 2 个 compose 容器 |
| 2026-11-30 | 本地开发者登录 | 后端定向 **85 passed**；前端 typecheck、build 通过；前端 **72 文件 / 634 项通过**；Ruff 通过 | 用户确认浏览器登录成功；MySQL 有 1 个未撤销活跃会话，`display_name=xtp111`；错误密码返回 401；验收详情见下方“本地登录与存储恢复”，成功截图按用户要求省略 |
| 2026-11-30 | scratch 历史产物 dry-run | **773** 个候选 / **19,183** 个文件 / **590.08 MiB**；**1,113** 个文本引用为 0；WSL 持有租约为 0 | Windows 原生只读遍历 + WSL `flock`；逐项清单在 `scratch/cleanup-dryrun.json`；该次 dry-run 未执行删除 |
| 2026-11-30 | scratch 首批批准清理 | 清理器定向 **24 passed**；Ruff 通过；实际删除 **620** 个 simulation / **523,755,796 bytes（499.49 MiB）** | 批准清单 SHA-256 匹配；删除清单与批准清单逐项一致；批准目录剩余 0、未批准候选缺失 0；结果在 `scratch/cleanup-apply-result.json` |
| 2026-11-29 | MySQL / MinIO 与集成回归 | 首轮 **129 passed / 3 failed**；3 例均为未注入 `EDA_DOCKER_IMAGE` 的 fail-closed，补 `cda-eda:6.9` 后定向 **3 passed** | MySQL bind-mount 异常已通过重建 compose 容器恢复，数据未删除 |
| 2026-11-28 | Verification Task / Workspace Canvas | 后端 **2067 passed**；真实 MySQL 定向 **36 passed**；前端 **69 文件 / 610 项通过**；Ruff 通过 | 三份真实 Run 均为原生 XML `7/0/0`；证据在 `artifacts/verification-task-34d34a1c9a2b/` |
| 2026-11-28 | 统一 Design-to-EDA H 验收 | 后端 **2038 passed**；存储集成 **33 passed**；前端 **68 文件 / 600 项通过**；Ruff 通过 | 真实 Docker、双 Worker 失联接管、同源浏览器与回归对比；详见统一验收文档 |

最近一次完整命令输出仍以相应测试进程、JUnit、原生 XML 与归档 Manifest 为准；上表只是索引，不替代原始证据。

## 图 → RTL 候选（v3 生成端点）

状态：**后端契约与前端面板已接通**。生成是候选，不是验证结论。

- 端点：`POST /api/v3/workspaces/{tenant}/{project}/{workspace}/designs/{design_id}/generate`，授权 `Action.EDIT_DESIGN`。只返回候选源码与可判定的检查结果，**不写 Draft、不建 Revision、不产生任何 PASS**。
- 生成前的确定性检查（图本身能判定的错误直接 422，且不调用模型）：端点不存在、连线方向、位宽不一致、块名/端口名重复、缺 io 块、`design_key`/`top_module` 与登记记录不一致。
- 生成后的逐项对齐：模块数必须为 1、顶层名一致、端口集合（名字/方向/位宽）不增不减、拒绝 `` `include `` 与 TODO/FIXME 占位。对不上重试一次（`MAX_ATTEMPTS=2`），仍不对就 fail-closed 报错，不返回"看起来能用"的代码。
- 宽度只在字面量可解析时比对；`DATA_WIDTH-1:0` 这类符号宽度记 warning，不猜一个值。
- 规格取 `app/verification/registry` 的只读副本；未登记的设计只用需求文本，并在响应 `spec_source` 里注明来源。
- 未配置 LLM 时返回 503（`LLMUnavailableError`），不伪造源码。
- 前端：v3 画布（`/workspaces/:t/:p/:w/designs/:id/canvas`）在块图下方新增 `GenerateRtlPanel`——需求 ≥ 8 字符 → 生成 → 展示 checks / warnings / provenance / disclaimer → "Apply to draft files" 覆盖同名文件并把 `entry_file` 指向生成的主源文件，然后由用户自己 Save draft → Commit revision → New run。
- 边界：本轮未配置真实 LLM，只有服务层与路由层用例；生成质量与"能通过仿真"必须由后续带 key 的真实 run 提供证据。旧 `/canvas` 入口已改为迁移说明，不再加载只导出 JSON 的旧画布。

## v3 产品化前端重构

状态：**阶段 A–F 已完成**。产品主入口为 Projects，工作区 canonical scope 保持 `/workspaces/:tenant/:project/:workspace`。

- 全局导航仅三组：Workspace（Projects / Designs）、Verification（All Runs / Reports）、Settings（Simulator Profiles / Remote EDA Providers / Workspace / Access）。Canvas、Verify、Revision History 属于 Design Workspace 内部。
- 产品外壳使用 v3 同源 HttpOnly Cookie + CSRF session，不再由 v2 `TokenGate`、v2 health 或 Bearer token 控制；顶栏不常驻展示 API 地址、版本与鉴权模式。
- Projects 从当前身份可见的 space grants 聚合项目与工作区，不声称存在全量 Projects API；有权限时通过真实 `POST /api/v3/projects` 创建。
- 旧 v3 `results` 兼容到 `reports`，`designs/:id/run` 兼容到 `designs/:id/verify`；历史 run 页面已从活动 WorkspaceFlow 移除，旧入口只显示迁移说明。
- 能力边界保持诚实：跨工作区 Runs、服务端 Run 搜索分页、结构化 Testcase API、Simulator Profile 持久化与主动 Provider 连接测试均未伪造。
- 阶段 F 验证：前端 47 文件 / 432 项通过，typecheck/build 通过；WSL 后端单元 1891 passed，Ruff 通过。活动源码无旧导航命名、v2 client/页面 import 与 `/v2/` 调用；旧 v2 专用页面、组件、Hook 和测试已按无活动引用清理。真实隔离实例完成 Design→Draft→Revision→固定 Revision Run→Manifest/XML checksum→原生 XML 判定，结果 PASS（7/0/0）；浏览器完成 Projects、Designs、Canvas、Verify、All Runs、Report、四个 Settings 子页、720px 窄屏与 Providers 正则复验。Providers 原生 `pattern` 的浏览器 `v` 模式兼容问题已修复并新增回归测试；Model / Account 按计划保留。
- 阶段 E 验证：前端 80 文件 / 694 项通过，typecheck/build 通过；后端单元 1891 passed，Ruff 通过。Settings 拆为 Profiles/Providers/Access/Model；Registry 健康明确为服务端回报而非主动连接测试，展示 source/checked_at/expires_at/expired；无写 API 的 Workflow Profile 保持只读；Registry 仅使用真实 create/revision/status API， Viewer 和 auth=none 只读。真实本地实例 health 200、spaces 3 条、Settings HTML 200；workflow-profiles 404 与 Registry 0 条按真实能力/空状态展示，未回退 v2。浏览器视觉验收留待阶段 F。
- 阶段 D 验证：前端 79 文件 / 683 项通过，typecheck/build 通过；后端单元 1891 passed，Ruff 通过。Reports 只列已发布 Manifest 并按 Run 去重；Report 与 Run 复用真实加载和 pinned Manifest；Manifest/Artifact 下载及 XML 预览前校验 checksum；无 Manifest、BLOCKED、无 Waveform/Coverage、Viewer 只读与 503 不回退均有覆盖。真实隔离实例与浏览器验收留待阶段 F 统一执行。
- 阶段 C 验证：前端 79 文件 / 678 项通过，typecheck/build 通过；后端单元 1891 passed，Ruff 通过。All Runs 只声明当前工作区最多 100 条，筛选/排序均在真实返回数据上进行；未新增后端契约。
- 阶段 B 验证：前端 78 文件 / 670 项通过，typecheck/build 通过。Diagram 与 RTL 共享同一 CAS Draft；Revision 恢复必须显式确认并创建新 Revision；Runs 页签按需加载且只显示当前 Design。后端契约、数据库与 compat_v2 未修改。
- 阶段 A 验证：前端 76 文件 / 664 项通过，typecheck/build 通过，活动源码无 v2 页面依赖。后端契约、数据库与 compat_v2 未修改。

## 隔离统一执行实例（v3 Runs/Results 接通）

状态：**已用一次性隔离实例真实跑通**。统一执行链（`overview`/`runs`/`results`/`execution`/`compat_v2`/`unified_regression`）只在「平台库本身叫 `cda_unified_scratch_<12hex>` 且桶叫 `cda-unified-scratch-<同12位>`」时装配；而 `CDA_MYSQL_PROFILE` 三合一地决定平台库、Artifact 索引表与 MinIO 桶，因此**统一链无法叠加在实时 `cda_test`/`cda_main` 上**（否则会把整个 v3 平台库换成空库）。本方案按仓库既有做法另起一次性 MySQL 8.4 + MinIO + v3 + Worker，实时存储一个字节都不碰。

- 启动器 `scratch/tools/serve_unified_isolated.py`，顺序固定：`apply_schema` → `backup()`（**必须在追加统一 DDL 之前**，否则 manifest 带 `unified_*` 迁移标记被 `prepare_unified_inventory` 拒绝）→ `apply_unified_schema()` → `prepare_unified_inventory(...)` → `create_v3_app` → `register_host` → `build_unified_worker` → uvicorn。缺 `backup`+回填时 `RevisionLedgerStore` 会抛「Revision 账本尚未完成验证回填」拒绝装配。
- 隔离边界：库/桶同名 12 位编号、MySQL/MinIO 均 loopback、`require_disposable_name` 通过；退出只 `stop`/`rm -f -v` 自己创建的 `cda-uni-mysql-*`/`cda-uni-minio-*`，**不用全局 prune**；实时库/桶不写。
- 登录：`local_token` 模式。`_provision_local_dev_credentials()` 为隔离实例生成一次性 `scratchdev` 凭据（scrypt 哈希落盘 mode 600，明文只在启动日志打印一次），**不读、不碰用户真实凭据文件**。一次性 bootstrap token 用一次即失效，故路由核对改走 OpenAPI（`probe_unified_routes.py`）。
- 前端同源入口 8100（`scripts/serve_web.py --dist web/dist`，`CDA_V3_UPSTREAM` 指 8101）。产品前端不再读取 v2 health，也不再依赖已删除的 TokenGate；v3 会话、Runs/Results 与设置页独立加载。
- 端到端 `scratch/tools/e2e_unified_instance.py`：登录 → workflow-profiles → 建 design（每次唯一 `design_key` 与 `Idempotency-Key`，同实例可重跑不撞 409/幂等命中）→ PUT draft → revision → 提交 managed-simulation → 轮询终态 → manifest checksum 三方比对（body sha256 / `X-Artifact-Checksum` / run.manifest.checksum）→ `assess_results_bytes(expected_tests=7)` 必为 (7,0,0) → 写 `e2e-verification.json` + `results.xml` + `run-manifest.json` 到实例 state 目录。
- 浏览器验收：登录 → 工作区导航 Designs/Runs/Results → Runs 列表见 PASSED → Run 详情 `simulation · PASSED · results_xml_verified`、Manifest v4、7 tests / 0 failures / 0 skipped、可下载 manifest 与 results.xml。截图 `artifacts/accept-step1-login.png`、`accept-step2-sidebar.png`、`accept-step3-runs.png`、`accept-step4-results.png`、`accept-step4-results-list.png`。

## 统一 Design-to-EDA 实施

状态：**A–I 全部完成**。权威说明见 [docs/unified-design-to-eda-acceptance.md](docs/unified-design-to-eda-acceptance.md)。

| 阶段 | 当前结果 |
|---|---|
| A 库存保护、备份与恢复 | 白名单备份、MinIO 字节校验、隔离目标恢复、重放与故障回滚已演练 |
| B Revision 账本与历史映射 | 独立账本、固定 Workflow、旧记录只读映射与幂等回填已完成 |
| C DAG、outbox、Job / Attempt | 派发幂等、取消、租约、fence、双线程竞争与 Worker 会话失效已验证 |
| D 独立暂存与权威发布 | 条件创建、隔离前缀、发布事务、原生 XML 与逐工具 Execution 已接通 |
| E 统一 API 与兼容接线 | scoped v3 Run、取消/重试、SSE、版本化下载与 V2 兼容写已接通 |
| F Workspace Canvas | 服务端 Draft CAS、2D 画布、Revision 选择与固定运行证据已接通 |
| G Regression | MySQL 权威 Suite / Batch / Baseline，固定 Manifest 与可比性判定已完成 |
| H 真实验收 | 真实 MySQL / MinIO / Docker、双 Worker 失联接管、API 重启、浏览器与全量门禁已执行 |
| I Verification Task / Workspace Canvas | Task/Plan 模型、API、权限、前端与真实 Run 收口已完成 |

### H 阶段关键证据

- 双 Worker 失联：旧 Attempt 的容器仍运行时，同宿主不能接管；确认停止后由 fence=2 的新 Attempt 发布，旧 Attempt 不能覆盖权威结果。
- API 重启：同一持久层重新装配后，会话、排队重试、幂等键、事件页与取消状态保持一致。
- 高级 DAG：Lint 与 Simulation 真实 PASSED；Formal 为 `BLOCKED/NOT_INSTALLED`，Synthesis / Netlist 为 `SKIPPED_DEPENDENCY`。
- Regression：固定 A/B Manifest 与原生 XML，7 个样本均为 FAIL → PASS，`comparable=true`、`simulation=improved`。

### I 阶段关键边界

- Task 状态只有 `open|archived`；Plan 不可变，归档 Task 拒绝追加 Plan 与新 Run，旧幂等重放仍成功。
- Run 固化 Task ID、Plan ID、版本与 checksum；Task/Plan 字段必须成空或成对出现。
- Canvas 不执行 EDA、不自动提交 Revision、不自动启动 Run；Revision 的 RTL 字节是唯一执行权威。

## 旧 v2 工作流退役

- 阶段 0（runtime）：独立随机 scratch MySQL/MinIO 中，统一 API → Worker → Docker → Cocotb → 原生 `results.xml` 链路真实 **PASS（7/0/0）**；五个工具调用均使用批准 managed image，三个临时容器已精确清理且未使用全局 prune。证据在 `scratch/v2-retirement-phase0-runtime-c59b2492bebd/verification.json`。
- 阶段 0（历史映射）：实时 `cda_test` 原有 18 个历史 Run（9 PASSED / 9 BLOCKED）全部没有合法 `WorkflowReportV2` 报告，合格候选为 0；对象字节、checksum、sidecar 均完整，但报告结构不符合合同。这些原 Run 按红线保持不动、不作映射；映射样本改由仓库内合格真实归档导入，已完成实时映射（见下条）。原始只读诊断见 `scratch/v2-retirement-phase0-history-candidates-verified.json`。
- 阶段 0（实时 test 迁移）：在仓库内找到合格真实归档 `v2-20261125T062059Z-29d3a524`（18 Artifact / 114,924 bytes；visible XML 7/0/0、hidden XML 3/0/0），成功导入 live `cda_test` 数据库与 `cda-artifacts-test` MinIO bucket。显式 Scope 映射、统一 ledger 回填和 v3 原生读取全部 PASS；公开 Artifact 6 个，owner/viewer 固定版本下载均 200；hidden、私有报告、ZIP、错误版本与不可见 scope 均 fail closed；无任何 unified runtime 或 checkpoint 写入。证据 `scratch/v2-retirement-phase0-live-import-8483d64a01d8/verification.json`；该 PASS 覆盖实时迁移，已启用 v3 原生历史读取。
- 阶段 0 汇总（实时迁移前）：基线、路由映射、独立 scratch runtime、隔离归档导入、外部消费者确认与文档更新 PASS；当时实时历史映射 BLOCKED，汇总 `status=BLOCKED`、`phase0_status=PARTIAL_BLOCKED`。定向 **23 passed**，JSON 解析与 diff check PASS；汇总证据 `scratch/v2-retirement-phase0-verification.json`，SHA-256 `0b0da2e1779e31aca021a9ba637ea027ca79ded4d15045f6a7ce0ce8b42b9b72`。该汇总早于实时 test 迁移，实时结论以下一条与验收基线表为准。
- 阶段 0（实时 test 迁移代码）：用户批准仅对 test profile 启用统一历史 ledger、导入已验收真实归档并建立显式 Scope 映射。受控代码修改已完成：仅精确 `test/cda_test` 且显式 `allow_test=True` 时允许统一 schema，`main`、非精确 test 与 scratch 原守卫不变；CLI 必须 `--profile test --confirm-cda-test`，只追加 DDL，不访问 MinIO、不导入历史、不写 checkpoint、不启用统一执行。定向 **43 passed**、真实 scratch MySQL **1 passed**、相关历史/退役 **20 passed**，Ruff 与 diff check PASS，`BLOCKER-013` 已关闭。正式备份随后因 26 个既有测试篡改对象失败，实时迁移按 `BLOCKER-014` 停止，尚未写实时库或实时桶。
- 阶段 0（仓库内消费者）：TypeScript 运行时导入图从 `web/src/main.tsx` 出发可达 65 个模块，活跃 `/v2` 字面量为 0；旧 `api/client.ts`、`api/provider.tsx`、旧控制台页面与旧 Canvas 组件均不可达。独立 scratch 新鲜构建 10 文件 / 520,892 bytes，`/v2` 路径命中 0；前端 73 文件 / 652 项、typecheck/build 与后端定向 15 passed。证据 `scratch/v2-retirement-phase0-consumers-confirm.json`，SHA-256 `c97bc555fad9a7b11a1c026540d1716a10b7efc9f262320220aa2dae3b0c1e23`。仓库外四项消费者已由用户确认无旧依赖或已迁移；410 与代理拆除在该条记录之后（2026-12-01 阶段 4a）才执行。
- 阶段 1：共享模型、设计注册表、历史报告与只读归档适配已迁到中立模块；旧路径只保留 re-export shim。真实 ZIP 字节对账、隐藏证据拒绝与 **124 passed** 记录在 `scratch/v2-retirement-phase1-verification.json`。
- 阶段 2：旧控制台、独立旧 API、旧执行 CLI 与部署入口已下线；Compose 默认 v3，`/v2` 过渡代理与 Vite 代理指向 v3，历史 CLI 强制显式 Scope。当前定向后端 **88 passed**；前端 **73 文件 / 649 项**、typecheck、build、Ruff 已通过，证据在 `scratch/v2-retirement-phase2-verification.json`。
- 阶段 3（代码收口）：v3 工作区下新增原生历史详情、报告、Artifact 列表、固定版本下载与原始 ZIP 端点；前端历史读取已全部迁移到 v3，旧 Run 仅经显式 Scope 映射解析。真实后端 **52 passed**，前端 **73 文件 / 652 项**、typecheck、build、Ruff 通过，证据在 `scratch/v2-retirement-phase3-verification.json`。
- 阶段 4a 实时动作已执行（2026-12-01）：用户批准“先 410 + 拆代理、源码留观察窗”后，`/v2` 与 `/v2/*` 在 `serve_web` 与 Vite 开发/预览入口固定 **410 `V2_API_RETIRED`**，`CDA_V2_UPSTREAM` 与两处过渡代理已移除；真实 8099 探测与构建产物扫描 PASS。
- 实时历史映射已解除阻塞：用户批准字节级冷备份后，实时 test 统一 schema、真实归档导入与显式 Scope 映射均已真实执行并 PASS，v3 原生历史读取可用（`BLOCKER-011` 已关闭）。原 18 个历史 Run 的报告结构仍不符合 `WorkflowReportV2`，按红线不重写、不伪造，保留为不可迁移的历史事实；迁移样本改用仓库内合格真实归档。26 个测试篡改坏对象与 126 个孤儿索引行已按 `BLOCKER-014` 受控修复记录消除（`BLOCKER-014` 已关闭）。
- 阶段 4b 已执行（2026-12-01）：用户批准敏捷阶段直接删除旧执行源码后，删除 `app/api/v2` 全部 7 个源文件、`app/workflow/v2` 16 个源文件与 17 个依赖旧链的测试文件，并在 6 个测试文件内删除仅属旧链的用例；`re-export shim`（`app/workflow/v2/registry.py`、`app/workflow/v2/schemas.py`）随实现一起删除，生产代码导入统一到 `app/models/workflow_contracts.py`、`app/models/workflow_report_v2.py`、`app/verification/registry.py` 与 `app/api/v3/compat_v2*`。
  - **更正（2026-12-13 实测）：本条描述的删除在仓库历史中不存在。** `git ls-files` 显示 `app/api/v2` 6 个 + `app/workflow/v2` 18 个共 24 个文件仍被 HEAD 跟踪、工作树无修改；`git log --all --diff-filter=D` 查不到删除提交；`tests/` 下仍有 8 个文件 import 这两个包；`app/workflow/v2/` 最近一次修改就是当前 HEAD `fbaffea`（`context.py`、`nodes.py`）。因此下面"唯一遗留文件 `dependencies.py`"与"生产代码导入统一到中立模块"两条同样不成立——实测两包内部仍 `from app.workflow.v2.contracts import ...`，包外生产代码没有 import 这两个包（只有注释引用）。成因未定，不做推断；详见 `BLOCKERS.md`「阶段 4b 记录更正（2026-12-12）」与本文件「Workspace Phase 2C 收口与 v2 记录更正」。
  - 唯一遗留文件：`app/workflow/v2/dependencies.py`；`DependencyManifest` 指纹闭包把它自身路径硬编码为 `python_support` 角色，删除会让历史 `verification_digest` 失去可复算依据。
  - 副作用（已知、已受理）：把 mutation/formal 等模块导入从 `app.workflow.v2.contracts` 迁到 `app.models.workflow_contracts` 会改变这些设计的 `verification_digest`；v2 执行链已删故无比对场景，v3 回归 diff 会把历史 Run 判为 `REASON_VERIFICATION_CHANGED` 而不是崩溃。
  - `app/tools/eda/bundle.py` 仍刻意不出现在 `app/tools/eda/__init__.py` 的导出中，不得加入 `__all__`，否则同样会改变指纹闭包。
  - 历史数据在任何阶段都不删除：实时 `cda_test` 的 `platform_runs` / `artifacts` / `platform_legacy_runs` / `platform_unified_history` 与 MinIO 历史字节保持原样。

## 容器 / 镜像 / 卷堆积修复

- 根因：受管执行器原默认 `cleanup=False`，容器创建后只停止不删除；匿名卷和一次性 scratch 容器也未回收。
- 默认上限：`CDA_SANDBOX_MAX_CONTAINERS=3`，硬上限 32；超期回收宽限 `CDA_SANDBOX_REAP_GRACE_S=60`。
- 创建前在同一进程锁内先回收 exited/dead 受管容器；仍达上限抛 `ConflictError`，不静默超发。
- 执行器默认 `cleanup=True`，证据落盘后删除容器及匿名卷；`CDA_SANDBOX_KEEP_CONTAINERS=1` 仅用于调试。
- `scripts/reclaim_containers.py` 默认 dry-run，只处理带受管标签、本项目前缀或本项目镜像的对象；compose 容器与具名卷受保护。
- 实测回收：容器 224 → 2，镜像 11 → 6，卷 141 → 7；卷占用 16.88GB → 965MB。
- 剩余 6 个镜像共享底层，真实总占用约 3.635GB，仅约 114MB 可回收；不同 frozen 派生镜像不是重复占盘。

## 本地登录与存储恢复

- 已实现仓库外 `local-dev-login.env`、scrypt 密码哈希、`/login` 页面与 `/api/v3/auth/local/login`；默认凭据文件已由用户在本机配置，权限为 `600`，内容未读取或归档。
- 用户已完成真实浏览器登录并确认成功；MySQL `platform_sessions` 中存在 1 个未撤销、未过期的本地会话，`display_name=xtp111`、`issuer=local`，且 `last_seen_at` 已更新。
- 用户名错误与密码错误统一返回 401；Vite `/api` 代理保留原始 Host 后，开发代理下的错误密码负例返回 401，不再因 Origin/Host 不匹配返回 422。
- 独立浏览器自动化上下文未共享用户 Cookie，在 `127.0.0.1` 与 `localhost` 下均返回 401，未作为成功证据；成功截图按用户要求省略，负例截图保留在 `artifacts/local-token-login-negative-check-fixed.png`。
- `cda-storage-mysql` 曾因 Docker Desktop bind-mount 暂存路径异常退出 127。本轮只读确认空 `cda_test` 来自 PowerShell 启动 Compose 时把 `/home/aw/...` 解释到 Docker Desktop 自身发行版；Ubuntu 原数据目录仍在。完成冷备份后仅从 WSL 重建 MySQL 容器，恢复原库并只读核验 41 张表、18 个历史 Run（9 PASSED / 9 BLOCKED），`schema-verify --profile test` PASS。MinIO 始终挂载 Ubuntu 原数据；未删除数据库卷或 Artifact 卷。

## 未完成项与阻塞

| 项 | 状态 / 影响 |
|---|---|
| `BLOCKER-008`：离线缺 `PyJWT[crypto]` | OPEN；真实 OIDC IdP 登录与依赖锁定未完成 |
| `BLOCKER-011`：实时历史报告无合格样本且缺统一 ledger | CLOSED；实时 test 统一 ledger 已启用、合格真实归档已导入并完成显式 Scope 映射与 v3 原生读取 PASS。原 18 个历史 Run 报告结构不合格，保留不映射，作为历史事实记录 |
| `BLOCKER-013`：统一 schema 守卫拒绝实时 test 迁移 | CLOSED；受控代码修改与回归已完成，实时 test 迁移已实际执行 |
| `BLOCKER-014`：正式备份被 26 个测试篡改对象阻塞 | CLOSED（2026-12-01 完整修复）；两个篡改测试改为覆盖前保存权威字节、`finally` 写回，`_purge` 增删 `platform_design_files`；26 个历史坏对象按 fixture 原字节复原，126 个孤儿索引行清理；诊断 0 不一致，真实全量备份 PASS |
| Formal / Synthesis / Netlist | 本机缺 `yosys/sby/z3/openroad/klayout`；只能返回 `NOT_INSTALLED` / `SKIPPED_DEPENDENCY` |
| 生产部署 | main profile 迁移、真实 IdP、独立 Worker 部署与生产回滚仍需在目标环境验收 |
| Compose Worker | 当前没有企业 Worker service，必须单独部署 |
| 旧 v2 代码退役 | 产品前端阶段 F 已清理旧 client、TokenGate、页面与专用组件；Vite `/v2` 代理已拆除。`serve_web.py` 的可选旧消费者代理与后端 compat_v2 不在本次前端重构范围内，历史数据保留 |
| WebGL | Renderer 仍为 `UNSUPPORTED` 占位，当前固定 Canvas 2D |
| 历史产物清理 | 2026-12-06 复测：正式 `clean_scratch --dry-run` 给出 **1,660 个到期候选**（`scratch/run-*` 共 3,195 个 / 1,043.32 MiB，候选约 605 MiB）；其中 40 个被 `runs/`、`artifacts/` 台账指名改列入保留集 → **建议批准 1,620 个 / 594.56 MiB**。同日按批准执行了存储冷备份与工作区盘稀疏化，并按另一次批准删除了 **4 个遗留容器 + 2 个孤儿匿名卷（−1.101 GB，仅在 vhdx 内部）**；**`scratch/` 运行目录一个未删**，仍等待用户按 run_id 逐项批准（`docs/scratch-retention.md` §清理入口） |

## 历史专题索引

| 历史主题 | 当前权威文档 / 追溯方式 |
|---|---|
| Phase 0–7：基础、FIFO、LangGraph、LLM、Debug、API、Sandbox | Git 历史；[COMPAT.md](COMPAT.md)、[BLOCKERS.md](BLOCKERS.md)、[docs/security.md](docs/security.md) |
| Phase 8 / 8b：覆盖率与变异 | [docs/coverage.md](docs/coverage.md)、[docs/mutation.md](docs/mutation.md) |
| E1 / E1.5 / E2：评测、可重定位性与 CirFix | [docs/benchmark_e1.md](docs/benchmark_e1.md)、[docs/edit_ratio_part2_eval.md](docs/edit_ratio_part2_eval.md) |
| Phase 9–12：形式、设计阶梯、波形、演示后端 | [docs/plan-extended-phases.md](docs/plan-extended-phases.md)、[docs/backend-demo.md](docs/backend-demo.md) |
| 独立开源主流程 v2 第 1–8 项 | [docs/contract_v2.md](docs/contract_v2.md)、Git 历史（`app/workflow/v2/` 执行源码**仍在 HEAD 中、未删除**，见 `BLOCKERS.md`「阶段 4b 记录更正（2026-12-12）」与本文件「Workspace Phase 2C 收口与 v2 记录更正」） |
| 平台整改阶段 0–11 | [docs/deployment.md](docs/deployment.md)、[docs/config.md](docs/config.md)、[docs/runbook.md](docs/runbook.md)、Git 历史 |
| RTL Canvas v3 与 UI/UX 迭代 | [docs/canvas-architecture.md](docs/canvas-architecture.md)、[docs/design-tokens.md](docs/design-tokens.md)、[docs/decisions.md](docs/decisions.md) |
| Design Management / Revision / Diff | [docs/design-management-architecture.md](docs/design-management-architecture.md)、[docs/design-to-run-workflow.md](docs/design-to-run-workflow.md) |
| 统一 Design-to-EDA A–I | [docs/unified-design-to-eda-acceptance.md](docs/unified-design-to-eda-acceptance.md) |

## 仓库瘦身审计

### 文档体量（精简前后）

| 文件 | 精简前（行 / 字节） | 精简后（行 / 字节） |
|---|---:|---:|
| `README.md` | 895 / 87,620 | 249 / 11,691 |
| `PROGRESS.md` | 6,171 / 623,491 | 149 / 12,266 |
| `docs/progress.md` | 922 / 96,984 | 55 / 4,169 |

三份主文档由 7,988 行 / 808,095 字节精简到约 450 行 / 28 KB。文档本身只占几 MB；磁盘臃肿主要来自忽略入库的生成物。

校验结果：39 份 Markdown、80 个本地链接，缺失路径或锚点 0；`docs/runbook.md` §4.1 存在。旧进度引用候选仅命中 `AGENTS.md` 的常驻规则。

### 目录占用与清理分类

| 路径 | 实测占用 | 分类 | 建议 |
|---|---:|---|---|
| `scratch/run-*` | 1,171.1 MiB / 2,299 个目录 | 忽略入库的运行工作区 | 优先清理候选；先确认无活跃进程、无文档引用，再用 `clean_scratch.py --run-id` 逐项批准 |
| `scratch/chrome-*` | 635.7 MiB / 13 个目录 | 忽略入库的浏览器 profile 与截图 | 浏览器进程停止、需要的截图归档后可清理 |
| `bench/cirfix/upstream` | 约 680.4 MiB | 忽略入库的第三方快照 | 可由适配流程重建；离线评测依赖它时先保留 |
| `scratch/unified-*` | 67.8 MiB / 50 个目录 | 脚本、验收暂存与构建产物混合 | 禁止整体删除；先迁出仍被引用的脚本，再逐项清理 |
| `out` | 148 MiB | replay、评测与历史输出 | 文档引用 333 处；先迁移引用与归档 replay，禁止整体删除 |
| `artifacts` | 6.2 MiB | 验收证据缓存 | 文档引用 41 处；保留，除非已确认远端权威副本与归档 |
| `runs` | 约 1 MiB | 本地运行 / 回归记录 | 保留到只读归档与校验完成 |
| `examples/*/{generated,out,sim_build}` | 较小 | 忽略入库的仿真生成物 | 无活跃运行时可由 Make 流程重建 |
| `scratch/tools` | Git 跟踪 | 正式维护工具 | 永不随 scratch 整体删除 |

### scratch 到期候选 dry-run 与首批清理

按 `clean_scratch` 同一白名单只读盘点：2,298 个严格命名的 `run-*` 目录中，773 个已结束且超过 7 天，共 19,183 个文件、590.08 MiB；1,525 个目录因未结束、保留或元数据无效排除。候选在 1,113 个 Git 跟踪文本及 `docs` / `artifacts` / `runs` JSON 中的引用数为 0，WSL `flock` 检查未发现持有租约，符号链接或越界候选为 0。完整逐项清单和批次见 `scratch/cleanup-dryrun.json`（SHA-256：`C4BFB18AA7B9EA4A91F930FE9286A596322012882FA4CB68D7E84280DB634F67`）。

| 审批批次 | 候选数 | 约 MiB | 状态 / 建议 |
|---|---:|---:|---|
| `2026-11-20-simulation` | 620 | 499.49 | 已完成：620/620 删除；153 个未批准候选保留 |
| `2026-11-20-coverage` | 35 | 52.01 | 第二批 |
| `2026-11-21-simulation` | 47 | 37.01 | 第三批 |
| `2026-11-21-coverage` | 1 | 1.51 | 可单独审批 |
| 11-20/21/22 的 formal、regression 与 11-22 simulation | 70 | 0.05 | 空间收益很小，最后处理 |

以上候选数和字节数来自 Windows 原生只读等价盘点。2026-11-30 按用户明确批准的 `2026-11-20-simulation` 批次执行实际清理：仅处理清单中的 620 个精确 run_id，每项在租约下重新复核白名单；UTC `2026-11-29T17:59:10Z` 至 `2026-11-29T18:08:26Z` 完成。结果为 `deleted_count=620`、`selected_remaining_count=0`、`unselected_candidate_count=153`、`unselected_missing_count=0`，释放 523,755,796 bytes；完整删除清单与时间见 `scratch/cleanup-apply-result.json`（SHA-256：`E90184DBB86A7AB4FC5AB5D81BB70E11B1DF79BE909406F936FB16401AFAE161`）。后续批次仍未批准，不得删除；继续禁止通配符、全量 apply 或删除整个 `scratch`。

### 2026-12-06 复测（P4 收口；两套只读盘点，未删任何目录）

上一轮审计后 `scratch/run-*` 又胖了（当时 2,299 个 / 1,171.1 MiB，中间的 620 个已按批准批次清掉）。本轮拿了两套盘点：

| 口径 | 实测 |
|---|---|
| 正式入口 `python scratch/tools/clean_scratch.py --dry-run --older-days 7`（WSL） | **1,660 个白名单候选**，输出 `scratch/p4_clean_dryrun.json`（393,697 bytes）；按类型 simulation 1,291 / batch 212 / formal 61 / coverage 60 / regression 36，按日期 1120(82) 1121(52) 1122(19) 1123(309) 1124(244) 1125(604) 1126(226) 1128(124)，最晚一个已是 11-28，即今天新增的运行目录一个都没入选 |
| Windows 原生只读盘点（`scratch/p4_scratch_inventory.ps1` → `p4_scratch_inventory.txt`） | 严格命名 `run-*` **3,195 个**（全部带 `workspace.json`，0 个 `KEEP`）；3,176 个带 `finished.json`（**19 个无结束标记**，不得入选）；合计 46,317 个文件 / **1,043.32 MiB**；mtime 超 7 天 1,678 个目录 / 26,267 个文件 / **605.63 MiB**，其中 1,660 个带 `finished.json` |
| 占用 Top 日期 | 20261206 185.86 · 20261123 145.68 · 20261126 140.94 · 20261205 110.34 · 20261124 90.41 MiB |

两套数字相互印证：Windows 侧「mtime 超 7 天且带 `finished.json`」正好也是 **1,660**，说明白名单余下条件（受管类型、`KEEP`、越界解析）本轮没排除任何额外目录；605.63 MiB 只当空间估算，它比候选集体多算了 18 个未结束目录。

工具坑（必须记）：正式 dry-run 在 `/mnt/c`（drvfs/9P）上极慢——首轮 `timeout 900` 到点被杀且**输出为空**（脚本在最后一次性 `print`，中途杀掉等于什么都没留下，只得到 `scratch/p4_clean_dryrun.out` 这个 0 字节文件），重跑给足预算后从 06:57Z 跑到 07:18:46Z、**约 22 分钟**才落盘。要么先把输出改成流式，要么这类全量盘点直接在 Windows 解释器里跑。

本轮**未执行任何清理**：不 `rm -rf`、不通配符、不全量 `--apply`、不动 `out/` `artifacts/` `runs/` 与数据卷，也不用全局 `docker prune`（5 个历史 `Exited (255)` 容器原样保留）。如需继续，仍按既有方式逐项批准：`python scratch/tools/clean_scratch.py --apply --run-id <run-id>`。

安全清理入口：

```bash
# 默认只列候选，不删除
make clean-scratch

# 逐项确认后再显式执行
python scratch/tools/clean_scratch.py --apply --run-id <run-id>
```

本轮首批实际清理只删除上述 620 个批准目录，未删除其他历史产物、用户数据、`out/artifacts/runs` 或数据卷，也没有使用全局 `docker prune`、`rm -rf scratch`。dry-run 清单与 `cleanup-apply-result.json` 均保留；上一会话遗留的重复扫描和卡在 `drvfs` 的慢扫描已停止，API、浏览器、MySQL 与 MinIO 服务未停止。

### 2026-12-06 Step 2：存储冷备份 + vhdx 压缩（已批准并实际执行）

计划全文在 `scratch/cleanup-plan-20261206.md`（含 §9 执行记录）。本步执行时用户批准范围**只有 Step 2** →
当时**未删除任何 scratch 运行目录、容器、卷或镜像**（`docker ps -a` 仍是 7 个：2 个 Up + 5 个历史 `Exited (255)`）。
Step 1 的容器与卷删除是**随后另行批准**的，见下方《Step 1》小节。

盘点口径修正：正式 dry-run 的 1,660 个候选里，有 **40 个** 的 `run_id` 出现在 `runs/regression.db`、
`runs/archive/20261124T-p4b-chipdesign/chipdesign.sql` 与 `artifacts/` 日志正文中（两套独立口径互验：grep 扫 108 个含 run id 的文件、
Python 逐文件扫 25,194 个，都算出 40）。磁盘代价仅 5,016,058 bytes（4.784 MiB，候选总量的 0.80%），
已全部摘出批准集合并固化为 `scratch/plan_keepset.ids` → **建议批准 1,620 个 / 594.56 MiB**
（11-23 308/144.47 · 11-26 226/134.71 · 11-24 244/90.41 · 11-20/21/22 残余 117/90.56 · 11-25 601/82.37 · 11-28 124/52.03）。
另有非白名单目录 ≈995 MiB，其中 `scratch/chrome-*` 19 个 **862.48 MiB** 是 C 盘上最大的可删单项（本机 `chrome` 进程实测 0）。

**计划原先宣称的“压缩 vhdx 可拿回 ≥14 GiB”已被实测推翻**，三条路径逐条不成立：

- `docker_data.vhdx`（22,901 MiB）**不是任何 WSL 发行版的磁盘** —— 注册表 `Lxss\{…docker-desktop…}\BasePath` 指向
  `Docker\wsl\main`，那里的 `ext4.vhdx` 只有 96 MiB → `wsl --manage` 管不到它；且本版本（WSL 3.0.5.0）的 `wsl --help`
  只列 `--set-sparse <true|false>` 与 `--compact`，**没有 `--safe`**。
- `wsl --manage Ubuntu --compact` 报 `Wsl/Service/ERROR_VIRTUAL_DISK_LIMITATION`（虚拟硬盘不能是稀疏文件）→
  **稀疏化与一次性压缩互斥**，只能二选一。
- guest 内对 docker 数据盘 `fstrim -v /mnt/docker-desktop-disk` exit=0（`sdd` 是 1 TiB 动态盘、
  `discard_max_bytes=4,294,966,784`，挂载选项 `ext4 rw,relatime` 里无 discard），但宿主分配量
  **22,901.00 → 22,901.00 MiB（delta 0.00）** —— 非稀疏 VHDX 无法把 extent 交还给 NTFS。
  guest `df` 只用 8.4 GiB，那 ≈14.5 GiB 陈旧已分配块确实存在，但只剩 Docker Desktop GUI 的
  Disk image size 降额 / Clean-Purge data 一条路，代价是镜像与卷一起没 → 与「既有镜像不重建、不清理」冲突，**未执行**。

实际做完的事（顺序）：`scratch/tools/backup_storage_cold.sh` 冷备份到 `scratch/storage-cold-20261206T085346Z/`
（`mysql-datadir.tar.gz` 7,629,057 B / 303 成员、`minio-datadir.tar.gz` 5,082,114 B / 39,354 成员，
`sha256sum --check` 两个 OK，含真实 `.ibd` 与 16 MB `undo_001`）→ 关 Docker Desktop + `wsl --shutdown`
→ `wsl --manage Ubuntu --set-sparse true`（exit=0，`fsutil sparse queryflag` 确认已转稀疏；真实占用要用
`GetCompressedFileSizeW` 量，`.Length` 对稀疏文件是逻辑长度）→ Ubuntu `fstrim -v /` 回收约 25 MiB（9,132.06 → 9,107.19 MiB）
→ 重启 Docker。

- **净收益：C 盘空闲 34.85 → 35.20 GiB（+0.35 GiB）**，外加 Ubuntu 盘已稀疏化（今后的删除会自动回收）。
- 环境完整性：`docker system df` 逐项与执行前一致（Images 6 / 3.635 GB / 114.1 MB reclaimable · Containers 7 / 213 kB ·
  Volumes 16 / 2.285 GB / 1.395 GB · Build Cache 102 / 2.131 GB）；恢复时 `cda-storage-mysql` 又遗留 `Exited (127)`
  （minio 自愈），显式 `docker start` 后回到 Up (healthy)；
  `pytest tests/integration/test_asset_migrations_mysql.py -m storage_docker -q` → **4 passed in 142.22s**。
- 推论（已被 Step 1 实测证实，见下节）：因为 vhdx 无法经受支持路径收缩，**Step 1 那 889 MiB 只会落在 vhdx 内部（guest `df` 下降），
  不会变成 C 盘空闲**；若目标是缓解 C 盘 92% 占用，应该优先做 Step 3/4（scratch 里的真实文件，合计约 1.5 GiB）。
- 顺带查出一个既有问题（不属本轮改动）：`runs/regression.db` 的 **672 个 ArtifactRef 今天一个都解析不到磁盘**
  （按 `<run_id>/<name>/vNNNN/<filename>` 对 `artifacts/`、`out/`、`scratch/` 逐个探测命中 0），即台账只剩数字与 checksum，
  拿不回原始 `results.xml` → 与 AGENTS 红线 1 的归档要求冲突，需单独会话核实当时是否把 `CHIPDESIGN_ARTIFACTS_DIR` 指向了临时目录。

取证脚本与原始输出全部留在 `scratch/`（`plan_*` 22 个 + `step2*` 5 个，索引见 `scratch/cleanup-plan-20261206.md` §7）；
Step 2 本身未动 `out/`、`artifacts/`、`runs/` 与任何容器/卷/镜像，未使用全局 `docker prune`、`rm -rf scratch`、通配符或全量 `--apply`。

### 2026-12-06 Step 1：删除遗留容器与孤儿匿名卷（已批准并实际执行）

批准范围由用户逐项选定：**只删 4 个**（`cda-diag-mysql` 沿用上轮“保留（保守）”的决定未动）、**只删 2 个孤儿匿名卷**
（旧 compose 的两个具名遗留卷本轮不删）。命令精确到名字，无通配符、无全局 prune，执行于 15:27:05Z–15:27:06Z（1.7 s）：

- `docker rm -v`：`cda-uni-minio-23d021d9e052`、`cda-uni-mysql-23d021d9e052`、`cda-uni-minio-7c60fa88be3e`、
  `cda-uni-mysql-7c60fa88be3e`（四个独立调用均 rc=0）。
- `docker volume rm`：`caf84d71dc9f…`（2026-11-30 建）、`243215a3f808…`（2026-12-06T06:36Z 建），均 rc=0。
- **删前安全门（本轮实测，不沿用上轮记忆）**：`docker inspect -f '{{json .Mounts}}'` 证明四个容器的挂载
  **全是 `/var/lib/docker/volumes/<64hex>/_data` 形态的匿名卷，零 bind mount** → 不含真实库数据（后者在
  `cda-storage-*` 的 bind mount 上）；两个孤儿卷重新核对 `referenced by existing containers: 0`（必须重核——
  其中一个建于上一轮盘点之后，中间我又跑过集成测试）。
- `docker system df` 前后：Containers **7→3**（213 kB→139.3 kB）· Local Volumes **16→8 / 2.285 GB→1.184 GB
  （−1.101 GB）**· Images **6 / 3.635 GB 不变**· Build Cache **102 / 2.131 GB 不变**；卷数 16→8 正好等于
  4 个容器带走的 6 个匿名卷 + 2 个孤儿卷。`cda-diag-mysql`（exited）与两个具名遗留卷按批准保留。
- **印证 Step 2 的那条发现**：guest 内 `df /mnt/docker-desktop-disk` used **8.4 GiB→7.4 GiB**，而宿主
  `docker_data.vhdx` 分配量 **22,901.00 MiB 逐 MiB 未变** → 回收只发生在 VM 内部，**没有落到 C 盘**。
- 删后健康：`cda-storage-mysql` / `cda-storage-minio` 均 Up (healthy)；
  `pytest tests/integration/test_asset_migrations_mysql.py -m storage_docker -q` → **4 passed in 150.67s**（rc=0）。
- 取证：`scratch/step1_precheck.ps1`、`scratch/step1_apply.ps1`、`scratch/step1_verify.ps1`，
  原始输出在 `scratch/step1-apply-20261206T151201Z/`（`pre.txt` / `apply.log` / `containers-before.txt` / `volumes-before.txt`）。

预检顺带拦下一个真问题（**与删除无关，但更严重**）：`cda-storage-mysql` 当时已停 **26 分钟**，且**不是**
“Docker Desktop 重启后的良性 `Exited (127)` 遗留”——`State.Error` 为 `OCI runtime create failed: ... error mounting
".../docker-desktop-bind-mounts/Ubuntu/3dc518…" to rootfs at "/docker-entrypoint-initdb.d/01-schemas.sql": not a directory`。
先查证再动手：`docker compose config` 指出源是仓库内 `docker/mysql/init/01-schemas.sql`（1,997 B）与
`10-apply-passwords.sh`（1,801 B），两者**均为普通文件、mtime 11-24、git 未标记删除或修改** → 宿主文件没丢，
是 Docker Desktop 的 bind-mount 暂存路径在 WSL VM 重启后把文件占位建成了目录；处置只用非破坏性
`docker start`（未 `rm`、未重建容器、未改 compose）→ running / healthy。**这里的 127 不是“命令找不到”，不能沿用旧记忆下结论。**

一笔未定界的账（不得计入本轮收益或损失）：C 盘空闲 35.20 → **34.24 GiB（−0.96 GiB）**。它**不是删除造成的**
——三个 vhdx 分配量合计仅 −4.9 MiB（Ubuntu 9,107.19→9,102.31、docker_data 不变、main 不变），
`scratch/` 也只从 2,014.85 涨到 2,031.89 MiB（+17 MiB，本轮新增取证文件与冷备份）。真正成因未查，
怀疑在 pagefile/系统缓存或 Docker Desktop 自身日志，需单独会话定界。

---

## 2026-12-07 P6（前端部分）：运行结果、实时控制台、报告分析与波形接线

范围只限 `web/`。本轮**未改动任何 `app/` 后端文件**，也未新建服务端接口：接通的都是已经存在的
真实端点（`GET …/runs/{id}`、`…/jobs/{job_id}`、`…/attempts/{id}/executions`、`…/executions/{id}/logs`、
`…/events`（SSE）、`…/events/page`、`…/manifests/{version}`、`…/manifests/{version}/stages/{stage}/artifacts/{name}`）。
接线前逐个核对了服务端契约：`app/api/v3/execution.py` 的事件路由接受 `after_seq`（并以 `Last-Event-ID` 兜底），
`app/api/v3/unified_runs.py::_download` 发出的 `X-Artifact-Checksum` / `X-Artifact-Version` 与
`app/storage/unified_artifacts.py::StagedArtifact.version == attempt.fence` 一致，
`app/workflow/unified/manifest.py` + `evidence.py` 的 schema v2 字段名（`expected_tests` / `counts` /
`tool_execution` / `input_receipt` / `tool_trace` / `frozen_runtime` / `signoff` / `simulation_pass` / `verdict`）
与前端类型一一对上——因此校验器不会把真实报告判成非法。

### 已完成（有自动化证据）

- **实时控制台**（`hooks/useRunEvents.ts`、`lib/runEvents.ts`、`components/reports/RunActivity.tsx`）：
  先用 `events/page` 补齐历史，再以同一游标开 SSE；命名事件帧（`event:`/`id:`/`data:`）逐帧解析，
  信封与 payload 不一致即拒；跨 UTF-8 分块与 CRLF 正确拼接，keepalive 不当事件；重复/乱序按 seq 去重排序；
  **seq 缺口 → 置 gap 标记、回落到事件页追赶并请求权威 run snapshot**；401/403/404 立即清空并停在
  Unavailable（不留轮询循环）；内存窗口固定 500 条；支持暂停/手动重连；路由或 run 切换即 abort 旧订阅。
  SSE 只在 `ACTIVE_RUNS`（QUEUED/RUNNING/CANCELING）打开——终态 run 即使缺 manifest 也只按 10s 轮询详情，
  不再形成“流一关就重连”的空转（新增回归锁定）。
- **执行日志面板**（`components/reports/ExecutionLogPanel.tsx`）：按 container execution 读日志并本地过滤，
  明确标注 `truncated` 为截断前缀、当前**没有增量 tail 接口**，不把它说成实时尾巴。
- **固定版本报告**（`lib/reportEvidence.ts`）：manifest 与阶段产物下载后**用 WebCrypto 重算 SHA-256 字节摘要**
  并与 pinned 引用比对（header 只是声明），版本/大小一并校验；schema v2 运行时强校验身份（run/scope/generation）、
  终态、引用一致性、失败阶段不得发布 DAG 输出、advanced 证据必须 `signoff: false` 且 `simulation_pass: false`；
  未知 schema 版本拒绝解释。下载改为流式限幅（`api/shared.ts::readBoundedBlob`：manifest 4 MiB、预览 16 MiB、
  产物 64 MiB、VCD 8 MiB），超限与取消都在读取过程中中断，不先整包进内存。
- **结构化用例**（`components/reports/TestcaseTable.tsx`）：只从**已校验字节摘要**的 `results.xml` 解析；
  拒绝 DTD/ENTITY；逐条 testcase 状态 + 每 suite 声明数与行级数交叉核对，与 manifest `counts` 不一致时
  `role="alert"` 且**不展示用例结论**；本地 50 条/页 + 状态/文本过滤；明示没有 assertion 级结果，
  诊断文本是不可信文本、不是 RTL 源码位置。
- **独立波形路由**：新增 `runs/:runId/waveforms/:stageId/:artifactName`（`pages/WaveformPage.tsx`），
  必须带合法 `?manifest=` 版本，先验摘要再 `parseVcd`；明示上限 8 MiB / 48 signals / 200 000 changes，
  **不是服务端索引浏览**，且游标时间只来自原始 VCD，不做 `failure_cycle → 时间` 的伪锚点。
- **报告列表与对比**：`ReportsList` 支持搜索/状态过滤/正反排序并明示“仅作用于已加载的 ≤100 条、不是完整历史索引”；
  新增 `ReportComparison` 只读对比两份 pinned manifest 的事实（含导出 JSON，`regression_verdict: null`），
  明确“可比性未认证，不推断改进或回归”。
- **原生证据展示**：advanced 阶段指标以表格列出并保留 `No signoff` / `Does not establish simulation PASS` 提示；
  Coverage/Mutation/Assertion 等未发布的维度一律显示 unavailable，缺失不等于 0。

### 门禁命令与结果（Windows PowerShell，`web/`）

- `npx tsc --noEmit -p tsconfig.json` → exit 0；`npx tsc --noEmit -p tsconfig.node.json` → exit 0
- `npx vitest run` → **Test Files 72 passed (72) · Tests 723 passed (723)**，exit 0（原始输出：`scratch/p6_vitest.txt`、`scratch/p6_vitest2.txt`）
- `npx vite build` → exit 0（`scratch/p6_build.txt`；chunk > 500 kB 警告为既有，非本轮引入）
- 本轮相关用例数：`lib/reportEvidence.test.ts` 16、`hooks/useRunEvents.test.ts` 9、`components/reports/ReportView.test.tsx` 7、
  `pages/WaveformPage.test.tsx` 4、`pages/WorkspaceFlow.test.tsx` 24（含新增 SSE 开关用例）、`api/enterprise.test.ts` 5。

新增/改动文件：`web/src/lib/reportEvidence.ts`、`web/src/lib/runEvents.ts`、`web/src/hooks/useRunEvents.ts`、
`web/src/components/reports/{RunActivity,ExecutionLogPanel,TestcaseTable,ReportComparison,ReportsList,ReportView}`、
`web/src/pages/{WaveformPage,WorkspaceFlow,DesignRunsPage}.tsx`、`web/src/api/{shared,enterprise,workspace}.ts`、
`web/src/styles.css`，以及测试用的 `web/src/test/reportFixtures.ts`（夹具摘要由真实字节算）、
`web/src/test/node-shim.d.ts`（沿用 `lib/node-fs-shim.d.ts` 约定：项目不装 `@types/node`，只声明夹具用到的
`node:buffer` / `node:crypto` 最小面）。

> 说明（避免被误读成误删）：`web/src/hooks/useRunEvents.ts` 在 HEAD 里是 v2 期的 200 行实现，导出的却是
> `{ latestSeq, connected, degraded, finished, error, refresh }` 这套契约，其消费方（旧 RunDetailPage / Console 页面）
> 已在 v3 双画布改造中删除，因此本轮 `git diff` 会显示整段旧实现被替换。新实现覆盖同等语义并额外加上
> **事件缺口 → 权威 snapshot 重取** 与 **撤权即停止轮询**；旧实现“单帧损坏不终止整条流”的容错改为
> “该流中止 + 从最后完整 seq 走事件页补齐”，因为服务端 keepalive 是纯注释帧（`app/events/store.py::format_keepalive`
> 返回 `": keepalive\n\n"`），带 `data:` 的帧必须能通过校验才算可信事件，跳帧解释比静默吞掉更保守。

### 未完成 / 阻塞（不得计为 P6 通过）

- **服务端缺口，前端只能显式标注不可用**：统一 reports 全量分页（现仅 `?limit=100`）、任意 Run 比较端点、
  Agent trace / patch 审批与再验证、Coverage / Mutation / Formal / Synthesis 的结构化子资源、
  大波形服务端索引与窗口采样、活动通知持久化。计划里的这些接口目前**没有服务端实现**，本轮没有伪造。
- **未做实机浏览器验收**：本轮没有起 `uvicorn` + `vite dev` 对活栈点击，验证只有 typecheck / Vitest / build。
  事件流、摘要不符、下载取消这些行为目前只是 jsdom 级证据，需另开一轮浏览器验收补真实链路证据。
- P5 仍停在 P5a（迁移 + 领域模型），审批服务、子 Run 生成、前端 Patch Review 未接；本会话未继续 P5。
- P4 既有 BLOCKED（Formal/Synthesis/Netlist/OpenROAD/商业仿真、未接生产库、23 组需求 pending）不因前端新增视图而改变。

## 2026-12-07 P6（服务端只读侧）：报告全量分页、跨代次比较、结构化子资源、VCD 服务端索引

接续上一节列出的服务端缺口，本轮只做**只读侧**四项，不碰 P5 执行器。所有结论仍只来自工具真实产物
字节（`results.xml`、Verilator `fifo_dump.vcd`、`sby` 的 `status`/engine log、`yosys` 的 stat/netlist），
未接入的维度一律显式 `NOT_SUPPORTED` / `NOT_PUBLISHED`，不以 Run 状态或退出码推断，形式/综合结论
不冒充仿真 PASS（红线 1、8、9）。

### 已完成

- **服务端 VCD 索引与时间窗采样**（新增 `app/tools/eda/vcd_index.py`）：`index_waveform()` 解析真实
  Verilator 输出（`$version`/`$scope` 多行块、单比特值无空格），产出层级信号路径、change 计数、
  首末时间与 `time_unit_fs`；`sample_waveform()` 在服务端按 `[start, end]` + 指定信号 + `max_points`
  预算降采样，并同时返回被舍弃的总点数（`total_points > len(points)` 明确说明这是抽样，不假装完整）。
  以仓库真实夹具 `tests/fixtures/vcd/verilator-5.050/fifo_dump.vcd` 校准。
- **原生报告结构化投影**（新增 `app/workflow/unified/reports.py`）：testcases 只从**已按登记摘要复验**的
  `results.xml` 逐条投影，并与清单 `counts` 交叉核对，不符即 `ArtifactIntegrityError`；formal 读 `sby`
  的 status + engine 日志并强制 `signoff: false` / `simulation_pass: false`；synthesis 用
  `yosys.verify_synthesis_outputs()` 复算 cell / cell_types 后与登记指标比对，不符即断链。
  Coverage / Mutation 未接 P8 报告链路，只回答可用性与原因，不给数字。
- **reports 游标分页与服务端过滤**（`app/workflow/unified/runs.py::list_reports`）：`(created_at, run_id)`
  keyset 翻页，state / design_id / workflow_id / 关键字过滤全部落在 SQL，不再靠 `?limit=100` 截断后
  前端本地筛；`_like()` 转义 `\ % _`，防止搜索串退化成全表匹配；只列 `_PUBLISHED` 口径的 Run
  （清单指针 + 账本代次/状态/ref 全等，或追加账本之前的 legacy PASSED）。
- **任意两个已发布代次的比较**：`UnifiedReportService.compare()` 支持跨 Run/跨代次，逐字段产出
  `SAME / DIFFERENT / MISSING`（缺项记 MISSING，不填 0），并固定 `comparability_certified: false`、
  `regression_verdict: null` —— 只陈述事实差异，不推断改进或回归。
- **薄控制器**（新增 `app/api/v3/unified_reports.py::register_unified_report_routes`，在 `app/api/v3/app.py` 装配）：10 个 GET 路由
  （列表、详情、比较、testcases / formal / synthesis / coverage / mutation、波形索引与窗口）。列表用
  `Action.VIEW_EXECUTION`，子资源额外要求 `Action.DOWNLOAD_ARTIFACT`（`target_type=run_evidence`）；
  分页游标复用 IDE 的 HMAC `CursorCodec` 并绑定 scope/actor/resource/filter/sort，
  **缺 `IDE_CURSOR_KEY` 直接 `ConfigurationError` fail-closed**，不退化成明文游标。

### 本轮发现并修掉的真缺陷

- `list_reports` 原先把游标谓词一并拼进 `COUNT(*)`，导致**翻页越翻 `total` 越小**：真库实测第 4 页
  返回 `total=1`，而过滤命中量是 7，调用方无法据此判断总量与漏页。已把「过滤条件」与「游标条件」
  拆开，`total` 只反映过滤命中；集成测用 `walk()` 逐页收集 `total` 并断言 `== {7}` 锁死该不变量。
  这是实现对齐契约，不是改测试迁就实现。

### 门禁命令与结果（WSL，Python `/home/aw/.venvs/cda/bin/python`，离线依赖）

| 命令 | 真实结果 | 证据 |
|---|---|---|
| `python -m pytest tests/unit -q -p no:cacheprovider` | **2591 passed**，85.71s | 本轮终端输出 |
| `python -m pytest tests/unit/test_unified_reports.py tests/unit/test_vcd_index.py tests/unit/test_results_xml.py -q` | **80 passed**，15.84s（报告服务 + VCD 索引 65，`results.xml` 解析 15） | 本轮终端输出 |
| `CDA_STORAGE_IT=1 python -m pytest tests/integration/test_unified_reports_mysql.py -q -m storage_docker -p no:cacheprovider` | **7 passed**，33.64s；一次性 `mysql:8.4` + MinIO 容器，随机凭据，读真桶字节 | 本轮终端输出 |
| `CDA_STORAGE_IT=1 python -m pytest tests/integration/test_run_input_pin_mysql.py tests/integration/test_unified_published_dispatch_mysql.py tests/integration/test_unified_reports_mysql.py tests/integration/test_verification_tasks_mysql.py -q -m storage_docker --junitxml=scratch/p6-it-runs.xml` | **30 passed**，112.89s（覆盖 `runs.py` 改动的回归面） | `scratch/p6-it-runs.xml` |
| `CDA_STORAGE_IT=1 python -m pytest tests/integration/test_verification_plan_mysql.py tests/integration/test_workflow_canvas_mysql.py tests/integration/test_ide_design_api_mysql.py -q -m storage_docker --junitxml=scratch/p6-it-api.xml` | **46 passed**，206.58s | `scratch/p6-it-api.xml` |
| `CDA_STRICT_CI=1 CDA_STORAGE_IT=1 python -m pytest tests/integration/test_storage_docker.py tests/integration/test_run_store_mysql.py tests/integration/test_storage_isolation.py -q -p no:cacheprovider` | **6 passed**，6.17s；这是 `make test-mysql` 的等价展开（本次 WSL 登录 shell 里 `make` 不在 PATH，未改 PATH 与 Makefile） | 本轮终端输出 |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed**；本轮修掉 1 处 import 乱序、1 处 121 列超长行、1 处未使用导入、1 处 `UP012` | 本轮终端输出 |

新增文件：`app/tools/eda/vcd_index.py`、`app/workflow/unified/reports.py`、`app/api/v3/unified_reports.py`、
`tests/unit/test_unified_reports.py`、`tests/unit/test_vcd_index.py`、`tests/integration/test_unified_reports_mysql.py`；
改动文件：`app/workflow/unified/runs.py`（`list_reports` 分页/过滤/total 口径）、`app/api/v3/app.py`（路由装配）。
未改动实时库、桶、用户账号与既有迁移 DDL；工作区里其他会话遗留的未提交修改保持原状，不归为本轮。

### 未完成 / 不得计为 P6 通过

- **活动通知持久化**：服务端仍无通知存储与路由，前端只能靠 SSE + 事件页重放拼接。计划项未实施。
- **Agent trace / patch 审批与再验证**：依赖 P5 执行器（P5 仍停在 P5a），本轮未动。
- **前端尚未接入本轮新端点**：`web/src/api/` 里没有任何 `/reports` 客户端，`ReportsList` 仍是
  「仅作用于已加载的 ≤100 条」的本地过滤。服务端能力已就位，接线与实机浏览器验收是下一轮。
- **Coverage / Mutation 的结构化投影**：本轮只落可用性口径与原因；真实 `coverage.dat` 与变异报告的
  结构化解析属 P8 范围，未接，因此报告页不会显示任何覆盖率或变异数字。
- 集成测的清单是**测试用生产模型写入的合法清单**（真桶 staging + 真账本行），不是真实 Agent 执行产生的
  Run；它证明读路径、摘要复验与断链行为，**不证明执行链路端到端**，也不构成任何仿真 PASS 证据。
- **全套门禁未跑**：本轮只跑 `tests/unit` 全量、ruff 与报告相关的 MySQL 集成分片；
  `make verify`（真 Verilator/Cocotb 链路 + p55 确定性门禁）与 `make strict`（`tests -W error` 全量）
  本轮未执行，不得被本节记录成已通过。
- P4 既有 BLOCKED（Formal/Synthesis/Netlist/OpenROAD/商业仿真工具链、未接生产库、23 组需求 pending）
  不因新增只读端点而改变。

## 2026-12-07 P5b（服务端补丁审批 + Re-verification 闭环）：登记、CAS 审批、派生子 Run、谱系

接续 P5a（unified_17 迁移 + 领域模型），本轮做**服务端审批与子 Run 闭环**：失败 Run 上登记
RTL 补丁提案 → 批准/拒绝（CAS + 幂等 + 批准前复验）→ 批准后 reverify 派生新 Revision + 新 Plan +
子 Run，谱系落库。不做前端 Patch Review、不做 P5c Agent 执行器本体。父 Run 的 FAILED 结论永不
改写（红线 1/9）；补丁只允许动 RTL，测试与 Reference Model 的 protected digest 在登记时从真实
文件摘要算出、批准时复验，不等即提案失效（红线 4）；DB 锁内不访问 MinIO。

### 已完成

- **PatchStore**（`app/verification/patch_store.py`）：三表读写。库级一致性兜底：
  `UNIQUE(proposal_id, action, request_digest)` 保证审批重放不产生第二行决定；
  `run_lineage.child_run_id` 唯一 + `UNIQUE(parent_run_id, proposal_id, reverify_operation)`
  保证「同一提案重复点 Re-verify 只拿到同一个子 Run」由库约束而非应用层记忆。
- **PatchService**（`app/verification/patch_service.py`）：
  - `register`：只接受真实 FAILED Run 的失败 stage；提案文件必须存在于 base Revision 且字节
    确有变化；无字节变化 / 幽灵路径 / 空提案 / 错 stage / Agent 关闭却声明 LLM 调用一律拒绝。
    proposal_id 由内容身份派生，同内容重放返回同一提案（`created=False`）。
  - `approve` / `reject`：`decision_version` CAS；同请求（同 request_digest）重放返回同一
    decision_id；批准前复验 base pin 未漂移（`BASE_PIN_DRIFT`）、protected 未变
    （`PROTECTED_INPUT_CHANGED`）、Revision 未被替换（`REVISION_REPLACED`）、父 Run 未取消
    （`RUN_CANCELED`）；默认最多 3 个修复世代（`GENERATION_LIMIT`）与 LLM 调用预算
    （`BUDGET_EXCEEDED`）在登记与批准两侧都校验。
  - `reverify`：仅 APPROVED 提案可派生；`commit_derived` 走真实草稿 CAS 提交新 Revision
    （不动用户草稿、head 前进即失效）；派生 Plan 后 `ManagedRunSubmission.submit` 提交子 Run，
    同 operation 中断重放收敛到同一子 Run（`reused=True`）。
- **9 个 v3 端点**（`app/api/v3/unified_patches.py`，`app/api/v3/app.py` 装配）：
  `GET .../runs/{id}/agent-trace`、`GET .../patches`、`GET .../patches/{pid}`、
  `GET .../patches/{pid}/patch|trace|diff`（字节下载，摘要复验）、
  `POST .../patches/{pid}/approve|reject`、`POST .../runs/{id}/reverify`。
  审批走新增 `Action.REVIEW_PATCH`（DEVELOPER，入 AUDITED_ACTIONS）+ CSRF +
  `require_executable_workspace`；控制器只做参数校验与转发，业务全在服务层。
- **契约演进两处（均向后兼容，历史行原样可读）**：
  - `VerificationPlanBody` 增服务端派生来源标记 `derived_from`（如 `reverify:<operation>`）：
    Plan 表有 `UNIQUE(task_id, checksum)`、旁表 `UNIQUE(plan_version_id)`，「同配置、不同基准
    Revision」的派生必须靠正文差异合法成新版本。None 时从 `payload()` 剔除，历史 body_json
    无该键 → checksum 不变；`SkipJsonSchema` 隐藏该字段，旧 OpenAPI 契约摘要原样保留
    （`legacy_hashes_immutable` 基线不改一字）。同配置＋同 operation 的重放命中内容去重拿回
    同一版本；不同提案的派生各自成版。
  - `patch_models._artifact_identity` 排除 `version`：ArtifactStore 同内容重写会分配
    version+1（duplicate_of），若身份含 version 则登记幂等失效。内容身份只取
    run_id/name/filename/checksum/size_bytes/media_type/kind。

### 本轮发现并修掉的真缺陷

- **登记幂等失效**：`_artifact_identity` 原含 artifact version，同内容重放因 version+1 得到
  新 proposal_id。修为内容身份排除 version，集成测断言重放 `created=False` 且 id 不变。
- **同配置派生撞库唯一键**：reverify 复制父 Plan 正文 append 时撞
  `verification_plan_content UNIQUE(task_id, checksum)`（1062）。曾尝试 `deduplicate=False`
  绕过去——绕不过 DB 唯一键，已回退该参数；正解是上面的 `derived_from` 正文差异，
  幂等语义仍由内容去重承担，没有放宽任何约束。

### 门禁命令与结果（WSL，`.venv/bin/python`，ruff 走 `uv tool run --offline`）

| 命令 | 真实结果 | 证据 |
|---|---|---|
| `uv tool run --offline ruff check app tests` | **All checks passed** | `scratch/p5b_final.log` |
| `.venv/bin/python -m pytest tests/unit -q -p no:cacheprovider` | **2592 passed**，118.81s（含 `test_patch_models.py` 25 个；`test_ide_baseline` 旧契约摘要基线原样通过） | `scratch/p5b_final.log` |
| `CDA_STORAGE_IT=1 .venv/bin/python -m pytest tests/integration/test_patch_lineage_mysql.py -q -p no:cacheprovider` | **9 passed**，41.98s；一次性真 `mysql:8.4` + MinIO 容器，非 skip/deselect | `scratch/p5b_final.log` |

集成测 9 个用例（`tests/integration/test_patch_lineage_mysql.py`，真 MySQL+MinIO 全链路装配）：
全链路（登记→内容幂等→批准→请求重放同 decision→重复批准 STATE_NOT_APPROVABLE→reverify→
草稿不动/head 前进→父 Run FAILED 保留→reverify 重放 reused→谱系 1 行）、并发双批准单赢家
（threading.Barrier）、取消后迟到批准拒绝、head 前进拒绝批准、protected 篡改失效、
世代上限与 LLM 预算、伪造/空登记拒绝、reverify 前置与 CAS_MISMATCH、scope 隔离。

新增文件：`app/verification/patch_store.py`、`app/verification/patch_service.py`、
`app/api/v3/unified_patches.py`、`tests/integration/test_patch_lineage_mysql.py`；
改动文件：`app/verification/patch_models.py`、`app/verification/task_models.py`、
`app/api/v3/app.py`（装配）、`app/api/v3/schemas.py`、鉴权 Action 表。
未改动既有迁移 DDL、实时库、桶与用户草稿。

### 未完成 / 不得计为 P5 通过

- **P5c Agent 执行器本体未做**：登记的提案来自服务层 API（测试/调用方提供补丁字节），
  没有真实 LLM Debug 循环产生提案；Model/Account 接入未动。
- **前端 Patch Review 未接**：`web/src` 无 patches 客户端与审批 UI，端点只有 HTTP 层证据。
- **identity2 的子 Run 不可提交**：`require_legacy_draft_authority` 对 identity2 fail-closed，
  派生子 Run 目前只覆盖 legacy 草稿权威路径；这是既有边界，本轮未扩。
- **EXPIRED 状态无 TTL**：提案过期依赖审批时复验失败推进，没有后台过期任务。
- 集成测的 FAILED Run 是**测试用生产模型写入的合法清单**（真桶 Manifest + 真账本行 + stage
  UPDATE），不是真实 Agent/EDA 执行产生的失败；它证明审批、谱系与幂等契约，
  **不证明 Debug 执行链路端到端**，不构成任何仿真 PASS/FAIL 证据。
- `make verify` / `make strict` 本轮未执行，不得被本节记录成已通过。
- P4 既有 BLOCKED 不因新增审批端点而改变。

## 2026-12-07 P5c：统一 Run 持久 Debug 执行器与 replay＋真实仿真验收

状态：本轮服务端执行器子任务及下列门禁完成，**整个 P5 仍在实施中**。本节接续并更新上节“执行器未做”的历史状态；不把 replay 当 live，不把本地 Runtime 测试脚手架当受管容器端到端。计划文件未修改，工作区既有未提交修改保留，无 commit/push、无外网模型请求、无实时库/桶迁移。

### 实现与保护边界

- 追加 `unified_17b_debug_execution` / `platform_debug_executions`，既有 `unified_17` 不改。`DebugExecutionStore` 为每个父 Run 保存唯一预算、模型 pin、业务 checkpoint、租约与 fence；换 actor/stage 不得重置调用数。租约比较/续租使用 MySQL `UTC_TIMESTAMP(6)`，不依赖 API 主机时钟。
- 调用前持久预扣并保存 pending prompt；未知中断不退款，恢复记 `INTERRUPTED_UNKNOWN`。响应落地后从 apply 恢复，不重复调用模型；并发 claim 单赢家，取消/失租后的迟到提案被 fence 拒绝。提案插入与执行态 `PROPOSED` 在同一事务提交，注入故障时整体回滚。
- `app/agent/unified_debug.py`：Main Graph＋Verification/Debug/RTL Design 子图，由 `collect/infer/apply/register` 业务 phase 重建入口；State 只放小状态及 ArtifactRef。**不是 LangGraph 原生 checkpointer saver**。
- `DebugService`：只接受冻结 Plan 启用 Agent、已发布原生 XML 的 FAILED 仿真阶段；复核 testcase 数量与发布计数，读取冻结源码、工具日志截取和可选 VCD 末尾 10% 有界窗口。窗口不声称是首个失败时刻；源码超过 192 KiB 或整体上下文超过 300000 字符直接拒绝，不静默截断源码。
- 模型仅能返回 Pydantic `DebugOutput`：实际证据 checksum、理由和最多 6 个精确 SEARCH/REPLACE，双向计行最多 40 行。只改允许的 `.sv/.v`，不改 protected 文件、端口或参数；宏/include/多模块保守拒绝，`default_nettype/timescale` 必须保持不变。结构错误有限重试，禁止模型命令或自报仿真 PASS；父 Revision/FAILED 清单不变。
- Provider/Settings 惰性装配；冻结 mode/model/provider revision/config digest/max calls，恢复配置漂移拒绝；replay 不读 Provider 数据库。调用预算取 Plan 调用数、迭代数与模型限额的最小值。
- 5 个 v3 端点：`POST .../runs/{id}/debug` 建账（202 **不表示后台执行**）、`POST .../debug/resume` 同步续跑、`POST .../debug/cancel`、`GET .../debug`、`GET .../debug/trace`。写侧沿用权限、可执行工作区与 CSRF；Trace 额外检查下载权限。单服务实例最多 2 个同步执行，满额立即拒绝；取消阻止迟到提交，不宣称立即中止在途模型 HTTP 调用。
- Trace 包含预算、模型模式与 prompt/response/context/candidate 引用，始终 `simulation_verdict: null`、`requires_approval: true`；批准后复用 P5b 新 Revision/Plan/子 Run 链，不直接改父 Run 结论。

### 本轮修复与回归

- 修正模型装配误读 `ResourceScope.tenant_id`，改为真实字段 `tenant`；新增离线解析与 Provider revision 竞态测试。
- 修正 `PatchStore.attempt_belongs` 对 stage-job 表不存在字段的引用，改为联合 Attempt 与统一 attempt lease 校验 scope/run/stage/job/fence；四样本真实 claim 正例与随机伪 attempt 负例均通过。
- 真 MySQL/MinIO 契约覆盖：预算持久/换 actor 不重置、claim 竞争、取消迟到、事务原子回滚、摘要损坏、租约到期换 fence、未知调用恢复、不合法模型输出耗尽预算、调用中取消、模型配置漂移、缺原生 XML 不建账且不解析/调用模型。
- API 单测覆盖 start 不执行、显式 resume/cancel/get/trace、VIEWER 拒写、跨 scope/缺 Run 不进入服务、Cookie CSRF、拒绝任意 command 字段。

### 实际门禁

Python/Ruff 命令通过 `wsl -d Ubuntu --` 执行，Python 为项目 `.venv/bin/python`；Git 检查在 Windows 执行。存储测试显式 `CDA_STORAGE_IT=1`，隔离 MySQL/MinIO 按模块顺序使用，非 skip/deselect。

| 命令 | 实际结果 | 证据 |
|---|---|---|
| `.venv/bin/python -m pytest tests/unit -q -p no:cacheprovider --junitxml=scratch/p5c-unit-01.xml` | **2625 passed**，96.61s | `scratch/p5c-unit-01.xml` |
| `env CDA_STORAGE_IT=1 .venv/bin/python -m pytest tests/integration/test_debug_execution_mysql.py tests/integration/test_patch_lineage_mysql.py -q -x -p no:cacheprovider --junitxml=scratch/p5c-second.xml --basetemp=scratch/p5c-it-20261207-02` | **22 passed**，375.60s；P5c 13 项（含四样本）＋P5b 9 项 | `scratch/p5c-second.xml` |
| `env CDA_STORAGE_IT=1 .venv/bin/python -m pytest tests/unit/test_unified_debug.py tests/unit/test_unified_debug_api.py tests/integration/test_debug_execution_mysql.py::test_missing_native_xml_cannot_start_or_resolve_model -q -p no:cacheprovider --junitxml=scratch/p5c-guards-final.xml --basetemp=scratch/p5c-it-20261207-03` | **34 passed**，44.03s；33 项单测复跑＋新增 1 项真存储拒绝用例，不与前两行简单累加 | `scratch/p5c-guards-final.xml` |
| `/home/aw/.local/bin/uv tool run --offline ruff check app tests` | **All checks passed** | 本轮终端输出 |
| `git -c core.whitespace=cr-at-eol diff --check -- PROGRESS.md app/agent app/verification app/api/v3 app/persistence tests/unit/test_unified_debug.py tests/unit/test_unified_debug_api.py tests/integration/test_debug_execution_mysql.py tests/integration/test_patch_lineage_mysql.py` | **PASS**；保留 LF/CRLF 提示，未改 Git 配置；未跟踪文件由 Ruff/pytest 加载验证 | 本轮终端输出 |

合计覆盖 23 个不同的相关集成用例（P5c 14＋P5b 9），不是全量 integration suite。

### 四个 FIFO 缺陷的本次原生 XML

计数格式为 tests/failures/skipped，seed 与 cocotb_seed 都为 7。每例均由本次 `CocotbRunner` 真实运行，模型响应为 `manual-test-fixture` Recording，经 `ReplayClient` 上下文指纹匹配回放；每例消耗 1 次持久预算。off-by-one 还注入“响应已落地后宕机”，重建服务后不再回放。审批由集成测试调用生产审批服务，不是浏览器人工点击验收。

| 缺陷 | 父 Run 原生失败 | 子 Run 原生结果 | evidence.json 目录（位于 `scratch/p5c-it-20261207-02/`） |
|---|---|---|---|
| `bug_full_off_by_one.sv` | **7/4/0** | **7/0/0** | `test_four_fifo_bugs_replay_app0/` |
| `bug_fwft_dout.sv` | **7/6/0** | **7/0/0** | `test_four_fifo_bugs_replay_app1/` |
| `bug_write_when_full.sv` | **7/3/0** | **7/0/0** | `test_four_fifo_bugs_replay_app2/` |
| `bug_reset_keeps_dout.sv` | **7/5/0** | **7/0/0** | `test_four_fifo_bugs_replay_app3/` |

各 `evidence.json` 保存父/子 Run ID、proposal ID、原生 XML 绝对路径及 protected digest。对应成功 XML 仍保留在：
- `scratch/run-20261207T082718Z-8752024278b04d67826bf154d88e507f/results.xml`
- `scratch/run-20261207T082826Z-0ddf1fd42bed4404a65af386a40ed25a/results.xml`
- `scratch/run-20261207T082938Z-ae472434a4934b09972fc140d9ad35e9/results.xml`
- `scratch/run-20261207T083051Z-f33b4379a1f3462b881ce1de85bf1746/results.xml`

四例运行前后及派生子 Plan 的验证资产均相同，protected digest 为 `sha256:d1b71ff38b0c2370cb919df2475e93926855136f391eb30cb21e703498b0ac9c`。测试与 Reference Model 未改；父 FAILED/Manifest 原样保留，失败 XML 没有被成功 XML 覆盖。

**执行边界**：调度、claim、Attempt、Manifest、提案、审批和派生走生产服务＋真存储；EDA 在 WSL 本地执行，`isolation: none`。Runtime 发布边界由测试脚手架接入，`container_execution_id` 仅为测试关联 ID；没有验证受管容器生命周期或远程执行身份，不得计为生产 Runtime 端到端。隔离库/桶不作为持久生产历史，验收索引及本地 XML 留存在上述 scratch 路径。

### 失败留痕与后续范围

- 首轮集成 **4 passed / 1 failed**：测试调用 `debug_prompt` 漏了必填 `feedback`，发生在真实父 Run 失败仿真之后、模型回放之前；补上空反馈后第二轮 22 项通过。首轮证据保留于 `scratch/p5c-first.xml`。
- API 首轮 **9 passed / 3 failed**：测试把 Pydantic Identity 当 dataclass 使用 `replace`，改为 `model_copy`；后续 12 项及本次全量单测通过。末轮 Ruff 发现该行超长，拆行后再次通过并复跑 33 项单测。未放宽仿真、权限或预算断言。
- 仍未完成：前端 Patch Review/Model Account 产品入口、identity2 子 Run 派生、自动后台 Debug Worker 与完整 DAG 失败分支/循环控制、生产受管 Runtime 的四样本闭环、live 模型可用性与至少一次 live 修复独立验收。
- 当前模型上下文未接自然语言需求/Specification；只接受有原生 XML 的仿真失败，不接受 lint/formal 等失败替代。`BLOCKED` 仅有模型状态定义，非 LLM 异常尚未统一转换为持久阻塞原因；异常释放租约保留 checkpoint 供显式续跑。
- 未执行本轮浏览器、前端门禁、`make verify`/`make strict`、生产备份恢复或商业 EDA；本轮只改后端。P4 既有 BLOCKED、P5b 的提案 TTL 与 identity2 边界不因本节通过而解除。

## 2026-12-07 P5d：identity2 子 Run 派生与可恢复绑定

状态：服务端补丁派生子任务完成并通过真存储集成；**整个 P5 仍在实施中**，接续 P5b/P5c，不改写其历史边界。下列数字读回自同日证据文件，计数为 tests/failures/skipped。

### 实现与保护边界

- 审批通过后按 identity2 规则派生独立子 Run：新 Revision / 新 Plan / 子 Run 分别绑定，验证资产与设计草稿保留（`test_identity2_child_preserves_assets_and_drafts`）。
- 派生分段可恢复，`append_plan` / `pin_plan` / `submit` / `insert_lineage` 四个中断点任一崩溃后重跑幂等收敛，不重复建 Revision/Plan，也不留下已提交但未登记的孤儿子 Run（`test_reverify_recovers_partial_derivation[*]`、`test_cancel_does_not_orphan_submitted_child_before_lineage`）。
- 并发审批单赢家、取消后迟到审批拒绝、head 前进后拒批、protected 绑定篡改拒批、伪造/空补丁拒登、reverify 必须先审批且走 CAS、跨 scope 隔离；generation 与调用预算来自 Plan，不由运行时改写。
- 父 FAILED Run 与原 Manifest 不因子 Run PASS 被改写，父结论仍为失败。

### 实际门禁（真 MySQL/MinIO，`CDA_STORAGE_IT=1`）

| 命令 | 实际结果 | 证据 |
|---|---|---|
| `env CDA_STORAGE_IT=1 .venv/bin/python -m pytest tests/integration/test_patch_lineage_mysql -q -p no:cacheprovider --junitxml=scratch/p5d-identity-04.xml` | **21 passed / 0 failed / 0 skipped**，197.013s | `scratch/p5d-identity-04.xml` |

**边界**：LLM 为 replay Recording、EDA 在 WSL 本地 `isolation: none`，非受管容器、非 live；审批由集成测试直调生产审批服务，不是浏览器人工点击。

## 2026-12-07 P5e：后台 Debug Worker、取消、审批 TTL 与逐节点权限

状态：后台执行与控制侧完成并通过真存储集成 + 后端全量单测；**整个 P5 仍在实施中**。

### 实现与保护边界

- 后台 Debug Worker 在 claim 前后**复核权限/主体/凭据**，异常持久化为 BLOCKED 而非假成功（`test_background_worker_rechecks_permissions_and_persists_blocked[before_claim/after_response]`）。
- 取消收口：取消 repair 保留失败 Manifest 与决策历史；debug/提案前取消父 Run 阻止迟到启动；派生中取消被拒且子 Run 可独立取消（`test_cancel_repair_preserves_failed_manifest_and_decisions`、`test_cancel_failed_run_before_debug_or_proposal_prevents_late_start`、`test_cancel_during_derivation_refuses_and_child_has_independent_cancel`）。
- 审批到期用数据库时钟比较，不依赖 API 主机时钟（`test_approval_deadline_uses_database_clock`）；等待中的提案被取消时关闭 debug，不调用模型/容器（`test_cancel_waiting_proposal_closes_debug_without_model_or_container`）。
- 服务失败（非法输出 / 调用中取消 / 模型配置漂移）一律不发布提案（`test_service_failures_never_publish_a_proposal[*]`）。
- 四个 FIFO 缺陷 replay 下重跑并派生子 Run 原生 XML 判定，与 P5c 同口径（`test_four_fifo_bugs_replay_approval_child_native_xml[*]`）。

### 实际门禁

| 命令 | 实际结果 | 证据 |
|---|---|---|
| `env CDA_STORAGE_IT=1 .venv/bin/python -m pytest tests/integration/test_patch_lineage_mysql tests/integration/test_debug_execution_mysql -q -p no:cacheprovider --junitxml=scratch/p5e-control-it-01.xml` | **45 passed / 0 failed / 0 skipped**，591.153s（含四 FIFO replay 原生 XML） | `scratch/p5e-control-it-01.xml` |
| `.venv/bin/python -m pytest tests/unit -q -p no:cacheprovider --junitxml=scratch/p5e-unit-all-02.xml` | **2638 passed / 0 failed / 0 skipped**，107.455s | `scratch/p5e-unit-all-02.xml` |

**边界**：replay + `isolation: none`，非受管 Runtime 生命周期、非 live；`container_execution_id` 仅为测试关联 ID。完整画布 DAG 的 WAITING_APPROVAL / on_failure 循环调度**尚未在统一执行侧实现**（见 P5 收尾与 p5-control）。

## 2026-12-07 P5f：Patch 后端 HTTP 与前端产品接线

状态：Patch/Debug HTTP、前端 Patch Review / Trace / 父子 Run / Model-Account 入口完成；本会话复跑确认前端 84/755、后端 2654、typecheck/build/Ruff，57 项 HTTP 与 P5d/P5e 数字同日证据文件经 `Get-ChildItem` + 逐文件读回核实存在。整个 P5 仍在实施中。

### 实现与保护边界

- 后端 v3 HTTP：提案元数据派生字段不改持久对象、子 trace 校验归属、被拒决策保留机器码与权威版本（CAS 412 / RUN_CANCELED 409）、VIEWER 只读、下载需显式产物授权、跨 scope/缺失 Run 隐藏、Cookie 写操作要 CSRF、payload 拒绝模型命令字段（`test_unified_patches_api`）。
- 前端 `AgentRepairPanel`：三元并行读取 patch bundle / base Revision / unified diff，SHA-256 逐文件复算、4 MiB 上限，校验不过即「Content was not displayed」；逐文件 Review 且全文件字节核验后才允许 Approve；Approve 不自动 reverify，仅 approved 且无 lineage 才可创建验证子 Run；身份不符或下载 401/403/404 时隐藏内部缓存 RTL（`denied`）。
- `web/src/api/workspace.ts` 严格 parser：generation 1..3、lineage 父≠子、new_revision≠parent、protected 角色白名单且至少含 test/reference_model、path 不与 changed files 重叠、call_limit/calls 上下界、provider 字段形态、checkpoint phase 受限。

### 实际门禁

| 命令 | 实际结果 | 证据 |
|---|---|---|
| `.venv/bin/python -m pytest tests/unit/test_unified_patches_api.py tests/unit/test_unified_debug_api.py tests/unit/test_patch_models.py -q -p no:cacheprovider --junitxml=scratch/p5f-api-unit-01.xml` | **57 passed / 0 failed / 0 skipped**，30.567s | `scratch/p5f-api-unit-01.xml` |
| `npm run test -- <Patch Review / 模型解析等 5 文件> --reporter=json`（本会话复跑） | **84 passed / 0 failed**，success=true | `scratch/p5f-ui-unit-04.json` |
| `npm run test -- --reporter=json`（前端全量，本会话复跑） | **755 passed / 0 failed**（73 文件），success=true | `scratch/p5f-ui-all-01.json` |
| `.venv/bin/python -m pytest tests/unit -q -p no:cacheprovider --junitxml=scratch/p5f-unit-all-01.xml`（本会话复跑） | **2654 passed / 0 failed / 0 skipped**，104.277s | `scratch/p5f-unit-all-01.xml` |
| `tsc --noEmit` / `vite build` / `ruff check app tests` | 均通过（build exit 0，Ruff All checks passed） | 本轮终端输出 |

**边界**：HTTP/Vitest 夹具不是仿真，PASS 判定仍只认 `results.xml`；Monaco Diff 在 jsdom 下走受控降级（`import.meta.env.MODE !== "test"` 才启用真实编辑器），**未做真实浏览器交互验收**；replay 不当 live。

## 2026-12-07 P5 收尾：仍未完成项与外部阻塞

- **完整画布 DAG（p5-control）**：`app/workflow/unified/models.py` 的 `StageKind` 无 AGENT_DEBUG/RTL_PATCH/REVERIFICATION/ANALYSIS，`StageState` 无 WAITING_APPROVAL；`published.py` 的 `ORCHESTRATION_KINDS` 在 compile 阶段拒绝编排节点；`state.advance()` 只处理数据边、不处理 control_edges。这是**有意的架构边界**：P5 的「工作流 Debug、等待审批、取消、后台续跑」由服务链 + 独立子 Run 实现（`Orchestrator.request_cancellation`、PatchStore 审批 CAS+TTL、后台 Debug Worker claim 前后权限复核、`app/agent/unified_debug.py` checkpoint 恢复），均有 P5c/P5d/P5e 真存储集成证据；不得靠放宽/删除 `published.py` 的编排拒绝来「完成」DAG。统一执行器原生 DAG 失败回环调度属计划 P6+ 独立设计（见 `docs/decisions.md` DP-1），**不在 P5 范围，也不算 P5 缺陷**。
- **受管 Runtime / live / 浏览器（p5-accept）**：本轮回归门禁全绿（后端 unit 2654、前端 755、typecheck/build/Ruff）。三类外部端到端逐条区分：**live 修复闭环已于 2026-12-08 用真实 `LLM_MODE=live` 跑通两例并归档**（见下文「P5-live」小节）；**受管 Runtime 端到端已于 2026-12-08 用一次性隔离栈 + `EDA_ISOLATION=docker` 受管容器跑通四 FIFO（父子均带真实 `container_execution_id`，见下文「MR-4」小节）**；`BLOCKER-015` 的 live、受管 Runtime、真实浏览器三项据此全部解除（浏览器见下文「P5b」小节：真实浏览器 `xtp111` 走通 Review→Approve→子 Run（真实受管容器 PASSED 7/0/0）→下载重算 checksum，并经 MinIO 直接重算独立取证），补丁均为金样登记非 live 推理、浏览器本轮单样本，不以 replay/本地脚手架顶替。

## 2026-12-08 P5-live：真实 `LLM_MODE=live` 修复闭环单独验收

状态：计划 P5 集成条款要求的「至少一次 live 修复单独验收」完成——两例 FIFO 缺陷用真实模型推理跑通 Debug→提案→审批→子 Run→原生 XML 全链，**live 部分解除**（受管 Runtime / 浏览器仍记 `BLOCKER-015`）。整个 P5 仍在实施中。

### 前置探测（只读、不回显密钥，`scratch/tools/p5_live_probe.py`）

- 本机 `~/.config/chipdesign-agent/env.qianwen`（`deepseek-v4.1-flash` @ `https://maas.qianwenaiapi.com`）与 `env.qwen`（`qwen4-max` @ `https://dashscope.aliyuncs.com`）均含非空 `LLM_API_KEY`（len=116），文件默认 `LLM_MODE=record`。
- 关键更正：配置里的 `LLM_BASE_URL` 缺 OpenAI 兼容前缀 `/compatible-mode/v1`；生产 `HttpChatClient` 直接追加 `/chat/completions` 会命中错误路径（`dashscope` 报 TLS EOF、根路径异常）。补上前缀后单发 `/chat/completions` 冒烟（`scratch/tools/p5_live_smoke.py`）返回 `{"ok":true}`，证明 live 端到端可用。
- 本机 DNS 间歇 `EAI_AGAIN`：`maas.qianwenaiapi.com` 时通时不通，一次闭环里会出现多次 `LLM_UNAVAILABLE`，靠反馈重试才拿到有效响应。

### 实现与保护边界

- 复用生产 `DebugService`/`PatchService` + 一次性真 MySQL/MinIO（`isolated_unified_storage`，`--pull=never`）+ 宿主真 Verilator 5.050/Cocotb（`isolation: none`）；与 replay 用例唯一区别是把 `resolve_debug_model` 的 env 换成真实 `LLM_MODE=live`（`providers=None, settings=None` 走 env 而非库），模型输出为真实推理。
- 修复预算由 replay 的 2 回合提到 4 回合（`AgentRepairPolicy(max_iterations=4, llm_calls_budget=4)`），仅为容纳 DNS 重试；世代上限仍守 2、`requires_approval` 不变、不改测试/Reference Model（`assets_unchanged=true`）。
- 诚实归档：`trace` 每个 call 的 `mode` 必须为 `live`（两例均满足），否则判非 live；父 FAILED Run 与原 Manifest 不因子 Run PASS 改写（`parent_manifest_unchanged=true`）；PASS 只认 child `results.xml` 真实计数。
- 脚本与证据：驱动 `scratch/tools/p5_live_e2e.py`，逐样本证据 `scratch/p5_live_evidence_<bug>.json`。

### 实际结果（真实执行读回，计数为 tests/failures/skipped）

| 样本 | 父仿真 | Debug | 子 Run 原生 XML | 结论 | 证据 |
|---|---|---|---|---|---|
| `bug_write_when_full.sv` | 7/3 FAILED | 2 次 live 调用（含 1 次 `LLM_UNAVAILABLE`）→ PROPOSED | 真 Verilator **7/0/0 PASS**，父 FAILED 不变、assets 未改 | **CLOSED_LIVE_PASS** | `scratch/p5_live_evidence_bug_write_when_full.sv.json` + child `run-20261208T015418Z-…/results.xml` |
| `bug_reset_keeps_dout.sv` | 7/5 FAILED | 4 次 live 调用（3 次 `LLM_UNAVAILABLE`）→ PROPOSED | 真 Verilator **7/0/0 PASS**，父 FAILED 不变、assets 未改 | **CLOSED_LIVE_PASS** | `scratch/p5_live_evidence_bug_reset_keeps_dout.sv.json` + child `run-20261208T015917Z-…/results.xml` |

另有两次诚实失败留证（不改判为通过）：`bug_write_when_full` 首次以 2 回合预算跑成 `EXHAUSTED/NO_PROPOSAL`；`bug_reset_keeps_dout` 首次 4 次调用全落 `LLM_UNAVAILABLE`（DNS 抖动）→ `NO_PROPOSAL`。

**边界**：四样本未全以 live 跑（`bug_full_off_by_one`/`bug_fwft_dout` 仍只有 replay 证据）；live 走本地 `isolation: none`，非受管容器 Runtime、非真实浏览器点击审批；`env.qwen`（dashscope）本机 TLS/DNS 不稳未纳入 PASS。

## 2026-12-08 MR-4：受管 Runtime 四样本端到端闭环（真实 docker 容器，非 `isolation: none`）

状态：`BLOCKER-015`「受管 Runtime 端到端」完成——四个固定 FIFO 缺陷样本各在一次性隔离栈内跑通「缺陷 RTL → 受管容器真实 FAILED → 登记补丁 → 审批 → reverify 派生子 Run → 受管容器真实 PASSED 7/0/0」，父子仿真均带**真实** `container_execution_id`。至此 `BLOCKER-015` 的 live 与受管 Runtime 两项解除，仅剩真实浏览器验收 OPEN。整个 P5 仍在实施中。

### 前置与栈装配（`scratch/tools/serve_unified_isolated.py --driver`）

- 依赖实测：WSL `docker 29.9.3`；镜像齐（`cda-eda:unified-scratch-yaml603`、`cda-eda:unified-frozen-fifo-v6`、`mysql:8.4`、`bitnamilegacy/minio`）；venv `/home/aw/.venvs/cda` 依赖 env-ok。
- 隔离栈：随机 `suffix` 起一次性 `cda-uni-mysql-<suffix>` + `cda-uni-minio-<suffix>`（`--pull=never`），平台库 `cda_unified_scratch_<suffix>`、桶 `cda-unified-scratch-<suffix>`（满足 `require_unified_scratch_configuration`），追加统一 DDL + 回填；实时 `cda_test`/`cda_main` 一个字节不碰。
- 受管执行：`build_unified_worker` 装配 `ManagedEDARuntime`+`ManagedDockerExecutor`（`HostSandboxController`），后台线程 `run_once→reconcile_pending` 自动派发 queued 阶段并真实 `docker create/start` 受管容器（`cda-eda@sha256:c6483fee…`，`--network=none --read-only --pids-limit=256 --user=1000:1000 --tmpfs=/tmp`，`python -m app.tools.eda.job_simulation --design fifo`）→ `StagePublicationStore.publish`（真 `container_execution_id`）→ `RunManifestStore.finalize`。

### 驱动与取证（`scratch/tools/mr_four_sample.py`）

- 复用生产 `Harness`（补丁链）+ `EDITS` 金样修复文本 + `assets()` protected 资产；把提交镜像换成真实受管 digest、作用域对齐 Worker 的 `local/default/dev`（否则 Worker 领不到）。
- 只 `submit` 后等终态，**不手工 dispatch**（后台 Worker 已 `reconcile_pending` 派发，重复 dispatch 会竞争并返回 False）；读取走 `RunManifestStore.read_document` + `UnifiedArtifactBytes.read_verified`（统一隔离键布局），**不能**用 `ArtifactStore.read_bytes` 落历史 `<run_id>/...` 键（首轮即因此 `ArtifactNotFoundError`，修复后 4/4）。
- 红线取证（1/4/9）：PASS/FAIL 只认容器发布进 MinIO+MySQL 的原生 `results.xml` 计数；父 FAILED 与其 Manifest 全程不被子 Run 改写；protected 资产 checksum 前后一致；父子均带真实 `container_execution_id`；候选补丁文本来自金样、标注 `proposal_source="golden-register (not live LLM)"`，不谎称 live。

### 实际结果（`scratch/mr_four_sample_evidence.json`，`closed=4/4`，计数 tests/failures/skipped）

| 样本 | 父仿真（真实 FAILED） | 子 Run（真实 PASSED） | container_id（父/子，真实） | Manifest 未改 / 资产未改 |
|---|---|---|---|---|
| `bug_full_off_by_one.sv` | 7/4 FAILED | 7/0/0 PASS | `4498c3574846477c8b3640fdbcff7855` / `ed738d30d0474a5caa964fe2ca8df04d` | true / true |
| `bug_fwft_dout.sv` | 7/6 FAILED | 7/0/0 PASS | `a2fa39dc931047e8970841c17512ad49` / `7376ba42f3b047f7bed0822e0ddcd8d6` | true / true |
| `bug_write_when_full.sv` | 7/3 FAILED | 7/0/0 PASS | `a755640fb8fd4e46a4be7b6948aaef9e` / `1bc4289d0d04497f81dff48598884d32` | true / true |
| `bug_reset_keeps_dout.sv` | 7/5 FAILED | 7/0/0 PASS | `b7893fd148fa482989792e6632943dc1` / `a61a69ef3b9243f88c81715ca88a9636` | true / true |

原生 XML 留证于 `scratch/mr4_<run_id>_{pass,fail}.xml`（父 `failures>0`、子 `tests=7 failures=0 skipped=0`，含真实 `hostname`=容器 id、`random_seed`、`/src/examples/fifo/verification/fifo_test.py` 行号）；运行日志 `scratch/mr-four.log`。启动脚本 `scratch/tools/run_mr_four_sample.sh`（`setsid`+绝对日志路径，规避 WSL 会话回收）。

**边界**：本条验收受管容器生命周期 + 真实远程执行身份的端到端闭环，补丁文本为金样（非 live 推理）；live 修复另见 P5-live（其走 `isolation: none`）；真实浏览器审批点击仍 OPEN。四样本均已以受管 Runtime 跑通，与 live 的四样本覆盖互不替代。

### 复现命令

```bash
# WSL，一次性隔离栈（跑完即收口拆容器，实时库不参与）
tr -d '\r' < scratch/tools/run_mr_four_sample.sh | bash
tail -f scratch/mr-four.log      # 看 [mr4] … → CLOSED_MANAGED_PASS 与 驱动退出码 = 0
```

## 2026-12-08 P5b：真实浏览器端到端验收（受管容器 + Monaco Diff + 审批 + 下载重算 checksum）

状态：`BLOCKER-015`「真实浏览器」项**已解除**——本机起真实服务、真实浏览器（非 jsdom/replay）用既有开发者账号 `xtp111` 登录，走通「Run 详情 → Review 补丁 → 浏览器内 `crypto.subtle` 重算校验 → Monaco 并排 Diff → 勾选确认 → Approve → 创建验证子 Run（真实受管容器 PASSED）→ 报告页下载并核验 `results.xml` checksum」全链。父 FAILED 结论与其 `results.xml`、protected 资产全程不被子 Run 改写。整个 P5 其余条款仍在实施中。

### 环境与装配

- 前端：PowerShell `npm run build` 重建 `web/dist`（node 工具链在 Windows 侧，WSL 无独立 node）；产物含 `editor.api-*.js` ~2.7MB chunk，为生产构建，`import.meta.env.MODE !== "test"` 故启用**真实 Monaco**（非桩）。
- 隔离栈：`serve_unified_isolated.py --keep-live --driver scratch/tools/mr_browser_seed.py`（suffix `b5acce550002`）——真 MySQL `cda-uni-mysql-*` + 真 MinIO `cda-uni-minio-*` + v3 API + 统一 Worker + `EDA_ISOLATION=docker` 受管容器（`cda-eda@sha256:c6483fee…`）。`--keep-live` 让栈在种子驱动跑完后常驻供浏览器操作。
- 同源入口：`serve_web.py --dist web/dist`（`CDA_V3_UPSTREAM` 指向隔离栈 API）监听 `8100`，反代 `/api/v3`；Windows 浏览器经 WSL2 `localhost` 转发访问 `http://localhost:8100`（secure context，`crypto.subtle` 可用），`/api/v3/health` 报 `auth=local_token`、`local_login_available=true`。

### 种子（`scratch/mr_browser_seed.py`，复用 MR-4 受管 Harness，停在 PROPOSED）

- 父 Run `f9c36224e548410ca5106e58663847c4` → 受管容器真实 **FAILED**（`tests=7 / failures=4 / skipped=0`），真实 `container_execution_id=b0d879c9e06a460182d315bc6e956b5c`，`results.xml` `sha256:b8a747b0…`。
- 提案 `ce0837352ea6cb01f62127b54dc56a71` → **state=proposed**，design `065b40cf…`、base revision `a2f92367…`、protected digest `sha256:d1b71ff3…`；UI 路径 `/workspaces/local/default/dev/runs/f9c36224…`。
- 种子仅落非敏感标识（`scratch/mr_browser_seed.json`），**不写任何口令**；审批与派生子 Run 由浏览器点击完成。

### 浏览器走查（子代理驱动，逐步截图）

- `xtp111` 登录（明文口令仅本次填入表单，绝不写入文件/记忆/PROGRESS）→ Run 详情 `AgentRepairPanel` →「Review bug_full_off_by_one.sv」。
- 面板显示「Verified base and proposed source checksums」＝**浏览器内** `crypto.subtle` 对 base/proposed 文本重算 SHA-256 与补丁钉住值一致后方渲染；随即挂载 **Monaco 并排 Diff**（`.code-diff`）。
- 勾选「I reviewed the changed RTL and protected input hashes」→「Approve patch」→ 服务端 `POST …/patches/ce08…/approve` → **200 OK**，提案 state 转 approved。
- 「Create verification child run」→ reverify 派生子 Run `937b445fa8044d1b89a073d95617e955`（**新 revision** `0b9ab6590fd541c69d811d6b42405c46`，未覆盖 base）；子 Run 在真实受管容器跑至 **PASSED**。
- 报告页 `/reports/937b445f…`「View results.xml」渲染「Checksum-verified XML testcases」表（浏览器 `verifyDownload` 重算 SHA-256 通过）+「Download results.xml」。
- 截图留证 `artifacts/accept-step1-login.png` … `accept-step7-child-status.png`（9 张，2026-12-08 11:33–11:36）。

### 独立取证（不采信子代理叙述，全部本机/服务端复算）

- 子 Run Manifest v4（直接读真实 v3 API 返回，非子代理转述）：stage `simulation` state `PASSED`、`reason=results_xml_verified`、`counts={tests:7,failures:0,skipped:0}`、`container_execution_id=597c826173f54f8eb8a624e39c6db61b`、result `checksum=sha256:0fa30c6a…`（`results.xml`，4305 B）、`runtime_profile=managed-simulation`、image `sha256:c6483fee…`。存 `scratch/child_manifest_v4.json`。
- 栈日志真实 `docker create`：`--read-only --network=none --cap-drop=ALL --security-opt=no-new-privileges --label cda.managed=1 --label cda.design_revision=0b9ab659… … python -m app.tools.eda.job_simulation`（真实受管执行，非 `isolation:none`）。
- MinIO 直接重算（`scratch/tools/be_minio_hash.py` / `be_minio_counts.py`，凭据运行时读自容器 env、不回显）：从桶 `cda-unified-scratch-b5acce550002` 取回对象并 sha256 —— 子 `4305 B = 0fa30c6a…`（= manifest 钉住）、父 `11373 B = b8a747b0…`（= 种子钉住，**父结论未被改写**）；XML 元素计数 子 `7 testcase / 0 failure / 0 error`、父 `7 / 4 / 0`。已存证 `scratch/browser_child_results.xml`、`scratch/browser_parent_results.xml`。
- fail-closed 观察：一次性 bootstrap 令牌在取 Manifest 后再用即返回「本地令牌已被使用」（401），符合预期；故 checksum 独立重算改走 MinIO 而非二次 API 下载。

**边界**：候选补丁文本来自金样登记（`golden-register`，非 live LLM 推理），与 MR-4 同一诚实口径——本条证明的是**真实浏览器 UI 生命周期 + 真实受管容器闭环**（含浏览器侧 `crypto.subtle` 重算与 Monaco 并排 Diff 实际挂载），不以 jsdom/replay 顶替；本轮为**单样本**（非四样本全跑浏览器）；登录用既有 `xtp111`（遵守用户规则，不建一次性账号）。

---

## 2026-12-08 验收会话：全量回归复跑 + ACCEPTANCE_REPORT + 拆栈

**目标**：独立验收会话生成 `ACCEPTANCE_REPORT.md`（数据只来自真实执行记录），复跑全量门禁确认绿，拆除一次性隔离栈。

### 真实复跑回归（`scratch/acceptance-verify.log`）

WSL 无 `make`，直接调 `make verify` 的实际编排器 `scripts/verify.py --python /home/aw/.venvs/cda/bin/python --record-dir out/records-p55-live`（`EDA_DOCKER_IMAGE=cda-eda:6.9`）：

- **lint**：`uv tool run --offline ruff check app tests` → `All checks passed!`，exit 0（0.3s）。
- **strict**：`pytest tests -q -W error`（`CDA_STRICT_CI=1`）→ **2737 passed, 245 deselected in 1138.80s (18:58)**，exit 0。集成段含真实 Verilator 仿真（`~/.local/eda/bin/make`→`g++`）与真 MySQL/MinIO 用例。
- **fifo**：`run_fifo_sim.py --expected-tests 7` → `tests=7 failures=0 skipped=0 verdict=PASS`，`results_checksum=sha256:21c9c60c…`，`make.run` 21.795s，exit 0。
- **p55-gate**：确定性单测 **67 passed**；红线 4 测试台/Reference Model checksum 未变；replay 基准 12 runs（`fixable_runs=9, fix_rate=0.889, negative_ok=3, hidden_overfit=0`），exit 0。`bug_fwft_dout` replay FAILED 为**预期**（两轮补丁被 `EDIT_RATIO_EXCEEDED` 拒绝，修复率只报告不作门禁）。
- `verify.py` 终态：ruff/严格测试/FIFO/Phase 5.5 门禁均通过，进程正常结束。

### 前端（`scratch/acceptance-{typecheck,build,ui-all2}.log/json`）

- typecheck PASS；build PASS（864 模块、793ms，`editor.api` 2701.98kB / `main` 670.59kB；仅 chunk-size 与 `INEFFECTIVE_DYNAMIC_IMPORT` 非错误警告）。
- vitest 首跑 **754/755（1 failed）**：`ProjectDetailPage.test.tsx:183` `expected '' to be 'Tape-out candidate.'`。单文件隔离重跑 5/5 通过 → 判定为全量并行下受控 `<textarea>` 由 `useEffect` 异步回填、测试同步读 `.value` 的**竞态**（非产品缺陷）。修复：第 183 行同步断言改 `await waitFor(...)`（**增强断言、未放宽、页面实现未改**）。重跑全量 **755 passed / 0 failed（201 suites）**。

### 证据独立复核与工具复探

- `scratch/tools/acc_count_xml.py` 重新统计 MR-4 8 份 + browser 子/父 + live 两样本 child/parent 的 XML 计数，与 JSON 钉住值逐项一致。
- `scratch/tools/acc_tool_probe.sh`（只读）：宿主 PATH 无 EDA 工具；`~/.local/eda/bin` 仅 `verilator/make/coverage`；`cda-eda:6.9` 镜像仅 `verilator`；`sby/yosys/openroad/iverilog/sv2v` 全 MISSING → Phase 9 形式/综合/Netlist、Phase 12 演示后端、商业仿真 **NOT_INSTALLED → BLOCKED**（与 P4 探测一致）。

### 产出与拆栈

- 生成 `ACCEPTANCE_REPORT.md`（243 行，9 节）：结论速览/本轮回归/受管四样本/live 两样本/真实浏览器/BLOCKED 边界/诚实更正/证据索引/结论。
- 拆栈（`scratch/tools/acc_teardown.sh`，`scratch/acceptance-teardown.log`）：SIGTERM 优雅停 `serve_web`(:8100) 与 `serve_unified_isolated`(:8101)，后者 `--keep-live` 清理自行移除 `cda-uni-{minio,mysql}-b5acce550002`；终态无 `cda-uni-*` 容器/进程、端口 8100/8101 释放，**共享 `cda-storage-minio` 仍 Up healthy 未触碰**（`cda-storage-mysql` Exited(127) 为既有状态，非本轮造成）。

**边界**：本轮未改变任何 BLOCKED 项（Phase 9/12/商业仿真 NOT_INSTALLED、BLOCKER-008 OIDC OPEN、P4 23 组需求 pending）；受管/live/浏览器三类外部验收的诚实口径（金样补丁、live 为宿主仿真 isolation none、浏览器单样本）沿用 P5b/MR-4/P5-live 记录，不因本报告通过而扩大。

## 2026-12-08 Feature-First 策略调整：统一管理员配置与 Provider 生命周期

状态：按「激进交付策略调整——解除环境就绪前置依赖」要求，完成下列产品功能实现。不要求所有外部环境就绪，只要求产品功能、接口、安全机制和错误状态处理已实现。

### 已实现

- **双 Canvas → Run 导航**：DesignVerifyPage 预检页接到既有 WorkspaceFlow VerifyPanel，传递准确 task/plan/revision，不自动提交 Run；保护资产漂移时禁止原地 pin。
- **Provider 配置消费**：`bridge_adapter_factory` 已改为消费数据库已审批 spec，不再硬依赖 `CDA_MCP_*` 环境变量；商业品牌（VCS/Xcelium/Questa）各有独立 Adapter 子类；OpenROAD 作为独立开源后端 Adapter（不采用商业许可模型）。
- **OIDC 动态配置**：`OidcSettings.from_store()` 从管理员设置中心读取，数据库优先、环境变量回落；`refresh_access_token()` 实现完整刷新生命周期；`OidcLoginResult` 捕获 refresh_token。
- **OIDC 管理员路由**：`/api/v3/settings/{tenant}/identity/oidc` 配置投影（脱敏）+ `/test` 连接测试（只做 discovery + JWKS 可达性，不执行真实登录，不伪造认证成功）。
- **前端 OIDC 管理页**：`IdentityOidcPage.tsx` 展示当前配置、连接测试按钮、结果展示；SettingsPage 新增 identity 分区内联展示 + 导航入口。
- **LLM Provider 扩展设置**：新增 `llm.timeout_s`（5–600）、`llm.max_concurrency`（1–100）、`llm.max_retries`（0–10）三项租户级设置，补全超时/并发/重试配置能力。
- **依赖锁定**：PyJWT 2.15.1 + cryptography 51.0.1 已通过 `uv pip compile --generate-hashes` 真实解析写入 `requirements.lock`。
- **EndpointGuard 修复**：`allow_private=True` 现在正确覆盖 loopback 地址，允许管理员批准的本地端点通过出站策略。

### 测试证据

| 命令 | 真实结果 |
|---|---|
| `~/.venvs/cda/bin/python -m pytest tests/unit/ -q` | **2696 passed**，98.16s |
| `npm --prefix web run typecheck` | **PASS** |
| `npm --prefix web test -- --run` | **73 files / 764 tests passed**，44.94s |

### 边界

- 未执行真实 OIDC IdP 登录（无真实 IdP 可用）；连接测试只验证 discovery + JWKS 可达性。
- 未执行真实商业 EDA 仿真（无许可证）；Provider 探测只验证配置完整性和端点可达性。
- 未执行真实开源 EDA 工具（yosys/sby/openroad NOT_INSTALLED）；Adapter 和配置接口已实现，工具缺失时返回 NOT_INSTALLED。
- 未拉取 Docker 镜像或安装新工具；本轮只实现产品功能，不要求环境就绪。
- 前端测试使用 mock 数据，不等于真实 API 集成；后端测试覆盖配置消费、验签、刷新、出站策略等核心逻辑。
- 未 Git commit；工作区累积改动保持原状，不擅自提交。

## 2026-12-09 Phase G+H: Unified FPGA/ASIC EDA Implementation Platform

### 概述

将 ChipDesign 从 RTL Verification + Synthesis Platform 演进为 Unified FPGA / ASIC EDA Implementation Platform。

### Phase G: Implementation Platform

#### G1: Capability Registry

- 新建 `app/tools/eda/capability.py`（205 行）：`EDATarget`、`ToolCategory`、`ToolCapability`、`ToolRegistration`、`CapabilityRegistry`
- 新建 `app/tools/eda/tool_registrations.py`（478 行）：13 个工具登记（Yosys、OpenROAD、OpenSTA、nextpnr、Vivado、Quartus、DC、Genus、Fusion Compiler、Innovus、PrimeTime、Tempus、Calibre）
- 四层事实模型：declared → probed → runnable → licensed

#### G2: Flow Definition

- 新建 `app/tools/eda/flow_definition.py`（201 行）：`FlowStage`、`FlowStageEdge`、`ImplementationFlow`（图验证+拓扑排序）
- 新建 `app/tools/eda/builtin_flows.py`（434 行）：6 条内置 Flow
  - FPGA: `fpga-opensource`、`fpga-vivado`、`fpga-quartus`
  - ASIC: `asic-opensource`、`asic-synopsys`、`asic-cadence`

#### G3+G4: FPGA/ASIC 实现模型

- 新建 `app/tools/eda/fpga_impl.py`（143 行）：`FPGATargetConfig`、`FPGAImplementationRequest`、`FPGAResourceUtilization`、`FPGATimingResult`、`FPGAImplementationReport`
- 新建 `app/tools/eda/asic_impl.py`（120 行）：`ASICTargetConfig`、`ASICImplementationRequest`、`ASICPPAMetrics`、`ASICImplementationReport`

#### G5: 商业 EDA 登记

- Capability Registry 已包含 DC、Genus、Fusion Compiler、Innovus、PrimeTime、Tempus、Calibre
- 商业工具通过 `synthesis_commercial.py` 的 `CommercialSynthesisBridgeAdapter` 桥接

#### G6: Artifact/PPA

- 扩展 `ArtifactKind`（+11：NETLIST、TIMING、PLACEMENT、ROUTING、BITSTREAM、GDS、DEF、SPEF、DRC、LVS、PPA）
- 扩展 `StageKind`（+8：STA、FLOORPLAN、PLACEMENT、CTS、ROUTING、BITSTREAM、DRC、LVS）
- 扩展 `EDAStatus`（+LICENSE_UNAVAILABLE）

#### Runner 持久化

- 新建 `app/tools/eda/fpga_runner.py`（275 行）：FPGA 多阶段执行 + ArtifactStore 持久化
- 新建 `app/tools/eda/asic_runner.py`（298 行）：ASIC 多阶段执行 + ArtifactStore 持久化
- 产物通过 `store.put_json()` / `artifact_file()` 写入 MinIO + MySQL

### Phase H: Execution Provider Interface

#### H1-H3: 统一执行接口

- 新建 `app/tools/eda/execution_provider.py`（466 行）
  - `ExecutionProvider` Protocol：`probe_tool` / `submit` / `query` / `cancel` / `collect`
  - `LocalExecutionProvider`：通过 ProcessExecutor 跑白名单命令
  - `RemoteExecutionProvider`：通过 McpBridgeAdapter 走 MCP 桥
  - `resolve_provider()`：根据配置选择本地/远程执行

#### H4: Runner 重构

- `FPGARunner` / `ASICRunner` 改为接收 `ExecutionProvider` 而非 `ProcessExecutor`
- 保留 `from_executor()` 向后兼容
- Runner 不再直接依赖执行传输细节

#### ToolAdapter 层

- 新建 `app/tools/eda/tool_adapter.py`（357 行）
  - `ToolAdapter` Protocol：`prepare_inputs` / `parse_metrics` / `classify_artifacts`
  - `YosysToolAdapter`：FPGA/ASIC 脚本生成、stat 报告解析
  - `OpenROADToolAdapter`：物理设计配置、area/timing/DRC 解析

### 前端

- 新建 `ImplementationCanvasPage.tsx`（221 行）：FPGA/ASIC 实现流可视化
  - Flow 卡片展示（阶段依赖图、工具绑定）
  - FPGA/ASIC 过滤器
  - 阶段状态图例
- 路由：`/workspaces/:tenant/:project/:workspace/designs/:designId/implementation`
- i18n 双语支持

### 测试证据

| 命令 | 真实结果 |
|---|---|
| `python -m pytest tests/unit/ -q` | **2851 passed**, 1 skipped |
| `npm --prefix web run typecheck` | **PASS** |
| `npm --prefix web test -- --run` | **73 files / 764 tests passed** |

### 新增测试

- `test_capability_registry.py`：31 项（Registry 操作、内置工具登记、能力评估）
- `test_flow_definition.py`：26 项（Flow 图验证、拓扑排序、内置 Flow 完整性）
- `test_impl_models.py`：26 项（FPGA/ASIC 模型验证、ArtifactKind 扩展）
- `test_impl_runners.py`：19 项（Runner 持久化、Provider 调用链）
- `test_execution_provider.py`：21 项（Protocol、LocalProvider、RemoteProvider）
- `test_tool_adapter.py`：22 项（Yosys/OpenROAD 参数转换和报告解析）

### 边界

- 未执行真实 FPGA/ASIC 实现流（yosys/openroad/nextpnr NOT_INSTALLED）
- 商业工具未真实执行（无许可证）；Adapter 和 Provider 接口已实现
- Implementation Canvas 使用内置 Flow 定义，未从后端 API 动态获取
- signoff 恒为 False，simulation_pass 恒为 False（红线不变）
- 未 Git commit；工作区累积改动保持原状，不擅自提交。

## 2026-12-09 Phase 11 确认 + API 端点 + 前端接线

### Phase 11: 波形感知调试与回归管理（确认已有实现）

审计确认 Phase 11 所有组件已完整实现：

| 组件 | 文件 | 状态 |
|---|---|---|
| 失败窗口采集 | `app/tools/eda/failure_window.py`（100 行） | ✅ 已有 |
| 调试上下文组装 | `app/agent/context/debug_context.py`（86 行） | ✅ 已有 |
| 回归数据库 | `app/persistence/regression_store.py`（349 行） | ✅ 已有 |
| 回归差异模型 | `app/models/regression_diff.py`（129 行） | ✅ 已有 |
| 波形引用 | `app/tools/eda/waveform.py`（29 行） | ✅ 已有 |
| 回归脚本 | `scripts/regress.py` | ✅ 已有 |
| 测试覆盖 | `test_regression_diff_v3.py`、`test_regression_archive.py`、`test_unified_regression.py` | ✅ 已有 |

### API 端点

新建 `app/api/v3/implementation.py`（277 行），提供只读 REST API：

| 端点 | 说明 |
|---|---|
| `GET /api/v3/implementation/tools` | 工具目录（支持 category/target/stage 筛选） |
| `GET /api/v3/implementation/tools/{name}` | 工具详情 |
| `GET /api/v3/implementation/flows` | Flow 列表（支持 domain 筛选） |
| `GET /api/v3/implementation/flows/{id}` | Flow 详情（含阶段顺序） |
| `GET /api/v3/implementation/stages` | 阶段类型枚举 |
| `GET /api/v3/implementation/categories` | 工具类别枚举 |
| `GET /api/v3/implementation/targets` | 实现目标枚举 |

已在 `app/api/v3/app.py` 注册路由。

### 前端接线

更新 `ImplementationCanvasPage.tsx`：
- 启动时调用 `GET /api/v3/implementation/flows` 获取 Flow 定义
- API 不可用时回退到内置数据
- 新增加载状态提示

### 测试证据

| 命令 | 真实结果 |
|---|---|
| `python -m pytest tests/unit/ -q` | **2863 passed**, 1 skipped |
| `npm --prefix web test -- --run` | **764 passed** |
| `npm --prefix web run typecheck` | **PASS** |

### 新增测试

- `test_implementation_api.py`：12 项（DTO 转换、目录筛选、Flow 完整性）

### 边界

- API 为只读，不接受写操作
- 前端 API 调用失败时静默回退到内置数据
- 真实工具执行仍受环境阻塞（yosys/openroad NOT_INSTALLED）
- 未 Git commit

## 2026-12-09 Execution Infrastructure（Phase F/G/H 完成）

### 概述

将 Sandbox 从匿名 Docker 容器升级为具有环境描述、资源配置、安全策略、租约管理、生命周期管理和可追溯性的 Execution Environment。

### Phase F: Lease / Heartbeat / Fencing

- 新建 `app/sandbox/leases.py`（444 行）
  - `SandboxLease`：实例级租约（instance_id + worker_id + fencing_token）
  - `SandboxLeaseStore`：租约获取/心跳/释放/撤销/过期扫描
  - `FencingDecision`：fencing token 校验结论
  - 核心场景：旧 Attempt 恢复后不能覆盖新 Attempt 的结果
- 33 项测试（`test_sandbox_leases.py`）

### Phase G: Cleanup Manager

- 新建 `app/sandbox/cleanup.py`（199 行）
  - `CleanupManager`：定时扫描过期租约 + 孤儿实例 + LOST 实例
  - `CleanupReport`：清理周期报告
  - 幂等操作，可后台运行
- 9 项测试（`test_cleanup_manager.py`）

### Phase H: Docker 安全加固

- 修改 `app/sandbox/models.py`：ContainerSpec +memory_swap_mib, +seccomp_profile
- 修改 `app/sandbox/controller.py`：docker create +--memory-swap, +--security-opt=seccomp
- 修改 `app/runtime/whitelist.py`：+memory-swap pattern, +seccomp pattern
- memory-swap 默认等于 memory（禁止 swap 绕过内存限制）

### 测试证据

| 命令 | 真实结果 |
|---|---|
| `python -m pytest tests/unit/ -q` | **2976 passed**, 1 skipped |
| `npm --prefix web test -- --run` | **764 passed** |

### 新增文件汇总（本轮 + 前轮）

| 文件 | 职责 |
|---|---|
| `app/sandbox/environment.py` | Environment + ToolchainManifest + ResourceProfile + SecurityProfile |
| `app/sandbox/instance.py` | SandboxInstance 状态机（10 态） |
| `app/sandbox/lifecycle.py` | SandboxLifecycleManager |
| `app/sandbox/leases.py` | SandboxLeaseStore + Fencing 校验 |
| `app/sandbox/cleanup.py` | CleanupManager |
| `app/tools/eda/managed_provider.py` | ManagedExecutionProvider |
| `docs/architecture/execution-infrastructure-audit.md` | 只读审计文档 |
| `docs/architecture/execution-infrastructure-design.md` | 设计与实现文档 |

### 边界

- Environment/Instance/Lease 当前为内存存储，生产需 MySQL 持久化
- gVisor/Firecracker Runtime Adapter 接口已预留，实现待需求驱动
- 磁盘配额/AppArmor/UserNS 依赖部署环境，当前使用 Docker 默认
- 未 Git commit

## 2026-12-09 Execution Infrastructure 最终交付

### Runtime Adapter 接口抽取

- 新建 `app/sandbox/runtime_adapter.py`（408 行）
  - `RuntimeAdapter` Protocol：11 个方法覆盖容器全生命周期
  - `DockerRuntimeAdapter`：包装 HostSandboxController
  - 通用模型：ResolvedImage / RuntimeContainerRef / RuntimeContainerSpec 等
- 20 项测试（`test_runtime_adapter.py`）

### Runner 接入 ManagedProvider

- `FPGARunner.from_managed()` — 支持 Environment/Resource/Security Profile 选择
- `ASICRunner.from_managed()` — 默认 `cda-eda-backend` 环境
- Runner 不再直接依赖 Docker 细节

### API 扩展

新增 4 个端点：
- `GET /api/v3/implementation/environments` — 环境列表
- `GET /api/v3/implementation/environments/{id}` — 环境详情
- `GET /api/v3/implementation/resource-profiles` — 资源档案
- `GET /api/v3/implementation/security-profiles` — 安全档案

### 前端更新

- ImplementationCanvasPage 新增 Environment 展示区
- 从 `/api/v3/implementation/environments` 获取数据
- i18n 双语支持

### 文档交付

| 文档 | 路径 | 内容 |
|---|---|---|
| 审计文档 | `docs/architecture/execution-infrastructure-audit.md` | 5 大模块审计 + 缺失分析 |
| 设计文档 | `docs/architecture/execution-infrastructure-design.md` | 架构总览 + 数据流 + 安全模型 |
| 实现文档 | `docs/architecture/execution-infrastructure-implementation.md` | 模块清单 + 接口契约 + 测试覆盖 |
| 安全文档 | `docs/architecture/execution-infrastructure-security.md` | 威胁模型 + 防护机制 + 审计清单 |

### 最终测试基线

| 层 | 结果 |
|---|---|
| 后端 pytest | **3002 passed**, 1 skipped |
| 前端 vitest | **764 passed** |
| TypeScript | **PASS** |
| 本轮新增测试 | 20 项（RuntimeAdapter） |
| 累计新增测试 | **316 项**（本轮全部） |

### 完整交付文件清单

| 文件 | 行数 | 职责 |
|---|---|---|
| `app/sandbox/environment.py` | 496 | Environment + ToolchainManifest + Profile |
| `app/sandbox/instance.py` | 250 | SandboxInstance 状态机 |
| `app/sandbox/lifecycle.py` | 336 | SandboxLifecycleManager |
| `app/sandbox/leases.py` | 444 | SandboxLeaseStore + Fencing |
| `app/sandbox/cleanup.py` | 199 | CleanupManager |
| `app/sandbox/runtime_adapter.py` | 408 | RuntimeAdapter Protocol + Docker 实现 |
| `app/tools/eda/managed_provider.py` | 248 | ManagedExecutionProvider |
| `app/tools/eda/execution_provider.py` | 467 | ExecutionProvider Protocol + Local/Remote |
| `app/tools/eda/capability.py` | 206 | Capability Registry |
| `app/tools/eda/tool_registrations.py` | 478 | 13 个工具登记 |
| `app/tools/eda/tool_adapter.py` | 357 | ToolAdapter Protocol + Yosys/OpenROAD |
| `app/tools/eda/flow_definition.py` | 201 | Flow Definition 引擎 |
| `app/tools/eda/builtin_flows.py` | 434 | 6 条内置 Flow |
| `app/tools/eda/fpga_impl.py` | 143 | FPGA 模型 |
| `app/tools/eda/asic_impl.py` | 120 | ASIC 模型 |
| `app/tools/eda/fpga_runner.py` | 302 | FPGA Runner（from_executor + from_managed） |
| `app/tools/eda/asic_runner.py` | 333 | ASIC Runner（from_executor + from_managed） |
| `app/api/v3/implementation.py` | 397 | REST API（11 个端点） |
| `app/sandbox/models.py` | +3 | ContainerSpec +memory_swap +seccomp |
| `app/sandbox/controller.py` | +6 | Docker 安全加固 |
| `app/runtime/whitelist.py` | +2 | 白名单 pattern |
| `docs/architecture/execution-infrastructure-audit.md` | 441 | 审计文档 |
| `docs/architecture/execution-infrastructure-design.md` | 266 | 设计文档 |
| `docs/architecture/execution-infrastructure-implementation.md` | 250 | 实现文档 |
| `docs/architecture/execution-infrastructure-security.md` | 273 | 安全文档 |

### 边界

- Environment/Instance/Lease 当前为内存存储，生产需 MySQL 持久化
- gVisor/Firecracker RuntimeAdapter 接口已预留，实现待需求驱动
- 磁盘配额/AppArmor/UserNS 依赖部署环境，当前使用 Docker 默认
- 未 Git commit

## 2026-12-09 Phase 12 端到端 ASIC Flow 闭环（演示级，非签核）

### 目标

解除「yosys/openroad NOT_INSTALLED」阻塞，用真实工具把 FIFO 从 RTL 跑到 GDSII。

### 环境探测（真实输出）

| 项 | 结论 |
|---|---|
| 宿主 `~/.local/eda/bin` | 仅 verilator/make/cocotb/gcc；**无 yosys/openroad/klayout/sby** |
| `cda-eda:6.9` 容器内 | `which yosys/openroad/klayout/sby` 全部 NOT_FOUND；`/opt/eda-tools` 为**空目录**；PATH 不含 `/opt/eda-tools/bin` |
| WSL 宿主 | Ubuntu 24.04.4，无 conda/mamba，apt 无 yosys/openroad |
| `openroad/orfs:latest` | 完整：Yosys 0.68+post、OpenROAD 26Q4-2853-g93e80ffb10、sky130hd/asap7/gf180/nangate45/ihp-sg13g2 PDK |

### 失败的安装尝试（如实记录）

1. `docker/Dockerfile.phase12` 初版（FROM cda-eda:6.9）：apt 装 yosys 成功（Yosys 0.33），但 OpenROAD 两条路径均失败 —— GitHub release 预编译 tarball 404、conda-forge 无 `openroad` 包；`pip install sbv` 报 `No matching distribution found`。**该版本构建出的镜像只有 yosys，不能跑 ASIC flow，已废弃重写。**
2. `docker pull openroad/orfs:v2.0` → `not found`（该 tag 不存在），改用 `latest` 成功。

### 可复现基座

`docker/Dockerfile.phase12` 重写为 `FROM openroad/orfs:latest`，显式导出 `OPENROAD_EXE`/`YOSYS_EXE`/`ORFS_ROOT`，构建期用 `test -x` 硬断言三个工具与 sky130hd PDK 存在（不再用 `|| true` 掩盖缺失）。镜像 `cda-eda:phase12-orfs`（manifest `sha256:e29581905df0…`）构建通过。

### 真实执行结果（sky130hd，FIFO）

流程：`1_synth → 2_floorplan → 3_place → 4_cts → 5_route → 6_final`，全部阶段 PASS。

| 阶段 | 面积 (um²) | 利用率 |
|---|---|---|
| Synthesis | 6,017 | 100% |
| Floorplan | 6,247 | 43% |
| Placement | 6,240 | 43% |
| CTS | 6,795 | 47% |
| Route | 6,795 | 47% |
| Finish | 6,795 | 47% |

耗时：墙钟 23s / CPU 51s。

### 产物（真实 checksum）

| 文件 | 大小 | SHA256（前 16 位） |
|---|---|---|
| `6_final.gds` | 851,448 B | `6e045ffda6c482a9` |
| `6_final.def` | 537,303 B | `b71c951b386ac3d5` |
| `6_final.spef` | 377,678 B | — |
| `6_final.v` | 47,688 B | `aed84b744251be58` |
| `6_final.odb` | 3,064,659 B | — |

### PPA 指标（来自 `logs/sky130hd/fifo/base/6_report.json`，3593 B，sha256=`0b5b26df8bff7c2e`）

| 指标 | ORFS 键 | 值 |
|---|---|---|
| 实例面积（不含 filler） | `finish__design__instance__area` | 6795.27 um² |
| core 面积 | `finish__design__core__area` | 14589 um² |
| die 面积 | `finish__design__die__area` | 16040.2 um² |
| 利用率 | `finish__design__instance__utilization` | 0.46578 |
| 实例总数（含 filler/tap） | `finish__design__instance__count` | 1795 |
| **标准单元数（不含 filler）** | `finish__design__instance__count__stdcell` | **582** |
| 时序单元数 | `...count__class:sequential_cell` | 149 |
| 建立时间 WS | `finish__timing__setup__ws` | +6.10935 ns |
| 建立时间 TNS | `finish__timing__setup__tns` | 0 |
| 保持时间 WS | `finish__timing__hold__ws` | +0.543765 ns |
| 保持时间 TNS | `finish__timing__hold__tns` | 0 |
| fmax | `finish__timing__fmax` | 257.027 MHz |
| 总功耗 | `finish__power__total` | 1.34123 mW |
| 内部/翻转/漏电功耗 | `...power__internal/switching/leakage__total` | 1.04928 / 0.291949 / 2.09563e-06 mW |
| setup/hold DRV 违规数 | `finish__timing__drv__*_violation_count` | 0 / 0 |
| 流程 error / warning | `finish__flow__errors/warnings__count` | 0 / 0 |
| 详细布线 DRC | `reports/.../5_route_drc.rpt`（0 字节） | 0 违规 |

**更正**：本轮早前记录曾写"最终网表含 398 处 `sky130_fd_sc_hd__` 标准单元引用"，该数字来自对 `6_final.v` 的 `grep -c`（**匹配行数**，非实例数），已作废。权威值以 ORFS 报告的 `stdcell_count = 582` 为准。

### 边界（红线 8/9）

- **`signoff: false`**：本轮只证明 RTL→GDS 链路连通与产物完整，**不是签核结论**。
- 未做：DRC（签核级）、LVS、IR drop、EM、多 corner STA、功耗签核。
- 时序为**单 corner**（sky130hd tt_025C_1v80），DRC 口径为**仅详细布线器**，均非签核。
- 未做真实 `app/tools/eda/openroad.py` Runner 端到端（本轮用 ORFS `make` 直接驱动，绕过了 Agent 编排层）。
- 新增 `app/tools/eda/orfs.py`（解析器 + Runner）：`OrfsPPA` / `OrfsReport` / `parse_orfs_report_json` / `parse_route_drc_report` / `require_complete` / `OrfsRunner`。解析器用真实夹具 `tests/fixtures/orfs/` 单测覆盖（28 项），Runner 用假执行器 + 假 ORFS 布局覆盖（34 项）。
- 结果存于 Docker volume `phase12-work`，**实测 56 MB**（results 51M / objects 4.1M / reports 916K / logs 264K / design 24K），未纳入版本库。
- 未 Git commit。

### ORFS Runner 接入 Agent（本轮后续）

**白名单**（`app/runtime/whitelist.py`）：新增 `orfs.flow` = `make`，`flags=("-C",)`，`positionals=4`，`env=("OPENROAD_EXE","YOSYS_EXE")`，自定义 `ORFS_FLOW_PATTERN` 只接受
`/OpenROAD-flow-scripts/...` 路径、`DESIGN_CONFIG=`/`WORK_HOME=` 两个变量、以及 6 个固定阶段目标。
任意 target、安装目录外路径、`..` 穿越、未知 flag、未知 env 全部拒绝（已单测）。

两个非显然的接线约束（实测得出）：
1. **不能用 `cwd` 指向 ORFS 目录**：沙箱 `SandboxPlan.wrap` 会校验 `work_dir` 必须在挂载根内，ORFS 安装目录不在其中会被拒。改用 `make -C <orfs_flow_dir>`，让 `work_dir` 留在 workspace 内。
2. **不能用 `probe_tool` 探测 openroad/yosys**：ORFS 镜像里这两个可执行文件**不在 PATH**（实测 PATH 为 `/opt/orfs-python/bin:...`），PATH 探测会得到假 `NOT_INSTALLED`。改为按安装布局 `tools/install/{OpenROAD,yosys}/bin/` 核对，且**核对必须在执行位置做**（沙箱下 ORFS 只存在于镜像里，见下一节）。
3. **`env` 只在宿主模式生效**：沙箱 `SandboxPlan.wrap` **不透传 `-e`**，`OPENROAD_EXE`/`YOSYS_EXE` 进不了容器。实测容器内**没有**这两个环境变量，但 ORFS `flow/scripts/variables.mk:126/144` 有 `export OPENROAD_EXE ?= $(abspath $(FLOW_HOME)/../tools/install/OpenROAD/bin/openroad)`（`YOSYS_EXE` 同理），默认布局与 `orfs_tool_paths` 完全一致 —— 沙箱模式靠该默认值跑通，不依赖 env 传递。

**Runner**：`OrfsRunner.run()` 走 `RunWorkspace.create("orfs")`（`MANAGED_KINDS` 已登记 `orfs`），RTL 与 `config.mk`/`constraint.sdc` 独占写入 workspace，逐阶段驱动 `synth→floorplan→place→cts→route→finish`（任一阶段失败即停，不继续后续阶段），终态归档 `6_final.{gds,def,spef,v,odb,sdc}` + `6_report.json`，解析 PPA 后过 `require_complete` 门槛。

**修掉一个由真实夹具暴露的 bug**：`5_route_drc.rpt` 为 0 字节是 OpenROAD 的 **0 违规约定**（真实 E2E 已验证），而 `artifact_file` 拒绝空文件 —— 强行归档会把成功流程误判成 `UNSUPPORTED`。改为：解析内容得违规数写入 `OrfsReport.route_drc_violations`，仅在文件非空时归档。

**测试**：Runner 用假执行器 + 假 ORFS 布局覆盖（34 项）；接入真实容器后新增沙箱探测用例 10 项（见下一节）。

### 真实容器内 OrfsRunner 端到端验证（2026-12-09）

上一轮 Runner 只用假执行器验证。本轮在**真实 ORFS 容器**内跑完 `OrfsRunner.run()` 端到端。

**修掉一个真实缺陷（沙箱模式必然假 NOT_INSTALLED）**：原 `run()` 用宿主侧 `path.is_file()` 核对 ORFS 工具，而 ORFS 只存在于容器镜像内、宿主上没有 `/OpenROAD-flow-scripts` —— 沙箱模式下恒为假。改为新增白名单命令 `orfs.tool_probe`（`test -f` / `test -d`，`positional_pattern` 限定安装目录内路径）并由 `_probe_execution_site()` 分流：宿主模式看本地文件系统，沙箱模式进容器判定。探测失败时不驱动任何 ORFS 阶段。

**执行环境**：WSL Ubuntu + Docker Server 29.9.3，镜像 `openroad/orfs:latest`。入口 `scratch/run_verify_orfs.sh` → `python -m scratch.tools.verify_orfs_runner` → 生产装配 `eda_executor(trusted=False)`（不可信输入 fail-closed）。

**实际生效沙箱参数**：`effective=docker`、`image=openroad/orfs:latest`、`CDA_RESOURCE_PROFILE=large`（cpus=4 / memory=8192m / pids=1024）、仓库根 `/mnt/c/.../chipdesign-agent` **只读**挂载 + workspace 单独可写挂载、`--network=none`、`--cap-drop=ALL`、`--security-opt=no-new-privileges`、`--user=1000:1000`、容器内 `timeout --signal=KILL` 看门狗。`CDA_WORK_DIR=/home/aw/cda-orfs-work`（WSL 原生 ext4，避开 drvfs）。

**结果**：`status=OK`、`isolation=docker`、`signoff=false`、`simulation_pass=false`、`route_drc_violations=0`，`run_id=run-20261209T065130Z-27e9fda2647e45788ae44ef633ddf6ec`。六阶段 `synth→floorplan→place→cts→route→finish` 全部驱动成功。

PPA（全部来自工具生成的 `6_report.json`，未补零、未估算）：

| 指标 | 值 |
|---|---|
| instance_area_um2 | 6795.27 |
| core_area_um2 | 14589.0 |
| die_area_um2 | 16040.2 |
| utilization | 0.46578 |
| instance_count | 1795 |
| stdcell_count | **582** |
| sequential_count | 149 |
| setup_ws_ns / tns_ns | +6.10935 / 0.0 |
| hold_ws_ns / tns_ns | +0.543765 / 0.0 |
| fmax_hz | 257027000.0（257.027 MHz） |
| power_total_w | 0.00134123（1.341 mW） |
| setup / hold violation_count | 0 / 0 |
| flow_error_count / warning_count | 0 / 0 |

归档 17 项产物，全部带 checksum：`6_final.{gds,def,spef,v,odb,sdc}`、`6_report.json`、`config.mk`、`constraint.sdc`、`fifo.sv`、六个阶段的 execution 记录与 `request`。

**与手工执行的交叉验证**：本次 `6_report.json` 的 `sha256=0b5b26df8bff7c2ed0498123ce670afecee716274d1b66bf847d3c375a8d111d` 与单测夹具 `tests/fixtures/orfs/orfs_6_report.json` **完全一致** —— 证明夹具确实是真实执行产物，且 Runner 编排与手工 `make` 驱动的指标口径逐字节相同。`6_final.gds` 大小同为 851448 B，但 sha256 与手工那次不同（`379fdac8…` vs `6e045ffd…`）：GDS 头含生成时间戳，属预期非确定性点，非缺陷。

**口径声明不变**：`signoff: false`；时序为单 corner（`single_corner_orfs_finish`），DRC 为仅详细布线器（`detailed_router_only`），均非签核；不替代仿真 PASS。

**测试基线**：后端 **3221 passed**（245 deselected，19m20s，`EDA_DOCKER_IMAGE=cda-eda:6.9`）；ORFS 相关 **72 passed**（解析器 28 + Runner 34 + 沙箱探测与白名单 10）。

### 清理决策更正

本轮曾计划 `docker volume rm phase12-work`，理由写的是"约 3.7GB"。**该体积估算错误**：清理前实测为 56 MB。删除收益可忽略，而该 volume 是 `6_final.gds` / `6_final.def` / `6_final.spef` 的唯一副本（仅 checksum 留在本文档），故**保留不删**。需要回收时再单独批准。

## 2026-12-09 ORFS 接线到产品链路（flow / 存储 / API / 前端）+ 门禁收敛

上一轮只有 `OrfsRunner` 本体与容器内端到端。本轮把它接成可从界面触发、有落库历史、有口径展示的链路，并把 lint 与测试门禁恢复到干净状态。

### 完成项

**Flow 注册**（`app/workflow/unified/builtin_flows.py`）：新增 `ASIC_ORFS_FLOW`（`flow_id="asic-orfs"`、domain=ASIC），6 阶段 `synth→floorplan→place→cts→route→finish` 按端口边相连（网表/LEF/DEF 逐级传递），顺序与 `OrfsRunner` 实际驱动的阶段一一对应。`BUILTIN_FLOWS` 由 6 条变 7 条、ASIC 由 3 条变 4 条。

**存储**（`app/persistence/orfs_run_schema.py` / `orfs_run_store.py`）：`platform_orfs_runs` 用声明式 `TableLayout` 落地（migration `unified_18_orfs_runs`），16 列中只允许 `runner_run_id / report_json / started_at / finished_at` 四列 nullable，且**不给任何列 DEFAULT** —— 一旦漏写字段，MySQL 会静默补零，PPA 就变成假数据；`params_json`（text）/ `report_json`（mediumtext）存 `OrfsReport` 的原样序列化，Runner 没给的就是 `null`，**不在本表重算或补全指标**。主键 `run_id`，两条二级索引按 `(scope_key, status, created_at, run_id)` 与 `(design_id, created_at, run_id)` 收口；不建外键（引用的 design/revision 在另一条迁移链）。store 提供 `submit / claim / finish / get / list_recent / next_pending / abandon_running`，状态机 `pending→running→succeeded|failed` 全部是 CAS（`WHERE status=...`），读写一律按 `scope_key` 收口，失败行保留不覆盖（红线 6）；`SUCCEEDED` 只代表工具正常收尾并产出完整 PPA，**不表示设计被验证通过**。

**后台执行**（`app/tools/eda/orfs_manager.py`）：`OrfsRunManager` 用 `BoundedSemaphore(max_inflight)`（默认 1）约束在飞数量，满了直接 `ConflictError` 而不是无界排队或假装已接受；提交只落 `pending` 后立即返回；对超时未回写终态的 `running` 行按 `abandon_running(reason="worker_lost")` 回收为 `failed`。

**API**（`app/api/v3/implementation.py`）：
- `POST /api/v3/implementation/orfs-runs` → **202**；`extra=forbid`、`rtl_source` ≤256 KiB、`platform` 默认 sky130hd、`core_utilization` 1..95；`require_csrf` + `authz.authorize(CREATE_RUN, target_type="orfs_run")`；`ConflictError` → 409（属"当前不能接受"，不是 500）。
- `GET /api/v3/implementation/orfs-runs`、`GET /api/v3/implementation/orfs-runs/{run_id}`：READ 权限 + 作用域收口，供客户端轮询至终态。
- 未注入 `EnterpriseContext`（没有 MySQL / ArtifactStore）时，写端点统一 **503**「ORFS 后端执行未配置」，绝不返回一个假的 accepted。

**前端**（`web/src/`）：新增 `api/orfs.ts`（契约层）、`api/workspace.ts` 三个方法（`submitOrfs / orfsRuns / orfsRun`）、`components/orfs/OrfsRunPanel.tsx`，接进 Implementation Canvas 页（`WorkspaceFlow` 路由改为下传 `api / ide / canManage`）。取 RTL 走真实链路 `ide.revisions → ide.revision → ide.file`（`IdeSourceFile` 不含正文，必须再取一次 `IdeSourceFileView`）。红线 8 在前端的落点：后端 `report` 是 `dict | None` 且无 response_model 兜底，所以前端逐项运行时校验，**非有限数直接抛错**，缺键显示 `—`，绝不补 0；面板同时呈现 `signoff: false`、`single_corner_orfs_finish`、`detailed_router_only` 三处口径，并明示后端结果不替代仿真 PASS。轮询用派生布尔 `polling` 进依赖数组，避免每次 upsert 重建定时器造成死循环；空正文在客户端拦截、不发 POST（不占在飞名额）；`canManage=false` 时按钮禁用。

**占位骨架核查**（原计划项"删除 ASICRunner/FPGARunner 开源占位分支与 FakeProvider 测试"）：`app/` 下 grep `ASICRunner|FPGARunner|Fake[A-Z]` **0 命中** —— 那批占位实现早已被真实 Runner 取代，本轮**没有代码可删**，只补了文档同步：`docs/architecture/execution-infrastructure-design.md` 的 Runner 层清单改为 `YosysRunner / CocotbRunner / CoverageRunner / SbyRunner / OpenROADRunner / OrfsRunner`，并列出 `orfs.py` / `orfs_manager.py` / `orfs_run_schema.py` 的实际职责。tests 侧唯一保留的 `FakeProviderStore`（`tests/unit`）是记录型替身，属正当用法而非"假成功"骨架，故保留。

### 改动的测试断言（按要求说明理由，非为了让失败变绿）

`asic-orfs` 注册后 flow 计数变化，5 处硬编码断言随之更新：
- `tests/unit/test_flow_definition.py`：`test_six_builtin_flows` → `test_seven_builtin_flows`、`len(BUILTIN_FLOWS)` 6→7、ASIC 阶段 id 集合加入 `asic-orfs`、`list_flows()` 6→7。
- `tests/unit/test_implementation_api.py`：`view.total` 6→7、`len(flows)` 3→4。

两处都在断言旁注明"含 asic-orfs"，避免下一位读者误判为口径漂移。改动前这 5 条确实失败（先复现再修），不是预防性放宽。

### 顺带修掉的真实缺陷（非风格问题）

- `app/persistence/execution_infra_store.py`：`FencingDecision` 只在函数内 import、返回注解写成字符串；因 `from __future__ import annotations` 没在运行期炸，但任何 `typing.get_type_hints()` 会取不到名字。已提到模块级 import。
- `tests/unit/test_oidc_security.py`：`Mapping` **从未 import**（同类 F821）。已补 `from collections.abc import Iterator, Mapping`。
- `.venv` 缺 `PyJWT`（pyproject 已声明 `PyJWT[crypto]==2.15.1`），导致 `test_oidc_security.py` 整模块 skip —— 在 `CDA_STRICT_CI=1` 下本就该判失败。已按锁定版本装齐（实测 2.15.1），本轮全量 0 skip。

### lint 收敛

`ruff check app tests` 从 **196 条降到 0**：`--fix` 自动处理 123 条（F401 / I001 / F541），其余逐条手改 —— app 侧 26 条（E501 换行、SIM105 改 `contextlib.suppress`、F841 删无用赋值、B007 未用循环变量、SIM102/103 合并条件、UP042 / E402 就地修正、B904 补 `from exc`），tests 侧 40 条主要是 **B017 `pytest.raises(Exception)`**，逐例换成真实异常类型（`ConfigurationError` / `StorageBackendError` / `ConflictError` / `AuthenticationError` 等）。**没有加任何 blanket ignore** —— 放宽异常等价于把"抛什么都算通过"写进门禁。

### 验收命令与结果（全部为本次实际执行，日志留 `scratch/strict-run.log` / `scratch/storage-it.log`）

| 门禁 | 命令 | 结果 |
|---|---|---|
| 静态检查 | `uv tool run --offline ruff check app tests` | `All checks passed!` |
| 后端单测 | `.venv/bin/python -m pytest tests/unit -q` | **3167 passed** in 127.51s |
| CI 严格全量 | `CDA_STRICT_CI=1 EDA_DOCKER_IMAGE=cda-eda:6.9 .venv/bin/python -m pytest tests -q -W error -p no:cacheprovider` | **3250 passed, 251 deselected** in 1172.99s（19m32s，**0 skip**） |
| OpenAPI 基线 | 含在上一行：`tests/unit/test_ide_baseline.py::test_legacy_openapi_paths_and_dtos_remain_compatible` | 通过。基线只投影 design + verification 路由（ORFS 是新增子集，不改旧 path/schema 摘要）；同文件的迁移前 11 条 checksum 断言也未变 |
| 真 MySQL / MinIO | `CDA_STRICT_CI=1 CDA_STORAGE_IT=1 .venv/bin/python -m pytest tests/integration/test_storage_docker.py tests/integration/test_run_store_mysql.py tests/integration/test_storage_isolation.py tests/integration/test_orfs_run_store_mysql.py -q` | **12 passed** in 22.30s；其中 orfs 单独定向跑 **6 passed**，含 `test_unified_migration_creates_table_without_defaults`（真 MySQL 8.4 现场建表并核对 information_schema 无列 DEFAULT） |
| 前端 | `npm run typecheck` / `npm test` / `npm run build` | 0 error / **785 passed（75 files）** in 47.32s / built in 777ms |

另把 `tests/integration/test_orfs_run_store_mysql.py` 加进 Makefile 的 `test-mysql` 目标 —— 否则新表只能靠手动指定文件才会被真实容器验证。本机 WSL 未装 `make`，故上表 storage 一行是等价的直接 pytest 命令，未走 make 入口。

### 未完成 / 边界

- ORFS 面板只做提交 + 轮询展示，未接 Canvas 自适应建议、未做多次运行 diff，GDS/DEF 产物不在前端打开。
- 提交后靠客户端轮询，无 SSE / WebSocket；后续应与 v3 Runs 的事件流并到一条通道。
- 红线 9 的口径提示目前是文案级，UI 上没有阻断"拿后端结果替代仿真 PASS"的操作路径，需要与 Runs 页面的证据分栏一起做。
- 未 Git commit。

## 2026-12-09 ORFS 面板浏览器端真实验收（顺带修掉一个阻断缺陷）

上一轮只做到「面板代码已接进 Implementation Canvas」，没有从浏览器真正提交过一次运行。本轮补完：登录 → 打开面板 → 选 revision/RTL → 提交真 ORFS → 轮询到终态 → 与 MySQL 交叉核对。**结论：浏览器端链路已通，但过程中发现前端有一个阻断缺陷，不修就完全无法从界面提交。**

### 验收环境（真实装配，非改写）

统一/ORFS 验收只能跑在一次性隔离实例上（`require_unified_scratch_configuration` 强制平台库为 `cda_unified_scratch_<12hex>`、桶 `cda-unified-scratch-<同12位>`，因此无法叠加在实时 `cda_test` / `cda_main` 上）。实时库与桶**一字节未碰**。

| 项 | 值 |
|---|---|
| v3 后端 | `127.0.0.1:8101`，`scratch/tools/serve_unified_isolated.py --driver scratch.tools.orfs_browser_seed:run --keep-live` |
| 一次性容器 | `cda-uni-{mysql,minio}-4a8056c82e51`（本次验收新建） |
| 平台库 / 桶 | `cda_unified_scratch_4a8056c82e51` / `cda-unified-scratch-4a8056c82e51` |
| 前端边缘 | `127.0.0.1:8100`，`serve_web.py --dist web/dist`，`CDA_V3_UPSTREAM=8101` |
| 沙箱 | `EDA_ISOLATION=docker`、`EDA_DOCKER_IMAGE=openroad/orfs:latest`、`CDA_RESOURCE_PROFILE=large`、`CDA_WORK_DIR=/home/aw/cda-orfs-work` |
| 鉴权 | `CDA_AUTH_MODE=local_token`，用既有本地账号登录，主体 `user:local-admin`（**未新建账号**） |
| 种子设计与 revision | `2eefe24deb224b568954a2ee016f6d31` / `3c9f2312d237422dbc01561b157f0ab1`，RTL 为 golden `fifo`（`top_module=fifo`、`entry_file=rtl/fifo.sv`、DATA_WIDTH=8 / DEPTH=16） |

入口：`/workspaces/local/default/dev/designs/2eefe24deb224b568954a2ee016f6d31/implementation`。

### 阻断缺陷（浏览器第一轮验收才发现）

`web/src/pages/WorkspaceFlow.tsx` 把 `useParams().designId` 直接写在了 `<Route element={...}>` 的 JSX 里。`useParams()` 只能读到**它自己所在路由**的参数，写在 JSX 里等于在父组件（`WorkspaceFlow`）渲染期求值，拿到的是父路由参数 —— `designId` 恒为 `undefined`，面板于是去请求 `designs/undefined/revisions` 被 **422** 挡下，表现为：revision/RTL 下拉全空、`Run ORFS` 永久 disabled、页面上看不到任何错误原因。**单测与 typecheck 都抓不到这个**（路由参数只有真实挂载才生效）。

修复：按仓库既有的同类路由模式新增 `ImplementationRoute` 包装组件，在组件体内取 `useParams()`，并给页面传 `key={designId}` 避免切设计时残留旧状态。

**留证**：`artifacts/orfs-panel-1-before-submit.png`、`-2-after-submit.png`、`-3-terminal.png` 三张文件大小为 101111 / 101113 / 101111 B —— 几乎逐字节相同，正好客观印证当时页面根本没有任何状态推进（不是我看错），故予以保留。

### 一并修的前端问题

- **面板没有 UI 入口**：`DesignShell` 的 `DESIGN_PAGES` 里根本没有 implementation 条目，只能手敲 URL。已加入导航（8 项，`aria-current=page` 正确），并把 `ImplementationCanvasPage` 套进 `DesignShell`（header → shell、筛选按钮 → actions 区）。
- **禁用态看不出来**：按钮只有 `disabled` 属性、视觉仍是可点的主色。改为 `submitEnabled = canManage && !busy && formReady`，可用态才给 `button-primary`，禁用态降透明度 + `not-allowed`。
- **用了不存在的 CSS 令牌**：`--bg-secondary` / `--border-primary` 在 `styles.css` / `tokens.css` 里根本没有，导致选中运行行落到透明背景、文字不可读。换成主题内真实令牌 `--surface-alt` / `--border` / `--text`。
- **i18n 缺键**：新增 `design.implementation`（Implementation / 实现），导航项不再显示裸 key。

### 浏览器真实提交证据

| run_id | 来源 | 状态 / reason | DB 耗时 | requested_by |
|---|---|---|---|---|
| `1ee513bf78884a22ba4550c1c4b14c6b` | API（引导令牌 POST，先证后端） | `succeeded` / `orfs_status_OK` | 09:15:17.12 → 09:15:58.99（约 41.9s） | `user:local-admin` |
| `46f677710326400da6668916dd18320b` | **浏览器面板按钮** | `succeeded` / `orfs_status_OK` | 09:26:47.70 → 09:27:30.01（约 42.3s） | `user:local-admin` |

浏览器路径实测：`POST /api/v3/implementation/orfs-runs` → **202 Accepted**，面板进入轮询，终态后 PPA 表与口径文本渲染成功。浏览器控制台 **0 error**，网络请求 **无 4xx / 5xx**（第一轮那条 422 已随修复消失）。截图：`artifacts/orfs-panel-4-fixed-form.png`、`orfs-panel-5-submitted.png`、`orfs-panel-6-terminal.png`。

### MySQL 交叉核对（`report_json`，全部为工具生成值）

两条运行均：`status=OK`、`isolation=docker`、`signoff=False`、`simulation_pass=False`、`timing_scope=single_corner_orfs_finish`、`drc_scope=detailed_router_only`、归档产物 **17** 项（带 sha256）。

PPA 逐项：`instance_area_um2=6795.27`、`core_area_um2=14589.0`、`die_area_um2=16040.2`、`utilization=0.46578`、`stdcell_count=582`、`instance_count=1795`、`sequential_count=149`、`setup_ws_ns=6.10935 / tns=0.0`、`hold_ws_ns=0.543765 / tns=0.0`、`fmax_hz=257027000.0`、`power_total_w=0.00134123`、violations `0/0`、flow `error/warning 0/0`。面板显示值与 DB 数值逐项一致（未在任何一侧重算或补零）。

**关于"两次结果相同"**：两次 PPA 逐项相等为 `True`。这是同一份 RTL + 同一平台参数的确定性结果，**不是第二次运行的新数据**，也不构成"重复实验可复现"的证据强度；若要说可复现性，需要不同 RTL/参数组合。

### 验收命令（本次实际执行）

| 步骤 | 命令 | 结果 |
|---|---|---|
| 起隔离后端 | `bash scratch/orfs-stack-start.sh` | uvicorn 起来（`setsid nohup`，pid 33714） |
| 等就绪 | `bash scratch/orfs-wait-ready.sh` | `/health` OK 且 `auth=local_token`；ORFS 端点未登录 401 → 证明路由已装配 |
| 起前端边缘 | `bash scratch/orfs-edge-start.sh` | SPA / login / implementation 均 200 |
| 后端先证 | `bash scratch/orfs-api-submit.sh` | HTTP 202，run 入库并跑到终态 |
| 进度轮询 | `bash scratch/orfs-row.sh` | `orfs.tool_probe` 容器内 3 次 exit 0；六阶段 `orfs.flow` 全 exit_code=0 |
| 数据核对 | `bash scratch/orfs-verify-rows.sh` | 见上表 |
| 前端门禁 | `npm run typecheck` / `npm test` / `npm run build` | 0 error / **785 passed（75 files）** / built in 773ms |

`DesignShell.test.tsx` 的导航断言由 7 项改为 8 项（`EXPECTED_LABELS` 增加 Implementation）—— 这是新增导航入口的必然结果，改动前该用例确实失败（先复现再改），不是为了让绿而放宽。

### 安全事项（如实记录，不粉饰）

起栈日志里出现过一次性引导令牌的明文：我的脱敏规则只过滤含「令牌/token」字样的行，裸令牌行漏了出去。澄清事实：该令牌 `one_time` 且已被随后那次 API 提交消费（`HTTP 202`），**现已失效**；作用域仅限 `127.0.0.1` 上的一次性 scratch 实例，不涉及任何持久凭据。已把 `orfs-row.sh` / `orfs-verify-rows.sh` 的过滤改成同时匹配 `cda_lt_[A-Za-z0-9_-]+`。MySQL root 密码始终只存在于容器 env，脚本仅 `docker exec` 时引用 `$MYSQL_ROOT_PASSWORD`，未打印、未落盘。用户账号口令**未写入任何文件或本文档**。

事后用 `scratch/orfs-secret-scan.sh` 扫描本轮落盘产物（只输出命中计数，不输出内容）：`orfs-browser-seed.json` 五类模式全部 0 命中；`orfs-stack.log` 仅 1 行含 `cda_lt_`，无密码、无 `MYSQL_ROOT_PASSWORD=`、无 `CDA_IDE_CURSOR_KEY=`。该行已就地为 `sed` 替换为 `cda_lt_[REDACTED]`（文件行数 394 不变，明文令牌残留 0），原始副本临时放于 WSL `/tmp/orfs-stack.log.bak`，不在仓库内。

另用 `scratch/orfs-check-no-credential.sh` 定向核实账号口令（登录只在浏览器里输入，脚本走的是引导令牌）：`PROGRESS.md` / `README.md` / `AGENTS.md` / `BLOCKERS.md` / `COMPAT.md` / `app` / `docs` / `web/src` / `scripts` / `scratch/tools` 以及 `scratch/` 顶层的 `.sh` / `.json` / `.log` 均 **0 命中**；校验用的临时口令文件放于 WSL `/tmp` 并已删除，不落仓库。

### 清理

删掉纯诊断脚本 `scratch/orfs-probe.sh`、`orfs-diag.sh`、`orfs-fg-try.sh`；删掉前台试跑遗留的一次性容器 `cda-uni-{mysql,minio}-c2adead22c08`。保留可复现脚本（`orfs-stack-start.sh` / `orfs-wait-ready.sh` / `orfs-edge-start.sh` / `orfs-api-submit.sh` / `orfs-row.sh` / `orfs-verify-rows.sh` / `orfs-secret-scan.sh` / `orfs-check-no-credential.sh`）与种子驱动 `scratch/tools/orfs_browser_seed.py`。本次验收用的隔离实例（8101 / 8100 及 `4a8056c82e51` 容器）**当时仍在运行**，供界面复核后再收口。

### 边界 / 未完成

- 仍未 Git commit（含本轮前端文件）。

---

## 前端架构审计与修复（2026-12-10）

完整审计报告：`FRONTEND_ARCHITECTURE_AUDIT.md`。`ACCEPTANCE_REPORT.md` 已追加 §9。

### 审计范围

`web/src/` 全量：API 层（14 文件）/ 页面（10 个）/ 组件 / 画布 / 路由 / i18n / 样式。

### 基线复跑

| 命令 | 结果 | 证据 |
|---|---|---|
| `npm test -- --reporter=dot` | **75 files / 785 tests passed**，exit 0，71s | 本轮终端输出 |
| `npm run build` | **PASS**，built in 740ms | 本轮终端输出 |

### 修复项（本轮解决）

1. **语言选择不持久化**：`I18nContext.tsx` 的 `setLang` 不写 localStorage，`detectLang` 不读。修复：新增 `readStoredLang` + `setLang` 写 `cda.i18n.lang`，写失败如实不静默假装。
2. **中文界面 PPA 表头仍英文**：`orfs.ts` 的 `orfsMetricRows` 标签是英文常量。修复：在 `I18nContext.tsx` 增加 21 条 PPA 行标签翻译 + 5 条分组名翻译；在 `OrfsRunPanel.tsx` 增加 `PPA_LABEL_KEYS` / `PPA_GROUP_KEYS` 映射表，渲染时查翻译。
3. **运行中 isolation 显示 `—`**：`report?.isolation` 在 pending/running 态为空。修复：增加 `ISOLATION_KEYS` 映射，`pending` 显示「等待中」，`docker` 显示「Docker 隔离」，未知值原样展示。
4. **需 reload 才拿到新 bundle**：`serve_web.py` 的 SPA 回退用 `no-cache`（浏览器可复用缓存）。修复：改为 `no-store` 强制每次取新；`/assets` 内容哈希文件加 `immutable` 长缓存。新增 2 项测试保护。
5. **Design Overview 页 404 崩溃**：`Promise.all` 同时加载 design/sourceDraft/structureDraft，legacy 设计的 structure/draft 404 导致整页白屏。修复：拆为三个独立 `useAbortableLoad`，设计元数据失败才整页报错，草稿失败只影响对应区块（显示 CapabilityNotice + 禁用 Commit）。

### 修改文件

- `web/src/i18n/I18nContext.tsx`：+61 行（语言持久化 + PPA/isolation 翻译）
- `web/src/components/orfs/OrfsRunPanel.tsx`：+43 行（翻译映射表 + 渲染替换）
- `scripts/serve_web.py`：+4 行（index no-store + assets immutable）
- `tests/unit/test_serve_web.py`：+27 行（2 项缓存回归测试）
- `web/src/pages/DesignOverviewPage.tsx`：重构为三个独立 `useAbortableLoad`，草稿 404 不崩溃

### 审计结论

前端架构整体健康：API 层完整覆盖 v3 + IDE v1 双契约；结构画布有完整文档模型 / 撤销 / LOD / 草稿降级；验证工作流基于 xyflow + 服务端 catalogue；安全边界清晰（CSRF 内存态 / ETag OCC / 运行时校验 / 不伪造数字）。

---

## Docker 单实例部署（2026-12-10）

### 架构概览

Docker 部署只运行**一套前后端实例**，共享同一存储网络：

```
┌─────────────────────────────────────────────────────────────┐
│  cda-storage_default (Docker network)                       │
│                                                             │
│  ┌─────────────┐   ┌─────────────┐   ┌─────────────────┐  │
│  │ cda-storage │   │ cda-storage │   │     cda-v3      │  │
│  │   -mysql    │   │   -minio    │   │  (backend API)  │  │
│  │   :3306     │   │   :9000     │   │    :8001        │  │
│  └─────────────┘   └─────────────┘   └─────────────────┘  │
│           ▲                 ▲                    ▲          │
│           │                 │                    │          │
│           └─────────────────┼────────────────────┘          │
│                             │                               │
│                      ┌──────┴──────┐                        │
│                      │  cda-web    │                        │
│                      │ (frontend)  │                        │
│                      │   :8080     │                        │
│                      └─────────────┘                        │
└─────────────────────────────────────────────────────────────┘
        │                                           │
        ▼                                           ▼
   localhost:3306                              localhost:8080
   localhost:9000                              localhost:8001
```

### 容器清单（固定单实例）

| 容器名 | 镜像 | 端口 | 职责 |
|---|---|---|---|
| `cda-storage-mysql` | `mysql:8.4` | 3306 | 元数据存储（运行/版本/设计） |
| `cda-storage-minio` | `bitnamilegacy/minio` | 9000/9001 | 对象存储（RTL/日志/产物） |
| `cda-v3` | `cda-app:1.0` | 8001 | 后端 API（v3 企业接口） |
| `cda-web` | `cda-app:1.0` | 8080 | 前端静态页 + 反代 |

### 启动命令（Windows Docker Desktop）

```powershell
# 1. 启动存储（MySQL + MinIO）
docker start cda-storage-mysql cda-storage-minio

# 2. 运行数据库迁移（首次或代码更新后）
docker run --rm --network cda-storage_default `
  -v "c:\Users\aw\IdeaProjects\chipdesign-agent:/repo" -w /repo `
  --env-file .env `
  -e CDA_MYSQL_PROFILE=main `
  -e CDA_MYSQL_MAIN_HOST=mysql `
  -e CDA_ALLOW_MAIN_DDL=1 `
  cda-app:1.0 `
  /opt/eda/env/bin/python -m app.persistence.migrate schema-apply --allow-production

# 3. 启动后端 API
docker run -d --name cda-v3 --network cda-storage_default `
  -p 127.0.0.1:8001:8001 `
  -v "c:\Users\aw\IdeaProjects\chipdesign-agent:/repo" -w /repo `
  -e PYTHONPATH=/repo -e PYTHONUNBUFFERED=1 `
  -e CDA_PLATFORM_MODE=enterprise -e CDA_AUTH_MODE=none `
  -e CDA_MYSQL_PROFILE=main -e CDA_MYSQL_MAIN_HOST=mysql `
  -e CDA_MINIO_ENDPOINT=minio:9000 -e CDA_MINIO_SECURE=0 `
  --env-file .env cda-app:1.0 `
  /opt/eda/env/bin/python -m app.api.v3.serve --host 0.0.0.0 --port 8001

# 4. 构建前端（Windows 侧）
cd web; npm run build

# 5. 启动前端服务
docker run -d --name cda-web --network cda-storage_default `
  -p 127.0.0.1:8080:8080 `
  -v "c:\Users\aw\IdeaProjects\chipdesign-agent:/repo:ro" -w /repo `
  -e CDA_V3_UPSTREAM=http://cda-v3:8001 cda-app:1.0 `
  /opt/eda/env/bin/python scripts/serve_web.py --dist web/dist --host 0.0.0.0 --port 8080
```

### 访问地址

- 前端界面：http://127.0.0.1:8080
- 后端 API：http://127.0.0.1:8001/api/v3/health
- MinIO 控制台：http://127.0.0.1:9001

### 设计约束

1. **单实例原则**：Docker 只运行一套前后端，不支持多租户水平扩展。多实例部署需要额外的负载均衡与会话同步，不在当前范围。
2. **存储共享**：所有容器加入 `cda-storage_default` 网络，通过容器名（`mysql`/`minio`/`cda-v3`）互相访问。
3. **代码挂载**：应用代码通过 bind mount 从宿主挂载，不打入镜像。更新代码后重启容器即可生效。
4. **认证模式**：本地开发用 `CDA_AUTH_MODE=none`（无认证），生产部署需配置 OIDC。
5. **前端构建**：前端在 Windows 侧构建（`npm run build`），产物通过挂载提供给 web 容器。

### 停止与清理

```powershell
docker stop cda-web cda-v3
docker rm cda-web cda-v3
# 存储容器默认保持运行，数据不丢失
```

---

## Workspace 一致性 Phase 1：修复 shared 工作区可见性不一致（2026-12-10）

### 结论

审计确认两个真实缺陷，均已修复并有用例锁定；**不需要任何数据库 Migration**。

| 缺陷 | 表现 | 修复 |
|---|---|---|
| D1 读语义不闭环 | `list_spaces()` 只查成员行与自有工作区，他人 shared 工作区在 `/api/v3/spaces` 里不可发现（读得掉却进不去） | `app/persistence/space_store.py`：新增 shared 发现查询，角色统一记 `viewer`，且不顶低已有条目 |
| D2 写/执行旁路 | `require_workspace_member and visibility is PRIVATE` 让 SHARED 完全跳过所有者校验；写权限依赖调用方记得传 flag | `app/security/authorization.py`：新增 `WORKSPACE_WRITE_ACTIONS` + `_can_modify_workspace()`，写/执行只认「所有者」或「该工作区上角色达标的直接绑定」 |

### 关键实现

- `Principal.role_bound_at()`（`app/security/identity.py`）：只取精确绑定，不接受项目/团队继承——可见性只回答“能不能读”。
- 工作区级绑定角色上限是 `developer`，因此门禁的 required 先钳到该层可达上限，真实角色门槛仍由 `Principal.role_in` 把关；避免把“需要直接成员”误变成“只许所有者”。
- `MANAGE_ASSETS` / `MANAGE_REGISTRY` 一并纳入：二者门槛是 PROJECT_ADMIN，但资源挂在个人工作区里（`app/api/v3/ide_providers.py:211-222`、`app/api/v3/ide_designs.py:687`），原先同样可被 shared 代授。

### 数据库影响

`platform_workspaces` / `platform_memberships` 的列与索引已满足新查询（`visibility` 有值、`owner_subject` 非唯一索引、成员表按 `scope_key` 主键）；改动全部位于查询与判定逻辑，无 schema 变更。

### 测试

新增 `tests/integration/test_workspace_sharing_mysql.py`（2 用户 × 2 工作区，17 用例，覆盖 R1-R5）。

修改前基线（仅新增测试，未改产品代码）：

```powershell
wsl.exe -d Ubuntu bash -lc "cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent && CDA_STORAGE_IT=1 /home/aw/.venvs/cda/bin/python -m pytest tests/integration/test_workspace_sharing_mysql.py -q"
# 8 failed, 8 passed in 99.05s
# 实证：peer 以项目级 developer + 目标 shared 时 PUT /draft 返回 200（updated_by=user:ws-peer）、POST /tasks 返回 201
```

修复后：

```powershell
# 同文件：17 passed（与 ide_migration_preview、providers_api 同跑 20 passed in 109.49s）
# 回归批次一（draft_assets/ide_design/design_api/design_lifecycle/verification_tasks/simulator_profiles/service_token_quota/workflow_canvas）：1 failed, 89 passed in 328.05s
# 回归批次二（eda_executions/unified_reports/unified_published_dispatch/run_binding/run_input_pin/patch_lineage/debug_execution/verification_plan/design_diff/asset_migrations/providers_api/settings_api）：3 failed, 123 passed in 682.81s
# 回归批次三（api_http/api_fail_closed/run_store_mysql/orfs_run_store/settings_store/llm_providers）：34 passed in 32.26s
# 单元全量：3 failed, 3166 passed in 115.91s
# /home/aw/.local/bin/uvx ruff@0.17.5 check app tests -> All checks passed!
```

上述失败项已全部用 `git stash` 回退到 HEAD 复跑，确认为既有失败，与本次改动无关：

- `tests/unit/test_db_profiles.py::test_unified_schema_methods_reject_test_without_explicit_opt_in`
- `tests/unit/test_legacy_history_api_v3.py::test_v3_app_factory_registers_native_history_without_old_runner`（缺支持原子条件创建的对象存储配置）
- `tests/unit/test_serve_web.py::test_assets_are_served_with_immutable_cache_when_directory_exists`（`web/dist` 静态产物缺失）
- `tests/integration/test_draft_assets_mysql.py::test_project_metadata_activities_and_identity2_index_rebuild`
- `tests/integration/test_asset_migrations_mysql.py` 的 3 条 DDL 迁移用例

### 未解决

1. PROJECT_ADMIN 现在无法在他人 shared 工作区里代为取消 run / 改设计：原先靠 `owner_subject` + PROJECT_ADMIN 分支，现统一要求直接绑定。管理员写侧 break-glass 需与 Phase 3 的配额授权范围一起设计。
2. `grant_membership` 允许 PROJECT_ADMIN 直接给自己加工作区级 DEVELOPER 从而获得写权，是否需所有者同意属 Phase 3 设计项。
3. `SpaceAdminStore.get_workspace()` 全仓 0 调用（死代码），留待 Phase 2 清理。

---

## Workspace 一致性 Phase 1.1：安全与验收收尾（2026-12-10）

### 结论

Phase 1「未解决 2」（PROJECT_ADMIN 可自授工作区 DEVELOPER）已闭环；Action 门禁有自动化保障；管理员运维权限只交付设计、**未开放任何新权限**；前端浏览器验收 7 项完成。**未改数据库 Schema、未进入 Phase 2、未创建 Git Commit。**

### P0：成员授权自升迁封堵

审计先穷举全部成员/角色写入入口（`grep -rn 'upsert_membership|remove_membership|replace_idp_bindings' app/`），再逐个判定：

| 入口 | 位置 | 判定 |
|---|---|---|
| `POST /api/v3/memberships` | `app/api/v3/app.py:745-766` | 走 `require_can_grant()`，先读原角色供审计 |
| `DELETE /api/v3/memberships` | `app/api/v3/app.py:768-793` | 同上；IdP 组映射绑定拒绝手删（`:782` 409） |
| 建工作区时补所有者 developer 绑定 | `app/api/v3/app.py:717` | 只写 `owner` 自己，管理员代建也不会拿到控制权 |
| OIDC 组映射整批刷新 | `app/api/v3/app.py:599` → `space_store.py:258-307` | 作用域/角色只来自服务端映射文件（`RoleGrant` frozen + `extra=forbid`），claims 只能命中已配置的组，无自助入口 |
| 首装引导 / 本地授权 | `security/bootstrap.py:81-96`、`security/local_access.py:58-82` | 非 HTTP，且只提升调用者自身主体 |
| 服务令牌签发/撤销 | `app/api/v3/app.py:822-880` | 先过 `CREATE_RUN` 写门禁（Phase 1 的直接绑定要求）再 `_require_workspace_admin` |

`AuthorizationService.require_can_grant()`（`app/security/authorization.py:391-450`）叠加三重限制，顺序上先 `authorize` 再叠加，不给探测留面：

- **不收提权**：授予角色不得高于自身（`:426-430`）。
- **不代作主**：workspace 层非所有者不得替他人增删成员（`:487-493`，`reason=not_workspace_owner`）。
- **不自升迁**：非所有者给自己加任何不低于现状的角色一律拒绝（`:412-425`，`reason=self_privilege_escalation`）；仅两项例外——自助退出（`role=None`）与所有者本人（否则空间锁死）。
- 私有空间对非所有者仍统一 404（`:481-486`），租户管理员也不能代授。

审查提出的四问逐条结论：① PROJECT_ADMIN 无法自授 Workspace DEVELOPER（403 + `denied` 审计行）；② 无批量授权/角色更新等等价提权路径，唯一批量入口是管理员配置的 OIDC 映射；③ Tenant Admin 无法绕过私人空间保护（读需显式 `allow_private_break_glass`，写一律不放）；④ 变更审计含 operator / grantee / from_role / to_role / resource_owner / scope_level 六要素，复用现有 `platform_audit.context_json`。

### P1：Action 门禁完整性与运维权限

- `tests/unit/test_workspace_action_gating.py`（46 条）把「全部 Action 必须被三集合之一显式分类」变成断言：漏分类即失败，新增 Action 无法静默绕过门禁；另覆盖 `min_role`/审计覆盖、只读动作不被成员门禁误拦、写动作逐条走 `_can_modify_workspace()`。
- `docs/ops-authorization-design.md`（202 行，设计稿）：新增 `CANCEL_RUN_OPS`/`RECLAIM_LEASE_OPS`/`RESTORE_EXEC_STATE_OPS` 三个动作与第四集合 `WORKSPACE_OPS_ACTIONS`，独立前缀 `/api/v3/ops/`、独立授予入口（不复用成员接口、不恢复 PROJECT_ADMIN 对他人工作区的普遍写权），异常态判据与故障处理审计契约全部写死；本轮未接线任何路由。

### 前端修正（P0 可达性）

`web/src/components/enterprise/SpaceGovernance.tsx` 把 workspace 层的访问级别（服务端上限 `developer`）当成 `project_admin` 比较，导致「所有者管理自己空间成员」的入口在 UI 上永远不出现、提示语指向无法绑定的层级。改为与服务端同口径：成员管理看所有者 + developer，资源管理看 project_admin **且**直接绑定；新增 `SpaceGovernance.test.tsx`（4 条）锁定该语义，含「服务端拒绝原样呈现、不编造成功」。

### 测试（回归数字口径见下表）

| 命令 | 结果 |
|---|---|
| `CDA_STORAGE_IT=1 /home/aw/.venvs/cda/bin/python -m pytest tests/unit -q` | **3 failed / 3212 passed**，152.87s |
| `... -m pytest <批次一 8 文件> -q -m storage_docker` | **1 failed / 89 passed**，347.22s |
| `... -m pytest <批次二 12 文件> -q -m storage_docker` | **3 failed / 95 passed / 28 INFRA errors**，673.03s |
| `... -m pytest tests/integration/test_eda_executions_mysql.py -q -m storage_docker`（INFRA 复验） | **28 passed**，71.68s |
| `... -m pytest <批次三 6 文件> -q`（Phase 1 同口径） | **34 passed**，33.69s |
| `... -m pytest tests/integration/test_workspace_sharing_mysql.py tests/integration/test_ide_migration_preview_mysql.py -q -m storage_docker` | **26 passed**，129.85s（含新增 25 条真实 MySQL 提权拒绝用例） |
| HEAD 基线（临时回退本轮 5 个文件后复跑失败文件，跑完即还原） | 单元 **3 failed / 43 passed**，23.38s；集成 **4 failed / 34 passed**，126.43s —— 7 条 nodeid 与当前完全一致 |
| `/home/aw/.local/bin/uvx ruff@0.17.5 check app tests` | All checks passed! |
| `npm test`（vitest 全量） | **79 files / 808 tests passed** |
| `npm run typecheck` | 23 个错误全在既有 `*.test.*`，非测试文件 0，本轮新增 0 |
| `npm run build` | built ok |

失败口径：失败文件 5（单元 3 + 集成 2）/ 失败用例 7 / 跨批次重复失败 0 / HEAD 基线失败 7 / 本次新增失败 0。INFRA 单列：`test_eda_executions_mysql.py` 在批次二里 28 条 `INFRA_FAULT: 隔离 MySQL 容器在 60 秒内未就绪`（本机串行建拆容器的既有边界，不放宽就绪窗口），同文件单跑 28 passed，故不计产品失败也不计通过。统计脚本 `scratch/tools/r11_summarize_junit.py`、集合比对 `scratch/tools/r11_diff_sets.sh`、批次定义 `scratch/tools/r11_regression_shards.sh`。

### 数据库影响

无 Schema 变更：审计六要素复用 `platform_audit.context_json`（`owner_subject`/`scope_level` 为既有列），运维设计稿里 `source` 用现值 `'ops'`（VARCHAR(16)）。基线对照刻意避开 `git stash`——Windows git.exe 写操作被沙箱拒绝，而 WSL git 因 `core.autocrlf` 差异把 ~300 个换行符噪声文件判为已修改，整体回退会误伤；改为逐文件 `git show HEAD:<path>` 替换本轮 5 个文件并在 `trap` 里按 md5 核对过的备份还原（`scratch/tools/r11_tree_switch.sh`），事后 `git status`/`git diff --stat` 与切换前一致。

### 未解决（需裁决，本轮未擅自修）

1. `SpaceAdminStore.set_workspace_visibility()` 用 affected-rows 判成败，所有者把可见性写成当前值时 MySQL 返回 0 行 → 抛 404「工作区不存在或不属于当前所有者」（实测 `scratch/tools/probe_visibility_idempotency.py` 两次均 404）。属误导性错误，修法为幂等短路或改判 rowcount 语义。
2. `list_spaces()` 的成员查询不过滤可见性，而 `AuthorizationService._visibility()` 对 private 只认所有者/特批 → 「所有者先授权、后转私有」会让该成员在空间切换器里看到条目但所有读请求 404（实测 `scratch/tools/probe_private_membership_drift.py`：entry `visibility=private, role=developer` + `designs 404`）。推荐在 store 侧过滤非所有者的 private 行（不改 `_visibility` 的私有即所有者规则）；属 Phase 1 读语义变更，等确认。
3. `CDA_AUTH_MODE=none` 下浏览器只有一个隐式身份，viewer 身份的端到端 403 点击无法在 UI 里复现（前端已完全预禁用，Ctrl+S 零请求）；第 5 项验收改用「同源真实 403 + jsdom 组件断言 + 浏览器无误标语义」三重证据交付。
4. Phase 1 遗留 1、3 两项（管理员写侧 break-glass 已转入运维权限设计稿；`get_workspace()` 死代码留待 Phase 2）。


## Workspace 一致性 Phase 1.2：资源发现、授权一致性与 API 幂等性收敛（2026-12-10）

### 结论

Phase 1.1「未解决」第 1、2 两项已闭环：`list_spaces()` 的发现口径与 `AuthorizationService._visibility()` 的读取授权同源，`set_workspace_visibility()` 重复设为同一值返回成功且零写入；顺带修掉前端 `CapabilityNotice` 把 404/503 一律解释成「能力未部署」的语义塌陷。**未改 Schema、未加 Migration、未进入 Phase 2、未创建 Git Commit。**

### 一、变更范围（内容级 14 个文件）

| 文件 | 阶段 | 内容级增量 |
|---|---|---|
| `app/persistence/space_store.py` | B-1 / C | `membership_sql` 增 3 条 WHERE 取舍；`set_workspace_visibility()` 改同事务 `SELECT … FOR UPDATE` + 同值短路 |
| `app/api/v3/app.py` | B-2 | `_spaces()` 不再从 `principal.bindings` 凭空补 WORKSPACE 级条目；导入 `ResourceLevel` |
| `web/src/components/CapabilityNotice.tsx` | D | 48 → 91 行，8 条判定分支 |
| `web/src/components/CapabilityNotice.test.tsx` | D 新建 | 26 条 |
| `web/src/hooks/useEnterpriseSessionIsolation.test.tsx` | E 新建 | 3 条 |
| `web/src/components/enterprise/SpaceGovernance.test.tsx` | E 扩展 | 4 → 6 条（既有条目一字未改，只扩 `mount()`） |
| `tests/integration/test_workspace_discovery_mysql.py` | B 新建 | 17 条真 MySQL |
| `tests/integration/test_workspace_visibility_idempotency_mysql.py` | C 新建 | 12 条真 MySQL |
| `tests/integration/test_space_projection_consistency_mysql.py` | E 新建 | 8 条真 MySQL |
| `SimulatorProfileManager.test.tsx`、`DesignTasksPage.test.tsx`、`DesignWorkflowPage.test.tsx`、`SettingsPages.test.tsx`、`WorkspaceFlow.test.tsx` | D | 6 处错误文案断言按裁决调整，验证目的保留、断言净增 |

明确不动：Schema/Migration、Action Registry、visibility 路由、`require_owner()` 与 `authorize()` 顺序、`bindings_for()`/`role_in()`/`role_bound_at()`、`PlatformDatabase` 全局 rowcount 语义、后端 404 反探测、Sandbox/ResourceLease/WorkerLease、B-3 JOIN、R5 Provider 树、R7 存在性 oracle。

### 二、实测根因

1. **发现与授权不同源**：`membership_sql` 只看 `m.subject`，不看 `w.visibility`；而 `_visibility()` 对 private 只认所有者/特批。于是「先授权、后转私有」的成员在空间切换器里看得到条目，点进去 `GET /designs` 全 404（Stage A 实测 `scratch/tools/probe_private_membership_drift.py`：条目 `visibility=private, role=developer` + designs 404）。
2. **双出口互补回灌**：`session_view` 与 `/api/v3/spaces` 都走 `_spaces()`，但后者还会把 `principal.bindings` 里的 WORKSPACE 级条目无中生有补进列表（`visibility` 只能缺省 null）。只修 store 侧过滤会被这里重新补回——归因实验证实：仅回退 B-2 → 5 failed，仅回退 B-1 → 5 failed，而两种残缺状态下「两端点恒等」断言**本身都通过**，即恒等 ≠ 正确。
3. **changed rows 当命中行用**：pymysql 未启用 `CLIENT.FOUND_ROWS`，同值 UPDATE 恒返回 0，被当成「行不存在」→ 404（实测 `scratch/tools/probe_visibility_idempotency.py` 两次均 404）。
4. **前端错误语义塌陷**：404/503 一律渲染成「capability is not enabled」，把「资源取不到」「接口失败」「后端故障」「工具未装」四种得不出同一结论的事说成同一件。旧组件 × 新断言实测 **16 failed / 10 passed**，通过的 10 条恰为必须保留的 403/409/412/422/Retry/技术细节分支。

### 三、方案与被否决的替代

- **B-1**：`membership_sql` 加 `(m.workspace_id IS NULL OR w.owner_subject = %s OR w.visibility = %s)`。租户/项目级行 `workspace_id IS NULL` 不受影响，`ProjectsPage` 建项目判据原样保留。
- **B-2**：`_spaces()` 中 `current is None and binding.scope.level is ResourceLevel.WORKSPACE → continue`；`role_at_least` 取高合并、Tenant/Project 入账、owner 强制 developer、shared 强制 viewer 且仅在 key 缺失时入账，全部保留。
- **否决 B-3**（`shared_sql` INNER→LEFT JOIN）：按裁决本阶段不实施。
- **C**：`with self._db.transaction()` 内先 `SELECT visibility … AND owner_subject = %s FOR UPDATE`，行不存在 → 404；同值 → 直接 `return`（零写入）；异值 → 原 UPDATE，`owner_subject` 条件保留作纵深防御。否决全局 `CLIENT.FOUND_ROWS`、否决改 `PlatformDatabase` rowcount 语义、否决路由层兜底、否决「0 affected rows 一律视为成功」。
- **D**：判定顺序 `!error → 401 → 403 → 工具码 → 501|显式 code → HTTP_ERROR|HTTP_\d{3} → 404|RESOURCE_NOT_FOUND → status ≥ 500 → 其余仅技术细节`；非 ApiError 走 `error.message`。501/`CAPABILITY_NOT_AVAILABLE` 仅作前端预留，组件 docblock 写明「后端既不产出 501 也不产出该 code，不得反过来用它解释现状」；未新增任何后端错误码。`NOT_INSTALLED`/`UNSUPPORTED`/`LICENSE_UNAVAILABLE` 逐个给出具体原因并断言不得出现「is not enabled」。

### 四、测试

全部真 MySQL（容器 `cda-storage-mysql`，`CDA_STORAGE_IT=1`），无 Mock、无 skip、无断言弱化、无剔除用例。后端新增 37 条（17+12+8），前端新增 29 条 + 扩展 2 条。归因实验：Stage B 同时移除 B-1+B-2 → 5 failed；Stage E 单侧回退各 → 5 failed；Stage D 旧组件 × 新测试 → 16 failed / 10 passed。R2 行为变化（孤儿 membership 不再出现在空间列表）由 `test_orphan_workspace_membership_is_not_listed` 锁定，并在第七节明示。

### 五、回归（五类口径）与 HEAD 基线对照

| 命令 | Phase 1.1 基线 | Phase 1.2 本轮 |
|---|---|---|
| `pytest tests/unit -q` | 3 failed / 3212 passed，152.87s | **3 failed / 3212 passed**，141.18s |
| 批次一（8 文件 `-m storage_docker`） | 1 failed / 89 passed，347.22s | **1 failed / 89 passed**，369.93s |
| 批次二（12 文件） | 3 failed / 95 passed / 28 INFRA，673.03s | **3 failed / 106 passed / 17 INFRA**，456.43s（总数 126 不变） |
| 批次三（6 文件，Phase 1 同口径无过滤） | 34 passed | **34 passed**，27.62s |
| 批次四（含本轮新文件） | 26 passed，129.85s | **63 passed**（26 + 本轮新增 37），336.20s |
| `test_debug_execution_mysql.py` 单跑 INFRA 复验 | （同口径 28 passed） | **17 passed / 0 error**，287.67s |
| HEAD 基线（临时换 HEAD 版本复跑失败用例，跑完即还原） | 单元 3 failed/43 passed；集成 4 failed/34 passed | 单元 **3 failed / 43 passed**；集成 **4 failed**，nodeid 与当前完全一致 |
| `uvx ruff@0.17.5 check app tests` | All checks passed | All checks passed |
| `npm test`（vitest 全量） | 79 files / 808 tests | **81 files / 839 tests**（+31，与新增文件计数闭合） |
| `npm run typecheck` | 23 个错误全在既有 `*.test.*`，新增 0 | **23**，本轮文件 0 命中 |
| `npm run build` | built ok | built in 1.00s |

失败口径：失败文件 **5**（单元 `test_db_profiles.py`/`test_legacy_history_api_v3.py`/`test_serve_web.py` + 集成 `test_draft_assets_mysql.py`/`test_asset_migrations_mysql.py`）/ 失败用例 **7** / 跨批次重复 **0** / HEAD 基线失败 **7** / **本次新增失败 0**。INFRA 单列 **17**：`test_debug_execution_mysql.py` 在批次二里全部为 `INFRA_FAULT: 隔离 MySQL 容器在 60 秒内未就绪`（本机串行建拆容器的既有边界，不放宽就绪窗口），同文件单跑全通过，故不计产品失败也不计通过。7 条真失败均为 `DID NOT RAISE` / 配置断言类，与工作区发现、授权、幂等、错误语义无一相关。

### 六、十项防回归 → 用例映射

| 风险 | 锁定用例 |
|---|---|
| shared 转 private 后直接绑定成员仍从 `session.spaces` 发现该空间 | `test_shared_to_private_revokes_discovery_for_direct_member`、`test_visibility_flip_converges_both_endpoints_together` |
| 只改 `list_spaces()`，却被 `principal.bindings` 补回 | `test_direct_binding_does_not_leak_private_space`、`test_raw_bindings_keep_their_global_semantics` + Stage E 单侧回退归因（各 5 failed） |
| Project/Tenant binding 被误删 | `test_tenant_and_project_bindings_still_appear_in_listing`、`test_project_creation_projection_survives_the_discovery_tightening` |
| Workspace Owner 失去自己的空间 | `test_owner_discovers_and_reads_own_private_workspace`、`test_owner_with_viewer_binding_still_lists_developer` |
| Shared viewer 被提升为 developer | `test_shared_project_member_lists_as_viewer_only`、`test_shared_viewer_binding_is_not_upgraded_to_developer` |
| 同一 scope_key 多来源合并意外降级角色 | `test_shared_developer_binding_is_not_downgraded` |
| Break-glass 获得发现权或写权限 | `test_break_glass_reads_private_space_without_discovering_it`、`test_tenant_admin_cannot_discover_private_space` |
| 非 Owner 改 visibility 从 403 变 404/200 | `test_non_owner_visibility_stays_403` |
| 同值更新返回 200 但有重复状态变更副作用 | `test_same_value_update_leaves_no_other_state_behind`、`test_audit_records_exactly_one_decision_per_call`、`test_concurrent_same_value_updates_all_succeed`、`test_concurrent_opposing_updates_converge` |
| 前端把 `RESOURCE_NOT_FOUND` 再解释成能力缺失 | `CapabilityNotice.test.tsx` › *RESOURCE_NOT_FOUND gets a neutral resource notice*、*a bare 404 without a known code is still not a capability claim* |
| 503 服务故障被解释为未部署 | *a 503 without a tool code is a runtime fault, not a deployment statement*、*nothing infers it from a status code alone* |

另加 `test_listing_role_matches_real_read_capability`：对列出的每一条工作区重放前端投影判据后逐条真实 `GET /designs`，要求「列出来就读得动」。

### 七、只记录不修复

1. **R2 行为变化**：孤儿 Workspace membership（工作区行已删）不再出现在空间列表。这是本阶段接受的变化——这类条目连 `resolve_workspace` 都会 404，摆出来只会误导；已用 `test_orphan_workspace_membership_is_not_listed` 锁定。
2. **R5 实况纠偏**：`useEnterpriseSession` 实测 **7 处调用点**（`ProductShell.tsx:21`、`EnterprisePage.tsx:29`、`IdentityOidcPage.tsx:26`、`LegacyRunPages.tsx:39`、`SettingsPage.tsx:44`、`WorkspaceFlow.tsx:68/92`），不是审计记的 3 处；`App.tsx:84` 的 `path="*"` 布局壳只挂载一次，`useAbortableLoad` 依赖 `[...deps, tick]` 且 `tick` 仅由 `refresh()` 递增，故无轮询、无跨实例失效。本轮不重构 Provider 树，改由 `useEnterpriseSessionIsolation.test.tsx` 3 条把上述结论变成可执行事实。
3. **R7**：`require_owner()` 先于 visibility 判定造成的存在性 oracle 保留，本轮不改已有 403/404 语义。
4. **B-3**：`shared_sql` 的 JOIN 调整未实施。顺带记录其真实语义——`EXISTS` 只看同租户内的 tenant/project 级绑定，故持有租户级绑定者会发现本租户全部 shared 工作区；这与 `_visibility()` 的 SHARED 分支同源，不是缺陷。
5. **`session.roles` 残留披露**：仍输出 `principal.bindings` 全量（含私有工作区绑定行），受「不得修改 `bindings_for()` 全局返回语义」约束保留。逐处核查 10 个 `.roles` 用法后确认 `projectRole()` 只取 tenant/project 层，不构成第二枚举通道，由 `test_roles_field_is_not_a_workspace_enumeration_source` 锁定。

### 八、边界与复现

第五节全部边界逐条遵守；工作树另有 485 个跟踪文件与 HEAD 内容级不同，属此前各 Phase 未提交累积，本轮未触碰、未回退（Stage B/C/D/E 共 4 次临时回退均以 `cp` + md5 复核还原，`scratch/tools/p12_head_baseline.sh` 的 `trap restore EXIT` 输出 `restore verified`）。

统计口径提示：`git diff --ignore-cr-at-eol --name-only` **不遵守**该忽略选项，会给出虚高集合；判据用逐文件 `--numstat`——本轮 3 个 tsc 报错测试文件的字节差恰等于其行数（260/61/58），即整文件仅换行符差异，内容等于 HEAD。

```bash
wsl -d Ubuntu && cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
CDA_STORAGE_IT=1 /home/aw/.venvs/cda/bin/python -m pytest \
  tests/integration/test_workspace_discovery_mysql.py \
  tests/integration/test_workspace_visibility_idempotency_mysql.py \
  tests/integration/test_space_projection_consistency_mysql.py \
  -q -m storage_docker
/home/aw/.local/bin/uvx ruff@0.17.5 check app tests
cd web && npm test && npm run typecheck && npm run build
```

取证脚本：`scratch/tools/p12_regression_shards.sh`（批次定义）、`p12_head_baseline.sh`（HEAD 交叉验证 + md5 还原）、`p12_classify.py`（INFRA 与真失败分离）、`p12_attribution.sh`（改动归属）、`p12_test_inventory.sh`（用例清单）。

## Failure Evidence Contract Repair — Stage B（方案①：FailureWindow v1 与 CycleTrace v2 分文件双契约）

本轮按批准的方案①把两个记录器的写入路径彻底分开，并把 CycleTrace 接进 Debug 输入链。**未改 FailureWindow v1 契约、未改历史 Artifact、未改 Run 状态机、未统一两契约、未产生任何 VCD 时间定位声明；未执行 Git Commit（HEAD 仍为 `ff774d4`）。**

### 一、变更范围（内容级 13 个跟踪文件 + 6 个新增文件）

| 文件 | 职责 | 内容级增量 |
|---|---|---|
| `app/tools/eda/cycle_trace.py` | **新增** CycleTrace v2 契约：`CycleRecord` / `CycleTrace` / `load_cycle_trace()` | 新文件 90 行 |
| `app/verification/packages/drivers.py` | 生产者 A：`CycleBench._record_trace()` 按 schema 2 独立落盘 | +26/-3；写侧补 cwd 门校验（与 `FailureRecorder` 完全对齐） |
| `app/tools/eda/simulation.mk` | 生产者环境：`export CDA_CYCLE_TRACE := $(CURDIR)/cycle_trace.json` | +2/-0 |
| `app/tools/eda/cocotb_runner.py` | 归档侧：独立 `cycle_trace` 引用 + `cycle_trace_error`，与失败现场分名归档 | +29/-0 |
| `app/workflow/v2/schemas.py` | 写侧证据：`cycle_trace` / `failure_window_error` / `cycle_trace_error` + `EvidenceErrorCode` | +11/-0 |
| `app/models/workflow_report_v2.py` | **读侧镜像**同名字段（两侧都是 `extra="forbid"`，只改一侧会"存进去读不回来"） | +9/-0 |
| `app/workflow/v2/simulation.py` | 透传两个判读失败码 | +5/-0 |
| `app/workflow/v2/context.py` | 两条独立读取链、`cycle_failure_cycle`、四态文案、`RENDER_CYCLE_ROWS` | +163/-8 |
| `app/agent/context/debug_context.py` | Phase 11 公开视图新增 `cycle_records`，独立门控 | +15/-1 |
| `app/regression/service.py` | `_evidence_state()` 四态 + `evidence_status` REPORT | +55/-6 |
| `app/workflow/v2/nodes.py` | 事件元数据补 `cycle_trace` | +1/-0 |
| `app/workflow/v2/export.py` | 导出收集补 `cycle_trace` | +1/-1 |
| `docs/config.md` | 环境变量表补 `CDA_CYCLE_TRACE`（注明两记录器分文件落盘） | +1/-1 |
| `tests/unit/test_cocotb_runner.py` | 双证据归档 + 两侧判读失败互不否决 | +72/-0（3 条新用例） |

新增未跟踪文件：`app/tools/eda/cycle_trace.py`、`tests/fixtures/evidence_dual/{evidence_dual_bench,evidence_window_only,evidence_trace_only}.py`（取证测试台，命名刻意避开 `*_test.py`）、`tests/integration/test_failure_evidence_split.py`（12 条真实链路）、`tests/unit/test_failure_evidence_states.py`（17 条）。

明确不动：FailureWindow v1 模型与解析逻辑、v1 `failure_context`（`app/graph/nodes.py` 里的 derived `FailureContext` 属另一概念）、Run 状态机、Design/Revision 权威关系、Sandbox/Lease/Worker 生命周期、其它 EDA Runner、历史 Run 的 Artifact。

### 二、实测根因

1. **写入路径共用一个环境变量**：`FailureRecorder` 与 `CycleBench` 都写 `CDA_FAILURE_CONTEXT`，同一次仿真里谁后写谁覆盖，另一份证据直接消失。
2. **消费者只认 v1**：CycleTrace 的 `inputs`/`observed` 二分在 v1 模型里无处安放，v2 上下文只能把"只有 CycleBench 轨迹"表述成"测试侧没有写出信号采样"——Stage A 已实测钉死该假陈述。
3. **判读失败与未生成不可区分**：runner 读不懂文件时引用变 `None`，下游只能报"未写出"，把已经产出的证据说成不存在。
4. **本轮自检发现的三处真缺陷**（改完才暴露，均已修）：
   - `window_consistent()` 的不变式链会把"只有 FailureWindow、没有 CycleTrace"的正常路径判成契约不一致——等于直接破坏 v1 消费行为；
   - 两套记录器各自的 cycle 计数器被合并进同一个 `failure_cycle`，等于把 FailureWindow 的锚点换成另一个坐标系；
   - 新增的周期表格会顶掉尾部的波形声明（6000 字符预算）。

### 三、方案与被否决的替代

- **采用**：分文件、分契约、双 Artifact。FailureWindow 继续 `CDA_FAILURE_CONTEXT` / `failure_context.json` / `schema_version: 1` / `source: test_recorder`；CycleTrace 走 `CDA_CYCLE_TRACE` / `cycle_trace.json` / `schema_version: 2` / `source: cycle_bench`。
- **否决"统一成一个契约"**：会把 CycleBench 的 inputs/observed 语义塞进 v1，等于改 v1 Schema 并连带历史 Artifact。
- **否决"只修文案"**：Stage A 已实测证明问题不只是措辞，证据在写入阶段就互相覆盖。
- **否决把 cycle 映射成 VCD 时间**：波形时间轴与失败 cycle 的对应关系未经验证，渲染文本显式写"未映射到波形时间"。

### 四、CycleTrace v2 契约定义

`schema_version: 2`（无默认值，缺字段即非法）、`source: "cycle_bench"`、`visibility: visible|hidden`、`cycles: [{cycle, inputs, observed}]`、`failure_cycle`。约束：`cycles` 非空且 ≤32 条；`cycle` 非递减（**允许重复**——`drive()` 预沿检查与 `step()` 后沿检查天然落在同一序号）；末条 `cycle` 必须等于 `failure_cycle`；`inputs` 与 `observed` 严格二分、**不得合并**；单侧信号数 ≤32、标识 `[A-Za-z][A-Za-z0-9_]{0,47}`、值域 ±2^64；文件 ≤128 KiB；`extra="forbid"` + `strict`。非法一律抛契约错误，**不静默降级**。

### 五、测试（14 条要求 → 用例映射）

真实生产者 + 真实消费者，不只测模型序列化：`tests/integration/test_failure_evidence_split.py` 12 条（真实 Verilator + cocotb + `CocotbRunner` + `ArtifactStore` + v2/Phase 11 调试上下文）、`tests/unit/test_failure_evidence_states.py` 17 条、`tests/unit/test_cocotb_runner.py` 新增 3 条。

| 要求 | 锁定用例 |
|---|---|
| 1 CycleBench 独立生成 schema 2 | `test_both_recorders_write_their_own_file_in_one_run` |
| 2 `load_cycle_trace()` 正确解析 | `test_cycle_trace_parses_and_keeps_inputs_observed_split`、`test_illegal_cycle_trace_is_rejected_not_degraded`（6 类非法） |
| 3 FailureWindow v1 仍正常解析 | `test_failure_window_v1_still_parses`、`test_window_only_path_still_valid` |
| 4 两个 Recorder 同跑不互相覆盖 | `test_both_recorders_write_their_own_file_in_one_run`、`test_two_recorders_archive_two_independent_artifacts` |
| 5 inputs/observed 完整保留 | `test_cycle_trace_parses_and_keeps_inputs_observed_split`（断言两侧非空且集合不相交） |
| 6 CycleTrace 独立归档 | `test_recorders_attach_two_independent_artifacts` |
| 7 分别解析失败时状态正确 | `test_cycle_trace_parse_failure_does_not_veto_failure_window`、`test_failure_window_parse_failure_does_not_veto_cycle_trace`、`test_invalid_evidence_is_not_reported_as_absent` |
| 8 Debug Context 能拿到 CycleTrace | `test_public_debug_view_receives_both_records`、`test_*_enhanced_cycle_trace_reaches_debug_context`（v2 强制验收） |
| 9 FailureWindow 缺失不丢 CycleTrace | `test_trace_only_run_does_not_lose_trace_when_window_absent` |
| 10 CycleTrace 缺失不被伪装成窗口缺失 | `test_both_absent_states_are_named_per_contract`、`test_mixed_states_do_not_cross_contaminate` |
| 11 普通 Cocotb 执行不受影响 | `test_plain_cocotb_run_is_unaffected` |
| 12 APB/AXI-Lite/FIFO 增强场景 | `test_fifo_/test_apb_/test_axi_lite_enhanced_cycle_trace_reaches_debug_context` |
| 13 历史 Artifact 无需迁移 | `test_prechange_evidence_payload_needs_no_migration`、`test_real_historical_report_still_loads`（读真实 `artifacts/v2-20261123T031902Z-1961ef7a` 报告）、`test_write_and_read_side_evidence_models_stay_same_generation` |
| 14 不产生 VCD 时间定位声明 | `test_no_waveform_time_claim_anywhere`（凡含"时间"的行必须带否定/限定） |

### 六、回归（五类口径）与 HEAD 基线对照

| 命令 | 本轮 | HEAD 基线（`ff774d4` 导出副本） |
|---|---|---|
| `pytest tests/unit -q` | **3 failed / 3232 passed**，141.47s | 失败子集 **3 failed / 43 passed**（nodeid 与原因完全一致） |
| `pytest tests/integration/test_failure_evidence_split.py -q` | **12 passed**，366.85s | 文件不存在（本轮新增） |
| 既有 Verilator 集成 4 文件（`test_fifo_simulation` / `test_workflow_verilator` / `test_llm_debug_regression` / `test_coverage_real`） | **3 failed / 22 passed**，787.16s | 失败子集 **3 failed**（同一 nodeid、同一 reason） |
| `uvx ruff@0.17.5 check app tests` | All checks passed | — |
| 前端 `npm test` / `typecheck` / `build` | **未跑**：本轮 diff 不含 `web/` 任何文件 | — |

失败口径：失败文件 **5**（单元 `test_db_profiles.py`/`test_legacy_history_api_v3.py`/`test_serve_web.py` + 集成 `test_fifo_simulation.py`/`test_coverage_real.py`）/ 失败用例 **6** / 跨批次重复 **0** / HEAD 基线失败 **6** / **本次新增失败 0**。其中集成 3 条单列为环境类：`ISOLATION_UNAVAILABLE: EDA_DOCKER_IMAGE 未配置`（HEAD 同样 3 条），与本轮改动无关。单元 3 条为 `DID NOT RAISE` / 配置断言类，调用链落在 `platform_db.py`、`unified_artifacts.py`、`serve_web.py`，与本轮 13 个文件无交集。

### 七、只记录不修复

1. v2 调试上下文只消费 `evidences[0]`；`additional_suites` 里的 CycleTrace 不进调试输入（本轮不扩大范围）。
2. `evidence_status` 只对新回归批次产出；历史 `runs/regression.db` 记录没有该 Artifact（按要求不做迁移）。
3. 两套 cycle 计数器仍然不同源（设计如此），报告与渲染都显式标注"测试侧序号、未映射到波形时间"。
4. 取证脚本与 HEAD 导出副本留在 `scratch/`（`scratch/head-baseline/` + `scratch/tools/head_baseline.tar`，各约 17 MB），其中 `.env` 副本已删除。

### 八、边界与复现

```bash
wsl -d Ubuntu && cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
/home/aw/.venvs/cda/bin/python -m pytest tests/unit -q
/home/aw/.venvs/cda/bin/python -m pytest tests/integration/test_failure_evidence_split.py -q
/home/aw/.venvs/cda/bin/python -m pytest tests/unit/test_failure_evidence_states.py tests/unit/test_cocotb_runner.py -q
/home/aw/.local/bin/uvx ruff@0.17.5 check app tests
# HEAD 基线（只读导出，不动工作树）
git archive --format=tar --output=scratch/tools/head_baseline.tar HEAD
wsl -d Ubuntu --cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/head-baseline \
  /home/aw/.venvs/cda/bin/python -m pytest tests/unit/test_db_profiles.py \
  tests/unit/test_legacy_history_api_v3.py tests/unit/test_serve_web.py -q
```

取证脚本：`scratch/tools/fw_exp_chain.py`（真实 v2 链路，可选输出文件）、`scratch/tools/fw_probe_dual.py`（双记录器同跑）、`scratch/tools/fw_probe_versions.py`（多版本 Artifact 重复取回稳定性）。

## Stage C-WP-A：Multi-Suite Evidence Aggregation（TD-01）

把 Debug 输入从"单 suite 证据"扩展为"多 suite 独立证据"：一次 Debug 调用能看到**所有**失败 suite 的独立失败摘要与可用证据，同时遵守 Token Budget、保留每份证据的来源与语义。**未执行 Git Commit（HEAD 仍为 `e6e297e`）；未处理 TD-02 / TD-04；未改 FailureWindow v1 与 CycleTrace v2 契约、生产者、loader、原始 Artifact。**

### 一、变更范围（内容级 4 个跟踪文件 + 1 个新增文件）

| 文件 | 职责 | 内容级增量 |
|---|---|---|
| `app/workflow/v2/context.py` | per-suite 证据模型、多 suite 构造、确定性分层预算渲染 | +597/-101（含 `SuiteEvidence` / `SuiteAllocation` / `failing_suites` / `allocate_suites` / `_suite_*` / `_plan_render`） |
| `app/workflow/v2/nodes.py` | Debug Gate 改为收集全部失败 suite；首个仍作归因锚点 | +15/-6 |
| `tests/integration/test_failure_evidence_split.py` | 真实链路补多 suite 断言 | +11 |
| `docs/tech-debt.md` | 追加 TD-01 实施记录与 ENV-01 版本描述更正（不删改原结论） | +35 |
| `tests/unit/test_debug_context_multi_suite.py` | **新增** 16 条（15 场景 + 真实调用链） | 新文件 531 行 |

`app/workflow/v2/schemas.py` 与 `app/models/workflow_report_v2.py` **未改**：`SimulationEvidenceV2` 已具备 `suite` / `additional_suites` / 两份证据引用与两个错误码，本轮不需要新增字段，因此不存在双侧镜像风险。

### 二、选择规则与数据模型

- `failing_suites(evidence)`：按**原始顺序**（主 suite 在前、附加 suite 按注册顺序）收集全部 `failures > 0 and not timed_out` 的 suite；缺证据的 suite 不会被跳过，通过的 suite 不进详细证据（只计入 `overall_counts`）。
- `SuiteEvidence` 每段独立承载：suite 身份、原始顺序 `position`、计数、`timed_out` / `exit_code`、失败用例明细、FailureWindow（引用 / 采样 / `failure_cycle`）、CycleTrace（引用 / 记录 / `cycle_failure_cycle`）、原始数量与 `truncated`、备注。
- 不变式：两份证据各自校验（只引用不解读、只解读不引用都算契约不一致）；**两套 cycle 计数器在每个 suite 内仍是两个字段，不合并、不推导**。
- 顶层字段继续镜像**首个**失败 suite，保持与 Stage B 单 suite 行为兼容；新增字段全部带默认值，旧 `DebugContext` Artifact 仍可解析并照常渲染。

### 三、Token Budget（`DEFAULT_CONTEXT_CHARS = 6000` 未扩大）

1. 第一层（强制层）：头部 + 每个失败 suite 的身份 / 失败摘要 / 两份证据的独立状态 —— 任何预算下都保留；
2. 第二层：剩余预算**平均**分给各 suite 的详细证据（前若干个 suite 各多 1 字符，确定性）；
3. 第三层：每个 suite 的周期记录最多渲染 `RENDER_CYCLE_ROWS = 16` 条；
4. 第四层：发生截断时显式声明 **原始 / 提供 / 省略** 数量与完整 Artifact 引用。

强制层本身超过预算时**不裁掉任何 suite**（去掉失败用例明细与备注，保留身份 + 摘要 + 证据状态 + 波形免责行），此时返回值可能略长于预算——宁可超预算也不静默删证据。

### 四、测试（15 场景 + 真实调用链，全部通过）

`tests/unit/test_debug_context_multi_suite.py` 16 条：单 suite 兼容 / 两 suite / 三 suite / 主 trace+附加 window / 主 window+附加 trace / 主失败附加通过 / 主通过附加失败 / 窗口判读失败不影响他人 trace / trace 判读失败不影响他人 window / 无证据 suite 仍保留摘要 / 计数器不串用 / 预算不足仍保留全部摘要 / 32 条截断声明 / 渲染与分配确定性 / 旧上下文仍可解析渲染 / **真实调用链**（`make_debug_gate_node` → `build_debug_context` → `render_debug_context` → `make_debug_patch_node` → `services.debugger.repair()`，断言 `failure_report` 含全部失败 suite）。

### 五、回归（五类口径）与 HEAD 基线对照

| 命令 | 本轮 | HEAD 基线（`e6e297e`） |
|---|---|---|
| `pytest tests/unit -q` | **3 failed / 3248 passed**，135.26s | 同样 3 条失败（nodeid 与原因逐字一致） |
| `pytest tests/unit/test_debug_context_multi_suite.py -q` | **16 passed**，6.87s | 文件不存在（本轮新增） |
| `pytest tests/integration/test_failure_evidence_split.py -q` | **12 passed**，373.95s | 12 passed（Stage B 基线） |
| 既有 Verilator 集成 4 文件 | **3 failed / 22 passed**，795.35s | 同样 3 条（同一 nodeid、同一 reason） |
| `uvx ruff@0.17.5 check app tests` | All checks passed | All checks passed |

失败口径：失败文件 **5** / 失败用例 **6** / 跨批次重复 **0** / HEAD 基线失败 **6** / **本次新增失败 0**；集成 3 条单列为环境类（`ISOLATION_UNAVAILABLE: EDA_DOCKER_IMAGE 未配置`）。

### 六、只记录不修复

1. 通过的 suite 不进入详细证据（按任务书要求），只计入 `overall_counts`。
2. `evidence_status`（TD-02）仍未接入调试上下文。
3. 强制层超预算时允许返回值略长于 `total_chars`；若将来要求严格上限，需先裁决"删证据"与"超预算"哪个可接受。
4. 前端未改（`web/` 无改动），未跑前端三命令。

### 七、复现

```bash
wsl -d Ubuntu && cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
/home/aw/.venvs/cda/bin/python -m pytest tests/unit/test_debug_context_multi_suite.py -q
/home/aw/.venvs/cda/bin/python -m pytest tests/unit/test_failure_evidence_states.py -q
/home/aw/.venvs/cda/bin/python -m pytest tests/integration/test_failure_evidence_split.py -q
/home/aw/.local/bin/uvx ruff@0.17.5 check app tests
```

## Stage C-WP-A 补充修补（授权五项 + 用例缺失型失败）

按授权在 WP-A 基础上追加六项修补，只改 `app/workflow/v2/context.py` 与测试；**未执行 Git Commit（HEAD 仍为 `e6e297e`）**。

1. **锚点保护**：只有锚点 suite（原始顺序中第一个 `failures > 0 and not timed_out`）保持 fail-closed；其他失败 suite 的证据契约违规降级为新增 `rejected` 状态 + 备注，不再阻断整轮 Debug。
2. **失败用例截断声明**：`failed_tests_total` 记录 Artifact 总数，超过 64 条时渲染声明 原始 / 提供 / 省略 与 `results.xml` 引用。
3. **被排除 suite 可观测**：新增 `DebugContextV2.excluded`（`ExcludedSuite`），覆盖 `passed` / `timed_out` / `missing_testcases` / `skipped` / `exit_code`；进第一层但不作锚点、不进详细证据。
4. **类型化证据状态**：`window_state` / `trace_state`（`absent` / `invalid` / `archived` / `provided` / `rejected`）与引用 / 失败码 / 记录一致性校验；旧 Artifact 无该字段时为 `None`，渲染按引用与记录推导。
5. **position 语义与身份约定**：`position` 明确为“本上下文内原始顺序”，`suites` 与 `excluded` 各自严格递增且互不重叠；稳定身份是 `suite`，身份缺失只允许单 suite（legacy）且 `position=0`。
6. **用例缺失型失败**：`tests ≠ expected_tests` 且 `failures == 0` 的 suite 进 `excluded`（`reason=missing_testcases`），可见但永不作锚点；全部 suite 都无失败用例时仍然 fail-closed。

测试：`tests/unit/test_debug_context_multi_suite.py` 16 → **23 条**（新增 7 条：非锚点降级 / 锚点仍 fail-closed / 失败用例截断声明 / 五类排除原因 / 用例缺失可见且不作锚点 / 类型化状态与旧 Artifact / position 与身份不变式）。

回归：`uvx ruff@0.17.5 check app tests` All checks passed；`pytest tests/unit -q` **3 failed / 3255 passed**（同样 3 条既有失败，新增 7 条与计数闭合）；`pytest tests/integration/test_failure_evidence_split.py -q` **12 passed**，358.27s。**本次新增失败 0。**

## Stage C-WP-C：证据根并发隔离独立验证（TD-04）

零产品代码、零 API/Schema 触碰；**未执行 Git Commit（HEAD 仍为 `e6e297e`）**。

- **公共约定**：`tests/conftest.py` 新增 `repo_evidence_root` 夹具，约定仓库内测试产物根为
  `scratch/pytest-evidence/<name>-<pid>`。命名不能以 `pytest_` 开头——pytest 会把 conftest 里该前缀的属性
  当钩子注册，实测直接 `AssertionError: ... is not a hookable attribute`。
- **验证用例**：新增 `tests/integration/test_failure_evidence_concurrency.py`（3 条）——约定本身是 pid 域的；
  **真实并发**（两个子进程同时跑同一批取证用例，覆盖 `module-<pid>` 与 `chain-fifo-<pid>`，运行期轮询证据根、
  断言两边各自的根都出现过、两边 `2 passed`、输出无 `ArtifactNotFoundError`）；顺序复跑两次稳定。
- **实测**：`test_failure_evidence_concurrency.py` **3 passed / 134.20s**；`pytest tests/unit -q`
  **3 failed / 3255 passed**（同样 3 条既有失败）；`uvx ruff@0.17.5 check app tests` All checks passed。
  **本次新增失败 0。**
- **范围**：未改任何 `app/` 代码、未改 `pyproject.toml`、未改既有测试断言语义、未清理 scratch、未删基线材料。

### 只记录不修复

1. 并发用例使该文件运行时间增加（本轮 134.20s）；是否用环境变量门控需另行裁决。
2. 未验证 pid 复用场景（前一轮崩掉留下的旧根会被同 pid 的新进程清掉，属预期清理）。
3. TD-02 仍未处理。

## Stage C-WP-B：历史 `evidence_status` 只读补算（TD-02）

**只读补算，不写回历史库、不建 Migration、不碰 API；未执行 Git Commit（HEAD 仍为 `e6e297e`）。**

- **新增模块** `app/regression/evidence_history.py`：`mode=ro` + `PRAGMA query_only=ON` 打开回归库，按已归档
  Artifact 重新判读两份证据的状态。状态比运行期四态多一个 `unknown`（Artifact 现在取不回 / 引用非法 /
  未提供存储）；`provided` 只在能从该行调试上下文**正面确认**被消费时才给，上下文读不出来时只给
  `archived` + 备注，**绝不伪造**。
- **CLI**：`scripts/regress.py --evidence-status [--db PATH]` 与 `scripts/run_ladder.py --evidence-status
  [--db PATH]`，只读输出 JSON（`summary` + 逐行 `runs`），不启动任何工具；与运行/汇总参数混用直接报错。
- **实测（真实历史库 `runs/regression.db`）**：140 条 run、`recorded_evidence_status=0`；
  `failure_window` absent 84 / unknown 56（Artifact 已被清理）；`cycle_trace` absent 140（Stage B 之前无此契约）；
  补算前后数据库 sha256 一致（`db_unchanged True`）。
- **测试**：新增 `tests/unit/test_regression_evidence_history.py` 12 条（absent / unknown / invalid / archived /
  provided / 上下文不可读不猜 / 补算不改库 / 不支持的 schema 拒绝 / 库不存在拒绝 / 汇总计数 / 引用非法）。
- **回归**：`uvx ruff@0.17.5 check app tests` All checks passed；`pytest tests/unit -q`
  **3 failed / 3267 passed**（同样 3 条既有失败）。**本次新增失败 0。**

### WP-A 最终验收（同轮完成）

多 Suite 证据链完整回归一次跑通：`tests/unit/test_debug_context_multi_suite.py`（23）+
`tests/unit/test_failure_evidence_states.py`（17）+ `tests/integration/test_failure_evidence_split.py`（12）+
`tests/integration/test_failure_evidence_concurrency.py`（3）= **55 passed / 522.24s**，
覆盖真实 Verilator 链路、Debug Gate → 上下文 → 渲染 → `debugger.repair()` 全链与并发隔离，
**未发现遗留阻塞问题**。

### 只记录不修复

1. `provided` 只能确认“调试上下文里出现了该证据”，无法还原当时渲染给模型的完整文本。
2. 补算结果目前只有 CLI 消费；未落 Artifact、未进任何报告或 API。
3. ENV-01 仍未处理；工作树全部变更未提交，等待人工验收。

## Stage C 收口补测（WP-A/B/C 之后的验证缺口）

WP-A 改了 `app/workflow/v2/context.py` 与 `nodes.py`，但 v2 工作流级集成批次当时未重跑；本轮补齐，并对当前 HEAD 重新做基线对照。**未执行 Git Commit（HEAD 仍为 `e6e297e`）。**

| 命令 | 本轮 | HEAD 基线（`e6e297e` 只读导出副本） |
|---|---|---|
| 既有 Verilator 集成 4 文件（`test_fifo_simulation` / `test_workflow_verilator` / `test_llm_debug_regression` / `test_coverage_real`） | **3 failed / 22 passed**，765.85s | 失败子集 **3 failed**（同一 nodeid、同一 reason） |
| `tests/unit` 全量 | **3 failed / 3267 passed**，124.29s | 失败子集 **3 failed / 43 passed**（nodeid 与原因逐字一致） |
| 证据链四文件（多 suite 23 + 四态 17 + 真实链路 12 + 并发 3） | **55 passed**，522.24s | — |
| `uvx ruff@0.17.5 check app tests` | All checks passed | — |

结论：多 suite 聚合与六项修补**没有**在 v2 工作流级集成测试中引入任何回归；五类口径——失败文件 5 / 失败用例 6 / 跨批次重复 0 / HEAD 基线失败 6 / **本次新增失败 0**；集成 3 条单列为环境类（`EDA_DOCKER_IMAGE 未配置`）。

基线副本 `scratch/head-baseline-e6e297e/` 与 `scratch/tools/head_e6e297e.tar`（各约 17 MB）保留为证据；其中 `.env` 副本已删除。

## Workspace Phase 2b：只读生产引用审计 + 护栏接线（本轮）

按用户指令回到 Workspace Phase 2，先做只读生产引用审计（Phase 2a，报告 `scratch/tools/phase2a_audit_report.md`），
再按三项裁决推进。**未处理 ENV-01 / B-3 / 前端 Canvas**（三条边界遵守）。**未 commit**。

### 一、审计结论（数字口径）

| 项 | 值 | 说明 |
|---|---|---|
| 生产不可达岛 | **51 模块 / 10,907 行** | v2 曾报 75/12,045，差异全部来自修掉的两个方法学缺陷（包 `__init__` 未传导、CLI/console_scripts 未入 root） |
| 必须排除 | **1,920 行** | X1 Golden 参考模型 620 + X2 cocotb 夹具 1,300（容器内加载，静态图看不见） |
| 死码候选 | **8,987 行 / 29 模块** | A 级 4,727（证据充分）+ B 级 4,260（需产品裁决），另 B' 类 475 行（非岛但零调用点） |
| 真实清理成本 | + **12 测试文件 / 4,814 行 / 287 test 函数** | 不止删生产码 |
| Lease 命名 | 目标 3 概念 vs 实际 **6 套并存** | `WorkerRegistration` 全仓 0 命中；`file_lease` 实为互斥锁，误名最严重 |

### 二、护栏接线（用户裁决“本轮就接线”）

接线前先做了代际判定，避免把废弃护栏插回活链：

- `prompt_guard`（防注入，5 处活）、`patches.check_target_allowed`（红线 4，v1 `patches.py:985` + v2 `forbidden_targets()`）、`llm_transport.redact`（**仅入向**，5 处全在响应侧）——职责各不相同，**不存在两代重叠**。
- `assert_no_secrets`：**确为真缺口**。`prompt_guard.py` 全文无任何密钥规则；`generate()` 对出向 prompt 零内容检查 → 凭据此前会原样外发。**已接线**。
- `import_guard`：**设计上死，不是漏接**。其前提是“要落盘成测试文件的 Python 源码”，而 LLM 只产出 SystemVerilog（`extract_systemverilog` 强制单 `systemverilog` 围栏），且写 Python 会被两道活闸拦下 → **无落盘点可接**。
  **（更正）** 本行原写“不接线不删除，登记为能力待上项”。用户随后裁决“不赞成长期保留两个没有实际生产职责的抽象”，
  四项删除前核查通过后**已删除**，见下文《Workspace Phase 2b（续）》§一。
- `LLMInputView`：与 `build_rtl_prompt` / `build_debug_prompt` 同职责，改用它会改变 prompt 字节、打断 record/replay 指纹 → **不接线**。
  **（更正）** 同上，**已删除**；其入向职责（凭据门禁）迁至 `prompt_guard.py`，有效断言已迁移，不随文件一起消失。

变更（3 个产品文件 + 1 个测试文件）：

| 文件 | 变更 |
|---|---|
| `app/errors.py` | 新增 `SecretLeakError(ChipDesignError)`，`code=SECRET_LEAK_DETECTED`、`http_status=422` |
| `app/agent/prompt_guard.py` | 迁入 `assert_no_secrets` + `_SECRET_PATTERNS`（入向防注入与出向凭据门禁同模块、两个方向） |
| `app/agent/prompts/__init__.py` | `RenderedPrompt.__post_init__` 调 `assert_no_secrets(text, where="提示词")` |
| `tests/unit/test_prompt_secret_gate.py` | 新增（44 例，含 31 例参数化真实语料防回归；替代已删除的 `test_input_view.py`） |

> 本表为接线当时的记录：`app/agent/input_view.py` 与 `tests/unit/test_input_view.py` 已在后续轮次删除，
> `InputViewError` 纯别名一并取消（直接抛 `SecretLeakError`）。

为何是 `RenderedPrompt`：全仓 8 个构造点（`prompts/__init__.py` 3 + `v2/prompts.py` 5，后者从前者 import 该类），**一处覆盖八处**。
且它不是多重保险：规格正文（`title`/`statement`/`condition`）经 `render_spec_for_rtl` 作为**可信内容**渲染在数据区之外，
不经 `guard_untrusted` 转义 → 只有收口层能拦住。**只拒不改写**（静默脱敏会改变 prompt 字节）。

### 三、误报实测（接线的决策依据，非推断）

| 语料 | 规模 | 命中 |
|---|---|---|
| `examples/**/*.sv` / `examples/**/*.py` / `bench/**` / `app/models/**` | 137 / 75 / 61 / 26 | **0 / 0 / 0 / 0** |
| 重建的生产 prompt（31 spec × 真实 .sv × strict/soft） | 305 | **0** |
| 历史录制 `out/records*/` 的 `response`（会回灌进 debug prompt） | 429 | **0** |
| `docs/*.md` | 38 | 2（均为文档在描述这些模式本身，不入 prompt） |

结构事实：录制只存 `prompt_sha256`、**不存 prompt 正文**（`recording.py:54`），所以历史 prompt 只能靠重建验证。

### 四、测试

| 命令 | 结果 | HEAD 基线对照 |
|---|---|---|
| `uv tool run --offline ruff check app tests` | All checks passed | — |
| `pytest tests/unit/test_prompt_secret_gate.py` | **44 passed** | — |
| `pytest tests/unit` 全量 | **3 failed / 3302 passed**，146s | 同 3 条在 `git archive HEAD` 副本中逐字复现 → **既有失败** |
| `pytest tests/integration` 全量 | **3 failed / 93 passed / 313 deselected**，1356s | 同为 `ISOLATION_UNAVAILABLE`（`EDA_DOCKER_IMAGE` 未配置） |
| `scripts/p55_gate.py --record-dir out/records-p55-live` | 10×UNKNOWN，20×`LLM_UNAVAILABLE` | 基线副本同样报 `录制中没有这次调用的响应` → **既有，非本次引入** |

本轮新发现三个**既有失败**（其中第 1 条后经用户裁决修复，第 2、3 条分别登记为独立技术债务，见续节）：

1. `test_db_profiles.py::test_unified_schema_methods_reject_test_without_explicit_opt_in` —— `platform_db.py:1114`
   **（定性更正）** 本行原写“`ensure_unified_schema()` 无条件调用 `ensure_schema()`，‘未显式授权’守卫失效，安全相关”。
   复核证据推翻了这一定性：`ensure_schema()` 是**只读校验**（不做初始化、缺表一律拒绝启动），
   而门禁是提交 `b21c4c8 fix(arch): decouple IDE data management from execution image gate` **刻意移除**的，
   提交说明逐条写明“目标库限制保留在 `apply_unified_schema` / `require_unified_scratch_configuration`”并附 IDE 端点实测 200。
   → 实际缺陷是 ①测试陈旧（早于该提交、未同步） ②`allow_test` 是“传了像在授权、实际什么都不放松”的死旋钮。
   已按此修复，详见续节 §三。
2. `test_legacy_history_api_v3.py::test_v3_app_factory_registers_native_history_without_old_runner` —— `create_v3_app`
   现要求 `ConditionalObjectStore`，测试仍传本地 `ArtifactStore`（契约漂移）。
3. `test_serve_web.py::test_assets_are_served_with_immutable_cache_when_directory_exists` —— `/assets/*` 无 `cache-control` 头。

### 五、已知副作用（必须记账）

`app/errors.py` 在**全部 6 个登记 design 的依赖闭包内**（`cocotb_runner.py:23` 导入 `app.errors`），
本次新增异常类导致 `verification_digest` 漂移（实测逐 design 对比工作树 vs HEAD 纯净副本，6/6 变化，文件数不变）：

| design | 工作树 | HEAD 基线 |
|---|---|---|
| fifo | `95b5cb06…` | `2895d4a2…` |
| async_fifo | `1eece08b…` | `d2774285…` |
| apb | `0ba5bab2…` | `75ca309a…` |
| uart | `9f771c85…` | `3c5ad195…` |
| spi | `bb4bc353…` | `8be7321a…` |
| axi_lite | `6724a5d5…` | `7b371b2c…` |

后果：历史 `DependencyManifest` 过 `verify_dependencies()` 时报
`ConfigurationError("验证依赖已变化，禁止继续 Debug 或提升基线")`（`dependencies.py:379-380`），
即**旧 Run 不能再续跑 Debug / 不能再作为基线提升**，需重新起 run；v3 回归 diff 把历史 Run 判为
`REASON_VERIFICATION_CHANGED` 而不是崩溃。已归档的报告与 Artifact 不受影响（append-only，不篡改历史证据）。

选型说明：可以把 `SecretLeakError` 改声明在 `input_view.py`（该文件**不在**闭包内）从而零漂移，
但这等于绕开一个故意保守的不变量（闭包故意高估），并会让统一异常注册离开 `app/errors.py`；
而“改动闭包内文件 → 必须重新基线”在 PROGRESS.md 已有“已知、已受理”先例口径（见 Stage B 依赖闭包一节）。
所以选择接受漂移并在此记账。

### 六、沙箱治理方案（回答用户两问，本轮未实施）

用户裁决：`execution_infra_store` 与 `app/k8s/*` **都是为沙箱管理写的，不删**。但 Phase 2 审计结论第 3 条是
“**暂不引入一等 Sandbox 实体**”，而 `SandboxInstance` 正是一等实体 → 必须走不依赖它的路。

三条已核实的低成本事实：

1. **接缝已存在**：`sandbox/runtime_adapter.py:225 DockerRuntimeAdapter(controller)` 就是包装现役
   `HostSandboxController` 的适配器；`k8s/runtime_adapter.py:26 K8sRuntimeAdapter` 是其兄弟实现（`runtime_type="kubernetes"`），
   两者同守一个 `RuntimeAdapter` Protocol（11 方法），且 `tests/unit/test_runtime_adapter.py`、`test_k8s_control.py` 已在测。
2. **k8s 链干净**：`app/k8s/*.py` 只 import `app.k8s` / `app.observability.logging` / `app.sandbox.runtime_adapter`，
   **不 import** `sandbox.instance` / `lifecycle` / `leases`；把 K1 簇拖进来的只有 `tools/eda/managed_provider.py:16-18`。
3. **infra 目录读侧“看似已活”、写侧缺持久化**：`api/v3/implementation.py` 提供 environments 只读端点，
   数据源写的是 `sandbox/environment.py:485 _registry` 内存单例（`create_builtin_environments()` 硬编码）；
   而 `persistence/execution_infra_store.py:38 EnvironmentStore` 恰是它的 MySQL 镜像，只差没人 import。
   **（实测更正）** “读侧已活”不成立：全仓**没有任何生产代码调用** `register_builtin_environments()`
   （只有 `tests/` 调），所以 `_registry` 在生产进程里是空的 → 两个端点**恒返空列表 / 恒 404**。

因此 `execution_infra_store` **必须拆开判**，不应整块保留或整块删：

| 组件 | 依赖 | 与结论 3 | 处置 |
|---|---|---|---|
| `EnvironmentStore` + `_environments` 表 | 仅 `ExecutionEnvironment`（现役） | 相容 | **接线**（2b-1） |
| `InstanceStore` + `_instances` 表 | `SandboxInstance` | 冲突 | NOT WIRED，代码与表均保留 |
| `MySQLSandboxLeaseStore` + `_leases` 表 | `SandboxLease` | 冲突，且与 attempt fencing / `scheduling/leases.py` 语义重叠 | NOT WIRED；并发额度由 `scheduling.ResourceLeaseStore` 承担 |

分阶段：2b-1 `EnvironmentStore` 接进 environments 读侧（零新表零 DDL；**实际接在端点读取收口，
而非 `get_environment_registry()`**，理由见续节 §四）→
2b-2 `RuntimeAdapter` 作为唯一运行时抽象并合并两套重复模型（`ContainerSpec`/`RuntimeContainerSpec`、`MountSpec`/`RuntimeMountSpec`）→
2b-3 `K8sRuntimeAdapter` 挂注册表（`app/k8s` 由岛转活）→ 2b-4 Lease 三词汇改名。

### 七、本轮没做的事

- 未删除任何死码（A/B/B' 级均待逐项授权）。（**后续**：护栏两个模块经用户裁决已删，见续节。）
- 未改 Schema、未跑 migration、未清孤儿表（会违反“本阶段不改变数据库业务语义”）。
- 未启动 `Execution_Provider_Interface` 计划。
- 未修上述 3 个既有失败。（**后续**：第 1 条已修，第 2、3 条按裁决登记为独立技术债务。）
- **未 commit**；审计与探测产物均在 `scratch/tools/`。

## Workspace Phase 2b（续）：护栏删除、守卫定性更正、EnvironmentStore 接线

按四项裁决推进（2026-12-11）。**未动 ENV-01 / B-3 / 前端 Canvas**；**未 commit**（HEAD 仍为 `fbaffea`）。

裁决边界原文要点：① “不赞成长期保留两个没有实际生产职责的抽象”，但“删除前必须检查”四项、
“测试不能简单地跟随生产代码一起删除，有效断言应迁移到现役实现的测试中”；② “我支持修复
`ensure_unified_schema()` 的授权守卫失效”；③ ConditionalObjectStore 与 `/assets` 两条
“本轮登记为独立技术债务，不要顺手扩大修改范围”；④ 下一步做 2b-1 `EnvironmentStore` 接线。

### 一、删除前四项核查（逐条实证，非推断）

| 检查项 | 结果 | 取证方式 |
|---|---|---|
| 是否存在动态导入 | **0** | `importlib` / `__import__` / `exec` 与两符号名交集空；无字符串拼模块名 |
| 是否被外部 API 或插件引用 | **0** | `app/api/**` 无命中；`pyproject.toml` 无 entry_points/console_scripts 指向。`app/api/v3/schemas.py:956 def _check_source` 是 pydantic 校验器**同名误命中**，已排除 |
| 是否有其他模块依赖其类型定义 | **仅门面** | 只有 `app/agent/__init__.py` re-export |
| 门面本身有无消费者 | **0** | `from app.agent import <这些符号>` 全仓零命中 |
| 测试是否含现役 builder 的独立契约 | **有，已迁移** | `test_debug_prompt_inputs.py` 已有 canary 级泄露断言；`test_guard_untrusted_clips_oversized_content` 已覆盖截断；`call_fingerprint` 稳定性在 `test_recording.py` |

脚本与输出：`scratch/tools/probe_del_guard.sh` / `.out`、`verify_guard_removal.sh` / `.out`。

### 二、删除与断言迁移

删除 4 个文件（HEAD 行数口径）：产品 `app/agent/import_guard.py` 160 + `app/agent/input_view.py` 140 = **300 行**；
测试 `tests/unit/test_import_guard.py` 89 + `tests/unit/test_input_view.py`（删除时含上轮新增共 148 行）= **237 行**。
新建 `tests/unit/test_prompt_secret_gate.py`（**44 例**）。

| 旧断言（随文件消失） | 去向 |
|---|---|
| State 字段不得泄进外发文本 | **迁移并加强** → `test_rtl_prompt_carries_no_state_bookkeeping` / `test_debug_prompt_carries_no_state_bookkeeping`（断在真产物 `RenderedPrompt.text` 上） |
| 需求/角落用例必须全量渲染 | **迁移** → `test_every_requirement_and_corner_case_reaches_the_model` |
| 凭据门禁是项目异常且 code 稳定 | **迁移** → `test_prompt_gate_is_a_project_error_with_stable_code`（`SECRET_LEAK_DETECTED` / 422） |
| 超长内容截断 | **不重复** → 既有 `test_guard_untrusted_clips_oversized_content` 更强 |
| 指纹稳定性 | **不重复** → 既有 `tests/unit/test_recording.py` |
| 31 份真实 spec 不得误报 | **保留并参数化** → `test_gate_does_not_break_real_prompt_corpus` |
| `import_guard` 的 9 个函数 / 13 例（含参数化）AST 白名单用例 | **随类消失**（测的是死码本身，作假迁移等于伪造覆盖），`test_import_guard.py` 直接删除 |

同时：`assert_no_secrets` 从 `input_view.py` 搬入 `prompt_guard.py`（入向/出向同一模块、两个方向）；
取消 `InputViewError` 纯别名（与 `SecretLeakError` 同 code），直接抛 `SecretLeakError`。
文档同步 `docs/security.md` 6 处：不宣称已消失的防护，并新增 §6.5「出向凭据门禁」全证据链与断言迁移表。

### 三、`ensure_unified_schema()`：我的定性被证据推翻（自我更正）

上一轮我把它写成“安全守卫失效、建议优先处理”，用户据此授权修复。复核后**该定性不成立**：

- `ensure_schema()` 是**只读校验**（缺表一律拒绝启动、拒绝自动升级），不执行 DDL，拿库名门禁卡它无意义；
- 门禁由 `b21c4c8 fix(arch): decouple IDE data management from execution image gate`（2026-12-10）**刻意移除**，
  提交说明写明“目标库限制保留在 `apply_unified_schema` / `require_unified_scratch_configuration`”并附 IDE 端点实测 200；
- 失败测试在 `d3bfa56` 引入，早于该提交且未同步 → **陈旧测试**；按原裁决“恢复守卫”等于回退架构决策、重新引入 404。

真正缺陷两个，都已修（第 3 项是修复过程中自己引入的）：

1. **死授权旋钮**：`ensure_unified_schema(allow_test=False)` 形参存在但实现从不读，而 `migrate.py:248` 真在传
   `allow_test=True` —— 传了像在授权、实际什么卡都没放。已删形参 + docstring 写明“本方法不执行任何 DDL，
   需要授权请调 `apply_unified_schema(allow_test=…)`”。全仓其余 11 个调用点本来就无参调用，契约一致。
2. **陈旧测试**：拆成两条，各锁一半契约 —— `test_unified_schema_apply_rejects_test_without_explicit_opt_in`（写侧授权仍必拒）
   与 `test_unified_schema_readonly_verify_is_decoupled_from_execution_gate`（只读复核不受执行侧门禁约束，
   且 monkeypatch 把 `apply_migrations` 设成 `pytest.fail` 以钉住“绝不执行 DDL”）。
3. **本轮自引入、已修**：删旋钮后 `test_unified_backup.py::test_unified_schema_apply_uses_explicit_test_opt_in` 变红
   （它的假库桩仍声明 `allow_test`）。已把桩改为无参 `ensure_unified_schema`（再传就 `TypeError`），断言改成
   `[("apply", True), ("ensure", None)]` —— 这条现在反过来钉住了“ensure 没有授权开关”。

> 若你认为只读复核也应该受库名门禁约束，那是推翻 `b21c4c8`，请明确指示，我按裁决执行并重跑 IDE 端点实测。

### 四、2b-1 `EnvironmentStore` 接线（零新表零 DDL）

已核实前提（全部实测，非阅读推断）：

- `exec_infra_01_environments` 同时在 `platform_db.PLATFORM_MIGRATIONS`（34 条，即 `ensure_unified_schema()` 实际校验的那集）
  与 `unified_schema.UNIFIED_MIGRATIONS`（26 条）里，`EXECUTION_INFRA_MIGRATIONS` 就是 3 条 → **表已存在**，接线不需 DDL；
- 表 14 列与 `ExecutionEnvironment` 14 字段一一对应，`pinned_reference` 是 `@property` 派生 → MySQL 回读无损；
- **接线前的真实缺口**：全仓无一个生产代码调用 `register_builtin_environments()`（只有 `tests/` 调），
  所以 `implementation.py` 两个只读端点在生产进程里**恒返空列表 / 恒 404**；而 `execution_infra_store` **全仓零 import、零测试**。
  即上一节“读侧已活”的说法不成立，已在前节 §六 第 3 条就地更正。

为什么不按原计划“接进 `get_environment_registry()`”：该函数返回内存类型 `EnvironmentRegistry`，
它的消费者 `sandbox/lifecycle.py:92`、`sandbox/orchestrator.py:257`、`tools/eda/managed_provider.py:69` 全在你划定
不动的 K1/K3 簇里；把单例改成 MySQL 后端会同时改变执行侧语义，并引入“启动期注册全局单例”的隐式副作用。
因此接在**端点读取收口**，保持零全局状态修改，并把未修的执行侧缺口登记为 TD-03。

实现（3 个文件）：

| 文件 | 变更 |
|---|---|
| `app/persistence/execution_infra_store.py` | `EnvironmentStore.__init__` 由 `ensure_schema()` → `ensure_unified_schema()`（对齐 `workflow_store.py:181` / `execution_store.py:276` 等现役 unified store 约定）；新增 `resolve_environments()` / `resolve_environment()` / `_storage_gate()` / `EnvironmentSource` |
| `app/api/v3/implementation.py` | 新增 `load_environments()` / `load_environment()` 收口，两个 GET 端点改走它并透出 `source`；存储/配置故障按本文件既有约定返 **503** |
| `tests/unit/test_execution_infra_store.py` | 新增 20 例（该模块此前零测试） |

三态来源口径（必须让调用方看得见）：

| `source` | 含义 | 触发条件 |
|---|---|---|
| `mysql` | 平台库事实 | 有上下文且表里有活跃行 |
| `builtin_no_db` | 硬编码示例 | `context is None` |
| `builtin_empty` | 硬编码示例 | 库可读但活跃行为 0（并明确这不是“库里就这些”） |

不得静默降级：驱动层异常一律包成 `StorageBackendError` 抛出，项目内异常原样上抛保留 code；
单条查找时先区分“表里还有别的行”（确实未登记 → `("mysql", None)` → 404）与“整表为空”（才允许兜底）。

两个行为变化（权衡后保留，不是无代价）：

- **存储未就绪时该端点从 200（空列表）变为 503**。取舍：宁可让调用方报错，也不要拿空列表冒充“注册表就是空的”。
  但必须说明：**前端看不到这个 503**——`ImplementationCanvasPage.tsx:230` 先 `if (!res.ok) throw`，
  再在 `:239` 的 `.catch(() => {})` 里把它吞掉，环境区块因 `environments.length > 0` 不成立而直接隐藏。
  按“前端 Canvas 先不动”的指示本轮不改它，已在 §六 TD-05 记下：来源与故障在 UI 上仍不可见。
- **每次请求构造一个 `EnvironmentStore`**（而非按 `app.py` 那样在装配期建好）：`ensure_schema()` 的
  `_schema_ready` 缓存在**共享的 `PlatformDatabase` 实例**上，所以每请求只多一趟 `verify_migrations`（2 条查询）；
  好处是“迁移后来补上了”无需重启就能恢复，坏处是这点开销 —— 对一个页面加载只调一次的只读端点可接受。

### 五、测试与归因

| 命令 | 结果 | 口径 |
|---|---|---|
| `uv tool run --offline ruff check app tests` | All checks passed | — |
| `pytest tests/unit/test_prompt_secret_gate.py tests/unit/test_prompt_guard.py tests/unit/test_debug_prompt_inputs.py` | **64 passed** | 护栏删除 + 迁移后提示词链全绿 |
| `pytest tests/unit/test_db_profiles.py tests/unit/test_unified_backup.py` | **46 passed** | 守卫更正后（26 + 20） |
| `pytest tests/unit/test_execution_infra_store.py` | **20 passed** | 新增 |
| `bash scratch/tools/attr_probe.sh apply \|\| run \|\| restore` | 回退两处接线 → **5 failed / 15 passed**；还原后 **20 passed**，`md5sum` 两侧逐字相同 | 证明新测试不是恒等通过 |
| `pytest tests/unit` 全量 | **2 failed / 3309 passed**，131.56s | 与上一状态（3 failed / 3288 passed，共 3291 例）对比：新增 20 例全部通过，1 条失败回收（`test_unified_backup`），剩下 2 条即 TD-01 / TD-02 |
| `verification_digest` 工作树 vs HEAD 副本 | 6/6 与§五记录值逐字相同，闭包内仍只有 `app/errors.py` | **删除与 2b-1 零额外漂移**（`app/persistence/*`、`app/api/*` 不在闭包内） |
| `pytest tests/integration` 全量 | （待回收） | — |

### 六、技术债务登记（本轮不改码，按裁决隔离）

| ID | 现象 / 真实报错 | 为何本轮不修 | 解除条件 |
|---|---|---|---|
| **TD-01** `ConditionalObjectStore` 契约漂移 | `test_legacy_history_api_v3.py::test_v3_app_factory_registers_native_history_without_old_runner` → `app.errors.ConfigurationError: [CONFIGURATION_ERROR] 统一证据需要支持原子条件创建的远程对象存储`（`app/storage/unified_artifacts.py:141`） | 存储契约演进未跟进测试/装配；修法要么是改测试装配，要么给本地存储实现条件创建原语（后者是产品决策，不是测试修复） | 先裁“本地对象存储要不要支持原子条件创建”，再选装配层或实现层修复，并重跑历史 API 全链 |
| **TD-02** `/assets/*` 无 `cache-control` | `test_serve_web.py:223` → `AssertionError: assert 'immutable' in ''`（叠加 `web/dist` 静态产物缺失） | 你明确指定“会涉及静态资源服务路径，不应混进数据库授权守卫修复” | 单开一轮处理静态服务路径与指纹化资源命名，同时补 `web/dist` 缺失时的可诊断错误 |
| **TD-03** 执行侧仍读空的内存注册表（本轮新发现） | `sandbox/lifecycle.py:92`、`sandbox/orchestrator.py:257`、`tools/eda/managed_provider.py:69` 三处 `get_environment_registry()` 在生产进程里恒为空（无人调 `register_builtin_environments()`）→ 环境选择拿不到候选 | API 读侧已修；执行侧属你划定不动的 K1/K3 簇，且需要产“启动期注册”还是“改成库读”的产品判定 | 并入 2b-2（`RuntimeAdapter` 作为唯一运行时抽象）一并裁决；修时需同时覆盖三条调用点 |
| **TD-04** `InstanceStore` / `MySQLSandboxLeaseStore` 仍调 `ensure_schema()` | `execution_infra_store.py:275 / 418` 与 unified store 约定不一致（表同在统一迁移集） | 两个 store 处于 NOT WIRED 且依赖一等 `SandboxInstance`，与 Phase 2 结论冲突；本轮只按裁决动 Environment | 2b-4（Lease 三词汇改名）一并处理，届时一并验证有无真实读写者 |
| **TD-05** environments 端点的 `source` 与故障在 UI 上不可见（本轮新增） | `ImplementationCanvasPage.tsx:229-239`：`fetch` 异常被 `.catch(() => {})` 吞掉，环境区块靠 `environments.length > 0` 条件渲染 → 503 与“没有环境”长得一模一样；新增的 `source` 字段也未展示 | 你明确划定“前端 Canvas 先不动，双 Canvas 产品意图未裁决前不得因零引用而动组件” | Canvas 产品意图裁决后一并接：展示 `source`（至少区分“库事实”与“内置示例”），并把只读失败从静默吞掉改为可见降级提示 |

### 七、本轮没做的事

- 未动 ENV-01 / B-3 / 前端 Canvas 组件（三条边界遵守；`ImplementationCanvasPage.tsx` 仅阅读取证，未改）。
- 未改 Schema、未跑 migration、未清孤儿表（零 DDL 成立）。
- 未启动 `Execution_Provider_Interface` 计划，未碰 `managed_provider.py` → `execution_provider.py` 的 K1/K3 簇。
- TD-01 / TD-02 只登记不改码；`InstanceStore` / `LeaseStore` 只登记（TD-04），前端可见性只登记（TD-05），未顺手改。
- **未 commit**；工作树现为 17 项变更（13 改 + 4 删）加 2 个新增测试文件，均为本轮与前一轮护栏工作。

## Workspace Phase 2c：集成证据回收 + TD-01 / TD-02 解除（2026-12-12）

按"全自主抉择后续任务"推进：先回收上一轮标为"待回收"的 `tests/integration` 全量证据，再解除两条已登记技术债务（TD-01 / TD-02）。**未 commit**（HEAD 仍为 `fbaffea`）；未动 TD-03 / TD-04 / TD-05、K1/K3 簇与前端 Canvas。

### 一、上一轮欠的集成证据（已回收）

上一轮把 `pytest tests/integration` 标为"待回收"，原因是后台 nohup 只留下进度点（`scratch/tools/it_after_2b1.log`）、没有汇总行。本轮前台重跑两次，取到完整汇总：

| 命令 | 结果 | 口径 |
|---|---|---|
| `python -m pytest tests/integration -q -p no:cacheprovider`（不设 `EDA_DOCKER_IMAGE`） | **3 failed / 93 passed / 313 deselected**，1386.52s | 3 条失败全部是 `ISOLATION_UNAVAILABLE`（`EDA_DOCKER_IMAGE 未配置：没有可信的沙箱镜像，不得假装已隔离`），与审计报告 §13.5 记录的既有环境阻塞逐条一致 |
| 同命令 + `EDA_DOCKER_IMAGE=cda-eda:6.9` | **96 passed / 0 failed / 313 deselected**，1557.23s | 镜像实测存在（`sha256:7de33034f3e0…`，2.0 GB），3 条隔离用例真实起受管容器通过 |

口径：这 3 条不是代码缺陷，而是 fail-closed 的设计行为（没有可信镜像就拒绝降级）。提供镜像后同一批用例真实通过，因此本轮不把它们继续记为"已知失败"。`storage_docker` / `mutation_real` / `docker_stress` 三组仍按 `tests/conftest.py` 的默认门禁不收集（313 deselected）。

### 二、TD-02：`/assets/*` 缺 immutable 缓存头（已解除）

根因（实测，非推断）：`starlette==1.10.0` 的 `StaticFiles.__init__` 签名只有 `directory / packages / html / check_dir / follow_symlink`——**`headers` 参数已被移除**（探测脚本 `scratch/tools/probe_static_headers.py`）。旧实现 `StaticFiles(directory=assets, headers={...})` 必然抛 `TypeError`，被 `except TypeError` 捕获后静默退回"无缓存头"的挂载；`b25900b` 引入的 fallback 正是把"功能缺失"变成了静默降级。

修法（`scripts/serve_web.py`）：

- 新增 `_ImmutableAssetFiles(StaticFiles)`，覆盖 `get_response`：只给 **200 / 206 / 304** 加 `cache-control: public, max-age=31536000, immutable`；404 / 405 不加，避免把一次"文件不存在"缓存一年。
- 删除 `try/except TypeError` 静默降级；Starlette 版本差异由子类吸收，不再靠"构造参数不被支持就当没这回事"。

测试（`tests/unit/test_serve_web.py` 由 12 例增至 15 例，新增三条）：

| 新增用例 | 钉住的契约 |
|---|---|
| `test_nested_asset_also_gets_immutable_cache` | 子目录里的指纹文件同样长缓存（Vite 按 chunk 拆嵌套目录） |
| `test_missing_asset_is_not_cached_as_immutable` | 404 响应不得带 immutable |
| `test_asset_cache_header_is_not_silently_dropped_by_starlette` | 头必须**真的出现在响应里**，而不是"挂载没报错" |

`pytest tests/unit/test_serve_web.py tests/unit/test_v2_retirement_phase2.py` = **19 passed**。

### 三、TD-01：`ConditionalObjectStore` 契约漂移（已解除，选测试装配层）

裁定依据（全部来自既有契约，不需要新决策）：

- `app/api/v3/app.py:252-258` 写明"企业 v3 运行服务要求 `CDA_STORAGE_BACKEND=minio+mysql`；local 仅用于显式注入依赖的单元测试"；
- 生产后端实现了原子条件创建（`app/storage/minio_backend.py:214`，`If-None-Match: *` 单次 PUT，显式拒绝降级到无条件 PUT）；
- 因此 `UnifiedArtifactBytes` 的 fail-closed 在生产不会误伤，漂移只存在于"单测注入纯本地 `ArtifactStore`"这条路径。

因此选择**测试装配层**修复，而不是给本地存储实现条件创建原语：后者会把"统一证据"能力扩大到纯本地部署，与上述既定契约冲突，属于扩大产品能力面。改动（`tests/unit/test_legacy_history_api_v3.py`）：

- 为该用例注入最小条件创建后端替身 `_ConditionalBucket`（只提供装配所需最小面，docstring 明确"不冒充真实 MinIO"）；
- **新增反向断言** `test_v3_app_factory_refuses_store_without_conditional_create`：不支持条件创建的后端必须让 `create_v3_app` fail-closed（`ConfigurationError`），防止将来有人放宽 `UnifiedArtifactBytes`。

`pytest tests/unit/test_legacy_history_api_v3.py` = **9 passed**（原 8 + 新增 1）。

### 四、测试、静态检查与漂移复核

| 命令 | 结果 |
|---|---|
| `uv tool run --offline ruff check app tests` | **All checks passed** |
| `uv tool run --offline ruff check scripts/serve_web.py tests/unit/test_serve_web.py tests/unit/test_legacy_history_api_v3.py` | **All checks passed**（`scripts/` 整体另有 14 条既有 E402，不在门禁范围、也非本轮改动文件） |
| `python -m pytest tests/unit -q -p no:cacheprovider` | **3315 passed / 0 failed**，134.19s |
| `python -m pytest tests/integration -q -p no:cacheprovider`（带 `EDA_DOCKER_IMAGE=cda-eda:6.9`） | **96 passed / 0 failed / 313 deselected**，1557.23s |
| `bash scratch/tools/check_digest_drift.sh` | 工作树 6 个 digest 与上一轮 §五 记录**逐字相同**（fifo `95b5cb06…` / async_fifo `1eece08b…` / apb `0ba5bab2…` / uart `9f771c85…` / spi `bb4bc353…` / axi_lite `6724a5d5…`），文件数 74/75/75/78/78/75 不变 → **本轮零额外漂移**（改动全在 `scripts/` 与 `tests/`） |

计数闭合：上一轮 `tests/unit` 为 **2 failed / 3309 passed**；本轮回收 TD-01 / TD-02 两条失败并新增 4 条用例（3 + 1），`3309 + 2 + 4 = 3315`，无其他变化。

归因证据：两条修复前的真实失败断言都留在 `scratch/tools/unit_after_2b1.log`（`assert 'immutable' in ''` 与 `ConfigurationError: 统一证据需要支持原子条件创建的远程对象存储`），同一环境、同一用例修复后通过。

### 五、技术债务状态

| ID | 状态 |
|---|---|
| **TD-01** | **已解除**：测试装配层修复 + fail-closed 反向断言 |
| **TD-02** | **已解除**：Starlette 1.x 无 `headers` 构造参数 → 子类显式下发，不再静默降级 |
| TD-03 / TD-04 / TD-05 | 未动，仍按上一轮登记的解除条件 |

> 编号提醒：本节的 TD-01 / TD-02 指《Workspace Phase 2b（续）》§六 的登记项，与 `docs/tech-debt.md` 里同名的回归证据条目无关。

### 六、本轮没做的事

- **未 commit**（提交仍需明确授权）；HEAD 仍为 `fbaffea`，工作树在上一轮 17 项变更之上新增本轮 3 个文件改动。
- 未动 TD-03 / TD-04 / TD-05、未动 K1/K3 簇、未动前端 Canvas、未改 Schema、未跑 migration、未清孤儿表。
- 未改任何 RTL / Reference Model / 既有测试断言语义；新增断言只落在 `tests/unit/test_serve_web.py` 与 `tests/unit/test_legacy_history_api_v3.py`。
- 未清理 scratch；本轮取证产物：`scratch/tools/it_recover.log`、`it_iso_retry.log`、`it_full_iso.log`、`unit_after_td.log`、`digest_after_td.out`、`probe_static_headers.py`、`ruff_gate.log`、`ruff_touched.log`。
## Workspace Phase 2d：2b-2 裁决与实施、TD-03 / TD-05 解除（2026-12-12）

按"先裁决，然后推进"的授权：先对 2b-2 范围与 TD-03 终态做裁决（落 `docs/architecture/execution-infrastructure-design.md` §7），再实施可执行部分。**未 commit**（HEAD 仍为 `fbaffea`）；未动 TD-04 与 K1/K3 的接线。

### 一、裁决（先于实现）

| 议题 | 裁决 | 依据 |
|---|---|---|
| TD-03 定性 | **接线前置条件，不是现役缺陷** | 三处 `get_environment_registry()` 调用点全在生产不可达簇（K1/K3）；现役执行路径是 `HostSandboxController` + `ManagedDockerExecutor` + 统一执行镜像 ID，不读该注册表 |
| "启动期注册内置环境" | **否决** | 内置 4 条环境的 `image_digest` 是全零占位：`lifecycle.provision()` 拿 `pinned_reference` 去 `resolve_image(pull=False)` 必然失败；`managed_provider.probe_tool()` 更是**基于声明返回 `status="OK"`、不做任何真实探测**——注册占位环境等于让"工具可用"变成伪造结论（红线 2） |
| TD-03 终态 | **库读 + 真实 digest + 占位 fail-closed** | 环境事实源是 `EnvironmentStore`（MySQL）；执行/探测拿到 `source != mysql` 或占位 digest 必须拒绝；`probe_tool` 不得凭声明冒充实测 |
| 2b-2：合并两套重复模型 | **做** | `MountSpec`/`RuntimeMountSpec`、`ContainerRef`/`RuntimeContainerRef` 字段完全相同，以现役 `app.sandbox.models` 为权威，K2 与既有测试靠别名继续工作 |
| 2b-2：`HostSandboxController` 收敛为唯一 Docker 实现、生产改走 `RuntimeAdapter` | **不做** | 会改变现役执行语义（镜像、fencing、日志预算），且当前没有任何生产业务层消费 `RuntimeAdapter`，收益为零、风险不零；随 K1/K3 真正接线时一并做 |
| K1/K3 接到 MySQL 环境库 | **不做** | 会同时激活一等 `SandboxInstance` 实体，与 Workspace Phase 2 结论 3 冲突 |

### 二、实施（后端）

| 文件 | 变更 |
|---|---|
| `app/sandbox/environment.py` | 新增 `PLACEHOLDER_IMAGE_DIGEST`、`ExecutionEnvironment.is_placeholder`、`require_executable_environment()`（占位或非 ACTIVE 抛 `ConfigurationError`）；`create_builtin_environments()` / `register_builtin_environments()` docstring 写明"占位示例，生产禁止启动期注册" |
| `app/sandbox/lifecycle.py` | `provision()` 选到环境后强制 `require_executable_environment()`，不满足转 `LifecycleError("环境不可执行: …")` |
| `app/sandbox/orchestrator.py` | `_select_environment()` 两条路径（指定 / 按 capability·tool）都过 `_require_executable()` |
| `app/tools/eda/managed_provider.py` | `probe_tool()` 改为**只在可执行（非占位）环境里选**；全部候选都是占位时返回 `NOT_INSTALLED`；保留声明式语义但 `reason` 标注"未在容器内实测" |
| `app/sandbox/runtime_adapter.py` | `RuntimeContainerRef = ContainerRef`、`RuntimeMountSpec = MountSpec`；`DockerRuntimeAdapter` 去掉两套模型互转（create/start/inspect/sample/capture_logs/stop/remove/list_managed 直接透传）；`verify_resources` 形参标注修正为 `RuntimeContainerRef` |

实施过程中实测到的一条既有缺陷（修复前）：`find_by_tool()` 按注册顺序返回，**占位内置环境排在真实环境之前**，`probe_tool` 会选中占位环境并返回 `OK`——`tests/unit/test_sandbox_lifecycle.py::test_probe_known_tool` 原本就是靠这条顺序"碰巧"通过的（全局注册表单例被 `test_environment.py::test_register_builtin` 污染）。

### 三、实施（前端，TD-05）

`web/src/pages/ImplementationCanvasPage.tsx` + `web/src/i18n/I18nContext.tsx` + 新增 `web/src/pages/ImplementationCanvasPage.test.tsx`：

- 环境区块不再"有数据才渲染"：只读失败（含 503）显示 `role="alert"` 的可见降级提示，不再 `.catch(() => {})` 静默吞掉——**503 与"没有环境"不再长得一样**；
- 展示 `source`：库事实显示 Platform database，内置示例显示 Built-in example 并附"占位定义，不是已登记的执行环境"说明；
- 环境卡片里原先遮蔽翻译函数的 `t` 形参改名为 `tool`；
- 新增 4 条前端用例（503 可见错误 / 库事实 / 内置示例带占位说明 / 空清单明确文案）。

### 四、测试与门禁

| 命令 | 结果 |
|---|---|
| `uv tool run --offline ruff check app tests` | **All checks passed** |
| `python -m pytest tests/unit -q` | **3323 passed / 0 failed**，136.09s（上一状态 3315 → 新增 8 例：environment 4 + lifecycle 2 + orchestrator 1 + runtime_adapter 1） |
| `python -m pytest tests/integration -q`（带 `EDA_DOCKER_IMAGE=cda-eda:6.9`） | **96 passed / 0 failed / 313 deselected**，1539.78s（与改动前基线逐项一致，零回归） |
| `bash scratch/tools/check_digest_drift.sh` | 6 个 digest 与上一轮逐字相同（fifo `95b5cb06…` … axi_lite `6724a5d5…`）→ **零额外漂移**（`app/sandbox/*` 不在指纹闭包内） |
| `npm run test`（web） | **82 files / 843 tests passed**，48.85s |
| `npm run build`（web） | **PASS**（821ms，仅既有 chunk 体积警告） |
| `npm run typecheck`（web） | **FAIL（既有）**：23 条错误全部落在 `src/api/ideProjects.test.ts`（9）、`src/api/workspace.test.ts`（13）、`src/components/ErrorBoundary.test.tsx`（1）；`git status -- web` 证明这三个文件本轮一字未改，本轮新增/修改的三个前端文件零错误 |

### 五、技术债务状态

| ID | 状态 |
|---|---|
| **TD-03** | **已解除可执行部分**：占位环境不得进入执行/探测（三条调用点全覆盖）；库读接线仍属 K1/K3 接线范围 |
| **TD-05** | **已解除**：`source` 与只读故障在 UI 上可见 |
| TD-04 | 未动（`InstanceStore` / `MySQLSandboxLeaseStore` 仍调 `ensure_schema()`，归 2b-4） |
| **TD-06（新登记）** | `app/tools/eda/managed_provider.py` 仍写死 `fencing_token=1,  # TODO: 从调度层获取真实 fencing token`：K3 一旦接线会破坏 fencing 语义。本轮不改（改它会让 K3 的 submit 路径 fail-closed，属扩大范围）；解除条件是 K3 接线时从调度层取真实 token |

### 六、本轮没做的事

- **未 commit**（提交仍需明确授权）；HEAD 仍为 `fbaffea`。
- 未做 2b-2 的后半（`HostSandboxController` 收敛 / 生产执行路径改走 `RuntimeAdapter`）、未把 K1/K3 接到 MySQL 环境库——两者按 §7.4 裁决推迟到真正接线时。
- 未修 web `typecheck` 的 23 条既有错误（只登记）。
- 未改任何 RTL / Reference Model；未改 Schema、未跑 migration、未清孤儿表、未动历史数据。
- 取证产物：`scratch/tools/unit_after_2b2.log`、`it_after_2b2.log`、`digest_after_2b2.out`、`ruff_2b2.log`、`web_test.log`、`web_build.log`、`web_typecheck.log`、`probe_eol.py`、`infra_doc_tail.md`、`update_infra_design_doc.py`。

## Workspace Phase 2C：A 级历史实现清理的删除前核查（2026-12-12）

按授权进入 Phase 2C。**本轮删除 0 个文件**：审计 §10 的 A 级 4,727 行在当前工作树下几乎全部不成立。完整逐项证据落在 `docs/architecture/execution-infrastructure-audit.md` §7；本节只记结论与命令。

### 一、命令与结果

| 命令 | 结果 |
|---|---|
| `python -m scratch.tools.audit_phase2_islands_v3` | **48 岛 / 9,747 行**（审计时 51 / 10,907）；减少的 3 岛 / 1,160 行是 2b-1 接线的连带效应 |
| `python -m scratch.tools.probe_a_level` | 19 个目标模块的导入方 / 动态引用 / 文档承诺清单（`scratch/tools/probe_a_level.out`） |
| `git ls-files app/api/v2 app/workflow/v2` | **24 个文件都在 HEAD 中**（见 §三） |

### 二、为什么 A 级几乎全部不成立

| 项 | 行数 | 结论 | 关键证据 |
|---|---|---|---|
| A1 K1 沙箱编排簇 | 1,687 | **不可删** | `instance`/`leases` 已被接线的 A3 拖活（5 root）；`lifecycle`/`orchestrator`/`cleanup`/`orchestrating_executor`（1,013 行）被 B2 `managed_provider` import，删则 B2 ImportError |
| A2 K2（k8s + runtime_adapter） | 1,420 | 不删 | 既有裁决 |
| A3 `execution_infra_store` | 448 | 不删 | 2b-1 已接线 |
| A4 `run_query` + `run_projection` | 801 | 不删 | `docs/decisions.md` P14 明确"保留" |
| A5-a `security.bootstrap` | 147 | 不删 | 运维入口（`CDA_PLATFORM_BOOTSTRAP_ADMINS` 门禁），OIDC 部署初始化只能靠它 |
| A5-b `tools.eda.cli` | 172 | 不删 | 装配现役 EDA 模块（sby/openroad/yosys/schematic/probe） |
| A5-c `tools.eda.waveform` | 28 | 不删 | `docs/plan-extended-phases.md` §11.2 计划交付物 |
| A5-d `api.v2.store` | 24 | 暂不删 | 0 导入方兼容 shim，但所在 v2 包在 HEAD 中实际存在（§三） |

动态导入：全仓唯一 `__import__` 在 `execution_infra_store.py:430-431`（datetime/uuid），与 A 级候选无关。

### 三、顺带查出的记录矛盾（未处置）

`git ls-files` 与 `git log` 显示 `app/api/v2/`（6 文件）与 `app/workflow/v2/`（18 文件）在 HEAD 中被跟踪、工作树无修改、最后修改于 `eab8047 phase-6` / `d3bfa56`；而 PROGRESS/BLOCKERS 记录"阶段 4b 已删除 `app/api/v2` 全部 7 个源文件与 `app/workflow/v2` 16 个源文件"。可达性脚本把 `app/api/*/app.py` 一律当 root，所以 v2 闭包"可达"、不进岛清单——这也是审计只把 `api.v2.store` 列为零导入方的原因。

### 四、需要裁决才能继续的三项

1. **A1 的 1,013 行**：删四个模块必须同时删 B2 `managed_provider`(259)，并回退 Phase 2d 刚实施的 TD-03 硬约束与 `execution-infrastructure-design.md` §7 的裁决对象。
2. **A4 的 801 行**：`docs/decisions.md` P14 的"保留"是否仍有效。
3. **v2 源码去留**（§三）。

### 五、本轮没做的事

- **未删除、未修改任何 `app/`、`tests/`、`scripts/`、`web/` 源文件**；只改了 `docs/architecture/execution-infrastructure-audit.md`（追加 §7）与本文件。
- 未 commit（HEAD 仍为 `fbaffea`）；未改 Schema、未跑 migration、未动历史数据。
- 未处理 B 级（B1–B4）与 B' 类；未处理 C 级保护项。
- 取证产物：`scratch/tools/probe_a_level.py` / `.out`、`scratch/tools/phase2a_islands_v3.md`（重跑）、`scratch/tools/audit_doc_phase2c.md`。

## Workspace Phase 2C 收口与 v2 记录更正（2026-12-12）

### 一、Phase 2C 正式收口

Phase 2C（A 级历史实现清理）**删除 0 个文件**，结论与逐项证据见上一节与 `docs/architecture/execution-infrastructure-audit.md` §7。三项待裁决（A1 的 1,013 行连带 B2、A4 的 801 行与 `docs/decisions.md` P14 的"保留"是否仍有效、v2 源码去留）在裁决前不再推进删除。本阶段未改任何 `app/`、`tests/`、`scripts/`、`web/` 源文件，未 commit。

### 二、v2 记录矛盾：实测结论（短收尾）

| 核查 | 结果 |
|---|---|
| `git log --all --diff-filter=D -- app/api/v2/app.py app/workflow/v2/nodes.py` | 空——没有任何分支删除过这些文件 |
| `git ls-tree -r --name-only HEAD -- app/api/v2 app/workflow/v2` | 24 个文件（`app/api/v2` 6 + `app/workflow/v2` 18） |
| `git status --short -- app/api/v2 app/workflow/v2` | 空——工作树与 HEAD 一致 |

因此 PROGRESS/BLOCKERS 中"阶段 4b 已删除 `app/api/v2` 全部 7 个源文件、`app/workflow/v2` 16 个源文件"（含本文件《历史专题索引》里"`app/workflow/v2/` 执行源码已于阶段 4b 删除，仅留 `dependencies.py`"）**与仓库历史不符**。`BLOCKERS.md` 已追加同名更正注记。成因未定，本轮不做推断，也不据此扩大清理范围。

### 三、下一项功能开发：P6 前端接线（起点）

P6（服务端只读侧）已交付 10 个 GET 路由（报告游标分页与服务端过滤、详情、跨代次比较、testcases / formal / synthesis / coverage / mutation、波形索引与窗口），并明确写着"**前端尚未接入本轮新端点**：`web/src/api/` 里没有任何 `/reports` 客户端，`ReportsList` 仍是「仅作用于已加载的 ≤100 条」的本地过滤。服务端能力已就位，接线与实机浏览器验收是下一轮"。

本轮从这一条继续：把已就位的服务端报告端点接进前端（服务端分页/过滤、跨代次比较、结构化子资源、波形索引与窗口），不新造服务端能力。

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

## P6 服务端驱动续页与实机验收：All Runs / 持久通知 / 报告子资源（2026-12-13）

接续《P6 前端接线：报告索引改由服务端驱动》里明写的两条边界——"子资源 UI 未接"与"未做实机浏览器验收"。
本轮把剩下的两个跨 Run 读取面改成服务端驱动、补上报告子资源 UI，并在真实隔离实例（MySQL + MinIO + 受管容器）
上完成服务端 HTTP 取证与真实浏览器走查。**全程未 commit**（HEAD 仍为 `fbaffea`）。

### 一、All Runs 索引：服务端过滤 + 签名游标翻页（P6-b）

| 文件 | 真实改动 |
|---|---|
| `app/workflow/unified/runs.py`（+78 行） | 新增 `LogicalRunStore.page()`：以 `(created_at, run_id)` 二元组为键的数据库内键集分页，下一页取"严格早于该二元组"；总数来自同过滤条件的 `COUNT(*)`，与页内条数无关 |
| `app/api/v3/unified_runs.py`（+90 行） | `GET …/runs` 的响应由裸数组改为分页信封 `RunPageView`（`items / next_cursor / has_more / count / total / filters / complete`），过滤参数补齐 `design_id` / `states` / `workflow_id` / `q` / `order` / `limit` / `cursor` |
| `web/src/api/workspace.ts`（+331 行） | Run 索引、通知流与报告子资源的类型与请求方法全部按服务端契约拼装（多值 `states`、`cursor` 只透传不解读） |
| `web/src/components/design/DesignRunsPanel.tsx`（+15）、`web/src/pages/DesignRunsPage.tsx`（+68/−… ）、`web/src/pages/WorkspaceFlow.tsx`（+45） | 设计级 Runs 与 All Runs 一律由服务端收窄；删掉旧的"只覆盖最近 100 条"本地过滤说明——`grep` 复核 `web/src` 已无 `not a complete historical index` / `apply only to loaded` |
| `tests/unit/test_unified_run_query_v3.py`（新增 163 行） | 覆盖信封字段、键集不重不漏、过滤条件变化后旧游标失效、未配置游标密钥时 `complete=false` 的降级口径 |

游标没有另起一套：仍用 `app/api/v3/ide_contract.py` 里既有的 `CursorCodec`（HMAC-SHA256，payload 里绑定
`scope_key` + 过滤条件快照 + 主体），**未配置 `CDA_IDE_CURSOR_KEY` 时不发游标、只报 `complete=false`**，
不退化成明文游标，也不允许前端本地切片冒充翻页。

### 二、跨 Run 持久通知（P6-c）

| 文件 | 真实改动 |
|---|---|
| `app/events/store.py`（+136 行） | `EventStore.feed()`：`(created_at, event_id)` 倒序键集读，探多一行才发游标；`NOTIFICATION_KINDS` 白名单（8 种）与 `MAX_FEED_LIMIT=100`、`EVENT_RETENTION_DAYS=7` 一并暴露给读侧 |
| `app/api/v3/unified_notifications.py`（新增 160 行） | `GET …/notifications` 只读列表端点：默认只给通知级种类，显式 `kinds` / `run_id` 可收窄；响应带 `retention_days` 与 `available_kinds`，payload 做脱敏投影 |
| `app/api/v3/app.py`（+8 行） | 注册该路由 |
| `web/src/components/activity/NotificationFeed.tsx`（新增 105 行） | All Runs 页的 "Workspace activity" 与 Run 详情页 "Persistent notifications" 共用它：显示 `X of Y recorded events`、`Load older events`、kinds 下拉、保留期话术 |
| `web/src/components/reports/RunActivity.tsx`（+9）、`web/src/pages/WorkspaceFlow.tsx` | 挂到 Runs 页与 Run 详情页 |
| `tests/unit/test_unified_notifications.py`（新增 272 行） | 匿名拒绝、种类白名单、游标翻页不重不漏、`run_id` / `kinds` 过滤、脱敏 |

通知**没有建第二份账**：读侧直接查状态机变更同事务写入的 `platform_run_events`，SSE 与持久列表是同一批行的两个视图。

### 三、报告子资源 UI 与前端资产（P6-d）

- `web/src/components/reports/ServerEvidence.tsx`（新增 304 行）：testcases / coverage / mutation / formal /
  synthesis / waveform 一律走 `SubResourceView{kind, availability, reason, payload}` 三态口径，
  `NOT_PUBLISHED` 与 `NOT_SUPPORTED` 原样显示并带服务端 `reason`，**缺产物时不显示 0、不显示空表、不显示任何推断数字**。
  这推翻了 P6-a 那节"子资源 UI 未接"的边界描述（见下面的更正）。
- `scripts/serve_web.py`（+31）与 `tests/unit/test_serve_web.py`（+51）：指纹化 `/assets` 用 `_ImmutableAssetFiles`
  显式下发 `public, max-age=31536000, immutable`（只给 200/206/304），删掉"构造参数不支持就静默退回无缓存头"的降级。

### 四、实机验收（P6-e）

#### 4.1 环境：真实隔离统一实例

| 项 | 实测值 |
|---|---|
| 启动器 | `scratch/tools/serve_unified_isolated.py --host 127.0.0.1 --port 8101 --suffix 1d68637d0302 --driver scratch.tools.p6e_seed_driver:run --keep-live` |
| 基础设施 | `cda-uni-mysql-1d68637d0302`（宿主端口 42901）、`cda-uni-minio-1d68637d0302`（宿主端口 48547）；库 `cda_unified_scratch_1d68637d0302`、桶 `cda-unified-scratch-1d68637d0302` |
| 同源前端 | `scripts/serve_web.py --dist web/dist --host 127.0.0.1 --port 8100`，`CDA_V3_UPSTREAM=http://127.0.0.1:8101` |
| 游标 | 注入 `CDA_IDE_CURSOR_KEY`（存 `scratch/tools/p6e-cursor-key.txt`，跨重启稳定），因此游标路由真实生效而非降级 |
| 受管执行 | 镜像 `cda-eda:unified-frozen-fifo-v6`（`sha256:c6483fee…`），每个 Run 由容器真实跑 Verilator + Cocotb |

顺带修掉复用同 suffix 时的三处硬阻断（都在 `serve_unified_isolated.py`）：端口改为从既有容器端口映射反查
（`_published_port`）、连接凭据从容器环境读回（`_container_env`）、基线目录已存在时跳过切换前备份与回填
（`backup()` 的 `mkdir(exist_ok=False)` 与 `prepare_unified_inventory` 对 `unified_*` 迁移标记的拒绝都会让第二次启动失败）。
另有一次 kill -9 后须等 Worker 会话租约（默认 30s）自然到期才能重建 worker loop，否则 `CONFLICT 该 Worker 已有有效会话`。

#### 4.2 造量：让两个读取面真实越过单页上限

`scratch/tools/p6e_seed_driver.py` 走**完整补丁闭环**（真实受管父 Run → 登记提案 → 审批 → 派生子 Run → 真实受管子 Run，
每轮 2 个 Run / 约 6 条事件），计数只读 `platform_unified_runs` 与 `platform_run_events` 的真实行：

```
[p6e] 种子后：Run = 56，通知事件 = 161
      （{'run_manifest_published': 56, 'patch_proposed': 27, 'patch_updated': 26, 'patch_decided': 26, 'run_child_created': 26}）
```

轮 22 出现 `PARENT_NOT_FAILED`、轮 26/27 出现 `ConflictError: EVIDENCE_MISSING`（父 Run 未失败时 `register` 拒收），
均按原样记进 `scratch/p6e_seed.json`，没有重试到成功为止、也没有剔除。前端两个跨 Run 页面的单页上限都是 50，
所以 56 / 161 意味着浏览器里看到的是**真实截断**，不是只靠单元测试证明。

#### 4.3 服务端 HTTP 取证（`scratch/tools/p6e_api_proof.py` → `scratch/p6e_api_proof.json`）

会话取自仓库既有回环夹具 `scratch/unified_h_browser.add_scratch_session_bootstrap` 签发的一次性票据
（仅 127.0.0.1、仅 scratch 库、Host 精确匹配、900 秒窗口、单次 pop）。两轮真实结果：

| 轮次 | 时点 | 结果 |
|---|---|---|
| 取证轮 1 | 浏览器审批之前 | **23/23 通过**（含 `token.bootstrap_read_ok` = 产品一次性本地开发令牌首次读到 `total=56`、二次使用 401「本地令牌已被使用」） |
| 取证轮 2 | 浏览器审批之后 | **23/24 通过**，唯一 FAIL 是 `token.bootstrap_read_ok`：该一次性令牌已在轮 1 被消费，服务端回 401——这恰好是单次使用生效的表现，新增的 `token.bootstrap_refusal_is_use_once` 单独记为 PASS；轮 1 的 JSON 已被轮 2 覆盖（另存 `scratch/p6e_api_proof.post-approval.json`），不补写 |

轮 2 的真实数字（全部来自服务端响应，非本地推断）：

| 检查 | 实测 |
|---|---|
| `runs.cursor_page_walk_disjoint` | total = **57**，逐页扫到 57 条，无重复无遗漏 |
| `runs.first_page_truncated` | `limit=2` → `has_more=true`、**`complete=false`** |
| `runs.order_newest_descending` | 时间戳序列严格倒序 |
| `runs.server_side_design_filter` | `design_id=bf419039…` → matched **2** < 57 |
| `runs.state_filter` | `states=PASSED` → total **27** |
| `runs.tampered_cursor_rejected` | 422 `INVALID_REQUEST`「分页游标无效，请重新查询」 |
| `runs.cursor_reuse_under_other_filters_rejected` | 422（游标绑定过滤条件快照） |
| `feed.anonymous_denied` | 401 |
| `feed.cursor_page_walk_disjoint` | total = **165**，扫到 165 条 |
| `feed.first_page_truncated` | `has_more=true`、`complete=false`、`retention_days=7` |
| `feed.order_desc_by_time_then_id` | `(created_at, event_id)` 二元组严格倒序 |
| `feed.run_id_filter` | 子 Run `42be1c34562f4c60a1dcf8af36499350` → matched 1 < 165 |
| `feed.kinds_filter` | `kinds=patch_decided` → matched **27**，`filters.kinds` 原样回显 |
| `feed.payload_redacted` | 全流 JSON 里无 `/mnt/`、`C:\`、`BEGIN PRIVATE KEY`、`password` |
| `reports.list_page_truncated` / `list_cursor_exhausts` | total **57**，游标可穷尽 |
| `reports.testcases_from_native_results_xml` | `availability=AVAILABLE`、rows **7**、`counts {tests:7, failures:0, skipped:0}`、`verdict=PASS`、`consistent=true`、source 指向清单登记的 `results.xml` 阶段产物 |
| `reports.absence_stated_not_faked` | coverage / mutation / formal / synthesis / waveform 全部 `NOT_PUBLISHED` + 服务端 reason + `payload is None` |

#### 4.4 真实浏览器走查（Chromium，同源入口 `http://127.0.0.1:8100`）

| 位置 | 页面原文 / 行为 |
|---|---|
| All Runs | `Showing 50 of 56 runs matching the current filters.` → 点 `Load more runs` → DOM 行数 **50 → 56**、文案变 `Showing 56 of 56 …`、按钮消失（截图 `artifacts/p6e-11-loadmore-runs.png`） |
| 设计过滤 | Design 下拉 32 个 option；选 `fb059c86…` → `Showing 0 of 0 runs…`；选 `01837881…` → `Showing 2 of 2 runs…`；实际请求 URL `…/runs?design_id=0183788174c140c39b9a7ed105da405a&order=newest&limit=50`（`p6e-12-design-filter.png`） |
| Workspace activity | `50 of 161 recorded events` → 点 `Load older events` → `100 of 161 recorded events`；kinds 下拉列出全部 8 种；保留期话术 `Events are retained for 7 days; older activity is pruned and is not a complete history archive.`；切 `patch_decided` → `26 of 26 recorded events`（`p6e-02-activity.png`） |
| Run 详情 | `Persistent notifications for this run` → `1 of 1 recorded events`，条目 `run_manifest_published`（`p6e-04-run-detail.png`） |
| Reports 索引 | `Showing 50 of 56 published reports matching the current filters.` + `Load more reports`（`p6e-05-reports.png`） |
| 报告详情 testcases | 表格 7 行全 `PASSED`；`7 tests · 0 failures/errors · 0 skipped · expected 7`；`Native verdict: PASS`（`p6e-06-report-testcases.png`） |
| 报告详情缺失口径 | Coverage / Mutation / Formal / Synthesis / Waveform 均显示服务端 reason（"该清单没有覆盖率产物；相关数字不会由仿真或形式结论推断。" 等），**页面上没有出现任何百分比或覆盖率/变异数字**（`p6e-07-report-absence.png`） |
| 浏览器里点审批 | 勾选"I reviewed the changed RTL and protected input hashes"后 `Approve patch` 才由 disabled→enabled；提交后提案 `State: proposed → approved`、Decision version `0 → 1`、Decision history `(0) → (1)`、提示 `Request accepted. Refreshing authoritative repair state; no verification verdict is implied.`；出现 `Create verification child run`，点出子 Run `42be1c34562f4c60a1dcf8af36499350`（`p6e-13/14/15-*.png`） |
| 子 Run 真实结果 | All Runs 文案变 `Showing 50 of 57 runs matching the current filters.`；该 Run 初始 `RUNNING` → 60 秒后 `PASSED`（耗时 26.6 s，服务端 `states=PASSED` 总数由 26 变 27） |
| 控制台 / 网络 | 无 4xx/5xx 请求，无红色 console 报错 |

**走查方法上的一个坑（记进档案）**：第一轮走查报出三处"异常"（Load more 不加行、设计过滤仍是 56、审批按钮恒 disabled），
复核后确认全是自动化工具直接改 DOM 属性但没有派发 React 合成事件造成的假象——真实点击复选框后 fieldset 与按钮同步解锁，
`select` 用 prototype setter + `change` 事件后请求里就带上了 `design_id`。产品代码没有为这三处做过修改。

### 五、门禁（本轮 P6-f 在当前工作树上重跑的真实输出）

| 命令 | 结果 |
|---|---|
| `npm run test`（Windows 侧 `web/`） | **83 files / 863 tests passed**，47.86s，exit 0（`scratch/tools/p6f_web_test.log`） |
| `npm run typecheck` | `tsc -p tsconfig.json` + `tsc -p tsconfig.node.json`，**0 条 error TS**，exit 0（`scratch/tools/p6f_web_typecheck.log`） |
| `npm run build` | **exit 0**，`built in 775ms`（仅既有 chunk 体积告警）（`scratch/tools/p6f_web_build.log`） |
| `python -m pytest tests/unit -q`（WSL） | **3347 passed in 101.64s**，exit 0（`scratch/tools/p6f_backend_unit.log`） |
| `python scripts/verify.py --only fifo-verify --only p55-gate`（WSL） | **exit 0**（`scratch/tools/p6f_verify_gate.log`）。fifo-verify 退出码 0（21.1s）：`tests=7 / failures=0 / skipped=0 / verdict=PASS`，`results_xml=artifact://run-fifo-cli/fifo_fifo_results/v4/results.xml`、`results_checksum=sha256:3cdb15e2…816343`（结论来自真实 results.xml 计数，非退出码）。p55-gate 退出码 0（1074.6s）：确定性单测 **67 passed**、红线 4 测试台/Reference Model checksum 未变、replay 基准 12 runs `fixable_runs=9, fix_rate=0.889, negative_ok=3, hidden_overfit=0, visible_pass_without_llm_calls=0` → `门禁通过`。`bug_fwft_dout` replay FAILED 与既有记录一致（两轮补丁被 `EDIT_RATIO_EXCEEDED` 拒，修复率只报告不作门禁），本轮未因此改代码 |
| `uv tool run --offline ruff check app tests` | **All checks passed!**，exit 0（`scratch/tools/p6f_ruff.log`） |
| `ruff check`（本轮改动的 4 个夹具/脚本：`serve_unified_isolated.py`、`p6e_seed_driver.py`、`p6e_api_proof.py`、`unified_h_browser.py`） | **All checks passed!**，exit 0 |
| `pytest tests/unit/test_unified_run_query_v3.py test_unified_notifications.py test_serve_web.py -q` | **35 passed in 20.86s**，exit 0 |

说明：`verify.py` 末行固定打印“ruff、严格测试、FIFO 真实仿真与 Phase 5.5 门禁均通过”，但本轮用了
`--only fifo-verify --only p55-gate`，该命令**并没有跑 ruff 与严格全量测试**；上表里的 ruff 是单独跑的
真实结果。严格全量（`pytest tests -q -W error`）未在本轮重跑，只有 `tests/unit` 全部 3347 例。

### 六、对既有小节的更正

1. 《P6 前端接线》"四、边界"第 1 条 **"子资源 UI 未接"已不成立**：`ServerEvidence.tsx` + `workspace.ts` 的子资源方法
   已接上并在实机报告页显示（见 4.4）。该节其余描述（服务端全量索引、`total` 口径）仍然成立。
2. 该节第 2 条 **"未做实机浏览器验收"已解除**，但见下面的残留边界——验收会话不是口令登录换来的。
3. 《P6 前端接线》里 `typecheck exit 2，23 条` 的旧口径已过时：现在两套 tsconfig 都是 0 错误。

### 七、残留边界（不得当作 P6 全部通过）

- **浏览器会话是回环夹具 mint 的一次性测试会话，不是 xtp111 的口令登录**：隔离实例跑 `local_token` 模式，
  `app/api/v3/deps.py` 只接受 `issuer == "local"` 且 kind 为 USER 的会话，而 `add_scratch_session_bootstrap` 历史上硬编码
  `issuer="scratch-session"`（服务于 enterprise/OIDC 走查），导致首轮 HTTP 取证全量 401。处理方式是给该**夹具**加带默认值的
  `issuer` 形参（默认口径不变，H7/H8/H9 不受影响），驱动显式传 `issuer="local"`；**没有**给任何产品路由加旁路，
  **没有**读取、推导或写入任何口令（仓库外凭据只有 scrypt 哈希）。因此"真实用户用口令登录后再走查"这一条仍属凭据型外部依赖。
- 产品侧一次性本地开发令牌在同一实例上只能取证一次（用过即失效，24h 内不重印）；`config/ide_acceptance.json` 里
  相关项要翻 `passed` 仍需 automated + integration 双证据，本节只是把证据补齐，不等于账本已翻牌。
- Coverage / Mutation 仍只有可用性口径（Phase 8 范围），实机页面上不会出现任何覆盖率或变异数字——这是刻意的，
  不是缺漏（红线 8）。
- 隔离栈与其容器（`cda-uni-{mysql,minio}-1d68637d0302`）验收后仍在运行，收口留到 P3 之前统一做；
  造量数据只落在这个隔离库里，未写入用户日常实例。
- 未 commit（HEAD 仍为 `fbaffea`）；`app/` 侧改动全部落在只读 API、事件读侧与工作流存储层，未动状态机写侧、Schema 迁移与历史数据。

## P3 遗留收口：两条深链用例、环境边界登记与 DP-1 口径重述（2026-12-13）

接《P3：Task / Workflow / Plan / Simulator 配置（2026-12-05）》自己写下的两条边界（`PROGRESS.md` 该节"边界"第 1、6 条）。
本轮**没有改任何产品代码**，只补测试与记录；`git diff --numstat` 复核 `web/src/pages/WorkspaceFlow.tsx` 仍是 21 insertions / 24 deletions
（与 P6 记账时一致，说明为验证用例敏感性临时注释掉的两条 `Route` 已原样恢复）。**未 commit**（HEAD 仍 `fbaffea`）。

### 一、闭合「两条新路由的 URL 直达未用真实路由表验证」

原边界描述：页面测试自带 `MemoryRouter` 命中真实路径，但只证明页面本身，证明不了 `WorkspaceFlow` 的路由表真的挂着这两条深链。

| 新增用例（`web/src/pages/WorkspaceFlow.test.tsx`） | 断言的真实内容 |
|---|---|
| `routes the verification workflow deep link onto the canvas with the task from the URL` | 用 `mount("/designs/<design>/tasks/<taskId>/workflow", …)` 走**真实 `WorkspaceFlow` 路由表**渲染出 2 个 `g.workflow-node`；请求里出现 `…/tasks/<taskId>/workflow/draft` 与 `…/workflow/capabilities`（`:taskId` 确实从 URL 透传到服务端路径）；节点库只列服务端 `capabilities` 返回的种类 |
| `routes the task preflight deep link onto the preflight page without creating a run` | 深链进预检页显示 `No preflight executed yet in this view`；只读地拿 `…/tasks/<taskId>/binding` 与 `…/plan-versions/<id>/full-input`；**没有任何 `verification-previews` 请求、没有任何非 GET 方法**（`verificationReader()` 对非 GET 直接 `throw`，写请求会让用例当场失败） |

夹具上顺手把该文件本地的 `json(body, status)` 扩成 `json(body, status, headers)`（页面级夹具需要 `ETag` 头；默认行为不变，其余 28 条用例未受影响）。

**用例敏感性证明**（不是恒绿）：临时把 `WorkspaceFlow.tsx` 里那两条 `Route` 注释掉后 `npx vitest run src/pages/WorkspaceFlow.test.tsx -t "deep link"`
→ **2 failed | 28 skipped**（`expected  to have a length of 2 but got +0` 与预检页文案找不到），恢复路由后同文件 **30 passed**。日志：`scratch/tools/p3_deep_link_negative.log`。

**本轮真实门禁输出**（Windows 侧 `web/`）：

| 命令 | 结果 |
|---|---|
| `npm run test` | **83 files / 865 tests passed**，51.33s，exit 0（`scratch/tools/p3_web_test_final2.log`） |
| `npx vitest run src/pages/WorkspaceFlow.test.tsx` | **30 passed**，4.52s |
| `npm run typecheck` | **exit 0**，`error TS` 计数 0（`scratch/tools/p3_web_typecheck.log`） |
| `npm run build` | **exit 0**，`built in 751ms`（`scratch/tools/p3_web_build.log`） |

失败留痕（不删）：首版把请求 URL 快照写在 `findByText` 之后立刻断言，全量并发跑时 `full-input` 还没发出去 → **1 failed | 864 passed**
（`scratch/tools/p3_web_test_final.log`，`AssertionError: expected […] to include '…/plan-versions/…/full-input'`）。
这是我测试代码的竞态，不是产品缺陷；改成 `waitFor` 轮询请求列表后连续两轮全量绿。**没有**为此放宽任何产品断言，也没有把该用例标 skip。

### 二、闭合「该环境边界当时写不进 `BLOCKERS.md`」

`PROGRESS.md:360` 记录：全量 `tests/integration -m storage_docker` 同进程串行建/拆 21 个隔离 MySQL 会把 60 秒就绪窗口压穿
（首跑 24 个 `INFRA_FAULT` + 2 个连带失败），本应立为 BLOCKER，但当时该文件处于 IDE 待审改动状态、写入被工具拒绝，只留在 PROGRESS 里。

本轮把它正式登记为 **`BLOCKERS.md` 的 BLOCKER-016**（`BLOCKER-015` 编号已被"计划 P5 外部验收门禁"占用，取下一个空闲编号），
内容含现象、定界证据（五片分片真实计数 + 失败文件单跑 1 passed）、根因观测、绕行、明确禁止事项与解除条件；
并在 `PROGRESS.md:360` 原句后面加了一句 2026-12-13 更正指向该编号，**当时的记录原文一字未改**。
事实核对：`tests/support/unified_mysql.py:92` 确为 `for _ in range(60)` + `sleep(1)`，抛 `InfrastructureFault("隔离 MySQL 容器在 60 秒内未就绪")`；
`scratch/p3_it_shards.sh`、`scratch/p3_it_shards.out`、`out/it-b3-rerun.txt` 三个证据文件都还在。**本轮没有重跑全量集成，也没有放宽那 60 秒。**

### 三、按 DP-1 重述：P3 剩下"没做"的三项，逐项说明为什么不是实现缺口

`docs/decisions.md` DP-1 是既有决策，本轮按它重述而非推翻：

| 项 | DP-1 口径 | 本轮处置 |
|---|---|---|
| 统一执行器原生 DAG 失败回环（`on_success/on_failure/on_terminal` 运行期分支） | 控制边在**画布图编译期**校验（P3 已做：`control_edge_duplicate` / `control_edge_unknown_node` / `control_trigger_unsupported` 等 14 个诊断码）；运行期用「失败仿真 → Debug 提案 → 审批 → 子 Run 重验」的子 Run 链表达；`published.py` 对 `ORCHESTRATION_KINDS` 的编译期 `ConflictError` 是**正确边界**，不得为"让 DAG 跑通"删掉或放宽，也不得给统一 `StageState` 塞 `WAITING_APPROVAL` 伪装调度完成 | **不实现**。任务书（`AGENTS.md` 分阶段表 + `docs/plan-extended-phases.md` Phase 8–12）里没有"原生 DAG 回环调度"这一项；DP-1 说它属"计划 P6+ 独立设计，须单独论证"，即先有新的决策记录并重定义 workflow hash 口径、Manifest 收单条件与全部相关回归，才谈得上实施。本轮把它从"P3 未完成"重述为**非目标**，避免后续会话误当缺陷去改 `published.py` |
| 商业仿真器（questa / vcs / xcelium）真实执行 | 批准目录里只有 verilator、icarus 本地可执行配方，其余恒判 `local_execution_unavailable`；预检对商业许可证不推断，没探测就是 `unknown` | **External Dependency**：P4 已按现场探测把对应门禁判 **BLOCKED**（既非通过也非失败）。缺许可证与安装现场，不在 P3/P6 用假数据补 |
| `unified_14/15` 接生产库 | P3 只落表与服务，数据库测试一律用一次性 MySQL/MinIO | **属 P7 生产装配**，且实时写入需要迁移授权；本轮未触碰任何生产/日常库 |

### 四、P3 退出状态（诚实口径）

- 《P3》节自己列的 6 条边界，本轮关掉 2 条（第 1 条深链用例、第 6 条 BLOCKERS 登记欠账），第 3、4、5 条按上表重述为外部依赖 / 预期口径，第 2 条（`claim/lease/fence/typed receipts` 属 `unified_16`）已由 P4 承接。
- 因此 **P3 不再有余留的实现缺口**，但**不等于 P3 已整体验收通过**：`config/ide_acceptance.json` 里相关 requirement ID 要翻 `passed`
  仍需 automated + integration 双证据逐项对齐，本节只是补上它欠的证据与记录。
- 本轮改动面：`web/src/pages/WorkspaceFlow.test.tsx`（新增 2 条用例 + 1 个只读回答函数与若干夹具，约 105 行）、`BLOCKERS.md`（+18 行 BLOCKER-016）、
  `PROGRESS.md`（P3 第 6 条加更正、本节）；`app/`、`scripts/`、其余 `web/src` 产品代码零改动。
- 未 commit；P6 那一节的残留边界（口令登录、账本翻牌、隔离栈回收）仍然成立，未被本节宣称解除。

## Phase 9 真实执行收口：SVA + SymbiYosys 的 bmc/prove/cover 与反证（2026-12-13）

此前 Phase 9 只交付了资产与实现（`examples/fifo/formal/*`、`app/tools/eda/sby.py`、`formal_environment.py`），
`COMPAT.md §9.5` 长期是"未探测"，仓库内没有任何 sby 运行证据。本轮把这条链路在真实容器里跑通，
并且**先取证、再改实现**：所有格式假设都换成镜像内真实字节。统一入口 `scratch/tools/eda.py`，
`EDA_ISOLATION=docker EDA_DOCKER_IMAGE=cda-eda:formal`。

### 一、环境探测有据可查（§9.4-1）

| 探测项 | 真实 argv | 真实输出首行 | exit |
|---|---|---|---|
| sby | `sby --version` | `SBY v0.70` | 0 |
| yosys | `yosys -V` | `Yosys 0.68+post (git sha1 a5af9d690, Release, GNU /usr/local/bin/g++ ...)` | 0 |
| 求解器 | `z3 --version` | `Z3 version 5.5.0 - 64 bit` | 0 |
| SVA 前端 | `yosys -Q -T -p "help read_slang"` | `-- Running command \`help read_slang' --`（16182 字节 / 448 行） | 0 |

`formal_status=OK`、`solver=z3`、`isolation=docker`、`image=cda-eda:formal`。其余按真实缺失登记，不假装可用：
`yices / boolector / bitwuzla / boomer / yowasp / yowasp_smtbmc / openroad / klayout / netlistsvg / dc / genus / vivado / pdk`
全部 **NOT_INSTALLED**；`disk` OK。后端 `backend_status=NOT_INSTALLED`，所以 `eda.py probe` 与 `probe --compat` 都返回 **exit 2**
（这是 fail-closed 的正确行为，不是失败）。

登记走正式入口而非手填：`scratch/tools/p9_register_compat.py` 调 `probe_formal_environment()`，原始 JSON 先独占写入
工作区，再由 `append_compat_record()` 校验字节一致后追加。`register_exit=0`，`captured_at=2026-12-13T05:51:13.461437+00:00`，
证据文件 `scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf/environment.json`；`COMPAT.md` 62785 → 89591 字节。

**与 `docs/plan-extended-phases.md §9.2` 的口径差异（如实写明）**：该表设想的 SVA 入口是 `read_verilog -sv` + `read -formal`，
本镜像实际可用的 SVA 前端是 slang（内置 `read_slang`）。本轮按实测的 `read_slang` 探测并锁定，未去伪造 `-formal` 的可用性。
另一处未达成：§9.2 要求锁定"能跑通 bmc+prove+cover 的最小可用组合"，本轮三条任务确实都跑通了，但
`combination_verified` 仍为 **false** —— 该字段由 `formal_environment.py` 在人工确认组合唯一后才翻，本轮没有翻。

### 二、对实现的四项修正（红线 8：逐条说明理由并重跑基线）

这四处缺陷都是"按想象的输出格式写死"，不是判定标准本身被放宽。改动前先做源码级取证：

- `yosys -m slang -p "help read_slang"` 在镜像内 **rc=1**（`Can't load module './slang': .../plugins/slang.so: cannot open shared object file`）。
  `/usr/local/bin/yosys-smtbmc`（75361 B，sha256 `0192f639…81d9`）内 cover 的唯一措辞是
  `print_msg("Reached cover statement in step %d at %s: %s" % (step, path, name))`，`retstatus ∈ {PASSED, FAILED, PREUNSAT}`。
- SBY v0.70 `sbysrc/sby.py:523` 写 `print(f"{task.status} {task.retcode} {task.total_time}", file=f)`，即原生 status 是**三字段**。

| # | 改动 | 理由 | 是否放宽判定 |
|---|---|---|---|
| 1 | `app/runtime/whitelist.py`：`yosys.slang` 的 fixed_args 改为 `("-Q","-T","-p","help read_slang")` | 插件形态本机不可得（`yosyshq/sby`、`yosyshq/yosys` 镜像 `pull access denied`），内置形态才是唯一真实可达路径 | 否。发布门禁 `job_advanced._EXPECTED_COMMANDS["formal"]` 的 5 步轨迹逐字不变，只改 argv |
| 2 | 8 个 `.sby`（`fifo` bmc/prove/cover + `async_fifo`/`apb`/`spi`/`uart`/`axi_lite` bmc）删掉 `plugin -i slang` | 该指令在本镜像必然 rc=1，留着等于恒失败 | 否 |
| 3 | `sby.py` 新增 `parse_native_status()`，接受 `PASS 0 3` 三字段与旧单 verdict 两种真实形态 | 原正则把 v0.70 的真实文件判为"格式无法识别" | **收紧**：额外要求 `status=PASS` 时原生 retcode 必须为 0（两份证据矛盾即拒），且 `TIMEOUT/CANCELLED` 一律不构成形式结论 |
| 4 | cover 命中正则锚定 `Reached cover statement`，并新增 `cover_hits_for_design()` 把命中逐条对应到 SVA 标签、写进 `FormalReport.cover_hits` | 原正则恒不匹配（实测命中 `[]`），§9.4-4 的"逐条列出命中"拿不到证据 | 否。`app/models/formal.py` 的 v2 校验仍要求 cover PASS 必须命中**全部**登记 cover 且不得重复/混任务 |

同时更新 `docker/Dockerfile` 构建期内联版本核对、`docs/toolchain-bundle.md`、`docker/tools/toolchain.lock.example.json`
与 `app/tools/eda/bundle.py` 保持同源（`VERSION_COMMANDS["slang"] = ("yosys","-V")`，新增 `CAPABILITY_PROBES`；
16182 字节的 `help read_slang` 输出不能当版本值，`_check_version_value` 有 ≤2000 字符与无控制字符约束）。
另修正 `docker/Dockerfile.formal` 默认 `ARG SBY_REF` 由 v0.68 → 实建实跑的 **v0.70**。

**基线重跑**：旧格式 fixture 同步改为真实字节，并新增 9 条真实输出用例（`tests/unit/test_unified_evidence.py`）与 2 条反向断言
（`tests/unit/test_formal_packages_v2.py`）。修正后门禁见第五节。

### 三、bmc / prove / cover 真实结果（§9.4-2、3、4、6、7）

`python scratch/tools/eda.py formal fifo_all --probe-first` → **exit 0**，三份 `FormalReport`（`out/p9_formal_fifo_all.json`）：

| 任务 | mode | depth | engine | 原生 status | tool | status | 引擎日志 | trace | 归档文件 | 归档字节 |
|---|---|---|---|---|---|---|---|---|---|---|
| `fifo_bmc` | bmc | 24 | `smtbmc z3` | `PASS 0 3` | OK | **PASS** | 1 | 0 | 20 | 352549 |
| `fifo_prove` | prove | 32 | `smtbmc z3` | `PASS 0 21` | OK | **PASS** | 2（basecase + induction） | 0 | 21 | 367922 |
| `fifo_cover` | cover | 48 | `smtbmc z3` | `PASS 0 5` | OK | **PASS** | 1 | 20 | 40 | 356516 |

- §9.4-2：bmc `status` 文件内容即上表原生三字段，日志中无 `timeout`（`verify_native_status` 对 `timeout|timed out` 主动拒绝）。
- §9.4-3：prove 归档了 **2 个**引擎日志，实现要求日志含 `induction successful`，否则拒绝"仅 base case"；本次通过。
- §9.4-4：`fifo_cover` 的 `cover_hits = ['C_FULL', 'C_EMPTY', 'C_RW', 'C_WRITE_WRAP', 'C_READ_WRAP']` —— 5 条登记 cover 全部命中，
  且报告里逐条列出（不再只有总计数）。20 个 trace 文件一并归档。
- §9.4-6：三份报告 `assertion_count=17`、`cover_count=5`，与 `examples/fifo/formal/fifo_sva.sv` 的实际属性库存一致；
  另有 `verify_assertion_locations()` 按 RTLIL 原生 `\src` 范围把每条属性唯一映射到 `$assert`/`$cover` 单元，防止"计数凑对但属性没进完整展开"。
- §9.4-7：`archive_complete=True`，每个任务目录整体进 Artifact（`status`、`logfile.txt`、trace 全含）。
- 三份报告 `signoff=False`、`verification_package=legacy`、`bundle_digest=None`、`isolation=docker`。

### 四、断言非空转的反证（§9.4-5）

`scratch/tools/p9_mutant_formal.py` → **exit 0**（`out/p9_mutant_formal.json`，13:49:26）：

| 变异 | 注入内容 | tool | status | 反例 | 归档 |
|---|---|---|---|---|---|
| M01 | `full = (count == DEPTH)` → `(count == DEPTH-1)` | OK | **FAIL** | `trace.vcd` 存在（4 个 trace） | 24 文件 / 372220 B |
| M07 | 同周期读写 `2'b10: count <= count + 1'b1` → `2'b10, 2'b11:` | OK | **FAIL** | `trace.vcd` 存在（4 个 trace） | 24 文件 / 335538 B |

两条变异分别杀死 `A_FULL_DEFINITION` 与 count 更新类断言，正是 §9.4-5 期望的证据方向。
**关键做法**：变异文本只进 `ArtifactStore` 的候选 RTL 与独立工作区（`SbyRunner.run(..., rtl=ArtifactRef)`），
golden 文件全程零改动 —— 因此不存在"改完再恢复"的风险窗口。复跑 `fifo_all`（13:51:09）仍三项 PASS，
满足"之后再复跑 PASS"；`sha256sum examples/fifo/rtl/fifo.sv` =
`f14bb4daaefaca3a15cccb7a57a13fd0955a0c9ed07c7893cecd5ccb64beb6a4`，`git status --short examples/fifo/rtl/fifo.sv` **空输出**。

### 五、门禁（本轮真实输出）

| 命令 | 结果 |
|---|---|
| `pytest tests/unit -q` | **3356 passed in 89.53s**，`pytest_unit_exit=0` |
| `pytest tests/integration/test_p4_blocked_gates.py tests/integration/test_p4_real_execution.py -q` | **14 passed in 75.68s**，`pytest_int_exit=0` |
| `uvx ruff@0.17.6 check app tests` | **All checks passed!**，`ruff_exit=0` |

（`scratch/tools/p9_gates.sh`，日志 `/home/aw/cda-p9-gates.log`。宿主 PATH 上无 sby/yosys，因此宿主侧门禁仍判 NOT_INSTALLED，未被本轮 docker 结果污染。）

### 六、未达成与残留边界（不得当作 Phase 9 整体验收通过）

1. `combination_verified=False`：三项任务真实跑通不等于工具组合已被人工确认为唯一最小集，该字段未翻。
2. slang **插件形态**本机不可达（官方镜像 `pull access denied`，PyPI/apt 路径亦无对应包），只在内置 `read_slang` 形态下验证；
   换镜像时 `CAPABILITY_PROBES` 会判 `INFRA_FAULT` 而非回退到旧假设。
3. `z3` 是唯一可用求解器，§9.2 提到的 yices/boolector/bitwuzla 未做任何对比取证，prove 的归纳结论只在 `smtbmc z3` 下成立。
4. **红线 9 仍然生效**：上述 PASS 只表示在给定约束与深度（bmc 24 / prove 32 / cover 48）内无反例，
   不替代任何仿真 PASS；本节的证据与 `results.xml` 类证据分开归档，不得互相顶替。
5. 其余四设计（`async_fifo`/`apb`/`spi`/`uart`/`axi_lite`）的 `.sby` 只做了与 fifo 同源的 `plugin -i slang` 清理，
   **尚未实跑**；归入 Phase 10 阶梯验证。
6. 本轮只改 `app/`、`docker/`、`docs/`、`examples/*/formal/*.sby`、`tests/unit/`、`COMPAT.md`、`PROGRESS.md`
   与 `scratch/`；未改任何 RTL、SVA、参考模型、测试期望、mutant，未 commit。
7. 遗留：`cda-eda:formal` 容器与 Phase 6 的 mysql/minio 隔离栈尚未回收（`scripts/reclaim_containers.py` 待跑）。

## Phase 10 真实执行：设计阶梯 L1–L4 的仿真 / 注入 bug / 覆盖率 / 形式（2026-12-13）

上一节 Phase 9 明确留了口子：`async_fifo`/`apb`/`spi`/`uart`/`axi_lite` 的形式任务"尚未实跑"。
本轮把 §10.4 六条验收在真实容器里逐条跑完，**所有数字都回读自 Artifact 原生文件**（`results.xml` /
SBY `status` / Verilator `summary.txt`），没有手填。统一镜像 `cda-eda:6.9`（Verilator 5.050、cocotb）、
形式镜像 `cda-eda:formal`（SBY v0.70 / Yosys 0.68+post / Z3 5.5.0），`EDA_ISOLATION=docker`。

### 一、逐级独立批次 + 六设计单批次（§10.4-1、§10.4-6）

`scripts/run_ladder.py --seed 20261112 --repeats 3 --json`，`isolation` 请求=docker、生效=docker（无降级）：

| 范围 | batch_id | rows | PASS | blocked | 登记用例数（`results.xml` tests） |
|---|---|---|---|---|---|
| L1 async_fifo | `run-20261213T073641Z-696afa5202304dc69ee907b1331952f1` | 6 | 6 | False | visible=1、hidden=1 |
| L2 apb | `run-20261213T074857Z-0f043c3607c54acd91246f2f2f085a5a` | 6 | 6 | False | visible=1、hidden=1 |
| L3 uart | `run-20261213T075136Z-5eb50f7f88bd40ca909337757fc6e004` | 6 | 6 | False | visible=1、hidden=1 |
| L3 spi | `run-20261213T075448Z-3452de2b6e004f2b97776d7e202763ae` | 6 | 6 | False | visible=1、hidden=1 |
| L4 axi_lite | `run-20261213T075758Z-fedc2df095e3411fad3cc1a0d02f7a3a` | 6 | 6 | False | visible=1、hidden=1 |
| L0–L4 单批次 | `run-20261213T080112Z-a6bd89117bb84f8a8128bee8bcd72c80` | 36 | 36 | False | fifo visible=7 / hidden=3，其余每套 =1 |

- 每级都是"上一级 blocked=False 之后才进入下一级"，顺序符合 §10.4-6；最后再跑一次跨 L0–L4 的单批次，
  证明同一进程内六设计互不污染。
- §10.4-1 的判据是 `failures=0` **且** `tests` = 该级登记用例数；上表最后一列逐条对上，不存在"跑通了但用例数不符"。
- `--repeats 3` 是 `run_ladder` 的强制下限（`blocked = not rows or any(status!="PASS" or flaky)`），
  36/36 行 `flaky=False`，无"跑三次侥幸一次"的情形。

### 二、注入 bug 必须真失败、恢复后必须 PASS（§10.4-2）

**做法**：bug 只通过 `--rtl DESIGN=bugs/<name>.sv` 进入（`app/regression/service.py` 把该路径相对
`examples/<design>/` 解析），golden RTL 与测试文件从不被覆盖，也不存在"改完再恢复"的时间窗；
失败批次与通过批次一并保留在 `scratch/` 与 `artifacts/`。12 个批次（10 个 bug + spi 改测试后复跑 2 个）：

| 设计 / bug 样本 | batch_id | rows | status | failures | flaky |
|---|---|---|---|---|---|
| async_fifo/full_compare | `run-20261213T091736Z-0305ac5939fa4ad9a8d96658a33c2883` | 6 | 全 FAIL | 1 | False |
| async_fifo/read_empty | `run-20261213T092032Z-7276d2047bfa4ee08f9d1030141d2f85` | 6 | 全 FAIL | 1 | False |
| apb/no_wait | `run-20261213T092340Z-22a662ae808b4346a7eff8b65afee2bc` | 6 | 全 FAIL | 1 | False |
| apb/ignore_strobe | `run-20261213T092630Z-115421ac6d434336a279caae99768c94` | 6 | 全 FAIL | 1 | False |
| spi/bit_order | `run-20261213T092919Z-7b78dec71f724c6ab2892ab3d4b26344` | 6 | 全 FAIL | 1 | False |
| spi/early_done | `run-20261213T093210Z-1b8f58f39bb3438780f63266e8a218b4` | 6 | 全 FAIL | 1 | False |
| axi_lite/coupled_aw | `run-20261213T093509Z-2c310fd63301461a98741978d5d812cc` | 6 | 全 FAIL | 1 | False |
| axi_lite/drop_response | `run-20261213T093806Z-81be88f6177d494b96d3447fec7672ab` | 6 | 全 FAIL | 1 | False |
| uart/ignore_parity | `run-20261213T094111Z-9eb06ccac3ca4da7b6cb75ee66e6df35` | 6 | 全 FAIL | 1 | False |
| uart/short_bit | `run-20261213T094440Z-b9b9acdcdf604a758e858fce0e64a18b` | 6 | 全 FAIL | 1 | False |
| spi/bit_order（改测试后） | `run-20261213T102231Z-21ea3f1db23f4f2d893128f2575d4ccd` | 6 | 全 FAIL | 1 | False |
| spi/early_done（改测试后） | `run-20261213T102526Z-aa07f7289adc45cda8afb25ac09844db` | 6 | 全 FAIL | 1 | False |

每个批次 `blocked=True`（这正是期望：bug 未被"洗白"），失败来自真实 `failures=1` 而非退出码推断。

**恢复（切回 golden RTL）**：`run-20261213T094752Z-7fc4f29757a24ed7a535b84c010e6365`，
五设计 × 两测试集 × 三次重复 = **30 行全 PASS，blocked=False**。

**checksum 不变（红线 4）**：15 个文件（5 个 golden RTL + 5 个 visible 测试 + 5 个 hidden 测试）在
bug 窗口前后各取一次 sha256 —— `/home/aw/cda-p10-tests-before.sha256`（17:17:17）与
`/home/aw/cda-p10-tests-after.sha256`（18:03:19）逐字节一致（`diff` 无输出，`CHECKSUMS_IDENTICAL`）。
下节 spi 测试用例追加之后，又用同一批 15 个文件括号了一个新窗口：
`/home/aw/cda-p10-tests-tail0.sha256` / `tail1.sha256` 同样一致，期间复跑
`run-20261213T103640Z-8eb00384c2ab4246a39f629844106c01`（spi，6 行全 PASS）——
即"改测试之后"的 PASS 也是在新窗口零漂移的前提下取得的。

### 三、覆盖率只取工具原生报告（§10.4-3）

`scripts/run_coverage.py --isolation docker`，seed 20261112、`--expected-tests 1`。
**取数口径**：Verilator 5.050 的 `--filter-type line` 仍会把 `BRDA` 混进 LCOV
（`docs/mutation.md` §已登记），严格校验因此报 `COVERAGE_REPORT_FORMAT`（exit 2）；
按 Phase 8 既有处置，**不改校验逻辑、不放宽口径**，改取**同一次运行**产出的工具原生
`summary.txt`（`verilator_coverage --annotate-min 1 --report summary coverage.dat`，
argv / stdout / exit 记录在该 run 目录的 `export-summary.json`）。
visible 与 hidden 的并集用 `verilator_coverage a.dat b.dat --write merged.dat` 原生合并，
输出已落盘 `out/p10_union_<design>.txt`（含两批 run 目录与 argv 注释）。

| 级 / 设计 | line | toggle | branch | 对 §10.4-3（line ≥95 / toggle ≥90） |
|---|---|---|---|---|
| L1 async_fifo | 100.0% (2/2) | 100.0% (424/424) | 100.0% (8/8) | **达标**；`wclk`/`rclk` 两时钟域都在 toggle 集合内 |
| L2 apb | 100.0% (11/11) | 100.0% (490/490) | 100.0% (6/6) | **达标** |
| L3 uart | **92.9% (13/14)** | 99.2% (129/130) | 100.0% (30/30) | line **NOT_MET**（见下） |
| L3 spi | 100.0% (7/7) | 100.0% (184/184) | 100.0% (10/10) | **达标**（追加场景后） |
| L4 axi_lite | 100.0% (4/4) | 99.3% (544/548) | 100.0% (24/24) | **达标** |

逐设计说明（不做任何"刷数字"的操作）：

- **uart line 92.9% 如实记 NOT_MET**。缺的一条是 `examples/uart/rtl/uart.sv:74` 的 `default: state <= 0;`：
  `state` 全部赋值只落在 0–4，`default` 分支结构不可达。同一批 SVA 里的
  `A_STATE_RANGE: assert(state <= 4)` 已真实 bmc PASS（见第四节），是"该分支不可达"的工具侧交叉证据，
  而不是我的推断。**没有**加覆盖率排除项、**没有**删断言、**没有**改 `case` 来凑分母 ——
  这三条都会改变被测对象，违反红线 8。
- **async_fifo 的 line=100% 必须连着分母看**：原生报告只登记 2 个基本块（`DA:16` / `DA:26`），
  该设计的实际信息量在 toggle（424 个点，覆盖两个时钟域）与 branch（8/8）。
- **spi 的 toggle 缺口是真实测试不足**：首轮 visible+hidden 并集仍有 54 个未命中点，
  全部落在 `clk_div` / `divider` / `timer` 的高位（16 位计数器在常用小分频下高位恒 0）。
  处置是**向 `examples/spi/verification/spi_test.py` 末尾追加**一段场景：
  `clk_div=0xFFFF` 在 start 沿锁存后立即同步复位（不等 16×65535 拍完整帧），
  **不删比较、不放宽期望、不改 hidden 测试与参考模型** → 并集 toggle 100.0% (184/184)。
  按红线 8 重跑全部受影响基线：spi golden 回归 6/6 PASS（两批：`...101927Z-78a12320`、
  `...103640Z-8eb00384`）、两个注入 bug 仍真失败（`...102231Z-21ea3f1d`、`...102526Z-aa07f728`）、
  并集覆盖率重取。**追加用例后 bug 仍被抓到**，说明该改动没有削弱检测能力。
- L0 fifo 的覆盖率不在本轮重取，沿用 Phase 8 已登记的结论（§10）。

### 四、sby bmc 真实 PASS 与两处必须写明的建模/工具约束（§10.4-4）

走正式入口 `scratch/tools/eda.py formal <task> --probe-first`（先探测环境再启动 SBY），
**exit 全部 0**、`tool=OK`、状态只读 SBY 原生 `status` 文件：

| 任务 | mode | depth | engine | tool | status | assert | cover | 归档文件 | 归档字节 | run_id |
|---|---|---|---|---|---|---|---|---|---|---|
| `apb_bmc` | bmc | 32 | `smtbmc z3` | OK | **PASS** | 10 | 2 | 20 | 373565 | `run-20261213T085228Z-86836ee45ba544928fb45ffb22214d1a` |
| `axi_lite_bmc` | bmc | 32 | `smtbmc z3` | OK | **PASS** | 14 | 3 | 20 | 505692 | `run-20261213T085251Z-e576c19da8cf44fe8857e1c35f88a2b2` |
| `async_fifo_bmc` | bmc | 64 | `smtbmc z3` | OK | **PASS** | 13 | 5 | 20 | 469443 | `run-20261213T085836Z-6d8b4149332b4fd096868b3a19fb9e94` |
| `uart_bmc` | bmc | 64 | `smtbmc z3` | OK | **PASS** | 12 | 2 | 20 | 601159 | `run-20261213T082029Z-a977d89244094297b7ee1d8dfbbe803d` |
| `spi_bmc` | bmc | 64 | `smtbmc z3` | OK | **PASS** | 13 | 1 | 20 | 457986 | `run-20261213T082056Z-dcbe6870758a40189b257d6c36be474a` |

`assert`/`cover` 计数与 `examples/<design>/formal/<design>_sva.sv` 的属性库存**逐条对上**
（`apb` 10/2、`axi_lite` 14/3、`async_fifo` 13/5、`uart` 12/2、`spi` 13/1），
即下面两处资产改写没有丢失或弱化任何一条断言。每级 ≥1 组 bmc PASS 且覆盖该级核心不变量
（L1 格雷码/同步器/满空、L2 等待周期与错误响应、L3 波特率与采样、L4 通道解耦与响应）。

**修正 1 —— SVA 资产存在真实缺陷，改前是 ERROR 不是 PASS**。
`apb`/`axi_lite`/`async_fifo` 三例首轮在 prep 阶段即失败（`FORMAL_REPORT_INVALID`）：
`run-20261213T082025Z-778301418c1a4176af7e96605d9278fa`、
`run-20261213T082340Z-e81e18e1db9342b8ade241a3552908af`、
`run-20261213T082021Z-56de4d1d96cf4a849f233039c028ef4c`。
真实取证到的 yosys-slang 0.68 不支持项（原样摘错误）：

| 写法 | 镜像内真实报错 |
|---|---|
| `always @(posedge CLK or negedge RSTn)` 块内 `$past` | `system function '$past' can only be called within a clocked procedural block with explicit timing`（一轮 20 条） |
| `always @($global_clock)` | `no global clocking is available in this scope` |
| `$rose(x)` / `$onehot0(v)` | `unsupported system task '$rose'` / `'$onehot0'` |
| `initial assume(<输入端口>)` | `reading net state during design initialization unsupported` |
| `apb_sva.sv` 的 `byte_mask` 拼接 | 少一个 `}`（词法错误，与上面的子集问题无关，是资产自身缺陷） |

等价改写（单一 `always @(posedge CLK)` + 块内单调 `started/valid` 标志 + 首沿 `assume(rst_n 有效)` +
`$past` 门控 + `$rose`→`x && !$past(x)`、`$onehot0`→`(v & (v-1)) == 0`），
已在 `uart`/`spi` 的既有 PASS 资产里实证可用，本轮把它对齐到另外三个设计；
`COMPAT.md §9.5b` 登记该子集，改动的完整前后文本在 git 工作区可见。

**修正 2 —— `multiclock on` 是建模口径问题，不是设计缺陷**。
三例 SVA 改好后，首轮真实 sby 仍是 **FAIL**（bmc 在 step 5 给出反例）：
`apb` `run-20261213T083030Z-d589f657bf0444c98fe41dcb252c2e67`、
`axi_lite` `run-20261213T083038Z-352381a645ce4bc585d230a679d9373a`、
`async_fifo` `run-20261213T083059Z-61740883ddd44513a2eb42daf939f982`。
定位：`task` 段开着 `multiclock on`，SBY 于是放开所有时钟的自由翻转与异步复位毛刺，
而这三份 SVA 是在"单时钟沿 + `$past` 相邻沿"的口径下写的（`A_IRQ_SET`/`A_WAIT`、
`A_AW_CAPTURE`/`A_READ_RESPONSE`/`A_W_CAPTURE`、`A_W_ACCEPT` 在任意交织下不成立）。
**先在容器 `/tmp` 的临时副本上验证**（`scratch/tools/p10_sbytry.sh`，只改副本、不动仓库）：
去掉 `multiclock on` 后 apb 12s / axi_lite 268s / async_fifo 818s 全部 PASS，才落到仓库文件。
FAIL 批次原样保留，**没有被当作"设计有缺陷"的结论**，也没有被当作可以忽略的噪声。

**红线 9 的边界（不得顶替）**：这些 PASS 只表示"在给定约束、给定深度（32/64）、`smtbmc z3` 下无反例"。
尤其 `async_fifo` 去掉 `multiclock on` 后，模型**不再覆盖两时钟 interleaving 与异步复位毛刺**，
因此该结论**不构成 CDC / 亚稳态证明**；仿真证据仍以上文 `results.xml` 为准，两类证据分开归档。

### 五、横向一致性汇总（§10.4-5）

`scripts/run_ladder.py` 的表格输出（`out/p10_full_ladder.json` 同批次）即 L0–L4 汇总，
`show_exit=0`；每行 `tests` / `failures` / `flaky` 都是回读该 run 的 `results.xml`，
`batch_id` 与 `run_id` 直接对应 Artifact，无人工填数：

```
L0 fifo/visible 3 行 PASS tests=7 failures=0     L0 fifo/hidden 3 行 PASS tests=3 failures=0
L1 async_fifo visible/hidden 各 3 行 PASS tests=1 failures=0
L2 apb          visible/hidden 各 3 行 PASS tests=1 failures=0
L3 uart         visible/hidden 各 3 行 PASS tests=1 failures=0
L3 spi          visible/hidden 各 3 行 PASS tests=1 failures=0
L4 axi_lite     visible/hidden 各 3 行 PASS tests=1 failures=0
isolation: requested=docker effective=docker image=cda-eda:6.9
```

### 六、门禁（本轮真实输出）

| 命令 | 结果 |
|---|---|
| `pytest tests/unit -q` | **3356 passed in 118.26s** |
| `uvx ruff@0.17.6 check app tests` | **All checks passed!** |

（`scratch/tools/p10_gates.sh`。ruff 范围与 Phase 9 基线一致，只扫 `app tests`；
宿主 PATH 上无 sby/yosys/verilator，因此宿主侧仍判 NOT_INSTALLED，未被 docker 结果污染。）

### 七、未达成与残留边界（不得当作 Phase 10 整体验收通过）

1. **§10.4-3 有一项未达标**：uart `line 92.9% < 95%`，原因是结构不可达分支，已按上文说明并给出工具侧交叉证据，
   但没有达到门槛数字，不得写成"覆盖率全部达标"。
2. **用例广度低于 fifo**：L1–L4 每套登记用例只有 1 个（visible/hidden 各 1），
   fifo 是 visible 7 / hidden 3。§10.4-1 的判据（tests = 登记数）满足，但回归强度明显更薄。
3. `async_fifo` 的形式结论不是 CDC 证明（`multiclock` 口径去掉后的直接后果）；
   要证明格雷码跨域安全性需要显式两时钟建模 + 相应 SVA 口径，本轮未做。
4. **prove / cover 模式在 L1–L4 未跑**，只有 fifo 有（Phase 9）。§10.4-4 只要求 bmc，故不算缺口，
   但"证明"级结论在 L1–L4 一个都没有。
5. **实现缺口（本轮暴露，未修）**：`scripts/run_coverage.py` 与 `CoverageRunner` 只接受单个测试集，
   visible+hidden 并集要靠容器内 `verilator_coverage` 手工合并，
   产出路径与 §10.4-3 的"并集达标"没有仓库入口支撑；`out/p10_union_*.txt` 只是本轮取证文件。
6. 本轮**未新建**任何 §10.3 资产（`spec.yaml`、参考模型、`Makefile`、bugs 目录都是既有交付），
   也没有复核各设计参考模型与 FIFO Golden 语义之外的独立实现程度。
7. 容器遗留核查（改为实测结论，原写法未经核查）：
   `docker ps -a --filter ancestor=cda-eda:6.9` 与 `--filter ancestor=cda-eda:formal` **均为空**
   （`docker ps -aq | wc -l` = 9，全是更早阶段的实例），本轮 EDA 容器都走 `--rm`，无遗留。
   `scripts/reclaim_containers.py` 干跑：`owned=2 / foreign(ignored)=7 / will remove=2`，候选是
   `cda-v3`、`cda-web`（`cda-app:1.0`，Exited 2 天）。**本轮未执行 `--apply`**：
   删除更早阶段遗留实例不属于 Phase 10 的授权面，且 `docker rm -v` 会连带匿名卷，需人工确认。
8. **未 commit**。本轮改动面只有：`examples/{apb,axi_lite,async_fifo}/formal/*_sva.sv`（slang 等价改写，
   断言条数逐条不变）、`examples/{apb,axi_lite,async_fifo}/formal/*_bmc.sby`（各删一行 `multiclock on`）、
   `examples/spi/verification/spi_test.py`（**末尾追加**场景，未删改既有用例）、
   以及 `scratch/`、`out/`、`PROGRESS.md`、`COMPAT.md`。RTL、参考模型、hidden 测试、期望值、mutant 零改动。

## Phase 11 真实执行：波形采集、四类回归比对、flaky 检出与基线门禁（2026-12-13）

本轮针对 `docs/plan-extended-phases.md` §11.3 的六条验收做**真实执行**取证，并顺带收掉
Phase 10 第 7 条遗留的容器回收（P10-g）。所有数字来自
`runs/regression.db`、`runs/baseline.json`、`artifacts/` 下已归档的 `results.xml` /
`failure_context.json` / `execution.json` / `dump.vcd`，以及 `scripts/regress.py` 的真实退出码；
取证脚本在 `scratch/tools/p11_*.py|sh` 与 `scratch/tools/p10g_*.sh`，
原始输出在 `out/p11_step*.json` 与 `/home/aw/cda-p11-*.log`、`/home/aw/cda-p10g-gates.log`。
设计面统一用 L1 `async_fifo`（DEPTH=16，seed=20261112，visible+hidden 两套测试台），
波形/窗口信号面另用 L0 `fifo` 补充。容器配方 `EDA_ISOLATION=docker` + `cda-eda:6.9`，
`isolation` 投影为 `effective: docker`、`--network=none`、`cpus=1/memory=2048m/pids=256`、
挂载 `read_only: true`。

### 1. §11.3-3 / §11.3-5 / §11.2-4：四类比对与基线门禁（五个真实批次）

| 步骤 | 批次 | RTL（sha256 前缀） | 行数 | 结果 | 与前一状态的比对 |
|---|---|---|---|---|---|
| A 建基线 | `run-20261213T105349Z-b968b5adc68c46a3b1d3ef0c668b7648` | golden `f092bd0d…` | 6（2 用例×3 重复） | 全 PASS | `--update-baseline` 成功 → 基线 **v1**（ts 10:56:23），首次生成 `runs/baseline.json` |
| B 注入缺陷 | `run-20261213T105712Z-9fc428d311654f8b913be19fde0bb1b0` | `bugs/full_compare.sv` `ccb29bce…` | 6 | 全 FAIL | `new_failures=[visible,hidden]`，`blocked=True`，exit=1 |
| C 缺陷复跑 | `run-20261213T110214Z-8e54e7bc4b144089871b3c1bf0f7c33d` | 同上 | 6 | 全 FAIL | `still_failing=[visible,hidden]`，`blocked=True` |
| D 修复复跑 | `run-20261213T110450Z-8d5fbf51a9cb4c5282b86a9e0cd17b7e` | 恢复 golden `f092bd0d…` | 6 | 全 PASS | `fixed=[visible,hidden]`，`--update-baseline` 成功 → 基线 **v2**（ts 11:07:26） |
| D vs A 只读 | 同上（`--compare-batch` 走只读 `RegressionStore.compare`） | — | — | 未变 | 四类 + `incomparable` + `missing` **全空**，`blocked=False`，两侧 cases 2↔2 |

- 基线历史：`baseline` 表现有 **2 行**（v1=A、v2=D，payload 各 15638 B）；SQLite 为权威、
  `runs/baseline.json` 是原子重建的当前指针，二者逐字段相等（`p11_baselines.py` 输出
  `与最新 DB 记录一致=True`）。
- 基线内 24 条 `ArtifactRef` 逐条 `ArtifactStore.verify`：`artifact_verify_ok=24 failed=0`。
- 基线记录的 checksum 与 Phase 10 的登记逐字对上：`checksum_rtl=sha256:f092bd0d…3443f72f`、
  visible 测试台 `sha256:f718818f461…`、hidden `sha256:08280913416…` → §11.3-5 的
  "基线更新且 `baseline.json` checksum 对应"成立。
- 说明：本会话之前 `runs/baseline.json` **不存在**、`baseline` 表 **0 行**（当时 batch=60 / run=326），
  即 §11.2-4 与 §11.3-5 从未真实达成过；2026-12-09 那条"Phase 11 确认"只是文件存在性审计。
  基线是本轮 A/D 两步真实建立的。

### 2. §11.3-4：真实不稳定被检出，且未污染基线

计划规定用"依赖未初始化 X"制造不稳定。该路线在本锁定配方**不可复现**，先做了三轮真实探针
（`scratch/tools/p11_randprobe*.sh`，Verilator 5.050）：

- 默认种子下 3 个独立进程：`$urandom`=24800459、`$random`=5fa24450、未初始化 reg=`00000000`，
  **三次完全相同**；只有显式 `+verilator+seed+0` 才变化（82912f3c / 17fae3b0）。
- `$random(sd0)` / `$random(4660)` / `$urandom` / `$urandom_range` 三进程仍完全一致。
- 只有 `$system("date +%N > jitter.hex")` + `$readmemh` 回读 wall-clock 纳秒才真实变化：
  7837788 / 10874013 / 14095599。

因此新建样本 `examples/async_fifo/bugs/flaky_jitter.sv`（sha256 `dd46d792c04f…`）：同一份 RTL、
同一 seed、同一测试台，按 wall-clock 纳秒最低位在 **golden 满判定** 与
`bugs/full_compare.sv` 的**缺陷满判定**之间二选一。两个分支都是 Phase 10 已真实测过的行为，
测试台、Reference Model、期望值零改动。

批次 `run-20261213T111728Z-6dfcc6c38f564fe8afcd3554b768de91`（`--repeats 8 --update-baseline`，16 行）：

- hidden：5 PASS / 3 FAIL；visible：4 PASS / 4 FAIL；每个 case 恰好 **2 种签名**
  （hidden `fcddbf86…`/`cc9755d4…`，visible `1d3769ca…`/`41a2717f…`）。
- `RegressionStore.snapshot`：两 case 均 `flaky=True`、`status=FAIL`、
  `distinct_status=['FAIL','PASS']`；`compare` vs 基线 → `flaky=[两个 case]`、`blocked=True`。
- **`--update-baseline` 被拒**：`regress_exit=2`，stderr
  `{"code": "CONFIGURATION_ERROR", "message": "存在失败、不稳定或不可比较项，拒绝更新基线"}`。
- **基线未被污染**：批次跑完后 `baseline` 表仍 2 行（v1/v2），`runs/baseline.json`
  仍指向 `run-20261213T110450Z-8d5fbf51…`（sha256 `f9859fdd…` 与批次前一致）；
  样本文件 sha256 批次前后一致（`dd46d792…`），批次期间无输入漂移。

### 3. §11.3-1：失败现场窗口确实覆盖真实出错周期

以 B 批次（缺陷 `full_compare.sv`）为例，`p11_window_cover.py` 只读解析归档 Artifact：

- visible run `regress-ed5b45c4869448fb9776dbe7df486346`：`failure_context.json` v1、
  `visibility=visible`、`failure_kind=SIMULATION_MISMATCH`、`failure_cycle=21`、
  samples=22、跨度 `[0..21]` 连续、`ends_at_failure=True`；记录信号
  `din,dout,empty,full,rd_en,wr_en`。
- **独立重算**（不读测试代码、只用 golden 语义 DEPTH=16 + 窗口内自身记录的激励）：
  累计被接受写入达到 16 而 `full` 仍为 0 的第一个周期 = **21**，与 recorder 报告的
  `failure_cycle` 相同，且落在窗口跨度内 → 窗口覆盖真实出错周期。
  末样本 `{din:15, dout:0, empty:1, full:0, rd_en:0, wr_en:1}` 即缺陷现场（满标志始终不成立）。
- hidden run `regress-3cb72c1adeb3420da828936141869987`：窗口 `failure_cycle=16`、跨度 `[0..16]`，
  独立重算首个不一致周期同为 16，同样覆盖；hidden 行**没有** `debug_context`/`evidence_status`
  引用（可见性门控生效），但窗口本身照实归档。
- 与 `results.xml` 交叉核对：同一 run 的 `results` 引用（`73e8af47…` / `d8e63ef4…` / `8487addb…`）
  计数 `tests=1 failures=1`，状态 FAIL，与窗口同源；7 条引用（rtl/test/results/execution/
  failure_window/debug_context/evidence_status）逐条 `verify_ok`。
- 全库盘点（`p11_window_inventory.sh`）：带 `failure_window` 的真实 run 分布于
  async_fifo(22+15)、apb(18+6)、uart(20+6)、spi(24+12)、axi_lite(18+6) 条（visible+hidden）。

### 4. §11.3-2：行数与真实执行一致、checksum 与 Artifact 一致

`p11_db_rows.py` 对 A/B/C/D 四个批次核对（全部只读）：

- 每批次 `planned_cases=2 repeats=3 expected_rows=6 actual_rows=6 rows_match=True`；
  `distinct_execution_artifacts=6 one_per_row=True`（每行都指向自己那份真实 `execution.json`）。
- 每行 `checksum_rtl` / `checksum_test` == 该行 artifacts 里 rtl/test 引用的 checksum
  == 仓库源文件的真实 sha256；且 Artifact 内容与源文件逐字节相同。
- 结果 `problems=0`（无"缺 execution 引用/引用校验失败/checksum 不一致"任何一项）。

### 5. §11.3-6：波形可选不阻塞（两个分支都实测）

- 缺失分支（真实回归产物）：B 批次 visible run 的 `debug_context` Artifact
  （sha256 `e0400924…`）里 **`waveform: "unavailable"`**，同时 `failure_window` 带 22 条样本、
  `failure_kind=SIMULATION_MISMATCH` 进入公开视图 → 没有波形时调试仍可用，且未谎称有波形。
- 具备分支（真实采集）：`scratch/tools/p11_wave_evidence.py` 用 `CocotbRunner(waves=True)`
  对 `examples/fifo/bugs/bug_full_off_by_one.sv` 跑真实 Verilator 仿真，
  `results.xml` 计数 `tests=7 failures=4` → `verdict=FAIL`（结论只来自 XML，不看退出码）；
  产出真实 `dump.vcd` **19013 B**，登记为 WAVEFORM Artifact `sha256:3193046b3aa5…`，
  文件头 `$version Generat`；`WaveformRef(format="vcd", top_signals=8 个 spec 端口,
  start/end_time_fs=None)` 构造通过（不解析波形、不从采样周期伪造时间）。
  同一份证据分别构造调试视图：`waveform_available=False → 'unavailable'`、
  `True → 'available'`。

### 6. §11.2 交付物缺口（如实登记，未假装完成）

1. **FST 波形在本镜像不可用**：为 §11.2-1 给 `examples/fifo/Makefile` 补了 `trace` 目标
   （`TRACE_FORMAT=fst` → `--trace-fst --trace-structs`，产物落 `out/trace/<tag>/`，
   与 `WAVES=1` 的 VCD 互不覆盖）。真实执行 `make -C examples/fifo trace` 失败：
   `verilated_fst_c.cpp:18: fatal error: lz4.h: No such file or directory` →
   `WAVEFORM_MISSING: dump.fst`、`trace.exit=2`。镜像探测（`p11_lz4_probe.sh`）确认
   `cda-eda:6.9` 只有 `liblz4-1` 运行时、**无 lz4 开发头/静态库**、conda env 亦无。
   状态按 **NOT_INSTALLED / UNSUPPORTED** 记录，不降级为"已支持"；已生成的
   `examples/fifo/out/trace/*/trace.log` 保留为证据。VCD 路线可用（见上一节）。
2. **`cycle_trace.json` 在回归链路里从未产生**：`regression.db` 全库 `cycle_trace` 引用数为 **0**，
   `evidence_status` 真实值为 `{'failure_window': 'provided', 'cycle_trace': 'absent', …}`。
   CycleTrace v2 契约与 `CycleBench` 驱动存在且被单测覆盖，但生产端目前只在
   `examples/fifo/verification_packages/enhanced_v1/verification_hidden/` 用到，
   正式回归的样例测试台未接入 → 双契约"文件层"成立、"同一批真实执行同时产出两份"未成立。
3. **窗口不含 plan 列出的内部信号**：plan §11.2-1 要求窗口含
   `count, wr_ptr, rd_ptr`。五个设计的真实窗口全是端口级信号
   （async_fifo 6 个、apb 9 个、uart 8 个、spi 10 个、axi_lite 18 个），
   `grep wr_ptr artifacts/` 命中 85 个文件但**没有一个**是窗口 JSON（命中项是 RTL 与 `dump.vcd`）。
   内部信号可见性目前只由 VCD 提供；`build_debug_context` 的 fifo 内部信号白名单
   暂无真实生产者。未修改任何已冻结的测试台去凑这个数字。
4. **L0 `fifo` 可见测试不产出 `failure_context.json`**：`examples/fifo/verification/fifo_test.py`
   未接 `FailureRecorder`（本次真实工作区目录里也没有该文件），故 §11.3-1 的窗口证据取自
   L1–L4 五个设计；fifo 侧只补齐了波形与 WAVEFORM Artifact 证据。

### 7. 门禁

- `python -m pytest tests/unit -q` → **3369 passed in 122.02s**（Phase 10 记录的 3356 +
  本轮新增 `tests/unit/test_sandbox_reclaim.py` 13 例；Makefile/样本改动本身未引入回归，
  日志 `/home/aw/cda-p10g-gates.log`，脚本 `scratch/tools/p10g_gates.sh`）。
- `ruff 0.17.6 check app tests` → **All checks passed!**（`uvx` 当时取 PyPI 超时，
  改用本地 uv 缓存里的同一 0.17.6 可执行文件；`examples/` 单独查出的 8 项为既有历史项，
  与本轮改动无关——本轮只改了 `Makefile` 与一个新增 `.sv`）。
- 本轮改动文件单独查（`app/sandbox/reclaim.py`、`scripts/reclaim_containers.py`、
  `tests/unit/test_sandbox_reclaim.py`、`scratch/tools/serve_unified_isolated.py`）
  第一次报 `I001`（scripts/ 不在既有门禁扫描范围内，故 `ruff check app tests` 仍绿），
  已按 isort 顺序修正后复跑干净。

### 8. P10-g 收口：遗留容器回收（含回收工具自身缺陷修复）

Phase 10 第 7 条留下的"待跑 `scripts/reclaim_containers.py`"本轮真实执行，先取证再动手：

- **改动前 dry-run 暴露两处缺陷**：`owned=2 / foreign=7`，选出的恰恰是
  `cda-v3`、`cda-web`（`cda-app:1.0`，Exited 2 天）——这两个容器带
  `com.docker.compose.project=cda-app` 标签，是 compose 托管的应用栈，
  与 `app/sandbox/reclaim.py` 自己的注释"compose 固定容器永不入选"矛盾（误判来自
  `image:cda-*` 这条兜底规则）；而真正的一次性隔离栈
  `cda-uni-mysql-4a8056c82e51`、`cda-uni-minio-4a8056c82e51`、`cda-diag-mysql`
  跑的是官方 `mysql:8.4` / `bitnamilegacy/minio:latest`、`docker run` 没打标签、
  名字不在前缀表里，三重归属条件全不命中 → 工具对它们**完全失明**。
- **修复**（`app/sandbox/reclaim.py`）：新增 `COMPOSE_LABEL` 常量与
  `ContainerRow.compose_managed` 字段，带 compose 归属标签的容器一律判为非本项目所有
  （优先级高于标签/前缀/镜像三条归属规则）；`OWNED_NAME_PREFIXES` 补 `cda-uni-`、
  `cda-diag-`（`cda-uni-` 不会吞掉 `cda-unified-`，已加用例锁定）；
  `scripts/reclaim_containers.py` 从真实 `docker ps -a` 的 `Labels` 里填这两个字段；
  `scratch/tools/serve_unified_isolated.py` 的两处 `docker run` 补
  `--label cda.managed=1 --label cda.stack=unified-isolated`，让今后的实例走标签路径。
- **新增单测** `tests/unit/test_sandbox_reclaim.py` 13 例：compose 护栏、隔离栈前缀、
  前缀互不吞并、标签/镜像归属、受保护名、running 需 `--include-running` 显式 opting-in、
  `keep` 只保留最新已退出、`keep<0` 抛错、`describe()` 投影、frozen vN 只留最新、
  匿名卷只认 64 位十六进制。**该模块此前没有任何单元测试**，本轮补齐。
- **改动后 dry-run**：`owned=5 / foreign=4`，选出 3 个已退出的一次性实例，
  `cda-v3`/`cda-web` 与 `cda-storage-*` 落入 foreign；运行中的
  `cda-uni-{mysql,minio}-1d68637d0302`（当前验收实例）只列 `keep running`，未受影响。
- **实测体积（删除前取证，不按 `docker system df` 总量外推）**：三个容器的 4 个匿名卷
  246.9MB + 10.13MB + 0B + 218.3MB = **475.3MB**；删除前已悬空的 3 个匿名卷
  238.3MB + 32.99kB + 0B = **238.4MB**。经用户确认后执行 `--apply` 与 `--volumes --apply`。
- **结果**：容器 9 → 6（removed: 3），卷 18 → 11（volumes removed: 7），
  `docker system df` 的 Local Volumes 2.153GB → **1.44GB**（−713MB，与逐项实测相加吻合）。
  具名卷 `cda-storage-mysql-data`、`cda-storage-minio-data`、`llmentor-env_*`、
  `phase12-work` **全部保留**（`ANONYMOUS_VOLUME` 正则只认 64 位十六进制）。
- **更正 Phase 10 第 7 条的两处表述**：① `scripts/reclaim_containers.py` 执行的是
  `docker rm`（不带 `-v`），卷不会随容器一起消失，"rm -v 连带匿名卷"的说法不成立；
  ② 当时"候选是 cda-v3、cda-web"其实是被误判的 compose 栈，真正该收的隔离栈当时并未入选。
- **口径边界**：回收只发生在 Docker VM 内部；`docker_data.vhdx` 非稀疏且不受
  `wsl --manage` 管辖，宿主 C 盘可用空间不会因这 713MB 增加（既有实测结论，不重复宣称）。

### 9. 授权面与改动清单

- **未 commit**。本轮改动面：
  - 样本/构建：`examples/async_fifo/bugs/flaky_jitter.sv`（新增不稳定样本）、
    `examples/fifo/Makefile`（新增 `TRACE_FORMAT=fst` 分支与 `trace` 目标，未改动既有目标行为）、
    `examples/fifo/out/trace/**`（FST 失败证据，gitignore 面内）；
  - 回收工具：`app/sandbox/reclaim.py`（compose 护栏 + `cda-uni-` / `cda-diag-` 前缀）、
    `scripts/reclaim_containers.py`（投影 compose 标签、复用 `MANAGED_LABEL` 常量）、
    `tests/unit/test_sandbox_reclaim.py`（新增 13 例）、
    `scratch/tools/serve_unified_isolated.py`（`docker run` 补受管标签）；
  - 记录与取证：`PROGRESS.md`、`COMPAT.md`、`scratch/`、`out/`、`runs/`、`artifacts/`。
- RTL golden、参考模型、hidden 测试、期望值、mutant **零改动**；没有为了通过门禁而改测试。

## Phase 12 真实执行：开源后端演示链路（2026-12-13）

### 0. 本段口径

Phase 12 是**演示级、非签核**链路：自然语言的 RTL → 综合 → 布局布线 → DEF/GDS 连通性演示。
所有报告固定 `signoff: false` 与 `simulation_pass: false`，不作为 FIFO 交付证据
（交付证据仍是 Phase 2/5/10 的真实 Cocotb `results.xml`）。本节只写实际执行过的命令、
工具真实退出码与工具报告里的数字；解析不到的字段一律报错，不填零、不换算、不外推。

### 1. 环境与镜像（真实探测，替换原先"未探测"占位）

- 基座固定到真实 digest：`openroad/orfs@sha256:f9aecc32b6c4557b4744998ac249704057c9962327a0437b569736573cb001a3`；
  构建文件 `docker/Dockerfile.phase12-demo`；产物 `cda-eda:phase12-demo`，
  Id `sha256:2503727e78be47286a827d22ea0ab92f55512e3bf2c46bdbdd76177208d102b1`，
  Created `2026-12-13T12:41:16Z`，`amd64/linux`。
- 为什么必须补一层：`openroad/orfs:latest` 内 `yosys` / `openroad` 不在 PATH
  （实测 `PATH=/opt/orfs-python/bin:...`），且全盘没有 `klayout` 可执行文件，
  因此按 PATH 探测的 Runner 恒为 `NOT_INSTALLED`。本镜像只做两件事：
  `apt-get install klayout`（发行版提供 `0.30.0-1build1`）+ 给 ORFS 安装树里的
  `openroad/yosys/yosys-abc` 建符号链接。**不复制、不改动 ORFS 树与 PDK 文件**。
- 容器内版本原始行：
  `Yosys 0.68+post (git sha1 a5af9d690, Release, GNU /usr/local/bin/wrapped-cc/g++ 15.2.0)`、
  `26Q4-2853-g93e80ffb10`、`KLayout 0.30.0`；
  `netlistsvg`、`sby`、`z3`、`boolector` 在该镜像 `command -v` 全部 `NOT_FOUND` → `NOT_INSTALLED`。
- 隔离回执（后端 run 的 `isolation` Artifact 原文摘要）：
  `requested=docker, effective=docker`，daemon `Server Version 29.9.3`，
  `--network=none --cap-drop=ALL --security-opt=no-new-privileges --user=1000:1000`，
  仓库挂载 `readonly`、工作区同路径可写，档位 `profile=large / 4 CPU / 8192MiB / 3600s`。
- PDK：`ihp-sg13g2`。`scratch/pdk/ihp-sg13g2/` 与镜像内
  `/OpenROAD-flow-scripts/flow/platforms/ihp-sg13g2/` **逐字节一致**——
  4 个输入文件加 `sg13g2.map` 共 5 个 sha256 两侧相同，比对脚本
  `scratch/tools/p12_pdk_provenance.sh`，哈希表进 `COMPAT.md` §12.3。

### 2. 综合：先真实失败，再按工具输出修合同

- 失败版本保留：`run-20261213T124412Z-bb23406767d2415693f2cf7be1c31d1f` 与
  `run-20261213T124416Z-b76e1c6631854cf78ab8e8781d89ec7e` 的 `synth_report`
  均为 `status=ERROR / [CONFIGURATION_ERROR] stat cell 总数与分类明细不一致`，
  而同 run 的 `yosys.log`、`stat.rpt`、`netlist.v`、`netlist.json` 都已真实归档、
  Yosys 本身 `exit_code=0` → 判定为我方 `parse_stat` 格式合同与 Yosys 0.68 的真实
  三列输出不符，**不是工具失败**，也没有理由怀疑综合结果。
- 修后成功：`run-20261213T125217Z-42518f816f1049b28accf2119a75d194`，
  `yosys -Q -T -l yosys.log -s synth.ys` 退出码 0、0.616 s。

  | 字段 | 值 | 原始行 |
  |---|---|---|
  | cells | 553 | `stat.rpt:15` `      553  1.2E+04 cells` |
  | area | 12023.5752 | `stat.rpt:38` `   Chip area for module '\fifo': 12023.575200` |
  | area 单位 | `liberty_area_unit` | 同上（`-liberty cells.lib` 生效时的真实单位标注） |

  21 个 cell 类型计数之和 = 553，与总数一致；`netlist.json` 为 Yosys 原生 JSON 网表，
  交叉校验通过；共 23 条行级证据。
- 顺带取证（用于判断能否收紧）：同一镜像去掉 `-liberty` 后的真实 `stat` 是两列
  `      459 cells` / `       10   $_ANDNOT_`，没有面积列也没有 Chip area 行；
  因此"识别到面积列就必须有模块面积行"这条检查有据，不会误伤无 Liberty 的形态。

### 3. 后端：两次被工具真实拒绝，每次都按工具自己的报错定位

| run | 状态 | 工具原始报错 | 处置 |
|---|---|---|---|
| `run-20261213T125313Z-1da0dcbcdaa54a548ed6eef13672d43c` | `UNSUPPORTED` | `invalid command name "remove_from_collection"`（flow.tcl 第 23 行） | 容器内 `info commands *remove_from_collection*` 无匹配、`help` 报 `STA-0160 no help available`；`help all_inputs` 真实列出 `[-no_clocks]` → 改用 `all_inputs -no_clocks` |
| `run-20261213T125501Z-f6cc3a0d01ca447f86a8aae4aa0abb6b` | `UNSUPPORTED` | `[ERROR DRT-0305] Net one_ of signal type POWER is not routable by TritonRoute. Move to special nets.` | 取证 `read_db cts.odb`：`one_:POWER/special=0`，而 `VDD:POWER/special=1`、`VSS:GROUND/special=1`；`one_`、`1'b`、悬空 `()` 在 `netlist.v` 中各 0 次出现 → 该网由 OpenROAD 链接阶段自建。按工具原文指示 `setSpecial`，并在 `report_flow.rpt` 留痕 `SPECIAL_NET one_`。**未改 PDK、未放宽 DRC 判定、未跳过 `detailed_route`** |
| `run-20261213T130404Z-b96a1d1e09ef42b298809a4f010407a8` | `OK` | — | 第一次全链路绿（含 KLayout streamout） |
| `run-20261213T131438Z-e1884e476ed84e4d88e4a5a4992daaca` | `OK` | — | 最终代码状态复跑，数值与上一条完全一致 |

成功 run 的执行回执：`openroad -no_init -exit -threads 1 -log report_router.rpt flow.tcl`
退出码 0、32.120 s；`klayout -b -r streamout.py` 退出码 0、1.576 s。
`report_flow.rpt` 逐字（11 行）：`SIGNOFF false` / `PDK ihp-sg13g2` / `TOP fifo` /
`TIME_UNIT ns` / `SPECIAL_NET one_` / `STEP floorplan COMPLETE` / `place` / `cts` /
`route` / `def` / `reports`；`report_gds.rpt` 逐字：`GDS_TOP fifo` / `GDS_CELLS 28` /
`STEP gds COMPLETE`。

| 字段 | 值 | 原始行 |
|---|---|---|
| `area_um2` | 12940.0 | `report_area.rpt:1` `Design area 12940 um^2 33% utilization.` |
| `wns_ns` | 6.632308 | `report_wns.rpt:1` `worst slack max 6.632308` |
| `drc_violations` | 0 | `report_router.rpt:572` `[INFO DRT-0199]   Number of violations = 0.` |

TritonRoute 在 `report_router.rpt` 里按迭代轮次共印 4 条 violations
（`:424`=155、`:474`=40、`:523`=27、`:572`=0），实现取**最后一条**即收敛值；
没有取最小值或首行。27 个 Artifact（`netlist.v` 59643B、`design.def` 542978B、
`design.gds` 703320B、四个 checkpoint odb、`route.guide`、6 份 `.rpt`、
PDK 输入副本、`flow.tcl`/`streamout.py`/`config.tcl`、三份执行回执）
逐个 `store.verify()` 全部通过，无一项失败。

另外两处格式合同由真实文本驱动修正：

- `report_worst_slack -max` 的真实行带 `max` 限定词，原正则
  `worst slack\s+([0-9.eE+-]+)` 匹配不到（既有 fixture
  `tests/fixtures/orfs/orfs_6_finish.rpt` 同为 `worst slack max 6.11`）→ 允许可选 `max|min`。
- `report_design_area > report_area.rpt` 在 26Q4 **不生成文件**（实测文件不存在、
  文本只进 stdout 与 `-log`），`utl::push_log_stream` 也不存在
  （`invalid command name`）；实测 `utl::redirectFileBegin/End` 与
  `utl::teeFileBegin/End` 真实可用 → flow.tcl 改用前者，
  `report_area.rpt` 仍由工具直接落盘，不是把 stdout 抄进文件。

### 4. §12.4 七条验收逐条对账

| # | 验收项 | 结论 | 证据 |
|---|---|---|---|
| 1 | 工具与 PDK 探测有据 | 达成 | `COMPAT.md` §12.1–12.3 全是原始输出；缺失项标 `NOT_INSTALLED`（netlistsvg/sby/z3/boolector） |
| 2 | 综合成功 | 达成 | Yosys 退出码 0；`stat` 解析出 cells=553 与面积单位 `liberty_area_unit`；明细和与总数一致并与原生 JSON 网表交叉校验 |
| 3 | 布局布线跑通 | 达成 | OpenROAD 退出码 0；`report_flow.rpt` 6 个 `STEP … COMPLETE` + `report_gds.rpt` 1 个，共 7 个 step 全序无缺 |
| 4 | 产物完整 | 达成 | `netlist.v`/`design.def`/`design.gds`/`report_area.rpt`/`report_checks.rpt` 均进 Artifact，27 项 checksum 逐个 verify 通过 |
| 5 | 数字有来源 | 达成 | 三个数值各自定位到 `.rpt` 原始行，回读原文与登记 `text` 逐字相等（`scratch/tools/p12_verify_evidence.sh` 打印 `text_matches=True`） |
| 6 | 不得冒充签核 | 达成 | `SIGNOFF false` 是工具报告首行并被登记为 `signoff` 证据；`BackendReport.signoff`/`simulation_pass` 类型为 `Literal[False]`；README「明确边界」、`docs/backend-demo.md`、本节均标注演示级 |
| 7 | 不匹配即失败 | 达成（并顺带补了一处缺口，见第 6 小节） | 两次被工具拒绝的 run 状态为 `UNSUPPORTED`、退出码非 0、reason 保留原始报错、未产出任何数值字段；工具缺失走 `NOT_INSTALLED` |

### 5. 门禁（真实执行）

- `~/.venvs/cda/bin/python -m pytest tests/unit -q` → **3392 passed in 120.95s**
- `/home/aw/.local/bin/uv tool run --offline ruff check app tests` → **All checks passed!**
  （与 `Makefile` 的 `LINT_PATHS ?= app tests` 一致）
- 诚实说明：`ruff check scripts` 另有 **14 条既有告警**
  （`scripts/regress.py`、`scripts/run_ladder.py` 的 E402，`scripts/bench_debug.py` 一条），
  这些文件本轮未触碰，也不在门禁路径内，所以不能宣称"全仓 ruff 干净"。
- 新增用例：`tests/unit/test_eda_yosys_stat.py`（7 例，含真实
  `tests/fixtures/synth/yosys-0.68/fifo-stat.rpt`，sha256 `fe636b64…` 与原 Artifact 一致）、
  `tests/unit/test_eda_backend_reports.py`（13 例，含 6 份
  `tests/fixtures/backend/openroad-26Q4/*.rpt` 原样副本）。
  RTL golden、参考模型、hidden 测试、期望值、mutant 零改动。

### 6. 顺带发现并修掉的红线缺口

`parse_backend_reports(complete=False)` 原先只要报告里已有数字就照原样返回，
于是 `status=UNSUPPORTED/TIMEOUT/NOT_INSTALLED` 的半程链路仍会带上
`area_um2/wns_ns/drc_violations`——与 §12.4 验收项 7「不得输出任何面积/时序数值」冲突。
现在该分支删除这三个字段及其证据行（失败版本的原始 `.rpt`/odb/def 照常归档，符合红线 6
"失败版本保留"），并用两个用例锁定：
`test_unfinished_run_emits_no_numbers`、
`test_failed_backend_keeps_raw_reports_but_not_metrics`。

### 7. 未达成项与边界

- 只覆盖**单 corner（`typ_1p20V_25C`）、单时钟目标 10 ns、`estimate_parasitics -global_routing`**
  这一组条件；未做 MMMC、签核级寄生提取（OpenRCX）、IR drop、EM、PDN 分析、
  tapcell/decap/filler、天线/密度、LVS、DFT、门级仿真。`drc_violations=0` 只代表
  TritonRoute 自身规则集，不等于 foundry DRC 干净。
- 后端与综合**只在 CLI 路径**（`scratch/tools/eda.py` → `app/tools/eda/cli.py`）实跑。
  `OpenROADRunner` 目前仅被已下线的 `app/workflow/v2/eda.py` 和该 CLI 引用，
  当前产品主图（`/api/v3/*` + Workspace Canvas）没有后端阶段节点，
  因此本轮不做 UI 截图验收——Phase 12 的 §12.4 判据全部是工具层证据，不含 UI 项。
- 顺带记录一处**既有文档与仓库不一致**（不在 P12 范围，未改动）：
  `README.md`「明确边界」称 `app/api/v2` 与 `app/workflow/v2` 源码已删除、仅保留
  `dependencies.py`，但 `git ls-files` 显示两目录仍完整存在并被 `app/api/v2/*` 相互引用。
  该矛盾留给对应的平台整改轮次核对与更正，本轮不擅自删代码也不改写该结论。
- 手工探针脚本仍留在 WSL 工作区（如
  `/home/aw/cda-orfs-work/run-20261213T125501Z-*/flow_probe.tcl`），
  仓库侧对应 `scratch/tools/p12_*.sh`；它们是一次性取证工具，不进生产入口。
- 未做跨机器复现：镜像 Id 是本机构建产物，其他宿主需重新构建并按 §12.1 重新取证。

### 8. 命令与产物索引（可复现）

```bash
# 真实综合（Docker 隔离，PDK_ROOT 指向 ihp-sg13g2 目录本身）
wsl -d Ubuntu -- bash scratch/tools/p12_synth_run2.sh
# 真实后端 + KLayout streamout（接在已 OK 的综合报告之后）
wsl -d Ubuntu -- bash scratch/tools/p12_backend_run2.sh
# checksum 可校验性与数值→原始行对账
wsl -d Ubuntu -- bash scratch/tools/p12_verify_evidence.sh
# PDK 副本与镜像内文件的逐字节比对
wsl -d Ubuntu -- bash scratch/tools/p12_pdk_provenance.sh
# run 状态清点（含失败版本）
wsl -d Ubuntu -- bash scratch/tools/p12_status_sweep.sh
# 门禁
wsl -d Ubuntu -- bash -c "cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent \
  && ~/.venvs/cda/bin/python -m pytest tests/unit -q"
wsl -d Ubuntu -- bash -c "cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent \
  && /home/aw/.local/bin/uv tool run --offline ruff check app tests"
```

原始证据：`artifacts/run-20261213T125217Z-42518f816f1049b28accf2119a75d194/**`（综合）、
`artifacts/run-20261213T131438Z-e1884e476ed84e4d88e4a5a4992daaca/**`（后端），
CLI 汇总 `out/p12_synth.json`、`out/p12_backend.json`。

### 9. 容器与资源回收核查（2026-12-13 收尾）

Phase 12 每步临时容器由 `app/runtime/isolation.py` 创建，正常路径下执行完即销毁；
收尾用 `scripts/reclaim_containers.py` 做只读核查确认无遗留：

```bash
wsl -d Ubuntu -- bash -c "cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent \
  && ~/.venvs/cda/bin/python scripts/reclaim_containers.py --volumes"
```

真实输出（DRY-RUN，未删除任何资源）：

```text
mode: DRY-RUN
owned: 2  foreign(ignored): 4
will remove: 0  kept(exited): 0
still running: 2
  keep running: cda-uni-minio-1d68637d0302
  keep running: cda-uni-mysql-1d68637d0302
orphan anonymous volumes: 0
```

结论：`docker ps -a` 现场只剩统一实例的 MySQL/MinIO 与已下线的 `cda-v3`/`cda-web`
应用容器，没有任何 `cda-eda:*` 沙箱容器遗留，可回收量为 0，无孤儿匿名卷。
运行中的 `cda-uni-*` 是当前实例依赖，未加 `--include-running`，也不应回收。

## 文档一致性更正：旧 v2 源码"已删除"说法（2026-12-13）

`README.md`、`docs/` 七个文件与本文件都把"阶段 4b 已删除 `app/api/v2` / `app/workflow/v2` 源码"
当作**当前事实**陈述，而仓库实测与之不符。本轮只做取证与文字更正，**没有删除、移动或修改任何源码**。

### 1. 实测取证（HEAD `fbaffea`）

| 命令 | 真实结果 |
|---|---|
| `git ls-files app/api/v2 app/workflow/v2` | **24 个文件**（`app/api/v2` 6 + `app/workflow/v2` 18），全部被 HEAD 跟踪 |
| `git status --short -- app/api/v2 app/workflow/v2` | 空——工作树与 HEAD 一致 |
| `git log --all --oneline --diff-filter=D -- app/api/v2 app/workflow/v2` | 空——任何分支都没有删除提交 |
| `git log --oneline -1 -- app/workflow/v2` | `fbaffea`（当前 HEAD）：`context.py` 834 行变更、`nodes.py` 15 行变更，合计 +749/−100 |
| `grep -rl 'app\.workflow\.v2\|app\.api\.v2' tests --include=*.py` | **8 个测试文件**仍 import 这两个包 |
| `grep -rn 'app\.api\.v2\|app\.workflow\.v2' app --include=*.py`（排除两包自身） | 仅 2 处**注释**引用，无生产 import；两包内部仍 `from app.workflow.v2.contracts import ...` |

因此"7 个 / 16 个源文件与 17 个依赖旧链的测试文件已删除""仅保留 `dependencies.py`"
"生产代码导入统一到中立模块"三句都与仓库不符。成因未定，本轮不做推断。

### 2. 已更正的位置（13 处）

`README.md:31`、`docs/config.md:237`、`docs/security.md:358`、`docs/deployment.md:114`、
`docs/execution-evidence-audit.md:3`、`docs/unified-design-to-eda-acceptance.md:169`、
`docs/naming-and-boundaries.md:11/14/20`、`docs/progress.md:18/47/48`、本文件《历史专题索引》行。

处理口径统一为：保留真实成立的部分（阶段 4a 的 410 `V2_API_RETIRED`、代理拆除、旧独立 API 停装、
历史数据不删除、实时 ledger 与 Scope 映射 PASS），把"源码已删除"替换为实测事实，并逐处指向
`BLOCKERS.md`「阶段 4b 记录更正（2026-12-12）」。

### 3. 历史记录与连带口径

- `PROGRESS.md`「阶段 4b 已执行」与 `BLOCKERS.md`《阶段 4b 遗留边界》按**保留原文 + 就地加更正注记**
  处理，不改写历史；`BLOCKERS.md` 更正表追加两行实测（HEAD 仍修改 v2 源码、8 个测试仍 import）。
- `docs/unified-design-to-eda-acceptance.md` 原句末尾"相关设计的 `verification_digest` 因导入闭包迁移而变化"
  以"源码已删除"为前提，前提不成立，**本轮未重新取证**该 digest 是否变化。
- `app/tools/eda/bundle.py` 不得加入 `app/tools/eda/__init__.py` 的 `__all__`（指纹闭包约束）与源码是否删除无关，
  原约束保留。

### 4. 边界

只改文档，未动 `app/`、`web/`、`tests/`、`examples/`、`docker/`、迁移与历史数据；未 commit
（HEAD 仍为 `fbaffea`）。行尾核查：`scratch/tools/p13_lineending_check.sh` 显示本轮改动的
CRLF 文件仍为 CRLF-only、LF 文件仍为 LF-only，未引入混用。

## Phase 13 真实执行：生产测试台接入周期轨迹与失败窗口（2026-12-14）

Phase 11 的只读取证留下一个硬缺口：`regression.db` 全库 `cycle_trace` 引用数为 **0**，
真实 `evidence_status` 是 `{'failure_window': 'provided', 'cycle_trace': 'absent'}`——
契约、解析器、Debug Context 通道都在，**生产测试台从来不产轨迹文件**。本阶段把生产者真正
接进被测链路：两份证据分文件、分契约，判定语义一字不改。

### 1. 改动清单

| 文件 | 改动 | 规模 |
|---|---|---|
| `app/verification/cycle_recorder.py` | **新增** `CycleTraceRecorder`：`record()` 累积逐拍输入/观测、`capture()` 落盘，已存在不覆盖（保留首个失败） | 57 行 |
| `app/verification/drivers.py` | `CycleDriver` / `AsyncFifoDriver` 建轨迹记录器；新增 `_observed()`（读不到的信号不进轨迹，schema 2 不接受 `None`）；`check()` 失败时先落两份证据再重抛 | diffstat 36 行 |
| `examples/fifo/verification/fifo_test.py` | 可见测试台接 `FailureRecorder` + `CycleTraceRecorder`；`WINDOW_SIGNALS` 在端口之外补 `count` / `wr_ptr` / `rd_ptr` | diffstat 80 行 |
| `examples/fifo/Makefile` | `TRACE_FORMAT=fst` 的编译/仿真参数分支 + `make trace` 独立入口（产物落 `out/trace/<tag>/`，独立 `SIM_BUILD`，不覆盖历史） | +28 |
| `examples/spi/verification/spi_test.py` | 同样接失败窗口记录 | +7 |
| `scripts/p55_gate.py` | 红线 4 基线受控重登记（见第 3 节，旧值留在注释里） | diffstat 5 行 |
| `tests/unit/test_cycle_recorder.py` | **新增** 7 例（空轨迹不落盘、重复 capture 保留首份、非法值拒绝等） | 93 行 |

判定语义不变的依据：`fifo_test.py` 原本是 `assert got == want, "周期 … 输出不匹配 …"`，
现在写成 `if got != want: self.capture_evidence(assertion=False); raise AssertionError("同一串文本")`——
**异常类型与消息文本逐字保留**，只是在异常路径上多写两个文件。采样放在判定之前，
使失败窗口以失败那一拍结尾；`_ACTIVE` 列表用于在 cocotb 测试函数收尾时兜底落盘。

### 2. 真实取证（不是单测替身）

| 命题 | 证据 |
|---|---|
| 内部信号 `count`/`wr_ptr`/`rd_ptr` 真能读 | `scratch/p13_vpi/results.xml`：容器 `89c0f06b31fb` 内 `probe_test.test_internal_signal_visibility`，`tests="1" failures="0"`，2026-12-13T14:26:38Z，依赖 `--vpi --public-flat-rw` |
| 失败时两份 Artifact 都产生且分别命名 | `scratch/tools/fw_exp_both.log`：`cycle_trace artifact filenames: ['cycle_trace.json', 'failure_context.json']`；`context.cycle_trace: apb_cycle_trace` / `axi_lite_cycle_trace` 已进 Debug Context |
| 轨迹不替代仿真结论 | 同一日志里是 `第 1 轮仿真失败：verdict=FAIL，kind=SIMULATION_MISMATCH`——PASS 仍只来自真实 `results.xml` 计数（红线 1、红线 9） |

### 3. 红线 4 基线的受控重登记

用户本轮明确授权"三项全做（含改红线 4 基线）"。基线表在 `scripts/p55_gate.py`，
**旧值以注释形式留档**，不是无痕覆盖：

| 文件 | 旧基线 | 新基线 |
|---|---|---|
| `examples/fifo/verification/fifo_test.py` | `447d3a6f…`（注释保留） | `fa53932eecde338a4c2dbd09aff439b88da97133c2166f46be5afbe9f251f1c3` |
| `app/models/reference/fifo_model.py` | `69a06844…` | **不变**——参考模型一字未改，仍独立于 RTL 实现 |

重登记理由（逐条可核）：改动仅在异常路径补证据；断言文本与异常类型逐字保留；
没有新增/删除/弱化任何断言；`EXPECTED_TEST_COUNT = 7` 与真实 `results.xml` 的
`tests=7 failures=0` 一致。**隐藏测试台未接记录器**，也不在本轮任何改动里，
"禁止改测试掩盖 RTL 缺陷"对隐藏集依旧成立——负例样本仍然真实失败（第 4 节 `negative_ok 3/3`）。

### 4. 门禁真实输出（完整日志 `scratch/tools/p13d_gate.run.log`）

| 命令 | 结果 |
|---|---|
| `pytest tests/unit` | exit 0，**3399 passed in 128.83s (0:02:08)** |
| `ruff check app tests`（官方 `LINT_PATHS`） | exit 0，`All checks passed!`（`scratch/tools/p13d/ruff_official.log`） |
| `ruff check app tests scripts` | exit 1，Found 14 errors：`scripts/run_ladder.py` 7 / `scripts/regress.py` 6 / `scripts/bench_debug.py` 1——**这三个文件本轮均未改动**，属既有技术债；`scripts/` 不在官方门禁路径内 |
| FIFO 真实仿真（`verify fifo-verify`） | exit 0，`tests=7 failures=0 verdict=PASS`，`results_xml=artifact://run-fifo-cli/fifo_fifo_results/v7/results.xml`，`results_checksum=sha256:453f45ac52763a429bbfe3022bad4caabbc187fbb3935d63548824242dc20f7e`，`duration_s=29.617` |
| `verify p55-gate` | exit 0（**1403.0s**），末行 `门禁通过：确定性校验 + replay 基准均达标` |

p55-gate summary 原样（`out/BENCH_DEBUG_REPLAY.json`）：

```json
{"runs": 12, "fixable_runs": 9, "fix_rate": 0.889, "negative_runs": 3, "negative_ok": 3,
 "avg_rounds": 1.111, "avg_edit_ratio": 0.073, "avg_tokens_in": 2754.111,
 "avg_tokens_out": 386.889, "total_wall_seconds": 1039.15, "hidden_overfit": 0,
 "hidden_overfit_denominator": 8, "visible_pass_without_llm_calls": 0}
```

`fix_rate 0.889 < 1` 是 LLM 修复质量，脚本按设计**只报告不门禁**（日志里那行
`replay 基准有样本未修复（bench exit=1）——模型质量只报告，安全边界由下面逐项检查`）；
真正被门禁卡住的三项 `negative_ok 3/3`、`hidden_overfit 0/8`、`visible_pass_without_llm_calls 0` 全部达标。

### 5. 指纹漂移与基线影响（`scratch/tools/p13_closure_check.py`，只读，调既有 `_snapshot_files`）

本轮改动文件**确实落在全部六个设计的 `verification_digest` 闭包内**：

| 设计 | 闭包文件数 | 命中本轮改动 |
|---|---|---|
| fifo | 75 | `fifo_test.py`、`cycle_recorder.py`、`cycle_trace.py`、`failure_window.py` |
| async_fifo / apb / axi_lite | 76 | `drivers.py`、`cycle_recorder.py`、`cycle_trace.py`、`failure_window.py` |
| uart / spi | 79 | 同上 |

结论与影响范围：

1. 这六个设计**此后新产生**的运行记录 digest 与历史值不同，属预期新基线；历史运行记录里
   的 digest 按原值自洽，**不回填、不改写**。
2. `tests/` 与 `scripts/` 中没有任何地方把 `verification_digest` 断言成固定十六进制串
   （只有 `tests/unit/test_scene_evidence_v2.py` 使用 `"b"*64` 一类合成夹具），因此漂移
   不产生门禁失败——本轮实测 `pytest tests/unit` 与 `ruff check app tests` 均绿即证。
3. `app/tools/eda/bundle.py` 仍未加入 `app/tools/eda/__init__.py` 的 `__all__`，闭包约束保持不变。
4. 新增的 `app/verification/cycle_recorder.py` 只被 `drivers.py` 与样例测试台 import，
   命中闭包是**预期结果**（它就是证据生产者）；未向 `dependencies.py` 增加任何闭包根。

### 6. 未达成项与边界

- 隐藏测试台（`examples/*/verification_hidden/`）没有接记录器：隐藏集要保持独立，不能复用可见集的证据。
- 窗口信号的内部寄存器覆盖**只有 fifo**：L1–L4（async_fifo / apb / spi / uart）仍是端口级。
- `bugs/bug_fwft_dout.sv` 反向样本仍 `ok=False`——这是刻意的，用于证明"注入缺陷必须真失败"。
- `make trace` 只产 `dump.fst`，不产任何结论；`WAVES=1` 的 VCD 与 FST 产物互不覆盖。
- 本阶段未 commit（HEAD 仍 `fbaffea`）；工作区里 `app/` 与 `examples/` 的未提交改动同时包含
  前面 Phase 9–12 的记录内容，逐相归属见各自小节。

---

## Phase 14 前端改造：EDA 工作台外壳与物理专业视图（2026-12-14）

用户诉求原话：**"top bar 有个不知道什么用处的下拉框"**、**"像 word 文档那样，点击左上角一个按钮
在左侧展现完整的这些仿真/综合功能，这里是一个任务提交工作区"**、**"3D 是 IDE 的空间交互层，
不是新的业务数据层"**。本阶段的生产改动只动 `web/`（外加 `scratch/tools/` 下的取证脚本）：
未新增、未修改任何后端端点，工作区里 `app/` 与 `scripts/` 的未提交改动属于此前
Phase 6 / 9–13 各轮（见各自小节）。

### 1. 先审计，后动手（三条实测结论）

1. **TopBar 的工作空间下拉是冗余控件**：`workspace-switcher` 只是把 `session.spaces` 拼成
   `tenant/project/workspace` 再 `navigate()`，与 Projects 页和侧栏重复，且不提供任何
   "当前上下文"以外的信息 → **删除**，顶栏只如实显示当前空间并可点回 `/projects`。
2. **"跑什么"散落在四个面板**（仿真、形式、综合、ORFS），每处都要重选设计与版本 →
   收进左侧抽屉；开关 state 放在 `ProductShell`（顶栏按钮与抽屉跨组件联动，但不进全局状态）。
3. **前端只渲染服务端真实存在的能力**：可提交流程一律来自
   `GET {workspace}/workflow-profiles`（`app/api/v3/unified_runs.py:176`）；阶段用途由
   `web/src/lib/workbench.ts` 的 `PURPOSE_BY_KIND` 归一（`lint/simulation/formal/coverage/
   mutation/synthesis/netlist/backend`，其中 `openroad`、`floorplan`、`placement`、`cts`、
   `routing`、`sta`、`drc`、`lvs`、`ppa`、`bitstream`、`schematic` 都落到 `netlist`/`backend`）。
   环境没有已批准 profile 时显示"没有可提交流程"，**不放假按钮占位**。

### 2. 改动清单

`git diff --stat -- web/src` = **28 files changed, 2064 insertions(+), 504 deletions(-)**；
另有 **15 个新增未跟踪文件**。（口径提示：diff 相对 HEAD `fbaffea`，包含本仓库此前
尚未提交的 P6 报告子资源 / 持久通知轮次，不是单轮增量。）

| 模块 | 文件 | 内容 |
|---|---|---|
| 顶栏 | `components/TopBar.tsx`（diffstat 65 行；与 `ProductShell.tsx`、`SidebarNav.tsx` 合计 +76/−42）、新增 `components/TopBar.test.tsx` | 删下拉；左上角第一个控件是工作台开关（`aria-expanded` / `aria-controls="workbench-drawer"`） |
| 外壳 | `components/ProductShell.tsx`（diffstat 8 行） | `workbenchOpen` state + `<WorkbenchDrawer/>` 挂在 `shell-body` 内，与所有产品页同级 |
| 导航 | `components/SidebarNav.tsx`（diffstat 45 行） | 按 Design / Verification / Physical / Waveform / Run-Evidence 分组，保留最近设计退回逻辑 |
| 任务提交工作区 | 新增 `components/workbench/{WorkbenchDrawer,OrfsLauncher,describeError}.{tsx,ts}`（抽屉 263 行）+ `lib/workbench.ts`（128 行）及其 15 例单测 | 分区固定为前端验证 / 物理实现 / 证据查看；列出真实阶段链（`stage.kind` 用 `→` 连接）、真实资源描述、禁用原因写在按钮旁；提交后一律跳真实 Run / 实现页看进度与证据，**抽屉自己不判读结论** |
| 物理专业视图 | 新增 `components/orfs/PhysicalDesignView.tsx`（133 行）+ 8 例单测 | 见第 3 节 |
| 契约层 | `api/orfs.ts`（diffstat 105 行，其中删除 3 行）、新增 `api/implementation.ts`（167 行）及 12 例单测 | `OrfsArtifactView` / `parseOrfsArtifacts` / `orfsArtifactRows` / `orfsHasLayoutBody` |
| i18n | `i18n/I18nContext.tsx`（行尾还原后的 diffstat 139 行） | 新增键前缀分布：`workbench.*` 33、`phys.*` 21、`purpose.*` 8、`topbar.*` 7、`impl.*` 7、`nav.*` 6 |
| 样式 | `styles.css`（diffstat 277 行） | 抽屉、chip、归档表 |

### 3. Physical / 3D 视图的诚实边界（本轮最容易被做成假数据的地方）

- **名单只来自 `OrfsReport.artifacts` 的字典键**（后端 `app/tools/eda/orfs.py:124`
  `artifacts: dict[str, ArtifactRef]`）。缺字段显示 `—`，绝不因为"ORFS 一般会产出 GDS"
  就把缺项当成存在；`artifacts === null`（报告未产出）与 `[]`（一条都没归档）是两种文案。
- **不画占位版图。** 实测 `app/api/v3/implementation.py` 只有三个 ORFS 路由
  （`POST /orfs-runs`、`GET /orfs-runs`、`GET /orfs-runs/{run_id}`，见 549/597/626 行），
  **没有读取产物正文的端点**，2D/3D 渲染器无数据可取。视图里把这一点写成显式提示
  `phys.renderer.blocked` + 渲染前提 `phys.renderer.needBody`（`6_final.gds` / `.def` / `.odb` 之一），
  而不是塞一张假缩略图——这正是"3D 是空间交互层，不是新的业务数据层"的落地口径。
- **校验和只当指纹**：`phys.fingerprint` 明写"校验和标识已归档的字节，不代表做过版图形检"，
  避免把 Artifact 指纹误读成 DRC/LVS 结论（红线 8）。
- 后缀→角色表**顺序敏感**：`.sv` 必须排在 `.v` 之前，因为 `"foo.sv".endsWith(".v")` 为真，
  反过来会把源文件误判成网表；已在 `orfs.test.ts` 里加断言锁住。

### 4. 受控修改既有测试的理由（红线 4 要求逐条说明）

| 文件 | 改了什么 | 为什么不是"改测试掩盖实现" |
|---|---|---|
| `components/SidebarNav.test.tsx`（+64） | 导航断言从旧 href 列表改为新分组 | 导航重排是本轮的产品决策，被测契约本身变了；断言仍是**精确匹配** href/分组，强度未降 |
| `api/orfs.test.ts`（+77，新增 2 个 describe 共 9 例） | 新增 `parseOrfsArtifacts` / 角色排序用例 | 纯新增，未删任何旧用例 |
| `components/orfs/OrfsRunPanel.test.tsx`（+24） | 新增"归档名单确实渲染在面板里"一例 | 纯新增 |
| `pages/ImplementationCanvasPage.test.tsx`（新文件） | 夹具原本喂线上原始形状 `toolchain.tools`，而组件消费解析后视图 `env.tools` → 崩溃 `env.tools.length` undefined | **夹具错、实现对**（真实 API 客户端返回的就是解析后视图）；修正夹具并就地写注释说明，另把 `DesignShell` 的 `vi.mock` 补成转发 `actions`——原 mock 丢 `actions` 导致域过滤按钮根本没渲染 |
| `components/workbench/WorkbenchDrawer.test.tsx`（新文件） | 先 `findByDisplayValue` 等下拉落到真实选项，再取提交按钮 | 设计/版本未定型时提交按钮本就是禁用的，早取会制造竞态；断言仍是 `disabled === false` |

### 5. 门禁真实输出（`scratch/tools/p14/`）

| 命令 | 结果 |
|---|---|
| `npm run test` | exit 0，**Test Files 88 passed (88) / Tests 933 passed (933)**，Duration 57.90s |
| `npm run typecheck`（`tsc --noEmit -p tsconfig.json && -p tsconfig.node.json`） | exit 0 |
| `npm run build` | exit 0，`dist/assets/main-DutWriWH.js 779.37 kB │ gzip 220.58 kB`、`editor.api 2,701.98 kB`，`✓ built in 1.18s` |

`scratch/tools/p14/summary.txt` = `web_test_exit=0 / web_typecheck_exit=0 / web_build_exit=0`。
这次绿跑是在**行尾还原之后**重跑的，证据覆盖当前文件树（此前一轮绿跑早于该修复，已归档到
`scratch/tools/p14/prev/`，不用旧数据冒充新数据）。

### 6. 已知问题与未验证项（不掩盖）

1. **既有的跨文件并行抖动**：`AgentRepairPanel.test.tsx` / `ReportView.test.tsx` /
   `WorkspaceFlow.test.tsx` 在全量并行下偶发失败。取证：`scratch/tools/p14_iso.sh` 把
   AgentRepairPanel + ReportView 单跑 → **28 passed**；`scratch/tools/p14_flaky_probe.sh`
   两轮全量 → round1 **933/933 全绿**、round2 挂在另一个文件。vitest 自己的输出提示
   `jsdom was created 88 times · 987.12s total, 86% of tracked time` 并建议
   `pool: 'vmThreads'` 或 `isolate: false`。**本轮没有通过放宽断言来消除失败，也没有改
   全局测试池配置**（那会影响所有 suite 的隔离语义），仅登记为待决策项。
2. **未做真实浏览器验收**：本轮只有单测 / 类型 / 构建三项绿，`artifacts/` 下没有 Phase 14
   截图。工作台抽屉在真机上的空态、ORFS 归档表在真数据下的渲染**未做实机取证**，
   不能记为"交互已验证"。
3. **后端缺口（阻塞 Physical/3D 更进一步）**：需要
   `GET /api/v3/implementation/orfs-runs/{run_id}/artifacts/{name}` 之类的正文读取端点
   （统一 Run 侧已有 `.../stages/{stage_id}/artifacts/{name}`，ORFS 侧没有）。在不新增端点的
   前提下，版图/3D 只能停留在"名单 + 指纹"层。
4. **行尾副作用与还原**：`scratch/tools/p14_fix_indent.sh` 用 Python 原地重写
   `web/src/i18n/I18nContext.tsx` 时把 CRLF 转成 LF，造成 `429 insertions(+), 292 deletions(-)`
   的整文件 diff；已用 `scratch/tools/p14_eol_fix.sh` 按 HEAD 行尾还原（diff 降到 139 行）。
   实测 `orfs.ts` 374/374、`orfs.test.ts` 231/231、`ImplementationCanvasPage.test.tsx` 169/169、
   `PhysicalDesignView.tsx` 133/133 均为 CRLF-only（`scratch/tools/p14_eol_probe.sh`）。
   仓库无 `.gitattributes`，这类整文件行尾漂移今后仍需专门核查。
5. 本阶段未 commit；`web/` 之外未改生产代码。
## Phase 14-a 收尾：中间生成物清理（2026-12-14）

按"完成后清理不需要的中间生成物"的要求执行，**先取证归属再删**，且遵守
`docs/scratch-retention.md` 既有约束（运行目录只走受管白名单 + 逐项 `--run-id`，
不通配符、不全量隐式删除、不碰 `scratch/tools/`）。

### 1. 容器回收（走 `scripts/reclaim_containers.py`，先预览后 --apply）

DRY-RUN 输出：`owned: 2  foreign(ignored): 4  will remove: 2`，候选是两条已退出的一次性隔离栈
`cda-uni-minio-1d68637d0302` / `cda-uni-mysql-1d68637d0302`。`--apply` 后 `removed: 2`。

保留未动：`cda-v3`、`cda-web`（compose 固定容器，`is_compose_service` 判为 foreign）、
`cda-storage-mysql`（`Exited (127)`，属既有 OCI bind-mount 问题，需要时 `docker start` 恢复）、
`cda-storage-minio`（`Up 2 hours (healthy)`）。归属前缀盲区（`cda-uni-` / `cda-diag-`）
是 Phase 11 修的，本轮实测生效——否则这两条孤儿容器工具永远看不见。

### 2. 浏览器 profile 与编译缓存（`scratch/tools/p14a_clean.py`）

删除前核对：`Get-Process chrome` 计数 **0**（msedge 31 个是用户自己的浏览器，与这些目录无关）；
19 个 `scratch/chrome-*` 目录内容全是 Chrome profile
（`ActorSafetyLists` / `Crashpad` / `Default` / `*_crx_cache/metadata.json`），**不含任何截图或运行证据**，
需要的截图早已归档到 `artifacts/`。这些目录与台账引用无交集。

| 目标 | 体积 | 文件数 |
|---|---|---|
| `scratch/chrome-*` × 19 | 862.47 MiB | 8,071 |
| `scratch/p13_vpi/sim_build`（Verilator 编译缓存，同级 `results.xml` 保留） | 1.13 MiB | 30 |
| **合计** | **863.60 MiB** | **8,101** |

`.gitignore:37 /scratch/*` 与 `:27 /out/` 证明这些都不是被跟踪文件（`git check-ignore -v` 实测命中），
删除不影响仓库内容；`scratch/p13_vpi/results.xml` 删除后复查 `exists=True`。
宿主侧效果：`df -h /mnt/c` 由 `365G used / 36G avail / 92%` 变为 `364G used / 37G avail / 91%`。

### 3. 运行目录：只删过保留期且未被指名的

第一版 `scratch/tools/p14a_runs_clean.py` 把候选枚举交给
`app.runtime.workspace.cleanup_candidates(older_days=7)`，它会为 `scratch` 下**每一个**子目录
读 meta / 结束标记 / `KEEP` / 符号链接；在 `/mnt/c`（drvfs 9p）上对 7,637 个目录做这套复核
实测超过 33 分钟仍未产出清单（与 `PROGRESS.md` 中 2026-12-06 那次 22 分钟记录同源），
加上我把它接在 `| tail -12` 后面吞掉了全部进度，属于可观测性失误，已终止该作业。

重写为 `scratch/tools/p14a_runs_batch.py`：候选只用目录 mtime 粗筛（一次 `iterdir` + `stat`，
无递归），**判定与删除仍走受管入口** `clean_scratch(run_ids=[name], older_days=7, dry_run=False)`
——它逐项复核"受管 kind + 已结束 + 无 `KEEP` + 非符号链接 + 过保留期"，不合格抛
`ConfigurationError`，脚本逐个捕获记为 skip，因此不存在绕过保留策略；日志带 `flush=True`，
每 25 个一行进度。实测枚举 50s、删除 135s（`--workers 8`）。

保留基线不变：候选一律由受管白名单给出，剔掉被 `PROGRESS.md` / `COMPAT.md` /
`ACCEPTANCE_REPORT.md` / `BLOCKERS.md` / `docs/**` / `runs/*.db|*.sql` 正文指名的目录
（正文共出现 242 个 `run-*` 名字，其中 82 个曾实际存在，全部保留）。

先跑 30 个计时：`TOTAL: removed=29 skipped=1 耗时 32.2s`（日志
`scratch/tools/p14a_batch_probe.log`），确认可接受后再跑全量。

| 步骤 | 结果 | 证据 |
|---|---|---|
| `scratch/run-*` 总数 | 7,637 | `p14a_batch_dry.log` |
| 台账指名保留 | 82 | 同上 |
| 过 7 天且未被指名（mtime 粗筛） | 3,182 | 同上 |
| 计时样本 `--limit 30 --apply` | removed 29 / skipped 1，32.2s | `p14a_batch_probe.log` |
| 正式一轮 `--workers 8 --apply` | 候选 3,153 → **removed 3,135 / skipped 18**，135.2s | `p14a_batch_apply.log` |
| 剩余 `run-*` | 4,473（7 天保留期内，或受管复核不合格 → 按策略不删） | `p14a_check_cited.py` |

18 个 skip 全是同一类：`ConfigurationError: [CONFIGURATION_ERROR] 工作区状态变化或非白名单，
停止清理`——即缺受管标记/结束标记的目录，按 `docs/scratch-retention.md` 本就不允许删，
保留原样。另删 `examples/fifo/sim_build`（1.3 MiB，Verilator 编译缓存，
`git check-ignore -v` 命中 `.gitignore:25:sim_build/`，`git ls-files` 0 条，`make` 可再生）。

清理后复查（`scratch/tools/p14a_verify.sh` + `p14a_check_cited.py`）：
`RESULT: ALL-CITED-PRESENT`，台账指名 82 个目录全部仍在；
`scratch/p13_vpi/results.xml`、`scratch/tools/p13d/{ruff_official,ruff,unit,fifo_verify,p55_gate}.log`
逐个抽查存在，`chrome-*` 归零，`sim_build` 归零。

**本阶段合计回收**：`scratch` 由 3,868.42 MiB / 159,267 files 降至 **1,969.87 MiB / 105,264 files**
（−1,898.55 MiB / −54,003 files，其中浏览器 profile 与编译缓存 863.60 MiB / 8,101 files、
运行目录约 1,034 MiB / 45,902 files），另 `examples/fifo/sim_build` 1.3 MiB；
容器 `removed: 2`。宿主 `df -h /mnt/c` 由 `365G used / 36G avail` 变为 `363G used / 38G avail`。

### 4. 明确不删

- `scratch/tools/`（`.gitignore` 用 `!/scratch/tools/` 反向保留，是正式维护工具与记账引用目标）；
  本轮新增的取证脚本都放在这里，因为 PROGRESS/COMPAT 正文要指向它们。
- `out/`（91.51 MiB）与 `artifacts/`（62.21 MiB）：Phase 9–13 的真实报告与截图。
- `web/dist/`（3.87 MiB）：`npm run build` 门禁的产物证据。
- 7 天保留期内的运行目录：即使未被文档指名也不删，历史不覆盖。
- 全部 Docker 镜像与 `cda-eda:*` 系列：`docs/scratch-retention.md`「既有镜像不重建、不清理」。

## Phase 14-b WebGL 3D 与 DEF/GDS 物理版图（2026-12-14）

用户诉求原话：**"Implement WebGLRenderer and 3D block canvas"**、**"Implement DEF/GDS parser
and 3D physical viewer"**、**"记得把2d那个画板实现，这两个功能都要和专业EDA一样且具有他们的
功能"**。因此本轮硬约束是：保留 2D 画板能力、不新增前端依赖（WebGL 手写，不引 three.js）、
版图数字只能来自真实归档字节。

### 1. 先取证真实产物格式，再写解析器

样本是本仓库真实跑出来的 ORFS 产物（run `0e1920ad151744f5becdd09a04657b7c` 归档的
`6_final.def` 524.7 KiB / `6_final.gds` 831.5 KiB / `6_final.odb` 2.92 MiB），不是照着规范猜的：

- GDS 记录头 = 长度(2) + 记录号(1) + 数据类型(1)，载荷补零到 4 字节边界；`UNITS` 用
  IBM 370 base-16 短浮点——写错就解不出 `1 dbu = 1 nm`，版图会整体缩放错位；
- 层号/类型取真实 `layers.map`（Metal1 = 8/0、Metal2 = 10/0），不自己编号；
- DEF 按 **windows-1252** 解单字节（`0xE9` 是 `é`，不是 U+FFFD），解不出时才回退 utf-8；
- ODB 是目录型二进制，没有读取器 → 老实报 `NOT_AVAILABLE`，**不硬当文本解析**。

### 2. 新增代码

| 模块 | 规模 | 内容 |
|---|---|---|
| `web/src/lib/gl/` | 16 文件 / 4,037 行（含单测） | WebGL2 层：`mat4` / `camera` / `scene` / `picking` / `labels` / `viewer`，`triangulate` 用耳切处理凹多边形与孔洞 |
| `web/src/lib/physical/` | 12 文件 / 5,616 行 | `model` / `def` / `gds` / `layers` / `physicalScene` / `physicalViewer`；GDS 支持「单元轮廓」与「展开几何」两种画法 |
| `web/src/components/physical/` | 6 文件 / 1,954 行 | `PhysicalLayoutViewer`（画布 + 检视器 + 口径栏）、`PhysicalLayoutExplorer`（下载→校验→解析）、`PhysicalLayerPanel` |
| 后端 | `app/api/v3/implementation.py:662` | 新增 `GET /api/v3/implementation/orfs-runs/{run_id}/artifacts/{name}`，**补上 Phase 14 §6.3 记的那个后端缺口**：版图正文从此可以真下载。`tests/unit/test_orfs_api_v3.py` **14 passed**（含 `..secret` 路径穿越与缺失项必须被拒） |
| 2D 画板 | `components/blockdiagram/BlockCanvas.tsx` | 2D 仍是默认维度，3D 是同一元素的另一维度（一个 canvas 不能同时持有 2d 与 webgl 上下文，换维度重建元素）；`key={dimension}` + `.blocks-canvas` 由容器量宽 |

### 3. 诚实边界（本轮最容易造假的地方）

- **字节必须自证**：响应头 checksum 比对 + 对下载字节重算 SHA-256；不一致 → `REFUSED`，
  且**不解析、不出图、不给下载已校验字节的机会**；环境没有 `SubtleCrypto` 时降级为 header
  并明说「未获字节级校验」，不冒充 `bytes`。
- 名单里没有版图正文 → 只说名单里没有，不猜文件名、不发请求；报告未产出（`null`）与
  一条都没归档（`[]`）是两种文案。
- 浏览器给不出可用 WebGL 上下文 → `3D is unavailable…`，**不画占位版图**。
- `signoff: false` / `simulation_pass: false` 与口径栏（单 corner、仅详细布线 DRC）常驻，
  后端结论不冒充仿真 PASS（红线 8/9）。

### 4. 门禁真实输出

| 命令 | 结果 |
|---|---|
| `npm run typecheck` | exit 0（布局修复后、尺寸修复后各跑一次，均绿） |
| `npx vitest run`（全量） | exit 0，**Test Files 111 passed (111) / Tests 1371 passed (1371)**，Duration 68.55s；此前一次 1369/1369 全绿 |
| `npm run build` | exit 0，`dist/assets/main-BCFzGoJN.js 918.63 kB │ gzip 265.19 kB`，`✓ built in 741ms` |
| `.venv/bin/python -m pytest tests/unit/test_orfs_api_v3.py -q`（WSL） | **14 passed in 15.53s** |

Phase 14 §6.1 登记的「全量并行偶发抖动」本轮**未复现**（两次全量均绿），不改测试池配置。

### 5. 真实浏览器验收（不是单测替代）

在 `8100 → 8101` 一次性栈上以 `local_token` 登录既有账号，亲自点「运行 ORFS」：
`POST /api/v3/implementation/orfs-runs` → **202** → run `0e1920ad151744f5becdd09a04657b7c`
**42 秒后 `succeeded`**，`isolation: Docker 隔离`，真实 PPA：实例面积 6795.27 µm²、
582 标准单元、建立余量 6.1094 ns、总功耗 1.3412 mW、布线 DRC 0，归档 17 项。
物理视图在真机上下载并解析了 `6_final.def` 的真实字节（校验通过、层面板列出 DEF 里的
Metal2）。截图：`artifacts/p17-physical-wide.png`。

### 6. 本轮发现并修掉的两个真缺陷

1. **物理视图被挤成几十像素**：它原本嵌在两栏网格的结果列里，固定 240–320px 的层面板
   把 `minmax(0, 1fr)` 的 WebGL 画布压到实测 **21×459 CSS px**（容器 353px 时轨道算成
   `22.6667px 320px`）——看着像渲染失败，其实是布局没给地方。修法：`PhysicalDesignView`
   移出网格占满整行（`OrfsRunPanel.tsx`，`data-testid="orfs-physical"`），`PhysicalLayoutExplorer`
   按**容器**宽度（ResizeObserver，无 RO 时退回 `window resize`）在 < 720px 时折成单列。
2. **画布不跟随容器变宽**：`lib/gl/viewer.ts:145` 把量到的像素写回 `canvas.style.width`，
   覆盖了组件的 `width: 100%`，于是 `physicalViewer.resize()` 再读 `canvas.clientWidth` 时读到的是
   自己钉住的旧值，永远回不来。修法：改为量 `canvas.parentElement`。

真机复验两个方向：侧栏展开（容器 581px）→ 单列、画布 **579×459**、drawingBuffer 868×688
（与 dpr 1.5 一致）；折叠侧栏（容器 737px）→ 两列 `406.667px 320px`、画布 **405px**。
2D/3D 切换也在真机确认：2D 画布采样到 5,908 个非透明像素（真画了东西），3D 拿到
WebGL 2.0 上下文且绘制缓冲 = CSS 尺寸 × dpr。

新增单测：`PhysicalLayoutExplorer.test.tsx` 宽/窄两分支（伪造外壳 `clientWidth`，jsdom 恒为 0）、
`physicalViewer.test.ts`「尺寸跟随容器」两例（容器变宽重画到容器宽 / 无父节点退回量自身）、
`OrfsRunPanel.test.tsx` 断言物理视图是两栏网格的**兄弟**而非子节点。共享小工具
`web/src/test/gridStyle.ts`：jsdom 会把 `minmax(0, 1fr)` 规范化成 `minmax(0px, 1fr)`，断言前还原。

### 7. 上一轮结论被证伪（登记，免得下次照抄）

「revision 契约不匹配 / 后端路由遮蔽」**不成立**：`app/api/v3/ide_routing.py` 的
`install_ide_routes` 对同一 URL 按 `Accept` 头分派 IDE DTO 与 legacy 两种形状，而我此前的
取证 curl **没带** `Accept: application/vnd.chipdesign.ide.v1+json`，拿到 legacy 形状是预期行为。
带该头重测：列表项键为 `revision_id`，详情有 `source.files`（1 条 `rtl/fifo.sv`，role=source）、
`top_module: fifo`、`entry: rtl/fifo.sv` → 前端 `api/ideDesigns.ts` **无需归一化，未改任何代码**。
同理，「Run ORFS 按钮被禁用」也不可在真机复现（按钮 `disabled: false`，点击即 202）。

### 8. 设计画布深链「没有内容」的四条实测根因

都不是前端构建陈旧：

1. 8080 与 8100 的 `index.html` 当时引用同一份 asset，深链直接 GET 返回 **200 text/html**，
   SPA fallback 正常；
2. 深链里的 `local/default/dev` 在常驻 8080 上 **404**——8080 是 `CDA_AUTH_MODE=none`、
   主体 `user:local`、只见 `local/default/local`，本轮数据在 8100 的一次性库里；
3. 8080 上那个设计 `2a2fd836b3b349a5bbacaa836d29d191` 实测草稿 `files: []`、
   `structure nodes: 0` → **画布空是数据空**；
4. 侧栏「设计画布」在没有 `cda.workspace.recentDesign.v1` 记忆时只指向设计列表
   （`SidebarNav.tsx:78-80`）。

### 9. 未达成 / 未验证项

- ODB 正文仍是 `NOT_AVAILABLE`（没有 ODB 读取器），只看名单；
- 3D 只做到块级挤出 + 走线/引脚堆叠 + 拾取与层可见性，**没有** DRC overlay、层次导航、
  网表追踪等专业特性；
- 8100 那套一次性栈与 `local/default/dev` 里的本轮 demo 数据仍在运行，**待用户决定**
  是否把同样的数据种进常驻 8080（否则用户自己的浏览器仍看不到内容）；
- 本轮未 commit。

### 2026-12-15 画布工作区与 RTL Playground

- 合并画布标题、页签、视图与操作栏，压缩产品栏；默认收起资源和属性侧栏，增加全屏入口。
- 画布右键可打开当前设计的仿真与综合面板。
- 在 local/default/dev 的隔离数据库创建 RTL Playground Counter，含 RTL、块图和初始版本；未执行仿真或综合。
- 验证：`npm.cmd run typecheck`、`npm.cmd run build -- --emptyOutDir false` 均成功。构建有现有大包提示。
- 后续：从真实 elaboration 结果生成层级和网表视图，补齐时序路径与波形交叉定位。

### 2026-12-15 ChipDesign 品牌标志

- 将用户提供的标志处理为透明背景，接入产品顶栏和登录页，提供浏览器图标。
- 顶栏标志随主题文字颜色显示。浏览器图标提供 SVG 和 PNG 回退。
- `npm.cmd run typecheck`、`npm.cmd run build -- --emptyOutDir false` 均通过。构建仍有现有的大包提示。

### 2026-12-15 物理风险证据与 AI 抽屉

- AI 分析抽屉移至物理工作台右侧，宽度约为可用区域的三分之二，限制输入框高度并保留主框架。
- 增加按物理运行归档的热、压降 / 电迁移、良率报告上传和下载。记录来源、工况、上传者、版本与校验和，使用现有 Artifact 存储及权限校验。
- 附件默认不发送给模型。授权后可使用文本片段，PDF 和图片仅提供元数据。来源声明不等同于签核。详见 `docs/physical-evidence.md`。
- 物理证据与风险相关 Python 单元及接口测试通过，前端相关测试 3 项通过，类型检查与构建通过。构建仍提示现有大包。
- 安全重载隔离 API 前确认无活动任务，重载后 ORFS 记录仍为 5 条。浏览器核对了右侧抽屉和上传表单。
- 未执行真实热分析、硅后测量或 AI 服务调用。PDF 和图片内容解析尚未实现。

### 2026-12-15 设置页面与模拟器配置

- 压缩 AI 模型、访问控制、运行列表和模拟器设置的布局，按页签展示关联操作。模拟器配置提供目录、配置列表和按需打开的表单。
- 定位隔离实例缺少 `CDA_IDE_CURSOR_KEY` 导致模拟器路由未挂载。隔离启动器在未提供部署密钥时生成并复用本地开发签名密钥，正式服务仍要求显式配置。
- 确认无活动任务后保留 MySQL / MinIO 并重载隔离 API。浏览器验证目录加载成功，当前工作区尚无已保存的模拟器配置。没有运行仿真。
- `npm.cmd run typecheck`、相关前端测试 8 个文件共 105 项、`npm.cmd run build -- --emptyOutDir false` 通过。构建仍提示已有大包。
- `python -m pytest tests/unit/test_isolated_cursor_key.py -q` 在 WSL 通过 2 项。Windows Python 无法启动，故使用项目 WSL 环境。
- EDA 注册表继续由 EDA 工具页管理。通用 AI 插件目录和 MCP 执行授权仍需单独实现。
## 物理版图 P0（2026-12-15）

- 保留主画布，图层抽屉增加对象搜索、筛选、样式、端点和原点飞线。增加双单位标尺、区域包围盒过滤统计、DEF Worker、空间索引、顶视视口查询和缩放简化。
- web 下 npm.cmd test -- src/lib/physical src/components/physical src/components/orfs（14 文件 225 项通过）、npm.cmd run typecheck、npm.cmd run build 通过。构建有大分块警告。
- 限制：未对用户大型 DEF 实测帧率。单元分组依名称推断，缺少库时内部端点方向未知。飞线为实例原点示意。斜视仍有绘制预算，区域统计基于已解析对象。

## 物理版图 P1 诊断与运行对比

- 右侧分析抽屉支持 DEF 上的 DRC 框、时序路径匹配、实例原点密度、拥塞框及同名同型号实例位移，PPA 并排比较。新增非空 finish 和 congestion 报告归档，历史清单保持不变。
- web 下 npm.cmd test -- src/lib/physical src/components/physical src/components/orfs 228 项通过，npm.cmd run typecheck 和 npm.cmd run build 通过（有分块大小警告）。WSL python -m pytest tests/unit/test_orfs_runner.py tests/unit/test_orfs_parser.py -q 72 项通过。使用本地 aster_rv32im 的 6_finish.rpt 复核两条去重路径，中间 DRC 三框，最终 DRC 空。空闲重载 8101，前后 ORFS 记录均为 5。
- 未新跑 ORFS 或进行浏览器交互验收。仅支持有 bbox 的拥塞区域，未提供数值 overflow 热图、LEF 联合查看、实际面积利用率分布及完整几何差分。

## 物理版图 P1 · 单元面积分布

- DEF 分析抽屉支持本地 LEF MACRO SIZE 和同运行 SKY130 GDS 边界推断，Worker 解析，32 × 32 网格按矩形相交面积累加，可切换填充单元。该图为几何统计，不替代工具报告。
- web 下 npm.cmd test -- src/lib/physical src/components/physical src/components/orfs 231 项通过，npm.cmd run typecheck、npm.cmd run build 通过（分块大小警告）。
- Node 读取本地 aster_rv32im 的 6_final.def / 6_final.gds，89,868 个放置实例均匹配，默认排除 63,570 个填充实例。布线图形与 GDS 元素仍有截断，未做浏览器实测或完整工艺库联合渲染。

## 物理版图 P1 · 大图与差异分析

- 调整 DEF / GDS 有界解析预算，修正 metN / liN 分类。分析抽屉支持逐层导入本地需求/容量 CSV、量化溢出和 DEF 图元比较。拒绝截断的形状或顶点输入。原有 GDS 截断提示测试改为核对实际预算常量。
- web 下 npm.cmd test -- src/lib/physical src/components/physical src/components/orfs 233 项通过，npm.cmd run typecheck、npm.cmd run build 通过（分块警告），8100 已引用 main-BiVyOFr9.js。
- Node 实测 aster_rv32im DEF 469079 图形、GDS 默认轮廓模式 451778 图形，无预算截断。两份同 SHA-256 DEF 对比无变化，结束时 JS 堆约 1.58 GB。仍有 GDS 未识别记录、DEF 跳过段和绘制上限。未实测浏览器帧率，未取得本次运行逐格需求/容量。


### 2026-12-17 Remote EDA provider continuation

- MCP `tools/list` now validates the selected normalized tool's declared input schema before calling it. A matching name without the required object `request` is reported unsupported during discovery/call setup.
- Disabled the legacy `RemoteExecutionProvider` facade: it used placeholder digests and a fixed fencing token, and treated collected files as completed without native evidence validation. `resolve_provider` now rejects remote arguments; remote calls must use `RemoteExecutionService`.
- Boundary: MCP transport and typed remote execution ledger exist, but the unified Run worker/publication/backup path still uses Docker evidence and does not yet dispatch remote providers. Vendor-native MCP schemas still need explicit adapters. No test suite was run in this continuation.

### 2026-12-17 Unified remote simulation publication and backup chain

- Unified Run now dispatches a pinned provider-backed Cocotb simulation through the durable remote execution ledger. Submission identity binds Run, stage, Attempt, fence, snapshot, RTL bundle, and the frozen verification package; ambiguous submissions reconcile by the same idempotency key.
- The worker collects only the approved `results.xml`, stages the original UTF-8 bytes, and the publisher reparses those bytes with the existing Cocotb XML verifier. Test counts, provider version, execution state, input/result digests, typed collect receipt, worker identity, and fencing token must agree before the stage and downstream Run outputs publish atomically. XML failures publish a failed stage without DAG outputs; bridge status alone cannot pass simulation.
- Backup inventory now validates remote execution/lease/receipt linkage and re-parses the archived `results.xml` against the published expected test count and counts on both export and archive verification. Restore continues to use the existing append-only, digest-checked path.
- Scope: remote dispatch currently supports only the published default simulation recipe using `cocotb-results-xml`; parameter overrides and other remote stage parsers remain blocked. No live remote provider run, tests, build, or deployment was performed in this continuation.

### 2026-12-17 Remote EDA frontend wiring

- Verify preflight now offers an explicit local runner or active remote EDA Provider version for the simulation stage. The remote choice is enabled only after the selected immutable version has an active/passed provider record and an approved `cocotb` + `results-xml` + `results.xml` simulation tool contract; the exact `provider_version_id` is stored in the schema-2 Plan input. Existing pins display the pinned Provider version and remain immutable. Pins are blocked if preflight still selects a remote path for a non-simulation stage, or if a remote simulation is left without an exact Provider version.
- Run report manifest parsing now accepts the remote publication shape (ledger execution ID, Provider version, collect receipt sequence, input digest, and `results.xml` evidence) without expecting local container tool-trace artifacts. The report shows remote provenance and retains byte-checksum verification before opening the XML.
- Limit: the UI reports the immutable execution/collect references recorded in the published manifest; it does not expose a live remote-ledger polling view. `cd web && npm.cmd run build` completed successfully. The existing 8100 frontend serves `main-B9LaljRN.js`; the existing 8101 API health endpoint returned HTTP 200. Reused the existing services without restarting or adding instances. No tests, browser interaction check, or live remote run was performed.

### 2026-12-17 Remote execution ledger detail panel

- Added a read-only, workspace-authorized execution-ledger API and a live right-side detail drawer on task-backed Run and report pages. The drawer presents execution state, provider version, expected-test count, execution identity, redacted receipt timeline, digest references, worker lease, and the verified Run publication state. It polls every three seconds only while the Run or remote execution is active; remote provider success is never presented as simulation PASS.
- Fixed the new remote-publication schema change to be append-only as `unified_20_remote_publication_identity`, with explicit previous and target table layouts. The migration runner now executes the declared checked DDL and can resume an ALTER only when its started-step checksum and target layout agree. Applied one migration to the existing scratch development database; existing migration markers were preserved.
- Verification: Python `py_compile` succeeded for the ledger API and migration modules; `npm.cmd run build` succeeded. `npm.cmd run typecheck` still reports five errors in `RemoteProvidersPage.tsx`; none point to the ledger panel or API types. No tests were run.
- Deployment: reused the existing database and MinIO containers; 8101 API health and 8100 frontend both return HTTP 200. The 8100-served JS/CSS hashes match `web/dist`. No live remote EDA run was started.

### 2026-12-17 Simulator profile form density and numeric editing

- Reworked the compact New profile form into aligned identity, simulator, stage, resource-limit, and metadata groups with tighter spacing and responsive columns.
- CPU, memory, and timeout drafts now remain strings while edited; blank/partial values are not coerced to zero. Leading zeros are normalized during typing, and create/check/version actions reject empty, non-integer, or out-of-range resource values before sending a request.
- Verification: `npm.cmd run build` succeeded. Typecheck still reports five nullable `findings` errors in `RemoteProvidersPage.tsx`; the changed Simulator Profile files are not reported. No tests were run.

### 2026-12-17 HTTP CLI Aster real rerun and publication verification

- Restarted the existing isolated development stack using the same suffix and existing MySQL / MinIO containers; no additional database or infrastructure containers were created. Submitted a fresh Run for Aster RV32IM with the pinned `verilator-http-cli-runner` provider version, 2 CPUs, 3072 MiB, and 1800 s timeout. Run `90aad42913f54490b6f0d32c401025fd` reached `PASSED`; remote execution `5f0b22b7852d479b8f0a3b3a75ef8f72` succeeded and its lease was released.
- The real Docker-isolated Verilator / Cocotb job completed with exit code 0. The production `results.xml` assessor returned `PASS`: 2 tests, 0 failures, 0 skipped. The accepted reports include `forwarding_memory_and_branch` and `multiply_divide_edges`; the test package and RTL were not modified for this rerun.
- Unified Run publication completed and the execution ledger contains one successful simulation record with submit/query/collect receipts and the approved provider version. The MySQL / MinIO backup was exported and verified: 502 artifacts, manifest SHA-256 `85ed6d69bf4769b814e3c293d5987d1e805d0e1f9aedac472d467e46585917c5`.
- A late successful collect after cancellation now records the verified provider receipt while leaving the execution canceled and withholding files from publication.
- Verification: `tests/unit/test_execution_models.py tests/unit/test_execution_service.py -q` passed 101 tests. Production `results.xml` assessor returned `PASS` (2 tests, 0 failures, 0 skipped); `py_compile` and web build/typecheck had passed in the preceding continuation. The earlier broad service/provider suite still has separate provider transport expectation failures outside these focused tests.
- Frontend and API both return HTTP 200 on WSL loopback at 8100 / 8101. Windows-side access to `127.0.0.1:8100` timed out in this session; no WSL private-interface listener was opened.

## 2026-12-18 · 访问控制审计 A1–A8

- 复用原有四级角色、成员关系、授权服务、Token 上下文和执行委托，未改生产 DDL 或开发库，未部署。成员变更在同一事务内复核身份、角色、来源并记录成功审计，限制服务主体治理、降级最后一名直接管理员和移除 owner 必要绑定。组规则冲突拒绝，工作区组授权上限为只读。Token 停用和使用时间写回采用相同锁序，空间列表按凭据范围返回。
- ORFS 和常驻试验增加后台复核。无来源证明的历史归属需部署侧按源摘要和完整范围逐项审批。详见 [上线检查](docs/architecture/access-control-p0-2026-12-18.md)。
- 首次从空库运行遇到 unified_20 的前置表校验。一次性测试库改为先应用项目原有迁移至 unified_06，再做完整迁移校验。生产迁移代码未变。修复 ORFS 依赖提前初始化引发的历史只读应用注册失败，改为首次使用时加载并校验。
- `.test-venv/Scripts/python.exe -B -m pytest -q --tb=short tests/unit/test_p0_access.py tests/unit/test_workspace_action_gating.py tests/unit/test_enterprise_identity.py tests/unit/test_identity_admin_api.py tests/unit/test_oidc_security.py tests/unit/test_identity_https_flow.py tests/unit/test_orfs_manager.py tests/unit/test_orfs_api_v3.py tests/unit/test_orfs_experiments.py tests/unit/test_orfs_exploration.py tests/unit/test_orfs_run_store.py tests/unit/test_legacy_history_api_v3.py tests/unit/test_auth_mode_v3.py tests/unit/test_auth_dispatch_v3.py tests/unit/test_local_token_v3.py` 通过 195 项。
- `.test-venv/Scripts/python.exe -B -m pytest -q --tb=short -m storage_docker tests/integration/test_workspace_sharing_mysql.py -x` 通过 25 项，末轮另用 `-k "membership_audit or admin_creating_workspace_for_other"` 复测其中 2 项通过。
- `.test-venv/Scripts/python.exe -B -m pytest -q --tb=short -m storage_docker tests/integration/test_p0_access_mysql.py` 通过 9 项。共 229 项不同用例通过，隔离容器均已回收。20 个 Python 文件语法解析和针对改动文件的 `git -c core.whitespace=cr-at-eol diff --check` 通过。
- 测试未使用真实 IdP 或长时间 ORFS 物理运行，未盘点或迁移存量生产授权。外部进程在安全检查点复核权限，不能承诺撤权时立即终止进程。

## 任务页、预检回归与 Simulator Profile 联调（2026-12-19）

- 修复 `DesignTasksPage` 切换设计或任务时残留旧详情的问题，完善资源不存在时的提示与重试；`WorkspaceTasksPage` 保留当前页外已选设计，并支持任务深链接；`DesignVerifyPage` 明确展示未运行预检，远程形式验证不支持时不会提交写请求。补齐对应前端回归用例。
- 前端全量 `npm.cmd test -- --reporter=json --outputFile=../scratch/web-after-tasks-1.json`：1459 passed，0 failed；`npm.cmd --prefix web run typecheck` 与 `npm.cmd --prefix web run build` 通过。生产构建分块已检查，常规最大 JS chunk 295.31 kB，editor worker 303.77 kB。
- 检查 `RemoteProvidersPage.tsx` 磁盘文件：可写，无未合并 Git 项、冲突标记或行尾空白；未覆盖该文件，也无法从 IDE 外部确认编辑器缓冲区状态。
- 为 `cda_unified_scratch_b3e9e489df33` 完成备份后补上 `project_retention` 迁移，新增项目回收站相关两张表；迁移和统一 schema、MySQL 制品索引校验通过。旧 3306 数据库未改动。空闲检查后重启原 8101 实例，8100 前端和 8101 API 健康检查通过。
- 经浏览器实际登录，在 `local/default/dev` 新建验收用途 Profile `acceptance-verilator-1219`。配置检查显示 Verilator 可用，SystemVerilog 2012；追加 v2 并切换为 SystemVerilog 2017，页面回读确认 v1、v2 均存在且 v2 为 head，版本状态 active / runnable。该验收只覆盖 Profile 创建和版本追加，没有执行仿真。


### 2026-12-19 Access Control member-first workflow

- Replaced the default Access Control view with a member-first management flow: select workspace, project, or team; find a user by exact account name; choose a role; review the effective permissions; explicitly confirm the grant. Existing service-token, audit, session/grant, provisioning, and legacy controls remain available in separate sections.
- The member directory shows friendly account names and direct/SSO/managed provenance only after server-side scope authorization. Username resolution is exact-match, rate-limited, and does not enumerate accounts for workspace owners or project managers. Instance-level user administration remains a separate capability. Role changes/removals send the observed prior role and fail with conflict if the membership changed in between.
- Workspace visibility controls remain owner-only. Workspace grants are limited to viewer/developer; project and team roles follow the existing RBAC ceiling. Self-exit is available for direct project/workspace membership. Existing server-side authorization and last-admin/owner protections remain authoritative.
- Verification: frontend focused tests passed (12); Python membership/identity/API tests passed (22); `npm.cmd run typecheck` passed; production `npm.cmd run build` passed (largest regular JS chunk 295.31 kB, editor worker 303.77 kB). Browser inspection of signed-in `/settings/access` confirmed the default member view, scope selector, owner/role/visibility summary, and member table. No membership or visibility changes were submitted in the browser.
- Deployment: rebuilt the static frontend consumed by 8100. The existing 8101 API remained on the same development database and existing service instance; no permission schema migration or new instance was added in this phase.

## 2026-12-19 · 分层访问设置产品化（实现与自动化完成，浏览器待登录）

### 设置导航与页面
- 新增个人 Security / My access、工作区 Members / Service tokens、管理员 Users / Audit / History import 的独立路由与窄设置导航；旧 `/settings/access`、`/enterprise` 重定向到工作区成员页，保留查询参数。账号菜单和空间切换器同步接线，现有模型、Provider、SSO 与 Simulator 页面保持不变。
- 项目创建改为共用模态框：名称优先、Private / Shared 说明、已授权团队自动选择、管理员高级标识。保留历史多工作区与缺默认工作区时的补建入口，不再把 409 冲突当成成功。

### 令牌与个人会话
- 工作区令牌列表、命名创建、7/30/90 天期限、详情抽屉和行撤销已接入。新签发上限统一 90 天，历史有效期不改写；名称映射确定的服务身份，保留既有配额及冷却。一次性明文只存内存，复制/关闭/离页保护，不返回令牌哈希。实例管理员启停功能迁入 Service tokens 分区。
- 本人会话列表与单会话/其他会话撤销使用独立随机公开 ID；数据库先限定主体再翻页，当前会话由服务端判定。企业身份的变更事务复核来源、用户、凭据版本与策略，撤销与审计同事务；Local developer Cookie 同样支持设备列表，实际浏览器信息缺失时显示 Unknown。不承诺退出 IdP。

### 审计、原子创建与历史兼容
- 两类审计分别授权和检索：工程审计仍需 tenant_admin，认证审计仍需 instance_admin。新增服务端筛选、总量、键集分页与签名游标，游标绑定身份/范围/过滤条件与水位；签名未配置明确降级。授权 allowed 不冒充执行成功，成员事务记录和原子创建记录单独标注。
- 新增 `ProjectSpaceService` 与 `/api/v3/project-spaces`，项目、默认同名工作区、owner developer 绑定、成功审计及幂等回执原子提交；同键不同请求拒绝，回放仍重新授权。追加 `access_settings_01_space_receipts` 迁移；原历史迁移摘要不变。身份/统一迁移入口及分类同步识别新检查点。
- 旧运行映射不再挂日常导航或隐式拉取，管理员 History import 提供只读来源预检与显式确认；仍要求项目管理与直接工作区授权，保留回填摘要、部署审批、唯一归属、旧报告/产物/backup 读取链。
- 修正备份对已知身份/模型/回执迁移标记的识别：独立校验连续性及摘要，不导出身份、密码、令牌或会话表，未知标记继续拒绝。

### 验证记录
- 前端：`npm.cmd --prefix web run typecheck`、`npm.cmd --prefix web test`、`npm.cmd --prefix web run build` 最终均通过；127 个测试文件，1469 项通过。新增设置交互用例，更新导航/创建契约断言；登录测试首次全量出现异步读取过早，后两次全量通过，未修改登录实现或断言。
- 后端：`.test-venv/Scripts/python.exe -B -m pytest -q --tb=short tests/unit/test_access_settings.py tests/unit/test_identity_admin_api.py tests/unit/test_enterprise_identity.py tests/unit/test_p0_access.py tests/unit/test_member_directory.py tests/unit/test_workspace_action_gating.py tests/unit/test_legacy_history_api_v3.py tests/unit/test_auth_dispatch_v3.py` 最终 110 项通过（含凭据/策略变更后旧会话不能仍显示 Active 的用例）。
- 真 MySQL：同解释器 `-m pytest -q --tb=short -m storage_docker tests/integration/test_access_settings_mysql.py tests/integration/test_workspace_sharing_mysql.py tests/integration/test_p0_access_mysql.py -x` 共 45 项通过，362.23 秒。包括新设置 11 项、原分享 25 项与 P0 9 项；覆盖原子回滚、并发幂等、90 天边界、脱敏元数据、跨主体撤销、普通团队管理员与实例管理员分离、Local developer 设备、121 条审计续页及历史无审批拒绝。
- 新增五个 Python 模块/测试的 `uv tool run --offline ruff check` 通过；最后会话状态修正后，新设置 MySQL 11 项再次通过。针对导航、认证、SpaceStore、备份与记录文件的 `git -c core.whitespace=cr-at-eol diff --check` 通过，只有 Git 的 LF/CRLF 转换提示。未运行本轮 EDA 仿真或真实 IdP 登录，不把这些测试称为仿真/SSO PASS。

### 开发栈与剩余边界
- 复用原 8100 前端与 8101 API、原 MySQL/MinIO 容器。操作前无活跃作业/租约/ORFS，完成并验证 `scratch/access-settings-backup-6554107014144d858b5e05811da7e1d0`，636 个对象，manifest SHA-256 `107546e59de8d898cc9d47dbfd0414675e07836d10994ef1d070b8111d4e4015`。
- 在既有开发隔离库追加空回执表并重载 API，最后代码更新后再次安全重载，API PID 为 4265，ORFS 记录前后均为 16；生产库及旧 3306 目标未改动。重载脚本兼容当前绝对启动路径，仍核对 checkout、suffix、端口与空闲状态。WSL 沙箱拒绝后仅对该开发重载申请权限。
- 真实浏览器目前停在登录页，xtp111 登录返回 401，没有有效已登录会话；受保护页面的创建/撤销/审计/导入交互均未完成浏览器验收。截图 `artifacts/login-failed.png`；不能以代码或 jsdom 验证替代。未改密码、认证配置、日常会话或生产历史，未创建替代账号。
- 下一步由用户用既有 xtp111 登录预览，再在验收专用项目空间复验关键流程；当前状态为实现及自动化验证完成、浏览器外部依赖未解除。计划文件未修改，未提交或推送。

## AI Design Copilot · 设计画布与物理工作台

- 在设计画布、草稿模块图与物理工作台共用非模态侧栏和单一输入框。中英文意图规则只选择评审或预览接口，可手动覆盖。当前会话保留最近 12 条折叠摘要，追问只引用当前有效答复。切换范围、共享选项或运行后旧提案不可执行。沿用后端确认、权限、证据、修订和 ORFS 运行链路。
- 物理侧支持整版评审和修改预览、单击对象或拖框后的分析与修改快捷操作，以及按已校验 6_final.def 的 DIEAREA 定位四个象限。先定位并核对，可重框，未定位成功不静默提交整版。局部约束仍需合法区域。未选择运行时侧栏内可选择已有运行。
- 浏览器实测发现 /canvas 用 design_key 校验结构 design_id。已改用路由中的不可变 ID 校验响应外层和草稿，展示与咨询保留 design_key。未改动用户结构、数据库或后端。Aster 草稿为 v0 空图，新增同设计的 implementation?copilot=1 链接。
- npm.cmd --prefix web test -- --reporter=dot --maxWorkers=4 全部 127 个文件、1473 项通过。npm.cmd --prefix web run typecheck 和 npm.cmd --prefix web run build 成功。8100 现有静态服务入口 main-BZJP0mkq.js 与新构建相符。
- 已登录浏览器在 Aster RV32IM 的 b8d75d6a 运行验证右上定位、拖框、点选 met5 VDD 和上下文更新，在 78cbd296 运行验证跨画布入口、选择已有运行、无框选分析与修改按钮。未向真实模型发送数据、未创建版本或运行。方案执行由前端模拟 API 测试覆盖，未进行真实仿真或签核。

## 画布草稿诊断与 Aquila Playground

- 8100 登录态下 Aquila、Aster RV32IM、Live RTL probe、RTL Playground Counter 均能打开，未复现所有设计报错。Aster 是 legacy_absent v0，Counter 是旧画布 5 块 4 线。保留严格 ID 与格式校验，新增详情 ID 检查及按原因显示的重试入口。工具栏恢复被 CSS 隐藏的导入和重载。托管画布按实测窗口适配，显式 Fit 允许全图缩放至 60% 以下。
- npm.cmd --prefix web test -- DesignCanvasPage.test.tsx structure.test.ts WorkspaceFlow.test.tsx useBlockEditor.test.ts BlockCanvas.test.tsx --reporter=dot --maxWorkers=3 通过 5 文件 97 项。npm.cmd --prefix web run typecheck 和 npm.cmd --prefix web run build 通过。8100 刷新后可见新增工具栏。
- 新项目 p-6b93fd734cd9e014 的 1a5c77364d5c409a9fdf7f60be817bd6 保存了示意型 24 核流量流水线源码 v3 和手工建模的模块图 v1。浏览器刷新读回 826 块、1380 线，顶层 58 块、204 线，进入 P_Core_00 和 P00_Vector，查看 2D 及 3D。未执行 RTL 编译、仿真、综合或物理实现。未修改其他设计的草稿。


## 2026-12-19 Aquila ORFS rerun (24.5 GiB)

- Re-ran design `aquila_soc` on Sky130HD, revision `71e6d911e2ca44a683baed9a6fc8420e`; Run ID `0474087380b84213bf19b8ac4a40c12e`. Resource cap was 25,088 MiB (24.5 GiB), after raising the runtime and scheduler hard caps to match.
- Synthesis, floorplan, placement, CTS, and global route advanced. Detailed route made progress through multiple optimization iterations. The route log reported memory peaks around 14.2 GiB and progressively lower intermediate violation counts; these are not final DRC results.
- Final result: `TIMEOUT` in ORFS route; report status `TIMEOUT`, 14 artifacts. This did not reach final route/DRC/signoff. The prior floorplan memory-admission failure was cleared; the remaining blocker is detailed-route runtime/timeout.
- Evidence: `scratch/aquila-1a5c7736-views/work/run-20261219T142600Z-d56845dfb1f241e8940364318b262e5f/logs/sky130hd/aquila_soc/base/5_2_route.tmp.log`; run wrapper output was `Final status: failed; reason: ORFS route stage timeout` and `Report status: TIMEOUT; artifacts: 14`.
- No application test suite was run for this physical-flow rerun.

## 2026-12-20 · New Design 规格与模板工作台

- P0 已把新建设计收进单个可滚动窗口，保留空白、ZIP 和旧版模板目录兼容。新目录支持需求推荐、显式规则匹配、参数选择、实际 RTL 与接口预览、验证计划和服务端摘要复检。原 6 个登记模板保持原有契约，12 个新起步模块均标为实验，AXI4 路由仅支持限定子集，I²C 仅单主写，SPI Flash 仅读取。FIFO Golden 仍为 8×16。
- P1 已接入现有工作区模型权限、结构化输出和局部 RTL 补丁检查。用户确认后写入独立草稿，保存规格版本、摘要、计划及可选候选 Testbench / SVA。候选不进入托管仿真测试包。登记、静态检查、仿真与签核分开显示。尚无独立的认证审批发布流程或历史版本选择器。
- P2 已连接版本提交、验证预检、综合与物理实现、报告和当前版本对应的最近物理运行 Copilot。ORFS 预填版本目标周期，多时钟需要用户明确指定端口。尚未串成自动修改 RTL、重跑、比较与晋升的端到端工作流。
- 测试命令 `python -B -m pytest -q tests/unit/test_template_builder.py tests/unit/test_ide_design_catalog.py tests/unit/test_asset_design_metadata.py --tb=short -x`，WSL 服务环境 44 项通过，含模型脚本回放与提交身份校验。Windows 深层临时目录有路径上限，短目录可运行。前端 `npm --prefix web test -- DesignsPage.test.tsx DesignOverviewPage.test.tsx OrfsRunPanel.test.tsx` 32 项通过，`npm --prefix web run typecheck` 与 `npm --prefix web run build` 通过。
- Verilator 5.050 在断网只读容器对全部 18 个默认模板执行 `verilator --lint-only --no-timing -Wno-MULTITOP /src/*.sv`，退出码 0。工具输出和逐文件 SHA-256 见 `app/design/template_checks.py`。仅相同源码展示此静态检查，无仿真、CDC、时序或 PPA 结论。
- 保留原开发数据库和 MinIO，重载 8101，8100 实际提供的 components-C3Jpdp1r.js 与本地构建 SHA-256 一致，两个健康接口均返回 HTTP 200。浏览器 8100 停在登录页，独立组件预览用真实后端生成的目录与预览数据验证 32 位异步 FIFO 从深度 16 调至 32、RTL 更新和 720px 高度滚动。未向开发库写入示例，未验收在线模型或已登录的完整创建流程。

### Task View 结果入口与 FIFO 验收

- 任务总览按验证、物理实现标注来源。PASSED 与 succeeded 仅在任务列表统一为已完成，后端、依赖门禁、仿真证据及 ORFS 非签核语义保持原样。终态验证按发布版本打开报告并定位阶段，配置验证单列。运行中或尚无清单时保留运行详情，物理任务带 run ID 打开实现页。
- Run / Report 共用紧凑工具栏，已完成任务默认收起事件与 AI 调试，保持实时订阅。失败修复测试增加切换面板步骤，保留单订阅与取消断流检查。
- `npm.cmd --prefix web test -- TaskOverview.test.tsx WorkspaceFlow.test.tsx ReportView.test.tsx WorkbenchDrawer.test.tsx DesignRunsPage.test.tsx` 5 文件 57 项通过，`npm.cmd --prefix web run typecheck` 和 `npm.cmd --prefix web run build` 通过。
- 8100 已登录浏览器实测 fifo-e1c426 运行 0566c53cf80e4f71b6279221f3237fff，Manifest v4 的 results.xml 经复核显示 7 条用例全部通过，0 失败、0 跳过。已确认 simulation 节点进入对应报告并定位阶段，事件可展开。Live RTL probe 物理运行 e1c12bd7d1774a24969aac8698581bca 打开 3D 视图，6_final.def SHA-256 与报告一致。此次复查使用已有运行，未重新提交仿真或 ORFS，未验证在线 AI 推荐或自动生成画布结构。

### Linux 计算环境与远端 EDA 工具

- 在既有 ExecutionEnvironment、Worker、作用域、配额和原生证据发布基础上新增受管配置、SSH 跳转、Slurm/LSF/SGE/PBS 单次领取。队列以参数化 SQL 在候选阶段筛选工作区、阶段和超时。挂载点、UID/GID 检查可选。Slurm 可请求一个许可资源。未追加数据库迁移。
- 独立 Linux HTTP CLI Runner 使用持久目录锁、强令牌、来源限制与非回环 TLS。中断中的 running 恢复为 unknown，未执行的 queued 仍可恢复。登记的 legacy 默认参数须与输入及工程双摘要匹配，Cocotb 计数、测试库存及校验和仍按原合同。未修改 Golden、测试台或参考模型。
- Environments 显示工作区声明、活动会话计数和租约，支持管理员设置的 HTTPS 桌面门户。统一 Verify 和后端对 Provider 按已批准的仿真原生证据合同过滤。仅固定版本的 Cocotb 仿真走 HTTP/MCP Provider，Lint/综合走受信 Worker。无浏览器任意命令、交互式 Tcl 或用户口令转发。
- 测试同步了原有 MCP 传输标识、不可变版本绑定和项目回收站事务夹具，新增授权隔离、调度参数、重启防重、期限及界面测试。`.test-venv\Scripts\python.exe -B -m pytest -q --tb=short tests/unit/test_provider_service.py tests/unit/test_execution_service.py tests/unit/test_ide_providers_api_v3.py tests/unit/test_unified_published_plan.py tests/unit/test_environment.py tests/unit/test_remote_adapter.py tests/unit/test_task_resources.py tests/unit/test_compute_dispatch.py tests/unit/test_worker_lifecycle.py tests/unit/test_unified_workflow.py tests/unit/test_unified_verification_runs.py tests/unit/test_unified_recovery.py` 324 通过。前端 `npm.cmd --prefix web test -- SettingsPages.test.tsx DesignVerifyPage.test.tsx TaskOverview.test.tsx` 33 通过，typecheck、build 均通过。
- WSL `env CDA_TEST_RUNNER_IMAGE=sha256:c6483fee6079d92b07b75bfde4800872e1bc74368e9eef5f76f369b42e800234 /home/aw/.venvs/cda/bin/python -B -m pytest -q -s --tb=short tests/integration/test_standalone_compute.py` 两次实跑均为 7 tests / 0 failures / 0 skipped。末次 results.xml 校验和 sha256:195b133b054f86618370bcece026e03299c2beaf68bbaf7df66c9124c7092aed。进程内 ASGI 接口和真实 Docker 执行，没有新增用户 Run。
- 本地环境配置位于 scratch/unified-live-b3e9e489df33/compute.json，只声明 lint 和 simulation。无活动作业时通过 scratch/tools/reload_isolated_api.py --apply 优雅重载现有 8101，保留 26 条 ORFS 和原有存储。8100/settings/providers、8100/api/v3/health 返回 200，新接口无凭据返回 401。浏览器会话要求重新登录，页面数据和刷新尚未在登录态实机验收。外部调度、厂商授权、独立服务网络联调与远程综合未实跑，详见 docs/managed-compute.md。

### Environments 登录态复测与 FIFO 真实综合

- 8100 用既有登录会话复测默认工作区刷新与项目切换。切到 `local/fifo` 显示未配置，切回 `local/default/dev` 恢复环境列表。部署后可见 `Local Yosys Worker`、`synthesis`、Yosys 0.68+post。
- 离线构建 `cda-eda:unified-advanced-yosys068`，为 `managed-eda@2` 固定镜像 ID `sha256:45dfde96e748b5c6cdcddbc7b294469bbed8d0fe7fc250e1a7550379665eced3`，保留原普通仿真镜像。CLI 使用 `scratch/tools/eda.py synth --top fifo --rtl examples/fifo/rtl/fifo.sv` 在 Docker 综合仓库 FIFO 示例，真实 `stat.rpt` 和 JSON 网表均为 459 个通用单元。
- 从 8100 提交 `fifo-e1c426` r1 的 `managed-eda@2`，Run `8b0b82b823b64c1b90e2d266403813ef`。Lint、仿真及形式阶段通过，Cocotb 7/0/0。综合第一次在 docker create 之前因已退出容器占满 3 个槽位而被拒绝。核对日志、已撤销的 Attempt、执行表与 Docker 均无该尝试容器后，只结算该租约。保留原 Attempt 和 Manifest v13。
- 容量拒绝现在显式返回 `sandbox_capacity_exhausted` 并结算未启动的租约。本机统一服务在既有结算与归档门禁后立即回收已退出容器，总上限仍为 3。高级阶段发布原因按真实阶段标记。服务在 0 个活动作业和租约时重载，保留 26 条 ORFS 记录。
- 同一 Run 的综合 Attempt 2 通过。Manifest v20 的已校验原生证据包含 `stat.rpt`、`netlist.json`、`netlist.v`、`yosys.log`，8100 服务端综合报告为 `fifo` 461 个通用逻辑单元。应用使用项目 r1 快照和固定参数，CLI 烟测使用仓库示例。原理图步骤因镜像没有 netlistsvg 返回 `NOT_INSTALLED`，所以整个 Run 显示 `BLOCKED`，已发布的综合证据有效。
- WSL `python -B -m pytest -q --tb=short tests/unit/test_sandbox_capacity.py tests/unit/test_runtime_gc.py tests/unit/test_unified_evidence.py tests/unit/test_unified_reports.py` 104 通过。Windows 的证据/报告/调度绑定测试 96 通过，`npm.cmd --prefix web test -- SettingsPages.test.tsx WorkbenchDrawer.test.tsx` 26 通过。

### 高级 Worker 原理图渲染与同 Run 验收

- 按 `docker/unified-netlist/package-lock.json` 安装 Node v22.22.2 和 netlistsvg 1.0.2。高级镜像 `sha256:21a37550974a5695bb47d0a4544684d3b6e9f0d6094c041842f370e660f86685` 通过离线构建和实际 FIFO 网表渲染，输入摘要与固定 Yosys 网表相符。
- 添加部署端可配置的固定镜像替换规则，仅允许使用原已批准镜像且因 `NOT_INSTALLED` 阻塞的 `managed-eda@2` 原理图 Job 重试。实际镜像写入原生发布，并与容器及逐工具回执校验。前四个阶段沿用原发布记录。
- 保留现有开发存储并重载 8101。从 8100 在原 Run `8b0b82b823b64c1b90e2d266403813ef` 只重试 netlist Job `154366aa543f5567ad1efc90ab9d3ea5`。Attempt 2 通过，Run 全部五阶段通过并发布 Manifest v24。
- 报告校验原理图产物后，通过 `View schematic` 在 8100 打开 SVG。改为浅色背景、独立滚动预览，重新构建并实机查看线路和端口。原 SVG 内容保持。
- 后端 `test_unified_evidence.py`、`test_unified_backup.py`、`test_unified_regression.py`、`test_unified_reports.py`、`test_unified_published_plan.py` 共 137 项通过。前端 `ReportView.test.tsx` 9 项通过，typecheck 和生产构建通过。

### 原理图画布与 Run Report 信息密度

- 原理图在浅色网格画布中显示。支持按钮与光标锚定的滚轮缩放、拖动平移、键盘方向键、F 适配、浏览器全屏或内嵌全屏。切换全屏时保留手动缩放与观察位置，适配模式随画布尺寸变化。预览继续从已验证的 Blob 读取并通过 img 渲染。
- Run Report 收拢状态和工作流摘要。报告按固定 Manifest 的阶段选择证据，默认选故障阶段或已发布的原理图。完整标识、分析可用性、阶段诊断及原理图下载置于可展开区。
- 8100 登录态用原 FIFO Run `8b0b82b823b64c1b90e2d266403813ef` Manifest v24 的 461 单元 SVG 复测。验证阶段切换、滚轮、放大按钮、拖动、全屏进出、一键适配及下载和分析入口。实测视口 563px 时整图高度 523px，全屏 1027px 时整图高度 987px。已把报告留在打开的原理图预览中。
- `npm.cmd --prefix web test -- SchematicCanvas.test.tsx ReportView.test.tsx WorkspaceFlow.test.tsx` 38 项通过，typecheck 与生产构建通过。

### RTL 架构视图与信号追踪

- 设计画布默认打开架构视图。按当前层级隐藏现有渲染器识别的基础门叶节点与关联分支，父层级和现有 RTL 功能块保留。切换 RTL 查看完整结构，筛选预览不写设计草稿。工具条提供同设计的归档原理图报告入口。
- 选中连线后，按层级和精确驱动端口归集可见分支。在 2D / 3D 画布高亮同组走线，检查器显示驱动端、各负载的方向和位宽，可点击居中定位。限制 3D 工具条宽度，避免双侧栏展开时遮挡 2D 按钮。
- `npm.cmd --prefix web test -- DesignCanvasPage.test.tsx BlockCanvas.test.tsx useBlockEditor.test.ts ReportView.test.tsx SchematicCanvas.test.tsx scene3d.test.ts` 共 78 项通过。TypeScript 检查及生产构建通过。
- 8100 实测 Aquila 根层 58 块、204 条连线，40 位 `boot_addr.base` 的 6 个负载在右侧检查器正确显示，点击负载定位，窄画布中可用鼠标切换 2D / 3D，选中信号保留。原 FIFO Run `8b0b82b823b64c1b90e2d266403813ef` Manifest v24 的 461 单元原理图仍可打开。
- 后续先建立与固定 Revision、源码摘要和工具输出绑定的层级、实例、端口位及源码行列映射，再实现跨层连接、时钟/复位域、逻辑锥、网表实例跳转和时序路径联动。标准单元详情需要对应工艺库和映射证据。

### RTL Revision 结构索引与源码联动 P0

- 新增 Revision 只读 RTL 结构索引 API。输入严格来自现有 `AssetRevisionService` 固定 Revision 快照，使用受管 Yosys 容器执行层级展开；产物按设计命名空间写入现有 Artifact Store（MySQL 索引 + MinIO），缓存键绑定 Revision 与快照摘要。未改数据库结构，未覆盖原有产物。
- 新增 RTL 结构索引工作页：显示顶层模块、层级实例、端口方向/位宽、位级跨层连接和源位置；允许从顶层信号追踪至子模块端口，选中实例查看其声明位置。工具未安装或索引构建失败时显示实际能力状态。
- Files 页支持固定 Revision 源码行列定位，并校验源码 checksum；可从源码位置返回 RTL 结构索引匹配结果。可手动清空预置行号并输入其他源位置。
- 真实 Yosys Docker 冒烟使用暂存 Aquila RTL 样本成功展开 71 个模块定义。`boot_addr` 为 40 位且源位置指向 `rtl/aquila_soc.sv:14`；`u_cluster` 实例源位置为第 44–47 行。此项是本地暂存源文件工具冒烟，尚未证明它等同数据库当前 Revision。
- `python -B -m pytest -q --tb=short tests/unit/test_rtl_index.py tests/unit/test_asset_revision_identity.py`：20 通过。前端 `rtlIndex.test.ts DesignCanvasPage.test.tsx DesignFilesPage.test.tsx WorkspaceFlow.test.tsx`：65 通过；TypeScript 两个项目检查通过；`npm.cmd run build` 通过，最大页面 JS 分块约 280 kB。
- 已复用原 `cda-uni-mysql-b3e9e489df33` 与 `cda-uni-minio-b3e9e489df33`，后端恢复到 8101，前端最新构建恢复到 8100。未创建新数据库或服务实例。
- Aquila 当前 Revision `71e6d911e2ca44a683baed9a6fc8420e` 已在 8100 登录态浏览器验收。实际 Yosys 展开显示顶层 `aquila_soc` 和 71 个模块定义；从 `boot_addr` 追到 `u_cluster.boot_addr`，两端均为 40 位。该子模块端口关联到 `rtl/aquila_soc.sv:112:32`；页面通过 Revision 源码 checksum 校验并定位到第 112 行，点击 `Locate in RTL` 返回该行匹配的结构实例。刷新页面后仍从 `rtl-index.json` v1 读回同一产物，checksum 为 `sha256:f1ed60a0a6fb30bbf6ff70d481a683cc6f0c950e4bed463ed9ca89d8d6ab26f8`。

### 有限 RSI 功能启用

- 按用户要求，将唯一开发实例 8101 的 `CDA_WORKFLOW_EVOLUTION` 设为 `1` 并重启。重启前确认没有活动 EDA 容器，复用现有 MySQL/MinIO 及存储；因 Worker 会话采用 30 秒租约，等待旧会话自然过期后再启动，没有删除会话或强制终止其他进程。
- 验证后端运行环境开关为 `1`，只读 OpenAPI 显示 `tasks/{task_id}/workflow/evolve`、`physical-exploration/preview`、`physical-experiments` 及详情路由均已挂载。没有自动发起模型调用或 ORFS 试验；必须由用户在对应工作流或物理设计界面主动操作。

### 本地开发 Workspace 共用 EDA Compose

- 用 `docker compose -f docker/workspace-eda.compose.yml up -d --wait` 启动 `cda-eda-dev`。仿真、综合和 ORFS 三个服务均健康。8101 从服务读取固定镜像 ID。已确认此前 ORFS 失败时 8101 未配置 `EDA_DOCKER_IMAGE`，当前 Docker 隔离预检已通过。
- 创建 Workspace 仍走现有事务。共享工具栈启动的后台按有任务的工作区调度，轮询复用有界的工作区 Worker 会话及现有权限检查。没有给每个工作区创建常驻工具容器。
- 隔离、ORFS 管理器、Workspace 调度和 Worker 恢复测试共 63 项通过。真实 FIFO 验收用 Compose 仿真镜像生成原生 `results.xml`，7 tests / 0 failures / 0 skipped。真实 Sky130 FIFO ORFS 流程生成 DEF/GDS 及 `6_report.json`，记录 `signoff: false`。两次验收留在 `scratch/workspace-eda-smoke`，未重跑 HX24。新 Workspace 调度覆盖了单元回归，尚未从网页新建 Workspace 并提交作业验收。
- 8100 入口及 API 反代返回 200，8101 运行共享调度，原 MySQL/MinIO 及 29 条 ORFS 记录保留。修正了重载脚本对 WSL 挂载工作目录的进程识别。

## 2026-12-21 HX24 DEF 视口分块渲染

- 大型 DEF 改为专用 Web Worker 解析并构建 32×32 空间索引；按当前可见图层、视口区域和缩放级别查询几何，只把当前 tile 的形状交给画布。超过安全上限时保留显式截断状态，不伪报完整。
- 将大型 DEF worker 预算设为最多 3,000,000 个形状、单层 2,500,000 个形状、18,000,000 个顶点；HX24 的真实 `6_final.def` 为 85.54 MiB，SHA-256 与 ORFS 报告一致，实际索引解析 1,695,781 个形状，超过旧 550,000 上限的部分现已可用。
- 修复两处会让 tile 状态长期停留在“更新中”的循环：tile 状态不再重建查询回调；viewport 只在可视边界或缩放真正改变后发出请求。增加组件回归测试覆盖同一视口重绘不会重复请求。
- 8100 实测既有 HX24 ORFS Run `7f3cff7f`：全景 1,024 网格 / 109,043 个概览形状；缩放后进入区域预览；继续放大进入完整区域细节，返回 29 个形状 / 9 个网格，状态无抽样标记、无“更新中”。浏览器错误日志为空，页面留在该 Run 的物理设计视图。
- 验证：`npm.cmd --prefix web run typecheck` 通过；`npm.cmd --prefix web run build` 通过；物理版图相关 7 个测试文件 128 项通过。全仓 `git diff --check` 仍报告其他既有脏文件中的尾随空白，本轮改动未清理或覆盖这些无关内容。
- 当前边界：浏览器仍需一次性下载并在 Worker 内解析完整 DEF，分块发生在空间索引查询与画布数据传输阶段；未新增后端/MinIO 持久化 tile 产物，GDS 解析仍沿既有路径。对更大版图的进一步网络按需加载需要后端预索引/产物格式支持。

## 2026-12-21 物理设计运行配置抽屉

- 将运行配置从画布顶部横向面板收拢为左侧叠加抽屉，限制宽度并保留画布视口；Revision 与 RTL 文件使用整行，其余运行参数采用两列紧凑布局。
- 移除冗长的“参数仅用于本次运行”副标题，保留流程来源、版本和 `signoff: false` 状态；配置/API 字段与执行行为未改变。
- 定向验证：`npm.cmd --prefix web run test -- --run src/components/orfs/OrfsRunPanel.test.tsx src/pages/ImplementationCanvasPage.test.tsx`，26 项通过；`npm.cmd --prefix web run typecheck` 通过；`npm.cmd --prefix web run build` 通过。
- 已将前端重启到 8100，返回 HTTP 200，构建索引 SHA-256 `6835e27f97b6f7b2afb9c94b795a6b6a17e9f97f5d2fb86f3eda47625c3d5f4d`。后端未重启。

## 设计画布：版本 RTL 契约与层级下钻

- 架构图仍是入口。可编辑内容标为结构草稿，优先展示模块结构；固定 Revision 从 Yosys 索引按当前层级生成只读图，进入子模块后切换到模块 RTL，回到顶层恢复架构视图。保留每层绘制预算和索引入口。
- 连线合并同一对端口的真实连接位。画布使用实际连线位宽和端口声明范围，属性面板展示完整名称、方向、源端与目标端的逐位映射、可用的源码定位和按需跨层追踪。按共享位高亮扇出，避免混入同端口的无关切片。草稿诊断与已展开 RTL 的显示相互独立。
- RTL 索引的源码反查结果可以在指定 Revision 的画布中打开目标层级和实例或信号。归档原理图入口带当前 Revision ID 搜索同一设计的报告，继续使用现有 Run、Manifest 和波形入口。
- 后续工作：以工具产物为依据做局部门级切片，使用明确证据做 RTL 到波形的信号映射、协议和域约束标注及动态叠加层。
- 验证：`npm.cmd --prefix web run test -- --run src/lib/rtlIndex.test.ts src/lib/blockdiagram/render/canvas2d.test.ts src/lib/blockdiagram/render/scene3d.test.ts src/lib/blockdiagram/render/symbols.test.ts src/components/blockdiagram/BlockCanvas.test.tsx src/pages/DesignCanvasPage.test.tsx src/pages/DesignFilesPage.test.tsx src/pages/DesignRunsPage.test.tsx` 共 127 项通过。`npm.cmd --prefix web run typecheck` 和 `npm.cmd --prefix web run build` 通过。8100 已加载新版，健康检查 HTTP 200，索引 SHA-256 `c7371b6f406d76708fef737445d990fc7ee0d66d021cbec0884f065250d14429`。尚未在登录态 HX24 浏览器复核实际布局。

## HX24 实测与画布 Run 证据联动

- 在 8100 登录态用 HX24 Revision `f73a6864df864be38d52c5e7bc47fcbd` 验证进入 `u_p_cluster` 会切换到模块 RTL。用新增的本层连线列表选中 `g_core[0].u_core.debug_pc → Outputs.debug_pc`，浏览器读到两端 `[31:0]` 和全部 32 条 `n → n` 位映射。
- 修复 Files 异步载入时覆盖深链行号的问题。源码链接保留实例路径，RTL 索引按当前路径优先排列同一声明的多个实例。真实浏览器完成 `u_p_cluster → rtl/aqx86_soc.sv:70:1 → RTL 结构索引 → 同一 Revision 的 u_p_cluster`，未记录 pageerror。验收数据见 `scratch/hx24-canvas-acceptance.json`。
- 画布属性栏可以选择同一 Revision 的 Run，从固定 Manifest 校验综合 JSON 后查看目标层级和邻接单元的局部网表。支持同版本 ORFS 归档跳转。仿真 VCD 先校验索引的来源与固定 Manifest 对应，再按完整层级与位宽匹配信号；唯一索引路径可直接跳转并预选。
- HX24 当前 Revision 的统一报告列表为 0，浏览器已核对两个入口的缺少报告提示，以及同版本 ORFS 归档入口。HX24 没有可用于本次端到端展示的发布 Yosys JSON 或 VCD，未执行新 EDA Run。局部网表、精确波形路径和选择逻辑由定向测试验证。
- 前端 7 个测试文件共 69 项通过，覆盖 RTL 索引、局部门级网表、Files 深链、画布与报告以及波形页面；TypeScript 与生产构建通过。8100 已加载新版，代理健康检查 HTTP 200，索引 SHA-256 `ff979bd387582ab8849ca3c0a9c8b1b2056d222f10b31ec316ec51fd733a9999`。

### HX24 当前 Revision：Yosys 综合、Cocotb 与波形画布验收（2026-12-22）

- 目标 Revision：`f73a6864df864be38d52c5e7bc47fcbd`，top `aqx86_soc`。新增 `managed-eda@3` trace-only 流程（lint → 仿真 → Yosys synthesis），单项 Cocotb trace smoke 只验证 reset/NOP 后 `p_debug_pc` 低 32 位的 0→4→4；不代表 x86 ISA 回归或签核。
- 第一条真实 Run：`dead9754ed2f4acf93825dcabcd59a7d`。lint 真实通过；仿真容器返回 1，`make.bundle_sim` 退出 2，未产生 `results.xml`，故按合同 BLOCKED，综合被依赖门禁跳过。检查实际容器输出发现 Verilator 将 RTL 的 `UNOPTFLAT` 组合环路警告当致命错误；非 OOM。
- `app/tools/eda/simulation.mk` 为 `aqx86_soc` 增加保留警告、继续编译的 `-Wno-fatal`，其他 top 仍维持原致命警告行为；新增相应回归断言。`tests/unit/test_hx24_trace_workflow.py tests/unit/test_unified_evidence.py tests/unit/test_unified_published_dispatch.py`：**84 passed**。未放宽 Cocotb 断言或 `results.xml` 判定。
- 服务侧现状：WSL 内 8100 web 和 8101 API 健康；Windows loopback 转发规则为空，Windows 访问两端口失败。受限 relay 仅接受 WSL 网关连接，已在 WSL 启动；新增 Windows `netsh interface portproxy` 规则因当前进程无管理员权限被拒绝，故浏览器重试、产物发布和局部网表/波形跳转尚未完成。
- 未生成或发布 `netlist.json` / VCD；不得将本轮描述为综合/仿真通过。恢复 Windows 8100/8101 loopback 后，应重试该 Run 的仿真 Job，再检查结果 XML、VCD 与 synthesis 原生 JSON 证据。
- 续测：用户已添加 loopback 规则；只读检查确认 `netsh interface portproxy show v4tov4` 中两条规则存在，但 Windows `curl` 仍无法连接，`netstat` 也未显示 8100/8101 监听。WSL 内 8100/8101 服务和受限 relay 均在监听。需先启动/确认 Windows `iphlpsvc`，再复测连接；Run 未重试，仍无 results.xml/VCD/netlist。
- 转发复测：用户反馈已启动 IP Helper 且 8100/8101 应在监听；本机 `curl --noproxy *` 仍报告 TCP connect timeout，Windows `netstat` 未列出对应端口。转发规则及 WSL 服务仍在；正在核对管理员终端的实际监听输出，未触发 Run 重试。
- 已定位 Windows 监听之后仍失败的原因：从 Windows 到 WSL relay 的直连 TCP 返回 `Bad access`，表明 Hyper-V 防火墙路径仍阻挡目标端口。建议新增的入站规则仅针对 WSL 网关 `172.21.192.1` 与 relay 端口 `18100/18101`；应用规则后再检查 health，并继续 Run 重试。

## Run 详情与仿真失败日志

- Run 详情合并为一份阶段时间线。失败阶段默认展开，显示原因、当前尝试、退出状态、日志摘要和重试入口。旧尝试、容器身份、工具回执、资源采样与阶段输入可按需打开，产物按阶段切换。
- 受管仿真入口在结果无效或仿真失败时，将脱敏的 stdout/stderr 片段和命令退出状态写入已有容器日志，继续通过原有权限与脱敏接口读取。失败日志独立于结果发布，缺失或无效的 results.xml 仍无法构成仿真通过证据。
- 验证：`npm.cmd --prefix web run typecheck` 与 `npm.cmd --prefix web run build` 通过；在 `web` 执行 `npm.cmd run test -- src/components/reports/ReportView.test.tsx`，10 项通过；`.test-venv/Scripts/python.exe -m pytest -q tests/unit/test_eda_container_entrypoints.py tests/unit/test_unified_evidence.py`，55 项通过。
- 在 Edge 刷新 8100 的 HX24 Run `dead9754ed2f4acf93825dcabcd59a7d`，确认仿真阶段自动展示已归档的 Make 退出码 2 和 XML 缺失消息，完整日志预览和重试入口可见。旧容器没有记录编译器正文。新版 Worker 的诊断输出仍需由新镜像上的真实执行复验，本次没有生成新仿真结果或产物。

### HX24 实际 Worker 诊断续测（2026-12-22）

- 已核对 `scratch/hx24-current-revision.sv` SHA-256 为 `0adf2ece04ac8359663431621748c4e64146a648c290731ea64c4ae19192af5a`，与目标 Revision 文件 API 记录一致。通过现有隔离仿真镜像 `cda-eda:unified-scratch-yaml603` 运行现有 `test_aqx86_trace`：Verilator 5.050、Cocotb 2.1.0；`results.xml` 实际为 **1 test / 0 failures / 0 errors / 0 skipped**，VCD 真实生成。Verilator 的 `UNOPTFLAT` 保留为非致命诊断，没有删除或弱化测试。
- 使用现有高级 Worker `cda-eda:unified-advanced-netlistsvg102` 跑 Yosys 0.68 + slang，对同一 Revision 执行 `read_slang → hierarchy -check → synth → write_json`。综合完成，0 check problems，`netlist.json` 约 37.9 MB。VCD 实际包含 `aqx86_soc.u_p_cluster.g_core[0].u_core.debug_pc[31:0]`（同样可见 32-bit debug_pc 切片）。这些文件仅在 `scratch/hx24-worker-diagnostic-20261222`，是命令行诊断产物；没有 Run Manifest，因此不能冒充已发布 Run 或画布端到端验收。
- 当前无需重建 EDA 二进制镜像来获得失败 stderr：诊断正文的采集在应用后端 `job_simulation.py`，仿真镜像仅提供工具。两张已安装镜像的工具探测通过；但实际应用服务未运行，尚未将后端日志采集代码加载到 8101。
- 阻塞：Windows `127.0.0.1:8100/8101` 均无监听；Docker 中只有 EDA/存储服务，没有应用 Web/API 容器或 `cda-app:1.0` 镜像；Windows 无法连接当前 Docker 映射的 MySQL/MinIO 端口；`wsl.exe --status` 返回 `Wsl/E_ACCESSDENIED`。因此还不能通过受认证 API 重试 `dead9754...`、发布上述产物到 Run 或用 8100 浏览器验收。见 `BLOCKER-017`。

### HX24 同一 Run 的门级网表与 debug_pc 波形联动验收（2026-12-22）
- Edge 通过 8100 打开 HX24 Run `dead9754ed2f4acf93825dcabcd59a7d` 的 Manifest v22。画布局部门级网表成功载入 `aqx86_core_tile`，显示 64/153 个关联单元。
- 从 RTL 属性中的 `debug_pc[31:0]` 打开归档波形，URL 保留相同 Run/Manifest，并定位到 `aqx86_soc.u_p_cluster.g_core[0].u_core.debug_pc`。服务端索引确认宽度 32 bit；对 `[0, 20000]` 采样返回 2 个真实变化点：时间 0 为全 0，时间 10000 为 4（VCD 时间单位 1 ps）。归档 `dump.vcd` 为 65,922 bytes，checksum 与 Manifest 证据一致。
- 修复 VCD 索引对合法同标识符别名的误拒绝，并修复 8100 反代对重复查询参数的保留；回归命令 `pytest -q tests/unit/test_vcd_index.py tests/unit/test_unified_reports.py tests/unit/test_serve_web.py`：84 passed。8100 Web proxy 已安全重载，8101 API 已重载。
- 未创建新 Run；以上为同一现有 Manifest 的浏览器验收，不代表新的综合或仿真执行。
