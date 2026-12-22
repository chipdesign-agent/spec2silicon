"""从已发布的统一 Manifest、Execution 和原生字节重建回归样本。"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import Field

from app.design.binding import DesignBindingRef, RunBindingService, VerifiedBinding
from app.errors import (
    ArtifactIntegrityError,
    ConfigurationError,
    ConflictError,
    ResourceNotFoundError,
    ResultEvidenceError,
)
from app.models.enums import Verdict
from app.models.execution import ExecutionResult
from app.models.results import SimulationCounts
from app.models.rtl_bundle import text_bundle_digest
from app.persistence.platform_db import PlatformDatabase
from app.sandbox.models import ContainerState
from app.scheduling.design_jobs import lint_input, simulation_input
from app.scheduling.models import JobOutcome
from app.scheduling.stage_scheduler import read_workflow
from app.scheduling.unified_publication import ADVANCED_RELEASE, require_advanced_stage
from app.security.scope import ResourceScope
from app.storage.artifact_store import sha256_of
from app.storage.unified_artifacts import UnifiedArtifactBytes
from app.tools.eda.job_advanced import assess_advanced
from app.tools.eda.job_simulation import verify_waveform
from app.tools.eda.results_xml import assess_results_bytes, testcase_verdicts
from app.tools.eda.tool_trace import ObservedToolCall, ToolTrace, read_tool_trace
from app.tools.eda.verilator import lint_diagnostic_counts, lint_report
from app.workflow.unified.evidence import (
    ADVANCED_PORTS,
    FrozenSimulationReceipt,
    RemoteSimulationEvidence,
    StagePublication,
    requires_frozen_simulation,
    select_inputs,
)
from app.workflow.unified.manifest import RunManifestStore
from app.workflow.unified.models import (
    Checksum,
    Contract,
    LogicalRun,
    Name,
    RunState,
    StableId,
    StageKind,
    StageSpec,
    StageState,
    Workflow,
)
from app.workflow.unified.runs import LogicalRunStore


class StageSample(Contract):
    stage_id: Name
    state: StageState
    result_sha256: Checksum | None = None
    execution_sha256: Checksum | None = None
    trace_sha256: Checksum | None = None
    receipt_sha256: Checksum | None = None
    image_id: Checksum | None = None
    tool_versions: dict[str, Checksum] = Field(default_factory=dict)
    expected_tests: int | None = Field(default=None, gt=0)
    counts: SimulationCounts | None = None
    tests: tuple[tuple[str, str, Verdict], ...] = Field(default=(), max_length=256)
    lint_diagnostics: tuple[int, int] | None = None
    verification_digest: Checksum | None = Field(default=None, exclude_if=lambda value: value is None)
    runtime_digest: Checksum | None = Field(default=None, exclude_if=lambda value: value is None)
    native_metrics: dict[str, int | dict[str, int]] | None = Field(default=None, exclude_if=lambda v: v is None)
    native_artifacts: dict[str, Checksum] | None = Field(default=None, exclude_if=lambda v: v is None)


class RegressionSample(Contract):
    schema_version: Literal[1] = 1
    run_id: StableId
    manifest_version: int = Field(gt=0)
    manifest_sha256: Checksum
    state: RunState
    design_id: StableId
    revision_id: StableId
    snapshot_hash: Checksum
    binding_checksum: Checksum
    rtl_digest: Checksum
    inputs_digest: Checksum
    parameters_digest: Checksum
    workflow_digest: Checksum
    runtime_profile: Name
    runtime_profile_version: int
    approved_resources_digest: Checksum
    # 必须来自冻结依赖与实测回执，不能从当前 checkout 或声明配置反推。
    verification_digest: Checksum | None = None
    runtime_digest: Checksum | None = None
    stages: tuple[StageSample, ...]

    @property
    def checksum(self) -> str:
        return text_bundle_digest(self.model_dump(mode="json"))


class RegressionEvidenceReader:
    def __init__(self, database: PlatformDatabase, *, runs: LogicalRunStore, bindings: RunBindingService,
                 manifests: RunManifestStore, objects: UnifiedArtifactBytes) -> None:
        self._db = database
        self._runs = runs
        self._bindings = bindings
        self._manifests = manifests
        self._objects = objects

    def read(self, *, scope: ResourceScope, run_id: str, version: int) -> RegressionSample:
        run = self._runs.get(scope=scope, run_id=run_id)
        if run is None or run.scope != scope:
            raise ResourceNotFoundError("统一 Run 不存在")
        reference = DesignBindingRef(run.design_revision_id, run.snapshot_hash, run.binding_checksum)
        binding = self._bindings.verify(run_id=run_id, scope=scope, reference=reference)
        if (binding.binding.design_id, binding.binding.created_by, binding.binding.run_overrides) != (
            run.design_id, run.actor, run.spec.binding_overrides(),
        ):
            raise ArtifactIntegrityError("逻辑 Run 的身份或批准配置与绑定不符")
        ref, raw = self._manifests.read_version(scope=scope, run_id=run_id, version=version)
        try:
            body = json.loads(raw)
            if body["schema_version"] != 2:
                raise ResourceNotFoundError("该历史 Manifest 不具备统一回归身份")
            stable = run.model_dump(mode="json", exclude={
                "manifest", "finished_at", "generation", "state", "cancel_requested_at",
            })
            identity = dict(body["run"])
            identity.pop("cancel_requested_at", None)
            if identity != stable or body["generation"] != version:
                raise ValueError("清单身份与逻辑 Run 不一致")
            with self._db.connection() as conn:
                workflow = read_workflow(self._db, conn, run)
                ledger = self._db.fetch_one(
                    conn, "SELECT state FROM platform_unified_run_manifests "
                    "WHERE scope_key=%s AND run_id=%s AND generation=%s", (scope.scope_key, run_id, version),
                )
            if ledger != {"state": body["state"]} or tuple(s["stage_id"] for s in body["stages"]) != (
                workflow.stage_order()
            ):
                raise ValueError("清单代次、结论或阶段与正式账本不一致")
            specs = {spec.stage_id: spec for spec in workflow.stages}
            records: list[StageSample] = []
            publications: dict[str, StagePublication] = {}
            for stage in body["stages"]:
                spec = specs[stage["stage_id"]]
                records.append(self._stage(run, binding, workflow, spec, stage, publications))
            stages = tuple(records)
        except (KeyError, TypeError, ValueError, OSError,
                ConfigurationError, ConflictError, ResultEvidenceError) as exc:
            raise ArtifactIntegrityError("回归样本的清单或原生回执无效") from exc
        snapshot = binding.snapshot
        design = snapshot.body
        # 有证样本必须完整覆盖工作流，旧 Manifest 的两个摘要继续保持空值。
        def combined(field: Literal["verification_digest", "runtime_digest"]) -> str | None:
            values = {stage.stage_id: getattr(stage, field) for stage in stages}
            return text_bundle_digest(values) if values and all(values.values()) else None

        return RegressionSample(
            run_id=run_id, manifest_version=version, manifest_sha256=ref.checksum,
            state=RunState(body["state"]), design_id=run.design_id, revision_id=run.design_revision_id,
            snapshot_hash=run.snapshot_hash, binding_checksum=run.binding_checksum,
            rtl_digest=snapshot.revision.files_digest,
            inputs_digest=text_bundle_digest({
                "entry_file": design.entry_file, "top": design.top_module,
                "compile_order": snapshot.manifest["compile_order"], "include_dirs": design.include_dirs,
                "declared_ports": snapshot.manifest.get("declared_ports"),
                "constraints": snapshot.manifest["constraints"],
                "configuration": design.design_configuration.model_dump(mode="json"),
                "simulation": run.spec.overrides.simulation.model_dump(mode="json"),
            }),
            parameters_digest=text_bundle_digest(design.parameters), workflow_digest=workflow.checksum,
            runtime_profile=run.spec.runtime_profile, runtime_profile_version=run.spec.runtime_profile_version,
            approved_resources_digest=text_bundle_digest(run.spec.approved_resources.model_dump(mode="json")),
            verification_digest=combined("verification_digest"), runtime_digest=combined("runtime_digest"),
            stages=stages,
        )

    def _stage(
        self, run: LogicalRun, binding: VerifiedBinding, workflow: Workflow, spec: StageSpec,
        stage: dict[str, Any], publications: dict[str, StagePublication],
    ) -> StageSample:
        stage_id, state = spec.stage_id, StageState(stage["state"])
        if stage["publication"] is None:
            if state is StageState.PASSED:
                raise ValueError("通过阶段缺少发布")
            return StageSample(stage_id=stage_id, state=state)
        publication = StagePublication.model_validate(stage["publication"])
        a, job = publication.attempt, stage["job"]
        if (a.scope, a.run_id, publication.stage_id, publication.snapshot_hash, publication.kind,
                publication.outcome) != (run.scope, run.run_id, stage_id, run.snapshot_hash, spec.kind, state.value):
            raise ValueError("发布身份或结论与 Manifest 不一致")
        if (job["job_id"], job["outcome"], job["attempt"]) != (
            a.job_id, publication.outcome, {"attempt_id": a.attempt_id, "fence": a.fence},
        ):
            raise ValueError("发布不是该 Manifest 固定的 Job 和 Attempt")
        native = publication.native
        if isinstance(native, RemoteSimulationEvidence):
            raise ResultEvidenceError("回归指纹暂未包含远程 Provider 的执行环境身份")
        if native.tool_trace is None:
            raise ValueError("发布缺少逐工具轨迹")
        raw = {artifact.name: self._objects.read_verified(artifact) for artifact in publication.artifacts()}
        if select_inputs(workflow, stage_id, publications, pinned=frozenset(publication.inputs)) != publication.inputs:
            raise ValueError("发布依赖不是该代次固定的上游输出")
        dependencies = {name: self._objects.read_verified(ref) for name, ref in publication.inputs.items()}
        trace = read_tool_trace(raw[native.tool_trace.name])
        execution = ExecutionResult.model_validate_json(raw[native.tool_execution.name])
        container = self._verify_execution(run, publication, job["round"], trace)
        result = raw[native.result.name]
        proof: dict[str, Any] = {}
        upstream_netlist = None
        top = binding.snapshot.body.top_module
        if publication.simulation is not None:
            trace.require_simulation(execution)
            bundle = simulation_input({"simulation": {"design": top}}, binding.snapshot)
            assessment = assess_results_bytes(result, expected_tests=publication.simulation.expected_tests)
            if assessment.counts != publication.simulation.counts:
                raise ValueError("XML 计数与发布不一致")
            verdict = assessment.verdict
            proof = {"counts": assessment.counts, "tests": testcase_verdicts(result),
                     "expected_tests": publication.simulation.expected_tests}
            wave = publication.simulation.waveform
            if (wave is not None) != ((run.spec.runtime_profile, run.spec.runtime_profile_version) == ADVANCED_RELEASE):
                raise ValueError("仿真波形与固定 Runtime 合同不一致")
            if wave is not None:
                verify_waveform(raw[wave.name], execution.argv)
                proof["native_artifacts"] = {wave.name: wave.checksum}
            frozen = publication.simulation.frozen_runtime
            if requires_frozen_simulation(run.spec.runtime_profile, run.spec.runtime_profile_version) != (
                frozen is not None
            ):
                raise ValueError("冻结回执与固定 Runtime 合同不一致")
            if frozen is not None:
                receipt = FrozenSimulationReceipt.model_validate_json(raw[frozen.name])
                receipt.verify(run=run, execution_id=publication.container_execution_id, trace=trace, xml=result)
                if (receipt.container_id, receipt.image_id) != (container["container_id"], container["image_id"]):
                    raise ValueError("冻结回执没有绑定权威的容器执行")
                proof.update(verification_digest=text_bundle_digest(receipt.inputs.model_dump(mode="json")),
                             runtime_digest=text_bundle_digest(receipt.runtime.model_dump(mode="json")))
        elif (lint := publication.lint) is not None:
            trace.require_lint(execution)
            bundle = lint_input(binding.snapshot)
            if result != lint_report(execution) or (
                execution.exit_code, *lint_diagnostic_counts(execution.combined_output)
            ) != (lint.exit_code, lint.errors, lint.warnings):
                raise ValueError("原生 Lint 回执与正式结论不符")
            verdict = lint.verdict
            proof = {"lint_diagnostics": (lint.errors, lint.warnings)}
        elif (advanced := publication.advanced) is not None:
            kind = require_advanced_stage(spec, profile=run.spec.runtime_profile,
                                          version=run.spec.runtime_profile_version, top=top)
            bundle = simulation_input({"simulation": {"design": top}}, binding.snapshot)
            if spec.kind is StageKind.NETLIST:
                upstream_netlist = dependencies[ADVANCED_PORTS[StageKind.SYNTHESIS][0]]
            refs = (advanced.result, *advanced.attachments)
            verdict, metrics = assess_advanced(kind, top=top, raw={ref.name: raw[ref.name] for ref in refs},
                                               trace=trace, execution=execution, upstream_netlist=upstream_netlist)
            if (verdict, metrics) != (advanced.verdict, advanced.metrics):
                raise ValueError("原生报告与登记结论或指标不一致")
            proof = {"native_metrics": metrics, "native_artifacts": {ref.name: ref.checksum for ref in refs}}
        else:
            raise ValueError("未登记的原生证据")
        expected_input = (sha256_of(upstream_netlist) if upstream_netlist is not None else
                          text_bundle_digest(bundle.model_dump(mode="json")) if bundle is not None else None)
        if expected_input is None or raw[native.input_receipt.name] != expected_input.encode("ascii"):
            raise ValueError("容器输入回执与固定快照或上游输出不符")
        expected = Verdict.PASS if publication.outcome is JobOutcome.PASSED else Verdict.FAIL
        if verdict is not expected or execution.timed_out or (expected is Verdict.PASS and not execution.ok):
            raise ValueError("逐工具回执与原生结论不符")
        publications[stage_id] = publication
        return StageSample(
            stage_id=stage_id, state=state, result_sha256=native.result.checksum,
            execution_sha256=native.tool_execution.checksum, trace_sha256=native.tool_trace.checksum,
            receipt_sha256=native.input_receipt.checksum, image_id=container["image_id"],
            tool_versions={
                call.execution.command_key: text_bundle_digest({"version": call.execution.combined_output.strip()})
                for call in trace.calls[:-1] if call.execution.ok
            }, **proof,
        )

    def _verify_execution(self, run: LogicalRun, publication: StagePublication, round_: int,
                          trace: ToolTrace) -> dict[str, Any]:
        a = publication.attempt
        with self._db.connection() as conn:
            row = self._db.fetch_one(
                conn, "SELECT * FROM platform_unified_stage_publications WHERE attempt_id=%s", (a.attempt_id,),
            )
            container = self._db.fetch_one(
                conn, "SELECT * FROM platform_executions WHERE execution_id=%s AND scope_key=%s AND job_id=%s "
                "AND attempt=%s AND fencing_token=%s AND finished_at IS NOT NULL",
                (publication.container_execution_id, a.scope.scope_key, a.job_id, round_, a.fence),
            )
            executions = self._db.fetch_all(
                conn, "SELECT * FROM platform_unified_tool_executions WHERE attempt_id=%s ORDER BY ordinal",
                (a.attempt_id,),
            )
        if row is None or StagePublication.from_row(row) != publication:
            raise ValueError("Manifest 引用的 Attempt 发布未登记")
        if (container is None or container["state"] != ContainerState.EXITED or container["oom_killed"] != 0
                or container["exit_code"] is None or container["stage"] != publication.kind
                or (container["tenant_id"], container["project_id"], container["workspace_id"],
                    container["owner_subject"], container["subject"]) != (
                    a.scope.tenant, a.scope.project, a.scope.workspace, a.scope.owner, run.actor)
                or (publication.outcome is JobOutcome.PASSED and container["exit_code"] != 0)
                or (publication.outcome is JobOutcome.FAILED and publication.kind is not StageKind.SIMULATION
                    and container["exit_code"] != 1)):
            raise ValueError("逐工具回执未关联同作用域的正常停止容器")
        image = container["image_id"]
        key_names = ("ordinal", "scope_key", "run_id", "job_id", "fencing_token", "session_id",
                     "container_execution_id", "command_key", "image_id", "trace_sha256")
        trace_ref = publication.native.tool_trace
        if (image != publication.approved_container_image(run, round_=round_)
                or trace_ref is None or len(executions) != len(trace.calls)):
            raise ValueError("实际镜像或逐工具记录与发布不符")
        for ordinal, (entry, call) in enumerate(zip(executions, trace.calls, strict=True), start=1):
            expected = (ordinal, a.scope.scope_key, a.run_id, a.job_id, a.fence, publication.session_id,
                        publication.container_execution_id, call.execution.command_key, image, trace_ref.checksum)
            if tuple(entry[key] for key in key_names) != expected or (
                ObservedToolCall.model_validate_json(entry["call_json"]) != call
            ):
                raise ValueError("实际工具记录与轨迹不符")
        return container
