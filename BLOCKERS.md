# BLOCKERS.md — 阻塞记录

> 规则（见 `AGENTS.md` 工作规则）：同一问题连续失败 3 次，写入本文件并先做其他不受阻的工作。
> 每条阻塞必须写明：现象、真实报错、影响范围、绕行方案、解除条件。

---

## 平台整改阶段 6：离线 Ruff 暂不可用

- 状态：OPEN；仅阻塞 Ruff 检查，不阻塞实现与 pytest / TypeScript / Vitest。
- 现象与真实报错：WSL 项目虚拟环境和 Windows Python 执行 `python -m ruff` 均返回 `No module named ruff`；`uvx --offline ruff --version` 返回缓存中无可用 Ruff、`No solution found`。
- 已尝试三条本地路径；命令探测及本地缓存中未找到可执行文件。遵守本任务不访问外网约束，未联网安装。
- 绕行：继续运行现有离线测试、类型检查与构建；Ruff 缺失不计为检查通过。
- 解除条件：找到已有可用 Ruff，或用户另行授权依赖安装后重新运行原检查。

## BLOCKER-001：WSL 无 Verilator / cocotb / make / C++ 工具链，且 apt 需 sudo

- **状态**：**CLOSED**（2026-11-12 Phase 2 解除，见文末「解除记录」）
- **首次记录**：2026-11-12（Phase 0）
- **尝试次数**：3 / 3（第 3 次成功，前两次的真实报错保留在下文）

**现象**

WSL Ubuntu 24.04.4 中 `verilator`、`iverilog`、`yosys`、`make`、`gcc`、`g++` 全部不存在；`python3` 3.12.3 存在但 `pip`、`ensurepip`、`venv` 均缺失。

**真实报错**

```
$ sudo -n true
sudo: a password is required        (exit 1)

$ python3 -m pip --version
/usr/bin/python3: No module named pip

$ python3 -c "import ensurepip, venv"
ModuleNotFoundError: No module named 'ensurepip'
```

**为什么不能用 apt 直接装**

即使拿到 sudo，`apt-cache policy verilator` 的候选版本是 **5.020-1**，而：

- cocotb 2.x 要求 Verilator ≥ 5.036 → 不满足
- cocotb 1.9 要求 Verilator ≥ 5.022 → 仍不满足

即 apt 路线在版本上本身就不可行（详见 `COMPAT.md` §2）。

**影响范围**

- Phase 2 全部验收项（真实编译运行、results.xml 计数、同 seed 复现、反向失败用例）
- Phase 3 的真实 Verilator 集成测试
- Phase 5 的 4 个 Bug 回归

**已部分解除（2026-11-12，Phase 1）**

Python 侧已不再受阻：WSL 内用 uv 建独立 venv（`~/.venvs/cda`，Python 3.12.3）成功，
`pydantic 2.14.3 / pytest 9.2.0 / langgraph 1.2.20` 安装完成，`requirements.lock` 已生成，
83 个单元测试全部通过。**仍需解决的是 EDA 工具（verilator / make）与 cocotb 本身**，
探测结果已回填 `COMPAT.md` §5。

**绕行方案（已执行成功）**

`scripts/bootstrap_eda.sh`：在 WSL 内用 **micromamba + conda-forge 镜像** 建独立前缀环境（`~/.local/eda`），conda-forge 同时提供 Verilator 5.050、Python 3.12、make 与 gxx，cocotb 走 PyPI 镜像，全程不需要 root。

> `scripts/setup_wsl_env.sh` 是 Phase 0 的初版实现，已改为委托给 `bootstrap_eda.sh`（初版依赖 `micro.mamba.pm` 与系统 `bzip2`，实测均不可用）。

**解除记录（2026-11-12，Phase 2，真实执行）**

1. **micromamba 引导失败** → `micro.mamba.pm` 报 `OpenSSL SSL_ERROR_SYSCALL`；系统无 `bzip2` 导致 `tar -xj` 失败。
   改为从镜像取 conda 包 `micromamba-2.9.0-0.tar.bz2`（USTC 对该文件 403，TUNA/NJU 返回 206），
   并用 Python `bz2` + `tarfile` 解包。
2. **libmamba 读超时** → conda-forge `noarch/repodata.json.zst` 29.5MB，镜像约 233KB/s，默认 30s 超时必失败。
   写入 `~/.mambarc`：`remote_read_timeout_secs: 300`、`remote_max_retries: 10`。
3. **`verilator=5.036` 求解失败** → conda 把 `5.036` 归一化为 `5.36`；改用 `COMPAT.md` §3 锁定的 **5.050**。
4. **编译器名带 triplet** → verilator 生成的 makefile 找裸 `g++`；在环境内建软链并 `export CXX`。

最终实测版本（命令输出）：

```
micromamba        2.9.0
verilator         5.050 2026-07-01 rev conda-forge build
python            3.12.16  (cocotb 2.1.0)
g++ (conda-forge) 16.2.0
GNU Make          4.4.1
```

解除验证（不是退出码判定，而是结果文件计数）：

```
$ make -C examples/fifo
TESTS=7 PASS=7 FAIL=0 SKIP=0
$ cat examples/fifo/out/fifo/results.xml   # tests="7" failures="0" skipped="0"

$ ~/.venvs/cda/bin/python -m pytest tests -q
100 passed in 102.89s        # 94 单元 + 6 真实仿真集成
```

`scripts/probe_env.py` 现探测结果：`verilator OK 5.50.0`、`make OK 4.4.1`（`COMPAT.md` §5）。

**解除条件**：已满足 —— EDA 工具链可用，Phase 2 完成真实仿真闭环。

---

## BLOCKER-002：Docker daemon 未运行

- **状态**：**CLOSED**（2026-11-16 Phase 6.5 解除，真实容器证据见文末「解除记录（Phase 6.5）」）
- **首次记录**：2026-11-12（Phase 0）
- **最近复测**：2026-11-16（Phase 6.5）
- **尝试次数**：2 / 3（第 2 次即解除：Phase 0 的 Windows 侧、Phase 6 的 WSL 侧；Phase 6.5 打开 WSL 集成后通过）

**现象**

Docker CLI 存在（28.3.2），但 `docker info` 无法连接 `//./pipe/dockerDesktopLinuxEngine`，且系统中没有 Docker Desktop 进程在运行。

**真实报错**

```
error during connect: Get "http://%2F%2F.%2Fpipe%2FdockerDesktopLinuxEngine/v1.51/info":
open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified.
```

Phase 6 从 WSL 内复测，得到另一个真实输出（与 Phase 0 的 Windows 侧报错不同）：

```
$ docker info

The command 'docker' could not be found in this WSL 2 distro.
We recommend to activate the WSL integration in Docker Desktop settings.

$ echo $?
1
```

即：WSL 里的 `docker` 是 Windows 侧入口的 shim，WSL 集成未开启。两种情况下
`probe_docker` 都是 `status=ERROR`，`resolve_sandbox` 都降级为 `effective=none` 并写入 reason。

**影响范围**

Phase 6 的“容器内真实仿真 + 网络隔离 + 资源限制”验收项。Phase 6 已完成的部分：
沙箱探测（`probe_docker`）、决策与降级（`resolve_sandbox` + `EDA_REQUIRE_DOCKER`）、
argv 包装（`SandboxPlan.wrap` / `ProcessExecutor.argv_wrapper`）全部实现并有用例；
**未完成的部分**：没有任何一次仿真真的在容器内跑过，`probe_docker` 的 `OK` 分支只用假 CLI 验证过。
Phase 5 / 5.5 的自动 Debug 与基准同样在本机执行（`isolation: none`）。

**绕行方案**

按 `AGENTS.md` 降级为本地受限执行，并在结果中标注 `isolation: none`；API 层仍完整验收
（`tests/e2e/test_api_e2e.py` + 真实 uvicorn 冒烟，`counts: tests=7 failures=0 skipped=0`）。
安全敏感环境可设 `EDA_REQUIRE_DOCKER=1`，此时拿不到隔离会直接报 `IsolationUnavailableError`，
**不静默降级**。

**解除条件**

用户启动 Docker Desktop 并在 Settings → Resources → WSL Integration 勾选该发行版，使 `docker info` 返回
`Server Version:` 后：

1. 重跑 `pytest tests/integration/test_docker_probe.py -q`（应变为 `usable=True`）；
2. 设 `EDA_DOCKER_IMAGE=<带 tag 的镜像>` 后跑一次 `tests/e2e/test_api_e2e.py`，确认运行记录
   `isolation.effective=docker` 且仿真仍为 `TESTS=7 PASS=7 FAIL=0`；
3. 回填 `COMPAT.md` §8 与本节状态。

**解除记录（2026-11-16，Phase 6.5，真实容器证据）**

用户打开了 Docker Desktop 的 WSL 集成，随后用**真实容器**而不是假 CLI 逐条兑现：

| 解除条件 | 实测（原始输出在 `out/p65_docker_evidence.log`） |
|---|---|
| `docker info` 退出码 0 | `DOCKER_INFO_EXIT=0`；`Server: Docker Desktop 4.44.3 (202357)`、`Version: 28.3.2`、`OS/Arch: linux/amd64` |
| 镜像可用且可复现构建 | `cda-eda:6.5`，`Id=sha256:97ab27db6c9831494304c42a723d743d8e32350cefd3c824a225b313e2e8acf9`，811,756,196 B，`amd64/linux`；`BUILD_EXIT=0`；容器内 `verilator 5.050 / GNU Make 4.4.1 / g++ 16.2.0 / python 3.12.16 + cocotb 2.1.0` |
| 真实仿真在容器内 | 容器内 `make -C examples/fifo` → `TESTS=7 PASS=7 FAIL=0 SKIP=0`；`results.xml` 的 `hostname` 是容器 ID（非宿主） |
| API 路径 `effective=docker` | `EDA_ISOLATION=docker` 起 uvicorn → `/health` `effective=docker`、`mounts.read_only=true`；`POST /runs` → `PASSED`、`counts=tests=7 failures=0 skipped=0`；`cocotb_log` 首行 `# command:` 是完整 `docker run … make -C …/examples/fifo` |
| 逃逸负例全部被挡住 | `tests/integration/test_docker_isolation.py`（`-m docker`）两轮（加固前 / 加固后）均 `10 passed`；C-1..C-7 见 `docs/security.md` §8.5 与证据文件 |

解除过程中发现并修掉一个**真实缺陷**（不属于本 BLOCKER 的原因，但属于沙箱可靠性）：宿主
`subprocess.run(timeout=…)` 超时只杀 `docker` CLI，容器里的进程会继续跑（实测宿主 kill 后
`docker ps` 仍有 `Up 7 seconds`）。已在 `SandboxPlan.wrap` 中加容器内 `timeout --signal=KILL <n+5>s`，
并重建：宿主 t=3s 杀 CLI → 容器 t≈8s 自行结束（`CONTAINER_GONE_AFTER_CLI_KILL=5s`、`RESIDUE=` 空）。

**解除证据文件**：`out/p65_docker_evidence.log`（A/B/C/D/E/F 全部命令、退出码与原始输出）；
测试代码 `tests/integration/test_docker_isolation.py` + `tests/integration/docker_checks/*.sh`。

**解除后的适用边界**（不得越过）：

- 适用范围：**Docker Desktop（Windows 宿主）+ WSL2 集成 + 9p drvfs bind 挂载 + 非 rootless +
  宿主 uid 1000** 这一种组合；换引擎（Docker CE / Podman）、**rootless 模式**、**Linux 原生宿主**、
  其他 Windows 版本均**未验证**，必须重跑 `pytest tests -m docker` 后才能沿用结论；
- 版本事实：Docker Desktop **4.44.3 (202357)** / Engine **28.3.2** / `linux-amd64`；
- 证据只覆盖本机「Docker Desktop 4.44.3 + WSL2 + 9p drvfs 挂载 + 非 rootless + 宿主 uid 1000」；
- 只读是 9p 挂载选项，不是块设备级只读；镜像已由 Phase 6.7 改为**可复现构建**（基础镜像钉死 digest、
  micromamba 校验 sha256，产物 `cda-eda:6.7` / `sha256:51add3d3…`），但 digest 只覆盖本机 `linux/amd64`
  + Docker Desktop 这一种组合；
- 仓库根含 `.env` / `config/`（本机凭据）：只读挂载下容器仍**可读**；缩小挂载范围会破坏 C-6 的挂载断言与
  `default_cwd=repo_root` 契约，本轮只评估不改动（残留风险）。
  **2026-11-17 双轨（历史，已撤销）**：开发环境按项目要求把凭据放回仓库 `config/env.qianwen`（`config/env.*` 已 gitignore，
  仍在挂载根内，属明确取舍）；生产改由 `scripts/provision_config.sh` 部署到仓库外（`/etc/chipdesign-agent`，
  700/600）+ `CHIPDESIGN_ENV_FILE` 注入，说明见 `docs/deployment.md`。缩小挂载本身仍未做（C-6 断言原样）。
  **Phase 8 收尾更新**：开发凭据也已迁回 WSL `~/.config/chipdesign-agent/`，700/600、项目副本移除；
  真实 Docker 探测旧路径和外置路径均不存在，详见文末解除记录；
- 换宿主、rootless、或允许模型构造任意 argv 之前，**必须重跑** `pytest tests -m docker`；
- 生产环境建议 `EDA_REQUIRE_DOCKER=1`，关掉 WSL 集成时直接失败而不是静默降级。

---

## BLOCKER-005：Docker Desktop 引擎在重复执行资源类逃逸用例后不可用（`make verify` 第二次复跑变红）

- **状态**：**CLOSED**（2026-11-17 解除，Phase 6.8；根因是宿主机侧工具缺陷，不是逃逸成功、也不是隔离失效。
  已定位 → 升级 Docker Desktop 4.44.3 → 4.99.0（Engine 29.9.3）→ 三条解除条件逐条兑现）
- **首次记录**：2026-11-16（Phase 6.5 收尾）
- **根因定位**：2026-11-16（Phase 6.6，读 Docker Desktop 自有日志）
- **受控复现**：2026-11-16（Phase 6.6，C-5b×5 + C-5a+C-5b×3）→ **未复现（8 轮）**，置信度中等
- **关闭时间**：2026-11-17（Phase 6.8）
- **尝试次数**：2 / 3

**现象**

Phase 6.5 的 `make verify` 在本会话内跑了两次：第一次 `MAKE_VERIFY_EXIT=0`（strict `488 passed in 300.72s`）；
做完两处测试文件的换行修正 + 文档回填后再跑，strict 阶段变成 `3 failed, 485 passed in 348.90s`，
随后 `docker info` 也连不上 daemon（`DOCKER_INFO_EXIT=1`）。

**真实报错**

```
FAILED tests/integration/test_docker_isolation.py::test_c5c_dead_loop_is_killed
FAILED tests/integration/test_docker_isolation.py::test_c6_mount_scope_is_repo_root_only
FAILED tests/integration/test_docker_isolation.py::test_c7_argv_is_not_shell_interpreted
3 failed, 485 passed in 348.90s (0:05:48)
make: *** [Makefile:33: strict] Error 1

E  AssertionError: docker: error during connect: Head "http://%2Fvar%2Frun%2Fdocker.sock/_ping": EOF
E  assert 125 == 137

$ docker info
Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?
$ echo $? -> 1
```

Windows 侧 `tasklist` 里 `Docker Desktop.exe` 仍在（4 个进程），但 **`com.docker.backend.exe` 不在**，
`wsl -l -v` 里 `docker-desktop` 发行版仍显示 Running——即引擎后端退出了，不是 WSL 集成又关了。

**根因（2026-11-16 Phase 6.6 定位，证据链见 `out/p65_docker_evidence.log` 末段）**

时间线（宿主机本地时间）：

| 时间 | 事件 | 证据 |
|---|---|---|
| 11:43:29 | 容器内 python 触发 memcg OOM 被杀（`--memory=2g` 生效） | `memory: usage 2097152kB, limit 2097152kB`、`oom-kill:constraint=CONSTRAINT_MEMCG`、`anon-rss:2087808kB` |
| 11:50:19 | 后端日志钩子开始报 `Failed to fire hook: ... file already closed` | `monitor.log.8` 第 1 行起 |
| 11:50:19–11:52:48 | 约 2.0 万条 hook 错误，`monitor.log` 在 2 分钟内轮转 8 次（`.8`→`.1`） | 每份 2000–3000 条 `hooks=` 计数 |
| 11:52:48 | `monitor` 进程 `unexpected fault address 0xffffffffffffffff` → `fatal error` → `[signal 0xc0000005]` | `monitor.log.2` / `.1` 的 Go runtime dump |
| 11:52:48 | backend 记录 `monitor exited: exit status 2` | `com.docker.backend.exe.log.1` |
| 14:07:09 | backend 重新 `running monitor`，14:07:51 VM 重新启动，引擎自行恢复 | 同文件 + `vm/init.log` 启动序列 |

结论：直接原因是 **Docker Desktop 自身 `monitor` 子进程在 Windows 上因访问违例（`0xc0000005`，addr `0xffffffffffffffff`）致命退出**，崩溃点在其日志轮转/钩子代码里（先 `file already closed` 刷屏，再 fault）。

可排除的三类猜测（均有反证）：

1. **不是超时用例**：C-5c 用容器内 `timeout --signal=KILL`，只在容器里杀进程（exit 137），不产生宿主侧压力；
2. **不是内存超限被突破**：C-5b 的 OOM 由容器 cgroup 触发（`constraint=CONSTRAINT_MEMCG`，usage == limit == 2 GiB），被杀进程 UID=1000 位于 `/docker/<容器ID>` 内；同一模式 OOM 在 11:30、11:31、11:32、11:38 已出现 4 次，引擎均无恙。用例脚本自己打印的“分配到 3584MB”是虚拟地址空间视角，内核侧 RSS 撞 2 GiB 上限即被杀；
3. **不是 fork 炸弹，也不是宿主内存耗尽**：C-5a 被 `--pids-limit=256` 挡住；Windows 事件日志 11:00–14:30 无 2004（资源耗尽）事件，物理内存 31.4 GB（当时可用 9.9 GB），C 盘空闲 26.3 GB，也没有 docker 相关的 WER 崩溃报告。

压测的作用是**诱因/放大器**：容器与镜像 API 调用量暴增 → 后端日志量暴增 → 撞上 Docker Desktop 的日志轮转缺陷。它不是通过超时/超限/fork 炸弹突破隔离，因此**隔离结论不受影响**。

**影响范围**

- `make verify` 在本机当前是红的（3 红均来自 docker 用例的 daemon 掉线，不是隔离被突破）；
- BLOCKER-002 的结论**不受影响**：A/B/C/D 的证据都是在 daemon 健康时完成的（`10 passed`/`PASSED tests=7`）；
- 但“跑一次全量验证会打掉引擎”本身是工程问题：CI 里不能假定 daemon 永远在线。

**已做的改进**

1. **压测用例拆分（Phase 6.6）**：C-5a/b/c 加 `@pytest.mark.docker_stress`，默认 `pytest` /
   `make verify` **不跑**（`tests/conftest.py` 里 deselect），只能 `make docker-stress` 显式执行；
   每个压测用例前后做 `docker info` 健检 + `docker ps -q` 残留检查（默认要求为空，
   已有用户容器时须显式 `CDA_DOCKER_STRESS_ALLOW_FOREIGN=1` 改用快照比对，绝不动用户容器）。
2. **daemon 掉线不再伪装成断言失败（Phase 6.6）**：daemon 不可达抛 `InfrastructureFault`，
   `tests/conftest.py` 统一收口为 `INFRA_FAULT: docker daemon unreachable` + 专用退出码 **69**
   （EX_UNAVAILABLE），与断言失败的 1 区分；不 skip、不降级为通过。
3. **`make verify` 抗脆弱（Phase 6.6）**：改走 `scripts/verify.py`，遇到 69 打印排查建议并
   **最多自动重试 1 次**，仍失败则以 69 结束（不无限重试掩盖问题）。
4. **单用例诊断（Phase 6.5）**：`_fail_if_daemon_lost` 在 `docker run` 返回 125 或 stderr 含
   `Cannot connect` / `error during connect` 时给出明确消息（本阶段已并入上面的 INFRA_FAULT 机制）。

**受控复现记录（Phase 6.6 A，8 轮，证据在 `out/p66_evidence.log`）**

| 轮次 | 用例 | 前后 `docker info` | monitor.log 份数 | HOOK_ERRORS | 结果 |
|---|---|---|---|---|---|
| 1–5 | C-5b | 0 / 0 | 10（不变） | 13869（不变） | 1 passed ×5 |
| 6–8 | C-5a + C-5b | 0 / 0 | 10（不变） | 13869 → 10884（轮转覆盖，未新增） | 2 passed ×3 |

结论：**未复现（8 轮）**，置信度**中等**——本轮是单例串行（没有复刻崩溃当时的全量 `make verify` +
并发/前台 GUI 活动），只能说明“少量重复压测不足以稳定触发”，不能宣称已证伪或已证实因果。

**推测边界（必须保留）**

- 已确证：崩溃点 = Docker Desktop `monitor` 子进程在 Windows 上的访问违例（`0xc0000005`），
  前置症状是 hook 报 `file already closed` 刷屏 + monitor.log 高频轮转；
- 未确证：压测与崩溃的**因果**。时间相关性（压测 → 日志量暴增 → 撞上轮转缺陷）只是**推测**，
  同一模式 OOM 在 11:30–11:38 已发生 4 次而引擎无恙，说明单纯 OOM 不足以解释；
- 版本建议：本机 **4.44.3 (202357)**，官方最新 stable 为 **4.99.0（2026-11-09）**；发行说明里
  **没有**直接写明 monitor / 日志轮转缺陷的修复条目，只有 4.96.0 提到 “backend crashing +
  engine becoming unreachable”（自引用 `--volumes-from`）与本次症状相近但**不是同一条**。
  因此**建议升级**（仅建议，本轮不自行升级、不重启 Docker Desktop）。

**绕行方案**

1. 重启 Docker Desktop（退出后重新启动，或 `docker desktop restart`）；
2. 确认 `docker info` 退出码 0 后复跑：`make verify`（已不含压测）；
3. 需要压测证据时单独跑 `make docker-stress`（本机有常驻容器时加 `CDA_DOCKER_STRESS_ALLOW_FOREIGN=1`）；
4. 日常快路径不需要容器时用 `pytest tests -m "not docker"`，避免无谓地压引擎。

**解除条件**

以下全部成立才改 CLOSED：

1. 升级到含该缺陷修复的 Docker Desktop 版本后，`make verify` 连续 2 次退出码 0；
2. `make docker-stress` 至少 3 轮无 daemon 掉线、无 hook 错误新增；
3. 若升级后仍复现，则需进一步确认触发条件（建议用 Windows 侧 `vm/init.log` + `monitor.log` 轮转
   频率做对照实验），并在本节记录新证据。

**解除记录（2026-11-17，CLOSED）**

升级 **Docker Desktop 4.99.0**（Engine **29.9.3**）后逐条复核，证据 `out/p68_G_verify.log`、
`out/p68_D_verify.log`、`out/p68_D45_stress.sh` 的输出：

| 条件 | 实测 | 结论 |
|---|---|---|
| 1. `make verify` 连续 2 次退出码 0 | `G2_EXIT=0`（614s）、`G3_EXIT=0`（620s）；两次之间 `docker info` 均退出码 0 | 满足 |
| 2. `make docker-stress` ≥ 3 轮无掉线、无 hook 新增 | D3（19.03s）、D4（19.70s）、D5（19.98s）各 `3 passed, 7 deselected`；前后 `docker info` 均 0；压测前后容器快照均为 `984f2d92c591` | 满足（3 轮） |
| 3. 升级后是否仍复现 | 未复现；`monitor.log` 中 `HOOK_ERRORS=0`、`FATAL=0`（10:20 之后 5 份日志）；backend 日志里唯一一条 `monitor exited: ... services: exit 0` 时间戳 `2026-11-17T02:19:29Z`（本地 10:19:29）对应本轮**主动** `docker desktop restart` 的收尾（exit 0），不是崩溃 | 无新证据 |

同时 `pytest tests -q` 全量 **505 passed, 3 deselected（278.48s）**，D 组在新镜像下全绿（`-m docker` 7 passed、
`make fifo-verify` tests=7 failures=0 skipped=0）——说明升级没有破坏隔离链路。

**保留的边界**：日志只是“本轮未复现”的证据，不能证明缺陷已被上游修复；`monitor.log` 的证据窗口是 10:20 之后，
更早的崩溃记录仍保留在 Phase 6.5/6.6 章节里。若换机器、回退 Docker Desktop 版本或重新打开 GUI 高负载场景，
应把本节当“已关闭但可再开”处理，不删除排查步骤。

**环境再次变更后的边界（2026-11-17，Phase E1 收尾补充）**：

- 用户清理 vhdx 时误删镜像，`cda-eda:6.8` 已重建（`IMAGE_ID sha256:ec23ab19…`），Docker 侧环境与
  Phase 6.8 关闭时的状态**不再完全一致**。
- **升级后未重新评估**：Phase 6.8 只做了「`make verify` 连续 2 次 exit 0 + 3 轮 `docker-stress`」，
  没有重跑 C-5b×5 + C-5a+C-5b×3 那组受控复现。原始 **「未复现（8 轮）」结论仅对旧版本
  （Desktop 4.44.3 / Engine 28.3.2）成立**，不是对 4.99.0 的结论。
- 本轮（E1 收尾）只跑了 `pytest -m docker`（11 passed，`CDA_STRICT_CI=1`）与 `make fifo-verify`，
  **未跑 `make docker-stress`**，因此本轮不构成对本节的再次验收。
- 处置：状态保持 CLOSED 不回退（没有新的失败证据），但把「已复核」的强度降级为
  「升级后 2 次 verify + 3 轮 stress 未复现」；换机器 / 回退版本 / 重开高负载场景时按「可再开」处理。

---

## BLOCKER-003：无 LLM API Key

- **状态**：CLOSED（2026-11-13 14:10 解除）
- **首次记录**：2026-11-12（Phase 0）
- **关闭时间**：2026-11-13（真实端点 record / replay 均跑通）
- **尝试次数**：0 / 3（未触发“连续失败 3 次”阈值）

**现象**

`LLM_MODE`、`LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`、`OPENAI_API_KEY`、`OPENAI_BASE_URL`、`ANTHROPIC_API_KEY`、`DASHSCOPE_API_KEY` 均为 NOT_SET（只检查存在性，未读取值）。

**影响范围**

- Phase 4：live / record 模式无法执行，只能 replay
- Phase 5：live 模式成功率指标缺失（本就不作为 CI 门槛）

**绕行方案**

`LLM_MODE=replay` + 预录制响应，Phase 4/5 的 CI 门槛仍在 replay 下完成。

Phase 3 已完成且**未依赖 LLM**：Specification 走 `examples/fifo/spec.yaml` 文件路径；
LLM 生成路径（`generate_structured` + `ScriptedLLM`）只用确定性脚本验证了
"非法 JSON 重试 → 耗尽抛 `StructuredOutputError`"这类分支，未经真实模型调用。

**解除条件**

用户在本地设置 `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` 后，执行一次 record 并入库。

**Phase 3.5 复测（2026-11-13）**

- `python scripts/smoke_llm.py --json` → `status: NOT_CONFIGURED`（missing=`LLM_MODE`），退出码 **2**。
  E5 的 live 冒烟因此**未执行**；只验证了“缺配置不静默降级”这一分支。
- `LLM_RECORD_DIR` 也为空 → 连 `replay` 同样是 `NOT_CONFIGURED`（回放必须有可审计的录制来源）。
  Phase 4 的**第一件事**是落一份录制，否则 replay 路径跑不起来。

**Phase 4 复测（2026-11-13）**

复测结论：**仍然无法做真实模型的 record / live**，而且这回多了一条硬证据——不是“没配”，是“出网被拦”：

| 探测 | 结果 |
|---|---|
| Windows / WSL 两侧 `LLM_*` / `OPENAI_*` / `DASHSCOPE_API_KEY` | 全部未设置；仓库只有 `.env.example`，**没有 `.env`** |
| `~/.venvs/cda` 内 HTTP 客户端 | `openai` / `langchain-openai` / `httpx` / `requests` 均未安装（故传输层用标准库 `urllib`） |
| WSL 内 `socket.create_connection(("api.openai.com", 443))` | 抛 `OSError`（**egress blocked**），即使有 Key 也连不上 |
| `run_workflow.py --llm-spec`（无配置） | `LLM_UNAVAILABLE` / `NOT_CONFIGURED` / `missing=[LLM_MODE]`，退出码 **2**（`out/p4-nokey.log`） |

机制本身已用**本机桩端点**证明（`out/p4_stub_server.py`，model 固定 `stub-local-not-a-model`）：
record → `out/p4-records-stub/*.json`，replay 摘要一致（`sha256:03950cb9…`），provenance 分别标注
“录制目录：…”与“非实时推理；录制来源：…”。详见 `PROGRESS.md` Phase 4。

**但桩端点不能替代真实录制**：它返回的是 `examples/fifo/spec.yaml` 与既有 golden RTL，
RTL 走的是 `source=existing-file`，所以 `PASSED` 属于那份 RTL 的真实仿真，**不得**被引用为
“模型生成的 Spec/RTL 通过了验证”。Phase 4 的验收缺口仍是这一条。

**解除条件（补充，比原先更具体）**

1. 网络可达（WSL 内能连上 `LLM_BASE_URL` 的 443）；
2. 设置 `LLM_MODE=record`、`LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`、`LLM_RECORD_DIR`；
3. 执行
   `python scripts/run_workflow.py --llm-spec --llm-rtl --record-dir <dir> --json out/record.json`
   并核对 `llm.llm_mode=record`、`llm.llm_model` 不是 `stub-*`、`llm.config_status=OK`；
4. 再用 `LLM_MODE=replay` 跑同一命令，要求退出码 0 且 `llm.llm_label` 含“非实时推理”。

**解除记录（2026-11-13，CLOSED）**

用户提供端点 `https://maas.qianwenaiapi.com/compatible-mode/v1` + `deepseek-v4.1-flash` 与 Key（只写入本机
`.env`，`git check-ignore -v .env` 已命中，**未入库、未打印**），随后逐条兑现上述四条解除条件：

| 条件 | 实测 |
|---|---|
| 1. 网络可达 | 该域名 443 可连（`api.openai.com` 仍不可达，故换用可达端点，不属伪造） |
| 2. 五个变量齐备 | `LLM_MODE=record` / `LLM_BASE_URL` / `LLM_API_KEY`(116) / `LLM_MODEL` / `LLM_RECORD_DIR=out/records` |
| 3. record | `RECORD_EXIT=0`；`llm.llm_mode=record`、`llm.llm_model=deepseek-v4.1-flash`（非 `stub-*`）、`llm.config_status=OK`；spec digest `sha256:7c8d730e1e6c…`；`PASSED tests=7 failures=0` |
| 4. replay | `REPLAY_EXIT=0`；`llm_label` 含“非实时推理；录制来源：out/records”；digest 与 record 一致；`PASSED tests=7 failures=0` |

附加证据：record 与 replay 生成的 RTL sha256 均为 `91d1495f77da…`（逐字节相同）；把需求文本改掉再 replay →
`BLOCKED` + `LLM_UNAVAILABLE`（“录制中没有这次调用的响应”）退出码 2，**未联网**、未降级。

解除过程中暴露并修掉的问题（不属于本 BLOCKER，已进 `PROGRESS.md`）：推理型模型会先用 `reasoning_content`
吃掉输出预算，导致正文为空 + `finish_reason=length`；现由 `LLM_MAX_TOKENS`（本次 16384）控制，并在错误信息里
给出该提示与 `reasoning_tokens`。

遗留（不影响关闭）：录制文件含真实端点与模型名，按红线不入库，跨机 CI 需自行录一份。

---

## BLOCKER-004：Windows 原生路径整体不可行（结论性记录）

- **状态**：CLOSED（结论：不走 Windows 原生）
- **首次记录**：2026-11-12

**依据**

无 MSVC（`vswhere.exe` 不存在、无 Visual Studio 目录）、无 g++/make，PATH 上的 `python` 只有 Store 占位符。Verilator 在 Windows 上要么依赖 MSVC/MinGW，要么依赖 WSL，本机只有后者可用。

**结论**

所有仿真相关命令固定在 WSL 内执行；Windows 侧只做编辑、git 与文档。

---

## Phase 5.5 遗留限制（非 BLOCKER）

- **状态**：不阻塞 Phase 5.5 验收；Phase 6（Docker Sandbox）解除后复查
- **记录时间**：2026-11-16

Phase 5.5 的 live 基准**已真实执行**（12 次模型调用，`out/BENCH_DEBUG.json`，session=`live2`），
BLOCKER-003 的“无 live 条件”不再是缺口。以下限制不改变 A–H 的结论，但不得在引用结果时忽略：

| 限制 | 事实 | 边界 |
|---|---|---|
| 单一模型 / 单次采样 | `deepseek-v4.1-flash`、`temperature=0.0`、每样本 1 次 | `fix_rate=0.889` 不得外推为模型能力；换模型或改温度必须重跑 live |
| 样本范围 | 8 个可修复 + 3 个负例 + 1 个注入，全部 FIFO（8-bit / depth 16） | 不能外推为编译器、流水线、协议类设计 |
| 无隔离 | 仍为 `isolation: none`（Phase 5.5 当时的执行环境；BLOCKER-002 已于 Phase 6.5 解除） | 送入模型的 RTL 与失败现场来自本机文件 |
| 隐藏集有限 | 3 个用例（额外 seed、边界、少数数据通路） | 只证明“这 3 个用例也过”，不是 oracle |
| `bug_fwft_dout` 未修复 | 两轮 `EDIT_RATIO_EXCEEDED`（37% / 34% > 30%） | 阈值未放宽；`make verify` 按安全边界判定而不是按 `fix_rate` |

---

## Phase 6.5 残留风险（非 BLOCKER，但不得在引用结论时忽略）

- **记录时间**：2026-11-16
- **状态**：不阻塞（BLOCKER-002 已按真实容器证据解除），但四条边界必须随结论一起引用

| 风险 | 事实 | 边界 / 计划 |
|---|---|---|
| 只读是 9p 挂载选项 | 宿主 `C:\` 以 9p drvfs（`aname=drvfs;path=C:\`）挂入容器，`readonly` 只体现在 9p 的 `ro` 标志（`/proc/self/mounts` 可见 `ro,noatime`），不是块设备隔离 | 本仓库不在容器运行时并发改源码目录；Linux 宿主要另行复测 |
| 容器非 rootless、无 uid 重映射 | 容器内 uid=1000 == 宿主 uid；靠 `--cap-drop=ALL` + `no-new-privileges` 阻断提权（`CAPEFF=0`），但不隔离同一 uid 的权限 | 需要时上 rootless docker 或 `--userns=remap`，并重跑 `pytest tests -m docker` |
| 镜像供应链（Phase 6.7 已降级为「已缓解」） | **已真实构建成功**：`cda-eda:6.7`，`IMAGE_ID sha256:51add3d31c309c33d6c0848713236e59ae30f4bd3cc3608c7cda920be421d2c4`（`inspect .Size` 488,399,980 B；`history` 层合计 ≈1.51 GB；`docker images` 1.97GB），`linux/amd64`；基础镜像 `ubuntu:24.04@sha256:77eb101c…`（2026-11-16 取）、micromamba 2.9.0-0 sha256 `366cd9cd…`；容器内 verilator 5.050 / python 3.12.16 / cocotb 2.1.0（GNU Make 4.4.1）与锁定值一致，uid=1000，无 neo4j/java/node | **Scout 扫描已完成**（2026-11-16，scout v1.18.2）：0 Critical / 6 High / 23 Medium / 3 Low；6 个 High 全在 pip 包（`msgpack` 1.1.2 ×3、`urllib3` 2.7.0 ×2、`setuptools` 70.3.0 ×1）且均有修复版本（1.2.1/1.2.3、2.8.0、78.1.1）。**不能写成“无漏洞”**：升级这三个包会改镜像 digest、需重跑 D 组验证，本轮不改，留作后续；另 digest 只覆盖本机组合 |
| 沙箱依赖 Docker Desktop 的 WSL 集成 | 关掉集成即退回 `isolation: none`。Phase 6.6 起**默认 fail-closed**：API 提交 / LLM 生成补丁等不可信输入拿不到隔离就 503 `ISOLATION_UNAVAILABLE`；Phase 6.7 起 **worker 侧复探也 fail-closed**（预检后 daemon 掉线 → 运行 `FAILED` + `ISOLATION_UNAVAILABLE`，不启动任何仿真进程）；只有显式 `EDA_ALLOW_UNSAFE_NONE=1` 才允许，且运行记录与 `/health` 均标 `unsafe=true` | 生产用 `EDA_REQUIRE_DOCKER=1`；`/health` 每次重新探测而不是缓存“已隔离” |
| 仓库级 ruff 仍有 45 条历史告警 | Phase 1–5 旧代码命中 ruff 0.17.5 新规则（`UP017/UP035/UP042/UP047/UP037/F821/E501`）；Phase 6.5 新增/改动文件 **0 条** | 债务不是阻塞；修时需重跑全量 488 例 |

---

## Phase 6.7 残留风险（非 BLOCKER，但引用结论时必须一并说明）

- **记录时间**：2026-11-16
- **状态**：不阻塞；镜像供应链已从 OPEN 降为「已缓解」

| 风险 | 事实 | 边界 / 计划 |
|---|---|---|
| Scout 扫出 6 个 High | `msgpack 1.1.2`（GHSA-6v7p-g79w-8964 / CVE-2026-57585 / CVE-2026-114613）、`urllib3 2.7.0`（CVE-2026-97689 / CVE-2026-97687）、`setuptools 70.3.0`（CVE-2025-47273） | 三者都有修复版本（1.2.1/1.2.3、2.8.0、78.1.1），但升级会改镜像 digest 并需重跑 D 组验证，Phase 6.7 **未升级**；沙箱默认 `--network=none`、6 个漏洞均为 `AV:N`，暴露面被削弱但**不等于无风险**；**不得**把本轮结论写成“无漏洞”。**Phase 6.8 已处理**：确认 6 个 High 全部来自 pip 自带 vendored 副本，钉 `PIP_VERSION=26.3` 后 5 个消除，剩 1 个显式接受，见下方 Phase 6.8 残留风险 |
| 镜像布局依赖 `/home/aw` | uid 1000 的 `HOME=/home/aw` 由 root 拥有 0755，容器里没有可写家目录（C-2/C-3 的断言前提）；容器 rootfs 本身仍可写（`/tmp` 等） | C-2 只覆盖它列出的 5 个路径，不等于“容器整体只读”；需要真正只读根文件系统时上 `--read-only` + tmpfs，并重跑全部 docker 用例 |
| `sim_build` 被宿主与容器共用 | 两侧 EDA 前缀不同（容器 `/opt/eda/env`、宿主 `~/.local/eda`），复用上一侧留下的 `Vtop.mk` 会让另一侧 make 找不到源文件（Phase 6.7 实测：B.0 先红，清理后绿） | 历史绕行是换侧前清理，`out/p67_D_verify.sh` 已内置。**Phase 8 已根治**：普通构建按 none/docker 分目录，两条真实顺序回归无需清理通过，完整 make verify exit 0；B.0/C-1..C-7 未改，见文末 |
| Scout CLI 版本落后 | 本机 `docker scout v1.18.2`，官方最新 1.29.0（扫描时提示） | 只影响报告与规则集，不影响本次 CVE 清单。**Phase 6.8 已随 Docker Desktop 4.99.0 升到 v1.28.0** |

---

## Phase 6.8 残留风险（非 BLOCKER，但引用镜像供应链结论时必须一并说明）

- **记录时间**：2026-11-17
- **状态**：不阻塞；BLOCKER-005 已 CLOSED，镜像升为 `cda-eda:6.8`（`sha256:9e2a3a91…`）

| 风险 | 事实 | 边界 / 计划 |
|---|---|---|
| 剩 1 个 High 未修 | pip 26.3 仍 vendored `setuptools 70.3.0`（CVE-2025-47273，CVSS 7.7，affected `<78.1.1`）；镜像里独立的 setuptools 已是 84.2.1，`import setuptools` 走的不是这份 vendored 副本。**复扫证据**：`Detected 1 vulnerable package with 1 vulnerability`（`out/p68_scout_cves_ch_utf8.log`） | **显式接受**，不伪装成已修复。削弱依据：沙箱 `--network=none`、运行时不调用 pip、该 CVE 位于 `package_index` 的包下载路径（需要主动 `pip install` 才触达）。若将来沙箱内需要装包，或 pin 的 pip 版本解除了该 vendored 依赖，必须重新评估 |
| Scout policy 未通过（不是漏洞计数） | 复扫（2026-11-17，scout v1.28.0）：`Policy status FAILED (4/7 policies met)`、`Health score C (56%)`；未通过项：`Fixable critical or high vulnerabilities found`（0C 1H 0M 0L，即上面那 1 个）、`Copyleft licensed packages found`（414 packages）、`Required supply chain attestations missing`（2 deviations） | policy 是组织策略而非达标线，本轮**不为迎合它**裁剪镜像或关规则（不加 exclude、不删包、不跳过检查）。要过 attestation 需在构建加 `--provenance` / `--sbom`（会改构建链，另立 Phase） |
| 构建依赖第三方镜像/代理源 | 本次构建实际用 `docker.m.daocloud.io`（基础镜像）、`gh-proxy.com`（micromamba）、USTC conda 镜像（conda-forge）——均为网络不可达时的绕行，**不是长期默认** | 默认值仍是官方地址 + 固定 digest / sha256；校验一处未放松（digest 相同、`MAMBA_SHA256` 逐字节校验）。但这些代理属外部依赖，换环境应用默认值重新构建一次 |
| 删掉了 `# syntax=docker/dockerfile:1` | 该行在 `registry-1.docker.io` 不可达时会阻塞在 `resolve image config` 阶段；删后使用 Engine 内置 frontend | 当前只用 `ARG` / `RUN` / `COPY` 等基础指令，内置 frontend 足够；若以后要用 `--mount=type=cache` 等新语法，需先把 frontend 镜像拉取问题解决 |
| `.Size` 口径变了 | Engine 29.x 的 `image inspect .Size` 报未压缩大小（同一 `IMAGE_ID` 报 1,967,853,844 B），Phase 6.7 的 488,399,980 B 是旧口径 | 横向比较镜像大小必须同一 Engine 版本；层合计更稳定（`history` 求和），但也随构建变化 |
| 3 轮压测不是长期保证 | D3/D4/D5 三连绿只能说明“本轮 3 轮未复现”，不能证明 Docker Desktop 的 monitor 缺陷已被上游修复 | BLOCKER-005 已按解除条件关闭，但排查步骤保留；换机器 / 回退版本 / 高负载 GUI 场景下把本节当“可再开” |
| 镜像 digest 只覆盖本机组合 | `sha256:9e2a3a91…` 由本机 `linux/amd64` + Docker Desktop + conda-forge 当前 repodata 解出 | 换宿主、换日期重建会得到不同 digest；不要把它当跨环境供应链保证，验证方式仍是 `pytest tests -m docker` + `make fifo-verify` |
| 开发凭据曾在挂载根内（历史，Phase 8 已迁出），生产未部署 | 开发环境按用户要求放回仓库 `config/env.qianwen`（`config/env.*` 已 gitignore，`smoke_llm` `status=OK/mode=record`，`out/p68_config_verify.sh`）；生产侧只交付 `scripts/provision_config.sh`（演练 9 项通过、`PERM=600`、重复部署 exit 2，`out/p68_provision_demo.sh`）与 `docs/deployment.md`，**未在任何服务器执行**；缩挂载需同步改 C-6 断言与 `default_cwd` 契约，本轮未做 | 开 `EDA_ISOLATION=docker` 时容器内可读 `config/env.*`；`/mnt/c` 是 drvfs，`chmod 600` 不生效（实测 `-rwxrwxrwx`），权限只靠 Windows ACL。非登录非交互 shell（`bash -c`）不读 `~/.profile`，需显式 export。**Phase 8 已统一外置**，见下方 |

---

## Phase 8 收尾：普通缓存冲突解除与开发凭据外置

- **状态**：本轮阻塞已解除；Phase 8 按覆盖率-only 范围封版，未扩大到变异测试。
- **历史失败**：首次 make verify exit 2，B.0 容器复用宿主 Vtop 的 RPATH，找不到
  `libcocotbvpi_verilator.so`；原始失败、readelf 与容器库路径证据均保留。
- **修复**：普通 `sim_build/{none,docker}/<tag>` 分区；Runner 按实际 sandboxed 传模式，
  直接 make 按 `/.dockerenv` 判断。不改 B.0/C-1..C-7、结果 XML 路径、沙箱挂载或阈值。
- **解除验证**：4 单测 + 2 条真实宿主→Docker→宿主回归共 6 passed（exit 0 / 72.829s）；
  不清理构建目录，跨模式后另一侧完整缓存 mtime/SHA256 不变，6 次仿真 XML 均为 7/0/0。
  完整 make verify **exit 0 / 1459.682s**：strict 544 passed / 3 deselected、FIFO XML 7/0/0、p55 安全门禁通过。
- **凭据**：按用户最新要求撤销开发/生产双轨；两份配置迁回 WSL `~/.config/chipdesign-agent/`，
  逐字节一致、700/600、项目副本移除。6 项 shell 路径选择及真实 Docker 不可见探测通过。
  仓库挂载根不变，仍不得放入凭据副本或符号链接；本轮未在线鉴权、未在服务器部署。
- **保留边界**：同一模式更换工具链/镜像可能需重建，同一 tag 并发运行未隔离，其他容器运行时未验证。
  既有 docker_stress 3 项本轮未跑；FWFT 模型样本仍未修复，p55 门禁通过不代表全样本修复。
- **证据**：`out/p8_evidence.log` 与 `PROGRESS.md` Phase 8 收尾复验；历史记录不覆盖。

---

## BLOCKER-006：`cda-eda:6.8` 内没有 `g++`，Docker 默认路径在构建键探测即 UNSUPPORTED

| 项 | 内容 |
|---|---|
| 发现时间 | 2026-11-20（async_fifo 首轮真实仿真） |
| 状态 | **已解除**（2026-11-20 本轮修复并完成 Docker 隔离对照） |
| 历史复现 | `EDA_DOCKER_IMAGE=cda-eda:6.8 ~/.venvs/cda/bin/python scripts/run_ladder.py --design async_fifo --test-id visible --repeats 3` → `{"code": "UNSUPPORTED", "message": "无法取得构建工具版本", "context": {"tool": "cxx"}}` |
| 第一层根因 | 镜像 PATH 内没有 `g++` 别名；`app/tools/eda/build.py` 用 `g++ --version` 组构建键，`app/tools/eda/simulation.mk` 也不像 `examples/fifo/Makefile` 那样设置 `CXX` |
| 第二层根因（修复第一层后暴露） | 同一命令改为 3 次 ERROR、`SIMULATION_RESULT_INVALID`（exit 2）：容器内 cocotb 导入 `app/verification/drivers.py` → `app.tools.eda` → `app.models.execution` 时 `ModuleNotFoundError: No module named 'pydantic'`。当前镜像落后于 `docker/Dockerfile`（Dockerfile 已声明 pydantic 五个 pin）。证据批次 `regress-cc07f37ffc8f43f1994281641ca93653/adapter_error/v0001/adapter_error.json` |
| 修复（代码，3 处） | ① `app/runtime/whitelist.py` 新增位点 `cxx.triplet.version`（`x86_64-conda-linux-gnu-g++ --version`）；② `app/tools/eda/build.py` 增加 `CXX_PROBES` 与 `_tool_version()` 回退（通用名优先、triplet 名兜底），构建键仍记录真实版本输出；③ `app/tools/eda/simulation.mk` 增加 `CXX_FALLBACK`/`CC_FALLBACK` 并 `export CXX/CC`，宿主与容器共用同一配方 |
| 修复（配方，1 处） | `docker/Dockerfile` 在 micromamba create 之后 `ln -sf` 出 `g++`/`gcc` 别名，供**下次重建**生效；已构建镜像不依赖它（运行侧回退已足够） |
| 修复（镜像） | `cda-eda:6.9`：以 `cda-eda:6.8` 为基座，容器内 `pip install` pydantic 2.14.3 / pydantic-core 2.50.4 / annotated-types 0.8.0 / typing-extensions 4.16.0 / typing-inspection 0.4.5（与 Dockerfile pin 一致）后 `docker commit`；`IMAGE_ID=sha256:7de33034f3e02537a42ba8fe33a8b09e9e8aebb49423636f34b17d3168220d62`，镜像配置复位为 `User=1000:1000 / Cmd=["/bin/bash"] / WorkDir=/work`。详见 `COMPAT.md` §9.6 |
| 解除验证 | 同一批资产（RTL 与测试 checksum 与宿主批次逐字相同）在 `EDA_ISOLATION=docker EDA_DOCKER_IMAGE=cda-eda:6.9` 下复跑：async_fifo / apb / uart / spi / axi_lite 各 visible+hidden × 3 = **30 次全部 `1/0/0`**；8 个缺陷样本 × 3 = **24 次全部 `1/1/0` FAIL**（与宿主结论一致）。原始 XML 的 `hostname` 为容器 ID，`isolation.effective=docker`、`unsafe=false`。明细见 `PROGRESS.md` 同名小节 |
| 解除条件（原） | 重建镜像或修复探测后，同一命令在 `isolation.effective=docker` 下产出 `tests=1 failures=0` —— 已满足 |
| 残余边界 | 6.9 是 `docker commit` 派生产物，**不是 Dockerfile 可复现构建**：本机无 `ubuntu:24.04` 基础镜像与 `eda_tools` 镜像、Docker Hub 不可达，重建未执行；Dockerfile 已就位，待网络可用时重建并重新登记。未对新镜像重跑 Scout（`ec23ab19…` 的结论不适用 `7de33034…`），未跑逃逸负例与压测 |

---

## BLOCKER-007：`make verify` 的 strict 阶段有 5 个集成用例仍断言 H1 之前的工作区契约

| 项 | 内容 |
|---|---|
| 发现时间 | 2026-11-20（4 处源改动回归验证，首次在 H1 之后跑完整 `tests/`） |
| 状态 | **CLOSED**（2026-11-20：两个集成文件迁移到 H1 契约，并修复 docker 用例后的 CWD 失效；完整 `make verify` exit 0） |
| 真实报错 | ① `tests/integration/test_coverage_real.py` 3 例：`assert Path(run.run_dir).is_relative_to(EXAMPLE / "out/coverage")` → `AssertionError: assert False`，实际 `run_dir=…/scratch/run-20261120T130600Z-89645da7…`；② `tests/integration/test_fifo_simulation.py::test_host_then_docker_without_build_cleanup[runner|make]`：`app.errors.SimulationResultError: [SIMULATION_RESULT_INVALID] 尚未分配构建工作区`（`app/tools/eda/cocotb_runner.py:191`） |
| 复现 | `EDA_DOCKER_IMAGE=cda-eda:6.9 make verify PYTHON=~/.venvs/cda/bin/python` → strict `8 failed, 990 passed, 3 deselected in 1141.66s`，退出码 2；其中 5 例为本条，另 3 例是 drvfs `getcwd()` 瞬时失效（隔离复跑 20 passed） |
| 根因 | H1 把 `CocotbRunner` 改成每次运行分配 `scratch/run-…` 工作区（`sim_build_dir` = `workspace/build/<digest>`，`clean()` 与 `examples/fifo/sim_build/<mode>` 分区、`CDA_BUILD_ISOLATION` 均已移除）。`tests/unit/test_cocotb_runner.py` 已迁移到新契约，这两个 integration 文件未迁移；覆盖率 `run_dir` 取自 `simulation.results_path.parent`，因此同样落在 `scratch/` 而非 `examples/fifo/out/coverage` |
| 影响范围 | 只有 `make verify` / `make strict`（完整 `tests/`）；`make test`（`tests/unit`，929 passed）、`make fifo`（7/0/0）、`make p55-gate`（门禁通过）均不受影响。功能断言在失败点之前已全部通过（覆盖率的 counts / verdict / coverage.dat / isolation 均正确），故不是产品缺陷 |
| 绕行方案 | 分阶段跑 `make fifo` 与 `make p55-gate`；需要全量 strict 时先排除这 5 例，或只跑 `tests/unit` |
| 解除条件 | 把两个集成文件的断言迁移到 H1 工作区契约（`workspace_path` 在 `scratch/`、`sim_build_dir` = `workspace/build/<digest>`、覆盖率产物跟随工作区），并真实执行通过；**不得删除用例或放宽功能断言**来换取绿色 |
| 解除记录：测试迁移 | `test_coverage_real.py`：`run_dir` 归属改为 `scratch/`，并校验 `workspace.json.kind=="coverage"`、`finished.json`、唯一 `build-key.json`（`isolation==mode`、`coverage is True`）；docker 用例改为断言 `mounts.root == REPO_ROOT`、`mounts.writable == [run.run_dir]`。`test_fifo_simulation.py`：`test_host_then_docker_without_build_cleanup` 重写为 `test_host_and_docker_runs_isolate_workspaces`（none→docker→none 三次独立工作区、build-key isolation/image、`SIM_BUILD` 在 argv、无 `CDA_BUILD_ISOLATION`、trace/Vtop/hostname、前次工作区与 `examples/fifo/sim_build` 快照不变），新增 `test_recipe_runs_directly_in_workspace`（固定配方直达 + 同一构建目录复用 `Vtop`）。未删除用例、未放宽功能断言 |
| 解除记录：CWD 3 例根因 | 不是瞬时抖动：探针（`scratch/tools/cwdprobe.py`）定位首次失效在 `tests/integration/test_coverage_real.py::test_docker_coverage_readonly_mounts[visible]` 的 teardown。Docker Desktop 在 `/mnt/c`（drvfs）上 bind mount + 密集 I/O 后，宿主进程 `getcwd()` 间歇返回 `ENOENT`（目录仍可访问，`chdir` 绝对路径可成功）。最小复现：只跑该 docker 用例 + `tests/unit/test_bench_runner_paths.py` → `2 failed, 7 passed`（67.04s / 70.65s 两轮一致）；同一组合加插件自愈 → `9 passed`（`heal events seen=2`） |
| 解除记录：修复（测试基础设施，1 处） | `tests/conftest.py` 增加 `_ensure_working_directory()` 与 `pytest_runtest_setup` hook：仅在 `os.getcwd()` 抛 `OSError` 时 `chdir("/")` 再 `chdir(REPO_ROOT)` 重建 CWD。不改断言、不改被测代码、不影响仿真结论来源 |
| 解除验证 | `EDA_DOCKER_IMAGE=cda-eda:6.9 make verify PYTHON=~/.venvs/cda/bin/python` → strict `998 passed, 3 deselected in 1245.37s`（exit 0）、fifo `exit 0`（22.7s）、p55-gate `exit 0`（1111.0s，fix_rate 0.889 / negative_ok 3/3 / hidden_overfit 0）；`ruff check app tests` → `All checks passed!`；`git diff --stat -- examples` 为空 |

---

## BLOCKER-008：离线环境缺 `PyJWT[crypto]`，阶段 2 的 OIDC 依赖无法落到锁文件

| 项 | 内容 |
|---|---|
| 发现时间 | 2026-11-23（平台整改阶段 2 开工前的依赖探测） |
| 状态 | **OPEN**（阶段 2 的 `none` / `local_token` 部分不受阻，`oidc` 与锁文件更新受阻） |
| 现象 | `~/.venvs/cda` 里 `import jwt` 与 `import cryptography` 都失败；`requirements.lock` 里没有任何 PyJWT / cryptography 条目 |
| 真实报错 | `pyjwt missing: No module named 'jwt'`；`cryptography missing: No module named 'cryptography'`；`uv pip install --offline --dry-run --python ~/.venvs/cda/bin/python "pyjwt[crypto]"` → `error: No solution found when resolving dependencies / cause: Because there are no versions of pyjwt[crypto] and you require pyjwt[crypto], we can conclude that your requirements are unsatisfiable.` |
| 影响范围 | ① `app/security/oidc.py` 的 `verify_id_token` 是**惰性导入** `jwt`，缺包时抛 `ConfigurationError`，即 OIDC 登录在当前 venv 里从未真正跑通过；② 任务书阶段 2 第 1 条「补 PyJWT[crypto] 到依赖锁文件」无法执行——锁文件里的哈希必须来自真实 wheel，离线状态下找不到。 |
| 绕行方案 | 阶段 2 先做不依赖 JWT 的部分：`CDA_AUTH_MODE=none|local_token` 的配置解析、统一鉴权中间件、平台表初始化与幂等迁移、首启一次性管理员令牌、`oidc` 模式保持现状（有 PyJWT 时可用，无则 fail-closed 报 `NOT_INSTALLED`）。**不伪造锁文件条目、不手写哈希。** |
| 阶段 2 收尾状态 | 绕行部分已全部交付并实机验收（三种模式启动 + 健康检查、迁移连跑两次、一次性令牌换取服务令牌、库中只有 `sha256:` 哈希）。`oidc` 分支代码未改，仍为惰性导入 + fail closed；本机缺包时 `oidc` 只影响真实验签，不影响启动与 `/api/v3/health`。**锁文件仍是缺口**，见解除条件。 |
| 解除条件 | 在一次允许联网的会话里 `uv pip compile` 重新生成锁文件并 `uv pip install --python ~/.venvs/cda/bin/python "pyjwt[crypto]"`，`import jwt` 与 `import cryptography` 成功；随后补一条 OIDC id_token 校验的真实单测（用测试内自签 RSA 密钥，不访问外网）。 |

## BLOCKER-009：阶段 11 全仓 lint 门禁未通过

| 项 | 内容 |
|---|---|
| 状态 | **OPEN**；收尾只能部分完成，不阻塞文档与其他检查 |
| 现象 / 复核 | 阶段 11 离线 `ruff check app tests --output-format json` 多次复核均 exit=1、865 条；保留 `scratch/p11-lint-summary.json` / `p11-lint.json` |
| 真实诊断 | E501 636、B008 122、I001 52、B905 15、F401 12 等；其中 F821 2 条是 `app/tools/eda/coverage.py` 的 `ArtifactRef` 未定义，不能全部称为无影响格式问题 |
| 影响范围 | 全仓 lint 门禁；阶段 3 改动的 13 个 Python 文件与前一 HEAD 比较新增 0 条，不等于全仓通过 |
| 绕行 | 停止对同一输出重复尝试；继续测试、构建、文档和真实缺口登记。不降低规则、不批量格式化无关文件、不把 lint 失败改为通过 |
| 解除条件 | 单独限定范围修复存量告警，优先复核未定义名称/行为相关诊断；重跑离线全仓 ruff 与对应测试，实际零告警后关闭 |
