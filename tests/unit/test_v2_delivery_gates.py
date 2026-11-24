"""v2 交付门禁的单测定义（计划第 8 项）。

覆盖此前未成组的门禁：六设计依赖装配、旧入口默认值、跨设计补丁边界、
中断恢复不改写已收口运行、仿真计数与退出码分离、SBY 绑定当前候选 RTL。

所有 Artifact 都是合成 fixture，不启动 make / verilator / cocotb / sby；
这里的 PASS/FAIL 只是契约断言，不是仿真、形式或面积证据。
"""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.agent.patches import FORBIDDEN_TARGETS, ContractSettings
from app.agent.v2.debugger import V2Debugger, forbidden_targets
from app.api.app import ApiSettings, create_app
from app.api.schemas import RunRequest
from app.api.service import RunManager
from app.models.enums import ArtifactKind, ToolStatus
from app.models.execution import ExecutionResult
from app.models.formal import FormalReport
from app.models.results import SimulationCounts, SimulationSummary
from app.models.run_record import RunRecord
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cocotb_runner import SimulationRun
from app.workflow.v2.dependencies import capture_dependencies, compare_dependencies
from app.workflow.v2.eda import EdaStagesV2
from app.workflow.v2.registry import get_design_profile, load_registered_spec
from app.workflow.v2.schemas import WorkflowOptionsV2
from app.workflow.v2.simulation import CocotbSimulation
from tests.support.memory_run_store import MemoryRunStore

ROOT = repository_root()
DESIGNS = ("fifo", "async_fifo", "apb", "uart", "spi", "axi_lite")
RUN_ID = "v2-gate-0001"


def _now() -> datetime:
    return datetime.now(UTC)


def _xml(tests: int, failures: int, skipped: int = 0) -> str:
    cases = []
    for index in range(tests):
        if index < failures:
            cases.append(f'<testcase name="t{index}"><failure message="mismatch"/></testcase>')
        else:
            cases.append(f'<testcase name="t{index}"/>')
    return (
        f'<testsuite tests="{tests}" failures="{failures}" errors="0" '
        f'skipped="{skipped}">' + "".join(cases) + "</testsuite>"
    )


# --------------------------------------------------------------------------- 六设计依赖装配


@pytest.mark.parametrize("design", DESIGNS)
def test_dependency_manifest_assembles_for_every_registered_design(
    design: str, tmp_path: Path
) -> None:
    """六个设计的验证资产必须能被同一套快照逻辑完整收集。"""
    profile = get_design_profile(design, root=ROOT)
    store = ArtifactStore(tmp_path / "artifacts")
    spec = store.put_json(
        run_id=RUN_ID,
        name="spec",
        kind=ArtifactKind.SPEC,
        payload=load_registered_spec(profile, root=ROOT).model_dump(mode="json"),
    )
    rtl = store.put_text(
        run_id=RUN_ID,
        name="rtl",
        text="// 单元测试占位 RTL，不参与仿真\n",
        kind=ArtifactKind.RTL,
        filename=f"{design}.sv",
    )

    manifest = capture_dependencies(
        profile=profile,
        specification=spec,
        rtl=rtl,
        options=WorkflowOptionsV2(),
        store=store,
        root=ROOT,
    )

    roles = {item.role for item in manifest.files}
    assert {"specification", "visible_test", "hidden_test", "reference_model", "recipe"} <= roles
    assert manifest.design == design
    assert manifest.specification.run_id == RUN_ID and manifest.rtl.run_id == RUN_ID
    assert (
        manifest.configuration.visible_tests,
        manifest.configuration.hidden_tests,
    ) == (profile.visible.expected_tests, profile.hidden.expected_tests)
    paths = {item.path for item in manifest.files}
    assert profile.visible.path in paths
    assert profile.hidden.path in paths
    assert profile.reference_model in paths
    # 可变 RTL 不进入验证依赖；它只由 candidate_digest 单独绑定。
    assert profile.golden_rtl not in paths
    assert not manifest.environment.complete
    assert compare_dependencies(manifest, manifest) == "ENVIRONMENT_UNKNOWN"


# --------------------------------------------------------------------------- 旧接口默认值


def test_legacy_api_and_graph_defaults_are_untouched(tmp_path: Path) -> None:
    """新增 v2 不能改变旧 /runs 的字段默认值或把 /v2 挂到旧应用上。"""
    legacy = RunRequest(requirement="保留旧 FIFO 默认行为")
    assert legacy.rtl == "rtl/fifo.sv"
    assert legacy.spec == "spec.yaml"
    assert legacy.expected_tests == 7
    assert legacy.seed == 20261112
    assert legacy.max_retries == 2
    assert legacy.isolation is None  # 仍由服务端环境决定，客户端不声明隔离

    manager = RunManager(
        runner=lambda payload, run_id: None,  # 不会被调用
        store=ArtifactStore(tmp_path / "artifacts"),
        example_dir=ROOT / "examples" / "fifo",
    )
    app = create_app(
        manager=manager,
        settings=ApiSettings(
            example_dir=ROOT / "examples" / "fifo",
            artifacts_root=tmp_path / "artifacts",
        ),
    )
    paths = {route.path for route in app.routes}
    assert {
        "/health",
        "/runs",
        "/runs/{run_id}",
        "/runs/{run_id}/report",
        "/runs/{run_id}/artifacts",
        "/runs/{run_id}/artifacts/{name}",
    } <= paths
    assert not any(path.startswith("/v2") for path in paths)

    options = WorkflowOptionsV2()
    assert options.trace_format == "none"
    assert options.max_debug_attempts == 2
    assert options.required_stages() == ("spec", "design", "lint", "visible", "hidden")


# --------------------------------------------------------------------------- 跨设计补丁边界


@pytest.mark.parametrize("design", DESIGNS)
def test_forbidden_targets_extend_without_weakening_frozen_list(design: str) -> None:
    """每个设计都要补上自己的验证资产；冻结的 FIFO 清单仍在 patches 默认值里。"""
    profile = get_design_profile(design, root=ROOT)
    tokens = set(forbidden_targets(profile))

    for path in (profile.visible.path, profile.hidden.path, profile.reference_model):
        assert Path(path).name in tokens
    assert {"conftest.py", "verification/", "verification_hidden/"} <= tokens
    assert f"{design}.sv" not in tokens  # 待修复的 RTL 本身不能进禁止清单

    frozen = set(FORBIDDEN_TARGETS)
    assert {"fifo_test.py", "fifo_hidden_test.py", "fifo_model.py"} <= frozen
    assert {"conftest.py", "verification/"} <= frozen & tokens


class _FixedLLM:
    """只回放一段固定文本；不解析、不联网。"""

    def __init__(self, text: str) -> None:
        self._text = text
        self.calls = 0
        self.prompts: list[str] = []

    def generate(self, *, prompt: str, hint: str = "") -> str:
        self.calls += 1
        self.prompts.append(prompt)
        return self._text


@pytest.mark.parametrize(
    ("design", "token"),
    [("uart", "uart_hidden_test.py"), ("spi", "serial_drivers.py"), ("apb", "apb_model.py")],
)
def test_cross_design_debug_patch_cannot_touch_verification_assets(
    design: str, token: str
) -> None:
    """补丁文本一旦提到本设计的测试/参考模型/驱动，就在解析前被拒绝。"""
    profile = get_design_profile(design, root=ROOT)
    spec = load_registered_spec(profile, root=ROOT)
    llm = _FixedLLM(f"这里顺手改一下 {token}\n")
    debugger = V2Debugger(llm, profile=profile, contract=ContractSettings())

    patch = debugger.repair(
        spec=spec,
        rtl_text="module placeholder; endmodule\n",
        failure_report="fake：仅用于契约断言",
        rtl_name=f"{design}.sv",
        attempt=0,
    )

    assert patch.accepted is False
    assert patch.rejection_code == "FILE_NOT_ALLOWED"
    assert patch.candidate_text is None
    assert token in patch.feedback
    assert llm.calls == 1


# --------------------------------------------------------------------------- 中断恢复


def test_interrupted_recovery_leaves_finished_runs_untouched() -> None:
    store = MemoryRunStore()
    store.create(
        RunRecord(
            run_id="v2-int-0001",
            design="fifo",
            status="PENDING",
            request={"design": "fifo"},
            submitted_at=_now(),
        )
    )
    store.create(
        RunRecord(
            run_id="v2-int-0002",
            design="fifo",
            status="PENDING",
            request={"design": "fifo"},
            submitted_at=_now(),
        )
    )
    store.mark_running("v2-int-0002", started_at=_now(), isolation={})
    store.finish("v2-int-0002", status="PASSED", finished_at=_now(), history=("已完成",))

    assert store.mark_interrupted("服务重启：只处理未收口运行") == 1
    interrupted = store.get("v2-int-0001")
    passed = store.get("v2-int-0002")
    assert interrupted is not None and interrupted.status == "INTERRUPTED"
    assert interrupted.errors[-1]["code"] == "INTERRUPTED"
    assert passed is not None and passed.status == "PASSED"
    assert passed.errors == ()
    assert passed.history == ("已完成",)
    assert store.stats() == {"total": 2, "INTERRUPTED": 1, "PASSED": 1}


# --------------------------------------------------------------------------- 仿真门禁


class _ScriptedRunner:
    """按预置计数写出真实形态的 results.xml 与 execution.json，但不执行工具。"""

    def __init__(
        self,
        store: ArtifactStore,
        directory: Path,
        *,
        tests: int,
        failures: int,
        exit_code: int,
    ) -> None:
        self._store = store
        self._directory = directory
        self._tests = tests
        self._failures = failures
        self._exit_code = exit_code
        self.calls: list[dict[str, object]] = []

    def run(self, **kwargs: object) -> SimulationRun:
        self.calls.append(dict(kwargs))
        self._directory.mkdir(parents=True, exist_ok=True)
        results = self._directory / "results.xml"
        results.write_text(_xml(self._tests, self._failures), encoding="utf-8")
        (self._directory / "execution.json").write_text(
            f'{{"exit_code": {self._exit_code}}}', encoding="utf-8"
        )
        run_id = str(kwargs["run_id"])
        ref = self._store.put_file(
            run_id=run_id,
            name="results",
            source=results,
            kind=ArtifactKind.RESULTS_XML,
            media_type="application/xml",
            filename="results.xml",
        )
        counts = SimulationCounts(tests=self._tests, failures=self._failures)
        summary = SimulationSummary.from_counts(
            run_id=run_id,
            design="fifo",
            simulator="verilator",
            results_xml=ref,
            counts=counts,
            expected_tests=int(kwargs["expected_tests"]),  # type: ignore[arg-type]
        )
        execution = ExecutionResult(
            command_key="make.simulate",
            argv=("make",),
            exit_code=self._exit_code,
            duration_s=0.1,
        )
        return SimulationRun(execution=execution, summary=summary, results_path=results)


@pytest.mark.parametrize(
    ("tests", "failures", "exit_code", "passed"),
    [
        (7, 0, 0, True),
        (7, 1, 0, False),  # 退出码 0 但 XML 有失败
        (7, 0, 1, False),  # 计数全过但进程非零
    ],
)
def test_simulation_adapter_requires_xml_counts_not_exit_code(
    tmp_path: Path, tests: int, failures: int, exit_code: int, passed: bool
) -> None:
    store = ArtifactStore(tmp_path / "artifacts")
    runner = _ScriptedRunner(
        store,
        tmp_path / "run",
        tests=tests,
        failures=failures,
        exit_code=exit_code,
    )
    simulation = CocotbSimulation(
        runner,
        store,
        root=ROOT,
        example_dir=ROOT / "examples" / "fifo",
        profile=get_design_profile("fifo", root=ROOT),
        options=WorkflowOptionsV2(),
    )

    outcome = simulation.run(
        run_id=RUN_ID,
        rtl_path=ROOT / "examples" / "fifo" / "rtl" / "fifo.sv",
        visibility="visible",
        attempt=0,
    )

    assert outcome.evidence.passed is passed
    assert outcome.evidence.exit_code == exit_code
    kwargs = runner.calls[0]
    assert kwargs["testbench"] == "verification/fifo_test.py"
    assert kwargs["expected_tests"] == 7
    assert kwargs["waves"] is False  # 默认不采集波形
    assert kwargs["assertions"] is None
    # 报告引用的 XML 必须能按 checksum 读回。
    assert len(store.read_bytes(outcome.evidence.results_xml)) > 0


# --------------------------------------------------------------------------- SBY 当前 RTL 绑定


class _RecordingSby:
    """记录收到的候选 RTL；只有显式注入 bound 时才返回不一致的报告。"""

    def __init__(self, *, bound: object | None = None) -> None:
        self._bound = bound
        self.calls: list[dict[str, object]] = []

    def run(
        self,
        formal_task: str,
        *,
        run_id: str,
        environment: object,
        untrusted: bool,
        rtl: object,
    ) -> FormalReport:
        self.calls.append({"task": formal_task, "run_id": run_id, "rtl": rtl})
        return FormalReport(
            tasks=(formal_task,),
            mode="bmc",
            depth=24,
            isolation="none",
            workspace="unit-fixture",
            tool_status=ToolStatus.OK,
            status="PASS",
            rtl=self._bound or rtl,  # type: ignore[arg-type]
        )


def _eda(
    tmp_path: Path, store: ArtifactStore, sby: _RecordingSby
) -> EdaStagesV2:
    return EdaStagesV2(
        run_id=RUN_ID,
        executor=object(),  # type: ignore[arg-type]
        store=store,
        root=ROOT,
        candidates_dir=tmp_path / "candidates",
        profile=get_design_profile("fifo", root=ROOT),
        options=WorkflowOptionsV2(formal_tasks=("fifo_bmc",)),
        simulation=object(),  # type: ignore[arg-type]
        env={},
        trusted=True,
        sby=sby,  # type: ignore[arg-type]
        yosys=object(),  # type: ignore[arg-type]
        openroad=object(),  # type: ignore[arg-type]
    )


def test_formal_task_is_bound_to_the_requested_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "app.workflow.v2.eda.formal_environment_from_env",
        lambda env, root: object(),
    )
    store = ArtifactStore(tmp_path / "artifacts")
    candidate = store.put_text(
        run_id=RUN_ID,
        name="fifo_v2_rtl",
        text="module fifo; endmodule\n",
        kind=ArtifactKind.RTL,
        filename="fifo.sv",
    )
    sby = _RecordingSby()

    outcome = _eda(tmp_path, store, sby).formal(candidate)

    assert outcome.status == "PASSED"
    assert outcome.evidence is not None
    task_evidence = outcome.evidence.tasks[0]
    assert task_evidence.rtl.checksum == candidate.checksum
    assert sby.calls == [
        {"task": "fifo_bmc", "run_id": RUN_ID, "rtl": candidate}
    ]
    # 形式报告本身也必须归档成可读 Artifact。
    assert len(store.read_bytes(task_evidence.report)) > 0


def test_formal_stage_rejects_report_bound_to_another_rtl(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "app.workflow.v2.eda.formal_environment_from_env",
        lambda env, root: object(),
    )
    store = ArtifactStore(tmp_path / "artifacts")
    candidate = store.put_text(
        run_id=RUN_ID,
        name="fifo_v2_rtl",
        text="module fifo; endmodule\n",
        kind=ArtifactKind.RTL,
        filename="fifo.sv",
    )
    other = store.put_text(
        run_id=RUN_ID,
        name="fifo_other_rtl",
        text="module fifo; /* 另一个候选 */ endmodule\n",
        kind=ArtifactKind.RTL,
        filename="fifo.sv",
    )
    assert other.checksum != candidate.checksum

    outcome = _eda(tmp_path, store, _RecordingSby(bound=other)).formal(candidate)

    assert outcome.status == "ERROR"
    assert outcome.reason_code == "FORMAL_ERROR"
    assert outcome.evidence is None
    assert "未绑定请求候选 RTL" in str(outcome.detail.get("message", ""))
