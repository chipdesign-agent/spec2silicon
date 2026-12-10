# P4 执行侧工具链探测记录（2026-12-05）

> 本文件是 P4 开头的环境探测原始记录。按常驻规则，这类结论本应写入 `COMPAT.md` 对应小节，
> 但本轮 `COMPAT.md`（与 `BLOCKERS.md` 一样）处于 IDE 待审改动锁定状态，编辑器拒绝写入；
> 为不绕过该保护、也不假装已回填，这里保留完整真实输出，并在 `PROGRESS.md` 的 P4 小节登记
> 「待 `COMPAT.md` 解锁后合并为 §19」。
>
> 所有命令均为只读探测：不构建镜像、不安装软件、不删除对象。原始输出同时落盘在
> `out/p4-probe-env.txt`、`out/p4-probe-host.txt`、`out/p4-probe-all.txt`。

## 1. 探测命令

| 项 | 命令 |
|---|---|
| 仓库自带探测链 | `~/.venvs/cda/bin/python scripts/probe_env.py` |
| 宿主 conda EDA 环境 | `bash scratch/p4_probe_host.sh`（`PATH=/home/aw/.local/eda/bin:$PATH`） |
| 宿主 + 全部本地镜像 | `bash scratch/p4_probe_all.sh` |
| 容器内真实编译运行 | `bash scratch/p4_probe_image3.sh cda-eda:6.9` |

## 2. 宿主（WSL Ubuntu，conda EDA 环境 `/home/aw/.local/eda`）

| 工具 | 状态 | 版本 / 路径 |
|---|---|---|
| verilator | OK | Verilator 5.050 2026-07-01 rev conda-forge build，`/home/aw/.local/eda/bin/verilator` |
| verilator_coverage | OK | `/home/aw/.local/eda/bin/verilator_coverage` |
| cocotb | OK | 2.1.0（`cocotb-config --version` 与 `import cocotb` 一致） |
| make | OK | GNU Make 4.4.1 |
| g++ / gcc | OK | conda-forge gcc 16.2.0 |
| python3（EDA 环境） | OK | 3.12.16 |
| docker | OK | 29.9.3，`/usr/bin/docker` |
| iverilog / vvp | **NOT_INSTALLED** | - |
| yosys | **NOT_INSTALLED** | - |
| sby（SymbiYosys） | **NOT_INSTALLED** | - |
| openroad | **NOT_INSTALLED** | - |
| sv2v | **NOT_INSTALLED** | - |

`scripts/probe_env.py`（仓库自身的白名单 + 日志探测链）给出同一结论：
`verilator OK 5.050`、`make OK 4.4.1`、`docker OK 29.9.3`、`yosys / sby / openroad NOT_INSTALLED`。

**探测坑（必须写死在命令里，否则结论不可复现）**：`bash -lc` 的默认 PATH 不含
`/home/aw/.local/eda/bin`，直接 `command -v verilator` 会误报缺失；项目自带的
`app/tools/eda/probe.py` 通过 `CHIPDESIGN_EDA_PREFIX`（默认 `~/.local/eda`）解析，因此结论正确。

## 3. 本地镜像（三个 `cda-eda` 全部一致）

| 镜像 | IMAGE_ID | verilator | verilator_coverage | cocotb-config | make | iverilog | yosys | sby | openroad |
|---|---|---|---|---|---|---|---|---|---|
| `cda-eda:6.9` | `sha256:7de33034f3e02537a42ba8fe33a8b09e9e8aebb49423636f34b17d3168220d62`（2026-11-20T09:04:21Z） | `/opt/eda/env/bin/verilator` | OK | OK 2.1.0 | OK | MISSING | MISSING | MISSING | MISSING |
| `cda-eda:unified-frozen-fifo-v6` | `e23b7c86b846` | OK | OK | OK | OK | MISSING | MISSING | MISSING | MISSING |
| `cda-eda:unified-scratch-yaml603` | `c6483fee6079` | OK | OK | OK | OK | MISSING | MISSING | MISSING | MISSING |

`cda-app:1.0`（`8791cea2413e`）为应用镜像，不含 EDA 工具，不参与执行侧锁定。
`.env` 当前未设置 `EDA_DOCKER_IMAGE`；`Makefile` 默认导出 `cda-eda:6.9`。
受管运行需要 `sha256:` 全格式镜像 ID（`app/workflow/unified/profiles.py` 强校验），本轮不改默认配置。

## 4. 容器内真实可执行性（不止 `command -v`）

容器里没有 `g++` / `gcc` / `cc` 别名，只有 triplet 名（`x86_64-conda-linux-gnu-g++`、`-gcc`、`-as`、`-ld`）。
Verilator 5.050 的 conda-forge 构建把默认 `CXX` 设为 `x86_64-conda-linux-gnu-c++`，因此实测可编译、可链接、可运行：

| 步骤 | 真实结果 |
|---|---|
| `verilator --lint-only -Wall probe.sv` | `LINT_EXIT=0`，输出 Verilator 5.050 报告 |
| `verilator --cc --exe --build -Wall --top-module counter counter.sv tb.cpp -o sim_counter` | `BUILD_EXIT=0`（`make` 调 `x86_64-conda-linux-gnu-c++` 完成编译与链接） |
| `./obj_dir/sim_counter` | 输出 `q=6`、`RUN_EXIT=0`（复位释放后 6 个时钟沿，与设计一致） |

## 5. 由探测得出的 P4 锁定组合与门禁口径

| EDA 阶段 | 本轮锁定 | 依据 |
|---|---|---|
| Lint | Verilator 5.050（宿主 + `cda-eda:6.9`） | §2、§4 |
| Simulation | Verilator 5.050 + Cocotb 2.1.0 + conda-forge gcc 16.2.0 | §2、§4 |
| Coverage | `verilator_coverage`（随 Verilator 5.050） | §2、§3 |
| Mutation | 复用同一 Verilator 仿真链 + 仓库内变异驱动 | §4 |
| Formal（SVA / sby） | **NOT_INSTALLED → 对应门禁 BLOCKED** | 宿主与三个镜像均无 `sby`、无 `yosys` |
| Synthesis / Netlist | **NOT_INSTALLED → 对应门禁 BLOCKED** | 无 `yosys` |
| 演示后端 / PPA / OpenROAD | **NOT_INSTALLED → 对应门禁 BLOCKED** | 无 `openroad`，且 `sby` 依赖的 `yosys` 也缺失 |
| Icarus / Questa / VCS / Xcelium | **NOT_INSTALLED** | 无 `iverilog` / `vvp`；商业仿真器本机不存在，且约定不访问外网取许可 |

按红线 5 / 8 / 9：缺失阶段一律以 `NOT_INSTALLED` / `BLOCKED` 结束并保留探测证据，不用退出码、
不用协议模拟测试、不把 `prove` 降级为 `bmc` 后仍报通过、不让形式或综合结论替代仿真 PASS。
后续环境补齐时，必须先重跑本文件的探测命令并把新的真实输出追加进来，再解除对应门禁。
