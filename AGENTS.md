# AGENTS.md（常驻规则）

> 本文件是 ChipDesign Agent 项目的常驻规则，每次会话开始必须完整读取。
> 配合 `PROGRESS.md`（进度）、`COMPAT.md`（版本锁定）、`BLOCKERS.md`（阻塞）一起使用。

## 项目目标

基于 LangGraph 的芯片 RTL 设计与验证 Agent：自然语言需求 → 结构化 Specification → SystemVerilog RTL → Cocotb 测试 → Verilator 真实仿真 → 失败时自动 Debug 并回归 → 输出已验证工程。

## 红线（任何情况不得违反）

1. 不伪造仿真结果。PASS 必须来自真实执行产生的 Cocotb 结果文件（results.xml），且 tests、failures 数量与预期一致；仅凭退出码 0 不算 PASS。
2. 工具缺失、许可证不可用时，返回 NOT_INSTALLED / LICENSE_UNAVAILABLE / UNSUPPORTED，绝不假装成功。
3. 禁止 TODO、pass、伪代码代替核心实现。
4. 禁止通过修改测试或 Reference Model 来掩盖 RTL 缺陷。Debug 阶段若测试文件 checksum 变化，视为失败。
5. 禁止 shell=True；所有进程用参数数组，命令走白名单（含 make 调用）；LLM 不能构造任意命令。
6. 不覆盖已有用户文件；开始前先检查工作区。失败版本保留，不覆盖历史。
7. 不硬编码 API Key、许可证地址、厂商安装路径。支持环境变量或管理员配置中心；Secret 后端加密存储，API 仅返回脱敏投影，日志不得泄露。加密主密钥由部署环境提供，不通过普通 API 管理。
8. **覆盖率、变异得分、形式证明结论、面积/时序数据只能来自工具生成的报告文件**（`coverage.dat` / `verilator_coverage` 输出 / `sby` 的 `status` 与 `engine_0/logfile.txt` / OpenROAD `report_*.rpt`）。禁止修改覆盖率排除项、删除或弱化断言、放宽 `sby` 参数（如把 `prove` 降级为 `bmc` 后仍报 prove 通过）、剔除失败用例来刷数字；任何此类改动必须在 `PROGRESS.md` 说明理由并重跑基线。
9. 形式验证、静态检查、后端流程的 PASS **不得替代仿真 PASS**。`sby` PASS 仅表示在给定约束与深度内无反例；交付门槛仍是真实 `results.xml`。两类证据分别归档，不得互相顶替。

## 架构约束

- Main Graph + 三个子图（RTL Design / Verification / Debug）+ 确定性工具层。禁止多 Agent 自由对话代替工作流。
- EDA 逻辑只在 `app/tools/eda/`，不得写进 LangGraph Node；业务逻辑不得写进 API Controller。
- State 只存结构化小数据。RTL、日志、波形用 `ArtifactRef(uri, version, checksum)` 引用，字段如 `rtl_files` 是 ArtifactRef 列表，不是文件内容。
- 节点只返回要更新的字段；`artifacts` 和历史记录使用 reducer（追加）。
- 使用当前稳定的 LangGraph / LangChain API，不用已弃用接口。
- 受管容器默认最多同时存在 3 个（`CDA_SANDBOX_MAX_CONTAINERS`，硬上限 32）：创建前先回收已退出容器，达上限拒绝创建；禁止无上限地起临时容器，遗留容器统一用 `scripts/reclaim_containers.py` 回收。
- LLM 输出一律用 Pydantic Structured Output 校验；校验失败有限次重试。
- LLM 模式由环境变量 `LLM_MODE=live|record|replay` 控制：replay 读取已录制的响应，保证无 API Key 时也能跑 CI。

## 工程规范

类型注解；统一异常类型；统一日志格式并带 run_id；所有 Artifact 有 version + checksum；核心模块有单元测试，关键流程有集成测试；README 含安装、配置、运行、故障排查。

## 工作规则

- Feature-First / Implementation-First：环境就绪不是功能开发前置条件。阻塞分为 Implementation Blocker（实现缺口）、Environment Blocker（阻碍真实运行）与 External Dependency（凭据、许可、外部节点）；只有安全、数据完整性、核心架构问题允许停止对应危险任务。
- 可自主检查 Docker/WSL/宿主、拉取公开镜像、构建 EDA 镜像、安装无需人工授权的依赖；锁文件必须来自真实解析和 wheel 哈希。网络不可用时继续离线实现。sudo/管理员权限/外部授权操作须说明命令及影响，不得绕过权限控制。
- 缺少工具、IdP、API 端点或商业许可证时，仍实现配置、Adapter、生命周期、前端和错误路径；未真实执行不得标为成功。四样本全 Live、商业 EDA 实跑不作为本轮开发门槛。
- 每个 Phase 完成后运行测试并把结果写进 `PROGRESS.md`（完成项、未完成项、命令、通过情况）。
- 遇错先自己定位修复；同一问题连续失败 3 次，写入 `BLOCKERS.md` 并先做其他不受阻的工作。
- 缺少 API Key、商业 EDA、Docker 时，明确指出缺失项，改走降级路径（replay 模式 / 接口加未配置状态 / 本地受限执行，并在结果里标注 `isolation: none`）。
- 依赖版本以 Phase 0 的探测结果为准，写入 `COMPAT.md`，并生成锁定文件。

## FIFO Golden 语义（固定，Agent 不得自行更改）

参数：DATA_WIDTH=8，DEPTH=16（必须为 2 的幂）；端口 clk、rst、wr_en、rd_en、din[7:0]、dout[7:0]、full、empty；同步高有效复位。

- 内部：读/写指针 4 位，count 5 位；`full = (count == DEPTH)`，`empty = (count == 0)`，由 count 寄存器直接产生。
- dout 为寄存器输出（非 FWFT）：在时钟沿，若读被接受，dout 在该沿后更新为被读出的数据；否则保持原值。
- 写被接受条件：`wr_en && !full`（满时写入被忽略，不覆盖、不报错）。
- 读被接受条件：`rd_en && !empty`（空时读取被忽略，dout 保持不变）。
- 同周期读写：
  - 非空非满：读写都发生，count 不变。
  - 空：只写发生，读被忽略。
  - 满：只读发生，写被忽略。
- 复位：rst=1 的时钟沿后，指针、count 清零，dout=0，empty=1，full=0；复位优先于读写。

这些语义必须原样写入 Specification 的 `functional_requirements` 与 `corner_cases`，Reference Model 按此独立实现（不得参考 RTL 代码）。

## 分阶段执行约定

| Phase | 主题 | 优先级 |
|---|---|---|
| 0 | 环境探测与计划 | P0 |
| 1 | 基础工程（模型 / State / Adapter / 执行器 / Artifact） | P0 |
| 2 | FIFO 确定性仿真（不调用 LLM） | P0 |
| 3 | LangGraph 工作流 | P0 |
| 4 | LLM 集成（record/replay） | P0 |
| 5 | 自动 Debug（4 个固定 Bug 样本） | P0 |
| 6 | API 与 Docker Sandbox | P1 |
| 7 | MySQL / MinIO / 商业 EDA 扩展 | P2 |

### 第五部分：扩展阶段（详见 `docs/plan-extended-phases.md`）

| Phase | 主题 | 优先级 |
|---|---|---|
| 8 | 覆盖率闭环 + 变异测试 | P0 |
| 9 | SVA 与 SymbiYosys 形式验证 | P0 |
| 10 | 设计阶梯（异步 FIFO → APB → UART/SPI → AXI-Lite） | P1 |
| 11 | 波形感知调试与回归管理 | P1 |
| 12 | 开源后端演示链路（**演示级，非签核**，输出必须带 `signoff: false`） | P2 |

Phase 8–12 的详细规格、交付物与逐条验收标准见 `docs/plan-extended-phases.md`。
Phase 9（sby 求解器）与 Phase 12（OpenROAD ↔ PDK）**不在文档中写死版本**：每个 Phase 开头先做环境探测，把真实输出写入 `COMPAT.md` 对应小节后再锁定组合；探测失败返回 `NOT_INSTALLED` / `UNSUPPORTED`，不得跳过即通过。

每个 Phase 在新会话中执行，结束必须更新 `PROGRESS.md`；最终验收报告 `ACCEPTANCE_REPORT.md` 单独一个会话生成，数据只能来自实际执行记录。
