"""受管 EDA Runtime；所有登记阶段共用容器与 Attempt 发布合同。"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path

from app.errors import ArtifactIntegrityError, ChipDesignError
from app.models.enums import ArtifactKind
from app.models.execution import ExecutionResult as ToolExecution
from app.persistence.platform_db import PlatformDatabase
from app.runtime.workspace import RunWorkspace, repository_root
from app.sandbox.executor import ExecutionOutcome, ManagedDockerExecutor
from app.sandbox.models import ContainerState
from app.scheduling.design_jobs import lint_input, simulation_input
from app.scheduling.leases import ResourceLeaseStore
from app.scheduling.models import ClaimResult, JobOutcome
from app.scheduling.stage_scheduler import StageScheduler, VerifiedStageInputs
from app.scheduling.unified_attempts import UnifiedAttemptStore
from app.scheduling.unified_publication import (
    ADVANCED_RELEASE,
    LINT_PORT,
    SIMULATION_PORT,
    StagePublicationStore,
    _published_dependency_name,
    require_advanced_stage,
    require_lint_stage,
    simulation_design,
)
from app.scheduling.unified_sessions import WorkerSession, WorkerSessionStore
from app.scheduling.unified_staging import AttemptStaging, attempt_namespace
from app.scheduling.worker import ExecutionResult
from app.storage.unified_artifacts import StagedArtifact, UnifiedArtifactBytes
from app.tools.eda.job_advanced import ARTIFACTS as ADVANCED_ARTIFACTS
from app.tools.eda.job_advanced import TIMEOUT as ADVANCED_TIMEOUT
from app.tools.eda.job_advanced import UNAVAILABLE as ADVANCED_UNAVAILABLE
from app.tools.eda.job_lint import LINT_UNAVAILABLE
from app.tools.eda.job_simulation import (
    FROZEN_FIFO_COMMAND,
    FROZEN_FIFO_FILENAME,
    WAVEFORM_FILENAME,
    WAVEFORM_LIMIT,
    WAVEFORM_NAME,
    FrozenFifoInputs,
)
from app.tools.eda.job_verdict import read_native_file
from app.tools.eda.tool_trace import TOOL_TRACE_FILENAME, TOOL_TRACE_LIMIT, read_tool_trace, redact_execution
from app.tools.eda.verilator import LINT_NATIVE_FILENAME
from app.verification.profile_store import SimulatorProfileStore
from app.verification.workflow_store import VerificationWorkflowStore
from app.workflow.unified.evidence import (
    FROZEN_RUNTIME_FILENAME,
    FROZEN_RUNTIME_LIMIT,
    FROZEN_RUNTIME_NAME,
    FrozenSimulationReceipt,
    requires_frozen_simulation,
)
from app.workflow.unified.input_pin_store import RunInputPinStore
from app.workflow.unified.models import MANAGED_IMAGE_ID_KEY, StageKind
from app.workflow.unified.published import PublishedStagePlan
from app.workflow.unified.published_service import PublishedPlanService


class ManagedEDARuntime:
    def __init__(
        self, database: PlatformDatabase, *, managed: ManagedDockerExecutor,
        stages: StageScheduler, objects: UnifiedArtifactBytes, frozen_managed: ManagedDockerExecutor | None = None,
        advanced_managed: ManagedDockerExecutor | None = None,
        published: PublishedPlanService | None = None,
    ) -> None:
        attempts = UnifiedAttemptStore(database, sessions=WorkerSessionStore(database))
        self._executor = managed
        self._frozen_executor = frozen_managed
        self._advanced_executor = advanced_managed
        self._objects = objects
        self._resources = ResourceLeaseStore(database)
        self._staging = AttemptStaging(database, attempts=attempts, objects=objects)
        # 已发布画布 DAG 的编译入口：派发与发布走同一条路径，缺省自己装配只读存储。
        self._published = published or PublishedPlanService(
            workflows=VerificationWorkflowStore(database),
            profiles=SimulatorProfileStore(database),
            pins=RunInputPinStore(database),
        )
        self._publications = StagePublicationStore(
            database, attempts=attempts, stages=stages, objects=objects, plans=self._published,
        )

    def __call__(
        self, claim: ClaimResult, inputs: VerifiedStageInputs, *,
        session: WorkerSession, ensure_current: Callable[[], None],
    ) -> ExecutionResult:
        spec = inputs.run.spec
        frozen = requires_frozen_simulation(spec.runtime_profile, spec.runtime_profile_version)
        advanced = (spec.runtime_profile, spec.runtime_profile_version) == ADVANCED_RELEASE
        executor = (self._advanced_executor if advanced else self._frozen_executor if frozen else self._executor)
        if executor is None:
            reason = "advanced_runtime_not_configured" if advanced else "frozen_runtime_not_configured"
            return ExecutionResult(outcome=JobOutcome.BLOCKED, reason=reason,
                                   stop_confirmed_by="unified_runtime_preflight")
        with ExitStack() as leases:
            try:
                prepared, output = self._prepare(leases, claim, inputs, self._published.plan_for_run(inputs.run))
            except (ChipDesignError, OSError, ValueError) as exc:
                return ExecutionResult(outcome=JobOutcome.BLOCKED, reason=getattr(exc, "code", "input_unavailable"),
                                       stop_confirmed_by="unified_runtime_preflight")

            def publish(native: ExecutionOutcome) -> ExecutionResult:
                if native.timed_out:
                    return ExecutionResult(outcome=JobOutcome.TIMEOUT, reason="execution_timeout")
                if native.inspection.oom_killed:
                    return ExecutionResult(outcome=JobOutcome.OOM, reason="oom")
                if (native.inspection.state is not ContainerState.EXITED or native.claim is not prepared
                        or native.execution.container_id != native.inspection.container_id
                        or native.execution.image_id != native.inspection.image_id):
                    raise ArtifactIntegrityError("容器停止回执与本次执行不符")
                self._resources.confirm_stopped(claim.job.job_id, attempt=claim.attempt.attempt,
                                                fencing_token=claim.attempt.fencing_token,
                                                confirmed_by="host_sandbox_controller")
                ensure_current()
                kind = inputs.stage.kind
                if kind is StageKind.LINT and native.inspection.exit_code in LINT_UNAVAILABLE:
                    return ExecutionResult(outcome=JobOutcome.BLOCKED,
                                           reason=LINT_UNAVAILABLE[native.inspection.exit_code].value)
                if kind in ADVANCED_ARTIFACTS:
                    exit_code = native.inspection.exit_code
                    if exit_code == ADVANCED_TIMEOUT:
                        return ExecutionResult(outcome=JobOutcome.TIMEOUT, reason="execution_timeout")
                    if exit_code in ADVANCED_UNAVAILABLE:
                        return ExecutionResult(outcome=JobOutcome.BLOCKED, reason=ADVANCED_UNAVAILABLE[exit_code])
                try:
                    refs = self._stage_files(output, claim=claim, run_id=inputs.run.run_id, kind=kind,
                                             waveform=advanced and kind is StageKind.SIMULATION)
                    runtime_ref = self._stage_frozen(output, claim, inputs, native) if frozen else None
                except (OSError, ValueError) as exc:
                    raise ArtifactIntegrityError("未取得有效原生回执") from exc
                authority = dict(session=session, run_id=inputs.run.run_id, claim=claim)
                self._staging.register(**authority, refs=(*refs, runtime_ref) if runtime_ref is not None else refs)
                publication = self._publications.publish(**authority,
                    container_execution_id=native.execution.execution_id,
                    result=refs[0], tool=refs[1], receipt=refs[2], trace=refs[3], frozen_runtime=runtime_ref,
                    **({"attachments": refs[4:]} if len(refs) > 4 else {}),
                )
                return ExecutionResult(outcome=publication.outcome, reason=f"native_{kind.value}_published")

            return executor.run_guarded(
                prepared, run_id=inputs.run.run_id, ensure_current=ensure_current, verdict=publish,
                approved_image_id=spec.approved_toolchain.declared_versions.get(MANAGED_IMAGE_ID_KEY),
                require_frozen_runtime=frozen,
            )

    def _prepare(self, leases: ExitStack, claim: ClaimResult, inputs: VerifiedStageInputs,
                 plan: PublishedStagePlan | None) -> tuple[ClaimResult, Path]:
        run, stage, binding = inputs.run, inputs.stage, inputs.binding
        profile, version = run.spec.runtime_profile, run.spec.runtime_profile_version
        frozen = requires_frozen_simulation(profile, version)
        top = binding.snapshot.body.top_module
        netlist = None
        if stage.kind is StageKind.LINT:
            require_lint_stage(stage, profile=profile, version=version, plan=plan)
            bundle = lint_input(binding.snapshot)
            argv = ["python", "-m", "app.tools.eda.job_lint"]
        elif stage.kind is StageKind.SIMULATION:
            design = simulation_design(stage, profile=profile, version=version, top=top, plan=plan)
            bundle = simulation_input({"simulation": {"design": design}}, binding.snapshot)
            argv = (list(FROZEN_FIFO_COMMAND) if frozen else
                    ["python", "-m", "app.tools.eda.job_simulation", "--design", design])
            if (profile, version) == ADVANCED_RELEASE:
                argv.append("--waves")
        else:
            kind = require_advanced_stage(stage, profile=profile, version=version, top=top, plan=plan)
            bundle = simulation_input({"simulation": {"design": top}}, binding.snapshot)
            argv = ["python", "-m", "app.tools.eda.job_advanced", "--stage", kind]
            if stage.kind is StageKind.NETLIST:
                # 已发布图里综合产物的端口名来自画布，不能再假定历史的 netlist_json
                input_name = (_published_dependency_name(plan, stage)
                              if plan is not None else "netlist_json")
                netlist = next((data for name, _, data in inputs.dependencies if name == input_name), None)
                if netlist is None:
                    raise ArtifactIntegrityError("固定网表依赖缺失")
        if bundle is None:
            raise ArtifactIntegrityError("固定快照不能转换为登记工具输入")
        source = leases.enter_context(RunWorkspace.create("batch", parent_run_id=run.run_id).active()).path
        output = leases.enter_context(RunWorkspace.create("batch", parent_run_id=run.run_id).active()).path
        design_root = source / "design"
        design_root.mkdir()
        if netlist is None:
            with (design_root / "bundle.json").open("xb") as handle:
                handle.write(bundle.model_dump_json().encode("utf-8"))
        else:
            with (design_root / "netlist.json").open("xb") as handle:
                handle.write(netlist)
        root = repository_root()
        sources = [] if frozen else [(root / "app", "/src/app", True), (root / "examples", "/src/examples", True)]
        sources.extend([(design_root, "/src/design", True), (output, "/src/scratch", False)])
        request = dict(
            claim.job.request, stage=stage.kind, workdir="/src", argv=argv,
            mounts=[{"host_path": str(path), "container_path": target, "read_only": readonly}
                    for path, target, readonly in sources],
        )
        return claim.model_copy(update={"job": claim.job.model_copy(update={"request": request})}), output

    def _stage_frozen(self, root: Path, claim: ClaimResult, inputs: VerifiedStageInputs,
                      native: ExecutionOutcome) -> StagedArtifact:
        actual = native.inspection.runtime_observation
        if actual is None:
            raise ArtifactIntegrityError("冻结仿真缺少 Docker 配置观测")
        package = FrozenFifoInputs.model_validate_json(read_native_file(
            root, FROZEN_FIFO_FILENAME, limit=FROZEN_RUNTIME_LIMIT,
        ))
        data = FrozenSimulationReceipt(
            container_execution_id=native.execution.execution_id, container_id=native.inspection.container_id,
            image_id=native.inspection.image_id, inputs=package, runtime=actual,
        ).model_dump_json().encode("utf-8")
        return self._objects.stage(attempt=attempt_namespace(inputs.run.run_id, claim),
                                   name=FROZEN_RUNTIME_NAME, filename=FROZEN_RUNTIME_FILENAME,
                                   kind=ArtifactKind.REPORT, data=data)

    def _stage_files(
        self, root: Path, *, claim: ClaimResult, run_id: str, kind: StageKind, waveform: bool = False,
    ) -> tuple[StagedArtifact, ...]:
        lint = kind is StageKind.LINT
        attempt = attempt_namespace(run_id, claim)
        if kind in ADVANCED_ARTIFACTS:
            native_refs = tuple(self._objects.stage(
                attempt=attempt, name=port, filename=filename, kind=artifact_kind,
                data=read_native_file(root, filename, limit=limit),
            ) for port, filename, artifact_kind, limit in ADVANCED_ARTIFACTS[kind])
        else:
            port, filename, artifact_kind = ((LINT_PORT, LINT_NATIVE_FILENAME, ArtifactKind.LOG) if lint else
                                             (SIMULATION_PORT, "results.xml", ArtifactKind.RESULTS_XML))
            native_refs = (self._objects.stage(attempt=attempt, name=port, filename=filename, kind=artifact_kind,
                                               data=read_native_file(root, filename)),)
        if waveform:
            native_refs += (self._objects.stage(
                attempt=attempt, name=WAVEFORM_NAME, filename=WAVEFORM_FILENAME, kind=ArtifactKind.WAVEFORM,
                data=read_native_file(root, WAVEFORM_FILENAME, limit=WAVEFORM_LIMIT),
            ),)
        receipt = read_native_file(root, "snapshot_input.sha256", limit=71)
        tool = ToolExecution.model_validate_json(read_native_file(root, "execution.json", limit=1024 * 1024))
        safe = redact_execution(tool)
        trace = read_tool_trace(read_native_file(root, TOOL_TRACE_FILENAME, limit=TOOL_TRACE_LIMIT))
        if lint:
            trace.require_lint(safe)
        elif kind is StageKind.SIMULATION:
            trace.require_simulation(safe)
        return (
            native_refs[0],
            self._objects.stage(attempt=attempt, name="tool_execution", filename="execution.json",
                                kind=ArtifactKind.REPORT, data=safe.model_dump_json().encode("utf-8")),
            self._objects.stage(attempt=attempt, name="input_receipt", filename="snapshot_input.sha256",
                                kind=ArtifactKind.REPORT, data=receipt),
            self._objects.stage(attempt=attempt, name="tool_trace", filename=TOOL_TRACE_FILENAME,
                                kind=ArtifactKind.REPORT, data=trace.model_dump_json().encode("utf-8")),
            *native_refs[1:],
        )
