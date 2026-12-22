"""一次性 MySQL/MinIO：双草稿独立 CAS、权威字节与迁移事务故障注入。"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest

from app.agent.llm import ScriptedLLM
from app.design.asset_generation import AssetGenerationService
from app.design.asset_import import AssetImportService
from app.design.asset_project import AssetProjectStore
from app.design.asset_revision_service import AssetRevisionService
from app.design.asset_service import DraftAssetService
from app.design.file_index import DesignFileIndexStore, DesignIndexService
from app.design.ledger import RevisionLedgerStore
from app.design.ledger_service import RevisionLedgerService
from app.design.models import AssetDesignCreate, AssetDesignPatch, DesignMetadata, ProjectMetadataPatch
from app.design.revision_assets import AssetCommitRequest, DraftPreconditions
from app.design.service import DesignService
from app.design.source_draft import SourceDraft
from app.design.store import DesignStore
from app.design.structure import StructureDocument
from app.errors import (
    ArtifactIntegrityError,
    ArtifactNotFoundError,
    ConflictError,
    InvalidRequestError,
    PreconditionFailedError,
    ResourceNotFoundError,
)
from app.models.artifacts import ArtifactRef
from app.persistence.space_store import SpaceAdminStore
from app.runtime.workspace import repository_root
from app.security.scope import ResourceScope
from app.storage.artifact_store import ArtifactStore
from app.verification.registry import get_design_profile
from tests.integration.test_design_lifecycle_mysql import _body, _record
from tests.support.unified_mysql import UnifiedMySQLFixture, isolated_unified_storage
from tests.unit.test_asset_generation import _structure
from tests.unit.test_asset_import import _zip
from tests.unit.test_diagram_rtl import RTL
from tests.unit.test_draft_assets import canvas

pytestmark = pytest.mark.storage_docker
ACTOR = "user:it-dm"


@pytest.fixture(scope="module")
def storage(tmp_path_factory):
    with isolated_unified_storage(tmp_path_factory.mktemp("dual-assets"), ready_ledger=True) as opened:
        yield opened


def create(storage: UnifiedMySQLFixture):
    scope = ResourceScope.workspace_scope("assets", "p", f"w-{uuid4().hex[:8]}", ACTOR)
    design_id = uuid4().hex
    body = _body(design_id).model_copy(update={"diagram": canvas()})
    legacy = DesignStore(storage.database)
    design = legacy.create(_record(design_id, scope), draft=body)
    return scope, design, body, DraftAssetService(storage.database, storage.artifacts)


def adopt(service, scope, design):
    before = service.legacy.draft(scope=scope, design_id=design.design_id)
    return service.adopt_legacy(scope=scope, design_id=design.design_id, actor=ACTOR, now=datetime.now(UTC),
                                expected_version=before.version, expected_checksum=before.checksum)


def test_reload_independent_heads_and_old_bytes(storage, tmp_path: Path) -> None:
    scope, design, body, service = create(storage)
    source_state, graph_state = adopt(service, scope, design)
    assert source_state.version == graph_state.version == 0
    remote = ArtifactStore(tmp_path / "new-cache", index=storage.artifacts.index, backend=storage.artifacts.backend)
    service = DraftAssetService(storage.database, remote)
    initial, source = service.read(scope=scope, design_id=design.design_id, kind="source")
    _, graph = service.read(scope=scope, design_id=design.design_id, kind="structure")
    assert source.source_identity(design_key="fifo").snapshot_hash == body.to_identity(design_key="fifo").snapshot_hash
    assert service.documents.artifacts.read_bytes(source.files[0].artifact) == body.files[0].text.encode("utf-8")
    changed_source = SourceDraft.model_validate({**source.payload(), "parameters": {"DATA_WIDTH": 16, "DEPTH": 16}})
    saved = service.save(scope=scope, document=changed_source, expected_version=initial.version,
                         expected_checksum=initial.prepared.checksum, actor=ACTOR, now=datetime.now(UTC))
    assert saved.version == 1
    assert service.read(scope=scope, design_id=design.design_id, kind="structure")[0] == graph_state
    moved = graph.payload()
    moved["blocks"]["b1"]["x"] += 70
    new_graph = StructureDocument.model_validate(moved)
    service.save(scope=scope, document=new_graph, expected_version=0, expected_checksum=graph_state.prepared.checksum,
                 actor=ACTOR, now=datetime.now(UTC))
    assert service.read(scope=scope, design_id=design.design_id, kind="source")[0].version == 1
    assert service.read(scope=scope, design_id=design.design_id, kind="source", version=0)[1] == source
    assert service.read(scope=scope, design_id=design.design_id, kind="structure", version=0)[1] == graph
    assert graph.semantic_checksum == new_graph.semantic_checksum
    with storage.database.connection() as conn:
        row = storage.database.fetch_one(conn, "SELECT manifest_ref_json FROM platform_design_draft_versions "
                                         "WHERE design_id=%s AND version=0", (design.design_id,))
        assert body.files[0].text not in row["manifest_ref_json"]
    assert service.legacy.draft(scope=scope, design_id=design.design_id).body == body


def test_concurrent_same_version_has_one_winner_and_no_partial_history(storage) -> None:
    scope, design, _, service = create(storage)
    state, _ = adopt(service, scope, design)
    _, source = service.read(scope=scope, design_id=design.design_id, kind="source")
    prepared = [service.documents.prepare(SourceDraft.model_validate({**source.payload(), "parameters": {"DEPTH": n}}))
                for n in (32, 64)]
    barrier = Barrier(2)

    def write(document):
        barrier.wait(timeout=10)
        try:
            return service.store.put(scope=scope, design_id=design.design_id, prepared=document, expected_version=0,
                                     expected_checksum=state.prepared.checksum, actor=ACTOR, now=datetime.now(UTC))
        except PreconditionFailedError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, prepared))
    assert sum(isinstance(result, PreconditionFailedError) for result in results) == 1
    assert service.read(scope=scope, design_id=design.design_id, kind="source")[0].version == 1
    assert service.read(scope=scope, design_id=design.design_id, kind="structure")[0].version == 0
    with storage.database.connection() as conn:
        row = storage.database.fetch_one(conn, "SELECT COUNT(*) AS n FROM platform_design_draft_versions "
                                         "WHERE design_id=%s", (design.design_id,))
        assert row["n"] == 2


def test_upload_then_audit_failure_rolls_back_authority_and_both_heads(storage, monkeypatch) -> None:
    scope, design, _, service = create(storage)

    def fail_audit(*args, **kwargs):
        raise RuntimeError("注入审计失败")

    with monkeypatch.context() as patch:
        patch.setattr(service.store, "_audit", fail_audit)
        with pytest.raises(RuntimeError, match="审计失败"):
            adopt(service, scope, design)
    with storage.database.connection() as conn:
        for table in ("platform_design_metadata", "platform_design_draft_heads", "platform_design_draft_versions",
                      "platform_structure_drafts", "platform_structure_versions"):
            row = storage.database.fetch_one(conn, f"SELECT COUNT(*) AS n FROM {table} WHERE design_id=%s",
                                             (design.design_id,))
            assert row["n"] == 0
    refs = storage.artifacts.manifest(f"design-{design.design_id}")
    assert refs and all(storage.artifacts.backend.exists(ref.relative_path) for ref in refs)
    adopt(service, scope, design)
    state, source = service.read(scope=scope, design_id=design.design_id, kind="source")
    with monkeypatch.context() as patch:
        patch.setattr(service.store, "_audit", fail_audit)
        with pytest.raises(RuntimeError, match="审计失败"):
            service.save(scope=scope, document=source, expected_version=0, expected_checksum=state.prepared.checksum,
                         actor=ACTOR, now=datetime.now(UTC))
    assert service.read(scope=scope, design_id=design.design_id, kind="source")[0] == state
    with pytest.raises(ResourceNotFoundError):
        service.read(scope=scope, design_id=design.design_id, kind="source", version=1)


def test_concurrent_legacy_change_blocks_cutover_and_old_writes_stay_compatible(storage) -> None:
    scope, design, body, service = create(storage)
    legacy = service.legacy.draft(scope=scope, design_id=design.design_id)
    source, structure = service.documents.convert_legacy(body)
    prepared = [service.documents.prepare(doc) for doc in (source, structure)]
    service.legacy.put_draft(scope=scope, design_id=design.design_id, body=body, expected_version=0,
                             actor=ACTOR, now=datetime.now(UTC))
    with pytest.raises(PreconditionFailedError):
        service.store.adopt_legacy(scope=scope, design_id=design.design_id, legacy=legacy,
                                   source=prepared[0], structure=prepared[1], actor=ACTOR, now=datetime.now(UTC))
    with pytest.raises(ResourceNotFoundError):
        service.read(scope=scope, design_id=design.design_id, kind="structure")
    adopt(service, scope, design)
    with pytest.raises(ConflictError, match="独立草稿"):
        service.legacy.put_draft(scope=scope, design_id=design.design_id, body=body, expected_version=1,
                                 actor=ACTOR, now=datetime.now(UTC))


def test_migrated_design_rejects_legacy_commit_restore_and_preserves_revision(storage) -> None:
    scope, design, body, service = create(storage)
    ledger = RevisionLedgerStore(storage.database)
    old = RevisionLedgerService(ledger, storage.artifacts)
    revision = old.commit(scope=scope, design=design, body=body, expected_draft_version=0,
                          actor=ACTOR, now=datetime.now(UTC)).revision
    changed = _body(design.design_id, "module fifo(input clk, input rst); endmodule\n")
    ledger.put_draft(scope=scope, design_id=design.design_id, body=changed, expected_version=1,
                     actor=ACTOR, now=datetime.now(UTC))
    adopt(service, scope, design)
    with pytest.raises(ConflictError, match="独立草稿"):
        old.commit(scope=scope, design=design, body=changed, expected_draft_version=2,
                    actor=ACTOR, now=datetime.now(UTC))
    with pytest.raises(ConflictError, match="独立草稿"):
        old.restore_commit(scope=scope, design=design, revision_id=revision.design_revision_id,
                            expected_draft_version=2, confirmation=True, idempotency_key="restore-test",
                            actor=ACTOR, now=datetime.now(UTC))
    assert old.read_revision(scope=scope, revision_id=revision.design_revision_id).body.files == body.files
    assert ledger.count_revisions(scope=scope, design_id=design.design_id) == 1


def test_scope_and_base_revision_are_checked_before_publication(storage) -> None:
    scope, design, _, service = create(storage)
    state, _ = adopt(service, scope, design)
    other_scope, other, body, _ = create(storage)
    ledger = RevisionLedgerStore(storage.database)
    rev = RevisionLedgerService(ledger, storage.artifacts).commit(
        scope=other_scope, design=other, body=body, expected_draft_version=0, actor=ACTOR, now=datetime.now(UTC),
    ).revision
    _, source = service.read(scope=scope, design_id=design.design_id, kind="source")
    with pytest.raises(ResourceNotFoundError):
        service.read(scope=other_scope, design_id=design.design_id, kind="source")
    with pytest.raises(ResourceNotFoundError):
        service.save(scope=other_scope, document=source, expected_version=0, expected_checksum=state.prepared.checksum,
                     actor=ACTOR, now=datetime.now(UTC))
    foreign_base = SourceDraft.model_validate({**source.payload(), "base_revision_id": rev.design_revision_id})
    with pytest.raises(ResourceNotFoundError, match="来源 Revision"):
        service.save(scope=scope, document=foreign_base, expected_version=0, expected_checksum=state.prepared.checksum,
                     actor=ACTOR, now=datetime.now(UTC))
    assert service.read(scope=scope, design_id=design.design_id, kind="source")[0] == state


def test_remote_corruption_and_missing_objects_never_fall_back_to_valid_cache(storage) -> None:
    scope, design, _, service = create(storage)
    state, _ = adopt(service, scope, design)
    _, source = service.read(scope=scope, design_id=design.design_id, kind="source")
    ref = source.files[0].artifact
    assert storage.artifacts.path_of(ref).is_file()
    storage.artifacts.backend.put(ref.relative_path, b"corrupt", media_type=ref.media_type)
    with pytest.raises(ArtifactIntegrityError):
        service.read(scope=scope, design_id=design.design_id, kind="source")
    assert storage.artifacts.read_bytes(ref) != b"corrupt"
    missing = state.prepared.manifest.model_copy(update={"version": 10000})
    with pytest.raises(ArtifactNotFoundError):
        service.documents.load(replace(state.prepared, manifest=missing))


def preconditions(service, scope, design_id) -> DraftPreconditions:
    source = service.drafts.read(scope=scope, design_id=design_id, kind="source")[0]
    graph = service.drafts.read(scope=scope, design_id=design_id, kind="structure")[0]
    return DraftPreconditions(source_version=source.version, source_checksum=source.prepared.checksum,
                              structure_version=graph.version, structure_checksum=graph.prepared.checksum)


def commit(service, scope, design, key, request=None):
    request = request or AssetCommitRequest(**preconditions(service, scope, design.design_id).model_dump())
    return service.commit(scope=scope, design_id=design.design_id, request=request, idempotency_key=key,
                           actor=ACTOR, now=datetime.now(UTC))


def test_region_preview_confirm_is_scoped_frozen_and_replayable(storage) -> None:
    import json
    from types import SimpleNamespace

    from app.design.region_advice import RegionAdviceService, RegionBinding, RegionConfirmation, RegionQuestion

    scope = ResourceScope.workspace_scope('assets', 'p', f'w-{uuid4().hex[:8]}', ACTOR)
    design_id = uuid4().hex
    rtl = 'module fifo(input logic a, output logic y);\n  assign y = a;\nendmodule\n'
    body = _body(design_id, rtl).model_copy(update={'diagram': canvas()})
    design = DesignStore(storage.database).create(_record(design_id, scope), draft=body)
    revisions = AssetRevisionService(storage.database, storage.artifacts)
    before_source, before_structure = adopt(revisions.drafts, scope, design)
    base = commit(revisions, scope, design, 'region-base').revision
    snapshot = revisions.read(scope=scope, design_id=design_id, revision_id=base.design_revision_id)
    file = snapshot.source.files[0]
    service = RegionAdviceService(revisions)
    request = RegionQuestion(
        block_ids=('b2',), structure_version=before_structure.version,
        structure_checksum=before_structure.prepared.checksum, base_revision_id=base.design_revision_id,
        question='Suggest inverted output.', share_source=True, intent='change',
        binding=RegionBinding(path=file.path, checksum=file.file_digest, first_line=2, last_line=2),
    )
    provenance = SimpleNamespace(label=lambda: 'scripted-test', mode=SimpleNamespace(value='scripted'))
    responses = [json.dumps({'summary': 'Invert the output', 'items': [], 'edit': {
        'target': 0, 'original': 'assign y = a;', 'replacement': 'assign y = ~a;',
    }}) for _ in range(2)]
    model = SimpleNamespace(client=ScriptedLLM(responses), provenance=provenance)
    kwargs = dict(scope=scope, design_id=design_id, actor=ACTOR)
    one, two = [service.advise(request=request, select_model=lambda: model, now=datetime.now(UTC), **kwargs).proposal
                for _ in range(2)]
    assert one and two and not one.verified and one.verified == two.verified
    assert one.target.origin == 'manual' and 'assign y = ~a;' in one.diff
    assert revisions.store.count_revisions(scope=scope, design_id=design_id) == 1
    assert revisions.store.get(scope=scope, design_id=design_id).head_revision_id == base.design_revision_id

    def confirm(proposal, *, actor=ACTOR, source_scope=scope, at=None):
        return service.confirm(scope=source_scope, design_id=design_id, actor=actor, proposal_id=proposal.proposal_id,
                               request=RegionConfirmation(preview_checksum=proposal.preview_checksum, confirmed=True),
                               key=proposal.proposal_id, now=at or datetime.now(UTC))

    with pytest.raises(ResourceNotFoundError):
        confirm(one, actor='user:outside')
    with pytest.raises(ResourceNotFoundError):
        confirm(one, source_scope=ResourceScope.workspace_scope('assets', 'p', 'other-space', ACTOR))
    with pytest.raises(ConflictError, match='过期'):
        confirm(one, at=one.expires_at)

    barrier = Barrier(2)

    def attempt(proposal):
        barrier.wait(timeout=10)
        try:
            return confirm(proposal)
        except (ConflictError, PreconditionFailedError) as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        candidates = list(pool.map(attempt, (one, two)))
    winner = [index for index, result in enumerate(candidates) if not isinstance(result, Exception)]
    assert len(winner) == 1
    result = candidates[winner[0]]
    assert result.created and result.revision.parent_revision_id == base.design_revision_id
    replay = confirm((one, two)[winner[0]])
    assert not replay.created and replay.revision == result.revision
    after = revisions.read(scope=scope, design_id=design_id, revision_id=result.revision.design_revision_id)
    assert '~a' in revisions.objects.read_ref(after.source.files[0].artifact).decode()
    assert revisions.objects.read_ref(file.artifact).decode() == rtl
    assert after.source.assets == snapshot.source.assets and after.source.constraints == snapshot.source.constraints
    assert revisions.drafts.read(scope=scope, design_id=design_id, kind='source')[0] == before_source
    assert revisions.drafts.read(scope=scope, design_id=design_id, kind='structure')[0] == before_structure
    assert revisions.store.count_revisions(scope=scope, design_id=design_id) == 2
    with storage.database.connection() as conn:
        row = storage.database.fetch_one(conn, 'SELECT COUNT(*) AS n FROM platform_unified_runs WHERE scope_key=%s',
                                         (scope.scope_key,))
        assert row['n'] == 0


def test_explicit_commits_are_distinct_and_replay_is_operation_bound(storage) -> None:
    scope, design, _, drafts = create(storage)
    adopt(drafts, scope, design)
    service = AssetRevisionService(storage.database, storage.artifacts)
    request = AssetCommitRequest(**preconditions(service, scope, design.design_id).model_dump())
    first = commit(service, scope, design, "first", request)
    second = commit(service, scope, design, "second", request)
    assert first.created and second.created
    assert first.revision.snapshot_hash == second.revision.snapshot_hash
    assert first.revision.design_revision_id != second.revision.design_revision_id
    assert (first.revision.seq, second.revision.seq) == (1, 2)
    assert second.revision.parent_revision_id == first.revision.design_revision_id
    replay = commit(service, scope, design, "first", request)
    assert not replay.created and replay.revision.design_revision_id == first.revision.design_revision_id
    with pytest.raises(ConflictError, match="幂等键"):
        commit(service, scope, design, "first", request.model_copy(update={"message": "changed"}))
    snapshot = service.read(scope=scope, design_id=design.design_id, revision_id=first.revision.design_revision_id)
    assert snapshot.identity.schema_version == 2 and snapshot.structure.presence == "present"
    state, source = drafts.read(scope=scope, design_id=design.design_id, kind="source")
    drafts.save(scope=scope, document=source, expected_version=state.version, expected_checksum=state.prepared.checksum,
                 actor=ACTOR, now=datetime.now(UTC))
    assert not commit(service, scope, design, "first", request).created
    with pytest.raises(PreconditionFailedError):
        commit(service, scope, design, "third", request)
    with storage.database.connection() as conn:
        rows = storage.database.fetch_all(conn, "SELECT role,source_version,structure_version "
                                          "FROM platform_revision_attachments WHERE design_revision_id=%s",
                                          (first.revision.design_revision_id,))
        assert {row["role"] for row in rows} == {"source_draft", "structure_document"}
        assert all(row["source_version"] == row["structure_version"] == 0 for row in rows)


@pytest.mark.parametrize("kind", ["source", "structure"])
def test_commit_rechecks_both_heads_after_object_io(storage, monkeypatch, kind) -> None:
    scope, design, _, drafts = create(storage)
    adopt(drafts, scope, design)
    service = AssetRevisionService(storage.database, storage.artifacts)
    original = service.store.commit_assets

    def race(**kwargs):
        state, document = drafts.read(scope=scope, design_id=design.design_id, kind=kind)
        drafts.save(scope=scope, document=document, expected_version=state.version,
                     expected_checksum=state.prepared.checksum, actor=ACTOR, now=datetime.now(UTC))
        return original(**kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(service.store, "commit_assets", race)
        with pytest.raises(PreconditionFailedError):
            commit(service, scope, design, "racing")
    assert service.store.count_revisions(scope=scope, design_id=design.design_id) == 0
    assert service.store.head(scope=scope, design_id=design.design_id) is None
    assert commit(service, scope, design, "racing").created


def test_concurrent_same_commit_operation_creates_exactly_one_revision(storage, monkeypatch) -> None:
    scope, design, _, drafts = create(storage)
    adopt(drafts, scope, design)
    service = AssetRevisionService(storage.database, storage.artifacts)
    original = service.store.commit_assets
    barrier = Barrier(2)

    def wait(**kwargs):
        barrier.wait(timeout=30)
        return original(**kwargs)

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as pool:
        patch.setattr(service.store, "commit_assets", wait)
        futures = [pool.submit(commit, service, scope, design, "same") for _ in range(2)]
        results = [future.result(timeout=45) for future in futures]
    assert sorted(result.created for result in results) == [False, True]
    assert len({result.revision.design_revision_id for result in results}) == 1
    assert service.store.count_revisions(scope=scope, design_id=design.design_id) == 1


@pytest.mark.parametrize("fault", ["head", "schema"])
def test_draft_database_metadata_corruption_fails_closed(storage, fault) -> None:
    scope, design, _, drafts = create(storage)
    adopt(drafts, scope, design)
    with storage.database.transaction() as conn:
        if fault == "head":
            storage.database.execute(conn, "UPDATE platform_design_draft_heads SET checksum=%s WHERE design_id=%s",
                                     ("sha256:" + "0" * 64, design.design_id))
        else:
            storage.database.execute(conn, "UPDATE platform_design_draft_versions SET schema_version=999 "
                                     "WHERE design_id=%s", (design.design_id,))
    with pytest.raises(ArtifactIntegrityError):
        drafts.read(scope=scope, design_id=design.design_id, kind="source")


def test_object_io_never_occurs_inside_business_transaction(storage, monkeypatch) -> None:
    scope, design, _, drafts = create(storage)
    service = AssetRevisionService(storage.database, storage.artifacts)
    transaction = storage.database.transaction
    backend = storage.artifacts.backend
    get, put = backend.get, backend.put
    active = False
    reads = 0

    @contextmanager
    def transaction_guard():
        nonlocal active
        with transaction() as conn:
            assert not active
            active = True
            try:
                yield conn
            finally:
                active = False

    def get_guard(*args, **kwargs):
        nonlocal reads
        assert not active, "持有数据库事务时访问了 MinIO"
        reads += 1
        return get(*args, **kwargs)

    def put_guard(*args, **kwargs):
        assert not active, "持有数据库事务时上传了 MinIO"
        return put(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(storage.database, "transaction", transaction_guard)
        patch.setattr(backend, "get", get_guard)
        patch.setattr(backend, "put", put_guard)
        adopt(drafts, scope, design)
        revision = commit(service, scope, design, "io-order").revision
        service.restore(scope=scope, design_id=design.design_id, revision_id=revision.design_revision_id,
                         expected=preconditions(service, scope, design.design_id), confirmation=True,
                         accept_legacy_absent=False, actor=ACTOR, now=datetime.now(UTC), idempotency_key="restore")
    assert reads > 0


def test_commit_audit_failure_rolls_back_ledger_head_files_and_attachments(storage, monkeypatch) -> None:
    scope, design, _, drafts = create(storage)
    adopt(drafts, scope, design)
    service = AssetRevisionService(storage.database, storage.artifacts)

    def fail(*args, **kwargs):
        raise RuntimeError("注入提交审计失败")

    with monkeypatch.context() as patch:
        patch.setattr(service.store.drafts, "_audit", fail)
        with pytest.raises(RuntimeError, match="提交审计失败"):
            commit(service, scope, design, "rollback")
    with storage.database.connection() as conn:
        for table in ("platform_unified_revisions", "platform_unified_design_heads",
                      "platform_unified_design_files", "platform_revision_attachments"):
            row = storage.database.fetch_one(conn, f"SELECT COUNT(*) AS n FROM {table} WHERE design_id=%s",
                                             (design.design_id,))
            assert row["n"] == 0
    assert commit(service, scope, design, "rollback").created


def test_restore_updates_only_drafts_and_explicit_commit_adds_new_history(storage) -> None:
    scope, design, _, drafts = create(storage)
    adopt(drafts, scope, design)
    service = AssetRevisionService(storage.database, storage.artifacts)
    first = commit(service, scope, design, "before").revision
    state, graph = drafts.read(scope=scope, design_id=design.design_id, kind="structure")
    payload = graph.payload()
    payload["blocks"]["b1"]["x"] += 100
    drafts.save(scope=scope, document=StructureDocument.model_validate(payload), expected_version=state.version,
                 expected_checksum=state.prepared.checksum, actor=ACTOR, now=datetime.now(UTC))
    second = commit(service, scope, design, "after").revision
    assert second.snapshot_hash != first.snapshot_hash
    expected = preconditions(service, scope, design.design_id)
    restored = service.restore(scope=scope, design_id=design.design_id, revision_id=first.design_revision_id,
                                expected=expected, confirmation=True, accept_legacy_absent=False,
                                actor=ACTOR, now=datetime.now(UTC), idempotency_key="restore-first")
    assert (restored[0].version, restored[1].version) == (1, 2)
    assert service.store.count_revisions(scope=scope, design_id=design.design_id) == 2
    assert service.store.head(scope=scope, design_id=design.design_id).design_revision_id == second.design_revision_id
    assert drafts.read(scope=scope, design_id=design.design_id, kind="structure")[1] == graph
    restored_source = drafts.read(scope=scope, design_id=design.design_id, kind="source")[1]
    assert restored_source.base_revision_id == first.design_revision_id
    third = commit(service, scope, design, "restore-commit").revision
    assert third.seq == 3 and third.snapshot_hash == first.snapshot_hash
    assert third.parent_revision_id == second.design_revision_id
    assert third.design_revision_id != first.design_revision_id
    with pytest.raises(PreconditionFailedError):
        service.restore(scope=scope, design_id=design.design_id, revision_id=second.design_revision_id,
                         expected=expected, confirmation=True, accept_legacy_absent=False,
                         actor=ACTOR, now=datetime.now(UTC), idempotency_key="stale-restore")


def test_legacy_restore_preview_is_read_only_and_requires_absent_graph_confirmation(storage) -> None:
    scope, design, body, drafts = create(storage)
    ledger = RevisionLedgerStore(storage.database)
    old = RevisionLedgerService(ledger, storage.artifacts).commit(
        scope=scope, design=design, body=body, expected_draft_version=0, actor=ACTOR, now=datetime.now(UTC),
    ).revision
    adopt(drafts, scope, design)
    service = AssetRevisionService(storage.database, storage.artifacts)
    before = storage.artifacts.manifest(f"design-{design.design_id}")
    source, graph = service.restore_preview(scope=scope, design_id=design.design_id, revision_id=old.design_revision_id)
    assert graph.presence == "legacy_absent" and not graph.blocks
    assert source.source_identity(design_key="fifo").snapshot_hash == old.snapshot_hash
    assert storage.artifacts.manifest(f"design-{design.design_id}") == before
    expected = preconditions(service, scope, design.design_id)
    with pytest.raises(InvalidRequestError, match="确认清除"):
        service.restore(scope=scope, design_id=design.design_id, revision_id=old.design_revision_id,
                         expected=expected, confirmation=True, accept_legacy_absent=False,
                         actor=ACTOR, now=datetime.now(UTC), idempotency_key="legacy-restore")
    service.restore(scope=scope, design_id=design.design_id, revision_id=old.design_revision_id,
                     expected=expected, confirmation=True, accept_legacy_absent=True,
                     actor=ACTOR, now=datetime.now(UTC), idempotency_key="legacy-restore")
    assert drafts.read(scope=scope, design_id=design.design_id, kind="structure")[1].presence == "legacy_absent"
    assert service.store.count_revisions(scope=scope, design_id=design.design_id) == 1
    assert service.read(scope=scope, design_id=design.design_id, revision_id=old.design_revision_id).revision == old


def test_revision_read_and_idempotent_replay_verify_frozen_structure_bytes(storage) -> None:
    scope, design, _, drafts = create(storage)
    adopt(drafts, scope, design)
    service = AssetRevisionService(storage.database, storage.artifacts)
    request = AssetCommitRequest(**preconditions(service, scope, design.design_id).model_dump())
    revision = commit(service, scope, design, "integrity", request).revision
    frozen = service.read(scope=scope, design_id=design.design_id, revision_id=revision.design_revision_id)
    ref = frozen.structure_ref.manifest
    storage.artifacts.backend.put(ref.relative_path, b"tampered", media_type=ref.media_type)
    with pytest.raises(ArtifactIntegrityError):
        service.read(scope=scope, design_id=design.design_id, revision_id=revision.design_revision_id)
    with pytest.raises(ArtifactIntegrityError):
        commit(service, scope, design, "integrity", request)


def test_restore_audit_failure_keeps_both_heads_unchanged(storage, monkeypatch) -> None:
    scope, design, _, drafts = create(storage)
    adopt(drafts, scope, design)
    service = AssetRevisionService(storage.database, storage.artifacts)
    revision = commit(service, scope, design, "restore-base").revision
    expected = preconditions(service, scope, design.design_id)

    def fail(*args, **kwargs):
        raise RuntimeError("注入恢复审计失败")

    with monkeypatch.context() as patch:
        patch.setattr(service.store.drafts, "_audit", fail)
        with pytest.raises(RuntimeError, match="恢复审计失败"):
            service.restore(scope=scope, design_id=design.design_id, revision_id=revision.design_revision_id,
                             expected=expected, confirmation=True, accept_legacy_absent=False,
                             actor=ACTOR, now=datetime.now(UTC), idempotency_key="audit-rollback")
    assert preconditions(service, scope, design.design_id) == expected
    for kind in ("source", "structure"):
        with pytest.raises(ResourceNotFoundError):
            drafts.read(scope=scope, design_id=design.design_id, kind=kind, version=1)
    assert service.store.count_revisions(scope=scope, design_id=design.design_id) == 1
    with storage.database.connection() as conn:
        row = storage.database.fetch_one(conn, "SELECT COUNT(*) AS n FROM platform_ide_operations "
                                         "WHERE scope_key=%s", (scope.scope_key,))
    assert row["n"] == 0
    service.restore(scope=scope, design_id=design.design_id, revision_id=revision.design_revision_id,
                    expected=expected, confirmation=True, accept_legacy_absent=False,
                    actor=ACTOR, now=datetime.now(UTC), idempotency_key="audit-rollback")


def test_unknown_revision_schema_is_rejected_even_with_valid_bytes_and_checksum(storage) -> None:
    scope, design, body, _ = create(storage)
    ledger = RevisionLedgerStore(storage.database)
    legacy = RevisionLedgerService(ledger, storage.artifacts)
    revision = legacy.commit(scope=scope, design=design, body=body, expected_draft_version=0,
                              actor=ACTOR, now=datetime.now(UTC)).revision
    payload = legacy.read_revision(scope=scope, revision_id=revision.design_revision_id).manifest
    payload["schema_version"] = 999
    ref = storage.artifacts.put_json(run_id=f"design-{design.design_id}", name="unknown_schema", payload=payload)
    with storage.database.transaction() as conn:
        storage.database.execute(conn, "UPDATE platform_unified_revisions SET manifest_ref_json=%s "
                                 "WHERE design_revision_id=%s", (ref.model_dump_json(), revision.design_revision_id))
    with pytest.raises(ArtifactIntegrityError, match="未知 Revision"):
        AssetRevisionService(storage.database, storage.artifacts).read(
            scope=scope, design_id=design.design_id, revision_id=revision.design_revision_id,
        )


def restore_request(service, scope, design, revision, key):
    return dict(scope=scope, design_id=design.design_id, revision_id=revision.design_revision_id,
                expected=preconditions(service, scope, design.design_id), confirmation=True,
                accept_legacy_absent=False, actor=ACTOR, now=datetime.now(UTC), idempotency_key=key)


def test_restore_replay_survives_restart_and_later_edits_without_uploads(storage):
    scope, design, _, drafts = create(storage)
    adopt(drafts, scope, design)
    service = AssetRevisionService(storage.database, storage.artifacts)
    revision = commit(service, scope, design, "base").revision
    request = restore_request(service, scope, design, revision, "restore-once")
    first = service.restore(**request)
    state, source = drafts.read(scope=scope, design_id=design.design_id, kind="source")
    drafts.save(scope=scope, document=source, expected_version=state.version,
                expected_checksum=state.prepared.checksum, actor=ACTOR, now=datetime.now(UTC))
    before = storage.artifacts.manifest(f"design-{design.design_id}")
    reopened = AssetRevisionService(storage.database, storage.artifacts)
    assert reopened.restore(**request) == first
    assert storage.artifacts.manifest(f"design-{design.design_id}") == before
    assert preconditions(reopened, scope, design.design_id).source_version == 2
    assert reopened.store.count_revisions(scope=scope, design_id=design.design_id) == 1
    with pytest.raises(ConflictError, match="幂等键"):
        reopened.restore(**{**request, "accept_legacy_absent": True})
    with pytest.raises(PreconditionFailedError):
        reopened.restore(**{**request, "actor": "user:other"})
    with pytest.raises(PreconditionFailedError):
        reopened.restore(**{**request, "idempotency_key": "other"})


def test_concurrent_restore_replays_one_atomic_pair_and_one_audit(storage, monkeypatch):
    scope, design, _, drafts = create(storage)
    adopt(drafts, scope, design)
    service = AssetRevisionService(storage.database, storage.artifacts)
    revision = commit(service, scope, design, "base").revision
    request = restore_request(service, scope, design, revision, "concurrent")
    original = service.store.restore_drafts
    barrier = Barrier(2)

    def wait(**kwargs):
        barrier.wait(timeout=30)
        return original(**kwargs)

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as pool:
        patch.setattr(service.store, "restore_drafts", wait)
        futures = [pool.submit(service.restore, **request) for _ in range(2)]
        results = [future.result(timeout=45) for future in futures]
    assert results[0] == results[1]
    assert (results[0][0].version, results[0][1].version) == (1, 1)
    assert preconditions(service, scope, design.design_id).source_version == 1
    with storage.database.connection() as conn:
        audit = storage.database.fetch_one(conn, "SELECT COUNT(*) AS n FROM platform_audit "
                                           "WHERE target_id=%s AND reason='restore_drafts'", (design.design_id,))
        operations = storage.database.fetch_one(conn, "SELECT COUNT(*) AS n FROM platform_ide_operations "
                                                "WHERE scope_key=%s", (scope.scope_key,))
    assert audit["n"] == operations["n"] == 1


def created_scope(storage) -> tuple[ResourceScope, DraftAssetService]:
    spaces = SpaceAdminStore(storage.database)
    for create in (lambda: spaces.create_tenant("assets", "资产测试租户"),
                   lambda: spaces.create_project("assets", "p", "资产测试项目")):
        # 本模块其他 fixture 或并发测试已创建同名租户/项目时容忍冲突。
        with suppress(ConflictError):
            create()
    scope = ResourceScope.workspace_scope("assets", "p", f"w-create-{uuid4().hex[:8]}", ACTOR)
    spaces.create_workspace(scope.tenant, scope.project, scope.workspace, scope.owner, "资产新建测试工作区")
    return scope, DraftAssetService(storage.database, storage.artifacts)


def test_assets_create_is_atomic_idempotent_and_rejects_conflicts(storage) -> None:
    scope, service = created_scope(storage)
    request = AssetDesignCreate(design_key="created-fifo", top_module="fifo",
                                description="新建设计", tags=("golden",))
    view, created = service.create(scope=scope, request=request, actor=ACTOR,
                                   now=datetime.now(UTC), idempotency_key="op-1")
    assert created and view.draft_authority == "assets" and view.metadata_version == 0
    assert view.top_module == "fifo" and view.design_key == "created-fifo"
    assert view.metadata.description == "新建设计" and view.metadata.tags == ("golden",)
    source = service.read(scope=scope, design_id=view.design_id, kind="source")[1]
    assert source.files == () and source.parameters == {} and source.entry_file is None
    assert source.include_dirs == (".",)
    structure = service.read(scope=scope, design_id=view.design_id, kind="structure")[1]
    assert structure.presence == "present" and structure.blocks == {} and structure.nets == {}
    replay, created_again = service.create(scope=scope, request=request, actor=ACTOR,
                                           now=datetime.now(UTC), idempotency_key="op-1")
    assert not created_again and replay.design_id == view.design_id
    assert replay.metadata_version == 0
    other = AssetDesignCreate.model_validate({**request.model_dump(by_alias=True), "design_key": "created-axi"})
    second, _ = service.create(scope=scope, request=other, actor=ACTOR,
                               now=datetime.now(UTC), idempotency_key="op-2")
    assert second.design_id != view.design_id and second.design_key == "created-axi"
    # 相同正文、不同幂等键但 design_key 冲突：这是业务冲突，不是幂等重放。
    with pytest.raises(ConflictError, match="design_key"):
        service.create(scope=scope, request=request, actor=ACTOR,
                       now=datetime.now(UTC), idempotency_key="op-3")
    missing = ResourceScope.workspace_scope("assets", "p", f"w-missing-{uuid4().hex[:6]}", ACTOR)
    with pytest.raises(ResourceNotFoundError, match="工作区"):
        service.create(scope=missing, request=request, actor=ACTOR,
                       now=datetime.now(UTC), idempotency_key="op-4")


def test_assets_template_create_copies_approved_golden_bytes(storage) -> None:
    scope, service = created_scope(storage)
    request = AssetDesignCreate(design_key="template-fifo", mode="template", template="fifo")
    view, created = service.create(scope=scope, request=request, actor=ACTOR,
                                   now=datetime.now(UTC), idempotency_key="tpl-1")
    assert created and view.top_module == "fifo"
    assert view.metadata.template_source == "registry:fifo:legacy"
    source = service.read(scope=scope, design_id=view.design_id, kind="source")[1]
    profile = get_design_profile("fifo", root=repository_root())
    assert source.parameters == dict(profile.parameter_values)
    assert source.entry_file == "rtl/fifo.sv" and source.compile_order == ("rtl/fifo.sv",)
    golden = (repository_root() / "examples/fifo/rtl/fifo.sv").read_bytes()
    assert service.documents.artifacts.read_bytes(source.files[0].artifact) == golden


def test_metadata_patch_cas_archive_restore_and_shared_field_invalidation(storage) -> None:
    scope, service = created_scope(storage)
    view, _ = service.create(scope=scope, request=AssetDesignCreate(design_key="patched-design", top_module="top1"),
                             actor=ACTOR, now=datetime.now(UTC), idempotency_key="p-0")
    with pytest.raises(PreconditionFailedError):
        service.patch(scope=scope, design_id=view.design_id, patch=AssetDesignPatch(description="x"),
                      expected_version=1, expected_checksum=view.checksum, actor=ACTOR, now=datetime.now(UTC))
    patched = service.patch(scope=scope, design_id=view.design_id, patch=AssetDesignPatch(
        display_name="重命名", description="描述", tags=("a", "b")),
        expected_version=0, expected_checksum=view.checksum, actor=ACTOR, now=datetime.now(UTC))
    assert patched.metadata_version == 1 and patched.display_name == "重命名"
    assert patched.metadata.description == "描述" and patched.metadata.tags == ("a", "b")
    assert patched.checksum != view.checksum
    archived = service.patch(scope=scope, design_id=view.design_id, patch=AssetDesignPatch(status="archived"),
                             expected_version=1, expected_checksum=patched.checksum,
                             actor=ACTOR, now=datetime.now(UTC))
    assert archived.status == "archived" and archived.metadata_version == 2
    source_state, source = service.read(scope=scope, design_id=view.design_id, kind="source")
    with pytest.raises(ConflictError, match="归档"):
        service.save(scope=scope, document=source, expected_version=source_state.version,
                     expected_checksum=source_state.prepared.checksum, actor=ACTOR, now=datetime.now(UTC))
    restored = service.patch(scope=scope, design_id=view.design_id, patch=AssetDesignPatch(status="active"),
                             expected_version=2, expected_checksum=archived.checksum,
                             actor=ACTOR, now=datetime.now(UTC))
    assert restored.status == "active"
    with storage.database.connection() as conn:
        row = storage.database.fetch_one(conn, "SELECT status, archived_at FROM platform_designs "
                                         "WHERE design_id=%s", (view.design_id,))
        assert row["status"] == "active" and row["archived_at"] is None
    live = service.store.design_view(scope=scope, design_id=view.design_id)
    assert live.checksum == restored.checksum


def test_adopt_legacy_keeps_user_metadata_and_detects_checksum_faults(storage) -> None:
    scope, design, _, service = create(storage)
    kept = DesignMetadata(description="旧描述", category="ip", tags=("x",))
    values = (design.design_id, scope.scope_key, kept.description, kept.category,
              "[\"x\"]", None, kept.checksum)
    with storage.database.transaction() as conn:
        storage.database.execute(
            conn, "INSERT INTO platform_design_metadata (design_id,scope_key,description,category,tags_json,"
            "template_source,draft_authority,version,checksum,updated_by,updated_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,'legacy',3,%s,'user:old',UTC_TIMESTAMP(6))", values,
        )
    adopt(service, scope, design)
    view = service.store.design_view(scope=scope, design_id=design.design_id)
    assert view.draft_authority == "assets" and view.metadata_version == 4
    assert view.metadata == kept
    with pytest.raises(ConflictError, match="独立草稿"):
        adopt(service, scope, design)


@pytest.mark.parametrize("kind", ["source", "structure"])
def test_restore_rechecks_both_heads_after_upload_and_records_no_failed_operation(storage, monkeypatch, kind):
    scope, design, _, drafts = create(storage)
    adopt(drafts, scope, design)
    service = AssetRevisionService(storage.database, storage.artifacts)
    revision = commit(service, scope, design, "base").revision
    request = restore_request(service, scope, design, revision, "racing")
    original = service.store.restore_drafts

    def race(**kwargs):
        state, document = drafts.read(scope=scope, design_id=design.design_id, kind=kind)
        drafts.save(scope=scope, document=document, expected_version=state.version,
                    expected_checksum=state.prepared.checksum, actor=ACTOR, now=datetime.now(UTC))
        return original(**kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(service.store, "restore_drafts", race)
        with pytest.raises(PreconditionFailedError):
            service.restore(**request)
    with storage.database.connection() as conn:
        row = storage.database.fetch_one(conn, "SELECT COUNT(*) AS n FROM platform_ide_operations "
                                         "WHERE scope_key=%s", (scope.scope_key,))
    assert row["n"] == 0
    other_kind = "structure" if kind == "source" else "source"
    assert drafts.read(scope=scope, design_id=design.design_id, kind=other_kind)[0].version == 0
    assert service.store.count_revisions(scope=scope, design_id=design.design_id) == 1
    service.restore(**restore_request(service, scope, design, revision, "racing"))


def test_legacy_batch_migration_reports_per_design_outcomes(storage) -> None:
    scope = ResourceScope.workspace_scope("assets", "p", f"w-batch-{uuid4().hex[:8]}", ACTOR)
    service = DraftAssetService(storage.database, storage.artifacts)
    legacy_store = DesignStore(storage.database)
    healthy: list = []
    for index in range(2):
        design_id = uuid4().hex
        body = _body(design_id).model_copy(update={"diagram": canvas()})
        record = replace(_record(design_id, scope), design_key=f"batch-ok-{index}")
        healthy.append(legacy_store.create(record, draft=body))
    broken_id = uuid4().hex
    broken_record = replace(_record(broken_id, scope), design_key="batch-broken")
    legacy_store.create(broken_record,
                        draft=_body(broken_id).model_copy(update={"diagram": canvas()}))
    # 损坏 checksum 的旧草稿：fail-closed 记录原因，不阻塞同批其他设计。
    with storage.database.transaction() as conn:
        storage.database.execute(conn, "UPDATE platform_designs SET draft_checksum=%s "
                                 "WHERE scope_key=%s AND design_id=%s",
                                 ("sha256:" + "0" * 64, scope.scope_key, broken_id))
    report = service.migrate_legacy_batch(scope=scope, actor=ACTOR, now=datetime.now(UTC))
    assert sorted(report["migrated"]) == sorted(design.design_id for design in healthy)
    assert report["skipped"] == []
    assert [item["design_id"] for item in report["failed"]] == [broken_id]
    assert "ArtifactIntegrityError" in report["failed"][0]["error"]
    assert report["remaining"] == 1
    # 重入：已迁移的不再选中；损坏项仍失败并被记录，remaining 保持真实。
    again = service.migrate_legacy_batch(scope=scope, actor=ACTOR, now=datetime.now(UTC))
    assert again["migrated"] == [] and again["skipped"] == []
    assert [item["design_id"] for item in again["failed"]] == [broken_id]
    assert again["remaining"] == 1
    # 归档设计不参与迁移；limit 只处理一个待迁移项。
    archived_id = uuid4().hex
    archived_record = replace(_record(archived_id, scope), design_key="batch-archived")
    legacy_store.create(archived_record, draft=_body(archived_id))
    with storage.database.transaction() as conn:
        storage.database.execute(conn, "UPDATE platform_designs SET status='archived' "
                                 "WHERE scope_key=%s AND design_id=%s", (scope.scope_key, archived_id))
    third = service.migrate_legacy_batch(scope=scope, actor=ACTOR, now=datetime.now(UTC), limit=1)
    assert third["migrated"] == [] and third["skipped"] == []
    assert [item["design_id"] for item in third["failed"]] == [broken_id]
    with pytest.raises(InvalidRequestError):
        service.migrate_legacy_batch(scope=scope, actor=ACTOR, now=datetime.now(UTC), limit=0)


def _blank_design(storage, service: DraftAssetService):
    spaces = SpaceAdminStore(storage.database)
    with suppress(ConflictError):
        spaces.create_tenant("assets", "import test tenant")
        spaces.create_project("assets", "p", "import test project")
    scope = ResourceScope.workspace_scope("assets", "p", f"w-import-{uuid4().hex[:8]}", ACTOR)
    spaces.create_workspace(scope.tenant, scope.project, scope.workspace, scope.owner, "import test workspace")
    request = AssetDesignCreate(design_key=f"import-{uuid4().hex[:8]}", mode="empty", top_module="fifo")
    view, created = service.create(scope=scope, request=request, actor=ACTOR, now=datetime.now(UTC),
                                   idempotency_key=uuid4().hex)
    assert created
    return scope, view


def test_import_preview_apply_replay_and_stale_cas(storage) -> None:
    service = DraftAssetService(storage.database, storage.artifacts)
    imports = AssetImportService(service)
    scope, view = _blank_design(storage, service)
    state, source = service.read(scope=scope, design_id=view.design_id, kind="source")
    assert state.version == 0 and source.files == ()
    data = _zip(("rtl/fifo.sv", b"module fifo;\nendmodule\n"), ("rtl/alu.sv", b"module alu;\nendmodule\n"))
    session = imports.preview(scope=scope, design_id=view.design_id, data=data, actor=ACTOR, now=datetime.now(UTC))
    assert len(session.import_id) == 32
    assert [item.path for item in session.plan.files] == ["rtl/alu.sv", "rtl/fifo.sv"]
    # 归档含多个源文件：不自动建议入口，应用时需显式提供 entry_file。
    assert session.plan.entry_suggestion is None
    assert any("多个源文件" in warning for warning in session.warnings)
    assert session.conflicts == ()
    fetched = imports.get(scope=scope, design_id=view.design_id, import_id=session.import_id)
    assert fetched.plan.projection() == session.plan.projection()
    assert fetched.preview_checksum == session.preview_checksum
    with pytest.raises(ResourceNotFoundError):
        imports.get(scope=scope, design_id=view.design_id, import_id="0" * 32)
    result = imports.apply(scope=scope, design_id=view.design_id, import_id=session.import_id,
                           entry_file="rtl/fifo.sv", overwrite=False, expected_version=state.version,
                           expected_checksum=state.prepared.checksum, actor=ACTOR, now=datetime.now(UTC),
                           idempotency_key="import-once")
    assert result.applied == ("rtl/alu.sv", "rtl/fifo.sv") and result.source_version == 1
    saved_state, saved = service.read(scope=scope, design_id=view.design_id, kind="source")
    assert saved.entry_file == "rtl/fifo.sv" and saved.compile_order == ("rtl/alu.sv", "rtl/fifo.sv")
    assert result.source_checksum == saved_state.prepared.checksum
    # 同键同参重放返回同一回执，不产生新版本。
    replay = imports.apply(scope=scope, design_id=view.design_id, import_id=session.import_id,
                           entry_file="rtl/fifo.sv", overwrite=False, expected_version=state.version,
                           expected_checksum=state.prepared.checksum, actor=ACTOR, now=datetime.now(UTC),
                           idempotency_key="import-once")
    assert replay == result
    assert service.read(scope=scope, design_id=view.design_id, kind="source")[0].version == 1
    # 新键 + 过期 CAS → 412；新键 + 新 CAS 但无 overwrite → 冲突。
    with pytest.raises(PreconditionFailedError):
        imports.apply(scope=scope, design_id=view.design_id, import_id=session.import_id,
                      entry_file="rtl/fifo.sv", overwrite=False, expected_version=0,
                      expected_checksum=state.prepared.checksum, actor=ACTOR, now=datetime.now(UTC),
                      idempotency_key="import-again")
    with pytest.raises(ConflictError, match="冲突"):
        imports.apply(scope=scope, design_id=view.design_id, import_id=session.import_id,
                      entry_file="rtl/fifo.sv", overwrite=False, expected_version=1,
                      expected_checksum=saved_state.prepared.checksum, actor=ACTOR, now=datetime.now(UTC),
                      idempotency_key="import-third")


def test_import_conflict_overwrite_rejects_legacy_archived(storage) -> None:
    scope, design, _, service = create(storage)
    adopt(service, scope, design)
    imports = AssetImportService(service)
    design_id = design.design_id
    data = _zip(("rtl/fifo.sv", b"module fifo(input clk);\nendmodule\n"),
                ("rtl/new_def.svh", b"`define X 1\n"))
    state, _ = service.read(scope=scope, design_id=design_id, kind="source")
    session = imports.preview(scope=scope, design_id=design_id, data=data, actor=ACTOR, now=datetime.now(UTC))
    assert session.conflicts == ("rtl/fifo.sv",)
    assert any("同名冲突" in warning for warning in session.warnings)
    with pytest.raises(ConflictError):
        imports.apply(scope=scope, design_id=design_id, import_id=session.import_id, entry_file=None,
                      overwrite=False, expected_version=state.version,
                      expected_checksum=state.prepared.checksum, actor=ACTOR, now=datetime.now(UTC),
                      idempotency_key="conflict-1")
    result = imports.apply(scope=scope, design_id=design_id, import_id=session.import_id, entry_file=None,
                           overwrite=True, expected_version=state.version,
                           expected_checksum=state.prepared.checksum, actor=ACTOR, now=datetime.now(UTC),
                           idempotency_key="conflict-2")
    assert result.applied == ("rtl/fifo.sv", "rtl/new_def.svh")
    _, merged = service.read(scope=scope, design_id=design_id, kind="source")
    assert merged.entry_file == "rtl/fifo.sv" and merged.compile_order == ("rtl/fifo.sv",)
    assert len(merged.files) == 2
    assert next(file for file in merged.files if file.path == "rtl/new_def.svh").role == "header"
    # 未迁移 legacy 设计：预检即拒绝。
    legacy_scope, legacy_design, _, _ = create(storage)
    with pytest.raises(ConflictError, match="authority"):
        imports.preview(scope=legacy_scope, design_id=legacy_design.design_id, data=data,
                        actor=ACTOR, now=datetime.now(UTC))
    # 归档设计拒绝一切导入写入。
    view = service.view(scope=scope, design_id=design_id)
    service.patch(scope=scope, design_id=design_id, patch=AssetDesignPatch(status="archived"),
                  expected_version=view.metadata_version, expected_checksum=view.checksum,
                  actor=ACTOR, now=datetime.now(UTC))
    with pytest.raises(ConflictError, match="归档"):
        imports.preview(scope=scope, design_id=design_id, data=data, actor=ACTOR, now=datetime.now(UTC))


def test_import_tampered_bytes_and_preview_fail_closed(storage) -> None:
    scope, design, _, service = create(storage)
    adopt(service, scope, design)
    imports = AssetImportService(service)
    design_id = design.design_id
    data = _zip(("rtl/fifo.sv", b"module fifo;\nendmodule\n"))
    session = imports.preview(scope=scope, design_id=design_id, data=data, actor=ACTOR, now=datetime.now(UTC))
    state, _ = service.read(scope=scope, design_id=design_id, kind="source")
    # 远程对象被篡改：回源物化后的 checksum 校验必须拒绝，不返回脏字节。
    with storage.database.connection() as conn:
        row = storage.database.fetch_one(
            conn, "SELECT zip_ref_json FROM platform_design_import_sessions "
            "WHERE scope_key=%s AND design_id=%s AND import_id=%s",
            (scope.scope_key, design_id, session.import_id))
    ref = ArtifactRef.model_validate_json(row["zip_ref_json"])
    cached = storage.artifacts.path_of(ref)
    storage.artifacts.backend.put(ref.relative_path, b"T" * ref.size_bytes, media_type=ref.media_type)
    cached.unlink()
    with pytest.raises(ArtifactIntegrityError, match="checksum"):
        imports.apply(scope=scope, design_id=design_id, import_id=session.import_id, entry_file=None,
                      overwrite=False, expected_version=state.version,
                      expected_checksum=state.prepared.checksum, actor=ACTOR, now=datetime.now(UTC),
                      idempotency_key="tamper-1")
    # 预检投影被篡改：重放摘要不匹配，拒绝应用。
    with storage.database.transaction() as conn:
        storage.database.execute(
            conn, "UPDATE platform_design_import_sessions SET preview_json=%s "
            "WHERE scope_key=%s AND design_id=%s AND import_id=%s",
            ('{"schema":1,"files":[]}', scope.scope_key, design_id, session.import_id))
    with pytest.raises(ArtifactIntegrityError, match="预检"):
        imports.apply(scope=scope, design_id=design_id, import_id=session.import_id, entry_file=None,
                      overwrite=False, expected_version=state.version,
                      expected_checksum=state.prepared.checksum, actor=ACTOR, now=datetime.now(UTC),
                      idempotency_key="tamper-2")


def test_generation_preview_apply_replay_and_stale_cas(storage) -> None:
    service = DraftAssetService(storage.database, storage.artifacts)
    generations = AssetGenerationService(service, llm=ScriptedLLM([RTL, RTL]))
    scope, view = _blank_design(storage, service)
    design_id = view.design_id
    # 写入结构草稿（blank version 0 → 1），画布与候选 fifo 模块端口对齐。
    structure_state, _ = service.read(scope=scope, design_id=design_id, kind="structure")
    assert structure_state.version == 0
    payload = _structure().payload()
    payload["design_id"] = design_id
    structure = StructureDocument.model_validate(payload)
    saved = service.save(scope=scope, document=structure, expected_version=structure_state.version,
                         expected_checksum=structure_state.prepared.checksum, actor=ACTOR, now=datetime.now(UTC))
    assert saved.version == 1

    def apply_call(generation_id, *, source_version, source_checksum, overwrite, key):
        return generations.apply(
            scope=scope, design_id=design_id, generation_id=generation_id, entry_file=None,
            overwrite=overwrite, expected_source_version=source_version,
            expected_source_checksum=source_checksum,
            expected_structure_version=saved.version,
            expected_structure_checksum=saved.prepared.checksum,
            actor=ACTOR, now=datetime.now(UTC), idempotency_key=key)

    session = generations.preview(scope=scope, design_id=design_id,
                                  requirement="8 位同步 FIFO，寄存器输出",
                                  actor=ACTOR, now=datetime.now(UTC), idempotency_key="gen-1")
    assert len(session.generation_id) == 32 and session.plan.spec_source == "requirement"
    assert [item.path for item in session.files] == ["fifo.sv"]
    assert "module fifo(" in session.files[0].text
    assert session.plan.entry_suggestion == "fifo.sv" and session.conflicts == () and session.warnings == ()
    replay = generations.preview(scope=scope, design_id=design_id, requirement="8 位同步 FIFO，寄存器输出",
                                 actor=ACTOR, now=datetime.now(UTC), idempotency_key="gen-1")
    assert replay.generation_id == session.generation_id

    source_state, _ = service.read(scope=scope, design_id=design_id, kind="source")
    result = apply_call(session.generation_id, source_version=source_state.version,
                        source_checksum=source_state.prepared.checksum, overwrite=False, key="apply-1")
    assert result.applied == ("fifo.sv",) and result.replaced == () and result.divergent == ()
    assert result.source_version == source_state.version + 1
    _, merged = service.read(scope=scope, design_id=design_id, kind="source")
    assert [item.path for item in merged.files] == ["fifo.sv"] and merged.entry_file == "fifo.sv"
    binding = merged.generation[0]
    assert binding.path == "fifo.sv" and binding.source_checksum == merged.files[0].file_digest
    assert binding.structure_semantic_checksum == structure.semantic_checksum
    # 幂等重放：同键且同请求体（原始声明）读回原回执，即使草稿已推进；换声明即换请求，回 409。
    assert apply_call(session.generation_id, source_version=source_state.version,
                      source_checksum=source_state.prepared.checksum, overwrite=False, key="apply-1") == result
    with pytest.raises(ConflictError, match="幂等键"):
        apply_call(session.generation_id, source_version=result.source_version,
                   source_checksum=result.source_checksum, overwrite=False, key="apply-1")

    # 过期 CAS：新预览后声明旧源码版本 → 412；源码当前但结构过期 → 412。
    session2 = generations.preview(scope=scope, design_id=design_id, requirement="再次生成同名候选验证冲突",
                                   actor=ACTOR, now=datetime.now(UTC), idempotency_key="gen-2")
    assert session2.generation_id != session.generation_id
    source2_state, _ = service.read(scope=scope, design_id=design_id, kind="source")
    with pytest.raises(PreconditionFailedError):
        apply_call(session2.generation_id, source_version=source_state.version,
                   source_checksum=source_state.prepared.checksum, overwrite=False, key="apply-stale-1")
    with pytest.raises(PreconditionFailedError):
        generations.apply(scope=scope, design_id=design_id, generation_id=session2.generation_id,
                          entry_file=None, overwrite=False,
                          expected_source_version=source2_state.version,
                          expected_source_checksum=source2_state.prepared.checksum,
                          expected_structure_version=structure_state.version,
                          expected_structure_checksum=structure_state.prepared.checksum,
                          actor=ACTOR, now=datetime.now(UTC), idempotency_key="apply-stale-2")
    # 冲突：候选与现有文件同名且不 overwrite → 409（回执未登记，同键重试仍 409）。
    for _ in range(2):
        with pytest.raises(ConflictError, match="fifo.sv"):
            apply_call(session2.generation_id, source_version=source2_state.version,
                       source_checksum=source2_state.prepared.checksum, overwrite=False, key="apply-2")
    # 未迁移 legacy 设计：预检即拒绝。
    legacy_scope, legacy_design, _, _ = create(storage)
    with pytest.raises(ConflictError, match="authority"):
        generations.preview(scope=legacy_scope, design_id=legacy_design.design_id, requirement="任意需求文本",
                            actor=ACTOR, now=datetime.now(UTC), idempotency_key="gen-legacy")


def test_project_metadata_activities_and_identity2_index_rebuild(storage) -> None:
    """Project metadata 的 CAS/审计流，与 identity2 revision 的索引分派读取。"""

    # Project 真相在平台表：幂等补齐 tenant/project 行（fixture 不预建）。
    spaces = SpaceAdminStore(storage.database)
    with suppress(ConflictError):
        spaces.create_tenant("assets", "双画布 tenant")
    with suppress(ConflictError):
        spaces.create_project("assets", "p", "双画布项目")

    # identity2 revision：legacy 基链显式拒绝并指认正确入口；统一账本读取保留完整身份。
    # 分派读取后 rebuild 能校验并修复统一索引。
    scope, design, body, service = create(storage)
    spaces.create_workspace(scope.tenant, scope.project, scope.workspace, scope.owner, "迁移演示工作区")
    source_state, graph_state = adopt(service, scope, design)
    revisions = AssetRevisionService(storage.database, storage.artifacts)
    result = revisions.commit(scope=scope, design_id=design.design_id, request=AssetCommitRequest(
        source_version=source_state.version, source_checksum=source_state.prepared.checksum,
        structure_version=graph_state.version, structure_checksum=graph_state.prepared.checksum,
    ), idempotency_key="ide-rebuild-commit", actor=ACTOR, now=datetime.now(UTC))
    ledger = RevisionLedgerStore(storage.database)
    legacy = RevisionLedgerService(ledger, storage.artifacts)
    # 拒绝义务在基类 legacy 链上：必须指认正确入口，不能落到模糊的哈希重算失配。
    with pytest.raises(ArtifactIntegrityError, match="identity2 Revision 需经统一资产链读取"):
        DesignService.read_revision(legacy, scope=scope, revision_id=result.revision.design_revision_id)
    # 统一读取链反而必须成功，且不把 identity2 重算成旧快照（三哈希 + schema 2 保留）。
    unified = legacy.read_revision(scope=scope, revision_id=result.revision.design_revision_id)
    assert unified.manifest["schema_version"] == 2
    assert unified.revision.design_revision_id == result.revision.design_revision_id
    assert unified.revision.snapshot_hash == result.revision.snapshot_hash
    assert "rtl/fifo.sv" in unified.texts
    index_service = DesignIndexService(designs=legacy, store=ledger,
                                       index=DesignFileIndexStore(storage.database, unified=True),
                                       revisions=revisions)
    assert index_service.rebuild(scope=scope, design_id=design.design_id).consistent
    with storage.database.connection() as conn:
        storage.database.execute(conn, "DELETE FROM platform_unified_design_files "
                                       "WHERE scope_key=%s AND design_id=%s", (scope.scope_key, design.design_id))
    report = index_service.rebuild(scope=scope, design_id=design.design_id)
    # consistent=False 指本次巡检发现过缺口；行已整版修复，重跑应为干净。
    assert report.revisions == 1 and report.rebuilt_revisions == 1 and not report.consistent
    assert len(report.items) == 1 and report.items[0].missing == ("rtl/fifo.sv",)
    rerun = index_service.rebuild(scope=scope, design_id=design.design_id)
    assert rerun.consistent and rerun.rebuilt_revisions == 0

    # Project metadata：版本 CAS 推进、同事务审计即活动流、真实 counts（至少含本测试的设计/工作区）。
    projects = AssetProjectStore(storage.database)
    scope_p = ResourceScope.project_scope("assets", "p")
    before = projects.view(scope=scope_p)
    assert before.metadata_version == 0 and before.design_count >= 1 and before.workspace_count >= 1
    patched = projects.patch(scope=scope_p, patch=ProjectMetadataPatch(description="双画布项目", status="active"),
                             expected_version=before.metadata_version, expected_checksum=before.checksum,
                             actor=ACTOR, now=datetime.now(UTC))
    assert patched.metadata_version == 1 and patched.metadata.description == "双画布项目"
    assert patched.owner_subject == ACTOR
    with pytest.raises(PreconditionFailedError):
        projects.patch(scope=scope_p, patch=ProjectMetadataPatch(description="过期声明"), expected_version=0,
                       expected_checksum=before.checksum, actor=ACTOR, now=datetime.now(UTC))
    items = projects.activities(scope=scope_p, limit=10)
    assert items[0].action == "edit_project" and items[0].subject == ACTOR
    assert items[0].context["fields"] == ["description", "status"] and items[0].context["metadata_version"] == 1
