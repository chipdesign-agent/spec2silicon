"""Stage C-WP-A：多 suite 调试上下文（TD-01）验收。

覆盖任务书第六节的 15 个场景，并跑通**真实调用链**：

``SimulationEvidenceV2`` → Debug Gate（``make_debug_gate_node``）→ per-suite Evidence
→ ``DebugContextV2`` → ``render_debug_context()`` → ``services.debugger.repair()``

证据不是只做模型序列化：每份窗口/轨迹都真的落进 ``ArtifactStore``，再由
``build_debug_context`` 从存储读回、按注册表公开信号过滤、渲染。

红线：两套 cycle 计数器不得合并（TD-03）；不得把 cycle 映射成波形时间；
不得修改 FailureWindow v1 / CycleTrace v2 契约与生产者。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.agent.failure_classifier import ControlRun
from app.errors import StateContractError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.storage.artifact_store import ArtifactStore
from app.verification.registry import get_design_profile
from app.workflow.v2.context import (
    DEFAULT_CONTEXT_CHARS,
    DebugContextV2,
    allocate_suites,
    build_debug_context,
    failing_suites,
    render_debug_context,
)
from app.workflow.v2.nodes import make_debug_gate_node, make_debug_patch_node
from app.workflow.v2.schemas import SimulationEvidenceV2, StageResultV2, WorkflowOptionsV2
from app.workflow.v2.state import StageRecordV2

REPO_ROOT = Path(__file__).resolve().parents[2]
RUN_ID = "unit-multi-suite"
RTL_CHECKSUM = "sha256:" + "a" * 64


@pytest.fixture()
def store(tmp_path: Path) -> ArtifactStore:
    return ArtifactStore(tmp_path / "artifacts")


@pytest.fixture()
def profile():
    return get_design_profile("fifo", root=REPO_ROOT, verification_package="legacy")


def _window_payload(failure_cycle: int, *, failure_kind: str = "SIMULATION_MISMATCH") -> dict[str, Any]:
    return {
        "schema_version": 1,
        "visibility": "visible",
        "source": "test_recorder",
        "failure_kind": failure_kind,
        "failure_cycle": failure_cycle,
        "samples": [
            {"cycle": cycle, "domain": "main", "signals": {"dout": cycle, "full": 0, "empty": 0}}
            for cycle in range(failure_cycle + 1)
        ],
    }


def _results_xml(failed_cases: int) -> bytes:
    """生成含指定数量失败用例的 results.xml（只用于验证明细解析与截断声明）。"""
    if not failed_cases:
        return b"<testsuites/>"
    cases = "".join(
        f'<testcase name="case_{index}"><failure message="boom {index}"/></testcase>'
        for index in range(failed_cases)
    )
    head = f'<testsuite name="all" tests="{failed_cases}" failures="{failed_cases}" errors="0" skipped="0">'
    return f"<testsuites>{head}{cases}</testsuite></testsuites>".encode()


def _trace_payload(records: int, *, failure_cycle: int | None = None) -> dict[str, Any]:
    """生成以 ``failure_cycle`` 结尾的周期轨迹（契约要求末条 cycle 等于 failure_cycle）。"""
    last = records if failure_cycle is None else failure_cycle
    start = last - records + 1
    cycles = [
        {
            "cycle": start + index,
            "inputs": {"wr_en": 1, "din": index},
            "observed": {"full": 0, "empty": 0},
        }
        for index in range(records)
    ]
    return {
        "schema_version": 2,
        "source": "cycle_bench",
        "visibility": "visible",
        "cycles": cycles,
        "failure_cycle": last,
    }


def _suite(
    store: ArtifactStore,
    *,
    suite: str,
    tests: int = 6,
    failures: int = 2,
    skipped: int = 0,
    timed_out: bool = False,
    expected_tests: int | None = None,
    exit_code: int = 0,
    failed_cases: int = 0,
    window: dict[str, Any] | None = None,
    trace: dict[str, Any] | None = None,
    window_error: str | None = None,
    trace_error: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "results_xml": store.put_bytes(
            run_id=RUN_ID, name=f"{suite}_results", data=_results_xml(failed_cases),
            kind=ArtifactKind.RESULTS_XML, filename="results.xml", media_type="application/xml",
        ),
        "execution": store.put_json(
            run_id=RUN_ID, name=f"{suite}_execution", payload={"exit_code": exit_code},
            kind=ArtifactKind.REPORT,
        ),
        "tests": tests,
        "failures": failures,
        "skipped": skipped,
        "expected_tests": tests if expected_tests is None else expected_tests,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "suite": suite,
    }
    if window is not None:
        payload["failure_window"] = store.put_json(
            run_id=RUN_ID, name=f"{suite}_signal_window", kind=ArtifactKind.REPORT,
            payload=window, filename="failure_context.json",
        )
    if trace is not None:
        payload["cycle_trace"] = store.put_json(
            run_id=RUN_ID, name=f"{suite}_cycle_trace", kind=ArtifactKind.REPORT,
            payload=trace, filename="cycle_trace.json",
        )
    if window_error is not None:
        payload["failure_window_error"] = window_error
    if trace_error is not None:
        payload["cycle_trace_error"] = trace_error
    return payload


def _evidence(store: ArtifactStore, suites: list[dict[str, Any]]) -> SimulationEvidenceV2:
    head = dict(suites[0])
    head["additional_suites"] = tuple(suites[1:])
    return SimulationEvidenceV2.model_validate(head)


def _context(store: ArtifactStore, profile, evidence: SimulationEvidenceV2) -> DebugContextV2:
    return build_debug_context(
        profile=profile, store=store, evidence=evidence, visibility="visible",
        attempt=0, rtl_checksum=RTL_CHECKSUM, failed_tests=(),
    )


# ------------------------------------------------------------------ 场景 1~7


def test_single_failing_suite_keeps_stage_b_behaviour(store: ArtifactStore, profile) -> None:
    """场景 1：单个失败 suite 的证据与文案与 Stage B 保持兼容。"""
    evidence = _evidence(store, [
        _suite(store, suite="fifo_enhanced_test", window=_window_payload(1),
               trace=_trace_payload(2, failure_cycle=8)),
    ])
    context = _context(store, profile, evidence)

    assert len(context.suites) == 1
    suite = context.suites[0]
    assert suite.suite == "fifo_enhanced_test"
    assert suite.position == 0
    assert suite.failure_cycle == 1
    assert suite.cycle_failure_cycle == 8
    # 顶层继续镜像首个失败 suite（向后兼容）。
    assert context.failure_cycle == 1 and context.cycle_failure_cycle == 8
    rendered = render_debug_context(context)
    assert "失败采样位于 cycle=1" in rendered
    assert "失败周期位于 cycle=8（测试侧序号，未映射到波形时间）" in rendered
    assert "周期轨迹（CycleBench" in rendered


def test_two_failing_suites_both_enter_context(store: ArtifactStore, profile) -> None:
    """场景 2：两个 suite 同时失败，两个都进入 DebugContext。"""
    evidence = _evidence(store, [
        _suite(store, suite="fifo_enhanced_test", trace=_trace_payload(2)),
        _suite(store, suite="fifo_test", window=_window_payload(2)),
    ])
    context = _context(store, profile, evidence)

    assert [suite.suite for suite in context.suites] == ["fifo_enhanced_test", "fifo_test"]
    assert [suite.position for suite in context.suites] == [0, 1]
    rendered = render_debug_context(context)
    assert "失败 suite fifo_enhanced_test（原始顺序 #0）" in rendered
    assert "失败 suite fifo_test（原始顺序 #1）" in rendered


def test_three_failing_suites_keep_identity_and_summary(store: ArtifactStore, profile) -> None:
    """场景 3：三个 suite 同时失败，身份与失败摘要全部保留。"""
    evidence = _evidence(store, [
        _suite(store, suite="a_suite", failures=1),
        _suite(store, suite="b_suite", failures=2, trace=_trace_payload(1)),
        _suite(store, suite="c_suite", failures=3, window=_window_payload(1)),
    ])
    context = _context(store, profile, evidence)

    assert [suite.suite for suite in context.suites] == ["a_suite", "b_suite", "c_suite"]
    assert [suite.failures for suite in context.suites] == [1, 2, 3]
    rendered = render_debug_context(context)
    for name, failures in (("a_suite", 1), ("b_suite", 2), ("c_suite", 3)):
        assert f"失败 suite {name}（原始顺序 #" in rendered
        assert f"failures={failures}" in rendered


def test_main_trace_only_and_additional_window_only(store: ArtifactStore, profile) -> None:
    """场景 4：主 suite 只有 CycleTrace，附加 suite 只有 FailureWindow。"""
    evidence = _evidence(store, [
        _suite(store, suite="enhanced", trace=_trace_payload(3, failure_cycle=7)),
        _suite(store, suite="legacy", window=_window_payload(2)),
    ])
    context = _context(store, profile, evidence)

    main, extra = context.suites
    assert main.cycle_trace is not None and main.failure_window is None
    assert extra.failure_window is not None and extra.cycle_trace is None
    assert main.cycle_failure_cycle == 7 and main.failure_cycle is None
    assert extra.failure_cycle == 2 and extra.cycle_failure_cycle is None


def test_main_window_only_and_additional_trace_only(store: ArtifactStore, profile) -> None:
    """场景 5：主 suite 只有 FailureWindow，附加 suite 只有 CycleTrace。"""
    evidence = _evidence(store, [
        _suite(store, suite="enhanced", window=_window_payload(4)),
        _suite(store, suite="legacy", trace=_trace_payload(2, failure_cycle=9)),
    ])
    context = _context(store, profile, evidence)

    main, extra = context.suites
    assert main.failure_window is not None and main.cycle_trace is None
    assert extra.cycle_trace is not None and extra.failure_window is None
    assert main.failure_cycle == 4 and extra.cycle_failure_cycle == 9


def test_main_fails_and_additional_passes(store: ArtifactStore, profile) -> None:
    """场景 6：主 suite 失败、附加 suite 通过 —— 通过的 suite 不进详细证据，但计入总体。"""
    evidence = _evidence(store, [
        _suite(store, suite="enhanced", failures=2, trace=_trace_payload(2)),
        _suite(store, suite="legacy", failures=0, tests=7),
    ])
    context = _context(store, profile, evidence)

    assert [suite.suite for suite in context.suites] == ["enhanced"]
    assert context.overall_counts is not None
    assert context.overall_counts.tests == 13
    assert context.overall_counts.failures == 2
    assert "全部 suite 合计：tests=13 failures=2" in render_debug_context(context)


def test_main_passes_and_additional_fails(store: ArtifactStore, profile) -> None:
    """场景 7：主 suite 通过、附加 suite 失败 —— 失败的那个成为上下文主体。"""
    evidence = _evidence(store, [
        _suite(store, suite="enhanced", failures=0),
        _suite(store, suite="legacy", failures=3, window=_window_payload(1)),
    ])
    context = _context(store, profile, evidence)

    assert [suite.suite for suite in context.suites] == ["legacy"]
    assert context.suite == "legacy"
    assert context.counts.failures == 3
    assert context.suites[0].position == 1
    assert failing_suites(evidence)[0].suite == "legacy"


# ------------------------------------------------------------------ 场景 8~11


def test_window_parse_failure_does_not_affect_other_suite_trace(
    store: ArtifactStore, profile
) -> None:
    """场景 8：一个 suite 的窗口判读失败，不影响其他 suite 的周期轨迹。"""
    evidence = _evidence(store, [
        _suite(store, suite="broken_window", window_error="FAILURE_WINDOW_INVALID"),
        _suite(store, suite="good_trace", trace=_trace_payload(2, failure_cycle=6)),
    ])
    context = _context(store, profile, evidence)

    broken, good = context.suites
    assert broken.failure_window is None and broken.signal_window == ()
    assert good.cycle_window and good.cycle_failure_cycle == 6
    rendered = render_debug_context(context)
    assert "FailureWindow 现场不可用：文件已写出但判读失败（FAILURE_WINDOW_INVALID）" in rendered
    assert "失败周期位于 cycle=6（测试侧序号，未映射到波形时间）" in rendered


def test_trace_parse_failure_does_not_affect_other_suite_window(
    store: ArtifactStore, profile
) -> None:
    """场景 9：一个 suite 的轨迹判读失败，不影响其他 suite 的失败窗口。"""
    evidence = _evidence(store, [
        _suite(store, suite="broken_trace", trace_error="CYCLE_TRACE_INVALID"),
        _suite(store, suite="good_window", window=_window_payload(3)),
    ])
    context = _context(store, profile, evidence)

    broken, good = context.suites
    assert broken.cycle_trace is None and broken.cycle_window == ()
    assert good.signal_window and good.failure_cycle == 3
    rendered = render_debug_context(context)
    assert "周期轨迹不可用：文件已写出但判读失败（CYCLE_TRACE_INVALID）" in rendered
    assert "失败采样位于 cycle=3" in rendered


def test_suite_without_any_evidence_still_keeps_summary(store: ArtifactStore, profile) -> None:
    """场景 10：完全没有证据的 suite 仍然保留身份与失败摘要，不得被跳过。"""
    evidence = _evidence(store, [
        _suite(store, suite="no_evidence", failures=4),
        _suite(store, suite="with_trace", trace=_trace_payload(1)),
    ])
    context = _context(store, profile, evidence)

    empty, good = context.suites
    assert empty.suite == "no_evidence" and empty.failures == 4
    assert empty.failure_window is None and empty.cycle_trace is None
    rendered = render_debug_context(context)
    assert "失败 suite no_evidence（原始顺序 #0）" in rendered
    assert "失败窗口（FailureWindow 契约）：不可用；不代表周期轨迹也不存在。" in rendered
    assert "周期轨迹（CycleTrace 契约）：不可用；不代表失败窗口也不存在。" in rendered
    assert good.cycle_window


def test_counters_are_never_cross_used_between_suites(store: ArtifactStore, profile) -> None:
    """场景 11：多 suite 的 failure_cycle 与 cycle_failure_cycle 不发生串用。"""
    evidence = _evidence(store, [
        _suite(store, suite="first", window=_window_payload(1), trace=_trace_payload(8, failure_cycle=8)),
        _suite(store, suite="second", window=_window_payload(3), trace=_trace_payload(5, failure_cycle=5)),
    ])
    context = _context(store, profile, evidence)

    first, second = context.suites
    assert (first.failure_cycle, first.cycle_failure_cycle) == (1, 8)
    assert (second.failure_cycle, second.cycle_failure_cycle) == (3, 5)
    # 顶层镜像的是首个失败 suite，不混入第二个 suite 的任何序号。
    assert (context.failure_cycle, context.cycle_failure_cycle) == (1, 8)


# ------------------------------------------------------------------ 场景 12~14


def test_budget_shortfall_keeps_every_failing_suite_summary(
    store: ArtifactStore, profile
) -> None:
    """场景 12：预算不足时所有失败 suite 的摘要仍然保留。"""
    evidence = _evidence(store, [
        _suite(store, suite=f"suite_{index}", failures=index + 1, trace=_trace_payload(32))
        for index in range(3)
    ])
    context = _context(store, profile, evidence)

    rendered = render_debug_context(context, total_chars=700)
    for index in range(3):
        assert f"失败 suite suite_{index}（原始顺序 #{index}）" in rendered
    # 详细表格被让位，但没有任何 suite 被静默删除；强制层本身超预算时不截断。
    assert "周期轨迹（CycleTrace 契约）：可用" in rendered
    assert len(render_debug_context(context)) <= DEFAULT_CONTEXT_CHARS


def test_cycle_truncation_declares_counts_and_artifact(store: ArtifactStore, profile) -> None:
    """场景 13：超过 16 条记录时截断，并显示 原始/提供/省略 与完整 Artifact 引用。"""
    evidence = _evidence(store, [
        _suite(store, suite="long_trace", trace=_trace_payload(32)),
    ])
    context = _context(store, profile, evidence)
    rendered = render_debug_context(context, total_chars=DEFAULT_CONTEXT_CHARS)

    assert "周期轨迹截断：原始 32 条，提供 16 条，省略 16 条" in rendered
    assert context.suites[0].cycle_trace is not None
    assert context.suites[0].cycle_trace.uri in rendered


def test_render_and_allocation_are_deterministic(store: ArtifactStore, profile) -> None:
    """场景 14：相同输入多次运行，预算分配与渲染结果完全一致。"""
    evidence = _evidence(store, [
        _suite(store, suite="a", trace=_trace_payload(20)),
        _suite(store, suite="b", window=_window_payload(4), trace=_trace_payload(12)),
    ])
    context = _context(store, profile, evidence)

    first = render_debug_context(context)
    second = render_debug_context(context)
    assert first == second
    assert allocate_suites(context) == allocate_suites(context)
    assert [item.suite for item in allocate_suites(context)] == ["a", "b"]


# ------------------------------------------------------------------ 场景 15


def test_legacy_debug_context_still_parses_and_renders(store: ArtifactStore, profile) -> None:
    """场景 15：旧版 DebugContext Artifact（无 suites）仍可解析并照常渲染。"""
    evidence = _evidence(store, [
        _suite(store, suite="legacy_only", window=_window_payload(1), trace=_trace_payload(2)),
    ])
    context = _context(store, profile, evidence)
    legacy = DebugContextV2.model_validate(context.model_dump(mode="json"))
    stripped = legacy.model_dump(mode="json")
    stripped.pop("suites", None)
    stripped.pop("overall_counts", None)
    restored = DebugContextV2.model_validate(stripped)

    assert restored.suites == () and restored.overall_counts is None
    rendered = render_debug_context(restored)
    assert "失败 suite legacy_only（原始顺序 #0）" in rendered
    assert "失败采样位于 cycle=1" in rendered


# ------------------------------------------------------------------ 真实调用链


@dataclass
class _Outcome:
    accepted: bool = False
    rejection_code: str = "PATCH_REJECTED"
    rationale: str = "stub"
    feedback: str = "stub"
    audit: dict[str, Any] = field(default_factory=dict)
    candidate_text: str | None = None
    candidate_bundle: Any = None


class _StubServices:
    """只提供 Debug Gate / Patch 节点真正用到的接缝；其余一律不实现。"""

    def __init__(self, *, store: ArtifactStore, profile, result: StageResultV2,
                 manifest_ref: ArtifactRef, rtl_ref: ArtifactRef) -> None:
        self.run_id = RUN_ID
        self.design = profile.design
        self.profile = profile
        self.store = store
        self.options = WorkflowOptionsV2()
        self._result = result
        self._manifest_ref = manifest_ref
        self._rtl_ref = rtl_ref
        self.repair_calls: list[dict[str, Any]] = []
        self._report = store.put_json(
            run_id=RUN_ID, name="stage_report", payload={"stub": True}, kind=ArtifactKind.REPORT,
        )

    # --- gate 用到的接缝
    def latest(self, history, stage):  # noqa: ANN001 - 与生产签名一致
        return history[0]

    def read_stage(self, record):  # noqa: ANN001
        return self._result, record

    def validate_simulation_stage(self, result, *, visibility, manifest, require_passed=True, reuse=False):
        return None

    def verify_manifest(self, ref):  # noqa: ANN001
        return None

    def golden_control(self, ref):  # noqa: ANN001
        return ControlRun(ran=True, passed=True)

    # --- patch 节点用到的接缝
    def bundle_for(self, ref):  # noqa: ANN001
        return None

    def read_specification(self, ref):  # noqa: ANN001
        return {"stub": "spec"}

    def read_rtl(self, ref):  # noqa: ANN001
        return "// stub rtl\n"

    @property
    def rtl_name(self) -> str:
        return f"{self.design}.sv"

    @property
    def debugger(self):  # noqa: ANN201
        return self

    def repair(self, **kwargs: Any) -> _Outcome:
        self.repair_calls.append(kwargs)
        return _Outcome()

    def candidate_artifacts(self, ref):  # noqa: ANN001
        return (ref,)

    def record(self, result, detail):  # noqa: ANN001
        return StageRecordV2(
            stage=result.stage, status=result.status, attempt=result.attempt,
            rtl_checksum=result.rtl_checksum, bundle_digest=result.bundle_digest,
            report=self._report,
        )


def test_debug_gate_and_patch_node_pass_every_failing_suite_to_debugger(
    store: ArtifactStore, profile
) -> None:
    """真实链路：Gate 收集全部失败 suite → 上下文 → 渲染 → debugger.repair()。"""
    evidence = _evidence(store, [
        _suite(store, suite="enhanced", failures=2, trace=_trace_payload(3, failure_cycle=5)),
        _suite(store, suite="legacy", failures=1, window=_window_payload(2)),
    ])
    rtl_ref = store.put_file(
        run_id=RUN_ID, name="fifo_rtl", source=REPO_ROOT / "examples/fifo/rtl/fifo.sv",
        kind=ArtifactKind.RTL,
    )
    manifest_ref = store.put_json(
        run_id=RUN_ID, name="dependency_manifest", payload={"stub": True}, kind=ArtifactKind.REPORT,
    )
    result = StageResultV2(
        stage="visible", status="FAILED", attempt=0, rtl_checksum=rtl_ref.checksum,
        simulation=evidence,
    )
    services = _StubServices(
        store=store, profile=profile, result=result, manifest_ref=manifest_ref, rtl_ref=rtl_ref,
    )
    history = [StageRecordV2(
        stage="visible", status="FAILED", attempt=0, rtl_checksum=rtl_ref.checksum,
        report=services._report,
    )]
    gate = make_debug_gate_node(services)
    update = gate({
        "attempt": 0, "history": history, "dependency_manifest": manifest_ref, "rtl": rtl_ref,
    })

    assert update["debug_next_action"] == "retry"
    context = DebugContextV2.model_validate_json(store.read_bytes(update["debug_context"]))
    assert [suite.suite for suite in context.suites] == ["enhanced", "legacy"]

    patch = make_debug_patch_node(services)
    patch({
        "attempt": 0, "debug_context": update["debug_context"],
        "specification": manifest_ref, "rtl": rtl_ref,
    })

    assert len(services.repair_calls) == 1
    report = services.repair_calls[0]["failure_report"]
    assert "失败 suite enhanced（原始顺序 #0）" in report
    assert "失败 suite legacy（原始顺序 #1）" in report
    assert "失败周期位于 cycle=5（测试侧序号，未映射到波形时间）" in report
    assert "失败采样位于 cycle=2" in report


# ------------------------------------------------- 授权修补 1~5 + 用例缺失型失败


def test_non_anchor_contract_violation_degrades_without_blocking(
    store: ArtifactStore, profile
) -> None:
    """修补 1：非锚点 suite 的证据契约违规降级为 rejected，不牵连其他 suite。"""
    evidence = _evidence(store, [
        _suite(store, suite="anchor", trace=_trace_payload(2)),
        _suite(store, suite="bad_window", window=_window_payload(1, failure_kind="ASSERTION")),
    ])
    context = _context(store, profile, evidence)

    anchor, bad = context.suites
    assert anchor.trace_state == "provided"
    assert bad.window_state == "rejected"
    assert bad.signal_window == () and bad.failure_window is not None
    rendered = render_debug_context(context)
    assert "失败窗口（FailureWindow 契约）：已归档但契约不合法，拒绝作为调试输入（详见备注）。" in rendered
    assert "失败窗口契约不合法，拒绝作为调试输入" in rendered


def test_anchor_contract_violation_still_fails_closed(store: ArtifactStore, profile) -> None:
    """修补 1：锚点 suite 的契约违规仍然 fail-closed（既有安全边界不放松）。"""
    evidence = _evidence(store, [
        _suite(store, suite="anchor", window=_window_payload(1, failure_kind="ASSERTION")),
        _suite(store, suite="other", trace=_trace_payload(2)),
    ])
    with pytest.raises(StateContractError):
        _context(store, profile, evidence)


def test_failed_tests_truncation_is_declared(store: ArtifactStore, profile) -> None:
    """修补 2：失败用例超过 64 条时显式声明 原始/提供/省略 与 results.xml 引用。"""
    evidence = _evidence(store, [
        _suite(store, suite="many", tests=80, failures=80, failed_cases=80),
    ])
    context = _context(store, profile, evidence)

    suite = context.suites[0]
    assert len(suite.failed_tests) == 64
    assert suite.failed_tests_total == 80
    rendered = render_debug_context(context)
    assert "失败用例截断：原始 80 条，提供 64 条，省略 16 条" in rendered
    assert suite.results_xml.uri in rendered


def test_excluded_suites_are_observable(store: ArtifactStore, profile) -> None:
    """修补 3：超时 / 通过 / 用例缺失 / 跳过 / 退出码 五类排除原因都可观测。"""
    evidence = _evidence(store, [
        _suite(store, suite="anchor", trace=_trace_payload(1)),
        _suite(store, suite="timed_out", failures=1, timed_out=True),
        _suite(store, suite="passed", failures=0),
        _suite(store, suite="missing", tests=5, expected_tests=6, failures=0),
        _suite(store, suite="skipped", failures=0, skipped=2),
        _suite(store, suite="exit_code", failures=0, exit_code=3),
    ])
    context = _context(store, profile, evidence)

    assert [item.suite for item in context.suites] == ["anchor"]
    assert {item.suite: item.reason for item in context.excluded} == {
        "timed_out": "timed_out",
        "passed": "passed",
        "missing": "missing_testcases",
        "skipped": "skipped",
        "exit_code": "exit_code",
    }
    rendered = render_debug_context(context)
    assert "未进入详细证据的 suite：5 个（不作为修复锚点）" in rendered
    assert "排除原因=用例缺失（tests≠expected_tests）" in rendered
    assert "排除原因=超时（证据不可信，不进详细证据）" in rendered


def test_missing_testcase_failure_is_visible_but_never_anchor(
    store: ArtifactStore, profile
) -> None:
    """用例缺失型失败：可见但不作锚点；全部 suite 都无失败用例时仍然 fail-closed。"""
    evidence = _evidence(store, [
        _suite(store, suite="anchor", failures=1, trace=_trace_payload(1)),
        _suite(store, suite="missing", tests=5, expected_tests=6, failures=0),
    ])
    context = _context(store, profile, evidence)

    assert [item.suite for item in context.suites] == ["anchor"]
    assert context.excluded[0].suite == "missing"
    assert context.excluded[0].reason == "missing_testcases"

    only_missing = _evidence(store, [
        _suite(store, suite="missing_only", tests=5, expected_tests=6, failures=0),
    ])
    with pytest.raises(StateContractError):
        _context(store, profile, only_missing)


def test_typed_states_are_consistent_and_legacy_still_derives(
    store: ArtifactStore, profile
) -> None:
    """修补 4：类型化状态与引用/记录一致；旧 Artifact（无 state）仍可解析并推导。"""
    evidence = _evidence(store, [
        _suite(store, suite="provided", window=_window_payload(1), trace=_trace_payload(2)),
        _suite(store, suite="invalid", window_error="FAILURE_WINDOW_INVALID"),
    ])
    context = _context(store, profile, evidence)

    good, bad = context.suites
    assert (good.window_state, good.trace_state) == ("provided", "provided")
    assert (bad.window_state, bad.trace_state) == ("invalid", "absent")

    stripped = context.model_dump(mode="json")
    stripped["suites"] = []
    stripped.pop("excluded", None)
    stripped.pop("overall_counts", None)
    restored = DebugContextV2.model_validate(stripped)
    assert restored.suites == ()
    # 旧上下文没有 state 字段，渲染按引用与记录推导，结论不变。
    assert "失败窗口（FailureWindow 契约）：可用" in render_debug_context(restored)


def test_position_and_identity_invariants(store: ArtifactStore, profile) -> None:
    """修补 5：position 严格递增、不与 excluded 冲突；身份缺失只允许 position=0。"""
    evidence = _evidence(store, [
        _suite(store, suite="a", trace=_trace_payload(1)),
        _suite(store, suite="b", trace=_trace_payload(1)),
    ])
    payload = _context(store, profile, evidence).model_dump(mode="json")

    reordered = json.loads(json.dumps(payload))
    reordered["suites"][0]["position"], reordered["suites"][1]["position"] = 1, 0
    with pytest.raises(ValidationError):
        DebugContextV2.model_validate(reordered)

    duplicated = json.loads(json.dumps(payload))
    duplicated["suites"][1]["position"] = 0
    with pytest.raises(ValidationError):
        DebugContextV2.model_validate(duplicated)

    overlapping = json.loads(json.dumps(payload))
    overlapping["excluded"] = [{
        "suite": "c", "position": 0, "tests": 1, "expected_tests": 1,
        "failures": 0, "skipped": 0, "timed_out": False, "exit_code": 0, "reason": "passed",
    }]
    with pytest.raises(ValidationError):
        DebugContextV2.model_validate(overlapping)

    anonymous = json.loads(json.dumps(payload))
    anonymous["suites"][1]["suite"] = None
    with pytest.raises(ValidationError):
        DebugContextV2.model_validate(anonymous)
