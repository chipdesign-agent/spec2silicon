"""Phase 5.5 / C.4：Debug 前置归因闸门（不把正确的 RTL 改坏）。

闸门只在 ``gate_non_rtl_failures=True`` 时生效，因此默认行为不变；
这里用替身 runner/policy 断言"该拦的拦、不该拦的不拦"。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from app.agent.debug_policy import DebugProposal
from app.agent.spec_source import load_spec_yaml
from app.graph.deps import WorkflowDeps
from app.graph.nodes import make_debug_propose_node
from app.models.diagnostics import FailureContext, SimulationCounts
from app.models.enums import FailureKind, RunStatus, Verdict
from app.state.subgraphs import DebugState
from app.storage.artifact_store import ArtifactStore

REPO_ROOT = Path(__file__).resolve().parents[2]
SPEC_PATH = REPO_ROOT / "examples" / "fifo" / "spec.yaml"


class _StubRunner:
    """只回答一件事：golden RTL 跑出来是过还是不过。"""

    def __init__(self, *, golden_passes: bool) -> None:
        self.golden_passes = golden_passes
        self.calls: list[str] = []

    def run(self, *, run_id: str, rtl: str, **kwargs: object):
        self.calls.append(rtl)
        counts = SimpleNamespace(
            tests=7, failures=0 if self.golden_passes else 1, skipped=0
        )
        summary = SimpleNamespace(
            passed=self.golden_passes, counts=counts, verdict=Verdict.PASS
        )
        return SimpleNamespace(summary=summary)


class _RecordingPolicy:
    """记录是否被调用：被闸门拦下时**不允许**调用模型。"""

    def __init__(self) -> None:
        self.calls = 0

    def propose(self, *, context, retries, max_retries, spec=None) -> DebugProposal:
        self.calls += 1
        return DebugProposal(
            hypothesis="h", next_action="retry", fixed_rtl_relpath="rtl/fifo.sv"
        )


def _context(*, tests: int = 7, kind: FailureKind = FailureKind.SIMULATION_MISMATCH):
    return FailureContext(
        run_id="run-gate",
        design="fifo",
        rtl="rtl/fifo.sv",
        verdict=Verdict.FAIL,
        failure_kind=kind,
        counts=SimulationCounts(tests=tests, failures=1 if tests else 0),
        failed_tests=[],
        debug_round=1,
        seed=20261112,
    )


def _deps(tmp_path: Path, *, golden_passes: bool, policy: _RecordingPolicy):
    store = ArtifactStore(tmp_path / "artifacts")
    runner = _StubRunner(golden_passes=golden_passes)
    deps = WorkflowDeps(
        store=store,
        example_dir=REPO_ROOT / "examples" / "fifo",
        designer=SimpleNamespace(generate=lambda **_: None),
        linter=SimpleNamespace(lint=lambda **_: None),
        runner=runner,
        debug_policy=policy,
        spec_path=SPEC_PATH,
        expected_tests=7,
        gate_non_rtl_failures=True,
    )
    return deps, runner


def _state(context: FailureContext) -> DebugState:
    return DebugState(
        run_id=context.run_id,
        spec=load_spec_yaml(SPEC_PATH),
        debug_context=context,
        retries=0,
        max_retries=2,
    )


def test_gate_gives_up_on_testbench_without_calling_model(tmp_path: Path):
    """golden RTL 在同一测试台下也失败 → TESTBENCH：不调模型、不改 RTL。"""
    policy = _RecordingPolicy()
    deps, runner = _deps(tmp_path, golden_passes=False, policy=policy)

    update = make_debug_propose_node(deps)(_state(_context()))

    assert policy.calls == 0, "归因为 TESTBENCH 时不得调用模型"
    assert runner.calls == [deps.golden_rtl_relpath], "必须真的跑过对照，而不是猜"
    assert update["debug_next_action"] == "give_up"
    assert update["status"] is RunStatus.FAILED
    assert "TESTBENCH" in update["debug_rounds"][0].hypothesis
    assert "retries" not in update, "归因否决不消耗重试预算"


def test_gate_allows_patch_when_control_passes(tmp_path: Path):
    """对照通过 → 失败确实来自 RTL，闸门不干预，策略照常被调用。"""
    policy = _RecordingPolicy()
    deps, runner = _deps(tmp_path, golden_passes=True, policy=policy)

    update = make_debug_propose_node(deps)(_state(_context()))

    assert policy.calls == 1
    assert len(runner.calls) == 1
    assert update["debug_next_action"] == "retry"
    assert update["retries"] == 1


def test_gate_marks_environment_without_any_simulation(tmp_path: Path):
    """tests=0 / 工具报错 → ENVIRONMENT：连对照都不必跑。"""
    policy = _RecordingPolicy()
    deps, runner = _deps(tmp_path, golden_passes=True, policy=policy)

    update = make_debug_propose_node(deps)(
        _state(_context(tests=0, kind=FailureKind.TOOL_ERROR))
    )

    assert policy.calls == 0
    assert runner.calls == [], "环境问题不该再浪费时间跑仿真"
    assert update["debug_next_action"] == "give_up"
    assert "ENVIRONMENT" in update["debug_rounds"][0].hypothesis


def test_gate_is_off_by_default(tmp_path: Path):
    """默认关闭：行为与 Phase 5 一致（策略直接被调用，不额外跑仿真）。"""
    policy = _RecordingPolicy()
    deps, runner = _deps(tmp_path, golden_passes=False, policy=policy)
    object.__setattr__(deps, "gate_non_rtl_failures", False)

    update = make_debug_propose_node(deps)(_state(_context()))

    assert policy.calls == 1
    assert runner.calls == []
    assert update["debug_next_action"] == "retry"
