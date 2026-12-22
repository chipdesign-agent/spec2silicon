## Phase 11 真实执行：波形采集、四类回归比对、flaky 检出与基线门禁（2026-12-13）

本轮针对 `docs/plan-extended-phases.md` §11.3 的六条验收做**真实执行**取证，并顺带收掉
Phase 10 第 7 条遗留的容器回收（P10-g）。所有数字来自
`runs/regression.db`、`runs/baseline.json`、`artifacts/` 下已归档的 `results.xml` /
`failure_context.json` / `execution.json` / `dump.vcd`，以及 `scripts/regress.py` 的真实退出码；
取证脚本在 `scratch/tools/p11_*.py|sh` 与 `scratch/tools/p10g_*.sh`，
原始输出在 `out/p11_step*.json` 与 `/home/aw/cda-p11-*.log`、`/home/aw/cda-p10g-gates.log`。
设计面统一用 L1 `async_fifo`（DEPTH=16，seed=20261112，visible+hidden 两套测试台），
波形/窗口信号面另用 L0 `fifo` 补充。容器配方 `EDA_ISOLATION=docker` + `cda-eda:6.9`，
`isolation` 投影为 `effective: docker`、`--network=none`、`cpus=1/memory=2048m/pids=256`、
挂载 `read_only: true`。

### 1. §11.3-3 / §11.3-5 / §11.2-4：四类比对与基线门禁（五个真实批次）

| 步骤 | 批次 | RTL（sha256 前缀） | 行数 | 结果 | 与前一状态的比对 |
|---|---|---|---|---|---|
| A 建基线 | `run-20261213T105349Z-b968b5adc68c46a3b1d3ef0c668b7648` | golden `f092bd0d…` | 6（2 用例×3 重复） | 全 PASS | `--update-baseline` 成功 → 基线 **v1**（ts 10:56:23），首次生成 `runs/baseline.json` |
| B 注入缺陷 | `run-20261213T105712Z-9fc428d311654f8b913be19fde0bb1b0` | `bugs/full_compare.sv` `ccb29bce…` | 6 | 全 FAIL | `new_failures=[visible,hidden]`，`blocked=True`，exit=1 |
| C 缺陷复跑 | `run-20261213T110214Z-8e54e7bc4b144089871b3c1bf0f7c33d` | 同上 | 6 | 全 FAIL | `still_failing=[visible,hidden]`，`blocked=True` |
| D 修复复跑 | `run-20261213T110450Z-8d5fbf51a9cb4c5282b86a9e0cd17b7e` | 恢复 golden `f092bd0d…` | 6 | 全 PASS | `fixed=[visible,hidden]`，`--update-baseline` 成功 → 基线 **v2**（ts 11:07:26） |
| D vs A 只读 | 同上（`--compare-batch` 走只读 `RegressionStore.compare`） | — | — | 未变 | 四类 + `incomparable` + `missing` **全空**，`blocked=False`，两侧 cases 2↔2 |

- 基线历史：`baseline` 表现有 **2 行**（v1=A、v2=D，payload 各 15638 B）；SQLite 为权威、
  `runs/baseline.json` 是原子重建的当前指针，二者逐字段相等（`p11_baselines.py` 输出
  `与最新 DB 记录一致=True`）。
- 基线内 24 条 `ArtifactRef` 逐条 `ArtifactStore.verify`：`artifact_verify_ok=24 failed=0`。
- 基线记录的 checksum 与 Phase 10 的登记逐字对上：`checksum_rtl=sha256:f092bd0d…3443f72f`、
  visible 测试台 `sha256:f718818f461…`、hidden `sha256:08280913416…` → §11.3-5 的
  "基线更新且 `baseline.json` checksum 对应"成立。
- 说明：本会话之前 `runs/baseline.json` **不存在**、`baseline` 表 **0 行**（当时 batch=60 / run=326），
  即 §11.2-4 与 §11.3-5 从未真实达成过；2026-12-09 那条"Phase 11 确认"只是文件存在性审计。
  基线是本轮 A/D 两步真实建立的。

### 2. §11.3-4：真实不稳定被检出，且未污染基线

计划规定用"依赖未初始化 X"制造不稳定。该路线在本锁定配方**不可复现**，先做了三轮真实探针
（`scratch/tools/p11_randprobe*.sh`，Verilator 5.050）：

- 默认种子下 3 个独立进程：`$urandom`=24800459、`$random`=5fa24450、未初始化 reg=`00000000`，
  **三次完全相同**；只有显式 `+verilator+seed+0` 才变化（82912f3c / 17fae3b0）。
- `$random(sd0)` / `$random(4660)` / `$urandom` / `$urandom_range` 三进程仍完全一致。
- 只有 `$system("date +%N > jitter.hex")` + `$readmemh` 回读 wall-clock 纳秒才真实变化：
  7837788 / 10874013 / 14095599。

因此新建样本 `examples/async_fifo/bugs/flaky_jitter.sv`（sha256 `dd46d792c04f…`）：同一份 RTL、
同一 seed、同一测试台，按 wall-clock 纳秒最低位在 **golden 满判定** 与
`bugs/full_compare.sv` 的**缺陷满判定**之间二选一。两个分支都是 Phase 10 已真实测过的行为，
测试台、Reference Model、期望值零改动。

批次 `run-20261213T111728Z-6dfcc6c38f564fe8afcd3554b768de91`（`--repeats 8 --update-baseline`，16 行）：

- hidden：5 PASS / 3 FAIL；visible：4 PASS / 4 FAIL；每个 case 恰好 **2 种签名**
  （hidden `fcddbf86…`/`cc9755d4…`，visible `1d3769ca…`/`41a2717f…`）。
- `RegressionStore.snapshot`：两 case 均 `flaky=True`、`status=FAIL`、
  `distinct_status=['FAIL','PASS']`；`compare` vs 基线 → `flaky=[两个 case]`、`blocked=True`。
- **`--update-baseline` 被拒**：`regress_exit=2`，stderr
  `{"code": "CONFIGURATION_ERROR", "message": "存在失败、不稳定或不可比较项，拒绝更新基线"}`。
- **基线未被污染**：批次跑完后 `baseline` 表仍 2 行（v1/v2），`runs/baseline.json`
  仍指向 `run-20261213T110450Z-8d5fbf51…`（sha256 `f9859fdd…` 与批次前一致）；
  样本文件 sha256 批次前后一致（`dd46d792…`），批次期间无输入漂移。

### 3. §11.3-1：失败现场窗口确实覆盖真实出错周期

以 B 批次（缺陷 `full_compare.sv`）为例，`p11_window_cover.py` 只读解析归档 Artifact：

- visible run `regress-ed5b45c4869448fb9776dbe7df486346`：`failure_context.json` v1、
  `visibility=visible`、`failure_kind=SIMULATION_MISMATCH`、`failure_cycle=21`、
  samples=22、跨度 `[0..21]` 连续、`ends_at_failure=True`；记录信号
  `din,dout,empty,full,rd_en,wr_en`。
- **独立重算**（不读测试代码、只用 golden 语义 DEPTH=16 + 窗口内自身记录的激励）：
  累计被接受写入达到 16 而 `full` 仍为 0 的第一个周期 = **21**，与 recorder 报告的
  `failure_cycle` 相同，且落在窗口跨度内 → 窗口覆盖真实出错周期。
  末样本 `{din:15, dout:0, empty:1, full:0, rd_en:0, wr_en:1}` 即缺陷现场（满标志始终不成立）。
- hidden run `regress-3cb72c1adeb3420da828936141869987`：窗口 `failure_cycle=16`、跨度 `[0..16]`，
  独立重算首个不一致周期同为 16，同样覆盖；hidden 行**没有** `debug_context`/`evidence_status`
  引用（可见性门控生效），但窗口本身照实归档。
- 与 `results.xml` 交叉核对：同一 run 的 `results` 引用（`73e8af47…` / `d8e63ef4…` / `8487addb…`）
  计数 `tests=1 failures=1`，状态 FAIL，与窗口同源；7 条引用（rtl/test/results/execution/
  failure_window/debug_context/evidence_status）逐条 `verify_ok`。
- 全库盘点（`p11_window_inventory.sh`）：带 `failure_window` 的真实 run 分布于
  async_fifo(22+15)、apb(18+6)、uart(20+6)、spi(24+12)、axi_lite(18+6) 条（visible+hidden）。

### 4. §11.3-2：行数与真实执行一致、checksum 与 Artifact 一致

`p11_db_rows.py` 对 A/B/C/D 四个批次核对（全部只读）：

- 每批次 `planned_cases=2 repeats=3 expected_rows=6 actual_rows=6 rows_match=True`；
  `distinct_execution_artifacts=6 one_per_row=True`（每行都指向自己那份真实 `execution.json`）。
- 每行 `checksum_rtl` / `checksum_test` == 该行 artifacts 里 rtl/test 引用的 checksum
  == 仓库源文件的真实 sha256；且 Artifact 内容与源文件逐字节相同。
- 结果 `problems=0`（无"缺 execution 引用/引用校验失败/checksum 不一致"任何一项）。

### 5. §11.3-6：波形可选不阻塞（两个分支都实测）

- 缺失分支（真实回归产物）：B 批次 visible run 的 `debug_context` Artifact
  （sha256 `e0400924…`）里 **`waveform: "unavailable"`**，同时 `failure_window` 带 22 条样本、
  `failure_kind=SIMULATION_MISMATCH` 进入公开视图 → 没有波形时调试仍可用，且未谎称有波形。
- 具备分支（真实采集）：`scratch/tools/p11_wave_evidence.py` 用 `CocotbRunner(waves=True)`
  对 `examples/fifo/bugs/bug_full_off_by_one.sv` 跑真实 Verilator 仿真，
  `results.xml` 计数 `tests=7 failures=4` → `verdict=FAIL`（结论只来自 XML，不看退出码）；
  产出真实 `dump.vcd` **19013 B**，登记为 WAVEFORM Artifact `sha256:3193046b3aa5…`，
  文件头 `$version Generat`；`WaveformRef(format="vcd", top_signals=8 个 spec 端口,
  start/end_time_fs=None)` 构造通过（不解析波形、不从采样周期伪造时间）。
  同一份证据分别构造调试视图：`waveform_available=False → 'unavailable'`、
  `True → 'available'`。

### 6. §11.2 交付物缺口（如实登记，未假装完成）

1. **FST 波形在本镜像不可用**：为 §11.2-1 给 `examples/fifo/Makefile` 补了 `trace` 目标
   （`TRACE_FORMAT=fst` → `--trace-fst --trace-structs`，产物落 `out/trace/<tag>/`，
   与 `WAVES=1` 的 VCD 互不覆盖）。真实执行 `make -C examples/fifo trace` 失败：
   `verilated_fst_c.cpp:18: fatal error: lz4.h: No such file or directory` →
   `WAVEFORM_MISSING: dump.fst`、`trace.exit=2`。镜像探测（`p11_lz4_probe.sh`）确认
   `cda-eda:6.9` 只有 `liblz4-1` 运行时、**无 lz4 开发头/静态库**、conda env 亦无。
   状态按 **NOT_INSTALLED / UNSUPPORTED** 记录，不降级为"已支持"；已生成的
   `examples/fifo/out/trace/*/trace.log` 保留为证据。VCD 路线可用（见上一节）。
2. **`cycle_trace.json` 在回归链路里从未产生**：`regression.db` 全库 `cycle_trace` 引用数为 **0**，
   `evidence_status` 真实值为 `{'failure_window': 'provided', 'cycle_trace': 'absent', …}`。
   CycleTrace v2 契约与 `CycleBench` 驱动存在且被单测覆盖，但生产端目前只在
   `examples/fifo/verification_packages/enhanced_v1/verification_hidden/` 用到，
   正式回归的样例测试台未接入 → 双契约"文件层"成立、"同一批真实执行同时产出两份"未成立。
3. **窗口不含 plan 列出的内部信号**：plan §11.2-1 要求窗口含
   `count, wr_ptr, rd_ptr`。五个设计的真实窗口全是端口级信号
   （async_fifo 6 个、apb 9 个、uart 8 个、spi 10 个、axi_lite 18 个），
   `grep wr_ptr artifacts/` 命中 85 个文件但**没有一个**是窗口 JSON（命中项是 RTL 与 `dump.vcd`）。
   内部信号可见性目前只由 VCD 提供；`build_debug_context` 的 fifo 内部信号白名单
   暂无真实生产者。未修改任何已冻结的测试台去凑这个数字。
4. **L0 `fifo` 可见测试不产出 `failure_context.json`**：`examples/fifo/verification/fifo_test.py`
   未接 `FailureRecorder`（本次真实工作区目录里也没有该文件），故 §11.3-1 的窗口证据取自
   L1–L4 五个设计；fifo 侧只补齐了波形与 WAVEFORM Artifact 证据。

### 7. 门禁

- `python -m pytest tests/unit -q` → **3369 passed in 122.02s**（Phase 10 记录的 3356 +
  本轮新增 `tests/unit/test_sandbox_reclaim.py` 13 例；Makefile/样本改动本身未引入回归，
  日志 `/home/aw/cda-p10g-gates.log`，脚本 `scratch/tools/p10g_gates.sh`）。
- `ruff 0.17.6 check app tests` → **All checks passed!**（`uvx` 当时取 PyPI 超时，
  改用本地 uv 缓存里的同一 0.17.6 可执行文件；`examples/` 单独查出的 8 项为既有历史项，
  与本轮改动无关——本轮只改了 `Makefile` 与一个新增 `.sv`）。
- 本轮改动文件单独查（`app/sandbox/reclaim.py`、`scripts/reclaim_containers.py`、
  `tests/unit/test_sandbox_reclaim.py`、`scratch/tools/serve_unified_isolated.py`）
  第一次报 `I001`（scripts/ 不在既有门禁扫描范围内，故 `ruff check app tests` 仍绿），
  已按 isort 顺序修正后复跑干净。

### 8. P10-g 收口：遗留容器回收（含回收工具自身缺陷修复）

Phase 10 第 7 条留下的"待跑 `scripts/reclaim_containers.py`"本轮真实执行，先取证再动手：

- **改动前 dry-run 暴露两处缺陷**：`owned=2 / foreign=7`，选出的恰恰是
  `cda-v3`、`cda-web`（`cda-app:1.0`，Exited 2 天）——这两个容器带
  `com.docker.compose.project=cda-app` 标签，是 compose 托管的应用栈，
  与 `app/sandbox/reclaim.py` 自己的注释"compose 固定容器永不入选"矛盾（误判来自
  `image:cda-*` 这条兜底规则）；而真正的一次性隔离栈
  `cda-uni-mysql-4a8056c82e51`、`cda-uni-minio-4a8056c82e51`、`cda-diag-mysql`
  跑的是官方 `mysql:8.4` / `bitnamilegacy/minio:latest`、`docker run` 没打标签、
  名字不在前缀表里，三重归属条件全不命中 → 工具对它们**完全失明**。
- **修复**（`app/sandbox/reclaim.py`）：新增 `COMPOSE_LABEL` 常量与
  `ContainerRow.compose_managed` 字段，带 compose 归属标签的容器一律判为非本项目所有
  （优先级高于标签/前缀/镜像三条归属规则）；`OWNED_NAME_PREFIXES` 补 `cda-uni-`、
  `cda-diag-`（`cda-uni-` 不会吞掉 `cda-unified-`，已加用例锁定）；
  `scripts/reclaim_containers.py` 从真实 `docker ps -a` 的 `Labels` 里填这两个字段；
  `scratch/tools/serve_unified_isolated.py` 的两处 `docker run` 补
  `--label cda.managed=1 --label cda.stack=unified-isolated`，让今后的实例走标签路径。
- **新增单测** `tests/unit/test_sandbox_reclaim.py` 13 例：compose 护栏、隔离栈前缀、
  前缀互不吞并、标签/镜像归属、受保护名、running 需 `--include-running` 显式 opting-in、
  `keep` 只保留最新已退出、`keep<0` 抛错、`describe()` 投影、frozen vN 只留最新、
  匿名卷只认 64 位十六进制。**该模块此前没有任何单元测试**，本轮补齐。
- **改动后 dry-run**：`owned=5 / foreign=4`，选出 3 个已退出的一次性实例，
  `cda-v3`/`cda-web` 与 `cda-storage-*` 落入 foreign；运行中的
  `cda-uni-{mysql,minio}-1d68637d0302`（当前验收实例）只列 `keep running`，未受影响。
- **实测体积（删除前取证，不按 `docker system df` 总量外推）**：三个容器的 4 个匿名卷
  246.9MB + 10.13MB + 0B + 218.3MB = **475.3MB**；删除前已悬空的 3 个匿名卷
  238.3MB + 32.99kB + 0B = **238.4MB**。经用户确认后执行 `--apply` 与 `--volumes --apply`。
- **结果**：容器 9 → 6（removed: 3），卷 18 → 11（volumes removed: 7），
  `docker system df` 的 Local Volumes 2.153GB → **1.44GB**（−713MB，与逐项实测相加吻合）。
  具名卷 `cda-storage-mysql-data`、`cda-storage-minio-data`、`llmentor-env_*`、
  `phase12-work` **全部保留**（`ANONYMOUS_VOLUME` 正则只认 64 位十六进制）。
- **更正 Phase 10 第 7 条的两处表述**：① `scripts/reclaim_containers.py` 执行的是
  `docker rm`（不带 `-v`），卷不会随容器一起消失，"rm -v 连带匿名卷"的说法不成立；
  ② 当时"候选是 cda-v3、cda-web"其实是被误判的 compose 栈，真正该收的隔离栈当时并未入选。
- **口径边界**：回收只发生在 Docker VM 内部；`docker_data.vhdx` 非稀疏且不受
  `wsl --manage` 管辖，宿主 C 盘可用空间不会因这 713MB 增加（既有实测结论，不重复宣称）。

### 9. 授权面与改动清单

- **未 commit**。本轮改动面：
  - 样本/构建：`examples/async_fifo/bugs/flaky_jitter.sv`（新增不稳定样本）、
    `examples/fifo/Makefile`（新增 `TRACE_FORMAT=fst` 分支与 `trace` 目标，未改动既有目标行为）、
    `examples/fifo/out/trace/**`（FST 失败证据，gitignore 面内）；
  - 回收工具：`app/sandbox/reclaim.py`（compose 护栏 + `cda-uni-` / `cda-diag-` 前缀）、
    `scripts/reclaim_containers.py`（投影 compose 标签、复用 `MANAGED_LABEL` 常量）、
    `tests/unit/test_sandbox_reclaim.py`（新增 13 例）、
    `scratch/tools/serve_unified_isolated.py`（`docker run` 补受管标签）；
  - 记录与取证：`PROGRESS.md`、`COMPAT.md`、`scratch/`、`out/`、`runs/`、`artifacts/`。
- RTL golden、参考模型、hidden 测试、期望值、mutant **零改动**；没有为了通过门禁而改测试。
