# COMPAT.md — 环境探测与版本锁定

探测时间：2026-11-12（主机本地时间）
探测方式：`scripts/probe_env.ps1`（Windows 侧）与 `scripts/probe_env_wsl.sh`（WSL 侧），可重复执行。
原则：本文件只记录**真实执行得到**的结果；未执行的一律标注"未实测"。

---

## 完整双画布 IDE：P0 兼容基线（2026-12-03）

本节属于新方案，不将旧阶段的版本记录当作本轮工具探测，也不改变已有锁文件。

- WSL Ubuntu 使用现有 `/home/aw/.venvs/cda/bin/python`（Python 3.12.3）；离线执行 `/home/aw/.local/bin/uv tool run --offline ruff check app tests` 通过。没有联网安装或获取许可证。
- 本轮后端单元 **1940 passed**，只读迁移预检的独立 MySQL 集成 **1 passed**；前端 **432 tests passed**，typecheck/build 通过。命令与 JUnit 路径见 `PROGRESS.md` 新计划 P0 段。
- 真实 FIFO 基线使用既有受管镜像 `sha256:c6483fee6079d92b07b75bfde4800872e1bc74368e9eef5f76f369b42e800234`，冻结镜像 `sha256:e23b7c86b84694f3275b4a5350833a904dfca03440b5412d520d7c5c39a44144`。镜像内执行了 `verilator.version`、`cocotb.version`、`make.version`、`cxx.triplet.version` 和 `make.bundle_sim`，原生 XML 为 **7 tests / 0 failures / 0 skipped**；没有从旧版本表推测本轮版本输出。
- 证据：`scratch/v2-retirement-phase0-runtime-bebebe2c1959/verification.json`、`results.xml`、`run-manifest.json`；XML checksum 为 `sha256:f309fa6f1f76a57151ca06478ff00aa6092c992234a0d0867d67e8d9307fb6e2`。测试容器均已清理，未写实时库/桶。
- 该 Run 仍没有 Task/Plan 绑定，只能证明旧执行链可重复；OIDC 配置存在不等于真实 IdP 登录通过。商业 EDA、live Agent、新双画布浏览器闭环与生产容量仍未实测。

## 1. 主机实测结果

### 1.1 Windows 侧

| 项 | 实测结果 | 判定 |
|---|---|---|
| python（PATH） | 仅 `C:\Users\aw\AppData\Local\Microsoft\WindowsApps\python.exe` / `python3.exe`（Store 占位符），执行 `--version` 与 `-c` 均无输出 | NOT_INSTALLED（不可用） |
| miniconda | `C:\ProgramData\miniconda3\python.exe` → Python 3.13.9，pip 25.2（未加入 PATH） | 可用（需绝对路径调用） |
| uv | 0.11.8（`C:\Users\aw\.local\bin\uv.exe`），已托管 cpython-3.13.3 | 可用 |
| pip（PATH） | 无 | MISSING |
| git | 2.55.0.windows.5 | 可用 |
| make / gmake | 无 | MISSING |
| gcc / g++ / clang | 无 | MISSING |
| MSVC | `vswhere.exe` 不存在，无 `C:\Program Files\Microsoft Visual Studio` | MISSING |
| verilator | 无 | MISSING |
| iverilog | 无 | MISSING |
| yosys | 无 | MISSING |
| gtkwave | 无 | MISSING |
| docker CLI | 28.3.2（**Phase 0 历史值**；当前 **29.9.3**，见 §9.1c） | 可用 |
| docker daemon | Phase 0/6：`docker info` 连接 `dockerDesktopLinuxEngine` 失败（未运行）；**Phase 6.5：WSL 集成打开后 `docker info` 退出码 0**（**Phase 6.5 历史值** Server 28.3.2 / Docker Desktop 4.44.3；当前 29.9.3 / 4.99.0，见 §9.1c） | 可用（Phase 6.5 起） |
| LLM 环境变量 | `LLM_MODE` / `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` / `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `ANTHROPIC_API_KEY` / `DASHSCOPE_API_KEY` 全部 NOT_SET（只报有/无，不读值） | 无 Key |

> 2026-11-21：GTKWave 外部查看器集成已删除（`app/tools/eda/viewer.py`、`/v2/viewers`、`/v2/runs/{id}/waveform/open`、`scripts/install_viewer.sh`）。上表的 gtkwave 行仅保留为历史探测记录，项目不再依赖该工具，也不再探测它。

### 1.2 WSL 侧（默认发行版 Ubuntu）

| 项 | 实测结果 | 判定 |
|---|---|---|
| 发行版 | Ubuntu 24.04.4 LTS，amd64，WSL2（另有 docker-desktop 发行版，Stopped） | 可用 |
| python3 | 3.12.3（`/usr/bin/python3`） | 可用 |
| pip / ensurepip / venv | `No module named pip`、`No module named 'ensurepip'` | MISSING（需 python3-pip / python3-venv，apt 需 sudo） |
| git | 可用 | 可用 |
| uv | `/home/aw/.local/bin/uv` 存在 | 可用（免 sudo 的 Python 环境备选） |
| make / gcc / g++ | 均无 | MISSING |
| verilator / iverilog / yosys | 均无 | MISSING |
| sudo | `sudo -n true` 失败：`a password is required` | **阻塞（无法自动 apt 安装）** |
| apt verilator 候选版本 | `5.020-1`（noble/universe） | 版本不满足，见 §2 |
| 磁盘 | `/` 1007G，可用 954G | 充足 |
| 网络 | `https://conda.anaconda.org/conda-forge/linux-64/repodata.json` 返回 HTTP 200 | 可用 |

---

## 2. 官方文档核对（cocotb ↔ Verilator）

| 来源 | 结论 |
|---|---|
| docs.cocotb.org/en/stable/simulator_support | **cocotb 支持 Verilator 5.036+**；Icarus **11.0+** |
| docs.cocotb.org/en/stable/release_notes（cocotb 2.x） | cocotb 2.0 起将 Verilator 最低版本提高到 **v5.036**，并重写 Verilator evaluator loop（性能与事件语义变化） |
| docs.cocotb.org/en/v1.9.2/simulator_support | cocotb 1.9 支持 Verilator **5.022+** |

被否决的组合及原因：

1. **apt verilator 5.020 + cocotb 2.x** → 5.020 < 5.036，不满足。
2. **apt verilator 5.020 + cocotb 1.9** → 5.020 < 5.022，仍不满足。
3. **apt verilator 5.020 + cocotb 1.8.x** → 版本能凑合，但需回退到旧 Runner/API，违反"使用当前稳定 LangGraph/LangChain 与稳定 cocotb API"的约束，且 1.x 与 2.x Runner 差异大，后续 Phase 4/5 的收益无法保证；**否决**。
4. **Windows 原生 Verilator** → 需 MSVC 或 MinGW（本机均无），且无 make；cocotb 官方也建议 Linux；**否决**。
5. **源码编译 Verilator** → 需 g++/make/flex/bison/autoconf，apt 安装需 sudo（当前不可用）；**保留为备选**，一旦拿到 sudo 即可回退到此路径。

---

## 3. 版本锁定（Phase 1 起严格遵守）

| 组件 | 锁定版本 | 依据 |
|---|---|---|
| 运行平台 | WSL2 Ubuntu 24.04.4 LTS（amd64） | 唯一具备可控工具链补装路径的环境 |
| Python | 3.12.x（conda 环境内），系统 3.12.3 | WSL 自带 3.12.3；langgraph 需 ≥3.10 |
| Verilator | **5.050** | 满足 cocotb 2.x 的 ≥5.036；conda-forge linux-64 有 `verilator-5.050-py312pl5321h9d6c286_1.conda`（已核对 anaconda API）。备选 5.054（同源，较新） |
| cocotb | **2.1.0** | PyPI 最新稳定（requires_python ≥3.9） |
| Icarus Verilog | 未安装 | cocotb 2.x 需 11.0+；仅作为"兼容子集"Adapter 占位，P0 不依赖 |
| LangGraph | 1.2.20 | PyPI 最新稳定（requires_python ≥3.10）；Phase 3 实测：主图 + 三个子图、条件边、`recursion_limit` 均正常 |
| LangChain | 随 LangGraph 兼容范围，Phase 1 用 pip 解析后写入锁定文件 | 未直接使用（Phase 3 不依赖 LangChain 高层 API） |
| PyYAML | 6.0.3 | `spec.yaml` → `DesignSpec` 的解析实测通过（Phase 3 显式声明，不再依赖传递依赖） |
| pydantic | 2.14.3 | PyPI 最新稳定 |
| pytest | 9.2.0 | PyPI 最新稳定 |
| FastAPI | 0.162.5 | PyPI 最新稳定（P1 使用） |
| Linux 侧（WSL） | Phase 6：`docker info` 为 WSL shim，退出码 1；Phase 6.5：退出码 0（Server 28.3.2，**历史值**；当前 29.9.3，见 §9.1c） | Phase 6 降级 `isolation: none`；Phase 6.5 起 `isolation: docker` 真实生效 |

**锁定方式**：Phase 1 用 `uv pip compile`（或 `pip freeze`）生成 `requirements.lock`，之后所有可复现命令引用该文件；版本升级必须改本文件并说明理由。

---

## 4. 安装方案（免 sudo 路线）

### 4.1 Python 环境（Phase 1 已完成，实测可用）

WSL 系统 Python 3.12.3 缺 `pip/ensurepip/venv`，但 WSL 内**已有 uv 0.13.3**，因此不需要 conda、不需要 sudo：

```bash
uv venv -p 3.12 ~/.venvs/cda
uv pip install --python ~/.venvs/cda/bin/python pydantic==2.14.3 pytest==9.2.0 langgraph==1.2.20
```

实测结果：venv 使用 `/usr/bin/python3.12`（3.12.3）；安装成功并解析出 `langchain-core 1.8.0`、
`langgraph-checkpoint 4.3.1`、`typing-extensions 4.16.0` 等传递依赖。
锁定文件由 `uv pip compile pyproject.toml --extra dev -o requirements.lock` 生成（136 行）。

> `uv venv` 能成功是因为 uv 自带 venv 实现，不依赖系统 `ensurepip`。

### 4.2 EDA 链（Phase 2 已完成，实测可用）

WSL Ubuntu 内用 micromamba 建独立前缀环境，conda-forge 同时提供 Verilator、Python 与 C++ 工具链，从而绕开 apt/sudo。
脚本：`scripts/bootstrap_eda.sh`（已真实执行成功）。

实测安装结果：

| 组件 | 实测版本 | 命令 |
|---|---|---|
| micromamba | 2.9.0 | `~/.local/micromamba/bin/micromamba --version` |
| Verilator | 5.050（conda-forge build） | `~/.local/eda/bin/verilator --version` |
| Python | 3.12.16 | `~/.local/eda/bin/python --version` |
| cocotb | 2.1.0 | `~/.local/eda/bin/python -c "import cocotb;print(cocotb.__version__)"` |
| g++ | 16.2.0 | `~/.local/eda/bin/g++ --version` |
| GNU Make | 4.4.1 | `~/.local/eda/bin/make --version` |

网络与工具链的实测约束（后续 Phase 复装必须遵守）：

1. `micro.mamba.pm` 不可达（OpenSSL SSL_ERROR_SYSCALL）；从 TUNA 镜像的 conda-forge 目录取
   `micromamba-2.9.0-0.tar.bz2`（USTC 对该文件返回 403）。
2. 系统无 `bzip2` → 用 Python `bz2` 模块解包 conda 包（脚本已内置）。
3. 镜像吞吐约 230KB/s，conda-forge repodata 单文件 29MB → 必须放宽 `~/.mambarc`：
   `remote_read_timeout_secs: 300`、`remote_max_retries: 10`。
4. conda 会把 `verilator=5.036` 归一化成 `5.36` 导致求解失败 → 必须写 **5.050**（与 §3 一致）。
5. conda 编译器名为 `x86_64-conda-linux-gnu-g++`；verilator 生成的 makefile 默认找 `g++` →
   在 env 内建 `g++`/`gcc` 软链，并在 `examples/fifo/Makefile` 里 `export CXX`。

> 环境前缀由环境变量 `CHIPDESIGN_EDA_PREFIX` 控制（默认 `~/.local/eda`），代码中不写死任何厂商路径（红线 7）。

---

## 5. 环境探测实测（`scripts/probe_env.py`，2026-11-12 Phase 2 复测）

命令：`~/.venvs/cda/bin/python scripts/probe_env.py`（WSL 内，真实执行；探测时会把 `CHIPDESIGN_EDA_PREFIX/bin` 前置到 PATH）

| 工具 | 状态 | 版本 | 可执行文件 |
|---|---|---|---|
| verilator | **OK** | 5.050 | `/home/aw/.local/eda/bin/verilator` |
| make | **OK** | 4.4.1 | `/home/aw/.local/eda/bin/make` |
| yosys | NOT_INSTALLED | - | - |
| sby | NOT_INSTALLED | - | - |
| openroad | NOT_INSTALLED | - | - |
| docker | **OK** | Server **29.9.3** / Desktop **4.99.0**（当前生效值，§9.1c）；Phase 6.5 曾为 28.3.2 / 4.44.3 | `/usr/bin/docker` |

说明：

1. `verilator` 的版本串保留工具原文 `5.050`（Phase 3.5 修正：此前被归一化成 `5.50.0`，与 `verilator --version` 不一致）。
   比较时才由 `VersionParts` 切分为 `(5, 50, 0)`，`5.050 ≥ 5.036` 满足 cocotb 2.x。
2. `docker` 在 Phase 6 是 **ERROR**（可执行文件存在但 daemon 未运行）；Phase 6.5 打开 WSL 集成后为 **OK**，
   `detail=Server Version 28.3.2`（BLOCKER-002 已解除）。Phase 6.8 复测到 **Server 29.9.3**（Docker Desktop 4.99.0），
   `detail` 随之变化，版本门禁不钉小版本，详见 §9。
3. 探测逻辑与版本门禁已由单元测试覆盖：伪造 `verilator 5.020` → `UNSUPPORTED`；`5.050` → `OK`；
   二进制缺失 → `NOT_INSTALLED` 且 `version` 必须为 `None`（红线 2）。

---

## 6. 未实测项（必须在对应 Phase 回填）

| 项 | 状态 | 回填时机 |
|---|---|---|
| conda-forge Verilator 与 cocotb 2.1.0 的实际联调 | **已实测**（Phase 2：7 用例全跑通） | 已完成 |
| cocotb 编译 C++ 时的编译器选择 | **已确认**：需 `g++` 软链 + `CXX`，否则找不到编译器 | 已完成 |
| results.xml 字段与 tests/failures 计数的一致性 | **已实测**：`tests=7 failures=0 skipped=0` 与日志一致 | 已完成 |
| LangGraph 1.2.20 子图/条件边/递归上限行为 | **已实测**：主图 + 3 子图真实运行，`recursion_limit=100` 未触发 | 已完成 |
| 子图输出通道限制（未声明字段被静默丢弃） | **已实测**：Parent State 未声明的通道会被丢弃，节点更新看似生效实则丢失 | 已完成，已写入 Git 历史中的 `PROGRESS.md` Phase 3 缺陷 2/3 |
| Verilator `--lint-only` 输出解析 | **已实测**：golden `errors=0 warnings=0`；`bug_fwft_dout` `warnings=1 errors=0` | 已完成 |
| PyYAML 6.0.3 解析 spec.yaml | **已实测**：`examples/fifo/spec.yaml` → `DesignSpec` 通过 | 已完成 |
| Icarus 11+ 兼容子集 | 未安装 | 视需要 |
| Yosys 综合 | 未安装 | P2 |
| Questa / VCS / Vivado | 无 | P2（只做接口与错误状态） |
| Docker 隔离与资源限制 | **已实测**（Phase 6.5）：`isolation=docker` 下容器内真实仿真 `tests=7 failures=0 skipped=0`；逃逸负例 10 例 `-m docker` 全绿（无网络 / 只读源码 / CapEff=0 / pids+memory+超时生效） | 已完成（证据 `out/p65_docker_evidence.log`） |
| MySQL / MinIO | 无 | P2 |
| LLM live/record 模式 | **已实测**（Phase 4 / Phase 5 / Phase 5.5）：真实端点 + `deepseek-v4.1-flash`，record → replay 指纹校验通过；Phase 5.5 live 基准 12 次调用 | 已完成 |
| Verilator 波形开关（cocotb 2.1） | **已实测**（Phase 3.5）：Verilator 用 `VERILATOR_TRACE=1`（不是 `WAVES=1`），产出 `dump.vcd` 落在 make 的 `-C` 目录 | 已完成 |
| 版本解析的边界值（5.036） | **已实测**（Phase 3.5）：`5.036` 判 OK 且保留原文；`5.020` 判 UNSUPPORTED | 已完成 |
| CI 严格模式（`make strict`）| **已实测**（Phase 3.5）：`-W error` 通过；`CDA_STRICT_CI=1` 下任何 skip 使退出码为 1 | 已完成 |
| 参数化 Makefile（`RTL` / `TEST_MODULE` / `VERIF_DIR` / `RESULTS_TAG` / `EXPECTED_TESTS`） | **已实测**（Phase 5.5）：隐藏测试集用 `VERIF_DIR=verification_hidden EXPECTED_TESTS=3` 跑通，结果落在独立 `RESULTS_TAG` 目录 | 已完成 |
| 多 seed 仿真（`FIFO_SEED`） | **已实测**（Phase 5.5）：默认 seed 7/7 通过；seed 20261113/20261114 各 6/1；隐藏集 0/3（`bug_seed_specific`） | 已完成 |
| sby / 求解器版本组合 | 未安装 | Phase 9 开头探测，写入本文件 §9 |
| OpenROAD ↔ PDK 搭配 | 未安装 | Phase 12 开头探测，写入本文件 §12 |
| Verilator 行/翻转覆盖与 `verilator_coverage` 输出格式 | **已实测**：5.050，LCOV/dat/summary 四组真实报告；编译显式启用 line/toggle，不使用启用全部类型的 `--coverage` | Phase 8，见 §10 |
| cocotb 运行环境（conda EDA env）能否导入 pydantic 测试侧驱动 | **已实测（需补装）**：2026-11-20 在 `~/.local/eda` 装入 pydantic 2.14.3 / pydantic-core 2.50.4 / annotated-types 0.8.0 / typing-extensions 4.16.0 / typing-inspection 0.4.5 后，async_fifo 可见与隐藏各 3 次真实仿真 `tests=1 failures=0`；未装前 Phase 10 测试模块在导入阶段即 `ModuleNotFoundError: pydantic` | Phase 10，见 Git 历史中的 `PROGRESS.md` 同名小节 |
| Docker 镜像内的 C++ 编译器别名 | **运行时已回退、镜像仍未加别名**（2026-11-20）：`cda-eda:6.5/6.8` 只有 `x86_64-conda-linux-gnu-g++`；现已由 `whitelist.py` 的 `cxx.triplet.version` + `build.py` 回退探测 + `simulation.mk` 的 `CXX/CC` 回退共同兜住，Docker 隔离下构建键与编译均可用；`docker/Dockerfile` 另加了 `g++`/`gcc` 软链，供下次重建生效 | §9.6；`BLOCKERS.md` BLOCKER-006 已解除 |
| Docker 镜像内 cocotb 侧能否导入 pydantic | **已实测（6.9 修复）**：`cda-eda:6.8` 缺 pydantic，Docker 隔离仿真在导入阶段 `ModuleNotFoundError`；补装后在 `cda-eda:6.9` 内 `1/0/0` 通过 | §9.6 |

---

## 7. Phase 5.5 复测（2026-11-16）

工具链**未变**：Verilator `5.050`、cocotb `2.1.0`、GNU Make `4.4.1`、Python `3.12.3`（`~/.venvs/cda/bin/python`）。
Phase 5.5 没有新增第三方依赖：补丁解析/应用是纯标准库，基准脚本只调用已有的 `make` + `check_results.py`。

| 复测项 | 结果 |
|---|---|
| `pytest tests -q`（含真实仿真） | `405 passed in 301.87s`，退出码 0（早一次 `310.84s`） |
| `make verify`（strict + FIFO 真实仿真 + `p55-gate`） | `VERIFY_EXIT=0`；strict `405 passed in 263.88s`；`TESTS=7 PASS=7 FAIL=0`；门禁「通过」 |
| `bench_debug.py --mode replay`（独立两次 + 门禁内两次） | 每次 summary 相同；`usage_source=recorded`；补丁日志文件数 66 → 66（幂等） |
| `bash out/p55_seed_evidence.sh` | 4 次 `make`，退出码 0 / 2 / 2 / 2（见 Git 历史中的 `PROGRESS.md` Phase 5.5） |

环境注意项（已踩过，写入故障排查）：WSL 非登录 shell 不包含 `~/.local/eda/bin`，跑 `make` / `verilator` 前必须
`export PATH="$HOME/.local/eda/bin:$PATH"`；`wsl -e bash -lc '...'` 里的 `|` 会被 PowerShell 拆开，复杂命令写成 `.sh`。

---

## 8. Phase 6 复测（2026-11-16）

EDA 与 Python 工具链**未变**：Verilator `5.050`、cocotb `2.1.0`、GNU Make `4.4.1`、Python `3.12.3`。
Phase 6 新增 Web 层依赖（`uv pip install --python ~/.venvs/cda/bin/python …` 安装，真实解析结果）：

| 组件 | 锁定版本 | 实测依据 |
|---|---|---|
| fastapi | **0.162.5** | `importlib.metadata.version('fastapi')` |
| starlette | **1.10.0** | fastapi 0.162.5 的传递依赖，未手工固定 |
| uvicorn | **0.54.0** | `scripts/serve_api.py` 起服务、`/health` + `POST /runs` 真实跑通 |
| httpx | **0.28.1** | TestClient 依赖（dev 组） |

说明：WSL 的 venv 由 uv 创建，**没有 pip**（`python -m pip` 报 `No module named pip`），
探包用 `importlib.metadata`，安装用 `uv pip install --python ~/.venvs/cda/bin/python`。

Docker 实测：Phase 6 与 Phase 6.5 是**两个不同结论**，都被保留（同一台机器，不同时刻）：

| 时间 | 命令 | 真实输出 | 结论 |
|---|---|---|---|
| Phase 6 | `docker info`（WSL） | `The command 'docker' could not be found in this WSL 2 distro.`，退出码 1 | **ERROR**（CLI 是 Windows 侧入口的 shim，WSL 集成未启用） |
| Phase 6 | `resolve_sandbox(..., requested=docker)` | `effective=none` + `reason="docker daemon 不可用：…"` | 降级有据 |
| **Phase 6.5** | `docker version` / `docker info`（WSL） | 退出码 **0**；`Server: Docker Desktop 4.44.3 (202357)`、`Version: 28.3.2`、`OS/Arch: linux/amd64` | **OK** |
| **Phase 6.5** | `probe_docker(executor)`（`/health`） | `status=OK`、`detail=Server Version 28.3.2` | 每次重新探测，不缓存 |
| **Phase 6.5** | 容器内 `make -C examples/fifo` | `TESTS=7 PASS=7 FAIL=0 SKIP=0`，`results.xml` 的 `hostname` 为容器 ID | 真实容器内仿真 |

镜像 `cda-eda:6.5`：`Id=sha256:97ab27db6c9831494304c42a723d743d8e32350cefd3c824a225b313e2e8acf9`，811,756,196 B，
`amd64/linux`，内含 `verilator 5.050 / make 4.4.1 / g++ 16.2.0 / python 3.12.16 + cocotb 2.1.0 / perl 5.44`。
**供应链限制**：本机 Docker Hub 不可达（`registry-1.docker.io:443` 超时），镜像以本地 `neo4j:5` 为基线 +
宿主 `~/.local/eda` 同路径副本构建，该 digest 只在本机有意义，不得当作供应链保证。

Phase 6 的运行记录（含 e2e、真实 uvicorn 冒烟）为 **`isolation: none`**；Phase 6.5 之后的 API 运行均为
**`isolation: docker`**（`/health` `effective=docker`、`mounts.read_only=true`）。逃逸负例与适用边界见
`docs/security.md` §8.5 / §9。

Docker 侧的下一次实测（Engine 29.9.3 / Desktop 4.99.0）与镜像 `cda-eda:6.8` 见 §9；上表中 28.3.2 与
811,756,196 B 是 **Phase 6.5 的历史结论**，保留不改写。

---

## 9. Phase 6.8 复测（2026-11-17）

机器重启过、Docker Desktop 全量与 scout 都升了版本，所以这一节的数字**全部重新实测**，不沿用 Phase 6.7 的记录。

### 9.1 Docker 与镜像构建链

| 项 | Phase 6.7 记录 | Phase 6.8 实测 | 取数命令 |
|---|---|---|---|
| Docker Engine | 28.3.2 | **29.9.3** | `docker version --format '{{.Server.Version}}'` |
| Docker Desktop | 4.44.3 | **4.99.0** | 文件版本 `Docker Desktop.exe` |
| docker scout | 1.18.2 | **1.28.0（已登录，复扫完成）** | `docker scout version`；`quickview` 无需再登录 |
| 镜像 | `cda-eda:6.7` | **`cda-eda:6.8`** | `docker image inspect` |
| `IMAGE_ID` | `sha256:51add3d31c30…` | **`sha256:9e2a3a9129d75341db0e2246e99e68298b715a261883f61b6b20b8d356380c48`** | 同上 |
| `.Size` | 488,399,980 B | **1,986,217,672 B** | 同上 |

`.Size` 的差异**不是镜像变大 4 倍**：同一 `IMAGE_ID` 在 Engine 29.x 里报 1,967,853,844 B（≈`docker images` 的 1.97GB），
即 `.Size` 口径从压缩层大小改成了未压缩大小。Phase 6.7 的 488,399,980 B 是旧口径的历史值，两行并存不矛盾。

### 9.1b 镜像重建（2026-11-17，宿主侧一次 prune 之后）

宿主执行过一次 Docker 清理，实测后果：`docker images -a` 为空、`docker system df` 报 `Images 0 / Containers 0 / Build Cache 0`，
14 个 volume 保留（含 `llmentor-env_*`）。`mineru-api` 容器同时消失，按用户指示**不恢复**。
镜像用 §9.3 同一组参数重建（`BASE_IMAGE` 取 daocloud 前缀 + 同 digest、`MAMBA_URL` 走 gh-proxy、
`CONDA_CHANNEL` 走 USTC），本轮实测：

| 项 | 重建后实测值 | 取数命令 / 证据 |
|---|---|---|
| `IMAGE_ID` | `sha256:ec23ab19df63ecb7f33c001bd9a3405d4c1e7ad5cf2783aea3a146e5c338a3a0` | `docker image inspect`；`out/e1/docker_build_6.8.log` |
| `.Size` | 1,986,217,825 B | 同上（Engine 29.9.3 口径） |
| 容器内工具链 | verilator 5.050 / make 4.4.1 / python 3.12.16 / cocotb 2.1.0 / uid 1000 / `NEO4J_ABSENT` | 构建脚本自检段 |
| 供应链自检 | pip 26.3；vendored msgpack 1.2.4、urllib3 2.8.0、setuptools 70.3.0；`import msgpack` / `import urllib3` 仍 `ModuleNotFoundError` | 同上 |
| 隔离负例 | `pytest tests/integration/test_docker_isolation.py -m "docker and not docker_stress"` → **7 passed, 3 deselected，exit 0（25.91s）** | `out/e1/docker_isolation.log` |
| 真实仿真 | `pytest tests/integration/test_fifo_simulation.py -m docker` → **2 passed，exit 0（37.09s）**，宿主→容器→宿主三段构建目录分区成立 | `out/e1/docker_fifo_sim.log` |
| 残留 | `docker ps -a` 空；末尾 `docker info` 退出码 0 | `out/e1/docker_verify_6.8.log` |

新 digest 与 §9.1 的 `sha256:9e2a3a91…` 不同属于预期（repodata 随时间变化），**旧值保留不改写**；
WSL 侧本轮**未重装任何东西**：`~/.local/eda`（verilator 5.050 + cocotb 2.1.0 + make + g++）与
`~/.venvs/cda` 依赖清单实测完好。构建期唯一告警为 `InvalidDefaultArgInFrom`（`ARG BASE_IMAGE` 无默认值），历史已知，不影响内容。

### 9.1c Phase E1 收尾复核（2026-11-17，镜像重建之后）

**事故记录**：用户在清理 Docker 的 vhdx 虚拟磁盘时误操作，导致本地镜像/容器/构建缓存被清空
（`docker images -a` 为空、`docker system df` 报 `Images 0 / Containers 0 / Build Cache 0`，
14 个 volume 保留）。**不是** Agent 执行过 `docker prune`；`mineru-api` 镜像与容器同时消失，
按用户指示**不恢复**。恢复方式：用 §9.3 同一组固定参数重建 `cda-eda:6.8`。

**当前 Docker 实际版本**（`docker info` exit 0；Desktop 文件版本取自 `Docker Desktop.exe`）：

| 项 | 实测值 | 取数命令 |
|---|---|---|
| Docker Desktop | **4.99.0 (245822)** | `(Get-Item 'Docker Desktop.exe').VersionInfo.FileVersion` |
| Client | **29.9.3**（API 1.56） | `docker version --format '{{.Client.Version}}'` |
| Server | **29.9.3** | `docker info --format '{{.ServerVersion}}'` |
| containerd | `b7a25261e029d68978bbf290df0a62fc819b3c51` | `docker info --format '{{.ContainerdCommit.ID}}'` |
| runc | `v1.5.2-0-g29dd3dc2` | `docker info --format '{{.RuncCommit.ID}}'` |
| OS/Arch / driver | `Docker Desktop` / `x86_64` / `overlayfs` | 同上 |

> 历史记录里 Phase 0/6.5 的 `28.3.2 + Desktop 4.44.3` 是**旧环境事实**，保留不改写；
> 本节是当前生效值。**Docker Desktop 4.44.3 的表述到此为止，不再作为当前版本引用。**

**镜像标识对照**（重建后已不同于 6.8 原版 → 旧扫描结论不适用于新镜像）：

| 项 | 6.8 原版（Phase 6.8） | 6.8 重建后（本轮） |
|---|---|---|
| `IMAGE_ID` | `sha256:9e2a3a9129d75341db0e2246e99e68298b715a261883f61b6b20b8d356380c48` | `sha256:ec23ab19df63ecb7f33c001bd9a3405d4c1e7ad5cf2783aea3a146e5c338a3a0` |
| `RepoDigests` | 无（本地构建，未 push） | **无**（`docker image inspect` 的 `.RepoDigests` 为空数组） |
| `IMAGE_ID` 短 | `9e2a3a91…` | `ec23ab19…` |
| 基础镜像 digest | `ubuntu:24.04@sha256:77eb101c607d6e3d4f5ad0c8a02c2136c689b98aba1f359e6502ba517e5c57ec` | **同一固定 digest**（`docker_build.sh` 默认值未改） |
| 构建源 | daocloud 镜像站（base）+ gh-proxy（micromamba）+ USTC（conda-forge） | **同参数**；`MAMBA_SHA256` 仍为 `366cd9cd…` |

**两句必须同时成立的结论**：① 基础镜像 digest 与 `MAMBA_SHA256` 未变，说明构建输入仍锁定在已固定值；
② `IMAGE_ID` 变了，说明重建产出的层与 6.8 原版**不同**——所以「镜像已不同于 6.8 原版」成立。
两者不矛盾：固定 digest 只保证基础镜像与下载物一致，不保证最终层哈希一致（时间戳、conda 索引解析顺序、
包版本漂移都会变）。

**容器内工具链复核**（`image_selfcheck.sh` 只读执行，exit 0）：verilator **5.050** / python **3.12.16** /
cocotb **2.1.0** / make 4.4.1 / `uid=1000` / `HOME=/home/aw`（目录 root 所有 0755）/ 无 `/home/ubuntu` /
`NEO4J_ABSENT`、无 java、无 node。与固定值逐项一致。

**Scout 重扫（2026-11-17，scout v1.28.0，已登录）**——扫的是**重建后**的镜像：

| 项 | Phase 6.8 旧扫描（digest `9e2a3a91`） | 本轮重扫（digest `ec23ab19`） |
|---|---|---|
| 总计 | 0C / 1H / 23M / 3L | **0C / 1H / 23M / 3L** |
| 唯一 High | pip vendored `setuptools 70.3.0`（CVE-2025-47273，CVSS 7.7，fixed 78.1.1） | **同上，包名与 CVE 完全一致** |
| 基础镜像 | ubuntu:24.04 → 0C 0H 20M 2L | **同上** |
| Policy / Health | FAILED (4/7) / C (56%) | **FAILED (4/7) / C (56%)** |
| copyleft 包 | 414 | **414** |

不写成「无漏洞」：仍有 1 个 High（不可达的 pip vendored 副本）、policy 未过 4/7 中的 3 项。
数字恰好一致**不能**反推「两个镜像等价」——它们 `IMAGE_ID` 不同，扫描对象也不同，只是 CVE 结论重合。

**2026-11-18 复核（同一 `IMAGE_ID ec23ab19df63`，scout v1.28.0）**：`0C 1H 23M **4L**`、基础镜像 `0C 0H 20M 3L`，
policy 仍 `FAILED (4/7)` / health `C (56%)`，唯一 High 仍是 `setuptools 70.3.0`。
Critical/High/Medium 三项与 11-17 逐项相同，**Low 多 1 个**：镜像 digest 未变，属 Scout 公告库漂移，不是新增漏洞、也不是修复。
原始输出：`out/e15/d09_scout_68_20261118.log`。**同时发现证据缺口**：11-17 那次号称扫 `ec23ab19`，
但落盘的 `out/p68_scout_*_utf8.log` 打印的 digest 是 `9e2a3a91`，即那份数字没有可核对的原始日志（见 `docs/security.md` §8.9）。

**离线备份（2026-11-18，`docker save`）**：

| 项 | 值 |
|---|---|
| 路径 | `~/.local/share/chipdesign-agent/images/cda-eda-6.8-ec23ab19df63.tar`（WSL ext4，**在 `out/` 之外**） |
| 大小 | `492,357,120 B`（≈ 469.5 MiB；注意与 `docker image inspect .Size` 的 1.99 GB **不是同一口径**，后者是未压缩层合计） |
| sha256 | `77b601a910ef48bca4186911c4904c67c9665ad46852fb21798baa7bb54095c5`（sidecar 文件 `.tar.sha256` 同目录，`sha256sum -c` → `OK`） |
| 回读校验 | `index.json` 的 manifest digest = `sha256:ec23ab19df63…`、`io.containerd.image.name= docker.io/library/cda-eda:6.8`；`manifest.json` 列出 9 个 layer，tar 内含 `blobs/sha256/ec23ab19df63…`；`TAR_READ_OK` |
| 恢复方式 | `docker load -i <tar>`（未在本机执行回灌，避免覆盖现有同名 tag） |
| 证据 | `out/e15/d10_docker_save.log`、`out/e15/d11_save_verify.log` |

### 9.2 容器内 Python / pip

| 项 | `cda-eda:6.7` | `cda-eda:6.8` |
|---|---|---|
| `pip --version` | 26.2.2 | **26.3**（`ARG PIP_VERSION=26.3` 钉住） |
| `pip/_vendor/vendor.txt` msgpack | 1.1.2 | **1.2.4** |
| 同上 urllib3 | 2.7.0 | **2.8.0** |
| 同上 setuptools | 70.3.0 | 70.3.0（**未变**，pip 26.3 仍 vendored 此版本） |
| 独立 `setuptools`（site-packages） | 84.2.1 | 84.2.1 |
| `import msgpack` / `import urllib3` | `ModuleNotFoundError` | `ModuleNotFoundError`（仍无独立安装） |

结论：Scout 报的 6 个 High 全部映射到 `pip/_vendor/` 下的副本，不在仿真运行时路径上；处置与不可达论证见
`docs/security.md` §8.8。**版本探测方式也有变化**：宿主 venv 由 uv 创建、没有 pip，`pip index versions` 不可用，
改用 stdlib 访问 PyPI JSON API（`https://pypi.org/pypi/<pkg>/json`）并下载 wheel 只读 `vendor.txt`、不安装。

### 9.3 构建源可覆盖（digest / 哈希校验一处未放松）

构建期遇到三次真实网络失败（frontend 拉取超时、GitHub 资产 `curl: (18) Transferred a partial file`、
conda-forge 单包 partial file 卡 42–50 分钟），因此把三个源做成可覆盖参数；**校验强度不变**：

| 参数 | 默认值 | 本次构建取值 | 保真手段 |
|---|---|---|---|
| `BASE_IMAGE` | `ubuntu:24.04@sha256:77eb101c…` | `docker.m.daocloud.io/library/ubuntu:24.04@sha256:77eb101c…` | digest 相同，docker 拉取时自行校验 |
| `MAMBA_URL` | GitHub release 官方地址 | `https://gh-proxy.com/https://github.com/…` | `MAMBA_SHA256` 逐字节校验不变 |
| `CONDA_CHANNEL` | `conda-forge` | `https://mirrors.ustc.edu.cn/anaconda/cloud/conda-forge` | conda 包自带签名/校验和 |

另：`docker/Dockerfile` 删掉了 `# syntax=docker/dockerfile:1`（Hub 不可达时会在 `resolve image config` 阶段直接失败），
并为 micromamba 写 `/root/.mambarc`（`remote_read_timeout_secs: 300`、`remote_max_retries: 10`）。
这些都属于**构建侧可用性**调整，不改变镜像内容与锁定版本；逐条失败日志见 Git 历史中的 `PROGRESS.md` Phase 6.8 与 `out/p68_*.log`。

### 9.4 未实测 / 未完成

1. **Scout 复扫已完成**（2026-11-17，scout v1.28.0，已登录）：`cda-eda:6.8` = **0C / 1H / 23M / 3L**，
   唯一 High 为 pip vendored `setuptools 70.3.0`（CVE-2025-47273，修复版 78.1.1）；policy 仍 `FAILED (4/7)`、
   health `C (56%)`。证据 `out/p68_scout_quickview_utf8.log`、`out/p68_scout_cves_ch_utf8.log`。
   首次复扫失败**不是登录问题**：当时 `auth.docker.io` / `registry-1.docker.io` / `hub.docker.com` 被 DNS 污染或不可达
   （解析到 31.13.95.18 / 104.244.43.208 / 199.96.62.17，443 不通；无代理），scout 无法验证 token 才报“请登录”；
   凭据一直在 desktop credential store 里。取证见 `out/p68_scout_login_probe.ps1/.log`。
2. yosys / sby / openroad 仍 **NOT_INSTALLED**（Phase 9 / 12 回填）。
3. **凭据位置（Phase 8 收尾更新）**：两份完整配置已按用户新要求迁回 WSL `~/.config/chipdesign-agent/`，
   逐字节校验一致、目录 700 / 文件 600，项目副本已移除，仓库根 `.env` 不存在。
   WSL `~/.profile` / `~/.bashrc` 仅在变量未设置且默认文件存在时导出外置 `env.qianwen`，保留显式路径/空字符串。
   登录与交互 shell 各 3 项选择测试通过；真实 EDA Docker 探测外置及项目旧路径均不存在，exit 0。
   本次不调用在线模型、不复测鉴权；证据 `out/p8_evidence.log`。非登录非交互 shell 需显式 export。
4. **多模型来源（2026-11-17）**：外置目录下 `env.qianwen`（`deepseek-v4.1-flash`，默认来源）与 `env.qwen`
   （`qwen4-max`，`LLM_RECORD_DIR=out/records-qwen`）。实测：默认来源 `status=OK / model=deepseek-v4.1-flash`；
   `env.qwen` 已填值并跑通传输层闭环——`record` 成功 1.33s（新写 1 份录制 665 B）、`replay` 成功 0.01s（回放 1 次），
   `RECORD_EXIT=0 / REPLAY_EXIT=0`（`out/p8_qwen_loop.sh`）。录制文件字段只含
   `fingerprint/model/prompt_sha256/response/usage/transport/version`，无 `sk-`/`api_key`（`out/p8_record_safety.sh`）。
   **端点差异**：workspace 专属端点 `https://8875685.cn-beijing.maas.aliyuncs.com/compatible-mode/v1` 返回 HTTP 400
   `Workspace endpoint is invalid.`（DNS 正常、0.40s），同 Key + 同模型打公共端点（含花括号时 DNS 直接失败，
   已修正）→ 目前使用公共端点 `https://dashscope.aliyuncs.com/compatible-mode/v1`。
   **未做**：未用 qwen 来源跑完整工作流（spec→RTL→仿真→debug），只验证了传输层 record/replay。
5. **生产部署（2026-11-17，未在服务器执行）**：新增 `scripts/provision_config.sh`，把凭据部署到仓库外
   （`--target` 默认 `$HOME/.config/chipdesign-agent`，系统级用 `/etc/chipdesign-agent` 需 sudo），
   目标存在拒绝覆盖（exit 2）、缺 `LLM_MODE`/`LLM_API_KEY`/`LLM_MODEL`/`LLM_BASE_URL` 直接失败（exit 3）、
   目录 700 + 文件 600、只打印键名。演练 9 项全过（`out/p68_provision_demo.sh`，`PERM=600`）。
   部署说明见 `docs/deployment.md`；**本轮未在任何服务器上真实部署**。

### 9.5 Phase 9：形式工具组合

状态：**已探测（2026-12-13，`isolation: docker` + `cda-eda:formal`）**。原始输出由
`app/tools/eda/formal_environment.py::append_compat_record` 追加在本文件末尾的
`### Phase 9 环境采集：2026-12-13T05:51:13.461437+00:00`；本轮不再存在“未探测”占位。

| 登记字段 | 实测值 | 取数命令 / 证据 |
|---|---|---|
| `captured_at`、执行平台 | `2026-12-13T05:51:13.461437+00:00`；WSL Ubuntu + Docker 29.9.3 | `probe_formal_environment()` |
| `isolation`、`image` | `docker`；`cda-eda:formal`（`docker/Dockerfile.formal`，`FROM openroad/orfs:latest`） | `eda.py probe` 报告 |
| yosys | OK — `Yosys 0.68+post (git sha1 a5af9d690, Release, GNU /usr/local/bin/wrapped-cc/g++ 15.2.0)` | `yosys -V`，exit 0 |
| sby | OK — `SBY v0.70`（`git describe --tags` = `v0.70`，`PINNED_COMMIT` = `b1a1e98cba941ec8433f8dc27f416cd7bb7f14be`） | `sby --version`，exit 0 |
| slang / bind 前端 | OK — `read_slang` 帮助文本 16182 字节 / 448 行；镜像内**既无 `slang.so` 也无独立 `slang` 可执行文件**（sv-elab 自 Yosys v0.67 起内置） | `yosys -Q -T -p "help read_slang"`，exit 0 |
| 求解器 | OK — `Z3 version 5.5.0 - 64 bit`；yices / boolector / bitwuzla 在该镜像 NOT_INSTALLED | `z3 --version`，exit 0 |
| 其余探测项 | `openroad` / `klayout` / `netlistsvg` / `yowasp` / `yowasp_smtbmc` / `dc` / `genus` / `vivado` = NOT_INSTALLED（不在容器 PATH），`pdk` = NOT_INSTALLED（`PDK_ROOT` 未配置），`disk` = OK | `out/p9_probe_environment.json`（`eda.py probe` exit 2，因 backend 不 OK） |
| 磁盘余量 | OK；宿主 scratch 文件系统实测值见报告 `items.disk.details` | `probe_disk()` |
| `combination_verified` | 固定 `false`；版本探测不等于证明通过。bmc/prove/cover 的真实结果在 `out/p9_formal_fifo_all.json` 与 `PROGRESS.md` | — |
| 原始报告 | `scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf/environment.json`（逐项含 argv / exit_code / duration / 完整输出） | `append_compat_record` 已逐字节校验 |

锁定的最小可用组合（只到“能跑通 bmc + prove + cover”为止，不写死到其它镜像）：
`openroad/orfs:latest` 内置 **Yosys 0.68+post（静态内置 read_slang）** + **SBY v0.70** + **Z3 5.5.0**，
任务文件固定 `smtbmc z3`、深度 24/32/48。插件形态（OSS CAD Suite / IIC-OSIC-TOOLS 带 `slang.so` 的
旧发行版）在本机不可达：`yosyshq/sby` 与 `yosyshq/yosys` 镜像不存在（`pull access denied`），
因此**不在锁定范围内**。

本小节是新增登记模板，不沿用 §9.1–§9.4 的历史工具状态或镜像结论。没有运行探测，不以“未探测”推断当前已安装或缺失。

登记与调用约定：
- 正式探测模块为 `app/tools/eda/probe.py`；`scratch/tools/eda.py probe --template` 仅打印模板，不启动工具或创建工作区。
- 获授权后可调用 `scratch/tools/eda.py probe --compat`；它显式探测并输出本小节与 §12 文本。`render_compat_sections(report)` 只返回文本，不自动覆盖或追加本文件；旧 CLI 的 `--append-compat` 已移除。
- 形式任务必须显式使用 `--probe-first`，或提供与当前 isolation/image 匹配的 `--environment` 报告；缺报告不启动 SBY，工具状态为 NOT_INSTALLED。
- `.sby` 保持 `smtbmc z3`，FIFO bmc/prove/cover 深度仍为 24/32/48。自 2026-12-13 起这三个组合已被真实跑通（见 `PROGRESS.md`），但 `combination_verified` 仍按实现约定保持 `false`：一次通过不代表其它镜像/版本可用。
- 状态只读 SBY 原生 `status`；引擎证据接受 `engine_0/logfile.txt`，或 prove 的原生 `logfile_basecase.txt` 与 `logfile_induction.txt`，不合成替代日志。属性计数核对和 trace 归档是实现入口，不是证明结论。
- 仿真复用 bind 文件的既有入口为 `scripts/run_fifo_sim.py --assertions`；本轮未改 FIFO RTL、SVA 或测试。

2026-12-13 对实现的四项修正（理由：原实现把“推測的工具输出格式”当成了合同，真实工具并不那么写）：
1. `yosys.slang` 探测命令由 `yosys -m slang -p "help read_slang"` 改为 `yosys -Q -T -p "help read_slang"`。
   实测前者在内置形态里 rc=1：`ERROR: Can't load module ./slang ... slang.so: cannot open shared object file`。
   轨迹合同不变：仍是 `job_advanced._EXPECTED_COMMANDS["formal"]` 的固定 5 步，只改 argv。
2. 8 个 `examples/*/formal/*.sby` 删除 `plugin -i slang`：同一行会让 SBY 的 prep 阶段直接失败；
   同时把 `bundle.py` / `docker/Dockerfile` / `docs/toolchain-bundle.md` / `toolchain.lock.example.json` 的版本命令表
   改为同源写法（slang 的版本身份 = yosys 构建行，前端可用性由 `CAPABILITY_PROBES` 单独卡）。
3. `verify_native_status` 改为解析 SBY v0.70 真实写出的三字段 `status`（`<verdict> <retcode> <total_time>`，
   源码 `sbysrc/sby.py:523`），并**加严**：PASS 还要求 `retcode == 0`，`TIMEOUT`/`CANCELLED`/不可识别写法一律拒绝。
4. cover 命中正则改为 smtbmc 真实措辞（`yosys-smtbmc:1950`  `print_msg("Reached cover statement in step %d at %s: %s")`）；
   旧正则 `Reached cover statement at X in step` 对真实输出恒不匹配（实测命中数 0）。
以上没有放宽任何判定：每项都同时更新了旧格式 fixture 并新增反向用例，基线已按新实现重跑（结果见 `PROGRESS.md`）。

### 9.5b Phase 10 实跑补充：yosys-slang 0.68 的 SVA 可用子集与 `multiclock` 建模边界（2026-12-13）

§9.5 锁定的组合（Yosys 0.68+post 内置 `read_slang` + SBY v0.70 + Z3 5.5.0，`cda-eda:formal`）
本轮在 `apb`/`axi_lite`/`async_fifo`/`uart`/`spi` 上实跑 bmc 全部通过，未换版本、未换镜像。
新增两条**只能从真实报错得到**的约束，供后续设计复用 SVA 时直接对照：

**（1）yosys-slang 0.68 的 SVA 可用子集**（镜像内原样报错，非推断）：

| 不被支持的写法 | 真实报错（摘录） | 等价可跑写法 |
|---|---|---|
| 混合敏感表 `always @(posedge CLK or negedge RSTn)` 内调用 `$past` | `system function '$past' can only be called within a clocked procedural block with explicit timing` | 单一 `always @(posedge CLK)` + 块内 `$past(rst_n)` 门控 |
| `always @($global_clock)` | `no global clocking is available in this scope` | 每个时钟域各自的显式 `always @(posedge xclk)` |
| `$rose(x)` | `unsupported system task '$rose'` | `x && !$past(x)` |
| `$onehot0(v)` | `unsupported system task '$onehot0'` | `(v & (v - 1'b1)) == 0` |
| `initial assume(<输入端口>)` | `reading net state during design initialization unsupported` | 块内单调 `started` 标志，`if (!started) assume(<复位有效>);` |

已实证可跑的子集：`always @(posedge clk)` + 单调 `valid/past_valid/started` 标志 + `$past` + 位运算 +
`assume`/`assert`/`cover` 基础序列。改写只换**表达方式**，不改属性库存：
`apb` 10 assert / 2 cover、`axi_lite` 14 / 3、`async_fifo` 13 / 5、`uart` 12 / 2、`spi` 13 / 1，
与 `FormalReport.assertion_count` / `cover_count` 逐条对上（见 `PROGRESS.md` Phase 10）。

**（2）`multiclock on` 的建模后果**（同任务、同 RTL、同深度，只改这一行）：
开着 `multiclock on` 时 `apb`/`axi_lite`/`async_fifo` 三个 bmc 任务在 step 5 给出**真实反例**（FAIL）；
去掉后三例 PASS。原因是 SBY 在该模式下放开所有时钟自由翻转与异步复位毛刺，而这三份 SVA 按
"单时钟沿 + `$past` 相邻沿"口径书写。**因此**：
- 本文件锁定的形式口径是**不启用 `multiclock`** 的显式时钟建模；
- 该口径下的 PASS **不覆盖**两时钟 interleaving 与异步复位毛刺，`async_fifo` 的结论**不构成 CDC / 亚稳态证明**；
- 若要声明多时钟证明，必须另外提供两时钟建模的 SVA 与任务文件，并重新取证，不得沿用本轮数字。

**（3）覆盖率报告格式（L1–L4 复现 Phase 8 结论）**：`cda-eda:6.9` 内 Verilator 5.050 的
`verilator_coverage --filter-type line` 仍混入 `BRDA`，`app/tools/eda/coverage.py` 的严格校验判
`COVERAGE_REPORT_FORMAT`；本轮按既有处置改取同一次运行的原生
`verilator_coverage --annotate-min 1 --report summary coverage.dat`（`summary.txt`，
argv/exit 存 `export-summary.json`），未改校验逻辑、未放宽门槛。

### 9.6 cda-eda:6.9（2026-11-20，BLOCKER-006 修复与 Docker 对照）

镜像演进：`6.5`（因 Docker Hub 不可达以本地镜像 + 宿主导入 commit）→ `6.8`（`docker/Dockerfile` 可复现构建，`ec23ab19…`）→
**`6.9`（本轮 `docker commit` 派生，仅用于解除 BLOCKER-006 的运行时缺口）**。

| 项 | 实测值 | 取数命令 / 证据 |
|---|---|---|
| 镜像 tag | `cda-eda:6.9` | `docker image inspect` |
| `IMAGE_ID` | `sha256:7de33034f3e02537a42ba8fe33a8b09e9e8aebb49423636f34b17d3168220d62` | 同上 |
| 派生方式 | `cda-eda:6.8` → `docker create --user root` 容器内 `pip install` → `docker commit`，**不是** `docker build` 产物 | `scratch/tools/commit_cda_eda_6_9.sh` |
| 基座镜像 | `cda-eda:6.8`（`sha256:ec23ab19df63…`） | `docker commit` 的父镜像 |
| 容器内 Python | `3.12.16`（`/opt/eda/env/bin/python`） | `docker run --rm --entrypoint /opt/eda/env/bin/python` |
| 新增包（与 Dockerfile 声明版本一致） | `pydantic 2.14.3` / `pydantic-core 2.50.4` / `annotated-types 0.8.0` / `typing-extensions 4.16.0` / `typing-inspection 0.4.5` | 同一次 `pip install` 输出 `Successfully installed …`；源为 USTC 镜像 |
| 镜像配置复位 | `User=1000:1000` / `Cmd=["/bin/bash"]` / `WorkDir=/work`，与 6.8 对齐 | `docker image inspect --format '{{.Config.User}} {{.Config.Cmd}}'` |
| C++ 编译器 | 仍只有 `x86_64-conda-linux-gnu-g++`；本镜像**未**加 `g++` 软链，运行侧靠代码回退（见 §6 同名行） | `--entrypoint which` |
| Docker 隔离对照 | 5 个设计 × (visible+hidden) × 3 次 = 30 次仿真全部 `1/0/0`；8 个缺陷样本 × 3 次 = 24 次全部 `1/1/0`；`isolation.effective=docker`、`unsafe=false` | Git 历史中的 `PROGRESS.md` 同名小节 |

**可复现性边界（必须同时记住）**：6.9 的层由 `pip install` + `docker commit` 产生，仓库里**没有**能重建出同一 `IMAGE_ID` 的路径；
`docker/Dockerfile` 已同步加上 `g++`/`gcc` 软链与 pydantic 五个 pin，但本机无 `ubuntu:24.04` 基础镜像与 `eda_tools` 镜像、
Docker Hub 不可达，因此**重建未执行**。待网络可用时按 Dockerfile 重建，并把 tag 提到 6.10 后重新登记本节。

**未做**：未对新镜像重跑 Scout（`ec23ab19…` 的扫描结论不自动适用 `7de33034…`）；未跑 docker 逃逸负例与压测；
6.9 的用途限定为"让同一批资产能在 Docker 隔离下复跑对照"，不构成供应链结论。

## 10. Phase 8 覆盖率参数复核（2026-11-17）

真实命令：`verilator --version`（exit 0，0.057s）、`verilator --help`（exit 0，0.077s）、
`verilator_coverage --help`（exit 0，0.079s）；完整输出见 `out/p8_evidence.log`。

```text
Verilator 5.050 2026-07-01 rev conda-forge build
--coverage                  Enable all coverage
--coverage-line             Enable line coverage
--coverage-toggle           Enable toggle coverage
--coverage-user             Enable SVL user coverage
--coverage-max-width <width> Maximum array depth for coverage
--coverage-underscore       Enable coverage of _signals
+verilator+coverage+file+<filename> Set coverage output filename
--filter-type <regex>        Keep only records of given coverage type.
--report <kind>[,<kind>...]   Generate reports: summary, hier, or hierarchy.
```

- 旧计划 `--coverage-exclude-files` 不存在，已删除；没有替代为 RTL 排除注释。
- 编译仅 `--coverage-line --coverage-toggle`；同一 dat 分别 filter line/toggle，
  `--write-info`、`--report summary`、`--annotate` 均实跑有效。
- 5.050 默认 LCOV BRH 与命中一次口径不同：可见测试初始 BRH=71；
  实测 `--annotate-min 1` 后 BRH=330，与 BRDA 和摘要一致；统一此参数，不修改工具输出。
- `--filter-type 'line|branch'` 虽 help 标 regex，实测产生空 LCOV，仅 TN；本轮不用组合表达式。
- `cda-eda:6.8` 在只读源码 + sim_build/out 可写挂载下完成两组覆盖率。
  宿主与 Docker 同测试的逐点计数一致：可见 dat=48651 B，隐藏 dat=48951 B；两组 line=4/4、toggle=330/330。
- 日志中 cocotb 嵌入解释器自报 **Python 3.12.12**（宿主和容器均如此），与旧章节的 3.12.16 记录不同；
  本轮没有升级/重建工具链，也没有改 Dockerfile。覆盖率结论依据当前真实日志；旧版本差异根因未调查。
- 首次收尾 make verify exit 2（历史保留，后续已修复）：既有 B.0 容器仿真复用了普通宿主构建。
  `readelf -d examples/fifo/sim_build/fifo/Vtop`（exit 0）显示 RPATH 为 `/home/aw/.local/eda/lib/python3.12/site-packages/cocotb/libs`；
  容器 `cocotb-config --lib-name-path vpi verilator`（exit 0）显示实际库在 `/opt/eda/env/lib/python3.12/site-packages/cocotb/libs/libcocotbvpi_verilator.so`。
  因而动态库加载失败；这是普通 sim_build 跨环境共用的既有兼容限制，不是覆盖率报告差异。
  首次交付时未改默认构建目录；覆盖率新目录与两个 Docker 专项测试成功不能替代该次总门禁失败。
- 用户随后授权根治：普通构建改为 `sim_build/{none,docker}/<RESULTS_TAG>/`，旧目录保留。
  Runner 按执行器实际 sandboxed 状态传 `CDA_BUILD_ISOLATION`；直接 make 按 `/.dockerenv` 选择，
  不把请求变量 EDA_ISOLATION 当作真实执行环境。XML 路径不变，trace/waveform 跟随新构建目录。
  4 项路径单测 + 2 项真实宿主→Docker→宿主回归通过（exit 0 / 72.829s），不清理构建目录，
  跨模式后另一侧全部构建文件 mtime/SHA256 不变；B.0/C-1..C-7 与沙箱挂载布局未改。
- 完整复验 `env EDA_ISOLATION=docker make verify PYTHON=/home/aw/.venvs/cda/bin/python`：
  **exit 0 / 1459.682s**；strict 544 passed / 3 deselected（既有 docker_stress），FIFO XML 7/0/0，
  p55 replay 安全门禁通过，FWFT 模型样本仍未修复，30% 阈值未放宽。Phase 8 按覆盖率-only 范围封版。
- 普通构建自动分区只实测 Docker Desktop + WSL；同一模式更换工具链/镜像仍可能需要重建，
  同一 tag 并发运行未隔离，其他容器运行时未验证。
- 仅实测默认 FIFO 参数、Verilator 5.050；其他版本、设计、per-instance 和覆盖率参数组合未验证。
  详细解析口径、排除项、局限见 `docs/coverage.md`。

## 11. Phase 11 波形与回归环境实测（2026-12-13）

真实命令与原始输出见 `scratch/tools/p11_*.py|sh`、`/home/aw/cda-p11-{trace,stepE,wave}.log`、
`out/p11_step*.json`；本节只登记与工具链版本/能力有关的事实，验收数字在 `PROGRESS.md`。

- **FST 波形在 `cda-eda:6.9` 不可用（NOT_INSTALLED）**：`make -C examples/fifo trace`
  （`TRACE_FORMAT=fst` → `verilator --trace-fst --trace-structs`）真实失败：
  `verilated_fst_c.cpp:18: fatal error: lz4.h: No such file or directory`，`trace.exit=2`，
  结果 `WAVEFORM_MISSING: dump.fst`。镜像内探测：`liblz4-1`（运行时）在装，
  **`liblz4-dev` 与 conda env 的 lz4 头文件/静态库均缺失**。不降级为"已支持 FST"，
  不改用其他压缩后端冒充。VCD 路线可用（`WAVES=1`，实测 `dump.vcd` 19013 B）。
- **Verilator 5.050 的 `$urandom` / `$random` / 未初始化 reg 跨进程确定**：
  同一 RTL 同一 testbench 起 3 个独立进程，`$urandom`=24800459、`$random`=5fa24450、
  未初始化 reg=`00000000` 三次完全相同；`$random(sd0)`、`$random(4660)`、`$urandom_range`
  同样一致。只有显式 `+verilator+seed+0`（实测 82912f3c / 17fae3b0 变化）或
  `$system("date +%N > jitter.hex")` + `$readmemh` 回读 wall-clock 纳秒（7837788 /
  10874013 / 14095599）才产生真实不确定。**计划里"用未初始化 X 造 flaky"的路线在该配方下不成立**，
  不稳定样本 `examples/async_fifo/bugs/flaky_jitter.sv`（sha256 `dd46d792c04f…`）改用纳秒抖动。
- **回归存储实测规模**：`runs/regression.db` 三张表 `batch` / `run` / `baseline`；
  Phase 11 结束时 batch=65、run=366、baseline=2 行（v1/v2，payload 各 15638 B）。
  `baseline` 是权威，`runs/baseline.json` 是原子重建的当前指针。
  全库 `cycle_trace` 引用数 **0**，`failure_window` 引用数 **147**；
  `evidence_status` 真实投影为 `{'failure_window': 'provided', 'cycle_trace': 'absent', …}`
  —— CycleTrace v2 在正式回归链路里尚无生产者，只有
  `examples/fifo/verification_packages/enhanced_v1/` 用到。
- **失败窗口信号面**：五个设计（async_fifo/apb/uart/spi/axi_lite）的真实窗口都是端口级信号
  （6/9/8/10/18 个），**不含** plan §11.2-1 要求的 `count, wr_ptr, rd_ptr`；
  内部信号可见性目前只由 VCD 提供。未为了凑数字去改已冻结的测试台。
- **基线门禁的真实拒绝行为**：flaky 批次执行 `scripts/regress.py --update-baseline`
  返回 `exit=2`，stderr `{"code": "CONFIGURATION_ERROR", "message": "存在失败、不稳定或不可比较项，拒绝更新基线"}`；
  批次跑完 baseline 表仍 2 行、`runs/baseline.json` 指向未变（sha256 `f9859fdd…`）。
- **容器回收（P10-g）**：`cda-eda:6.9` / `cda-eda:formal` 无遗留容器（EDA 全走 `docker run --rm`）。
  `scripts/reclaim_containers.py` 修复归属判定后：容器 9 → 6，卷 18 → 11，
  `docker system df` 的 Local Volumes 2.153GB → 1.44GB；具名卷（`cda-storage-*`、
  `phase12-work`、`llmentor-env_*`）与 compose 托管的 `cda-v3` / `cda-web` 全部保留。
  **回收只发生在 Docker VM 内部**，`docker_data.vhdx` 非稀疏且不受 `wsl --manage` 管辖，
  宿主可用空间不因此增加。
- **门禁**：`python -m pytest tests/unit -q` → 3369 passed in 122.02s；
  `ruff 0.17.6 check app tests` → All checks passed!（`uvx` 取 PyPI 超时，
  复用本地 uv 缓存内同一 0.17.6 可执行文件）。

## 12. Phase 12：演示后端工具与 PDK（2026-12-13 实测）

状态：**已探测并真实跑通演示链路**（`signoff: false`）。以下全部来自本机实际执行输出，
未使用任何示例值或历史镜像记录。

### 12.1 执行环境与镜像

| 字段 | 真实值 |
|---|---|
| `captured_at` | 综合 2026-12-13T12:52:17Z；后端 2026-12-13T13:14:38Z–13:15:20Z |
| `isolation` | `requested=docker, effective=docker`（daemon Server Version 29.9.3） |
| `image` | `cda-eda:phase12-demo` |
| 镜像 Id | `sha256:2503727e78be47286a827d22ea0ab92f55512e3bf2c46bdbdd76177208d102b1` |
| 镜像 Created / 平台 | `2026-12-13T12:41:16.288298575Z` / `amd64/linux` |
| 资源档位 | `profile=large, cpus=4, memory=8192m, pids_limit=1024, timeout_s=3600` |
| 容器硬约束 | `--network=none --cap-drop=ALL --security-opt=no-new-privileges --user=1000:1000`，仓库挂载 `readonly`，工作区同路径可写挂载 |
| `EDA_TOOLS_IMAGE` / `EDA_TOOLS_MANIFEST_SHA256` | **未使用**：本轮镜像由 `docker/Dockerfile.phase12-demo` 本机构建，不来自工具包源镜像，因此不提供源 `versions.json` 清单哈希 |
| 基座镜像 digest（固定，非 `latest`） | `openroad/orfs@sha256:f9aecc32b6c4557b4744998ac249704057c9962327a0437b569736573cb001a3` |
| 镜像只做两件事 | `apt-get install klayout`（仓库提供 0.30.0-1build1）+ 给 ORFS 树里的 `openroad/yosys/yosys-abc` 建 PATH 符号链接；不复制、不改动 ORFS 安装树与 PDK 文件 |
| 输出镜像 tag | 实际为 `cda-eda:phase12-demo`；早期计划的 `cda-eda:backend-demo` 未产生 |
| `combination_verified` | 固定 `false`——探测与一次跑通都不构成后端兼容性或签核结论 |

宿主磁盘（`CDA_WORK_DIR=/home/aw/cda-orfs-work`，WSL `/dev/sdf`）：
`1B-blocks=1081101176832`、`Available=1018929434624`、`Use%=1%`。
这是当时文件系统余量读数，不是空间预留。

### 12.2 工具逐项原始输出

| 工具 | `status` | 命令 | 原始输出（逐字） |
|---|---|---|---|
| yosys | `OK` | `yosys -V` | `Yosys 0.68+post (git sha1 a5af9d690, Release, GNU /usr/local/bin/wrapped-cc/g++ 15.2.0)` |
| openroad | `OK` | `openroad -version` | `26Q4-2853-g93e80ffb10` |
| klayout | `OK` | `klayout -v` | `KLayout 0.30.0` |
| netlistsvg | `NOT_INSTALLED` | `command -v netlistsvg` | `NOT_FOUND`（无 PATH 入口；§12 链路不依赖它，门级网表视图不在本节交付范围） |
| sby / z3 / boolector | `NOT_INSTALLED` | `command -v` | 全部 `NOT_FOUND`；形式链路仍用 §9.5 的 `cda-eda:formal`，不混用 |

`openroad` / `yosys` 位于 `/usr/local/bin`（ORFS 安装前缀），`klayout 0.30.0` 位于
`/usr/bin/klayout`，本节链路不依赖 `cda-eda:6.9` 的任何工具清单。

### 12.3 PDK 与输入文件

PDK：`ihp-sg13g2`，权威来源是镜像内 ORFS 平台目录
`/OpenROAD-flow-scripts/flow/platforms/ihp-sg13g2`。仓库侧 `scratch/pdk/ihp-sg13g2/`
是按相对路径取出的副本，**逐字节一致**（下表 sha256 两侧相同，脚本
`scratch/tools/p12_pdk_provenance.sh` 可复现比对）：

| 相对路径 | sha256 | 字节 |
|---|---|---|
| `lib/sg13g2_stdcell_typ_1p20V_25C.lib` | `7677a8918689f452e80405ad16a83e744709342574f2aedcc507c2758986b396` | 1720231 |
| `lef/sg13g2_tech.lef` | `054f5b7b24d72365b4b1088be1331e04c1c2e3805de9f99c37e71938ed231efc` | 28564 |
| `lef/sg13g2_stdcell.lef` | `c9bbc02d0c2cba3b15cd89a208750d25de882f02a2927ae78ba6422109fb01d0` | 188966 |
| `gds/sg13g2_stdcell.gds` | `ab9f2802c78935d4463093c24860f9d3f244057a839179fb19fc0243a18cf3f4` | 626688 |
| `sg13g2.map`（→ 工作区 `layers.map`） | `7a359ddacd8f4517b5986e6cc46c436ba2232aaf6951f7d0f2849c920f338207` | 5245 |

配置：`examples/fifo/backend/pdk.ihp-sg13g2.json`（单 corner `typ_1p20V_25C`、
site `CoreSite`、时钟 buffer `sg13g2_buf_1/2/4/8`、signal `Metal2-Metal5`、
clock `Metal3-Metal5`、power/ground `VDD`/`VSS`）。
PDK 与 OpenROAD 26Q4 的兼容性**不再只是目录布局判断**：`read_lef` / `read_liberty` /
`link_design` / 布线 / `streamout` 均真实成功；未做任何 LEF/LIB/GDS/map 手工修改。
综合与后端使用同一 `cells.lib`，两边 Artifact checksum 一致（`7677a891…`）。

### 12.4 真实跑通的产品与数值（全部可定位到原始报告行）

综合 `run-20261213T125217Z-42518f816f1049b28accf2119a75d194`
（`yosys -Q -T -l yosys.log -s synth.ys`，exit 0，0.616 s）：

| 数值 | 结果 | 原始行 |
|---|---|---|
| cells | 553 | `stat.rpt:15` `      553  1.2E+04 cells` |
| area | 12023.5752（单位 `liberty_area_unit`） | `stat.rpt:38` `   Chip area for module '\fifo': 12023.575200` |

21 个 cell 类型计数之和等于 553，与原生 `netlist.json` 交叉校验一致；23 条行级证据。

后端 `run-20261213T131438Z-e1884e476ed84e4d88e4a5a4992daaca`
（`openroad -no_init -exit -threads 1 -log report_router.rpt flow.tcl`，exit 0，32.120 s；
`klayout -b -r streamout.py`，exit 0，1.576 s）：

| 数值 | 结果 | 原始行 |
|---|---|---|
| `area_um2` | 12940.0 | `report_area.rpt:1` `Design area 12940 um^2 33% utilization.` |
| `wns_ns` | 6.632308 | `report_wns.rpt:1` `worst slack max 6.632308` |
| `drc_violations` | 0 | `report_router.rpt:572` `[INFO DRT-0199]   Number of violations = 0.` |

`report_flow.rpt` 逐字：`SIGNOFF false` / `PDK ihp-sg13g2` / `TOP fifo` /
`TIME_UNIT ns` / `SPECIAL_NET one_` / `STEP {floorplan,place,cts,route,def,reports} COMPLETE`；
`report_gds.rpt` 逐字：`GDS_TOP fifo` / `GDS_CELLS 28` / `STEP gds COMPLETE`。
7 个 step 完成标记齐全，27 个 Artifact（含 `netlist.v` 59643B、`design.def` 542978B、
`design.gds` 703320B、四个 checkpoint odb、`route.guide`、各 `.rpt`）
`store.verify()` 全部通过，无一项 checksum 校验失败。

TritonRoute 在 `report_router.rpt` 里按迭代轮次印了 **4 条** violations 行
（`:424`=155、`:474`=40、`:523`=27、`:572`=0），解析取**最后一条**即收敛后的最终值；
`tests/unit/test_eda_backend_reports.py` 用真实日志锁定该语义，并断言末轮改为 155 时结果跟着变 155
（禁止取最小值或首行来美化数字）。

### 12.5 由真实输出驱动的合同修正（逐条附证据）

1. **`parse_stat` 不支持 Yosys 0.68 三列形态**（`app/tools/eda/yosys.py`）。
   实跑 `stat -top fifo -liberty cells.lib` 出 `      553  1.2E+04 cells` /
   `        2   25.402   sg13g2_a21o_1` / `Chip area for module '\fifo': 12023.575200`，
   原合同只认 `Number of cells:` 与两列形态，导致 `cells` 明细为空并报
   `stat cell 总数与分类明细不一致`（Yosys 本身 exit 0）。现按 tokens 判定三种形态，
   并在识别到面积列时强制要求模块面积行；同时收紧为「cell 总数行必须唯一」。
   同一镜像去掉 `-liberty` 的实测形态是两列 `      459 cells` / `       10   $_ANDNOT_`
   且无面积行，两种形态都由 `tests/unit/test_eda_yosys_stat.py` +
   `tests/fixtures/synth/yosys-0.68/fifo-stat.rpt`（sha256 `fe636b64…`，原样副本）覆盖。
2. **`remove_from_collection` 在 OpenROAD 26Q4 不存在**。容器内 `info commands` 无匹配、
   `help` 报 `STA-0160 no help available`；文档化的时钟排除方式是
   `all_inputs [-no_clocks]`（`help all_inputs` 真实列出该选项）。
   `examples/fifo/backend/flow.tcl` 改用 `set data_inputs [all_inputs -no_clocks]`。
3. **DRT-0305 常量网**。`detailed_route` 报
   `[ERROR DRT-0305] Net one_ of signal type POWER is not routable by TritonRoute.
   Move to special nets.`。取证：`one_` 在 Yosys 网表里 0 次出现（`one_`、`1'b`、
   悬空 `()` 三项 grep 计数均为 0），`read_db cts.odb` 显示
   `one_:POWER/special=0` 而 `VDD:POWER/special=1`、`VSS:GROUND/special=1`
   ——即该网由 OpenROAD 链接阶段自建。按工具自身指示把
   `sigType in {POWER,GROUND} && !isSpecial` 的网 `setSpecial`，并把
   `SPECIAL_NET one_` 写进 `report_flow.rpt` 留痕。未改 PDK、未放宽 DRC 阈值、
   未跳过 `detailed_route`。
4. **`report_design_area` 无法用 Tcl `>` 落盘**。实测 `report_design_area > f.rpt`
   文件不生成（文本只进 stdout / `-log`），26Q4 也没有 `utl::push_log_stream`
   （`invalid command name`）；`utl::redirectFileBegin/End` 与
   `utl::teeFileBegin/End` 真实可用。flow.tcl 改用
   `utl::redirectFileBegin report_area.rpt` / `utl::redirectFileEnd`，
   于是验收项 4 要求的 `report_area.rpt` 由工具直接生成，不是我们把 stdout 抄进文件。
5. **`worst slack` 文本带限定词**。真实行是 `worst slack max 6.632308`
   （`tests/fixtures/orfs/orfs_6_finish.rpt` 同为 `worst slack max 6.11`），
   原正则 `worst slack\s+([0-9.eE+-]+)` 匹配不到；改为允许可选 `max|min`。
6. **红线收紧：未完成链路不得出数值**。原实现只要报告里有数字就返回，
   `status=UNSUPPORTED/TIMEOUT/NOT_INSTALLED` 时也会带上半程 `area_um2/wns_ns/drc_violations`，
   与验收项 7 冲突。`parse_backend_reports(complete=False)` 现在删除这三个字段及其证据行，
   失败版本的原始报告与 odb/def 仍照常归档（红线 6：失败版本保留）。

`SynthReport` / `BackendReport` 固定 `signoff: false`；面积、时序与详细路由计数必须关联原始报告行，缺失不填零。GDS 由独立 KLayout 步骤生成，详细路由计数不等于 foundry DRC，形式/综合/后端均不能替代仿真证据。PDK 配置、用法和未做签核项见 [`docs/backend-demo.md`](docs/backend-demo.md)。

未达成项（诚实口径）：

- 只有**单 corner（typ_1p20V_25C）、单时钟目标 10 ns、`-global_routing` 寄生估算**这一组条件；
  未做 MMMC、未做 signoff 提取（OpenRCX/IR drop/EM）、未做 tapcell/decap/filler 与 DFM。
- `detailed_route` 的 0 violations 只代表 TritonRoute 自身规则集，不等于 foundry DRC 干净。
- `netlistsvg` 未安装，因此本节不含门级网表视图。
- 未做跨机器复现（镜像 digest 为本机构建产物，其他宿主需重新构建后取证）。


## 13. 开源主流程 v2：待登记位置

状态：未探测。本节是第 1–8 项实现完成后预留的登记位，未填写任何版本、digest、计数或通过率。

| 登记字段 | 当前记录 / 后续取数要求 |
|---|---|
| 探测环境（`captured_at`、`isolation`、`image`、镜像 digest） | 未登记；与 §9.5 / §12 使用同一次真实环境报告，不得复用历史 `cda-eda` 记录 |
| 工具版本（yosys / verilator / cocotb / sby / openroad / klayout / netlistsvg） | 未登记；逐项保留版本命令原始输出，并与工具包 `versions.json` 清单哈希一致 |
| 六设计阶梯证据（fifo / async_fifo / apb / uart / spi / axi_lite） | 未登记；每个设计附依赖指纹、可见/隐藏 `results.xml` 计数、形式任务与后端报告引用 |
| SBY 组合（sby + 求解器 + 任务 + 深度） | 未登记；`bmc` / `prove` / `cover` 的深度与求解器组合以实际输出为准，降级即视为未验证 |
| API 状态库与导出包 | 未登记；`runs/v2/api.sqlite3` 的 schema 版本、导出包 checksum 与校验结果 |
| `combination_verified` | 固定 false；源码实现与单元测试不构成兼容性或签核结论 |

第 8 项新增的交付门禁用例（`tests/unit/test_v2_delivery_gates.py` 22 例 + `tests/unit/test_workflow_v2_workflow.py` 2 例）使用合成 Artifact 与假适配器，已于 2026-11-20 获授权后全部通过；但它们是契约级断言，不能代替上表要求的真实工具输出。

## 14. 开发期静态检查（ruff）

状态：已实测（2026-11-20）。只服务源码风格与静态缺陷，**与运行时锁定解耦**，不进入 `requirements.lock`。

| 项 | 实测值 |
|---|---|
| uv | 0.13.3（`/home/aw/.local/bin/uv`） |
| ruff | 0.17.5（`uv tool run --offline ruff --version`；wheel 已在 uv 缓存，离线可用） |
| 安装位置 | 不装进 `~/.venvs/cda`，也不装进 `~/.local/eda`；按需从 uv 缓存临时运行。需要常驻时用 `uv tool install --offline ruff==0.17.5`（落到 `~/.local/bin`） |
| 入口 | `make lint`（`RUFF ?= uv tool run --offline ruff`，`LINT_PATHS ?= app tests`）；`make verify` 第一阶段也跑同一条命令 |
| 配置 | `pyproject.toml`：`line-length=120`（2026-11-24 从 100 提升）、`target-version=py312`、`select=["E","F","I","B","UP","SIM"]`；豁免两条：`app/models/enums.py` 的 `UP042`、`app/api/**` 的 `B008`（理由见该段注释） |
| 当前结果 | `make lint` → `All checks passed!`（`app` + `tests`，2026-11-24 实测） |

2026-11-24 收敛记录（真实执行，数字来自 `ruff check app tests --statistics`）：

| 阶段 | 告警数 | 说明 |
|---|---|---|
| 收敛前（存量） | 880 | 长期未被门禁拦截（`make verify` 不跑 ruff）；E501 643、B008 122、I001 57、F401 16、B905 15、F541 8，其余少量 |
| 提 `line-length` 100→120 | −532 | E501 存量中 532 条本就 ≤120；剩余 108 条手工折行，未用 `ruff format`（会重排 3762 行） |
| `per-file-ignores` 加 `app/api/**` 的 B008 | −122 | FastAPI `Depends()/Query()` 默认参数写法，全部误报 |
| `ruff check --fix` | −84 | I001/F401/F541/B905 等机械项 |
| 手工修余量 | −12 | SIM102/103、F841、F821（`coverage.py` 缺 `ArtifactRef` 导入，真实潜在 NameError）、B904、UP042 两条 |
| 最终 | **0** | `All checks passed!` |

`--fix` 的一个副作用已修：`app/protocols/models.py` 里只被转导的 `aware` 被 F401 删掉，导致
`app.protocols.store` 导入失败（收集期 2 个用例 ERROR）。修法是让 `store.py` 从真定义处
`app.registry.models` 导入，而不是恢复无关模块的转导出。所以批量 `--fix` 后必须跑一次全量测试收集。

注意：`make` 不在非交互 WSL shell 的默认 PATH 里，实测需显式使用 `~/.local/eda/bin/make`；ruff 版本不写进 `requirements.lock`，换版本时用 `uv tool run --offline ruff==X.Y.Z check ...` 显式指定，核实后回填本表。

## 15. 前端工具链（v2 控制台，2026-11-21）

状态：已实测（Node/npm 版本与 `npm install` 输出为原始结果；**未做任何真实运行验收**）。

| 项 | 实测值 / 记录 |
|---|---|
| node | **v24.13.0**（Windows 侧 `node -v`；WSL 内 `node` 不在 PATH，实测不可用） |
| npm | **11.6.2**（Windows 侧；WSL 的 `npm` 指向 `/mnt/c/Program Files/nodejs/npm`） |
| registry | `https://registry.npmjs.org/`（`npm view` 与 `npm install` 均可达） |
| 安装命令 | `node "C:\Program Files\nodejs\node_modules\npm\bin\npm-cli.js" install --no-audit --no-fund --cache .\.npm-cache`（在 `web/` 内执行；`added 92 packages in 1m`，EXIT=0） |
| 缓存为什么要重定向 | npm 默认缓存目录 `%APPDATA%\npm-cache` 在工作区外，本次沙箱写不进去（表现为 `拒绝访问` / 静默 exit 1）。缓存目录 `web/.npm-cache/` 已加入 `.gitignore` |
| 锁文件 | `web/package-lock.json`（lockfileVersion 3，66,604 B），生成时间 **2026-11-21 00:09:58**（本机时间） |
| react / react-dom | 18.3.1 / 18.3.1 |
| react-router-dom | 7.18.6（peer `react >= 18`） |
| vite / @vitejs/plugin-react | 8.3.8 / 6.3.0（插件 peer 要求 vite ^8） |
| vitest | 5.1.1（peer `vite ^6.4 \|\| ^7 \|\| ^8`） |
| typescript | 5.9.3（registry 上最新为 7.0.2，本次刻意不跟） |
| jsdom | 31.0.1 |
| @testing-library/react / dom | 16.3.3 / 10.4.2 |
| @types/react / @types/react-dom | 18.3.31 / 18.3.7 |
| 构建产物 | `web/dist/`：`index.html` 0.41 kB、`index-*.css` 8.15 kB、`index-*.js` 234.16 kB（gzip 73.39 kB），`vite v8.3.8` 用时 122 ms |
| 版本选择约束 | 依赖全部固定为精确版本（不带 `^`），避免 registry 漂移；升级须重跑 typecheck / test / build 并回填本表 |

未实测项：控制台对真实 v2 服务的端到端验收（需要启动 API 并跑一次真实运行）、浏览器端 CORS 实际放行结果、Node 20 上的兼容性（本机只有 Node 24 实测记录）。

## 16. Phase 7 存储分层（MySQL + MinIO，Docker，2026-11-21）

状态：**已实测**（两个容器真实运行，写穿/pull-through/双版本/篡改检出均来自真实执行，见 Git 历史中的 `PROGRESS.md` Phase 7）。

### 16.1 镜像与运行实例

| 项 | 实测值 | 取数命令 |
|---|---|---|
| MySQL 镜像 | `mysql:8.4@sha256:a81d043930e51745522bd5c430961cf8286f0a23f0a9a2a6e0108f7ea71b0902` | `docker image inspect` |
| MySQL 服务端版本 | **8.4.13**（`MySQL Community Server - GPL`，linux/x86_64） | `docker exec cda-storage-mysql mysql --version` |
| MySQL 镜像 `.Size` | 1,102,624,541 B（Engine 29.x 未压缩口径，与 §9.1 同口径） | `docker image inspect` |
| MinIO 镜像 | `bitnamilegacy/minio@sha256:451fe6858cb770cc9d0e77ba811ce287420f781c7c1b806a386f6896471a349c` | 同上（`RepoDigests` 与该 digest 一致） |
| MinIO 服务端版本 | **DEVELOPMENT.2025-05-24T17-08-30Z**，`commit-id=ecde75f9112f8410cb6cacb4b76193f1475b587e`，go1.24.2 | `docker exec cda-storage-minio /opt/bitnami/minio/bin/minio --version` |
| MinIO 镜像 `.Size` | 397,627,129 B | `docker image inspect` |
| 容器 | `cda-storage-mysql` / `cda-storage-minio`，均 `Up (healthy)` | `docker compose ps` |
| 端口绑定 | 3306 / 9000 / 9001 均只绑 `127.0.0.1`（`HostIp=127.0.0.1`） | `docker inspect --format '{{json .HostConfig.PortBindings}}'` |
| 数据卷 | 命名卷 `cda-storage-mysql-data`、`cda-storage-minio-data`（不是 bind mount） | `docker volume ls` |
| compose 文件 | `docker/storage.compose.yml`（`--env-file docker/.env.storage`，`${VAR:?}` 强制注入） | — |

**为什么是 `bitnamilegacy` 而不是官方镜像**：MinIO 官方在 2026-09 撤掉了 Docker Hub 上的 `minio/minio` 与 `minio/mc`，
`quay.io/minio/minio` 匿名拉取返回 401（需登录）。`bitnamilegacy/minio` 里是真实 MinIO 2025.5.24 服务端二进制，
并自带 `mc`（`/opt/bitnami/minio-client/bin/mc`）与 `curl`，可做 healthcheck 与独立核对。
**边界**：legacy 命名空间不再接收上游安全更新，`2025-05-24` 之后的上游修复不会自动进入；切回官方需先解决 registry 可达性。

### 16.2 应用侧依赖

| 项 | 版本 | 来源 |
|---|---|---|
| `PyMySQL` | 1.2.4 | `pyproject.toml` 直接依赖（纯 Python，不引入 mysqlclient 的系统库） |
| `minio` | 7.2.20 | 同上（S3 兼容客户端） |
| 传递依赖（`requirements.lock` 新增） | `argon2-cffi 25.1.0`、`argon2-cffi-bindings 26.2.0`、`cffi 2.1.1` | `minio` 的请求签名需要 |
| 既有传递依赖新增引用方 | `certifi` / `typing-extensions` / `urllib3 2.8.0` 增加 `via minio` | 同上，版本未变 |

**venv 与锁文件对齐（如实记录）**：装依赖后实测 `ormsgpack 1.13.0`、`xxhash 4.0.2`——这两个值本来就在
`git show HEAD:requirements.lock` 里，属宿主 venv 此前漂高后**回落到锁定值**，不是本轮改动锁文件。
锁文件本轮的实际变化只有新增 `PyMySQL` / `minio` 及其传递依赖（`git diff -- requirements.lock` 可复核）。

未做：未对这两个镜像跑 `docker scout`（§9 的 `cda-eda` 扫描结论不适用）；未做 TLS（MinIO `CDA_MINIO_SECURE=0`、MySQL 无 TLS）、
未做删除/GC 与备份恢复演练、未压测并发。

## 17. 平台整改阶段 3：独立 Worker 实机组合（2026-11-23）

状态：本机 FIFO 企业作业与原 Runner 对照四项断言通过；不是六设计、供应链或签核结论。
原始证据 `scratch/p3-accept-efb46e2add264c03a208cbb387d56c1d/report.json`，
XML/执行/verdict 的版本化引用同时持久化在 MySQL + MinIO，未以单测夹具替代。

| 项 | 本轮真实值 / 来源 |
|---|---|
| 执行组合 | Docker Desktop + WSL Ubuntu，API 回环 `:8113`，独立 `app.scheduling.serve --once`，`auth=none`、`storage_backend=minio+mysql` |
| 批准本地镜像 | 已有 `cda-app:1.0`；本轮没有构建、commit 镜像或拉取 |
| 实际 `image_id` | `sha256:8791cea2413e2e4b75190422f4f83ff583643c098d3fbe1e9af5fd703089cd70`；两次 `ExecutionStore` 与容器 inspect 对应身份一致 |
| Verilator / cocotb | 仿真原生日志 `Verilator 5.050 2026-07-01 rev conda-forge build` / `cocotb v2.1.0` |
| 嵌入 Python | 原生仿真日志 `Using Python 3.12.12 interpreter at /opt/eda/env/bin/python`；不以历史 CLI 3.12.16 记录覆盖本次嵌入输出，版本差异未调查 |
| 企业 FIFO | job `cd9a50b5d4b4457685ea5808fe99429d`，PASSED，XML `tests=7/failures=0/skipped=0`，`expected_tests=7` |
| XML 身份 | version 1，4301 B，`sha256:86658bacb4ca36ba86b75025b09b3f9e62b2041579e8b64bd3a529465e785fbe` |
| 负例 | job `c88052ee04674b809ddb334309ac059f`，`/bin/true` 退出 0、无 XML，BLOCKED/evidence_invalid，计数为 null |
| 网络 | 正反例实际 inspect `HostConfig.NetworkMode=none`；原 Runner Docker argv 同样 `--network=none` |
| 原流程对照 | `p3-legacy-ee3719946b6c42d28108246485b86c2e`，同一 golden/visible 与同一镜像，7/0/0、PASS，与企业计数/verdict 一致 |
| XML 解析/落库 | 唯一 `parse_results_xml` + `derive_simulation_verdict`，`assess_results_xml` 组合；追加 `platform_simulation_results`，不改旧列/表，schema 版本仍 1 |

兼容修复及边界：

- `cda-eda:6.9` 缺 PyYAML，第一轮新应用模块入口报 `ModuleNotFoundError: No module named 'yaml'`；
  未联网补包，转用已有 `cda-app:1.0`。不改变原流程默认镜像，也不宣称 6.9 具备应用全部依赖。
- triplet-only C++ 环境中，构建身份探测允许裸 g++ NOT_INSTALLED 后继续白名单 `cxx.triplet.version`；
  所有候选均缺失仍 NOT_INSTALLED，执行但版本无效仍 UNSUPPORTED，不新增软链或伪造版本。
- Worker 本地镜像解析不把 image_id 冒充 registry manifest digest；进程内固定已解析 image_id，
  启动要求 Docker 可用，不静默降级或拉取镜像；受管容器执行后按当前回收策略删除。
- 原流程对照首次宿主非交互 PATH 缺 Verilator，后续按其既有 Docker 装配执行并通过；
  没有把 NOT_INSTALLED 当仿真通过。失败目录保留，详情见 Git 历史中的 `docs/progress.md` 阶段 3。
- 本轮只验证 FIFO 默认参数的 visible 套件、部署批准命令与停止后证据写入；
  隐藏套件、其它参数/设计、真实 IdP/商业 EDA、供应链扫描、TLS、恢复和资源压测未纳入本次结论。
- §14 的 `All checks passed` 是 2026-11-20 历史快照；平台整改阶段 0 导入代码后有存量告警。
  本阶段 13 个改动代码文件与 HEAD 的诊断签名对照为当前 60 / 基线 63、新增 0，
  `scratch/p3-lint.json` 为真实输出；不宣称当前全仓 lint 全绿。

## 18. 平台整改阶段 4：数据收敛与迁移（2026-11-24 实测）

状态：源码、Compose、初始化资产与文档已实现，并于 2026-11-24 在本机完成真实验收（全量单测 1439 passed、存储集成 6 passed、schema-verify main/test 均通过）。下列数字均来自当次执行。

| 项 | 当前实现 / 待验证边界 |
|---|---|
| 运行元数据 | MySQL `platform_runs` 为权威；报告正文与产物字节以 MinIO 为权威；本地目录只是缓存 |
| profile | 单实例 `cda_main` / `cda_test` / `cda_scratch`，MinIO 三桶；只有 main 回退旧 `CDA_MYSQL_*` / `CDA_MINIO_BUCKET` |
| schema | `platform_schema_migrations` 记录迁移名与 DDL checksum；启动只读校验，未迁移即失败 |
| 统一入口 | `make db-init PROFILE=<profile>` 应用 schema 后创建桶并写硬配额；main 另需迁移账号、`--allow-production` 与 `CDA_ALLOW_MAIN_DDL=1` |
| 数据目录 | `${CDA_STORAGE_DATA_ROOT}/mysql` 与 `/minio` bind mount；必须为 WSL ext4/原生 Linux 绝对路径，拒绝 `/mnt/*` |
| 资源上限 | MySQL 2 CPU/2 GiB/512 MiB reservation/256 PID；MinIO 1 CPU/1 GiB/256 MiB reservation/256 PID；`minio-init` 0.5 CPU/256 MiB/64 PID |
| 桶配额 | main/test/scratch 默认 100/20/20 GiB，由镜像自带 `mc admin bucket quota --hard` 写入；尚未验证命令实际行为 |
| 凭据 | 初始化 SQL 只有占位密码；真实口令从环境变量注入；main 运行账号与迁移账号分离 |
| 旧 SQLite | 只读 JSONL + manifest 归档，源文件不删除、不改写、不导入；`runs/archive/20261124T-p4a` 已生成并 `archive-verify` 通过 |
| MinIO 故障 | 列表/摘要只读 MySQL；详情/导出/Canvas 返回 503；已用不可达 endpoint 做故障注入 |
| 集成测试 | MySQL/MinIO 不可用返回 `InfrastructureFault`/69 不 skip；已实跑 |

本轮实测（2026-11-24，全部真实执行）：

| 项 | 真实结果 |
|---|---|
| 全量单测 | `1439 passed in 713.89s`（含新增 2 条 verify lint 阶段用例） |
| 存储集成 | `CDA_STORAGE_IT=1` → `6 passed in 3.01s`，`PYTEST_RC=0` |
| schema 只读校验 | `schema-verify 通过：profile=main version=1`、`profile=test version=1` |
| 故障注入 | MySQL 不可达 → `1 failed` + `PYTEST_RC=69`，无 skip |
| SQLite 归档 | `rows=6`、源库 sha256 `c77245fb…41cf` 与 manifest 一致、`archive-verify 通过` |
| Docker 隔离 | `EDA_DOCKER_IMAGE=cda-eda:6.9` → `7 passed, 3 deselected in 12.69s` |
| 容器存量 | 15 → 2（`cda-storage-mysql` / `cda-storage-minio`）；镜像 8 → 4；卷 18 → 7 |
| 旧单库 | `chipdesign`（33 表）已 dump（sha256 `45c2239f…`）后 DROP；三个 profile 库各 35 表 |

§16 的命名卷 `cda-storage-mysql-data` / `cda-storage-minio-data` 是 2026-11-21 的历史实测记录，保留不改写。
2026-11-24 已把运行时从这两个旧卷迁到 `${CDA_STORAGE_DATA_ROOT}` 的 bind mount（先 mysqldump 三库 +
复制 MinIO 数据卷，再 `compose down/up`，然后导回）：导入后表数 35/35/0（scratch 本就未迁移）、
`platform_schema_migrations` 3 行、`platform_runs` main 0 / test 4，与迁移前一致。旧卷保留作备份，未删除。

迁移中暴露的真实缺陷（已修）：`docker/storage.compose.yml` 只把 `CDA_MYSQL_MAIN_PASSWORD` 映射成
`MYSQL_PASSWORD`，没按变量名传给容器，`10-apply-passwords.sh` 第 5 行就报“未设置”退出，
而 MySQL 官方 entrypoint **只打错误继续启动**，于是新建数据目录里的六个账号停在初始化 SQL 的占位口令上，
`cda_test_runtime` 连接被拒（1045）。补上该变量后重跑同一脚本，六个账号逐一实测 `SELECT 1` 均返回 1。
结论：初始化脚本失败不制止启动，必须把“账号能否登录”作为初始化后置检查，不能只看容器 healthy。

2026-11-24 后续清理（同一标准，真实执行）：

- 无 tag 悬空镜像 1 个（1.99GB，旧 `cda-eda` 构建）确认无容器引用后 `docker rmi` 删除；仍为 4 个具名镜像、0 悬空。
- MinIO 遗留桶 `chipdesign-artifacts`（旧单库时代的回归证据，2224 个对象 / 34MB）不属于任何 profile：
  先 `tar -czf` 打包到 `${CDA_STORAGE_DATA_ROOT}/backup-20261124T071529Z/chipdesign-artifacts-legacy-20261124T073125Z.tar.gz`
  （1.7MB，sha256 `7860da38…27f1`，归档内 2224 个文件与源一致），再用容器内 `mc rb --force` 正式删除；
  删除后 `mc ls local` 只剩 `cda-artifacts-test`，宿主数据目录 34MB → 580KB。
- 复核：`schema-verify` main/test 均 `version=1` 通过；`CDA_STORAGE_IT=1` → `6 passed in 2.95s`。

### Phase 9 环境采集：2026-12-13T05:51:13.461437+00:00

原始报告：`scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf/environment.json`

仅登记探测输出，未锁定可用证明组合。

    {
      "schema_version": 1,
      "captured_at": "2026-12-13T05:51:13.461437+00:00",
      "status": "OK",
      "isolation": "docker",
      "image": "cda-eda:formal",
      "probes": [
        {
          "key": "sby.version",
          "status": "OK",
          "execution": {
            "command_key": "sby.version",
            "argv": [
              "/usr/bin/docker",
              "run",
              "--rm",
              "--network=none",
              "--cpus=1",
              "--memory=2048m",
              "--pids-limit=256",
              "--cap-drop=ALL",
              "--security-opt=no-new-privileges",
              "--mount=type=bind,src=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent,dst=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent,readonly",
              "--mount=type=bind,src=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf,dst=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf",
              "--workdir=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf",
              "--user=1000:1000",
              "cda-eda:formal",
              "timeout",
              "--signal=KILL",
              "35s",
              "sby",
              "--version"
            ],
            "exit_code": 0,
            "stdout": "SBY v0.70\n",
            "stderr": "",
            "duration_s": 0.408100218999607,
            "timed_out": false,
            "stdout_truncated": false,
            "stderr_truncated": false,
            "truncated_bytes": 0,
            "cwd": "/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf"
          }
        },
        {
          "key": "yosys.version",
          "status": "OK",
          "execution": {
            "command_key": "yosys.version",
            "argv": [
              "/usr/bin/docker",
              "run",
              "--rm",
              "--network=none",
              "--cpus=1",
              "--memory=2048m",
              "--pids-limit=256",
              "--cap-drop=ALL",
              "--security-opt=no-new-privileges",
              "--mount=type=bind,src=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent,dst=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent,readonly",
              "--mount=type=bind,src=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf,dst=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf",
              "--workdir=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf",
              "--user=1000:1000",
              "cda-eda:formal",
              "timeout",
              "--signal=KILL",
              "35s",
              "yosys",
              "-V"
            ],
            "exit_code": 0,
            "stdout": "Yosys 0.68+post (git sha1 a5af9d690, Release, GNU /usr/local/bin/wrapped-cc/g++ 15.2.0)\n",
            "stderr": "",
            "duration_s": 0.3165674720003153,
            "timed_out": false,
            "stdout_truncated": false,
            "stderr_truncated": false,
            "truncated_bytes": 0,
            "cwd": "/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf"
          }
        },
        {
          "key": "z3.version",
          "status": "OK",
          "execution": {
            "command_key": "z3.version",
            "argv": [
              "/usr/bin/docker",
              "run",
              "--rm",
              "--network=none",
              "--cpus=1",
              "--memory=2048m",
              "--pids-limit=256",
              "--cap-drop=ALL",
              "--security-opt=no-new-privileges",
              "--mount=type=bind,src=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent,dst=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent,readonly",
              "--mount=type=bind,src=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf,dst=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf",
              "--workdir=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf",
              "--user=1000:1000",
              "cda-eda:formal",
              "timeout",
              "--signal=KILL",
              "35s",
              "z3",
              "--version"
            ],
            "exit_code": 0,
            "stdout": "Z3 version 5.5.0 - 64 bit\n",
            "stderr": "",
            "duration_s": 0.29154821900010575,
            "timed_out": false,
            "stdout_truncated": false,
            "stderr_truncated": false,
            "truncated_bytes": 0,
            "cwd": "/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf"
          }
        },
        {
          "key": "yosys.slang",
          "status": "OK",
          "execution": {
            "command_key": "yosys.slang",
            "argv": [
              "/usr/bin/docker",
              "run",
              "--rm",
              "--network=none",
              "--cpus=1",
              "--memory=2048m",
              "--pids-limit=256",
              "--cap-drop=ALL",
              "--security-opt=no-new-privileges",
              "--mount=type=bind,src=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent,dst=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent,readonly",
              "--mount=type=bind,src=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf,dst=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf",
              "--workdir=/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf",
              "--user=1000:1000",
              "cda-eda:formal",
              "timeout",
              "--signal=KILL",
              "35s",
              "yosys",
              "-Q",
              "-T",
              "-p",
              "help read_slang"
            ],
            "exit_code": 0,
            "stdout": "\n-- Running command `help read_slang' --\n\n    read_slang [options] [filename]\n\nRead SystemVerilog sources and elaborate a design hierarchy into word-level\nnetlist form.\n\n    --std (1364-2005 | 1800-2017 | 1800-2023 | latest)\n        The version of the Verilog or SystemVerilog language to use\n\n    -I,--include-directory,+incdir <dir-pattern>[,...]\n        Additional include search paths\n\n    --isystem <dir-pattern>[,...]\n        Additional system include search paths\n\n    --disable-local-includes\n        Disables \"local\" include path lookup, where include directives search\n        relative to the file containing the directive first\n\n    --incdir-first\n        Search user-specified include directories (+incdir/-I) before the\n        local directory of the file containing the include directive. This\n        matches the behavior of VCS and similar simulators\n\n    -D,--define-macro,+define <macro>=<value>\n        Define <macro> to <value> (or 1 if <value> ommitted) in all source\n        files\n\n    -U,--undefine-macro <macro>\n        Undefine macro name at the start of all source files\n\n    --max-include-depth <depth>\n        Maximum depth of nested include files allowed\n\n    --libraries-inherit-macros\n        If true, library files will inherit macro definitions from the primary\n        source files. --single-unit must also be passed when this option is\n        used.\n\n    --enable-legacy-protect\n        If true, the preprocessor will support legacy protected envelope\n        directives, for compatibility with old Verilog tools\n\n    --translate-off-format <common>,<start>,<end>\n        Set a format for comment directives that mark a region of disabled\n        source text. The format is a common keyword, a start word, and an end\n        word, each separated by commas. For example,\n        'pragma,translate_off,translate_on'\n\n    --map-keyword-version <keyword-version>+<file-pattern>[,...]. \n        Indicates that any files used during parsing which match the given\n        patterns should be parsed using the provided language keywords\n        version, as if they contained a `begin_keywords directive. For example\n        '1364-2005+*.v,*.vh'\n\n    --allow-macro-trailing-space\n        If true, the preprocessor will allow trailing whitespaces after the\n        continuation character in a macro definition\n\n    --show-parsed-files\n        Print the name and kind of each file as it is parsed.\n\n    --allow-missing-protected-scope-end\n        If true, the preprocessor will assume that a missing end of scope\n        keyword for a module/program/package/class inside an include file with\n        protected code has the end of scope keyword inside the protected code.\n        This only works if the include file with protected code does not\n        include any other files.\n\n    --cmd-ignore <vendor_cmd>,<N>\n        Define rule to ignore vendor command <vendor_cmd> with its following\n        <N> parameters. A command of the form +xyz will also match any vendor\n        command of the form +xyz+abc, as +abc is the command's argument, and\n        doesn't need to be matched.\n\n    --cmd-rename <vendor_cmd>,<slang_cmd>\n        Define rule to rename vendor command <vendor_cmd> into existing\n        <slang_cmd>\n\n    --ignore-directive <directive>\n        Ignore preprocessor directive and all its arguments until EOL\n\n    --max-parse-depth <depth>\n        Maximum depth of nested language constructs allowed\n\n    --max-lexer-errors <count>\n        Maximum number of errors that can occur during lexing before the rest\n        of the file is skipped\n\n    -j,--threads <count>\n        The number of threads to use to parallelize parsing\n\n    -C <file-pattern>[,...]\n        One or more files containing independent compilation unit listings.\n        The files accept a subset of options that pertain specifically to\n        parsing that unit and optionally including it in a library.\n\n    --max-hierarchy-depth <depth>\n        Maximum depth of the design hierarchy\n\n    --max-generate-steps <steps>\n        Maximum number of steps that can occur during generate block\n        evaluation before giving up\n\n    --max-constexpr-depth <depth>\n        Maximum depth of a constant evaluation call stack\n\n    --max-constexpr-steps <steps>\n        Maximum number of steps that can occur during constant evaluation\n        before giving up\n\n    --max-constant-size <bits>\n        Maximum number of bits a single constant value can occupy during\n        constant evaluation before giving up\n\n    --constexpr-backtrace-limit <limit>\n        Maximum number of frames to show when printing a constant evaluation\n        backtrace; the rest will be abbreviated\n\n    --max-instance-array <limit>\n        Maximum number of instances allowed in a single instance array\n\n    --max-enum-values <limit>\n        Maximum number of members allowed in a single enum declaration\n\n    --max-udp-coverage-notes <limit>\n        Maximum number of UDP coverage notes that will be generated for a\n        single warning about missing edge transitions\n\n    --compat <mode>\n        Attempt to increase compatibility with the specified tool. Valid\n        options: 'default', 'vcs', 'all'\n\n    -T,--timing min|typ|max\n        Select which value to consider in min:typ:max expressions. Valid\n        options: 'min', 'typ', 'max'\n\n    --timescale <base>/<precision>\n        Default time scale to use for design elements that don't specify one\n        explicitly\n\n    --allow-use-before-declare\n        Don't issue an error for use of names before their declarations\n\n    --ignore-unknown-modules\n        Don't issue an error for instantiations of unknown modules, interface,\n        and programs\n\n    --relax-enum-conversions\n        Allow all integral types to convert implicitly to enum types\n\n    --relax-string-conversions\n        Allow string types to convert implicitly to integral types\n\n    --allow-hierarchical-const\n        Allow hierarchical references in constant expressions\n\n    --allow-toplevel-iface-ports\n        Allow top-level modules to have interface ports\n\n    --allow-recursive-implicit-call\n        Allow implicit call expressions to be recursive function calls\n\n    --allow-bare-value-param-assigment\n        Allow module parameter assignments to elide the parentheses\n\n    --allow-self-determined-stream-concat\n        Allow self-determined streaming concatenation expressions\n\n    --allow-merging-ansi-ports\n        Allow merging ANSI port declarations with nets and variables declared\n        in the instance body\n\n    --lint-only\n        Only perform linting of code, don't try to elaborate a full hierarchy\n\n    --disable-instance-caching\n        Disable the use of instance caching, which normally allows skipping\n        duplicate instance bodies to save time when elaborating\n\n    --disallow-refs-to-unknown-instances\n        When using --ignore-unknown-modules, explicitly disallow references to\n        ignored module instances by issuing an error\n\n    --allow-genblk-reference\n        Allow references to unnamed generate blocks via their external names\n        (e.g. genblk1)\n\n    --allow-virtual-iface-with-override\n        Allow interface instances that are bind/defparam targets to be\n        assigned to virtual interfaces\n\n    --allow-array-concat-assign-pattern\n        Allow assignment pattern expressions to be used in unpacked array\n        concatenations. The LRM states that these are not assignment-like\n        contexts but some tools allow it anyway.\n\n    --allow-lib-module-redef\n        Allow multiple definitions of the same module, interface, program, or\n        primitive at the root scope within the same library when the\n        conflicting definition comes from a library file (-v / --libfile); the\n        first definition is kept and subsequent library-file redefinitions are\n        silently discarded\n\n    --allow-cross-auto-bin-max\n        Allow the legacy SystemVerilog 3.1a cross_auto_bin_max coverage option\n        to be set on covergroups and crosses. The option is accepted and\n        ignored.\n\n    --infer-input-ports-as-vars\n        Infer ANSI input ports that have an explicit data type as variables\n        instead of nets. By default such ports are treated as nets, following\n        the LRM.\n\n    --top <name>\n        One or more top-level modules to instantiate (instead of figuring it\n        out automatically)\n\n    -G <name>=<value>\n        One or more parameter overrides to apply when instantiating top-level\n        modules\n\n    -L <library>\n        A list of library names that controls the priority order for module\n        lookup\n\n    --defaultLibName <name>\n        Sets the name of the default library\n\n    --define-system-task <prototype>\n        Define a custom system task or function. The subroutine name must\n        start with '$'. Optionally include a port list and, for functions, a\n        return type using standard SystemVerilog syntax (e.g. 'function int\n        $my_func(int a, string b)'). If neither a port list nor a return type\n        is specified the subroutine accepts any number of arguments and is\n        treated as a task.\n\n    -W <warning>\n        Control the specified warning\n\n    --waiver-file <file>\n        Path to TOML file containing diagnostic waiver rules (repeatable)\n\n    --color-diagnostics\n        Always print diagnostics in color. If this option is unset, colors\n        will be enabled if a color-capable terminal is detected.\n\n    --diag-column\n        Show column numbers in diagnostic output\n\n    --diag-column-unit <unit>\n        Unit for column numbers in diagnostics. Valid options: 'byte',\n        'display'\n\n    --diag-location\n        Show location information in diagnostic output\n\n    --diag-source\n        Show source line or caret info in diagnostic output\n\n    --diag-option\n        Show option names in diagnostic output\n\n    --diag-include-stack\n        Show include stacks in diagnostic output\n\n    --diag-macro-expansion\n        Show macro expansion backtraces in diagnostic output\n\n    --diag-abs-paths\n        Display absolute paths to files in diagnostic output\n\n    --diag-hierarchy always|never|auto\n        Show hierarchy locations in diagnostic output. Valid options: 'auto',\n        'always', 'never'\n\n    --print-unused-waivers\n        Print detailed information about unused diagnostic waivers\n\n    --diag-json <file>\n        Dump all diagnostics in JSON format to the specified file, or '-' for\n        stdout\n\n    --error-limit <limit>\n        Limit on the number of errors that will be printed. Setting this to\n        zero will disable the limit.\n\n    --suppress-warnings <file-pattern>[,...]\n        One or more paths in which to suppress warnings\n\n    --suppress-macro-warnings <file-pattern>[,...]\n        One or more paths in which to suppress warnings that originate in\n        macro expansions\n\n    --single-unit\n        Treat all input files as a single compilation unit\n\n    -v,--libfile <file-pattern>[,...]\n        One or more library files, which are separate compilation units where\n        modules are not automatically instantiated\n\n    --libmap <file-pattern>[,...]\n        One or more library map files to parse for library name mappings and\n        file lists\n\n    -y,--libdir <dir-pattern>[,...]\n        Library search paths, which will be searched for missing modules\n\n    --dir-prefix <prefix>\n        Directory prefix to prepend to source file paths when the file is not\n        found at the listed path. Multiple prefixes are tried in the order\n        they are specified. Must be specified before the source files that may\n        need it.\n\n    -Y,--libext,+libext <ext>\n        Additional library file extensions to search\n\n    --exclude-ext <ext>\n        Exclude provided source files with these extensions\n\n    -f <file-pattern>[,...]\n        One or more command files containing additional program options. Paths\n        in the file are considered relative to the current directory.\n\n    -F <file-pattern>[,...]\n        One or more command files containing additional program options. Paths\n        in the file are considered relative to the file itself.\n\n    --depfile-target\n        Output depfile lists in makefile format, creating the file with\n        `<target>:` as the make target\n\n    --Mall,--all-deps <file>\n        Generate dependency file list of all files used during parsing\n\n    --Minclude,--include-deps <file>\n        Generate dependency file list of just include files that were used\n        during parsing\n\n    --Mmodule,--module-deps <file>\n        Generate dependency file list of source files parsed, excluding\n        include files\n\n    --depfile-trim\n        Trim unreferenced files before generating dependency lists (also\n        implies --depfile-sort)\n\n    --depfile-sort\n        Topologically sort the emitted files in dependency lists\n\n    --dfa-unique-priority\n        Respect the 'unique' and 'priority' keywords when analyzing data flow\n        through case statements\n\n    --dfa-four-state\n        Require that case items cover X and Z bits to assume full coverage in\n        data flow analysis\n\n    --allow-multi-driven-locals\n        Allow subroutine local variables to be driven from multiple\n        always_comb/_ff blocks\n\n    --allow-dup-initial-drivers\n        Allow signals driven in an always_comb or always_ff block to also be\n        driven by initial blocks\n\n    --max-case-analysis-steps <steps>\n        Maximum number of steps that can occur during case analysis before\n        giving up\n\n    --max-loop-analysis-steps <steps>\n        Maximum number of steps that can occur during loop analysis before\n        giving up\n\n    --dump-ast\n        Dump the AST\n\n    --no-proc\n        Disable lowering of processes\n\n    --keep-hierarchy\n        Keep hierarchy (experimental; may crash)\n\n    --best-effort-hierarchy\n        Keep hierarchy in a 'best effort' mode\n\n    --ignore-timing\n        Ignore delays for synthesis\n\n    --ignore-initial\n        Ignore initial blocks for synthesis\n\n    --ignore-assertions\n        Ignore assertions and formal statements in input\n\n    --unroll-limit <limit>\n        Set unrolling limit (default: 4000)\n\n    --no-implicit-memories\n        Disable implicit memory inference. Without this option used, all\n        variables with at least one unpacked dimension are candidates for\n        memory inference. With this option used, inference will be restricted\n        to those variables annotated with one of the following memory style\n        attributes: ram_block, rom_block, ram_style, rom_style, ramstyle,\n        romstyle, syn_ramstyle, syn_romstyle\n\n    --empty-blackboxes\n        Assume empty modules are blackboxes\n\n    --ast-compilation-only\n        For developers: stop after the AST is fully compiled\n\n    --no-default-translate-off-format\n        Do not interpret any comment directives marking disabled input unless\n        specified with '--translate-off-format'\n\n    --allow-dual-edge-ff\n        Allow synthesis of dual-edge flip-flops (@(edge))\n\n    --no-synthesis-define\n        Don't add implicit -D SYNTHESIS\n\n    --blackboxed-module\n        Mark the named module for blackboxing. Whenever an instance of the\n        given module is found in the designhierarchy, its content will not be\n        elaborated and instead the instance will be imported as a black box.\n\n    --udp-handling\n        Set the processing mode for user defined primitives. When set to\n        'blackboxes' the UDP is treated as a blackboxed instance. When set to\n        'error', an error is emitted if a UDP is encountered. By default, the\n        frontend emits an error.. Valid options: 'error', 'blackboxes'\n\n    --compat-mode\n        Deprecated option which is effectively always on. The old help message\n        was \"Be relaxed about the synthesis semantics of some language\n        constructs\"\n\n    --extern-modules\n        Deprecated option which is effectively always on. The old help message\n        was \"Import as an instantiable blackbox any module which was\n        previously loaded into the current design with a Yosys command; this\n        allows composing hierarchy of SystemVerilog and non-SystemVerilog\n        modules\"\n\n\n",
            "stderr": "",
            "duration_s": 0.3357036529996549,
            "timed_out": false,
            "stdout_truncated": false,
            "stderr_truncated": false,
            "truncated_bytes": 0,
            "cwd": "/mnt/c/Users/aw/IdeaProjects/chipdesign-agent/scratch/run-20261213T055112Z-120fd7f19ded48159a45bd9f351ff4bf"
          }
        }
      ],
      "combination_verified": false
    }

### Linux 计算节点和独立 CLI Runner 实测

WSL Ubuntu，Docker 镜像 ID `sha256:c6483fee6079d92b07b75bfde4800872e1bc74368e9eef5f76f369b42e800234`。固有白名单版本探测 Verilator 5.050，Cocotb 2.1.0。独立 Runner 在本机运行 FIFO，原生 XML 计数 7/0/0。该统一镜像的 yosys.version 退出码 127。当前节点未提供 srun、bsub 或 qsub，调度器参数有测试覆盖，未锁定外部集群或商业工具版本。

### 本地高级 Worker 的 Yosys 镜像
- `docker/Dockerfile.unified-advanced` 从已安装的仿真镜像 `sha256:c6483fee6079d92b07b75bfde4800872e1bc74368e9eef5f76f369b42e800234` 和形式镜像 `sha256:62287288387eec2f51763cb863ca073a3e57ea2a863972bf36bf1fb6e4811355` 离线构建。
- Docker Engine 镜像 ID `sha256:45dfde96e748b5c6cdcddbc7b294469bbed8d0fe7fc250e1a7550379665eced3`。实测 Verilator 5.050、Cocotb 2.1.0、Yosys 0.68+post（a5af9d690）、ABC 1.01、SBY v0.70、Z3 5.5.0。构建通过 `read_slang` 探测。原始仿真镜像和冻结镜像的 ID 保持。

### 高级 Worker 原理图渲染
- 新镜像 `cda-eda:unified-advanced-netlistsvg102` 的 Docker ID 为 `sha256:21a37550974a5695bb47d0a4544684d3b6e9f0d6094c041842f370e660f86685`。Node v22.22.2、netlistsvg 1.0.2，完整依赖与 npm tarball 完整性摘要见 `docker/unified-netlist/package-lock.json`。
- 离线构建验证了 netlistsvg 版本。用同一 Run 的 461 单元 JSON 网表在只读、无网络 Docker 容器运行登记原理图入口，输出 696393 字节的 SVG，通过原有内容校验。
