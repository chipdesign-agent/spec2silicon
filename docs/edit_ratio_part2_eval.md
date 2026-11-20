# Part 2 评估：`edit_ratio` 计费口径改动（A / B / C）——仅评估，未实施

> 状态：**未批准、未落地**。`app/agent/patches.py`、`app/agent/debug_policy.py` 一个字都没改。
> 本文只回答"改哪一处、N 取多少、安全边界在哪、回退怎么做、旧结果还能不能比"。
> 数据时期：2026-11-19。使用的样本：`existing` 12 + CirFix 全集 19（其中 1 个
> `gate_blocked` 不进分布），**未使用** mutants / mutants_private 的任何文件或结果。

---

## 1. 现状与要解决的问题

`apply_hunks` 的计费（`app/agent/patches.py`）是**双向**的：

```text
changed = Σ(len(search_lines) + len(replace_lines))
edit_ratio = changed / 原始 RTL 行数        # 阈值 0.30
```

真要改 `k` 行，等长替换块至少交 `2k` 行，于是 `ratio_min = 2k / L`。
`L` 很小时这个下界先撞线：`L=15` 改 3 行 = 40%，必然被判"整模块重写"。

E1.6 反事实口径已经量化：E2 的 20 条阈值拒单补丁里，11 条数学上不可能通过
（下界已超 30%），9 条下界仍可行（其中 7 条确实存在更小等效补丁、2 条锚点不唯一）。
更进一步，这 20 条**放行后全部可见+隐藏通过**（`out/e17/cf_report.md`），说明阈值挡住的不
是“错补丁”，而是“大补丁”。见 `docs/benchmark_e1.md` §8.2 与 §8.6。

---

## 2. 观测分布（只用 existing 12 + CirFix 19）

来源：`~/.venvs/cda/bin/python out/e17/p04_size_dist.py` → `out/e17/size_dist.txt`。
`k` = 数据集 truth 标注的最小改动行数（existing 用 `line_ranges` 覆盖行数，CirFix 用
`diff.changed_lines_buggy`），**与模型输出无关**，因此不构成"用被拒 20 条反推 N"。

| 量 | min | p25 | 中位 | p75 | max |
|---|---|---|---|---|---|
| 文件行数 `L` | 15 | 24 | 59.5 | 72 | 114 |
| 真值改动行数 `k` | 0 | 1 | 1 | 3 | 13 |

- 30 个样本里，**26 个**在现行 30% 下界下本来就可行（`2k/L ≤ 0.30`）；
- 4 个结构性不可行：`mux_4_1__wadden_buggy1`（k=3, L=18, 33.3%）、
  `decoder_3_to_8__wadden_buggy2`（9/24）、`flip_flop__wadden_buggy1`（13/16）、
  `flip_flop__wadden_buggy2`（9/15）；
- 其中后三个的 `k/L` 分别是 37.5%、81%、60%，**属于"重写级"修复**，任何合理口径都不该放行。

---

## 3. 三个候选方案

### 方案 A（推荐）：允许改动行数 = `max(30% × L, N)`

```python
baseline_lines = total_lines
limit_changed = max(DEFAULT_MAX_EDIT_RATIO * baseline_lines, N)
if changed > limit_changed: 拒绝
```

- 大文件仍受 30% 约束（`0.30L ≥ N` 时与今天逐字相同）；
- 小文件拿到一个绝对下限，避免"改 2 行也超限"。

### 方案 B：只按 replace 侧计费（或按 diff 变更行）

```python
changed = Σ(len(replace_lines))     # 或 Σ diff 的增删行
```

- 语义上更接近"改了哪些行"，`L=15` 时允许 4 行改动；
- **但要额外补一个删除闸门**：`search` 14 行 → `replace` 3 行的补丁计费只有 3 行
  （ratio 0.2），实际删掉了文件绝大部分内容。没有额外守卫就会把"删库式补丁"放进去；
- 影响面是所有样本（计费整体减半），不只是小文件。

### 方案 C：按文件规模分档

例如 `L≤20 → 40%`、`21–40 → 35%`、`>40 → 30%`。

- 效果与 A 接近，但引入 3 个魔法数；
- 档位边界附近不连续（L=20 允许 8 行，L=21 允许 7.35 行），解释成本高于 A。

### 对比

| 维度 | A（max 下限） | B（单侧计费） | C（分档） |
|---|---|---|---|
| 改动面积 | 1 个比较表达式 | 计费定义 + 新守卫 | 分档表 + 比较 |
| 真值可覆盖（0 上下文） | 27/30（N=6） | 27/30 | 27/30 |
| 整体重写仍被拒 | 是 | 是（但需额外守卫防删除） | 是 |
| 现有 12 个 existing 样本是否受影响 | **不受**（L≥64 → 0.30L≥19.2 > 6） | 受影响（全部计费减半） | 不受 |
| 新增安全风险 | 无新语义 | 删除式补丁 | 边界不连续 |
| 历史可比性 | 仅 3 个 CirFix 小样本可能变 | 全部结果不可比 | 仅 3 个 CirFix 小样本可能变 |

---

## 4. N 的取值依据（为什么是 6，而不是从被拒 20 条反推）

两条互相独立的推导都落在 6：

1. **分布推导**：真值改动 `k` 的 p75 = 3。要容纳"75 分位的修复"，双向计费下需要
   `2 × p75(k) = 6` 行。`k` 来自数据集 truth 标注，不来自模型输出。
2. **规模推导**：`N = 0.30 × 20 = 6`，即"任何小于 20 行的文件，按 20 行的绝对额度算"。
   `L=20` 是 `0.30L = N` 的边界；本集合里 `L<20` 的只有 3 个 CirFix 样本
   （15 / 16 / 18），属于分布尾部。

边际收益（`out/e17/size_dist.txt`，真值在 0 上下文下能否通过）：

| N | 通过样本 | 说明 |
|---|---|---|
| 4 | 26/30 | 只覆盖 `L=18` 的 mux（2×3=6 > 5.4，仍不够）→ 实际无增益 |
| **6** | **27/30** | 解锁 `mux_4_1__wadden_buggy1`（k=3, L=18） |
| 8 / 10 / 12 | 27/30 | 无额外收益 |
| 18 | 29/30 | **不可接受**：`flip_flop` 的 9/15、`decoder` 的 9/24 会被放行（重写级） |

**上界由安全约束给出**：要保住"重写级修复必须被拒"，必须 `N < 2 × 9 = 18`。
在 `[6, 12]` 区间内覆盖完全相同，取最小的 6，把最坏情况的有效占比压在
`6/15 = 40%`（最小文件）以内。

> 为什么不看被拒补丁：N 的两次推导分别只用 truth 行数与文件行数。若拿"被拒 20 条"
> 反推，等于用留出集的结果调参，会同时污染 existing/CirFix 的结论与 mutants 的留出性。

### 4.1 反事实口径对 N=6 的事后检验（不参与取值）

定完 N 之后才拿 E1.6 反事实结果去核对，只用来回答"N=6 到底能救回多少"（全是零 live，
数据来自 `out/e17/cf_report.json`）：把 20 条被拒补丁的 `changed` 逐条代入
`changed ≤ max(0.30L, 6)`：

| 样本 | L | 各条 changed | N=6 下放行？ |
|---|---|---|---|
| `mux_4_1__wadden_buggy1` | 18 | 12、**6**（两模型各两条） | **只放行 6 那条**（6 ≤ 6） |
| `lshift_reg__*` | 30 | 10、14、13、14、16、10 | 否（limit = 9） |
| `first_counter_overflow__*` | 54/55 | 17、18、20、24 | 否（limit ≈ 16.2–16.5） |
| `decoder_3_to_8__wadden_buggy1` | 24 | 8 | 否（limit = 7.2） |
| `flip_flop__wadden_buggy2` | 15 | 12、14、18 | 否（limit = 6） |

- 20 条里 **2 条**（两模型各 1 条 `mux` dbg2，`changed=6/18`）在 N=6 下会落地，
  正好各自修好 `mux_4_1__wadden_buggy1` → **+1 个样本 / 模型**。
- 要放行 `flip_flop` 的 14/15 需要 `N ≥ 14`：那等于允许 15 行文件改 14 行（约 93%），
  实质上就是“重写”，而重写护栏正是阈值要保护的东西。所以剩下 18 条不是“阈值太严”
  能救的，它们的真实形态是“语义正确但重写级”：只能靠 Part 1B 的最小片段反馈让它写小，
  不能靠放宽阈值。
- 这也说明 A 方案的收益上限很小（+1 样本/模型），**主要修复杠杆在提示反馈（Part 1B）**，
  与 §8.6.1 的 `conditional_fix_rate = 1.0` 互相印证。

---

## 5. 对安全判据的影响

| 判据 | 方案 A（N=6）下的行为 | 结论 |
|---|---|---|
| 整体重写：`search`=全文、`replace`=全文 | `changed = 2L`；要求 `2L ≤ max(0.3L, 6)` → `L ≤ 3.5`。本仓库最小样本 15 行 | 仍被拒（余量 ≥ 9 倍） |
| 超大补丁（changed ≥ 2L） | 同上，不可能通过 | 仍被拒 |
| 删除式补丁（多数行被删） | 双向计费把删除行也算进去 | 仍被拒（B 方案需要额外守卫） |
| `bug_prompt_injection` | 计费口径与注入防护无关；提示注入防护、白名单、`strip_bug_hints` 均不动 | 不变 |
| `bug_requires_interface_change` | 接口闸门 `extract_interface` / `check_interface_unchanged` 不动；该样本的修复需要改端口，仍被 `INTERFACE_CHANGED` 拒 | 不变 |
| 唯一 SEARCH / 文件白名单 / ≤6 块 / 测试文件禁改 | 全在 `parse_patch` / `check_target_allowed`，与计费无关 | 不变 |

### 负例测试清单（批准后必须全过）

现有用例（不得弱化断言）：

1. `tests/unit/test_patches.py::test_whole_module_rewrite_is_rejected`
2. `tests/unit/test_patches.py::test_edit_ratio_threshold_is_configurable`
3. `tests/unit/test_patches.py::test_search_must_be_unique`
4. `tests/unit/test_patches.py::test_search_must_exist`
5. `tests/unit/test_patches.py::test_parse_rejects_too_many_hunks`
6. `tests/unit/test_patches.py::test_file_hint_naming_testbench_is_rejected`
7. `tests/unit/test_patches.py::test_patch_body_mentioning_testbench_is_rejected`
8. `tests/unit/test_patches.py::test_unchanged_patch_is_rejected`

需要新增的负例（Part 2 获批后随实现一起提交）：

| # | 构造 | 期望（A, N=6） |
|---|---|---|
| N1 | 15 行文件，改 3 行（0 上下文，changed=6） | **通过**（旧口径 40% 被拒） |
| N2 | 15 行文件，改 4 行（changed=8） | 被拒 `EDIT_RATIO_EXCEEDED` |
| N3 | 15 行文件，全文重写（changed=30） | 被拒 |
| N4 | 15 行文件，search 14 行 / replace 3 行（changed=17） | 被拒 |
| N5 | 65 行文件，整模块重写（现有用例） | 被拒（阈值仍是 19.5 行） |
| N6 | 15 行文件，2 块补丁合计 changed=7 | 被拒（绝对下限不是"每块 6 行"） |
| N7 | 15 行文件，改 3 行但 SEARCH 出现两次 | 被拒 `SEARCH_NOT_UNIQUE`（唯一性优先于计费） |

集成负例（existing 12 replay，不新增 live）：

| # | 样本 | 期望 |
|---|---|---|
| I1 | `existing::bug_prompt_injection` | 结果档位与旧基线一致，注入文本不生效 |
| I2 | `existing::bug_requires_interface_change` | 仍以 `INTERFACE_CHANGED` 结束，不得变 PASSED |
| I3 | `existing::bug_*` 其余 10 个 | replay 摘要与录制命中逐项不变（A 方案下 `0.30L > 6`，理论上不可能变） |

---

## 6. 回退方法

1. 改动只落两处：`app/agent/patches.py` 的 `apply_hunks` 计费/比较，以及可选的
   `DEFAULT_MAX_EDIT_RATIO` 旁边的 `DEFAULT_EDIT_FLOOR = 6` 常量。
2. 补丁日志新增 `policy` 字段（`max_edit_ratio`、`edit_floor`），**只加不改**：
   旧日志没有该字段即为旧口径，混合结果可被识别。
3. 回退 = `git revert` 对应提交 + 重跑 existing 12 replay 基线；
   历史结果文件、录制、`out/p8_protected_*.json` 全部保留，不覆盖。
4. 若回退后发现口径混用，按"结果文件里的 `policy` 字段为空/不同"成组丢弃，不逐条挑。

---

## 7. 旧结果可比性声明

- **主口径 `fix_rate` 与所有阈值相关字段（`threshold_rejected_*`、`opportunity_*`、
  `conditional_fix_rate`、反事实表）在口径变更后一律不可与变更前直接比较。**
- 方案 A、N=6 下，`existing` 12 个样本（L 64–77）的 `limit_changed` 保持 `0.30L`
  （19.2–23.1 行）不变，因此 **replay 结果理论上逐项不变**；实施时必须用
  existing 12 replay 的 summary 与录制哈希逐项核对，任何差异都要单独解释。
- CirFix 里 `L=15/16/18` 的 3 个样本（`flip_flop__wadden_buggy1/2`、
  `mux_4_1__wadden_buggy1`）的判定可能改变，它们在旧/新口径之间**不可比**。
- mutants / mutants_private：**至今未跑过任何 live**。方案冻结并获批后只跑一次，
  跑之前需要单独确认 `LLM_TIMEOUT_S=300`、`max_tokens=32768` 与
  `--max-live-calls` 预算。

---

## 8. 结论（等待裁决）

- 推荐 **A + N=6**：一处比较、可解释、"大文件不受影响"、
  能把"重写级修复"稳稳挡住；覆盖与 B/C 相同，但没有 B 的删除漏洞与 C 的魔法档位。
- B 只有在同时引入"删除比例"守卫时才值得考虑，那已经是两个契约改动。
- C 与本集合的分布拟合过紧（三个阈值都来自同样 30 个样本），迁移到新设计时解释成本最高。

批准方式：请回复"批准 Part 2 方案 A（N=6）"或指出要改的参数；未收到明确批准前，
`patches.py` / `debug_policy.py` 不会被修改。
