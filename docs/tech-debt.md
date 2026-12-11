# 架构债务与遗留事项登记

本清单只登记**已确认但当前阶段不处理**的事项。每条必须写明：当前状态、影响范围、是否阻塞当前阶段。
新增条目一律追加，不覆盖历史条目；结论变更时在原条目下追加"更新"行，不删改原结论。

---

## TD-01 Multi-Suite Evidence Aggregation（多 suite 证据聚合）

- **当前状态**：未处理。Stage B 明确不扩大范围，只保证主 suite 的证据进入调试输入。
- **事实**：`app/workflow/v2/context.py` 的 `build_debug_context()` 只消费 `evidence`（即 `evidences[0]`）；
  `additional_suites` 里的 `cycle_trace` / `failure_window` 已归档为 Artifact，但**不进入统一调试输入**。
- **影响范围**：一次运行包含多个 suite 时，附加 suite 的 CycleTrace 可以从 Artifact 取回，却不会出现在模型调试输入里；
  APB / AXI-Lite 增强链上实测出现过"工作区里存在 `failure_context.json`、但主证据 `failure_window` 为空"的组合，
  该现场只留在 Artifact 里。
- **是否阻塞 Stage B**：否。Stage B 的强制验收项是"Debug Context 能拿到 CycleTrace"，主 suite 已实测通过
  （FIFO 32 条、APB 9 条、AXI-Lite 32 条记录进入上下文）。
- **后续方向（仅记录）**：按 suite 维度把附加证据聚合进上下文，并保持"一份缺失不得被说成另一份缺失"的口径。

## TD-02 历史 `regression.db` 记录不含 `evidence_status`

- **当前状态**：保持不迁移（Stage B 明确要求历史数据不迁移）。
- **事实**：`app/regression/service.py` 只对**新**回归批次产出 `evidence_status` REPORT（四态：absent / invalid /
  archived / provided）；`runs/regression.db` 里的历史记录没有该 Artifact。
- **影响范围**：历史回归批次无法回答"当时两份证据各自处于哪一态"；只影响历史审计，不影响新批次判定，
  也不影响任何已归档 Artifact 的可取回性。
- **是否阻塞 Stage B**：否。
- **后续方向（仅记录）**：若将来需要历史口径，只做**只读补算**（按已归档 Artifact 重新判读），不做写迁移。

## TD-03 CycleTrace 与 FailureWindow 使用独立计数器（设计约束，非 Bug）

- **当前状态**：已确认为设计约束，**不需要修**。
- **事实**：`FailureRecorder` 的 cycle 由 `sample()` 自增，`CycleBench` 的 cycle 由 `step()` 自增，两者坐标系不同。
  实测同一次仿真里窗口 `failure_cycle=0`、轨迹 `failure_cycle=8`。因此 v2 上下文用 `failure_cycle` 与
  `cycle_failure_cycle` 两个字段分别承载，**禁止合并**；渲染文本显式标注"测试侧序号，未映射到波形时间"。
- **影响范围**：任何把两者当成同一条时间轴的读法都是错的；波形时间轴与失败 cycle 的对应关系至今未经验证，
  因此不得声称实现波形精确定位。
- **是否阻塞 Stage B**：否。

## TD-04 pytest 证据根目录并发隔离（已实施，待独立验证）

- **当前状态**：已实施 PID 隔离；**缺少独立的并发验证**。
- **事实**：`tests/integration/test_failure_evidence_split.py` 的证据根为
  `scratch/pytest-evidence/<name>-<pid>`。起因是实测一次并发运行把另一进程的 `results.xml` 抹掉，
  表现为"取证中途文件消失"（`ArtifactNotFoundError`）。
- **影响范围**：仅影响本测试文件在并发 pytest 下的稳定性，不影响产品代码。
- **是否阻塞 Stage B**：否（本轮单进程实跑 12 条全部通过，366.85s）。
- **后续方向（仅记录）**：补一条"两个进程同时跑本文件"的独立验证（各自 PID 根、互不丢文件、结论一致），
  并把该约定提升为测试目录的公共约定，而不是单个文件的注释。

---

## ENV-01 Windows Git 2.55 与 WSL Git 2.43 的 multi-pack-index 不兼容

- **当前状态**：环境兼容问题。本轮**不升级 Git、不删除缓存、不执行对象库维护**。
- **事实**：Windows 侧 `git 2.55.0.windows.5` 写出 multi-pack-index v2，WSL 侧 `git 2.43.0` 读不懂，报
  `Segmentation fault (core dumped)` / `fatal: bad pack-int-id` / `fatal: offset beyond end of packfile`。
  Windows 侧 `git fsck --no-progress --strict` exit=0（只有 dangling 对象），**对象库本身无损**。
- **当前处置**：所有 Git 操作统一走 **Windows Git**，且不与 WSL Git 并发；未改 git config、未删任何缓存文件。
- **影响范围**：WSL 内的 git 命令不可用；`app/` 与 `tests/` 不 shell out 到 git（实测 0 命中），
  因此 Python 测试链路不受影响。
- **是否阻塞 Stage B**：否。

---

## TD-01 更新（Stage C-WP-A）

- **状态变更**：已实施（保留上方原始审计结论，不删改）。
- **数据模型**：`app/workflow/v2/context.py` 的 `DebugContextV2` 新增 `suites`（per-suite 独立证据）与
  `overall_counts`；新增 `SuiteEvidence`（suite 身份 / 原始顺序 position / 计数 / timeout 与执行状态 /
  FailureWindow 独立状态与内容 / CycleTrace 独立状态与内容 / `failure_cycle` / `cycle_failure_cycle` /
  两份 Artifact 引用 / 原始数量与 `truncated` / 备注）。
- **选择规则**：`failing_suites()` 按原始顺序收集**全部** `failures > 0 and not timed_out` 的 suite，
  主 suite 与附加 suite 一视同仁；某个 suite 缺证据不会被跳过。
- **Debug Gate**：`app/workflow/v2/nodes.py` 不再只取第一个失败 suite；首个仍作为归因与失败用例解析的锚点，
  其余由上下文各自独立成段。
- **Token Budget**：`DEFAULT_CONTEXT_CHARS = 6000` 未扩大；改为确定性分层预算——第一层（每个失败 suite 的
  身份 / 失败摘要 / 两份证据状态）永远保留；第二层把剩余预算平均分给各 suite 的详细证据；第三层每个 suite
  最多 16 条周期记录；第四层截断时显式声明 原始 / 提供 / 省略 与完整 Artifact 引用。
- **兼容性**：新增字段全部带默认值；旧版 `DebugContext` Artifact（无 `suites`）仍可解析并照常渲染。
- **TD-03 遵守**：每个 suite 内 `failure_cycle` 与 `cycle_failure_cycle` 仍是两个独立字段，不合并不推导。

### 仍未覆盖（只记录）

1. 通过的 suite 不进入详细证据，只计入 `overall_counts`（按 Stage C-WP-A 任务书要求）。
2. `evidence_status`（TD-02）仍未接入调试上下文；本阶段不处理 TD-02、TD-04。
3. 强制层本身超过预算时，渲染选择**不删任何 suite**，返回值可能略长于 `total_chars`；若将来要求严格上限，
   需要先裁决“删证据”与“超预算”哪个可接受。

### ENV-01 版本描述更正（Stage C-WP-A）

- 原结论里的“multi-pack-index v2（git 2.47+ 才支持）”**未获实测确证**，按 C-0 实测改写为可验证事实：
  `.git/objects/pack/multi-pack-index` 存在（103,468 字节），签名 `MIDX`，头部 12 字节为
  `4d 49 44 58 | 01 01 04 00 | 00 00 00 03`，其后为 chunk 表（`PNAM`、`OIDF`…）；`.git/objects/pack/` 下有 3 个 pack。
  按 git 文档的 4 字节 version 布局读 offset 4–7 得到 `01 01 04 00`（大端 16843776），**既不是 1 也不是 2**，
  因此“v2”这一版本标注不成立；可确证的只有“Windows Git 2.55 写出的头部布局不被 WSL Git 2.43 识别”。
- 本阶段仍未升级 Git、未删缓存、未做对象库维护；所有 Git 操作仍走 Windows Git。

---

## TD-01 补充修补（授权五项 + 用例缺失型失败）

以下六项在 Stage C-WP-A 验收后按授权追加实施，均只改 `app/workflow/v2/context.py` 与测试，
**不改任何生产者、loader、原始 Artifact、Schema/Migration、API 路由**。

1. **锚点保护（非“主 suite”）**：只有**锚点 suite**（原始顺序中第一个 `failures > 0 and not timed_out`
   的 suite）保持 fail-closed；其他失败 suite 的证据契约违规（类别 / 可见性 / 类型 / 内容非法）
   降级为新增的 `rejected` 状态 + 备注，不再把整轮 Debug 阻断。锚点仍可能是附加 suite，
   因此保护对象是“锚点”而不是“主 suite”。
2. **失败用例截断显式声明**：`SuiteEvidence.failed_tests_total` 记录 Artifact 中的总数；
   超过 64 条时渲染声明 `原始 / 提供 / 省略` 与 `results.xml` 引用（此前静默截断）。
3. **被排除 suite 可观测**：新增 `DebugContextV2.excluded`（`ExcludedSuite`），覆盖
   `passed` / `timed_out` / `missing_testcases` / `skipped` / `exit_code` 五类原因；
   它们进第一层（任何预算下保留），但**不作修复锚点、不进详细证据**。
4. **类型化证据状态**：`SuiteEvidence.window_state` / `trace_state`（`absent` / `invalid` /
   `archived` / `provided` / `rejected`）与引用 / 失败码 / 记录做一致性校验；旧 Artifact 无该字段时为
   `None`，渲染按引用与记录推导，行为不变。
5. **position 语义与身份约定固化**：`position` 明确为“本上下文内原始顺序”，不变式要求
   `suites` 与 `excluded` 各自严格递增且互不重叠；稳定身份是 `suite`（模块名），
   身份缺失只允许出现在单 suite（legacy）上下文且 `position` 必须为 0。
6. **用例缺失型失败**（本轮补的遗漏项）：`tests ≠ expected_tests` 且 `failures == 0` 的 suite
   此前完全不可见；现在进入 `excluded`（`reason=missing_testcases`），可见但**永不作锚点**；
   若全部 suite 都没有失败用例，仍然 fail-closed（Gate 阻断不变）。

### 仍未覆盖（只记录）

1. 失败消息仍只保留 head（`parse_failed_testcases` 的既有行为），不是完整消息。
2. `evidence_status`（TD-02）仍未接入调试上下文；本阶段不处理 TD-02、TD-04。
3. 强制层超过预算时仍选择“不删 suite”，返回值可能略长于 `total_chars`。

---

## TD-04 更新（WP-C：并发隔离独立验证）

- **状态变更**：已实施独立验证（保留上方原始审计结论，不删改）。
- **公共约定**：`tests/conftest.py` 新增 `repo_evidence_root` 夹具，约定仓库内测试产物根必须是
  `scratch/pytest-evidence/<name>-<pid>`（**不能以 `pytest_` 开头**——pytest 会把 conftest 里该前缀的
  属性当钩子注册，实测会直接 `AssertionError: ... is not a hookable attribute`）。
- **验证用例**：新增 `tests/integration/test_failure_evidence_concurrency.py`（3 条）：
  1. 公共约定确实是 pid 域的；
  2. **真实并发**：两个子进程同时跑同一批取证用例（同时覆盖 `module-<pid>` 与 `chain-fifo-<pid>` 两种根），
     运行期间轮询证据根目录，断言两个进程各自的根都真实出现过、两边都 `2 passed`、输出里没有
     `ArtifactNotFoundError`；
  3. 顺序复跑两次仍然稳定。
- **实测**：3 passed / 134.20s；`pytest tests/unit -q` 仍为 3 failed / 3255 passed（同样 3 条既有失败），
  `uvx ruff@0.17.5 check app tests` All checks passed。**本次新增失败 0。**
- **范围**：零产品代码、零 API/Schema 触碰；未改 `pyproject.toml`、未改任何既有测试的断言语义、
  未清理 scratch、未删基线材料。
- **取代关系**：上方「TD-01 补充修补 › 仍未覆盖」第 2 条里“本阶段不处理 TD-02、TD-04”的表述，
  就 TD-04 而言已被本节取代；TD-02 仍未处理。

### 仍未覆盖（只记录）

1. 并发用例会让本文件的运行时间增加（本轮 134.20s）；若将来要进默认门禁，需要先决定是否用环境变量门控。
2. 未验证 pid 复用场景（前一轮崩掉留下的旧根会被同 pid 的新进程清掉——属预期清理，不是缺陷）。

---

## TD-02 更新（WP-B：历史 `evidence_status` 只读补算）

- **状态变更**：已实施**只读补算**（保留上方原始审计结论，不删改）；历史库一字未改。
- **新增模块**：`app/regression/evidence_history.py`——以 `mode=ro` + `PRAGMA query_only=ON` 打开回归库，
  按已归档 Artifact 重新判读两份证据的状态；**不写回、不迁移、不碰 API**。
- **状态语义**（比运行期四态多一个 `unknown`）：
  `absent`（当时未归档）/ `unknown`（现在取不回或校验不过）/ `invalid`（可取回但内容不合契约）/
  `archived`（可解析但无法确认被消费）/ `provided`（能从该行调试上下文**正面确认**被消费）。
  判读不了一律 `unknown`，**绝不伪造**；调试上下文读不出来时只给 `archived` + 备注，不升格。
- **CLI**：`scripts/regress.py --evidence-status [--db PATH]` 与
  `scripts/run_ladder.py --evidence-status [--db PATH]`——只读输出 JSON（`summary` + 逐行 `runs`），
  不启动任何工具；与运行/汇总参数混用直接报错。
- **实测（真实历史库 `runs/regression.db`）**：140 条 run、`recorded_evidence_status=0`；
  `failure_window` absent 84 / unknown 56（Artifact 已被清理）；`cycle_trace` absent 140
  （Stage B 之前无此契约）；补算前后数据库 sha256 **一致**（`db_unchanged True`）。
- **测试**：新增 `tests/unit/test_regression_evidence_history.py` 12 条（absent / unknown（取不回、无存储）/
  invalid / archived / provided / 上下文不可读不猜 / 补算不改库 / 不支持的 schema 拒绝 / 库不存在拒绝 /
  汇总计数 / 引用 payload 非法）。
- **回归**：`uvx ruff@0.17.5 check app tests` All checks passed；`pytest tests/unit -q`
  **3 failed / 3267 passed**（同样 3 条既有失败，新增 12 条与计数闭合）。**本次新增失败 0。**

### 仍未覆盖（只记录）

1. `provided` 只能确认到“调试上下文里出现了该证据”，无法还原当时渲染给模型的完整文本。
2. 补算结果目前只有 CLI 消费；未落 Artifact、未进任何报告或 API（按“只读、不碰 API”的边界）。
3. 未处理 TD-04 之外的并发场景；ENV-01 仍未处理。
