"""v2 结构化调试上下文（含波形接线）的单元测试定义。

全部使用真实 ``ArtifactStore`` 与真实 ``FailureWindow`` 校验，但不启动任何工具：

* 窗口内容按注册表 ``public_signals`` 过滤，未登记内部信号不出现；
* 隐藏运行、可见性错配、类别错配、内容被篡改都 fail-closed；
* 波形只登记"采集到没有 + checksum"，渲染文本明确声明不解析波形；
* 计数与失败用例来自构造的 results.xml 文本，仅用于断言渲染边界。
"""
from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.errors import ConfigurationError, StateContractError
from app.models.diagnostics import FailedTest
from app.models.enums import ArtifactKind
from app.runtime.workspace import repository_root
from app.storage.artifact_store import ArtifactStore
from app.workflow.v2.context import (
    DebugContextV2,
    WaveformEvidence,
    build_debug_context,
    render_debug_context,
)
from app.workflow.v2.registry import get_design_profile
from app.workflow.v2.schemas import SimulationEvidenceV2

ROOT = repository_root()
DESIGN = "fifo"
RUN = "v2-ctx-0001"
CHECKSUM = "sha256:" + "0" * 64


def _results_xml(tests: int, failures: int) -> str:
    cases = []
    for index in range(tests):
        if index < failures:
            cases.append(
                f'<testcase name="t{index}"><failure message="mismatch {index}"/></testcase>'
            )
        else:
            cases.append(f'<testcase name="t{index}"/>')
    return (
        f'<testsuite tests="{tests}" failures="{failures}" errors="0" skipped="0">'
        + "".join(cases)
        + "</testsuite>"
    )


def _profile():
    return get_design_profile(DESIGN, root=ROOT)


def _store(tmp_path: Path) -> ArtifactStore:
    return ArtifactStore(tmp_path / "artifacts")


def _evidence(
    store: ArtifactStore,
    *,
    run_id: str = RUN,
    failures: int = 1,
    window=None,
    waveform=None,
) -> SimulationEvidenceV2:
    results = store.put_text(
        run_id=run_id,
        name="ctx_results",
        text=_results_xml(7, failures),
        kind=ArtifactKind.RESULTS_XML,
        media_type="application/xml",
        filename="results.xml",
    )
    execution = store.put_json(
        run_id=run_id,
        name="ctx_execution",
        payload={"command": "fake", "exit_code": 0},
        kind=ArtifactKind.REPORT,
        filename="execution.json",
    )
    return SimulationEvidenceV2(
        results_xml=results,
        execution=execution,
        tests=7,
        failures=failures,
        skipped=0,
        expected_tests=7,
        exit_code=0,
        timed_out=False,
        failure_window=window,
        waveform=waveform,
    )


def _window(
    store: ArtifactStore,
    *,
    run_id: str = RUN,
    visibility: str = "visible",
    failure_kind: str = "SIMULATION_MISMATCH",
    signals: dict[str, int | None] | None = None,
    cycles: tuple[int, ...] = (12, 13, 14),
):
    values = signals if signals is not None else {
        "clk": 1, "rst": 0, "wr_en": 1, "din": 5, "count": 3, "internal_state": 1,
    }
    payload = {
        "schema_version": 1,
        "visibility": visibility,
        "source": "test_recorder",
        "failure_kind": failure_kind,
        "samples": [
            {"cycle": cycle, "domain": "main", "signals": dict(values)} for cycle in cycles
        ],
        "failure_cycle": cycles[-1],
    }
    return store.put_json(
        run_id=run_id,
        name="ctx_window",
        payload=payload,
        kind=ArtifactKind.REPORT,
        filename="failure_context.json",
    )


def _waveform(store: ArtifactStore, *, run_id: str = RUN):
    return store.put_bytes(
        run_id=run_id,
        name="ctx_waveform",
        data=b"$timescale 1ns $end\n$enddefinitions $end\n",
        kind=ArtifactKind.WAVEFORM,
        media_type="application/vcd",
        filename="dump.vcd",
    )


def _failed_tests() -> tuple[FailedTest, ...]:
    return (FailedTest(name="t0", message_head="mismatch 0"),)


def test_context_filters_to_registered_public_signals(tmp_path: Path) -> None:
    store = _store(tmp_path)
    evidence = _evidence(store, window=_window(store))

    context = build_debug_context(
        profile=_profile(),
        store=store,
        evidence=evidence,
        visibility="visible",
        attempt=0,
        rtl_checksum=CHECKSUM,
        failed_tests=_failed_tests(),
        attribution="可见测试失败，golden 对照通过",
    )

    assert context.schema_version == 2
    assert len(context.signal_window) == 3
    assert context.failure_cycle == 14
    for sample in context.signal_window:
        assert "internal_state" not in sample.signals
        assert {"clk", "rst", "wr_en", "din", "count"} <= set(sample.signals)
    text = render_debug_context(context)
    assert "失败窗口" in text and "internal_state" not in text
    assert "cycle | clk" in text
    assert "失败采样位于 cycle=14" in text
    assert "波形：未采集" in text


def test_hidden_run_never_builds_context(tmp_path: Path) -> None:
    store = _store(tmp_path)
    evidence = _evidence(store, window=_window(store, visibility="hidden"))

    with pytest.raises(ConfigurationError):
        build_debug_context(
            profile=_profile(),
            store=store,
            evidence=evidence,
            visibility="hidden",
            attempt=0,
            rtl_checksum=CHECKSUM,
            failed_tests=_failed_tests(),
        )


def test_window_visibility_must_match_run(tmp_path: Path) -> None:
    store = _store(tmp_path)
    evidence = _evidence(store, window=_window(store, visibility="hidden"))

    with pytest.raises(StateContractError):
        build_debug_context(
            profile=_profile(),
            store=store,
            evidence=evidence,
            visibility="visible",
            attempt=0,
            rtl_checksum=CHECKSUM,
            failed_tests=_failed_tests(),
        )


def test_window_category_must_match_simulation_failure(tmp_path: Path) -> None:
    store = _store(tmp_path)
    evidence = _evidence(store, window=_window(store, failure_kind="ASSERTION"))

    with pytest.raises(StateContractError):
        build_debug_context(
            profile=_profile(),
            store=store,
            evidence=evidence,
            visibility="visible",
            attempt=0,
            rtl_checksum=CHECKSUM,
            failed_tests=_failed_tests(),
        )


def test_unparsable_window_is_rejected(tmp_path: Path) -> None:
    store = _store(tmp_path)
    bad = store.put_text(
        run_id=RUN,
        name="ctx_bad_window",
        text='{"schema_version": 99}',
        kind=ArtifactKind.REPORT,
        filename="failure_context.json",
    )
    evidence = _evidence(store, window=bad)

    with pytest.raises(StateContractError):
        build_debug_context(
            profile=_profile(),
            store=store,
            evidence=evidence,
            visibility="visible",
            attempt=0,
            rtl_checksum=CHECKSUM,
            failed_tests=_failed_tests(),
        )


def test_window_without_public_signals_is_dropped(tmp_path: Path) -> None:
    store = _store(tmp_path)
    evidence = _evidence(store, window=_window(store, signals={"internal_state": 1}))

    context = build_debug_context(
        profile=_profile(),
        store=store,
        evidence=evidence,
        visibility="visible",
        attempt=0,
        rtl_checksum=CHECKSUM,
        failed_tests=_failed_tests(),
    )

    assert context.signal_window == ()
    assert context.failure_cycle is None
    assert context.failure_window is not None
    assert "没有任何已登记公开信号" in render_debug_context(context)


def test_waveform_is_registered_but_never_parsed(tmp_path: Path) -> None:
    store = _store(tmp_path)
    waveform = _waveform(store)
    evidence = _evidence(store, waveform=waveform)

    context = build_debug_context(
        profile=_profile(),
        store=store,
        evidence=evidence,
        visibility="visible",
        attempt=1,
        rtl_checksum=CHECKSUM,
        failed_tests=_failed_tests(),
    )

    assert context.waveform.available is True
    assert context.waveform.format == "vcd"
    assert context.waveform.artifact == waveform
    text = render_debug_context(context)
    assert "已采集 vcd" in text
    assert "不解析波形内容" in text
    assert str(tmp_path) not in text


def test_evidence_rejects_cross_run_window(tmp_path: Path) -> None:
    store = _store(tmp_path)
    foreign = _window(store, run_id="v2-ctx-other")

    with pytest.raises(ValidationError):
        _evidence(store, window=foreign)


def test_evidence_rejects_window_of_wrong_kind(tmp_path: Path) -> None:
    store = _store(tmp_path)
    log = store.put_text(
        run_id=RUN, name="ctx_log", text="log\n", kind=ArtifactKind.LOG, filename="a.log"
    )

    with pytest.raises(ValidationError):
        _evidence(store, window=log)


def test_waveform_evidence_requires_waveform_artifact(tmp_path: Path) -> None:
    store = _store(tmp_path)
    report = store.put_json(
        run_id=RUN, name="ctx_report", payload={"k": 1}, kind=ArtifactKind.REPORT,
        filename="r.json",
    )

    with pytest.raises(ValidationError):
        WaveformEvidence(available=True, artifact=report, format="vcd")


def test_render_is_bounded(tmp_path: Path) -> None:
    store = _store(tmp_path)
    evidence = _evidence(store, window=_window(store))
    context = build_debug_context(
        profile=_profile(),
        store=store,
        evidence=evidence,
        visibility="visible",
        attempt=0,
        rtl_checksum=CHECKSUM,
        failed_tests=_failed_tests(),
    )

    assert len(render_debug_context(context, total_chars=80)) <= 80


def test_context_model_rejects_hidden_visibility() -> None:
    with pytest.raises(ValidationError):
        DebugContextV2(
            design=DESIGN,
            visibility="hidden",
            attempt=0,
            rtl_checksum=CHECKSUM,
            verdict="FAIL",
            failure_kind="SIMULATION_MISMATCH",
            counts={"tests": 7, "failures": 1, "skipped": 0},
            results_xml=_dummy_results(),
            execution=_dummy_report(),
        )


def _dummy_results():
    return _dummy_ref(ArtifactKind.RESULTS_XML, "results.xml")


def _dummy_report():
    return _dummy_ref(ArtifactKind.REPORT, "execution.json")


def _dummy_ref(kind: ArtifactKind, filename: str):
    from app.models.artifacts import ArtifactRef

    return ArtifactRef(
        run_id=RUN,
        name="ctx_dummy",
        version=1,
        filename=filename,
        checksum=CHECKSUM,
        size_bytes=10,
        media_type="application/octet-stream",
        kind=kind,
    )
