"""共享运行查询服务（阶段 4a）：只读来源快照 + 统一投影。

* v2 运行只读 MySQL ``platform_runs``；列表投影不读取 MinIO，报告正文仅在详情、
  报告与 Canvas 路径按需读取并校验 checksum；
* 历史归属只来自 ``platform_legacy_runs`` 映射（:class:`LegacyMappingReader`），
  未映射条目 ``scope=None``，企业列表/详情一律不可见；
* 企业 job/execution/仿真证据走显式适配器；``run_id`` 是 job_id，身份来自平台
  记录本身，绝不从字符串前缀反推；
* 列表/详情/统计/报告/产物/Canvas 共用同一份来源快照；Canvas 只复用
  :func:`~app.canvas.snapshot.snapshot_from_report`，企业运行没有完整 v2 报告时
  返回 404，不补造阶段或结论。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from pydantic import ValidationError

from app.canvas.models import RunSnapshot
from app.canvas.snapshot import snapshot_from_report
from app.errors import ConfigurationError, ConflictError, ResourceNotFoundError
from app.models.artifacts import ArtifactRef
from app.models.run_projection import (
    ProjectedStage,
    RunLifecycle,
    RunProjection,
    RunSource,
    RunVerdict,
    VerdictSource,
)
from app.models.run_record import RunRecord
from app.models.workflow_report_v2 import WorkflowReportV2
from app.persistence.run_store import RunStore, load_report
from app.sandbox.storage import ExecutionRecord
from app.scheduling.models import JobOutcome, JobRecord, JobState
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore
from app.storage.scoped import ScopedArtifactRef, ScopedArtifactStore

DEFAULT_PAGE = 50
MAX_PAGE = 200

_V2_LIFECYCLE: dict[str, RunLifecycle] = {
    "PENDING": RunLifecycle.QUEUED,
    "RUNNING": RunLifecycle.RUNNING,
    "PASSED": RunLifecycle.FINISHED,
    "FAILED": RunLifecycle.FINISHED,
    "BLOCKED": RunLifecycle.FINISHED,
    "INTERRUPTED": RunLifecycle.INTERRUPTED,
    "ERROR": RunLifecycle.FINISHED,
}

_V2_VERDICT: dict[str, RunVerdict] = {
    "PASSED": RunVerdict.PASSED,
    "FAILED": RunVerdict.FAILED,
    "BLOCKED": RunVerdict.BLOCKED,
    "ERROR": RunVerdict.ERROR,
}

_OUTCOME_VERDICT: dict[str, RunVerdict] = {
    JobOutcome.PASSED.value: RunVerdict.PASSED,
    JobOutcome.FAILED.value: RunVerdict.FAILED,
    JobOutcome.BLOCKED.value: RunVerdict.BLOCKED,
    JobOutcome.TIMEOUT.value: RunVerdict.TIMEOUT,
    JobOutcome.OOM.value: RunVerdict.OOM,
    JobOutcome.CANCELED.value: RunVerdict.CANCELED,
}

_EVIDENCE_REF_KEYS = ("results_xml", "tool_execution", "report")


# --------------------------------------------------------------------------- 协议


class LegacyMappingReader(Protocol):
    """``platform_legacy_runs`` 的只读视图。"""

    def scope_for(self, legacy_run_id: str) -> ResourceScope | None: ...

    def list_for_scope(self, scope: ResourceScope) -> tuple[Any, ...]: ...


class JobReader(Protocol):
    def get(
        self, job_id: str, *, scope: ResourceScope | None = None
    ) -> JobRecord | None: ...

    def list_for_scope(
        self, scope: ResourceScope, *, limit: int = 50
    ) -> tuple[JobRecord, ...]: ...


class ExecutionReader(Protocol):
    def for_job(
        self, job_id: str, *, scope: ResourceScope
    ) -> tuple[ExecutionRecord, ...]: ...


class SimulationEvidenceReader(Protocol):
    def for_job(
        self, job_id: str, *, scope: ResourceScope
    ) -> tuple[dict[str, object], ...]: ...


# --------------------------------------------------------------------------- 工具


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)




def _unique(refs: Sequence[ArtifactRef]) -> tuple[ArtifactRef, ...]:
    seen: set[tuple[str, str, int]] = set()
    items: list[ArtifactRef] = []
    for ref in refs:
        key = (ref.run_id, ref.name, ref.version)
        if key in seen:
            continue
        seen.add(key)
        items.append(ref)
    return tuple(items)


def _parse_report(payload: dict[str, Any] | None) -> WorkflowReportV2 | None:
    if not payload:
        return None
    try:
        return WorkflowReportV2.model_validate(payload)
    except ValidationError:
        return None


def _report_artifacts(report: WorkflowReportV2) -> tuple[ArtifactRef, ...]:
    refs: list[ArtifactRef] = [report.request]
    for ref in (
        report.specification,
        report.rtl,
        report.dependency_manifest,
        report.scene_manifest,
    ):
        if ref is not None:
            refs.append(ref)
    if report.rtl_bundle is not None:
        refs.extend(item.artifact for item in report.rtl_bundle.files)
    for stage in report.stages:
        refs.extend(stage.artifacts)
    return _unique(refs)


def _report_stages(report: WorkflowReportV2) -> tuple[ProjectedStage, ...]:
    return tuple(
        ProjectedStage(
            stage=item.stage,
            status=item.status,
            attempt=item.attempt,
            executed=True,
            rtl_checksum=item.rtl_checksum,
            reason=item.reason_code,
            artifacts=item.artifacts,
        )
        for item in report.stages
    )


# --------------------------------------------------------------------------- v2 历史


class MySqlRunSource:
    """MySQL v2 运行元数据的只读来源；scope 只来自显式映射。

    列表/投影只读 ``platform_runs``，不接触 MinIO；详情显式读取报告 Artifact，因此
    MinIO 不可用时原样抛 ``StorageBackendError``（HTTP 503），不回退 SQLite 或缓存。
    """

    def __init__(
        self,
        records: RunStore,
        *,
        artifacts: ArtifactStore,
        mappings: LegacyMappingReader | None = None,
    ) -> None:
        self._records = records
        self._artifacts = artifacts
        self._mappings = mappings

    # ------------------------------------------------------------------ 扫描

    def records(self) -> tuple[RunRecord, ...]:
        """统一查询的最大快照窗口；稳定排序，不推断、不重验。"""

        items = self._records.records(limit=MAX_PAGE)
        return tuple(sorted(items, key=lambda item: (item.submitted_at, item.run_id)))

    def projections(self) -> tuple[RunProjection, ...]:
        return tuple(self._project(record) for record in self.records())

    def record(self, scope: ResourceScope, run_id: str) -> RunRecord | None:
        self._check_scope(scope)
        if self._scope_of(run_id) != scope:
            return None
        return self._records.get(run_id)

    def report_for(self, record: RunRecord) -> WorkflowReportV2 | None:
        """按需读取权威报告正文；结构不完整时返回 None，由调用方映射为 404。"""

        return _parse_report(load_report(record, self._artifacts))

    # ------------------------------------------------------------------ 查询

    def list_for_scope(
        self, scope: ResourceScope, *, limit: int = MAX_PAGE
    ) -> tuple[RunProjection, ...]:
        self._check_scope(scope)
        allowed = self._mapped_ids(scope)
        if not allowed:
            return ()
        items = [
            projection
            for projection in self.projections()
            if projection.run_id in allowed and projection.scope == scope
        ]
        items.sort(key=lambda item: (item.submitted_at, item.run_id), reverse=True)
        return tuple(items[:limit])

    def get_with_report(
        self, scope: ResourceScope, run_id: str
    ) -> tuple[RunProjection | None, WorkflowReportV2 | None]:
        """详情投影与报告只读取一次，避免同一请求重复访问 MinIO。"""

        record = self.record(scope, run_id)
        if record is None:
            return None, None
        report = self.report_for(record)
        return self._project(record, scope, report), report

    def get(self, scope: ResourceScope, run_id: str) -> RunProjection | None:
        return self.get_with_report(scope, run_id)[0]

    def metadata(self, scope: ResourceScope, run_id: str) -> RunProjection | None:
        """只读 MySQL 元数据；Artifact 列表不读取 MinIO 中的报告正文。"""

        record = self.record(scope, run_id)
        if record is None:
            return None
        report_ref = _artifact(record.report_ref)
        indexed = self._artifacts.manifest(record.run_id)
        artifacts = _unique([*(indexed), *(() if report_ref is None else (report_ref,))])
        return self._project(record, scope, artifact_refs=artifacts)

    # ------------------------------------------------------------------ 内部

    def _check_scope(self, scope: ResourceScope) -> None:
        if not scope.executable:
            raise ResourceNotFoundError("运行查询只属于工作区作用域")

    def _scope_of(self, run_id: str) -> ResourceScope | None:
        return None if self._mappings is None else self._mappings.scope_for(run_id)

    def _mapped_ids(self, scope: ResourceScope) -> set[str]:
        if self._mappings is None:
            return set()
        return {
            str(getattr(item, "legacy_run_id", ""))
            for item in self._mappings.list_for_scope(scope)
        }

    def _project(
        self,
        record: RunRecord,
        scope: ResourceScope | None = None,
        report: WorkflowReportV2 | None = None,
        artifact_refs: Sequence[ArtifactRef] | None = None,
    ) -> RunProjection:
        status = record.status
        lifecycle = _V2_LIFECYCLE.get(status)
        if lifecycle is None:
            raise ConfigurationError("v2 记录状态未知", status=status, run_id=record.run_id)
        usable = (
            report is not None
            and report.run_id == record.run_id
            and report.status == status
        )
        verdict = _V2_VERDICT.get(status)
        if usable and verdict is not None:
            verdict_source = VerdictSource.ARCHIVED_REPORT
        elif verdict is not None:
            verdict_source = VerdictSource.RECORDED_STATUS
        else:
            verdict_source = VerdictSource.NONE
        report_ref = _artifact(record.report_ref)
        if artifact_refs is not None:
            artifacts = _unique(artifact_refs)
        elif usable and report is not None:
            artifacts = _report_artifacts(report)
        else:
            artifacts = () if report_ref is None else (report_ref,)
        return RunProjection(
            source=RunSource.V2_SQLITE,
            run_id=record.run_id,
            scope=self._scope_of(record.run_id) if scope is None else scope,
            attempt=record.attempt,
            revision=1,
            lifecycle=lifecycle,
            verdict=verdict,
            verdict_source=verdict_source,
            revalidated=False,
            delivery_complete=usable and verdict is not None,
            source_status=status,
            design=record.design,
            requirement=str(record.request.get("requirement") or ""),
            submitted_at=record.submitted_at,
            started_at=record.started_at,
            finished_at=record.finished_at,
            stages=_report_stages(report) if usable and report is not None else (),
            report=report_ref,
            artifacts=artifacts,
            errors=record.errors,
            history=record.history,
            isolation=record.isolation,
        )


def _artifact(payload: dict[str, object] | None) -> ArtifactRef | None:
    if not payload:
        return None
    try:
        return ArtifactRef.model_validate(payload)
    except ValidationError:
        return None


# --------------------------------------------------------------------------- 企业


class EnterpriseRunSource:
    """企业 job/execution/仿真证据的只读来源；run_id 是平台 job_id。"""

    def __init__(
        self,
        *,
        jobs: JobReader,
        executions: ExecutionReader,
        results: SimulationEvidenceReader,
        artifacts: ArtifactStore | None = None,
    ) -> None:
        self._jobs = jobs
        self._executions = executions
        self._results = results
        self._artifacts = artifacts

    def list_for_scope(
        self, scope: ResourceScope, *, limit: int = MAX_PAGE
    ) -> tuple[RunProjection, ...]:
        if not scope.executable:
            raise ResourceNotFoundError("运行查询只属于工作区作用域")
        jobs = self._jobs.list_for_scope(scope, limit=limit)
        return tuple(self._project(job, scope) for job in jobs)

    def get(self, scope: ResourceScope, run_id: str) -> RunProjection | None:
        if not scope.executable:
            raise ResourceNotFoundError("运行查询只属于工作区作用域")
        job = self._jobs.get(run_id, scope=scope)
        return None if job is None else self._project(job, scope)

    # ------------------------------------------------------------------ 内部

    def _project(self, job: JobRecord, scope: ResourceScope) -> RunProjection:
        if job.scope != scope:  # pragma: no cover - 来源查询已按作用域过滤
            raise ConflictError("作业不属于当前工作区", job_id=job.job_id)
        evidence = self._results.for_job(job.job_id, scope=scope)
        current = [
            item
            for item in evidence
            if int(item.get("attempt") or 0) == job.attempt
        ]
        latest = current[-1] if current else None
        outcome = _outcome(job, latest)
        lifecycle = _enterprise_lifecycle(job, outcome)
        verdict = None if outcome is None else _OUTCOME_VERDICT.get(outcome)
        if outcome is not None and outcome not in _OUTCOME_VERDICT and outcome != (
            JobOutcome.INTERRUPTED.value
        ):
            raise ConfigurationError("企业作业 outcome 未知", outcome=outcome)
        if verdict is not None:
            verdict_source = (
                VerdictSource.NATIVE_RESULTS_XML
                if latest is not None and latest.get("results_xml")
                else VerdictSource.RECORDED_STATUS
            )
        else:
            verdict_source = VerdictSource.NONE
        artifacts = self._artifacts_of(job, scope)
        return RunProjection(
            source=RunSource.ENTERPRISE_JOB,
            run_id=job.job_id,
            scope=scope,
            attempt=job.attempt,
            lifecycle=lifecycle,
            verdict=verdict,
            verdict_source=verdict_source,
            revalidated=False,
            delivery_complete=False,
            source_status=_enterprise_status(job),
            design=_enterprise_design(job, latest),
            base_run_id=job.base_run_id,
            submitted_at=_utc(job.queued_at),
            started_at=None if job.started_at is None else _utc(job.started_at),
            finished_at=None if job.finished_at is None else _utc(job.finished_at),
            stages=self._stages(job, scope, evidence),
            report=None,
            artifacts=artifacts,
        )

    def _artifacts_of(
        self, job: JobRecord, scope: ResourceScope
    ) -> tuple[ArtifactRef, ...]:
        if self._artifacts is not None:
            scoped = ScopedArtifactStore(
                self._artifacts,
                scope=scope,
                base_run_id=job.job_id,
                attempt=job.attempt,
            )
            return tuple(ref.inner for ref in scoped.manifest())
        refs: list[ArtifactRef] = []
        for item in self._results.for_job(job.job_id, scope=scope):
            if int(item.get("attempt") or 0) != job.attempt:
                continue
            refs.extend(_evidence_refs(item, job))
        return _unique(refs)

    def _stages(
        self,
        job: JobRecord,
        scope: ResourceScope,
        evidence: Sequence[dict[str, object]],
    ) -> tuple[ProjectedStage, ...]:
        by_execution = {
            str(item.get("execution_id")): item
            for item in evidence
            if item.get("execution_id")
        }
        stages: list[ProjectedStage] = []
        for execution in self._executions.for_job(job.job_id, scope=scope):
            if execution.attempt != job.attempt:
                continue
            item = by_execution.get(execution.execution_id)
            reason = None if item is None else item.get("reason")
            stages.append(
                ProjectedStage(
                    stage=execution.stage,
                    status=execution.state.value,
                    attempt=execution.attempt,
                    executed=True,
                    reason=None if reason is None else str(reason),
                    artifacts=() if item is None else _evidence_refs(item, job),
                )
            )
        return tuple(stages)


def _outcome(job: JobRecord, latest: dict[str, object] | None) -> str | None:
    if latest is not None:
        candidate = latest.get("outcome")
        if isinstance(candidate, str) and candidate:
            return candidate
    if job.state is JobState.FINISHED and job.outcome is not None:
        return job.outcome.value
    return None


def _enterprise_status(job: JobRecord) -> str:
    """保留来源原始状态：终态优先 outcome，否则用 job state。"""

    if job.state is JobState.FINISHED and job.outcome is not None:
        return job.outcome.value
    return job.state.value


def _enterprise_design(job: JobRecord, latest: dict[str, object] | None) -> str:
    """设计身份优先取原生证据；缺失时回退到服务端批准负载里的登记设计。"""

    if latest is not None:
        recorded = latest.get("design")
        if isinstance(recorded, str) and recorded:
            return recorded
    simulation = job.request.get("simulation")
    if isinstance(simulation, dict):
        design = simulation.get("design")
        if isinstance(design, str):
            return design
    return ""


def _enterprise_lifecycle(job: JobRecord, outcome: str | None) -> RunLifecycle:
    if job.state is JobState.FINISHED:
        if outcome == JobOutcome.INTERRUPTED.value:
            return RunLifecycle.INTERRUPTED
        return RunLifecycle.FINISHED
    if job.state in (JobState.PREPARING, JobState.RUNNING, JobState.FINALIZING):
        return RunLifecycle.RUNNING
    return RunLifecycle.QUEUED


def _evidence_refs(
    evidence: dict[str, object], job: JobRecord
) -> tuple[ArtifactRef, ...]:
    refs: list[ArtifactRef] = []
    for key in _EVIDENCE_REF_KEYS:
        payload = evidence.get(key)
        if not isinstance(payload, dict):
            continue
        try:
            scoped = ScopedArtifactRef.model_validate(payload)
        except ValidationError as exc:
            raise ConfigurationError("仿真证据的 Artifact 引用损坏", key=key) from exc
        if scoped.scope != job.scope or scoped.attempt != job.attempt:
            raise ConflictError("仿真证据引用了其他作用域或 attempt", key=key)
        refs.append(scoped.inner)
    return _unique(refs)


# --------------------------------------------------------------------------- 统一查询


class RunQueryService:
    """把 v2 历史与企业运行收敛到同一份只读投影。"""

    def __init__(
        self,
        *,
        legacy: MySqlRunSource,
        enterprise: EnterpriseRunSource | None = None,
    ) -> None:
        self._legacy = legacy
        self._enterprise = enterprise

    @property
    def legacy(self) -> MySqlRunSource:
        return self._legacy

    def list(
        self, scope: ResourceScope, *, limit: int = DEFAULT_PAGE
    ) -> tuple[RunProjection, ...]:
        if not 1 <= limit <= MAX_PAGE:
            raise ResourceNotFoundError("limit 必须在 1..200", limit=limit)
        return tuple(self._snapshot(scope)[:limit])

    def total(self, scope: ResourceScope) -> int:
        return len(self._snapshot(scope))

    def stats(self, scope: ResourceScope) -> dict[str, int]:
        items = self._snapshot(scope)
        counts: dict[str, int] = {"total": len(items)}
        for item in items:
            lifecycle_key = f"lifecycle:{item.lifecycle.value}"
            counts[lifecycle_key] = counts.get(lifecycle_key, 0) + 1
            if item.verdict is not None:
                verdict_key = f"verdict:{item.verdict.value}"
                counts[verdict_key] = counts.get(verdict_key, 0) + 1
        return counts

    def get(
        self, scope: ResourceScope, run_id: str, *, attempt: int | None = None
    ) -> RunProjection:
        return self._resolve(scope, run_id, attempt=attempt, include_report=True)[0]

    def report(self, scope: ResourceScope, run_id: str) -> WorkflowReportV2:
        projection, report = self._resolve(scope, run_id, include_report=True)
        if projection.source is not RunSource.V2_SQLITE:
            raise ResourceNotFoundError(
                "企业运行没有归档 v2 报告，不能补造交付报告", run_id=run_id
            )
        if report is None:
            raise ResourceNotFoundError("历史运行报告缺失或不可用", run_id=run_id)
        if not projection.delivery_complete:
            raise ResourceNotFoundError("归档报告与运行记录不一致", run_id=run_id)
        return report

    def canvas(
        self, scope: ResourceScope, run_id: str, *, isolation: str = "unknown"
    ) -> RunSnapshot:
        return snapshot_from_report(self.report(scope, run_id), isolation=isolation)

    def artifacts(
        self, scope: ResourceScope, run_id: str, *, attempt: int | None = None
    ) -> tuple[ArtifactRef, ...]:
        projection = self._resolve(
            scope, run_id, attempt=attempt, include_report=False
        )[0]
        return projection.artifacts

    # ------------------------------------------------------------------ 内部

    def _resolve(
        self,
        scope: ResourceScope,
        run_id: str,
        *,
        attempt: int | None = None,
        include_report: bool,
    ) -> tuple[RunProjection, WorkflowReportV2 | None]:
        if include_report:
            legacy, report = self._legacy.get_with_report(scope, run_id)
        else:
            legacy, report = self._legacy.metadata(scope, run_id), None
        enterprise = (
            None if self._enterprise is None else self._enterprise.get(scope, run_id)
        )
        if legacy is not None and enterprise is not None:
            raise ConflictError(
                "run_id 同时存在于 v2 历史与企业运行，拒绝猜测来源", run_id=run_id
            )
        projection = legacy or enterprise
        if projection is None:
            raise ResourceNotFoundError("运行不存在或不属于当前工作区", run_id=run_id)
        if attempt is not None and projection.attempt != attempt:
            raise ResourceNotFoundError("运行 attempt 不匹配", run_id=run_id, attempt=attempt)
        return projection, report

    def _snapshot(self, scope: ResourceScope) -> list[RunProjection]:
        if not scope.executable:
            raise ResourceNotFoundError("运行查询只属于工作区作用域")
        items = list(self._legacy.list_for_scope(scope, limit=MAX_PAGE))
        if self._enterprise is not None:
            items.extend(self._enterprise.list_for_scope(scope, limit=MAX_PAGE))
        seen: dict[str, RunSource] = {}
        for item in items:
            previous = seen.setdefault(item.run_id, item.source)
            if previous is not item.source:
                raise ConflictError(
                    "run_id 同时存在于 v2 历史与企业运行，拒绝合并",
                    run_id=item.run_id,
                )
        items.sort(key=lambda item: (item.submitted_at, item.run_id), reverse=True)
        return items


__all__ = [
    "DEFAULT_PAGE",
    "EnterpriseRunSource",
    "ExecutionReader",
    "JobReader",
    "LegacyMappingReader",
    "MAX_PAGE",
    "RunQueryService",
    "SimulationEvidenceReader",
    "MySqlRunSource",
]
