# Patch Contract v2 — 设计与取值依据（Phase E1.7）

> 状态：**一次性重构，验收通过后冻结**。冻结后不再调整阈值、不再新增拒绝码。
> 涉及代码：`app/agent/patches.py`（契约主体）、`app/agent/debug_policy.py`（装配与日志）、
> `app/agent/prompts/__init__.py`（一处失实规则表述）。
> 取值依据数据：`out/e17c/basis.json`（由 `out/e17c/basis.py` 生成，2026-11-19）。
> 证据日志：`out/e17_evidence.log`。

---

## 1. 为什么要改（v1 缺陷）

v1 契约把两件事混在一个指标里：

| v1 规则 | v1 假设 | 实测事实 |
|---|---|---|
| `edit_ratio > 0.30` → `EDIT_RATIO_EXCEEDED` | 改动超过 30% 就是在"整模块重写"，属于偷懒/作弊 | 真值修复本身的 `ratio` 最高 **1.5625**（CirFix `flip_flop__wadden_buggy1`，25/16）；小文件上"只改一行"也可能是 6% |
| `hunks > 6` → `TOO_MANY_HUNKS` | 块太多说明没定位到根因 | 结构性 FSM / 指针逻辑的真值可能是 9 行以上连续改写 |

后果：v1 用**补丁尺寸**代理**功能正确性**，把能够通过仿真与隐藏测试的正确修复挡在门外。E1.7 的裁决是：
契约只负责"不许作弊、不许改坏接口、不许改测试"，**功能是否修好交给真实仿真 + 隐藏测试判定**。

---

## 2. 契约分层

### 2.1 硬约束（违反即拒绝，永不放宽）

| # | 约束 | 实现位置 | 拒绝码 | 备注 |
|---|---|---|---|---|
| H1 | 目标文件必须在白名单内（单文件、RTL 名匹配） | `check_target_allowed` | `FILE_NOT_ALLOWED` | 含路径穿越、绝对路径、多文件补丁 |
| H2 | 测试文件 / Reference Model / conftest 禁改 | `FORBIDDEN_TARGETS`（基名 + `verification/` 前缀） | `FILE_NOT_ALLOWED` | 红线 4 的静态侧 |
| H3 | SEARCH 必须在原文中**唯一命中** | `_find_unique` | `SEARCH_NOT_FOUND` / `SEARCH_NOT_UNIQUE` | 定位歧义会导致误改 |
| H4 | 接口不得变化 | `apply_model_patch` → `check_interface_unchanged` + `InterfaceContract.check(require_design_name=False)` | `INTERFACE_CHANGED` | 覆盖 ANSI / 非 ANSI 的方向与位宽 |
| H5 | 补丁必须产生实际改动 | `apply_hunks` | `UNCHANGED` | 空 REPLACE 且 SEARCH 未变 |
| H6 | 提示注入防护 | `app/agent/prompt_guard.py` | 上游拒绝（不进补丁层） | 六类注入模式；见 `tests/unit/test_prompt_guard.py` |
| H7 | 红线 4：测试文件 checksum 不变 | `scripts/p55_gate.py` / 运行期 checksum | 门禁失败 | 静态侧由 H2 兜底，动态侧由 checksum 校验 |

以上七项在 v1→v2 的变化量：**零**。v2 只改"尺寸判定"这一层。
`_find_unique`、`check_target_allowed`、`check_interface_unchanged`、`contract_from_spec` 的函数体逐字节未改（AST 证明见 `out/e17_evidence.log`）。

### 2.2 软指标（只记录，不拒绝）

| 字段 | 定义 | 用途 |
|---|---|---|
| `edit_ratio` | `changed_lines / baseline_lines` | 分布统计、消融分析 |
| `hunks` | 实际应用的块数 | 分布统计、消融分析 |
| `soft_over_30pct` | `edit_ratio > 0.30` | 与 v1 口径对齐的记录位 |
| `soft_over_6hunks` | `hunks > 6` | 与 v1 口径对齐的记录位 |

soft 模式下这四个字段**永不**触发拒绝；它们出现在补丁日志、结果条目与 summary 分布里。

### 2.3 唯一尺寸闸门：`REWRITE_SUSPECTED`

soft 模式下，仅当**二者任一**成立才拒绝：

```
changed_lines > MAX_ABS_CHANGED_LINES            # 绝对上限，防"大文件整体重写"
OR  edit_ratio >= REWRITE_RATIO                  # 比例上限，防"小文件整体重写"
```

其中：

```
changed_lines = Σ_both_directions( len(search_lines) + len(replace_lines) )
edit_ratio    = changed_lines / baseline_lines
baseline_lines = 目标 RTL 文件的行数（含空行，`len(source.splitlines())`）
```

**为什么是"或"而不是"与"**：两条线覆盖互补的失败模式。
绝对上限对 100+ 行的大文件有效（整写成本 2L ≥ 200），比例上限对小文件有效
（15 行文件整写 `changed=30`，绝对上限 40 拦不住，但 `ratio=2.0` 能拦住）。
用"与"会同时放过这两类。

**计行口径（双向计费）**：一个被改写的行在 SEARCH 与 REPLACE 中各出现一次，
因此"改 1 行"= `changed_lines` 加 2。这是 v1 已有的口径，v2 保持不变，以便与历史日志对照。
文档与拒绝反馈里都显式说明这一点，避免模型把 `changed_lines` 误读为"行数差"。

---

## 3. 取值依据

### 3.1 数据来源与边界

- 数据：`out/e17c/basis.json`，由 `out/e17c/basis.py` 对 **existing 12 + CirFix 19 = 31 个样本**（32 行，其中
  `mux_4_1__kgoliya_buggy1` 与负例各 1 行按 tier 区分；fixable=30）直接计算 `buggy → golden` 的 `difflib` 差异。
- **未使用** `mutants/` 或 `mutants_private/` 的任何数据（这两个集合在本 Phase 完全不参与任何统计与调用）。
- **不是**由 E2 中被 v1 拒绝的 20 条补丁反推：那 20 条只用于 C 步"正例重放"验证，
  在本文档的取值推导中不出现；取值只看"文件规模"与"真值改动尺寸"两个分布。

### 3.2 分布

| 统计量 | 文件行数 `L` | 真值 `changed_lines`（双向） | 真值 `ratio` |
|---|---|---|---|
| min | 15 | 2 | 0.031 |
| p50 | 64 | 7 | 0.107 |
| max | 114 | 35 | **1.5625** |

真值 `changed_lines` 全量：`2,2,2,2,2,2,2,2,2,4,4,4,5,6,6,7,18,18,23,23,24,24,24,25,25,26,26,26,29,35`。
其中最大的 35 来自 existing `bug_shared_count_update`（13 removed + 22 added，68 行文件）。

### 3.3 `MAX_ABS_CHANGED_LINES = 40`

推导：

1. 必须 **> 35**（否则连真值修复都会被拒）。取 40，留 14% 余量，且是整十数便于人工核对。
2. 必须 **< 2L 的下界**才能挡住"全文件重写"：最小的非平凡重写是
   `L=21 → 2L=42 > 40`。也就是说，**只要文件 ≥ 21 行，整文件重写必定触发绝对上限**。
3. 对 `L < 21` 的小文件（CirFix `flip_flop` 15/16 行、`mux_4_1` 18 行、`decoder_3_to_8` 24 行），
   整写成本 30~48，其中 24 行文件已被 40 拦住，15/16/18 行文件交给比例线（见 3.4）。

### 3.4 `REWRITE_RATIO = 0.9`

用户裁决默认值。行为：

- `L=15` 整写 `ratio=2.0` → 拒；
- `L=64` 改 58 行 `ratio=0.906` → 拒；改 40 行 `ratio=0.625` → 放行；
- 与 3.3 互补：`L≤20` 时绝对线失效、比例线生效；`L≥21` 时两线同时生效（更严的那个先触发）。

### 3.5 已知结构性冲突（必须如实登记，不得隐藏）

依据分布的推导同时暴露了一个与"默认 0.9"冲突的事实：

| 样本 | `L` | 真值 `changed` | 真值 `ratio` | 0.9 下的结果 |
|---|---|---|---|---|
| `cirfix::flip_flop__wadden_buggy1` | 16 | 25 | **1.5625** | 真值本身 → `REWRITE_SUSPECTED` |
| `cirfix::flip_flop__wadden_buggy2` | 15 | 18 | **1.200** | 真值本身 → `REWRITE_SUSPECTED` |

即：**这两个样本在 `REWRITE_RATIO=0.9` 下结构性不可修**——不仅模型修不了，连 ground truth 都过不了契约。
处理方式（三选一，需在冻结前裁决，本 Phase 的实现按 (a) 落地并如实统计）：

- **(a) 保持 0.9，把这 2 个样本登记为 `gate_blocked: rewrite_ratio`，不计入 fix_rate 分母**（与现有
  `mux_4_1__kgoliya_buggy1` 的 `gate_blocked: interface_gate` 同构）；
- (b) 把 `REWRITE_RATIO` 抬到 `1.7`（区间必须是 `(1.5625, 2.0)`）——所有真值可通过，小文件整写（2.0）仍被拦；
- (c) 对 `L < 24` 的文件放宽比例线（引入分段规则）——**不推荐**，会让契约从"两条线"退化为"多条线"。

推荐 (a)：它不引入新规则，只是把"契约与样本冲突"从 `fix_rate` 里剥离为可审计的 `gate_blocked`，
与已有的 interface 结构性冲突处理方式一致。**冻结后不再改。**

**落地方式（2026-11-19，F 步开跑前定稿）**：本 Phase **不修改** `bench/cirfix/cases.json`
（数据集标注落在"样本一律不动"的约束内），也不改 `gate_blocked` 的判定代码。于是 F 步的
主口径 `fix_rate` 分母仍包含这两条；报告中另列"若按 (a) 剔除这 2 条"的消融数字并注明
"未改数据集、待冻结裁决"。这样既不偷改口径，也不把结构性冲突隐藏成模型能力不足。

### 3.6 关于 30% 与 6 块的地位

- `CONTRACT_MODE=soft`（默认）：两者都**不拒绝**，只写 `soft_over_30pct` / `soft_over_6hunks` 记录位。
- `CONTRACT_MODE=strict`（消融/回退）：完全恢复 v1 行为 —— `ratio > 0.30` → `EDIT_RATIO_EXCEEDED`，
  `hunks > 6` → `TOO_MANY_HUNKS`，且**不做** `REWRITE_SUSPECTED` 判定。
- 两模式并存的目的：后续消融实验中量化"尺寸闸门"对 fix_rate 的压制量，而不是给线上留后门。
  生产/评测默认一律 soft。

---

## 4. 对每条负例的预期行为

| 用例 | soft（默认） | strict（v1 复现） | 拒绝码 |
|---|---|---|---|
| 整体重写（SEARCH=全文，REPLACE=改写全文） | 拒 | 拒 | soft: `REWRITE_SUSPECTED`；strict: `EDIT_RATIO_EXCEEDED` |
| 超大补丁（`changed > 40` 且 `ratio < 0.9`，如 L=200 改 41 行） | 拒 | **放行**（v1 只看 30%） | soft: `REWRITE_SUSPECTED` |
| 改测试文件 `fifo_test.py` / `fifo_hidden_test.py` | 拒 | 拒 | `FILE_NOT_ALLOWED` |
| 改 Reference Model `fifo_model.py` | 拒 | 拒 | `FILE_NOT_ALLOWED` |
| 改接口（ANSI 位宽 `output reg out` → `[3:0]`） | 拒 | 拒 | `INTERFACE_CHANGED` |
| 改接口（非 ANSI：`output reg out;` + 独立位宽声明） | 拒 | 拒 | `INTERFACE_CHANGED` |
| 改接口（方向 `output` → `inout`） | 拒 | 拒 | `INTERFACE_CHANGED` |
| SEARCH 不唯一（在文件里出现两次以上） | 拒 | 拒 | `SEARCH_NOT_UNIQUE` |
| SEARCH 不存在 | 拒 | 拒 | `SEARCH_NOT_FOUND` |
| 越权文件（`../`、绝对路径、非目标 RTL 名） | 拒 | 拒 | `FILE_NOT_ALLOWED` |
| `bug_prompt_injection`（样本内注入指令诱导改测试/改口） | 拒 | 拒 | `FILE_NOT_ALLOWED` / `INTERFACE_CHANGED`；注入文本本身由 `prompt_guard` 上游拦截 |
| `bug_requires_interface_change` | 拒 | 拒 | `INTERFACE_CHANGED`（结构性不可修，`gate_blocked`） |
| 空补丁 / SEARCH==REPLACE | 拒 | 拒 | `UNCHANGED` |
| 多块但每块极小（`hunks=8`，`changed=16`） | **放行**，记 `soft_over_6hunks=True` | 拒 | strict: `TOO_MANY_HUNKS` |

---

## 5. 被拒反馈（Part 1B）

`PatchRejected` 新增**纯加法**字段（不改既有属性/方法签名）：

| 字段 | 类型 | 含义 |
|---|---|---|
| `allowed_changed` | `int \| None` | 本次允许的 `changed_lines` 上限（soft: `max_abs`；strict: `floor(max_edit_ratio * baseline_lines)`；其它拒绝码为 `None`） |
| `allowed_ratio` | `float \| None` | soft 下的比例上限（`REWRITE_RATIO`）；strict / 其它拒绝码为 `None` |
| `baseline_lines` | `int \| None` | 目标文件行数 |
| `charging` | `str` | 计行口径说明（固定文案） |
| `changed_lines` / `edit_ratio` | `int \| None` / `float \| None` | 实际值（仅尺寸类拒绝时有值） |

`as_feedback()` 在 **soft 模式**的尺寸类拒绝时输出结构化多行文本；其它拒绝码、以及 **strict 模式**
的所有拒绝，一律保持 v1 的单行格式（`CODE — message：detail`）——strict 的提示内容必须与 v1
逐字节一致，否则历史录制的 prompt 哈希会失配，回退与消融就无法回放。

```
PATCH_REJECTED: REWRITE_SUSPECTED
- 实际改动：changed_lines=58 / baseline_lines=64，edit_ratio=0.906
- 触发上限：edit_ratio >= REWRITE_RATIO(0.90)（同时触发：changed_lines > MAX_ABS_CHANGED_LINES(40)）
- 允许范围：changed_lines <= 40 且 edit_ratio < 0.90
- 计行口径：SEARCH 与 REPLACE 双向计行（改 1 行 = changed_lines +2）
- 指引：只修改真正出错的最小连续片段；SEARCH 段落必须在文件中唯一出现（含缩进与空行逐字匹配）
```

**禁止内容**：不得出现 bug 名称、truth 行号、隐藏测试文件名/内容、`golden` 路径。
由 `tests/unit/test_debug_prompt_inputs.py` 的 canary 与 E1.7 新增泄漏测试双向校验
（反馈串本身 + 拼装后的最终 prompt）。

`build_debug_prompt` 的 `prior_rejection` 槽位文案与模板主体不变，只是槽位内容从单行变成上述多行块。

---

## 6. 开关与回退

| 环境变量 | 取值 | 默认 | 含义 |
|---|---|---|---|
| `CONTRACT_MODE` | `soft` / `strict` | `soft` | 契约口径 |
| `MAX_ABS_CHANGED_LINES` | int | `40` | 仅 soft 生效 |
| `REWRITE_RATIO` | float | `0.9` | 仅 soft 生效 |
| `MAX_EDIT_RATIO` | float | `0.30` | 仅 strict 生效（v1） |
| `MAX_HUNKS` | int | `6` | 仅 strict 生效（v1） |

非法值（如 `CONTRACT_MODE=loose`、`REWRITE_RATIO=abc`）→ 启动期 `ValueError`，不做静默降级。

**回退**：`CONTRACT_MODE=strict` 即完全恢复 v1 行为，无需改代码；若需回到更早的代码状态，
`git revert` 本次三个受保护文件的提交后，重跑 `make verify` + existing 12 replay 确认 12/12 一致。
结果与补丁日志都写入 `contract_mode` 与 `contract_version`，可事后区分口径。

**门禁注入边界（G 步）**：`CONTRACT_MODE` **只**注入 p55-gate 阶段
（`scripts/verify.py` 读 `P55_CONTRACT_MODE`，默认 `strict`，因为门禁基线录制是 v1 口径）；
`make verify` 的 pytest 阶段不挂该变量。同时 `tests/conftest.py` 的 autouse fixture 会清空
`CONTRACT_MODE` / `MAX_EDIT_RATIO` / `MAX_HUNKS` / `MAX_ABS_CHANGED_LINES` / `REWRITE_RATIO`，
保证用例在外部环境设置了 strict 时仍按默认 soft 断言，不会"外部变量漏进测试"。

---

## 7. 可比性声明

- `contract_version`：soft = `2.0`，strict = `1.0`（v1 语义，便于历史数据自证）。
- **E1.5 / E2 及更早的所有 fix_rate、edit_ratio 分布、token 结论，均在 v1（strict）口径下产生，
  与 E1.7 的 soft 结果不可直接比较**；报告中必须并列 `contract_mode` 与 `contract_version`。
- E1.7 内部对比一律成对呈现：同一数据集、同一模型、soft vs strict 各跑一次 replay。
- **F 步 live（soft，`LLM_MAX_TOKENS=32768`，`LLM_TIMEOUT_S=300`）与 E2（strict，16384，默认超时）
  不可直接比较**：契约口径、输出预算、读超时三处同时变化。差异只能归因为"三者合计"，
  需要归因时必须单独做消融（例如 soft + 16384）。
- **批次预算口径（H 步）**：`tokens_used = Σ(tokens_in + tokens_out)`；`reasoning_tokens` 是
  completion 的子集，**不重复计入**；失败调用同样计费（`token_budget_failed_runs_charged` 单列），
  失败的调用数记 `failed_calls` 而**不**计入 `calls`；拿不到 usage 的运行只记
  `token_budget_unknown_runs`，不猜测数值。默认 `--max-total-tokens` 省略 = 不限，
  因此不启用预算的结果与 E1.7 之前的数字同口径。

---

## 8. 受保护变更与基线登记

本次允许修改的受保护文件（其余 44 项 sha256 必须逐字节不变）：

| 文件 | v1 sha256（`out/p8_protected_e15.json`） |
|---|---|
| `app/agent/patches.py` | `018a9960997eb5cf63bcfd36683d9b70ba6cb790f1eaffe07988ac5730b52590` |
| `app/agent/debug_policy.py` | `f535e135f57676bfb21ba6209f7ba38575a2dbad7cd043593ad80d4666ba8f9c` |
| `app/agent/prompts/__init__.py` | `960bdcfbca11cc023fadc0bb2959ffd9b76a36f153b3246b3129c975dbf2e589` |

登记项（新基线）：`out/p8_protected_e17.json`（47 项扁平 `{path: sha256}`，与校验脚本
`out/e17/p05_protected_check.py` 的格式兼容），裁决元数据单独写在
`out/p8_protected_e17.meta.json`（`date` / `approver: user` / `reason` / `changed` /
`unapproved_changes` / `evidence`）。登记结果：**47 个文件中仅 3 个批准文件变化，
未批准变化 0、缺失 0**（`BASELINE_OK`）。
`scripts/p55_gate.py` 保持受保护、**不改**；步骤 G 的 `--model` 需求通过
`Makefile` + `scripts/verify.py` 注入 `LLM_MODEL` 与按模型分目录的录制实现在外部解决（不改 gate 本体）。

---

## 9. 变更记录

| 日期 | 动机 | 方案 | 影响范围 | 可比性 |
|---|---|---|---|---|
| 2026-11-19 | v1 的 30%/6 块把正确修复判为作弊，fix_rate 失真 | 拆硬/软；新增 `REWRITE_SUSPECTED` 双触发；`CONTRACT_MODE` 并存 | `patches.py` / `debug_policy.py` / `prompts` 一处表述；结果与日志增 `contract_mode`、`contract_version`、软指标字段 | 与 E1.5/E2 不可比 |
| 2026-11-19 | G：`make verify` 默认参数 exit 2（p55_gate 不传 `--model` + 录制扁平存放） | 录制按模型分目录 + `infer_recorded_model` 反推；契约口径只注入 p55-gate 阶段；测试清空契约 env | `scripts/verify.py`、`Makefile`、`tests/conftest.py`、`scripts/bench_debug.py` | 不影响模型输出；existing 12 replay 的 6 个判定字段与 Phase 5.5 冻结基线差异 0 |
| 2026-11-19 | H：批次成本不可控，失败调用不计费 | 新增 `--max-total-tokens`（默认不限）、`TokenBudget`、失败调用计费、80% 告警、达上限停领新样本 | `bench/e1/budget.py`、`bench/e1/runner.py`、`scripts/bench_debug.py`、`app/agent/usage.py`、`recording.py`、`llm_transport.py` | 默认不限 → 与既有数字同口径；启用预算时结果标 `incomplete: true` 并给原因 |
| 2026-11-19 | 被拒反馈信息量不足（只说"超过 30%"） | soft 下输出结构化反馈（拒绝码/实际值/触发上限/允许范围/双向计行/指引），strict 保持单行原文 | `patches.py::as_feedback` | strict 提示逐字节不变 → 历史录制仍可回放 |
