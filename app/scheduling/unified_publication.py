"""在同一 MySQL 事务发布原生阶段证据、终态和下游派发意图。"""

from __future__ import annotations

import json
from typing import Any, cast

from app.errors import ArtifactIntegrityError, ConfigurationError, ConflictError, ResultEvidenceError
from app.models.enums import Verdict
from app.models.execution import ExecutionResult as ToolExecution
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.platform_db import PlatformDatabase
from app.sandbox.models import ContainerState
from app.scheduling.design_jobs import lint_input, simulation_input
from app.scheduling.models import ClaimResult, JobOutcome, JobState
from app.scheduling.stage_scheduler import StageScheduler, approved_inputs, read_workflow
from app.scheduling.unified_attempts import UnifiedAttemptStore
from app.scheduling.unified_sessions import WorkerSession
from app.scheduling.unified_staging import AttemptStaging, attempt_namespace
from app.storage.artifact_store import sha256_of
from app.storage.unified_artifacts import StagedArtifact, UnifiedArtifactBytes
from app.tools.eda.job_advanced import AdvancedKind, assess_advanced
from app.tools.eda.job_simulation import verify_waveform
from app.tools.eda.results_xml import assess_results_bytes
from app.tools.eda.tool_trace import ToolTrace, read_tool_trace
from app.tools.eda.verilator import lint_diagnostic_counts, lint_report
from app.verification.registry import managed_simulation_designs, managed_visible_test_count
from app.workflow.unified.evidence import (
    ADVANCED_PORTS,
    FROZEN_RUNTIME_FILENAME,
    FROZEN_RUNTIME_LIMIT,
    FROZEN_RUNTIME_NAME,
    AdvancedEvidence,
    FrozenSimulationReceipt,
    LintEvidence,
    PublishedOutput,
    RemoteSimulationEvidence,
    SimulationEvidence,
    StagePublication,
    requires_frozen_simulation,
)
from app.workflow.unified.models import MANAGED_IMAGE_ID_KEY, LogicalRun, StageKind, StageSpec
from app.workflow.unified.published import PARSER_BY_STAGE, PublishedStagePlan, require_published_stage
from app.workflow.unified.published_service import PublishedPlanService
from app.verification.execution_models import (
    ExecutionState,
    RemoteProviderReceipt,
    receipt_row_digest,
)
from app.verification.execution_store import RemoteExecutionStore
from app.verification.execution_service import files_digest
from app.tools.eda.remote_adapter import RemoteFile
from app.tools.eda.remote_adapter import AdapterStatus
from app.workflow.unified.input_pin_store import RunInputPinStore

SIMULATION_PROFILE = "managed-simulation"
EDA_PROFILE = "managed-eda"
SIMULATION_PORT = "results"
SIMULATION_ARTIFACT_TYPE = "cocotb-results"
LINT_PORT = "lint"
LINT_ARTIFACT_TYPE = "verilator-lint"
ADVANCED_RELEASE = (EDA_PROFILE, 2)
HX24_TRACE_RELEASE = (EDA_PROFILE, 3)
WAVEFORM_RELEASES = frozenset({ADVANCED_RELEASE, HX24_TRACE_RELEASE})
#: 历史受管五阶段图的输入端口名（与画布 catalogue 不同名）；仅遗留路径使用。
_ADVANCED_INPUTS = {
    StageKind.FORMAL: (SIMULATION_PORT, SIMULATION_ARTIFACT_TYPE),
    StageKind.SYNTHESIS: ADVANCED_PORTS[StageKind.FORMAL],
    StageKind.NETLIST: ADVANCED_PORTS[StageKind.SYNTHESIS],
}


def remote_simulation_input_digest(bundle: Any, *, verification_digest: str,
                                   expected_tests: int) -> str:
    """Bind the remote ledger to both the exact RTL bundle and frozen test intent."""

    bundle_digest = text_bundle_digest(bundle.model_dump(mode="json"))
    return text_bundle_digest({
        "bundle_digest": bundle_digest,
        "verification_digest": verification_digest,
        "expected_tests": expected_tests,
    })


def remote_simulation_attempt_identity(*, scope_key: str, run_id: str, stage_id: str,
                                       attempt_id: str, job_id: str, fence: int,
                                       snapshot_hash: str) -> str:
    """Stable remote idempotency identity for exactly one unified Attempt."""

    return text_bundle_digest({
        "scope_key": scope_key, "run_id": run_id, "stage_id": stage_id,
        "attempt_id": attempt_id, "job_id": job_id, "fence": fence,
        "snapshot_hash": snapshot_hash,
    })


def require_advanced_stage(stage: StageSpec, *, profile: str, version: int, top: str,
                           plan: PublishedStagePlan | None = None) -> AdvancedKind:
    if plan is not None:
        # 已发布 DAG 的阶段：形状以编译合同为准，端口名不再等于历史常量。
        contract = require_published_stage(stage, plan)
        if (contract.kind not in ADVANCED_PORTS or contract.parser != PARSER_BY_STAGE[contract.kind]
                or contract.output() != ADVANCED_PORTS[contract.kind]):
            raise ConflictError("阶段未登记受管原生证据合同")
        return cast(AdvancedKind, str(contract.kind.value))
    if (profile, version) == HX24_TRACE_RELEASE and top == "aqx86_soc":
        expected_input = ((SIMULATION_PORT, SIMULATION_ARTIFACT_TYPE),)
        expected_output = (ADVANCED_PORTS[StageKind.SYNTHESIS],)
        if (stage.kind is not StageKind.SYNTHESIS
                or tuple((p.name, p.artifact_type) for p in stage.inputs) != expected_input
                or tuple((p.name, p.artifact_type) for p in stage.outputs) != expected_output):
            raise ConflictError("HX24 trace workflow synthesis contract mismatch")
        return "synthesis"
    if ((profile, version) != ADVANCED_RELEASE or top != "fifo" or stage.kind not in ADVANCED_PORTS
            or stage.stage_id != stage.kind.value
            or tuple((p.name, p.artifact_type) for p in stage.inputs) != (_ADVANCED_INPUTS[stage.kind],)
            or tuple((p.name, p.artifact_type) for p in stage.outputs) != (ADVANCED_PORTS[stage.kind],)):
        raise ConflictError("阶段未登记受管原生证据合同")
    return cast(AdvancedKind, stage.kind.value)


def require_lint_stage(stage: StageSpec, *, profile: str, version: int,
                       plan: PublishedStagePlan | None = None) -> None:
    if plan is not None:
        contract = require_published_stage(stage, plan)
        expected_output = (LINT_PORT, LINT_ARTIFACT_TYPE)
        if contract.kind is not StageKind.LINT or contract.inputs or contract.output() != expected_output:
            raise ConflictError("阶段未登记受管静态检查合同")
        return
    if ((profile, version) not in {(EDA_PROFILE, 1), ADVANCED_RELEASE, HX24_TRACE_RELEASE}
            or stage.kind is not StageKind.LINT
            or stage.inputs
            or {p.name: p.artifact_type for p in stage.outputs} != {LINT_PORT: LINT_ARTIFACT_TYPE}):
        raise ConflictError("阶段未登记受管静态检查合同")


def simulation_design(stage: StageSpec, *, profile: str, version: int, top: str,
                      plan: PublishedStagePlan | None = None) -> str:
    if plan is not None:
        # 阶段形状已由合同接管；但容器内的仿真配方仍只能跑登记设计，
        # bundle-native 配方接通前宁可拒提交，也不假装能跑导入包。
        contract = require_published_stage(stage, plan)
        if (contract.kind is not StageKind.SIMULATION
                or contract.output() != (SIMULATION_PORT, SIMULATION_ARTIFACT_TYPE)):
            raise ConflictError("阶段未登记受管仿真发布合同")
        if top not in managed_simulation_designs():
            raise ConflictError(
                "已发布工作流的仿真阶段只覆盖登记设计，导入包配方尚未接通", top_module=top,
            )
        return top
    upstream = {p.name: p.artifact_type for p in stage.inputs}
    frozen = requires_frozen_simulation(profile, version)
    known = ((profile, version) in {(SIMULATION_PROFILE, 1), (EDA_PROFILE, 1)}
             or ((frozen or (profile, version) == ADVANCED_RELEASE) and top == "fifo")
             or ((profile, version) == HX24_TRACE_RELEASE and top == "aqx86_soc"))
    expected_inputs = {LINT_PORT: LINT_ARTIFACT_TYPE} if profile == EDA_PROFILE else {}
    if (not known or stage.kind != StageKind.SIMULATION or upstream != expected_inputs
            or {p.name: p.artifact_type for p in stage.outputs} != {SIMULATION_PORT: SIMULATION_ARTIFACT_TYPE}):
        raise ConflictError("阶段未登记受管仿真发布合同")
    managed_visible_test_count(top)
    return top


def _published_dependency_name(plan: PublishedStagePlan, stage: StageSpec) -> str:
    """网表预览要读的是上游综合产物；已发布图里这个端口叫另一个名字。"""

    contract = plan.contract(stage.stage_id)
    name = contract.input_name(ADVANCED_PORTS[StageKind.SYNTHESIS][1])
    if name is None:
        raise ArtifactIntegrityError("已发布网表阶段没有接线的综合依赖", stage_id=stage.stage_id)
    return name


class StagePublicationStore:
    def __init__(
        self, database: PlatformDatabase, *, attempts: UnifiedAttemptStore,
        stages: StageScheduler, objects: UnifiedArtifactBytes,
        plans: PublishedPlanService | None = None,
        netlist_retry_images: tuple[str, str] | None = None,
    ) -> None:
        self._db = database
        self._attempts = attempts
        self._stages = stages
        self._objects = objects
        self._plans = plans
        self._netlist_retry_images = netlist_retry_images
        self._staging = AttemptStaging(database, attempts=attempts, objects=objects)
        self._remote_executions = RemoteExecutionStore(database)
        self._pins = RunInputPinStore(database)

    def netlist_retry_image(self, run: LogicalRun, stage: StageSpec, claim: ClaimResult) -> str | None:
        """Only the approved successor may render an existing run's frozen netlist."""
        if (self._netlist_retry_images is None or stage.kind is not StageKind.NETLIST
                or (run.spec.runtime_profile, run.spec.runtime_profile_version) != ADVANCED_RELEASE
                or claim.attempt.attempt <= 1):
            return None
        previous, successor = self._netlist_retry_images
        if previous == successor or run.spec.approved_toolchain.declared_versions.get(MANAGED_IMAGE_ID_KEY) != previous:
            return None
        with self._db.connection() as conn:
            prior = self._db.fetch_one(
                conn, "SELECT reason FROM platform_attempts WHERE job_id=%s AND attempt=%s "
                "AND finished_at IS NOT NULL",
                (claim.job.job_id, claim.attempt.attempt - 1),
            )
        return successor if prior and prior["reason"] == "NOT_INSTALLED" else None

    def publish_remote_simulation(
        self, *, session: WorkerSession, run_id: str, claim: ClaimResult,
        remote_execution_id: str, result: StagedArtifact, collect_receipt_seq: int,
    ) -> StagePublication:
        """Publish a remote Cocotb result only when its ledger and collect receipt agree."""

        verified = self._stages.prepare_inputs(run_id=run_id, job=claim.job)
        run, stage = verified.run, verified.stage
        plan = None if self._plans is None else self._plans.plan_for_run(run)
        if plan is None or stage.kind is not StageKind.SIMULATION:
            raise ConflictError("远程统一发布目前只支持固定 Plan 的仿真阶段")
        contract = require_published_stage(stage, plan)
        if (contract.backend != "provider" or contract.provider_version_id is None
                or contract.parser != "cocotb-results-xml"
                or contract.output() != (SIMULATION_PORT, SIMULATION_ARTIFACT_TYPE)):
            raise ConflictError("远程仿真合同未固定 Provider 版本或 results.xml parser")
        if result.name != SIMULATION_PORT or result.filename != "results.xml":
            raise ArtifactIntegrityError("远程仿真只允许发布 results.xml")

        snapshot = verified.binding.snapshot
        design = simulation_design(stage, top=snapshot.body.top_module, plan=plan,
                                   profile=run.spec.runtime_profile,
                                   version=run.spec.runtime_profile_version)
        bundle = simulation_input({"simulation": {"design": design}}, snapshot)
        pin = self._pins.get(scope=run.scope, run_id=run_id)
        verification_digest = None if pin is None else pin.assets_digest
        if bundle is None or verification_digest is None or plan.expected_tests < 1:
            raise ArtifactIntegrityError("远程仿真缺少固定 RTL 或受保护的验证资产摘要")
        input_digest = remote_simulation_input_digest(
            bundle, verification_digest=verification_digest, expected_tests=plan.expected_tests,
        )
        attempt = attempt_namespace(run_id, claim)
        if attempt.scope != session.scope or result.attempt != attempt:
            raise ConflictError("远程仿真结果不属于本次 Run Attempt")
        raw = self._objects.read_verified(result)
        try:
            text = raw.decode("utf-8", errors="strict")
            remote_file = RemoteFile(name="results.xml", content=text, checksum=result.checksum,
                                     media_type="application/xml")
            assessment = assess_results_bytes(raw, expected_tests=plan.expected_tests)
        except (UnicodeDecodeError, ValueError, ResultEvidenceError) as exc:
            raise ArtifactIntegrityError("远端 results.xml 无法按固定用例数验证") from exc
        collected_digest = files_digest((remote_file,))
        identity = remote_simulation_attempt_identity(
            scope_key=attempt.scope.scope_key, run_id=run_id, stage_id=stage.stage_id,
            attempt_id=attempt.attempt_id, job_id=attempt.job_id, fence=attempt.fence,
            snapshot_hash=run.snapshot_hash,
        )
        remote = self._remote_executions.require(scope=run.scope, execution_id=remote_execution_id)
        receipt = self._remote_executions.find_receipt(
            scope=run.scope, execution_id=remote_execution_id, seq=collect_receipt_seq,
        )
        if receipt is None or not isinstance(receipt.receipt, RemoteProviderReceipt):
            raise ArtifactIntegrityError("远程执行缺少对应的 typed collect 回执")
        remote_receipt = receipt.receipt
        if (remote.state is not ExecutionState.SUCCEEDED or remote.outcome_code is not AdapterStatus.OK
                or remote.finished_at is None or remote.remote_job_id is None
                or remote.scope != run.scope or remote.run_id != run_id or remote.stage_id != stage.stage_id
                or remote.attempt_id != attempt.attempt_id
                or remote.provider_version_id != contract.provider_version_id
                or remote.input_digest != input_digest or remote.attempt_identity != identity
                or remote.result_digest != collected_digest
                or remote.identity.design != snapshot.revision.design_id
                or remote.identity.top != bundle.top or remote.identity.entry_file != bundle.entry_file
                or remote.identity.expected_tests != plan.expected_tests
                or remote.identity.idempotency_key != f"unified-{attempt.attempt_id}"):
            raise ArtifactIntegrityError("远程执行账本与固定 Run 输入或结果摘要不一致")
        if (receipt.scope != run.scope or receipt.run_id != run_id or receipt.stage_id != stage.stage_id
                or receipt.actor != session.worker_id
                or receipt.receipt.kind != "collect" or remote_receipt.kind != "collect"
                or remote_receipt.outcome is not AdapterStatus.OK
                or remote_receipt.execution_id != remote_execution_id
                or remote_receipt.provider_version_id != contract.provider_version_id
                or remote_receipt.remote_job_id != remote.remote_job_id
                or remote_receipt.input_digest != input_digest
                or remote_receipt.attempt_identity != identity
                or remote_receipt.evidence_ref != "results.xml"
                or remote_receipt.evidence_digest != result.checksum
                or remote_receipt.tool is None or remote_receipt.tool.adapter != "cocotb"
                or remote_receipt.tool.parser != "results-xml"):
            raise ArtifactIntegrityError("远程 collect 回执没有批准的 Cocotb results-xml 归属")

        evidence = RemoteSimulationEvidence(
            expected_tests=plan.expected_tests, counts=assessment.counts, result=result,
            provider_version_id=contract.provider_version_id,
            collect_receipt_seq=collect_receipt_seq, input_digest=input_digest,
        )
        verdict = evidence.verdict
        outcome = JobOutcome.PASSED if verdict == Verdict.PASS else JobOutcome.FAILED
        outputs = ((PublishedOutput(ref=result, artifact_type=SIMULATION_ARTIFACT_TYPE),)
                   if outcome is JobOutcome.PASSED else ())
        publication = StagePublication(
            attempt=attempt, session_id=session.session_id, snapshot_hash=run.snapshot_hash,
            stage_id=stage.stage_id, remote_execution_id=remote_execution_id, outcome=outcome,
            outputs=outputs, inputs={name: ref for name, ref, _ in verified.dependencies},
            simulation=evidence,
        )
        with self._db.transaction() as conn:
            existing = self._db.fetch_one(conn, self._existing_sql(), (attempt.attempt_id,))
            if existing is not None:
                return self._same_remote(existing, publication)
            try:
                current, job = self._attempts.require_authority_in_transaction(
                    conn, session=session, run_id=run_id, claim=claim,
                )
            except ConflictError:
                existing = self._db.fetch_one(conn, self._existing_sql(), (attempt.attempt_id,))
                if existing is not None:
                    return self._same_remote(existing, publication)
                raise
            if (job["state"] != JobState.RUNNING or job["stage_id"] != stage.stage_id
                    or current.snapshot_hash != run.snapshot_hash
                    or current.workflow_sha256 != run.workflow_sha256):
                raise ConflictError("当前 Job 与远程待发布证据不一致")
            workflow = read_workflow(self._db, conn, current)
            if approved_inputs(self._db, conn, current, workflow, stage, claim.job) != publication.inputs:
                raise ArtifactIntegrityError("远程发布时依赖与批准引用不一致")
            self._require_remote_simulation_in_transaction(
                conn, publication=publication, claim=claim, result_digest=collected_digest,
                receipt_checksum=receipt.payload_checksum, worker_id=session.worker_id,
            )
            self._staging.require_registered_in_transaction(conn, result)
            self._attempts.finish_publication_in_transaction(conn, current, job, publication=publication)
        return publication

    @staticmethod
    def _same_remote(row: dict[str, Any], expected: StagePublication) -> StagePublication:
        actual = StagePublication.from_row(row)
        left, right = actual.simulation, expected.simulation
        same_inputs = (actual.inputs.keys() == expected.inputs.keys()
                       and all(actual.inputs[name].checksum == expected.inputs[name].checksum
                               for name in actual.inputs))
        if (not isinstance(left, RemoteSimulationEvidence)
                or not isinstance(right, RemoteSimulationEvidence)
                or actual.attempt != expected.attempt or actual.snapshot_hash != expected.snapshot_hash
                or actual.stage_id != expected.stage_id or actual.remote_execution_id != expected.remote_execution_id
                or actual.outcome != expected.outcome or not same_inputs
                or left.result.checksum != right.result.checksum
                or left.expected_tests != right.expected_tests or left.counts != right.counts
                or left.provider_version_id != right.provider_version_id
                or left.input_digest != right.input_digest):
            raise ConflictError("该远程 Attempt 已有不同的阶段发布记录")
        return actual

    def _require_remote_simulation_in_transaction(
        self, conn: Any, *, publication: StagePublication, claim: ClaimResult,
        result_digest: str, receipt_checksum: str, worker_id: str,
    ) -> None:
        evidence = publication.simulation
        if not isinstance(evidence, RemoteSimulationEvidence) or publication.remote_execution_id is None:
            raise ArtifactIntegrityError("远程发布没有远端仿真证据")
        a = publication.attempt
        remote = self._db.fetch_one(
            conn, "SELECT scope_key,run_id,stage_id,attempt_id,provider_version_id,transport,state,input_digest,"
            "attempt_identity,fencing_token,outcome_code,remote_job_id,result_digest,finished_at "
            "FROM platform_remote_executions "
            "WHERE execution_id=%s AND scope_key=%s",
            (publication.remote_execution_id, a.scope.scope_key),
        )
        receipt = self._db.fetch_one(
            conn, "SELECT scope_key,run_id,stage_id,kind,transport,seq,payload_checksum,payload_json,actor "
            "FROM platform_execution_receipts WHERE execution_id=%s AND seq=%s",
            (publication.remote_execution_id, evidence.collect_receipt_seq),
        )
        if remote is None or receipt is None:
            raise ArtifactIntegrityError("远程执行台账或 collect 回执在发布事务内缺失")
        try:
            receipt_payload = json.loads(receipt["payload_json"])
            receipt_payload_valid = (isinstance(receipt_payload, dict)
                                     and receipt_row_digest(receipt_payload) == receipt_checksum)
        except (TypeError, ValueError):
            receipt_payload_valid = False
        if (not receipt_payload_valid
                or (remote["scope_key"], remote["run_id"], remote["stage_id"], remote["attempt_id"],
                    remote["provider_version_id"], remote["transport"], remote["state"], remote["input_digest"],
                    remote["attempt_identity"], remote["fencing_token"], remote["outcome_code"],
                    remote["result_digest"])
                != (a.scope.scope_key, a.run_id, publication.stage_id, a.attempt_id,
                    evidence.provider_version_id, "remote_provider", ExecutionState.SUCCEEDED.value,
                    evidence.input_digest,
                    remote_simulation_attempt_identity(
                        scope_key=a.scope.scope_key, run_id=a.run_id, stage_id=publication.stage_id,
                        attempt_id=a.attempt_id, job_id=a.job_id, fence=a.fence,
                        snapshot_hash=publication.snapshot_hash,
                    ), a.fence, AdapterStatus.OK.value, result_digest)
                or remote["finished_at"] is None or remote["remote_job_id"] is None
                or (receipt["scope_key"], receipt["run_id"], receipt["stage_id"], receipt["kind"],
                    receipt["transport"], receipt["seq"], receipt["payload_checksum"], receipt["actor"])
                != (a.scope.scope_key, a.run_id, publication.stage_id, "collect", "remote_provider",
                    evidence.collect_receipt_seq, receipt_checksum, worker_id)):
            raise ArtifactIntegrityError("遠程执行台账或 collect 回执在发布事务内未能复核")

    def publish(
        self, *, session: WorkerSession, run_id: str, claim: ClaimResult, container_execution_id: str,
        result: StagedArtifact, tool: StagedArtifact, receipt: StagedArtifact, trace: StagedArtifact,
        frozen_runtime: StagedArtifact | None = None, attachments: tuple[StagedArtifact, ...] = (),
    ) -> StagePublication:
        """复验不可覆盖的对象字节；锁内只检查绑定的身份与数据库状态，不持锁调 MinIO。"""
        verified = self._stages.prepare_inputs(run_id=run_id, job=claim.job)
        run, stage = verified.run, verified.stage
        # 发布前用 Run 自己的冻结输入把阶段图算回来：已发布 DAG 的阶段只能按合同
        # 发布，不能默默退回遗留常量（那等于拿另一张图的合同认证这份证据）。
        plan = None if self._plans is None else self._plans.plan_for_run(run)
        attempt = attempt_namespace(run_id, claim)
        refs_to_check = (result, tool, receipt, trace, *attachments)
        if frozen_runtime is not None:
            refs_to_check = (*refs_to_check, frozen_runtime)
        if attempt.scope != session.scope or any(ref.attempt != attempt for ref in refs_to_check):
            raise ConflictError("发布候选不属于本次领取")
        snapshot = verified.binding.snapshot
        profile = dict(profile=run.spec.runtime_profile, version=run.spec.runtime_profile_version)
        if requires_frozen_simulation(**profile) != (frozen_runtime is not None):
            raise ArtifactIntegrityError("冻结回执与登记 Runtime 合同不一致")
        design, advanced_kind, netlist = None, None, None
        if stage.kind is StageKind.LINT:
            require_lint_stage(stage, plan=plan, **profile)
            bundle = lint_input(snapshot)
            port, artifact_type = LINT_PORT, LINT_ARTIFACT_TYPE
        elif stage.kind is StageKind.SIMULATION:
            design = simulation_design(stage, top=snapshot.body.top_module, plan=plan, **profile)
            bundle = simulation_input({"simulation": {"design": design}}, snapshot)
            port, artifact_type = SIMULATION_PORT, SIMULATION_ARTIFACT_TYPE
        else:
            advanced_kind = require_advanced_stage(stage, top=snapshot.body.top_module, plan=plan, **profile)
            port, artifact_type = ADVANCED_PORTS[stage.kind]
            bundle = simulation_input({"simulation": {"design": snapshot.body.top_module}}, snapshot)
            if stage.kind is StageKind.NETLIST:
                input_name = (_published_dependency_name(plan, stage)
                              if plan is not None else _ADVANCED_INPUTS[stage.kind][0])
                netlist = next((raw for name, _, raw in verified.dependencies if name == input_name), None)
                if netlist is None:
                    raise ArtifactIntegrityError("网表阶段缺少权威综合输出")
        expected_input = (sha256_of(netlist) if netlist is not None else
                          text_bundle_digest(bundle.model_dump(mode="json")) if bundle is not None else None)
        if expected_input is None or self._objects.read_verified(receipt) != expected_input.encode("ascii"):
            raise ArtifactIntegrityError("容器读取的输入与固定快照或权威依赖不一致")
        has_waveform = (stage.kind is StageKind.SIMULATION
                        and (profile["profile"], profile["version"]) in WAVEFORM_RELEASES)
        if ((advanced_kind is None and (result.name != port or len(attachments) != int(has_waveform)))
                or (tool.name, receipt.name, trace.name) != ("tool_execution", "input_receipt", "tool_trace")):
            raise ArtifactIntegrityError("暂存名称不属于登记阶段合同")
        raw = self._objects.read_verified(result)
        proof = None
        try:
            execution = ToolExecution.model_validate_json(self._objects.read_verified(tool))
            observed = read_tool_trace(self._objects.read_verified(trace))
            if stage.kind is StageKind.LINT:
                observed.require_lint(execution)
            elif stage.kind is StageKind.SIMULATION:
                observed.require_simulation(execution)
                if has_waveform:
                    verify_waveform(self._objects.read_verified(attachments[0]), execution.argv)
            if frozen_runtime is not None:
                if (frozen_runtime.name != FROZEN_RUNTIME_NAME or frozen_runtime.filename != FROZEN_RUNTIME_FILENAME
                        or frozen_runtime.size_bytes > FROZEN_RUNTIME_LIMIT):
                    raise ValueError("冻结回执的暂存引用无效")
                proof = FrozenSimulationReceipt.model_validate_json(self._objects.read_verified(frozen_runtime))
                proof.verify(run=run, execution_id=container_execution_id, trace=observed, xml=raw)
        except ValueError as exc:
            raise ArtifactIntegrityError("逐工具回执无法解析或与登记阶段不符") from exc
        if execution.timed_out:
            raise ArtifactIntegrityError("已超时工具回执不具备发布资格")
        refs = dict(result=result, tool_execution=tool, input_receipt=receipt, tool_trace=trace)
        lint, simulation, advanced = None, None, None
        if advanced_kind is not None:
            try:
                native = {result.name: raw} | {ref.name: self._objects.read_verified(ref) for ref in attachments}
                verdict, metrics = assess_advanced(advanced_kind, top=snapshot.body.top_module, raw=native,
                                                   trace=observed, execution=execution, upstream_netlist=netlist)
                advanced = AdvancedEvidence(kind=stage.kind, verdict=verdict, attachments=attachments,
                                            metrics=metrics, **refs)
            except (ValueError, OSError, ConfigurationError, ResultEvidenceError) as exc:
                raise ArtifactIntegrityError("无法复验登记阶段的原生证据") from exc
        elif design is None:
            if raw != lint_report(execution):
                raise ArtifactIntegrityError("原生静态检查日志与工具回执不一致")
            errors, warnings = lint_diagnostic_counts(execution.combined_output)
            lint = LintEvidence(exit_code=execution.exit_code, errors=errors, warnings=warnings, **refs)
            verdict = lint.verdict
        else:
            expected = plan.expected_tests if plan is not None else managed_visible_test_count(design)
            assessment = assess_results_bytes(raw, expected_tests=expected)
            simulation = SimulationEvidence(expected_tests=expected, counts=assessment.counts,
                                            frozen_runtime=frozen_runtime,
                                            waveform=attachments[0] if has_waveform else None, **refs)
            verdict = assessment.verdict
        if verdict == Verdict.PASS and execution.ok:
            outcome = JobOutcome.PASSED
        elif verdict == Verdict.FAIL:
            outcome = JobOutcome.FAILED
        else:
            raise ArtifactIntegrityError("原生证据不具备可发布结论")
        outputs = ()
        if outcome is JobOutcome.PASSED:
            output = next(ref for ref in (result, *attachments) if ref.name == port)
            outputs = (PublishedOutput(ref=output, artifact_type=artifact_type),)
        publication = StagePublication(
            attempt=attempt, session_id=session.session_id, snapshot_hash=run.snapshot_hash,
            stage_id=stage.stage_id, container_execution_id=container_execution_id, outcome=outcome,
            outputs=outputs,
            inputs={name: ref for name, ref, _ in verified.dependencies},
            simulation=simulation, lint=lint, advanced=advanced,
            netlist_retry_image_id=self.netlist_retry_image(run, stage, claim),
        )
        with self._db.transaction() as conn:
            # 同一会话/Attempt/证据重放是纯读。首次提交仍须通过完整授权。
            existing = self._db.fetch_one(conn, self._existing_sql(), (attempt.attempt_id,))
            if existing is not None:
                return self._same(existing, publication)
            try:
                current, job = self._attempts.require_authority_in_transaction(
                    conn, session=session, run_id=run_id, claim=claim,
                )
            except ConflictError:
                existing = self._db.fetch_one(conn, self._existing_sql(), (attempt.attempt_id,))
                if existing is not None:
                    return self._same(existing, publication)
                raise
            if (job["state"] != JobState.RUNNING or job["stage_id"] != stage.stage_id
                    or current.snapshot_hash != run.snapshot_hash or current.workflow_sha256 != run.workflow_sha256):
                raise ConflictError("当前 Job 与待发布证据不一致")
            workflow = read_workflow(self._db, conn, current)
            if approved_inputs(self._db, conn, current, workflow, stage, claim.job) != publication.inputs:
                raise ArtifactIntegrityError("发布时依赖与批准引用不一致")
            container = self._require_container(conn, publication, claim)
            if publication.netlist_retry_image_id is not None and (
                container["image_id"] != publication.approved_container_image(current, round_=claim.attempt.attempt)
            ):
                raise ArtifactIntegrityError("原理图重试证据与批准镜像不符")
            if proof is not None and (container["container_id"], container["image_id"]) != (
                proof.container_id, proof.image_id,
            ):
                raise ArtifactIntegrityError("冻结回执未关联同 Attempt 的权威容器")
            for ref in publication.artifacts():
                self._staging.require_registered_in_transaction(conn, ref)
            self._insert_tool_calls(conn, publication, session=session, image_id=container["image_id"],
                                    trace_ref=trace, trace=observed)
            self._attempts.finish_publication_in_transaction(conn, current, job, publication=publication)
        return publication

    @staticmethod
    def _existing_sql() -> str:
        return "SELECT * FROM platform_unified_stage_publications WHERE attempt_id=%s"

    @staticmethod
    def _same(row: dict[str, Any], expected: StagePublication) -> StagePublication:
        actual = StagePublication.from_row(row)
        if actual != expected:
            raise ConflictError("该 Attempt 已有不同的发布记录")
        return actual

    def _require_container(
        self, conn: Any, publication: StagePublication, claim: ClaimResult,
    ) -> dict[str, Any]:
        a = publication.attempt
        container = self._db.fetch_one(
            conn, "SELECT * FROM platform_executions WHERE execution_id=%s AND scope_key=%s AND job_id=%s "
            "AND attempt=%s AND fencing_token=%s AND finished_at IS NOT NULL",
            (publication.container_execution_id, a.scope.scope_key, a.job_id, claim.attempt.attempt, a.fence),
        )
        if (container is None or container["state"] != ContainerState.EXITED or container["oom_killed"] != 0
                or container["exit_code"] is None or not container["image_id"]
                or container["stage"] != publication.kind
                or (container["tenant_id"], container["project_id"], container["workspace_id"],
                    container["owner_subject"], container["subject"]) != (
                    a.scope.tenant, a.scope.project, a.scope.workspace, a.scope.owner, claim.job.subject,
                ) or (publication.outcome == JobOutcome.PASSED and container["exit_code"] != 0)
                or (publication.kind in {StageKind.LINT, StageKind.FORMAL} and publication.outcome == JobOutcome.FAILED
                    and container["exit_code"] != 1)):
            raise ArtifactIntegrityError("逐工具证据未关联同 Attempt 的正常停止容器")
        persisted = self._db.fetch_one(conn, "SELECT request_json FROM platform_jobs WHERE job_id=%s", (a.job_id,))
        if persisted is None or json.loads(persisted["request_json"]) != {
            "payload": claim.job.request, "resources": claim.job.requested.model_dump(),
        }:
            raise ArtifactIntegrityError("发布使用的作业请求与持锁记录不一致")
        return container

    def _insert_tool_calls(
        self, conn: Any, publication: StagePublication, *, session: WorkerSession,
        image_id: str, trace_ref: StagedArtifact, trace: ToolTrace,
    ) -> None:
        attempt = publication.attempt
        for ordinal, call in enumerate(trace.calls, start=1):
            self._db.execute(
                conn, "INSERT INTO platform_unified_tool_executions "
                "(attempt_id,ordinal,scope_key,run_id,job_id,fencing_token,session_id,worker_id,"
                "container_execution_id,command_key,image_id,trace_sha256,call_json) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (attempt.attempt_id, ordinal, attempt.scope.scope_key, attempt.run_id, attempt.job_id, attempt.fence,
                 session.session_id, session.worker_id, publication.container_execution_id,
                 call.execution.command_key, image_id, trace_ref.checksum, call.model_dump_json()),
            )
