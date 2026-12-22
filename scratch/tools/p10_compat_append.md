### 9.5b Phase 10 实跑补充：yosys-slang 0.68 的 SVA 可用子集与 `multiclock` 建模边界（2026-12-13）

§9.5 锁定的组合（Yosys 0.68+post 内置 `read_slang` + SBY v0.70 + Z3 5.5.0，`cda-eda:formal`）
本轮在 `apb`/`axi_lite`/`async_fifo`/`uart`/`spi` 上实跑 bmc 全部通过，未换版本、未换镜像。
新增两条**只能从真实报错得到**的约束，供后续设计复用 SVA 时直接对照：

**（1）yosys-slang 0.68 的 SVA 可用子集**（镜像内原样报错，非推断）：

| 不被支持的写法 | 真实报错（摘录） | 等价可跑写法 |
|---|---|---|
| 混合敏感表 `always @(posedge CLK or negedge RSTn)` 内调用 `$past` | `system function '$past' can only be called within a clocked procedural block with explicit timing` | 单一 `always @(posedge CLK)` + 块内 `$past(rst_n)` 门控 |
| `always @($global_clock)` | `no global clocking is available in this scope` | 每个时钟域各自的显式 `always @(posedge xclk)` |
| `$rose(x)` | `unsupported system task '$rose'` | `x && !$past(x)` |
| `$onehot0(v)` | `unsupported system task '$onehot0'` | `(v & (v - 1'b1)) == 0` |
| `initial assume(<输入端口>)` | `reading net state during design initialization unsupported` | 块内单调 `started` 标志，`if (!started) assume(<复位有效>);` |

已实证可跑的子集：`always @(posedge clk)` + 单调 `valid/past_valid/started` 标志 + `$past` + 位运算 +
`assume`/`assert`/`cover` 基础序列。改写只换**表达方式**，不改属性库存：
`apb` 10 assert / 2 cover、`axi_lite` 14 / 3、`async_fifo` 13 / 5、`uart` 12 / 2、`spi` 13 / 1，
与 `FormalReport.assertion_count` / `cover_count` 逐条对上（见 `PROGRESS.md` Phase 10）。

**（2）`multiclock on` 的建模后果**（同任务、同 RTL、同深度，只改这一行）：
开着 `multiclock on` 时 `apb`/`axi_lite`/`async_fifo` 三个 bmc 任务在 step 5 给出**真实反例**（FAIL）；
去掉后三例 PASS。原因是 SBY 在该模式下放开所有时钟自由翻转与异步复位毛刺，而这三份 SVA 按
"单时钟沿 + `$past` 相邻沿"口径书写。**因此**：
- 本文件锁定的形式口径是**不启用 `multiclock`** 的显式时钟建模；
- 该口径下的 PASS **不覆盖**两时钟 interleaving 与异步复位毛刺，`async_fifo` 的结论**不构成 CDC / 亚稳态证明**；
- 若要声明多时钟证明，必须另外提供两时钟建模的 SVA 与任务文件，并重新取证，不得沿用本轮数字。

**（3）覆盖率报告格式（L1–L4 复现 Phase 8 结论）**：`cda-eda:6.9` 内 Verilator 5.050 的
`verilator_coverage --filter-type line` 仍混入 `BRDA`，`app/tools/eda/coverage.py` 的严格校验判
`COVERAGE_REPORT_FORMAT`；本轮按既有处置改取同一次运行的原生
`verilator_coverage --annotate-min 1 --report summary coverage.dat`（`summary.txt`，
argv/exit 存 `export-summary.json`），未改校验逻辑、未放宽门槛。
