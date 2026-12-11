"""Stage B：FailureWindow(v1) 与 CycleTrace(v2) 分文件双契约的**真实链路**验收。

任务书第五节 14 条要求逐条落到本文件与 ``tests/unit/test_failure_evidence_states.py``；
每个用例的 docstring 标明它钉死哪一条。这里刻意不用夹具伪造仿真结论：

* 生产者侧走真实 Verilator + cocotb（``CocotbRunner``），文件由 ``FailureRecorder`` 与
  ``CycleBench`` 各自的生产写入路径落盘；
* 消费者侧走真实归档（``ArtifactStore``）与真实调试上下文构造
  （``app.agent.context.debug_context`` 与 ``app.workflow.v2.context``）。

红线 1：结论只来自真实执行产生的 ``results.xml``；红线 4：取证测试台放在
``tests/fixtures/evidence_dual/``，不修改任何既有测试或 Reference Model，FIFO golden
语义原样使用；红线 8/9：本文件不产生任何覆盖率/时序/波形定位声明。
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from app.models.enums import ArtifactKind, Verdict
from app.models.rtl_bundle import BundleTextInput, SourceText
from app.runtime.env import EDA_PREFIX_ENV, eda_bin, with_eda_on_path
from app.runtime.process import PASSTHROUGH_ENV, ProcessExecutor
from app.runtime.whitelist import CommandRegistry
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cocotb_runner import CocotbRunner, SimulationRun
from app.tools.eda.cycle_trace import CYCLE_TRACE_FILENAME, load_cycle_trace
from app.tools.eda.failure_window import load_failure_window
from app.tools.eda.results_xml import parse_failed_testcases
from app.tools.eda.rtl_bundle import store_bundle
from app.verification.registry import get_design_profile, load_registered_spec
from app.workflow.v2.context import build_debug_context, render_debug_context
from app.workflow.v2.dependencies import capture_dependencies
from app.workflow.v2.schemas import WorkflowOptionsV2
from app.workflow.v2.simulation import CocotbSimulation, SimulationOutcome

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_DIR = REPO_ROOT / "examples" / "fifo"
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures" / "evidence_dual"
EDA_ENV = Path(os.environ.get(EDA_PREFIX_ENV, str(eda_bin().parent)))
SEED = 20261112

WINDOW_FILE = "failure_context.json"
TRACE_FILE = CYCLE_TRACE_FILENAME

#: 增强包下能触发 CycleBench 落盘的真实缺陷样本（与既有缺陷回归同源）。
ENHANCED_CASES = (
    ("fifo", "examples/fifo/bugs/bug_full_off_by_one.sv"),
    ("apb", "examples/apb/bugs/no_wait.sv"),
    ("axi_lite", "examples/axi_lite/bugs/drop_response.sv"),
)


def _verilator_path() -> Path | None:
    candidate = EDA_ENV / "bin" / "verilator"
    if candidate.is_file():
        return candidate
    found = shutil.which("verilator")
    return Path(found) if found else None


pytestmark = [
    pytest.mark.integration,
    pytest.mark.requires_verilator,
    pytest.mark.skipif(
        _verilator_path() is None,
        reason=f"未找到真实 Verilator（期望 {EDA_ENV / 'bin' / 'verilator'}）",
    ),
]


def _bench(stem: str) -> str:
    """取证测试台相对 ``example_dir`` 的路径（runner 只接受仓库内相对路径）。"""
    return os.path.relpath(FIXTURE_DIR / f"{stem}.py", EXAMPLE_DIR).replace(os.sep, "/")


@pytest.fixture(scope="module")
def store() -> Iterator[ArtifactStore]:
    """Artifact 根必须在仓库内：候选 RTL 越出仓库会被 ``relative_rtl`` 直接拒绝。"""
    root = _repo_scratch("module")
    try:
        yield ArtifactStore(root)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _repo_scratch(name: str) -> Path:
    """在 ``scratch/`` 下开一个目录（与生产取证同一落盘约定，模块结束时整体销毁）。

    目录名带进程号：两个 pytest 同时跑本文件时，不能互相清掉对方的证据根
    （实测一次并发运行把另一边的 ``results.xml`` 抹掉，表现为“取证中途文件消失”）。
    """
    root = REPO_ROOT / "scratch" / "pytest-evidence" / f"{name}-{os.getpid()}"
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True, exist_ok=True)
    return root


@pytest.fixture(scope="module")
def runner(store: ArtifactStore) -> CocotbRunner:
    base_env = {key: os.environ[key] for key in PASSTHROUGH_ENV if key in os.environ}
    executor = ProcessExecutor(
        CommandRegistry(), base_env=with_eda_on_path(base_env), default_cwd=REPO_ROOT
    )
    return CocotbRunner(executor, store, example_dir=EXAMPLE_DIR, design="fifo")


def _run_bench(runner: CocotbRunner, run_id: str, stem: str, expected: int) -> SimulationRun:
    return runner.run(
        run_id=run_id,
        rtl="rtl/fifo.sv",
        seed=SEED,
        expected_tests=expected,
        testbench=_bench(stem),
        timeout_s=1800,
    )


@pytest.fixture(scope="module")
def dual_run(runner: CocotbRunner) -> SimulationRun:
    """同一次真实仿真里同时跑 FailureRecorder 与 CycleBench（两者都失败）。"""
    return _run_bench(runner, "evidence-dual", "evidence_dual_bench", 2)


@pytest.fixture(scope="module")
def window_run(runner: CocotbRunner) -> SimulationRun:
    """只有 FailureRecorder 失败：FailureWindow 在、CycleTrace 不在。"""
    return _run_bench(runner, "evidence-window-only", "evidence_window_only", 1)


@pytest.fixture(scope="module")
def trace_run(runner: CocotbRunner) -> SimulationRun:
    """只有 CycleBench 失败：CycleTrace 在、FailureWindow 不在（Stage A 的假陈述场景）。"""
    return _run_bench(runner, "evidence-trace-only", "evidence_trace_only", 1)


@pytest.fixture(scope="module")
def golden_run(runner: CocotbRunner) -> SimulationRun:
    """普通 Cocotb 执行（生产 FIFO 套件、全绿）：不得被证据改造影响。"""
    return runner.run(
        run_id="evidence-golden", rtl="rtl/fifo.sv", seed=SEED, expected_tests=7, timeout_s=1800
    )


def _payload(run: SimulationRun, name: str) -> dict[str, object]:
    path = run.results_path.parent / name
    assert path.is_file(), f"真实仿真未写出 {name}（工作区 {run.results_path.parent}）"
    return json.loads(path.read_text(encoding="utf-8"))


# --------------------------------------------------------------------- 生产者


def test_both_recorders_write_their_own_file_in_one_run(dual_run: SimulationRun) -> None:
    """要求 1/4：两个记录器同跑互不覆盖，schema 2 由 CycleBench 独立产出。"""
    assert dual_run.summary.verdict is Verdict.FAIL
    workspace = dual_run.results_path.parent
    window = _payload(dual_run, WINDOW_FILE)
    trace = _payload(dual_run, TRACE_FILE)

    assert window["schema_version"] == 1
    assert window["source"] == "test_recorder"
    assert "samples" in window
    assert trace["schema_version"] == 2
    assert trace["source"] == "cycle_bench"
    assert "cycles" in trace
    # 两个文件名不同，互不覆盖；两份都还是本次真实执行写出来的。
    assert WINDOW_FILE != TRACE_FILE
    assert (workspace / WINDOW_FILE).stat().st_size > 0
    assert (workspace / TRACE_FILE).stat().st_size > 0


def test_cycle_trace_parses_and_keeps_inputs_observed_split(dual_run: SimulationRun) -> None:
    """要求 2/5：``load_cycle_trace()`` 解析真实文件，inputs 与 observed 未被合并。"""
    trace = load_cycle_trace(dual_run.results_path.parent / TRACE_FILE)

    assert trace.schema_version == 2
    assert trace.source == "cycle_bench"
    assert len(trace.cycles) >= 1
    for record in trace.cycles:
        assert record.inputs, "CycleTrace 丢失了每周期输入"
        assert record.observed, "CycleTrace 丢失了每周期观测"
        # FIFO 的输入端口与输出端口互不相交；集合相交为空即证明二分未被抹平。
        assert not set(record.inputs) & set(record.observed)
    assert trace.cycles[-1].cycle == trace.failure_cycle


def test_failure_window_v1_still_parses(dual_run: SimulationRun) -> None:
    """要求 3：FailureWindow v1 契约与解析逻辑未被改动，仍然正常可解析。"""
    window = load_failure_window(dual_run.results_path.parent / WINDOW_FILE)

    assert window.schema_version == 1
    assert window.source == "test_recorder"
    assert window.failure_kind == "SIMULATION_MISMATCH"
    assert window.samples[-1].cycle == window.failure_cycle


def test_recorders_attach_two_independent_artifacts(dual_run: SimulationRun) -> None:
    """要求 6：两份证据是两个独立 Artifact 引用，名字与 checksum 都不同。"""
    window_ref = dual_run.failure_window
    trace_ref = dual_run.cycle_trace

    assert window_ref is not None and trace_ref is not None
    assert window_ref.name != trace_ref.name
    assert window_ref.filename == WINDOW_FILE
    assert trace_ref.filename == TRACE_FILE
    assert window_ref.checksum != trace_ref.checksum
    assert window_ref.kind is ArtifactKind.REPORT
    assert trace_ref.kind is ArtifactKind.REPORT
    retained = {ref.name for ref in dual_run.retained_artifacts}
    assert {window_ref.name, trace_ref.name} <= retained


# ------------------------------------------------------------ 单侧缺失语义


def test_window_only_run_keeps_failure_window_and_no_trace(window_run: SimulationRun) -> None:
    """要求 9 反向：只有 FailureWindow 时，不得凭空多出 CycleTrace。"""
    assert window_run.failure_window is not None
    assert window_run.cycle_trace is None
    assert window_run.cycle_trace_error is None
    assert not (window_run.results_path.parent / TRACE_FILE).exists()


def test_trace_only_run_does_not_lose_trace_when_window_absent(trace_run: SimulationRun) -> None:
    """要求 9：FailureWindow 缺失不得导致 CycleTrace 丢失或判读失败。"""
    assert trace_run.failure_window is None
    assert trace_run.failure_window_error is None
    assert trace_run.cycle_trace is not None
    assert trace_run.cycle_trace_error is None
    trace = load_cycle_trace(trace_run.results_path.parent / TRACE_FILE)
    assert len(trace.cycles) >= 1


# --------------------------------------------------- 消费者：公开调试视图


def test_public_debug_view_receives_both_records(
    dual_run: SimulationRun, trace_run: SimulationRun, store: ArtifactStore
) -> None:
    """要求 8（Phase 11 视图）：两份证据同时进入 DebugContext，互不顶替。"""
    from app.agent.context.debug_context import build_debug_context

    run_id = dual_run.summary.run_id
    rtl_ref = store.put_file(
        run_id=run_id,
        name="fifo_evidence_rtl",
        source=EXAMPLE_DIR / "rtl/fifo.sv",
        kind=ArtifactKind.RTL,
    )

    both = build_debug_context(
        design="fifo", rtl_ref=rtl_ref, store=store, visibility="visible",
        window=load_failure_window(dual_run.results_path.parent / WINDOW_FILE),
        trace=load_cycle_trace(dual_run.results_path.parent / TRACE_FILE),
    )
    assert both.failure_window
    assert both.cycle_records

    # 只有 CycleTrace 时，公开视图仍然拿到周期记录（旧写法会整份现场判空）。
    trace_only = build_debug_context(
        design="fifo", rtl_ref=rtl_ref, store=store, visibility="visible",
        window=None,
        trace=load_cycle_trace(trace_run.results_path.parent / TRACE_FILE),
    )
    assert trace_only.failure_window == ()
    assert trace_only.cycle_records


@dataclass(frozen=True)
class _Chain:
    """一次真实增强链路的输出：阶段证据 + 构造调试上下文所需的三元组。"""

    outcome: SimulationOutcome
    profile: object
    store: ArtifactStore
    bundle: object
    root: Path


#: design -> 已经跑完的真实链路；多个用例共用，不重复起仿真。
_CHAIN_CACHE: dict[str, _Chain] = {}


@pytest.fixture(scope="module", autouse=True)
def _cleanup_chains() -> Iterator[None]:
    yield
    for chain in _CHAIN_CACHE.values():
        shutil.rmtree(chain.root, ignore_errors=True)
    _CHAIN_CACHE.clear()


def _v2_chain(design: str, bug: str) -> _Chain:
    """按生产 v2 链路跑一次增强仿真，返回真实阶段证据与上下文输入。

    同设计只跑一次：四个断面共用同一次真实执行，既不重复烧时间，也保证它们
    引用的是同一份证据。
    """
    cached = _CHAIN_CACHE.get(design)
    if cached is not None:
        return cached
    root = _repo_scratch(f"chain-{design}")
    chain_store = ArtifactStore(root / "artifacts")
    run_id = f"evidence-chain-{design}"
    base_env = {key: os.environ[key] for key in PASSTHROUGH_ENV if key in os.environ}
    executor = ProcessExecutor(
        CommandRegistry(), base_env=with_eda_on_path(base_env), default_cwd=REPO_ROOT
    )
    profile = get_design_profile(design, root=REPO_ROOT, verification_package="enhanced-v1")
    bug_path = REPO_ROOT / bug
    bundle = store_bundle(chain_store, run_id, BundleTextInput(
        top=profile.top,
        entry_file=f"{design}.sv",
        files=(SourceText(path=f"{design}.sv", text=bug_path.read_text(encoding="utf-8")),),
        include_dirs=(".",),
        parameters=profile.parameter_values,
    ))
    specification = chain_store.put_json(
        run_id=run_id,
        name="spec",
        kind=ArtifactKind.SPEC,
        payload=load_registered_spec(profile, root=REPO_ROOT).model_dump(mode="json"),
    )
    manifest = capture_dependencies(
        profile=profile, specification=specification, rtl=bundle.entry,
        rtl_bundle=bundle, options=WorkflowOptionsV2(), store=chain_store, root=REPO_ROOT,
    )
    runner = CocotbRunner(
        executor, chain_store, example_dir=REPO_ROOT / "examples" / design, design=design
    )
    simulation = CocotbSimulation(
        runner, chain_store, root=REPO_ROOT, example_dir=REPO_ROOT / "examples" / design,
        profile=profile, options=WorkflowOptionsV2(),
    )
    outcome = simulation.run(
        run_id=run_id,
        rtl_path=chain_store.path_of(bundle.entry),
        visibility="visible",
        attempt=0,
        bundle=bundle,
        verification_files=tuple(REPO_ROOT / item.path for item in manifest.files),
        verification_digest=manifest.verification_digest,
    )
    chain = _Chain(outcome=outcome, profile=profile, store=chain_store, bundle=bundle, root=root)
    _CHAIN_CACHE[design] = chain
    return chain


def _assert_cycle_trace_reaches_v2_context(design: str, bug: str) -> str:
    chain = _v2_chain(design, bug)
    return _inspect_chain(chain, design)


def _inspect_chain(chain: _Chain, design: str) -> str:
    evidence = chain.outcome.evidence
    assert evidence.failures > 0, f"{design} 缺陷样本未被增强套件发现，无法取证"
    assert evidence.cycle_trace is not None, f"{design} 增强场景没有拿到 CycleTrace"
    assert evidence.cycle_trace_error is None
    assert evidence.cycle_trace.filename == TRACE_FILE

    try:
        results_path = chain.store.path_of(evidence.results_xml)
    except Exception:  # noqa: BLE001 - 取证用例需要看到磁盘实况才能归因
        tree = sorted(str(p.relative_to(chain.root)) for p in chain.root.rglob("*") if p.is_file())
        raise AssertionError(
            f"{design} 链路的 results.xml 不可取回；root={chain.root}\n"
            f"ref={evidence.results_xml.uri}\n磁盘实况：\n" + "\n".join(tree)
        ) from None
    failed = parse_failed_testcases(results_path)
    context = build_debug_context(
        profile=chain.profile, store=chain.store, evidence=evidence, visibility="visible",
        attempt=0, rtl_checksum=chain.bundle.entry.checksum, failed_tests=failed,
    )
    assert context.cycle_trace is not None
    assert context.cycle_window, "CycleTrace 只归档了，没有进入调试输入"
    assert context.cycle_failure_cycle == context.cycle_window[-1].cycle
    # 多 suite（TD-01）：真实链路上全部失败 suite 都必须独立成段，且顺序与原始顺序一致。
    expected = [
        entry.suite
        for entry in (evidence, *evidence.additional_suites)
        if entry.failures > 0 and not entry.timed_out
    ]
    assert expected, "真实链路没有失败 suite，取证失效"
    assert [suite.suite for suite in context.suites] == expected
    assert all(suite.failures > 0 and not suite.timed_out for suite in context.suites)
    rendered = render_debug_context(context)
    for suite in context.suites:
        assert f"失败 suite {suite.suite}（原始顺序 #{suite.position}）" in rendered
    assert "周期轨迹（CycleBench" in rendered
    return rendered


def test_fifo_enhanced_cycle_trace_reaches_debug_context() -> None:
    """要求 12（FIFO）+ 要求 8（v2 强制验收项）：真实增强链路上 CycleTrace 进入 Debug 输入。"""
    _assert_cycle_trace_reaches_v2_context("fifo", ENHANCED_CASES[0][1])


def test_apb_enhanced_cycle_trace_reaches_debug_context() -> None:
    """要求 12（APB）。"""
    _assert_cycle_trace_reaches_v2_context("apb", ENHANCED_CASES[1][1])


def test_axi_lite_enhanced_cycle_trace_reaches_debug_context() -> None:
    """要求 12（AXI-Lite）。"""
    _assert_cycle_trace_reaches_v2_context("axi_lite", ENHANCED_CASES[2][1])


def test_no_waveform_time_claim_anywhere() -> None:
    """要求 14：整条链路不产生任何把 cycle 映射成 VCD 时间的声明。"""
    rendered = _assert_cycle_trace_reaches_v2_context("fifo", ENHANCED_CASES[0][1])
    forbidden = ("时间戳", "映射到波形时间轴", "对应波形时刻", "定位到 ns", "@ ps")
    for token in forbidden:
        assert token not in rendered, f"渲染文本出现波形时间声明：{token}"
    # 每一句提到"时间"的话都必须带否定/限定，否则就是越界声明。
    for line in rendered.splitlines():
        if "时间" in line:
            assert any(
                marker in line for marker in ("未映射", "无对应关系", "未经验证", "不要假设", "不解析")
            ), f"出现未加限定的波形时间表述：{line}"
    assert "未映射到波形时间" in rendered


def test_plain_cocotb_run_is_unaffected(golden_run: SimulationRun) -> None:
    """要求 11：普通 Cocotb 执行（全绿、无记录器落盘）不受证据改造影响。"""
    assert golden_run.summary.verdict is Verdict.PASS
    assert golden_run.summary.counts.failures == 0
    assert golden_run.failure_window is None and golden_run.cycle_trace is None
    assert golden_run.failure_window_error is None
    assert golden_run.cycle_trace_error is None
    workspace = golden_run.results_path.parent
    assert not (workspace / WINDOW_FILE).exists()
    assert not (workspace / TRACE_FILE).exists()