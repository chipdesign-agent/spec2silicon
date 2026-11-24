"""v2 阶段级续跑的纯契约测试：不起工作流、不碰磁盘。

覆盖三件事：

* ``resumed_required_stages`` 只把入口及其后算进本次交付门禁，入口之前的
  证据属于 base run；
* 续跑请求必须引用 base run 的规格 Artifact，且入口只允许三个枚举值；
* ``ResumedFromV2`` 的溯源一致性：base 报告必须属于声明的 base run，
  只有 design 入口允许改写 RTL（改了就得重跑 lint）。
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.api.v2.schemas import V2RerunRequest
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.workflow.v2.schemas import (
    ArtifactRTLInput,
    ResumedFromV2,
    ResumeRequestV2,
    WorkflowOptionsV2,
    WorkflowRequestV2,
    resumed_required_stages,
)

_DIGEST = "sha256:" + "a" * 64


def _ref(
    kind: ArtifactKind,
    name: str,
    *,
    digest: str = _DIGEST,
    run_id: str = "v2-base",
) -> ArtifactRef:
    return ArtifactRef(
        run_id=run_id,
        name=name,
        version=1,
        filename="fifo.sv" if kind is ArtifactKind.RTL else "x.json",
        checksum=digest,
        size_bytes=16,
        media_type="text/plain",
        kind=kind,
    )


def _request(**overrides: object) -> WorkflowRequestV2:
    payload: dict[str, object] = {
        "design": "fifo",
        "requirement": "沿用 base run 的规格与候选 RTL，只重跑仿真阶段",
        "rtl": ArtifactRTLInput(artifact=_ref(ArtifactKind.RTL, "fifo_rtl")),
        "spec_source": "artifact",
        "spec_artifact": _ref(ArtifactKind.SPEC, "fifo_spec"),
    }
    payload.update(overrides)
    return WorkflowRequestV2.model_validate(payload)


def _resumed(
    *,
    stage: str = "verify",
    overridden: bool = False,
    base_run_id: str = "v2-base",
    base_report_run: str = "v2-base",
    kind: ArtifactKind = ArtifactKind.REPORT,
) -> ResumedFromV2:
    return ResumedFromV2(
        base_run_id=base_run_id,
        stage=stage,  # type: ignore[arg-type]
        base_report=_ref(kind, "fifo_v2_report", run_id=base_report_run),
        base_rtl_checksum=_DIGEST,
        rtl_overridden=overridden,
    )


# --------------------------------------------------------------- 交付门禁收窄


@pytest.mark.parametrize(
    ("stage", "options", "expected"),
    [
        ("design", WorkflowOptionsV2(), ("design", "lint", "visible", "hidden")),
        ("verify", WorkflowOptionsV2(), ("visible", "hidden")),
        ("eda", WorkflowOptionsV2(), ()),
        ("design", WorkflowOptionsV2(coverage=True), ("design", "lint", "visible", "hidden", "coverage")),
        ("verify", WorkflowOptionsV2(coverage=True), ("visible", "hidden", "coverage")),
        ("eda", WorkflowOptionsV2(coverage=True), ("coverage",)),
    ],
)
def test_required_stages_narrow_to_entry_and_later(
    stage: str, options: WorkflowOptionsV2, expected: tuple[str, ...]
) -> None:
    assert resumed_required_stages(options, stage) == expected  # type: ignore[arg-type]


def test_entry_stage_never_includes_spec() -> None:
    """规格永远来自 base run，不能被当成本次实跑的阶段。"""
    for stage in ("design", "verify", "eda"):
        assert "spec" not in resumed_required_stages(
            WorkflowOptionsV2(coverage=True), stage  # type: ignore[arg-type]
        )


# --------------------------------------------------------------- 请求约束


def test_resume_requires_base_spec_artifact() -> None:
    """续跑却只给 registered 规格：没有任何 base 规格可引用，必须拒绝。"""
    with pytest.raises(ValidationError):
        _request(
            spec_source="registered",
            spec_artifact=None,
            resume=ResumeRequestV2(base_run_id="v2-base", stage="verify"),
        )


def test_resume_rejects_registered_spec_source() -> None:
    """即便带了规格 Artifact，spec_source 不是 artifact 也不允许续跑。"""
    with pytest.raises(ValidationError):
        _request(
            spec_source="llm",
            resume=ResumeRequestV2(base_run_id="v2-base", stage="design"),
        )


def test_resume_accepts_base_spec_and_rtl() -> None:
    request = _request(resume=ResumeRequestV2(base_run_id="v2-base", stage="verify"))
    assert request.resume is not None
    assert request.resume.stage == "verify"
    assert request.spec_artifact is not None


def test_resume_rejects_path_like_base_run_id() -> None:
    with pytest.raises(ValidationError):
        ResumeRequestV2(base_run_id="../escape", stage="design")


# --------------------------------------------------------------- 溯源一致性


def test_rtl_override_is_only_legal_at_design_entry() -> None:
    assert _resumed(stage="design", overridden=True).rtl_overridden is True
    assert _resumed(stage="verify").rtl_overridden is False
    with pytest.raises(ValidationError):
        _resumed(stage="verify", overridden=True)


def test_base_report_must_belong_to_the_declared_run() -> None:
    with pytest.raises(ValidationError):
        _resumed(base_report_run="v2-other")
    with pytest.raises(ValidationError):
        _resumed(kind=ArtifactKind.LOG)


def test_rerun_payload_exposes_only_entry_stage_and_optional_inputs() -> None:
    payload = V2RerunRequest(stage="eda")
    assert payload.rtl is None and payload.options is None
    assert payload.eda_stages is None
    with pytest.raises(ValidationError):
        V2RerunRequest(stage="spec")  # type: ignore[arg-type]


# --------------------------------------------------------------- EDA 阶段收窄


def test_eda_entry_can_narrow_the_tool_stage_set() -> None:
    """eda 入口只重跑 coverage：门禁收窄到该阶段，但仍要真实跑过。"""
    options = WorkflowOptionsV2(coverage=True, synth=True)
    assert resumed_required_stages(options, "eda") == ("coverage", "synth")
    assert resumed_required_stages(options, "eda", ("coverage",)) == ("coverage",)
    # 顺序固定按 EDA_STAGES 归一，客户端给的顺序不影响执行顺序。
    assert resumed_required_stages(options, "eda", ("synth", "coverage")) == (
        "coverage",
        "synth",
    )


def test_resume_request_rejects_bad_narrowing() -> None:
    assert ResumeRequestV2(
        base_run_id="v2-base", stage="eda", eda_stages=("coverage",)
    ).eda_stages == ("coverage",)
    with pytest.raises(ValidationError):
        ResumeRequestV2(base_run_id="v2-base", stage="verify", eda_stages=("coverage",))
    with pytest.raises(ValidationError):
        ResumeRequestV2(base_run_id="v2-base", stage="eda", eda_stages=())
    with pytest.raises(ValidationError):
        ResumeRequestV2(
            base_run_id="v2-base", stage="eda", eda_stages=("coverage", "coverage")
        )
    with pytest.raises(ValidationError):
        ResumeRequestV2(base_run_id="v2-base", stage="eda", eda_stages=("spec",))  # type: ignore[arg-type]


def test_resumed_from_records_the_narrowed_stage_set() -> None:
    assert _resumed(stage="eda").eda_stages is None
    resumed = ResumedFromV2(
        base_run_id="v2-base",
        stage="eda",
        base_report=_ref(ArtifactKind.REPORT, "fifo_v2_report"),
        base_rtl_checksum=_DIGEST,
        rtl_overridden=False,
        eda_stages=("coverage",),
    )
    assert resumed.eda_stages == ("coverage",)
    with pytest.raises(ValidationError):
        ResumedFromV2(
            base_run_id="v2-base",
            stage="verify",
            base_report=_ref(ArtifactKind.REPORT, "fifo_v2_report"),
            base_rtl_checksum=_DIGEST,
            rtl_overridden=False,
            eda_stages=("coverage",),
        )


def test_rerun_payload_accepts_eda_stages() -> None:
    payload = V2RerunRequest(stage="eda", eda_stages=["coverage"])
    assert payload.eda_stages == ("coverage",)
    with pytest.raises(ValidationError):
        V2RerunRequest(stage="verify", eda_stages=["coverage"])
