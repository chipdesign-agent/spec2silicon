# 仿真器与执行后端硬编码盘点（阶段 E / Phase 13 前置）

- 盘点时间：2026-11-25
- 方法：全仓 `grep`（`SIM`、`verilator`、`TRACE_FORMAT`、`simulator`、`trace_format`、`transport`）+ 逐文件阅读调用链。
- 性质：只读盘点。本文只记录**现状与改点**，不代表任何能力已实现或已通过测试。
- 编号：本轮新规格登记为 **阶段 E / Phase 13**，不改 `docs/plan-extended-phases.md` 中既有的 Phase 8（覆盖率+变异）与 Phase 9（SVA+sby）语义。

## 1. 结论摘要

1. 执行路径只有一条：`cocotb` + `verilator`。仿真器不是"默认值可覆盖"，而是被 `app/tools/eda/simulation.mk` 第 4 行 `SIM := verilator` 无条件赋值覆盖（`:=` 优先于环境变量）。
2. 真正阻止换仿真器的地方只有 3 处（make 配方、runner 参数、环境快照字面量）；其余是 **Verilator 专属语义**：trace 变量、coverage 变量、波形文件名与 media type。
3. `CocotbRunner.simulator` 只是标签：它进入 `SimulationSummary`，但 `_simulate` 的 make positionals 里没有 `SIM=`，所以换这个名字不会换底层。
4. 平台**已经具备** MCP 与该场景需要的传输安全底座：`app/protocols/gateway.py` 的 `Transport` 协议、令牌桶/断路器、`transported` 位与"传输成功不是 PASS"的口径；`ProtocolKind.MCP`；`app/registry/models.py` 的 `Transport.MCP`。E 阶段应复用，不重写。
5. `SimulatorProfile` 与 `EdaBackend` 两个维度在代码、DB 与 `/v2/capabilities` 中都不存在；`platform_runs.environment` 只有 `environment_json` 一个快照列，`simulator` 字段是硬编码字面量。

## 2. 现状调用链

```
POST /api/v2/runs
  └─ V2RunManager.submit
      └─ build_services                    app/workflow/v2/services.py:696
          └─ CocotbRunner(example_dir, design)        ← 未传 simulator
              └─ CocotbSimulation.run                  app/workflow/v2/simulation.py
                  └─ CocotbRunner._run_isolated        app/tools/eda/cocotb_runner.py:397
                      └─ ProcessExecutor.run("make.bundle_sim", positionals)
                          └─ app/tools/eda/simulation.mk
                              └─ cocotb Makefile.sim（SIM=verilator）
                                  └─ results.xml → assess_results_xml → ArtifactStore
```

`environment` 快照另有一处独立探测：`app/api/v2/runner.py:64-91`。

## 3. 硬编码清单

### A. 仿真器选择

| 位置 | 现状 | 影响 | E 阶段动作 |
|---|---|---|---|
| `app/tools/eda/simulation.mk:4` | `SIM := verilator` | 覆盖环境与 make 命令行；唯一硬闸 | 改 `SIM ?= verilator`，并 `-include $(CDA_PROFILE_MK)` 由服务端生成配方 |
| `app/tools/eda/cocotb_runner.py:242` | `simulator: str = "verilator"` | 只写入 summary 标签，不参与执行 | 改为由 profile 决定，并加入 `build_key` 身份 |
| `app/tools/eda/cocotb_runner.py:397-425` | positionals 无 `SIM=` | 即使白名单放开也换不了仿真器 | 通过 profile.mk 注入，不新增任意 argv |
| `app/api/v2/runner.py:86` | `"simulator": "verilator"` 字面量 | 运行记录写死，与真实执行可能不符 | 改为 `key.profile.simulator`，并记录 profile id/version |
| `examples/common.mk:21` | `SIM ?= verilator` | 样例可覆盖（非 bundle 路径） | 保持；bundle 路径以 profile.mk 为准 |

### B. 波形与覆盖率（Verilator 专属语义）

| 位置 | 现状 | 影响 | E 阶段动作 |
|---|---|---|---|
| `simulation.mk:39` | `EXTRA_ARGS += --timing` | Verilator 专属参数写进公共配方 | 移入 verilator profile.mk |
| `simulation.mk:43-50` | `VERILATOR_TRACE` / `--trace-file` / `--trace-fst` | 波形开关绑死 Verilator 变量名 | profile 声明 trace 能力；变量由 profile.mk 提供 |
| `simulation.mk:51-54` | `--coverage-line/--coverage-toggle/+verilator+coverage+file+` | 覆盖率口径与 Verilator 绑定（红线 8：只能来自工具报告） | profile 声明 `coverage: unsupported` 时明确拒绝，不伪造 |
| `cocotb_runner.py:154,280,535` | `WAVEFORM_FILENAME=dump.vcd`、`media_type=application/vcd` | 非 VCD（FST/FSDB/WLF）无法归档 | 波形文件名与 media type 由 profile 声明，仍要求真实非空文件 |
| `app/workflow/v2/contracts.py:17` | `TraceFormat = Literal["none","vcd","fst"]` | 不支持 fst 时在 v2 层直接报错 | 保持 fail-closed；profile 声明支持后再放开 |
| `services.py:657`、`simulation.py:187-194` | fst → `UnsupportedToolError` | 不静默降级（符合红线） | 改为按 profile 能力判定，错误码不变 |

### C. 结果判定与运行记录

| 位置 | 现状 | 与红线关系 |
|---|---|---|
| `cocotb_runner.py:511-526` | 唯一判定入口 `assess_results_xml` → `ArtifactKind.RESULTS_XML` | 红线 1：PASS 只来自真实 results.xml |
| `cocotb_runner.py:355-368` | `build_key(...)` + `run_configuration.json` + `actual_build_environment` | 复用校验依赖 tools/isolation/image |
| `run_record.py:38-39` | `environment` 已注释"含仿真器/镜像/位置"，旧记录为 None | 可直接承载 profile/backend 快照，无需新列即可先落地 |
| `platform_db.py:692-696` | `environment_json` 为 phase4 迁移新增列 | 若需按仿真器筛选再追加显式列 + 迁移 |

### D. 外部后端与传输（已有底座）

| 位置 | 已有能力 | 说明 |
|---|---|---|
| `app/protocols/gateway.py:62-67` | `Transport` 协议（HTTP/MCP/RPC 共用） | 部署层注入，网关不发网络连接 |
| `app/protocols/gateway.py:305-320` | `transported=True` 且明示"不构成 PASS" | 正是外部 EDA 需要的判定口径 |
| `app/protocols/models.py:80-87` | `ProtocolKind.MCP` | 已登记 MCP |
| `app/protocols/models.py:95-121` | `NetworkClass`/`EndpointDenial`（私网、回环、metadata、重绑定） | SSRF 防线已存在 |
| `app/registry/models.py:124-130` | `Transport.MCP/HTTP/RPC` | 注册表已能登记 MCP 条目 |
| `app/runtime/whitelist.py:26-34,158-160` | `BUNDLE_SIM_PATTERN` 逐项枚举、84 个 positionals | 新增 profile 参数必须在此显式登记 |
| `app/settings/` | SecretBox AES-256-GCM、末四位、审计 | MCP 凭据存储可直接复用 |

## 4. 缺口清单（E 阶段要补的）

- **G1 声明层**：无 `SimulatorProfile`（id/版本/SIM/trace/coverage/参数模板），无加载与校验。
- **G2 注入层**：无 `profiles/simulators/*.yaml` → 工作区 `profile.mk` 的生成与字符白名单。
- **G3 白名单**：`BUNDLE_SIM_PATTERN` 未允许 `CDA_PROFILE_MK=`；`make.run` 的 `SIM` env 对 bundle 路径无效。
- **G4 身份**：`build_key` 未含 profile id/version/参数；换仿真器可能命中旧 `sim_build`。
- **G5 后端层**：`CocotbRunner` 直接 new，无 `EdaBackend` 协议（local_process / docker / mcp-bridge）。
- **G6 能力投影**：`/v2/capabilities`（`api/v2/service.py:232-257`）无 execution targets；`tools_status` 固定 `"unknown"`。
- **G7 记录**：`platform_runs` 无 simulator/backend/trust 列；`RunRecord.environment` 的 simulator 为字面量。
- **G8 外部判定**：`ProtocolGateway` 未接 EDA；缺"外部报告（未校验）"终态与 `EXTERNAL_REPORT_UNVERIFIED`。
- **G9 前端**：Settings 无后端卡片，New Run 无执行目标选择；`web/src/api/types.ts:386-387` 只读展示 environment。

## 5. 与红线的映射（改造必须满足）

1. 外部后端返回的 `results.xml` 必须经 `assess_results_xml` 解析；失败/缺失 → `EXTERNAL_REPORT_UNVERIFIED`，不是 PASS。
2. 隐藏测试只在内置沙箱执行；profile/后端不得声明隐藏套件。
3. profile 参数只由服务端白名单生成并写入工作区文件，不进 HTTP 请求体，不拼任意 argv；`shell=False` 不变。
4. profile 声明 `coverage: unsupported` 时不得产出覆盖率数字；不得用外部 JSON `PASS` 替代 results.xml。
5. MCP 响应视为不可信数据，不进入提示词指令；凭据只走密文 + `secret_ref`。

## 6. 本次盘点不做的事

- 不改任何执行路径、`simulation.mk`、白名单或判定逻辑。
- 不声明任何商业仿真器/后端已可用；`verilator` 之外一律待实现。
- 不修改 `docs/plan-extended-phases.md` 的 Phase 8/9 定义。
