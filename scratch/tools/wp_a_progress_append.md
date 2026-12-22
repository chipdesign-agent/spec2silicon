
## Stage C-WP-A：Multi-Suite Evidence Aggregation（TD-01）

把 Debug 输入从"单 suite 证据"扩展为"多 suite 独立证据"：一次 Debug 调用能看到**所有**失败 suite 的独立失败摘要与可用证据，同时遵守 Token Budget、保留每份证据的来源与语义。**未执行 Git Commit（HEAD 仍为 `e6e297e`）；未处理 TD-02 / TD-04；未改 FailureWindow v1 与 CycleTrace v2 契约、生产者、loader、原始 Artifact。**

### 一、变更范围（内容级 4 个跟踪文件 + 1 个新增文件）

| 文件 | 职责 | 内容级增量 |
|---|---|---|
| `app/workflow/v2/context.py` | per-suite 证据模型、多 suite 构造、确定性分层预算渲染 | +597/-101（含 `SuiteEvidence` / `SuiteAllocation` / `failing_suites` / `allocate_suites` / `_suite_*` / `_plan_render`） |
| `app/workflow/v2/nodes.py` | Debug Gate 改为收集全部失败 suite；首个仍作归因锚点 | +15/-6 |
| `tests/integration/test_failure_evidence_split.py` | 真实链路补多 suite 断言 | +11 |
| `docs/tech-debt.md` | 追加 TD-01 实施记录与 ENV-01 版本描述更正（不删改原结论） | +35 |
| `tests/unit/test_debug_context_multi_suite.py` | **新增** 16 条（15 场景 + 真实调用链） | 新文件 531 行 |

`app/workflow/v2/schemas.py` 与 `app/models/workflow_report_v2.py` **未改**：`SimulationEvidenceV2` 已具备 `suite` / `additional_suites` / 两份证据引用与两个错误码，本轮不需要新增字段，因此不存在双侧镜像风险。

### 二、选择规则与数据模型

- `failing_suites(evidence)`：按**原始顺序**（主 suite 在前、附加 suite 按注册顺序）收集全部 `failures > 0 and not timed_out` 的 suite；缺证据的 suite 不会被跳过，通过的 suite 不进详细证据（只计入 `overall_counts`）。
- `SuiteEvidence` 每段独立承载：suite 身份、原始顺序 `position`、计数、`timed_out` / `exit_code`、失败用例明细、FailureWindow（引用 / 采样 / `failure_cycle`）、CycleTrace（引用 / 记录 / `cycle_failure_cycle`）、原始数量与 `truncated`、备注。
- 不变式：两份证据各自校验（只引用不解读、只解读不引用都算契约不一致）；**两套 cycle 计数器在每个 suite 内仍是两个字段，不合并、不推导**。
- 顶层字段继续镜像**首个**失败 suite，保持与 Stage B 单 suite 行为兼容；新增字段全部带默认值，旧 `DebugContext` Artifact 仍可解析并照常渲染。

### 三、Token Budget（`DEFAULT_CONTEXT_CHARS = 6000` 未扩大）

1. 第一层（强制层）：头部 + 每个失败 suite 的身份 / 失败摘要 / 两份证据的独立状态 —— 任何预算下都保留；
2. 第二层：剩余预算**平均**分给各 suite 的详细证据（前若干个 suite 各多 1 字符，确定性）；
3. 第三层：每个 suite 的周期记录最多渲染 `RENDER_CYCLE_ROWS = 16` 条；
4. 第四层：发生截断时显式声明 **原始 / 提供 / 省略** 数量与完整 Artifact 引用。

强制层本身超过预算时**不裁掉任何 suite**（去掉失败用例明细与备注，保留身份 + 摘要 + 证据状态 + 波形免责行），此时返回值可能略长于预算——宁可超预算也不静默删证据。

### 四、测试（15 场景 + 真实调用链，全部通过）

`tests/unit/test_debug_context_multi_suite.py` 16 条：单 suite 兼容 / 两 suite / 三 suite / 主 trace+附加 window / 主 window+附加 trace / 主失败附加通过 / 主通过附加失败 / 窗口判读失败不影响他人 trace / trace 判读失败不影响他人 window / 无证据 suite 仍保留摘要 / 计数器不串用 / 预算不足仍保留全部摘要 / 32 条截断声明 / 渲染与分配确定性 / 旧上下文仍可解析渲染 / **真实调用链**（`make_debug_gate_node` → `build_debug_context` → `render_debug_context` → `make_debug_patch_node` → `services.debugger.repair()`，断言 `failure_report` 含全部失败 suite）。

### 五、回归（五类口径）与 HEAD 基线对照

| 命令 | 本轮 | HEAD 基线（`e6e297e`） |
|---|---|---|
| `pytest tests/unit -q` | **3 failed / 3248 passed**，135.26s | 同样 3 条失败（nodeid 与原因逐字一致） |
| `pytest tests/unit/test_debug_context_multi_suite.py -q` | **16 passed**，6.87s | 文件不存在（本轮新增） |
| `pytest tests/integration/test_failure_evidence_split.py -q` | **12 passed**，373.95s | 12 passed（Stage B 基线） |
| 既有 Verilator 集成 4 文件 | **3 failed / 22 passed**，795.35s | 同样 3 条（同一 nodeid、同一 reason） |
| `uvx ruff@0.17.5 check app tests` | All checks passed | All checks passed |

失败口径：失败文件 **5** / 失败用例 **6** / 跨批次重复 **0** / HEAD 基线失败 **6** / **本次新增失败 0**；集成 3 条单列为环境类（`ISOLATION_UNAVAILABLE: EDA_DOCKER_IMAGE 未配置`）。

### 六、只记录不修复

1. 通过的 suite 不进入详细证据（按任务书要求），只计入 `overall_counts`。
2. `evidence_status`（TD-02）仍未接入调试上下文。
3. 强制层超预算时允许返回值略长于 `total_chars`；若将来要求严格上限，需先裁决"删证据"与"超预算"哪个可接受。
4. 前端未改（`web/` 无改动），未跑前端三命令。

### 七、复现

```bash
wsl -d Ubuntu && cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
/home/aw/.venvs/cda/bin/python -m pytest tests/unit/test_debug_context_multi_suite.py -q
/home/aw/.venvs/cda/bin/python -m pytest tests/unit/test_failure_evidence_states.py -q
/home/aw/.venvs/cda/bin/python -m pytest tests/integration/test_failure_evidence_split.py -q
/home/aw/.local/bin/uvx ruff@0.17.5 check app tests
```
