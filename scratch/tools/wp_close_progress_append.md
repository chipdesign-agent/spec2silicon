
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
