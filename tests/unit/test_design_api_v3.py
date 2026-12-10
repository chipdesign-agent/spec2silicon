"""设计管理 v3 路由（阶段十三 P1-A）：草稿 CAS、提交幂等与恢复语义。

本文件用内存替身验证**路由层**的四件事：

* 草稿写入必须带 ``If-Match``，版本不符 409 且不落新版本；
* 提交只读草稿、同内容幂等（同 revision_id、``created=false``），陈旧版本 409
  且不新增 revision；
* 恢复只写草稿，历史 revision 行零变更；
* 越权与非法标识在进入存储层之前就被拒。

存储层语义（只 INSERT、唯一键、字节校验）由 ``tests/integration/test_design_*``
的真实 MySQL + MinIO 用例覆盖，这里不重复伪造。
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from typing import Any, cast
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.api.v3.compat_v2 import register_unified_v2_routes
from app.api.v3.config import EnterpriseSettings
from app.api.v3.deps import (
    EnterpriseContext,
    Identity,
    get_context,
    get_identity,
)
from app.api.v3.designs import register_design_routes
from app.api.v3.legacy_history import ArchivedV2Read
from app.design.ledger import RevisionLedgerStore
from app.design.models import (
    CommitResult,
    DesignDraftBody,
    DesignRecord,
    DesignRevisionRecord,
    DraftState,
)
from app.design.service import RevisionSnapshot, build_manifest
from app.errors import (
    ChipDesignError,
    ConflictError,
    ResourceNotFoundError,
)
from app.models.artifacts import ArtifactRef
from app.models.design_snapshot import ToolchainProfile, text_digest
from app.models.enums import ArtifactKind
from app.persistence.run_store import ArchivedV2RunStore
from app.security.authorization import (
    AuditEvent,
    AuthorizationService,
    WorkspaceVisibility,
)
from app.security.identity import Principal, PrincipalKind, RoleBinding
from app.security.scope import ResourceScope, Role
from app.workflow.unified.manifest import RunManifestStore
from app.workflow.unified.models import LaunchSpec, LogicalRun, RunState
from app.workflow.unified.profiles import DEFAULT_RESOURCES, MANAGED_WORKFLOWS, SIMULATION_PROFILE, ManagedRunSubmission
from app.workflow.unified.runs import LogicalRunStore, Submission

ACTOR = "user:alice"
ENTRY = "module fifo(input clk); endmodule\n"
UPDATED = "module fifo(input clk, input rst); endmodule\n"


# --------------------------------------------------------------------------- 世界


class World:
    """内存里的设计/draft/revision 三张表（只实现路由用到的语义）。"""

    def __init__(self) -> None:
        self.designs: dict[str, DesignRecord] = {}
        self.drafts: dict[str, DraftState] = {}
        self.revisions: list[tuple[DesignRevisionRecord, DesignDraftBody]] = []

    def count(self, design_id: str) -> int:
        return sum(1 for record, _ in self.revisions if record.design_id == design_id)

    def find(self, revision_id: str) -> tuple[DesignRevisionRecord, DesignDraftBody] | None:
        for record, body in self.revisions:
            if record.design_revision_id == revision_id:
                return record, body
        return None


class FakeStore:
    def __init__(self, world: World) -> None:
        self.world = world

    def create(self, record: DesignRecord, *, draft: DesignDraftBody | None = None) -> DesignRecord:
        for existing in self.world.designs.values():
            if existing.scope.scope_key == record.scope.scope_key and (
                existing.design_key == record.design_key
            ):
                raise ConflictError("design_key 已存在", design_key=record.design_key)
        self.world.designs[record.design_id] = record
        if draft is not None:
            self.world.drafts[record.design_id] = DraftState(
                body=draft, checksum=draft.checksum(), version=0
            )
        return record

    def get(self, *, scope: ResourceScope, design_id: str) -> DesignRecord | None:
        record = self.world.designs.get(design_id)
        return record if record is not None and record.scope.scope_key == scope.scope_key else None

    def list(
        self, *, scope: ResourceScope, limit: int = 50, include_archived: bool = False
    ) -> tuple[DesignRecord, ...]:
        items = [
            record
            for record in self.world.designs.values()
            if record.scope.scope_key == scope.scope_key
            and (include_archived or record.status == "active")
        ]
        items.sort(key=lambda item: item.updated_at, reverse=True)
        return tuple(items[:limit])

    def head(self, *, scope: ResourceScope, design_id: str) -> DesignRevisionRecord | None:
        design = self.world.designs[design_id]
        if design.head_revision_id is None:
            return None
        found = self.world.find(design.head_revision_id)
        return None if found is None else found[0]

    def draft(self, *, scope: ResourceScope, design_id: str) -> DraftState | None:
        design = self.get(scope=scope, design_id=design_id)
        if design is None:
            raise ResourceNotFoundError("设计不存在", design_id=design_id)
        state = self.world.drafts.get(design_id)
        if state is None:
            return None
        # 版本与摘要是设计行上的列：提交推进 head 时也会 +1，草稿正文不变。
        return replace(
            state,
            version=design.draft_version,
            checksum=design.draft_checksum or state.checksum,
            updated_by=design.draft_updated_by,
            updated_at=design.draft_updated_at,
        )

    def put_draft(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        body: DesignDraftBody,
        expected_version: int,
        actor: str,
        now: datetime,
    ) -> DraftState:
        design = self.get(scope=scope, design_id=design_id)
        if design is None:
            raise ResourceNotFoundError("设计不存在", design_id=design_id)
        current = design.draft_version
        if current != expected_version:
            raise ConflictError(
                "草稿已被他人修改，请重新加载后再保存", expected=expected_version, actual=current
            )
        state = DraftState(
            body=body, checksum=body.checksum(), version=current + 1, updated_by=actor, updated_at=now
        )
        self.world.drafts[design_id] = state
        self.world.designs[design_id] = replace(
            design,
            draft_version=state.version,
            draft_checksum=state.checksum,
            draft_updated_by=actor,
            draft_updated_at=now,
            updated_at=now,
        )
        return state

    def list_revisions(
        self,
        *,
        scope: ResourceScope,
        design_id: str,
        limit: int = 50,
        before_seq: int | None = None,
    ) -> tuple[DesignRevisionRecord, ...]:
        records = [
            record
            for record, _ in self.world.revisions
            if record.design_id == design_id and record.scope.scope_key == scope.scope_key
        ]
        if before_seq is not None:
            records = [record for record in records if record.seq < before_seq]
        records.sort(key=lambda item: item.seq, reverse=True)
        return tuple(records[:limit])

    def count_revisions(self, *, scope: ResourceScope, design_id: str) -> int:
        return self.world.count(design_id)


class FakeService:
    """提交/读取/恢复的替身；哈希与 manifest 用真实实现，保证视图字段不是编造的。"""

    def __init__(self, world: World, store: FakeStore) -> None:
        self.world = world
        self.store = store

    def commit(
        self,
        *,
        scope: ResourceScope,
        design: DesignRecord,
        body: DesignDraftBody,
        expected_draft_version: int,
        actor: str,
        now: datetime,
        message: str = "",
        revision_id: str | None = None,
    ) -> CommitResult:
        current = self.world.designs[design.design_id]
        if current.draft_version != expected_draft_version:
            raise ConflictError(
                "草稿已变化，请重新加载后再提交",
                expected=expected_draft_version,
                actual=current.draft_version,
            )
        identity = body.to_identity(design_key=current.design_key)
        for record, _ in self.world.revisions:
            if record.design_id == design.design_id and record.snapshot_hash == identity.snapshot_hash:
                return CommitResult(revision=record, created=False)
        seq = current.head_seq + 1
        revision_id = revision_id or f"{seq:032x}"
        manifest_ref = ArtifactRef(
            run_id=f"design-{design.design_id}",
            name=f"snapshot-{seq}",
            version=1,
            filename=f"snapshot-{seq}.json",
            checksum=identity.snapshot_hash,
            size_bytes=1,
            media_type="application/json",
            kind=ArtifactKind.REPORT,
        )
        record = DesignRevisionRecord(
            design_revision_id=revision_id,
            scope=scope,
            design_id=design.design_id,
            seq=seq,
            snapshot_hash=identity.snapshot_hash,
            files_digest=identity.files_digest,
            design_config_hash=identity.design_config_hash,
            manifest_ref=manifest_ref,
            entry_file=body.entry_file,
            top_module=body.top_module,
            verification_package=body.design_configuration.verification_package,
            file_count=len(body.files),
            total_bytes=sum(len(item.text.encode("utf-8")) for item in body.files),
            created_by=actor,
            created_at=now,
            parent_revision_id=current.head_revision_id,
            message=message,
        )
        self.world.revisions.append((record, body))
        self.world.designs[design.design_id] = replace(
            current,
            head_revision_id=revision_id,
            head_seq=seq,
            draft_version=current.draft_version + 1,
            updated_at=now,
        )
        return CommitResult(revision=record, created=True)

    def read_revision(self, *, scope: ResourceScope, revision_id: str) -> RevisionSnapshot:
        found = self.world.find(revision_id)
        if found is None:
            raise ResourceNotFoundError("revision 不存在", revision_id=revision_id)
        record, body = found
        identity = body.to_identity(design_key=self.world.designs[record.design_id].design_key)
        files_by_path = {
            item.path: ArtifactRef(
                run_id=f"design-{record.design_id}",
                name=f"file-{index}",
                version=1,
                filename=item.path.rsplit("/", 1)[-1],
                checksum=text_digest(item.text),
                size_bytes=len(item.text.encode("utf-8")),
                media_type="text/x-systemverilog",
                kind=ArtifactKind.RTL,
            )
            for index, item in enumerate(body.files)
        }
        manifest = build_manifest(
            identity,
            seq=record.seq,
            parent_revision_id=record.parent_revision_id,
            files_by_path=files_by_path,
            created_by=record.created_by,
            created_at=record.created_at,
            message=record.message,
        )
        return RevisionSnapshot(
            revision=record, manifest=manifest, body=body, texts={}
        )

    def restore(
        self,
        *,
        scope: ResourceScope,
        design: DesignRecord,
        revision_id: str,
        expected_version: int,
        actor: str,
        now: datetime,
    ) -> DraftState:
        snapshot = self.read_revision(scope=scope, revision_id=revision_id)
        body = snapshot.body.model_copy(update={"base_revision_id": design.head_revision_id})
        return self.store.put_draft(
            scope=scope,
            design_id=design.design_id,
            body=body,
            expected_version=expected_version,
            actor=actor,
            now=now,
        )


# --------------------------------------------------------------------------- 客户端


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
    def __init__(self, scope: ResourceScope) -> None:
        self.scope = scope

    def resolve_workspace(self, tenant: str, project: str, workspace: str) -> ResourceScope:
        assert (tenant, project, workspace) == (
            self.scope.tenant,
            self.scope.project,
            self.scope.workspace,
        )
        return self.scope


def _workspace() -> ResourceScope:
    return ResourceScope.workspace_scope("acme", "chip", "main", ACTOR)


@contextmanager
def _client(
    *, role: Role = Role.DEVELOPER, register_extra: Callable[[FastAPI], None] | None = None,
) -> Iterator[tuple[TestClient, World]]:
    scope = _workspace()
    world = World()
    store = FakeStore(world)
    service = FakeService(world, store)
    binding = RoleBinding(scope=scope, role=role)
    directory = _Directory({ACTOR: (binding,)})
    principal = Principal(
        subject=ACTOR, kind=PrincipalKind.USER, issuer="https://idp", bindings=(binding,)
    )
    context = EnterpriseContext(
        settings=EnterpriseSettings(),
        database=cast(Any, None),
        directory=cast(Any, directory),
        spaces=cast(Any, _Spaces(scope)),
        sessions=cast(Any, None),
        authz=AuthorizationService(directory),
        tokens=cast(Any, None),
        artifacts=cast(Any, None),
        legacy=cast(Any, None),
        oidc=None,
        local_tokens=cast(Any, None),
    )
    app = FastAPI()
    register_design_routes(app, store=store, service=service)
    if register_extra is not None:
        register_extra(app)

    @app.exception_handler(ChipDesignError)
    async def _on_error(_: Any, exc: ChipDesignError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.public_dict())

    app.dependency_overrides[get_context] = lambda: context
    app.dependency_overrides[get_identity] = lambda: Identity(principal=principal, via="session")
    with TestClient(app) as client:
        yield client, world


BASE = "/api/v3/workspaces/acme/chip/main/designs"


def _draft(design_id: str, text: str = ENTRY, *, version: int = 3) -> dict[str, Any]:
    return {
        "schema": version,
        "design_id": design_id,
        "top_module": "fifo",
        "entry_file": "rtl/fifo.sv",
        "files": [{"path": "rtl/fifo.sv", "text": text}],
        "include_dirs": ["."],
        "parameters": {"DATA_WIDTH": 8},
        "design_configuration": {"verification_package": "legacy"},
    }


def _create(client: TestClient, key: str = "fifo") -> dict[str, Any]:
    response = client.post(BASE, json={"design_key": key, "top_module": "fifo"})
    assert response.status_code == 201, response.text
    return response.json()


def _save(client: TestClient, design_id: str, body: dict[str, Any], version: int) -> dict[str, Any]:
    response = client.put(
        f"{BASE}/{design_id}/draft", json=body, headers={"If-Match": str(version)}
    )
    assert response.status_code == 200, response.text
    return response.json()


# --------------------------------------------------------------------------- 设计


def test_create_generates_id_and_rejects_client_supplied_identity() -> None:
    with _client() as (client, world):
        created = _create(client)
        assert len(created["design_id"]) == 32
        assert created["status"] == "active" and created["head_seq"] == 0
        assert created["draft_version"] == 0 and created["draft_checksum"] is None
        assert world.designs[created["design_id"]].created_by == ACTOR

        # 客户端不能自带 design_id / head / 摘要：模型 extra=forbid 直接 422。
        rejected = client.post(
            BASE,
            json={"design_key": "uart", "top_module": "uart", "design_id": "0" * 32},
        )
        assert rejected.status_code == 422


def test_create_duplicate_key_is_409() -> None:
    with _client() as (client, _):
        _create(client, "fifo")
        again = client.post(BASE, json={"design_key": "fifo", "top_module": "fifo"})
        assert again.status_code == 409
        assert again.json()["code"] == "CONFLICT"


def test_list_returns_metadata_only() -> None:
    with _client() as (client, _):
        created = _create(client)
        _save(client, created["design_id"], _draft(created["design_id"]), 0)
        payload = client.get(BASE).json()
        assert payload["total"] == 1
        item = payload["items"][0]
        assert item["design_id"] == created["design_id"]
        assert item["draft_version"] == 1
        assert "draft" not in item and "files" not in item


def test_detail_prefers_head_revision_top_module() -> None:
    with _client() as (client, world):
        created = _create(client)
        design_id = created["design_id"]
        _save(client, design_id, _draft(design_id), 0)
        client.post(f"{BASE}/{design_id}/revisions", json={"expected_draft_version": 1})
        # 设计行仍留着登记时的 top_module；详情必须以 head revision 为准。
        world.designs[design_id] = replace(world.designs[design_id], top_module="stale")
        detail = client.get(f"{BASE}/{design_id}").json()
        assert detail["top_module"] == "fifo"
        assert detail["head"]["seq"] == 1


# --------------------------------------------------------------------------- 草稿


def test_draft_before_first_save_is_null_with_zero_version() -> None:
    with _client() as (client, _):
        created = _create(client)
        payload = client.get(f"{BASE}/{created['design_id']}/draft").json()
        assert payload == {
            "design_id": created["design_id"],
            "version": 0,
            "checksum": None,
            "updated_by": None,
            "updated_at": None,
            "draft": None,
        }


def test_save_requires_if_match_and_conflict_reports_actual_version() -> None:
    with _client() as (client, world):
        created = _create(client)
        design_id = created["design_id"]
        body = _draft(design_id)
        missing = client.put(f"{BASE}/{design_id}/draft", json=body)
        assert missing.status_code == 422
        assert "If-Match" in missing.json()["message"]

        saved = _save(client, design_id, body, 0)
        assert saved["version"] == 1 and saved["draft"]["files"][0]["text"] == ENTRY

        stale = client.put(
            f"{BASE}/{design_id}/draft", json=_draft(design_id, UPDATED), headers={"If-Match": "0"}
        )
        assert stale.status_code == 409
        assert stale.json()["context"]["actual"] == 1
        # 冲突不落新版本、也不改正文。
        assert world.drafts[design_id].version == 1
        assert world.drafts[design_id].body.files[0].text == ENTRY


def test_save_rejects_path_and_body_design_id_mismatch() -> None:
    with _client() as (client, _):
        created = _create(client)
        design_id = created["design_id"]
        mismatch = client.put(
            f"{BASE}/{design_id}/draft", json=_draft("0" * 32), headers={"If-Match": "0"}
        )
        assert mismatch.status_code == 422
        assert "design_id" in mismatch.json()["message"]
        # 不安全路径由领域模型拒绝，路由不自己写一套校验。
        unsafe = _draft(design_id)
        unsafe["files"][0]["path"] = "../escape.sv"
        rejected = client.put(
            f"{BASE}/{design_id}/draft", json=unsafe, headers={"If-Match": "0"}
        )
        assert rejected.status_code == 422


def test_many_draft_saves_never_create_a_revision() -> None:
    with _client() as (client, world):
        created = _create(client)
        design_id = created["design_id"]
        version = 0
        for index in range(3):
            text = ENTRY if index == 0 else f"module fifo(input clk); // rev{index}\nendmodule\n"
            version = _save(client, design_id, _draft(design_id, text), version)["version"]
        assert version == 3
        assert world.count(design_id) == 0


# --------------------------------------------------------------------------- 提交


def test_commit_requires_existing_draft() -> None:
    with _client() as (client, _):
        created = _create(client)
        response = client.post(
            f"{BASE}/{created['design_id']}/revisions", json={"expected_draft_version": 0}
        )
        assert response.status_code == 422
        assert "草稿尚未保存" in response.json()["message"]


def test_commit_is_content_idempotent_and_signals_created() -> None:
    with _client() as (client, world):
        created = _create(client)
        design_id = created["design_id"]
        _save(client, design_id, _draft(design_id), 0)

        first = client.post(
            f"{BASE}/{design_id}/revisions",
            json={"expected_draft_version": 1, "message": "init"},
        )
        assert first.status_code == 201, first.text
        assert first.json()["created"] is True and first.json()["seq"] == 1

        # 同内容再提交：同 revision_id、200、created=false，且不推进 head。
        again = client.post(
            f"{BASE}/{design_id}/revisions", json={"expected_draft_version": 2}
        )
        assert again.status_code == 200
        assert again.json()["created"] is False
        assert again.json()["design_revision_id"] == first.json()["design_revision_id"]
        assert world.count(design_id) == 1
        assert world.designs[design_id].head_seq == 1


def test_commit_with_stale_version_is_409_and_creates_nothing() -> None:
    with _client() as (client, world):
        created = _create(client)
        design_id = created["design_id"]
        _save(client, design_id, _draft(design_id), 0)
        client.post(f"{BASE}/{design_id}/revisions", json={"expected_draft_version": 1})

        _save(client, design_id, _draft(design_id, UPDATED), 2)
        stale = client.post(
            f"{BASE}/{design_id}/revisions", json={"expected_draft_version": 2}
        )
        assert stale.status_code == 409
        assert stale.json()["context"]["actual"] == 3
        assert world.count(design_id) == 1

        fresh = client.post(
            f"{BASE}/{design_id}/revisions", json={"expected_draft_version": 3}
        )
        assert fresh.status_code == 201 and fresh.json()["seq"] == 2


# --------------------------------------------------------------------------- 历史与恢复


def test_revision_list_paginates_by_seq_cursor() -> None:
    with _client() as (client, _):
        created = _create(client)
        design_id = created["design_id"]
        version = 0
        for index in range(1, 4):
            text = f"module fifo(input clk); // r{index}\nendmodule\n"
            version = _save(client, design_id, _draft(design_id, text), version)["version"]
            client.post(f"{BASE}/{design_id}/revisions", json={"expected_draft_version": version})
            version += 1

        page = client.get(f"{BASE}/{design_id}/revisions", params={"limit": 2}).json()
        assert [item["seq"] for item in page["items"]] == [3, 2]
        assert page["total"] == 3
        assert page["next_before_seq"] == 2

        tail = client.get(
            f"{BASE}/{design_id}/revisions", params={"limit": 2, "before_seq": 2}
        ).json()
        assert [item["seq"] for item in tail["items"]] == [1]
        assert tail["next_before_seq"] is None


def test_revision_detail_projects_digests_without_artifact_refs() -> None:
    with _client() as (client, _):
        created = _create(client)
        design_id = created["design_id"]
        _save(client, design_id, _draft(design_id), 0)
        committed = client.post(
            f"{BASE}/{design_id}/revisions", json={"expected_draft_version": 1}
        ).json()

        detail = client.get(f"{BASE}/{design_id}/revisions/{committed['design_revision_id']}")
        assert detail.status_code == 200, detail.text
        body = detail.json()
        assert body["revision"]["seq"] == 1
        assert body["manifest_checksum"] == committed["snapshot_hash"]
        assert body["compile_order"] == ["rtl/fifo.sv"]
        assert [item["path"] for item in body["files"]] == ["rtl/fifo.sv"]
        assert body["files"][0]["file_digest"].startswith("sha256:")
        # 位置类字段与原始 ArtifactRef 不出接口。
        assert "artifact" not in body["files"][0]
        assert "uri" not in detail.text


def test_restore_writes_draft_and_never_touches_history() -> None:
    with _client() as (client, world):
        created = _create(client)
        design_id = created["design_id"]
        _save(client, design_id, _draft(design_id), 0)
        first = client.post(
            f"{BASE}/{design_id}/revisions", json={"expected_draft_version": 1}
        ).json()
        _save(client, design_id, _draft(design_id, UPDATED), 2)
        client.post(f"{BASE}/{design_id}/revisions", json={"expected_draft_version": 3})
        before = [(record, body) for record, body in world.revisions]

        restored = client.post(
            f"{BASE}/{design_id}/revisions/{first['design_revision_id']}/restore",
            json={"expected_draft_version": 4},
        )
        assert restored.status_code == 200, restored.text
        assert restored.json()["version"] == 5
        assert restored.json()["draft"]["files"][0]["text"] == ENTRY
        assert world.count(design_id) == 2
        assert [(record, body) for record, body in world.revisions] == before
        assert world.designs[design_id].head_seq == 2


def test_revision_of_another_design_is_404() -> None:
    with _client() as (client, _):
        first = _create(client, "fifo")
        second = _create(client, "uart")
        _save(client, first["design_id"], _draft(first["design_id"]), 0)
        committed = client.post(
            f"{BASE}/{first['design_id']}/revisions", json={"expected_draft_version": 1}
        ).json()

        response = client.get(
            f"{BASE}/{second['design_id']}/revisions/{committed['design_revision_id']}"
        )
        assert response.status_code == 404


# --------------------------------------------------------------------------- 授权与标识


def test_viewer_cannot_write_but_can_read() -> None:
    with _client(role=Role.VIEWER) as (client, _):
        assert client.get(BASE).status_code == 200
        denied = client.post(BASE, json={"design_key": "fifo", "top_module": "fifo"})
        assert denied.status_code == 403
        assert denied.json()["code"] == "ACCESS_DENIED"


def test_illegal_scope_and_design_id_are_rejected_before_storage() -> None:
    with _client() as (client, _):
        bad_scope = client.get("/api/v3/workspaces/acme!/chip/main/designs")
        assert bad_scope.status_code == 422
        bad_id = client.get(f"{BASE}/not-a-hex-id")
        assert bad_id.status_code == 422


def test_unknown_design_is_404() -> None:
    with _client() as (client, _):
        assert client.get(f"{BASE}/{'0' * 32}").status_code == 404
        assert client.get(f"{BASE}/{'0' * 32}/draft").status_code == 404


def test_v2_compat_requires_scope_and_submits_only_fixed_revision() -> None:
    ledger = Mock(spec=RevisionLedgerStore)
    runs = Mock(spec=LogicalRunStore)
    submit = Mock(spec=ManagedRunSubmission)
    manifests = Mock(spec=RunManifestStore)

    def register(app: FastAPI) -> None:
        register_unified_v2_routes(
            app, runs=runs, ledger=ledger, submissions=submit, manifests=manifests,
            archives=Mock(spec=ArchivedV2RunStore), archive_read=Mock(spec=ArchivedV2Read),
        )

    with _client(register_extra=register) as (client, world):
        design_id = _create(client)["design_id"]
        _save(client, design_id, _draft(design_id), 0)
        assert client.post(f"{BASE}/{design_id}/revisions", json={"expected_draft_version": 1}).status_code == 201
        revision = world.revisions[0][0]
        ledger.get_revision.return_value = revision
        flow = MANAGED_WORKFLOWS[(SIMULATION_PROFILE, 1)]
        run = LogicalRun(
            run_id="a" * 32, scope=_workspace(), design_id=design_id, design_revision_id=revision.design_revision_id,
            snapshot_hash=revision.snapshot_hash, binding_checksum="sha256:" + "b" * 64,
            workflow_id=flow.workflow_id, workflow_version=flow.version, workflow_sha256=flow.checksum,
            spec=LaunchSpec(runtime_profile=SIMULATION_PROFILE, runtime_profile_version=1,
                            approved_toolchain=ToolchainProfile(), requested_resources=DEFAULT_RESOURCES,
                            approved_resources=DEFAULT_RESOURCES),
            actor=ACTOR, state=RunState.QUEUED, generation=0, created_at=revision.created_at,
        )
        submit.submit.return_value = Submission(run, True)
        runs.get.return_value = run
        scope_query = {"tenant": "acme", "project": "chip", "workspace": "main"}
        headers = {"Idempotency-Key": "contract-v2-fixed"}
        base = {"design": "fifo", "requirement": "Verify the committed FIFO"}
        payload = dict(base, design_revision_id=revision.design_revision_id)
        missing = client.post("/v2/runs", json=base, params=scope_query, headers=headers)
        assert missing.status_code == 409 and missing.json()["code"] == "DESIGN_BINDING_REQUIRED"
        assert client.post("/v2/runs", json=payload, headers=headers).status_code == 422
        assert client.post("/v2/runs", json=payload, params=scope_query).status_code == 422
        inline = dict(payload, rtl={"kind": "inline", "text": ENTRY})
        assert client.post("/v2/runs", json=inline, headers=headers, params=scope_query).status_code == 422
        submit.submit.assert_not_called()

        created = client.post("/v2/runs", json=payload, params=scope_query, headers=headers)
        assert created.status_code == 202 and created.json()["run_id"] == run.run_id
        submit.submit.assert_called_once_with(
            scope=_workspace(), actor=ACTOR, design_id=design_id, design_revision_id=revision.design_revision_id,
            profile=SIMULATION_PROFILE, version=1, idempotency_key=headers["Idempotency-Key"],
            # V2 兼容入口不绑 Task/Plan，但必须把缺项码带进去，不能交一个“输入未知”的 Run。
            pin_reason="legacy_job_entry",
        )
        url = f"/v2/runs/{run.run_id}"
        assert client.get(url).status_code == 422
        detail = client.get(url, params=scope_query)
        assert detail.status_code == 200 and detail.json()["provenance_status"] == "revision"

        submit.submit.reset_mock()
        submit.submit.return_value = Submission(run, False)
        rerun = {"stage": "verify", "design_revision_id": revision.design_revision_id}
        assert client.post(f"{url}/rerun", json=dict(rerun, stage="eda"), params=scope_query,
                           headers=headers).status_code == 422
        ledger.get_revision.return_value = replace(revision, design_id="f" * 32)
        assert client.post(f"{url}/rerun", json=rerun, params=scope_query, headers=headers).status_code == 404
        submit.submit.assert_not_called()
        ledger.get_revision.return_value = revision
        replay = client.post(f"{url}/rerun", json=rerun, params=scope_query, headers=headers)
        assert replay.status_code == 200 and replay.json()["run_id"] == run.run_id
        assert submit.submit.call_args.kwargs["resources"] == DEFAULT_RESOURCES


def test_v2_compat_viewer_cannot_submit_or_probe_revision() -> None:
    ledger = Mock(spec=RevisionLedgerStore)
    runs = Mock(spec=LogicalRunStore)
    submit = Mock(spec=ManagedRunSubmission)
    manifests = Mock(spec=RunManifestStore)

    def register(app: FastAPI) -> None:
        register_unified_v2_routes(
            app, runs=runs, ledger=ledger, submissions=submit, manifests=manifests,
            archives=Mock(spec=ArchivedV2RunStore), archive_read=Mock(spec=ArchivedV2Read),
        )

    with _client(role=Role.VIEWER, register_extra=register) as (client, _):
        denied = client.post(
            "/v2/runs", json={"design": "fifo", "requirement": "Verify the committed FIFO",
                              "design_revision_id": "a" * 32},
            params={"tenant": "acme", "project": "chip", "workspace": "main"},
            headers={"Idempotency-Key": "denied-v2-write"},
        )
        assert denied.status_code == 403 and denied.json()["code"] == "ACCESS_DENIED"
        ledger.get_revision.assert_not_called()
        submit.submit.assert_not_called()
