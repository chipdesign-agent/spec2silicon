"""阶段 4a：统一运行投影与查询的只读边界测试。

这些测试只验证来源适配与投影契约：v2 侧使用内存 RunStore 与本地 ArtifactStore，
企业侧使用内存 fake；不启动 MySQL/Docker，也不声称任何真实仿真 PASS。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.errors import ConflictError, ResourceNotFoundError, StorageBackendError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.run_projection import (
    RunLifecycle,
    RunSource,
    RunVerdict,
    VerdictSource,
)
from app.models.run_record import RunRecord
from app.models.workflow_report_v2 import WorkflowOptionsV2, WorkflowReportV2
from app.runtime.run_query import (
    EnterpriseRunSource,
    MySqlRunSource,
    RunQueryService,
)
from app.sandbox.models import ContainerState
from app.sandbox.storage import ExecutionRecord
from app.scheduling.models import (
    JobOutcome,
    JobRecord,
    JobState,
    ResourceRequest,
)
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore
from app.storage.scoped import ScopedArtifactStore
from tests.support.memory_run_store import MemoryRunStore

SCOPE = ResourceScope.workspace_scope("local", "default", "local", "user:local")
OTHER_SCOPE = ResourceScope.workspace_scope("local", "default", "other", "user:local")
JOB_ID = "a" * 32
NOW = datetime(2026, 1, 1, tzinfo=UTC)
RESOURCES = ResourceRequest(cpus=1, memory_mib=2048, timeout_s=300)


def _ref(run_id: str, name: str = "fifo_v2_report", version: int = 1) -> ArtifactRef:
    return ArtifactRef(
        run_id=run_id,
        name=name,
        version=version,
        filename="report.json",
        checksum="a" * 64,
        size_bytes=10,
        media_type="application/json",
        kind=ArtifactKind.REPORT,
    )


def _report(run_id: str, status: str = "BLOCKED") -> WorkflowReportV2:
    return WorkflowReportV2(
        run_id=run_id,
        design="fifo",
        status=status,  # type: ignore[arg-type]
        options=WorkflowOptionsV2(),
        request=_ref(run_id, "fifo_v2_request"),
    )


def _seed(
    records: MemoryRunStore,
    artifacts: ArtifactStore,
    *,
    run_id: str,
    status: str,
    report: dict | None = None,
    submitted_at: datetime = NOW,
) -> None:
    """用内存 RunStore 播种元数据；报告正文写入本地 ArtifactStore。"""

    records.create(
        RunRecord(
            run_id=run_id,
            design="fifo",
            status="PENDING",
            request={"design": "fifo", "requirement": "build a fifo"},
            submitted_at=submitted_at,
        )
    )
    if status == "PENDING":
        return
    records.mark_running(run_id, started_at=submitted_at, isolation={"mode": "docker"})
    report_ref = None
    if report is not None:
        report_ref = artifacts.put_json(
            run_id=run_id,
            name="fifo_v2_report",
            payload=report,
            filename="report.json",
        ).model_dump(mode="json")
    records.finish(
        run_id,
        status=status,
        finished_at=submitted_at + timedelta(seconds=5),
        report_ref=report_ref,
    )


def _legacy(
    tmp_path,
    mappings: FakeMappings | None = None,
) -> tuple[MySqlRunSource, MemoryRunStore, ArtifactStore]:
    records = MemoryRunStore()
    artifacts = ArtifactStore(tmp_path / "artifacts")
    return MySqlRunSource(records, artifacts=artifacts, mappings=mappings), records, artifacts


def _empty_legacy(tmp_path) -> MySqlRunSource:
    return MySqlRunSource(
        MemoryRunStore(), artifacts=ArtifactStore(tmp_path / "artifacts")
    )


class _UnavailableBackend:
    name = "unavailable-minio"

    def __init__(self) -> None:
        self.reads = 0

    def get(self, key: str) -> bytes:
        del key
        self.reads += 1
        raise StorageBackendError("MinIO 不可用", detail="connection refused")


class _StaticIndex:
    name = "static-mysql"

    def __init__(self, refs: tuple[ArtifactRef, ...]) -> None:
        self._refs = refs

    def list_run(self, run_id: str) -> list[ArtifactRef]:
        return [ref for ref in self._refs if ref.run_id == run_id]


class FakeMappings:
    def __init__(self, items: dict[str, ResourceScope]) -> None:
        self._items = dict(items)

    def scope_for(self, legacy_run_id: str) -> ResourceScope | None:
        return self._items.get(legacy_run_id)

    def list_for_scope(self, scope: ResourceScope) -> tuple[SimpleNamespace, ...]:
        return tuple(
            SimpleNamespace(legacy_run_id=run_id)
            for run_id, mapped in self._items.items()
            if mapped == scope
        )


class FakeJobs:
    def __init__(self, jobs: tuple[JobRecord, ...]) -> None:
        self._jobs = {job.job_id: job for job in jobs}

    def get(self, job_id: str, *, scope: ResourceScope | None = None) -> JobRecord | None:
        job = self._jobs.get(job_id)
        if job is None or (scope is not None and job.scope != scope):
            return None
        return job

    def list_for_scope(
        self, scope: ResourceScope, *, limit: int = 50
    ) -> tuple[JobRecord, ...]:
        items = [job for job in self._jobs.values() if job.scope == scope]
        return tuple(items[:limit])


class FakeExecutions:
    def __init__(self, records: tuple[ExecutionRecord, ...]) -> None:
        self._records = records

    def for_job(
        self, job_id: str, *, scope: ResourceScope
    ) -> tuple[ExecutionRecord, ...]:
        return tuple(
            record
            for record in self._records
            if record.job_id == job_id and record.scope == scope
        )


class FakeResults:
    def __init__(self, evidence: dict[str, tuple[dict[str, object], ...]]) -> None:
        self._evidence = evidence

    def for_job(
        self, job_id: str, *, scope: ResourceScope
    ) -> tuple[dict[str, object], ...]:
        return self._evidence.get(job_id, ())


def _job(
    *,
    state: JobState,
    outcome: JobOutcome | None = None,
    scope: ResourceScope = SCOPE,
    attempt: int = 1,
    base_run_id: str | None = None,
) -> JobRecord:
    return JobRecord(
        job_id=JOB_ID,
        scope=scope,
        subject=scope.owner,
        idempotency_key="unit-4a",
        request_hash="sha256:" + "b" * 64,
        request={
            "command": "fifo_sim",
            "simulation": {"design": "fifo", "expected_tests": 3},
        },
        state=state,
        outcome=outcome,
        base_run_id=base_run_id,
        requested=RESOURCES,
        approved=RESOURCES,
        attempt=attempt,
        fencing_token=3,
        queued_at=NOW,
        deadline_at=NOW + timedelta(hours=1),
        started_at=NOW if state is not JobState.QUEUED else None,
        finished_at=NOW + timedelta(minutes=1) if state is JobState.FINISHED else None,
    )


def _execution() -> ExecutionRecord:
    return ExecutionRecord(
        execution_id="d" * 32,
        job_id=JOB_ID,
        attempt=1,
        fencing_token=3,
        scope=SCOPE,
        subject=SCOPE.owner,
        stage="verify",
        container_id="e" * 64,
        container_name="cda-aaaaaaaaaaaa-a1-f3",
        image_reference="sha256:image",
        image_id="sha256:image",
        state=ContainerState.EXITED,
        exit_code=0,
        approved_cpus=1,
        approved_memory_mib=2048,
        started_at=NOW,
        finished_at=NOW + timedelta(minutes=1),
    )


def _scoped_ref(
    run_id: str, *, scope: ResourceScope = SCOPE, attempt: int = 1
) -> dict[str, object]:
    return {
        "scope": scope.model_dump(mode="json"),
        "attempt": attempt,
        "inner": _ref(run_id, "simulation_results").model_dump(mode="json"),
    }


def _enterprise(
    *, artifacts: ArtifactStore | None = None, outcome: JobOutcome = JobOutcome.PASSED
) -> EnterpriseRunSource:
    evidence = {
        JOB_ID: (
            {
                "execution_id": "d" * 32,
                "attempt": 1,
                "outcome": outcome.value,
                "reason": "results_xml_verified",
                "design": "fifo",
                "results_xml": _scoped_ref(JOB_ID),
            },
        )
    }
    state = JobState.FINISHED if outcome is not None else JobState.QUEUED
    return EnterpriseRunSource(
        jobs=FakeJobs((_job(state=state, outcome=outcome),)),
        executions=FakeExecutions((_execution(),)),
        results=FakeResults(evidence),
        artifacts=artifacts,
    )


# --------------------------------------------------------------------------- v2


def test_read_only_scan_does_not_mark_interrupted(tmp_path) -> None:
    source, records, artifacts = _legacy(tmp_path)
    _seed(records, artifacts, run_id="v2-pending", status="PENDING")

    projections = source.projections()

    assert [(item.run_id, item.lifecycle) for item in projections] == [
        ("v2-pending", RunLifecycle.QUEUED)
    ]
    assert projections[0].verdict is None
    assert projections[0].verdict_source is VerdictSource.NONE
    assert records.get("v2-pending").status == "PENDING"


def test_empty_source_has_no_projections(tmp_path) -> None:
    source, _, _ = _legacy(tmp_path)
    assert source.projections() == ()


def test_unmapped_history_stays_isolated(tmp_path) -> None:
    source, records, artifacts = _legacy(
        tmp_path, mappings=FakeMappings({"v2-mapped": SCOPE})
    )
    _seed(records, artifacts, run_id="v2-mapped", status="FAILED")
    _seed(
        records,
        artifacts,
        run_id="v2-unmapped",
        status="FAILED",
        submitted_at=NOW + timedelta(1),
    )
    service = RunQueryService(legacy=source)

    items = service.list(SCOPE)

    assert [item.run_id for item in items] == ["v2-mapped"]
    assert items[0].scope == SCOPE
    with pytest.raises(ResourceNotFoundError):
        service.get(SCOPE, "v2-unmapped")
    with pytest.raises(ResourceNotFoundError):
        service.get(OTHER_SCOPE, "v2-mapped")


def test_unmapped_scan_keeps_scope_none(tmp_path) -> None:
    source, records, artifacts = _legacy(tmp_path)
    _seed(records, artifacts, run_id="v2-unmapped", status="BLOCKED")

    (projection,) = source.projections()

    assert projection.scope is None
    assert projection.is_legacy


def test_archived_report_is_authoritative_but_not_revalidated(tmp_path) -> None:
    run_id = "v2-report"
    source, records, artifacts = _legacy(
        tmp_path, mappings=FakeMappings({run_id: SCOPE})
    )
    _seed(
        records,
        artifacts,
        run_id=run_id,
        status="BLOCKED",
        report=_report(run_id).model_dump(),
    )
    service = RunQueryService(legacy=source)

    projection = service.get(SCOPE, run_id)

    assert projection.verdict is RunVerdict.BLOCKED
    assert projection.verdict_source is VerdictSource.ARCHIVED_REPORT
    assert projection.delivery_complete is True
    assert projection.revalidated is False
    assert projection.report is not None
    assert any(ref.name == "fifo_v2_request" for ref in projection.artifacts)

    snapshot = service.canvas(SCOPE, run_id)
    assert snapshot.run_id == run_id
    assert "visible" in snapshot.required_stages


def test_recorded_passed_without_report_is_not_full_delivery(tmp_path) -> None:
    run_id = "v2-passed"
    source, records, artifacts = _legacy(
        tmp_path, mappings=FakeMappings({run_id: SCOPE})
    )
    _seed(records, artifacts, run_id=run_id, status="PASSED")
    service = RunQueryService(legacy=source)

    projection = service.get(SCOPE, run_id)

    assert projection.lifecycle is RunLifecycle.FINISHED
    assert projection.verdict is RunVerdict.PASSED
    assert projection.verdict_source is VerdictSource.RECORDED_STATUS
    assert projection.delivery_complete is False
    with pytest.raises(ResourceNotFoundError, match="历史运行报告缺失或不可用"):
        service.report(SCOPE, run_id)
    with pytest.raises(ResourceNotFoundError):
        service.canvas(SCOPE, run_id)


def test_metadata_and_summary_survive_minio_outage_but_detail_returns_503(tmp_path) -> None:
    run_id = "v2-minio-down"
    records = MemoryRunStore()
    local = ArtifactStore(tmp_path / "artifacts")
    _seed(
        records,
        local,
        run_id=run_id,
        status="BLOCKED",
        report=_report(run_id).model_dump(),
    )
    record = records.get(run_id)
    assert record is not None and record.report_ref is not None
    report_ref = ArtifactRef.model_validate(record.report_ref)
    backend = _UnavailableBackend()
    remote = ArtifactStore(
        local.root,
        backend=backend,  # type: ignore[arg-type]
        index=_StaticIndex((report_ref,)),  # type: ignore[arg-type]
    )
    source = MySqlRunSource(
        records, artifacts=remote, mappings=FakeMappings({run_id: SCOPE})
    )
    service = RunQueryService(legacy=source)

    assert [item.run_id for item in service.list(SCOPE)] == [run_id]
    assert service.stats(SCOPE)["total"] == 1
    metadata = source.metadata(SCOPE, run_id)
    assert metadata is not None
    assert metadata.verdict_source is VerdictSource.RECORDED_STATUS
    assert [ref.name for ref in service.artifacts(SCOPE, run_id)] == ["fifo_v2_report"]
    assert backend.reads == 0

    for operation in (
        lambda: service.get(SCOPE, run_id),
        lambda: service.report(SCOPE, run_id),
        lambda: service.canvas(SCOPE, run_id),
    ):
        with pytest.raises(StorageBackendError) as excinfo:
            operation()
        assert excinfo.value.http_status == 503
    assert backend.reads == 3


def test_interrupted_record_has_no_verdict(tmp_path) -> None:
    run_id = "v2-interrupted"
    source, records, artifacts = _legacy(
        tmp_path, mappings=FakeMappings({run_id: SCOPE})
    )
    _seed(records, artifacts, run_id=run_id, status="INTERRUPTED")
    service = RunQueryService(legacy=source)

    projection = service.get(SCOPE, run_id)

    assert projection.lifecycle is RunLifecycle.INTERRUPTED
    assert projection.verdict is None
    assert projection.verdict_source is VerdictSource.NONE


# --------------------------------------------------------------------------- 企业


def test_enterprise_simulation_pass_is_not_full_delivery(tmp_path) -> None:
    service = RunQueryService(
        legacy=_empty_legacy(tmp_path),
        enterprise=_enterprise(),
    )

    projection = service.get(SCOPE, JOB_ID)

    assert projection.source is RunSource.ENTERPRISE_JOB
    assert projection.attempt == 1
    assert projection.design == "fifo"
    assert projection.lifecycle is RunLifecycle.FINISHED
    assert projection.verdict is RunVerdict.PASSED
    assert projection.verdict_source is VerdictSource.NATIVE_RESULTS_XML
    assert projection.delivery_complete is False
    assert projection.report is None
    assert [(item.stage, item.status, item.executed) for item in projection.stages] == [
        ("verify", "exited", True)
    ]
    with pytest.raises(ResourceNotFoundError):
        service.report(SCOPE, JOB_ID)
    with pytest.raises(ResourceNotFoundError):
        service.canvas(SCOPE, JOB_ID)


def test_enterprise_interrupted_job_has_no_verdict() -> None:
    source = _enterprise(outcome=JobOutcome.INTERRUPTED)

    projection = source.get(SCOPE, JOB_ID)

    assert projection.lifecycle is RunLifecycle.INTERRUPTED
    assert projection.verdict is None


def test_enterprise_scope_is_enforced() -> None:
    source = _enterprise()

    assert source.get(OTHER_SCOPE, JOB_ID) is None
    assert source.list_for_scope(OTHER_SCOPE) == ()


def test_enterprise_evidence_from_other_scope_is_rejected() -> None:
    evidence = {
        JOB_ID: (
            {
                "execution_id": "d" * 32,
                "attempt": 1,
                "outcome": JobOutcome.PASSED.value,
                "design": "fifo",
                "results_xml": _scoped_ref(JOB_ID, scope=OTHER_SCOPE),
            },
        )
    }
    source = EnterpriseRunSource(
        jobs=FakeJobs((_job(state=JobState.FINISHED, outcome=JobOutcome.PASSED),)),
        executions=FakeExecutions((_execution(),)),
        results=FakeResults(evidence),
    )

    with pytest.raises(ConflictError):
        source.get(SCOPE, JOB_ID)


def test_enterprise_artifacts_come_from_scoped_manifest(tmp_path) -> None:
    store = ArtifactStore(tmp_path / "artifacts")
    scoped = ScopedArtifactStore(store, scope=SCOPE, base_run_id=JOB_ID, attempt=1)
    scoped.put_bytes(
        name="simulation_results",
        data=b"<testsuite/>",
        kind=ArtifactKind.RESULTS_XML,
        media_type="application/xml",
        filename="results.xml",
    )

    projection = _enterprise(artifacts=store).get(SCOPE, JOB_ID)

    assert [ref.name for ref in projection.artifacts] == ["simulation_results"]
    assert projection.artifacts[0].checksum.startswith("sha256:")


# --------------------------------------------------------------------------- 统一


def test_query_service_merges_sources_in_stable_order(tmp_path) -> None:
    legacy_run = "v2-legacy"
    source, records, artifacts = _legacy(
        tmp_path, mappings=FakeMappings({legacy_run: SCOPE})
    )
    _seed(records, artifacts, run_id=legacy_run, status="FAILED", submitted_at=NOW)
    service = RunQueryService(legacy=source, enterprise=_enterprise())

    items = service.list(SCOPE)
    stats = service.stats(SCOPE)

    assert [item.run_id for item in items] == [legacy_run, JOB_ID]
    assert service.total(SCOPE) == 2
    assert stats["total"] == 2
    assert stats["lifecycle:FINISHED"] == 2
    assert stats["verdict:PASSED"] == 1
    assert stats["verdict:FAILED"] == 1
    assert [item.run_id for item in service.list(SCOPE, limit=1)] == [legacy_run]


def test_query_service_rejects_ambiguous_run_id(tmp_path) -> None:
    source, records, artifacts = _legacy(
        tmp_path, mappings=FakeMappings({JOB_ID: SCOPE})
    )
    _seed(records, artifacts, run_id=JOB_ID, status="FAILED")
    service = RunQueryService(legacy=source, enterprise=_enterprise())

    with pytest.raises(ConflictError):
        service.get(SCOPE, JOB_ID)
    with pytest.raises(ConflictError):
        service.list(SCOPE)


def test_query_service_rejects_non_workspace_scope(tmp_path) -> None:
    tenant = ResourceScope.tenant_scope("local")
    service = RunQueryService(legacy=_empty_legacy(tmp_path))

    with pytest.raises(ResourceNotFoundError):
        service.list(tenant)
