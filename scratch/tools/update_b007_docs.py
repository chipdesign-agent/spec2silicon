"""更新 BLOCKERS.md / PROGRESS.md 的 BLOCKER-007 记录（保持 CRLF）。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path("/mnt/c/Users/aw/IdeaProjects/chipdesign-agent")
NL = "\r\n"

blockers = ROOT / "BLOCKERS.md"
text = blockers.read_bytes().decode("utf-8")

old_status = "| 状态 | **OPEN**（未改测试、未改实现；等授权迁移断言） |"
new_status = (
    "| 状态 | **CLOSED**（2026-11-20：两个集成文件迁移到 H1 契约，并修复 docker 用例后的 CWD 失效；"
    "完整 `make verify` exit 0） |"
)
assert old_status in text, "未找到 OPEN 状态行"
text = text.replace(old_status, new_status)

anchor = (
    "| 解除条件 | 把两个集成文件的断言迁移到 H1 工作区契约（`workspace_path` 在 `scratch/`、"
    "`sim_build_dir` = `workspace/build/<digest>`、覆盖率产物跟随工作区），并真实执行通过；"
    "**不得删除用例或放宽功能断言**来换取绿色 |"
)
assert anchor in text, "未找到解除条件行"

rows = [
    "| 解除记录：测试迁移 | `test_coverage_real.py`：`run_dir` 归属改为 `scratch/`，并校验 "
    "`workspace.json.kind==\"coverage\"`、`finished.json`、唯一 `build-key.json`"
    "（`isolation==mode`、`coverage is True`）；docker 用例改为断言 `mounts.root == REPO_ROOT`、"
    "`mounts.writable == [run.run_dir]`。`test_fifo_simulation.py`：`test_host_then_docker_without_build_cleanup` "
    "重写为 `test_host_and_docker_runs_isolate_workspaces`（none→docker→none 三次独立工作区、build-key "
    "isolation/image、`SIM_BUILD` 在 argv、无 `CDA_BUILD_ISOLATION`、trace/Vtop/hostname、前次工作区与 "
    "`examples/fifo/sim_build` 快照不变），新增 `test_recipe_runs_directly_in_workspace`（固定配方直达 + "
    "同一构建目录复用 `Vtop`）。未删除用例、未放宽功能断言 |",
    "| 解除记录：CWD 3 例根因 | 不是瞬时抖动：探针（`scratch/tools/cwdprobe.py`）定位首次失效在 "
    "`tests/integration/test_coverage_real.py::test_docker_coverage_readonly_mounts[visible]` 的 teardown。"
    "Docker Desktop 在 `/mnt/c`（drvfs）上 bind mount + 密集 I/O 后，宿主进程 `getcwd()` 间歇返回 "
    "`ENOENT`（目录仍可访问，`chdir` 绝对路径可成功）。最小复现：只跑该 docker 用例 + "
    "`tests/unit/test_bench_runner_paths.py` → `2 failed, 7 passed`（67.04s / 70.65s 两轮一致）；"
    "同一组合加插件自愈 → `9 passed`（`heal events seen=2`） |",
    "| 解除记录：修复（测试基础设施，1 处） | `tests/conftest.py` 增加 `_ensure_working_directory()` 与 "
    "`pytest_runtest_setup` hook：仅在 `os.getcwd()` 抛 `OSError` 时 `chdir(\"/\")` 再 `chdir(REPO_ROOT)` "
    "重建 CWD。不改断言、不改被测代码、不影响仿真结论来源 |",
    "| 解除验证 | `EDA_DOCKER_IMAGE=cda-eda:6.9 make verify PYTHON=~/.venvs/cda/bin/python` → strict "
    "`998 passed, 3 deselected in 1245.37s`（exit 0）、fifo `exit 0`（22.7s）、p55-gate `exit 0`"
    "（1111.0s，fix_rate 0.889 / negative_ok 3/3 / hidden_overfit 0）；`ruff check app tests` → "
    "`All checks passed!`；`git diff --stat -- examples` 为空 |",
]
insertion = NL.join(rows) + NL
text = text.replace(anchor + NL, anchor + NL + insertion)
blockers.write_bytes(text.encode("utf-8"))

progress = ROOT / "PROGRESS.md"
existing = progress.read_bytes().decode("utf-8")
if not existing.endswith(NL):
    existing += NL

section = NL.join(
    [
        "## BLOCKER-007 解除：H1 集成断言迁移 + 测试 CWD 自愈（2026-11-20）",
        "",
        "| 项 | 结果 |",
        "|---|---|",
        "| 改动文件 | `tests/integration/test_coverage_real.py`（+19/−1）、"
        "`tests/integration/test_fifo_simulation.py`（+161/−54）、`tests/conftest.py`（+25）；"
        "`app/` 与 `examples/` 零改动 |",
        "| 测试迁移 | 5 个陈旧断言改按 H1 契约：覆盖率 `run_dir` 必须在 `scratch/`（并校验 "
        "`workspace.json.kind`、`finished.json`、唯一 `build-key.json` 的 `isolation`/`coverage`）、"
        "docker 可写挂载只有本次工作区；仿真用例改为 none→docker→none 三次独立工作区 + 工作区快照不变，"
        "并新增“固定配方直达且复用 `Vtop`”用例。未删用例、未放宽功能断言 |",
        "| CWD 3 例根因 | 探针定位首次失效在 `test_coverage_real.py::test_docker_coverage_readonly_mounts"
        "[visible]` 的 teardown；Docker Desktop 在 `/mnt/c`（drvfs）bind mount + 密集 I/O 后，宿主进程 "
        "`getcwd()` 间歇 `ENOENT`（目录可访问、`chdir` 绝对路径成功）。最小复现 2 failed/7 passed"
        "（两轮 67.04s、70.65s 一致），加插件自愈 9 passed（`heal events seen=2`） |",
        "| 修复 | `tests/conftest.py`：`pytest_runtest_setup` 只在 `getcwd()` 失败时 `chdir(\"/\")` 再 "
        "`chdir(REPO_ROOT)`；属测试基础设施自愈，不改断言与被测代码 |",
        "| 定向验证 | conftest 自愈（不带探针插件）跑 docker 覆盖率 2 例 + `test_bench_runner_paths.py` + "
        "`test_workflow_v2_workflow.py` → **22 passed in 263.15s**；迁移后 5 例定向 → **5 passed in "
        "201.66s**；`ruff check tests/conftest.py` 与两个迁移文件 → `All checks passed!` |",
        "| 完整门禁 | `EDA_DOCKER_IMAGE=cda-eda:6.9 make verify PYTHON=~/.venvs/cda/bin/python` → "
        "ruff 全仓通过；strict **998 passed, 3 deselected in 1245.37s（exit 0）**；fifo-verify exit 0"
        "（22.7s）；p55-gate exit 0（1111.0s；fix_rate 0.889、negative_ok 3/3、hidden_overfit 0）；"
        "`verify: 严格测试、FIFO 真实仿真与 Phase 5.5 门禁均通过` |",
        "| 边界 | conftest 自愈只覆盖 pytest 进程内 CWD；`verify.py` 后续阶段用 `cwd=REPO_ROOT` 启动子进程，"
        "建新 CWD 不受影响。诊断脚本（`cwdprobe.py`/`cwdheal.py`/`probe_cwd*.sh`）只放在 `scratch/tools/`，"
        "不参与门禁 |",
        "",
        "",
    ]
)
progress.write_bytes((existing + section).encode("utf-8"))
print("BLOCKERS.md / PROGRESS.md 已更新（CRLF）")
