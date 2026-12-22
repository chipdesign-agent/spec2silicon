"""持久发布记录与 DAG 输入选择；对象存在本身不授予依赖资格。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, Self

from pydantic import Field, model_validator

from app.errors import ArtifactIntegrityError
from app.models.enums import ArtifactKind, Verdict
from app.models.results import SimulationCounts, derive_simulation_verdict
from app.persistence.platform_db import PlatformDatabase
from app.sandbox.models import RuntimeObservation
from app.scheduling.models import JobOutcome
from app.storage.unified_artifacts import AttemptNamespace, StagedArtifact
from app.tools.eda.job_advanced import ARTIFACTS as ADVANCED_ARTIFACTS
from app.tools.eda.job_simulation import (
    FROZEN_FIFO_COMMAND,
    WAVEFORM_FILENAME,
    WAVEFORM_LIMIT,
    WAVEFORM_NAME,
    FrozenFifoInputs,
)
from app.tools.eda.tool_trace import ToolTrace
from app.workflow.unified.models import (
    MANAGED_IMAGE_ID_KEY,
    Checksum,
    Contract,
    LogicalRun,
    Name,
    StableId,
    StageKind,
    Workflow,
)

FROZEN_FIFO_RELEASE = ("managed-simulation", 2)
FROZEN_RUNTIME_NAME = "frozen_simulation"
FROZEN_RUNTIME_FILENAME = "frozen_simulation.json"
FROZEN_RUNTIME_LIMIT = 8192
FROZEN_MOUNTS = (("/src/design", True), ("/src/scratch", False))


def requires_frozen_simulation(profile: str, version: int) -> bool:
    return (profile, version) == FROZEN_FIFO_RELEASE


class FrozenSimulationReceipt(Contract):
    """由控制器在容器退出后生成，容器只能提供其内置输入描述。"""

    schema_version: Literal[1] = 1
    container_execution_id: StableId
    container_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    image_id: Checksum
    inputs: FrozenFifoInputs
    runtime: RuntimeObservation

    def verify(
        self, *, run: LogicalRun, execution_id: str, trace: ToolTrace, xml: bytes,
    ) -> None:
        spec = run.spec
        resources = spec.approved_resources
        config = self.runtime
        if (not requires_frozen_simulation(spec.runtime_profile, spec.runtime_profile_version)
                or self.container_execution_id != execution_id
                or self.image_id != spec.approved_toolchain.declared_versions.get(MANAGED_IMAGE_ID_KEY)
                or config.argv != FROZEN_FIFO_COMMAND or config.workdir != "/src"
                or config.mount_targets != FROZEN_MOUNTS or config.user.startswith("0:")
                or config.nano_cpus != resources.cpus * 10**9
                or config.memory_bytes != resources.memory_mib * 1024**2 or config.pids_limit != 256):
            raise ValueError("冻结仿真回执与批准镜像、隔离配置或资源不符")
        self.inputs.verify_execution(trace, xml)


class PublishedOutput(Contract):
    artifact_type: Name
    ref: StagedArtifact


class SimulationEvidence(Contract):
    expected_tests: int = Field(gt=0)
    counts: SimulationCounts
    result: StagedArtifact
    tool_execution: StagedArtifact
    input_receipt: StagedArtifact
    tool_trace: StagedArtifact | None = None
    frozen_runtime: StagedArtifact | None = Field(default=None, exclude_if=lambda ref: ref is None)
    waveform: StagedArtifact | None = Field(default=None, exclude_if=lambda ref: ref is None)

    @model_validator(mode="after")
    def verify_waveform_ref(self) -> Self:
        if (ref := self.waveform) is not None and (
            self.frozen_runtime is not None or ref.kind is not ArtifactKind.WAVEFORM
            or (ref.name, ref.filename) != (WAVEFORM_NAME, WAVEFORM_FILENAME)
            or not 0 < ref.size_bytes <= WAVEFORM_LIMIT
        ):
            raise ValueError("波形引用不符合登记仿真合同")
        return self

    @property
    def verdict(self) -> Verdict:
        return derive_simulation_verdict(self.counts, self.expected_tests)


class RemoteSimulationEvidence(Contract):
    """Remote simulation evidence linked to one approved collect receipt."""

    expected_tests: int = Field(gt=0)
    counts: SimulationCounts
    result: StagedArtifact
    provider_version_id: StableId
    collect_receipt_seq: int = Field(ge=1)
    input_digest: Checksum

    @model_validator(mode="after")
    def verify_result_ref(self) -> Self:
        if self.result.kind is not ArtifactKind.RESULTS_XML or self.result.filename != "results.xml":
            raise ValueError("远程仿真必须引用真实 results.xml")
        return self

    @property
    def verdict(self) -> Verdict:
        return derive_simulation_verdict(self.counts, self.expected_tests)

    @property
    def tool_execution(self) -> None:
        return None

    @property
    def input_receipt(self) -> None:
        return None

    @property
    def tool_trace(self) -> None:
        return None


class LintEvidence(Contract):
    exit_code: int
    errors: int = Field(ge=0)
    warnings: int = Field(ge=0)
    result: StagedArtifact
    tool_execution: StagedArtifact
    input_receipt: StagedArtifact
    tool_trace: StagedArtifact

    @property
    def verdict(self) -> Verdict:
        if self.exit_code == 0 and self.errors == 0:
            return Verdict.PASS
        if self.exit_code > 0 and self.errors > 0:
            return Verdict.FAIL
        return Verdict.UNKNOWN


ADVANCED_PORTS = {
    StageKind.FORMAL: ("formal_status", "sby-status"),
    StageKind.SYNTHESIS: ("netlist_json", "yosys-netlist"),
    StageKind.NETLIST: ("netlist_svg", "schematic-svg"),
}


class AdvancedEvidence(Contract):
    kind: Literal[StageKind.FORMAL, StageKind.SYNTHESIS, StageKind.NETLIST]
    verdict: Literal[Verdict.PASS, Verdict.FAIL]
    signoff: Literal[False] = False
    simulation_pass: Literal[False] = False
    result: StagedArtifact
    attachments: tuple[StagedArtifact, ...] = Field(max_length=3)
    tool_execution: StagedArtifact
    input_receipt: StagedArtifact
    tool_trace: StagedArtifact
    metrics: dict[str, int | dict[str, int]]

    @model_validator(mode="after")
    def check_contract(self) -> Self:
        expected = ADVANCED_ARTIFACTS[self.kind]
        supplied = (self.result, *self.attachments)
        if len(expected) != len(supplied) or any(
            (ref.name, ref.filename, ref.kind) != (name, filename, kind) or not 0 < ref.size_bytes <= limit
            for ref, (name, filename, kind, limit) in zip(supplied, expected, strict=True)
        ):
            raise ValueError("原生产物引用不符合登记合同")
        fields = {
            StageKind.FORMAL: {"assertions", "covers"},
            StageKind.SYNTHESIS: {"cells", "cell_types"},
            StageKind.NETLIST: {"cells", "connection_bits"},
        }[self.kind]
        if self.metrics.keys() != fields or (self.verdict is Verdict.FAIL and self.kind is not StageKind.FORMAL):
            raise ValueError("原生结论或指标不符合登记合同")
        return self


class StagePublication(Contract):
    attempt: AttemptNamespace
    session_id: StableId
    snapshot_hash: Checksum
    stage_id: Name
    # Exactly one execution identity is present. Remote IDs refer to the
    # immutable platform_remote_executions ledger, never to a synthetic container.
    container_execution_id: StableId | None = None
    remote_execution_id: StableId | None = None
    outcome: Literal[JobOutcome.PASSED, JobOutcome.FAILED]
    outputs: tuple[PublishedOutput, ...] = Field(max_length=32)
    inputs: dict[Name, StagedArtifact] = Field(max_length=32)
    simulation: SimulationEvidence | RemoteSimulationEvidence | None = None
    lint: LintEvidence | None = None
    advanced: AdvancedEvidence | None = Field(default=None, exclude_if=lambda value: value is None)
    netlist_retry_image_id: Checksum | None = Field(default=None, exclude_if=lambda value: value is None)

    def approved_container_image(self, run: LogicalRun, *, round_: int) -> str | None:
        original = run.spec.approved_toolchain.declared_versions.get(MANAGED_IMAGE_ID_KEY)
        if self.netlist_retry_image_id is None:
            return original
        if (self.kind is not StageKind.NETLIST or round_ <= 1 or original is None
                or self.netlist_retry_image_id == original
                or (run.spec.runtime_profile, run.spec.runtime_profile_version) != ("managed-eda", 2)):
            raise ValueError("镜像替换仅适用于高级受管原理图阶段的重试")
        return self.netlist_retry_image_id

    @property
    def native(self) -> SimulationEvidence | RemoteSimulationEvidence | LintEvidence | AdvancedEvidence:
        matches = [item for item in (self.simulation, self.lint, self.advanced) if item is not None]
        if len(matches) != 1:
            raise ValueError("阶段发布必须且仅能关联一种原生证据")
        return matches[0]

    @property
    def kind(self) -> StageKind:
        native = self.native
        if isinstance(native, AdvancedEvidence):
            return native.kind
        return StageKind.LINT if isinstance(native, LintEvidence) else StageKind.SIMULATION

    @model_validator(mode="after")
    def validate_refs(self) -> Self:
        native = self.native
        if self.netlist_retry_image_id is not None and self.kind is not StageKind.NETLIST:
            raise ValueError("仅原理图发布可包含重试镜像")
        own = self.artifacts()
        result_kind = {StageKind.LINT: ArtifactKind.LOG, StageKind.SIMULATION: ArtifactKind.RESULTS_XML}.get(self.kind)
        remote = isinstance(native, RemoteSimulationEvidence)
        if ((self.container_execution_id is None) == (self.remote_execution_id is None)
                or (remote != (self.remote_execution_id is not None))
                or len({ref.name for ref in own}) != len(own) or any(ref.attempt != self.attempt for ref in own)
                or any(ref.attempt.scope != self.attempt.scope or ref.attempt.run_id != self.attempt.run_id
                       or ref.attempt.job_id == self.attempt.job_id for ref in self.inputs.values())
                or (result_kind is not None and native.result.kind is not result_kind)
                or (not remote and native.tool_execution.kind is not ArtifactKind.REPORT)
                or (not remote and native.input_receipt.kind is not ArtifactKind.REPORT)
                or (not remote and native.tool_trace is not None and (
                    native.tool_trace.name != "tool_trace" or native.tool_trace.kind is not ArtifactKind.REPORT))
                or (isinstance(self.simulation, SimulationEvidence)
                    and (frozen := self.simulation.frozen_runtime) is not None and (
                    frozen.name != FROZEN_RUNTIME_NAME or frozen.kind is not ArtifactKind.REPORT
                    or frozen.filename != FROZEN_RUNTIME_FILENAME or frozen.size_bytes > FROZEN_RUNTIME_LIMIT
                    or native.tool_trace is None))):
            raise ValueError("阶段发布的证据引用不一致")
        if (self.outcome, native.verdict) not in {(JobOutcome.PASSED, Verdict.PASS), (JobOutcome.FAILED, Verdict.FAIL)}:
            raise ValueError("阶段结论与原生报告不一致")
        if self.outcome == JobOutcome.FAILED and self.outputs:
            raise ValueError("失败阶段不得发布 DAG 输出")
        if self.advanced is not None and self.outcome is JobOutcome.PASSED:
            port, artifact_type = ADVANCED_PORTS[self.advanced.kind]
            ref = next(item for item in (native.result, *self.advanced.attachments) if item.name == port)
            if self.outputs != (PublishedOutput(artifact_type=artifact_type, ref=ref),):
                raise ValueError("成功阶段只能发布已验证的登记输出")
        if remote and self.outcome is JobOutcome.PASSED and self.outputs != (
            PublishedOutput(artifact_type="cocotb-results", ref=native.result),
        ):
            raise ValueError("远程仿真成功阶段只能发布已验证的 results.xml")
        return self

    def artifacts(self) -> tuple[StagedArtifact, ...]:
        native = self.native
        refs = (*[item.ref for item in self.outputs], native.result)
        if isinstance(native, RemoteSimulationEvidence):
            return tuple(dict.fromkeys(refs))
        refs = (*refs, native.tool_execution, native.input_receipt)
        if native.tool_trace is not None:
            refs = (*refs, native.tool_trace)
        if isinstance(self.simulation, SimulationEvidence):
            optional = (self.simulation.frozen_runtime, self.simulation.waveform)
            refs = (*refs, *(ref for ref in optional if ref is not None))
        if self.advanced is not None:
            refs = (*refs, *self.advanced.attachments)
        return tuple(dict.fromkeys(refs))

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> Self:
        try:
            evidence = cls.model_validate_json(row["publication_json"])
            a = evidence.attempt
            keys = ("attempt_id", "scope_key", "run_id", "stage_id", "job_id", "fencing_token",
                    "session_id", "snapshot_hash", "container_execution_id")
            if tuple(row[k] for k in keys) != (
                a.attempt_id, a.scope.scope_key, a.run_id, evidence.stage_id, a.job_id, a.fence,
                evidence.session_id, evidence.snapshot_hash, evidence.container_execution_id,
            ) or row.get("remote_execution_id") != evidence.remote_execution_id:
                raise ValueError("阶段发布记录键与内容不符")
        except (KeyError, TypeError, ValueError) as exc:
            raise ArtifactIntegrityError("阶段发布记录无效") from exc
        return evidence


def read_current_publications(db: PlatformDatabase, conn: Any, run: LogicalRun) -> dict[str, StagePublication]:
    """只选择 Job、实际 Attempt 及持久授权三者一致的当前终态发布。"""
    rows = db.fetch_all(
        conn, "SELECT p.*,j.outcome AS job_outcome,a.outcome AS attempt_outcome,s.state AS stage_state,s.stage_kind "
        "FROM platform_unified_stage_publications p "
        "JOIN platform_unified_stage_jobs sj ON sj.run_id=p.run_id AND sj.stage_id=p.stage_id AND sj.job_id=p.job_id "
        "JOIN platform_unified_stages s ON s.run_id=sj.run_id AND s.stage_id=sj.stage_id "
        "JOIN platform_jobs j ON j.job_id=p.job_id AND j.scope_key=p.scope_key AND j.fencing_token=p.fencing_token "
        "JOIN platform_attempts a ON a.attempt_id=p.attempt_id AND a.job_id=j.job_id "
        "AND a.fencing_token=p.fencing_token AND a.attempt=j.attempt "
        "JOIN platform_unified_attempt_leases l ON l.attempt_id=p.attempt_id AND l.scope_key=p.scope_key "
        "AND l.run_id=p.run_id AND l.job_id=p.job_id AND l.fencing_token=p.fencing_token "
        "AND l.session_id=p.session_id AND l.revoked_at IS NOT NULL "
        "WHERE p.run_id=%s AND p.scope_key=%s AND j.state='FINISHED' AND a.state='FINISHED' "
        "ORDER BY p.stage_id", (run.run_id, run.scope.scope_key),
    )
    result = {}
    for row in rows:
        evidence = StagePublication.from_row(row)
        if (evidence.attempt.scope != run.scope or evidence.snapshot_hash != run.snapshot_hash
                or evidence.stage_id in result or row["stage_kind"] != evidence.kind or not all(
                    row[key] == evidence.outcome for key in ("job_outcome", "attempt_outcome", "stage_state")
                )):
            raise ArtifactIntegrityError("当前阶段发布与 Run、Job 或 Attempt 终态不符")
        result[evidence.stage_id] = evidence
    return result


def select_inputs(
    workflow: Workflow, stage_id: str, publications: Mapping[str, StagePublication], *,
    pinned: frozenset[str] | None = None,
) -> dict[str, StagedArtifact]:
    """可选输入在派发时钉住；后续上游重试成功不改变已经批准的输入。"""
    types = {port.name: port.artifact_type for stage in workflow.stages if stage.stage_id == stage_id
             for port in stage.inputs}
    selected = {}
    for edge in workflow.edges:
        if edge.downstream_id != stage_id or (pinned is not None and edge.input_name not in pinned
                                               and not edge.required):
            continue
        source = publications.get(edge.upstream_id)
        match = next((item for item in source.outputs if item.ref.name == edge.output_name), None) if (
            source is not None and source.outcome == JobOutcome.PASSED
        ) else None
        if match is None:
            if edge.required or pinned is not None:
                raise ArtifactIntegrityError("当前阶段缺少已发布的上游输入", input_name=edge.input_name)
            continue
        if match.artifact_type != types[edge.input_name]:
            raise ArtifactIntegrityError("已发布的依赖类型与固定 Workflow 不一致")
        selected[edge.input_name] = match.ref
    if pinned is not None and selected.keys() != pinned:
        raise ArtifactIntegrityError("Job 钉住的输入与固定 Workflow 不一致")
    return selected
