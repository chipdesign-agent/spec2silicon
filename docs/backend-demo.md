# 开源后端演示（非签核）

> **当前状态提示（2026-12-13）**：本文的 A–G 演示边界与工具契约仍有效，但文末旧 v2 命令、`/v2/health` 和 8000 拓扑仅是历史记录。旧独立 v2 API 与 `make v2-*` 执行目标已从默认入口下线；当前产品路径为 `/api/v3/*` + Workspace Canvas，`/v2` 与 `/v2/*` 在同源入口固定返回 410 `V2_API_RETIRED`。当前状态以 `PROGRESS.md`「旧 v2 工作流退役」和退役计划为准。

演示级综合 + 后端链路已在真实环境跑通（`cda-eda:phase12-demo`、`ihp-sg13g2`、Docker `--network=none`）：真实版本、镜像 digest、PDK 逐字节来源、每个数值的原始报告行，以及未达成的签核项全部登记在 [`COMPAT.md`](../COMPAT.md) §12；执行记录见 [`PROGRESS.md`](../PROGRESS.md)「Phase 12 真实执行」。下面先给调用用法，再给当时的真实报告字段。`SynthReport` / `BackendReport` 固定 `signoff: false`；所有形式、综合、后端报告的 `simulation_pass` 固定为 false，不能替代真实 Cocotb `results.xml`。

## 隔离与工作区

- `regress`、`run_ladder`、形式、综合、SVG 与后端 CLI 共用 `app/runtime/isolation.py::eda_executor`。默认请求 Docker，网络关闭、限 CPU/内存/进程数、只读仓库，仅当前 `scratch/<run_id>` 可写。
- 不可信输入拿不到隔离即拒绝。新入口即使配置 `EDA_ALLOW_UNSAFE_NONE=1` 也不允许这种降级。可信人工输入可同时指定 `--trusted` 与 `EDA_ISOLATION=none`；报告如实记录 none。`EDA_REQUIRE_DOCKER=1` 禁止本地模式。
- 当前同路径 Linux bind 策略要求从 WSL/Linux 调用 Docker，Windows 原生路径不静默转换或降级。路径不得含空白或逗号。
- 执行前检查磁盘余量；PDK 暂存另计文件预算。运行目录排他创建，不覆盖或清理历史。单个 PDK 文件上限 256 MiB，集合上限 2 GiB；限额不是磁盘配额或空间预留。
- 回归仍为 `--jobs 1`、每 seed 至少三次。`--batch` 汇总不启动 EDA，也不探测 Docker。SQLite 与最终 Artifact 的宿主持久化位置仍是 `runs/` 和 `artifacts/`，工具临时产物只落 scratch。
- E1.7、旧直接 make/benchmark 入口的既有冻结边界没有借本次接线扩大修改。

## 镜像需要重建，版本锁定尚待提供

现有 Dockerfile 原配方只有仿真工具，不能假定旧 `cda-eda:6.8` 具备 Yosys/slang/SBY、OpenROAD、KLayout 或 netlistsvg。本次修改构建配置，不构建、不拉取、不覆盖旧镜像。

新构建采用独立工具包镜像作为只读源层，避免在未探测组合时编造版本或 digest。构建入口强制要求：

| 变量 | 契约 |
|---|---|
| `BASE_IMAGE` | 保留既有固定 Ubuntu digest；替换仍必须带真实 digest |
| `EDA_TOOLS_IMAGE` | `name:固定版本@sha256:真实64位摘要`；禁止裸 tag 与 latest；当前没有虚构默认值 |
| `EDA_TOOLS_MANIFEST_SHA256` | 工具包内 `versions.json` 的真实 SHA256；当前没有默认值 |
| 输出 tag | 默认 `cda-eda:backend-demo`；已存在即拒绝，须选新 tag |

工具包是一个需要另行提供的构建输入，并非本仓库已生成的镜像。它必须面向 Linux/amd64、与基础系统 ABI 匹配，可原样复制 `/opt/eda-tools/`：

- `bin/`：`yosys`、`sby`、`z3`、`openroad`、`klayout`、`node`、`netlistsvg` 及工具子进程依赖；包含 `yosys-smtbmc`、ABC 和可载入的 slang 插件。
- `lib/`：运行依赖；`lib/node_modules/netlistsvg` 包含固定版本的全部 Node 依赖。插件/资源必须可从此固定前缀定位，不依赖源镜像未复制的目录。
- `versions.json`：对象，键为 `yosys/sby/z3/slang/openroad/klayout/netlistsvg`，值为本项目对应版本命令的完整 `stdout + stderr`（比较时去除首尾空白）。不得把标签字符串当实测输出。
- 其他求解器与 yowasp 可一并提供；探测能报告其状态，但当前登记的 SBY 任务仍是 `smtbmc z3`，不会暗中替换引擎。

Dockerfile 以源镜像 digest 固定整个工具包及传递依赖，以清单哈希固定期望版本，并在未来构建时逐项比较真实版本输出。仅比较版本不表示形式/后端组合可用。基础仿真层保留原配方；本次不能宣称整个镜像逐字节可复现。Cocotb 采样器需要的 Pydantic 依赖按当前 `requirements.lock` 钉版本加入。

待授权后，先取得可信工具包与版本清单，再设置上表变量调用 `scripts/docker_build.sh 新标签`。运行时将 `EDA_DOCKER_IMAGE` 指向该新镜像的固定 digest；不要拿历史镜像 ID 冒充新镜像 digest。根 Makefile 的旧测试镜像默认值没有改变，新 EDA 目标需显式覆盖。

## 显式探测与 COMPAT 文本

```bash
python scratch/tools/eda.py probe --template
python scratch/tools/eda.py probe
python scratch/tools/eda.py probe --compat
```

第一条只生成未探测模板，不创建工作区或启动工具。其余两条在选定执行环境中串行探测，记录原始输出与 `OK / NOT_INSTALLED / UNSUPPORTED`，保存 `scratch/<run_id>/environment.json` 及 Artifact。PDK_ROOT 和磁盘是明确标注的宿主文件系统检查，不冒充容器载入兼容性。

`render_compat_sections(report)` 返回 COMPAT §9.5（Phase 9）与 §12（Phase 12）文本，不写文件。没有自动覆盖/追加开关；旧 `--append-compat` CLI 已移除。版本输出截断、为空、超时或无法识别时不报 OK；`boomer` 独立探测，不冒充 Boolector。`combination_verified` 固定 false。

## 综合与电路图

```bash
python scratch/tools/eda.py synth --top fifo --rtl examples/fifo/rtl/fifo.sv
python scratch/tools/eda.py synth --top apb --rtl examples/apb/rtl/apb.sv --svg
python scratch/tools/eda.py synth --top fifo --rtl examples/fifo/rtl/fifo.sv --tool yowasp
make synth EDA_TOP=fifo EDA_DOCKER_IMAGE=已配置的新镜像引用
```

多文件重复 `--rtl`；只接受简单 top 标识符。文件暂存为固定名称，生成受控 `synth.ys`：`read_verilog -sv`、`synth -flatten`、`stat`、`write_verilog`、`write_json`。不接收用户 Yosys 命令片段，不自动发现 include 路径。工具不支持输入 SystemVerilog 子集时返回 UNSUPPORTED 并保留原文。

需要技术映射时提供 `--liberty 实际文件`；流程先载入 Liberty 黑盒端口，再 `dfflibmap/abc`。`cells` 与分类数来自 `stat.rpt`，并与 `netlist.json` 交叉检查；面积若工具未给出则为 null。Yosys 面积标为 `liberty_area_unit`，绝不自行换算 μm²。

已有综合报告可单独导图：

```bash
python scratch/tools/eda.py schematic --synth-report 实际synth_report.json --max-cells 500 --max-bits 20000
```

默认上限为 500 cell、20000 连接/端口位、8 MiB JSON；允许降低或在服务硬上限内调整。超过限制返回 `TOO_LARGE / 过大不渲染`，不启动 netlistsvg；工具缺失为 NOT_INSTALLED。输出 `schematic.svg` 进入独立 scratch，并以 `image/svg+xml` Artifact 登记。

SVG 拒绝实体/外部样式声明、事件、脚本、动画与外部引用。看板应以 `<img>` 加限制性 CSP 呈现，不能把工具产物作为可信 HTML 注入 DOM；当前没有新增看板 API 或前端组件。

## SymbiYosys

```bash
python scratch/tools/formal.py fifo_bmc --probe-first
python scratch/tools/formal.py fifo_prove --environment 实际environment.json
python scratch/tools/formal.py fifo_cover --environment 实际environment.json
python scratch/tools/eda.py formal fifo_all --probe-first
make formal FORMAL_TASK=fifo_all EDA_DOCKER_IMAGE=已配置的新镜像引用
```

没有 `--probe-first` 或 `--environment` 时，返回工具状态 NOT_INSTALLED，不启动 SBY。旧环境报告必须匹配当前 isolation/image；建议运行时使用固定 digest，而非可漂移 tag。版本探测只是启动前条件，真正工具兼容性仍由本次执行决定。

- FIFO 三任务深度保持 bmc=24、prove=32、cover=48；不降级 prove，不删除断言，不改假设。
- 原 `.sby` 原样归档，在 scratch 派生 `checked.sby` 只增加优化前 `write_rtlil assertion_inventory.il`。`cross_check_assertions` 对照有名 SVA 属性与 `$assert/$cover/$check` 单元计数，清单、原始行号与 SVA 引用归档；计数不等于每条属性的证明证据。
- 状态只读 SBY 原生 `status`。接受 `engine_0/logfile.txt`，或 prove 的原生 `logfile_basecase.txt` + `logfile_induction.txt`；不拼造文件。prove 额外要求归纳成功记录；cover 命中数量须与 SVA 覆盖点数量一致。
- 缺失/矛盾状态与日志拒绝结论；工具链启动失败保留执行记录及历史包，不伪造 status。反例/覆盖 trace（VCD/FST/YW/Verilog/SMTC）作为独立 Artifact 并保留原目录归档。
- 五个阶梯设计仍只登记原有 BMC。UART 64 步不是完整帧证明，CDC 数字属性不代表亚稳态证明；新增入口没有扩大这些既有保证。

## PDK 配置与后端

先配置 `PDK_ROOT`，再提供 JSON `--pdk-config`。所有文件名是该根下相对路径；缺文件拒绝，越界拒绝，绝不改 LEF/LIB 让工具凑通。下例仅展示完整字段，尖括号内容必须由实际 PDK 文件替换；不表示已探测 sky130A。

```json
{
  "pdk": "sky130A",
  "liberty": "<实际Liberty相对路径>",
  "tech_lef": "<实际technology LEF相对路径>",
  "cell_lefs": ["<实际标准单元LEF相对路径>"],
  "gds": ["<实际标准单元GDS相对路径>"],
  "layer_map": "<实际KLayout LEFDEF layer map相对路径>",
  "site": "unithd",
  "clock_buffer": "sky130_fd_sc_hd__clkbuf_2",
  "clock_buffers": ["sky130_fd_sc_hd__clkbuf_2", "sky130_fd_sc_hd__clkbuf_4"],
  "signal_layers": "met1-met5",
  "clock_layers": "met1-met5",
  "pin_h_layer": "met3",
  "pin_v_layer": "met2",
  "signal_rc_layer": "met2",
  "clock_rc_layer": "met3",
  "power_net": "VPWR",
  "ground_net": "VGND",
  "power_pin": "VPWR",
  "ground_pin": "VGND"
}
```

站点、单元、层名称也需与所选库实际内容一致。layer map 必须是 LEF/DEF→GDS 映射，不是 `.lyp` 显示颜色文件；它须覆盖实际使用的布线、过孔、引脚层，不能用空映射或过滤层来掩盖缺失。

```bash
python scratch/tools/eda.py backend --pdk-config 实际配置.json --top fifo --rtl examples/fifo/rtl/fifo.sv
python scratch/tools/eda.py backend --pdk-config 实际配置.json --synth-report 实际synth_report.json --clock clk --period-ns 10
make backend PDK_CONFIG=实际配置.json EDA_DOCKER_IMAGE=已配置的新镜像引用
```

不指定综合报告时，先用该 PDK 的 Liberty 综合；复用时要求 Liberty checksum 相同。原始 PDK 文件逐字节暂存、归档，原目录不挂为可写目录。流程为：

1. OpenROAD 载入 LEF/LIB/网表、设置 ns 单位及单时钟/示例 I/O 约束、floorplan；
2. 引脚与单元 placement、CTS、global route、detailed route；
3. 输出 DEF、布局数据库检查点及报告；
4. KLayout 载入 DEF/LEF、合并真实单元 GDS、拒绝缺失空单元、输出并回读 GDS。

OpenROAD 不被假设具备原生 GDS 写出，GDS 由独立白名单 KLayout 步骤生成。阶段标记只在工具完成相应操作后写入 `report_flow.rpt` / `report_gds.rpt`，适配器对照顺序与产物。工具错误、PDK 不匹配、格式不支持保留原始日志；缺指标则为 null 或报告 ERROR，不填零。

26Q4 实测有三处必须按工具真实行为适配，不是可选写法：`remove_from_collection` 已不存在（时钟端口用 `all_inputs -no_clocks` 排除）；`report_design_area` 走 C++ 报告流，Tcl `>` 重定向不生成文件（改用 `utl::redirectFileBegin/End`，面积仍由工具落盘）；`detailed_route` 会对 OpenROAD 自建的 POWER 型常量网报 `DRT-0305` 并要求 "Move to special nets."，`flow.tcl` 按其指示 `setSpecial` 并把 `SPECIAL_NET <name>` 写进 `report_flow.rpt` 留痕——不改 PDK、不放宽 DRC 判定。详见 `COMPAT.md` §12.5。

| 报告字段 | 原始来源 |
|---|---|
| `pdk`、`signoff` | OpenROAD `report_flow.rpt` 的配置标识与非签核声明；不代表兼容性认证 |
| `flow_steps` | `report_flow.rpt` / `report_gds.rpt` 完成标记 + 对应 ODB/DEF/GDS |
| `area_um2` | `report_area.rpt` 的 `report_design_area` 输出及明确 μm² 单位 |
| `wns_ns` | `report_wns.rpt` 的 `report_worst_slack` + `report_flow.rpt` 的 ns 单位；路径明细在 `report_checks.rpt` |
| `drc_violations` | OpenROAD 原生 `-log report_router.rpt` 最后一个详细路由违规计数；细项 `report_drc.rpt` |
| `artifacts` | 版本、checksum、大小与实际文件引用；`evidence` 为原始报告 Artifact + 1-based 行号 + 原文 |

`status=OK` 仅表示此演示流程所需产物、报告与详细路由计数满足适配器条件，不代表 timing closure 或签核。允许如实展示负 WNS；详细路由计数非零报告 ERROR。当前时序来源是全局路由寄生估算，不是签核级提取。

## 未做的签核项

- foundry 认可的全芯片 DRC、LVS、ERC、天线/密度/金属填充签核；详细布线器的零违规不能替代它们；
- PDN、电源网/体偏置完整连接、IR drop、EM、电压域、功耗分析与功耗签核；
- 多角多模式 STA、完整 SDC、hold closure、OCV/AOCV/POCV、SI/串扰、签核寄生提取；
- DFT/scan、CDC/RDC、门级仿真、综合/布局后等价检查；
- 封装、pad、ESD、tap/endcap/seal-ring、宏单元/时钟与制造规则的完整流程；
- PDK/工具版本组合认证、供应链安全复核、可制造性或流片可交付声明。

这些缺项不会通过调整报告字段、移除检查或修改 PDK 来隐藏。完整产品的跨设计 Agent/看板接线、FST 解析等此前边界也不属于本次 A–G 的扩展授权。

## v2 工作流与本演示的边界（第 1–8 项，历史记录）

截至第 8 项，当时仓库新增的是独立 v2 链路的源码与测试定义；上文 A–G 的命令、报告字段与未做签核项均未改动。以下描述保留当时实现边界，不表示这些旧入口当前仍可用。

- 旧入口不变：`make synth` / `make formal` / `make backend` / `make eda-probe` 与 `/runs*` 仍只服务 FIFO 演示；`RunRequest` 默认值（`rtl/fifo.sv`、`spec.yaml`、`expected_tests=7`、`seed=20261112`、`max_retries=2`）保持冻结。
- 当时的新入口：`make v2-run|v2-ladder|v2-report|v2-export|v2-serve`，薄入口脚本 `scratch/tools/workflow_v2.py`，HTTP 前缀 `/v2`（`/v2/health`、`/v2/designs`、`/v2/runs*`、`/v2/regression/*`）。这些旧执行目标与独立 HTTP 入口现已退役；历史 report/export 改用显式 Scope 的中立历史 CLI。
- 配置前置：`CHIPDESIGN_API_TOKEN`（路由鉴权）、`CHIPDESIGN_ARTIFACTS_DIR`、`CHIPDESIGN_V2_STATE_DB`（默认 `runs/v2/api.sqlite3`）、`CHIPDESIGN_V2_MAX_PENDING`（1..64，默认 8）；形式/后端阶段另需 `CDA_V2_FORMAL_ENVIRONMENT`、`CDA_V2_PDK_CONFIG`，声明可信输入须显式 `CDA_V2_EDA_TRUSTED=true`。缺配置时按 `NOT_INSTALLED` / `UNSUPPORTED` / 503 fail-closed 返回，不降级成通过。
- 外部输入缺项（均未产生）：工具包真实版本输出与镜像 digest、`versions.json` 清单哈希、`EDA_TOOLS_IMAGE`、`PDK_ROOT` 与 LEF/Liberty/GDS/layer map、SBY 实际求解输出、六设计阶梯的运行证据（依赖指纹、可见/隐藏计数、形式与后端报告）。
- 证据边界：`SimulationEvidenceV2.passed` 只认 `results.xml` 的 tests/failures/skipped 与预期计数；形式 PASS 只表示给定约束与深度内无反例，仍不替代仿真；`SynthReport` / `BackendReport` 继续固定 `signoff: false`。第 8 项新增的 24 个用例全部是合成 Artifact 与假适配器的契约断言，已于 2026-11-20 获授权后全部通过（22 + 2），但仍不能当作任何工具证据。
