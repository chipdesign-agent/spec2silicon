
## Failure Evidence Contract Repair — Stage B（方案①：FailureWindow v1 与 CycleTrace v2 分文件双契约）

本轮按批准的方案①把两个记录器的写入路径彻底分开，并把 CycleTrace 接进 Debug 输入链。**未改 FailureWindow v1 契约、未改历史 Artifact、未改 Run 状态机、未统一两契约、未产生任何 VCD 时间定位声明；未执行 Git Commit（HEAD 仍为 `ff774d4`）。**

### 一、变更范围（内容级 13 个跟踪文件 + 6 个新增文件）

| 文件 | 职责 | 内容级增量 |
|---|---|---|
| `app/tools/eda/cycle_trace.py` | **新增** CycleTrace v2 契约：`CycleRecord` / `CycleTrace` / `load_cycle_trace()` | 新文件 90 行 |
| `app/verification/packages/drivers.py` | 生产者 A：`CycleBench._record_trace()` 按 schema 2 独立落盘 | +26/-3；写侧补 cwd 门校验（与 `FailureRecorder` 完全对齐） |
| `app/tools/eda/simulation.mk` | 生产者环境：`export CDA_CYCLE_TRACE := $(CURDIR)/cycle_trace.json` | +2/-0 |
| `app/tools/eda/cocotb_runner.py` | 归档侧：独立 `cycle_trace` 引用 + `cycle_trace_error`，与失败现场分名归档 | +29/-0 |
| `app/workflow/v2/schemas.py` | 写侧证据：`cycle_trace` / `failure_window_error` / `cycle_trace_error` + `EvidenceErrorCode` | +11/-0 |
| `app/models/workflow_report_v2.py` | **读侧镜像**同名字段（两侧都是 `extra="forbid"`，只改一侧会"存进去读不回来"） | +9/-0 |
| `app/workflow/v2/simulation.py` | 透传两个判读失败码 | +5/-0 |
| `app/workflow/v2/context.py` | 两条独立读取链、`cycle_failure_cycle`、四态文案、`RENDER_CYCLE_ROWS` | +163/-8 |
| `app/agent/context/debug_context.py` | Phase 11 公开视图新增 `cycle_records`，独立门控 | +15/-1 |
| `app/regression/service.py` | `_evidence_state()` 四态 + `evidence_status` REPORT | +55/-6 |
| `app/workflow/v2/nodes.py` | 事件元数据补 `cycle_trace` | +1/-0 |
| `app/workflow/v2/export.py` | 导出收集补 `cycle_trace` | +1/-1 |
| `docs/config.md` | 环境变量表补 `CDA_CYCLE_TRACE`（注明两记录器分文件落盘） | +1/-1 |
| `tests/unit/test_cocotb_runner.py` | 双证据归档 + 两侧判读失败互不否决 | +72/-0（3 条新用例） |

新增未跟踪文件：`app/tools/eda/cycle_trace.py`、`tests/fixtures/evidence_dual/{evidence_dual_bench,evidence_window_only,evidence_trace_only}.py`（取证测试台，命名刻意避开 `*_test.py`）、`tests/integration/test_failure_evidence_split.py`（12 条真实链路）、`tests/unit/test_failure_evidence_states.py`（17 条）。

明确不动：FailureWindow v1 模型与解析逻辑、v1 `failure_context`（`app/graph/nodes.py` 里的 derived `FailureContext` 属另一概念）、Run 状态机、Design/Revision 权威关系、Sandbox/Lease/Worker 生命周期、其它 EDA Runner、历史 Run 的 Artifact。

### 二、实测根因

1. **写入路径共用一个环境变量**：`FailureRecorder` 与 `CycleBench` 都写 `CDA_FAILURE_CONTEXT`，同一次仿真里谁后写谁覆盖，另一份证据直接消失。
2. **消费者只认 v1**：CycleTrace 的 `inputs`/`observed` 二分在 v1 模型里无处安放，v2 上下文只能把"只有 CycleBench 轨迹"表述成"测试侧没有写出信号采样"——Stage A 已实测钉死该假陈述。
3. **判读失败与未生成不可区分**：runner 读不懂文件时引用变 `None`，下游只能报"未写出"，把已经产出的证据说成不存在。
4. **本轮自检发现的三处真缺陷**（改完才暴露，均已修）：
   - `window_consistent()` 的不变式链会把"只有 FailureWindow、没有 CycleTrace"的正常路径判成契约不一致——等于直接破坏 v1 消费行为；
   - 两套记录器各自的 cycle 计数器被合并进同一个 `failure_cycle`，等于把 FailureWindow 的锚点换成另一个坐标系；
   - 新增的周期表格会顶掉尾部的波形声明（6000 字符预算）。

### 三、方案与被否决的替代

- **采用**：分文件、分契约、双 Artifact。FailureWindow 继续 `CDA_FAILURE_CONTEXT` / `failure_context.json` / `schema_version: 1` / `source: test_recorder`；CycleTrace 走 `CDA_CYCLE_TRACE` / `cycle_trace.json` / `schema_version: 2` / `source: cycle_bench`。
- **否决"统一成一个契约"**：会把 CycleBench 的 inputs/observed 语义塞进 v1，等于改 v1 Schema 并连带历史 Artifact。
- **否决"只修文案"**：Stage A 已实测证明问题不只是措辞，证据在写入阶段就互相覆盖。
- **否决把 cycle 映射成 VCD 时间**：波形时间轴与失败 cycle 的对应关系未经验证，渲染文本显式写"未映射到波形时间"。

### 四、CycleTrace v2 契约定义

`schema_version: 2`（无默认值，缺字段即非法）、`source: "cycle_bench"`、`visibility: visible|hidden`、`cycles: [{cycle, inputs, observed}]`、`failure_cycle`。约束：`cycles` 非空且 ≤32 条；`cycle` 非递减（**允许重复**——`drive()` 预沿检查与 `step()` 后沿检查天然落在同一序号）；末条 `cycle` 必须等于 `failure_cycle`；`inputs` 与 `observed` 严格二分、**不得合并**；单侧信号数 ≤32、标识 `[A-Za-z][A-Za-z0-9_]{0,47}`、值域 ±2^64；文件 ≤128 KiB；`extra="forbid"` + `strict`。非法一律抛契约错误，**不静默降级**。

### 五、测试（14 条要求 → 用例映射）

真实生产者 + 真实消费者，不只测模型序列化：`tests/integration/test_failure_evidence_split.py` 12 条（真实 Verilator + cocotb + `CocotbRunner` + `ArtifactStore` + v2/Phase 11 调试上下文）、`tests/unit/test_failure_evidence_states.py` 17 条、`tests/unit/test_cocotb_runner.py` 新增 3 条。

| 要求 | 锁定用例 |
|---|---|
| 1 CycleBench 独立生成 schema 2 | `test_both_recorders_write_their_own_file_in_one_run` |
| 2 `load_cycle_trace()` 正确解析 | `test_cycle_trace_parses_and_keeps_inputs_observed_split`、`test_illegal_cycle_trace_is_rejected_not_degraded`（6 类非法） |
| 3 FailureWindow v1 仍正常解析 | `test_failure_window_v1_still_parses`、`test_window_only_path_still_valid` |
| 4 两个 Recorder 同跑不互相覆盖 | `test_both_recorders_write_their_own_file_in_one_run`、`test_two_recorders_archive_two_independent_artifacts` |
| 5 inputs/observed 完整保留 | `test_cycle_trace_parses_and_keeps_inputs_observed_split`（断言两侧非空且集合不相交） |
| 6 CycleTrace 独立归档 | `test_recorders_attach_two_independent_artifacts` |
| 7 分别解析失败时状态正确 | `test_cycle_trace_parse_failure_does_not_veto_failure_window`、`test_failure_window_parse_failure_does_not_veto_cycle_trace`、`test_invalid_evidence_is_not_reported_as_absent` |
| 8 Debug Context 能拿到 CycleTrace | `test_public_debug_view_receives_both_records`、`test_*_enhanced_cycle_trace_reaches_debug_context`（v2 强制验收） |
| 9 FailureWindow 缺失不丢 CycleTrace | `test_trace_only_run_does_not_lose_trace_when_window_absent` |
| 10 CycleTrace 缺失不被伪装成窗口缺失 | `test_both_absent_states_are_named_per_contract`、`test_mixed_states_do_not_cross_contaminate` |
| 11 普通 Cocotb 执行不受影响 | `test_plain_cocotb_run_is_unaffected` |
| 12 APB/AXI-Lite/FIFO 增强场景 | `test_fifo_/test_apb_/test_axi_lite_enhanced_cycle_trace_reaches_debug_context` |
| 13 历史 Artifact 无需迁移 | `test_prechange_evidence_payload_needs_no_migration`、`test_real_historical_report_still_loads`（读真实 `artifacts/v2-20261123T031902Z-1961ef7a` 报告）、`test_write_and_read_side_evidence_models_stay_same_generation` |
| 14 不产生 VCD 时间定位声明 | `test_no_waveform_time_claim_anywhere`（凡含"时间"的行必须带否定/限定） |

### 六、回归（五类口径）与 HEAD 基线对照

| 命令 | 本轮 | HEAD 基线（`ff774d4` 导出副本） |
|---|---|---|
| `pytest tests/unit -q` | **3 failed / 3232 passed**，141.47s | 失败子集 **3 failed / 43 passed**（nodeid 与原因完全一致） |
| `pytest tests/integration/test_failure_evidence_split.py -q` | **12 passed**，366.85s | 文件不存在（本轮新增） |
| 既有 Verilator 集成 4 文件（`test_fifo_simulation` / `test_workflow_verilator` / `test_llm_debug_regression` / `test_coverage_real`） | **3 failed / 22 passed**，787.16s | 失败子集 **3 failed**（同一 nodeid、同一 reason） |
| `uvx ruff@0.17.5 check app tests` | All checks passed | — |
| 前端 `npm test` / `typecheck` / `build` | **未跑**：本轮 diff 不含 `web/` 任何文件 | — |

失败口径：失败文件 **5**（单元 `test_db_profiles.py`/`test_legacy_history_api_v3.py`/`test_serve_web.py` + 集成 `test_fifo_simulation.py`/`test_coverage_real.py`）/ 失败用例 **6** / 跨批次重复 **0** / HEAD 基线失败 **6** / **本次新增失败 0**。其中集成 3 条单列为环境类：`ISOLATION_UNAVAILABLE: EDA_DOCKER_IMAGE 未配置`（HEAD 同样 3 条），与本轮改动无关。单元 3 条为 `DID NOT RAISE` / 配置断言类，调用链落在 `platform_db.py`、`unified_artifacts.py`、`serve_web.py`，与本轮 13 个文件无交集。

### 七、只记录不修复

1. v2 调试上下文只消费 `evidences[0]`；`additional_suites` 里的 CycleTrace 不进调试输入（本轮不扩大范围）。
2. `evidence_status` 只对新回归批次产出；历史 `runs/regression.db` 记录没有该 Artifact（按要求不做迁移）。
3. 两套 cycle 计数器仍然不同源（设计如此），报告与渲染都显式标注"测试侧序号、未映射到波形时间"。
4. 取证脚本与 HEAD 导出副本留在 `scratch/`（`scratch/head-baseline/` + `scratch/tools/head_baseline.tar`，各约 17 MB），其中 `.env` 副本已删除。

### 八、边界与复现

```bash
wsl -d Ubuntu && cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
/home/aw/.venvs/cda/bin/python -m pytest tests/unit -q
/home/aw/.venvs/cda/bin/python -m pytest tests/integration/test_failure_evidence_split.py -q
/home/aw/.venvs/cda/bin/python -m pytest tests/unit/test_failure_evidence_states.py tests/unit/test_cocotb_runner.py -q
/home/aw/.local/bin/uvx ruff@0.17.5 check app tests
# HEAD 基线（只读导出，不动工作树）
git archive --format=tar --output=scratch/tools/head_baseline.tar HEAD
wsl -d Ubuntu --cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/head-baseline \
  /home/aw/.venvs/cda/bin/python -m pytest tests/unit/test_db_profiles.py \
  tests/unit/test_legacy_history_api_v3.py tests/unit/test_serve_web.py -q
```

取证脚本：`scratch/tools/fw_exp_chain.py`（真实 v2 链路，可选输出文件）、`scratch/tools/fw_probe_dual.py`（双记录器同跑）、`scratch/tools/fw_probe_versions.py`（多版本 Artifact 重复取回稳定性）。
