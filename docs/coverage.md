# Phase 8：真实 Verilator 覆盖率

覆盖率只衡量测试质量，不参与修复成功判据。修复成功仍需真实 `results.xml` 和隐藏测试通过。
本轮不改 RTL、样本、提示词、30% 补丁阈值、补丁契约、B.0/C-1..C-7、可见/隐藏测试台或 Reference Model，不调用在线 LLM。
仅新增/加强工程回归测试；现按覆盖率-only 范围封版，不包含旧计划的变异测试。

## 参数与已验证工具口径

Verilator **5.050 2026-07-01 rev conda-forge build**；完整 help、失败及成功命令在 `out/p8_evidence.log`。

| 真实 help 参数 | 本轮用法 |
|---|---|
| `--coverage` | 启用所有覆盖率，本轮不用，以免混入其他类型 |
| `--coverage-line` / `--coverage-toggle` | 单独覆盖率构建同时启用 |
| `--coverage-user` | SVL 用户覆盖，本轮不启用 |
| `--coverage-max-width <width>` | help 定义为 Maximum array depth for coverage；不覆盖工具默认值 |
| `--coverage-underscore` | 对 `_signals` 启用覆盖，本轮保持默认关闭 |
| `+verilator+coverage+file+<filename>` | cocotb 原生 Verilator harness 在结束时写 dat，无需改测试台 |
| `verilator_coverage --filter-type line` / `--filter-type toggle` | 从同一 dat 分两次导出，不按文件或未命中行排除 |
| `--write-info` / `--report summary` / `--annotate-all --annotate-points` | LCOV、工具摘要、可读注解 |
| `--annotate-min 1` | 统一命中口径为次数 ≥1；不是质量下限 |

旧计划 `--coverage-exclude-files <白名单文件>` 在真实 help 中不存在，已删除。
没有新增 `coverage_off/on`、文件白名单排除或过滤未命中点。
工具 help 把 filter 称为 regex，但本机 `--filter-type 'line|branch'` 实测只输出 TN、无 SF；
因此实现仅用实测有效的单类型名称。该空报告不得当作 0% 或 100%。

**BRH 陷阱**：初次默认导出 toggle LCOV 为 `BRF:330 / BRH:71`，而所有 330 条 BRDA 均大于零。
显式 `--annotate-min 1` 重新导出为 `BRH:330`，与工具摘要一致。保留旧报告，不改计数、不强行对齐。
解析器拒绝混用这两种命中口径。

## 命令与目录隔离

以下命令在仓库根的 WSL 环境执行；应用 Python 与 EDA/cocotb Python 是不同环境。

```bash
export PATH="$HOME/.local/eda/bin:$PATH"
export CHIPDESIGN_ENV_FILE=''  # 不读取模型凭据
make -C examples/fifo coverage
make -C examples/fifo coverage-verify PYTHON="$HOME/.venvs/cda/bin/python"

# 宿主 none：仅用于可信本地测试开发，不是安全沙箱
~/.venvs/cda/bin/python scripts/run_coverage.py --expected-tests 7 --isolation none

# Docker：必须预先存在镜像与可用 daemon，失败不静默降级
export EDA_DOCKER_IMAGE=cda-eda:6.8
~/.venvs/cda/bin/python scripts/run_coverage.py --expected-tests 7 --isolation docker
~/.venvs/cda/bin/python scripts/run_coverage.py --expected-tests 3 --isolation docker \
  --testbench verification_hidden/fifo_hidden_test.py
```

- `RTL`、`TEST_MODULE`、`VERIF_DIR`、`FIFO_SEED` 仍可传给 Makefile；`COCOTB_TOPLEVEL` 可由命令行覆盖。
- 直接 make 生成 `examples/fifo/out/coverage/<RESULTS_TAG>/run-XXXXXX/`；适配器使用 `out/coverage/coverage-<uuid>/`。
- 每次新建目录，`build/`、`results.xml`、`coverage.dat`、`coverage.info`、`toggle.info`、`summary.txt`、
  `tool-version.txt`、`simulation.log`、`simulation.exit`、`annotated-line/`、`annotated-toggle/` 均留在其中。
- `COVERAGE_RUN_DIR` 若显式指定必须是尚不存在的目录，已存在即失败；不会覆盖历史结果。
- CLI 另存 `report.json`；适配器将原始报告、日志、XML 和注解归档为带 version/checksum 的 Artifact。
- 普通缓存现为 `sim_build/{none,docker}/<RESULTS_TAG>/`，默认 sim/verify 编译参数不变。
  Runner 按执行器实际 sandboxed 状态传 `CDA_BUILD_ISOLATION`，直接 make 按 Docker `/.dockerenv` 标记选择；
  `EDA_ISOLATION` 只是请求值，不用于判断 make 实际运行位置。旧缓存保留，顺序切换无需清理构建目录。
  XML 仍在 `out/<RESULTS_TAG>/results.xml`；同一 tag 并发运行未隔离，同一模式换工具链/镜像仍可能需要重建。
  coverage 不作为 verify 的依赖；pytest 阶段执行覆盖率适配器回归，不对设计施加覆盖率门槛。
- Docker 复用 `sandbox_mount_plan`：仓库根只读，仅示例 `sim_build/out` 可写；未改变 `/health` 或 C-1..C-7。
- 不可信 RTL/测试应使用 Docker。仓库内凭据即使被 Git 忽略，仍可能被仓库 bind mount 读取；只读不等于不可读。

## 解析接口与错误码

`app.tools.eda.coverage.parse_coverage(line_info, toggle_info, summary) -> CoverageReport`

- `line`：只统计 `--filter-type line` 导出的 DA 源代码行，次数大于零为命中。
- `toggle`：只统计 `--filter-type toggle` 导出的 BRDA；每个 `line:block:branch` 是一个方向点。
  同一信号 bit 的 `0→1` 与 `1→0` 分别计数，包含端口、内部寄存器及被工具插桩的内存 bit。
  toggle.info 的 DA 只是源代码行，**不能当作翻转点总数**。
- `per_file`：按完整 SF 路径分组，保留行/点计数、未命中行和未命中点 ID；点到信号名见注解。
- `tool_summary`：保留工具所有类型的计数。FIFO 本轮另有 `branch 6/6`；未启用的类型分母为零，结构化百分比为 `null`。
- line 摘要统计的是点，LCOV 统计的是源代码行；多个点折叠到同一行时两者不必相等。
- LCOV 严格检查重复 SF/DA/BRDA、结束标记、非负计数、BRF/BRH、可选 LF/LH；翻转总计与摘要交叉校验。
  不接受混合类型 LCOV 或未知标签；缺失数据不能默认为 0%。

| 错误码 | 含义 |
|---|---|
| `COVERAGE_REPORT_MISSING` | 指定报告缺失 |
| `COVERAGE_REPORT_EMPTY` | 空文件或没有可统计类别 |
| `COVERAGE_REPORT_FORMAT` | 非 UTF-8、畸形/截断/不支持的格式 |
| `COVERAGE_REPORT_MISMATCH` | 明细、汇总或百分比相互矛盾 |
| `COVERAGE_EXECUTION_FAILED` | 构建无 dat 或报告导出失败 |
| `COVERAGE_TIMEOUT` | 执行超时 |
| `NOT_INSTALLED` / `ISOLATION_UNAVAILABLE` | 缺工具 / 无法满足 Docker 隔离 |
| `SIMULATION_RESULT_INVALID` / `CONFIGURATION_ERROR` / `COMMAND_NOT_ALLOWED` | 复用既有 XML、配置及白名单错误 |

## FIFO 实测与局限

固定参数 DATA_WIDTH=8、DEPTH=16，FIFO_SEED=20261112；四组原始证据在 `out/p8_matrix.json`，命令及输出在总日志。

| 隔离 | 测试 | XML tests/failures/skipped | 行 hit/total | 翻转 hit/total | dat 字节 |
|---|---|---|---|---|---|
| none | 可见 | 7/0/0 | 4/4（100%） | 330/330（100%） | 48651 |
| docker | 可见 | 7/0/0 | 4/4（100%） | 330/330（100%） | 48651 |
| none | 隐藏 | 3/0/0 | 4/4（100%） | 330/330（100%） | 48951 |
| docker | 隐藏 | 3/0/0 | 4/4（100%） | 330/330（100%） | 48951 |

宿主/Docker 不只是百分比相同，行及翻转点命中次数也相同。隐藏测试额外命中行 `[]`、额外翻转点 `[]`。
本轮 line 报告行号为 **47、68、69、70**，未命中行/翻转点均为 `[]`；没有需分类的未命中点。
未出现在 line LCOV 的其他代码行是此报告口径下未单独列出的行，**不能据此判为不可达或未测**。
本轮不做不可达性证明，也不改测试。100% 行/翻转不代表功能正确，更不意味着隐藏测试冗余；
它们不区分数据值组合、顺序、时序协议和复杂状态交叉。

初始化/复位期间的计数未清零；本轮未启用 per-instance、user、expression、FSM 覆盖。
仅验证 5.050、默认 FIFO 参数、Linux amd64 WSL/Docker；其他 Verilator 版本、其他设计、跨架构、rootless 未验证。
首次构建有 Vtop.mk 缺失（已修复 COMPILE_ARGS 优先级），后续有文件时间偏差 Clock skew 警告，均保留原输出。

## bench 与显式测试质量下限

`bench_debug.py --with-coverage` 默认关闭。打开时，在既有工作流和隐藏验证之后追加 `coverage`，
包括独立可见/隐藏覆盖率运行；失败只写该子字段，不写判据消费的 notes，不改 summary、tokens、wall_seconds、录制指纹。
环境故障样本标记 `NOT_RUN`。覆盖率执行耗时单独在其 execution 字段，不能理解为原 bench wall_seconds 已包含覆盖率。

本轮对 `bug_full_off_by_one` 实跑 replay 开关对照：关闭/开启均 exit 0（31.201s / 92.417s），
summary 除实测耗时外一致，原判据/补丁/usage/checksum/notes 字段一致，12 份录制文件未变。
开启后的可见和隐藏覆盖率在 Docker 真跑，分别取得 XML 7/0/0、3/0/0；不调用在线模型。
其他样本的 with-coverage 开启路径未逐一验证。

`check_quality(report, CoverageThresholds(line_min=..., toggle_min=...))` 只做质量检查；
`CoverageRunner.assess(...)` 接受设计/测试、真实执行后返回 `(run, quality)`。
至少显式给一个百分比下限；无默认门槛，省略另一项则对应 pass 字段为 null。
CLI 可传 `--line-min` / `--toggle-min`；不指定就不做质量判定。本轮 FIFO 数字仅供后续设计参考。

## 测试与复现

- `tests/fixtures/coverage/verilator-5.050/{visible,hidden}` 原样保存真实 LCOV/dat/摘要/XML，provenance 含命令、退出码和 SHA256。
- `tests/unit/test_coverage.py` 测真实 fixture、文件分组、畸形/缺失/空报告、统计矛盾、显式门槛、bench 契约。
- `tests/integration/test_coverage_real.py` 真宿主构建与两个 `@pytest.mark.docker` 测试，不使用 mock Verilator。
- `pytest tests -q -m 'not docker and not docker_stress'`；`make verify`；
  `pytest tests/integration/test_coverage_real.py -q -s -m docker` 分项记录真实退出码与耗时，最终结果见 Git 历史中的 `PROGRESS.md` Phase 8。
- ruff 首轮检查七个覆盖率产品/测试 Python 文件；收尾另查四个构建隔离相关文件，均通过。
  未修改全仓库历史告警或过滤规则。

首轮实测结果（历史保留；完整命令、退出码、输出与耗时见 `out/p8_evidence.log`）：

| 验证 | 结果 | exit | 实测耗时 |
|---|---|---|---|
| 新增单测 | 30 passed | 0 | 6.429s |
| 非 Docker pytest | 529 passed，12 deselected | 0 | 290.570s |
| Docker 覆盖率专项 | 2 passed，1 deselected，真正执行而非 skip | 0 | 64.077s |
| make verify | strict 1 failed，537 passed，3 deselected | **2** | 372.125s |
| coverage-verify | XML 7/0/0，quality=null | 0 | 30.864s |
| ruff | All checks passed | 0 | 0.510s |

`make verify` 的失败是既有普通构建缓存跨环境复用：B.0 容器运行了带宿主
`/home/aw/.local/eda/...` RPATH 的 Vtop，容器库实际位于 `/opt/eda/env/...`，动态库加载失败。
两路径分别经真实 `readelf -d` 与容器 `cocotb-config --lib-name-path vpi verilator` 确认。
覆盖率独立 build 不受此问题影响；首次交付时未改默认构建行为，未宣称封版。
当时独立宿主 FIFO verify（exit 0 / 5.504s）与 12 样本 replay 门禁（exit 0 / 384.782s）通过，
不替代该次失败的总门禁。随后经用户授权修复普通缓存分区，B.0/C-1..C-7 原样保留。

### 收尾复验与封版

- 新增 4 个路径契约单测及 2 个真实 Docker 回归（Runner / 直接 make）。
  每条真实回归均宿主→Docker→宿主，不清理构建目录，共 6 次仿真 XML 均为 7/0/0；
  跨模式后另一侧全部构建文件的 mtime 与 SHA256 不变。
- 覆盖率“不污染普通构建”的检查扩大至整个 sim_build，没有放宽断言。
- 两份凭据已迁回 WSL `~/.config/chipdesign-agent/`，权限 700/600，项目副本移除；
  六项 shell 路径选择及真实 Docker 不可见探测通过，不加载凭据运行门禁。

| 验证 | 真实结果 | exit | 实测耗时 |
|---|---|---|---|
| 新路径单测 + 真实切换回归 | 6 passed，16 deselected（4 单测 + 2 Docker 回归） | 0 | 72.829s |
| 完整 make verify | strict 544 passed，3 deselected；FIFO XML 7/0/0；p55 replay 门禁通过 | **0** | **1459.682s** |
| 其中 strict | pytest 586.54s，无 skip，仅既有 docker_stress 不执行 | 0 | 588.3s |
| 其中 fifo-verify | 宿主 none 分区，tests=7 failures=0 skipped=0 | 0 | 5.8s |
| 其中 p55-gate | 57 个确定性测试 + 12 样本 replay 安全边界达标 | 0 | 865.3s |
| 收尾四文件 ruff | All checks passed | 0 | 0.259s |

复验命令（由 `out/p8_exec.py` 清除模型环境、设置 EDA PATH 与镜像并记录原始输出）：
`env EDA_ISOLATION=docker make verify PYTHON=/home/aw/.venvs/cda/bin/python`。
Phase 8 **已按覆盖率-only 范围封版**；首次失败及全部原始报告保留。
p55 内部 bench 仍有 FWFT 样本未修复（exit 1），既有门禁只判安全边界，30% 阈值未放宽。
本轮未跑 docker_stress；47 个受保护文件 checksum 对照 `changed=[]`。
普通构建自动分区只实测 Docker Desktop + WSL，其他容器运行时未验证。
