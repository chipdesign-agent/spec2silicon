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
