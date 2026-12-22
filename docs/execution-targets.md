# 执行目标（仿真器 profile × 执行后端）

阶段 E / Phase 13 的实现说明与对外契约。本文只描述**已落地**的行为；
结论一律来自真实执行产生的文件，声明、传输成功与退出码都不构成 PASS。

## 1. 术语与不变量

- **ExecutionTarget** = `SimulatorProfile` × `BackendKind`，外部标识是
  `<profile_id>@<backend>`（例：`verilator@local_process`、`vcs-experimental@mcp`）。
- **BackendKind** ∈ `local_process` | `docker` | `mcp`；默认
  `verilator@local_process`，与阶段 E 之前的行为逐字节一致。
- 省略 `execution_target` 时按默认目标执行；显式给出必须是
  `/v2/capabilities` 已声明且 `available=true` 的组合，否则 422 / `UNSUPPORTED`。
- 请求体永远不能携带 argv、make 参数、许可证路径或端点地址；这些只来自
  服务端静态声明与部署环境变量。

## 2. 仿真器声明（`app/tools/eda/profiles.py`）

| profile_id | simulator | 本地可执行 | 波形 | 覆盖率 | 说明 |
|---|---|---|---|---|---|
| `verilator` | verilator | 是 | `vcd` | 是 | 默认；`EXTRA_ARGS += --timing` |
| `icarus` | icarus | 是 | 无 | 否 | `COMPILE_ARGS += -g2012`；波形/覆盖率未接通 |
| `questa-experimental` | questa | 否 | 无 | 否 | 仅外部 MCP 后端 |
| `vcs-experimental` | vcs | 否 | 无 | 否 | 仅外部 MCP 后端 |
| `xcelium-experimental` | xcelium | 否 | 无 | 否 | 仅外部 MCP 后端 |

规则：

- profile 只能来自 `BUILTIN_PROFILES`，未登记 id 一律 `UNSUPPORTED`，不回落默认。
- `profile.identity()` / `digest()` 覆盖版本、仿真器、波形、覆盖率与三类 make
  参数；任何参数变化都会改变身份，从而改变构建与运行记录。
- `render_profile_mk()` 是唯一写 `profile.mk` 的入口，每个 token 都过
  `MAKE_TOKEN_PATTERN` 白名单。
- `ensure_capabilities()` 在请求超出 profile 声明（如 `icarus` + `vcd`）时直接
  拒绝，不做静默降级。

## 3. 注入层（`simulation.mk` / `profile.mk`）

- `app/tools/eda/simulation.mk` 保留 `SIM ?= verilator` 作为历史默认值，并在
  `CDA_PROFILE_MK` 非空时 `-include` 服务端写入的 `profile.mk`；
  `examples/common.mk` 也不接受请求体传入的 make 参数。
- **版本化 bundle 路径**（`make.bundle_sim`）：`CocotbRunner` 先在运行工作区写
  `profile.mk`，再把它作为位置参数 `CDA_PROFILE_MK=<path>` 传给 make；
  缺 `profile.mk` 直接拒绝，不会暗暗按默认配方跑。
- **注册 RTL 路径**（`make.run`）：不生成 `profile.mk`，只通过环境变量
  `SIM=<profile.simulator>` 选择仿真器，其余参数仍是 `simulation.mk` 的默认值；
  这条路径的编命令仍被白名单与归档校验覆盖。
- `build_key`：非默认 profile 会把 `profile.identity()` 写进构建键，
  默认 `verilator` 保持历史键（与阶段 E 之前同字节），profile 变化不会复用
  旧编译产物。
- 请求体里的 `trace_format`、`coverage` 先经 `ensure_capabilities()` 校验，
  再由 profile 决定最终传给 make 的参数。

## 4. 后端可用性（`app/tools/eda/backends.py`）

`_unavailable_reason()` 的判定顺序：

1. `experimental` profile 且后端不是 `mcp` → 不可用（实验 profile 只能走外部桥）。
2. `local_process` → 仅 `LOCAL_SIMULATORS`（verilator / icarus）可用。
3. `docker` → 需要 profile 可本地执行，且部署方显式设置 `CDA_DOCKER_TARGET=1`；
   运行装配时还要求执行器真的启用 docker 隔离，否则 `UNSUPPORTED`（见 §9）。
4. `mcp` → 需要 `CDA_MCP_ENDPOINT_ID` 与 `CDA_MCP_ENDPOINT_URI` 同时具备。

环境变量（全部可选，缺省即"未配置"，不抛错）：

| 变量 | 语义 |
|---|---|
| `CDA_MCP_ENDPOINT_ID` | 端点 id，1..64 位小写标识符；写进执行记录 |
| `CDA_MCP_ENDPOINT_URI` | 桥入口 URL；禁止 userinfo / query / fragment |
| `CDA_MCP_ALLOWED_HOSTS` | 逗号分隔的额外允许主机（默认只允许 URI 自身主机） |
| `CDA_MCP_ALLOW_PRIVATE` | 允许解析到私网地址（默认不允许） |
| `CDA_MCP_SECRET_REF` | 从服务端密钥库取 Bearer 的引用名，不写明文 |
| `CDA_DOCKER_TARGET` | `1` 时把 `docker` 组合标记为可用 |

## 5. MCP 桥契约（`app/tools/eda/mcp_backend.py`）

请求（`POST`，`application/json`，`McpSimulationRequest`，`extra="forbid"`）：

```json
{
  "schema_version": 1,
  "operation": "simulate",
  "design": "fifo",
  "top": "fifo",
  "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
  "entry_file": "fifo.sv",
  "files": [{"path": "fifo.sv", "text": "module fifo(...); ..."}],
  "verification_package": "enhanced-v1",
  "verification_digest": "sha256:...",
  "suite": "fifo_tb_hidden",
  "visibility": "hidden",
  "seed": 20261112,
  "timeout_s": 1800,
  "trace_format": "none",
  "bundle_digest": "sha256:...",
  "expected_tests": 7,
  "simulator": "vcs"
}
```

- 只有**候选工程**随请求发出；隐藏测试文本与验证包文件永不离开服务器，桥按
  `verification_digest` 自行挂载同一份验证包。
- 请求体上限 8 MiB（`MAX_REQUEST_BYTES`），超限直接拒绝。

响应（`McpSimulationResponse`）：

| 字段 | 必需 | 语义 |
|---|---|---|
| `schema_version` | 是 | 必须为 `1` |
| `results_xml` | 是 | 原生 JUnit XML 文本，≤ 1 MiB；缺省或超过即判未校验 |
| `bundle_digest` | 是（回显） | 必须与请求的工程指纹逐字节相同 |
| `verification_digest` | 是（回显） | 必须与本次验证包指纹相同 |
| `stdout` / `stderr` | 否 | ≤ 64 KiB，落 LOG Artifact 供人读 |
| `exit_code` | 否 | 仅记录，不参与判定 |
| `duration_s` | 否 | 仅记录 |
| `simulator_version` | 否 | 写进 `run_configuration.external_backend` |
| `status` | 否 | 仅记录；`PASS` 不产生任何结论 |

传输层复用 `ProtocolGateway`：令牌桶、断路器、SSRF 守卫（
`BridgeHttpTransport` 构造期 `EndpointPolicy.check_url`，发请求前
`check_resolved`）、不跟随重定向、响应上限 1 MiB、单次超时 ≤ 120 s
（请求里的 `timeout_s` 会被夹到该上限）。

## 6. 判定矩阵

| 外部桥返回 | 判定 | 依据 |
|---|---|---|
| 可解析 `results.xml`，用例全通过且计数匹配预期 | 正常 PASSED | `assess_results_xml` 真实计数 |
| 可解析 `results.xml`，有用例失败 | 正常 FAILED | 同上（有效结论） |
| 缺 `results_xml` / XML 截断 / 无 `testcase` / 声明计数矛盾 | `EXTERNAL_REPORT_UNVERIFIED`（502） | 红线 1：不得算通过 |
| `bundle_digest` 或 `verification_digest` 未回显 / 不匹配 | `EXTERNAL_REPORT_UNVERIFIED` | 跑的不是这次提交 |
| 响应不是 UTF-8 JSON / 字段越界 | `EXTERNAL_REPORT_UNVERIFIED` | 同上 |
| 传输失败 / 端点未批准 / 5xx | `GATEWAY_CALL_FAILED` 等网关错误 | `transported=false` 不构成结论 |
| 请求波形 / 覆盖率 / 断言 / 变异 / 形式 / 综合 / 后端 | `UNSUPPORTED` | 外部后端只回传报告 |
| 无 `bundle` 或无 `verification_digest`（legacy 包） | `UNSUPPORTED` | 身份不可回显 |

归档：

- `results.xml` → `RESULTS_XML`；stdout/stderr → `LOG`；
- 执行记录 `command_key="mcp.simulate"`，`argv=("mcp", endpoint_id, "simulate")`，
  已加入 `ARCHIVED_SIMULATION_ENTRIES` 白名单；
- `run_configuration` 仍是 `schema_version=2`，除既有键外多一段
  `external_backend`（endpoint_id、status、exit_code、duration_s、
  simulator_version、results_checksum、execution_checksum）。

## 7. 请求字段与能力投影

- `POST /v2/runs` 新增可选 `execution_target`，pattern
  `^[a-z][a-z0-9-]{0,31}@[a-z_]{1,16}$`。
- `GET /v2/capabilities` 新增 `execution_targets: ExecutionTargetView[]` 与
  `default_execution_target`；`features.execution_targets=true`。
- `ExecutionTargetView` 含 `target_id`、`profile_id`、`profile_version`、
  `display_name`、`simulator`、`backend`、`experimental`、`available`、
  `unavailable_reason`、`trace_formats`、`coverage`、常量 `signoff: false`。
- 运行记录 `environment` 新增 `execution_target`、`simulator_profile`、
  `simulator_profile_version`、`eda_backend`；`backend_type` 只有
  `builtin` | `external`（对外投影白名单同名字段）。
- 续跑 / rerun 继承 base run 的 `execution_target`，可用新值覆盖。

## 8. 前端

- **New Run → Advanced options → Execution target**：列出声明项，"Server
  default (<id>)" 是空值，不写进请求；不可用项置灰并带原因。
- **Settings → Execution targets**：只读表格（target / simulator / backend /
  声明状态 / 备注），不显示任何"通过"字样，并明示声明不等于安装探测或签核。
- 客户端提前拦截与服务端同源：未声明、不可用、外部后端 + 本地专属阶段都会在
  提交前报错；服务端仍然是唯一可信边界。

## 9. 已知边界

### 9.1 统一 Run 的远端 Cocotb 发布路径

统一 Run 的远端分支只接受冻结工作流中固定版本的 Provider 仿真合同，且 parser 必须为
`cocotb-results-xml`。Worker 以统一 Run 的阶段 Attempt 作为幂等身份提交 RTL、冻结验证包摘要和
预期测试数；远端账本记录 submit / query / collect 回执。隐藏测试仍由远端桥按摘要挂载，不随请求发送。

Worker 只收集 `results.xml`，对象存储保留其 UTF-8 原文。统一发布器对已暂存字节重新解析并核对 testcase
计数，只有真实 XML 全部通过才发布 `cocotb-results` DAG 输出；有效失败 XML 会发布失败阶段并阻止下游，
缺失、损坏或计数不符则拒绝发布。容器退出码或桥侧 PASS 字段不构成仿真结论。

库存备份会把远端执行、租约、typed collect 回执和阶段发布一起对账，并在备份导出及归档校验时再次解析
`results.xml`。目前远端统一 Run 仅支持默认仿真配方；参数覆盖以及 lint、形式、综合、网表等远端阶段仍会
明确阻止，不能因 Provider 声明能力而误判已接通。该路径尚未用真实远端 Provider 实跑验收。

- `docker` 目前只是声明与解析 + 隔离一致性校验：容器内执行仍走既有
  `app/sandbox` 路径；若装配出的执行器不是 docker 隔离，请求 `@docker` 会在
  `build_services()` 直接 `UNSUPPORTED`，不会在宿主执行却记成容器后端。
- 商业仿真器本地执行配方不存在；experimental profile 只能经 MCP 后端，且默认
  不出现在能力视图里（`include_experimental=False`）。
- 旧版 execution-target 外部仿真只归档 `results.xml`，不产生波形、覆盖率、变异、形式、
  综合或后端证据；统一 Run 的 Provider 仿真路径见 §9.1。其余阶段必须留在内置路径，证据分别归档。
- 桥实现的参考代码在 `tests/unit/test_mcp_backend.py`（`ScriptedTransport`），
  不发起真实网络请求。
