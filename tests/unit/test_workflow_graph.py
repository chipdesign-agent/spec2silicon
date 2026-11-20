"""Phase 3 / 3.5 单元测试：路由穷举、节点契约、结构化重试、retry 预算。

全部使用假 EDA（不启动 Verilator），真实仿真见
``tests/integration/test_workflow_verilator.py``。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app.agent.debug_policy import DebugProposal, InspectOnlyPolicy
from app.agent.designers import DesignProposal, ExistingRTLDesigner
from app.agent.llm import ScriptedLLM, generate_structured
from app.agent.spec_source import load_spec_yaml
from app.errors import (
    DesignGenerationError,
    LLMUnavailableError,
    StructuredOutputError,
)
from app.graph import WorkflowDeps, run_workflow
from app.graph.nodes import (
    make_debug_collect_node,
    make_debug_propose_node,
    make_design_node,
    make_lint_node,
    make_prepare_node,
    make_simulate_node,
    make_spec_node,
)
from app.graph.routing import (
    route_after_debug,
    route_after_design,
    route_after_spec,
    route_after_verification,
    route_design_internal,
    route_verification_after_lint,
    route_verification_internal,
)
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind, FailureKind, RunStatus, Verdict
from app.models.report import RunReport
from app.models.results import LintSummary, SimulationCounts, SimulationSummary
from app.models.specification import DesignSpec
from app.state.main import MainState
from app.state.subgraphs import DebugState, RTLDesignState, VerificationState
from app.tools.eda.results_xml import parse_results_xml

REPO_ROOT = Path(__file__).resolve().parents[2]
SPEC_PATH = REPO_ROOT / "examples" / "fifo" / "spec.yaml"
RUN_ID = "run-test-0001"


# --------------------------------------------------------------------------- 工具


def _ref(kind: ArtifactKind = ArtifactKind.LOG, name: str = "sample") -> ArtifactRef:
    return ArtifactRef(
        run_id=RUN_ID,
        name=name,
        version=1,
        filename=f"{name}.log",
        checksum="sha256:" + "0" * 64,
        size_bytes=1,
        media_type="text/plain",
        kind=kind,
    )


def _lint(*, clean: bool = True) -> LintSummary:
    return LintSummary(
        run_id=RUN_ID,
        design="fifo",
        rtl="fifo.sv",
        exit_code=0 if clean else 1,
        error_count=0 if clean else 2,
        log=_ref(),
    )


def _sim(*, passed: bool) -> SimulationSummary:
    counts = SimulationCounts(tests=7, failures=0 if passed else 2)
    return SimulationSummary.from_counts(
        run_id=RUN_ID,
        design="fifo",
        simulator="verilator",
        results_xml=_ref(ArtifactKind.RESULTS_XML, "results"),
        counts=counts,
        expected_tests=7,
    )


def _assert_declared(update: dict, schema: type) -> None:
    """节点只能返回 State 里声明过的字段（AGENTS.md：只返回要更新的字段）。"""
    unknown = set(update) - set(schema.__annotations__)
    assert not unknown, f"节点返回了未声明字段：{sorted(unknown)}"


def _results_xml(*, tests: int, failures: int) -> str:
    cases = []
    for index in range(tests):
        name = f"test_case_{index + 1:02d}"
        if index < failures:
            cases.append(
                f'    <testcase name="{name}"><failure message="mismatch at cycle {index}">'
                f"dout mismatch</failure></testcase>"
            )
        else:
            cases.append(f'    <testcase name="{name}"/>')
    body = "\n".join(cases)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<testsuites>\n'
        f'  <testsuite name="fifo" tests="{tests}" failures="{failures}" '
        f'errors="0" skipped="0">\n{body}\n  </testsuite>\n</testsuites>\n'
    )


# --------------------------------------------------------------------------- 路由


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ({}, "__end__"),
        ({"status": RunStatus.BLOCKED}, "__end__"),
        ({"status": RunStatus.FAILED}, "__end__"),
        ({"status": RunStatus.RUNNING, "spec": object(), "spec_ref": _ref()}, "design"),
    ],
)
def test_route_after_spec(state: dict, expected: str):
    assert route_after_spec(MainState(**state)) == expected


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ({"status": RunStatus.FAILED}, "finalize"),
        ({"status": RunStatus.RUNNING}, "debug"),  # lint 缺失：没有可验证的 RTL
        ({"status": RunStatus.RUNNING, "lint": _lint(clean=False)}, "debug"),
        ({"status": RunStatus.RUNNING, "lint": _lint()}, "verification"),
    ],
)
def test_route_after_design(state: dict, expected: str):
    assert route_after_design(MainState(**state)) == expected


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ({"status": RunStatus.FAILED}, "finalize"),  # 工具/配置阻塞，无 results.xml
        ({"status": RunStatus.RUNNING}, "debug"),
        ({"status": RunStatus.RUNNING, "simulation": _sim(passed=True)}, "finalize"),
        ({"status": RunStatus.RUNNING, "simulation": _sim(passed=False)}, "debug"),
    ],
)
def test_route_after_verification(state: dict, expected: str):
    assert route_after_verification(MainState(**state)) == expected


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ({"retries": 1, "max_retries": 2, "debug_next_action": "retry"}, "verification"),
        ({"retries": 2, "max_retries": 2, "debug_next_action": "retry"}, "verification"),
        ({"retries": 0, "max_retries": 0, "debug_next_action": "retry"}, "finalize"),
        ({"retries": 1, "max_retries": 2, "debug_next_action": "give_up"}, "finalize"),
        ({"retries": 1, "max_retries": 2}, "finalize"),
    ],
)
def test_route_after_debug(state: dict, expected: str):
    assert route_after_debug(MainState(**state)) == expected


def test_subgraph_routes_short_circuit_on_failure():
    assert route_design_internal(RTLDesignState(status=RunStatus.FAILED)) == "__end__"
    assert route_design_internal(RTLDesignState(rtl_relpath="")) == "__end__"
    assert route_design_internal(RTLDesignState(rtl_relpath="rtl/fifo.sv")) == "lint"

    assert route_verification_internal(VerificationState(status=RunStatus.FAILED)) == "__end__"
    assert route_verification_internal(VerificationState(testbench_checksum="")) == "__end__"
    assert (
        route_verification_internal(VerificationState(testbench_checksum="sha256:x"))
        == "lint"
    )


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ({}, "__end__"),
        ({"lint": _lint(clean=False)}, "__end__"),  # 编译就错，仿真拿不到 results.xml
        ({"status": RunStatus.FAILED, "lint": _lint()}, "__end__"),
        ({"lint": _lint()}, "simulate"),
    ],
)
def test_route_verification_after_lint(state: dict, expected: str):
    assert route_verification_after_lint(VerificationState(**state)) == expected


# --------------------------------------------------------------------------- 结构化输出


def test_generate_structured_retries_until_valid():
    spec = load_spec_yaml(SPEC_PATH)
    client = ScriptedLLM(["not json", "{}", spec.model_dump_json()])
    assert generate_structured(client, prompt="p", schema=DesignSpec).digest() == spec.digest()


def test_generate_structured_gives_up_after_max_attempts():
    client = ScriptedLLM(['{"design": 1}', '{"design": 2}'])
    with pytest.raises(StructuredOutputError) as caught:
        generate_structured(client, prompt="p", schema=DesignSpec, max_attempts=2)
    assert caught.value.context["attempts"] == 2


def test_scripted_llm_exhaustion_is_reported_as_unavailable():
    client = ScriptedLLM([])
    with pytest.raises(LLMUnavailableError):
        client.generate(prompt="p")


def test_generate_structured_requires_client():
    with pytest.raises(LLMUnavailableError):
        generate_structured(None, prompt="p", schema=DesignSpec)


# --------------------------------------------------------------------------- 依赖/契约


def test_workflow_deps_requires_spec_or_llm(example_dir: Path, tmp_path: Path):
    with pytest.raises(ValueError):
        WorkflowDeps(
            store=object(),  # type: ignore[arg-type]
            example_dir=example_dir,
            designer=object(),  # type: ignore[arg-type]
            linter=object(),  # type: ignore[arg-type]
            runner=object(),  # type: ignore[arg-type]
        )


def test_existing_designer_rejects_path_escape(example_dir: Path):
    designer = ExistingRTLDesigner(example_dir, "../outside.sv")
    with pytest.raises(DesignGenerationError):
        designer.design(spec=load_spec_yaml(SPEC_PATH), debug_round=1)


def test_debug_proposal_retry_requires_fixed_rtl():
    with pytest.raises(ValueError):
        DebugProposal(hypothesis="h", next_action="retry")


def test_run_report_rejects_passed_without_simulation():
    with pytest.raises(ValueError):
        RunReport(
            run_id=RUN_ID,
            design="fifo",
            requirement="r",
            status=RunStatus.PASSED,
            spec_digest="sha256:x",
            spec_ref=_ref(ArtifactKind.SPEC, "spec"),
        )


# --------------------------------------------------------------------------- 节点


def test_spec_node_records_only_declared_fields(deps_factory, example_dir: Path):
    deps = deps_factory()
    update = make_spec_node(deps)(MainState(run_id=RUN_ID, requirement="fifo", retries=0))
    _assert_declared(update, MainState)
    assert update["status"] is RunStatus.RUNNING
    assert update["spec"].design == "fifo"
    assert update["artifacts"][0].kind is ArtifactKind.SPEC


def test_spec_node_uses_llm_path_with_structured_output(deps_factory, example_dir: Path):
    spec = load_spec_yaml(SPEC_PATH)
    deps = deps_factory(spec_path=None, llm=ScriptedLLM([spec.model_dump_json()]))
    update = make_spec_node(deps)(MainState(run_id=RUN_ID, requirement="fifo"))
    _assert_declared(update, MainState)
    assert "llm" in update["history"][0].summary


def test_spec_node_blocks_on_missing_spec_file(deps_factory, tmp_path: Path):
    deps = deps_factory(spec_path=tmp_path / "nope.yaml")
    update = make_spec_node(deps)(MainState(run_id=RUN_ID, requirement="fifo"))
    _assert_declared(update, MainState)
    assert update["status"] is RunStatus.BLOCKED
    assert update["failure_kind"] is FailureKind.SPEC_ERROR


def test_design_node_registers_rtl_artifact(deps_factory, example_dir: Path):
    deps = deps_factory()
    state = RTLDesignState(run_id=RUN_ID, spec=load_spec_yaml(SPEC_PATH), retries=0)
    update = make_design_node(deps)(state)
    _assert_declared(update, RTLDesignState)
    assert update["rtl_relpath"] == "rtl/fifo.sv"
    assert update["rtl"][0].kind is ArtifactKind.RTL
    assert update["rtl"][0].checksum.startswith("sha256:")


def test_lint_node_marks_compile_error(deps_factory, example_dir: Path):
    deps = deps_factory(lint_errors=3, lint_exit=1)
    state = RTLDesignState(
        run_id=RUN_ID, spec=load_spec_yaml(SPEC_PATH), rtl_relpath="rtl/fifo.sv"
    )
    update = make_lint_node(deps)(state)
    _assert_declared(update, RTLDesignState)
    assert update["lint"].clean is False
    assert update["failure_kind"] is FailureKind.COMPILE_ERROR


def test_prepare_node_records_testbench_checksum(deps_factory):
    deps = deps_factory()
    state = VerificationState(run_id=RUN_ID, spec=load_spec_yaml(SPEC_PATH))
    update = make_prepare_node(deps)(state)
    _assert_declared(update, VerificationState)
    assert update["testbench_checksum"].startswith("sha256:")
    assert update["artifacts"][0].kind is ArtifactKind.TESTBENCH

    # 第二次进入且文件未改动：不再重复登记，checksum 保持一致
    again = make_prepare_node(deps)(
        VerificationState(
            run_id=RUN_ID,
            spec=load_spec_yaml(SPEC_PATH),
            testbench_checksum=update["testbench_checksum"],
        )
    )
    assert "artifacts" not in again
    assert again["testbench_checksum"] == update["testbench_checksum"]


def test_prepare_node_detects_testbench_mutation(deps_factory, example_dir: Path):
    """红线 4：运行期间测试文件被改动必须判失败。"""
    deps = deps_factory()
    testbench = example_dir / "verification" / "fifo_test.py"
    testbench.write_text("# 被篡改的测试\n", encoding="utf-8")
    update = make_prepare_node(deps)(
        VerificationState(
            run_id=RUN_ID, spec=load_spec_yaml(SPEC_PATH), testbench_checksum="sha256:" + "0" * 64
        )
    )
    _assert_declared(update, VerificationState)
    assert update["status"] is RunStatus.FAILED
    assert "红线 4" in update["errors"][0].message


def test_simulate_node_verdict_comes_from_results_xml(deps_factory):
    deps = deps_factory(bad_rtls={"bugs/bug_fifo.sv"})
    state = VerificationState(
        run_id=RUN_ID, spec=load_spec_yaml(SPEC_PATH), rtl_relpath="rtl/fifo.sv"
    )
    update = make_simulate_node(deps)(state)
    _assert_declared(update, VerificationState)
    assert update["simulation"].verdict is Verdict.PASS
    assert update["simulation"].counts.tests == 7
    assert "failure_kind" not in update


def test_debug_collect_and_propose_give_up(deps_factory):
    deps = deps_factory(bad_rtls={"rtl/fifo.sv"})
    spec = load_spec_yaml(SPEC_PATH)
    simulation = deps.runner.run(
        run_id=RUN_ID, rtl="rtl/fifo.sv", seed=1, expected_tests=7
    ).summary
    collected = make_debug_collect_node(deps)(
        DebugState(
            run_id=RUN_ID,
            spec=spec,
            rtl_relpath="rtl/fifo.sv",
            simulation=simulation,
            failure_kind=FailureKind.SIMULATION_MISMATCH,
            retries=0,
        )
    )
    _assert_declared(collected, DebugState)
    context = collected["debug_context"]
    assert context.counts.failures == 2
    assert [test.name for test in context.failed_tests] == ["test_case_01", "test_case_02"]

    proposed = make_debug_propose_node(deps)(
        DebugState(
            run_id=RUN_ID,
            spec=spec,
            simulation=simulation,
            debug_context=context,
            retries=0,
            max_retries=2,
        )
    )
    _assert_declared(proposed, DebugState)
    assert proposed["debug_next_action"] == "give_up"
    assert proposed["status"] is RunStatus.FAILED
    assert "retries" not in proposed, "give_up 不应消耗重试预算"
    assert proposed["debug_rounds"][0].debug_round == 1
    assert proposed["debug_rounds"][0].accepted is False


def test_debug_propose_rejects_testbench_mutation(deps_factory, example_dir: Path):
    deps = deps_factory()
    context = _failure_context()
    (example_dir / "verification" / "fifo_test.py").write_text("# 篡改\n", encoding="utf-8")
    update = make_debug_propose_node(deps)(
        DebugState(
            run_id=RUN_ID,
            spec=load_spec_yaml(SPEC_PATH),
            debug_context=context,
            testbench_checksum="sha256:" + "0" * 64,
        )
    )
    _assert_declared(update, DebugState)
    assert update["status"] is RunStatus.FAILED
    assert "checksum" in update["errors"][0].message


# --------------------------------------------------------------------------- 图（假 EDA）


def test_workflow_golden_passes(deps_factory, example_dir: Path):
    deps = deps_factory()
    result = run_workflow(deps, "设计 FIFO", run_id=RUN_ID)

    assert result.status is RunStatus.PASSED, result.state.get("errors")
    assert result.passed
    assert result.report is not None
    assert result.report.status is RunStatus.PASSED
    assert result.report.simulation is not None
    assert result.report.simulation.counts.tests == 7
    assert result.report.simulation.counts.failures == 0
    assert result.report.lint is not None and result.report.lint.clean
    assert result.report.debug_rounds == 0
    assert result.report.debug_retries == 0
    assert result.state["status"] is RunStatus.PASSED


def test_workflow_bug_fails_honestly(deps_factory, example_dir: Path):
    """没有修复能力时必须如实 FAILED：不得出现 PASSED，也不得重试到无上限。"""
    deps = deps_factory(bad_rtls={"rtl/fifo.sv"})
    result = run_workflow(deps, "设计 FIFO", run_id=RUN_ID)

    assert result.status is RunStatus.FAILED
    assert result.report is not None and result.report.status is RunStatus.FAILED
    assert result.report.simulation is not None
    assert result.report.simulation.verdict is Verdict.FAIL
    assert result.report.debug_rounds == 1
    assert result.report.debug_retries == 0, "give_up 不消耗重试预算"
    assert result.state["debug_next_action"] == "give_up"
    assert result.state["retries"] == 0


def test_workflow_stops_at_retry_limit(deps_factory, example_dir: Path):
    """max_retries=2 ⇒ 最多 2 次 retry；第 3 轮决策必须自动 give_up。"""
    policy = _AlwaysRetryPolicy(fixed_rtl_relpath="rtl/fifo_bad.sv")
    deps = deps_factory(
        designer=_FakeDesigner("rtl/fifo_bad.sv"),
        bad_rtls={"rtl/fifo_bad.sv"},
        policy=policy,
        max_retries=2,
    )
    result = run_workflow(deps, "设计 FIFO", run_id=RUN_ID)

    assert result.status is RunStatus.FAILED
    assert result.state["retries"] == 2, "retries 必须停在 max_retries"
    assert len(result.state["debug_rounds"]) == 3, "最后一次是预算耗尽后的 give_up 决策"
    assert result.report is not None
    assert result.report.debug_retries == 2
    assert result.report.debug_rounds == 3
    assert deps.runner.calls == 3, "首次 + 2 次重试"


def test_workflow_enforces_retry_budget_itself(deps_factory, example_dir: Path):
    """策略一直要求 retry 也不能越权：max_retries=0 时工作流必须直接收口。"""
    policy = _AlwaysRetryPolicy(fixed_rtl_relpath="rtl/fifo_bad.sv")
    deps = deps_factory(
        designer=_FakeDesigner("rtl/fifo_bad.sv"),
        bad_rtls={"rtl/fifo_bad.sv"},
        policy=policy,
        max_retries=0,
    )
    result = run_workflow(deps, "设计 FIFO", run_id=RUN_ID)

    assert result.status is RunStatus.FAILED
    assert result.state["retries"] == 0
    assert result.state["debug_next_action"] == "give_up"
    assert deps.runner.calls == 1, "预算为 0 时不得重新验证"
    assert result.report is not None and result.report.debug_retries == 0


def test_workflow_retry_then_pass(deps_factory, example_dir: Path):
    policy = _AlwaysRetryPolicy(fixed_rtl_relpath="rtl/fifo_fixed.sv")
    deps = deps_factory(bad_rtls={"rtl/fifo.sv"}, policy=policy)
    result = run_workflow(deps, "设计 FIFO", run_id=RUN_ID)

    assert result.status is RunStatus.PASSED, result.state.get("errors")
    assert result.state["rtl_relpath"] == "rtl/fifo_fixed.sv"
    assert result.report is not None and result.report.debug_rounds == 1
    assert result.report is not None and result.report.debug_retries == 1
    assert result.report is not None and result.report.simulation is not None
    assert result.report.simulation.counts.failures == 0


def test_workflow_lints_twice_for_fresh_evidence(deps_factory, example_dir: Path):
    """design 与 verify 各 lint 一次：retry 后报告里的 lint 必须对应最新 RTL。"""
    deps = deps_factory()
    result = run_workflow(deps, "设计 FIFO", run_id=RUN_ID)

    assert result.status is RunStatus.PASSED
    assert deps.linter.calls == 2, "design.lint 与 verify.lint 各一次"
    lint_history = [event for event in result.state["history"] if "lint" in event.node]
    assert [event.node for event in lint_history] == ["design.lint", "verify.lint"]
    assert result.report is not None and result.report.lint is not None
    assert result.report.lint.rtl == "fifo.sv"


def test_workflow_retry_does_not_simulate_dirty_rtl(deps_factory, example_dir: Path):
    """retry 换上的新 RTL 若 lint 不过，不得跑仿真（数字属于旧版本，不能当新证据）。"""
    policy = _AlwaysRetryPolicy(fixed_rtl_relpath="rtl/fifo_fixed.sv")
    deps = deps_factory(
        bad_rtls={"rtl/fifo.sv"},
        dirty_lint_rtls={"fifo_fixed.sv"},
        policy=policy,
        max_retries=1,
    )
    result = run_workflow(deps, "设计 FIFO", run_id=RUN_ID)

    assert result.status is RunStatus.FAILED
    assert deps.runner.calls == 1, "只应有第一次（旧 RTL）的仿真"
    assert deps.linter.calls == 3, "design.lint + verify.lint(v1) + verify.lint(v2)"
    assert result.report is not None
    assert result.report.lint is not None and result.report.lint.rtl == "fifo_fixed.sv"
    assert not result.report.lint.clean
    simulated = [event for event in result.state["history"] if event.node == "verify.simulate"]
    assert len(simulated) == 1, "新 RTL lint 不过就不该再仿真"
    assert result.report.simulation is not None
    assert result.report.simulation.counts.failures == 2, "报告里的仿真数字来自旧版本 RTL"


def test_workflow_blocks_when_spec_missing(deps_factory, tmp_path: Path):
    deps = deps_factory(spec_path=tmp_path / "missing.yaml")
    result = run_workflow(deps, "设计 FIFO", run_id=RUN_ID)

    assert result.status is RunStatus.BLOCKED
    assert result.report is None, "没有 spec 就不该伪造 RunReport"
    assert result.state["errors"][0].kind is FailureKind.SPEC_ERROR
    assert all(event.node != "design.emit" for event in result.state["history"])


def test_workflow_history_and_artifacts_are_not_duplicated(deps_factory, example_dir: Path):
    deps = deps_factory()
    result = run_workflow(deps, "设计 FIFO", run_id=RUN_ID)
    uris = [ref.uri for ref in result.state["artifacts"]]
    assert len(uris) == len(set(uris)), "子图回传导致 Artifact 重复"
    nodes = [event.node for event in result.state["history"]]
    assert len(nodes) == len(set(nodes)), f"历史记录重复：{nodes}"
    assert nodes.count("design.emit") == 1
    assert nodes.count("verify.simulate") == 1
    assert nodes.count("finalize") == 1


# --------------------------------------------------------------------------- 契约守卫


def _graph_node_names(compiled) -> set[str]:
    return {
        name
        for name in compiled.get_graph().nodes
        if name not in {"__start__", "__end__"}
    }


def test_node_registry_covers_every_graph_node(deps_factory):
    """注册表与真实图节点一一对应：新增节点忘了登记会直接失败。"""
    from app.graph.contract import NODE_SPECS, SUBGRAPH_NODE_NAMES
    from app.graph.main import (
        build_debug_subgraph,
        build_design_subgraph,
        build_main_graph,
        build_verification_subgraph,
    )

    deps = deps_factory()
    builders = {
        "design": build_design_subgraph,
        "verify": build_verification_subgraph,
        "debug": build_debug_subgraph,
    }
    for graph_name, builder in builders.items():
        expected = {spec.node for spec in NODE_SPECS if spec.graph == graph_name}
        assert _graph_node_names(builder(deps)) == expected, f"{graph_name} 子图节点未全部登记"

    main_nodes = _graph_node_names(build_main_graph(deps))
    expected_main = {spec.node for spec in NODE_SPECS if spec.graph == "main"}
    assert main_nodes == expected_main | set(SUBGRAPH_NODE_NAMES)


def test_every_registered_node_is_contract_checked(deps_factory):
    from app.graph.contract import NODE_SPECS, build_nodes, declared_keys

    deps = deps_factory()
    nodes = build_nodes(deps)
    assert set(nodes) == {spec.label for spec in NODE_SPECS}
    for spec in NODE_SPECS:
        fn = nodes[spec.label]
        assert fn.__node_label__ == spec.label
        assert fn.__declared_schema__ is spec.schema
        assert fn.__declared_keys__ == declared_keys(spec.schema)


def test_main_graph_builds_nodes_through_contract(deps_factory, monkeypatch):
    """图构建必须走注册表，不能绕过守卫直接拿原始节点。"""
    from app.graph import main as graph_main

    seen: list[str | None] = []
    original = graph_main.build_nodes

    def spy(deps, *, graph=None):
        seen.append(graph)
        return original(deps, graph=graph)

    monkeypatch.setattr(graph_main, "build_nodes", spy)
    graph_main.build_main_graph(deps_factory())
    assert set(seen) == {"main", "design", "verify", "debug"}


def test_checked_node_rejects_undeclared_key():
    from app.errors import StateContractError
    from app.graph.contract import checked_node

    def rogue(state):  # noqa: ARG001
        return {"status": RunStatus.RUNNING, "lintt": None}

    with pytest.raises(StateContractError) as caught:
        checked_node("verify.lint", VerificationState, rogue)(VerificationState())
    assert caught.value.code == "STATE_CONTRACT_VIOLATION"
    assert caught.value.context["unknown"] == ["lintt"]
    assert caught.value.context["node"] == "verify.lint"


def test_checked_node_rejects_non_dict():
    from app.errors import StateContractError
    from app.graph.contract import checked_node

    def broken(state):  # noqa: ARG001
        return None

    with pytest.raises(StateContractError) as caught:
        checked_node("spec", MainState, broken)(MainState())
    assert caught.value.context["got"] == "NoneType"


def test_subgraph_channels_are_declared_by_parent_state():
    """子图作为父图节点时，输出通道必须在 MainState 里声明，否则静默丢弃。"""
    from app.graph.contract import SUBGRAPH_SCHEMAS, declared_keys

    parent = declared_keys(MainState)
    for name, schema in SUBGRAPH_SCHEMAS.items():
        missing = sorted(declared_keys(schema) - parent)
        assert not missing, f"{name} 子图的这些通道会被父图静默丢弃：{missing}"


def test_every_node_only_returns_declared_keys(deps_factory):
    """遍历全部 9 个节点：用真实跑完的 State 再逐个执行，检查返回键是否已声明。"""
    from app.graph.contract import NODE_SPECS, build_nodes

    deps = deps_factory()
    golden = run_workflow(deps, "设计 FIFO", run_id=RUN_ID)
    assert golden.status is RunStatus.PASSED
    state = dict(golden.state)

    nodes = build_nodes(deps)
    # debug.propose 需要 debug_context，先让 collect 生成一份
    state.update(nodes["debug.collect"](state))

    for spec in NODE_SPECS:
        update = nodes[spec.label](state)
        assert isinstance(update, dict), spec.label
        assert set(update) <= set(spec.schema.__annotations__), f"{spec.label} 返回了未声明字段"


# ----------------------------------------------------------------- 检查点 / 澄清 / 版本历史


def test_clarify_requires_checkpointer(deps_factory):
    from app.errors import ConfigurationError

    deps = deps_factory(clarify=True)
    with pytest.raises(ConfigurationError) as caught:
        run_workflow(deps, "设计 FIFO", run_id=RUN_ID)
    assert caught.value.code == "CONFIGURATION_ERROR"


def test_resume_and_continue_require_checkpointer_and_run_id(deps_factory):
    from langgraph.checkpoint.memory import InMemorySaver

    from app.errors import ConfigurationError

    deps = deps_factory()
    with pytest.raises(ConfigurationError):
        run_workflow(deps, checkpointer=InMemorySaver(), resume="confirm")
    with pytest.raises(ConfigurationError):
        run_workflow(deps, run_id=RUN_ID, resume="confirm")
    with pytest.raises(ConfigurationError):
        run_workflow(deps, run_id=RUN_ID, continue_run=True)


def test_clarify_pauses_then_resumes_to_pass(deps_factory):
    """澄清中断：先暂停（不仿真、不出报告），恢复确认后才真正跑完。"""
    from langgraph.checkpoint.memory import InMemorySaver

    deps = deps_factory(clarify=True)
    saver = InMemorySaver()

    paused = run_workflow(deps, "设计 FIFO", run_id=RUN_ID, checkpointer=saver)

    assert paused.paused and paused.interrupt is not None
    assert paused.interrupt.node == "clarify"
    assert paused.interrupt.value["options"] == ["confirm", "abort"]
    assert any(item.startswith("FR-001") for item in paused.interrupt.value["requirements"])
    assert paused.report is None, "暂停时不得伪造报告"
    assert deps.runner.calls == 0, "人工确认前不得开始仿真"
    assert "rtl_relpath" not in paused.state
    assert [event.node for event in paused.state["history"]] == ["spec"]

    resumed = run_workflow(deps, run_id=RUN_ID, checkpointer=saver, resume="confirm")

    assert not resumed.paused
    assert resumed.status is RunStatus.PASSED, resumed.state.get("errors")
    assert resumed.report is not None and resumed.report.status is RunStatus.PASSED
    nodes = [event.node for event in resumed.state["history"]]
    assert nodes.count("clarify") == 1, "恢复不得把同一条历史记录追加两遍"
    assert nodes[0] == "spec"


def test_clarify_abort_blocks_without_simulation(deps_factory):
    from langgraph.checkpoint.memory import InMemorySaver

    deps = deps_factory(clarify=True)
    saver = InMemorySaver()
    paused = run_workflow(deps, "设计 FIFO", run_id=RUN_ID, checkpointer=saver)
    assert paused.paused

    aborted = run_workflow(deps, run_id=RUN_ID, checkpointer=saver, resume="abort")

    assert not aborted.paused
    assert aborted.status is RunStatus.BLOCKED
    assert aborted.report is None
    assert deps.runner.calls == 0
    assert aborted.state["errors"][0].kind is FailureKind.SPEC_ERROR


def test_continue_run_after_node_exception(deps_factory):
    """非 ChipDesignError 的中断（模拟进程被杀）也能从 checkpoint 继续。"""
    from dataclasses import replace

    from langgraph.checkpoint.memory import InMemorySaver

    deps = deps_factory()
    boom = _BoomOnceLinter(deps.linter)
    deps = replace(deps, linter=boom)
    saver = InMemorySaver()

    with pytest.raises(RuntimeError):
        run_workflow(deps, "设计 FIFO", run_id=RUN_ID, checkpointer=saver)
    partial = saver.get_tuple({"configurable": {"thread_id": RUN_ID}})
    assert partial is not None, "异常中止也必须留下 checkpoint"

    resumed = run_workflow(deps, run_id=RUN_ID, checkpointer=saver, continue_run=True)

    assert boom.calls >= 2, "恢复时必须重跑失败节点"
    assert resumed.status is RunStatus.PASSED, resumed.state.get("errors")
    assert resumed.report is not None


def test_reusing_run_id_appends_versions_and_keeps_history(deps_factory):
    """run_id 幂等：同 id 重跑只新增版本，旧版本仍可读可校验（红线 6）。"""
    import json

    deps = deps_factory()
    first = run_workflow(deps, "设计 FIFO", run_id=RUN_ID)
    assert first.status is RunStatus.PASSED
    assert deps.store.latest(RUN_ID, "fifo_run_report").version == 1

    second = run_workflow(deps, "设计 FIFO", run_id=RUN_ID)
    assert second.status is RunStatus.PASSED

    reports = deps.store.versions(RUN_ID, "fifo_run_report")
    assert [ref.version for ref in reports] == [1, 2]
    # 旧版本必须仍可读、仍能通过 checksum 校验
    deps.store.verify(reports[0])
    deps.store.verify(reports[1])
    assert json.loads(deps.store.read_text(reports[0]))["status"] == "PASSED"

    # 其他同名产物同样只增不改
    assert [ref.version for ref in deps.store.versions(RUN_ID, "fifo_spec")] == [1, 2]
    assert [ref.version for ref in deps.store.versions(RUN_ID, "fifo_rtl")] == [1, 2]
    assert list(deps.store.iter_runs()) == [RUN_ID], "不得因重跑裂变出新 run 目录"


def test_workflow_passes_waves_flag_to_runner(deps_factory):
    """deps.waves 必须一路传到仿真入口（否则“要波形”只是一句空话）。"""
    from dataclasses import replace

    deps = replace(deps_factory(), waves=True)

    result = run_workflow(deps, "设计 FIFO", run_id=RUN_ID)

    assert result.status is RunStatus.PASSED, result.state.get("errors")
    assert deps.runner.waves is True


# --------------------------------------------------------------------------- 假实现


class _FakeDesigner:
    def __init__(self, relpath: str = "rtl/fifo.sv") -> None:
        self._relpath = relpath
        self.calls = 0

    def design(self, *, spec: DesignSpec, debug_round: int) -> DesignProposal:
        self.calls += 1
        return DesignProposal(
            rtl_relpath=self._relpath, source="fake", rationale=f"debug_round={debug_round}"
        )


class _FakeLinter:
    """可按 RTL 文件名给出不同 lint 结果的假 linter（用于验证"证据对应哪版 RTL"）。"""

    def __init__(
        self,
        *,
        error_count: int = 0,
        exit_code: int = 0,
        dirty_rtls: set[str] | frozenset[str] = frozenset(),
    ) -> None:
        self._error_count = error_count
        self._exit_code = exit_code
        self._dirty = frozenset(dirty_rtls)
        self.calls = 0

    def lint(self, *, run_id, store, design, rtl, timeout_s=None) -> LintSummary:
        self.calls += 1
        filename = Path(rtl).name
        dirty = filename in self._dirty
        error_count = self._error_count or (2 if dirty else 0)
        exit_code = self._exit_code or (1 if dirty else 0)
        log = store.put_text(
            run_id=run_id,
            name="fake_lint",
            text=f"lint {filename} errors={error_count}\n",
            kind=ArtifactKind.LOG,
            filename="verilator_lint.log",
        )
        return LintSummary(
            run_id=run_id,
            design=design,
            rtl=filename,
            exit_code=exit_code,
            error_count=error_count,
            log=log,
        )


class _FakeRunner:
    """用真实 ``results.xml`` + 真实解析器产生计数（不写死结论）。"""

    def __init__(
        self, store, *, bad_rtls: set[str] | frozenset[str] = frozenset(), tests: int = 7
    ) -> None:
        self._store = store
        self._bad = frozenset(bad_rtls)
        self._tests = tests
        self.calls = 0

    def run(
        self, *, run_id, rtl, seed=None, expected_tests=None, timeout_s=None, waves=False
    ):
        self.calls += 1
        self.waves = waves
        tests = expected_tests or self._tests
        failures = 2 if rtl in self._bad else 0
        ref = self._store.put_bytes(
            run_id=run_id,
            name=f"fake_results_{Path(rtl).stem}",
            data=_results_xml(tests=tests, failures=failures).encode("utf-8"),
            kind=ArtifactKind.RESULTS_XML,
            media_type="application/xml",
            filename="results.xml",
        )
        counts = parse_results_xml(self._store.path_of(ref))  # 真实解析器，计数不可伪造
        summary = SimulationSummary.from_counts(
            run_id=run_id,
            design="fifo",
            simulator="verilator",
            results_xml=ref,
            counts=counts,
            expected_tests=tests,
            seed=20261112 if seed is None else seed,
        )
        return SimpleNamespace(summary=summary)


class _BoomOnceLinter:
    """第一次 lint 抛非 ChipDesignError（模拟进程中断），验证 checkpoint 恢复。"""

    def __init__(self, inner) -> None:
        self._inner = inner
        self.calls = 0

    def lint(self, **kwargs):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("模拟进程中断（不是 ChipDesignError）")
        return self._inner.lint(**kwargs)


class _AlwaysRetryPolicy:
    def __init__(self, fixed_rtl_relpath: str) -> None:
        self._relpath = fixed_rtl_relpath
        self.calls = 0

    def propose(self, *, context, retries, max_retries, spec=None) -> DebugProposal:
        self.calls += 1
        return DebugProposal(
            hypothesis=f"第 {retries + 1} 轮：怀疑指针逻辑",
            next_action="retry",
            rationale="假策略仅用于测试重试上限与回归路径",
            fixed_rtl_relpath=self._relpath,
        )


def _failure_context():
    from app.models.diagnostics import FailureContext

    return FailureContext(
        run_id=RUN_ID,
        design="fifo",
        rtl="rtl/fifo.sv",
        verdict=Verdict.FAIL,
        failure_kind=FailureKind.SIMULATION_MISMATCH,
        counts=SimulationCounts(tests=7, failures=2),
        seed=1,
        debug_round=1,
    )


@pytest.fixture()
def example_dir(tmp_path: Path) -> Path:
    root = tmp_path / "fifo"
    (root / "rtl").mkdir(parents=True)
    (root / "rtl" / "fifo.sv").write_text("module fifo; endmodule\n", encoding="utf-8")
    (root / "rtl" / "fifo_fixed.sv").write_text(
        "module fifo; endmodule // fixed\n", encoding="utf-8"
    )
    (root / "rtl" / "fifo_bad.sv").write_text(
        "module fifo; endmodule // still broken\n", encoding="utf-8"
    )
    (root / "verification").mkdir()
    (root / "verification" / "fifo_test.py").write_text("# testbench\n", encoding="utf-8")
    return root


@pytest.fixture()
def deps_factory(tmp_path: Path, example_dir: Path):
    from app.storage.artifact_store import ArtifactStore

    def _factory(
        *,
        bad_rtls: set[str] | frozenset[str] = frozenset(),
        lint_errors: int = 0,
        lint_exit: int = 0,
        policy: object | None = None,
        designer: object | None = None,
        dirty_lint_rtls: set[str] | frozenset[str] = frozenset(),
        spec_path: Path | None = SPEC_PATH,
        llm: object | None = None,
        max_retries: int = 2,
        clarify: bool = False,
    ) -> WorkflowDeps:
        store = ArtifactStore(tmp_path / "artifacts")
        return WorkflowDeps(
            store=store,
            example_dir=example_dir,
            designer=designer or _FakeDesigner(),
            linter=_FakeLinter(
                error_count=lint_errors, exit_code=lint_exit, dirty_rtls=dirty_lint_rtls
            ),
            runner=_FakeRunner(store, bad_rtls=bad_rtls),
            debug_policy=policy or InspectOnlyPolicy(),
            spec_path=spec_path,
            llm=llm,
            expected_tests=7,
            seed=20261112,
            max_retries=max_retries,
            clarify=clarify,
        )

    return _factory