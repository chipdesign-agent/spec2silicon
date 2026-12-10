"""派生文件索引与提案关联（阶段十三 P2-A）的单元测试。

分两层：

* 纯函数：``index_rows`` 把 manifest 投影成索引行并拒绝一切身份/计数漂移；
  ``compare_index`` 能区分"缺行 / 多行 / 字段不符"；
* 路由：索引查询至少一个过滤条件、重建的 dry_run 不写库、真实重建修复缺口、
  越权与未知设计在进入存储前被拒；提案关联的 valid/invalid/dangling 与
  revision 过滤。

存储层（同事务写入、真实索引行）由 ``tests/integration/test_design_file_index_mysql.py``
覆盖，这里用内存替身，不重复伪造 SQL 语义。
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import PurePosixPath
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import EnterpriseContext, Identity, get_context, get_identity
from app.api.v3.design_index import register_design_index_routes
from app.design.file_index import IndexedFile, compare_index, index_rows
from app.design.models import DesignDraftBody, DesignRecord, DesignRevisionRecord
from app.design.service import RevisionSnapshot, build_manifest
from app.errors import ChipDesignError, ResourceNotFoundError
from app.models.artifacts import ArtifactRef, normalize_checksum
from app.models.design_snapshot import text_digest
from app.models.enums import ArtifactKind
from app.security.authorization import AuditEvent, AuthorizationService, WorkspaceVisibility
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ResourceScope, Role

ACTOR = "user:alice"
DESIGN_ID = "3f6c9e0b8a1d4a2c9f7e5b3a1c0d2e4f"
REVISION_1 = "a" * 32
REVISION_2 = "b" * 32
ENTRY = "module fifo(input clk); endmodule\n"
HEADER = "`define WIDTH 8\n"
NOW = datetime(2026, 11, 25, 10, 12, 33, 412000, tzinfo=UTC)

SCOPE = ResourceScope.workspace_scope("acme", "chip", "main", ACTOR)
BASE = "/api/v3/workspaces/acme/chip/main/designs"


# --------------------------------------------------------------------------- 夹具


def _ref(path: str, text: str) -> ArtifactRef:
    digest = text_digest(text)
    return ArtifactRef(
        run_id=f"design-{DESIGN_ID}",
        name=f"file_{digest.split(':', 1)[1][:24]}",
        version=1,
        filename=PurePosixPath(path).name,
        checksum=digest,
        size_bytes=len(text.encode("utf-8")),
        media_type="text/x-systemverilog",
        kind=ArtifactKind.RTL,
    )


def _body() -> DesignDraftBody:
    return DesignDraftBody.model_validate(
        {
            "schema": 3,
            "design_id": DESIGN_ID,
            "top_module": "fifo",
            "entry_file": "rtl/fifo.sv",
            "files": [
                {"path": "rtl/fifo.sv", "text": ENTRY},
                {"path": "rtl/fifo_defs.svh", "role": "header", "text": HEADER},
            ],
            "include_dirs": ["."],
            "parameters": {"DATA_WIDTH": 8},
            "design_configuration": {"verification_package": "legacy"},
        }
    )


def _snapshot(seq: int, revision_id: str) -> RevisionSnapshot:
    body = _body()
    identity = body.to_identity(design_key="fifo")
    files_by_path = {item.path: _ref(item.path, item.text) for item in body.files}
    manifest = build_manifest(
        identity,
        seq=seq,
        parent_revision_id=None,
        files_by_path=files_by_path,
        created_by=ACTOR,
        created_at=NOW,
    )
    revision = DesignRevisionRecord(
        design_revision_id=revision_id,
        scope=SCOPE,
        design_id=DESIGN_ID,
        seq=seq,
        snapshot_hash=identity.snapshot_hash,
        files_digest=identity.files_digest,
        design_config_hash=identity.design_config_hash,
        manifest_ref=_ref("snapshot.json", "{}"),
        entry_file=body.entry_file,
        top_module=body.top_module,
        verification_package="legacy",
        file_count=len(body.files),
        total_bytes=sum(len(item.text.encode("utf-8")) for item in body.files),
        created_by=ACTOR,
        created_at=NOW,
    )
    return RevisionSnapshot(
        revision=revision,
        manifest=manifest,
        body=body,
        texts={item.path: item.text for item in body.files},
    )


def _design() -> DesignRecord:
    return DesignRecord(
        design_id=DESIGN_ID,
        scope=SCOPE,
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
        created_at=NOW,
        updated_at=NOW,
    )


def _indexed(revision: DesignRevisionRecord, rows: tuple[Any, ...]) -> dict[str, IndexedFile]:
    return {
        row.path: IndexedFile(
            design_revision_id=revision.design_revision_id,
            design_id=revision.design_id,
            seq=revision.seq,
            path=row.path,
            role=row.role,
            file_digest=row.file_digest,
            size_bytes=row.size_bytes,
        )
        for row in rows
    }


# --------------------------------------------------------------------------- 纯函数


def test_index_rows_projects_manifest_in_path_order() -> None:
    snapshot = _snapshot(1, REVISION_1)
    rows = index_rows(snapshot.revision, snapshot.manifest)
    assert [row.path for row in rows] == ["rtl/fifo.sv", "rtl/fifo_defs.svh"]
    assert rows[0].file_digest == text_digest(ENTRY)
    assert rows[0].artifact.size_bytes == len(ENTRY.encode("utf-8"))
    assert rows[1].role == "header"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda manifest, revision: manifest.update({"seq": 2}),
        lambda manifest, revision: manifest.pop("files"),
        lambda manifest, revision: manifest.update({"files": manifest["files"][:1]}),
        lambda manifest, revision: manifest["files"][1].update(
            {"path": manifest["files"][0]["path"]}
        ),
        lambda manifest, revision: manifest["files"][0].update(
            {"file_digest": text_digest("module evil; endmodule\n")}
        ),
    ],
)
def test_index_rows_rejects_manifest_drift(mutate: Any) -> None:
    snapshot = _snapshot(1, REVISION_1)
    manifest = copy.deepcopy(snapshot.manifest)
    mutate(manifest, snapshot.revision)
    with pytest.raises(ChipDesignError):
        index_rows(snapshot.revision, manifest)


def test_index_rows_rejects_count_and_byte_drift() -> None:
    snapshot = _snapshot(1, REVISION_1)
    for revision in (
        replace(snapshot.revision, file_count=3),
        replace(snapshot.revision, total_bytes=1),
    ):
        with pytest.raises(ChipDesignError):
            index_rows(revision, snapshot.manifest)


def test_compare_index_separates_missing_extra_and_mismatched() -> None:
    snapshot = _snapshot(1, REVISION_1)
    rows = index_rows(snapshot.revision, snapshot.manifest)
    stored = _indexed(snapshot.revision, rows)
    stored[rows[0].path] = replace(stored[rows[0].path], file_digest=text_digest("changed"))
    stored["rtl/ghost.sv"] = replace(stored[rows[1].path], path="rtl/ghost.sv")
    result = compare_index(
        rows,
        stored,
        design_revision_id=snapshot.revision.design_revision_id,
        seq=snapshot.revision.seq,
    )
    assert result.missing == ()
    assert result.mismatched == (rows[0].path,)
    assert result.extra == ("rtl/ghost.sv",)
    # 交集两行里 header 仍一致，只有 fifo.sv 字段不符。
    assert result.matched == 1 and result.consistent is False
    empty = compare_index(rows, {}, design_revision_id=REVISION_1, seq=1)
    assert empty.missing == ("rtl/fifo.sv", "rtl/fifo_defs.svh")
    assert empty.consistent is False


# --------------------------------------------------------------------------- 替身


class FakeIndexStore:
    def __init__(self) -> None:
        self.by_revision: dict[str, dict[str, IndexedFile]] = {}
        self.replaced: list[str] = []

    def seed(self, revision: DesignRevisionRecord, rows: tuple[Any, ...]) -> None:
        self.by_revision[revision.design_revision_id] = _indexed(revision, rows)

    def rows_for_revision(
        self, *, scope: ResourceScope, design_revision_id: str
    ) -> dict[str, IndexedFile]:
        return dict(self.by_revision.get(design_revision_id, {}))

    def replace_revision(
        self,
        *,
        scope: ResourceScope,
        revision: DesignRevisionRecord,
        rows: tuple[Any, ...],
    ) -> None:
        self.replaced.append(revision.design_revision_id)
        self.by_revision[revision.design_revision_id] = _indexed(revision, rows)

    def query(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        path: str | None = None,
        digest: str | None = None,
        limit: int = 100,
    ) -> tuple[IndexedFile, ...]:
        items = [item for rows in self.by_revision.values() for item in rows.values()]
        if path is not None:
            items = [item for item in items if item.path == path]
        if digest is not None:
            canonical = normalize_checksum(digest)
            items = [item for item in items if item.file_digest == canonical]
        items.sort(key=lambda item: (-item.seq, item.path))
        return tuple(items[:limit])

    def count(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        path: str | None = None,
        digest: str | None = None,
    ) -> int:
        return len(
            self.query(scope=scope, design_id=design_id, path=path, digest=digest, limit=200)
        )


class FakeDesignStore:
    def __init__(self, snapshots: dict[str, RevisionSnapshot]) -> None:
        self.design = _design()
        self.snapshots = snapshots

    def get(self, *, scope: ResourceScope, design_id: str) -> DesignRecord | None:
        if design_id == self.design.design_id and scope.scope_key == self.design.scope.scope_key:
            return self.design
        return None

    def get_revision(
        self, *, scope: ResourceScope, revision_id: str
    ) -> DesignRevisionRecord | None:
        snapshot = self.snapshots.get(revision_id)
        return None if snapshot is None else snapshot.revision

    def list_revisions(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        limit: int = 50,
        before_seq: int | None = None,
    ) -> tuple[DesignRevisionRecord, ...]:
        records = [
            snapshot.revision
            for snapshot in self.snapshots.values()
            if snapshot.revision.design_id == design_id
        ]
        records.sort(key=lambda record: record.seq, reverse=True)
        if before_seq is not None:
            records = [record for record in records if record.seq < before_seq]
        return tuple(records[:limit])


class FakeDesignService:
    def __init__(self, snapshots: dict[str, RevisionSnapshot]) -> None:
        self.snapshots = snapshots

    def read_revision(self, *, scope: ResourceScope, revision_id: str) -> RevisionSnapshot:
        snapshot = self.snapshots.get(revision_id)
        if snapshot is None:
            raise ResourceNotFoundError("revision 不存在", revision_id=revision_id)
        return snapshot


class FakeBindings:
    def __init__(self, bindings: list[Any]) -> None:
        self._items = bindings

    def list_by_design(
        self, *, scope: ResourceScope, design_id: str, limit: int = 50
    ) -> tuple[Any, ...]:
        return tuple(self._items[:limit])


class FakeCanvases:
    def __init__(self, by_run: dict[str, list[Any]]) -> None:
        self._by_run = by_run

    def list_for_run(
        self, *, scope: ResourceScope, base_run_id: str, limit: int = 100
    ) -> tuple[Any, ...]:
        return tuple(self._by_run.get(base_run_id, [])[:limit])


class _Directory:
    def __init__(self, bindings: dict[str, tuple[RoleBinding, ...]]) -> None:
        self._bindings = bindings
        self.events: list[AuditEvent] = []

    def bindings_for(self, subject: str) -> tuple[RoleBinding, ...]:
        return tuple(self._bindings.get(subject, ()))

    def workspace_visibility(self, scope: ResourceScope) -> WorkspaceVisibility | None:
        return WorkspaceVisibility.PRIVATE

    def scope_exists(self, scope: ResourceScope) -> bool:
        return True

    def record_audit(self, event: AuditEvent) -> None:
        self.events.append(event)


class _Spaces:
    def resolve_workspace(self, tenant: str, project: str, workspace: str) -> ResourceScope:
        assert (tenant, project, workspace) == ("acme", "chip", "main")
        return SCOPE


@contextmanager
def _client(
    *,
    role: Role = Role.DEVELOPER,
    snapshots: dict[str, RevisionSnapshot] | None = None,
    index: FakeIndexStore | None = None,
    bindings: list[Any] | None = None,
    canvases: dict[str, list[Any]] | None = None,
) -> Iterator[tuple[TestClient, FakeIndexStore]]:
    snapshots = snapshots if snapshots is not None else {REVISION_1: _snapshot(1, REVISION_1)}
    index = index if index is not None else FakeIndexStore()
    store = FakeDesignStore(snapshots)
    service = FakeDesignService(snapshots)
    binding = RoleBinding(scope=SCOPE, role=role)
    directory = _Directory({ACTOR: (binding,)})
    principal = Principal(
        subject=ACTOR, kind=PrincipalKind.USER, issuer="https://idp", bindings=(binding,)
    )
    context = EnterpriseContext(
        settings=EnterpriseSettings(),
        database=cast(Any, None),
        directory=cast(Any, directory),
        spaces=cast(Any, _Spaces()),
        sessions=cast(Any, None),
        authz=AuthorizationService(directory),
        tokens=cast(Any, None),
        artifacts=cast(Any, None),
        legacy=cast(Any, None),
        oidc=None,
        local_tokens=cast(Any, None),
    )
    app = FastAPI()
    register_design_index_routes(
        app,
        store=cast(Any, store),
        service=cast(Any, service),
        index=cast(Any, index),
        bindings=cast(Any, FakeBindings(bindings or [])),
        canvases=cast(Any, FakeCanvases(canvases or {})),
    )

    @app.exception_handler(ChipDesignError)
    async def _on_error(_: Any, exc: ChipDesignError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    app.dependency_overrides[get_context] = lambda: context
    app.dependency_overrides[get_identity] = lambda: Identity(principal=principal, via="session")
    with TestClient(app) as client:
        yield client, index


# --------------------------------------------------------------------------- 文件索引端点


def test_files_requires_a_filter() -> None:
    with _client() as (client, _):
        response = client.get(f"{BASE}/{DESIGN_ID}/files")
        assert response.status_code == 422, response.text


def test_files_returns_matching_rows_with_total() -> None:
    snapshot = _snapshot(1, REVISION_1)
    index = FakeIndexStore()
    index.seed(snapshot.revision, index_rows(snapshot.revision, snapshot.manifest))
    with _client(snapshots={REVISION_1: snapshot}, index=index) as (client, _):
        response = client.get(f"{BASE}/{DESIGN_ID}/files", params={"path": "rtl/fifo.sv"})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] == 1
        assert body["items"][0]["file_digest"] == text_digest(ENTRY)
        assert body["items"][0]["revision_seq"] == 1
        by_digest = client.get(f"{BASE}/{DESIGN_ID}/files", params={"digest": text_digest(HEADER)})
        assert by_digest.status_code == 200, by_digest.text
        assert by_digest.json()["items"][0]["path"] == "rtl/fifo_defs.svh"


def test_rebuild_dry_run_reports_gap_without_writing() -> None:
    snapshot = _snapshot(1, REVISION_1)
    with _client(snapshots={REVISION_1: snapshot}) as (client, index):
        response = client.post(f"{BASE}/{DESIGN_ID}/files/rebuild", json={"dry_run": True})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["dry_run"] is True
        assert body["revisions"] == 1 and body["rebuilt_revisions"] == 0
        assert body["consistent"] is False
        assert body["items"][0]["missing"] == ["rtl/fifo.sv", "rtl/fifo_defs.svh"]
        assert index.replaced == []


def test_rebuild_repairs_index_and_becomes_consistent() -> None:
    snapshot = _snapshot(1, REVISION_1)
    with _client(snapshots={REVISION_1: snapshot}) as (client, index):
        response = client.post(f"{BASE}/{DESIGN_ID}/files/rebuild")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["rebuilt_revisions"] == 1 and body["consistent"] is False
        assert index.replaced == [REVISION_1]
        assert len(index.rows_for_revision(scope=SCOPE, design_revision_id=REVISION_1)) == 2
        again = client.post(f"{BASE}/{DESIGN_ID}/files/rebuild", json={"dry_run": True})
        assert again.status_code == 200, again.text
        assert again.json()["consistent"] is True
        assert again.json()["items"] == []


def test_rebuild_requires_developer_role() -> None:
    with _client(role=Role.VIEWER) as (client, index):
        response = client.post(f"{BASE}/{DESIGN_ID}/files/rebuild", json={"dry_run": True})
        assert response.status_code == 403, response.text
        assert index.replaced == []


def test_unknown_design_is_404() -> None:
    with _client() as (client, _):
        other = "0" * 32
        response = client.get(f"{BASE}/{other}/files", params={"path": "rtl/fifo.sv"})
        assert response.status_code == 404, response.text


# --------------------------------------------------------------------------- 提案关联端点


def _proposal(proposal_id: str, run_id: str, *, rtl_checksum: str | None) -> Any:
    return SimpleNamespace(
        proposal_id=proposal_id,
        base_run_id=run_id,
        attempt=1,
        node_id="n1",
        stage="rtl_design",
        node_attempt=1,
        status="proposed",
        rtl_checksum=rtl_checksum,
        created_at=NOW,
        confirmed_at=None,
    )


def test_proposals_classify_valid_invalid_and_dangling() -> None:
    snapshot = _snapshot(1, REVISION_1)
    index = FakeIndexStore()
    index.seed(snapshot.revision, index_rows(snapshot.revision, snapshot.manifest))
    run_ok = SimpleNamespace(run_id="run-1", design_revision_id=REVISION_1)
    run_gone = SimpleNamespace(run_id="run-2", design_revision_id=REVISION_2)
    proposals = {
        "run-1": [
            _proposal("p-valid", "run-1", rtl_checksum=text_digest(ENTRY)),
            _proposal("p-invalid", "run-1", rtl_checksum=text_digest("changed")),
            _proposal("p-missing", "run-1", rtl_checksum=None),
        ],
        "run-2": [_proposal("p-dangling", "run-2", rtl_checksum=text_digest(ENTRY))],
    }
    with _client(
        snapshots={REVISION_1: snapshot},
        index=index,
        bindings=[run_ok, run_gone],
        canvases=proposals,
    ) as (client, _):
        response = client.get(f"{BASE}/{DESIGN_ID}/proposals")
        assert response.status_code == 200, response.text
        body = response.json()
        by_id = {item["proposal_id"]: item for item in body["items"]}
        assert by_id["p-valid"]["provenance_status"] == "valid"
        assert by_id["p-valid"]["provenance_reason"] == "rtl_matches_revision"
        assert by_id["p-invalid"]["provenance_status"] == "invalid"
        assert by_id["p-invalid"]["provenance_reason"] == "proposal_rtl_mismatch"
        assert by_id["p-missing"]["provenance_reason"] == "proposal_rtl_missing"
        assert by_id["p-dangling"]["provenance_status"] == "dangling"
        assert by_id["p-dangling"]["revision_seq"] is None
        filtered = client.get(
            f"{BASE}/{DESIGN_ID}/proposals", params={"revision_id": REVISION_1}
        )
        assert filtered.status_code == 200, filtered.text
        assert {item["proposal_id"] for item in filtered.json()["items"]} == {
            "p-valid",
            "p-invalid",
            "p-missing",
        }


def test_proposals_reject_foreign_revision_filter() -> None:
    with _client() as (client, _):
        foreign = "c" * 32
        response = client.get(f"{BASE}/{DESIGN_ID}/proposals", params={"revision_id": foreign})
        assert response.status_code == 404, response.text
