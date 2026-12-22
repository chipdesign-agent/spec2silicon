
## Stage C-WP-C：证据根并发隔离独立验证（TD-04）

零产品代码、零 API/Schema 触碰；**未执行 Git Commit（HEAD 仍为 `e6e297e`）**。

- **公共约定**：`tests/conftest.py` 新增 `repo_evidence_root` 夹具，约定仓库内测试产物根为
  `scratch/pytest-evidence/<name>-<pid>`。命名不能以 `pytest_` 开头——pytest 会把 conftest 里该前缀的属性
  当钩子注册，实测直接 `AssertionError: ... is not a hookable attribute`。
- **验证用例**：新增 `tests/integration/test_failure_evidence_concurrency.py`（3 条）——约定本身是 pid 域的；
  **真实并发**（两个子进程同时跑同一批取证用例，覆盖 `module-<pid>` 与 `chain-fifo-<pid>`，运行期轮询证据根、
  断言两边各自的根都出现过、两边 `2 passed`、输出无 `ArtifactNotFoundError`）；顺序复跑两次稳定。
- **实测**：`test_failure_evidence_concurrency.py` **3 passed / 134.20s**；`pytest tests/unit -q`
  **3 failed / 3255 passed**（同样 3 条既有失败）；`uvx ruff@0.17.5 check app tests` All checks passed。
  **本次新增失败 0。**
- **范围**：未改任何 `app/` 代码、未改 `pyproject.toml`、未改既有测试断言语义、未清理 scratch、未删基线材料。

### 只记录不修复

1. 并发用例使该文件运行时间增加（本轮 134.20s）；是否用环境变量门控需另行裁决。
2. 未验证 pid 复用场景（前一轮崩掉留下的旧根会被同 pid 的新进程清掉，属预期清理）。
3. TD-02 仍未处理。
