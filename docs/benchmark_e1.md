# Phase E1：评测基准与对照（CirFix 子集 + 多模型）

本文只记录**已经真实执行**的东西。数字分「首轮」「终轮」两栏写，不覆盖历史；
任何没跑的项目写在「未验证」里，不写成通过。

---

## 1. 这个基准在测什么

Agent 的 Debug 能力可以拆成两件事，混在一起测会得到无法解释的分数：

1. **会不会改**：给定失败现场（`results.xml` + 日志 + RTL），模型能否提交一份符合补丁契约的
   行级补丁；
2. **改对了没有**：补丁落地后，RTL 是否能在**真实仿真**里同时通过可见测试与隐藏测试。

E1 只把第 2 件事当成唯一结论来源，第 1 件事作为过程指标（格式错误率 / 阈值拒单率 / 定位命中率）。
判定不走 LLM，全部来自 `results.xml` 计数（红线 1）。

两个数据集：

| `--dataset` | 来源 | 用途 |
|---|---|---|
| `mutants` | 本项目 Phase 8b 自建突变语料（`bench/mutants/`） | 私有缺陷，用于观察"见过/没见过"的差异 |
| `cirfix` | CirFix 公开仓库子集（`bench/cirfix/`） | 公开缺陷，用于观察是否会背题（见 §5） |

---

## 2. CirFix 适配

### 2.1 来源与许可证

| 项 | 值 |
|---|---|
| 适配仓库 | `https://github.com/pasantiesteban/CirFix_Repair.git` |
| 上游论文仓库 | `https://github.com/pasantiesteban/CirFix` |
| commit | `c1eaf65e30bf823c0b7f2e8562c0595502c850f2`（2022-03-25） |
| 许可证 | MIT（Copyright (c) 2021 Hammad Ahmad），原文随快照保存在 `bench/cirfix/upstream/` |

`bench/cirfix/adapt.py` 每次生成前用 `git rev-parse HEAD` 与 `manifest.SOURCE_COMMIT` 比对，
不一致直接 `SystemExit`；生成目录没有 `.cirfix_generated` 标记则拒绝写入。这样"上游漂移后
拿旧适配结果冒充新结论"在流程上不可达。

### 2.2 规模与跳过清单

适配 **20 题 / 6 个 benchmark**：

| benchmark | 题数 | 缺陷类型概览 |
|---|---|---|
| `decoder_3_to_8` | 4 | 译码输出位反相、分支缺失 |
| `first_counter_overflow` | 4 | 溢出条件错、位宽错 |
| `flip_flop` | 2 | 复位/使能极性错 |
| `fsm_full` | 3 | 状态机删分支、优先级漏 `req_3` |
| `lshift_reg` | 4 | 采样沿错（posedge/negedge） |
| `mux_4_1` | 3 | 选择表达式错、端口拼接错 |

跳过 **12 条**，全部登记在 `manifest.SKIPPED` 与 `validation.json.skipped`，不静默丢弃：

| 类别 | 条数 | 说明 |
|---|---|---|
| `compile_error` | 3 | `decoder_3_to_8__kgoliya_buggy1` 用 `<=` 语法非法；`opencores` / `sdram_controller` 整目录依赖上游产物，无法独立构建 |
| `multi_bug` | 3 | 单个变体含多个独立缺陷，无法归因到单一行级补丁 |
| `equivalent` | 2 | 缺陷与原设计在接口/行为上等价，仿真无法区分 |
| `quota` | 4 | 单 benchmark 配额已满（每 benchmark 最多取 4 题），避免小 benchmark 重复刷分 |

### 2.3 双向验证：首轮与终轮

每题跑 4 次真实 `make verify`（缺陷版×可见、缺陷版×隐藏、修复版×可见、修复版×隐藏），
结论只来自 `results.xml`。四个档位定义见 `bench/cirfix/validate.py` 文档字符串。

| 轮次 | 命令 | adapted | compile_fail | undetected | broken_golden | 成功率 | 墙钟 |
|---|---|---|---|---|---|---|---|
| 首轮 | `python -m bench.cirfix.validate` | **14 / 20** | 2 | 1 | **3** | 0.70 | 1072.2 s |
| 终轮 | 同上（模板修正后） | **19 / 20** | 0 | 1 | **0** | 0.95 | 443.4 s |

首轮结果归档在 `out/e1/validation_v1_before_fsm_fix.json`，终轮在 `bench/cirfix/validation.json`。

**首轮 14/20 的两个原因，分别是「我的模板写错了」和「我没定住编译」**：

1. **3 个 `broken_golden` 全部来自 fsm_full，根因是我自写的隐藏测试模板缺陷**。
   golden 的 `gnt_*` 是寄存器输出：在时钟沿按**上一拍 state** 译码，所以撤销请求后的那一拍
   `gnt` 仍保持有效。我最初的 `test_grant_is_one_hot` 拿**本拍** `reqs` 去校验**本拍** `gnt`，
   这条断言与设计语义自相矛盾，golden 必然失败。修正为"按上一拍 reqs 校验本拍 gnt"，
   **one-hot 约束一条没删、阈值与判定口径一处没放松**，改的是断言与语义的一致性。
   修正后 fsm 三题子集 3/3 adapted（`out/e1/validation_fsm_full_fixed.json`，exit 0，92 s）。
2. **2 个 `mux_4_1` 在首轮是 `adapted_compile_fail`，终轮变成 adapted**。
   这两题的档位翻转**根因未定位**：首轮与终轮之间对 mux 没有任何代码改动；随后用
   `--only mux_4_1` 独立复跑两次都是 3/3 adapted（`out/e1/validation_mux_repeat.json`），
   说明结论可重复，但"首轮为什么编译不过"没有查到。**不排除首轮并发压力下的环境抖动**，
   已如实记入 §6 局限。

> 注意：首轮的 `broken_golden` 是对**适配产物**的判定，不是对 CirFix 上游的判定。
> 上游 golden 没有改动过一个字符。

### 2.4 评测口径（必须写清楚）

- **"修好了"的判定依据是本项目自写的隐藏测试，不是 CirFix 原始 oracle。**
  CirFix 论文的原始测试平台在其私有环境里；本项目的可见/隐藏测试都是按 RTL 语义重新写的
  cocotb 用例（`bench/cirfix/templates/<benchmark>/{visible,hidden}.py`）。
- 因此 **修复率不得与 CirFix 论文中的数字直接比较**：题目子集不同（20 题 vs 论文全集）、
  跳过规则不同、测试严格度不同、仿真器不同（Verilator 5.050 vs Icarus）。
  正确用法是：**同一套题目 + 同一套测试下横向比较不同模型**。
- 可见测试与隐藏测试相互独立：隐藏集放在 `verification_hidden/`，不进提示词、不进工作区，
  Debug 阶段不加载。补丁契约、30% edit_ratio 阈值、C-1..C-7 断言均未因任何模型改动。

### 2.5 那 1 个 `undetected` 是覆盖盲区，不是模板缺陷

`lshift_reg__kgoliya_buggy1`：缺陷把 `posedge` 采样改成 `negedge`。本项目的 cocotb 激励在
上升沿后 2 ns 更新、并保持到下一个上升沿，因此 negedge 采样拿到的输入与 posedge 完全相同——
在该激励下**行为等价**，两套测试都通过。

这是**测试覆盖不到**，不是判定逻辑错。处置：保留该题并如实标 `undetected`，
不通过加"刚好能杀它"的补丁式断言来刷成功率（那等于改测试迁就结论）。若要覆盖这类缺陷，
应在模板层增加"输入在非采样沿变化"的定向用例，属于下一轮工作，本轮未做。

---

## 3. 指标定义

全部实现在 `bench/e1/metrics.py`（纯函数，单测见 `tests/unit/test_e1_metrics.py`）。
缺数据一律写 `None` / `-`，不猜、不用 0 填充。

| 指标 | 定义 | 为什么这么定 |
|---|---|---|
| 修复率 `fix_rate` | 通过隐藏测试的运行数 / 总运行数 | 唯一"真修好"的口径 |
| Wilson 95% 区间 | 二项比例的 Wilson score 区间 | 20 题量级下正态近似会给出负下界 |
| `pass@1` | 每样本 `c_i / n_i` 的均值 | 无偏，不是"只取第一次" |
| `pass@k` | `1 - C(n_i-c_i, k)/C(n_i, k)` 的均值；`k > n_i` 记 `None` | 与 Codex 论文同式；不足 k 次不给数字 |
| 阈值拒单率 | 因 `EDIT_RATIO_EXCEEDED` 被拒的运行占比 | 30% 阈值是**护栏**，拒单多说明模型倾向大改 |
| 格式错误率 | 因 `NO_PATCH` / `MALFORMED_PATCH` 被拒的运行占比 | 与"看懂了但改不对"分开统计 |
| 定位命中率 | 有 truth 行号的运行中 `locate_hit` 为真的比例 | 只对有标注的样本计算 |
| 平均轮次 | Debug 循环实际轮次均值 | 反映收敛速度，不参与 PASS 判定 |
| `edit_ratio` | 改动行数 / 原文件行数 | 与 30% 阈值同口径 |
| token 成本 | `tokens_in` / `tokens_out` / `reasoning_tokens` 与按单价折算的 USD | 单价由 `--price-input/--price-output` 传入，不内置厂商价格 |
| 隐藏集过拟合率 | 可见通过**且确实调用过模型**（`rounds`、`llm_calls` 不同时为 0）的运行中隐藏失败的比例；无模型调用的可见通过运行剔除并单列 `visible_pass_without_llm_calls_*` | 过拟合指“照着可见断言改”；生成阶段就可见过/隐藏败（§8.4）不能记到 Debug 头上 |
| `unknown_*` / `evaluated_runs` | `status` 不是 PASSED/FAILED 的运行数/占比/样本单列；`evaluated_runs = runs - unknown_runs` | 端点超时、录制缺失是环境问题，不能算模型没修好；`fix_rate` 分母仍是 `runs`，保持历史可比 |
| 修复机会率 `opportunity_rate`（并列） | 至少有一次补丁被接受并应用的样本 / 至少有一次真实跑完的样本 | 阈值拒单意味着补丁从未落地；把“闸门没让改”与“改了没修好”分开 |
| 条件修复率 `conditional_fix_rate`（并列） | 拿到修复机会的样本中真正修好的比例 | 与 `fix_rate` 并列，不替换；分母可核对 `opportunity_samples` |
| 阈值拒单独立统计（并列） | 按样本（`threshold_rejected_samples`）、按补丁（`threshold_patches`，含 `math` 分类 impossible / floor_ok / unknown） | 补丁级分类来自离线数学下界，不重放、不调模型；旧结果无该字段时补丁级为 0 |

> 三种口径（主 / 并列 / 反事实）的含义、E2 实测数字与混用禁忌见 §8.6。

---

## 4. 怎么跑

```bash
# 只看不花钱：replay（读已录制响应）
make bench-e1 E1_DATASET=cirfix E1_MODEL=<model> E1_MODE=replay E1_RUNS=3

# 真实调用：必须显式给上限，重试有上限，失败调用如实计入
make bench-e1 E1_DATASET=cirfix E1_MODEL=<model> E1_MODE=live E1_RUNS=3 E1_MAX_LIVE_CALLS=60

# 多模型对照表（只读结果文件，不重算）
make compare-models
```

- 结果分文件：`out/BENCH_<dataset>_<model>.json`；对照表：`out/E1_COMPARE.md`。
- `make bench-e1` **故意不挂进 `make verify`**：它要跑真实模型与大量仿真，属于按需执行的基准。
- CirFix 侧：`make cirfix-adapt`（生成 20 题）→ `make cirfix-validate`（双向验证）。
  `--only` 必须配合 `--out` 指向别的文件，防止子集结论覆盖全量结论。

---

## 5. 污染与过拟合怎么看待

- CirFix 是**公开仓库**，模型训练语料很可能包含它。因此在 cirfix 上分数高，不能直接解释为
  "Debug 能力强"。
- 本项目的 `mutants` 数据集是**私有的**（Phase 8b 现场生成，未公开），用它观察同一模型在
  "大概率没见过"的缺陷上的表现。
- 对照表的用途是**报告差异**：`cirfix` 与 `mutants` 之间的差距只作为"可能存在记忆"的信号，
  **不据此断言因果**（差距也可能来自题目难度、缺陷类型分布、测试严格度）。
- 隐藏集过拟合率是另一条独立线索：可见通过但隐藏失败，说明改动是"贴着可见断言"做的。

---

## 6. 已知局限（不要当成已解决）

1. **`lshift_reg__kgoliya_buggy1` 判 `undetected`**：见 §2.5，属于激励覆盖盲区。
   若要改，只能加定向用例，不能改判定口径。
2. **`mux_4_1` 两题的 v1→v2 档位翻转根因未定位**（首轮 `adapted_compile_fail` → 终轮 adapted）。
   已排除"不可重复"（独立复跑两次均 3/3），但首轮为何编译失败没有查到证据。
   fsm_full 三题的翻转**已定位**（自写隐藏测试模板缺陷），两者不要混为一谈。
3. **pytest 自报耗时与墙钟存在过 585 s 的差距，但未定位**：首轮收尾时脚本 wall 1029 s、
   pytest 自报 444.61 s。后续在新环境下重测（全量 `pytest tests -q`）得到的是
   **wall 479 s / 自报 499.33 s（−20 s）**，方向相反；小套件对照也在 ±1.3 s 内，
   30 s 时钟探针差 0.367 s（NTP 已同步）。因此**可以排除“固定的解释器退出/9p 刷盘开销”这个假设，
   但首轮那 585 s 仍未定位**。两项数据都保留，不挑好看的那一个。
4. **20 题来自 6 个小型 benchmark**：每题 RTL 规模在几十行量级，缺陷类型集中在
   位宽/极性/分支/采样沿四类。**结论不能外推到大型设计、时序约束、跨模块接口变更**。
5. **`ruff` 未安装**：静态检查本轮只跑了 `compileall` + import 冒烟 + 三个 CLI `--help`。
   没有 lint 结论，不假装通过。
6. **适配层的 `hidden` 模板是自写产物**：它与 CirFix 上游测试不是同一套（§2.4）。
   修改模板必须重跑全量双向验证，并保留旧结果文件。
7. **未做**：未跑 `make docker-stress`；未做多轮重复（每题 runs≥3）的全量对照——那属于第三段；
   未做 LLM judge 复评。

---

## 7. 复现清单（本轮真实执行过的命令）

```text
PYTHONPATH=. python -m bench.cirfix.adapt --check          → {"checked": 20, "problems": []}
PYTHONPATH=. python -m bench.cirfix.validate               → 19 adapted / 1 undetected（443.4 s，exit 1）
PYTHONPATH=. python -m bench.cirfix.validate --only fsm_full \
    --out out/e1/validation_fsm_full_fixed.json            → 3/3 adapted（exit 0，92 s）
PYTHONPATH=. python -m bench.cirfix.validate --only mux_4_1 \
    --out out/e1/validation_mux_repeat.json                → 3/3 adapted（exit 0）
pytest tests/unit/test_e1_metrics.py tests/unit/test_e1_datasets.py \
    tests/unit/test_e1_compare.py -q                       → 36 passed（exit 0）
```

`validate` 主流程在存在非 adapted 档位时返回 **exit 1**，这是设计行为（有题没适配成功就不算全绿），
不是脚本故障。

---

## 8. E2 补充：30% 阈值、预算/超时口径与两个特殊样本（2026-11-19）

> 除 §8.5 的 1 次 qwen 复测（`LLM_TIMEOUT_S=300`）外，本节全部是**零 live** 的离屏分析：
> 只读已落盘的 E2 结果（`out/e2/*.json`）、补丁日志（`examples/*/generated/patches/`）
> 与录制（`out/records-e2*/`）。

### 8.1 30% 阈值与“双向计费”的冲突

补丁的改动行数按 `changed = Σ(len(search) + len(replace))` 计（`app/agent/patches.py` 的 `apply_hunks`），
即**同一处修改的旧行与新行各算一次**；`edit_ratio = changed / RTL 原始行数`，阈值 `0.30`。

由此得到一个与模型无关的**下界**：真要改 `k` 行，至少得交 `2k` 行内容，于是 `ratio_min = 2k / L`。
小文件几乎必然撞线：

| RTL 行数 L | 允许的真改行数 k（`2k/L ≤ 0.30`） | 实例 |
|---|---|---|
| 15 | 2 | `flip_flop` |
| 18 | 2 | `mux_4_1` |
| 24 | 3 | `decoder_3_to_8` |
| 30 | 4 | `lshift_reg` |
| 54/55 | 8 | `first_counter_overflow` |

也就是说，在 15 行的样本上改 3 行就是 `2×3/15 = 40%`，必然被判“整模块重写”。
本轮**没有改阈值**（改阈值会破坏历史可比性），只把冲突量化归档。

### 8.2 被拒补丁到底改了多少行，是否存在更小等效补丁

审计脚本 `out/e16/t03_edit_ratio_audit.py`（零 live）：从 E2 结果取含 `EDIT_RATIO_EXCEEDED` 的轮次
→ 用 `response_sha256` 在录制里反查原始响应 → `parse_patch` 重新解析 → `difflib` 对齐每个 hunk 的
search/replace → 用**线上同一个 `apply_hunks`** 重放压缩后的候选补丁。判定分三级：

1. **数学下界**：`floor = Σ(不等区域两侧行数)`；`floor/L > 0.30` → 任何等效补丁都会被拒，记 `impossible`；
2. **重放**：下界可行时，从 0 行上下文起逐步加宽，候选块必须被 `apply_hunks(0.30)` 接受，
   且应用后的文本与原补丁（放开阈值后应用）**逐字一致**，才算“确实存在更小等效补丁”；
3. 其余记 `not_found`，并附每次尝试的拒绝码（不写“不存在”）。

| 模型 | 被拒轮次 | `edit_ratio` min/中位/max | 数学不可能 | 确实存在更小等效 | 未找到 |
|---|---|---|---|---|---|
| deepseek-v4.1-flash | 11（7 个样本） | 0.309 / 0.444 / 1.200 | 6 | 4（均 0 行上下文，改写后 0.067–0.233） | 1 |
| qwen4-max | 9（7 个样本） | 0.327 / 0.444 / 0.933 | 5 | 3（均 0 行上下文，改写后 0.133–0.167） | 1 |

逐条明细：`out/e16/t03_edit_ratio_audit.txt` / `.json`。结论：

- 多数被拒补丁**带进了大量可压缩的上下文行**（块内改动行 > 最小改动行：deepseek 10/11、qwen 8/9），
  其中 deepseek 4/11、qwen 3/9 可以写成“0 行上下文”的更小等效补丁并在 30% 内通过；
- 但一半以上是**数学上不可能**（下界已超 30%），换更聪明的写法也过不了——即 §8.1 的冲突；
- 各 1 条`not_found`（`first_counter_overflow__wadden_buggy2` dbg2、`first_counter_overflow__buggy_overflow` dbg1）：
  下界可行，但 0 上下文时锚点不唯一（`SEARCH_NOT_UNIQUE`），加 1 行上下文就超阈值。
- 口径限制：这里的“等效”指**同一意图**（应用后文本逐字相同），不评估“用另一种改法也能修好”。

### 8.3 预算与超时口径（结果与录制都带）

| 项 | 环境变量 | 默认 | 落盘位置 |
|---|---|---|---|
| 输出预算 | `LLM_MAX_TOKENS` | 32768（两模型统一） | 录制 `max_tokens`；工作流摘要 `usage.max_tokens`；结果级 `llm_max_tokens_declared/used`、逐样本 `max_tokens` |
| HTTP 读超时 | `LLM_TIMEOUT_S` | 120 秒（非法值直接 `ConfigurationError`） | 录制 `timeout_s`；`usage.timeout_s`；结果级 `llm_timeout_s_declared/used`、逐样本 `llm_timeout_s` |

- 两者只对 `live` / `record` 生效；`replay` 下取录制里记录的值，录制间不一致或缺字段则报 `None`（不猜）。
- `bench_debug.py` 的 `--timeout`（默认 1800）是**工作流子进程**超时，与 HTTP 读超时无关，不得互相顶替。
- 2026-11-19 之前的结果文件没有这些字段（旧代码），**缺失按“未知”处理**，不得假设为 16384 / 120 秒。
- `@16384` 与 `@32768` 的两轮不得混比（见 Git 历史中的 `PROGRESS.md` 预算口径说明）。
- 开跑时打印 `[budget] LLM_MAX_TOKENS=… LLM_TIMEOUT_S=…s（来源）`，可在日志里核对。

### 8.4 特殊样本一：`fsm_full__ssscrazy_buggy1`（可见过、隐藏败，但模型一次都没被调用）

| 字段 | deepseek-v4.1-flash | qwen4-max |
|---|---|---|
| E2 状态 | `PASSED`（可见测试全过） | `PASSED` |
| 可见 / 隐藏 | True / **False** | True / **False** |
| `rounds` / `llm_calls` | **0 / 0** | **0 / 0** |
| 墙钟 | 10.04 s | 8.16 s |

即：RTL 生成阶段产出的实现**恰好**满足可见测试、却不满足隐藏测试，Debug 阶段根本没启动。
把它算作“隐藏集过拟合”会把生成质量问题记到 Debug 能力头上。口径因此改为：

- 过拟合分母 = 可见通过**且** `rounds`/`llm_calls` 不同时为 0 的运行；
- 被剔除的运行单列 `visible_pass_without_llm_calls_runs/_samples`；
- `rounds=-1` 是“未知”（工作流没产出摘要），**不算**没叫模型，也不算通过。

按新口径重算 `@16384` 两轮：deepseek 过拟合分母 11（原 12）、qwen 14（原 15），
`hidden_overfit_rate` 两轮都是 `0.0`，被剔除的正是这一条。它在“生成质量 / 可见测试覆盖”层面仍是问题，
不能记到 Debug 头上。

### 8.5 特殊样本二：`decoder_3_to_8__wadden_buggy2`（qwen 首调用 120 秒读超时）

| 轮次 | 预算 / 超时 | 状态 | `rounds` | 调用 | tokens in/out（reasoning） | 墙钟 | `finish_reason` |
|---|---|---|---|---|---|---|---|
| E2（2026-11-18 16:38） | 16384 / 120 s | `UNKNOWN` | -1 | 0 | — | 236.33 s | — |
| probe32k（11-18 17:28） | 32768 / 120 s | `UNKNOWN` | -1 | 0 | — | 129.56 s | — |
| 本节复测（11-19 09:30） | 32768 / **300 s** | `FAILED` | 2 | 2 | 3461 / 16330（16041） | 360.76 s | `stop`、`stop` |

- **是否超时**：300 s 下两次调用都正常返回（`finish_reason=stop`），未触发读超时；
  120 s 下同一预算（32768）整轮只跑了 129.56 s 就以 `UNKNOWN` 收场——瓶颈是 HTTP 读超时，不是 token 预算。
- **耗时**：两次录制分别写在开跑后 ≈133 s 与 ≈337 s（`recorded_at`），总墙钟 360.76 s。
  逐调用的起止时间当前**没有落盘**，这里只给由录制时间推得的区间，不写成精确值。
- **token**：`tokens_in=3461`、`tokens_out=16330`、`reasoning_tokens=16041`（占输出 98.2%，约占预算一半）。
- **结果**：第 1 轮补丁被接受（`changed_lines=5 / 24`，`edit_ratio=0.2083`）但仿真仍失败；
  第 2 轮被 `SEARCH_NOT_FOUND` 拒绝后 `FAILED`。**没有变 PASSED**，不因抬高超时就算修好。
- **证据**：录制 `out/records-e2-timeout300/qwen4-max/*.json` 的 `timeout_s=300.0`；
  结果 `out/e2/probe_timeout300_qwen.json` 的 `llm_timeout_s_declared=300.0`、`llm_timeout_s_used=[300.0]`。
- **deepseek 未重跑**（按要求只复测 qwen 1 次）。

### 8.6 三种口径：主口径 / 并列口径 / 反事实口径（E1.6，2026-11-19）

> 本节只新增口径，**没有改动任何判据**：30% 阈值、白名单、唯一 SEARCH、≤6 块、
> 接口闸门、提示注入防护全部保持原样。主口径 `fix_rate` 一个数也没变。

| 口径 | 回答的问题 | 分子 / 分母 | 能不能当成绩引用 |
|---|---|---|---|
| **主口径** `fix_rate` | 模型在这套题上修好了多少 | 修好的 run / 全部 run | 能。唯一对外口径 |
| **并列口径** `fix_rate_excluding_threshold` | 若把“闸门没让改”的 run 出分母，还剩什么 | 修好的 run / 未被阈值拒的 run | 能，但必须同时写分母 |
| **并列口径** `opportunity_rate` | 多少样本真正拿到了修复机会 | 至少有一次补丁被接受并应用的样本 / 至少一次跑完的样本 | 能，用于解释闸门影响 |
| **并列口径** `conditional_fix_rate` | 改得动的样本里，修好了多少 | 修好的机会样本 / 机会样本 | 能，与主口径并列，不替换 |
| **反事实口径**（本节 §8.6.2） | 那条**被拒的补丁本身**若当时放行，能不能修好 | 放行后可见+隐藏均通过的被拒补丁 / 全部阈值拒单补丁 | **不能**。只用于归因，不得混入任何修复率 |

#### 8.6.1 并列口径在 E2 上的实测值（零 live，只读已落盘结果）

复现：`~/.venvs/cda/bin/python out/e17/p03_e2_metrics.py`（exit 0）。

| 指标 | deepseek-v4.1-flash | qwen4-max |
|---|---|---|
| `fix_rate`（主） | 0.6111（11/18） | 0.7778（14/18） |
| `fix_rate_excluding_threshold` | 0.7273（8/11） | 0.8182（9/11） |
| 阈值拒单 run / 样本 | 7 / 7 | 7 / 7 |
| `opportunity_rate` | 0.6471（11/17） | 0.8235（14/17） |
| `conditional_fix_rate` | **1.0（11/11）** | **1.0（14/14）** |
| `opportunity_without_patch_fixed_samples` | `[]` | `[]` |

读法：两个模型在“补丁拿到机会”的样本上都是 100% 修好；差异几乎全部来自**首轮补丁
能不能通过闸门**（deepseek 少 3 个机会样本）。这正是 Part 1B “被拒反馈”要解决的目标。
⚠ “条件修复率 1.0” 不证明模型完美：样本量 17、单次采样，且它只覆盖“已经改得动”的那部分。

#### 8.6.2 反事实口径：把阈值关掉重放被拒补丁

做法的约束（全部可核对）：

- **无 LLM 调用**：按补丁日志里的 `response_sha256` 回录制取原始响应，`parse_patch` 重解析，
  只把 `max_edit_ratio` 置 1.0；白名单 / 唯一 SEARCH / ≤6 块 / 接口闸门（单独报告）全部保留。
- **真仿真**：`resolve_sandbox(require=True)` fail-closed，校验 `effective=docker`、`image=cda-eda:6.8`，
  可见与隐藏各跑一次，结论只认 `results.xml` 计数（`tests==期望 && failures==0 && skipped==0`）。
- 补丁写到 `out/e17/cf/`，不动样本工作区。

| 模型 | 被拒补丁 | 数学 impossible | floor_ok | 放行后 fixed | visible_only | not_fixed | infra_error |
|---|---|---|---|---|---|---|---|
| deepseek-v4.1-flash | 11 | 6 | 5 | **11** | 0 | 0 | 0 |
| qwen4-max | 9 | 5 | 4 | **9** | 0 | 0 | 0 |

- **20/20 放行后都修好了**（可见 + 隐藏同时通过，`results.xml` 计数与期望一致，`skipped=0`）。
  含 11 条“数学下界已超阈值”的补丁：它们虽然按双向计费怎么看都过不了 30%，语义上却是对的。
- 逐条明细见 `out/e17/cf_report.md`；命令、退出码、对照组输出见 `out/e16_evidence.log`。
- 结论：**阈值确实把这 20 条能修好的补丁全部挡在门外**。逐样本核对（`out/e17/p06_per_sample.txt`）：
  deepseek 的 6 个未修样本 = 4 个“只有阈值拒单”（`first_counter_overflow__wadden_buggy2`、
  `flip_flop__wadden_buggy2`、`lshift_reg__buggy_num`、`mux_4_1__wadden_buggy1`）+ 1 个完全没
  可用补丁（`decoder_3_to_8__wadden_buggy1`，`accepted=0` 且无阈值拒单）+ 1 个接口改动被拒
  （`mux_4_1__kgoliya_buggy1`）；qwen 的 3 个未修样本 = 2 个阈值拒单 + 1 个接口改动被拒。
  也就是说，反事实口径支持的增量是 **deepseek +4 / qwen +2 个样本**（只作归因，不是成绩）。
- 但**不得**把它折算成新的 `fix_rate`：重放的是模型当时提交的那一条补丁，不是“阈值放宽后
  模型会写什么”，也不是“收到反馈后能写出等效小补丁”（见 §8.6.3）。

`floor_ok` 与 §8.2 的三级分类对应关系：§8.2 的“确实存在更小等效 7 条 + 未找到 2 条”
= 本节 `floor_ok` 9 条；`impossible` 11 条两边一致。本节只用**下界**判定，不重放压缩补丁，
所以不要把 `floor_ok` 读成“换个小补丁就一定能过”。

过程如实记录（两次失败都留在仓库里）：

1. 第一轮全量跑出 18/20 `not_fixed` + 2 `fixed`，排查发现是**基础设施失败被误记成模型失败**：
   沙箱挂载计划按 `example_dir` 生成，脚本却全局只建了一个 runner，后续样本写进只读挂载点
   （`Read-only file system` / `cannot create directory`）。该无效报告留存为
   `out/e17/cf_report_INVALID_infra.json/md`，修复后新增 `infra_error` 分类，此类错误不再计入
   `not_fixed`。
2. 修复后重跑得到 20/20。因为“全过”必须能被证伪，另做**对照组** `out/e17/cf_control.py`
   （见下），避免把“harness 根本没在测”读成“补丁都修好了”。

对照组（每次先删 `sim_build/docker/<tag>` 强制从零编译，结果 `out/e17/cf_control.json`）：

| 样本 | 缺陷 RTL 可见 | 缺陷 RTL 隐藏 | golden 可见 | golden 隐藏 | 4 条补丁 RTL（可见/隐藏，清缓存重跑） |
|---|---|---|---|---|---|
| `flip_flop__wadden_buggy2` | 4 tests / 4 failures | 3 / 3 | PASS | PASS | 4× (PASS / PASS) |
| `mux_4_1__wadden_buggy1` | `build_error`（Verilator `CASEINCOMPLETE` 按错误处理，`exit=2`，无 results.xml） | 3 tests / 2 failures | PASS | PASS | 4× (PASS / PASS) |

- 缺陷 RTL 无论失败用例还是构建错误，都**拿不到 PASS**；golden 与全部补丁 RTL 从零编译后全过。
  说明同一 harness、同一镜像、只换 RTL 文件时，判别力成立。
- `mux` 缺陷 RTL **从零编译**会被 Verilator 警告当错拦下，它此前能跑出 `4 tests / 2 failures`
  依赖的是陈旧构建目录；这正好说明“清缓存再跑”是必要步骤，否则对照组自己会说谎。
  这条不影响反事实结论：4 条 `mux` 补丁 RTL 都是**全新 tag → 从零编译**后通过的。

#### 8.6.3 局限与混用禁忌

1. 反事实重放的是**模型当时提交的那条补丁**，不代表“阈值放宽后模型会写什么”，也不代表
   收到反馈后能写出等效小补丁；不得把它折算成新的 `fix_rate`。
2. `conditional_fix_rate` 的分母是“拿到机会的样本”，样本量小（11 / 14）；单次采样，无重复，
   不构成统计显著性。
3. 三个口径的分母互不相同（runs / 未被拒 runs / 样本），**不得互相加减**。
4. 反事实仿真跑在 `cda-eda:6.8`，与 E2 主结果同一镜像；结论仍以 `results.xml` 为准，
   不用退出码。

复现命令：

```bash
# 冒烟 1 条（fail-closed，docker 缺失会直接失败）
bash out/e17/run_cf.sh smoke
# 全量 20 条 → out/e17/cf_report.json / cf_report.md
bash out/e17/run_cf.sh
```

