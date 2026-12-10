"""已发布 DAG 驱动统一执行侧装配的单测（P4-3 Step B）。

盯的是三条真实链路的接线正确性：

* 提交入口（``ManagedRunSubmission``）在 Plan 绑定了画布版本时，派发的阶段图必须
  就是编译产物，而不是服务端写死的五阶段模板；没绑定的历史入口继续走模板；
* 发布侧（``PublishedPlanService.plan_for_run``）用 Run 自己的冻结输入把同一张图
  算回来，并与 ``workflow_sha256`` 比对——不一致就是存储事故，不能继续认证证据；
* 阶段合同（端口名、证据 parser、配方目录）在派发/发布两处都被复用，
  避免「按画布派发、按遗留常量发布」这种自我矛盾。

真正的阶段行、边行写入与读回闭环在
``tests/integration/test_unified_published_dispatch_mysql.py``；容器内真实产出与
对象发布证据要到 P4-6 的真实执行集成才归档，本层不假装覆盖。
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from app.errors import ArtifactIntegrityError, ConfigurationError, ConflictError, ResourceNotFoundError
from app.models.design_snapshot import ToolchainProfile
from app.scheduling.models import ResourceLimits, ResourceRequest
from app.scheduling.unified_publication import (
    ADVANCED_RELEASE,
    EDA_PROFILE,
    _published_dependency_name,
    simulation_design,
)
from app.security.scope import ResourceScope
from app.verification.plan_models import PlanBindingRecord, PlanInputPin
from app.verification.profile_models import (
    ProfileVersionRecord,
    SimulatorProfileSpec,
    VersionStatus,
    resolve_profile_spec,
)
from app.verification.task_models import VerificationContext
from app.verification.workflow_models import (
    COMPILER_VERSION,
    WorkflowGraph,
    WorkflowNode,
    WorkflowVersionRecord,
)
from app.workflow.unified.input_pin import RunInputPin, pin_managed_run
from app.workflow.unified.models import (
    MANAGED_IMAGE_ID_KEY,
    LaunchSpec,
    LogicalRun,
    Port,
    RunState,
    StageKind,
    StageSpec,
    Workflow,
)
from app.workflow.unified.profiles import MANAGED_WORKFLOWS, ManagedRunSubmission
from app.workflow.unified.published import PublishedStagePlan, _workflow_identity
from app.workflow.unified.published_service import PublishedPlanService
from app.workflow.unified.runs import Submission

ACTOR = "user:dispatch"
NOW = datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)
SCOPE = ResourceScope.workspace_scope("dispatch", "chip", "w-1", ACTOR)
OTHER = ResourceScope.workspace_scope("dispatch", "chip", "w-2", "user:other")
# StableId 只接受小写十六进制 32 位，所以用不同 hex 数字区分身份。
DESIGN = "d" * 32
TASK = "a" * 32
PLAN = "b" * 32
REVISION = "c" * 32
WVER = "e" * 32
PVER = "f" * 32
RUN = "7" * 32
IMAGE = "sha256:" + "9" * 64

FULL = ("lint", "simulation", "formal", "synthesis", "netlist")
FULL_EDGES = (
    {"source": "simulation", "from": "results", "target": "formal", "to": "sim"},
    {"source": "synthesis", "from": "netlist_json", "target": "netlist", "to": "netlist"},
)
RESOURCES = {"cpus": 2, "memory_mib": 4096, "timeout_s": 900}
CONTEXT = VerificationContext(
    task_id=TASK, plan_version_id=PLAN, plan_version=3, plan_checksum="sha256:" + "6" * 64,
)


def _version(
    kinds: tuple[str, ...] = FULL,
    *,
    edges: tuple[dict[str, str], ...] = FULL_EDGES,
) -> WorkflowVersionRecord:
    graph = WorkflowGraph.model_validate({
        "nodes": [WorkflowNode.model_validate({"id": kind, "kind": kind}) for kind in kinds],
        "data_edges": [dict(item) for item in edges],
    })
    compiled = graph.compile()
    return WorkflowVersionRecord(
        workflow_version_id=WVER, task_id=TASK, scope=SCOPE, design_id=DESIGN, version=2,
        graph=graph, dag_document=compiled.document, checksum=graph.semantic_checksum,
        dag_checksum=compiled.dag_checksum, compiler_version=COMPILER_VERSION,
        message="", created_by=ACTOR, created_at=NOW,
    )


def _pin(**overrides: object) -> PlanInputPin:
    base: dict[str, object] = {
        "revision_id": REVISION,
        "workflow_version_id": WVER,
        "simulator_profile_version_id": PVER,
        "resources": dict(RESOURCES),
        "providers": [{"stage": stage, "backend": "local", "recipe": "default"} for stage in FULL],
        "assets": {
            "files": [{"path": "tb/test_fifo.py", "role": "testbench",
                       "checksum": "sha256:" + "1" * 64, "size_bytes": 1200}],
            "expected_tests": 7,
        },
        "top_module": "fifo",
        "seed": 7,
        "repeats": 2,
    }
    base.update(overrides)
    return PlanInputPin.model_validate(base)


def _binding(pin: PlanInputPin) -> PlanBindingRecord:
    return PlanBindingRecord(
        plan_binding_id="2" * 32, scope=SCOPE, design_id=DESIGN, task_id=TASK,
        plan_version_id=PLAN, pin=pin, checksum=pin.checksum, created_by=ACTOR,
        created_at=NOW,
    )


def _profile_version(stages: tuple[str, ...] = FULL) -> ProfileVersionRecord:
    spec = SimulatorProfileSpec.model_validate({
        "catalogue_profile_id": "verilator",
        "hdl_standard": "systemverilog-2017",
        "trace_format": "vcd",
        "coverage": True,
        "stages": list(stages),
        "resources": dict(RESOURCES),
    })
    resolved = resolve_profile_spec(spec)
    return ProfileVersionRecord(
        profile_version_id=PVER, profile_id="1" * 32, scope=SCOPE, version=1, spec=spec,
        simulator=resolved.simulator, hdl_standard=spec.hdl_standard,
        capabilities=resolved.capabilities(), resources=resolved.resources_payload(),
        status=VersionStatus.ACTIVE, checksum=spec.checksum, message="",
        created_by=ACTOR, created_at=NOW,
    )


def _launch_spec() -> LaunchSpec:
    return LaunchSpec(
        runtime_profile=EDA_PROFILE, runtime_profile_version=ADVANCED_RELEASE[1],
        approved_toolchain=ToolchainProfile(declared_versions={MANAGED_IMAGE_ID_KEY: IMAGE}),
        requested_resources=ResourceRequest.model_validate(RESOURCES),
        approved_resources=ResourceRequest.model_validate(RESOURCES),
        top_module="fifo",
    )


def _logical_run(workflow: Workflow, spec: LaunchSpec | None = None) -> LogicalRun:
    body = spec or _launch_spec()
    return LogicalRun(
        run_id=RUN, scope=SCOPE, design_id=DESIGN, design_revision_id=REVISION,
        snapshot_hash="sha256:" + "3" * 64, binding_checksum="sha256:" + "4" * 64,
        workflow_id=workflow.workflow_id, workflow_version=workflow.version,
        workflow_sha256=workflow.checksum, spec=body, actor=ACTOR,
        state=RunState.QUEUED, generation=0, created_at=NOW,
        verification_task_id=TASK, verification_plan_version_id=PLAN,
        verification_plan_version=3, verification_plan_checksum=CONTEXT.plan_checksum,
    )


def _run_pin(
    plan: PublishedStagePlan,
    workflow: Workflow | None = None,
    plan_pin: PlanInputPin | None = None,
) -> RunInputPin:
    """按受管提交入口的写法冻结 Run 输入：正文镜像 Plan，图摘要来自实际派发图。"""

    return pin_managed_run(
        design_id=DESIGN, revision_id=REVISION,
        snapshot_hash="sha256:" + "3" * 64, binding_checksum="sha256:" + "4" * 64,
        workflow=workflow or plan.workflow, spec=_launch_spec(), accept_clamp=False,
        verification=CONTEXT, plan_pin=plan_pin or _pin(),
    )


class StubVersions:
    def __init__(self, record: WorkflowVersionRecord | None) -> None:
        self._record = record
        self.calls: list[dict[str, Any]] = []

    def get_version(self, **kwargs: Any) -> WorkflowVersionRecord | None:
        self.calls.append(kwargs)
        return self._record


class StubProfileVersions:
    def __init__(self, record: ProfileVersionRecord | None) -> None:
        self._record = record

    def find_version(self, **kwargs: Any) -> ProfileVersionRecord | None:
        assert kwargs["profile_version_id"] == PVER
        return self._record


class StubPins:
    def __init__(self, pin: RunInputPin | None) -> None:
        self.pin = pin

    def get(self, **kwargs: Any) -> RunInputPin | None:
        assert kwargs["run_id"] == RUN
        return self.pin


def _service(
    *,
    version: WorkflowVersionRecord | None = ...,  # type: ignore[assignment]
    profile_version: ProfileVersionRecord | None = ...,  # type: ignore[assignment]
    pins: StubPins | None = None,
) -> PublishedPlanService:
    record = _version() if version is ... else version
    approved = _profile_version() if profile_version is ... else profile_version
    return PublishedPlanService(
        workflows=StubVersions(record),  # type: ignore[arg-type]
        profiles=StubProfileVersions(approved),  # type: ignore[arg-type]
        pins=pins,
    )


def _plan(**kwargs: Any) -> PublishedStagePlan:
    return _service(**kwargs).plan_for_pin(
        scope=SCOPE, design_id=DESIGN, task_id=TASK, pin=_pin(),
        profile=EDA_PROFILE, profile_version=ADVANCED_RELEASE[1],
    )


# ------------------------------------------------------------- 批准目录来源


def test_approved_stages_come_from_bound_profile_version() -> None:
    service = _service()
    assert service.approved_stages(scope=SCOPE, pin=_pin()) == tuple(sorted(FULL))
    # 只批准两阶段的 profile 不能编译出 formal：目录是外部的，不靠代码假定。
    narrow = _service(profile_version=_profile_version(("lint", "simulation")))
    assert narrow.approved_stages(scope=SCOPE, pin=_pin()) == ("lint", "simulation")
    with pytest.raises(ConflictError, match="无法进入统一调度"):
        narrow.plan_for_pin(
            scope=SCOPE, design_id=DESIGN, task_id=TASK, pin=_pin(),
            profile=EDA_PROFILE, profile_version=ADVANCED_RELEASE[1],
        )


def test_approved_stages_require_bound_profile_version() -> None:
    service = _service()
    with pytest.raises(ConflictError, match="阶段批准目录未知"):
        service.approved_stages(scope=SCOPE, pin=_pin(simulator_profile_version_id=None))


def test_approved_stages_reject_missing_profile_version() -> None:
    service = _service(profile_version=None)
    with pytest.raises(ResourceNotFoundError, match="Simulator Profile 版本不存在"):
        service.approved_stages(scope=SCOPE, pin=_pin())


# ------------------------------------------------------- 提交侧（Plan 正文）


def test_canvas_plan_does_not_take_the_template_workflow_identity() -> None:
    # platform_unified_workflows 的主键是 (workflow_id, version) 且全局唯一：
    # 画布若顶着 profile 的名字登记，第一张画布就把固定模板那一行占了。
    plan = _plan()
    assert plan.workflow.workflow_id != EDA_PROFILE
    assert plan.workflow.workflow_id.startswith(f"{EDA_PROFILE}-dag-")
    assert re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", plan.workflow.workflow_id)
    # 同一张图必须能幂等重登记，否则重试提交会被判成篡改。
    assert plan.workflow.workflow_id == _plan().workflow.workflow_id


def test_different_canvases_get_different_workflow_identities() -> None:
    narrow = _plan(version=_version(
        ("lint", "simulation", "formal"),
        edges=tuple(item for item in FULL_EDGES if item["target"] == "formal"),
    ))
    assert {item.stage_id for item in narrow.workflow.stages} == {"lint", "simulation", "formal"}
    assert narrow.workflow.workflow_id != _plan().workflow.workflow_id


@pytest.mark.parametrize("profile", ["Verilator Default", "1234", "a" * 80, "managed-eda"])
def test_workflow_identity_stays_a_legal_name(profile: str) -> None:
    identity = _workflow_identity(profile, (), (), "sha256:" + "1" * 64)
    assert re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", identity)


def test_stored_batches_disagreeing_with_recompile_break_the_chain() -> None:
    # 存储侧的 DAG 摘要是对的、分批被改写过：重编译对不上就是存储事故，
    # 不能按存储的假顺序派发（单测层直接灌记录，真库路径另有摘要校验）。
    record = _version()
    scrambled = replace(record, dag_document={
        **record.dag_document, "batches": [[node] for node in reversed(FULL)],
    })
    service = _service(version=scrambled)
    with pytest.raises(ArtifactIntegrityError, match="分批顺序不一致"):
        service.plan_for_pin(
            scope=SCOPE, design_id=DESIGN, task_id=TASK, pin=_pin(),
            profile=EDA_PROFILE, profile_version=ADVANCED_RELEASE[1],
        )


def test_plan_for_pin_matches_direct_compile() -> None:
    plan = _plan()
    assert plan.workflow.workflow_id == _workflow_identity(
        EDA_PROFILE, plan.workflow.stages, plan.workflow.edges, plan.dag_checksum,
    )
    assert plan.workflow.version == ADVANCED_RELEASE[1]
    assert set(plan.stage_ids) == set(FULL)
    assert plan.parsers() == tuple(
        {"lint": "verilator-lint-report", "simulation": "cocotb-results-xml",
         "formal": "sby-native-status", "synthesis": "yosys-synthesis-report",
         "netlist": "netlistsvg-render"}[key] for key in plan.stage_ids
    )
    assert plan.plan_sha256 == _plan().plan_sha256


def test_plan_for_pin_requires_workflow_version_binding() -> None:
    service = _service()
    with pytest.raises(ConflictError, match="没有绑定已发布工作流版本"):
        service.plan_for_pin(
            scope=SCOPE, design_id=DESIGN, task_id=TASK,
            pin=_pin(workflow_version_id=None),
            profile=EDA_PROFILE, profile_version=ADVANCED_RELEASE[1],
        )


def test_plan_for_pin_rejects_missing_version() -> None:
    service = _service(version=None)
    with pytest.raises(ResourceNotFoundError, match="已发布工作流版本不存在"):
        service.plan_for_pin(
            scope=SCOPE, design_id=DESIGN, task_id=TASK, pin=_pin(),
            profile=EDA_PROFILE, profile_version=ADVANCED_RELEASE[1],
        )


@pytest.mark.parametrize("field", ["scope", "design_id", "task_id"])
def test_plan_for_pin_rejects_foreign_ownership(field: str) -> None:
    drifted = replace(_version(), **{field: OTHER if field == "scope" else "9" * 32})
    service = _service(version=drifted)
    with pytest.raises(ArtifactIntegrityError, match="归属不一致"):
        service.plan_for_pin(
            scope=SCOPE, design_id=DESIGN, task_id=TASK, pin=_pin(),
            profile=EDA_PROFILE, profile_version=ADVANCED_RELEASE[1],
        )


# --------------------------------------------------------- 发布侧（Run 副本）


def test_plan_for_run_round_trips_the_same_plan_digest() -> None:
    plan = _plan()
    run = _logical_run(plan.workflow)
    resolved = _service(pins=StubPins(_run_pin(plan))).plan_for_run(run)
    assert resolved is not None
    assert resolved.plan_sha256 == plan.plan_sha256
    assert resolved.workflow.checksum == run.workflow_sha256


def test_plan_for_run_returns_none_for_legacy_entries() -> None:
    plan = _plan()
    # 没绑定画布版本的入口（旧 Job、回归派发）照样能发布历史证据，不走编译。
    legacy = _pin(workflow_version_id=None)
    unbound = _service(pins=StubPins(_run_pin(plan, workflow=_legacy_workflow(), plan_pin=legacy)))
    assert unbound.plan_for_run(_logical_run(_legacy_workflow())) is None
    # unified_16 之前的历史 Run 根本没有旁表行，也不能因此报错。
    missing = _service(pins=StubPins(None))
    assert missing.plan_for_run(_logical_run(plan.workflow)) is None


def test_plan_for_run_requires_pin_store() -> None:
    template = MANAGED_WORKFLOWS[ADVANCED_RELEASE]
    with pytest.raises(ConflictError, match="未装配 Run 固定输入读取"):
        _service().plan_for_run(_logical_run(template))


def test_plan_for_run_detects_workflow_drift() -> None:
    plan = _plan()
    # 运行里固化的是另一张图（例如事后被改写的阶段行），冻结输入却仍指向原版本。
    drifted = _legacy_workflow()
    service = _service(pins=StubPins(_run_pin(plan, workflow=drifted)))
    with pytest.raises(ArtifactIntegrityError, match="固化的阶段图不一致"):
        service.plan_for_run(_logical_run(drifted))


def _legacy_workflow() -> Workflow:
    """一个与画布无关的兼容入口图：没有 formal/synthesis 阶段。"""

    simulation = StageSpec(
        stage_id="simulation", kind=StageKind.SIMULATION, max_attempts=1,
        outputs=(Port(name="results", artifact_type="cocotb-results"),),
    )
    return Workflow(workflow_id=EDA_PROFILE, version=ADVANCED_RELEASE[1], stages=(simulation,))


# ------------------------------------------------- 派发/发布共用的阶段合同


def test_netlist_dependency_name_comes_from_contract() -> None:
    plan = _plan()
    stage = next(item for item in plan.workflow.stages if item.kind is StageKind.NETLIST)
    # 画布上综合产物接到 netlist 端口，而历史受管图叫 netlist_json。
    assert _published_dependency_name(plan, stage) == "netlist"
    lint = next(item for item in plan.workflow.stages if item.kind is StageKind.LINT)
    with pytest.raises(ArtifactIntegrityError, match="没有接线的综合依赖"):
        _published_dependency_name(plan, lint)


def test_published_simulation_gate_still_requires_registered_recipe() -> None:
    plan = _plan()
    stage = next(item for item in plan.workflow.stages if item.kind is StageKind.SIMULATION)
    gate = dict(profile=EDA_PROFILE, version=ADVANCED_RELEASE[1], plan=plan)
    assert simulation_design(stage, top="fifo", **gate) == "fifo"
    # 阶段形状合规不等于跑得起来：容器内的 bundle-native 配方没接通前必须拒。
    with pytest.raises(ConflictError, match="导入包配方尚未接通"):
        simulation_design(stage, top="widget", **gate)


# ---------------------------------------------------- 提交入口按画布 DAG 走


class StubRuns:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def submit(self, **kwargs: Any) -> Submission:
        self.calls.append(kwargs)
        return _submission(kwargs["workflow"], kwargs["spec"])


class StubQuotas:
    def submission_limits(self, scope: ResourceScope, actor: str) -> ResourceLimits:
        assert scope.executable and actor
        return ResourceLimits(
            max_cpus=8, max_memory_mib=16384, max_timeout_s=3600,
            sources={"cpus": "it", "memory_mib": "it", "timeout_s": "it"},
        )


class StubTasks:
    def __init__(self) -> None:
        self.checked: list[dict[str, Any]] = []

    def resolve_context(self, **kwargs: Any) -> tuple[VerificationContext, Any]:
        assert kwargs["design_id"] == DESIGN and kwargs["task_id"] == TASK
        return CONTEXT, object()

    def assert_request_matches_plan(self, plan: Any, **kwargs: Any) -> None:
        self.checked.append(kwargs)


class StubPlanPins:
    def __init__(self, record: PlanBindingRecord | None) -> None:
        self._record = record

    def get_plan_pin(self, **kwargs: Any) -> PlanBindingRecord | None:
        assert kwargs["plan_version_id"] == PLAN
        return self._record


class NoPublished:
    def plan_for_pin(self, **kwargs: Any) -> PublishedStagePlan:
        raise AssertionError("未绑定画布版本的提交不应编译阶段图")

    def plan_for_run(self, run: LogicalRun) -> PublishedStagePlan | None:
        raise AssertionError("派发入口不该读 Run 副本")


def _submission(workflow: Workflow, spec: LaunchSpec) -> Submission:
    return Submission(_logical_run(workflow, spec), True)


def _submission_service(
    *,
    pin: PlanInputPin,
    published: Any = ...,  # noqa: ANN401 - None 与 stub 都要能表达
    version: WorkflowVersionRecord | None = ...,  # type: ignore[assignment]
) -> tuple[ManagedRunSubmission, StubRuns]:
    record = _version() if version is ... else version
    runs = StubRuns()
    service = PublishedPlanService(
        workflows=StubVersions(record),  # type: ignore[arg-type]
        profiles=StubProfileVersions(_profile_version()),  # type: ignore[arg-type]
    ) if published is ... else published
    submission = ManagedRunSubmission(
        runs,  # type: ignore[arg-type]
        StubQuotas(),  # type: ignore[arg-type]
        image_id=IMAGE,
        advanced_image_id=IMAGE,
        verification_tasks=StubTasks(),  # type: ignore[arg-type]
        plan_pins=StubPlanPins(_binding(pin)),
        published=service,  # type: ignore[arg-type]
    )
    return submission, runs


def _submit(managed: ManagedRunSubmission) -> Any:
    return managed.submit(
        scope=SCOPE, actor=ACTOR, design_id=DESIGN, design_revision_id=REVISION,
        profile=EDA_PROFILE, version=ADVANCED_RELEASE[1], idempotency_key="dispatch-1",
        verification_task_id=TASK, verification_plan_version_id=PLAN,
    )


def test_canvas_bound_submission_dispatches_compiled_dag() -> None:
    managed, runs = _submission_service(pin=_pin())
    result = _submit(managed)
    assert len(runs.calls) == 1
    workflow = runs.calls[0]["workflow"]
    expected = _plan()
    assert workflow.checksum == expected.workflow.checksum
    assert {item.stage_id for item in workflow.stages} == set(FULL)
    # 冻结正文照旧原样传给 Run 侧，编译不改写它。
    assert runs.calls[0]["plan_pin"] == _pin()
    assert result.created is True


def test_canvas_bound_submission_fails_closed_without_compiler() -> None:
    managed, runs = _submission_service(pin=_pin(), published=NoPublished())
    with pytest.raises(AssertionError, match="未绑定画布版本的提交不应编译阶段图"):
        _submit(managed)
    assert runs.calls == []


def test_missing_published_assembly_is_configuration_error() -> None:
    managed, runs = _submission_service(pin=_pin(), published=None)
    with pytest.raises(ConfigurationError, match="未装配已发布工作流编译"):
        _submit(managed)
    assert runs.calls == []


def test_unbound_plan_keeps_server_template_workflow() -> None:
    managed, runs = _submission_service(pin=_pin(workflow_version_id=None), published=NoPublished())
    _submit(managed)
    assert runs.calls[0]["workflow"] is MANAGED_WORKFLOWS[ADVANCED_RELEASE]


def test_plan_without_registered_input_still_rejects_before_compiling() -> None:
    runs = StubRuns()
    managed = ManagedRunSubmission(
        runs,  # type: ignore[arg-type]
        StubQuotas(),  # type: ignore[arg-type]
        image_id=IMAGE, advanced_image_id=IMAGE,
        verification_tasks=StubTasks(),  # type: ignore[arg-type]
        plan_pins=StubPlanPins(None),
        published=_service(),  # type: ignore[arg-type]
    )
    with pytest.raises(ConflictError, match="尚未登记完整输入"):
        _submit(managed)
    assert runs.calls == []
