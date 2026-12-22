"""统一运行的服务端批准目录，只登记已具备原生证据合同的流程。"""

from __future__ import annotations

import re
from dataclasses import replace
from types import MappingProxyType
from typing import Protocol

from app.design.ledger import RevisionLedgerStore
from app.design.service import RevisionSnapshot
from app.errors import ConfigurationError, ConflictError, InvalidRequestError, ResourceNotFoundError
from app.models.design_snapshot import ToolchainProfile
from app.scheduling.design_jobs import lint_input, simulation_input
from app.scheduling.models import PRESETS, JobRecord, ResourcePreset, ResourceRequest, decide_resources
from app.scheduling.queue import JobQueue
from app.scheduling.quota import QuotaStore
from app.scheduling.stage_scheduler import StageScheduler
from app.scheduling.unified_publication import (
    ADVANCED_RELEASE,
    EDA_PROFILE,
    HX24_TRACE_RELEASE,
    LINT_ARTIFACT_TYPE,
    LINT_PORT,
    SIMULATION_ARTIFACT_TYPE,
    SIMULATION_PORT,
    SIMULATION_PROFILE,
    require_advanced_stage,
    simulation_design,
)
from app.security.scope import ResourceScope
from app.verification.plan_models import PlanBindingRecord, PlanInputPin
from app.verification.task_models import VerificationContext
from app.verification.task_service import VerificationTaskService
from app.workflow.unified.evidence import ADVANCED_PORTS, FROZEN_FIFO_RELEASE
from app.workflow.unified.models import (
    MANAGED_IMAGE_ID_KEY,
    LaunchSpec,
    Port,
    StageEdge,
    StageKind,
    StageSpec,
    Workflow,
)
from app.workflow.unified.outbox import intent_for
from app.workflow.unified.published import PublishedStagePlan
from app.workflow.unified.published_service import PublishedPlanService
from app.workflow.unified.runs import RunService, Submission

_lint_output = Port(name=LINT_PORT, artifact_type=LINT_ARTIFACT_TYPE)
_simulation = StageSpec(
    stage_id="simulation", kind=StageKind.SIMULATION, max_attempts=2,
    outputs=(Port(name=SIMULATION_PORT, artifact_type=SIMULATION_ARTIFACT_TYPE),),
)
_lint = StageSpec(stage_id="lint", kind=StageKind.LINT, max_attempts=2, outputs=(_lint_output,))
_simulation_after_lint = _simulation.model_copy(update={"inputs": (_lint_output,)})
_simulation_edge = StageEdge(upstream_id="lint", output_name=LINT_PORT,
                            downstream_id="simulation", input_name=LINT_PORT)


def _five_stage_workflow() -> Workflow:
    stages = [_lint, _simulation_after_lint]
    edges = [_simulation_edge]
    for kind, (name, artifact_type) in ADVANCED_PORTS.items():
        dependency, = stages[-1].outputs
        stages.append(StageSpec(stage_id=kind.value, kind=kind, inputs=(dependency,), max_attempts=2,
                                outputs=(Port(name=name, artifact_type=artifact_type),)))
        edges.append(StageEdge(upstream_id=stages[-2].stage_id, output_name=dependency.name,
                               downstream_id=kind.value, input_name=dependency.name))
    return Workflow(workflow_id=ADVANCED_RELEASE[0], version=ADVANCED_RELEASE[1],
                    stages=tuple(stages), edges=tuple(edges))


def _hx24_trace_workflow() -> Workflow:
    simulation = _simulation.model_copy(update={"inputs": (_lint_output,)})
    synthesis_input = Port(name=SIMULATION_PORT, artifact_type=SIMULATION_ARTIFACT_TYPE)
    synthesis = StageSpec(stage_id="synthesis", kind=StageKind.SYNTHESIS, inputs=(synthesis_input,),
                          max_attempts=2, outputs=(_advanced_output(StageKind.SYNTHESIS),))
    return Workflow(
        workflow_id=HX24_TRACE_RELEASE[0], version=HX24_TRACE_RELEASE[1],
        stages=(_lint, simulation, synthesis),
        edges=(
            StageEdge(upstream_id="lint", output_name=LINT_PORT, downstream_id="simulation",
                      input_name=LINT_PORT),
            StageEdge(upstream_id="simulation", output_name=SIMULATION_PORT, downstream_id="synthesis",
                      input_name=SIMULATION_PORT),
        ),
    )


def _advanced_output(kind: StageKind) -> Port:
    name, artifact_type = ADVANCED_PORTS[kind]
    return Port(name=name, artifact_type=artifact_type)


MANAGED_WORKFLOWS = MappingProxyType({
    (SIMULATION_PROFILE, 1): Workflow(workflow_id=SIMULATION_PROFILE, version=1, stages=(_simulation,)),
    FROZEN_FIFO_RELEASE: Workflow(workflow_id=FROZEN_FIFO_RELEASE[0], version=FROZEN_FIFO_RELEASE[1],
                                  stages=(_simulation,)),
    (EDA_PROFILE, 1): Workflow(
        workflow_id=EDA_PROFILE, version=1,
        stages=(_lint, _simulation_after_lint), edges=(_simulation_edge,),
    ),
    ADVANCED_RELEASE: _five_stage_workflow(),
    HX24_TRACE_RELEASE: _hx24_trace_workflow(),
})
DEFAULT_RESOURCES = PRESETS[ResourcePreset.LIGHT]


def managed_workflow_keys(
    *, image_id: str, frozen_image_id: str | None = None, advanced_image_id: str | None = None
) -> frozenset[tuple[str, int]]:
    """返回当前服务实际启用的受管工作流，供 Plan 登记与提交共用。"""

    optional = {FROZEN_FIFO_RELEASE: frozen_image_id, ADVANCED_RELEASE: advanced_image_id,
                HX24_TRACE_RELEASE: advanced_image_id}
    return frozenset(
        key for key in MANAGED_WORKFLOWS if optional.get(key, image_id) is not None
    )


class PlanPinSource(Protocol):
    """只读 Plan 的 schema 2 完整输入；由验证侧服务实现，不反向依赖执行侧。"""

    def get_plan_pin(self, *, scope: ResourceScope, design_id: str,
                     plan_version_id: str) -> PlanBindingRecord | None: ...


class ManagedRunSubmission:
    """适配器只能选择已登记的固定流程，不能批准命令、镜像或验证参数。"""

    def __init__(self, runs: RunService, quotas: QuotaStore, *, image_id: str,
                 frozen_image_id: str | None = None, advanced_image_id: str | None = None,
                 verification_tasks: VerificationTaskService | None = None,
                 plan_pins: PlanPinSource | None = None,
                 published: PublishedPlanService | None = None) -> None:
        if any(re.fullmatch(r"sha256:[0-9a-f]{64}", value) is None
               for value in (image_id, frozen_image_id, advanced_image_id) if value is not None):
            raise ConfigurationError("统一受管运行必须配置完整的 Docker 镜像 ID")
        self._runs = runs
        self._quotas = quotas
        self._verification_tasks = verification_tasks
        self._plan_pins = plan_pins
        self._published = published
        optional = {FROZEN_FIFO_RELEASE: frozen_image_id, ADVANCED_RELEASE: advanced_image_id,
                    HX24_TRACE_RELEASE: advanced_image_id}
        self._images = MappingProxyType({
            key: selected for key in MANAGED_WORKFLOWS if (selected := optional.get(key, image_id)) is not None
        })

    def workflows(self) -> tuple[Workflow, ...]:
        return tuple(MANAGED_WORKFLOWS[key] for key in self._images)

    def submit(
        self, *, scope: ResourceScope, actor: str, design_id: str, design_revision_id: str,
        profile: str, version: int, idempotency_key: str, resources: ResourceRequest | None = None,
        accept_clamp: bool = False, top_module: str | None = None, regression: bool = False,
        verification_task_id: str | None = None, verification_plan_version_id: str | None = None,
        pin_reason: str | None = None,
        authorization: dict | None = None,
    ) -> Submission:
        if (verification_task_id is None) != (verification_plan_version_id is None):
            raise InvalidRequestError("Verification Task 与 Plan 必须同时提供或同时为空")
        key = (profile, version)
        image_id = self._images.get(key)
        if image_id is None:
            raise InvalidRequestError("当前服务未启用指定版本的统一工作流")
        workflow = MANAGED_WORKFLOWS[key]
        requested = resources or DEFAULT_RESOURCES
        verification: VerificationContext | None = None
        plan_pin: PlanInputPin | None = None
        published: PublishedStagePlan | None = None
        if verification_task_id is not None and verification_plan_version_id is not None:
            if self._verification_tasks is None:
                raise ConfigurationError("统一受管运行未装配 Verification Task 服务")
            if self._plan_pins is None:
                raise ConfigurationError("统一受管运行未装配 Plan 完整输入读取")
            verification, plan = self._verification_tasks.resolve_context(
                scope=scope, design_id=design_id, task_id=verification_task_id,
                plan_version_id=verification_plan_version_id,
            )
            self._verification_tasks.assert_request_matches_plan(
                plan, profile=profile, profile_version=version, resources=requested,
                top_module=top_module, accept_clamp=accept_clamp,
            )
            # 绑定了 Task/Plan 就必须有可冻结的完整输入；没登记过 schema 2 正文的
            # Plan 一律拒绝，不能发一个“输入未知”的 Run 事后再解释。
            record = self._plan_pins.get_plan_pin(
                scope=scope, design_id=design_id, plan_version_id=verification_plan_version_id
            )
            if record is None:
                raise ConflictError(
                    "该 Plan 版本尚未登记完整输入，不能提交 Run",
                    plan_version_id=verification_plan_version_id,
                )
            if record.task_id != verification_task_id or record.design_id != design_id:
                raise ConflictError("Plan 完整输入归属与请求的 Task/Design 不一致",
                                    plan_version_id=verification_plan_version_id)
            plan_pin = record.pin
            if record.pin.workflow_version_id is not None:
                # 画布发布的 DAG 驱动运行：阶段图由已发布版本编译，不再是服务端
                # 写死的五阶段模板；编译不过就根本没有这个 Run。
                if self._published is None:
                    raise ConfigurationError("统一受管运行未装配已发布工作流编译")
                published = self._published.plan_for_pin(
                    scope=scope, design_id=design_id, task_id=verification_task_id,
                    pin=record.pin, profile=profile, profile_version=version,
                )
                workflow = published.workflow
        decision = decide_resources(requested, self._quotas.submission_limits(scope, actor),
                                    accept_clamp=accept_clamp)
        spec = LaunchSpec(
            runtime_profile=profile, runtime_profile_version=version,
            approved_toolchain=ToolchainProfile(declared_versions={MANAGED_IMAGE_ID_KEY: image_id}),
            requested_resources=decision.requested, approved_resources=decision.approved, top_module=top_module,
        )

        def verify_input(snapshot: RevisionSnapshot) -> None:
            for stage in workflow.stages:
                if stage.kind is StageKind.LINT:
                    lint_input(snapshot)
                elif stage.kind is StageKind.SIMULATION:
                    design = simulation_design(stage, profile=profile, version=version,
                                              top=snapshot.body.top_module, plan=published)
                    simulation_input({"simulation": {"design": design}}, snapshot)
                else:
                    require_advanced_stage(stage, profile=profile, version=version,
                                           top=snapshot.body.top_module, plan=published)

        result = self._runs.submit(
            scope=scope, actor=actor, design_id=design_id, design_revision_id=design_revision_id,
            workflow=workflow, spec=spec, idempotency_key=idempotency_key, check_snapshot=verify_input,
            regression=regression, verification=verification, plan_pin=plan_pin,
            accept_clamp=accept_clamp, pin_reason=pin_reason, authorization=authorization,
        )
        return replace(result, clamped=decision.clamped)


class SingleStageJobSubmission:
    """旧 Job 写入口只适配已登记仿真，不派发客户端命令或独立作业。"""

    def __init__(self, *, ledger: RevisionLedgerStore, runs: ManagedRunSubmission,
                 stages: StageScheduler, queue: JobQueue) -> None:
        self._ledger = ledger
        self._runs = runs
        self._stages = stages
        self._queue = queue

    def submit(
        self, *, scope: ResourceScope, actor: str, design_revision_id: str, registered_top: str,
        idempotency_key: str, resources: ResourceRequest, accept_clamp: bool,
        authorization: dict | None = None,
    ) -> tuple[Submission, JobRecord]:
        revision = self._ledger.get_revision(scope=scope, revision_id=design_revision_id)
        if revision is None or revision.scope != scope:
            raise ResourceNotFoundError("已提交 Revision 不存在")
        if revision.top_module != registered_top:
            raise InvalidRequestError("登记作业必须与固定 Revision 的 Top 一致")
        result = self._runs.submit(
            scope=scope, actor=actor, design_id=revision.design_id, design_revision_id=design_revision_id,
            profile=SIMULATION_PROFILE, version=1, idempotency_key=idempotency_key,
            resources=resources, accept_clamp=accept_clamp, pin_reason="legacy_job_entry", authorization=authorization,
        )
        intent = intent_for(scope, result.run.run_id, _simulation.stage_id)
        # 兼容响应需要真实 Job；并发或中断时由持久派发意图负责重放。
        self._stages.dispatch(scope=scope, run_id=intent.run_id, stage_id=intent.stage_id)
        job = self._queue.get(intent.job_id, scope=scope)
        if job is None or job.scope != scope:
            raise ConflictError("统一 Run 已登记，但没有可返回的阶段 Job", run_id=intent.run_id)
        return result, job
