# spec2silicon

**ChipDesign Agent**

基于 **LangGraph** 的芯片 RTL 设计与验证 Agent：自然语言需求 → 结构化 Specification → SystemVerilog RTL → Cocotb 测试 → **Verilator 真实仿真** → 失败时自动 Debug 并回归 → 输出带版本与 checksum 的已验证工程。

核心主张：**不伪造仿真结果**。PASS 必须来自真实执行产生的 `results.xml`，退出码 0 不算 PASS。

---

## 当前状态

独立开源主流程 v2 的第 1–8 项均已实现：`app/workflow/v2/` 的六设计注册表、请求/报告模型、仅存 Artifact 引用的 State、验证依赖清单；`run_workflow_v2` 主图与 design / verification / debug 三个子图（含 v2 提示词、生成器、补丁调试器与仿真服务）；schema 2 的结构化调试上下文与波形证据接线；按三指纹分组裁决的回归服务与 L0–L4 设计阶梯；覆盖率 / 形式 / 综合 / 电路图 / 后端的五类判别式证据与 `eda.py` 阶段门面；`app/tools/eda/bundle.py` 的工具包锁与镜像生产入口；独立 v2 API（`/v2/*`）、CLI、SQLite 状态库、单 worker 有界队列与审计导出；以及 22 例交付门禁用例。旧 E1.7 接口不改。**但这些都是源码与测试定义的实现**：v2 尚未执行过任何真实仿真、形式、后端或模型调用，不能宣称链路已跑通；`COMPAT.md` §13 的工具版本、六设计阶梯证据与 SBY 组合仍全部未登记。用法与边界见下文“独立开源主流程 v2”，实现清单见 `PROGRESS.md` 的“开源主流程 v2 — 第 1–8 项”各节。

本轮 A–G 为确定性 EDA 扩展的实现交付：探测、综合、SVG、形式任务、演示后端及统一隔离入口。用法见下文“形式、综合与演示后端”和 [`docs/backend-demo.md`](docs/backend-demo.md)。新工具组合、PDK 与镜像均待另行授权采集运行证据；下述既有实测数字仅对应各自历史阶段，不适用于这次新增实现。

**Phase 0（环境探测）、Phase 1（基础工程）、Phase 2（FIFO 确定性仿真）、Phase 3（LangGraph 工作流）、Phase 3.5（A–E 加固）、Phase 4（LLM 集成）、Phase 5（自动 Debug）、Phase 5.5（Debug 可信度加固）、Phase 6（API 与 Docker Sandbox）、Phase 6.5（真实容器验证）、Phase 6.6（fail-closed / 压测分层 / INFRA_FAULT）已执行完毕，Verilator + cocotb 真实可跑。**

> Phase 4 的**真实模型链路已跑通**：`LLM_MODE=record` 在真实端点（`https://maas.qianwenaiapi.com/compatible-mode/v1`，
> 模型 `deepseek-v4.1-flash`）生成 Spec + RTL 并落盘，再以 `replay` 回放，两次都得到 `results.xml` 的
> `tests=7 failures=0`，且两次生成的 RTL 逐字节相同。凭据只在本机**仓库外**的配置文件（`CHIPDESIGN_ENV_FILE` 指向，600 权限，不入库），录制文件不入库。
> 详见 [`PROGRESS.md`](PROGRESS.md) “真实模型实测”与 [`BLOCKERS.md`](BLOCKERS.md) BLOCKER-003 解除记录。
>
> Phase 5 的**自动 Debug 已跑通**：4 个固定缺陷样本各自「真实失败 → 模型修复 RTL → 重新 lint + 仿真 →
> `results.xml` 报 `tests=7 failures=0`」，`record` 与 `replay` 各 4/4 通过、每次只重试 1 次，
> 测试文件 checksum 前后逐字节不变。详见 [`PROGRESS.md`](PROGRESS.md) Phase 5 段落。
>
> Phase 5.5 把 Debug 契约从「整模块重写」改成**行级补丁**：模型只交 search/replace，由确定性代码裁决
> （唯一匹配、≤6 块、≤30% 改动、只许改 RTL、接口不变），整模块重写直接判失败。新增 4 个缺陷样本、
> 3 个负例、1 个提示注入样本与隐藏测试集；`out/BENCH_DEBUG.json` 12 次真实运行 `fix_rate=0.889`、
> 负例 3/3、`hidden_overfit=0`，replay 与 live 逐项一致。详见 Phase 5.5 段落。
>
> Phase 6 把同一套工作流包成 HTTP API：`POST /runs` → 轮询 → 下载带 checksum 的工件。
> **Phase 6.5 把 Docker 沙箱从“未验证”变成“有真实容器证据”**：Docker Desktop 4.44.3（Phase 6.5 当时的版本，现已升至 4.99.0）+ WSL2 集成打开后
> `docker info` 退出码 0，`isolation: docker` 下 `/health` 报 `effective=docker`、FIFO 在容器内
> `tests=7 failures=0 skipped=0`；7 类逃逸负例（联网 / 越界写 / 读宿主敏感文件 / 提权 / 资源限制 /
> 挂载范围 / 路径穿越）全部被挡住；源码目录改为**只读挂载**，仅 `examples/<design>/{sim_build,out}` 可写。
> 证据：`out/p65_docker_evidence.log`；BLOCKER-002 已关闭，适用边界见 `docs/security.md` §9。
>
> Phase 6.6 把“引擎可能掉线”当成设计内假设：**不可信输入默认 fail-closed**（拿不到 docker 就 503，不降级）；
> 资源类压测（C-5a/b/c）单独打 `docker_stress` 标记，默认 `pytest` / `make verify` 不跑，改由 `make docker-stress` 执行；
> 基础设施故障用 `INFRA_FAULT` banner + **退出码 69** 与断言失败区分。**BLOCKER-005 已关闭**（2026-11-17，Phase 6.8）：
> Docker Desktop 升级到 **4.99.0**（Engine 29.9.3）后，`make verify` 连续 2 次退出码 0（614s / 620s）、
> `make docker-stress` 连续 **3 轮**全通过且 daemon 不掉线，`monitor.log` 的 hook 错误与 fatal 均为 **0**。
> 可复现镜像（`docker/Dockerfile` + `scripts/docker_build.sh`）已在 Phase 6.7 真实构建，Phase 6.8 重建为
> `cda-eda:6.8`（原 `IMAGE_ID sha256:9e2a3a91…`；2026-11-17 误删后重建为 `sha256:ec23ab19…`，见 `COMPAT.md` §9.1c，层合计约 2.0 GB），基础镜像钉死 digest、micromamba 校验 sha256；
> 容器内 verilator 5.050 / python 3.12.16 / cocotb 2.1.0 / **pip 26.3** 与锁定值一致，非 root（uid 1000），无 neo4j。
> Scout 扫描（2026-11-16，6.7）：**0 Critical / 6 High / 23 Medium / 3 Low**；Phase 6.8 追溯后确认这 6 个 High
> 全部来自 **pip 自带的 vendored 副本**，升级 pip 26.2.2 → 26.3 消除其中 **5 个**（msgpack 1.2.4 / urllib3 2.8.0）。
> **复扫已确认**（2026-11-17，scout v1.28.0）：`cda-eda:6.8` 为 **0C / 1H / 23M / 3L**，唯一 High 是 pip vendored
> `setuptools 70.3.0`（CVE-2025-47273，修复版 78.1.1）→ 显式接受并写明不可达论证；Scout policy 仍 **FAILED（4/7）**、
> health **C（56%）**。不是“无漏洞”结论，详见 `docs/security.md` §8.7 / §8.8。
> 证据：`out/p67_evidence.log`、`out/p68_scout_quickview_utf8.log`、`out/p68_scout_cves_ch_utf8.log`、`out/p68_D_verify.log`、`out/p68_G_verify.log`。

红线：**不伪造仿真结果**。PASS 必须来自真实 `results.xml` 的计数；`LLM_MODE=replay` 的产物在报告里必须标注“非实时推理”。

| 项 | 状态 |
|---|---|
| 目录骨架 | 已建立 |
| 常驻规则 `AGENTS.md` | 已建立（含红线 1–9） |
| 环境探测 `COMPAT.md` | 已写入实测结果 |
| Phase 1 基础工程 | **已完成**：模型 / State / Artifact Store / 命令白名单 / 执行器 / EDA 探测 |
| EDA 工具链 | **已安装**：Verilator 5.050 + cocotb 2.1.0 + GNU Make 4.4.1（免 sudo，见 `BLOCKERS.md` BLOCKER-001 解除记录） |
| Phase 2 FIFO 仿真 | **已完成**：真实 `results.xml` `tests=7 failures=0`；6 个缺陷样本分别产生 4/6/3/5/3/2 failures |
| Phase 3 LangGraph 工作流 | **已完成**：主图 + 三个子图；golden → PASSED，缺陷样本 → FAILED（带失败用例名） |
| Phase 3.5 加固 | **已完成**：节点契约守卫、`max_retries` 真实计数、Checkpoint/幂等/中断验收、`make verify`、严格 CI、波形证据、golden 语义表、E1–E5 前置模块 |
| Phase 4 LLM 集成 | **已完成**：真实模型 record → replay 跑通（`PASSED tests=7 failures=0`，两份 RTL 逐字节相同）；标准库 HTTP 传输（仅 https / 凭据不入日志）、record write-once + replay 指纹校验、`build_llm` 三路装配与 provenance、`LLMDesigner`（`generated/` 版本不覆盖）、prompt_guard 进 spec 节点、`.env` 自动加载 |
| Phase 5 自动 Debug | **已完成**：4 个固定缺陷样本 record / replay 各 4/4「失败 → 模型修复 → 真实回归 PASS」，`debug_retries=1`、测试 checksum 不变；`LLMDebugPolicy`（只改 RTL、write-once、内容相同复用）、失败现场只给结构化事实、缺陷提示注释不进 prompt |
| Phase 5.5 Debug 可信度 | **已完成**：行级补丁契约（`app/agent/patches.py`，9 种拒绝码）、4 个新缺陷样本 + 3 个负例 + 1 个注入样本、隐藏测试集（3 用例）、`bench_debug.py` live/replay 基准、`p55_gate.py` 进 `make verify`；真实运行 12 次 `fix_rate=0.889`（`bug_fwft_dout` 如实 FAILED）、负例 3/3、`hidden_overfit=0` |
| Phase 6 API 与沙箱 | **已完成**：`app/api/*`（service 状态机 + 薄路由）+ `app/runtime/isolation.py`（探测/降级/argv 包装）；65 个新测试（含 2 条 HTTP → 真实仿真 e2e）；真实 uvicorn 冒烟 `PASSED tests=7 failures=0` |
| Phase 6.5 真实 Docker 验证 | **已完成**：`isolation=docker` 下 API 全流程 `PASSED`（`tests=7 failures=0 skipped=0`，`/health effective=docker`）；7 类逃逸负例全被挡住（`CAPEFF=0`、无网络、只读源码、宿主敏感文件不可读、pids/memory/超时生效）；`tests/integration/test_docker_isolation.py` 10 例 `-m docker` 真实执行；BLOCKER-002 关闭（证据 `out/p65_docker_evidence.log`） |
| Phase 6.6 fail-closed 与 CI 抗脆弱 | **已完成**：不可信输入默认要求 docker（`EDA_ALLOW_UNSAFE_NONE=1` 才可显式降级，且标 `unsafe=true`）；`docker_stress` 分层 + `make docker-stress`（实测 `3 passed, 7 deselected in 19.33s`，基线容器不变）；`INFRA_FAULT` → 退出码 69 + `scripts/verify.py` 最多重试 1 次；`docker/Dockerfile` + `scripts/docker_build.sh`（未能构建：Hub 不可达，`BUILD_EXIT=2`）；BLOCKER-005 改为“已定位、缓解中”（8 轮受控复现未复现，置信度中等；**Phase 6.8 已 CLOSED**） |
| Phase 6.7 镜像构建 + Scout + worker fail-closed | **已完成**：`cda-eda:6.7` 真实构建成功（`BUILD_EXIT=0`，`IMAGE_ID sha256:51add3d31c30…`，层合计约 1.5 GB，工具链与锁定值一致、uid=1000、无 neo4j）；新镜像下 `pytest -m docker` **7 passed**、`make fifo-verify` **tests=7 failures=0 skipped=0**、`make docker-stress` **3 passed**（基线容器不变）；Scout **0C/6H/23M/3L**（6 个 High 全在 pip 包且均有修复版本）；worker 侧复探 fail-closed（`FAILED` + `ISOLATION_UNAVAILABLE`，不启动子进程，新增 3 例）。**镜像已被 Phase 6.8 的 `cda-eda:6.8` 取代** |
| Phase 6.8 供应链追溯与 BLOCKER-005 关闭 | **已完成**：定位到 Scout 报的 6 个 High 全部是 **pip vendored 副本**（`import msgpack` / `urllib3` 均 ModuleNotFound，独立 setuptools 已是 84.2.1）；Dockerfile 钉死 `PIP_VERSION=26.3` 后重建 `cda-eda:6.8`（`IMAGE_ID sha256:9e2a3a91…`，vendor msgpack 1.2.4 / urllib3 2.8.0）→ 5/6 已消除，剩 pip vendored `setuptools 70.3.0` 显式接受；新镜像 D 组全绿（`-m docker` 7 passed、`make fifo-verify` tests=7 failures=0、`docker-stress` 3 轮）；Docker Desktop 4.99.0 下 `make verify` 连续 2 次 exit 0 → **BLOCKER-005 关闭**；**复扫完成**：`cda-eda:6.8` **0C / 1H / 23M / 3L**（唯一 High 为 vendored `setuptools 70.3.0`），Scout policy 仍 FAILED（4/7）、health C（56%） |
| 测试 | **单元测试 929 passed, 0 failed**（2026-11-20，`pytest tests/unit`；同日 `ruff check app tests` 与 `make lint` 均 All checks passed）；最近一次含集成的全量执行是 **505 passed, 3 deselected**（2026-11-17 Phase 6.8；3 个 deselected = `docker_stress` 资源类用例）；`pytest tests -q`（278.48s）、`make verify` 连续两次（614s / 620s）均为退出码 0；`make docker-stress` 连跑 3 轮全通过（各 19–21s），daemon 全程健康 |
| Phase 8 覆盖率 | **已封版（覆盖率-only 范围）**：宿主/Docker × 可见/隐藏四组均 line 4/4、toggle 330/330；普通缓存按 none/docker 分区，Runner 与直接 make 的宿主→Docker→宿主回归均不清理构建目录通过。完整 make verify **exit 0 / 1459.682s**：strict 544 passed、3 deselected（既有 docker_stress），FIFO XML 7/0/0，p55 replay 门禁通过；断言与阈值未放宽，详见 PROGRESS Phase 8 |
| Phase 8b 变异测试 | **已完成**：新增 5 个最小设计（counter / traffic_fsm / rr_arbiter / shiftreg / handshake_pipe，可见 7/7/7/6/7 + 隐藏 5/4/4/4/4 全部 `tests/failures=0`）；确定性注入器 7 类算子生成 239 个突变体，检出 201（可见 179 + 仅隐藏 22）、等价 30、编译失败 8，**runnable 口径检出率 87.01%**；`truth.json` 201 个有效缺陷样本、15 个私有突变不入库；docker 抽检 8/8 判定与宿主一致；详见 [`docs/mutation.md`](docs/mutation.md) |
| Phase 9–12 扩展 | 规格见 `docs/plan-extended-phases.md`，既有设计阶梯与回归实现见 `PROGRESS.md`；本轮新增探测、综合、SVG、形式证据检查、非签核后端与 Docker 接线，仅交付实现，不表示阶段验收完成 |
| 独立开源主流程 v2 | 第 1–8 项已实现（未执行）；注册表统一 FIFO 7/3、其余五设计 1/1 的公开/隐藏测试计数，规格行为不可自行扩充；RTL 与验证环境指纹分开，环境身份缺失时不可比较；主图串起 spec → design/lint → visible/hidden → 有界 Debug → finalize，调试上下文按 `public_signals` 过滤并接线波形证据；回归按同一格点的三指纹裁决，漂移即 BLOCKED，基线比较按指纹分类，阶梯只汇总仿真证据且 `signoff=false`；覆盖率/形式/综合/电路图/后端与 FST 未接入时显式拒绝；第 5–8 项补齐五类 EDA 证据接线、工具包锁与镜像生产入口、v2 API/CLI/导出与交付门禁。八项均为实现交付，尚未执行真实仿真、形式或后端 |

详细结论见 [`COMPAT.md`](COMPAT.md)、[`PROGRESS.md`](PROGRESS.md)、[`BLOCKERS.md`](BLOCKERS.md)。

---

## 目录结构

```
chipdesign-agent/
├── AGENTS.md              # 常驻规则（每个会话必读）
├── COMPAT.md              # 环境探测与版本锁定
├── PROGRESS.md            # 各 Phase 进度与命令记录
├── BLOCKERS.md            # 阻塞项与解除条件
├── app/
│   ├── graph/             # Main Graph + 三个子图（RTL Design / Verification / Debug）
│   ├── workflow/v2/       # 独立 v2 契约、设计注册、依赖快照、仿真服务、主图与三子图（未执行）
│   ├── agent/             # LLM 客户端、prompts、各类 Generator
│   ├── tools/eda/         # Verilator / Icarus / Questa / VCS / Yosys 适配器与 Registry
│   ├── runtime/           # 进程执行器、Docker sandbox
│   ├── storage/           # Artifact Manager、MinIO
│   ├── persistence/       # MySQL 读写层
│   ├── models/            # Pydantic 模型与状态枚举
│   └── api/               # FastAPI 路由
├── examples/<design>/     # 6 个设计：fifo（golden）+ counter / traffic_fsm / rr_arbiter / shiftreg / handshake_pipe
├── bench/mutants/         # Phase 8b 突变注入器、战役驱动、truth.json、私有突变（gitignore）
├── tests/                 # unit / integration / e2e（integration 里 docker_stress = 资源类压测）
├── scripts/               # 探测/安装、run_workflow / run_debug_samples / bench_debug / p55_gate / verify.py / docker_build.sh
├── docker/                # Dockerfile（固定 digest + 固定版本工具链，非 root）
└── docs/
    ├── security.md               # 安全模型（隔离、API 信任边界、未覆盖项）
    ├── coverage.md               # Phase 8 覆盖率口径与工具行为
    ├── mutation.md               # Phase 8b 变异算子、检出率口径与局限
    └── plan-extended-phases.md   # 第五部分：Phase 8–12 规范与验收标准
```

---

## 独立覆盖率（Phase 8）

```bash
export CHIPDESIGN_ENV_FILE=''  # 本阶段不加载凭据，不调用 LLM
export PATH="$HOME/.local/eda/bin:$PATH"
make -C examples/fifo coverage
~/.venvs/cda/bin/python scripts/run_coverage.py --expected-tests 7 --isolation none
EDA_DOCKER_IMAGE=cda-eda:6.8 ~/.venvs/cda/bin/python scripts/run_coverage.py \
  --expected-tests 3 --testbench verification_hidden/fifo_hidden_test.py --isolation docker
```

覆盖率编译与报告在独立 `examples/fifo/out/coverage/` 新目录，普通 sim/verify 构建不串用。
普通缓存按实际执行环境放在 `examples/fifo/sim_build/{none,docker}/<tag>/`；
Runner 显式传模式，直接 make 按 Docker `/.dockerenv` 标记选择，宿主/Docker 顺序切换不需要清理构建目录。
结果 XML 仍在 `examples/fifo/out/<tag>/results.xml`；同一 tag 并发运行未隔离，同一模式换工具链仍可能需要重建。
`bench_debug.py --with-coverage` 默认关闭；`--line-min` / `--toggle-min` 仅在覆盖率 CLI 显式给出时检查，
没有默认门槛，不改变修复判据。100% 行/翻转不代表功能正确，也不能替代隐藏测试。

完整参数、真实 fixture、报告解析口径、错误码、FIFO 四组数字及局限见 [docs/coverage.md](docs/coverage.md)。

证据统一保存在 `out/p8_evidence.log`；47 文件保护快照 `changed=[]`，本轮未改样本、提示词、30% 阈值、补丁契约、C-1..C-7 或隐藏测试。
首次 `make verify` 因普通宿主/Docker 缓存共用失败（exit 2），原始证据保留。
按模式分目录修复后，完整复验 **exit 0**：strict 544 passed / 3 deselected、FIFO XML 7/0/0、p55 门禁通过。
Phase 8 按覆盖率-only 范围封版；未实施旧计划的变异测试。本轮未跑 docker_stress；
p55 内部 bench 的既有 FWFT 样本仍未修复，门禁通过不表示全部模型样本修复成功。

---

## 变异测试与最小设计集（Phase 8b）

Phase 8 的覆盖率只衡量「代码是否被执行」，FIFO 4 行 100% 没有区分度；Phase 8b 因此改用
**突变检出率**作主指标，覆盖率只作参考值，不设默认阈值。

```bash
export CHIPDESIGN_ENV_FILE=''          # 本阶段不加载凭据，不调用 LLM
export PATH="$HOME/.local/eda/bin:$PATH"

# 5 个最小设计的可见 + 隐藏仿真（每个设计 7-8s）
make -C examples/counter verify
make -C examples/counter verify TEST_MODULE=counter_hidden_test \
  VERIF_DIR=$PWD/examples/counter/verification_hidden EXPECTED_TESTS=5

# 突变战役：239 个突变体，每个真编译 + 真仿真（默认 8 并发，约 3 分钟）
make mutants PYTHON=$HOME/.venvs/cda/bin/python

# 沙箱抽检：cda-eda:6.8 内重跑判定并与宿主对比
EDA_DOCKER_IMAGE=cda-eda:6.8 make mutants-docker
```

| 设计 | 语义 | 可见 / 隐藏测试 |
|---|---|---|
| `counter` | 8 位计数器（load 优先、0xFF 回绕、prev_count 顺序敏感） | 7 / 5 |
| `traffic_fsm` | 红绿灯 FSM（hold 计数、prev_state 顺序敏感） | 7 / 4 |
| `rr_arbiter` | 4 路 round-robin 仲裁（单热 grant、指针轮转） | 7 / 4 |
| `shiftreg` | 8 位左移寄存器（load 优先、sin 串入） | 6 / 4 |
| `handshake_pipe` | 两槽位 valid/ready 流水线（in_ready 组合依赖本拍 out_ready） | 7 / 4 |

实测（seed=20261112，宿主 none 隔离，`make mutants` exit 0 / 197s）：
生成 239、检出 201（可见 179 + 仅隐藏 22）、等价 30、编译失败 8，
**runnable 口径检出率 0.8701**；`bench/mutants/truth.json` 收 201 个有效缺陷样本（含 bug 行号、
算子、设计、检出方），`bench/mutants/private/` 的 15 个私有突变已 gitignore、不入库。

`make mutants` **故意不挂进 `make verify`**：每个突变体都要真实编译 + 仿真一次。
算子定义、判定口径、覆盖率参考值与局限（等价突变只能判「双通过」、语料内检出率恒 100% 等）
见 [`docs/mutation.md`](docs/mutation.md)；证据统一保存在 `out/p8b_evidence.log`。


## 形式、综合与演示后端（仅实现，非签核）

以下是获授权后在 WSL/Linux 仓库根目录使用的入口，不是执行记录。完整 PDK 配置、工具包约定、报告来源和未做签核项见 [`docs/backend-demo.md`](docs/backend-demo.md)。

镜像需要重建：旧 `cda-eda:6.8` 不可被假定具有新增工具。`docker/Dockerfile` 与 `scripts/docker_build.sh` 要求提供真实 `EDA_TOOLS_IMAGE=name:固定版本@sha256:真实摘要` 和 `EDA_TOOLS_MANIFEST_SHA256`；这些锁定值当前尚未提供，不构建、不拉取。新输出默认 tag 为 `cda-eda:backend-demo`，已有 tag 拒绝覆盖。工具包现在有仓库内的生产入口：`docker/tools/Dockerfile` 加 `scripts/docker_build_tools.sh <新tag>`，唯一输入是锁文件，仓库不附带可用锁；字段约定与未做项见 [`docs/toolchain-bundle.md`](docs/toolchain-bundle.md)。未来运行前应将 `EDA_DOCKER_IMAGE` 指向实际新镜像的固定 digest。

```bash
# 只输出未探测模板，不创建工作区或启动工具
python scratch/tools/eda.py probe --template

# 以下命令会运行工具，须先取得执行授权并配置镜像
python scratch/tools/eda.py probe --compat
python scratch/tools/eda.py synth --top fifo --rtl examples/fifo/rtl/fifo.sv --svg
python scratch/tools/formal.py fifo_bmc --probe-first
python scratch/tools/eda.py formal fifo_all --probe-first
python scratch/tools/eda.py backend --pdk-config 实际PDK配置.json --top fifo --rtl examples/fifo/rtl/fifo.sv
```

- 探测保存结构化状态与原始版本输出；`--compat` 仅向 stdout 输出 COMPAT §9.5 / §12 文本，不自动写文件。工具缺失为 NOT_INSTALLED，不支持为 UNSUPPORTED。
- 综合支持参数化 `--top`、重复 `--rtl`、`--tool yowasp` 备选与 `--liberty` 技术映射；统计从 `stat.rpt` 读取并与 JSON 网表核对。缺面积保持 null，不把 Liberty 面积单位换成 μm²。
- SVG 默认限 500 cell / 20000 连接与端口位；超限返回 `TOO_LARGE / 过大不渲染`，输出使用版本化 Artifact。已有综合报告可用 `schematic --synth-report 实际synth_report.json` 单独导图。
- 形式入口支持 `fifo_bmc / fifo_prove / fifo_cover / fifo_all`。需显式 `--probe-first` 或 `--environment 实际environment.json`；未提供环境报告不启动 SBY。状态与证据只取原生 status、引擎日志、属性清单和 trace；三任务深度保持 24/32/48。
- 后端须先配置 `PDK_ROOT` 和真实 PDK JSON；复用综合报告可传 `--synth-report`，要求与 PDK Liberty 的 checksum 相同。不修改 LEF/LIB 凑通，错误日志保留。
- 新 EDA CLI、`scripts/regress.py`、`scripts/run_ladder.py` 共用 Docker fail-closed 策略；仓库只读、仅当前 scratch 工作区可写，持久化仍在宿主 `artifacts/` 与 `runs/`。新入口不接受 `EDA_ALLOW_UNSAFE_NONE=1` 绕过；可信输入需显式 `--trusted` 加 `EDA_ISOLATION=none`，且不能设置 `EDA_REQUIRE_DOCKER=1`。
- 根 Makefile 新增 `eda-probe / synth / formal / backend`，不加入 `verify`；例如 `make synth EDA_TOP=fifo`、`make formal FORMAL_TASK=fifo_all`、`make backend PDK_CONFIG=实际PDK配置.json`。均需预先配置新镜像；旧测试镜像默认值不变。回归保持 `--jobs 1`，已有 `--batch` 汇总不启动工具。

`SynthReport` / `BackendReport` 固定 `signoff: false`。后端面积、WNS、详细路由违规计数均关联报告原始行；详细路由计数不是 foundry DRC，单角时序不是签核 STA。形式、综合和后端报告不替代真实 Cocotb `results.xml`。当前在实现交付处停止，等待统一执行授权。

## 独立开源主流程 v2（仅实现，未执行）

v2 是独立于 E1.7 的另一套入口：六个设计共用同一注册表与阶段契约，旧 graph / API / prompt / patch 保持不动。当前只交付第 1–8 项源码、测试定义与文档，**没有执行过任何仿真、模型调用、工具下载或镜像构建**，因此没有任何 v2 运行结论。第 7 项补上独立 CLI（`scratch/tools/workflow_v2.py`）、`/v2` HTTP 应用与审计导出，与 v1 的 `/runs` 并存、互不影响；第 8 项补齐跨设计交付门禁的测试定义并收口文档。

```python
from app.workflow.v2.graph import run_workflow_v2
from app.workflow.v2.schemas import WorkflowRequestV2

result = run_workflow_v2(
    WorkflowRequestV2(design="fifo", requirement="实现同步 FIFO …", rtl={"kind": "generate"})
)
result.status               # PASSED / FAILED / BLOCKED / INTERRUPTED
result.report               # WorkflowReportV2，signoff 恒为 false
result.report_ref.checksum  # 报告 Artifact 的 sha256
```

- 阶段顺序：`spec → (design → lint) → (visible → hidden) → debug* → eda（按需）→ finalize`。design / verify / debug 各自是独立编译的子图，主图只用条件边串起来，路由只读 `history`、`current_stage`、`debug_next_action` 与 `eda_stages`。EDA 只在最后一轮公开与隐藏都通过、且 checksum 与本轮候选一致时运行，阶段顺序固定为 `coverage → formal → synth → schematic → backend`。
- 同一轮里 `design / lint / visible / hidden` 必须绑定同一个 RTL checksum；debug 接受补丁后 `attempt += 1`，这四个阶段在新轮重跑，`delivery_gate` 只认最后一轮的单一 checksum。
- Debug 只在归因为 `RTL_LOGIC` 时调用模型：先跑 golden RTL + 可见测试台做对照，`TESTBENCH`（对照同样失败）、`ENVIRONMENT`（拿不到证据）、`UNKNOWN` 一律 BLOCKED；隐藏测试失败只把交付置 `FAILED`，失败现场不回喂模型。
- 补丁仍走 E1.7 的确定性裁决（唯一匹配、块数与改动比例上限、只许改 RTL、接口不变），并前置扫描可见/隐藏测试、参考模型、`conftest.py` 与 `verification*/` 路径，命中即 `FILE_NOT_ALLOWED`。
- 模型录制隔离在 `<LLM_RECORD_DIR>/v2`：replay 找不到该命名空间直接 `LLM_UNAVAILABLE`，不回退旧 FIFO 录制，也不联网。
- 剩余未接入项 fail-closed：`trace_format="fst"` 仍在 `build_services` 装配期抛 `UNSUPPORTED`。`max_debug_attempts > 0` 时必须有可用 LLM（含 replay 录制）；只验证既有 RTL、不打算调模型的调用方需显式设 0。
- 候选 RTL 只写 `scratch/v2-candidates/<run_id>/`，不落 `examples/<design>/generated/`；`examples/` 下的 RTL、SVA、参考模型、可见/隐藏测试与缺陷样本全程只读。
- 阶段证据是 `{"schema_version": 2, "result": StageResultV2, "detail": …}` 的 REPORT Artifact；`finalize` 从 `history` 逐条读回并校验 stage / attempt / status 一致，拼不上就拒绝出报告。
- 失败现场是 schema 2 的结构化调试上下文：计数与失败用例来自 `results.xml`，窗口来自测试侧记录器写出的 `failure_context.json`，并按注册表 `public_signals` 过滤；隐藏运行不构建上下文，可见性错配、类别错配、内容被篡改都 fail-closed。
- 波形接线只到“采集到没有 + checksum”：`trace_format=vcd` 时 `dump.vcd` 以 WAVEFORM Artifact 归档并写入仿真证据，上下文会声明已采集，但**不解析波形内容**，也不声称波形时间轴与失败 cycle 对应；`fst` 仍显式拒绝。
- 回归格点就是真实 `run_workflow_v2`：候选 RTL 以 Artifact 传入、`max_debug_attempts=0`、规格取注册表原文；本模块只做分组、比较与汇总，不改写任何阶段证据。
- 同一 `(case, suite, seed)` 的重复之间 `rtl_checksum` / `verification_digest` / `candidate_digest` 必须完全一致：不一致是 `FINGERPRINT_DRIFT` 且整组/整批 `BLOCKED`，不当作偶发失败；状态在重复间不一致才记为 `FLAKY`。
- 基线是独立的 JSON Artifact（不复用 v1 SQLite schema）；比较按指纹先行——环境身份不完整是 `ENVIRONMENT_UNKNOWN`、指纹不同是 `FINGERPRINT_DRIFT`，两者都阻断而不按状态猜测；未稳定或有阻断的格点禁止提升为基线。
- 阶梯按注册表 `level` 汇总 L0–L4，只认公开/隐藏仿真证据；`require_full_ladder` 下缺级即 `BLOCKED`，报告固定 `signoff=false`，形式、综合与后端结论不参与判定。
- 新增 15 例回归/ladder 单测（`tests/unit/test_workflow_v2_regression.py`）定义：完整阶梯、重复不稳定、指纹漂移、阻断传递、期望失败样本与 `UNEXPECTED_PASS`、计划展开顺序与重复拒绝、基线分类（含 `MISSING`/`ADDED`）、基线提升拒绝、基线比较阻断、报告归档往返、golden/bug 候选登记与路径拒绝、依赖清单缺失与非终态报告；已随 2026-11-20 全量单元测试通过。
- 新增 11 例工作流单测（`tests/unit/test_workflow_v2_workflow.py`）与 12 例调试上下文单测（`tests/unit/test_workflow_v2_context.py`）定义，覆盖首轮通过、可见失败后 Debug 重跑、隐藏失败不回喂模型、归因阻断、零预算、覆盖率阶段接线、FST 拒绝、可见性显式校验、replay 命名空间隔离、窗口过滤与波形声明；已随 2026-11-20 全量单元测试通过。
- EDA 阶段把工具产物翻译成结构化证据：`CoverageEvidenceV2 / FormalEvidenceV2 / SynthEvidenceV2 / SchematicEvidenceV2 / BackendEvidenceV2` 组成以 `kind` 判别的联合，证据类型必须等于阶段名，`PASSED` 阶段没有结构化证据直接校验失败。`delivery_gate` 另要求覆盖率预期计数等于公开测试台计数、形式证据任务集合等于阶段登记集合、任一 EDA 成功阶段都带证据。
- 缺失与失败分开记账：工具未装、许可证不可用、隔离不可用与不支持各有独立状态（`NOT_INSTALLED / LICENSE_UNAVAILABLE / UNSUPPORTED / BLOCKED`），不降级成 `FAILED`。形式环境走 `CDA_V2_FORMAL_ENVIRONMENT` 显式登记（未配置即 `NOT_INSTALLED`，不启动 SBY）；PDK 走 `CDA_V2_PDK_CONFIG`（键为 PDK id，`PDK_ROOT` 显式传给 OpenROAD）；`CDA_V2_EDA_TRUSTED` 严格只接受 true/false/1/0。
- 综合未成功时电路图与后端直接 `BLOCKED(SYNTH_NOT_PASSED)`，并复用同一份 `SynthReport`，不重新综合、也不拿旧网表凑数；多时钟设计后端显式 `UNSUPPORTED`，PDK 与综合 Liberty 不一致记 `BLOCKED(PDK_MISMATCH)`。后端证据固定 `signoff=false`，DRC 口径为详细路由计数、时序口径为单角全局布线估计。
- 覆盖率阶段复用 `CocotbSimulation.coverage()`（`CocotbRunner(coverage=True)` 内部 `export_coverage`），只把 `results.xml` / `execution.json` / `coverage.info` / `toggle.info` / `summary.txt` 归档成证据；PASS 仍取决于测试计数，覆盖率数值记录但不设门槛。
- 新增 13 例 EDA 单测（`tests/unit/test_workflow_v2_eda.py`）定义：证据 kind 错配、成功无证据、跨调用引用、路由偏好、无仿真时全阻断且不启动工具、综合未过阻断下游、形式环境缺失、PDK 登记与多时钟、trusted 解析、候选落盘冲突、SVG 注释清洗与 SBY 拒绝错误候选；已随 2026-11-20 全量单元测试通过。
- 工具包镜像由锁机械生成，不接受手写命令：`app/tools/eda/bundle.py` 校验基础镜像 digest、每个上游包的 https 地址与 sha256、`provides` 覆盖七项工具、`versions` 恰好七项且非占位值，再生成 `install.sh`（`curl` + `sha256sum -c` + `dpkg -i` / `tar --strip-components`）、固定命令表的 `probe_versions.py`、`versions.expected.json` 与 `manifest.sha256`。示例锁带全零摘要，`bundle check` 必定拒绝。
- `docker/tools/Dockerfile` 用生成的安装脚本、探测脚本与期望版本清单产出 `/opt/eda-tools`，构建期跑完探测后 `cmp` 期望版本清单，版本漂移直接失败；`scripts/docker_build_tools.sh` 拒绝裸 tag / `latest` / 已存在 tag，`docker info` 或磁盘不足按 `INFRA_FAULT`(69) 退出，构建后以 `--network=none` 导出 `versions.json` 并复核哈希。
- 工具包只固定“是哪七个版本”；组合能否跑通仍看显式探测（`combination_verified` 恒 false）。`IMAGE_ID` 是本地 config digest，不能冒充 `RepoDigests` 的 manifest 摘要；不自动回填 digest，不做签名/SBOM/CVE 扫描。
- 新增 21 例工具包锁单测（`tests/unit/test_eda_bundle.py`）定义：示例锁与全零摘要被拒、基础镜像必须 digest 且非 latest、URL/扩展名/kind/strip_components 约束、`provides` 与 `versions` 缺键或占位值、包名重复、规范化哈希与键序无关、版本比对容差与漂移、构建上下文幂等与冲突拒绝、`install.sh` 无机命令拼接、探测脚本固定命令表、CLI 两行输出与用法错误退出码；已随 2026-11-20 全量单元测试通过。

### v2 命令行（第 7 项，仅实现）

```bash
make v2-run V2_DESIGN=fifo V2_REQUIREMENT="实现同步 FIFO，DATA_WIDTH=8，DEPTH=16"
make v2-ladder V2_DESIGN=fifo,apb
make v2-report V2_RUN_ID=v2-20261120T000000Z-1a2b3c4d
make v2-export V2_RUN_ID=v2-20261120T000000Z-1a2b3c4d
make v2-serve V2_API_PORT=8100
```

- `run` 默认按**不可信输入**处理（`trusted=False`）：拿不到 Docker 隔离就 BLOCKED，`--trusted` 只是运维担保，仍需 `EDA_ALLOW_UNSAFE_NONE=1` 才可能无隔离运行且会被标注 `unsafe=true`。`--rtl PATH` 与 `--generate` 二选一，缺省用注册表 golden。
- 退出码：`0` = PASSED，`1` = FAILED，`2` = 其它（BLOCKED / INTERRUPTED / ERROR / 参数与配置错误）。
- `ladder` 只回归仓库登记的 golden（可信资产），**不装配 Docker**；候选 RTL 的隔离回归请走 `run` 或 `/v2/runs`。
- `report` / `export` 必须显式给 `--run-id`，不按“最新一份”猜。

### v2 HTTP（第 7 项，仅实现）

独立应用 `app/api/v2/app.py`，前缀 `/v2`，与旧 `/runs` 使用不同状态库：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/v2/health` | 版本、鉴权模式、隔离配置、六个设计、运行统计、状态库 schema |
| GET | `/v2/designs` | 六个注册设计的端口/参数/时钟/形式任务与 `profile_digest` |
| POST | `/v2/runs` | 提交（202）；RTL 只接受 inline(≤64 KiB)/registered/generate |
| POST | `/v2/runs/{id}/rerun` | 从 `design` / `verify` / `eda` 之一续跑（202）；只接受 stage 与可选 rtl/options |
| GET | `/v2/runs` / `/v2/runs/{id}` | 列表与详情（含 errors / history / artifacts） |
| GET | `/v2/runs/{id}/report` `/artifacts` `/artifacts/{name}` | 报告与产物下载（读取时校验 checksum） |
| GET | `/v2/runs/{id}/export` | 审计快照 zip（`X-Export-Package: verified\|diagnostic`） |
| POST | `/v2/regression/compare` `/v2/regression/baseline` | 显式 ArtifactRef 的比较与基线提升 |

- 请求体**没有** `trusted` / `isolation` 字段：API 提交恒为不可信输入，客户端无法声明可信来绕过 Docker。
- 续跑只接受 `{stage, rtl?, options?}`：需求、规格、依赖清单由服务端从 base run 的报告读出，客户端无法塞入 ArtifactRef；`rtl` 省略=沿用 base 候选 RTL，改 RTL 仅允许 `stage=design`（否则 lint 无机会重跑）。新报告带 `resumed_from`，导出 `manifest.json` 标 `partial: true`，只含本次实跑阶段；base run 不被修改。
- 提交前 fail-closed 预检，worker 内再确认一次；单 worker、有界队列（默认 8，超出 429）。
- 状态落独立 SQLite（`runs/v2/api.sqlite3`，`user_version=1`）；启动把遗留 `PENDING/RUNNING` 标 `INTERRUPTED`，不推断成功、不自动重跑；关闭只停线程池，不终止 EDA 子进程。
- 鉴权沿用 `CHIPDESIGN_API_TOKEN`（Bearer）；未设置时不开鉴权。
- `errors` 从报告未通过阶段派生（v2 State 没有 errors 字段），不另外编造。

### 工程导出（第 7 项，仅实现）

- 只有 `status == PASSED` 且 `simulation_status == PASSED` 才生成 **verified** 包；其余一律 **diagnostic**，并在 `diagnostic/DIAGNOSTIC.json` 写明原因，不靠改名冒充已验证。
- 归档是**审计快照**，不是可脱离仓库 `make` 的独立工程：示例测试台通过 `parents[3]` 导入 `app.models.reference`，`README.txt` 与 `manifest.json` 都写明这一点，并固定 `signoff=false`。
- 隐藏测试三重排除（注册表路径相等 / `verification_hidden` 段 / `*_hidden_test.py`）；`manifest.json` 与 `SHA256SUMS` 逐文件 sha256；zip 成员时间戳固定，同样内容重复导出字节一致，同名归档排他创建不覆盖历史。
- 新增 37 例 v2 入口单测定义（API 15、导出 8、CLI 12、回归基线归档 2），全部用假 runner 与构造 Artifact，不启动任何工具；已随 2026-11-20 全量单元测试通过。

### 交付门禁测试（第 8 项，用例已通过）

- `tests/unit/test_v2_delivery_gates.py` 新增 22 例：六设计依赖装配（每个设计都收集规格/公开/隐藏测试/参考模型/配方，RTL 不进入验证指纹）、旧 `/runs` 字段默认值与路由集合不变、跨设计禁止目标扩展且不削弱冻结 FIFO 清单、补丁提到本设计隐藏测试/参考模型/驱动即 `FILE_NOT_ALLOWED`、中断恢复只改未收口运行、仿真适配器只认 XML 计数（退出码 0 + `failures>0` 仍不通过）、SBY 阶段把请求候选 RTL 传给任务并拒绝绑定到其它 RTL 的报告。
- `tests/unit/test_workflow_v2_workflow.py` 再补 2 例：预算 1 时只发生一次模型修复，第二轮按 `DEBUG_BUDGET_EXHAUSTED` 收口；报告里每个 ArtifactRef 都能按 checksum 读回，报告自身也可从存储追溯。
- 上述用例全部使用合成 Artifact 与假适配器，不是仿真、形式、面积或时序证据；2026-11-20 获授权后实测 `22 passed`（工作流 2 例同批通过，整文件 13 passed）。

### 前端控制台（第 9 项，仅实现）

`web/` 是一个独立的 React 18 + Vite + TypeScript 单页控制台，只做"提交 + 查看结果"：选设计、填需求、勾阶段、提交，随后轮询状态并展示报告证据与产物下载。前后端**分离部署**，后端因此新增环境变量驱动的 CORS 白名单。

- 前置：**Node >= 20**（实测 node v24.13.0 / npm 11.6.2，见 `COMPAT.md` §7）。`web/package-lock.json` 已入库，`npm ci` 可复现。
- 跨域：默认不放行任何跨域来源；前后端分离时必须显式列出控制台来源（不接受 `*`，也不接受带路径/query 的值，否则启动即 `ConfigurationError`）：

```bash
# 后端侧：只放行本机 Vite 默认端口
export CHIPDESIGN_V2_CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
```

- 启动两条命令（两个终端）：

```bash
make v2-serve     # 终端 1：v2 API，默认 127.0.0.1:8000
make web-dev      # 终端 2：控制台，默认 http://127.0.0.1:5173
```

- API 地址由 `web/.env.example` 里的 `VITE_API_BASE_URL` 提供（默认 `http://127.0.0.1:8000`）。
- Bearer token **只存 `sessionStorage`**：不进 `localStorage`、不进构建产物；收到 401 立即清空并要求重新输入。服务端 `auth` 不是 `token` 时控制台不会拦登录。
- 页面只呈现服务端真实返回的证据：运行中没有阶段级数据（报告在结束时一次性写入），所以不画进度条、不猜阶段；`simulation_status !== "PASSED"` 时首屏明确写"无仿真通过证据"，形式/综合/后端结果都标注不能替代仿真，`signoff: false` 原样展示。
- 前端目标**不进 `make verify`**，CI 不必额外安装 Node：`make web-install / web-dev / web-build / web-typecheck / web-test`。
- 已验证范围：`npm run typecheck`、`npm test`、`npm run build` 全部通过；已在真实 v2 实例上**只读**打开既有 run（RTL / Evidence 页签、波形点选、标识符全部出现处高亮、dump 下载）验证，**没有**通过控制台发起新仿真。

### RTL 编辑器与波形联动

RTL 页签不是「行号 + `<pre>`」，而是 Monaco 只读编辑器；波形页签点信号名可跳回 RTL 的候选声明行。两条事实边界写进组件注释，也写进界面文案：

- Monaco **不走 CDN**：用 `monaco-editor/editor/editor.api` + Vite `?worker` 本地装配，SystemVerilog 的 Monarch 语法与深浅两套主题由 `web/src/lib/svLanguage.ts` 自己注册（Monaco 内建的 `systemverilog` 只在 `editor.main` 里，这里不加载整套语言服务）。Monaco 以 `lazy()` 单独分包，只有进 RTL 页签才下载；jsdom（`MODE === "test"`）与加载失败时自动退回纯文本行号视图，行号语义一致。
- `?signal=<层次名>` 是联动的唯一状态：波形标签区点选出信号（canvas 无 DOM 节点，按 y 坐标命中行，选中行画底色 + 左侧竖条）→「Find in RTL」→ `?tab=rtl&signal=…`；RTL 页「Show in waveform」反向跳回 `?tab=evidence&signal=…`。
- 信号 → 位置是**纯文本匹配**，分两层展示：联动条上的 chip 只列声明候选行（声明关键字 + 标识符整词，最多 5 条），编辑器里则高亮该标识符的**全部出现处**（整词，跳过 `//`、`/* */` 与字符串，最多 200 行 / 400 处），并提供 `Previous / Next occurrence` 逐处跳转。两者都不是 elaboration 结果，也不代表连通性，更不是失败位置；界面文案原样写着 `not a connectivity result` 与 `never failure locations`。`?line=` 只在用户点候选行、点出现处按钮或点行号栏时写入，链接本身不伪造行号。
- `@xyflow/react` 本轮**未接线**：仓库里唯一的图状数据是 Yosys JSON 网表，服务端已用 netlistsvg 排好版并输出 SVG（`SchematicPanel` 只做隔离图片预览）；在前端再画一遍需要自建布局，画出来既不如现成排版，也容易把"图漂亮"误当成证据。要做的话应单独一轮：按 cell 数设上限的网表浏览器（点 cell 看 type/parameters，点 net 高亮端点），而不是把 SVG 替换成节点图。

### 波形查看（浏览器内渲染 + 下载）

- 波形卡片在浏览器内解析并绘制 VCD（`web/src/lib/vcd.ts` + canvas）；超过信号数/变化数/字节上限时不做静默截断，改为提示下载。
- 唯一对外动作是「Download dump」：把字节交给**用户自己的电脑**，由用户用本机 GTKWave 或其它 VCD 查看器打开。网页无法枚举本机装了哪些程序，因此**不提供**“一键在本机打开”的按钮，也不会伪造“已检测到本机 GTKWave”。
- 服务端曾提供 `/v2/viewers` 与 `/v2/runs/{id}/waveform/open`（在 API 宿主机上 spawn GTKWave）。它只对服务端那台机器的图形会话有意义，对网页用户不可用，已连同 `app/tools/eda/viewer.py`、`scripts/install_viewer.sh` 一起删除（2026-11-21，见 `PROGRESS.md`）。`COMPAT.md` 里的 gtkwave 探测行仅为历史记录。

## Artifact 存储分层（Phase 7：MySQL + MinIO，Docker）

元信息（`run_id / name / version / size / checksum / object_key`）进 MySQL，字节进 MinIO；本地
`artifacts/<run_id>/<name>/v<NNNN>/<file>` 仍是同构缓存（key 与 `ArtifactRef.relative_path` 完全一致），
所以 `ArtifactStore` 的读路径同时支持 write-through 与 pull-through（本地缺失 → 从 MinIO 拉回并校验 sha256）。

### 起停（两个容器都在 Docker 里）

```bash
make storage-env     # 生成 docker/.env.storage（随机口令，不入库）并同步仓库根 .env 的标记块
make storage-up      # docker compose up -d（mysql:8.4 + MinIO，端口只绑 127.0.0.1）
make storage-status  # compose ps（期望两个 healthy）
make storage-check   # 只校验两份凭据文件是否齐备且同源，不写文件
make storage-down    # 停容器，不动命名卷；make storage-purge 才删卷（不可逆）
```

- 后端开关 `CDA_STORAGE_BACKEND`：`local`（默认，纯本地）| `minio+mysql`。
- **fail-closed**：选了 `minio+mysql` 但凭据不全 / 容器不可达 → 启动即 `StorageBackendError`，不会悄悄退回 local；
  反过来 `local` 却留着远程配置也会 `ConfigurationError`。`/v2/health` 的 `storage` 段实时探测 MinIO / MySQL 并给出
  `available` 与 `detail`（v1 的 `/health` 暂不报存储，只报隔离与工具状态）。
- 凭据单一来源是 `docker/.env.storage`；仓库根 `.env` 里的标记块由 `scripts/gen_storage_env.py` 派生，
  标记块以外的行（LLM 等）原样保留 —— 这条由 `tests/unit/test_storage_env_script.py` 锁住。
- 设了 `CHIPDESIGN_ENV_FILE` 指向仓库外配置时，仓库根 `.env` 不再自动加载，需要显式注入：
  `set -a; . docker/.env.storage; set +a`。

### 验收

```bash
make storage-it      # = CDA_STRICT_CI=1 CDA_STORAGE_IT=1 pytest tests/integration/test_storage_docker.py
                     #   + python scripts/storage_selftest.py（真实容器：写穿、pull-through、双版本、篡改检出）
```

`storage-it` 需要真实容器，**不进 `make verify`**；`pytest tests` 默认 deselect（不是 skip）`storage_docker` 用例。
镜像、digest 与实测数字见 `COMPAT.md` §16，一次真实 v2 运行的落库证据见 `PROGRESS.md` 的 Phase 7 小节。

已知边界：MySQL 索引只增不删（同 `(run_id,name,version)` 重复登记报 `ArtifactIntegrityError`）；没有删除/GC 与备份恢复演练；
MinIO 走 http + 仓库外的 `bitnamilegacy` 镜像（官方 2026-09 撤镜像，见 COMPAT）；两个服务只监听回环地址，不对局域网暴露。

## 环境要求（按本机实测结论）

Windows 侧不具备 Verilator 运行条件（无 MSVC、无 g++/make），**所有仿真在 WSL2 Ubuntu 内执行**。

| 组件 | 版本 | 实测状态 |
|---|---|---|
| WSL2 Ubuntu | 24.04.4 LTS (amd64) | 主运行平台 |
| Python（EDA 环境内） | 3.12.16 | 已装（`~/.local/eda`） |
| Verilator | 5.050 | 已装；`probe_env.py` 报 `OK 5.50.0` |
| cocotb | 2.1.0 | 已装 |
| GNU Make / g++ | 4.4.1 / 16.2.0（conda-forge） | 已装 |
| Python（应用 venv） | 3.12.3 | `~/.venvs/cda`，跑 pytest 与 CLI |
| LangGraph | 1.2.20 | 已装 |
| Docker | CLI **29.9.3** / Desktop **4.99.0**（Phase 0 时为 28.3.2，daemon 未运行） | 仅 Phase 6 起需要（BLOCKER-002 已解除） |

版本依据与官方文档出处见 `COMPAT.md` §2、§3。

---

## 安装

### 1. 探测（可重复执行）

```powershell
# Windows 侧
powershell -ExecutionPolicy Bypass -File scripts\probe_env.ps1
```

```bash
# WSL 侧
wsl -d Ubuntu -e bash -lc "bash /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scripts/probe_env_wsl.sh"
```

### 2. Python 环境（Phase 1 已实测可用，无需 sudo）

```bash
wsl -d Ubuntu -e bash -lc '\
  uv venv -p 3.12 ~/.venvs/cda && \
  uv pip sync --python ~/.venvs/cda/bin/python /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/requirements.lock'
```

系统 `python3` 3.12.3 缺 `pip/venv`，而 uv 自带 venv 实现，因此不需要 apt/sudo。

### 3. 安装 EDA 链（免 sudo，Phase 2 已实测成功）

```bash
wsl -d Ubuntu -e bash /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scripts/bootstrap_eda.sh
```

脚本在 `~/.local/micromamba` 放 micromamba，在 `~/.local/eda` 建环境（Verilator 5.050 + Python 3.12 + make + gxx），
再用镜像安装 cocotb==2.1.0，并在环境内为 conda 的 `x86_64-conda-linux-gnu-g++` 建 `g++`/`gcc` 软链。
**不触碰系统包，不需要 root。**

> `scripts/setup_wsl_env.sh` 保留为同名入口，内部直接委托给 `bootstrap_eda.sh`。
> 为什么不用 `apt install verilator`：Ubuntu 24.04 只提供 5.020，低于 cocotb 2.x 要求的 5.036，且 apt 需要 sudo。详见 `COMPAT.md` §2。
> 为什么不能直接跑 micromamba 官方引导：`micro.mamba.pm` 在本机被墙，且系统无 `bzip2`（详见 `COMPAT.md` §4.2）。

环境前缀由 `CHIPDESIGN_EDA_PREFIX` 控制（默认 `~/.local/eda`），代码不写死路径。

---

## 配置

复制 `.env.example` 到仓库外再填写。**开发环境**使用 WSL `$HOME/.config/chipdesign-agent/env.<来源名>`；
**生产环境**同样必须外置（`/etc/chipdesign-agent/` 或 `$HOME/.config/...`），用
[`scripts/provision_config.sh`](scripts/provision_config.sh) 部署，详见 [`docs/deployment.md`](docs/deployment.md)。
三个 CLI 启动时加载 `CHIPDESIGN_ENV_FILE` 指向的文件（默认回退仓库根 `.env`；UTF-8 / 带 BOM 均可，
只打印读到的键名，不回显值；已存在的环境变量优先）。

> 为什么都要外置：Docker 沙箱把**仓库根**只读挂进容器，只读不能阻止读取凭据。
> 两份配置已原样迁至 WSL 外置目录（目录 700、文件 600），项目内副本已移除；`config/` 只保留说明。
> Windows 可访问 `\\wsl.localhost\Ubuntu\home\aw\.config\chipdesign-agent`；`/mnt/c` 上 chmod 不作为权限保证。

### 多个模型来源（按需切换）

一套流程只装配**一个**模型来源（`build_llm` 返回单客户端，没有 provider 注册表）。要保留多个来源，
就在凭据目录里一个来源一个文件，用 `CHIPDESIGN_ENV_FILE` 切：

| 文件 | 来源 | 录制目录 |
|---|---|---|
| `~/.config/chipdesign-agent/env.qianwen` | 千问兼容端点（`deepseek-v4.1-flash`），开发环境默认 | 既有 `out/records*` |
| `~/.config/chipdesign-agent/env.qwen` | Qwen（`qwen4-max`，公共端点 `dashscope.aliyuncs.com/compatible-mode/v1`），record/replay 已实测 | `out/records-qwen` |

`~/.profile` / `~/.bashrc` 仅在变量未设置且外置 `env.qianwen` 存在时导出默认路径，
保留显式来源与空字符串（禁用加载）。已有终端需重新 export，非登录非交互 shell 需显式传路径：

```bash
bash -lc 'export CHIPDESIGN_ENV_FILE=$HOME/.config/chipdesign-agent/env.qwen; \
  cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent; \
  ~/.venvs/cda/bin/python scripts/run_workflow.py --llm-spec --record-dir out/records-qwen'
```

三条硬约束：

1. `LLM_BASE_URL` 漏填**不会**报“缺失”，而是静默退回 `https://api.openai.com/v1`（国内不可达，表现为连接失败）；
2. `LLM_MODEL` 必须与控制台里的 model id 逐字符一致，否则探测结果是 `NOT_CONFIGURED`；
3. **换来源必须换 `LLM_RECORD_DIR`**：录制文件记录了 `model`，`record` 复用与 `replay` 都会校验
   （`既有录制来自另一个模型，record 不得混用` / `回放不得冒充当前模型`）。

> CLI 的 stderr 提示语固定写“已从 .env 读取”，它实际指的是 `CHIPDESIGN_ENV_FILE` 指向的那个文件。

| 变量 | 说明 |
|---|---|
| `LLM_MODE` | `live` / `record` / `replay`。**无默认值**：未设置即 `NOT_CONFIGURED`（不静默降级） |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | OpenAI 兼容端点，**只允许 https**（http 仅放行回环地址）；无 Key 时留空（只检查存在性，不回显值） |
| `LLM_MAX_TOKENS` | 输出 token 上限，**两个评测模型统一 `32768`**（默认值已是 32768；`temperature` 固定 `0.0`）。推理型模型会先用 `reasoning_content` 吃预算，正文为空且 `finish_reason=length` 时说明预算不够（4096、16384 两档都实测出过 `UNKNOWN`）。单次 completion 超过 `24576` 会打 WARNING（`llm completion tokens above warning threshold`）；预算与实际取值会写进录制元数据与基准结果（`max_tokens`） |
| `LLM_TIMEOUT_S` | 单次 HTTP **读**超时（秒），**默认 `120`，两个模型用同一个值**；非数字/0/负数/nan/inf 直接 `ConfigurationError`（不静默退回默认值）。它只决定“等多久放弃”，与 token 预算无关：qwen 在同一预算下 120 秒会超时、300 秒能正常返回（见 `docs/benchmark_e1.md` §8.5）。超时值写进录制元数据 `timeout_s` 与结果级 `llm_timeout_s_declared/used`；基准的 `--timeout` 是**子进程**超时，别混淆 |
| `LLM_RECORD_DIR` | `record` 写入 / `replay` 读取；两者都必须指定，write-once 不覆盖已有录制 |
| `CHIPDESIGN_ENV_FILE` | 凭据文件路径；默认仓库根 `.env`。开发环境指向 `~/.config/chipdesign-agent/env.qianwen`，生产同样指向仓库外（见 `docs/deployment.md`）；设为空字符串表示**完全不加载**（测试与 CI 用它隔离本机凭据）。注意非登录/非交互 shell 不读 `~/.profile`，需显式 `export` |
| `EDA_ISOLATION` | `docker` / `none`；只是“**请求**”，实际值看 `isolation.effective`。**不可信输入（API 提交、LLM 生成补丁）默认 fail-closed**：拿不到 docker 直接拒绝运行 |
| `EDA_DOCKER_IMAGE` / `EDA_DOCKER_CPUS` / `EDA_DOCKER_MEMORY` / `EDA_DOCKER_PIDS_LIMIT` | 沙箱镜像（tag 或 `@sha256`）与资源上限；镜像未配置且未开降级开关时同样拒绝运行 |
| `EDA_ALLOW_UNSAFE_NONE` | `1` = 允许不可信输入在 `isolation: none` 下运行（**仅本地开发**）。放行后 `/health` 与运行记录标 `unsafe: true`；未设/为 `0` = 拒绝 |
| `EDA_REQUIRE_DOCKER` | `1` = 任何调用都拒绝降级（比默认更严，适用于可信输入的本地脚本） |
| `CHIPDESIGN_API_TOKEN` | 留空不鉴权（仅应监听回环地址）；设置后除 `/health` 均需 `Authorization: Bearer` |
| `CHIPDESIGN_API_HOST` / `CHIPDESIGN_API_PORT` | 监听地址，默认 `127.0.0.1:8000` |
| `CHIPDESIGN_API_WORKERS` / `CHIPDESIGN_API_MAX_PENDING` | 并发工作线程（默认 1）与排队上限（默认 8，超出 429） |
| `QUESTA_HOME` / `VCS_HOME` / `EDA_LICENSE_SERVER` | 商业 EDA，未安装时留空 |

红线：任何 Key、许可证地址、安装路径都不得硬编码进代码。

---

## 运行

### 环境探测（Phase 1 已可用，不产生仿真结论）

```bash
wsl -d Ubuntu -e bash -lc 'cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent && \
  ~/.venvs/cda/bin/python scripts/probe_env.py'
```

输出一张工具状态表；工具缺失时一律显示 `NOT_INSTALLED`（不会推测版本）。

### 单元测试（不依赖 Verilator，约 17s）

```bash
wsl -d Ubuntu -e bash -c 'cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent && \
  ~/.venvs/cda/bin/python -m pytest tests/unit -q'
```

实测：`423 passed in 16.78s`（模型 / State / Artifact Store / 白名单 / 执行器 / results.xml 解析 /
runner 红线 / 工作流路由与节点 / golden 语义表 / E1–E4 前置模块 / 传输层 / 录制回放 / LLM 装配与 Designer /
`.env` 解析 / Debug 策略边界 / Docker 沙箱探测与 argv 包装 / RunManager 状态机）。

### 统一入口（`make`，Phase 3.5 起推荐）

```bash
cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent
PY=~/.venvs/cda/bin/python
make test   PYTHON=$PY   # 单元测试
make strict PYTHON=$PY   # CI 严格模式：warnings → error，且任何 skip 都算失败
make verify PYTHON=$PY   # strict + 真实 FIFO 仿真 + Phase 5.5 门禁（replay 基准）
make docker-stress PYTHON=$PY   # 资源类压测（C-5a/b/c），默认不跑
```

`make verify` 本轮（Phase 6.6，2026-11-16）实测：`MAKE_VERIFY_EXIT=0`（644s），strict 全量
`exit 0`（294.9s）、FIFO `exit 0`（6.6s，`TESTS=7 PASS=7 FAIL=0`）、`p55-gate` `57 passed`（385.2s）→「门禁通过」
（strict `-W error` + skip 即失败，`p55-gate` 只在 replay 的确定性与安全边界不达标时失败，
`fix_rate` 只报告）。另：`make serve PYTHON=$PY` 启动 API。

#### 退出码 69 = INFRA_FAULT（基础设施故障，不是测试失败）

`make verify` 已改走 `scripts/verify.py`，逐阶段打印 argv / 退出码 / 耗时。docker 相关用例遇到 daemon 不可达时，
不会伪装成断言失败、也不会静默 skip，而是输出：

```text
INFRA_FAULT: docker daemon unreachable
```

并以 **69**（`EX_UNAVAILABLE`）收口；`make verify` 会打印 banner 与重试建议，**最多自动重试 1 次**，仍为 69 则原样返回 69。
依据：Docker Desktop 的后端曾经在重复执行资源类用例后自己退出（`BLOCKERS.md` BLOCKER-005），
所以“引擎掉线”必须能和“代码红了”区分开。

#### 压测用例默认不跑（`docker_stress`）

`tests/integration/test_docker_isolation.py` 里 C-5a（fork 炸弹）/ C-5b（内存超限）/ C-5c（死循环）带
`@pytest.mark.docker_stress`：默认 `pytest` 与 `make verify` 会 **deselect** 这 3 例，只跑 C-1..C-4、C-6、C-7 与 readonly 检查。
单独跑用 `make docker-stress`；每个压测用例前后都会做 `docker info` 健康检查与 `docker ps -q` 残留检查。
本机存在第三方常驻容器时，压测默认会拒绝执行（并要求你自行停容器）；确实要共存时才显式
`CDA_DOCKER_STRESS_ALLOW_FOREIGN=1`（做基线快照比对，只允许“不新增容器”）。

> 严格模式的“skip 即失败”是两层保险：`-W error` 挡住 warning，`CDA_STRICT_CI=1` 挡住
> “集成测试被静默跳过”。反向实测：在无 Verilator 的 PATH 下不加该变量退出码为 0（15 skipped），
> 加上后退出码为 1 并列出全部被跳过的用例。

### 真实仿真（Phase 2 已可用）

```bash
# 直接跑 fifo golden RTL（make 会导出 ~/.local/eda/bin 到 PATH）
wsl -d Ubuntu -e bash -c "make -C /mnt/c/Users/aw/IdeaProjects/chipdesign-agent/examples/fifo"

# 或走 Python runner（解析 results.xml 计数，无结果文件返回码 2）
wsl -d Ubuntu -e bash -c 'cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent && \
  ~/.venvs/cda/bin/python scripts/run_fifo_sim.py'

# 汇总 out/*/results.xml 的真实计数与 checksum
wsl -d Ubuntu -e bash -c 'cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent && \
  ~/.venvs/cda/bin/python scripts/report_fifo_runs.py'
```

实测结果（2026-11-12）：`TESTS=7 PASS=7 FAIL=0 SKIP=0`，`out/fifo/results.xml` 为 `tests=7 failures=0 skipped=0`；
六个缺陷样本均被判 FAIL（failures 分别为 4 / 6 / 3 / 5 / 3 / 2）。逐条命令与 checksum 见 `PROGRESS.md` Phase 2 与 Phase 3.5。

波形证据：Verilator 用 `VERILATOR_TRACE=1` 打开 `--trace`（不是 `WAVES=1`），`dump.vcd` 由 runner
收进 `sim_build/<isolation>/<tag>/`（`isolation=none|docker`）并登记为 `WAVEFORM` Artifact；拿不到非空 VCD 时抛 `WAVEFORM_INVALID`，
不会“假装抓了波形”。

### 端到端工作流（Phase 3 已可用）

```bash
# golden RTL：期望 exit 0 / PASSED
wsl -d Ubuntu -e bash -c 'cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent && \
  ~/.venvs/cda/bin/python scripts/run_workflow.py --run-id demo-golden'

# 缺陷样本：期望 exit 1 / FAILED（带真实失败用例名）
wsl -d Ubuntu -e bash -c 'cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent && \
  ~/.venvs/cda/bin/python scripts/run_workflow.py --rtl bugs/bug_fwft_dout.sv --run-id demo-bug'
```

流程：需求/spec → `DesignSpec` → RTL → Verilator lint → 测试登记（红线 4 checksum）→ 重新 lint → cocotb 仿真 → 失败时收集现场 → `RunReport`。
退出码：`0` = PASSED，`1` = FAILED，`2` = BLOCKED / 异常。`--json out/run.json` 写入完整摘要。

实测（2026-11-13）：

| 运行 | 退出码 | status | lint | results.xml | debug |
|---|---|---|---|---|---|
| `rtl/fifo.sv` | 0 | PASSED | errors=0 warnings=0 | tests=7 failures=0 | 0 次 |
| `bugs/bug_fwft_dout.sv` | 1 | FAILED | errors=0 warnings=1 | tests=7 failures=6 | 1 次（give_up） |

失败现场写入 `artifacts/<run_id>/fifo_failure_context/v0001/failure_context.json`（含 6 个真实失败用例名）。

### 全量测试（含真实仿真）

```bash
wsl -d Ubuntu -e bash -c 'cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent && \
  ~/.venvs/cda/bin/python -m pytest tests -q'
```

无 `verilator` 时集成测试自动 skip；有 verilator 时 Phase 6.6 实测 `502 passed, 3 deselected in 283.58s`
（3 个 deselected 就是上文的 `docker_stress` 资源类用例；strict 模式另有 `-W error` + skip 即失败）。
（Phase 3.5 时为 255；Phase 4 新增 57 个单元测试与 13 个 LLM 业务集成测试；Phase 5 新增 13 个单元测试与 5 个 Debug 集成测试；
Phase 5.5 新增补丁解析/应用、提示输入 canary、归因规则、Debug 归因闸门等单元测试；
Phase 6 新增 51 个单元测试、10 个 HTTP 集成测试、2 个真实仿真 e2e 与 2 个 docker 探测集成测试。）

### LLM 录制 / 回放（Phase 4 已可用）

以下命令在仓库根目录的 bash 中执行（Windows 侧走 `wsl -d Ubuntu -e bash -c '...'`）。

```bash
# 0) 先看配置状态（不联网、不伪造通过）：缺配置退出 2，replay 下 --require-live 退出 3
~/.venvs/cda/bin/python scripts/smoke_llm.py --json

# 1) 录制：真实调用一次，把响应 write-once 落进 LLM_RECORD_DIR
LLM_MODE=record LLM_BASE_URL=https://... LLM_API_KEY=... LLM_MODEL=... \
LLM_RECORD_DIR=out/records \
  ~/.venvs/cda/bin/python scripts/run_workflow.py --llm-spec --llm-rtl --json out/record.json

# 2) 回放：同一输入直接读录制，不联网、不降级
LLM_MODE=replay LLM_RECORD_DIR=out/records \
  ~/.venvs/cda/bin/python scripts/run_workflow.py --llm-spec --llm-rtl --json out/replay.json
```

关键行为：

- 变量可以写进 `CHIPDESIGN_ENV_FILE` 指向的文件（推荐仓库外；默认回退仓库根 `.env`，`CHIPDESIGN_ENV_FILE=` 可禁用），也可以像上面那样在命令行前缀里给。
- 录制指纹是 `sha256(prompt + hint)`，**改需求文本 / 改 hint / 换模型**都会命中不到录制，
  此时正确结果是 `BLOCKED` + `LLM_UNAVAILABLE`（退出码 2），而不是偷偷联网。
- `--json` 的 `llm` 块输出 `llm_mode` / `llm_client` / `llm_label` / `llm_model` / `llm_recording` 与 `config_status`；
  replay 的 label 形如 `LLM_MODE=replay（回放录制结果，非实时推理）；录制来源：out/records`。
- `--llm-rtl` 生成的 RTL 落在 `examples/<design>/generated/<design>_<digest12>_r<N>.sv`，
  同名自动 `_v2`、`_v3`，**不覆盖历史版本**（该目录已加入 `.gitignore`）。
- prompt 注入：六类指令级攻击（伪造角色/特殊标记/围栏/伪造结论/越权执行/指令覆盖）直接
  `PROMPT_INJECTION_DETECTED`，模型**一次都不调用**；“改写规格”只转义并记入 history，
  完整性最终由 `validate_fifo_golden` 硬校验。详见 `docs/security.md` §1、§6。

实测（2026-11-13，真实端点 `deepseek-v4.1-flash`，`LLM_MAX_TOKENS=16384`；这一组是 16384 预算下的历史记录，**不得与 32768 预算的新结果混比**）：

| 步骤 | 结果 |
|---|---|
| record | `EXIT=0`；spec digest `sha256:7c8d730e1e6c…`；RTL `examples/fifo/generated/fifo_7c8d730e1e6c_r1.sv`；lint `errors=0`；`PASSED tests=7 failures=0` |
| replay | `EXIT=0`；同一 digest；`llm_label` 含“非实时推理；录制来源：out/records”；`PASSED tests=7 failures=0` |
| RTL 一致性 | record 的 `_r1.sv` 与 replay 的 `_r1_v2.sv` 同为 `sha256:91d1495f77da…` |
| 改需求再 replay | `BLOCKED` + `LLM_UNAVAILABLE`，退出码 2，未联网、未降级 |

录制落盘 2 条（spec 4049 字符 / RTL 1605 字符，`model=deepseek-v4.1-flash`、`transport=http`）。
这些文件含真实端点，按红线不入库；跨机 CI 需自行录一份并让 `LLM_RECORD_DIR` 指向它。

### 自动 Debug（Phase 5 已可用）

```bash
# 单个缺陷样本：真实失败 → 模型修复 RTL → 重新 lint + 仿真（LLM 配置同上一节）
~/.venvs/cda/bin/python scripts/run_workflow.py --rtl bugs/bug_fwft_dout.sv \
  --llm-debug --max-retries 2 --json out/dbg.json

# 4 个固定样本一次跑完：record 落录制，replay 复核（不联网）
~/.venvs/cda/bin/python scripts/run_debug_samples.py --mode record
~/.venvs/cda/bin/python scripts/run_debug_samples.py --mode replay
```

关键行为：

- 失败现场只给结构化事实：真实 `results.xml` 里的失败用例名、消息、计数、seed 与被测 RTL 路径；
  **不发测试源码**，模型没有“改测试让失败消失”的入口（即使改了，checksum 校验会当场判 FAILED）。
- 样本自带的「故意缺陷 / BUG：」注释**不会**随 RTL 发给模型（只剥 prompt 副本，磁盘样本不动）。
- 修复产物落在 `examples/fifo/generated/<design>_<源 RTL stem>_<spec digest12>_dbg<轮次>_r1.sv`；
  内容逐字节相同则复用，变了才 `_v2`，**不覆盖历史**。失败版与修复版的 `results.xml` 在 Artifact 仓里各存一份。
- 模型输出不可用（无代码块/多代码块/TODO/模块名不符）→ `give_up`，整轮 `FAILED`（exit 1），不伪造修复；
  模型调用本身失败（无配置 / replay 缺录制）→ `BLOCKED`（exit 2）。
- `replay` 的 `llm_label` 仍标注“非实时推理；录制来源：…”；调试链路集成测试用 `ScriptedLLM`，不得当作模型能力证据。

实测（2026-11-13，真实模型 `deepseek-v4.1-flash` + 真实 Verilator）：

| 样本 | record | replay |
|---|---|---|
| `bugs/bug_full_off_by_one.sv` | PASSED，retries=1，tests=7 failures=0 | PASSED，retries=1，tests=7 failures=0 |
| `bugs/bug_fwft_dout.sv` | PASSED，retries=1，tests=7 failures=0 | PASSED，retries=1，tests=7 failures=0 |
| `bugs/bug_write_when_full.sv` | PASSED，retries=1，tests=7 failures=0 | PASSED，retries=1，tests=7 failures=0 |
| `bugs/bug_reset_keeps_dout.sv` | PASSED，retries=1，tests=7 failures=0 | PASSED，retries=1，tests=7 failures=0 |

4 份修复产物 sha256 相同（`c3fd9ea19ead…`，内容相同、文件名按样本区分），与 golden `rtl/fifo.sv` 不是同一份文件。
录制落在 `out/records-p5/`（4 份，含真实端点，不入库）。

### Phase 5.5：补丁契约、隐藏测试与基准（2026-11-16）

- **只接受行级补丁**：`<<<<<<< SEARCH / ======= / >>>>>>> REPLACE`，由 `app/agent/patches.py` 确定性应用，
  校验唯一匹配、≤6 块、改动占比 ≤30%、只许改 RTL、接口不变。被拒轮次照样消耗 retry，并落成
  `generated/patches/*.json`（拒绝码 + 说明会进下一轮提示词）。整模块重写 = `EDIT_RATIO_EXCEEDED`，**不判成功**。
- **隐藏测试集**：`examples/fifo/verification_hidden/`（3 用例：更多 seed×2400 拍、定向边界、
  `UNSEEN_BY_DEFAULT_SEED` 数据通路），复用同一 Reference Model；可见过、隐藏败 = 过拟合，门禁判失败。
  Debug 节点与提示词**不得**读取该目录（canary 测试守住）。
- **基准**：12 个样本 = 8 个可修复 + 3 个负例（TESTBENCH / ENVIRONMENT / INTERFACE）+ 1 个提示注入样本。

```bash
PY=~/.venvs/cda/bin/python
$PY scripts/bench_debug.py --mode live   --runs 1 --session live2            # 真实模型，消耗配额
$PY scripts/bench_debug.py --mode replay --runs 1 --record-dir out/records-p55-live --session gate
make p55-gate PYTHON=$PY      # 确定性单测 + 红线 checksum + replay 基准
```

实测（`out/BENCH_DEBUG.json`，2026-11-13，`deepseek-v4.1-flash`）：12 次运行、`fix_rate=0.889`（8/9）、
负例 3/3 正确拒绝、`hidden_overfit=0`；`bug_fwft_dout` 两轮被 `EDIT_RATIO_EXCEEDED` 拒绝后如实 `FAILED`
（阈值未放宽）。replay 与 live 的 summary 逐项相同、每次调用都来自录制（`usage_source=recorded`）。
门禁只判确定性/安全边界，`fix_rate`/token/耗时只报告——理由见 `PROGRESS.md` Phase 5.5。

---

## HTTP API（Phase 6）

服务层在 `app/api/service.py`（状态机 + 任务编排），HTTP 只在 `app/api/app.py`（薄控制器），
EDA 逻辑仍全部在 `app/tools/eda/`。启动方式：

```bash
PY=~/.venvs/cda/bin/python
make serve PYTHON=$PY            # 等价于 $PY scripts/serve_api.py，默认 127.0.0.1:8000
$PY scripts/serve_api.py --host 127.0.0.1 --port 8001 --log-level warning
```

### 端点

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | **免鉴权**。工具状态（verilator/make/docker 真实执行 `--version`）、`isolation.requested/effective/reason`、LLM `config_status`、队列计数 |
| POST | `/runs` | 提交运行，`202` + `{run_id,status:"PENDING"}`；超队列上限 `429` |
| GET | `/runs?limit=` | 运行列表（内存中，按提交时间倒序） |
| GET | `/runs/{id}` | 运行详情：`status` / `counts` / `history` / `errors` / `isolation` / `llm` |
| GET | `/runs/{id}/report` | 通过时返回 `RunReport`；未通过或未收口 → `404` |
| GET | `/runs/{id}/artifacts` | 工件清单（含 `checksum` / `version` / `kind`） |
| GET | `/runs/{id}/artifacts/{name}?version=` | 下载单个工件，回 `X-Artifact-Checksum` / `X-Artifact-Version` / `ETag` |

### 一次真实运行

```bash
curl -s -X POST http://127.0.0.1:8000/runs -H 'Content-Type: application/json' -d '{
  "requirement": "设计一个同步 FIFO：DATA_WIDTH=8，DEPTH=16；同步高有效复位；dout 为寄存器输出（非 FWFT）",
  "spec": "spec.yaml", "rtl": "rtl/fifo.sv", "expected_tests": 7, "seed": 20261112, "max_retries": 0
}'
# → {"run_id":"api-20261116T024300Z-dc9513","status":"PENDING"}

curl -s http://127.0.0.1:8000/runs/api-20261116T024300Z-dc9513 | head -c 400
```

关键行为（每条都有测试）：

- **PASS 只来自 `results.xml`**：`status=PASSED` 与 `counts.tests/failures` 同源；e2e 用例还下载
  `results.xml` 并核对 `X-Artifact-Checksum`。缺陷样本（`bugs/bug_write_when_full.sv`）经 HTTP 提交后必为
  `FAILED` 且 `failures>0`。
- **路径只能相对示例目录**：`resolve()` 后必须在 `examples/fifo/` 内、后缀限于 `.sv/.yaml/.yml`、必须存在；
  否则 `422` 且 `context.field` 指名哪个字段越界。
- **状态机**：`PENDING → RUNNING → PASSED/FAILED/BLOCKED/NOT_INSTALLED`；未预期异常 → `ERROR`
  （只回 `INTERNAL_ERROR`，不回显堆栈）。进程重启后无内存记录 → `UNKNOWN`（`request: null`，`history` 说明原因），
  `/report` 返回 404，不根据磁盘上的 `summary.json` 猜 PASSED。
- **鉴权**：设 `CHIPDESIGN_API_TOKEN` 后除 `/health` 全需 `Authorization: Bearer <token>`（`secrets.compare_digest`）。
- **隔离**：每次运行重新 `docker info` 探测；本机 daemon 不可用 → `isolation.effective=none` + `reason`，
  `EDA_REQUIRE_DOCKER=1` 时直接失败（`IsolationUnavailableError`），不静默降级。
- **不提供取消/删除接口**：中途杀线程会留下孤儿进程，宁可不做也不做假。

实测（2026-11-16，真实 Verilator 5.050，`isolation: none`）：

| 用例 | 结果 |
|---|---|
| `tests/e2e/test_api_e2e.py`（HTTP → 真实仿真） | `2 passed in 16.75s`：golden → `PASSED`（tests=7 failures=0，artifact checksum 一致）；`bug_write_when_full` → `FAILED`（failures>0） |
| `tests/integration/test_docker_probe.py`（真实 `docker info` 对照） | `2 passed`：探测结论必须与真实输出一致，降级必须有 reason |
| `tests/integration/test_api_http.py`（不跑仿真的 HTTP 契约） | `10 passed` |
| Phase 6 新增单测（isolation / wrapper / RunManager） | `51 passed`（25 + 8 + 18） |
| 真实 uvicorn + curl 冒烟（`--port 8011`） | `/health` `tools={verilator:OK, make:OK, docker:ERROR}`；`POST /runs` → `202` → 轮询 **`PASSED`**、`counts=tests=7 failures=0 skipped=0`、`artifact_count=8` |

---

## 安全边界（必读）

先读 [`docs/security.md`](docs/security.md)。下列 API 与旧镜像描述保留其历史适用范围；新增 EDA CLI 的隔离策略和待重建镜像另见 [`docs/backend-demo.md`](docs/backend-demo.md)，旧镜像记录不代表新增工具链状态。一句话版本：

- **不可信输入默认必须有隔离**（Phase 6.6 起 fail-closed）：`POST /runs`（含 LLM 生成补丁）拿不到 docker 就直接
  `503 ISOLATION_UNAVAILABLE`，`context.reason` / `context.hint` 说明原因与开关名，runner 不启动；
- 降级到 `isolation: none` **必须显式** `EDA_ALLOW_UNSAFE_NONE=1`，且 `/health` 与运行记录会标 `unsafe: true`
  —— 不允许“无隔离但看起来安全”；
- 沙箱本身经 C-1..C-7 真实容器验证（无网络、仓库根只读、`--cap-drop=ALL`、`--pids-limit`、`--memory`、
  容器内 `timeout`），但**不是 rootless、无 uid 重映射**，9p 的 `ro` 也不是块设备级只读（见 `docs/security.md` §9）；
- 仓库根的 `.env` / `config/` 在只读挂载里**仍然可读**：挂载根是仓库根，bind mount 无法排除单个文件。
  **开发与生产均外置**：本机两份配置已迁回 WSL `~/.config/chipdesign-agent/`，真实 Docker 探测确认不可见；
  生产使用 `scripts/provision_config.sh` + `CHIPDESIGN_ENV_FILE` 指向仓库外（见 `docs/deployment.md`）。
  另：`/mnt/c` 是 drvfs，`chmod 600` 不生效（实测 `-rwxrwxrwx`），权限靠 Windows 账户 ACL；
- E1 导入白名单与 E4 文本防护**只是降低风险，不是安全边界**，挡不住精心构造的绕过；
- 镜像可复现构建已入库并**真实构建成功**（`docker/Dockerfile` + `scripts/docker_build.sh`，强制 `@sha256` 基础镜像
  + micromamba sha256 校验、固定 verilator 5.050 / python 3.12.16 / cocotb 2.1.0、非 root、无 neo4j）；
  当前镜像 `cda-eda:6.8`（`sha256:9e2a3a91…`，钉 `PIP_VERSION=26.3`）；旧镜像 `cda-eda:6.7`（`sha256:51add3d31c30…`）
  与 `cda-eda:6.5`（本机拼凑镜像）均未删除，仅供对照。
  Scout（Phase 6.7）扫出 6 个 High，Phase 6.8 追溯后确认**全部来自 `pip` 自带的 vendored 副本**，升级 pip 后
  **5 个已消除**（vendor `msgpack 1.2.4` / `urllib3 2.8.0`）；剩 1 个（pip vendored `setuptools 70.3.0`，CVE-2025-47273）
  **显式接受**——沙箱 `--network=none` 且运行时不调用 pip，但这是削弱不是修复。
  Scout 复扫（2026-11-17，v1.28.0）确认为 **0C / 1H / 23M / 3L**（policy FAILED 4/7、health C 56%）。
  **镜像供应链是“已缓解”不是“已消除”**，见 `docs/security.md` §8.8。

---

## 故障排查

| 现象 | 原因 | 处理 |
|---|---|---|
| `verilator: command not found` | 未装或 `~/.local/eda/bin` 不在 PATH | 跑 `scripts/bootstrap_eda.sh`；或 `export CHIPDESIGN_EDA_PREFIX=...` 后由 `app/runtime/env.py` 自动前置 PATH |
| `cocotb requires Verilator 5.036+` | 用了 apt 的 5.020 | 改用 conda-forge 的 5.050 |
| cocotb 编译报 `g++: No such file` | conda 编译器名为 `x86_64-conda-linux-gnu-g++` | 用脚本建的 `bin/g++` 软链，或 `export CXX=...`；`examples/fifo/Makefile` 已自动导出 |
| 仿真卡住、CPU 100% 不结束 | 测试里 `await cocotb.start_soon(Clock(...).start())` | `start_soon` 不要 await（时钟永不返回），改为 `Timer(1, unit="ns")` 等待首个沿 |
| `make` 只跑了 `clean-results` | Makefile 里自定义 target 排在 include 之前成了默认目标 | 显式写 `.DEFAULT_GOAL := sim` |
| `CommandNotAllowedError: 位置参数不得以 '-' 开头 (arg='-C')` | 白名单要求 flag 走 `flags=` | `executor.run("make.run", flags=("-C",), positionals=(dir, "RTL=..."))` |
| micromamba 引导 `SSL_ERROR_SYSCALL` | `micro.mamba.pm` 被墙 | 用镜像 conda 包（`bootstrap_eda.sh` 已内置），USTC 对 `.tar.bz2` 返回 403，走 TUNA/NJU |
| `tar (child): bzip2: Cannot exec` | 系统无 bzip2 | 用 Python `bz2` + `tarfile` 解包（脚本已内置） |
| libmamba 下载 repodata 超时 | 镜像约 230KB/s，repodata 29MB | 放宽 `~/.mambarc`：`remote_read_timeout_secs: 300`、`remote_max_retries: 10` |
| 求解报 `verilator =5.36` 不存在 | conda 把 `5.036` 归一化成 `5.36` | 固定写 `5.050`（与 `COMPAT.md` §3 一致） |
| `sudo: a password is required` | WSL sudo 需密码 | 不做 apt 安装，走 micromamba 路线 |
| `docker info` 连不上 pipe | Docker Desktop 未启动 | 启动 Docker Desktop；WSL 内还须在 Settings → Resources → WSL Integration 勾选发行版（否则报 `could not be found in this WSL 2 distro`） |
| `/health` 里 `isolation.effective` 始终是 `none` | 同上；或 `EDA_DOCKER_IMAGE` 未配置 | 看 `isolation.reason`（原文就是原因）；配好镜像并启 daemon 后重新探测（每次运行都会重探） |
| `pytest` 里 docker 用例报 `IsolationUnavailableError: EDA_DOCKER_IMAGE 未配置` | 测试用例要求真实沙箱（`require=True`），未注入镜像名 | **预期行为，不是回归**：`EDA_DOCKER_IMAGE=cda-eda:6.8 make verify PYTHON=...`；不得为此改断言或加 skip |
| `IsolationUnavailableError` | 设了 `EDA_REQUIRE_DOCKER=1` 但隔离不可用 | 属预期：要么启动 Docker，要么显式关掉该变量（不得为了变绿而改代码） |
| `POST /runs` 返回 503 `ISOLATION_UNAVAILABLE` | Phase 6.6 起不可信输入默认 fail-closed，而 docker 不可用 | 启动 Docker Desktop + 配 `EDA_DOCKER_IMAGE`；**仅本地开发**才 `EDA_ALLOW_UNSAFE_NONE=1`（会标 `unsafe: true`） |
| 测试输出 `INFRA_FAULT: docker daemon unreachable`，退出码 69 | 基础设施故障（引擎掉线/CLI 不可达），不是断言失败 | 看 Docker Desktop 是否在跑；`docker info` 确认后再重跑。`make verify` 会自动重试 1 次，仍 69 就修环境，**不要**去改测试 |
| `make verify` 只跑了 7 个 docker 用例 | 正常：C-5a/b/c 是 `docker_stress`，默认 deselect | 需要资源类验证时单独 `make docker-stress` |
| `make docker-stress` 直接失败并提示“存在其它运行中的容器” | 压测要求前后容器快照一致，默认不允许有第三方容器 | 自行停掉你的容器；或确认风险后 `CDA_DOCKER_STRESS_ALLOW_FOREIGN=1`（只比对“未新增”） |
| `scripts/docker_build.sh` 退出码 2 | 基础镜像 / micromamba 锁定参数格式不对；或新增 `EDA_TOOLS_IMAGE`、`EDA_TOOLS_MANIFEST_SHA256` 缺失 / 无效；或目标 tag 已存在 | 获授权后取得真实工具包 digest 与清单哈希，选新 tag；不填假值、不绕过校验，配置约定见 `docs/backend-demo.md` |
| 容器内 `make` 报宿主 `verilator.cpp` 不存在，或 Vtop 无法加载 `libcocotbvpi_verilator.so` | 旧普通构建缓存跨宿主/容器复用，两侧 EDA 前缀和 RPATH 不同 | Phase 8 已改为 `sim_build/{none,docker}/<tag>`，正常顺序换侧无需清理；若自行覆盖 `SIM_BUILD`，也须按模式分目录。同一模式更换工具链/镜像仍可能需要重建；旧失败与修复证据见 `out/p8_evidence.log` |
| 容器内 `NotImplementedError: HOME` / 写 `$HOME` 报 `Permission denied` | 镜像里 uid 1000 的 `HOME=/home/aw` 但目录由 root 拥有（故意如此，C-2/C-3 依赖它） | 不要把用户级缓存写 `$HOME`；需要可写目录用 `/work` 或挂载的 `sim_build`/`out` |
| `POST /runs` 返回 429 | 排队数超过 `CHIPDESIGN_API_MAX_PENDING` | 等已有运行收口，或调大队列/并发（注意 CPU） |
| `GET /runs/{id}` 返回 `status: UNKNOWN` | 进程重启过，内存里没有该 run 的记录 | 属预期：从 `/artifacts` 取工件；要完整结论请重跑该 run |
| `POST /runs` 返回 422 且 `context.field=rtl` | 路径不是示例目录内的相对路径（绝对路径 / `..` / 后缀不在白名单 / 文件不存在） | 用 `rtl/fifo.sv` 这类相对 `examples/fifo/` 的路径 |
| `No module named pip` | WSL 系统 Python 未装 pip | 用 uv 建 venv（见安装 §2），不要试图 `apt install` |
| 仿真 "通过" 但没有 results.xml | 判定逻辑错误 | 按红线视为 FAIL；PASS 必须核对 results.xml 的 tests/failures 计数 |
| 节点里改了 state 但路由/下游看不到 | 该字段未在对应的 `TypedDict` State 中声明（子图作为节点还会被父图过滤一次），LangGraph 静默丢弃 | 在 `app/state/main.py` 或 `app/state/subgraphs.py` 声明字段；单测 `_assert_declared` 会拦住这类回归 |
| `InvalidUpdateError: Expected node ... to update at least one of [...]` | 节点返回了 State 未声明的键 | 同上：先声明字段再返回 |
| `history` / `artifacts` 里同一记录重复两次 | 子图作为节点回传整个子图 State，普通 `list` 会被追加两遍 | 用 `append_unique(业务键)` / `merge_artifacts` reducer |
| `StructuredOutputError` | LLM 输出连续 3 次未过 Pydantic 校验 | 检查 prompt/JSON Schema；replay 模式下核对录制文本是否完整 |
| `LLMUnavailableError` | 未配置 LLM 客户端，或 `ScriptedLLM` 录制结果已用尽 | Phase 3 不需要 LLM（用 `--spec` 文件）；Phase 4 配 `LLM_MODE=live/record` 或补齐录制 |
| `LLM_UNAVAILABLE`：录制中没有这次调用的响应 | 需求文本 / schema hint / 模型名变了，指纹对不上 | 属预期：要么补录（`LLM_MODE=record` 重跑），要么把需求改回原来的文本；**不要**指望它自动联网 |
| `LLMUnavailableError`：record 模式必须指定录制目录 | `LLM_MODE=record` 但 `LLM_RECORD_DIR` 为空 | 加 `--record-dir <dir>` 或设置环境变量；录制不会写进默认目录 |
| 两个模型混用后报录制模型不符 | 同一目录里存了不同 `LLM_MODEL` 的响应 | 换目录，或删掉该目录的旧录制（write-once 设计不会自作主张覆盖） |
| `PROMPT_INJECTION_DETECTED` | 需求里出现指令覆盖/伪造角色/伪造围栏/伪造结论/越权执行 | 写清需求原文；如果确实只是描述性文字被误伤，调整措辞并看 `findings` |
| `LLM_UNAVAILABLE`：模型返回空内容（`finish_reason=length`） | 推理型模型先用 `reasoning_content` 把输出预算吃光 | 先看错误里的 `reasoning_tokens`（预算被推理吃掉多少），再调大 `LLM_MAX_TOKENS`（当前默认 `32768`）；单次 completion 超 24k 时日志已有 WARNING |
| 明明改了 `.env` 仍报 `NOT_CONFIGURED` | 写在别的目录、被同名环境变量覆盖，或 `CHIPDESIGN_ENV_FILE=` 为空串（等于禁用） | 启动时 stderr 会打印“已从 .env 读取：…（值不回显）”；没有这行就是没加载，用绝对路径显式传 `CHIPDESIGN_ENV_FILE` |
| `wsl -e bash -c '...'` 报 `syntax error near unexpected token '('` | PowerShell 先吞掉了引号与括号 | 把命令写进 `.sh` 文件，再 `wsl -d Ubuntu -e bash <脚本>` |
| `wsl ... kill <pid>` 等有副作用的命令报 `Wsl/Service/CreateInstance/E_ACCESSDENIED`（同形态的只读 `ps` / `cat` 却成功） | 工具沙箱的受限令牌无法创建 WSL 实例，是**沙箱权限**限制，不是 WSL 故障、也不代表目标进程不存在 | 按“权限不足”处理：跳出沙箱用同一条命令重跑（`required_permissions=all`）。不要因为该报错就判定进程已停或 WSL 坏了，也不要在沙箱内反复重试；核实结果仍用只读命令（`pgrep` / `ps`）另起一次查询 |
| 凭据已在 `~/.config/chipdesign-agent/env.qianwen`，却报 `NOT_CONFIGURED` | 非登录非交互 shell 不读 `~/.profile`，或旧终端仍指向已移除的项目路径 | 显式 `export CHIPDESIGN_ENV_FILE="$HOME/.config/chipdesign-agent/env.qianwen"` 后重新运行；新登录 shell 自动选择外置默认来源 |
| lint 有 warning 仍继续仿真 | 这是故意的：`LintSummary.clean` 只看 `exit_code`/`error_count`/超时，warning 不阻断 | 若确实要拦 warning，需改判定并同步更新测试（不得临时改） |
| Debug retry 后报告里的 lint 日志版本变了 | verify 子图在仿真前会重新 lint（证据必须对应最新 RTL） | 属预期行为：`verilator_lint/v1` 是设计阶段，`v2` 是验证阶段 |
| Debug 结论是 `FAILED`，`debug.propose` 的 summary 写「模型输出不可用」 | 模型没给出唯一的 ```` ```systemverilog ```` 代码块，或模块名不等于 `fifo`，或代码里有 TODO | 看 `history` 里该轮的 summary；**不要**放宽 `extract_systemverilog` 的校验，也不要改测试 |
| `--llm-debug` 退出码 2 / `LLM_UNAVAILABLE` | 没有 LLM 配置，或 replay 缺“带失败现场的那次调用”的录制 | 先 `smoke_llm.py --json`；debug 的 prompt 含失败现场，指纹与 Phase 4 的 spec/RTL 录制不同，需要单独录 |
| `generated/` 里出现 `_v2`… 修复文件 | 两次修复的代码内容不同（内容相同会复用同一文件） | 正常：`_vN` 是历史版本，不要删；`DebugAttempt.rtl_ref` 指向具体那一份 |
| `GraphRecursionError` | 图未收敛（典型：路由循环回自己） | 检查 `route_after_debug` 的 `0 < retries <= max_retries` 条件与 `debug_next_action` 是否被写入 |

---

## 文档索引

- [`AGENTS.md`](AGENTS.md) — 常驻规则、红线、FIFO golden 语义
- [`COMPAT.md`](COMPAT.md) — 实测环境、版本锁定、未实测清单
- [`PROGRESS.md`](PROGRESS.md) — Phase 进度与逐条命令结果
- [`BLOCKERS.md`](BLOCKERS.md) — 阻塞项、绕行方案、解除条件
- [`docs/security.md`](docs/security.md) — 安全模型（红线落点、传输与回放约束、未覆盖项）
- [`docs/plan-extended-phases.md`](docs/plan-extended-phases.md) — 第五部分：Phase 8–12 规范与验收标准
- [`docs/backend-demo.md`](docs/backend-demo.md) — 探测、综合、SVG、形式及后端用法，镜像重建前置条件与未做签核项
- `ACCEPTANCE_REPORT.md` — 最终验收报告（Phase 7 之后生成，尚未存在）
