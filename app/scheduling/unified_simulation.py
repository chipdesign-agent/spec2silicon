"""受管 EDA Runtime；所有登记阶段共用容器与 Attempt 发布合同。"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
import time

from app.errors import ArtifactIntegrityError, ChipDesignError
from app.models.enums import ArtifactKind
from app.models.execution import ExecutionResult as ToolExecution
from app.models.rtl_bundle import text_bundle_digest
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
    WAVEFORM_RELEASES,
    LINT_PORT,
    SIMULATION_PORT,
    StagePublicationStore,
    _published_dependency_name,
    remote_simulation_attempt_identity,
    remote_simulation_input_digest,
    require_advanced_stage,
    require_lint_stage,
    simulation_design,
)
from app.scheduling.unified_sessions import WorkerSession, WorkerSessionStore
from app.scheduling.unified_staging import AttemptStaging, attempt_namespace
from app.scheduling.worker import ExecutionResult
from app.storage.artifact_store import sha256_of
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
from app.tools.eda.remote_adapter import SubmitRequest
from app.tools.eda.tool_trace import TOOL_TRACE_FILENAME, TOOL_TRACE_LIMIT, read_tool_trace, redact_execution
from app.tools.eda.verilator import LINT_NATIVE_FILENAME
from app.verification.profile_store import SimulatorProfileStore
from app.verification.execution_models import ExecutionState, LeaseState
from app.verification.execution_service import RemoteExecutionService, files_digest
from app.verification.registry import managed_visible_suite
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
        remote: RemoteExecutionService | None = None,
        netlist_retry_images: tuple[str, str] | None = None,
    ) -> None:
        attempts = UnifiedAttemptStore(database, sessions=WorkerSessionStore(database))
        self._executor = managed
        self._frozen_executor = frozen_managed
        self._advanced_executor = advanced_managed
        self._remote = remote
        self._objects = objects
        self._resources = ResourceLeaseStore(database)
        self._staging = AttemptStaging(database, attempts=attempts, objects=objects)
        self._pins = RunInputPinStore(database)
        # 已发布画布 DAG 的编译入口：派发与发布走同一条路径，缺省自己装配只读存储。
        self._published = published or PublishedPlanService(
            workflows=VerificationWorkflowStore(database),
            profiles=SimulatorProfileStore(database),
            pins=self._pins,
        )
        self._publications = StagePublicationStore(
            database, attempts=attempts, stages=stages, objects=objects, plans=self._published,
            netlist_retry_images=netlist_retry_images,
        )

    def _confirm_remote_resource_stopped(self, claim: ClaimResult) -> None:
        """Release the scheduler lease only after the remote provider is terminal."""
        released = self._resources.confirm_stopped(
            claim.job.job_id,
            attempt=claim.attempt.attempt,
            fencing_token=claim.attempt.fencing_token,
            confirmed_by="remote_provider_terminal",
        )
        if not released:
            raise ArtifactIntegrityError("Remote provider is terminal but the Attempt resource lease was not active")

    def __call__(
        self, claim: ClaimResult, inputs: VerifiedStageInputs, *,
        session: WorkerSession, ensure_current: Callable[[], None],
    ) -> ExecutionResult:
        spec = inputs.run.spec
        plan = self._published.plan_for_run(inputs.run)
        stage_contract = None if plan is None else plan.contract(inputs.stage.stage_id)
        if stage_contract is not None and stage_contract.backend == "provider":
            return self._run_remote_simulation(
                claim, inputs, session=session, ensure_current=ensure_current,
                plan=plan, contract=stage_contract,
            )
        frozen = requires_frozen_simulation(spec.runtime_profile, spec.runtime_profile_version)
        advanced = (spec.runtime_profile, spec.runtime_profile_version) in WAVEFORM_RELEASES
        executor = (self._advanced_executor if advanced else self._frozen_executor if frozen else self._executor)
        if executor is None:
            reason = "advanced_runtime_not_configured" if advanced else "frozen_runtime_not_configured"
            return ExecutionResult(outcome=JobOutcome.BLOCKED, reason=reason,
                                   stop_confirmed_by="unified_runtime_preflight")
        with ExitStack() as leases:
            try:
                prepared, output = self._prepare(leases, claim, inputs, plan)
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

            retry_image = self._publications.netlist_retry_image(inputs.run, inputs.stage, claim)
            return executor.run_guarded(
                prepared, run_id=inputs.run.run_id, ensure_current=ensure_current, verdict=publish,
                approved_image_id=retry_image or spec.approved_toolchain.declared_versions.get(MANAGED_IMAGE_ID_KEY),
                require_frozen_runtime=frozen,
            )

    def _run_remote_simulation(
        self, claim: ClaimResult, inputs: VerifiedStageInputs, *, session: WorkerSession,
        ensure_current: Callable[[], None], plan: PublishedStagePlan, contract: Any,
    ) -> ExecutionResult:
        """Submit, reconcile, collect and publish a remote Cocotb run as one Attempt."""

        if (self._remote is None or inputs.stage.kind is not StageKind.SIMULATION
                or contract.parser != "cocotb-results-xml" or contract.provider_version_id is None):
            return ExecutionResult(outcome=JobOutcome.BLOCKED, reason="remote_simulation_not_configured",
                                   stop_confirmed_by="unified_runtime_preflight")
        run, stage, snapshot = inputs.run, inputs.stage, inputs.binding.snapshot
        try:
            design = simulation_design(stage, profile=run.spec.runtime_profile,
                                       version=run.spec.runtime_profile_version,
                                       top=snapshot.body.top_module, plan=plan)
            bundle = simulation_input({"simulation": {"design": design}}, snapshot)
            pin = self._pins.get(scope=run.scope, run_id=run.run_id)
            verification_digest = None if pin is None else pin.assets_digest
            if bundle is None or verification_digest is None or plan.expected_tests < 1:
                raise ArtifactIntegrityError("远程仿真缺少固定验证包摘要")
            pinned_assets = None if pin.plan_pin is None else pin.plan_pin.assets
            if pinned_assets is None or pinned_assets.entry_file is None:
                raise ArtifactIntegrityError("远程仿真缺少冻结的验证入口清单")
            if bundle.parameters:
                from app.verification.packages.catalog import select_parameters
                if bundle.parameters != select_parameters(bundle.top, "legacy", None):
                    raise ArtifactIntegrityError("当前远程 submit 只能传递注册的固定默认参数")
            bundle_digest = text_bundle_digest(bundle.model_dump(mode="json"))
            input_digest = remote_simulation_input_digest(
                bundle, verification_digest=verification_digest, expected_tests=plan.expected_tests,
            )
            attempt = attempt_namespace(run.run_id, claim)
            attempt_identity = remote_simulation_attempt_identity(
                scope_key=attempt.scope.scope_key, run_id=run.run_id, stage_id=stage.stage_id,
                attempt_id=attempt.attempt_id, job_id=attempt.job_id, fence=attempt.fence,
                snapshot_hash=run.snapshot_hash,
            )
            request = SubmitRequest(
                design=snapshot.revision.design_id, top=bundle.top, entry_file=bundle.entry_file,
                files=tuple((item.path, item.text) for item in bundle.files),
                verification_entry_file=pinned_assets.entry_file,
                verification_assets=tuple(
                    (asset.path, asset.role.value, asset.checksum)
                    for asset in pinned_assets.files
                ),
                bundle_digest=bundle_digest, verification_digest=verification_digest,
                input_digest=input_digest, attempt_identity=attempt_identity,
                fencing_token=claim.attempt.fencing_token,
                idempotency_key=f"unified-{attempt.attempt_id}",
                expected_tests=plan.expected_tests, timeout_s=claim.job.requested.timeout_s,
            )
        except (ChipDesignError, OSError, ValueError) as exc:
            return ExecutionResult(outcome=JobOutcome.BLOCKED,
                                   reason=getattr(exc, "code", "remote_input_unavailable"),
                                   stop_confirmed_by="unified_runtime_preflight")

        ensure_current()
        submitted = self._remote.submit(
            scope=run.scope, run_id=run.run_id, stage_id=stage.stage_id,
            attempt_id=attempt.attempt_id, provider_version_id=contract.provider_version_id,
            stage=StageKind.SIMULATION, request=request, fencing_token=claim.attempt.fencing_token,
            actor=session.worker_id, unified=True,
        )
        record = submitted.record
        if record.terminal:
            stale_lease = self._remote.lease(scope=run.scope, execution_id=record.execution_id)
            if stale_lease is not None and stale_lease.active:
                try:
                    self._remote.release(
                        scope=run.scope, execution_id=record.execution_id,
                        session_id=stale_lease.session_id, fencing_token=stale_lease.fencing_token,
                        state=LeaseState.RELEASED,
                    )
                except ChipDesignError:
                    return ExecutionResult(outcome=JobOutcome.BLOCKED,
                                           reason="remote_terminal_lease_cleanup_failed",
                                           stop_confirmed_by="remote_provider_terminal")
        if record.terminal and record.state is not ExecutionState.SUCCEEDED:
            return ExecutionResult(outcome=JobOutcome.BLOCKED, reason="remote_execution_terminal_without_results_xml",
                                   stop_confirmed_by="remote_provider_terminal")
        if record.remote_job_id is None:
            if record.state is ExecutionState.UNCERTAIN:
                return ExecutionResult(outcome=JobOutcome.BLOCKED, reason="remote_execution_uncertain",
                                       stop_confirmed_by=None)
            return ExecutionResult(outcome=JobOutcome.BLOCKED, reason="remote_submit_did_not_create_job",
                                   stop_confirmed_by="remote_provider_terminal" if record.terminal else None)

        lease = None
        if not record.terminal:
            try:
                lease = self._remote.acquire(
                    scope=run.scope, execution_id=record.execution_id, worker_id=session.worker_id,
                    session_id=session.session_id, expected_fence=record.fencing_token,
                )
            except ChipDesignError:
                return ExecutionResult(outcome=JobOutcome.BLOCKED, reason="remote_execution_lease_unavailable",
                                       stop_confirmed_by=None)
        fence = record.fencing_token if lease is None else lease.fencing_token
        deadline = time.monotonic() + claim.job.requested.timeout_s
        heartbeat_at = time.monotonic()
        current = record
        try:
            while current.state is not ExecutionState.SUCCEEDED:
                ensure_current()
                if time.monotonic() >= deadline:
                    canceled = self._remote.cancel(
                        scope=run.scope, execution_id=current.execution_id, stage=StageKind.SIMULATION,
                        fencing_token=fence, actor=session.worker_id,
                    )
                    current = canceled.record
                    if current.state is ExecutionState.CANCELLED:
                        return ExecutionResult(outcome=JobOutcome.TIMEOUT, reason="remote_timeout_canceled",
                                               stop_confirmed_by="remote_provider_terminal")
                    return ExecutionResult(outcome=JobOutcome.BLOCKED, reason="remote_timeout_unconfirmed",
                                           stop_confirmed_by=None)
                now = time.monotonic()
                if now - heartbeat_at >= 240:
                    self._remote.heartbeat(
                        scope=run.scope, execution_id=current.execution_id,
                        session_id=session.session_id, fencing_token=fence,
                    )
                    heartbeat_at = now
                if current.state is ExecutionState.UNCERTAIN and current.remote_job_id is None:
                    current = self._remote.reconcile(
                        scope=run.scope, execution_id=current.execution_id, stage=StageKind.SIMULATION,
                        fencing_token=fence, actor=session.worker_id,
                    ).record
                elif current.state is ExecutionState.COLLECTING:
                    collected = self._remote.collect(
                        scope=run.scope, execution_id=current.execution_id, stage=StageKind.SIMULATION,
                        fencing_token=fence, actor=session.worker_id, expected_names=("results.xml",),
                    )
                    current = collected.record
                    if current.state is ExecutionState.SUCCEEDED:
                        files = collected.files
                        if (len(files) != 1 or files[0].name != "results.xml"
                                or files_digest(files) != current.result_digest):
                            return ExecutionResult(outcome=JobOutcome.BLOCKED,
                                                   reason="remote_result_inventory_mismatch",
                                                   stop_confirmed_by="remote_provider_terminal")
                        raw = files[0].content.encode("utf-8")
                        result = self._objects.stage(
                            attempt=attempt, name=SIMULATION_PORT, filename="results.xml",
                            kind=ArtifactKind.RESULTS_XML, data=raw,
                        )
                        self._staging.register(session=session, run_id=run.run_id, claim=claim, refs=(result,))
                        receipt = collected.last
                        if receipt is None:
                            return ExecutionResult(outcome=JobOutcome.BLOCKED,
                                                   reason="remote_collect_receipt_missing",
                                                   stop_confirmed_by="remote_provider_terminal")
                        try:
                            self._confirm_remote_resource_stopped(claim)
                            publication = self._publications.publish_remote_simulation(
                                session=session, run_id=run.run_id, claim=claim,
                                remote_execution_id=current.execution_id, result=result,
                                collect_receipt_seq=receipt.seq,
                            )
                        except ChipDesignError as exc:
                            return ExecutionResult(outcome=JobOutcome.BLOCKED,
                                                   reason=getattr(exc, "code", "remote_results_unverified"),
                                                   stop_confirmed_by="remote_provider_terminal")
                        return ExecutionResult(outcome=publication.outcome,
                                               reason="native_simulation_published",
                                               stop_confirmed_by="remote_provider_terminal")
                    if current.terminal:
                        return ExecutionResult(outcome=JobOutcome.BLOCKED,
                                               reason="remote_collect_without_verified_results",
                                               stop_confirmed_by="remote_provider_terminal")
                else:
                    current = self._remote.query(
                        scope=run.scope, execution_id=current.execution_id, stage=StageKind.SIMULATION,
                        fencing_token=fence, actor=session.worker_id,
                    ).record
                if current.terminal and current.state is not ExecutionState.SUCCEEDED:
                    return ExecutionResult(outcome=JobOutcome.BLOCKED,
                                           reason="remote_execution_ended_without_results_xml",
                                           stop_confirmed_by="remote_provider_terminal")
                if current.state is not ExecutionState.SUCCEEDED:
                    time.sleep(1.0)

            # A previous worker may have collected successfully before it could
            # publish. Re-fetching is only acceptable when the terminal ledger
            # digest and the provider's new collect receipt agree.
            collected = self._remote.collect(
                scope=run.scope, execution_id=current.execution_id, stage=StageKind.SIMULATION,
                fencing_token=fence, actor=session.worker_id, expected_names=("results.xml",),
            )
            if not collected.files or files_digest(collected.files) != current.result_digest:
                return ExecutionResult(outcome=JobOutcome.BLOCKED, reason="remote_terminal_evidence_unavailable",
                                       stop_confirmed_by="remote_provider_terminal")
            files = collected.files
            if len(files) != 1 or files[0].name != "results.xml":
                return ExecutionResult(outcome=JobOutcome.BLOCKED, reason="remote_result_inventory_mismatch",
                                       stop_confirmed_by="remote_provider_terminal")
            result = self._objects.stage(attempt=attempt, name=SIMULATION_PORT, filename="results.xml",
                                         kind=ArtifactKind.RESULTS_XML, data=files[0].content.encode("utf-8"))
            self._staging.register(session=session, run_id=run.run_id, claim=claim, refs=(result,))
            receipt = collected.last
            if receipt is None:
                return ExecutionResult(outcome=JobOutcome.BLOCKED, reason="remote_collect_receipt_missing",
                                       stop_confirmed_by="remote_provider_terminal")
            try:
                self._confirm_remote_resource_stopped(claim)
                publication = self._publications.publish_remote_simulation(
                    session=session, run_id=run.run_id, claim=claim,
                    remote_execution_id=current.execution_id, result=result, collect_receipt_seq=receipt.seq,
                )
            except ChipDesignError as exc:
                return ExecutionResult(outcome=JobOutcome.BLOCKED,
                                       reason=getattr(exc, "code", "remote_results_unverified"),
                                       stop_confirmed_by="remote_provider_terminal")
            return ExecutionResult(outcome=publication.outcome, reason="native_simulation_published",
                                   stop_confirmed_by="remote_provider_terminal")
        finally:
            if lease is not None:
                try:
                    if current.terminal:
                        self._remote.release(scope=run.scope, execution_id=current.execution_id,
                                             session_id=session.session_id, fencing_token=fence,
                                             state=LeaseState.RELEASED)
                except ChipDesignError:
                    pass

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
            if (profile, version) in WAVEFORM_RELEASES:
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
        examples = root / "examples"
        if stage.kind is StageKind.SIMULATION and top == "aster_rv32im":
            pin = self._pins.get(scope=run.scope, run_id=run.run_id)
            assets = pin.plan_pin.assets if pin and pin.plan_pin else None
            makefile, suite = managed_visible_suite(top, root=root)
            paths = (makefile, suite.path)
            if assets is not None and (assets.expected_tests != suite.expected_tests
                    or assets.entry_file != suite.path
                    or {asset.path for asset in assets.files} != set(paths)):
                raise ArtifactIntegrityError("Aster 验证计划与登记套件不一致")
            fixed = {asset.path: asset for asset in assets.files} if assets else {}
            for name in paths:
                data = (root / name).read_bytes()
                record = fixed.get(name)
                if record and (record.checksum != sha256_of(data) or record.size_bytes != len(data)):
                    raise ArtifactIntegrityError("Aster 测试包与冻结计划摘要不一致", path=name)
                target = source / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as handle:
                    handle.write(data)
            examples = source / "examples"
        sources = [] if frozen else [(root / "app", "/src/app", True), (examples, "/src/examples", True)]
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
