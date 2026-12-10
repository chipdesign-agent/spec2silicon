"""真实 MySQL + MinIO 的派生文件索引契约（阶段十三 P2-A）。

覆盖四件事：

1. 提交时索引行与 revision 同事务写入，且逐字段等于 manifest 投影；
2. 索引被删/被改后，``dry_run`` 只报告，``rebuild`` 从 manifest 修复并复验一致；
3. 索引写入失败（同批重复 path）整事务回滚：不留 revision 行、不推进 head；
4. 提案关联只走 ``binding → run → proposal``，``valid`` / ``invalid`` 由 entry
   摘要判定，无 binding 的 run 不参与列表。

每个用例使用唯一 design_id / run_id，``finally`` 只删除自己写入的行。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from app.canvas.store import CanvasProposalRecord, CanvasStore
from app.design.binding import BindingStore, build_binding
from app.design.file_index import DesignFileIndexStore, DesignIndexService, index_rows
from app.design.models import DesignDraftBody, DesignRecord, DesignRevisionRecord
from app.design.proposal_link import ProposalLinkService
from app.design.service import DesignService
from app.design.store import DesignStore
from app.errors import StorageBackendError
from app.models.design_snapshot import text_digest
from app.models.enums import ArtifactKind
from app.security.scope import ResourceScope
from tests.support.mysql_env import OpenTestStorage, open_test_storage

pytestmark = pytest.mark.storage_docker

ENTRY_TEXT = "module fifo(input clk); endmodule\n"
ENTRY_V2 = "module fifo(input clk, input rst); endmodule\n"
HEADER_TEXT = "`define WIDTH 8\n"
ACTOR = "user:it-p2a"


def _scope() -> ResourceScope:
    return ResourceScope.workspace_scope("it-p2a", "proj", f"w-{uuid.uuid4().hex[:8]}", ACTOR)


def _now() -> datetime:
    return datetime.now(UTC)


def _record(design_id: str, scope: ResourceScope) -> DesignRecord:
    now = _now()
    return DesignRecord(
        design_id=design_id,
        scope=scope,
        design_key="fifo",
        source="user",
        status="active",
        display_name="FIFO",
        top_module="fifo",
        head_revision_id=None,
        head_seq=0,
        draft_version=0,
        draft_checksum=None,
        created_by=ACTOR,
        created_at=now,
        updated_at=now,
    )


def _body(design_id: str, text: str = ENTRY_TEXT) -> DesignDraftBody:
    return DesignDraftBody.model_validate(
        {
            "schema": 3,
            "design_id": design_id,
            "top_module": "fifo",
            "entry_file": "rtl/fifo.sv",
            "files": [
                {"path": "rtl/fifo.sv", "text": text},
                {"path": "rtl/fifo_defs.svh", "role": "header", "text": HEADER_TEXT},
            ],
            "include_dirs": ["."],
            "parameters": {"DATA_WIDTH": 8},
            "design_configuration": {"verification_package": "legacy"},
        }
    )


def _purge(
    opened: OpenTestStorage,
    design_id: str,
    run_ids: tuple[str, ...] = (),
    proposal_ids: tuple[str, ...] = (),
) -> None:
    with opened.platform.transaction() as conn:
        opened.platform.execute(
            conn, "DELETE FROM platform_design_files WHERE design_id = %s", (design_id,)
        )
        opened.platform.execute(
            conn, "DELETE FROM platform_design_revisions WHERE design_id = %s", (design_id,)
        )
        for proposal_id in proposal_ids:
            opened.platform.execute(
                conn,
                "DELETE FROM platform_canvas_proposals WHERE proposal_id = %s",
                (proposal_id,),
            )
        for run_id in run_ids:
            opened.platform.execute(
                conn, "DELETE FROM platform_run_design_bindings WHERE run_id = %s", (run_id,)
            )
        opened.platform.execute(
            conn, "DELETE FROM platform_designs WHERE design_id = %s", (design_id,)
        )


def _commit(
    store: DesignStore,
    service: DesignService,
    scope: ResourceScope,
    design_id: str,
    *,
    text: str = ENTRY_TEXT,
) -> DesignRevisionRecord:
    design = store.get(scope=scope, design_id=design_id)
    assert design is not None
    result = service.commit(
        scope=scope,
        design=design,
        body=_body(design_id, text),
        expected_draft_version=design.draft_version,
        actor=ACTOR,
        now=_now(),
        message="commit",
    )
    return result.revision


def test_commit_writes_index_rows_from_manifest(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    store = DesignStore(opened.platform)
    service = DesignService(store, opened.store)
    index = DesignFileIndexStore(opened.platform)
    scope, design_id = _scope(), uuid.uuid4().hex
    try:
        store.create(_record(design_id, scope), draft=_body(design_id))
        revision = _commit(store, service, scope, design_id)
        snapshot = service.read_revision(scope=scope, revision_id=revision.design_revision_id)
        stored = index.rows_for_revision(
            scope=scope, design_revision_id=revision.design_revision_id
        )
        manifest_files = {str(entry["path"]): entry for entry in snapshot.manifest["files"]}
        assert set(stored) == set(manifest_files) == {"rtl/fifo.sv", "rtl/fifo_defs.svh"}
        for path, entry in manifest_files.items():
            assert stored[path].file_digest == str(entry["file_digest"])
            assert stored[path].size_bytes == int(entry["size_bytes"])
            assert stored[path].role == str(entry.get("role", "source"))
            assert stored[path].seq == revision.seq
        hits = index.query(scope=scope, design_id=design_id, path="rtl/fifo.sv")
        assert len(hits) == 1 and hits[0].file_digest == text_digest(ENTRY_TEXT)
    finally:
        _purge(opened, design_id)


def test_rebuild_repairs_deleted_and_tampered_rows(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    store = DesignStore(opened.platform)
    service = DesignService(store, opened.store)
    index = DesignFileIndexStore(opened.platform)
    rebuild = DesignIndexService(designs=service, store=store, index=index)
    scope, design_id = _scope(), uuid.uuid4().hex
    try:
        store.create(_record(design_id, scope), draft=_body(design_id))
        first = _commit(store, service, scope, design_id)
        second = _commit(store, service, scope, design_id, text=ENTRY_V2)
        assert second.seq == 2

        # 1) 删掉第一版索引：dry_run 报告缺失但不写库。
        with opened.platform.transaction() as conn:
            opened.platform.execute(
                conn,
                "DELETE FROM platform_design_files WHERE design_revision_id = %s",
                (first.design_revision_id,),
            )
        dry = rebuild.rebuild(scope=scope, design_id=design_id, dry_run=True)
        assert dry.revisions == 2 and dry.rebuilt_revisions == 0
        assert dry.consistent is False
        assert [item.design_revision_id for item in dry.items] == [first.design_revision_id]
        assert dry.items[0].missing == ("rtl/fifo.sv", "rtl/fifo_defs.svh")
        assert index.rows_for_revision(scope=scope, design_revision_id=first.design_revision_id) == {}

        repaired = rebuild.rebuild(scope=scope, design_id=design_id)
        assert repaired.rebuilt_revisions == 1 and repaired.consistent is False
        after = rebuild.rebuild(scope=scope, design_id=design_id, dry_run=True)
        assert after.consistent is True and after.items == ()

        # 2) 篡改第二版一行的摘要：dry_run 报 mismatched，rebuild 修复。
        with opened.platform.transaction() as conn:
            opened.platform.execute(
                conn,
                "UPDATE platform_design_files SET file_digest = %s"
                " WHERE design_revision_id = %s AND path = %s",
                (text_digest("tampered"), second.design_revision_id, "rtl/fifo.sv"),
            )
        tampered = rebuild.rebuild(scope=scope, design_id=design_id, dry_run=True)
        assert tampered.consistent is False
        assert tampered.items[0].mismatched == ("rtl/fifo.sv",)
        rebuild.rebuild(scope=scope, design_id=design_id)
        snapshot = service.read_revision(scope=scope, revision_id=second.design_revision_id)
        fixed = index.rows_for_revision(scope=scope, design_revision_id=second.design_revision_id)
        entry = next(item for item in snapshot.manifest["files"] if item["path"] == "rtl/fifo.sv")
        assert fixed["rtl/fifo.sv"].file_digest == str(entry["file_digest"])
        # revision 行与 manifest 从未被重建改动。
        reloaded = store.get_revision(scope=scope, revision_id=second.design_revision_id)
        assert reloaded is not None
        assert (reloaded.seq, reloaded.snapshot_hash) == (2, second.snapshot_hash)
        assert store.count_revisions(scope=scope, design_id=design_id) == 2
    finally:
        _purge(opened, design_id)


def test_duplicate_index_path_rolls_back_whole_commit(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    store = DesignStore(opened.platform)
    service = DesignService(store, opened.store)
    index = DesignFileIndexStore(opened.platform)
    scope, design_id = _scope(), uuid.uuid4().hex
    try:
        store.create(_record(design_id, scope), draft=_body(design_id))
        first = _commit(store, service, scope, design_id)
        snapshot = service.read_revision(scope=scope, revision_id=first.design_revision_id)
        rows = index_rows(snapshot.revision, snapshot.manifest)
        design = store.get(scope=scope, design_id=design_id)
        assert design is not None

        candidate = DesignRevisionRecord(
            design_revision_id=uuid.uuid4().hex,
            scope=scope,
            design_id=design_id,
            seq=2,
            parent_revision_id=first.design_revision_id,
            snapshot_hash=text_digest("v2"),
            files_digest=snapshot.revision.files_digest,
            design_config_hash=snapshot.revision.design_config_hash,
            manifest_ref=snapshot.revision.manifest_ref,
            entry_file=snapshot.revision.entry_file,
            top_module=snapshot.revision.top_module,
            verification_package="legacy",
            file_count=2,
            total_bytes=snapshot.revision.total_bytes,
            created_by=ACTOR,
            created_at=_now(),
            message="dup",
        )
        with pytest.raises(StorageBackendError):
            store.commit_revision(
                scope=scope,
                design_id=design_id,
                revision=candidate,
                files=(rows[0], rows[0]),
                expected_draft_version=design.draft_version,
            )
        # 整事务回滚：没有新 revision、没有索引行、head 未推进。
        assert store.count_revisions(scope=scope, design_id=design_id) == 1
        reloaded = store.get(scope=scope, design_id=design_id)
        assert reloaded is not None
        assert (reloaded.head_seq, reloaded.head_revision_id) == (1, first.design_revision_id)
        assert index.rows_for_revision(
            scope=scope, design_revision_id=candidate.design_revision_id
        ) == {}
    finally:
        _purge(opened, design_id)


def test_proposal_links_follow_binding_and_entry_digest(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    store = DesignStore(opened.platform)
    service = DesignService(store, opened.store)
    index = DesignFileIndexStore(opened.platform)
    bindings = BindingStore(opened.platform)
    canvases = CanvasStore(opened.platform)
    links = ProposalLinkService(
        designs=store, index=index, bindings=bindings, canvases=canvases
    )
    scope, design_id = _scope(), uuid.uuid4().hex
    run_id = f"run-{uuid.uuid4().hex[:12]}"
    proposal_ids: list[str] = []
    try:
        store.create(_record(design_id, scope), draft=_body(design_id))
        first = _commit(store, service, scope, design_id)
        snapshot = service.read_revision(scope=scope, revision_id=first.design_revision_id)
        bindings.insert(
            build_binding(
                run_id=run_id,
                snapshot=snapshot,
                overrides=None,
                created_by="service:cda-v2",
                created_at=_now(),
            )
        )
        patch_ref = opened.store.put_bytes(
            run_id=run_id,
            name="patch",
            data=b"{}",
            kind=ArtifactKind.REPORT,
            filename="patch.json",
        )
        now = _now()
        for checksum in (text_digest(ENTRY_TEXT), text_digest("changed")):
            proposal_id = uuid.uuid4().hex
            proposal_ids.append(proposal_id)
            canvases.create(
                CanvasProposalRecord(
                    proposal_id=proposal_id,
                    scope=scope,
                    base_run_id=run_id,
                    attempt=1,
                    design_id="fifo",
                    node_id="n1",
                    stage="rtl_design",
                    node_attempt=1,
                    graph_revision="g1",
                    bundle_digest=None,
                    rtl_checksum=checksum,
                    instruction_checksum=text_digest("do"),
                    patch_checksum=patch_ref.checksum,
                    patch_ref=patch_ref,
                    status="proposed",
                    reason="",
                    created_by=ACTOR,
                    created_at=now,
                )
            )
        listed = links.for_design(scope=scope, design_id=design_id)
        assert len(listed) == 2
        statuses = sorted(item.provenance_status for item in listed)
        assert statuses == ["invalid", "valid"]
        valid = next(item for item in listed if item.provenance_status == "valid")
        assert valid.provenance_reason == "rtl_matches_revision"
        assert valid.indexed_entry_digest == text_digest(ENTRY_TEXT)
        assert valid.revision_seq == 1
        # revision 过滤：只有本 revision 的提案；不存在的 revision 得到空列表。
        assert len(links.for_design(scope=scope, design_id=design_id, revision_id=first.design_revision_id)) == 2
        assert links.for_design(scope=scope, design_id=design_id, revision_id="f" * 32) == ()
    finally:
        _purge(opened, design_id, (run_id,), tuple(proposal_ids))
