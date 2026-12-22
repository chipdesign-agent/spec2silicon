"""Verify 预检的领域判定单测：证据分栏、降级为 unknown、绝不建 Run。

存储语义（旁表写入、CAS、幂等）在 ``tests/integration/test_verification_plan_mysql.py``；
这里只注入 stub，专门盯住红线相关判定：
工具缺失/许可证不可用要说清楚，没探测过只能 unknown，配置与资源不一致要阻塞。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from app.errors import ConflictError, ResourceNotFoundError
from app.scheduling.models import ResourceLimits
from app.security.scope import ResourceScope
from app.verification.plan_models import PlanBindingRecord, PlanInputPin
from app.verification.preflight_service import (
    PreflightState,
    StageReadiness,
    VerificationPreflightService,
)
from app.verification.profile_models import (
    ProfileStatus,
    ProfileVersionRecord,
    SimulatorProfileRecord,
    SimulatorProfileSpec,
    VersionStatus,
    profile_head_digest,
    resolve_profile_spec,
)
from app.verification.profile_service import ProfileValidationReport
from app.verification.task_models import (
    VerificationPlanBody,
    VerificationPlanVersionRecord,
)
from app.verification.workflow_models import (
    COMPILER_VERSION,
    WorkflowGraph,
    WorkflowNode,
    WorkflowVersionRecord,
)

ACTOR = "user:preflight"
NOW = datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)
SCOPE = ResourceScope.workspace_scope("preflight", "chip", "w-1", ACTOR)
# StableId 只接受小写十六进制 32 位，所以这里用不同 hex 数字区分身份。
DESIGN = "d" * 32
TASK = "a" * 32
PLAN = "b" * 32
REVISION = "c" * 32
WVER = "e" * 32
PVER = "f" * 32
PROFILE = "1" * 32


def _spec(**overrides: object) -> SimulatorProfileSpec:
    base: dict[str, object] = {
        "catalogue_profile_id": "verilator",
        "hdl_standard": "systemverilog-2017",
        "trace_format": "vcd",
        "coverage": True,
        "stages": ["simulation", "lint", "coverage"],
        "resources": {"cpus": 2, "memory_mib": 4096, "timeout_s": 900},
    }
    base.update(overrides)
    return SimulatorProfileSpec.model_validate(base)


def _head(status: ProfileStatus = ProfileStatus.ACTIVE) -> SimulatorProfileRecord:
    checksum = profile_head_digest(
        name="sim-default", display_name="Sim Default", description="",
        status=status, default_version=1, head_version=1,
    )
    return SimulatorProfileRecord(
        profile_id=PROFILE, scope=SCOPE, name="sim-default", display_name="Sim Default",
        description="", status=status, default_version=1, head_version=1, version=1,
        checksum=checksum, created_by=ACTOR, created_at=NOW, updated_by=ACTOR, updated_at=NOW,
    )


def _version(
    spec: SimulatorProfileSpec | None = None,
    *,
    status: VersionStatus = VersionStatus.ACTIVE,
) -> ProfileVersionRecord:
    body = spec or _spec()
    resolved = resolve_profile_spec(body)
    return ProfileVersionRecord(
        profile_version_id=PVER, profile_id=PROFILE, scope=SCOPE, version=1, spec=body,
        simulator=resolved.simulator, hdl_standard=body.hdl_standard,
        capabilities=resolved.capabilities(), resources=resolved.resources_payload(),
        status=status, checksum=body.checksum, message="", created_by=ACTOR, created_at=NOW,
    )


def _report(availability: str) -> ProfileValidationReport:
    resolved = resolve_profile_spec(_spec())
    return ProfileValidationReport(
        valid=True, errors=(), warnings=(), simulator=resolved.simulator,
        local_runnable=resolved.local_runnable, catalogue_digest=resolved.catalogue_digest,
        availability=availability, clamped=resolved.clamped,
        capabilities=resolved.capabilities(), resources=resolved.resources_payload(),
    )


def _pin(**overrides: object) -> PlanInputPin:
    base: dict[str, object] = {
        "revision_id": REVISION,
        "workflow_version_id": WVER,
        "simulator_profile_version_id": PVER,
        "resources": {"cpus": 2, "memory_mib": 4096, "timeout_s": 900},
        "providers": [
            {"stage": "simulation", "backend": "local"},
            {"stage": "lint", "backend": "local"},
        ],
        "assets": {
            "files": [
                {"path": "tb/test_fifo.py", "role": "testbench",
                 "checksum": "sha256:" + "1" * 64, "size_bytes": 1200},
                {"path": "tb/model.py", "role": "reference_model",
                 "checksum": "sha256:" + "2" * 64, "size_bytes": 800},
            ],
            "expected_tests": 7,
        },
        "seed": 7,
    }
    base.update(overrides)
    return PlanInputPin.model_validate(base)


def _binding(pin: PlanInputPin) -> PlanBindingRecord:
    return PlanBindingRecord(
        plan_binding_id="2" * 32, scope=SCOPE, design_id=DESIGN, task_id=TASK,
        plan_version_id=PLAN, pin=pin, checksum=pin.checksum, created_by=ACTOR,
        created_at=NOW,
    )


def _plan(
    *,
    resources: dict[str, int] | None = None,
    top_module: str | None = None,
    accept_clamp: bool = False,
) -> VerificationPlanVersionRecord:
    body = VerificationPlanBody.model_validate({
        "profile": "fifo-v1",
        "profile_version": 1,
        "resources": resources or {"cpus": 2, "memory_mib": 4096, "timeout_s": 900},
        "top_module": top_module,
        "accept_clamp": accept_clamp,
    })
    return VerificationPlanVersionRecord(
        plan_version_id=PLAN, task_id=TASK, scope=SCOPE, design_id=DESIGN, version=3,
        body=body, checksum=body.checksum, message="", created_by=ACTOR, created_at=NOW,
    )


def _workflow(kinds: tuple[str, ...]) -> WorkflowVersionRecord:
    nodes = [WorkflowNode.model_validate({"id": kind, "kind": kind}) for kind in kinds]
    edges: list[dict[str, str]] = []
    if "formal" in kinds and "simulation" in kinds:
        edges.append({"source": "simulation", "from": "results",
                      "target": "formal", "to": "sim"})
    graph = WorkflowGraph.model_validate({"nodes": nodes, "data_edges": edges})
    compiled = graph.compile()
    return WorkflowVersionRecord(
        workflow_version_id=WVER, task_id=TASK, scope=SCOPE, design_id=DESIGN, version=2,
        graph=graph, dag_document=compiled.document, checksum=graph.semantic_checksum,
        dag_checksum=compiled.dag_checksum, compiler_version=COMPILER_VERSION,
        message="", created_by=ACTOR, created_at=NOW,
    )


def _uncompiled_version(kinds: tuple[str, ...]) -> WorkflowVersionRecord:
    """绕开 :meth:`WorkflowGraph.compile` 拼一行「已发布版本」。

    ``WorkflowVersionRecord`` 只复核语义摘要与编译器版本，不会重跑图校验；
    历史行或损坏行因此可以带着「只有 formal、没有 simulation」的图被读回来。
    预检的仿真证据守卫就是为兜住这种行而存在的（红线 9）。
    """

    nodes = [WorkflowNode.model_validate({"id": kind, "kind": kind}) for kind in kinds]
    graph = WorkflowGraph.model_validate({"nodes": nodes, "data_edges": []})
    return WorkflowVersionRecord(
        workflow_version_id=WVER, task_id=TASK, scope=SCOPE, design_id=DESIGN, version=2,
        graph=graph, dag_document={"batches": [list(kinds)]},
        checksum=graph.semantic_checksum, dag_checksum="sha256:" + "0" * 64,
        compiler_version=COMPILER_VERSION, message="", created_by=ACTOR, created_at=NOW,
    )


class StubTasks:
    def __init__(self, plan: VerificationPlanVersionRecord) -> None:
        self._plan = plan

    def get_plan(self, **kwargs: Any) -> VerificationPlanVersionRecord:
        assert kwargs["plan_version_id"] == PLAN
        return self._plan


class StubWorkflows:
    def __init__(self, record: PlanBindingRecord | None,
                 version: WorkflowVersionRecord | None) -> None:
        self._record = record
        self._version = version

    def get_plan_pin(self, **kwargs: Any) -> PlanBindingRecord | None:
        assert kwargs["plan_version_id"] == PLAN
        return self._record

    def get_version(self, **kwargs: Any) -> WorkflowVersionRecord:
        if self._version is None:
            raise ResourceNotFoundError("工作流版本不存在")
        assert kwargs["workflow_version_id"] == WVER
        return self._version


class StubProfiles:
    def __init__(self, failure: Exception | None = None,
                 availability: str = "ready") -> None:
        self._failure = failure
        self._availability = availability

    def resolve_bound(self, **kwargs: Any) -> tuple[SimulatorProfileRecord,
                                                    ProfileVersionRecord,
                                                    ProfileValidationReport]:
        if self._failure is not None:
            raise self._failure
        assert kwargs["profile_version_id"] == PVER
        return _head(), _version(), _report(self._availability)


def _tight_limits() -> ResourceLimits:
    return ResourceLimits(max_cpus=1, max_memory_mib=512, max_timeout_s=30,
                          sources={"cpus": "it", "memory_mib": "it", "timeout_s": "it"})


def build(
    *,
    pin: PlanInputPin | None = None,
    legacy: bool = False,
    plan: VerificationPlanVersionRecord | None = None,
    version: WorkflowVersionRecord | None = ...,  # type: ignore[assignment]
    profiles: StubProfiles | None = None,
    **probes: Any,
) -> VerificationPreflightService:
    # ``legacy=True`` 表示旁表里没有这一行（只有 schema 1 的旧 Plan）；
    # 不能拿 pin=None 当这个哨兵，因为不传 pin 时必须自动用默认正文。
    assert not (legacy and pin is not None), "legacy 用例不能同时传 pin"
    frozen = _pin() if pin is None else pin
    record = None if legacy else _binding(frozen)
    graph = _workflow(("lint", "simulation")) if version is ... else version
    return VerificationPreflightService(
        tasks=StubTasks(plan or _plan()),  # type: ignore[arg-type]
        workflows=StubWorkflows(record, graph),  # type: ignore[arg-type]
        profiles=profiles or StubProfiles(),  # type: ignore[arg-type]
        **probes,
    )


def run(service: VerificationPreflightService) -> Any:
    return service.preview(
        scope=SCOPE, design_id=DESIGN, task_id=TASK, plan_version_id=PLAN,
        revision_id=REVISION,
    )


def codes(report: Any) -> set[str]:
    return {item.code for item in report.blockers}


def stage(report: Any, name: str) -> Any:
    return next(item for item in report.stages if item.stage == name)


# ------------------------------------------------------------------ 旧 Plan


def test_legacy_plan_without_full_input_is_blocked_and_explains() -> None:
    service = build(legacy=True, simulators=lambda: ["verilator"])
    report = run(service)
    assert report.state is PreflightState.BLOCKED
    assert "plan_input_missing" in codes(report)
    assert report.input_digest is None
    # 旧 Plan 的 schema 1 资源仍然如实展开，供 UI 解释历史配置。
    assert report.resources is not None and report.resources["legacy"] is True
    assert report.payload()["created_run"] is False


def test_legacy_plan_reports_clamp_without_inventing_acceptance() -> None:
    service = build(
        legacy=True,
        plan=_plan(resources={"cpus": 8, "memory_mib": 16384, "timeout_s": 3600}),
        limits=_tight_limits(),
    )
    report = run(service)
    assert "clamp_not_accepted" in codes(report)
    # 不替旧 Plan 猜测“它其实愿意接受裁剪”：accepted 只能来自正文里真实写着的值。
    assert report.resources is not None and report.resources["accepted"] is False


# ---------------------------------------------------------------- 一致性


def test_revision_mismatch_raises_conflict() -> None:
    service = build()
    with pytest.raises(ConflictError, match="Revision"):
        service.preview(scope=SCOPE, design_id=DESIGN, task_id=TASK,
                        plan_version_id=PLAN, revision_id="3" * 32)


def test_plan_body_and_pin_must_agree() -> None:
    service = build(plan=_plan(resources={"cpus": 4, "memory_mib": 4096, "timeout_s": 900}))
    report = run(service)
    assert "plan_input_conflict" in codes(report)
    assert report.state is PreflightState.BLOCKED


def test_top_module_disagreement_is_also_a_conflict() -> None:
    service = build(plan=_plan(top_module="tb_top"), pin=_pin(top_module="dut_top"))
    assert "plan_input_conflict" in codes(run(service))


# ------------------------------------------------------------------ 就绪度


def test_fully_probed_plan_reports_ready_and_carries_input_digest() -> None:
    pin = _pin(assets={
        "files": [
            {"path": "tb/test_fifo.py", "role": "testbench",
             "checksum": "sha256:" + "1" * 64, "size_bytes": 1200},
            {"path": "tb/model.py", "role": "reference_model",
             "checksum": "sha256:" + "2" * 64, "size_bytes": 800},
        ],
        "expected_tests": 7,
    })
    service = build(
        pin=pin,
        simulators=lambda: ["verilator"],
        stages=lambda: ["lint", "simulation"],
        assets=lambda scope, design, revision: {
            "tb/test_fifo.py": ("sha256:" + "1" * 64, 1200),
            "tb/model.py": ("sha256:" + "2" * 64, 800),
        },
    )
    report = run(service)
    assert report.state is PreflightState.READY
    assert report.blockers == ()
    assert report.input_digest == pin.checksum
    assert report.protected_digest == pin.protected_digest
    assert report.expected_tests == 7
    assert {item.state for item in report.stages} == {StageReadiness.READY}
    assert report.assets is not None and report.assets["state"] == "verified"


def test_missing_simulator_probe_degrades_to_unknown_not_ready() -> None:
    service = build(stages=lambda: ["lint", "simulation"],
                    assets=lambda *args: {"tb/test_fifo.py": ("sha256:" + "1" * 64, 1200),
                                          "tb/model.py": ("sha256:" + "2" * 64, 800)})
    report = run(service)
    assert report.state is PreflightState.UNKNOWN
    assert stage(report, "simulation").code == "simulator_unprobed"
    # 没探测过不是「不能跑」，不能进 blockers。
    assert "simulator_unprobed" not in codes(report)


def test_probe_says_not_installed_blocks_and_names_tool() -> None:
    service = build(simulators=lambda: ["icarus"], stages=lambda: ["lint", "simulation"])
    report = run(service)
    capability = stage(report, "simulation")
    assert capability.state is StageReadiness.NOT_INSTALLED
    assert "icarus" not in capability.message  # 报的是配方自己的仿真器
    assert "verilator" in capability.message
    assert "simulator_not_installed" in codes(report)
    assert report.state is PreflightState.BLOCKED


def test_execution_chain_gap_blocks_with_not_ready() -> None:
    service = build(simulators=lambda: ["verilator"], stages=lambda: ["simulation"])
    report = run(service)
    assert stage(report, "lint").state is StageReadiness.NOT_READY
    assert "execution_unavailable" in codes(report)


def test_unapproved_stage_blocks_as_unsupported() -> None:
    pin = _pin(providers=[{"stage": "simulation", "backend": "local"},
                           {"stage": "synthesis", "backend": "local"}])
    service = build(pin=pin, version=_workflow(("simulation", "synthesis")),
                    simulators=lambda: ["verilator"],
                    stages=lambda: ["simulation", "synthesis"])
    report = run(service)
    assert stage(report, "synthesis").state is StageReadiness.UNSUPPORTED
    assert "stage_not_approved" in codes(report)


def test_formal_without_simulation_node_is_blocked() -> None:
    pin = _pin(providers=[{"stage": "simulation", "backend": "local"},
                           {"stage": "formal", "backend": "local"}])
    # 图上只有 formal：它的结论必须挂在仿真证据上，不能独立成立（红线 9）。
    service = build(pin=pin, version=_uncompiled_version(("formal",)),
                    simulators=lambda: ["verilator"],
                    stages=lambda: ["formal", "simulation"])
    report = run(service)
    assert "simulation_evidence_missing" in codes(report)
    assert report.state is PreflightState.BLOCKED


def test_unresolvable_profile_is_a_blocker_not_a_crash() -> None:
    service = build(profiles=StubProfiles(failure=ConflictError("已停用")),
                    simulators=lambda: ["verilator"])
    report = run(service)
    assert "profile_unavailable" in codes(report)
    assert report.profile is None
    assert {item.state for item in report.stages} == {StageReadiness.UNKNOWN}


def test_unreadable_workflow_version_is_a_blocker() -> None:
    service = build(version=None, simulators=lambda: ["verilator"])
    report = run(service)
    assert "workflow_version_missing" in codes(report)
    assert "workflow_version_id" in {item.field for item in report.blockers}


# ------------------------------------------------------------------ 资源


def test_clamp_requires_explicit_acceptance() -> None:
    asked = {"cpus": 8, "memory_mib": 16384, "timeout_s": 3600}
    pin = _pin(resources=asked)
    service = build(pin=pin, plan=_plan(resources=asked),
                    simulators=lambda: ["verilator"], stages=lambda: ["lint", "simulation"],
                    limits=_tight_limits())
    report = run(service)
    assert "clamp_not_accepted" in codes(report)
    assert report.state is PreflightState.BLOCKED
    assert report.resources is not None
    # 预检要把「会被裁成什么」显示出来，而不是假装拿到了请求的量。
    assert report.resources["requested"]["cpus"] == 8
    assert report.resources["approved"]["cpus"] == 1
    assert [item["field"] for item in report.resources["clamped"]] == [
        "cpus", "memory_mib", "timeout_s",
    ]
    assert report.resources["accepted"] is False


def test_accepted_clamp_only_warns() -> None:
    pin = _pin(resources={"cpus": 8, "memory_mib": 16384, "timeout_s": 3600},
               accept_clamp=True)
    service = build(
        pin=pin,
        plan=_plan(resources={"cpus": 8, "memory_mib": 16384, "timeout_s": 3600},
                   accept_clamp=True),
        simulators=lambda: ["verilator"], stages=lambda: ["lint", "simulation"],
        limits=_tight_limits(),
    )
    report = run(service)
    assert "clamp_not_accepted" not in codes(report)
    assert {item.code for item in report.warnings} >= {"resources_clamped"}
    assert report.resources is not None and report.resources["approved"]["cpus"] == 1


# ------------------------------------------------------------------ 资产


def test_missing_asset_blocks() -> None:
    service = build(simulators=lambda: ["verilator"], stages=lambda: ["lint", "simulation"],
                    assets=lambda *args: {})
    report = run(service)
    assert "asset_missing" in codes(report)
    assert report.assets is not None
    assert sorted(report.assets["missing"]) == ["tb/model.py", "tb/test_fifo.py"]


def test_protected_asset_change_is_called_out_separately() -> None:
    service = build(
        simulators=lambda: ["verilator"], stages=lambda: ["lint", "simulation"],
        assets=lambda *args: {
            "tb/test_fifo.py": ("sha256:" + "9" * 64, 1200),
            "tb/model.py": ("sha256:" + "2" * 64, 800),
        },
    )
    report = run(service)
    assert "protected_asset_changed" in codes(report)
    assert "asset_checksum_mismatch" not in codes(report)
    assert report.assets is not None
    assert report.assets["protected_changed"] == ["tb/test_fifo.py"]


def test_non_protected_asset_change_does_not_use_protected_wording() -> None:
    pin = _pin(assets={
        "files": [
            {"path": "tb/test_fifo.py", "role": "testbench",
             "checksum": "sha256:" + "1" * 64, "size_bytes": 1200},
            {"path": "docs/notes.md", "role": "support",
             "checksum": "sha256:" + "3" * 64, "size_bytes": 40},
        ],
        "expected_tests": 7,
    })
    service = build(
        pin=pin, simulators=lambda: ["verilator"], stages=lambda: ["lint", "simulation"],
        assets=lambda *args: {
            "tb/test_fifo.py": ("sha256:" + "1" * 64, 1200),
            "docs/notes.md": ("sha256:" + "4" * 64, 40),
        },
    )
    report = run(service)
    assert "asset_checksum_mismatch" in codes(report)
    assert "protected_asset_changed" not in codes(report)


def test_unreadable_assets_are_reported_as_a_blocker() -> None:
    def broken(scope: Any, design: str, revision: str) -> dict[str, tuple[str, int]]:
        raise RuntimeError("对象存储不可达")

    service = build(simulators=lambda: ["verilator"], assets=broken)
    report = run(service)
    assert "assets_unreadable" in codes(report)
    assert report.assets is not None and report.assets["state"] == "unknown"


def test_asset_probe_absent_leaves_state_unknown() -> None:
    service = build(simulators=lambda: ["verilator"], stages=lambda: ["lint", "simulation"])
    report = run(service)
    assert report.state is PreflightState.UNKNOWN
    assert "assets_unverified" in {item.code for item in report.warnings}


# ------------------------------------------------------------------ 远程


def test_remote_backend_without_license_probe_is_unknown() -> None:
    pin = _pin(providers=[{"stage": "simulation", "backend": "local"},
                           {"stage": "lint", "backend": "provider",
                            "provider_id": "eda-1", "provider_version_id": "3" * 32,
                            "recipe": "yosys-lint"}])
    service = build(pin=pin, simulators=lambda: ["verilator"],
                    stages=lambda: ["lint", "simulation"])
    report = run(service)
    lint = stage(report, "lint")
    assert lint.state is StageReadiness.UNKNOWN
    assert lint.code == "license_unprobed"
    assert lint.provider_id == "eda-1"
    # 远程未探测不能被算成 ready，整体也不能报 ready。
    assert report.state is not PreflightState.READY


def test_remote_license_denied_reports_license_unavailable() -> None:
    pin = _pin(providers=[{"stage": "simulation", "backend": "local"},
                           {"stage": "lint", "backend": "provider",
                            "provider_id": "eda-1", "provider_version_id": "3" * 32}])
    service = build(pin=pin, simulators=lambda: ["verilator"],
                    stages=lambda: ["lint", "simulation"],
                    licenses=lambda scope, provider, version: False)
    report = run(service)
    assert stage(report, "lint").state is StageReadiness.LICENSE_UNAVAILABLE
    assert "license_unavailable" in codes(report)


def test_remote_license_granted_never_claims_execution() -> None:
    pin = _pin(providers=[{"stage": "simulation", "backend": "local"},
                           {"stage": "lint", "backend": "provider",
                            "provider_id": "eda-1", "provider_version_id": "3" * 32}])
    service = build(pin=pin, simulators=lambda: ["verilator"],
                    stages=lambda: ["lint", "simulation"],
                    licenses=lambda scope, provider, version: True,
                    assets=lambda *args: {"tb/test_fifo.py": ("sha256:" + "1" * 64, 1200),
                                          "tb/model.py": ("sha256:" + "2" * 64, 800)})
    report = run(service)
    lint = stage(report, "lint")
    assert lint.state is StageReadiness.READY
    assert "尚未真实执行" in lint.message


def test_remote_open_source_provider_does_not_require_a_commercial_license() -> None:
    pin = _pin(providers=[{"stage": "simulation", "backend": "local"},
                           {"stage": "lint", "backend": "provider",
                            "provider_id": "eda-1", "provider_version_id": "3" * 32}])
    service = build(
        pin=pin, simulators=lambda: ["verilator"],
        stages=lambda: ["lint", "simulation"],
        licenses=lambda scope, provider, version: "not_required",
        assets=lambda *args: {"tb/test_fifo.py": ("sha256:" + "1" * 64, 1200),
                              "tb/model.py": ("sha256:" + "2" * 64, 800)},
    )
    lint = stage(run(service), "lint")
    assert lint.state is StageReadiness.READY
    assert lint.code == "license_not_required"
    assert "无需商业许可证" in lint.message


def test_broken_license_probe_falls_back_to_unknown() -> None:
    pin = _pin(providers=[{"stage": "simulation", "backend": "local"},
                           {"stage": "lint", "backend": "provider",
                            "provider_id": "eda-1", "provider_version_id": "3" * 32}])

    def angry(scope: ResourceScope, provider: str, version: str) -> bool:
        raise TimeoutError("provider 不可达")

    service = build(pin=pin, simulators=lambda: ["verilator"], licenses=angry)
    assert stage(run(service), "lint").code == "license_probe_failed"


# ---------------------------------------------------------------- 不建 Run


def test_report_always_declares_no_run_created() -> None:
    for service in (build(), build(legacy=True), build(simulators=lambda: [])):
        payload = run(service).payload()
        assert payload["created_run"] is False
        assert "run_id" not in payload
