# ACCEPTANCE_REPORT — ChipDesign Agent 验收报告

> 生成会话：2026-12-08（独立验收会话）。
> 数据口径：本报告所有数字均来自**本机真实执行产生的记录文件**（`results.xml` 计数、
> Run Manifest、`scratch/*.json` 证据、门禁日志），不来自摘要或推断。仿真 PASS 只认
> 真实 Cocotb `results.xml` 的 tests/failures/skipped 计数；工具缺失一律记
> `NOT_INSTALLED → BLOCKED`，不以 replay / HTTP / jsdom 顶替外部验收。
> 关联：`AGENTS.md`（红线）、`PROGRESS.md`（P5b / P5-live / MR-4）、`BLOCKERS.md`
> （BLOCKER-008 / 015）、`docs/p4-toolchain-probe-20261205.md`。

---

## 1. 结论速览

| 验收项 | 结论 | 依据（真实记录） |
|---|---|---|
| 后端门禁全链 `scripts/verify.py` | **PASS**（exit 0） | `scratch/acceptance-verify.log` |
| ├ lint（ruff `app tests`） | **PASS** exit 0 | 同上 L2–5 |
| ├ strict（`CDA_STRICT_CI=1 pytest tests -W error`） | **2737 passed, 245 deselected** exit 0 | 同上 L48–49 |
| ├ FIFO 真实仿真 | **PASS tests=7 failures=0 skipped=0** exit 0 | 同上 L63–80 |
| └ Phase 5.5 门禁（确定性 + replay 基准） | **PASS** exit 0 | 同上 L84–末 |
| 前端 typecheck | **PASS** | `scratch/acceptance-typecheck.log` |
| 前端 build（vite 生产构建） | **PASS**（仅非错误警告） | `scratch/acceptance-build.log` |
| 前端 vitest 全量 | **755 passed / 0 failed**（201 suites） | `scratch/acceptance-ui-all2.json` |
| 受管 Runtime 四样本闭环（MR-4） | **4/4 CLOSED_MANAGED_PASS** | `scratch/mr_four_sample_evidence.json` + 8×`mr4_*.xml` |
| live LLM 修复闭环（P5-live） | **2 样本 CLOSED_LIVE_PASS** | `scratch/p5_live_evidence_*.json` + child `results.xml` |
| 真实浏览器端到端（P5b） | **PASS（单样本）** | 子 Manifest v4 + MinIO 直接重算 + 9 张截图 |
| Phase 9 形式 / 综合 / Netlist | **BLOCKED / NOT_INSTALLED** | 本轮工具复探 `scratch/acceptance-tool-probe.log` |
| Phase 12 演示后端（OpenROAD/PPA） | **BLOCKED / NOT_INSTALLED** | 同上 |
| 商业仿真（VCS/Xcelium/Questa） | **BLOCKED / NOT_INSTALLED** | 同上 + `BLOCKERS.md` P4 |
| OIDC（PyJWT[crypto]） | **OPEN（fail-closed）** | `BLOCKERS.md` BLOCKER-008 |

**总体**：可在本机环境内复现的门禁与三类外部验收（受管 Runtime / live / 浏览器）全部真实通过；
形式验证、综合、Netlist、演示后端、商业仿真因工具链缺失保持 BLOCKED，既不冒充通过也不记失败。

---

## 2. 本轮真实复跑回归（2026-12-08）

环境：WSL Ubuntu，venv `/home/aw/.venvs/cda`（Python 3.12.3），docker 29.9.3，
`EDA_DOCKER_IMAGE=cda-eda:6.9`。WSL 无 `make`，故直接调用 `make verify` 的实际编排器
`scripts/verify.py`（其内部自设 `CDA_STRICT_CI`、ruff 走 `uv tool run --offline`、INFRA_FAULT 重试）。

命令：
```
EDA_DOCKER_IMAGE=cda-eda:6.9 /home/aw/.venvs/cda/bin/python scripts/verify.py \
  --python /home/aw/.venvs/cda/bin/python --record-dir out/records-p55-live
```
完整日志：`scratch/acceptance-verify.log`（93+ 行，含真实 argv / 退出码 / 耗时）。

### 2.1 lint
- `uv tool run --offline ruff check app tests` → `All checks passed!`，**exit 0**（0.3s）。
- 门禁范围仅 `app tests`；`bench/examples/scripts/scratch` 不在同一门禁内（与 BLOCKER-009 口径一致）。

### 2.2 strict（单元 + 集成，`-W error`）
- `pytest tests -q -W error -p no:cacheprovider` → **2737 passed, 245 deselected in 1138.80s (18:58)**，**exit 0**。
- `docker_stress` 默认不跑（245 deselected 含该类）。集成段含**真实 Verilator 仿真**
  （`~/.local/eda/bin/make` → `g++` 编译 `verilated_vpi.cpp`，每个 sim build 约 20s）与真 MySQL/MinIO 用例，
  故耗时集中在前段；本轮观察到 44+ 个真实 `scratch/run-20261208T04*` 仿真目录逐个产生。

### 2.3 FIFO 真实仿真（结论来自 results.xml 计数）
- `scripts/run_fifo_sim.py --expected-tests 7`，**exit 0**（23.4s）。
- 工具版本探测真实 exit 0：verilator / cocotb-config / make / g++（`~/.local/eda/bin`）。
- `make.run` 真实执行 21.795s，`simulation finished design=fifo tests=7 failures=0 verdict=PASS`。
- 结果：`tests=7 failures=0 skipped=0 verdict=PASS`，
  `results_checksum=sha256:21c9c60ceab0eb2be91b527c48f872051b3f56f37752d38910dc0ec7c34ad8cf`。

### 2.4 Phase 5.5 门禁（`CONTRACT_MODE=strict`）
- `scripts/p55_gate.py --record-dir out/records-p55-live`，**exit 0**（1200.7s）。
- 1/3 确定性单测（patches / debug_prompt_inputs / failure_classifier / debug_gate）：**67 passed**（14.10s）。
- 2/3 红线 4：可见测试台 `fifo_test.py` 与 Reference Model `fifo_model.py` 的 sha256 与基线一致（未被改动）。
- 3/3 replay 基准（`bench_debug.py --mode replay`，12 runs）summary：
  `fixable_runs=9, fix_rate=0.889, negative_runs=3, negative_ok=3, hidden_overfit=0, avg_edit_ratio=0.073`。
  - 8 个可修复样本中 7 个 PASSED；`bug_fwft_dout` **FAILED（预期）**：两轮补丁均被
    `EDIT_RATIO_EXCEEDED` 拒绝（`p55_gate.py` L194–196 明确记录）。修复率是模型质量指标，**只报告不作门禁**。
  - 负例 `bug_testbench_wrong`(TESTBENCH) / `env_fault`(ENVIRONMENT) / `bug_requires_interface_change`(INTERFACE)
    均正确判 FAILED（`ok=True`），无一被冒充 PASSED；`hidden_overfit=0`。
  - 门禁判的是确定性与安全边界（归因一致、负例不 PASS、无整模块重写判成功、replay 调用全来自录制），全部达标。
- `verify.py` 终态：`ruff、严格测试、FIFO 真实仿真与 Phase 5.5 门禁均通过`，进程正常结束。

### 2.5 前端（Windows 侧 node/npm，vite 8.3.8）
- **typecheck**：`tsc --noEmit -p tsconfig.json && tsc --noEmit -p tsconfig.node.json` → 无错误输出，PASS
  （`scratch/acceptance-typecheck.log`）。
- **build**：`vite build` → 864 modules transformed，**built in 793ms**；
  `editor.api-*.js` 2,701.98 kB（gzip 693.61 kB）、`main-*.js` 670.59 kB（gzip 189.30 kB）。
  警告（非错误）：Monaco chunk > 500 kB；`INEFFECTIVE_DYNAMIC_IMPORT`（`CodeDiff.tsx` 同时被静态/动态导入）。
- **vitest 全量**：
  - 首跑 **754 passed / 1 failed**（`scratch/acceptance-ui-all.json`）。失败用例
    `ProjectDetailPage.test.tsx:183`：`expected '' to be 'Tape-out candidate.'`。
  - 定性：单文件隔离重跑 **5/5 passed**（`scratch/acceptance-pdp-rerun.json`）→ 全量并行负载下的**测试竞态**，
    非产品缺陷。根因：`ProjectDetailPage.tsx` 的受控 `<textarea value={description}>` 由
    `useEffect([loaded.data])` 异步回填，测试在 `findByRole` 后**同步**读 `.value` 抢跑（页头同源 `<p>` 已渲染）。
  - 修复（**增强而非放宽断言**）：把第 183 行同步断言改为
    `await waitFor(() => expect(textarea.value).toBe("Tape-out candidate."))`，仍断言精确值，仅消除抢跑窗口。
    页面实现未改。
  - 修复后全量重跑：**755 passed / 0 failed，201 suites（200→全部 passed）**，`success=true`
    （`scratch/acceptance-ui-all2.json`）。

---

## 3. 受管 Runtime 四样本闭环（MR-4，2026-12-08T03:09Z）

证据：`scratch/mr_four_sample_evidence.json` + 8 份 `scratch/mr4_*.xml`。
栈：一次性隔离栈（真 MySQL `cda_unified_scratch_*` + 真 MinIO `cda-unified-scratch-*` + v3 API +
统一 Worker + `EDA_ISOLATION=docker`）。受管镜像 `sha256:c6483fee6079d92b07b75bfde4800872e1bc74368e9eef5f76f369b42e800234`，
容器 `--network=none --read-only --pids-limit=256 --user=1000:1000`，`python -m app.tools.eda.job_simulation --design fifo`。

| 缺陷样本 | 父 Run（受管容器） | 子 Run（受管容器） | 结论 |
|---|---|---|---|
| bug_full_off_by_one | FAILED 7/**4**/0 | PASSED 7/0/0 | CLOSED_MANAGED_PASS |
| bug_fwft_dout | FAILED 7/**6**/0 | PASSED 7/0/0 | CLOSED_MANAGED_PASS |
| bug_write_when_full | FAILED 7/**3**/0 | PASSED 7/0/0 | CLOSED_MANAGED_PASS |
| bug_reset_keeps_dout | FAILED 7/**5**/0 | PASSED 7/0/0 | CLOSED_MANAGED_PASS |

- `closed=4/4`；父子仿真均带**真实** `container_execution_id`（来自容器执行登记，非测试关联 ID）。
- 每个样本 `parent_state_after=FAILED`、`parent_manifest_unchanged=true`、`assets_unchanged=true`
  —— 子 Run 不改写父结论与受保护资产。
- **本轮独立复核**：`scratch/tools/acc_count_xml.py` 重新统计 8 份 XML 的
  testcase/failure/error/skipped，与 JSON 钉住值**逐项一致**（4×PASS 7/0/0 + 4×FAILED 7/{4,6,3,5}）。
- **诚实边界**：候选补丁文本来自金样修复（`EDITS`），`proposal_source="golden-register (not live LLM)"`。
  本项只证明受管容器生命周期 + 真实远程执行身份的端到端闭环，**不代表 live 模型推理**（live 见 §4）。

---

## 4. live LLM 修复闭环（P5-live，2026-12-08T01:5xZ）

证据：`scratch/p5_live_evidence_bug_write_when_full.sv.json`、`..._bug_reset_keeps_dout.sv.json`
+ 各自 child/parent `results.xml`（路径记录于 JSON）。

| 样本 | 模型 / 端点 | 父 Run | 子 Run | 结论 |
|---|---|---|---|---|
| bug_write_when_full | deepseek-v4.1-flash @ maas.qianwenaiapi.com | FAILED 7/3/0 | PASS 7/0/0 | CLOSED_LIVE_PASS |
| bug_reset_keeps_dout | 同上 | FAILED 7/5/0 | PASS 7/0/0 | CLOSED_LIVE_PASS |

- `llm_mode=live`，`trace_modes` 全 `live`，`live_verified=true`；凭据只读自 `env.qianwen`、不回显。
- 子 Run 真实 Verilator/Cocotb `tests=7 failures=0 skipped=0`；`parent_state_after=FAILED`、
  `parent_manifest_unchanged=true`、`assets_unchanged=true`。
- **诚实边界**：
  - `isolation=none`、`runtime_boundary=test-harness-not-managed-container`——live 闭环走生产 DebugService
    + 真 MySQL/MinIO + **宿主** Verilator，**不是受管容器**（受管端到端由 §3 单独证明）。
  - `maas.qianwenaiapi.com` 本机 DNS 间歇 `EAI_AGAIN`，单次闭环里多次 `LLM_UNAVAILABLE` 后靠反馈重试才成功
    （修复预算由 2 提到 4 回合，**仅增重试、未放宽正确性**）；`call_outcomes` 如实记录失败序列。
  - 另两端点配置 `LLM_BASE_URL` 缺 `/compatible-mode/v1` 前缀会命中错误路径；`env.qwen`(dashscope)
    本机 TLS/DNS 不稳，未纳入 PASS。**四样本未全跑 live**（仅 2 样本）。

---

## 5. 真实浏览器端到端（P5b，2026-12-08）

栈：本机一次性隔离栈（真 MySQL/MinIO + v3 API + 统一 Worker + `EDA_ISOLATION=docker`）+
`serve_web.py` 同源入口 `http://localhost:8100`（secure context 使 `crypto.subtle` 可用）。
账号：既有 `xtp111`（非一次性账号）。截图：`artifacts/accept-step1-login.png` … `accept-step7-child-status.png`（9 张）。

走查链路（真实浏览器，非 jsdom/replay）：
1. Run 详情 → Review；浏览器内 `crypto.subtle` 重算 base/proposed 校验。
2. 真实 Monaco 并排 Diff（生产构建 `editor.api` chunk，`MODE!=="test"`）。
3. Approve（`POST …/approve` **200**）。
4. 创建验证子 Run（新 revision，真实受管容器 **PASSED 7/0/0**，`container_execution_id=597c8261…`）。
5. 报告页下载并核验 `results.xml` checksum。

独立取证（airtight）：
- 子 Manifest v4（真实 API 返回，`scratch/child_manifest_v4.json`）：`run_id=937b445f…`、
  `design_revision_id=0b9ab659…`、`generation=4`、stage simulation `state=PASSED`、
  `reason=results_xml_verified`、`counts {tests:7, failures:0, skipped:0}`、
  `result.checksum=sha256:0fa30c6a…`（4305 B）、`runtime_profile=managed-simulation`。
- **MinIO 直接重算 sha256**（`scratch/tools/be_minio_hash.py`，凭据运行时 `docker exec printenv` 读取、不回显）：
  子 4305 B = `0fa30c6a…` **MATCH**、父 11373 B = `b8a747b0…` **MATCH**（父结论未被改写）。
- 元素计数（`be_minio_counts.py`）：子 7/0/0 PASS、父 7/4/0 FAILED。
- 真 XML 落盘：`scratch/browser_child_results.xml`(4305)、`scratch/browser_parent_results.xml`(11373)。
- 栈日志真实 `docker create`（`cda.managed=1`）。

**诚实边界与更正**：
- 补丁文本为金样登记（非 live 推理，与 MR-4 同口径）；本轮为**单样本**（非四样本全跑浏览器）。
- 一次性 bootstrap 令牌**二次下载 fail-closed（401）**：磁盘上早期 `scratch/child_results.xml` 仅 71 B
  是"令牌已被使用"错误体，**并非真 XML**。此前"本地重算匹配"的说法属过度声明，已更正为
  **从 MinIO 直接复算**（子 `0fa30c6a…`/父 `b8a747b0…`），并在 `PROGRESS.md` P5b / `BLOCKERS.md` BLOCKER-015 如实标注。

---

## 6. BLOCKED / 未验收边界（本轮真实复探）

工具复探命令与输出：`scratch/tools/acc_tool_probe.sh` → `scratch/acceptance-tool-probe.log`（只读，无安装、无外网）。

| 能力 | 所需工具 | 本轮探测结果 | 门禁结论 |
|---|---|---|---|
| Phase 9 形式验证 | `sby` / `yosys` / `z3` | 宿主 PATH、`~/.local/eda/bin`、`cda-eda:6.9` 镜像均 **MISSING** | **NOT_INSTALLED → BLOCKED** |
| 综合 / Netlist | `yosys` / `sv2v` / `iverilog` | 同上 **MISSING** | **NOT_INSTALLED → BLOCKED** |
| Phase 12 演示后端 | `openroad` / `klayout` / PDK | 同上 **MISSING** | **NOT_INSTALLED → BLOCKED** |
| 商业仿真 | VCS / Xcelium / Questa | 本机不存在，许可证未探测 | **NOT_INSTALLED → BLOCKED** |
| 仿真（已可用） | `verilator` / `cocotb` / `make` / `g++` | `~/.local/eda/bin` 与 `cda-eda:6.9` 镜像**在位** | 真实 PASS（§2.3） |

- 探测口径说明：`command -v` 查 PATH；项目仿真工具链实际位于 `~/.local/eda/bin`（不在 PATH），
  该目录含 `verilator*` / `make` / `gmake` / `verilator_coverage*`，**不含** `sby/yosys/openroad/iverilog/sv2v`。
  `cda-eda:6.9` 镜像仅 `verilator`（`/opt/eda/env/bin/verilator`），其余 EDA 工具 MISSING。
- 与 P4 一致（`docs/p4-toolchain-probe-20261205.md`、`PROGRESS.md` L442）：Formal/Synthesis/Netlist/演示后端/商业仿真
  五类门禁 BLOCKED 依据是**探测而非推断**；`test_p4_blocked_gates.py` 证明的是"缺工具时不伪造
  status/metrics/SVG/netlist"，**不证明**这些阶段可用。补齐环境后须先重跑探测、把真实输出追加进文档再解除。
- **BLOCKER-008（OIDC / PyJWT[crypto]）OPEN**：离线 venv 缺 `jwt`/`cryptography`，锁文件无真实 wheel 哈希可补；
  `oidc` 模式 fail-closed 报 `NOT_INSTALLED`，`none`/`local_token` 不受阻。不伪造锁文件条目、不手写哈希。
- 演示后端输出强制 `signoff: false` / `simulation_pass: false`；形式/静态/后端 PASS **不得替代仿真 PASS**（红线 9）。
- P4 另有 23 组需求 pending、未接生产库——不因本轮前端/回归通过而解除。

---

## 7. 本轮诚实更正与留痕

1. **浏览器 child XML 取证更正**：早期磁盘 `child_results.xml`(71 B) 是令牌错误体而非真 XML；
   改从 MinIO 直接复算 sha256 与元素计数，子/父均 MATCH，已在 PROGRESS/BLOCKERS 标注此前过度声明。
2. **前端竞态修复**：`ProjectDetailPage.test.tsx:183` 全量并行下 flaky（隔离 5/5 通过），
   用 `waitFor` 等待受控值 flush（**增强断言、未放宽、未改页面实现**），重跑 755/755 全绿。
3. **replay bug_fwft_dout FAILED 是预期**：两轮补丁被 `EDIT_RATIO_EXCEEDED` 拒绝，修复率只报告不作门禁；
   门禁安全边界逐项达标，未删用例、未放宽断言。
4. **make 缺失绕行**：WSL 无 `make`，直接调 `scripts/verify.py`（`make verify` 的实际编排器），未跳过任何门禁阶段。

---

## 8. 证据索引（本机真实文件）

| 类别 | 路径 |
|---|---|
| 后端门禁全链日志 | `scratch/acceptance-verify.log` |
| 前端 typecheck / build / vitest | `scratch/acceptance-typecheck.log` / `acceptance-build.log` / `acceptance-ui-all2.json` |
| 前端首跑（含 1 flaky）/ 单文件重跑 | `scratch/acceptance-ui-all.json` / `acceptance-pdp-rerun.json` |
| 工具复探 | `scratch/tools/acc_tool_probe.sh` / `scratch/acceptance-tool-probe.log` |
| XML 计数独立复核 | `scratch/tools/acc_count_xml.py` |
| 受管四样本 | `scratch/mr_four_sample_evidence.json` + `scratch/mr4_*.xml`（8 份） |
| live 两样本 | `scratch/p5_live_evidence_bug_write_when_full.sv.json` / `..._bug_reset_keeps_dout.sv.json` |
| 浏览器子 Manifest / 种子 | `scratch/child_manifest_v4.json` / `scratch/mr_browser_seed.json` |
| 浏览器真 XML / MinIO 复算 | `scratch/browser_child_results.xml` / `browser_parent_results.xml` / `scratch/tools/be_minio_hash.py` / `be_minio_counts.py` |
| 浏览器截图 | `artifacts/accept-step1-login.png` … `accept-step7-child-status.png`（9 张） |
| replay 基准产出 | `out/BENCH_DEBUG_REPLAY.json` |

---

## 9. 前端架构审计（2026-12-10）

完整报告：`FRONTEND_ARCHITECTURE_AUDIT.md`。

本轮对 `web/src/` 全量进行架构审计，覆盖 API 层（14 文件）/ 页面（10 个）/ 组件 / 画布 / 路由 / i18n / 样式。

**基线复跑**（Windows 侧 node/npm）：

| 命令 | 结果 | 证据 |
|---|---|---|
| `npm test -- --reporter=dot` | **75 files / 785 tests passed**，exit 0，47.55s | `scratch/audit-frontend-test.log` |
| `npm run build` | **PASS**，built in 745ms | `scratch/audit-frontend-build.log` |

与 §2.5 口径差异：测试数从 755 增至 785（新增 30 项 IDE 契约/画布追加测试），文件数从 201 suites 整合为 75 files（Vitest 统计方式不同），结论一致 PASS。

**审计结论**：
- API 层完整覆盖所有 v3 端点 + IDE v1 双契约（Accept 分流），传输层统一（CSRF 内存态 / ETag OCC / 幂等键 / 运行时校验）。
- 结构画布有完整文档模型（schema:2）/ 撤销栈（100 步 / 600ms 合并）/ 四叉树空间索引 / 三级草稿降级 / 6 档 LOD。
- 验证工作流画布基于 xyflow + 服务端 capability catalogue，前端不自造节点种类。
- `parseAgentTrace` 300+ 行运行时校验（id / checksum / 路径安全 / 状态枚举 / 代际限制），不合法数据 fail-closed。
- `orfs.ts` PPA 字段逐键校验，缺失值用 `"—"` 而非 0（红线 8）。

**已识别低风险**（不阻断交付）：Monaco chunk 2.7MB 可优化、`CodeDiff.tsx` 动态导入无效、i18n 未全覆盖、`workspace.ts` / `ideProjects.ts` 缺独立测试文件。

---

## 10. 验收结论

- 本机环境内**可复现的门禁全链真实通过**：ruff exit 0、strict 2737 passed exit 0、FIFO 真实仿真 PASS 7/0/0 exit 0、
  Phase 5.5 门禁 exit 0；前端 typecheck/build PASS、vitest 785/785。
- **三类外部验收已分别真实完成**：受管 Runtime 四样本 4/4 CLOSED_MANAGED_PASS（金样补丁）、
  live LLM 两样本 CLOSED_LIVE_PASS（宿主仿真、isolation none）、真实浏览器单样本端到端（MinIO 独立取证）。
- **前端架构审计通过**：API 层完整、画布实现成熟、测试基线扎实、安全边界清晰（`FRONTEND_ARCHITECTURE_AUDIT.md`）。
- **环境阻塞项保持 BLOCKED**：Phase 9 形式/综合/Netlist、Phase 12 演示后端、商业仿真均 NOT_INSTALLED；
  OIDC（PyJWT[crypto]）OPEN。这些项既不冒充通过，也不记失败，补齐环境后须重探再解除。
- 所有 PASS 均来自真实 `results.xml` 计数与真实门禁退出码；失败版本与诚实边界完整保留，未伪造、未放宽、未掩盖。