"""证据四态与历史兼容性：把真实仿真**无法自然产生**的状态钉死。

与 ``tests/integration/test_failure_evidence_split.py`` 的分工：那份文件用真实
Verilator + cocotb 证明生产者按各自契约落盘、消费者拿到两份证据；本文件补齐只有
手工构造才能出现的三态——**文件已写出但判读失败**、**已归档但过滤后无可用信号**、
**改造前的历史 Artifact 仍然读得回来**。

这里不用假模型：文件由生产模型序列化（``FailureWindow`` / ``CycleTrace``），入库走真实
``ArtifactStore``，读取走真实 ``app.workflow.v2.context.build_debug_context`` 与
``render_debug_context``。唯一被人工准备的是"非法内容"本身——生产写入路径会先校验再
落盘，正常仿真永远产不出非法文件（这正是要求 7 需要显式覆盖的原因）。

要求 13 的另一半（两个 ``SimulationEvidenceV2`` 定义必须同代）也在这里守住：
写侧与读侧都是 ``extra="forbid"``，任何一侧漏字段都会让新报告"存进去读不回来"。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.errors import StateContractError
from app.models.enums import ArtifactKind
from app.models.workflow_report_v2 import SimulationEvidenceV2 as ReadSideEvidence
from app.models.workflow_report_v2 import WorkflowReportV2
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.cycle_trace import CYCLE_TRACE_FILENAME, CycleRecord, CycleTrace
from app.tools.eda.failure_window import FailureWindow, SignalSample
from app.verification.registry import get_design_profile
from app.workflow.v2.context import build_debug_context, render_debug_context
from app.workflow.v2.schemas import SimulationEvidenceV2 as WriteSideEvidence

REPO_ROOT = Path(__file__).resolve().parents[2]
RUN_ID = "unit-evidence-split"
#: 改造前那份真实报告的 Artifact 落点（只读；不存在时相关用例跳过，不伪造数据）。
HISTORICAL_REPORT = (
    REPO_ROOT / "artifacts/v2-20261123T031902Z-1961ef7a/fifo_v2_report/v0001/workflow_report.json"
)

WINDOW_FILENAME = "failure_context.json"


@pytest.fixture()
def store(tmp_path: Path) -> ArtifactStore:
    return ArtifactStore(tmp_path / "artifacts")


@pytest.fixture()
def profile():
    return get_design_profile("fifo", root=REPO_ROOT, verification_package="legacy")


def _base_evidence(store: ArtifactStore, **overrides: object) -> WriteSideEvidence:
    """用真实入库的最小 Artifact 组构造阶段证据。"""
    xml = store.put_bytes(
        run_id=RUN_ID, name="fifo_results", data=b"<testsuites/>",
        kind=ArtifactKind.RESULTS_XML, filename="results.xml", media_type="application/xml",
    )
    execution = store.put_json(
        run_id=RUN_ID, name="fifo_execution", payload={"exit_code": 0}, kind=ArtifactKind.REPORT,
    )
    payload: dict[str, object] = {
        "results_xml": xml,
        "execution": execution,
        "tests": 6,
        "failures": 5,
        "skipped": 0,
        "expected_tests": 6,
        "exit_code": 0,
        "timed_out": False,
    }
    payload.update(overrides)
    return WriteSideEvidence.model_validate(payload)


def _window(*, visibility: str = "visible", cycles: tuple[int, ...] = (0, 1)) -> FailureWindow:
    return FailureWindow(
        visibility=visibility,  # type: ignore[arg-type]
        failure_kind="SIMULATION_MISMATCH",
        samples=tuple(
            SignalSample(cycle=cycle, domain="main", signals={"dout": cycle, "full": 0, "empty": 0})
            for cycle in cycles
        ),
        failure_cycle=cycles[-1],
    )


def _trace(*, visibility: str = "visible", cycles: tuple[CycleRecord, ...] | None = None) -> CycleTrace:
    records = cycles if cycles is not None else (
        CycleRecord(cycle=1, inputs={"wr_en": 1, "rd_en": 0, "din": 3}, observed={"full": 0, "empty": 0}),
        CycleRecord(cycle=8, inputs={"wr_en": 1, "rd_en": 0, "din": 4}, observed={"full": 1, "empty": 0}),
    )
    return CycleTrace(
        schema_version=2, source="cycle_bench", visibility=visibility,  # type: ignore[arg-type]
        cycles=records, failure_cycle=records[-1].cycle,
    )


def _put_window(store: ArtifactStore, window: FailureWindow) -> object:
    return store.put_json(
        run_id=RUN_ID, name="fifo_signal_window", kind=ArtifactKind.REPORT,
        payload=window.model_dump(mode="json"), filename=WINDOW_FILENAME,
    )


def _put_trace(store: ArtifactStore, trace: CycleTrace) -> object:
    return store.put_json(
        run_id=RUN_ID, name="fifo_cycle_trace", kind=ArtifactKind.REPORT,
        payload=trace.model_dump(mode="json"), filename=CYCLE_TRACE_FILENAME,
    )


def _context(store: ArtifactStore, profile, evidence: WriteSideEvidence):
    return build_debug_context(
        profile=profile, store=store, evidence=evidence, visibility="visible",
        attempt=0, rtl_checksum="sha256:" + "a" * 64, failed_tests=(),
    )


# --------------------------------------------------------------- 四态口径


def test_both_absent_states_are_named_per_contract(store: ArtifactStore, profile) -> None:
    """未生成：两份证据各自说明"本次运行未写出各自文件"，不合并成一句。"""
    context = _context(store, profile, _base_evidence(store))

    assert context.failure_window is None and context.cycle_trace is None
    assert context.signal_window == () and context.cycle_window == ()
    assert any("failure_context.json" in note for note in context.notes)
    assert any("cycle_trace.json" in note for note in context.notes)
    rendered = render_debug_context(context)
    assert "失败窗口（FailureWindow 契约）：不可用；不代表周期轨迹也不存在。" in rendered
    assert "周期轨迹（CycleTrace 契约）：不可用；不代表失败窗口也不存在。" in rendered


def test_invalid_evidence_is_not_reported_as_absent(store: ArtifactStore, profile) -> None:
    """要求 7/10：判读失败必须说成"已写出但判读失败"，不得退回"未写出"。

    这正是 Stage A 钉死的假陈述路径：runner 读不懂文件时引用变空，旧版 v2 只能报
    "本次运行未写出"，等于把已经产出的失败现场说成不存在。
    """
    evidence = _base_evidence(
        store, failure_window_error="FAILURE_WINDOW_INVALID", cycle_trace_error="CYCLE_TRACE_INVALID"
    )
    context = _context(store, profile, evidence)

    rendered = render_debug_context(context)
    assert "FailureWindow 现场不可用：文件已写出但判读失败（FAILURE_WINDOW_INVALID）" in rendered
    assert "周期轨迹不可用：文件已写出但判读失败（CYCLE_TRACE_INVALID）" in rendered
    assert "本次运行未写出" not in rendered
    assert "未映射到波形时间" not in rendered  # 没有周期记录时不得凭空声明失败周期


def test_archived_trace_without_public_signals_stays_visible_as_archived(
    store: ArtifactStore, profile
) -> None:
    """已归档但未提供给 Debug：引用在、记录被公开信号过滤清空，口径必须区别于"没有"。"""
    private = CycleTrace(
        schema_version=2, source="cycle_bench", visibility="visible",
        cycles=(CycleRecord(cycle=3, inputs={"x_hidden_in": 1}, observed={"x_hidden_out": 0}),),
        failure_cycle=3,
    )
    ref = _put_trace(store, private)
    context = _context(store, profile, _base_evidence(store, cycle_trace=ref))

    assert context.cycle_trace is not None
    assert context.cycle_window == ()
    assert "周期轨迹没有任何已登记公开信号：记录已丢弃" in context.notes
    assert "周期轨迹（CycleTrace 契约）：已归档但无已登记公开信号，未进入上下文。" in (
        render_debug_context(context)
    )


def test_provided_trace_enters_debug_input(store: ArtifactStore, profile) -> None:
    """已提供给 Debug：inputs 与 observed 分别成列，未被合并或丢弃。"""
    ref = _put_trace(store, _trace())
    context = _context(store, profile, _base_evidence(store, cycle_trace=ref))

    assert context.cycle_trace is not None
    assert [record.cycle for record in context.cycle_window] == [1, 8]
    assert context.cycle_window[0].inputs == {"wr_en": 1, "rd_en": 0, "din": 3}
    assert context.cycle_window[0].observed == {"full": 0, "empty": 0}
    assert context.cycle_failure_cycle == 8
    assert context.failure_cycle is None
    assert "失败窗口（FailureWindow 契约）：不可用" in render_debug_context(context)


def test_both_contracts_provided_independently(store: ArtifactStore, profile) -> None:
    """两份证据同时提供：各自计数锚点互不覆盖（不同记录器的 cycle 坐标系不同）。"""
    window = _window(cycles=(0, 1))
    trace = _trace()
    context = _context(
        store, profile,
        _base_evidence(store, failure_window=_put_window(store, window), cycle_trace=_put_trace(store, trace)),
    )

    assert context.failure_cycle == window.failure_cycle == 1
    assert context.cycle_failure_cycle == trace.failure_cycle == 8
    assert len(context.signal_window) == 2 and len(context.cycle_window) == 2
    rendered = render_debug_context(context)
    assert "失败采样位于 cycle=1" in rendered
    assert "失败周期位于 cycle=8（测试侧序号，未映射到波形时间）" in rendered


def test_window_only_path_still_valid(store: ArtifactStore, profile) -> None:
    """要求 3/11：只有 FailureWindow 的老路径必须继续有效（曾经被新链路误否决）。"""
    context = _context(
        store, profile, _base_evidence(store, failure_window=_put_window(store, _window()))
    )

    assert context.failure_window is not None
    assert len(context.signal_window) == 2
    assert context.cycle_trace is None and context.cycle_window == ()
    assert context.cycle_failure_cycle is None


# ------------------------------------------------- 契约非法一律 fail-closed


@pytest.mark.parametrize(
    ("raw", "label"),
    [
        (b"not json at all", "非 JSON"),
        (b'{"schema_version": 1, "source": "test_recorder"}', "FailureWindow 冒充 CycleTrace"),
        (b'{"schema_version": 2}', "缺字段"),
        (b'{"schema_version": 2, "source": "cycle_bench", "visibility": "visible",'
         b' "cycles": [], "failure_cycle": 0}', "空周期"),
        (b'{"schema_version": 2, "source": "cycle_bench", "visibility": "visible",'
         b' "cycles": [{"cycle": 5, "inputs": {}, "observed": {}}], "failure_cycle": 4}', "锚点不一致"),
        (b'{"schema_version": 3, "source": "cycle_bench", "visibility": "visible",'
         b' "cycles": [{"cycle": 0, "inputs": {"a": 1}, "observed": {"b": 2}}], "failure_cycle": 0}',
         "未登记 schema_version"),
    ],
)
def test_illegal_cycle_trace_is_rejected_not_degraded(
    store: ArtifactStore, profile, raw: bytes, label: str
) -> None:
    """要求 2/7：非法周期轨迹必须显式报契约错误，绝不静默降级成"没有证据"。"""
    ref = store.put_bytes(
        run_id=RUN_ID, name="fifo_cycle_trace_bad", data=raw,
        kind=ArtifactKind.REPORT, filename=CYCLE_TRACE_FILENAME,
    )

    with pytest.raises(StateContractError):
        _context(store, profile, _base_evidence(store, cycle_trace=ref))


def test_mixed_states_do_not_cross_contaminate(store: ArtifactStore, profile) -> None:
    """要求 7：一份非法不得拖垮另一份——坏窗口 + 好轨迹时轨迹照常进入上下文。"""
    bad = store.put_bytes(
        run_id=RUN_ID, name="fifo_signal_window_bad", data=b'{"schema_version": 9}',
        kind=ArtifactKind.REPORT, filename=WINDOW_FILENAME,
    )
    with pytest.raises(StateContractError):
        _context(store, profile, _base_evidence(store, failure_window=bad, cycle_trace=None))

    good_only = _context(
        store, profile,
        _base_evidence(
            store, failure_window=None, failure_window_error="FAILURE_WINDOW_INVALID",
            cycle_trace=_put_trace(store, _trace()),
        ),
    )
    assert good_only.cycle_window and good_only.cycle_failure_cycle == 8
    assert good_only.failure_window is None and good_only.signal_window == ()


# ------------------------------------------------------------ 历史兼容性


#: 改造前 ``SimulationEvidenceV2`` 的完整键集合（取自真实历史报告，未增删字段）。
PRECHANGE_EVIDENCE = {
    "results_xml": {
        "run_id": RUN_ID, "name": "fifo_results", "version": 1, "filename": "results.xml",
        "checksum": "sha256:" + "1" * 64, "size_bytes": 4591,
        "media_type": "application/xml", "kind": "RESULTS_XML",
        "phase": None, "created_at": "2026-11-23T03:19:51.048908Z", "duplicate_of": None,
    },
    "execution": {
        "run_id": RUN_ID, "name": "fifo_execution", "version": 1, "filename": "execution.json",
        "checksum": "sha256:" + "2" * 64, "size_bytes": 17120,
        "media_type": "application/json", "kind": "REPORT",
        "phase": None, "created_at": "2026-11-23T03:19:51.170535Z", "duplicate_of": None,
    },
    "tests": 7, "failures": 0, "skipped": 0, "expected_tests": 7,
    "exit_code": 0, "timed_out": False, "suite": None,
    "test_ids": [], "expected_test_ids": [], "run_configuration": None,
    "verification_digest": None, "bundle_digest": None, "additional_suites": [],
    "functional_coverage": None, "functional": None,
    "failure_window": None, "waveform": None,
}


def test_prechange_evidence_payload_needs_no_migration() -> None:
    """要求 13：改造前的证据负载（无 cycle_* 键）在两侧模型里都直接可读。"""
    for model in (WriteSideEvidence, ReadSideEvidence):
        parsed = model.model_validate(json.loads(json.dumps(PRECHANGE_EVIDENCE)))
        assert parsed.cycle_trace is None
        assert parsed.cycle_trace_error is None
        assert parsed.failure_window_error is None
        # 再序列化一次仍可回读：历史报告不会因为新增可选字段而写坏。
        again = model.model_validate(parsed.model_dump(mode="json"))
        assert again == parsed


def test_write_and_read_side_evidence_models_stay_same_generation() -> None:
    """两份 ``SimulationEvidenceV2`` 必须同代：字段集合与附加校验口径一致。

    两侧都是 ``extra="forbid"``，只改一侧会让新报告存进去读不回来——这是本次修复
    最容易复发的回归点，因此用断言而不是注释来挡。
    """
    assert set(WriteSideEvidence.model_fields) == set(ReadSideEvidence.model_fields)
    for name, field in WriteSideEvidence.model_fields.items():
        other = ReadSideEvidence.model_fields[name]
        assert field.is_required() == other.is_required(), f"{name} 是否必填发生漂移"


@pytest.mark.skipif(not HISTORICAL_REPORT.is_file(), reason="本机没有历史报告 Artifact")
def test_real_historical_report_still_loads() -> None:
    """要求 13：直接读一份改造前真实产出的报告 Artifact，不迁移、不改写。"""
    payload = json.loads(HISTORICAL_REPORT.read_text(encoding="utf-8"))
    report = WorkflowReportV2.model_validate(payload)

    stages = [stage for stage in report.stages if stage.simulation is not None]
    assert stages, "历史报告里没有仿真证据，样本失效"
    for stage in stages:
        assert stage.simulation.cycle_trace is None
        assert stage.simulation.cycle_trace_error is None
    # 本用例只读；再确认一次磁盘内容仍可解析（未留下任何迁移痕迹）。
    assert json.loads(HISTORICAL_REPORT.read_text(encoding="utf-8")) == payload


@pytest.mark.skipif(not HISTORICAL_REPORT.is_file(), reason="本机没有历史报告 Artifact")
def test_historical_report_is_reexported_without_schema_bump() -> None:
    """历史报告重新导出仍是 schema 2，不出现迁移痕迹或新字段默认值污染。"""
    payload = json.loads(HISTORICAL_REPORT.read_text(encoding="utf-8"))
    report = WorkflowReportV2.model_validate(payload)
    dumped = report.model_dump(mode="json")

    assert dumped["schema_version"] == 2
    assert set(json.loads(json.dumps(dumped))) == set(payload)
    for stage_raw, stage in zip(payload["stages"], report.stages, strict=True):
        if "simulation" not in stage_raw or stage_raw["simulation"] is None:
            continue
        assert {"cycle_trace", "cycle_trace_error"} <= set(stage.simulation.model_dump())
