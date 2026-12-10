"""历史迁移的作用域证据、原始身份和坏证据分类。"""

import json
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from app.api.v3.legacy_history import ArchivedV2Read
from app.errors import ArtifactIntegrityError, ArtifactNotFoundError
from app.models.artifacts import ArtifactRef
from app.models.enums import ArtifactKind
from app.models.run_record import RunRecord
from app.models.workflow_report_v2 import StageResultV2, WorkflowOptionsV2, WorkflowReportV2
from app.persistence import unified_backfill
from app.persistence.run_store import ArchivedV2Run
from app.security.scope import ResourceScope, scoped_run_id
from app.storage.artifact_store import ArtifactStore, sha256_of
from app.storage.scoped import ScopedArtifactRef

SCOPE = ResourceScope(level="workspace", tenant="org", project="prj", workspace="ws", owner="user:alice")
SCOPE_FIELDS = dict(tenant_id="org", project_id="prj", workspace_id="ws", owner_subject="user:alice")


def test_history_does_not_infer_scope_from_binding(monkeypatch: pytest.MonkeyPatch) -> None:
    db, artifacts, designs = Mock(), Mock(), Mock()
    repository = Mock()
    monkeypatch.setattr(unified_backfill, "BindingStore", lambda _db: repository)
    run_ids = ("unbound", "unknown-scope", "authorized", "corrupt", "active")
    mappings = [{**SCOPE_FIELDS, "legacy_run_id": key, "mapped_by": "user:admin"}
                for key in ("authorized", "corrupt", "active")]
    reports = {}
    for key in ("authorized", "corrupt"):
        reports[key] = ArtifactRef(
            run_id=key, name="report", filename="report.json", version=1, checksum="a" * 64, size_bytes=1,
            kind=ArtifactKind.REPORT, media_type="application/json",
        )
    fixtures = {
        "platform_legacy_runs": mappings,
        "platform_run_design_bindings": [
            dict(run_id=key, design_revision_id="1" * 32, snapshot_hash="sha256:" + "0" * 64)
            for key in run_ids if key != "unbound"
        ],
        "platform_runs": [dict(run_id=key, status="RUNNING" if key == "active" else "BLOCKED",
                               report_ref_json=reports[key].model_dump_json() if key in reports else None)
                          for key in run_ids],
    }
    repository.get.return_value = Mock()
    verifier = Mock()
    monkeypatch.setattr(unified_backfill, "RunBindingService", lambda *, designs, bindings: verifier)
    monkeypatch.setattr(unified_backfill, "_rows", lambda _conn, table: fixtures.get(table, []))

    artifacts.index.get.side_effect = lambda run_id, _name, _version: reports[run_id]

    def read(ref: ArtifactRef) -> bytes:
        if ref.run_id == "corrupt":
            raise ArtifactNotFoundError("legacy object missing")
        return b"1"

    artifacts.read_authoritative_bytes.side_effect = read
    unified_backfill._history(db, object(), artifacts, designs, {"1" * 32: SCOPE})
    results = {call.args[2][1]: call.args[2] for call in db.execute.call_args_list}
    assert {key: (row[2], row[4], row[5]) for key, row in results.items()} == {
        "unbound": (None, "legacy/unbound", "BLOCKED"),
        "unknown-scope": (None, "unverified_scope", "BLOCKED"),
        "authorized": (SCOPE.scope_key, "verified_bound", "BLOCKED"),
        "corrupt": (SCOPE.scope_key, "bad_evidence", "BLOCKED"),
        "active": (SCOPE.scope_key, "active_archive", "RUNNING"),
    }
    assert results["unknown-scope"][3] is None
    assert results["authorized"][8] == reports["authorized"].model_dump_json()
    assert json.loads(results["active"][9])["attempt_ids"] == []
    assert verifier.verify.call_count == 4


@pytest.mark.parametrize("defect", [None, "scope", "wrong_attempt", "no_container", "no_bytes", "wrong_digest"])
def test_history_validates_native_attempt_links_and_object_bytes(defect: str | None) -> None:
    artifacts = Mock()
    job = "1" * 32
    ref = ArtifactRef(run_id=scoped_run_id(SCOPE, job), name="results", version=1, filename="results.xml",
                      checksum="a" * 64, size_bytes=1, kind=ArtifactKind.RESULTS_XML, media_type="application/xml")
    scope = SCOPE.model_copy(update={"workspace": "other"}) if defect == "scope" else SCOPE
    wrapped = ScopedArtifactRef(scope=scope, attempt=2 if defect == "wrong_attempt" else 1, inner=ref)
    identity = dict(attempt=1, fencing_token=7, execution_id="execution", scope_key=SCOPE.scope_key)
    refs = {
        "attempts": [dict(attempt=1, fencing_token=7)],
        "containers": [] if defect == "no_container" else [identity],
        "simulation_results": [{**identity, "outcome": "PASSED",
                                "evidence_json": json.dumps({"results_xml": wrapped.model_dump(mode="json")})}],
    }
    artifacts.index.get.return_value = ref
    if defect == "no_bytes":
        artifacts.read_authoritative_bytes.side_effect = ArtifactNotFoundError("missing")
    elif defect == "wrong_digest":
        artifacts.read_authoritative_bytes.side_effect = ArtifactIntegrityError("digest mismatch")
    else:
        artifacts.read_authoritative_bytes.return_value = b"1"
    if defect is None:
        unified_backfill._verify_job_evidence(artifacts, SCOPE, job, refs)
        artifacts.read_authoritative_bytes.assert_called_once_with(ref)
    else:
        with pytest.raises((ArtifactIntegrityError, ArtifactNotFoundError)):
            unified_backfill._verify_job_evidence(artifacts, SCOPE, job, refs)


@pytest.mark.parametrize("private", [False, True])
def test_archive_reads_only_the_pinned_public_evidence(private: bool) -> None:
    request = ArtifactRef(run_id="legacy", name="request", version=1, filename="request.json",
                          kind=ArtifactKind.REPORT, checksum=sha256_of(b"{}"), size_bytes=2,
                          media_type="application/json")
    stages = (StageResultV2(stage="hidden", status="FAILED", reason_code="PRIVATE_FIXTURE"),) if private else ()
    report = WorkflowReportV2(run_id="legacy", design="fifo", status="BLOCKED", options=WorkflowOptionsV2(),
                              request=request, stages=stages)
    raw = report.model_dump_json(indent=2).encode()
    ref = request.model_copy(update={"name": "report", "filename": "report.json", "checksum": sha256_of(raw),
                                     "size_bytes": len(raw)})
    archive = ArchivedV2Run(
        RunRecord("legacy", "fifo", "BLOCKED", {}, datetime.now(UTC), report_ref=ref.model_dump(mode="json")),
        "legacy/unbound", False,
    )
    store = Mock(spec=ArtifactStore)
    store.index.get.return_value = ref
    store.read_authoritative_bytes.return_value = raw
    reader = ArchivedV2Read(store)
    detail = reader.detail(archive)
    assert detail.provenance_status == "legacy/unbound"
    assert detail.report is not None and "request" not in detail.report
    with pytest.raises(ArtifactNotFoundError):
        reader.download(archive, name="report", version=2)
    if private:
        assert detail.report["stages"] == [{"stage": "hidden", "status": "FAILED", "attempt": 0}]
        assert detail.report_artifact is None and not detail.artifacts
        with pytest.raises(ArtifactNotFoundError):
            reader.download(archive, name="report", version=1)
    else:
        assert detail.report_artifact is not None
        assert reader.download(archive, name="report", version=1) == (ref, raw)
    assert {call.args for call in store.index.get.call_args_list} == {("legacy", "report", 1)}
    store.index.get.return_value = ref.model_copy(update={"checksum": "sha256:" + "0" * 64})
    with pytest.raises(ArtifactIntegrityError):
        reader.evidence(archive)
