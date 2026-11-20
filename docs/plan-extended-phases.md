# 第五部分：扩展阶段（Phase 8–12）

> 本文件是 `AGENTS.md` 分阶段执行约定的补充，与第一部分（Phase 0–7）同级。
> 生成时间：2026-11-12。**说明**：Phase 8–12 在本次会话前并不存在于本仓库任何文件中
> （`docs/` 为空、`AGENTS.md` 阶段表止于 Phase 7），本节依据用户口述的 5 个 Phase 主题补写，
> 并显式标注了哪些条目是"用户给定"、哪些是"本次补全"。

## 0. 总则（对 Phase 8–12 全部生效）

### 0.1 证据链规则（与 `AGENTS.md` 红线一致）

1. **覆盖率、变异得分、形式证明结论、时序/面积数据，只能来自工具生成的报告文件**：
   - 覆盖率 → Verilator `--coverage` 产生的 `coverage.dat`，以及 `verilator_coverage` 导出的报告；
   - 变异 → 每个 mutant 的真实回归 `results.xml` 计数；
   - 形式 → SymbiYosys 任务目录下的 `status` 与 `engine_0/logfile.txt`；
   - 后端 → OpenROAD 的 `report_*.rpt` / `*.log`。
2. **禁止为提高数字做任何"调整"**：不得修改覆盖率排除项（`/* verilator coverage_off */`、
   报告过滤配置）、不得删除断言、不得放宽 `sby` 参数（如把 `prove` 降级成 `bmc` 后仍报
   prove PASS）、不得在报告里剔除失败用例。任何此类改动必须在 `PROGRESS.md` 说明理由并重跑基线。
3. **形式验证与静态检查不能替代仿真 PASS**：`sby` PASS 只证明"在给定约束与深度的探索范围内无反例"，
   仿真 PASS 仍是交付门槛；两者证据分别归档，不得互相顶替。
4. **工具缺失即 NOT_INSTALLED**：不得用"人工推导"代替工具结论；不得伪造 `status` 文件。
5. 每个 Phase 开头有**环境探测步骤**（版本、许可证、求解器），结果写入 `COMPAT.md` 对应小节，
   再锁定版本；本文件中出现的版本号一律是"候选/区间"，**不是最终锁定值**。

### 0.2 版本敏感项的处理方式（用户明确要求）

`Phase 9`（sby 求解器）与 `Phase 12`（OpenROAD ↔ PDK）不写死版本，改为：

```
Phase 开头 → 探测（命令 + 真实输出） → 写入 COMPAT.md §9 / §12 → 选定并锁定 → 后续命令引用锁定值
```

探测失败时按 `AGENTS.md` 第 2 条红线返回 `NOT_INSTALLED` / `LICENSE_UNAVAILABLE` /
`UNSUPPORTED`，本 Phase 标记"未完成"，不得降级为"跳过即通过"。

### 0.3 优先级

| Phase | 主题 | 优先级 | 来源 |
|---|---|---|---|
| 8 | 覆盖率闭环 + 变异测试 | **P0** | 用户给定 |
| 9 | SVA 与 SymbiYosys 形式验证 | P0 | 本次补全建议，待用户确认 |
| 10 | 设计阶梯（异步 FIFO → APB → UART/SPI → AXI-Lite） | P1 | 本次补全建议，待用户确认 |
| 11 | 波形感知调试与回归管理 | P1 | 本次补全建议，待用户确认 |
| 12 | 开源后端演示链路（演示级，非签核） | P2 | 本次补全建议，待用户确认 |

---

## Phase 8：Verilator 行覆盖与翻转覆盖（P0）

> 2026-11-17 用户范围校正：本轮仅做真实覆盖率、宿主/Docker 与可见/隐藏对照、
> 可选 bench 字段和显式质量下限接口。覆盖率不进入修复成功判据，不进默认 verify。
> 下文功能覆盖、变异测试及原数值门槛保留为后续规划，**不属于本轮验收**。
> 不改样本、提示词、30% 补丁阈值、补丁契约、C-1..C-7、可见或隐藏测试。

### 8.1 目标

用真实工具报告量化测试质量；修复成功仍只看真实仿真及隐藏测试。
本轮只描述覆盖缺口，不补测、不注入变异、不设置默认质量门槛。

### 8.2 前置条件

- Phase 2 完成：FIFO 回归可在 Verilator 下真实跑通，`results.xml` 计数校验已落地。
- 已真实复核 Verilator 5.050，完整 version/help 输出见 `out/p8_evidence.log`。

### 8.3 交付物

1. **RTL 覆盖率采集**
   - `examples/fifo/Makefile` 增加独立 `coverage`：编译 `--coverage-line --coverage-toggle`；
     删除旧稿虚构的文件排除参数；5.050 help 无此选项。`--coverage` 会启用其他类型，本轮不用。
   - 同一 dat 用 `verilator_coverage --filter-type line|toggle` 分别导出（两次调用，
     此处竖线表示二选一，**不是传入正则表达式**），统一 `--annotate-min 1`。
     工具 help 声称 regex，但实测 `line|branch` 得到空 LCOV，因此不依赖组合表达式。
   - 无新增 RTL 排除、无 coverage_off/on 改动；`--coverage-underscore` 保持默认关闭。
   - `app/tools/eda/coverage.py` 提供 `CoverageRunner`，把真实报告版本化存入 Artifact Store；
   - `app/tools/eda/coverage.py` 解析两份 `--write-info` LCOV（coverage.info / toggle.info）与工具 summary，
     产出 `CoverageReport(line={hit,total,percent}, toggle={hit,total,percent}, per_file, tool_summary)`；
     `--annotate` 文件独立保留供阅读，不从 RTL 文本估算计数；
   - **只解析报告文件，不自行估算**；解析错误使用既有 `CoverageReportError` 的明确子码。
   - 翻转点取单独 toggle LCOV 的 BRDA，不把 DA 源码行数当点数；summary 交叉校验。
   - 宿主/Docker 各跑可见与隐藏测试，归档独立构建、命令、退出码、耗时及产物大小。

2. **后续规划（本轮不实施）：功能覆盖点**
   - `examples/fifo/verification/fifo_coverage.py`：用 cocotb 2.x 的 functional coverage 收集
     `bin`（写入满、读空、同周期读写、复位期读写、指针回绕、连续背靠背写/读）；
   - 覆盖 bin 定义在代码里可审计，命中数写入测试产物，纳入 Artifact。

3. **后续规划（本轮不实施）：变异测试**
   - `app/tools/mutation/` 下 8 个固定变异算子（对 `examples/fifo/rtl/fifo.v` 做文本级精确替换，
     每个算子带唯一 `mutant_id` + 精确 `old/new` 片段 + 断言"只命中 1 处"）：

     | mutant_id | 变异内容 | 期望被哪个用例杀死 |
     |---|---|---|
     | M01 | `full = (count == DEPTH)` → `(count == DEPTH-1)` | 满写忽略用例 |
     | M02 | `empty = (count == 0)` → `(count <= 1)` | 空读忽略用例 |
     | M03 | dout 改为组合直通（去掉寄存器） | dout 保持用例 |
     | M04 | 满时仍允许写（`!full` 被删） | 满写忽略用例 |
     | M05 | 空时仍允许读（`!empty` 被删） | 空读忽略用例 |
     | M06 | 复位未清 `dout` | 复位用例 |
     | M07 | 同周期读写时 `count` 加减错误（`+1`/`-1` 双写） | 同周期读写用例 |
     | M08 | 指针位宽被截断为 3 位 | 回绕用例 |

   - Mutant 应用流程：备份原文件 checksum → 精确替换 → 跑完整回归 → 记录 `results.xml` 计数 →
     **恢复原文件并校验 checksum 一致**（红线 4、6）；任何一步失败即中止并保留现场。
   - `mutation_score = killed / total`；`killed` 的唯一判据是 `failures > 0`（真实 `results.xml`）。

4. **历史门禁建议（本轮不生效）**
   - 本轮替代接口：`check_quality(report, CoverageThresholds(...))` 或 `CoverageRunner.assess()`；
     至少显式给出一个下限，不设默认阈值，不改变 bench summary 或修复判据。
   - `scripts/coverage_gate.py`：读取最新 Artifact 中的 `CoverageReport`，阈值不达标则退出码非 0；
   - 阈值（本次补全，可调但需在 `PROGRESS.md` 记录理由）：`line ≥ 95%`、`toggle ≥ 90%`、
     `functional bins 100%`、`mutation_score ≥ 87.5%（8 个至少杀 7 个）`。

### 8.4 本轮验收标准

- 独立 coverage 目标、真实 LCOV fixture、严格错误路径、版本化 Artifact。
- 宿主 none / Docker cda-eda:6.8 × 可见 / 隐藏四组真实运行及差异说明。
- `bench --with-coverage` 默认关闭，原 summary、replay 和修复判据不变。
- 非 Docker pytest、make verify、标记 docker 的专项测试与本轮文件 ruff 分别取证。
- 更新 PROGRESS、README、COMPAT、docs/coverage.md；所有结论在 out/p8_evidence.log 留证。

### 8.5 历史扩展验收（延期，不用于本轮）

| # | 验收项 | 通过判据（证据） |
|---|---|---|
| 1 | 覆盖率报告来自真实工具 | 磁盘上存在 `coverage.dat` 与 `coverage.info`，且 Artifact 记录的 checksum 与文件一致 |
| 2 | 行/翻转覆盖率达标 | 后续显式门槛检查通过；分母来自相应类型的工具报告，不把 line 点数等同于 RTL 全部语句数 |
| 3 | 排除项未被滥用 | 不新增 RTL 文件/行排除；仅按 coverage type 分流；受保护源文件 checksum 不变 |
| 4 | 8 个 mutant 全部被真实回归检验 | 每个 mutant 都有独立 run_id、独立 `results.xml`、独立 Artifact |
| 5 | 变异得分达标 | `killed ≥ 7/8`，且未被杀死的 mutant 在报告中列出并说明原因 |
| 6 | 原 RTL 未被污染 | 变异后恢复的文件 checksum 与变异前相等 |
| 7 | 不伪造声明 | `PROGRESS.md` 附全部命令与真实输出摘要 |

---

## Phase 9：SVA 与 SymbiYosys 形式验证

### 9.1 目标

用 SVA 断言 + SymbiYosys（`sby`）证明 FIFO 的关键不变量，并把断言与仿真共用（同一份 SVA 在
Verilator 仿真中也生效），使"属性"成为可执行的规格。

### 9.2 环境探测（Phase 开头必做，结果写入 `COMPAT.md` §9）

| 探测项 | 命令 | 失败时的状态 |
|---|---|---|
| sby | `sby --version` | NOT_INSTALLED |
| Yosys | `yosys -V` | NOT_INSTALLED |
| Yosys SVA 支持 | `yosys -p "help read_verilog"` 中 `-sv` 与 `read -formal` 可用性 | UNSUPPORTED |
| 求解器 | `yices-smt2 --version` / `z3 --version` / `boolector --version` / `bitwuzla --version`（至少一个） | NOT_INSTALLED |
| Python 版 Yosys（免 sudo 备选） | `yowasp-yosys --version`、`yowasp-yosys-smtbmc --version` | 记录是否可用 |

**不写死版本**：只要求在 `COMPAT.md` 记录探测到的 `sby`/`yosys`/求解器三元组，并锁定"能跑通
`bmc + prove + cover` 的最小可用组合"。

### 9.3 交付物

1. `examples/fifo/formal/fifo_sva.sv`：模块 `fifo_sva`，用 `bind` 挂到 `fifo`（不改 RTL 主体，
   避免污染综合路径），至少包含：
   - `A_RESET`：`rst` 拉高后的下一个沿，`count==0 && !full && empty && dout==0`；
   - `A_NO_WRITE_WHEN_FULL`：`full |-> !wr_accepted`；
   - `A_NO_READ_WHEN_EMPTY`：`empty |-> !rd_accepted`；
   - `A_COUNT_RANGE`：`count <= DEPTH`；
   - `A_COUNT_UPDATE`：`count' == count + $countones({wr_acc, rd_acc}) - ...`（按 golden 语义精确表达）；
   - `A_DOUT_HOLD`：`!rd_acc |=> dout == $past(dout)`；
   - `A_FULL_EMPTY_EXCL`：`!(full && empty)`；
   - `C_*` cover：`full`、`empty`、同周期读写、指针回绕各至少 1 次可覆盖。
2. `examples/fifo/formal/fifo_bmc.sby`：`mode bmc`，`depth 24`；
   `examples/fifo/formal/fifo_prove.sby`：`mode prove`（k-induction），深度与引擎参数按探测结果确定；
   `examples/fifo/formal/fifo_cover.sby`：`mode cover`。
3. `app/tools/eda/sby.py`：`run(formal_task) -> FormalReport(tasks[], status, engine, depth, log_artifact)`，
   `status` **只能**从 `sby` 生成的 `status` 文件与 `engine_0/logfile.txt` 读取；读不到 → `FormalReportInvalidError`。
4. 断言复用：仿真侧启用同一 `bind` 文件（Verilator `--assert`），使 SVA 失败能杀死仿真并写入 `results.xml`。

### 9.4 验收标准

| # | 验收项 | 通过判据（证据） |
|---|---|---|
| 1 | 工具探测有据可查 | `COMPAT.md` §9 含 sby/yosys/求解器版本的真实输出 |
| 2 | BMC 有界证明 PASS | `fifo_bmc` 的 `status` 文件内容为 `PASS`，日志中无 `timeout` |
| 3 | k-induction 证明 PASS | `fifo_prove` 的 `status` 为 `PASS`，且日志显示 inductive step 通过（非仅 base case） |
| 4 | cover 目标可达 | `fifo_cover` 的 `status` 为 `PASS`，cover 语句在日志中逐条列出命中 |
| 5 | 断言非空转 | 人为注入 M01/M07 变异后，`fifo_bmc` 必须 `FAIL` 并给出反例 trace（`trace.vcd` 存在），作为"断言真的能抓错"的证据；之后再恢复原 RTL 并复跑 PASS |
| 6 | 断言不削弱 | `complete` 指令/full proof 覆盖所有断言（日志中 assert 计数与 SVA 文件里断言数一致） |
| 7 | 报告归档 | 每个任务目录的历史（`fifo_bmc/` 等）整体进 Artifact，含 `status`、`logfile.txt`、`trace.vcd` |

---

## Phase 10：设计阶梯（异步 FIFO → APB → UART/SPI → AXI-Lite）

### 10.1 目标

验证"同一套工作流"不是只对 FIFO 特化：按难度递增的 5 级阶梯复用 Spec→RTL→Test→Sim→Debug 流水线，
每级都有独立 golden 语义与 Reference Model。

### 10.2 阶梯定义

| 级 | 设计 | 关键规格（golden 语义） | 难度来源 |
|---|---|---|---|
| L0 | 同步 FIFO（已完成） | 见 `AGENTS.md` FIFO Golden 语义 | 基线 |
| L1 | 异步 FIFO | 双时钟 `wclk/rclk`，格雷码指针 + 两级同步器，`DEPTH=16`，`DATA_WIDTH=8`，满/空由格雷码比较产生；复位为各自时钟域异步高有效 | CDC、格雷码、同步器延迟 |
| L2 | APB4 Slave 寄存器堆 | `PSEL/PENABLE/PWRITE/PADDR[7:0]/PWDATA[31:0]/PRDATA/PREADY/PSLVERR`；4 个 32 位寄存器（CTRL/STATUS/DATA/IRQ）；1 个等待周期；非法地址 `PSLVERR=1` 且 `PRDATA=0` | 协议时序、错误响应 |
| L3 | UART + SPI | UART 8N1、`clk/baud = 868`（115200@100MHz，取整误差 ≤2%）、16 倍过采样、可选奇偶；SPI Master mode0、8 位、`clk_div` 可配、`CS` 低有效 | 波特率误差、采样中点、CPOL/CPHA |
| L4 | AXI4-Lite Slave | 5 通道握手、`AWVALID/WVALID` 独立、单 outstanding、4 个寄存器、`BRESP/RRESP=OKAY`、非法地址 `SLVERR` | 通道解耦、握手死锁 |

### 10.3 每级必须交付

1. `examples/<design>/spec.yaml`（结构化 Specification，含 `functional_requirements`、`corner_cases`）；
2. `app/models/reference/<design>_model.py`（**独立实现，不得读 RTL**）与 `tests`；
3. `examples/<design>/rtl/*.sv`、`verification/`（cocotb）、`Makefile`；
4. **≥2 个注入 bug** 的 sample（`examples/<design>/bugs/`），用于 Phase 5 调试链路的跨设计泛化验证；
5. 覆盖率（Phase 8 链路）与形式属性（Phase 9 链路，L1 起必需 CDC/不变量断言）。

### 10.4 验收标准

| # | 验收项 | 通过判据（证据） |
|---|---|---|
| 1 | 每级真实回归 PASS | 各级 `results.xml` 中 `failures=0` 且 `tests` 数量 = 该级登记用例数 |
| 2 | 每级 bug 样本可被抓 | 每个注入 bug 在真实回归中产生 `failures>0`，且修复后回归 PASS（测试文件 checksum 不变） |
| 3 | 覆盖率达标 | 每级 `line ≥ 95%`、`toggle ≥ 90%`（L1 需覆盖两时钟域） |
| 4 | 形式属性 | L1 起每级至少 1 组 `sby` `bmc` PASS，覆盖该级核心不变量 |
| 5 | 横向一致性 | `scripts/run_ladder.py` 输出 L0–L4 汇总表，所有数字来自各自 Artifact，无手填 |
| 6 | 顺序执行 | 允许按 L1→L2→L3→L4 分批完成，但每级必须独立通过后再进入下一级 |

---

## Phase 11：波形感知调试与回归管理

### 11.1 目标

让 Debug 输入从"日志文本"升级为"结构化失败现场"：失败时刻的信号窗口、覆盖率缺口、最近变更，
并建立可比较的回归基线，防止修复引入新故障。

### 11.2 交付物

1. **波形采集**
   - `examples/fifo/Makefile` 增加 `trace` 目标（Verilator `--trace-fst --trace-structs`）；
   - `app/tools/eda/waveform.py`：`WaveformRef`（ArtifactRef + 顶层信号清单 + 时间范围）；
   - **失败窗口提取**：cocotb 测试在失败时把最近 N=32 个周期的被监视信号以确定性 JSON 写出
     （`failure_context.json`：`cycle, wr_en, rd_en, din, dout, full, empty, count, wr_ptr, rd_ptr`）；
     依据为测试内部记录，不依赖外部波形解析（FST 解析为可选增强）。
2. **调试上下文组装**
   - `app/agent/context/debug_context.py`：`DebugContext(spec, rtl_ref, assertion_failures, failure_window,
     coverage_gaps, changed_files, previous_attempts)`，序列化进 prompt，**只含结构化小数据**（不进 State 大字段）；
   - 断言失败（Phase 9 SVA）与仿真失败统一映射到同一 `FailureKind` 枚举。
3. **回归管理**
   - `app/persistence/regression_store.py`：SQLite（`runs/regression.db`，gitignore 已排除）表
     `run(run_id, design, test_id, seed, checksum_test, checksum_rtl, tests, failures, status, coverage_line, coverage_toggle, ts)`；
   - `scripts/regress.py`：按设计/用例筛选、可配 `--jobs`、与基线比对，输出"新增失败/已修复/仍失败/flaky"四类；
   - **flaky 检测**：同 seed 重复 N=3 次必须结果一致；不一致即标记 flaky 并阻断 baseline 更新。
4. **基线与门禁**
   - `runs/baseline.json`：最后一次全绿运行的 run_id + 各 Artifact checksum；
   - 任何新增失败必须阻断，`PROGRESS.md` 记录比对表格。

### 11.3 验收标准

| # | 验收项 | 通过判据（证据） |
|---|---|---|
| 1 | 失败现场可复现 | 对固定 bug 样本，`failure_context.json` 的窗口能覆盖真实出错周期（人工核对 `results.xml` 中失败用例 + 信号表） |
| 2 | 回归库有真实数据 | `regression.db` 中行数与实际执行次数一致，checksum 与 Artifact 一致 |
| 3 | 四类比对正确 | 构造"修复 / 新增失败 / 未变 / flaky"四种场景，`regress.py` 分类结果全部正确 |
| 4 | flaky 可检出 | 用 1 个故意不稳定的测试（依赖未初始化 X）验证被标记为 flaky 且未污染基线 |
| 5 | 修复后回归全绿 | 同一 bug 修复后复跑，`new_failures=0`，基线更新且 `baseline.json` checksum 对应 |
| 6 | 波形可选不阻塞 | FST 缺失时调试仍可用（降级为 JSON 窗口），状态标注 `waveform: unavailable` |

---

## Phase 12：开源后端演示链路（演示级，非签核）

### 12.1 目标

打通"RTL → 综合 → 布局布线 → GDS"的开源链路，用于**演示与教学**，明确标注 `signoff: false`。
本 Phase 的任何面积/时序/功耗数字都只作为链路连通性证据，**不得**表述为签核结论。

### 12.2 环境探测（Phase 开头必做，结果写入 `COMPAT.md` §12）

| 探测项 | 命令 | 失败时的状态 |
|---|---|---|
| Yosys | `yosys -V` | NOT_INSTALLED |
| OpenROAD | `openroad -version` | NOT_INSTALLED |
| PDK | `echo $PDK_ROOT` + `ls $PDK_ROOT`（存在 `sky130A` 等） | NOT_INSTALLED |
| KLayout | `klayout -v` | NOT_INSTALLED（仅 GDS 查看需要） |
| Magic/Netgen | `magic -v` / `netgen -batch lvs` | NOT_INSTALLED（DRC/LVS 演示可选） |
| 磁盘 | `df -h` | 记录可用空间（PDK + 布局布线通常需数 GB） |

**不写死版本**：`OpenROAD ↔ PDK` 的搭配以"探测到的 `PDK_ROOT` 中的 PDK 版本 + 该 OpenROAD 能否
成功 `read_lef/read_liberty`"为准，锁定组合写入 `COMPAT.md`；若 PDK 与 OpenROAD 不匹配（常见于
`sky130A` 的 `.lib`/`.lef` 版本错配），记录真实报错并标记 `UNSUPPORTED`，不得手工改 LEF/LIB 凑通。

### 12.3 交付物

1. `examples/fifo/backend/synth.ys`：Yosys 综合脚本（`read_verilog -sv` + `synth` + `stat` +
   `write_verilog` + `write_json`），生成 `fifo_synth.v` 与 `stat` 报告；
2. `examples/fifo/backend/flow.tcl`：OpenROAD 脚本，按 `read_lef/read_liberty/read_verilog/link_design →
   initialize_floorplan → place_pins → global_place → detailed_place → CTS → global_route → detailed_route →
   write_def/write_gds → report_checks/report_area` 顺序执行，关键步骤设 `-exit` 失败即中止；
3. `app/tools/eda/openroad.py` + `app/tools/eda/yosys.py`：跑脚本、收集报告 Artifact；
4. `BackendReport(signoff=False, pdk, flow_steps[], area_um2, wns_ns, drc_violations, artifacts[])`，
   **所有字段必须来自报告文件的解析**，解析失败即 `BackendReportInvalidError`；
5. `docs/backend-demo.md`：明确写出"演示级，非签核"，列出**未做**的签核项（DRC/LVS/IR/EM/STA 全 corner/功耗）。

### 12.4 验收标准

| # | 验收项 | 通过判据（证据） |
|---|---|---|
| 1 | 工具与 PDK 探测有据 | `COMPAT.md` §12 记录真实输出；缺失项标 `NOT_INSTALLED` |
| 2 | 综合成功 | Yosys 退出码 0 且 `stat` 报告中 cell 数与面积单元可解析 |
| 3 | 布局布线跑通 | OpenROAD 全流程退出码 0，日志中每个 step 有对应的完成标记 |
| 4 | 产物完整 | `fifo_synth.v`、`fifo.def`、`fifo.gds`、`report_area.rpt`、`report_checks.rpt` 全部进 Artifact 并可校验 checksum |
| 5 | 数字有来源 | `BackendReport` 每个数值都能在对应 `.rpt` 中定位到原始行 |
| 6 | 不得冒充签核 | 报告、日志、README、`PROGRESS.md` 中该链路一律带 `signoff: false` 与"演示级"标注 |
| 7 | 不匹配即失败 | 工具/PDK 缺失或版本不匹配时，Phase 状态为 `NOT_INSTALLED`/`UNSUPPORTED`，**不得**输出任何面积/时序数值 |

---

## 附：与主线的依赖关系

```
Phase 0 ──► Phase 1 ──► Phase 2 ──► Phase 3 ──► Phase 4 ──► Phase 5 ──► Phase 6 ──► Phase 7
                │           │            │
                │           ├──► Phase 8（覆盖率 + 变异，依赖 Phase 2 回归）
                │           ├──► Phase 9（SVA + sby，依赖 RTL + 复位语义）
                │           ├──► Phase 11（波形/回归，依赖 Phase 4/5 的 Debug 链路）
                │           └──► Phase 10（阶梯 L1–L4，复用 8/9/11）
                └──────────────► Phase 12（后端演示，只依赖 L0 RTL + Yosys）
```

执行顺序建议：`8 → 9 → 11 → 10 → 12`。Phase 10 的最后一级（AXI-Lite）可延后，但 L1（异步 FIFO）
建议尽早做，因为它检验工作流对 CDC 的泛化能力。
