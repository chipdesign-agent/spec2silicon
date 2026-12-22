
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
