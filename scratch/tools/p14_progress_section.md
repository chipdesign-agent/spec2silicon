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
