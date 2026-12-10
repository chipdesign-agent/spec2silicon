"""真实 MySQL + MinIO 的设计管理契约（阶段十三 P0-B）。

覆盖总纲 §6 的不变量 3（revision 只 INSERT、同 seq/同内容幂等）、4（一个 revision
可被 N 个 run 引用，表上没有以 revision 为单列的唯一键）、8（字节与摘要不符即
``ArtifactIntegrityError``，不回退本地缓存、不降级）。每个用例使用唯一 design_id，
``finally`` 只删除自己写入的行。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from app.design.models import DesignDraftBody, DesignRecord
from app.design.service import DesignService
from app.design.store import DesignStore
from app.errors import ArtifactIntegrityError, ConflictError
from app.models.artifacts import ArtifactRef
from app.security.scope import ResourceScope
from tests.support.mysql_env import OpenTestStorage, open_test_storage

pytestmark = pytest.mark.storage_docker

ENTRY_TEXT = "module fifo(input clk); endmodule\n"
UPDATE_TEXT = "module fifo(input clk, input rst); endmodule\n"
STALE_TEXT = "module fifo(input clk, input rst, input en); endmodule\n"


def _scope() -> ResourceScope:
    return ResourceScope.workspace_scope("it-dm", "proj", f"w-{uuid.uuid4().hex[:8]}", "user:it-dm")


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
        created_by="user:it-dm",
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
            "files": [{"path": "rtl/fifo.sv", "text": text}],
            "include_dirs": ["."],
            "parameters": {"DATA_WIDTH": 8, "DEPTH": 16},
            "design_configuration": {"verification_package": "legacy"},
        }
    )


def _purge(opened: OpenTestStorage, design_id: str) -> None:
    with opened.platform.transaction() as conn:
        opened.platform.execute(
            conn, "DELETE FROM platform_design_revisions WHERE design_id = %s", (design_id,)
        )
        opened.platform.execute(conn, "DELETE FROM platform_designs WHERE design_id = %s", (design_id,))


def test_commit_is_idempotent_and_head_is_single_row(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    store = DesignStore(opened.platform)
    service = DesignService(store, opened.store)
    scope, design_id = _scope(), uuid.uuid4().hex
    try:
        design = store.create(_record(design_id, scope), draft=_body(design_id))
        first = service.commit(
            scope=scope, design=design, body=_body(design_id), expected_draft_version=0,
            actor="user:it-dm", now=_now(), message="init",
        )
        assert first.created is True and first.revision.seq == 1
        head = store.head(scope=scope, design_id=design_id)
        assert head is not None and head.snapshot_hash == first.revision.snapshot_hash

        reloaded = store.get(scope=scope, design_id=design_id)
        assert reloaded is not None
        second = service.commit(
            scope=scope, design=reloaded, body=_body(design_id), expected_draft_version=0,
            actor="user:it-dm", now=_now(), message="again",
        )
        assert second.created is False
        assert second.revision.design_revision_id == first.revision.design_revision_id
        assert store.count_revisions(scope=scope, design_id=design_id) == 1
        with opened.platform.connection() as conn:
            rows = opened.platform.fetch_all(
                conn,
                "SELECT seq, snapshot_hash, parent_revision_id FROM platform_design_revisions "
                " WHERE design_id = %s",
                (design_id,),
            )
        assert len(rows) == 1 and rows[0]["seq"] == 1 and rows[0]["parent_revision_id"] is None
    finally:
        _purge(opened, design_id)


def test_draft_cas_and_sequential_revisions(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    store = DesignStore(opened.platform)
    service = DesignService(store, opened.store)
    scope, design_id = _scope(), uuid.uuid4().hex
    try:
        design = store.create(_record(design_id, scope), draft=_body(design_id))
        initial = store.draft(scope=scope, design_id=design_id)
        assert initial is not None and initial.version == 0

        state = store.put_draft(
            scope=scope, design_id=design_id, body=_body(design_id), expected_version=0,
            actor="user:it-dm", now=_now(),
        )
        assert state.version == 1 and state.checksum == _body(design_id).checksum()
        with pytest.raises(ConflictError):
            store.put_draft(
                scope=scope, design_id=design_id, body=_body(design_id), expected_version=0,
                actor="user:it-dm", now=_now(),
            )

        first = service.commit(
            scope=scope, design=design, body=_body(design_id), expected_draft_version=1,
            actor="user:it-dm", now=_now(),
        )
        assert first.revision.seq == 1

        # 提交成功后 head 推进会把 draft_version 再 +1，下一次保存必须带新版本。
        store.put_draft(
            scope=scope, design_id=design_id, body=_body(design_id, UPDATE_TEXT),
            expected_version=2, actor="user:it-dm", now=_now(),
        )
        reloaded = store.get(scope=scope, design_id=design_id)
        assert reloaded is not None
        second = service.commit(
            scope=scope, design=reloaded, body=_body(design_id, UPDATE_TEXT),
            expected_draft_version=3, actor="user:it-dm", now=_now(),
        )
        assert second.revision.seq == 2
        assert second.revision.parent_revision_id == first.revision.design_revision_id
        assert [item.seq for item in store.list_revisions(scope=scope, design_id=design_id)] == [2, 1]

        # 草稿版本被并发推进后，旧版本的提交必须 409，而不是覆盖 head。
        with pytest.raises(ConflictError):
            service.commit(
                scope=scope, design=reloaded, body=_body(design_id, STALE_TEXT),
                expected_draft_version=1, actor="user:it-dm", now=_now(),
            )
        head = store.head(scope=scope, design_id=design_id)
        assert head is not None and head.seq == 2
        assert store.count_revisions(scope=scope, design_id=design_id) == 2
    finally:
        _purge(opened, design_id)


def test_revision_has_no_single_column_unique_key_and_can_back_many_runs(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    store = DesignStore(opened.platform)
    service = DesignService(store, opened.store)
    scope, design_id = _scope(), uuid.uuid4().hex
    try:
        design = store.create(_record(design_id, scope), draft=_body(design_id))
        revision = service.commit(
            scope=scope, design=design, body=_body(design_id), expected_draft_version=0,
            actor="user:it-dm", now=_now(),
        ).revision
        # 同一 revision 被反复读取（等价于 N 个 run 引用同一输入），不产生新行。
        for _ in range(2):
            snapshot = service.read_revision(scope=scope, revision_id=revision.design_revision_id)
            assert snapshot.revision.snapshot_hash == revision.snapshot_hash
        assert store.count_revisions(scope=scope, design_id=design_id) == 1

        with opened.platform.connection() as conn:
            rows = opened.platform.fetch_all(
                conn,
                "SELECT INDEX_NAME, COLUMN_NAME, NON_UNIQUE FROM information_schema.statistics "
                " WHERE table_schema = DATABASE() AND table_name = 'platform_design_revisions'",
            )
        unique = {(str(row["INDEX_NAME"]), str(row["COLUMN_NAME"])) for row in rows if int(row["NON_UNIQUE"]) == 0}
        assert unique == {
            ("PRIMARY", "design_revision_id"),
            ("platform_revisions_seq", "design_id"),
            ("platform_revisions_seq", "seq"),
            ("platform_revisions_snapshot", "design_id"),
            ("platform_revisions_snapshot", "snapshot_hash"),
        }
    finally:
        _purge(opened, design_id)


def test_tampered_bytes_fail_closed_without_local_fallback(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    store = DesignStore(opened.platform)
    service = DesignService(store, opened.store)
    scope, design_id = _scope(), uuid.uuid4().hex
    try:
        design = store.create(_record(design_id, scope), draft=_body(design_id))
        revision = service.commit(
            scope=scope, design=design, body=_body(design_id), expected_draft_version=0,
            actor="user:it-dm", now=_now(),
        ).revision
        snapshot = service.read_revision(scope=scope, revision_id=revision.design_revision_id)
        artifact = ArtifactRef.model_validate(snapshot.manifest["files"][0]["artifact"])
        backend = opened.store.backend
        assert backend is not None
        # 本地缓存删掉、权威副本改坏：必须报完整性错误，不能拿本地"看起来对"的字节。
        opened.store.path_of(artifact).unlink()
        backend.put(artifact.relative_path, b"module fifo; tampered endmodule\n", media_type="text/x-systemverilog")
        for _ in range(2):
            with pytest.raises(ArtifactIntegrityError):
                service.read_revision(scope=scope, revision_id=revision.design_revision_id)
    finally:
        _purge(opened, design_id)


def test_restore_revives_old_revision_as_draft_without_new_row(tmp_path) -> None:
    opened = open_test_storage(tmp_path / "artifacts")
    store = DesignStore(opened.platform)
    service = DesignService(store, opened.store)
    scope, design_id = _scope(), uuid.uuid4().hex
    try:
        design = store.create(_record(design_id, scope), draft=_body(design_id))
        first = service.commit(
            scope=scope, design=design, body=_body(design_id), expected_draft_version=0,
            actor="user:it-dm", now=_now(),
        ).revision
        store.put_draft(
            scope=scope, design_id=design_id, body=_body(design_id, UPDATE_TEXT),
            expected_version=1, actor="user:it-dm", now=_now(),
        )
        head = store.get(scope=scope, design_id=design_id)
        assert head is not None
        second = service.commit(
            scope=scope, design=head, body=_body(design_id, UPDATE_TEXT),
            expected_draft_version=2, actor="user:it-dm", now=_now(),
        )
        assert second.revision.seq == 2

        current = store.get(scope=scope, design_id=design_id)
        assert current is not None and current.draft_version == 3
        state = service.restore(
            scope=scope, design=current, revision_id=first.design_revision_id,
            expected_version=3, actor="user:it-dm", now=_now(),
        )
        assert state.version == 4
        assert {item.path: item.text for item in state.body.files} == {"rtl/fifo.sv": ENTRY_TEXT}

        # 恢复后再次提交：同内容命中既有 revision（幂等），head 仍是 seq 2。
        current = store.get(scope=scope, design_id=design_id)
        assert current is not None
        third = service.commit(
            scope=scope, design=current, body=_body(design_id), expected_draft_version=4,
            actor="user:it-dm", now=_now(),
        )
        assert third.created is False and third.revision.seq == 1
        head = store.head(scope=scope, design_id=design_id)
        assert head is not None and head.seq == 2
        assert store.count_revisions(scope=scope, design_id=design_id) == 2
    finally:
        _purge(opened, design_id)
