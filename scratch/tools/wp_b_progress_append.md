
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
