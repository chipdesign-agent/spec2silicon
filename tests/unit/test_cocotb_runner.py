"""``CocotbRunner`` 管道测试（用伪造的 make 可执行文件，不产生任何仿真结论）。

目的：验证两条红线在代码层真的生效：
1. 进程退出码 0 但**没有 results.xml** → 必须报错，不得判定 PASS；
2. 有 results.xml 时，结论只能由其中的 tests/failures 计数推导。

注意：这里的 make 是测试夹具（假可执行文件），写出的 results.xml 也只是夹具数据，
**不构成任何真实仿真证据**；真实证据见 ``tests/integration/test_fifo_simulation.py``。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from app.errors import SimulationResultError, WaveformError
from app.models.enums import Verdict
from app.runtime.isolation import IsolationMode, SandboxPlan
from app.runtime.process import PASSTHROUGH_ENV, ProcessExecutor
from app.runtime.whitelist import CommandRegistry
from app.runtime.workspace import scratch_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda import cocotb_runner as cocotb_runner_module
from app.tools.eda.cocotb_runner import CocotbRunner

FAKE_MAKE = """#!__PYTHON__
import json
import sys
from pathlib import Path

args = sys.argv[1:]
if "--version" in args:
    print("fake make 4.4.1")
    sys.exit(0)

workdir = Path(".")
rtl = "rtl/fifo.sv"
waves = False
i = 0
while i < len(args):
    if args[i] == "-C":
        workdir = Path(args[i + 1])
        i += 2
        continue
    if args[i].startswith("RTL="):
        rtl = args[i].split("=", 1)[1]
    if args[i] == "WAVES=1":
        waves = True
    i += 1

mode = "__MODE__"
if mode == "no-results":
    print("fake make: 故意不生成 results.xml")
    sys.exit(0)

# simulation.mk 把 results.xml 与 dump.vcd 都写在 $(CURDIR)，即本次工作区根目录。
if waves and mode != "no-waves":
    # 注意：本字符串会被写成另一个 Python 脚本，所以换行必须写成 \\n
    (workdir / "dump.vcd").write_text(
        "$date\\n$enddefinitions $end\\n#0\\n$dumpvars\\nb0 dout\\n$end\\n",
        encoding="utf-8",
    )

failures = 0 if mode == "pass" else 1
rows = []
for index in range(2):
    body = '<failure message="fake"/>' if index < failures else ""
    rows.append('<testcase name="t%d">%s</testcase>' % (index, body))
xml = (
    '<?xml version="1.0"?><testsuites><testsuite name="all" tests="2" '
    'failures="%d" errors="0" skipped="0">%s</testsuite></testsuites>'
    % (failures, "".join(rows))
)
(workdir / "results.xml").write_text(xml, encoding="utf-8")
if mode == "legacy-window":
    # 测试侧驱动写出的旧格式现场（schema_version 同为 1，但字段不是登记契约）。
    (workdir / "failure_context.json").write_text(json.dumps({
        "schema_version": 1,
        "cycles": [{"cycle": 1, "inputs": {"rst": 0}, "observed": {"dout": 1}}],
    }), encoding="utf-8")
if mode == "contract-window":
    # 登记契约（FailureWindow）的现场：必须能被判读并附上。
    (workdir / "failure_context.json").write_text(json.dumps({
        "schema_version": 1, "visibility": "visible", "source": "test_recorder",
        "failure_kind": "SIMULATION_MISMATCH", "failure_cycle": 1,
        "samples": [{"cycle": 0, "domain": "main", "signals": {"dout": 0}},
                    {"cycle": 1, "domain": "main", "signals": {"dout": 1}}],
    }), encoding="utf-8")
if mode in ("both-evidence", "bad-trace", "bad-window"):
    # 两个记录器同跑：各自写各自的文件（名字不同），互不覆盖。
    window = json.dumps({
        "schema_version": 1, "visibility": "visible", "source": "test_recorder",
        "failure_kind": "SIMULATION_MISMATCH", "failure_cycle": 1,
        "samples": [{"cycle": 0, "domain": "main", "signals": {"dout": 0}},
                    {"cycle": 1, "domain": "main", "signals": {"dout": 1}}],
    })
    trace = json.dumps({
        "schema_version": 2, "source": "cycle_bench", "visibility": "visible",
        "cycles": [{"cycle": 3, "inputs": {"wr_en": 1}, "observed": {"full": 0}},
                   {"cycle": 4, "inputs": {"wr_en": 1}, "observed": {"full": 1}}],
        "failure_cycle": 4,
    })
    if mode == "bad-window":
        window = json.dumps({"schema_version": 1, "cycles": []})
    if mode == "bad-trace":
        trace = json.dumps({"schema_version": 2, "source": "test_recorder", "visibility": "visible",
                            "cycles": [], "failure_cycle": 0})
    (workdir / "failure_context.json").write_text(window, encoding="utf-8")
    (workdir / "cycle_trace.json").write_text(trace, encoding="utf-8")
print("fake make: 写出夹具 results.xml")
sys.exit(0)
"""

_FAKE_VERSIONS = {
    "verilator": "Verilator 5.050 fake (fixture)",
    "cocotb-config": "2.1.0",
    "g++": "g++ (fixture) 13.2.0",
}


def _write_fake_make(bin_dir: Path, mode: str) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = bin_dir / "make"
    script.write_text(
        FAKE_MAKE.replace("__PYTHON__", sys.executable).replace("__MODE__", mode),
        encoding="utf-8",
    )
    script.chmod(0o755)
    # build_key 会采集四个工具的版本；这里用固定输出满足身份计算，不启动真实工具。
    for name, banner in _FAKE_VERSIONS.items():
        tool = bin_dir / name
        tool.write_text(f"#!{sys.executable}\nprint({banner!r})\n", encoding="utf-8")
        tool.chmod(0o755)


def _make_example(
    root: Path,
    *,
    makefile: str = "# 夹具 Makefile\n",
    benches: tuple[str, ...] = ("verification/fifo_test.py",),
) -> Path:
    """构造一个最小的 example 目录（Makefile + RTL + 测试台），全部是夹具。"""
    directory = root / "example"
    directory.mkdir(parents=True)
    (directory / "Makefile").write_text(makefile, encoding="utf-8")
    (directory / "rtl").mkdir()
    (directory / "rtl" / "fifo.sv").write_text("// fixture\n", encoding="utf-8")
    for relative in benches:
        target = directory / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("# fixture\n", encoding="utf-8")
    return directory


@pytest.fixture()
def example_dir(tmp_path: Path) -> Path:
    return _make_example(
        tmp_path,
        benches=("verification/fifo_test.py", "verification_hidden/fifo_hidden_test.py"),
    )


@pytest.fixture(autouse=True)
def _fixture_repository_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """runner 只接受仓库内输入；这里把“仓库根”临时指向 tmp_path，夹具输入才算仓库内。

    只替换这一个边界常量，不改任何校验分支：越出该根的输入仍会被拒绝
    （见 ``test_inputs_outside_repository_root_are_rejected``）。
    """
    monkeypatch.setattr(cocotb_runner_module, "repository_root", lambda: tmp_path.resolve())


class _FixturePlan(SandboxPlan):
    """只验证“工作区级挂载”决策，不真的构造或运行 docker。"""

    def wrap(self, argv, cwd, timeout_s=None):  # type: ignore[override]
        return list(argv)


def _runner(
    tmp_path: Path, example_dir: Path, mode: str, *, sandboxed: bool = False
) -> CocotbRunner:
    bin_dir = tmp_path / f"bin-{mode}"
    _write_fake_make(bin_dir, mode)
    base_env = {key: os.environ[key] for key in PASSTHROUGH_ENV if key in os.environ}
    base_env["PATH"] = f"{bin_dir}{os.pathsep}" + base_env.get("PATH", "")
    executor = ProcessExecutor(CommandRegistry(), base_env=base_env, default_cwd=tmp_path)
    if sandboxed:
        plan = _FixturePlan(
            requested=IsolationMode.DOCKER,
            effective=IsolationMode.DOCKER,
            image="cda-eda:fixture",
            mount_root=scratch_root(),
        )
        executor = executor.with_argv_wrapper(plan.wrap)
    store = ArtifactStore(tmp_path / "artifacts")
    return CocotbRunner(executor, store, example_dir=example_dir, design="fifo")


def test_zero_exit_without_results_xml_is_rejected(tmp_path: Path, example_dir: Path):
    runner = _runner(tmp_path, example_dir, "no-results")

    with pytest.raises(SimulationResultError) as excinfo:
        runner.run(run_id="run-fixture", expected_tests=2)

    assert excinfo.value.code == "SIMULATION_RESULT_INVALID"
    assert "results.xml" in str(excinfo.value)


def test_verdict_comes_from_results_xml_counts(tmp_path: Path, example_dir: Path):
    passing = _runner(tmp_path, example_dir, "pass").run(run_id="run-fixture", expected_tests=2)
    assert passing.summary.counts.tests == 2
    assert passing.summary.counts.failures == 0
    assert passing.summary.verdict is Verdict.PASS
    assert passing.summary.results_xml.kind.value == "RESULTS_XML"
    assert passing.summary.results_xml.checksum.startswith("sha256:")

    failing = _runner(tmp_path, example_dir, "fail").run(run_id="run-fixture", expected_tests=2)
    assert failing.summary.counts.failures == 1
    assert failing.summary.verdict is Verdict.FAIL


def test_expected_tests_mismatch_yields_fail(tmp_path: Path, example_dir: Path):
    # 实际只跑了 2 个用例，但期望 7 个 → 用例缺失必须算 FAIL，不能算 PASS
    run = _runner(tmp_path, example_dir, "pass").run(run_id="run-fixture", expected_tests=7)
    assert run.summary.verdict is Verdict.FAIL


def test_uninterpretable_failure_window_does_not_veto_evidence(
    tmp_path: Path, example_dir: Path
) -> None:
    """失败现场只是辅助诊断产物：判读不了也得按真实 results.xml 出结论。

    否则一次有完整 XML 的失败运行会整体作废（只能记 adapter_error），
    Debug 与变异阶段都拿不到定罪证据。
    """

    run = _runner(tmp_path, example_dir, "legacy-window").run(run_id="run-fixture", expected_tests=2)

    assert run.summary.counts.failures == 1
    assert run.summary.verdict is Verdict.FAIL
    # 不可判读的窗口不作为结论证据附上，但原始文件必须保留可取回。
    assert run.failure_window is None
    assert run.failure_window_error == "FAILURE_WINDOW_INVALID"
    retained = [ref for ref in run.retained_artifacts if ref.filename == "failure_context.json"]
    assert len(retained) == 1
    assert retained[0].checksum.startswith("sha256:")


def test_interpretable_failure_window_is_attached(tmp_path: Path, example_dir: Path) -> None:
    """契约内的窗口照常解析并绑定，降级路径不得反过来吞掉正常证据。"""

    run = _runner(tmp_path, example_dir, "contract-window").run(run_id="run-fixture", expected_tests=2)

    assert run.summary.verdict is Verdict.FAIL
    assert run.failure_window is not None
    assert run.failure_window.filename == "failure_context.json"
    assert run.failure_window_error is None
    assert run.failure_window in run.retained_artifacts


def test_two_recorders_archive_two_independent_artifacts(
    tmp_path: Path, example_dir: Path
) -> None:
    """要求 4/6：同一次运行里两份证据各自入库，名字与引用都不同、互不覆盖。"""

    run = _runner(tmp_path, example_dir, "both-evidence").run(run_id="run-fixture", expected_tests=2)

    assert run.failure_window is not None and run.cycle_trace is not None
    assert run.failure_window.filename == "failure_context.json"
    assert run.cycle_trace.filename == "cycle_trace.json"
    assert run.failure_window.name != run.cycle_trace.name
    assert run.failure_window.checksum != run.cycle_trace.checksum
    assert run.failure_window_error is None and run.cycle_trace_error is None
    # 两份原始文件都进了保留清单，各只有一份（没有被互相覆盖）。
    retained = [ref.filename for ref in run.retained_artifacts
                if ref.filename in ("failure_context.json", "cycle_trace.json")]
    assert sorted(retained) == ["cycle_trace.json", "failure_context.json"]


def test_cycle_trace_parse_failure_does_not_veto_failure_window(
    tmp_path: Path, example_dir: Path
) -> None:
    """要求 7：周期轨迹非法只污染它自己的状态，窗口照常附上，结论仍来自 XML。"""

    run = _runner(tmp_path, example_dir, "bad-trace").run(run_id="run-fixture", expected_tests=2)

    assert run.summary.verdict is Verdict.FAIL
    assert run.failure_window is not None
    assert run.failure_window_error is None
    assert run.cycle_trace is None
    assert run.cycle_trace_error == "CYCLE_TRACE_INVALID"
    assert any(ref.filename == "cycle_trace.json" for ref in run.retained_artifacts), (
        "读不懂也必须保留原始证据"
    )


def test_failure_window_parse_failure_does_not_veto_cycle_trace(
    tmp_path: Path, example_dir: Path
) -> None:
    """要求 7 反向：窗口非法不得连带否掉周期轨迹。"""

    run = _runner(tmp_path, example_dir, "bad-window").run(run_id="run-fixture", expected_tests=2)

    assert run.summary.verdict is Verdict.FAIL
    assert run.failure_window is None
    assert run.failure_window_error == "FAILURE_WINDOW_INVALID"
    assert run.cycle_trace is not None
    assert run.cycle_trace_error is None
    assert any(ref.filename == "failure_context.json" for ref in run.retained_artifacts)


def test_waves_are_collected_and_registered(tmp_path: Path, example_dir: Path):
    runner = _runner(tmp_path, example_dir, "pass")

    run = runner.run(run_id="run-fixture", expected_tests=2, waves=True)

    assert run.waveform_path is not None
    assert run.waveform_path == runner.waveform_path()
    assert run.workspace_path is not None
    assert run.waveform_path == run.workspace_path / "dump.vcd"
    assert run.waveform_path.is_file()
    assert not (example_dir / "dump.vcd").exists(), "波形只落本次工作区，示例目录不再可写"
    assert "WAVES=1" in run.execution.argv
    waveform = run.summary.waveform
    assert waveform is not None and waveform.kind.value == "WAVEFORM"
    assert waveform.checksum.startswith("sha256:")


def test_sandboxed_waves_target_writable_sim_build(tmp_path: Path, example_dir: Path):
    """只读源码挂载下，波形必须写进本次可写工作区，不能依赖示例目录可写。"""
    runner = _runner(tmp_path, example_dir, "pass", sandboxed=True)

    run = runner.run(run_id="run-fixture", expected_tests=2, waves=True)

    workspace = run.workspace_path
    assert workspace is not None and workspace.is_relative_to(scratch_root())
    assert "TRACE_FORMAT=vcd" in run.execution.argv
    assert not (example_dir / "dump.vcd").exists()
    assert run.waveform_path is not None and run.waveform_path.is_file()
    assert run.waveform_path.parent == workspace


def test_waves_missing_dump_file_is_rejected(tmp_path: Path, example_dir: Path):
    """要求波形却没生成文件 → 报错，不得当作“已抓波形”。"""
    runner = _runner(tmp_path, example_dir, "no-waves")

    with pytest.raises(WaveformError) as excinfo:
        runner.run(run_id="run-fixture", expected_tests=2, waves=True)

    assert excinfo.value.code == "WAVEFORM_INVALID"


def test_stale_waveform_is_not_reused(tmp_path: Path, example_dir: Path):
    """示例目录里上一次的 dump.vcd 不得被当成本次结果。"""
    stale = example_dir / "dump.vcd"
    stale.write_text("$date\n#0\nstale\n", encoding="utf-8")
    runner = _runner(tmp_path, example_dir, "no-waves")

    with pytest.raises(WaveformError) as excinfo:
        runner.run(run_id="run-fixture", expected_tests=2, waves=True)

    assert excinfo.value.code == "WAVEFORM_INVALID"
    assert not runner.waveform_path().exists(), "本次工作区没有波形，不能拿旧文件当证据"
    assert stale.exists(), "示例目录属于源码树，runner 只读不删"


@pytest.mark.parametrize("sandboxed", [False, True])
@pytest.mark.parametrize("testbench", [None, "verification_hidden/fifo_hidden_test.py"])
def test_build_paths_follow_effective_isolation(
    tmp_path: Path,
    example_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    sandboxed: bool,
    testbench: str | None,
) -> None:
    """产物路径只由执行器实际生效的隔离模式决定，环境变量不能覆盖。"""
    mode = "docker" if sandboxed else "none"
    monkeypatch.setenv("EDA_ISOLATION", "none" if sandboxed else "docker")
    runner = _runner(tmp_path, example_dir, "pass", sandboxed=sandboxed)
    run = runner.run(run_id="path-contract", expected_tests=2, testbench=testbench)

    workspace = run.workspace_path
    assert workspace is not None
    assert workspace.is_relative_to(scratch_root())
    assert not workspace.is_relative_to(example_dir)
    assert runner.results_path(testbench=testbench) == workspace / "results.xml"
    assert runner.waveform_path(testbench=testbench) == workspace / "dump.vcd"
    build = runner.sim_build_dir(testbench=testbench)
    assert build.parent == workspace / "build"
    key = json.loads((build / "build-key.json").read_text(encoding="utf-8"))
    assert key["isolation"] == mode
    assert key["image"] == ("cda-eda:fixture" if sandboxed else "")
    assert key["trace"] == "none"


def test_inputs_outside_repository_root_are_rejected(
    tmp_path: Path, example_dir: Path
) -> None:
    """红线：RTL/测试台必须位于仓库内，越界输入在启动进程前就拒绝。"""
    outside = tmp_path.parent / f"{tmp_path.name}-outside.sv"
    outside.write_text("// 仓库外输入\n", encoding="utf-8")
    runner = _runner(tmp_path, example_dir, "pass")

    with pytest.raises(SimulationResultError) as excinfo:
        runner.run(run_id="run-fixture", rtl=str(outside), expected_tests=2)

    assert excinfo.value.code == "SIMULATION_RESULT_INVALID"
    assert "超出仓库" in str(excinfo.value)


def test_default_test_module_is_read_from_example_makefile(tmp_path: Path) -> None:
    """CirFix 类样本：默认测试模块来自自己的 Makefile，可见测试台不追加后缀。

    回归背景：runner 曾硬编码 ``fifo_test``，对默认模块名不同的 example 会去找
    不存在的 ``verification/fifo_test.py``，整次运行在启动前就报“RTL 或测试文件缺失”。
    """
    example = _make_example(
        tmp_path / "alt",
        makefile="DEFAULT_TEST_MODULE := cirfix_foo_test\nTEST_MODULE ?= cirfix_foo_test\n",
        benches=("verification/cirfix_foo_test.py",),
    )

    run = _runner(tmp_path, example, "pass").run(run_id="run-fixture", expected_tests=2)

    assert run.summary.verdict is Verdict.PASS


def test_default_test_module_falls_back_to_fifo(tmp_path: Path) -> None:
    """Makefile 未声明 DEFAULT_TEST_MODULE 时保持 FIFO 旧行为（行为不变）。"""
    silent = _make_example(tmp_path / "silent", benches=("verification/fifo_test.py",))
    assert _runner(tmp_path, silent, "pass").run(
        run_id="run-fixture", expected_tests=2
    ).summary.verdict is Verdict.PASS

    # 回退值不是本项目默认模块时必须 fail-closed：找不到默认测试台直接报错，不猜另一个文件
    other = _make_example(tmp_path / "other", benches=("verification/cirfix_foo_test.py",))
    with pytest.raises(SimulationResultError) as excinfo:
        _runner(tmp_path, other, "pass").run(run_id="run-fixture", expected_tests=2)
    assert excinfo.value.code == "SIMULATION_RESULT_INVALID"
    assert "缺失" in str(excinfo.value)
