# Phase 8b：变异测试 + 最小设计集

变异测试衡量的是**测试能否发现缺陷**，覆盖率衡量的是**代码是否被执行**。Phase 8 的 FIFO 覆盖率
4 行 100%，没有区分度，因此本轮以「突变检出率」为主指标，覆盖率只作参考值，不设默认阈值。

本轮不调用 LLM、不读模型凭据（`CHIPDESIGN_ENV_FILE=''`），不涉及 Phase 7（MySQL / MinIO），
不改 12 个 FIFO 样本、提示词、30% 补丁阈值、隐藏测试集、补丁契约、C-1..C-7 断言与 Phase 8 保护文件；
`examples/fifo/bugs/bug_fwft_dout*` 保持原状。新增内容只在 `bench/mutants/` 与 `examples/<design>/`。

## 1. 最小设计集（examples/）

| 设计 | 语义要点 | RTL 行数 | 可见测试 | 隐藏测试 |
|---|---|---|---|---|
| `counter` | 8 位递增计数器；load 优先；0xFF 回绕；`prev_count` 顺序敏感；`at_max` / `wrap` 组合输出 | 51 | 7 | 5 |
| `traffic_fsm` | 红绿灯状态机（GREEN→YELLOW→RED）；hold 计数；`prev_state` 顺序敏感 | 85 | 7 | 4 |
| `rr_arbiter` | 4 路 round-robin 仲裁；指针轮转；`grant` 单热；无请求时清空 | 105 | 7 | 4 |
| `shiftreg` | 8 位左移寄存器；load 优先；`sin` 串入；`msb_d` 顺序敏感；`all_ones` / `any_set` | 54 | 6 | 4 |
| `handshake_pipe` | 两槽位 valid/ready 流水线；`in_ready` 组合依赖本拍 `out_ready`；`out_data` 在 `out_valid=0` 时为无关值 | 63 | 7 | 4 |

构建契约完全沿用 FIFO：每个设计只有参数化的 `Makefile`（`RTL` / `TEST_MODULE` / `VERIF_DIR` /
`EXPECTED_TESTS`），共享逻辑在 `examples/common.mk`；普通构建落 `sim_build/{none,docker}/<tag>/`，
结果 XML 落 `out/<tag>/results.xml`；覆盖率构建另在 `out/coverage/coverage-<uuid>/`。

```bash
export PATH="$HOME/.local/eda/bin:$PATH"
export CHIPDESIGN_ENV_FILE=''          # 本轮不需要任何 API key
make -C examples/counter verify        # 可见：7 tests / 0 failures
make -C examples/counter verify TEST_MODULE=counter_hidden_test \
  VERIF_DIR=$PWD/examples/counter/verification_hidden EXPECTED_TESTS=5
```

5 个设计 × （可见 + 隐藏）在宿主 Verilator 5.050 下全部 `DESIGN_EXIT=0`，数字与上表一致
（证据见 `out/p8b_evidence.log` 与 `out/p8b/verify_<design>.log`）。

## 2. 命令入口

```bash
make mutants                            # 全量战役（默认 8 并发，可用 MUTANT_JOBS 覆盖）
make mutants-docker                     # 沙箱抽检（需 EDA_DOCKER_IMAGE 与可用 daemon）
python -m bench.mutants.mutate --list   # 只列出各设计候选数，不跑仿真
python out/p8b/cov_report.py            # 覆盖率参考值汇总（只读）
```

`mutants` **故意不挂进 `make verify`**：每个突变体都要真实编译 + 仿真一次，默认门禁不该有这种成本。

## 3. 算子定义（7 类）

注入器 `bench/mutants/mutate.py` 逐行整行替换，写盘前逐字符校验原文，注释 `//` 之后的文本不参与改写。

| 算子 | 规则 | 说明 |
|---|---|---|
| `op_replace` | `==`↔`!=`、`&&`↔`||`、`+`→`-`、`<<`↔`>>`；一元 `\|x`→`&x`；`!x`→`x` | 最长匹配优先，避免 `==` 被 `=` 抢匹配 |
| `boundary_pm1` | 带位宽字面量 ±1，按位宽回绕（`8'hFF`→`8'h00` / `8'hfe`） | 复位块内的字面量由 `reset_value` 优先占有 |
| `reset_value` | 复位块 `if (rst) begin ... end` 内字面量 +1 | 只认 `if (rst)` 起的块 |
| `cond_negate` | `if (expr)` → `if (!(expr))` | 保留 `end` / `else` 前缀 |
| `width_truncate` | 同宽标识符赋值 `lhs <= rhs;` → `lhs <= {1'b0, rhs[N-2:0]};` | 见下方说明 |
| `blocking_nonblocking` | `always_ff` 内 `x <= y` → `x = y`，块头 `always_ff` → `always`（一处候选含两处 edit） | 每条非阻塞赋值一个候选 |
| `sensitivity_omit` | `always_comb` → `always @(<单个读信号>)` | 读信号 = 块内标识符 − 左值 − 关键字；首/末各一版 |

**为什么 `width_truncate` 不改声明位宽**：把 `[N:0]` 改成 `[N-1:0]` 会让 cocotb + Verilator 的
`-Wall` 触发 `WIDTHTRUNC` / `WIDTHEXPAND` 警告，工具直接 `%Error: Exiting due to N warning(s)`。
对 5 个设计的全部 `[N:0]` 声明（含端口）逐条收窄各跑一次可见仿真，**22/22 全部编译失败**
（`out/p8b/pilot_port.log`，`COUNTS={'compile_failed': 22}`），作为缺陷样本没有意义；
因此改为保持声明位宽、只清零右值最高位，语义仍是「丢掉一条高位」，且能通过编译。

**去重与优先级**：同一行同一片段同一结果只保留一个候选，`reset_value` > `boundary_pm1` >
`op_replace` > `cond_negate` > `width_truncate` > `blocking_nonblocking` > `sensitivity_omit`。
排序键 `sha256("<seed>|<design>|<operator>|<line>|<fragment>")`，默认 `seed=20261112`，
同一份 RTL + 同一 seed 产出逐字节相同的候选列表与编号（`<design>__<operator>__L<line>_<n>`）。

## 4. 判定与检出率口径

`bench/mutants/campaign.py` 对每个突变体跑真实仿真，判定只认 `out/<tag>/results.xml`
（复用 `app/tools/eda/results_xml.parse_results_xml`，不另写一套解析）：

| verdict | 条件 |
|---|---|
| `killed_visible` | 可见测试 `failures > 0` |
| `killed_hidden` | 可见测试通过，隐藏测试 `failures > 0` |
| `equivalent` | 可见与隐藏都通过（判为等价突变，也可能是测试盲区） |
| `compile_failed` | 没有 results.xml 且日志含 `%Error` / `make: ***` 等编译标记 |
| `other` | 计数不符、结果不可解析、超时等 |

口径：

* `runnable = killed + equivalent`（编译失败的突变体没有可判定行为，不进分母）
* **检出率 = killed / runnable**，同时给 `visible_only`（killed_visible / runnable）
  与 `hidden_only`（killed_hidden / runnable）两列，用来区分「可见测试就能发现」与「只有隐藏测试能发现」
* 语料 `bench/mutants/truth.json` **只收 killed 样本**（含 bug 行号、算子、设计、检出方），
  因此语料内检出率恒为 100%；真实测试质量必须看 runnable 口径
* `bench/mutants/private/` 存一批私有突变（`index.json` + 变异后的 RTL），已被 `.gitignore`
  忽略，不入库、不进文档示例；用途是后续回归时避免"针对公开 201 个样本调参"

## 5. 实测结果（seed=20261112，jobs=8，宿主 none 隔离）

`make mutants` → `CAMPAIGN_EXIT=0`，`elapsed_s=218.1`，239 个候选。

| 分组 | 生成 | 检出 | 可见 | 仅隐藏 | 等价 | 编译失败 | 其他 | runnable | 检出率 |
|---|---|---|---|---|---|---|---|---|---|
| 总体 | 239 | 201 | 179 | 22 | 30 | 8 | 0 | 231 | 0.8701 |
| counter | 27 | 24 | 24 | 0 | 3 | 0 | 0 | 27 | 0.8889 |
| traffic_fsm | 59 | 47 | 45 | 2 | 8 | 4 | 0 | 55 | 0.8545 |
| rr_arbiter | 101 | 89 | 70 | 19 | 8 | 4 | 0 | 97 | 0.9175 |
| shiftreg | 19 | 16 | 15 | 1 | 3 | 0 | 0 | 19 | 0.8421 |
| handshake_pipe | 33 | 25 | 25 | 0 | 8 | 0 | 0 | 33 | 0.7576 |

| 算子 | 生成 | 检出 | 可见 | 仅隐藏 | 等价 | 编译失败 | runnable | 检出率 |
|---|---|---|---|---|---|---|---|---|
| `boundary_pm1` | 117 | 102 | 83 | 19 | 7 | 8 | 109 | 0.9358 |
| `cond_negate` | 32 | 32 | 32 | 0 | 0 | 0 | 32 | 1.0000 |
| `op_replace` | 23 | 23 | 23 | 0 | 0 | 0 | 23 | 1.0000 |
| `sensitivity_omit` | 10 | 10 | 10 | 0 | 0 | 0 | 10 | 1.0000 |
| `reset_value` | 15 | 14 | 14 | 0 | 1 | 0 | 15 | 0.9333 |
| `width_truncate` | 15 | 14 | 12 | 2 | 1 | 0 | 15 | 0.9333 |
| `blocking_nonblocking` | 27 | 6 | 5 | 1 | 21 | 0 | 27 | 0.2222 |

丢弃原因：

* `compile_failed` 8 个，全部是 `boundary_pm1` 把 FSM 的 `localparam` 状态值改到与相邻状态撞值，
  Verilator 报 `%Warning-CASEOVERLAP`，警告即错误（traffic_fsm 4 个、rr_arbiter 4 个）。
* `equivalent` 30 个，其中 21 个来自 `blocking_nonblocking`——这些 `always_ff` 块里没有多个赋值
  之间的读后写竞争，改成阻塞赋值在 Verilator 的求值顺序下行为不变，可见 + 隐藏测试都通过。

## 6. 覆盖率参考值（不设阈值）

用 Phase 8 的 `CoverageRunner`（`scripts/run_coverage.py`）逐设计跑真实 Verilator 覆盖率，
数值取自工具自己写的 `summary.txt`（`verilator_coverage --report summary`）：

| 设计 | 行覆盖 | 翻转覆盖 | 分支覆盖 | Runner 状态 |
|---|---|---|---|---|
| counter | 100.0% (5/5) | 100.0% (76/76) | 100.0% (2/2) | `COVERAGE_REPORT_FORMAT` |
| traffic_fsm | 85.7% (6/7) | 100.0% (36/36) | 100.0% (8/8) | OK |
| rr_arbiter | 100.0% (18/18) | 100.0% (38/38) | 80.0% (8/10) | OK |
| shiftreg | 100.0% (5/5) | 100.0% (66/66) | 100.0% (2/2) | `COVERAGE_REPORT_FORMAT` |
| handshake_pipe | 100.0% (3/3) | 100.0% (88/88) | 100.0% (6/6) | OK |

**已知工具行为**：counter 与 shiftreg 的 `else if` 行在 Verilator 5.050 下会产生 2 条记录，
`verilator_coverage --filter-type line` 没有把它们过滤掉，LCOV 行报告里混入 `BRDA`，
Phase 8 的严格校验（保护代码，未改）因此拒绝该报告。这两个设计的参考值改为直接取同一次
`make coverage` 写出的 `summary.txt`（工具原生输出，非推算），不修改校验逻辑、不放宽口径。

对照观察（只描述，不推断因果）：`handshake_pipe` 行/翻转/分支三项都 100%，检出率却最低
（0.7576，33 个候选里 8 个是等价突变）；`traffic_fsm` 是唯一行覆盖未满的设计（85.7%），
检出率 0.8545 排第二低；`rr_arbiter` 分支覆盖只有 80%，检出率反而最高（0.9175）。
覆盖率与突变检出率在这 5 个设计上没有呈现单调关系。

## 7. 沙箱抽检（docker 与宿主一致性）

```bash
EDA_DOCKER_IMAGE=cda-eda:6.8 python -m bench.mutants.docker_sample --samples 2
```

每类结论抽 2 个，共 **8 个**突变体在 `cda-eda:6.8` 内重跑（`--network=none`、`--cap-drop=ALL`、
仓库根只读、`examples/<d>/{sim_build,out}` 可写），8/8 判定与宿主一致（`DOCKER_SAMPLE_EXIT=0`，
239s）：`killed_visible` 2、`killed_hidden` 2、`equivalent` 2、`compile_failed` 2。
容器内构建落在 `sim_build/docker/<mutant_id>/`，不覆盖宿主 `sim_build/none/` 产物。

## 8. 局限

1. **等价突变判定是"双通过"**：可见 + 隐藏都通过就记为等价，无法区分真等价与测试盲区。
   `blocking_nonblocking` 的 22% 检出率即受此影响——它既可能真是等价，也可能是测试没覆盖到。
2. **语料检出率恒 100%**：`truth.json` 只收 killed 样本（201 个，≥100 要求），所以它的用途是
   "缺陷样本集"，不是测试质量指标；质量指标必须看 `runnable` 口径的 87.01%。
3. **算子对语法形态敏感**：`else if` 会额外产生 branch 覆盖记录，`localparam` 撞值会让
   突变体编译不过；这些都被如实记为 `equivalent` / `compile_failed`，没有为了让数字好看而剔除。
4. **私有突变不公开**：`bench/mutants/private/` 的 15 个突变体不写进文档示例，避免后续调参时
   针对公开样本过拟合；它们已进 `.gitignore`，不入库。
5. **同一 tag 并发不隔离**：与 Phase 8 相同的限制，同一 `sim_build/<isolation>/<tag>` 不能并发跑。
6. **覆盖率不设默认阈值**：本阶段没有 `--line-min` / `--toggle-min` 默认值，参考值不参与修复成功判据。
